import calendar
import logging
import os
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, flash, g, redirect, render_template, request, send_file, url_for
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from markupsafe import Markup, escape

import db

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me-in-.env")

# Every form in the app (57, across 80+ routes) is a plain server-rendered <form method="post">
# with no JS/AJAX submission, so CSRFProtect's default form-field check (csrf_token, added to each
# template) is all that's needed - no header-based exemptions required.
csrf = CSRFProtect(app)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
# Basic structured logging to a rotating file, so an unhandled exception is diagnosable after the
# fact once FLASK_DEBUG is off and Werkzeug's interactive traceback no longer appears in the browser.
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
_log_handler = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=3)
_log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
app.logger.addHandler(_log_handler)
app.logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Database connection lifecycle
# ---------------------------------------------------------------------------
# Request-scoped via Flask's g, closed exactly once per request by teardown_appcontext - including
# when a route raises, which a manually-called conn.close() on each return path does not guarantee.
def get_db():
    if "db_conn" not in g:
        g.db_conn = db.get_connection()
    return g.db_conn


@app.teardown_appcontext
def close_db(exception=None):
    conn = g.pop("db_conn", None)
    if conn is not None:
        conn.close()


@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    # An expected, actionable condition (an expired/tampered form submission), not a bug - handled
    # distinctly from the catch-all below so it's logged at WARNING and doesn't read as an
    # application error.
    app.logger.warning("CSRF validation failed on %s %s: %s", request.method, request.path, e.description)
    flash("Your form session expired or could not be verified. Please try again.", "error")
    return render_template("error.html"), 400


@app.errorhandler(Exception)
def handle_unexpected_error(e):
    app.logger.exception("Unhandled exception on %s %s", request.method, request.path)
    return render_template("error.html"), 500


