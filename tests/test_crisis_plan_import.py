import pytest

import import_existing as ie

pytestmark = pytest.mark.skipif(not ie.CRISIS_PLAN_FILE.exists(), reason="Crisis Management Plan docx not present")


def test_slash_date_to_iso():
    assert ie._slash_date_to_iso("15/05/2026") == "2026-05-15"
    assert ie._slash_date_to_iso("") == ""


def test_full_import_then_sync_is_idempotent(conn):
    ie.import_crisis_plan(conn)
    counts = lambda: [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                      ("crisis_plans", "crisis_plan_versions", "crisis_team_contacts",
                       "crisis_scenario_actions", "crisis_definitions", "crisis_severity_levels")]
    first = counts()
    plan = conn.execute("SELECT current_version FROM crisis_plans").fetchone()
    assert plan["current_version"] == "V2.0"
    lead = conn.execute("SELECT name FROM crisis_team_contacts ORDER BY id LIMIT 1").fetchone()
    assert lead["name"] == "Andrew Slabbert"
    ie.import_crisis_plan(conn)
    assert counts() == first


def test_sync_preserves_responsibility_text(conn):
    ie.import_crisis_plan(conn)
    conn.execute("UPDATE crisis_team_contacts SET responsibility = 'kept' WHERE name = 'Lauren Du Preez'")
    ie.import_crisis_plan(conn)
    row = conn.execute("SELECT responsibility FROM crisis_team_contacts WHERE name = 'Lauren Du Preez'").fetchone()
    assert row["responsibility"] == "kept"
