"""
One-off seed script: imports the existing "BIA Cape Town.xlsx" (a site risk
assessment) and "Sample_2_BIA.xlsx" (a process-based BIA) from the parent
AI_Tool folder into the local bcm_tool database.

Run once after first setting up the app:
    python import_existing.py

Safe to re-run: skips a source file if a record with the same name already
exists in the database.
"""

import difflib
import re
from datetime import datetime
from pathlib import Path

import docx
import openpyxl

import db

BASE_DIR = Path(__file__).parent.parent  # AI_Tool folder
SITE_RISK_FILE = BASE_DIR / "BIA Cape Town.xlsx"
PROCESS_BIA_FILE = BASE_DIR / "Sample_2_BIA.xlsx"
BCP_FILE = BASE_DIR / "Derivco_BCP_Cape Town.docx"
CRISIS_PLAN_FILE = BASE_DIR / "Derivco Crisis Management Plan_v2.0.docx"
DURBAN_BCP_FILE = BASE_DIR / "Derivco_BCP_Durban.docx"
DURBAN_TEST_EXERCISE_FILE = BASE_DIR / "Derivco_Test and Exercise Report_Durban.docx"
CAPE_TOWN_TEST_EXERCISE_FILE = BASE_DIR / "Derivco_Test and Exercise Report Cape Town.docx"
PRETORIA_TEST_EXERCISE_FILE = BASE_DIR / "Derivco_Test and Exercise Report Pretoria.docx"
RICHMOND_TEST_EXERCISE_FILE = BASE_DIR / "Derivco_Test and Exercise Report Richmond.docx"
PRETORIA_BIA_FILE = BASE_DIR / "BIA Pretoria.xlsx"
IOM_BIA_FILE = BASE_DIR / "BIA_IOM.xlsx"
RICHMOND_BIA_FILE = BASE_DIR / "BIA_Richmond.xlsx"
PRETORIA_BCP_FILE = BASE_DIR / "Derivco_BCP_PTA.docx"
IOM_BCP_FILE = BASE_DIR / "Derivco_BCP_IOM.docx"
RICHMOND_BCP_FILE = BASE_DIR / "Derivco_BCP_Richmond.docx"


def _clean(value):
    if value is None:
        return ""
    text = str(value).replace("\xa0", "").strip()
    return text


def _date_str(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return _clean(value)


def _prose_date_to_iso(text):
    """
    Converts a prose date such as "3rd November 2026" to "2026-11-03", the format the
    test_exercises table holds. Anything that doesn't parse is returned unchanged.
    """
    cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", text.strip(), flags=re.IGNORECASE)
    try:
        return datetime.strptime(cleaned, "%d %B %Y").strftime("%Y-%m-%d")
    except ValueError:
        return text


def parse_likelihood(label):
    match = re.match(r"\s*(\d)", str(label or ""))
    return int(match.group(1)) if match else 3


def import_site_risk_assessment(conn):
    if not SITE_RISK_FILE.exists():
        print(f"Skipping site risk import - file not found: {SITE_RISK_FILE}")
        return

    existing = conn.execute("SELECT id FROM sites WHERE name = ?", ("Cape Town",)).fetchone()
    if existing:
        print("Cape Town site already imported - skipping.")
        return

    wb = openpyxl.load_workbook(SITE_RISK_FILE, data_only=True)
    details = wb["Details"]

    address = _clean(details["E3"].value)
    is_production = _clean(details["E5"].value) or "No"
    assessment_date = _date_str(details["E7"].value)
    completed_by = _clean(details["E9"].value)
    participants = _clean(details["E11"].value)
    key_site_functions = _clean(details["E13"].value)

    cur = conn.execute(
        "INSERT INTO sites (name, address, is_production_site, assessment_date, completed_by, "
        "participants, key_site_functions) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("Cape Town", address, is_production, assessment_date, completed_by, participants, key_site_functions),
    )
    site_id = cur.lastrowid

    threats_ws = wb["Threats and Impacts"]
    recovery_ws = wb["Recovery Strategy"]
    threat_rows = list(threats_ws.iter_rows(min_row=3, max_row=12))
    recovery_rows = list(recovery_ws.iter_rows(min_row=3, max_row=12))

    for t_row, r_row in zip(threat_rows, recovery_rows):
        category = _clean(t_row[0].value)
        description = _clean(t_row[1].value)
        if not category and not description:
            continue
        likelihood_score = parse_likelihood(t_row[2].value)
        impact_operational = int(t_row[3].value or 1)
        impact_regulatory = int(t_row[4].value or 1)
        impact_financial = int(t_row[5].value or 1)
        impact_reputational = int(t_row[6].value or 1)
        impact_people = int(t_row[7].value or 1)

        rto = _clean(r_row[1].value)
        recovery_strategy = _clean(r_row[2].value)
        assumptions_dependencies = _clean(r_row[3].value)
        internal_stakeholders = _clean(r_row[4].value)
        external_stakeholders = _clean(r_row[5].value)

        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, rto, recovery_strategy, assumptions_dependencies, internal_stakeholders, "
            "external_stakeholders) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id, category, description, likelihood_score,
                impact_operational, impact_regulatory, impact_financial, impact_reputational,
                impact_people, rto, recovery_strategy, assumptions_dependencies,
                internal_stakeholders, external_stakeholders,
            ),
        )

    notes_ws = wb["Notes"]
    for row in notes_ws.iter_rows(min_row=1):
        area = _clean(row[0].value)
        note = _clean(row[1].value) if len(row) > 1 else ""
        if area:
            conn.execute("INSERT INTO site_notes (site_id, area, note) VALUES (?, ?, ?)", (site_id, area, note))

    makeup_ws = wb["CPT Office MakeUp"]
    total_headcount = None
    for row in makeup_ws.iter_rows(min_row=3):
        label = _clean(row[0].value)
        count_val = row[1].value if len(row) > 1 else None
        if not label or count_val is None:
            continue
        if label == "Grand Total":
            total_headcount = int(count_val)
            continue
        conn.execute(
            "INSERT INTO site_roles (site_id, department, role, headcount) VALUES (?, NULL, ?, ?)",
            (site_id, label, int(count_val)),
        )

    if total_headcount:
        conn.execute("UPDATE sites SET total_headcount = ? WHERE id = ?", (total_headcount, site_id))

    conn.commit()
    print(f"Imported Cape Town site risk assessment (site_id={site_id}).")