@app.template_filter("richtext")
def richtext_filter(text):
    """Render plain text with '## Heading' and '- bullet' line markers into HTML
    (headings, bullet lists, and plain paragraphs)."""
    if not text:
        return Markup("")
    html_parts = []
    in_list = False
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("## "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<h4>{escape(line[3:].strip())}</h4>")
        elif line.startswith("- "):
            if not in_list:
                html_parts.append("<ul>")
                in_list = True
            html_parts.append(f"<li>{escape(line[2:].strip())}</li>")
        else:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<p>{escape(line)}</p>")
    if in_list:
        html_parts.append("</ul>")
    return Markup("".join(html_parts))


with app.app_context():
    db.init_db()  # idempotent: creates tables that don't exist yet, migrates new columns in


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    conn = get_db()
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    site_summaries = []
    for site in sites:
        threats = conn.execute(
            "SELECT * FROM site_threats WHERE site_id = ?", (site["id"],)
        ).fetchall()
        avg, scores, rating, action = db.site_overall_rating(threats)
        site_summaries.append({"site": site, "rating": rating, "avg": avg, "threat_count": len(threats)})
    bias_rows = conn.execute(
        "SELECT b.*, (SELECT COUNT(*) FROM bia_processes p WHERE p.bia_id = b.id) AS process_count "
        "FROM bias b ORDER BY entity_name"
    ).fetchall()
    bcp_rows = conn.execute(
        "SELECT s.id AS site_id, s.name AS site_name, bc.id AS bcp_id, bc.current_version, bc.plan_owner "
        "FROM sites s LEFT JOIN bcps bc ON bc.site_id = s.id ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()
    crisis_plan_rows = conn.execute(
        "SELECT * FROM crisis_plans ORDER BY entity_name"
    ).fetchall()
    exercise_rows = conn.execute(
        "SELECT te.*, s.name AS site_name FROM test_exercises te JOIN sites s ON s.id = te.site_id "
        "ORDER BY te.test_date DESC, CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()
    incident_rows = conn.execute("SELECT * FROM incidents ORDER BY reported_at DESC, id DESC").fetchall()

    today = date.today()
    recent_months = []
    y, m = today.year, today.month
    for _ in range(3):
        recent_months.append({"year": y, "month": m, "label": f"{calendar.month_name[m]} {y}"})
        m -= 1
        if m == 0:
            m, y = 12, y - 1

    return render_template(
        "index.html", site_summaries=site_summaries, bias_rows=bias_rows, bcp_rows=bcp_rows,
        crisis_plan_rows=crisis_plan_rows, exercise_rows=exercise_rows, incident_rows=incident_rows,
        recent_months=recent_months,
    )


# ---------------------------------------------------------------------------
# Crisis Monitor (live news/weather/conflict-zone tracker - a standalone static page,
# served as-is rather than through Jinja since it's a large self-contained HTML/JS app)
# ---------------------------------------------------------------------------

# Compliance's SharePoint-synced copy is kept live by a scheduled task (update_crisis_tracker.py,
# runs every ~4 hours) that refreshes its weather data from a live API. Serve that copy directly so
# the dashboard always reflects it.
#
# The folder structure below the Windows profile root is the same for every Derivco user who has
# this library synced, so the default is computed from the current user's own profile rather than
# hardcoded to one person. CRISIS_TRACKER_LIVE_PATH in .env can still override it for anyone whose
# library synced under a non-default name/location.
DEFAULT_CRISIS_TRACKER_PATH = os.path.expandvars(
    r"%USERPROFILE%\Derivco (Pty) Limited"
    r"\General Compliance - Compliance Working Documents"
    r"\Risk and Assurance\Business Resilience\10. Tools\crisis-news-tracker.html"
)
CRISIS_TRACKER_LIVE_PATH = os.environ.get("CRISIS_TRACKER_LIVE_PATH", DEFAULT_CRISIS_TRACKER_PATH)


@app.route("/crisis-monitor")
def crisis_monitor():
    if not os.path.exists(CRISIS_TRACKER_LIVE_PATH):
        return render_template(
            "crisis_monitor_unavailable.html", path=CRISIS_TRACKER_LIVE_PATH
        ), 503
    return send_file(CRISIS_TRACKER_LIVE_PATH)


# ---------------------------------------------------------------------------
# Site Risk Assessments
# ---------------------------------------------------------------------------

@app.route("/sites")
def sites_list():
    conn = get_db()
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    summaries = []
    for site in sites:
        threats = conn.execute("SELECT * FROM site_threats WHERE site_id = ?", (site["id"],)).fetchall()
        avg, scores, rating, action = db.site_overall_rating(threats)
        summaries.append({"site": site, "rating": rating, "avg": avg, "threat_count": len(threats)})
    return render_template("sites_list.html", summaries=summaries)


@app.route("/sites/new", methods=["GET", "POST"])
def site_new():
    if request.method == "POST":
        conn = get_db()
        conn.execute(
            "INSERT INTO sites (name, address, is_production_site, assessment_date, completed_by, "
            "participants, key_site_functions, total_headcount) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                request.form["name"].strip(),
                request.form.get("address", "").strip(),
                request.form.get("is_production_site", "No"),
                request.form.get("assessment_date", ""),
                request.form.get("completed_by", "").strip(),
                request.form.get("participants", "").strip(),
                request.form.get("key_site_functions", "").strip(),
                request.form.get("total_headcount") or None,
            ),
        )
        conn.commit()
        site_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        flash("Site created. Add threats to build its risk register below.", "success")
        return redirect(url_for("site_detail", site_id=site_id))
    return render_template("site_form.html", site=None)


@app.route("/sites/<int:site_id>")
def site_detail(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    threats = conn.execute(
        "SELECT * FROM site_threats WHERE site_id = ? ORDER BY sort_order, id", (site_id,)
    ).fetchall()
    notes = conn.execute("SELECT * FROM site_notes WHERE site_id = ? ORDER BY id", (site_id,)).fetchall()
    roles = conn.execute("SELECT * FROM site_roles WHERE site_id = ? ORDER BY id", (site_id,)).fetchall()
    bcp = conn.execute("SELECT * FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    exercises = conn.execute(
        "SELECT * FROM test_exercises WHERE site_id = ? ORDER BY test_date DESC, id DESC", (site_id,)
    ).fetchall()

    avg, scores, rating, action = db.site_overall_rating(threats)
    threat_view = []
    for t in threats:
        threat_view.append(
            {
                "row": t,
                "impact_score": db.impact_score(t),
                "overall_score": db.overall_risk_score(t),
                "rating": db.rating_for_score(db.overall_risk_score(t))[0],
            }
        )
    role_total = sum(r["headcount"] or 0 for r in roles)

    return render_template(
        "site_detail.html",
        site=site,
        threats=threat_view,
        notes=notes,
        roles=roles,
        role_total=role_total,
        avg=avg,
        rating=rating,
        action=action,
        likelihood_labels=db.LIKELIHOOD_LABELS,
        impact_labels=db.IMPACT_LABELS,
        risk_bands=db.RISK_BANDS,
        bcp=bcp,
        exercises=exercises,
    )


@app.route("/sites/<int:site_id>/edit", methods=["GET", "POST"])
def site_edit(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    if request.method == "POST":
        conn.execute(
            "UPDATE sites SET name=?, address=?, is_production_site=?, assessment_date=?, completed_by=?, "
            "participants=?, key_site_functions=?, total_headcount=?, updated_at=CURRENT_TIMESTAMP "
            "WHERE id=?",
            (
                request.form["name"].strip(),
                request.form.get("address", "").strip(),
                request.form.get("is_production_site", "No"),
                request.form.get("assessment_date", ""),
                request.form.get("completed_by", "").strip(),
                request.form.get("participants", "").strip(),
                request.form.get("key_site_functions", "").strip(),
                request.form.get("total_headcount") or None,
                site_id,
            ),
        )
        conn.commit()
        flash("Site details updated.", "success")
        return redirect(url_for("site_detail", site_id=site_id))
    return render_template("site_form.html", site=site)


@app.route("/sites/<int:site_id>/delete", methods=["POST"])
def site_delete(site_id):
    conn = get_db()
    conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
    conn.commit()
    flash("Site deleted.", "success")
    return redirect(url_for("sites_list"))


# --- Threats -----------------------------------------------------------------

def _threat_form_to_values(form):
    return (
        form.get("category", "").strip(),
        form.get("description", "").strip(),
        int(form.get("likelihood_score", 3)),
        int(form.get("impact_operational", 1)),
        int(form.get("impact_regulatory", 1)),
        int(form.get("impact_financial", 1)),
        int(form.get("impact_reputational", 1)),
        int(form.get("impact_people", 1)),
        form.get("rto", "").strip(),
        form.get("recovery_strategy", "").strip(),
        form.get("assumptions_dependencies", "").strip(),
        form.get("internal_stakeholders", "").strip(),
        form.get("external_stakeholders", "").strip(),
        form.get("actions", "").strip(),
    )


@app.route("/sites/<int:site_id>/threats/new", methods=["GET", "POST"])
def threat_new(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    if request.method == "POST":
        values = _threat_form_to_values(request.form)
        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, rto, recovery_strategy, assumptions_dependencies, internal_stakeholders, "
            "external_stakeholders, actions) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (site_id,) + values,
        )
        conn.commit()
        flash("Threat added to risk register.", "success")
        return redirect(url_for("site_detail", site_id=site_id))
    return render_template(
        "threat_form.html", site=site, threat=None,
        likelihood_labels=db.LIKELIHOOD_LABELS, impact_labels=db.IMPACT_LABELS,
    )


@app.route("/sites/<int:site_id>/threats/<int:threat_id>/edit", methods=["GET", "POST"])
def threat_edit(site_id, threat_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    threat = conn.execute("SELECT * FROM site_threats WHERE id = ? AND site_id = ?", (threat_id, site_id)).fetchone()
    if site is None or threat is None:
        flash("Threat not found.", "error")
        return redirect(url_for("site_detail", site_id=site_id))
    if request.method == "POST":
        values = _threat_form_to_values(request.form)
        conn.execute(
            "UPDATE site_threats SET category=?, description=?, likelihood_score=?, impact_operational=?, "
            "impact_regulatory=?, impact_financial=?, impact_reputational=?, impact_people=?, rto=?, "
            "recovery_strategy=?, assumptions_dependencies=?, internal_stakeholders=?, "
            "external_stakeholders=?, actions=? WHERE id=?",
            values + (threat_id,),
        )
        conn.commit()
        flash("Threat updated.", "success")
        return redirect(url_for("site_detail", site_id=site_id))
    return render_template(
        "threat_form.html", site=site, threat=threat,
        likelihood_labels=db.LIKELIHOOD_LABELS, impact_labels=db.IMPACT_LABELS,
    )


@app.route("/sites/<int:site_id>/threats/<int:threat_id>/delete", methods=["POST"])
def threat_delete(site_id, threat_id):
    conn = get_db()
    conn.execute("DELETE FROM site_threats WHERE id = ? AND site_id = ?", (threat_id, site_id))
    conn.commit()
    flash("Threat removed.", "success")
    return redirect(url_for("site_detail", site_id=site_id))


# --- Notes & roles -------------------------------------------------------------

@app.route("/sites/<int:site_id>/notes/new", methods=["POST"])
def note_new(site_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO site_notes (site_id, area, note) VALUES (?, ?, ?)",
        (site_id, request.form.get("area", "").strip(), request.form.get("note", "").strip()),
    )
    conn.commit()
    flash("Note added.", "success")
    return redirect(url_for("site_detail", site_id=site_id))


@app.route("/sites/<int:site_id>/notes/<int:note_id>/delete", methods=["POST"])
def note_delete(site_id, note_id):
    conn = get_db()
    conn.execute("DELETE FROM site_notes WHERE id = ? AND site_id = ?", (note_id, site_id))
    conn.commit()
    return redirect(url_for("site_detail", site_id=site_id))


@app.route("/sites/<int:site_id>/roles/new", methods=["POST"])
def role_new(site_id):
    try:
        headcount = int(request.form.get("headcount") or 0)
    except ValueError:
        app.logger.warning(
            "Invalid headcount submitted for site %s: %r", site_id, request.form.get("headcount")
        )
        flash("Headcount must be a whole number.", "error")
        return redirect(url_for("site_detail", site_id=site_id))

    conn = get_db()
    conn.execute(
        "INSERT INTO site_roles (site_id, department, role, headcount) VALUES (?, ?, ?, ?)",
        (
            site_id,
            request.form.get("department", "").strip(),
            request.form.get("role", "").strip(),
            headcount,
        ),
    )
    conn.commit()
    flash("Role added.", "success")
    return redirect(url_for("site_detail", site_id=site_id))


@app.route("/sites/<int:site_id>/roles/<int:role_id>/delete", methods=["POST"])
def role_delete(site_id, role_id):
    conn = get_db()
    conn.execute("DELETE FROM site_roles WHERE id = ? AND site_id = ?", (role_id, site_id))
    conn.commit()
    return redirect(url_for("site_detail", site_id=site_id))


# ---------------------------------------------------------------------------
# Business Impact Analysis (process-based)
# ---------------------------------------------------------------------------

@app.route("/bias")
def bias_list():
    conn = get_db()
    rows = conn.execute(
        "SELECT b.*, (SELECT COUNT(*) FROM bia_processes p WHERE p.bia_id = b.id) AS process_count "
        "FROM bias b ORDER BY entity_name"
    ).fetchall()
    return render_template("bias_list.html", rows=rows)


@app.route("/bias/new", methods=["GET", "POST"])
def bia_new():
    conn = get_db()
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    if request.method == "POST":
        conn.execute(
            "INSERT INTO bias (entity_name, template_version, confidentiality, site_id) VALUES (?, ?, ?, ?)",
            (
                request.form["entity_name"].strip(),
                request.form.get("template_version", "").strip(),
                request.form.get("confidentiality", "CONFIDENTIAL").strip(),
                request.form.get("site_id") or None,
            ),
        )
        conn.commit()
        bia_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        flash("BIA created. Add critical processes below.", "success")
        return redirect(url_for("bia_detail", bia_id=bia_id))
    return render_template("bia_form.html", bia=None, sites=sites)


@app.route("/bias/<int:bia_id>")
def bia_detail(bia_id):
    conn = get_db()
    bia = conn.execute("SELECT * FROM bias WHERE id = ?", (bia_id,)).fetchone()
    if bia is None:
        flash("BIA not found.", "error")
        return redirect(url_for("bias_list"))
    processes = conn.execute(
        "SELECT * FROM bia_processes WHERE bia_id = ? ORDER BY sort_order, id", (bia_id,)
    ).fetchall()
    stakeholders = conn.execute(
        "SELECT * FROM bia_stakeholders WHERE bia_id = ? ORDER BY id", (bia_id,)
    ).fetchall()
    versions = conn.execute(
        "SELECT * FROM bia_versions WHERE bia_id = ? ORDER BY id", (bia_id,)
    ).fetchall()
    site = None
    if bia["site_id"]:
        site = conn.execute("SELECT * FROM sites WHERE id = ?", (bia["site_id"],)).fetchone()
    systems = conn.execute("SELECT name FROM systems_master ORDER BY name").fetchall()
    return render_template(
        "bia_detail.html", bia=bia, processes=processes, stakeholders=stakeholders,
        versions=versions, site=site, systems=systems,
    )


@app.route("/bias/<int:bia_id>/edit", methods=["GET", "POST"])
def bia_edit(bia_id):
    conn = get_db()
    bia = conn.execute("SELECT * FROM bias WHERE id = ?", (bia_id,)).fetchone()
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    if bia is None:
        flash("BIA not found.", "error")
        return redirect(url_for("bias_list"))
    if request.method == "POST":
        conn.execute(
            "UPDATE bias SET entity_name=?, template_version=?, confidentiality=?, site_id=?, "
            "updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (
                request.form["entity_name"].strip(),
                request.form.get("template_version", "").strip(),
                request.form.get("confidentiality", "CONFIDENTIAL").strip(),
                request.form.get("site_id") or None,
                bia_id,
            ),
        )
        conn.commit()
        flash("BIA details updated.", "success")
        return redirect(url_for("bia_detail", bia_id=bia_id))
    return render_template("bia_form.html", bia=bia, sites=sites)


@app.route("/bias/<int:bia_id>/delete", methods=["POST"])
def bia_delete(bia_id):
    conn = get_db()
    conn.execute("DELETE FROM bias WHERE id = ?", (bia_id,))
    conn.commit()
    flash("BIA deleted.", "success")
    return redirect(url_for("bias_list"))


# --- Critical processes --------------------------------------------------------

def _process_form_to_values(form):
    return (
        form.get("business_unit", "").strip(),
        form.get("process_name", "").strip(),
        form.get("process_owner", "").strip(),
        form.get("rto", "").strip(),
        form.get("rpo", "").strip(),
        form.get("mtpd", "").strip(),
        form.get("recovery_strategy_summary", "").strip(),
        form.get("internal_dependencies", "").strip(),
        form.get("external_dependencies", "").strip(),
        form.get("critical_time_frames", "").strip(),
        form.get("critical_systems", "").strip(),
        form.get("system_owners", "").strip(),
        form.get("wfh_capability", "").strip(),
    )


def _sync_systems_master(conn, critical_systems_text):
    for raw in critical_systems_text.replace("\n", ",").split(","):
        name = raw.strip()
        if name:
            conn.execute("INSERT OR IGNORE INTO systems_master (name) VALUES (?)", (name,))


@app.route("/bias/<int:bia_id>/processes/new", methods=["GET", "POST"])
def process_new(bia_id):
    conn = get_db()
    bia = conn.execute("SELECT * FROM bias WHERE id = ?", (bia_id,)).fetchone()
    if bia is None:
        flash("BIA not found.", "error")
        return redirect(url_for("bias_list"))
    if request.method == "POST":
        values = _process_form_to_values(request.form)
        conn.execute(
            "INSERT INTO bia_processes (bia_id, business_unit, process_name, process_owner, rto, rpo, "
            "mtpd, recovery_strategy_summary, internal_dependencies, external_dependencies, "
            "critical_time_frames, critical_systems, system_owners, wfh_capability) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (bia_id,) + values,
        )
        _sync_systems_master(conn, values[10])
        conn.commit()
        flash("Critical process added.", "success")
        return redirect(url_for("bia_detail", bia_id=bia_id))
    systems = conn.execute("SELECT name FROM systems_master ORDER BY name").fetchall()
    return render_template("process_form.html", bia=bia, process=None, systems=systems)


@app.route("/bias/<int:bia_id>/processes/<int:process_id>/edit", methods=["GET", "POST"])
def process_edit(bia_id, process_id):
    conn = get_db()
    bia = conn.execute("SELECT * FROM bias WHERE id = ?", (bia_id,)).fetchone()
    process = conn.execute(
        "SELECT * FROM bia_processes WHERE id = ? AND bia_id = ?", (process_id, bia_id)
    ).fetchone()
    if bia is None or process is None:
        flash("Process not found.", "error")
        return redirect(url_for("bia_detail", bia_id=bia_id))
    if request.method == "POST":
        values = _process_form_to_values(request.form)
        conn.execute(
            "UPDATE bia_processes SET business_unit=?, process_name=?, process_owner=?, rto=?, rpo=?, "
            "mtpd=?, recovery_strategy_summary=?, internal_dependencies=?, external_dependencies=?, "
            "critical_time_frames=?, critical_systems=?, system_owners=?, wfh_capability=? WHERE id=?",
            values + (process_id,),
        )
        _sync_systems_master(conn, values[10])
        conn.commit()
        flash("Process updated.", "success")
        return redirect(url_for("bia_detail", bia_id=bia_id))
    systems = conn.execute("SELECT name FROM systems_master ORDER BY name").fetchall()
    return render_template("process_form.html", bia=bia, process=process, systems=systems)


@app.route("/bias/<int:bia_id>/processes/<int:process_id>/delete", methods=["POST"])
def process_delete(bia_id, process_id):
    conn = get_db()
    conn.execute("DELETE FROM bia_processes WHERE id = ? AND bia_id = ?", (process_id, bia_id))
    conn.commit()
    flash("Process removed.", "success")
    return redirect(url_for("bia_detail", bia_id=bia_id))


# --- Stakeholders & version history --------------------------------------------

@app.route("/bias/<int:bia_id>/stakeholders/new", methods=["POST"])
def stakeholder_new(bia_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO bia_stakeholders (bia_id, name, role, department, review_date) VALUES (?, ?, ?, ?, ?)",
        (
            bia_id,
            request.form.get("name", "").strip(),
            request.form.get("role", "").strip(),
            request.form.get("department", "").strip(),
            request.form.get("review_date", "").strip(),
        ),
    )
    conn.commit()
    flash("Stakeholder added.", "success")
    return redirect(url_for("bia_detail", bia_id=bia_id))


@app.route("/bias/<int:bia_id>/stakeholders/<int:stakeholder_id>/delete", methods=["POST"])
def stakeholder_delete(bia_id, stakeholder_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM bia_stakeholders WHERE id = ? AND bia_id = ?", (stakeholder_id, bia_id)
    )
    conn.commit()
    return redirect(url_for("bia_detail", bia_id=bia_id))


@app.route("/bias/<int:bia_id>/versions/new", methods=["POST"])
def version_new(bia_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO bia_versions (bia_id, version, version_date, changed_by, comments) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            bia_id,
            request.form.get("version", "").strip(),
            request.form.get("version_date", "").strip(),
            request.form.get("changed_by", "").strip(),
            request.form.get("comments", "").strip(),
        ),
    )
    conn.commit()
    flash("Version entry added.", "success")
    return redirect(url_for("bia_detail", bia_id=bia_id))


# ---------------------------------------------------------------------------
# Business Continuity Plan (site-scoped: one BCP per site)
# ---------------------------------------------------------------------------

@app.route("/bcps")
def bcps_list():
    conn = get_db()
    rows = conn.execute(
        "SELECT s.id AS site_id, s.name AS site_name, bc.id AS bcp_id, bc.current_version, "
        "bc.plan_owner, bc.updated_at "
        "FROM sites s LEFT JOIN bcps bc ON bc.site_id = s.id ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()
    return render_template("bcps_list.html", rows=rows)


@app.route("/sites/<int:site_id>/bcp")
def bcp_detail(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    bcp = conn.execute("SELECT * FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if bcp is None:
        return redirect(url_for("bcp_new", site_id=site_id))

    versions = conn.execute("SELECT * FROM bcp_versions WHERE bcp_id = ? ORDER BY id", (bcp["id"],)).fetchall()
    contacts = conn.execute("SELECT * FROM bcp_contacts WHERE bcp_id = ? ORDER BY id", (bcp["id"],)).fetchall()
    functions = conn.execute(
        "SELECT * FROM bcp_site_functions WHERE bcp_id = ? ORDER BY id", (bcp["id"],)
    ).fetchall()
    tasks = conn.execute(
        "SELECT * FROM bcp_incident_tasks WHERE bcp_id = ? ORDER BY sort_order, id", (bcp["id"],)
    ).fetchall()
    suppliers = conn.execute(
        "SELECT * FROM bcp_supplier_contacts WHERE bcp_id = ? ORDER BY category, id", (bcp["id"],)
    ).fetchall()
    abbreviations = conn.execute(
        "SELECT * FROM bcp_abbreviations WHERE bcp_id = ? ORDER BY id", (bcp["id"],)
    ).fetchall()
    pocket_guide_steps = conn.execute(
        "SELECT * FROM bcp_pocket_guide_steps WHERE bcp_id = ? ORDER BY sort_order, id", (bcp["id"],)
    ).fetchall()
    incident_flow = conn.execute(
        "SELECT * FROM bcp_incident_flow WHERE bcp_id = ? ORDER BY sort_order, id", (bcp["id"],)
    ).fetchall()
    threats = conn.execute(
        "SELECT * FROM site_threats WHERE site_id = ? ORDER BY sort_order, id", (site_id,)
    ).fetchall()

    avg, scores, rating, action = db.site_overall_rating(threats)
    threat_view = []
    for t in threats:
        threat_view.append(
            {
                "row": t,
                "impact_score": db.impact_score(t),
                "overall_score": db.overall_risk_score(t),
                "rating": db.rating_for_score(db.overall_risk_score(t))[0],
            }
        )

    return render_template(
        "bcp_detail.html", site=site, bcp=bcp, versions=versions, contacts=contacts,
        functions=functions, tasks=tasks, suppliers=suppliers, abbreviations=abbreviations,
        pocket_guide_steps=pocket_guide_steps, incident_flow=incident_flow,
        threats=threat_view, avg=avg, rating=rating, action=action,
    )


@app.route("/sites/<int:site_id>/bcp/new", methods=["GET", "POST"])
def bcp_new(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    existing = conn.execute("SELECT id FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        return redirect(url_for("bcp_detail", site_id=site_id))
    if request.method == "POST":
        conn.execute(
            "INSERT INTO bcps (site_id, plan_owner, alternate_owner, scope_text, communication_channel, "
            "review_approval_text, current_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                site_id,
                request.form.get("plan_owner", "").strip(),
                request.form.get("alternate_owner", "").strip(),
                request.form.get("scope_text", "").strip(),
                request.form.get("communication_channel", "").strip(),
                request.form.get("review_approval_text", "").strip(),
                request.form.get("current_version", "").strip(),
            ),
        )
        conn.commit()
        flash("BCP created. Add contacts, functions, and recovery tasks below.", "success")
        return redirect(url_for("bcp_detail", site_id=site_id))
    return render_template("bcp_form.html", site=site, bcp=None)


@app.route("/sites/<int:site_id>/bcp/edit", methods=["GET", "POST"])
def bcp_edit(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    bcp = conn.execute("SELECT * FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if site is None or bcp is None:
        flash("BCP not found.", "error")
        return redirect(url_for("site_detail", site_id=site_id))
    if request.method == "POST":
        conn.execute(
            "UPDATE bcps SET plan_owner=?, alternate_owner=?, scope_text=?, communication_channel=?, "
            "review_approval_text=?, current_version=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (
                request.form.get("plan_owner", "").strip(),
                request.form.get("alternate_owner", "").strip(),
                request.form.get("scope_text", "").strip(),
                request.form.get("communication_channel", "").strip(),
                request.form.get("review_approval_text", "").strip(),
                request.form.get("current_version", "").strip(),
                bcp["id"],
            ),
        )
        conn.commit()
        flash("BCP details updated.", "success")
        return redirect(url_for("bcp_detail", site_id=site_id))
    return render_template("bcp_form.html", site=site, bcp=bcp)


@app.route("/sites/<int:site_id>/bcp/delete", methods=["POST"])
def bcp_delete(site_id):
    conn = get_db()
    conn.execute("DELETE FROM bcps WHERE site_id = ?", (site_id,))
    conn.commit()
    flash("BCP deleted.", "success")
    return redirect(url_for("site_detail", site_id=site_id))


# --- BCP sub-sections: version history, contacts, functions, tasks, suppliers, abbreviations ---

@app.route("/bcp/<int:bcp_id>/versions/new", methods=["POST"])
def bcp_version_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("revision", "").strip(),
            request.form.get("revision_date", "").strip(),
            request.form.get("changed_by", "").strip(),
            request.form.get("comments", "").strip(),
        ),
    )
    conn.commit()
    flash("Revision entry added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/versions/<int:version_id>/edit", methods=["POST"])
def bcp_version_edit(bcp_id, version_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_versions SET revision = ?, revision_date = ?, changed_by = ?, comments = ? "
        "WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("revision", "").strip(),
            request.form.get("revision_date", "").strip(),
            request.form.get("changed_by", "").strip(),
            request.form.get("comments", "").strip(),
            version_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Revision entry updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/contacts/new", methods=["POST"])
def bcp_contact_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("team_member", "").strip(),
            request.form.get("role", "").strip(),
            request.form.get("contact_details", "").strip(),
        ),
    )
    conn.commit()
    flash("Contact added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/contacts/<int:contact_id>/edit", methods=["POST"])
def bcp_contact_edit(bcp_id, contact_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_contacts SET team_member = ?, role = ?, contact_details = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("team_member", "").strip(),
            request.form.get("role", "").strip(),
            request.form.get("contact_details", "").strip(),
            contact_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Contact updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/contacts/<int:contact_id>/delete", methods=["POST"])
def bcp_contact_delete(bcp_id, contact_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute("DELETE FROM bcp_contacts WHERE id = ? AND bcp_id = ?", (contact_id, bcp_id))
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/functions/new", methods=["POST"])
def bcp_function_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_site_functions (bcp_id, department, functions_text) VALUES (?, ?, ?)",
        (bcp_id, request.form.get("department", "").strip(), request.form.get("functions_text", "").strip()),
    )
    conn.commit()
    flash("Function added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/functions/<int:function_id>/edit", methods=["POST"])
def bcp_function_edit(bcp_id, function_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_site_functions SET department = ?, functions_text = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("department", "").strip(),
            request.form.get("functions_text", "").strip(),
            function_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Function updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/functions/<int:function_id>/delete", methods=["POST"])
def bcp_function_delete(bcp_id, function_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute("DELETE FROM bcp_site_functions WHERE id = ? AND bcp_id = ?", (function_id, bcp_id))
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/tasks/new", methods=["POST"])
def bcp_task_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who) VALUES (?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("step_label", "").strip(),
            request.form.get("task_description", "").strip(),
            request.form.get("who", "").strip(),
        ),
    )
    conn.commit()
    flash("Task added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/tasks/<int:task_id>/edit", methods=["POST"])
def bcp_task_edit(bcp_id, task_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_incident_tasks SET step_label = ?, task_description = ?, who = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("step_label", "").strip(),
            request.form.get("task_description", "").strip(),
            request.form.get("who", "").strip(),
            task_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Task updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/tasks/<int:task_id>/delete", methods=["POST"])
def bcp_task_delete(bcp_id, task_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute("DELETE FROM bcp_incident_tasks WHERE id = ? AND bcp_id = ?", (task_id, bcp_id))
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/suppliers/new", methods=["POST"])
def bcp_supplier_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
        "contact_details) VALUES (?, ?, ?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("category", "Supplier").strip(),
            request.form.get("vendor", "").strip(),
            request.form.get("service_type", "").strip(),
            request.form.get("contact_person", "").strip(),
            request.form.get("contact_details", "").strip(),
        ),
    )
    conn.commit()
    flash("Contact added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/suppliers/<int:supplier_id>/edit", methods=["POST"])
def bcp_supplier_edit(bcp_id, supplier_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_supplier_contacts SET vendor = ?, service_type = ?, contact_person = ?, "
        "contact_details = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("vendor", "").strip(),
            request.form.get("service_type", "").strip(),
            request.form.get("contact_person", "").strip(),
            request.form.get("contact_details", "").strip(),
            supplier_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Contact updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/suppliers/<int:supplier_id>/delete", methods=["POST"])
def bcp_supplier_delete(bcp_id, supplier_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute("DELETE FROM bcp_supplier_contacts WHERE id = ? AND bcp_id = ?", (supplier_id, bcp_id))
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/pocket-guide/new", methods=["POST"])
def bcp_pocket_guide_step_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_pocket_guide_steps (bcp_id, step_label, left_text, right_text) "
        "VALUES (?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("step_label", "").strip(),
            request.form.get("left_text", "").strip(),
            request.form.get("right_text", "").strip(),
        ),
    )
    conn.commit()
    flash("Pocket Guide step added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/pocket-guide/<int:step_id>/edit", methods=["POST"])
def bcp_pocket_guide_step_edit(bcp_id, step_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_pocket_guide_steps SET step_label = ?, left_text = ?, right_text = ? "
        "WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("step_label", "").strip(),
            request.form.get("left_text", "").strip(),
            request.form.get("right_text", "").strip(),
            step_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Pocket Guide step updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/pocket-guide/<int:step_id>/delete", methods=["POST"])
def bcp_pocket_guide_step_delete(bcp_id, step_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "DELETE FROM bcp_pocket_guide_steps WHERE id = ? AND bcp_id = ?", (step_id, bcp_id)
    )
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/incident-flow/new", methods=["POST"])
def bcp_incident_flow_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_incident_flow (bcp_id, checkpoint_label, event_text, trigger_text, "
        "process_text, output_text, color) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            bcp_id,
            request.form.get("checkpoint_label", "").strip(),
            request.form.get("event_text", "").strip(),
            request.form.get("trigger_text", "").strip(),
            request.form.get("process_text", "").strip(),
            request.form.get("output_text", "").strip(),
            request.form.get("color", "blue").strip(),
        ),
    )
    conn.commit()
    flash("Incident flow checkpoint added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/incident-flow/<int:flow_id>/edit", methods=["POST"])
def bcp_incident_flow_edit(bcp_id, flow_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_incident_flow SET checkpoint_label = ?, event_text = ?, trigger_text = ?, "
        "process_text = ?, output_text = ?, color = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("checkpoint_label", "").strip(),
            request.form.get("event_text", "").strip(),
            request.form.get("trigger_text", "").strip(),
            request.form.get("process_text", "").strip(),
            request.form.get("output_text", "").strip(),
            request.form.get("color", "blue").strip(),
            flow_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Incident flow checkpoint updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/incident-flow/<int:flow_id>/delete", methods=["POST"])
def bcp_incident_flow_delete(bcp_id, flow_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "DELETE FROM bcp_incident_flow WHERE id = ? AND bcp_id = ?", (flow_id, bcp_id)
    )
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/abbreviations/new", methods=["POST"])
def bcp_abbreviation_new(bcp_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
        (bcp_id, request.form.get("abbreviation", "").strip(), request.form.get("meaning", "").strip()),
    )
    conn.commit()
    flash("Abbreviation added.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/abbreviations/<int:abbreviation_id>/edit", methods=["POST"])
def bcp_abbreviation_edit(bcp_id, abbreviation_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "UPDATE bcp_abbreviations SET abbreviation = ?, meaning = ? WHERE id = ? AND bcp_id = ?",
        (
            request.form.get("abbreviation", "").strip(),
            request.form.get("meaning", "").strip(),
            abbreviation_id,
            bcp_id,
        ),
    )
    conn.commit()
    flash("Abbreviation updated.", "success")
    return redirect(url_for("bcp_detail", site_id=site_id))


@app.route("/bcp/<int:bcp_id>/abbreviations/<int:abbreviation_id>/delete", methods=["POST"])
def bcp_abbreviation_delete(bcp_id, abbreviation_id):
    conn = get_db()
    site_id = conn.execute("SELECT site_id FROM bcps WHERE id = ?", (bcp_id,)).fetchone()["site_id"]
    conn.execute(
        "DELETE FROM bcp_abbreviations WHERE id = ? AND bcp_id = ?", (abbreviation_id, bcp_id)
    )
    conn.commit()
    return redirect(url_for("bcp_detail", site_id=site_id))


# ---------------------------------------------------------------------------
# Crisis Management Plan (group-wide, not site-scoped)
# ---------------------------------------------------------------------------

@app.route("/crisis-plans")
def crisis_plans_list():
    conn = get_db()
    rows = conn.execute(
        "SELECT cp.*, (SELECT COUNT(*) FROM crisis_team_contacts c WHERE c.plan_id = cp.id) AS contact_count "
        "FROM crisis_plans cp ORDER BY entity_name"
    ).fetchall()
    return render_template("crisis_plans_list.html", rows=rows)


@app.route("/crisis-plans/new", methods=["GET", "POST"])
def crisis_plan_new():
    if request.method == "POST":
        conn = get_db()
        conn.execute(
            "INSERT INTO crisis_plans (entity_name, current_version, purpose_scope_text, activation_text, "
            "information_sharing_text, unaffected_employees_text, close_evaluation_text, ownership_text, "
            "review_text, approval_text, branding_guidance_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                request.form["entity_name"].strip(),
                request.form.get("current_version", "").strip(),
                request.form.get("purpose_scope_text", "").strip(),
                request.form.get("activation_text", "").strip(),
                request.form.get("information_sharing_text", "").strip(),
                request.form.get("unaffected_employees_text", "").strip(),
                request.form.get("close_evaluation_text", "").strip(),
                request.form.get("ownership_text", "").strip(),
                request.form.get("review_text", "").strip(),
                request.form.get("approval_text", "").strip(),
                request.form.get("branding_guidance_text", "").strip(),
            ),
        )
        conn.commit()
        plan_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        flash("Crisis Management Plan created. Add the team roster and scenario playbook below.", "success")
        return redirect(url_for("crisis_plan_detail", plan_id=plan_id))
    return render_template("crisis_plan_form.html", plan=None)


@app.route("/crisis-plans/<int:plan_id>")
def crisis_plan_detail(plan_id):
    conn = get_db()
    plan = conn.execute("SELECT * FROM crisis_plans WHERE id = ?", (plan_id,)).fetchone()
    if plan is None:
        flash("Crisis Management Plan not found.", "error")
        return redirect(url_for("crisis_plans_list"))
    versions = conn.execute(
        "SELECT * FROM crisis_plan_versions WHERE plan_id = ? ORDER BY id", (plan_id,)
    ).fetchall()
    contacts = conn.execute(
        "SELECT * FROM crisis_team_contacts WHERE plan_id = ? ORDER BY id", (plan_id,)
    ).fetchall()
    roles = conn.execute(
        "SELECT * FROM crisis_team_roles WHERE plan_id = ? ORDER BY id", (plan_id,)
    ).fetchall()
    scenarios = conn.execute(
        "SELECT * FROM crisis_scenario_actions WHERE plan_id = ? ORDER BY sort_order, id", (plan_id,)
    ).fetchall()
    definitions = conn.execute(
        "SELECT * FROM crisis_definitions WHERE plan_id = ? ORDER BY id", (plan_id,)
    ).fetchall()
    severity_levels = conn.execute(
        "SELECT * FROM crisis_severity_levels WHERE plan_id = ? ORDER BY sort_order, id", (plan_id,)
    ).fetchall()
    return render_template(
        "crisis_plan_detail.html", plan=plan, versions=versions, contacts=contacts, roles=roles,
        scenarios=scenarios, definitions=definitions, severity_levels=severity_levels,
    )


@app.route("/crisis-plans/<int:plan_id>/edit", methods=["GET", "POST"])
def crisis_plan_edit(plan_id):
    conn = get_db()
    plan = conn.execute("SELECT * FROM crisis_plans WHERE id = ?", (plan_id,)).fetchone()
    if plan is None:
        flash("Crisis Management Plan not found.", "error")
        return redirect(url_for("crisis_plans_list"))
    if request.method == "POST":
        conn.execute(
            "UPDATE crisis_plans SET entity_name=?, current_version=?, purpose_scope_text=?, "
            "activation_text=?, information_sharing_text=?, unaffected_employees_text=?, "
            "close_evaluation_text=?, ownership_text=?, review_text=?, approval_text=?, "
            "branding_guidance_text=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (
                request.form["entity_name"].strip(),
                request.form.get("current_version", "").strip(),
                request.form.get("purpose_scope_text", "").strip(),
                request.form.get("activation_text", "").strip(),
                request.form.get("information_sharing_text", "").strip(),
                request.form.get("unaffected_employees_text", "").strip(),
                request.form.get("close_evaluation_text", "").strip(),
                request.form.get("ownership_text", "").strip(),
                request.form.get("review_text", "").strip(),
                request.form.get("approval_text", "").strip(),
                request.form.get("branding_guidance_text", "").strip(),
                plan_id,
            ),
        )
        conn.commit()
        flash("Crisis Management Plan updated.", "success")
        return redirect(url_for("crisis_plan_detail", plan_id=plan_id))
    return render_template("crisis_plan_form.html", plan=plan)


@app.route("/crisis-plans/<int:plan_id>/delete", methods=["POST"])
def crisis_plan_delete(plan_id):
    conn = get_db()
    conn.execute("DELETE FROM crisis_plans WHERE id = ?", (plan_id,))
    conn.commit()
    flash("Crisis Management Plan deleted.", "success")
    return redirect(url_for("crisis_plans_list"))


# --- Sub-sections: version history, team contacts, role authority, scenarios, definitions, severity ---

@app.route("/crisis-plans/<int:plan_id>/versions/new", methods=["POST"])
def crisis_version_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_plan_versions (plan_id, revision, revision_date, changed_by, comments) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            plan_id,
            request.form.get("revision", "").strip(),
            request.form.get("revision_date", "").strip(),
            request.form.get("changed_by", "").strip(),
            request.form.get("comments", "").strip(),
        ),
    )
    conn.commit()
    flash("Revision entry added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/contacts/new", methods=["POST"])
def crisis_contact_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_team_contacts (plan_id, name, role, contact_details, responsibility) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            plan_id,
            request.form.get("name", "").strip(),
            request.form.get("role", "").strip(),
            request.form.get("contact_details", "").strip(),
            request.form.get("responsibility", "").strip(),
        ),
    )
    conn.commit()
    flash("Team contact added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/contacts/<int:contact_id>/delete", methods=["POST"])
def crisis_contact_delete(plan_id, contact_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM crisis_team_contacts WHERE id = ? AND plan_id = ?", (contact_id, plan_id)
    )
    conn.commit()
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/roles/new", methods=["POST"])
def crisis_role_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_team_roles (plan_id, role, responsibilities, key_authority) VALUES (?, ?, ?, ?)",
        (
            plan_id,
            request.form.get("role", "").strip(),
            request.form.get("responsibilities", "").strip(),
            request.form.get("key_authority", "").strip(),
        ),
    )
    conn.commit()
    flash("Role added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/roles/<int:role_id>/delete", methods=["POST"])
