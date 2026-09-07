import docx

import import_existing


def _build_richmond_bcp_fixture(path, power_actions, water_actions):
    """A minimal fixture reproducing just the structural shape import_richmond_bcp() depends on:
    9 tables at the same indices as the real Derivco_BCP_Richmond.docx (tables 1 and 7 are present
    but unused by the importer), plus "Scope" and "Review and Approval" headings. Row order in the
    Recovery Solutions table (index 5) matches insertion order of the site_threats fixture rows in
    the test below, since import_richmond_bcp() matches them positionally, not by text similarity."""
    d = docx.Document()

    d.add_heading("Scope", level=1)
    d.add_paragraph("Richmond office business continuity scope, for test purposes.")
    d.add_heading("Review and Approval", level=1)
    d.add_paragraph("Reviewed and approved by the BCM team.")

    # Table 0: Version history (revision, revision_date, changed_by, comments)
    t0 = d.add_table(rows=2, cols=4)
    t0.rows[0].cells[0].text = "Revision"
    t0.rows[1].cells[0].text = "v1.0"
    t0.rows[1].cells[1].text = "2026-01-01"
    t0.rows[1].cells[2].text = "Test User"
    t0.rows[1].cells[3].text = "Initial version"

    # Table 1: not read by import_richmond_bcp() - present only to keep table indices aligned.
    d.add_table(rows=1, cols=1)

    # Tables 2 & 3: contacts (rows[2:] parsed as team_member, role, contact_details) - no data rows
    # needed for this test.
    d.add_table(rows=2, cols=3)
    d.add_table(rows=2, cols=3)

    # Table 4: incident tasks (step_label, task_description, who) - no data rows needed.
    d.add_table(rows=1, cols=3)

    # Table 5: Recovery Solutions - the table under test. cells[1] = incident text,
    # cells[5] = actions text, matched positionally onto site_threats in insertion order.
    t5 = d.add_table(rows=3, cols=6)
    t5.rows[1].cells[1].text = "Power Outage"
    t5.rows[1].cells[5].text = power_actions
    t5.rows[2].cells[1].text = "Water Outage"
    t5.rows[2].cells[5].text = water_actions

    # Table 6: supplier contacts (vendor, service_type, contact_person, contact_details) - no data
    # rows needed.
    d.add_table(rows=1, cols=4)

    # Table 7: not read by import_richmond_bcp() ("Threat Analysis" - already imported from
    # BIA_Richmond.xlsx, not re-imported here) - present only to keep table indices aligned.
    d.add_table(rows=1, cols=1)

    # Table 8: abbreviations (abbreviation, meaning) - every row is read, no header row.
    t8 = d.add_table(rows=1, cols=2)
    t8.rows[0].cells[0].text = "BCP"
    t8.rows[0].cells[1].text = "Business Continuity Plan"

    d.save(str(path))


def _insert_site_and_threats(conn):
    conn.execute("INSERT INTO sites (name) VALUES ('Richmond')")
    site_id = conn.execute("SELECT id FROM sites WHERE name = 'Richmond'").fetchone()["id"]
    conn.execute(
        "INSERT INTO site_threats (site_id, category, description, sort_order) VALUES (?, ?, ?, ?)",
        (site_id, "Utility Failure", "Power Outage", 0),
    )
    conn.execute(
        "INSERT INTO site_threats (site_id, category, description, sort_order) VALUES (?, ?, ?, ?)",
        (site_id, "Utility Failure", "Water Outage", 1),
    )
    conn.commit()
    return site_id


def test_richmond_positional_matching_assigns_actions_to_the_correct_threat(conn, tmp_path, monkeypatch):
    """Integration-level regression test: recreates the exact scenario that caused the original
    bug (two textually-similar threats, "Power Outage" and "Water Outage") end-to-end through
    import_richmond_bcp()'s real positional-matching code path, not just the shared matching
    function in isolation. Uses distinct Actions text per threat so a cross-assignment would be
    caught even though the real historical bug happened to involve identical Actions text on both
    rows (which is exactly what let it go unnoticed by manual review at the time)."""
    site_id = _insert_site_and_threats(conn)

    fixture_path = tmp_path / "Derivco_BCP_Richmond_fixture.docx"
    _build_richmond_bcp_fixture(
        fixture_path,
        power_actions="Test the backup generator monthly - checklist A",
        water_actions="Check water tank reserve levels - checklist B",
    )
    monkeypatch.setattr(import_existing, "RICHMOND_BCP_FILE", fixture_path)

    import_existing.import_richmond_bcp(conn)

    threats = {
        row["description"]: row["actions"]
        for row in conn.execute(
            "SELECT description, actions FROM site_threats WHERE site_id = ?", (site_id,)
        )
    }
    assert threats["Power Outage"] == "Test the backup generator monthly - checklist A"
    assert threats["Water Outage"] == "Check water tank reserve levels - checklist B"


def test_richmond_import_skips_if_bcp_already_exists(conn, tmp_path, monkeypatch):
    site_id = _insert_site_and_threats(conn)
    conn.execute("INSERT INTO bcps (site_id) VALUES (?)", (site_id,))
    conn.commit()

    fixture_path = tmp_path / "Derivco_BCP_Richmond_fixture.docx"
    _build_richmond_bcp_fixture(fixture_path, power_actions="A", water_actions="B")
    monkeypatch.setattr(import_existing, "RICHMOND_BCP_FILE", fixture_path)

    import_existing.import_richmond_bcp(conn)

    count = conn.execute("SELECT COUNT(*) AS n FROM bcps WHERE site_id = ?", (site_id,)).fetchone()["n"]
    assert count == 1