def import_process_bia(conn):
    if not PROCESS_BIA_FILE.exists():
        print(f"Skipping BIA import - file not found: {PROCESS_BIA_FILE}")
        return

    wb = openpyxl.load_workbook(PROCESS_BIA_FILE, data_only=True)
    cover = wb["Cover"]
    title_line = _clean(cover["B3"].value)
    parts = [p.strip() for p in title_line.split("|")]
    entity_name = parts[0] if parts else "Imported BIA"
    template_version = next((p.replace("Template", "").strip() for p in parts if "Template" in p), "")
    confidentiality = parts[-1] if parts else "CONFIDENTIAL"

    existing = conn.execute(
        "SELECT id FROM bias WHERE source_file = ?", (PROCESS_BIA_FILE.name,)
    ).fetchone()
    if existing:
        print(f"{PROCESS_BIA_FILE.name} already imported (as '{entity_name}' or since renamed) - skipping.")
        return

    cur = conn.execute(
        "INSERT INTO bias (entity_name, template_version, confidentiality, source_file) VALUES (?, ?, ?, ?)",
        (entity_name, template_version, confidentiality, PROCESS_BIA_FILE.name),
    )
    bia_id = cur.lastrowid

    for row in cover.iter_rows(min_row=7, max_row=20):
        name = _clean(row[1].value)  # column B
        if not name:
            continue
        role = _clean(row[2].value)
        department = _clean(row[3].value)
        review_date = _date_str(row[4].value)
        conn.execute(
            "INSERT INTO bia_stakeholders (bia_id, name, role, department, review_date) VALUES (?, ?, ?, ?, ?)",
            (bia_id, name, role, department, review_date),
        )

    for row in cover.iter_rows(min_row=7, max_row=20):
        version = row[7].value if len(row) > 7 else None  # column H
        if version is None:
            continue
        version_date = _date_str(row[8].value)
        changed_by = _clean(row[9].value)
        comments = _clean(row[10].value)
        conn.execute(
            "INSERT INTO bia_versions (bia_id, version, version_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bia_id, str(version), version_date, changed_by, comments),
        )

    core_ws = wb["Latest"]
    details_ws = wb["Latest Supporting Details"]
    core_rows = list(core_ws.iter_rows(min_row=3))
    detail_rows = list(details_ws.iter_rows(min_row=3))

    for core_row, detail_row in zip(core_rows, detail_rows):
        business_unit = _clean(core_row[0].value)
        process_name = _clean(core_row[1].value)
        if not business_unit and not process_name:
            continue
        process_owner = _clean(core_row[2].value)
        rto = _clean(core_row[3].value)
        rpo = _clean(core_row[4].value)
        mtpd = _clean(core_row[5].value)
        recovery_strategy_summary = _clean(core_row[6].value)

        internal_dependencies = _clean(detail_row[2].value) if len(detail_row) > 2 else ""
        external_dependencies = _clean(detail_row[3].value) if len(detail_row) > 3 else ""
        critical_time_frames = _clean(detail_row[4].value) if len(detail_row) > 4 else ""
        critical_systems = _clean(detail_row[5].value) if len(detail_row) > 5 else ""
        system_owners = _clean(detail_row[6].value) if len(detail_row) > 6 else ""
        wfh_capability = _clean(detail_row[7].value) if len(detail_row) > 7 else ""

        conn.execute(
            "INSERT INTO bia_processes (bia_id, business_unit, process_name, process_owner, rto, rpo, "
            "mtpd, recovery_strategy_summary, internal_dependencies, external_dependencies, "
            "critical_time_frames, critical_systems, system_owners, wfh_capability) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                bia_id, business_unit, process_name, process_owner, rto, rpo, mtpd,
                recovery_strategy_summary, internal_dependencies, external_dependencies,
                critical_time_frames, critical_systems, system_owners, wfh_capability,
            ),
        )
        for raw in critical_systems.replace("\n", ",").split(","):
            name = raw.strip()
            if name:
                conn.execute("INSERT OR IGNORE INTO systems_master (name) VALUES (?)", (name,))

    if "Systems" in wb.sheetnames:
        systems_ws = wb["Systems"]
        for row in systems_ws.iter_rows(min_row=2):
            name = _clean(row[0].value)
            if name:
                conn.execute("INSERT OR IGNORE INTO systems_master (name) VALUES (?)", (name,))

    conn.commit()
    print(f"Imported {entity_name} process BIA (bia_id={bia_id}), {len(core_rows)} process rows scanned.")


def _normalize(text):
    text = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())
    return " ".join(text.split())


def _best_threat_match(threats, incident_text):
    """
    Matches against category + description combined, not description alone: some sites (e.g.
    Richmond) have threats whose combined "Category: Description" source text has no natural
    split point (e.g. bare "Violent Crime"), leaving description empty - matching against an
    empty string always scores 0 in SequenceMatcher, which both produces false "unmatched"
    results and, worse, can cause a different row to falsely win the argmax and get overwritten
    with the wrong row's data. Combining category+description avoids relying on description alone
    being populated, and only improves matching where both are already populated (e.g. Cape Town).
    """
    norm_incident = _normalize(incident_text)
    best, best_score = None, 0.0
    for t in threats:
        combined = f"{t['category']} {t['description']}"
        score = difflib.SequenceMatcher(None, _normalize(combined), norm_incident).ratio()
        if score > best_score:
            best, best_score = t, score
    return best, best_score


def _section_text(paragraphs, heading_text):
    """Collects Normal-style paragraph text between a Heading matching heading_text and the next Heading."""
    collecting = False
    parts = []
    for p in paragraphs:
        is_heading = p.style.name.startswith("Heading")
        if is_heading:
            if collecting:
                break
            if p.text.strip() == heading_text:
                collecting = True
            continue
        if collecting and p.text.strip():
            parts.append(p.text.strip())
    return parts


def import_bcp(conn):
    if not BCP_FILE.exists():
        print(f"Skipping BCP import - file not found: {BCP_FILE}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", ("Cape Town",)).fetchone()
    if site is None:
        print("Cannot import BCP - Cape Town site not found. Run the site risk import first.")
        return
    site_id = site["id"]

    existing = conn.execute("SELECT id FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        print("Cape Town BCP already imported - skipping.")
        return

    wb = docx.Document(BCP_FILE)
    tables = wb.tables

    scope_lines = [line for line in _section_text(wb.paragraphs, "Scope") if not line.startswith("Note:")]
    note_lines = [line for line in _section_text(wb.paragraphs, "Scope") if line.startswith("Note:")]
    scope_text = "\n\n".join(scope_lines)
    communication_channel = note_lines[0][len("Note:"):].strip() if note_lines else ""
    review_approval_text = "\n\n".join(_section_text(wb.paragraphs, "Review and Approval"))

    version_rows = [[c.text.strip() for c in r.cells] for r in tables[0].rows[1:]]
    current_version = version_rows[-1][0] if version_rows else ""

    cur = conn.execute(
        "INSERT INTO bcps (site_id, scope_text, communication_channel, review_approval_text, "
        "current_version) VALUES (?, ?, ?, ?, ?)",
        (site_id, scope_text, communication_channel, review_approval_text, current_version),
    )
    bcp_id = cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, revision, revision_date, changed_by, comments),
        )

    contact_rows = [[c.text.strip() for c in r.cells] for r in tables[1].rows[2:]]
    plan_owner, alternate_owner = "", ""
    for team_member, role, contact_details in contact_rows:
        conn.execute(
            "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
            (bcp_id, team_member, role, contact_details),
        )
        if "plan owner" in role.lower() and not plan_owner:
            plan_owner = team_member
        if "alternate" in role.lower() and not alternate_owner:
            alternate_owner = team_member
    conn.execute(
        "UPDATE bcps SET plan_owner = ?, alternate_owner = ? WHERE id = ?",
        (plan_owner, alternate_owner, bcp_id),
    )

    for department, functions_text in [[c.text.strip() for c in r.cells] for r in tables[2].rows[1:]]:
        conn.execute(
            "INSERT INTO bcp_site_functions (bcp_id, department, functions_text) VALUES (?, ?, ?)",
            (bcp_id, department, functions_text),
        )

    for i, row in enumerate(tables[3].rows[1:]):
        step_label, task_description, who = [c.text.strip() for c in row.cells]
        conn.execute(
            "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, step_label, task_description, who, i),
        )

    threats = conn.execute(
        "SELECT id, category, description FROM site_threats WHERE site_id = ?", (site_id,)
    ).fetchall()
    unmatched = []
    for row in tables[4].rows[1:]:
        cells = [c.text.strip() for c in row.cells]
        incident_text, actions_text = cells[1], cells[5]
        match, score = _best_threat_match(threats, incident_text)
        if match and score > 0.3:
            conn.execute("UPDATE site_threats SET actions = ? WHERE id = ?", (actions_text, match["id"]))
        else:
            unmatched.append(incident_text)
    if unmatched:
        print(f"Warning: could not match {len(unmatched)} Recovery Solutions row(s) to the risk register: "
              f"{unmatched}")

    for vendor, service_type, contact_person, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[5].rows[1:]
    ]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Supplier', ?, ?, ?, ?)",
            (bcp_id, vendor, service_type, contact_person, contact_details),
        )

    for vendor, contact_details in [[c.text.strip() for c in r.cells] for r in tables[6].rows[2:]]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Emergency Service', ?, 'Emergency Services', '', ?)",
            (bcp_id, vendor, contact_details),
        )

    for abbreviation, meaning in [[c.text.strip() for c in r.cells] for r in tables[8].rows]:
        conn.execute(
            "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
            (bcp_id, abbreviation, meaning),
        )

    conn.commit()
    print(f"Imported Cape Town BCP (bcp_id={bcp_id}).")