def crisis_role_delete(plan_id, role_id):
    conn = get_db()
    conn.execute("DELETE FROM crisis_team_roles WHERE id = ? AND plan_id = ?", (role_id, plan_id))
    conn.commit()
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/scenarios/new", methods=["POST"])
def crisis_scenario_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_scenario_actions (plan_id, scenario, initial_actions) VALUES (?, ?, ?)",
        (plan_id, request.form.get("scenario", "").strip(), request.form.get("initial_actions", "").strip()),
    )
    conn.commit()
    flash("Scenario added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/scenarios/<int:scenario_id>/delete", methods=["POST"])
def crisis_scenario_delete(plan_id, scenario_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM crisis_scenario_actions WHERE id = ? AND plan_id = ?", (scenario_id, plan_id)
    )
    conn.commit()
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/definitions/new", methods=["POST"])
def crisis_definition_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_definitions (plan_id, term, definition) VALUES (?, ?, ?)",
        (plan_id, request.form.get("term", "").strip(), request.form.get("definition", "").strip()),
    )
    conn.commit()
    flash("Definition added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/definitions/<int:definition_id>/delete", methods=["POST"])
def crisis_definition_delete(plan_id, definition_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM crisis_definitions WHERE id = ? AND plan_id = ?", (definition_id, plan_id)
    )
    conn.commit()
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/severity/new", methods=["POST"])
def crisis_severity_new(plan_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO crisis_severity_levels (plan_id, p_level, response_posture) VALUES (?, ?, ?)",
        (plan_id, request.form.get("p_level", "").strip(), request.form.get("response_posture", "").strip()),
    )
    conn.commit()
    flash("Severity level added.", "success")
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


