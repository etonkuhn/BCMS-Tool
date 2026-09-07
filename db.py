import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "bcm_tool.db"
SCHEMA_PATH = Path(__file__).parent / "schema.sql"

LIKELIHOOD_LABELS = {
    1: "1 - Rare",
    2: "2 - Unlikely",
    3: "3 - Possible",
    4: "4 - Likely",
    5: "5 - Almost Certain",
}

IMPACT_LABELS = {
    1: "1 - Negligible",
    2: "2 - Minor",
    3: "3 - Moderate",
    4: "4 - Major",
    5: "5 - Severe",
}

# (low, high, rating, recommended action) - mirrors the "Overall Risk Score Key" in BIA Cape Town.xlsx
RISK_BANDS = [
    (1, 5, "Low", "Monitor; no immediate action required"),
    (6, 10, "Medium", "Review mitigations; assign an owner"),
    (11, 15, "High", "Prioritise mitigation; escalate to leadership"),
    (16, 25, "Critical", "Immediate action required; executive escalation"),
]


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate(conn):
    """Add columns introduced after a database already existed. Safe to run every startup."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(site_threats)")}
    if "actions" not in columns:
        conn.execute("ALTER TABLE site_threats ADD COLUMN actions TEXT")

    bia_columns = {row["name"] for row in conn.execute("PRAGMA table_info(bias)")}
    if "source_file" not in bia_columns:
        conn.execute("ALTER TABLE bias ADD COLUMN source_file TEXT")


def init_db():
    conn = get_connection()
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    _migrate(conn)
    conn.commit()
    conn.close()


def impact_score(threat_row):
    """Impact Score = highest of the five impact dimensions (matches the source template)."""
    return max(
        threat_row["impact_operational"],
        threat_row["impact_regulatory"],
        threat_row["impact_financial"],
        threat_row["impact_reputational"],
        threat_row["impact_people"],
    )


def overall_risk_score(threat_row):
    """Overall Risk Score = Likelihood x Impact Score."""
    return threat_row["likelihood_score"] * impact_score(threat_row)


def rating_for_score(score):
    for low, high, rating, action in RISK_BANDS:
        if low <= score <= high:
            return rating, action
    return "Unrated", ""


def site_overall_rating(threats):
    """Average of each threat's Overall Risk Score, mapped through the risk band table."""
    if not threats:
        return None, None, None, ""
    scores = [overall_risk_score(t) for t in threats]
    avg = sum(scores) / len(scores)
    rating, action = rating_for_score(round(avg))
    return avg, scores, rating, action