def _split_ownership_review_approval(paragraphs):
    lines = _section_text(paragraphs, "Ownership, Review & Approval")
    buckets = {"Ownership": [], "Review": [], "Approval": []}
    current = None
    for line in lines:
        if line in buckets:
            current = line
            continue
        if current:
            buckets[current].append(line)
    return (
        "\n\n".join(buckets["Ownership"]),
        "\n\n".join(buckets["Review"]),
        "\n\n".join(buckets["Approval"]),
    )


def _slash_date_to_iso(text):
    """'15/05/2026' -> '2026-05-15'. Anything unparseable is returned unchanged."""
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return text


def _crisis_tables(tables):
    """Identify the Crisis Plan tables by their header row rather than position - the v2.0 layout
    dropped the roles table and added a merged title row above the team table's header."""
    found = {}
    for t in tables:
        headers = []
        for r in t.rows[:2]:
            headers = [c.text.strip().lower() for c in r.cells]
            if headers and headers[0] in ("revision", "name", "scenario", "term", "p-level", "role"):
                break
        first = headers[0] if headers else ""
        key = {"revision": "versions", "name": "team", "scenario": "scenarios", "term": "definitions",
               "p-level": "severity", "role": "roles"}.get(first)
        if key and key not in found:
            found[key] = t
    return found


def _crisis_rows(table, skip=1):
    """Cell texts per data row; the header (plus a merged title row, if any) is skipped."""
    rows = [[c.text.strip() for c in r.cells] for r in table.rows]
    header_at = next((i for i, r in enumerate(rows[:2]) if r[0] in
                      ("Revision", "Name", "Scenario", "Term", "P-Level", "Role")), 0)
    return [r for r in rows[header_at + 1:] if any(r)]


_LEADER_SUFFIX = re.compile(r"\s*[-\u2013]\s*Crisis Management Team Leader\s*$")


def _team_rows(table):
    """(name, role, contact_details) per CMT member, tolerating a 3- or 4-column layout."""
    out = []
    for r in _crisis_rows(table):
        name = _LEADER_SUFFIX.sub("", r[0].replace("\xa0", " ")).strip()
        out.append((name, r[1], r[2]))
    return out


def import_crisis_plan(conn):
    """First run: full import. Later runs: sync only what the Word document owns (version history,
    CMT roster, any new scenarios/definitions). Text sections and roles are edited in the tool and
    are left untouched so those edits are not overwritten."""
    if not CRISIS_PLAN_FILE.exists():
        print(f"Skipping Crisis Management Plan import - file not found: {CRISIS_PLAN_FILE}")
        return

    wb = docx.Document(CRISIS_PLAN_FILE)
    tb = _crisis_tables(wb.tables)

    title = next((p.text.strip() for p in wb.paragraphs if p.style.name == "Heading 1"), "")
    entity_name = title.replace("Crisis Management Plan", "").strip() or "Derivco Holdings Ltd."

    version_rows = [
        [r[0], _slash_date_to_iso(r[1]), r[2], r[3]] for r in _crisis_rows(tb["versions"]) if r[0]
    ]
    current_version = version_rows[-1][0] if version_rows else ""

    existing = conn.execute("SELECT id FROM crisis_plans WHERE entity_name = ?", (entity_name,)).fetchone()
    if existing:
        _sync_crisis_plan(conn, existing["id"], tb, version_rows, current_version)
        print(f"{entity_name} Crisis Management Plan already imported - synced version history and roster.")
        return

    purpose_scope_text = "\n\n".join(_section_text(wb.paragraphs, "Purpose, Scope & Objectives"))
    activation_text = "\n\n".join(
        _section_text(wb.paragraphs, "Who Can Activate the Plan & CMT Priorities")
    )
    information_sharing_text = "\n\n".join(_section_text(wb.paragraphs, "Information Sharing & Coordination"))
    unaffected_employees_text = "\n\n".join(
        _section_text(wb.paragraphs, "Initial Actions for All Unaffected Employees")
    )
    close_evaluation_text = "\n\n".join(
        _section_text(wb.paragraphs, "Crisis Event Close & Post Event Evaluation")
    )
    ownership_text, review_text, approval_text = _split_ownership_review_approval(wb.paragraphs)
    branding_guidance_text = "\n\n".join(
        _section_text(wb.paragraphs, "Appendix D \u2013 Branding & Communications Guidance")
    )

    cur = conn.execute(
        "INSERT INTO crisis_plans (entity_name, current_version, purpose_scope_text, activation_text, "
        "information_sharing_text, unaffected_employees_text, close_evaluation_text, ownership_text, "
        "review_text, approval_text, branding_guidance_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            entity_name, current_version, purpose_scope_text, activation_text, information_sharing_text,
            unaffected_employees_text, close_evaluation_text, ownership_text, review_text, approval_text,
            branding_guidance_text,
        ),
    )
    plan_id = cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO crisis_plan_versions (plan_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (plan_id, revision, revision_date, changed_by, comments),
        )

    for name, role, contact_details in _team_rows(tb["team"]):
        conn.execute(
            "INSERT INTO crisis_team_contacts (plan_id, name, role, contact_details, responsibility) "
            "VALUES (?, ?, ?, ?, '')",
            (plan_id, name, role, contact_details),
        )

    if "roles" in tb:
        for role, responsibilities, key_authority in _crisis_rows(tb["roles"]):
            conn.execute(
                "INSERT INTO crisis_team_roles (plan_id, role, responsibilities, key_authority) "
                "VALUES (?, ?, ?, ?)",
                (plan_id, role, responsibilities, key_authority),
            )

    _insert_missing_scenarios_and_definitions(conn, plan_id, tb)

    for i, (p_level, response_posture) in enumerate(_crisis_rows(tb["severity"])):
        conn.execute(
            "INSERT INTO crisis_severity_levels (plan_id, p_level, response_posture, sort_order) "
            "VALUES (?, ?, ?, ?)",
            (plan_id, p_level, response_posture, i),
        )

    conn.commit()
    print(f"Imported {entity_name} Crisis Management Plan (plan_id={plan_id}).")


def _insert_missing_scenarios_and_definitions(conn, plan_id, tb):
    have = {r[0] for r in conn.execute("SELECT scenario FROM crisis_scenario_actions WHERE plan_id = ?", (plan_id,))}
    next_order = conn.execute(
        "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM crisis_scenario_actions WHERE plan_id = ?", (plan_id,)
    ).fetchone()[0]
    for scenario, initial_actions in _crisis_rows(tb["scenarios"]):
        if scenario not in have:
            conn.execute(
                "INSERT INTO crisis_scenario_actions (plan_id, scenario, initial_actions, sort_order) "
                "VALUES (?, ?, ?, ?)", (plan_id, scenario, initial_actions, next_order))
            next_order += 1
    have = {r[0] for r in conn.execute("SELECT term FROM crisis_definitions WHERE plan_id = ?", (plan_id,))}
    for term, definition in _crisis_rows(tb["definitions"]):
        if term not in have:
            conn.execute("INSERT INTO crisis_definitions (plan_id, term, definition) VALUES (?, ?, ?)",
                         (plan_id, term, definition))