@app.route("/crisis-plans/<int:plan_id>/severity/<int:severity_id>/delete", methods=["POST"])
def crisis_severity_delete(plan_id, severity_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM crisis_severity_levels WHERE id = ? AND plan_id = ?", (severity_id, plan_id)
    )
    conn.commit()
    return redirect(url_for("crisis_plan_detail", plan_id=plan_id))


# ---------------------------------------------------------------------------
# Test & Exercise (site-scoped: many exercises per site, over time)
# ---------------------------------------------------------------------------

def _test_exercise_form_to_values(form):
    return (
        form.get("plan_name", "").strip(),
        form.get("test_date", "").strip(),
        form.get("test_facilitator", "").strip(),
        form.get("plan_owner", "").strip(),
        form.get("change_control_no", "").strip(),
        form.get("strategy_details_confirmed", "").strip(),
        form.get("risk_level", "").strip(),
        form.get("method_complexity", "").strip(),
        form.get("method_type", "").strip(),
        form.get("method_description", "").strip(),
        form.get("scenario_notes", "").strip(),
        form.get("planned_strategy_followed", "").strip(),
        form.get("start_time", "").strip(),
        form.get("end_time", "").strip(),
        form.get("rto_met", "").strip(),
        form.get("test_level_achieved", "").strip(),
        form.get("test_successful", "").strip(),
        form.get("lessons_learned_text", "").strip(),
    )


@app.route("/test-exercises")
def test_exercises_list():
    conn = get_db()
    rows = conn.execute(
        "SELECT te.*, s.name AS site_name FROM test_exercises te "
        "JOIN sites s ON s.id = te.site_id ORDER BY te.test_date DESC, CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()
    untested_sites = conn.execute(
        "SELECT s.* FROM sites s WHERE s.id NOT IN (SELECT DISTINCT site_id FROM test_exercises) "
        "ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()
    return render_template("test_exercises_list.html", rows=rows, untested_sites=untested_sites)


@app.route("/sites/<int:site_id>/test-exercises/new", methods=["GET", "POST"])
def test_exercise_new(site_id):
    conn = get_db()
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
    if site is None:
        flash("Site not found.", "error")
        return redirect(url_for("sites_list"))
    if request.method == "POST":
        values = _test_exercise_form_to_values(request.form)
        cur = conn.execute(
            "INSERT INTO test_exercises (site_id, plan_name, test_date, test_facilitator, plan_owner, "
            "change_control_no, strategy_details_confirmed, risk_level, method_complexity, method_type, "
            "method_description, scenario_notes, planned_strategy_followed, start_time, end_time, "
            "rto_met, test_level_achieved, test_successful, lessons_learned_text) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (site_id,) + values,
        )
        conn.commit()
        exercise_id = cur.lastrowid
        flash("Test & Exercise record created. Add attendees and any follow-up actions below.", "success")
        return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))
    return render_template("test_exercise_form.html", site=site, exercise=None)