def _sync_crisis_plan(conn, plan_id, tb, version_rows, current_version):
    conn.execute("UPDATE crisis_plans SET current_version = ? WHERE id = ?", (current_version, plan_id))
    conn.execute("DELETE FROM crisis_plan_versions WHERE plan_id = ?", (plan_id,))
    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO crisis_plan_versions (plan_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)", (plan_id, revision, revision_date, changed_by, comments))
    roster = _team_rows(tb["team"])
    for name, role, contact_details in roster:
        # Update by name so any responsibility text entered in the tool is preserved.
        cur = conn.execute(
            "UPDATE crisis_team_contacts SET role = ?, contact_details = ? WHERE plan_id = ? AND name = ?",
            (role, contact_details, plan_id, name))
        if cur.rowcount == 0:
            conn.execute(
                "INSERT INTO crisis_team_contacts (plan_id, name, role, contact_details, responsibility) "
                "VALUES (?, ?, ?, ?, '')", (plan_id, name, role, contact_details))
    names = [n for n, _, _ in roster]
    stale = [r[0] for r in conn.execute("SELECT name FROM crisis_team_contacts WHERE plan_id = ?", (plan_id,))
             if r[0] not in names]
    if stale:
        print(f"Warning: CMT members in the tool but not in the document (left in place): {stale}")
    _insert_missing_scenarios_and_definitions(conn, plan_id, tb)
    conn.commit()


def import_durban_bcp(conn):
    """
    Durban has no separate BIA-style spreadsheet (unlike Cape Town) - the BCP docx is the only
    source, so this also creates the Durban site and its threat register, not just the BCP.
    """
    if not DURBAN_BCP_FILE.exists():
        print(f"Skipping Durban BCP import - file not found: {DURBAN_BCP_FILE}")
        return

    existing = conn.execute("SELECT id FROM sites WHERE name = ?", ("Durban",)).fetchone()
    if existing:
        print("Durban site already imported - skipping.")
        return

    wb = docx.Document(DURBAN_BCP_FILE)
    tables = wb.tables

    version_rows = [
        [c.text.strip() for c in r.cells] for r in tables[0].rows[1:] if r.cells[0].text.strip()
    ]
    current_version = version_rows[-1][0] if version_rows else ""
    latest_date = version_rows[-1][1] if version_rows else ""
    latest_changed_by = version_rows[-1][2] if version_rows else ""

    site_cur = conn.execute(
        "INSERT INTO sites (name, address, is_production_site, assessment_date, completed_by) "
        "VALUES (?, ?, ?, ?, ?)",
        ("Durban", "Forest Park 1 & Forest Park 2 (FP1 & FP2), Durban", "No", latest_date, latest_changed_by),
    )
    site_id = site_cur.lastrowid

    for i, row in enumerate(tables[6].rows[1:]):
        incident_type, likelihood, impact, rating = [c.text.strip() for c in row.cells]
        likelihood_score = int(likelihood)
        impact_score = int(impact)
        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, assumptions_dependencies, sort_order) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id, incident_type, incident_type, likelihood_score,
                impact_score, impact_score, impact_score, impact_score, impact_score,
                "Impact imported as a single aggregate figure from the Durban BCP threat analysis "
                "table (not broken down by the 5 standard categories).",
                i,
            ),
        )

    scope_text = "\n\n".join(_section_text(wb.paragraphs, "Scope"))
    review_approval_text = "\n\n".join(_section_text(wb.paragraphs, "Review and Approval"))
    comm_channel_raw = tables[1].rows[0].cells[0].text.strip()
    communication_channel = re.sub(r"^Communication Channel:\s*", "", comm_channel_raw)

    bcp_cur = conn.execute(
        "INSERT INTO bcps (site_id, scope_text, communication_channel, review_approval_text, "
        "current_version) VALUES (?, ?, ?, ?, ?)",
        (site_id, scope_text, communication_channel, review_approval_text, current_version),
    )
    bcp_id = bcp_cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, revision, revision_date, changed_by, comments),
        )

    steps, order = {}, []
    for row in tables[1].rows[1:]:
        label, left, right = [c.text.strip() for c in row.cells]
        if label not in steps:
            steps[label] = {"left": [], "right": []}
            order.append(label)
        steps[label]["left"].append(left)
        steps[label]["right"].append(right)
    for i, label in enumerate(order):
        conn.execute(
            "INSERT INTO bcp_pocket_guide_steps (bcp_id, step_label, left_text, right_text, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, label, "\n\n".join(steps[label]["left"]), "\n\n".join(steps[label]["right"]), i),
        )

    plan_owner, alternate_owner = "", ""
    for team_member, role, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[2].rows[2:]
    ]:
        conn.execute(
            "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
            (bcp_id, team_member, role, contact_details),
        )
        role_lower = role.lower()
        if "alternate" in role_lower and not alternate_owner:
            alternate_owner = team_member
        elif ("team leader" in role_lower or "plan owner" in role_lower) and not plan_owner:
            plan_owner = team_member
    conn.execute(
        "UPDATE bcps SET plan_owner = ?, alternate_owner = ? WHERE id = ?",
        (plan_owner, alternate_owner, bcp_id),
    )

    for vendor, role, contact_details in [[c.text.strip() for c in r.cells] for r in tables[3].rows[2:]]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Emergency Service', ?, ?, '', ?)",
            (bcp_id, vendor, role, contact_details),
        )

    for i, row in enumerate(tables[4].rows[1:]):
        step_label, task_description, who = [c.text.strip() for c in row.cells]
        conn.execute(
            "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, step_label, task_description, who, i),
        )

    for vendor, service_type, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[5].rows[1:]
    ]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Supplier', ?, ?, '', ?)",
            (bcp_id, vendor, service_type, contact_details),
        )

    for abbreviation, meaning in [[c.text.strip() for c in r.cells] for r in tables[7].rows[1:]]:
        conn.execute(
            "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
            (bcp_id, abbreviation, meaning),
        )

    conn.commit()
    print(f"Imported Durban site + BCP (site_id={site_id}, bcp_id={bcp_id}).")


def _merge_groups(row):
    """
    Collapses a table row into one text value per real (possibly horizontally-merged) cell.
    python-docx repeats the same underlying cell for every column a merge spans, so comparing
    each cell to its immediate predecessor (holding live references, not id()) correctly detects
    merges without the false positives id() reuse can cause after garbage collection.
    """
    cells = list(row.cells)
    groups = []
    last_tc = None
    for c in cells:
        if last_tc is not None and c._tc is last_tc:
            continue
        groups.append(c.text.strip())
        last_tc = c._tc
    return groups


def _checked_option(groups, start_index):
    """From a flattened [option, marker, option, marker, ...] tail, returns the option whose marker is non-empty."""
    i = start_index
    while i + 1 < len(groups):
        if groups[i + 1]:
            return groups[i]
        i += 2
    return ""


def _split_category_description(text):
    """
    BIA Pretoria.xlsx combines category and description into one cell (unlike BIA Cape Town.xlsx,
    which has them in separate columns) - e.g. "Utility Failure: Connectivity -No internet access"
    or "Political - \nPolitical instability or civil unrest". Splits on the first colon if present,
    else the first newline, else treats the whole string as the category.
    """
    text = (text or "").strip()
    if ":" in text:
        category, _, description = text.partition(":")
    elif "\n" in text:
        category, _, description = text.partition("\n")
    else:
        category, description = text, ""
    category = category.strip().rstrip("-:").strip()
    return category, description.strip()


def import_pretoria_site_risk(conn):
    """
    BIA Pretoria.xlsx differs structurally from BIA Cape Town.xlsx: category/description are
    combined in one cell, and likelihood is spread across 5 columns (Rare..Almost Certain) with
    the score entered under whichever one applies, rather than a single likelihood column - so
    this is a dedicated importer rather than a reuse of import_site_risk_assessment.
    """
    if not PRETORIA_BIA_FILE.exists():
        print(f"Skipping Pretoria Site Assessment import - file not found: {PRETORIA_BIA_FILE}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", ("Pretoria",)).fetchone()
    if site is None:
        print("Cannot import Pretoria Site Assessment - Pretoria site not found. "
              "Run the Pretoria Test & Exercise import first.")
        return
    site_id = site["id"]

    already = conn.execute(
        "SELECT COUNT(*) AS c FROM site_threats WHERE site_id = ?", (site_id,)
    ).fetchone()["c"]
    if already:
        print("Pretoria Site Assessment already imported - skipping.")
        return

    wb = openpyxl.load_workbook(PRETORIA_BIA_FILE, data_only=True)
    details = wb["Details"]
    address = _clean(details["E3"].value)
    is_production = _clean(details["E5"].value) or "No"
    assessment_date = _date_str(details["E7"].value)
    completed_by = _clean(details["E9"].value)
    participants = _clean(details["E11"].value)
    key_site_functions = _clean(details["E13"].value)

    conn.execute(
        "UPDATE sites SET address=?, is_production_site=?, assessment_date=?, completed_by=?, "
        "participants=?, key_site_functions=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (address, is_production, assessment_date, completed_by, participants, key_site_functions, site_id),
    )

    threats_ws = wb["Threats and Impacts"]
    recovery_ws = wb["Recovery Strategy"]
    threat_rows = list(threats_ws.iter_rows(min_row=3, max_row=13))
    recovery_rows = list(recovery_ws.iter_rows(min_row=3, max_row=13))

    imported = 0
    for t_row, r_row in zip(threat_rows, recovery_rows):
        combined = _clean(t_row[0].value)
        if not combined:
            continue

        likelihood_score = None
        for col_idx in range(1, 6):  # B-F: Rare, Unlikely, Possible, Likely, Almost Certain
            val = t_row[col_idx].value
            if val is not None and str(val).strip() != "":
                likelihood_score = int(val)
                break
        if likelihood_score is None:
            continue  # unfilled placeholder row (the spare "Other" row)

        category, description = _split_category_description(combined)
        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, rto, recovery_strategy, assumptions_dependencies, internal_stakeholders, "
            "external_stakeholders) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id, category, description, likelihood_score,
                int(t_row[6].value or 1), int(t_row[7].value or 1), int(t_row[8].value or 1),
                int(t_row[9].value or 1), int(t_row[10].value or 1),
                _clean(r_row[1].value), _clean(r_row[2].value), _clean(r_row[3].value),
                _clean(r_row[4].value), _clean(r_row[5].value),
            ),
        )
        imported += 1

    conn.commit()
    print(f"Imported Pretoria Site Assessment ({imported} threats, site_id={site_id}).")


def _find_by_label(ws, label, label_col="C", value_col="E", max_row=30):
    """
    Looks up a Details-sheet value by its row label instead of a fixed cell reference. Cape Town
    and Pretoria's Details sheets share identical row positions, but IOM's inserts an extra
    "Number of Staff" row that shifts everything below it down by two rows - label lookup is
    robust to that kind of drift, where a hardcoded cell reference (e.g. "E13") would silently
    read the wrong field.
    """
    for row in range(1, max_row + 1):
        cell = ws[f"{label_col}{row}"]
        if cell.value and str(cell.value).strip() == label:
            return ws[f"{value_col}{row}"].value
    return None


def import_iom_site_risk(conn):
    """
    BIA_IOM.xlsx uses the same Threats/Recovery Strategy layout as BIA Pretoria.xlsx (combined
    category+description cell, likelihood spread across 5 columns), but its Details sheet has an
    extra "Number of Staff" field that Cape Town/Pretoria don't have, shifting row positions -
    hence the label-based lookup instead of fixed cell references.
    """
    if not IOM_BIA_FILE.exists():
        print(f"Skipping IOM Site Assessment import - file not found: {IOM_BIA_FILE}")
        return

    existing = conn.execute("SELECT id FROM sites WHERE name = ?", ("Isle of Man",)).fetchone()
    if existing:
        print("Isle of Man site already imported - skipping.")
        return

    wb = openpyxl.load_workbook(IOM_BIA_FILE, data_only=True)
    details = wb["Details"]

    address = _clean(_find_by_label(details, "Site Details"))
    is_production = _clean(_find_by_label(details, "Production Site")) or "No"
    assessment_date = _date_str(_find_by_label(details, "Assessment Date"))
    completed_by = _clean(_find_by_label(details, "Completed by"))
    participants = _clean(_find_by_label(details, "Participants"))
    total_headcount = _find_by_label(details, "Number of Staff")
    key_site_functions = _clean(_find_by_label(details, "Key site functions"))

    cur = conn.execute(
        "INSERT INTO sites (name, address, is_production_site, assessment_date, completed_by, "
        "participants, key_site_functions, total_headcount) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "Isle of Man", address, is_production, assessment_date, completed_by, participants,
            key_site_functions, total_headcount,
        ),
    )
    site_id = cur.lastrowid

    threats_ws = wb["Threats and Impacts"]
    recovery_ws = wb["Recovery Strategy"]
    threat_rows = list(threats_ws.iter_rows(min_row=3, max_row=13))
    recovery_rows = list(recovery_ws.iter_rows(min_row=3, max_row=13))

    imported = 0
    for t_row, r_row in zip(threat_rows, recovery_rows):
        combined = _clean(t_row[0].value)
        if not combined:
            continue

        likelihood_score = None
        for col_idx in range(1, 6):
            val = t_row[col_idx].value
            if val is not None and str(val).strip() != "":
                likelihood_score = int(val)
                break
        if likelihood_score is None:
            continue

        category, description = _split_category_description(combined)
        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, rto, recovery_strategy, assumptions_dependencies, internal_stakeholders, "
            "external_stakeholders) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id, category, description, likelihood_score,
                int(t_row[6].value or 1), int(t_row[7].value or 1), int(t_row[8].value or 1),
                int(t_row[9].value or 1), int(t_row[10].value or 1),
                _clean(r_row[1].value), _clean(r_row[2].value), _clean(r_row[3].value),
                _clean(r_row[4].value), _clean(r_row[5].value),
            ),
        )
        imported += 1

    conn.commit()
    print(f"Imported Isle of Man Site Assessment ({imported} threats, site_id={site_id}).")