@app.route("/test-exercises/<int:exercise_id>")
def test_exercise_detail(exercise_id):
    conn = get_db()
    exercise = conn.execute("SELECT * FROM test_exercises WHERE id = ?", (exercise_id,)).fetchone()
    if exercise is None:
        flash("Test & Exercise record not found.", "error")
        return redirect(url_for("test_exercises_list"))
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (exercise["site_id"],)).fetchone()
    attendees = conn.execute(
        "SELECT * FROM test_exercise_attendees WHERE exercise_id = ? ORDER BY id", (exercise_id,)
    ).fetchall()
    actions = conn.execute(
        "SELECT * FROM test_exercise_actions WHERE exercise_id = ? ORDER BY id", (exercise_id,)
    ).fetchall()
    return render_template(
        "test_exercise_detail.html", exercise=exercise, site=site, attendees=attendees, actions=actions
    )


@app.route("/test-exercises/<int:exercise_id>/edit", methods=["GET", "POST"])
def test_exercise_edit(exercise_id):
    conn = get_db()
    exercise = conn.execute("SELECT * FROM test_exercises WHERE id = ?", (exercise_id,)).fetchone()
    if exercise is None:
        flash("Test & Exercise record not found.", "error")
        return redirect(url_for("test_exercises_list"))
    site = conn.execute("SELECT * FROM sites WHERE id = ?", (exercise["site_id"],)).fetchone()
    if request.method == "POST":
        values = _test_exercise_form_to_values(request.form)
        conn.execute(
            "UPDATE test_exercises SET plan_name=?, test_date=?, test_facilitator=?, plan_owner=?, "
            "change_control_no=?, strategy_details_confirmed=?, risk_level=?, method_complexity=?, "
            "method_type=?, method_description=?, scenario_notes=?, planned_strategy_followed=?, "
            "start_time=?, end_time=?, rto_met=?, test_level_achieved=?, test_successful=?, "
            "lessons_learned_text=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            values + (exercise_id,),
        )
        conn.commit()
        flash("Test & Exercise record updated.", "success")
        return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))
    return render_template("test_exercise_form.html", site=site, exercise=exercise)


@app.route("/test-exercises/<int:exercise_id>/delete", methods=["POST"])
def test_exercise_delete(exercise_id):
    conn = get_db()
    exercise = conn.execute("SELECT site_id FROM test_exercises WHERE id = ?", (exercise_id,)).fetchone()
    conn.execute("DELETE FROM test_exercises WHERE id = ?", (exercise_id,))
    conn.commit()
    flash("Test & Exercise record deleted.", "success")
    if exercise:
        return redirect(url_for("site_detail", site_id=exercise["site_id"]))
    return redirect(url_for("test_exercises_list"))


@app.route("/test-exercises/<int:exercise_id>/attendees/new", methods=["POST"])
def test_exercise_attendee_new(exercise_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO test_exercise_attendees (exercise_id, name, division, contact_number) "
        "VALUES (?, ?, ?, ?)",
        (
            exercise_id,
            request.form.get("name", "").strip(),
            request.form.get("division", "").strip(),
            request.form.get("contact_number", "").strip(),
        ),
    )
    conn.commit()
    flash("Attendee added.", "success")
    return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))


@app.route("/test-exercises/<int:exercise_id>/attendees/<int:attendee_id>/delete", methods=["POST"])
def test_exercise_attendee_delete(exercise_id, attendee_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM test_exercise_attendees WHERE id = ? AND exercise_id = ?", (attendee_id, exercise_id)
    )
    conn.commit()
    return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))


@app.route("/test-exercises/<int:exercise_id>/actions/new", methods=["POST"])
def test_exercise_action_new(exercise_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO test_exercise_actions (exercise_id, description, remediate_action, "
        "responsible_person, due_date) VALUES (?, ?, ?, ?, ?)",
        (
            exercise_id,
            request.form.get("description", "").strip(),
            request.form.get("remediate_action", "").strip(),
            request.form.get("responsible_person", "").strip(),
            request.form.get("due_date", "").strip(),
        ),
    )
    conn.commit()
    flash("Action added.", "success")
    return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))


@app.route("/test-exercises/<int:exercise_id>/actions/<int:action_id>/delete", methods=["POST"])
def test_exercise_action_delete(exercise_id, action_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM test_exercise_actions WHERE id = ? AND exercise_id = ?", (action_id, exercise_id)
    )
    conn.commit()
    return redirect(url_for("test_exercise_detail", exercise_id=exercise_id))


# ---------------------------------------------------------------------------
# Incidents (real events - as opposed to site_threats, which is the hypothetical risk register)
# ---------------------------------------------------------------------------

def _incident_form_to_values(form):
    return (
        form.get("title", "").strip(),
        form.get("category", "").strip(),
        form.get("scope", "Site").strip(),
        form.get("severity", "Medium").strip(),
        form.get("status", "Open").strip(),
        form.get("description", "").strip(),
        form.get("crisis_plan_activated", "No").strip(),
        form.get("reported_by", "").strip(),
        form.get("reported_at", "").strip(),
        form.get("resolved_at", "").strip(),
        form.get("lessons_learned", "").strip(),
    )


@app.route("/incidents")
def incidents_list():
    conn = get_db()
    rows = conn.execute("SELECT * FROM incidents ORDER BY reported_at DESC, id DESC").fetchall()
    incidents_view = []
    for i in rows:
        site_names = [
            r["name"] for r in conn.execute(
                "SELECT s.name FROM incident_sites i_s JOIN sites s ON s.id = i_s.site_id "
                "WHERE i_s.incident_id = ? ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END", (i["id"],)
            ).fetchall()
        ]
        incidents_view.append({"incident": i, "site_names": site_names})
    return render_template("incidents_list.html", incidents_view=incidents_view)