def import_richmond_site_risk(conn):
    """
    BIA_Richmond.xlsx differs from every other site's assessment in two ways:
    - Likelihood and the five impact dimensions are text labels (e.g. "3 (Possible)",
      "5 (Critical)") rather than raw numbers, so parse_likelihood (originally written for Cape
      Town's "3 - Possible" style labels) is reused here to extract the leading digit from both.
    - The sheet computes its own Risk Score as Likelihood x Average Impact, not Likelihood x
      Highest Impact like every other site (and like the "Overall Risk Score Key" explicitly
      documented in BIA Cape Town.xlsx). The raw Likelihood/Impact figures are imported faithfully,
      but the Overall Risk Score shown in the app is computed the standard (highest-impact) way for
      consistency across sites - it will not match the number written in this particular
      spreadsheet's Risk Score column.

    The workbook also has a "Previous" sheet with the same structure but clearly unrelated data
    (references to Malta - desalination plants, Valletta, harbour/ferry incidents - left over from
    a copy-pasted template), which is deliberately not imported.
    """
    if not RICHMOND_BIA_FILE.exists():
        print(f"Skipping Richmond Site Assessment import - file not found: {RICHMOND_BIA_FILE}")
        return

    existing = conn.execute("SELECT id FROM sites WHERE name = ?", ("Richmond",)).fetchone()
    if existing:
        print("Richmond site already imported - skipping.")
        return

    wb = openpyxl.load_workbook(RICHMOND_BIA_FILE, data_only=True)
    details = wb["Details"]
    address = _clean(details["E3"].value)
    is_production = _clean(details["E5"].value) or "No"
    assessment_date = _date_str(details["E7"].value)
    completed_by = _clean(details["E9"].value)
    participants = _clean(details["E11"].value)
    key_site_functions = _clean(details["E13"].value)

    cur = conn.execute(
        "INSERT INTO sites (name, address, is_production_site, assessment_date, completed_by, "
        "participants, key_site_functions) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("Richmond", address, is_production, assessment_date, completed_by, participants, key_site_functions),
    )
    site_id = cur.lastrowid

    threats_ws = wb["Richmnond"]  # sheet name is misspelled in the source workbook
    recovery_ws = wb["Recovery Strategy"]
    threat_rows = list(threats_ws.iter_rows(min_row=2, max_row=11))
    recovery_rows = list(recovery_ws.iter_rows(min_row=3, max_row=12))

    imported = 0
    for t_row, r_row in zip(threat_rows, recovery_rows):
        combined = _clean(t_row[0].value)
        if not combined:
            continue

        category, description = _split_category_description(combined)
        examples = _clean(t_row[1].value)
        likelihood_score = parse_likelihood(t_row[2].value)

        rto = _clean(r_row[1].value)
        recovery_strategy = _clean(r_row[2].value)
        assumptions_raw = _clean(r_row[3].value)
        assumptions_dependencies = (
            f"Examples of previous events: {examples}\n\n{assumptions_raw}" if examples else assumptions_raw
        )

        conn.execute(
            "INSERT INTO site_threats (site_id, category, description, likelihood_score, "
            "impact_operational, impact_regulatory, impact_financial, impact_reputational, "
            "impact_people, rto, recovery_strategy, assumptions_dependencies, internal_stakeholders, "
            "external_stakeholders) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id, category, description, likelihood_score,
                parse_likelihood(t_row[3].value), parse_likelihood(t_row[4].value),
                parse_likelihood(t_row[5].value), parse_likelihood(t_row[6].value),
                parse_likelihood(t_row[7].value),
                rto, recovery_strategy, assumptions_dependencies,
                _clean(r_row[4].value), _clean(r_row[5].value),
            ),
        )
        imported += 1

    conn.commit()
    print(f"Imported Richmond Site Assessment ({imported} threats, site_id={site_id}).")


def import_pretoria_bcp(conn):
    """
    Derivco_BCP_PTA.docx has yet another distinct layout: it has a "Recovery Solutions" section
    (like Cape Town) but no Site Functions or Key Supplier/Emergency Contacts tables (like Durban -
    supplier contacts here are just a pointer to an external "Contacts (+Stakeholders) Directory.xlsx"
    that isn't available to import), and no Pocket Guide table. Its Threat Analysis table's
    Likelihood/Impact/Rating figures match what was already imported from BIA Pretoria.xlsx exactly,
    in the same row order, confirming the Recovery Solutions rows can be matched onto the existing
    site_threats register safely - only the new "Actions" field is added; RTO/Recovery Strategy/
    Assumptions are left as already imported from the BIA, since they already agree with this
    document (bar a fibre/fiber spelling difference) and there's no reason to prefer one over the
    other.
    """
    if not PRETORIA_BCP_FILE.exists():
        print(f"Skipping Pretoria BCP import - file not found: {PRETORIA_BCP_FILE}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", ("Pretoria",)).fetchone()
    if site is None:
        print("Cannot import Pretoria BCP - Pretoria site not found. Run the Pretoria Site Assessment import first.")
        return
    site_id = site["id"]

    existing = conn.execute("SELECT id FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        print("Pretoria BCP already imported - skipping.")
        return

    wb = docx.Document(PRETORIA_BCP_FILE)
    tables = wb.tables

    scope_lines = [line for line in _section_text(wb.paragraphs, "Scope") if not line.startswith("Note:")]
    note_lines = [line for line in _section_text(wb.paragraphs, "Scope") if line.startswith("Note:")]
    scope_text = "\n\n".join(scope_lines)
    communication_channel = note_lines[0][len("Note:"):].strip() if note_lines else ""
    review_approval_text = "\n\n".join(_section_text(wb.paragraphs, "Review and Approval"))

    version_rows = [
        [c.text.strip() for c in r.cells] for r in tables[0].rows[1:] if any(c.text.strip() for c in r.cells)
    ]
    current_version = next((row[0] for row in reversed(version_rows) if row[0]), "")

    cur = conn.execute(
        "INSERT INTO bcps (site_id, scope_text, communication_channel, review_approval_text, "
        "current_version) VALUES (?, ?, ?, ?, ?)",
        (site_id, scope_text, communication_channel, review_approval_text, current_version),
    )
    bcp_id = cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, revision, revision_date, changed_by, comments),
        )

    plan_owner, alternate_owner = "", ""
    for team_member, role, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[1].rows[2:]
    ]:
        conn.execute(
            "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
            (bcp_id, team_member, role, contact_details),
        )
        role_lower = role.lower()
        if ("alternate" in role_lower or "backup" in role_lower) and not alternate_owner:
            alternate_owner = team_member
        elif ("team leader" in role_lower or "plan owner" in role_lower) and not plan_owner:
            plan_owner = team_member
    conn.execute(
        "UPDATE bcps SET plan_owner = ?, alternate_owner = ? WHERE id = ?",
        (plan_owner, alternate_owner, bcp_id),
    )

    for i, row in enumerate(tables[2].rows[1:]):
        step_label, task_description, who = [c.text.strip() for c in row.cells]
        conn.execute(
            "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, step_label, task_description, who, i),
        )

    threats = conn.execute(
        "SELECT id, category, description FROM site_threats WHERE site_id = ?", (site_id,)
    ).fetchall()
    unmatched = []
    for row in tables[3].rows[1:]:
        cells = [c.text.strip() for c in row.cells]
        incident_text, actions_text = cells[1], cells[5]
        match, score = _best_threat_match(threats, incident_text)
        if match and score > 0.3:
            conn.execute("UPDATE site_threats SET actions = ? WHERE id = ?", (actions_text, match["id"]))
        else:
            unmatched.append(incident_text)
    if unmatched:
        print(f"Warning: could not match {len(unmatched)} Recovery Solutions row(s) to the risk register: "
              f"{unmatched}")

    for abbreviation, meaning in [[c.text.strip() for c in r.cells] for r in tables[6].rows]:
        conn.execute(
            "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
            (bcp_id, abbreviation, meaning),
        )

    conn.commit()
    print(f"Imported Pretoria BCP (bcp_id={bcp_id}).")