@app.route("/incidents/new", methods=["GET", "POST"])
def incident_new():
    conn = get_db()
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    if request.method == "POST":
        values = _incident_form_to_values(request.form)
        cur = conn.execute(
            "INSERT INTO incidents (title, category, scope, severity, status, description, "
            "crisis_plan_activated, reported_by, reported_at, resolved_at, lessons_learned) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        incident_id = cur.lastrowid
        for site_id in request.form.getlist("site_ids"):
            conn.execute(
                "INSERT INTO incident_sites (incident_id, site_id) VALUES (?, ?)", (incident_id, site_id)
            )
        conn.commit()
        flash("Incident logged.", "success")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    return render_template("incident_form.html", incident=None, sites=sites, selected_site_ids=set())


@app.route("/incidents/<int:incident_id>")
def incident_detail(incident_id):
    conn = get_db()
    incident = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    if incident is None:
        flash("Incident not found.", "error")
        return redirect(url_for("incidents_list"))
    sites = conn.execute(
        "SELECT s.* FROM incident_sites i_s JOIN sites s ON s.id = i_s.site_id "
        "WHERE i_s.incident_id = ? ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END", (incident_id,)
    ).fetchall()
    updates = conn.execute(
        "SELECT * FROM incident_updates WHERE incident_id = ? ORDER BY id", (incident_id,)
    ).fetchall()
    return render_template("incident_detail.html", incident=incident, sites=sites, updates=updates)


@app.route("/incidents/<int:incident_id>/edit", methods=["GET", "POST"])
def incident_edit(incident_id):
    conn = get_db()
    incident = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    if incident is None:
        flash("Incident not found.", "error")
        return redirect(url_for("incidents_list"))
    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    if request.method == "POST":
        values = _incident_form_to_values(request.form)
        conn.execute(
            "UPDATE incidents SET title=?, category=?, scope=?, severity=?, status=?, description=?, "
            "crisis_plan_activated=?, reported_by=?, reported_at=?, resolved_at=?, lessons_learned=?, "
            "updated_at=CURRENT_TIMESTAMP WHERE id=?",
            values + (incident_id,),
        )
        conn.execute("DELETE FROM incident_sites WHERE incident_id = ?", (incident_id,))
        for site_id in request.form.getlist("site_ids"):
            conn.execute(
                "INSERT INTO incident_sites (incident_id, site_id) VALUES (?, ?)", (incident_id, site_id)
            )
        conn.commit()
        flash("Incident updated.", "success")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    selected_site_ids = {
        r["site_id"] for r in conn.execute(
            "SELECT site_id FROM incident_sites WHERE incident_id = ?", (incident_id,)
        ).fetchall()
    }
    return render_template(
        "incident_form.html", incident=incident, sites=sites, selected_site_ids=selected_site_ids
    )


@app.route("/incidents/<int:incident_id>/delete", methods=["POST"])
def incident_delete(incident_id):
    conn = get_db()
    conn.execute("DELETE FROM incidents WHERE id = ?", (incident_id,))
    conn.commit()
    flash("Incident deleted.", "success")
    return redirect(url_for("incidents_list"))


@app.route("/incidents/<int:incident_id>/updates/new", methods=["POST"])
def incident_update_new(incident_id):
    conn = get_db()
    conn.execute(
        "INSERT INTO incident_updates (incident_id, update_time, update_text, logged_by) "
        "VALUES (?, ?, ?, ?)",
        (
            incident_id,
            request.form.get("update_time", "").strip(),
            request.form.get("update_text", "").strip(),
            request.form.get("logged_by", "").strip(),
        ),
    )
    conn.commit()
    flash("Update added.", "success")
    return redirect(url_for("incident_detail", incident_id=incident_id))


@app.route("/incidents/<int:incident_id>/updates/<int:update_id>/delete", methods=["POST"])
def incident_update_delete(incident_id, update_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM incident_updates WHERE id = ? AND incident_id = ?", (update_id, incident_id)
    )
    conn.commit()
    return redirect(url_for("incident_detail", incident_id=incident_id))


# ---------------------------------------------------------------------------
# Governance & Assurance
# ---------------------------------------------------------------------------

# Local reference copy kept alongside the other imported source documents in the AI_Tool
# folder (see import_existing.py's BASE_DIR). This is ISO/DIS 22301:2019, the draft circulated
# for committee comment/vote, not the final published ISO 22301:2019 standard - see governance.html
# for the caveat shown to users.
ISO_22301_FILE_PATH = Path(__file__).parent.parent / "ISO_DIS_22301.pdf"


@app.route("/governance")
def governance_home():
    return render_template("governance.html")


@app.route("/governance/iso-22301")
def iso_22301_standard():
    if not ISO_22301_FILE_PATH.exists():
        flash("ISO 22301 reference file not found.", "error")
        return redirect(url_for("governance_home"))
    return send_file(ISO_22301_FILE_PATH)


# ---------------------------------------------------------------------------
# Reporting (Monthly Report: a point-in-time snapshot across every module)
# ---------------------------------------------------------------------------


@app.route("/reports")
def reports_home():
    today = date.today()
    return redirect(url_for("monthly_report", year=today.year, month=today.month))


@app.route("/reports/monthly/<int:year>/<int:month>")
def monthly_report(year, month):
    if month < 1 or month > 12:
        flash("Invalid month.", "error")
        today = date.today()
        return redirect(url_for("monthly_report", year=today.year, month=today.month))

    conn = get_db()

    sites = conn.execute("SELECT * FROM sites ORDER BY CASE name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END").fetchall()
    site_summaries = []
    for site in sites:
        threats = conn.execute("SELECT * FROM site_threats WHERE site_id = ?", (site["id"],)).fetchall()
        avg, scores, rating, action = db.site_overall_rating(threats)
        site_summaries.append({"site": site, "rating": rating, "avg": avg, "threat_count": len(threats)})

    bcp_rows = conn.execute(
        "SELECT s.id AS site_id, s.name AS site_name, bc.id AS bcp_id, bc.current_version, "
        "bc.plan_owner, bc.updated_at FROM sites s LEFT JOIN bcps bc ON bc.site_id = s.id ORDER BY CASE s.name WHEN 'Durban' THEN 1 WHEN 'Cape Town' THEN 2 WHEN 'Pretoria' THEN 3 WHEN 'Isle of Man' THEN 4 WHEN 'Richmond' THEN 5 ELSE 6 END"
    ).fetchall()

    bia_rows = conn.execute(
        "SELECT b.*, "
        "(SELECT COUNT(*) FROM bia_processes p WHERE p.bia_id = b.id) AS process_count, "
        "(SELECT COUNT(*) FROM bia_processes p WHERE p.bia_id = b.id AND (p.rto IS NULL OR p.rto = '')) "
        "AS missing_rto_count "
        "FROM bias b ORDER BY entity_name"
    ).fetchall()

    crisis_plan_rows = conn.execute(
        "SELECT cp.*, "
        "(SELECT v.revision || ' - ' || v.revision_date FROM crisis_plan_versions v "
        " WHERE v.plan_id = cp.id ORDER BY v.id DESC LIMIT 1) AS latest_revision "
        "FROM crisis_plans cp ORDER BY entity_name"
    ).fetchall()

    exercise_rows = conn.execute(
        "SELECT te.*, s.name AS site_name FROM test_exercises te "
        "JOIN sites s ON s.id = te.site_id ORDER BY te.id DESC"
    ).fetchall()

    action_rows = conn.execute(
        "SELECT a.*, te.test_date, te.plan_name, s.name AS site_name "
        "FROM test_exercise_actions a "
        "JOIN test_exercises te ON te.id = a.exercise_id "
        "JOIN sites s ON s.id = te.site_id "
        "ORDER BY a.id DESC"
    ).fetchall()


    high_critical_count = len([s for s in site_summaries if s["rating"] in ("High", "Critical")])
    bcp_missing_count = len([r for r in bcp_rows if not r["bcp_id"]])

    prev_month, prev_year = (12, year - 1) if month == 1 else (month - 1, year)
    next_month, next_year = (1, year + 1) if month == 12 else (month + 1, year)

    return render_template(
        "monthly_report.html",
        month_name=calendar.month_name[month],
        year=year,
        generated_at=date.today(),
        prev_year=prev_year, prev_month=prev_month,
        next_year=next_year, next_month=next_month,
        site_summaries=site_summaries,
        high_critical_count=high_critical_count,
        bcp_rows=bcp_rows,
        bcp_missing_count=bcp_missing_count,
        bia_rows=bia_rows,
        crisis_plan_rows=crisis_plan_rows,
        exercise_rows=exercise_rows,
        action_rows=action_rows,
    )


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port, debug=debug)