def import_iom_bcp(conn):
    """
    Derivco_BCP_IOM.docx has its own quirks:
    - Table 1 ("Crisis Management Team") duplicates the group-wide Crisis Management Plan roster
      rather than listing site-specific contacts, so it's skipped - Key Internal Contacts for this
      site comes from Table 2 ("IOM Incident Management Team") and Table 3 ("Technology Team")
      instead, both genuinely IOM-specific.
    - Table 7 ("Threat Analysis") is not IOM's data at all: its Impact figures (3.2, 2.6, 1.8, 1.4,
      2.8, 3.6, 2.2, 3.2, 2.4, 2.4) are identical, in the same order, to the "Average Impact" column
      in BIA_Richmond.xlsx - clearly left over from a copy-pasted template rather than updated for
      IOM. It is deliberately not imported or used for matching. Recovery Solutions rows are instead
      matched onto the (correct) site_threats already imported from BIA_IOM.xlsx by fuzzy text
      matching on the Incident Types column, the same approach used for Cape Town/Pretoria.
    """
    if not IOM_BCP_FILE.exists():
        print(f"Skipping IOM BCP import - file not found: {IOM_BCP_FILE}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", ("Isle of Man",)).fetchone()
    if site is None:
        print("Cannot import IOM BCP - Isle of Man site not found. Run the IOM Site Assessment import first.")
        return
    site_id = site["id"]

    existing = conn.execute("SELECT id FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        print("IOM BCP already imported - skipping.")
        return

    wb = docx.Document(IOM_BCP_FILE)
    tables = wb.tables

    scope_lines = [line for line in _section_text(wb.paragraphs, "Scope") if not line.startswith("Note:")]
    note_lines = [line for line in _section_text(wb.paragraphs, "Scope") if line.startswith("Note:")]
    scope_text = "\n\n".join(scope_lines)
    communication_channel = note_lines[0][len("Note:"):].strip() if note_lines else ""
    review_approval_text = "\n\n".join(_section_text(wb.paragraphs, "Review and Approval"))

    version_rows = [
        [c.text.strip() for c in r.cells] for r in tables[0].rows[1:] if any(c.text.strip() for c in r.cells)
    ]
    current_version = next((row[0] for row in reversed(version_rows) if row[0]), "")

    cur = conn.execute(
        "INSERT INTO bcps (site_id, scope_text, communication_channel, review_approval_text, "
        "current_version) VALUES (?, ?, ?, ?, ?)",
        (site_id, scope_text, communication_channel, review_approval_text, current_version),
    )
    bcp_id = cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, revision, revision_date, changed_by, comments),
        )

    plan_owner, alternate_owner = "", ""
    for table_idx in (2, 3):
        for team_member, role, contact_details in [
            [c.text.strip() for c in r.cells] for r in tables[table_idx].rows[2:]
        ]:
            conn.execute(
                "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
                (bcp_id, team_member, role, contact_details),
            )
            role_lower = role.lower()
            if ("alternate" in role_lower or "backup" in role_lower) and not alternate_owner:
                alternate_owner = team_member
            elif ("team leader" in role_lower or "plan owner" in role_lower) and not plan_owner:
                plan_owner = team_member
    conn.execute(
        "UPDATE bcps SET plan_owner = ?, alternate_owner = ? WHERE id = ?",
        (plan_owner, alternate_owner, bcp_id),
    )

    for i, row in enumerate(tables[4].rows[1:]):
        step_label, task_description, who = [c.text.strip() for c in row.cells]
        conn.execute(
            "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, step_label, task_description, who, i),
        )

    threats = conn.execute(
        "SELECT id, category, description FROM site_threats WHERE site_id = ?", (site_id,)
    ).fetchall()
    unmatched = []
    for row in tables[5].rows[1:]:
        cells = [c.text.strip() for c in row.cells]
        incident_text, actions_text = cells[1], cells[5]
        match, score = _best_threat_match(threats, incident_text)
        if match and score > 0.3:
            conn.execute("UPDATE site_threats SET actions = ? WHERE id = ?", (actions_text, match["id"]))
        else:
            unmatched.append(incident_text)
    if unmatched:
        print(f"Warning: could not match {len(unmatched)} Recovery Solutions row(s) to the risk register: "
              f"{unmatched}")

    for vendor, service_type, contact_person, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[6].rows[1:]
    ]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Supplier', ?, ?, ?, ?)",
            (bcp_id, vendor, service_type, contact_person, contact_details),
        )

    for abbreviation, meaning in [[c.text.strip() for c in r.cells] for r in tables[8].rows]:
        conn.execute(
            "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
            (bcp_id, abbreviation, meaning),
        )

    conn.commit()
    print(f"Imported IOM BCP (bcp_id={bcp_id}).")


def import_richmond_bcp(conn):
    """
    Derivco_BCP_Richmond.docx has the same 9-table shape as the IOM BCP, including a "Crisis
    Management Team" table that duplicates the group-wide Crisis Management Plan roster rather
    than site-specific contacts (skipped, same as IOM). Unlike IOM's BCP, its "Threat Analysis"
    table checks out - its Likelihood/Average-Impact/Rating figures exactly match what's already
    in site_threats from BIA_Richmond.xlsx, confirming this one is genuinely Richmond's own data.
    It's still not re-imported (site_threats already holds it), but Recovery Solutions rows are
    matched onto the existing register by fuzzy text matching on Incident Types, same as every
    other site's BCP import.
    """
    if not RICHMOND_BCP_FILE.exists():
        print(f"Skipping Richmond BCP import - file not found: {RICHMOND_BCP_FILE}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", ("Richmond",)).fetchone()
    if site is None:
        print("Cannot import Richmond BCP - Richmond site not found. Run the Richmond Site Assessment import first.")
        return
    site_id = site["id"]

    existing = conn.execute("SELECT id FROM bcps WHERE site_id = ?", (site_id,)).fetchone()
    if existing:
        print("Richmond BCP already imported - skipping.")
        return

    wb = docx.Document(RICHMOND_BCP_FILE)
    tables = wb.tables

    scope_lines = [line for line in _section_text(wb.paragraphs, "Scope") if not line.startswith("Note:")]
    note_lines = [line for line in _section_text(wb.paragraphs, "Scope") if line.startswith("Note:")]
    scope_text = "\n\n".join(scope_lines)
    communication_channel = note_lines[0][len("Note:"):].strip() if note_lines else ""
    review_approval_text = "\n\n".join(_section_text(wb.paragraphs, "Review and Approval"))

    version_rows = [
        [c.text.strip() for c in r.cells] for r in tables[0].rows[1:] if any(c.text.strip() for c in r.cells)
    ]
    current_version = next((row[0] for row in reversed(version_rows) if row[0]), "")

    cur = conn.execute(
        "INSERT INTO bcps (site_id, scope_text, communication_channel, review_approval_text, "
        "current_version) VALUES (?, ?, ?, ?, ?)",
        (site_id, scope_text, communication_channel, review_approval_text, current_version),
    )
    bcp_id = cur.lastrowid

    for revision, revision_date, changed_by, comments in version_rows:
        conn.execute(
            "INSERT INTO bcp_versions (bcp_id, revision, revision_date, changed_by, comments) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, revision, revision_date, changed_by, comments),
        )

    plan_owner, alternate_owner = "", ""
    for table_idx in (2, 3):
        for team_member, role, contact_details in [
            [c.text.strip() for c in r.cells] for r in tables[table_idx].rows[2:]
        ]:
            conn.execute(
                "INSERT INTO bcp_contacts (bcp_id, team_member, role, contact_details) VALUES (?, ?, ?, ?)",
                (bcp_id, team_member, role, contact_details),
            )
            role_lower = role.lower()
            if ("alternate" in role_lower or "backup" in role_lower) and not alternate_owner:
                alternate_owner = team_member
            elif ("team leader" in role_lower or "plan owner" in role_lower) and not plan_owner:
                plan_owner = team_member
    conn.execute(
        "UPDATE bcps SET plan_owner = ?, alternate_owner = ? WHERE id = ?",
        (plan_owner, alternate_owner, bcp_id),
    )

    for i, row in enumerate(tables[4].rows[1:]):
        step_label, task_description, who = [c.text.strip() for c in row.cells]
        conn.execute(
            "INSERT INTO bcp_incident_tasks (bcp_id, step_label, task_description, who, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            (bcp_id, step_label, task_description, who, i),
        )

    # Positional matching, not fuzzy text matching: several Richmond threats are bare single-word
    # categories with no natural category/description split (e.g. "Violent Crime"), and even after
    # matching on category+description, "Utility Failure: Power Outage" and "Utility Failure: Water
    # outage" score close enough on character-sequence similarity that the wrong one can narrowly
    # win - confirmed by direct testing. Table 7 ("Threat Analysis") in this same document was
    # already verified to match site_threats exactly in this row order, so position is trustworthy
    # here specifically (each source document earns its own matching strategy on the evidence, not
    # a single blanket approach).
    threats = conn.execute(
        "SELECT id, category, description FROM site_threats WHERE site_id = ? ORDER BY sort_order, id",
        (site_id,),
    ).fetchall()
    recovery_rows = tables[5].rows[1:]
    if len(threats) != len(recovery_rows):
        print(f"Warning: Richmond has {len(threats)} threats but the Recovery Solutions table has "
              f"{len(recovery_rows)} rows - skipping positional match, Actions not imported.")
    else:
        for threat, row in zip(threats, recovery_rows):
            cells = [c.text.strip() for c in row.cells]
            incident_text, actions_text = cells[1], cells[5]
            combined = f"{threat['category']} {threat['description']}"
            score = difflib.SequenceMatcher(None, _normalize(combined), _normalize(incident_text)).ratio()
            if score < 0.15:
                print(f"Warning: low-confidence positional pairing for Richmond - row {incident_text!r} "
                      f"against threat {threat['category']!r} {threat['description']!r} (score={score:.2f})")
            conn.execute("UPDATE site_threats SET actions = ? WHERE id = ?", (actions_text, threat["id"]))

    for vendor, service_type, contact_person, contact_details in [
        [c.text.strip() for c in r.cells] for r in tables[6].rows[1:]
    ]:
        conn.execute(
            "INSERT INTO bcp_supplier_contacts (bcp_id, category, vendor, service_type, contact_person, "
            "contact_details) VALUES (?, 'Supplier', ?, ?, ?, ?)",
            (bcp_id, vendor, service_type, contact_person, contact_details),
        )

    for abbreviation, meaning in [[c.text.strip() for c in r.cells] for r in tables[8].rows]:
        conn.execute(
            "INSERT INTO bcp_abbreviations (bcp_id, abbreviation, meaning) VALUES (?, ?, ?)",
            (bcp_id, abbreviation, meaning),
        )

    conn.commit()
    print(f"Imported Richmond BCP (bcp_id={bcp_id}).")


def _ensure_site_exists(conn, site_name):
    """
    Creates a bare site record (name only) if one doesn't already exist. Used when a Test &
    Exercise report is the only source document for a site - unlike Durban, which had a BCP to
    derive address/assessment fields from, sites imported this way genuinely have no other data
    available yet, so those fields are left blank rather than guessed.
    """
    existing = conn.execute("SELECT id FROM sites WHERE name = ?", (site_name,)).fetchone()
    if existing:
        return existing["id"]
    cur = conn.execute("INSERT INTO sites (name) VALUES (?)", (site_name,))
    conn.commit()
    print(f"Created bare site record for {site_name} (no BCP/BIA source document available yet).")
    return cur.lastrowid


def import_test_exercise_report(conn, file_path, site_name):
    """
    Generic importer for the "Test and Exercise Report" template - confirmed identical in
    structure (same 8 tables, same layout) across the Durban and Cape Town reports, so this one
    function drives both rather than duplicating the parsing logic per site.
    """
    if not file_path.exists():
        print(f"Skipping {site_name} Test & Exercise import - file not found: {file_path}")
        return

    site = conn.execute("SELECT id FROM sites WHERE name = ?", (site_name,)).fetchone()
    if site is None:
        print(f"Cannot import {site_name} Test & Exercise - {site_name} site not found. "
              f"Run that site's BCP/risk import first.")
        return
    site_id = site["id"]

    wb = docx.Document(file_path)
    tables = wb.tables

    mandate_row0 = [c.text.strip() for c in tables[0].rows[0].cells]
    mandate_row1 = [c.text.strip() for c in tables[0].rows[1].cells]
    test_date, plan_name = _prose_date_to_iso(mandate_row0[1]), mandate_row0[3]
    test_facilitator, plan_owner = mandate_row1[1], mandate_row1[3]

    existing = conn.execute(
        "SELECT id FROM test_exercises WHERE site_id = ? AND test_date = ?", (site_id, test_date)
    ).fetchone()
    if existing:
        print(f"{site_name} Test & Exercise ({test_date}) already imported - skipping.")
        return

    # Row layout: ['CHANGE CONTROL NO.', <value>, 'STRATEGY DETAILS', 'YES', <marker>, 'NO', <marker>]
    # - two fields packed into one row, so the Yes/No option pairs start at index 3, not 1.
    strategy_row = _merge_groups(tables[1].rows[0])
    change_control_no = strategy_row[1]
    strategy_details_confirmed = _checked_option(strategy_row, 3).title()

    risk_row = _merge_groups(tables[1].rows[1])
    risk_level = _checked_option(risk_row, 1).title()

    method_complexity = method_type = method_description = ""
    for row in tables[2].rows[2:]:
        complexity, m_type, description, selected = [c.text.strip() for c in row.cells]
        if selected == "X":
            method_complexity, method_type, method_description = complexity, m_type, description
            break

    scenario_notes = tables[4].rows[0].cells[0].text.strip()
    lessons_learned_text = tables[6].rows[0].cells[0].text.strip()

    results_row0 = _merge_groups(tables[5].rows[0])
    planned_strategy_followed = _checked_option(results_row0, 1).title()
    results_row1 = _merge_groups(tables[5].rows[1])
    start_time, end_time, rto_met = results_row1[1], results_row1[3], results_row1[5]
    results_row2 = _merge_groups(tables[5].rows[2])
    test_level_achieved, test_successful = results_row2[1], results_row2[3]

    cur = conn.execute(
        "INSERT INTO test_exercises (site_id, plan_name, test_date, test_facilitator, plan_owner, "
        "change_control_no, strategy_details_confirmed, risk_level, method_complexity, method_type, "
        "method_description, scenario_notes, planned_strategy_followed, start_time, end_time, rto_met, "
        "test_level_achieved, test_successful, lessons_learned_text) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            site_id, plan_name, test_date, test_facilitator, plan_owner, change_control_no,
            strategy_details_confirmed, risk_level, method_complexity, method_type, method_description,
            scenario_notes, planned_strategy_followed, start_time, end_time, rto_met,
            test_level_achieved, test_successful, lessons_learned_text,
        ),
    )
    exercise_id = cur.lastrowid

    for name, division, contact_number in [
        [c.text.strip() for c in r.cells] for r in tables[3].rows[1:]
    ]:
        conn.execute(
            "INSERT INTO test_exercise_attendees (exercise_id, name, division, contact_number) "
            "VALUES (?, ?, ?, ?)",
            (exercise_id, name, division, contact_number),
        )

    for description, remediate_action, responsible_person, due_date in [
        [c.text.strip() for c in r.cells] for r in tables[7].rows[1:]
    ]:
        if description:
            conn.execute(
                "INSERT INTO test_exercise_actions (exercise_id, description, remediate_action, "
                "responsible_person, due_date) VALUES (?, ?, ?, ?, ?)",
                (exercise_id, description, remediate_action, responsible_person, due_date),
            )

    conn.commit()
    print(f"Imported {site_name} Test & Exercise record (exercise_id={exercise_id}).")


def main():
    db.init_db()
    conn = db.get_connection()
    import_site_risk_assessment(conn)
    import_process_bia(conn)
    import_bcp(conn)
    import_crisis_plan(conn)
    import_durban_bcp(conn)
    import_test_exercise_report(conn, DURBAN_TEST_EXERCISE_FILE, "Durban")
    import_test_exercise_report(conn, CAPE_TOWN_TEST_EXERCISE_FILE, "Cape Town")
    _ensure_site_exists(conn, "Pretoria")
    import_test_exercise_report(conn, PRETORIA_TEST_EXERCISE_FILE, "Pretoria")
    import_pretoria_site_risk(conn)
    import_iom_site_risk(conn)
    import_richmond_site_risk(conn)
    import_pretoria_bcp(conn)
    import_iom_bcp(conn)
    import_richmond_bcp(conn)
    import_test_exercise_report(conn, RICHMOND_TEST_EXERCISE_FILE, "Richmond")
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()
