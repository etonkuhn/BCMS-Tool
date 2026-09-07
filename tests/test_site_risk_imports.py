import openpyxl

import import_existing
from import_existing import _split_category_description


LIKELIHOOD_COLUMN = {
    "Rare": 2, "Unlikely": 3, "Possible": 4, "Likely": 5, "Almost Certain": 6,
}


def _build_combined_cell_workbook(path, details, threat_rows):
    """Builds a minimal .xlsx matching the "Threats and Impacts" + "Recovery Strategy" +
    "Details" layout shared by BIA Pretoria.xlsx and 4_BIA_IOM.xlsx: combined category+description
    cell in column A, likelihood spread across 5 columns (Rare..Almost Certain, one filled per
    row), and 5 impact columns - real data starts at row 3 (rows 1-2 are headers)."""
    wb = openpyxl.Workbook()
    details_ws = wb.active
    details_ws.title = "Details"
    for cell, value in details.items():
        details_ws[cell] = value

    threats_ws = wb.create_sheet("Threats and Impacts")
    recovery_ws = wb.create_sheet("Recovery Strategy")

    for offset, row in enumerate(threat_rows):
        r = 3 + offset
        threats_ws.cell(row=r, column=1, value=row["combined"])
        threats_ws.cell(row=r, column=LIKELIHOOD_COLUMN[row["likelihood_label"]], value=row["likelihood_score"])
        for i, impact in enumerate(row["impacts"]):  # operational, regulatory, financial, reputational, people
            threats_ws.cell(row=r, column=7 + i, value=impact)

        recovery_ws.cell(row=r, column=2, value=row.get("rto", ""))
        recovery_ws.cell(row=r, column=3, value=row.get("recovery_strategy", ""))
        recovery_ws.cell(row=r, column=4, value=row.get("assumptions_dependencies", ""))
        recovery_ws.cell(row=r, column=5, value=row.get("internal_stakeholders", ""))
        recovery_ws.cell(row=r, column=6, value=row.get("external_stakeholders", ""))

    wb.save(str(path))


def test_split_category_description_handles_colon_and_newline_separated_text():
    """_split_category_description has no direct unit test elsewhere; both real-world separator
    styles it must handle (BIA Pretoria.xlsx uses a colon, some rows use a bare newline instead -
    see its own docstring) are locked in here since the three importers below depend on it."""
    assert _split_category_description("Utility Failure: Connectivity -No internet access") == (
        "Utility Failure", "Connectivity -No internet access",
    )
    assert _split_category_description("Political - \nPolitical instability or civil unrest") == (
        "Political", "Political instability or civil unrest",
    )
    assert _split_category_description("Violent Crime") == ("Violent Crime", "")


def test_import_pretoria_site_risk_splits_combined_cell_and_imports_fields(conn, tmp_path, monkeypatch):
    """import_pretoria_site_risk requires the Pretoria site to already exist (created by the
    Test & Exercise import, which runs first in main()) - unlike import_iom_site_risk and
    import_richmond_site_risk, which create their own site row."""
    conn.execute("INSERT INTO sites (name) VALUES ('Pretoria')")
    conn.commit()
    site_id = conn.execute("SELECT id FROM sites WHERE name = 'Pretoria'").fetchone()["id"]

    fixture_path = tmp_path / "BIA_Pretoria_fixture.xlsx"
    _build_combined_cell_workbook(
        fixture_path,
        details={
            "E3": "1 Example Street, Pretoria", "E5": "Yes", "E7": "2026-01-15",
            "E9": "Test Completer", "E11": "Ops team", "E13": "Support desk",
        },
        threat_rows=[
            {
                "combined": "Utility Failure: Power Outage",
                "likelihood_label": "Possible", "likelihood_score": 3,
                "impacts": (2, 1, 4, 1, 1),
                "rto": "4 hours", "recovery_strategy": "Switch to generator",
                "assumptions_dependencies": "Generator maintained monthly",
                "internal_stakeholders": "Facilities", "external_stakeholders": "Utility provider",
            },
            {
                # Exercises the newline-separated form of the combined cell (no colon).
                "combined": "Political - \nPolitical instability or civil unrest",
                "likelihood_label": "Rare", "likelihood_score": 1,
                "impacts": (1, 1, 1, 1, 1),
                "rto": "N/A", "recovery_strategy": "Monitor advisories",
                "assumptions_dependencies": "", "internal_stakeholders": "", "external_stakeholders": "",
            },
        ],
    )
    monkeypatch.setattr(import_existing, "PRETORIA_BIA_FILE", fixture_path)

    import_existing.import_pretoria_site_risk(conn)

    site = conn.execute("SELECT address, is_production_site, completed_by FROM sites WHERE id = ?", (site_id,)).fetchone()
    assert site["address"] == "1 Example Street, Pretoria"
    assert site["is_production_site"] == "Yes"
    assert site["completed_by"] == "Test Completer"

    threats = conn.execute(
        "SELECT category, description, likelihood_score, impact_operational, impact_financial, rto "
        "FROM site_threats WHERE site_id = ? ORDER BY id", (site_id,),
    ).fetchall()
    assert len(threats) == 2
    assert threats[0]["category"] == "Utility Failure"
    assert threats[0]["description"] == "Power Outage"
    assert threats[0]["likelihood_score"] == 3
    assert threats[0]["impact_operational"] == 2
    assert threats[0]["impact_financial"] == 4
    assert threats[0]["rto"] == "4 hours"
    assert threats[1]["category"] == "Political"
    assert threats[1]["description"] == "Political instability or civil unrest"
    assert threats[1]["likelihood_score"] == 1


def test_import_iom_site_risk_finds_details_by_label_despite_row_shift(conn, tmp_path, monkeypatch):
    """4_BIA_IOM.xlsx's Details sheet has an extra "Number of Staff" row that Cape Town/Pretoria
    don't have, shifting every field below it down - deliberately laid out at different row numbers
    here than test_import_pretoria_site_risk uses, to prove the label-based lookup (_find_by_label)
    doesn't depend on fixed row positions the way the other two sites' importers do."""
    fixture_path = tmp_path / "4_BIA_IOM_fixture.xlsx"
    _build_combined_cell_workbook(
        fixture_path,
        details={
            "C2": "Site Details", "E2": "IOM House, Douglas",
            "C4": "Production Site", "E4": "No",
            "C6": "Assessment Date", "E6": "2026-02-01",
            "C8": "Completed by", "E8": "IOM Completer",
            "C9": "Number of Staff", "E9": 12,
            "C11": "Participants", "E11": "IOM team",
            "C13": "Key site functions", "E13": "Gaming operations",
        },
        threat_rows=[
            {
                "combined": "Natural Disaster: Severe storm",
                "likelihood_label": "Unlikely", "likelihood_score": 2,
                "impacts": (3, 2, 2, 1, 2),
                "rto": "8 hours", "recovery_strategy": "Failover to DR site",
                "assumptions_dependencies": "DR site tested annually",
                "internal_stakeholders": "IT", "external_stakeholders": "ISP",
            },
        ],
    )
    monkeypatch.setattr(import_existing, "IOM_BIA_FILE", fixture_path)

    import_existing.import_iom_site_risk(conn)

    site = conn.execute(
        "SELECT address, is_production_site, completed_by, total_headcount FROM sites "
        "WHERE name = 'Isle of Man'"
    ).fetchone()
    assert site is not None
    assert site["address"] == "IOM House, Douglas"
    assert site["is_production_site"] == "No"
    assert site["completed_by"] == "IOM Completer"
    assert site["total_headcount"] == 12

    threats = conn.execute(
        "SELECT category, description, likelihood_score FROM site_threats "
        "WHERE site_id = (SELECT id FROM sites WHERE name = 'Isle of Man')"
    ).fetchall()
    assert len(threats) == 1
    assert threats[0]["category"] == "Natural Disaster"
    assert threats[0]["description"] == "Severe storm"
    assert threats[0]["likelihood_score"] == 2

    # Re-running against the same connection must not duplicate the site (skip-if-exists guard).
    import_existing.import_iom_site_risk(conn)
    count = conn.execute("SELECT COUNT(*) AS n FROM sites WHERE name = 'Isle of Man'").fetchone()["n"]
    assert count == 1


def _build_richmond_site_risk_workbook(path, details, threat_rows):
    """BIA_Richmond.xlsx differs structurally from the combined-cell layout above: its threat
    sheet is misspelled "Richmnond" in the source file, starts one row earlier (row 2, not 3), and
    encodes likelihood/impact as text labels like "3 (Possible)" instead of raw numbers."""
    wb = openpyxl.Workbook()
    details_ws = wb.active
    details_ws.title = "Details"
    for cell, value in details.items():
        details_ws[cell] = value

    threats_ws = wb.create_sheet("Richmnond")
    recovery_ws = wb.create_sheet("Recovery Strategy")

    for offset, row in enumerate(threat_rows):
        t_row = 2 + offset  # threats sheet starts at row 2
        r_row = 3 + offset  # recovery sheet starts at row 3 - see import_richmond_site_risk
        threats_ws.cell(row=t_row, column=1, value=row["combined"])
        threats_ws.cell(row=t_row, column=2, value=row.get("examples", ""))
        threats_ws.cell(row=t_row, column=3, value=row["likelihood_label"])
        for i, impact_label in enumerate(row["impact_labels"]):  # operational..people
            threats_ws.cell(row=t_row, column=4 + i, value=impact_label)

        recovery_ws.cell(row=r_row, column=2, value=row.get("rto", ""))
        recovery_ws.cell(row=r_row, column=3, value=row.get("recovery_strategy", ""))
        recovery_ws.cell(row=r_row, column=4, value=row.get("assumptions_raw", ""))
        recovery_ws.cell(row=r_row, column=5, value=row.get("internal_stakeholders", ""))
        recovery_ws.cell(row=r_row, column=6, value=row.get("external_stakeholders", ""))

    wb.save(str(path))


def test_import_richmond_site_risk_parses_text_labels_and_merges_examples(conn, tmp_path, monkeypatch):
    """Locks in Richmond's two documented divergences from every other site: likelihood/impact are
    text labels parsed via parse_likelihood (not raw numbers), and when an "examples of previous
    events" cell is present it gets prepended onto assumptions_dependencies rather than replacing
    it - both are easy to silently break since no other site exercises either code path."""
    fixture_path = tmp_path / "BIA_Richmond_fixture.xlsx"
    _build_richmond_site_risk_workbook(
        fixture_path,
        details={
            "E3": "Richmond Office", "E5": "Yes", "E7": "2026-03-01",
            "E9": "Richmond Completer", "E11": "Richmond team", "E13": "Support desk",
        },
        threat_rows=[
            {
                "combined": "Utility Failure: Power Outage",
                "examples": "2024 substation fire",
                "likelihood_label": "3 (Possible)",
                "impact_labels": ("2 (Low)", "1 (Very Low)", "4 (High)", "1 (Very Low)", "1 (Very Low)"),
                "rto": "4 hours", "recovery_strategy": "Switch to generator",
                "assumptions_raw": "Generator maintained monthly",
                "internal_stakeholders": "Facilities", "external_stakeholders": "Utility provider",
            },
            {
                "combined": "Violent Crime",
                "examples": "",  # no examples cell - assumptions_dependencies must not gain a prefix
                "likelihood_label": "1 (Rare)",
                "impact_labels": ("1 (Very Low)", "1 (Very Low)", "1 (Very Low)", "1 (Very Low)", "1 (Very Low)"),
                "rto": "N/A", "recovery_strategy": "Contact security",
                "assumptions_raw": "None",
                "internal_stakeholders": "Security", "external_stakeholders": "SAPS",
            },
        ],
    )
    monkeypatch.setattr(import_existing, "RICHMOND_BIA_FILE", fixture_path)

    import_existing.import_richmond_site_risk(conn)

    site_id = conn.execute("SELECT id FROM sites WHERE name = 'Richmond'").fetchone()["id"]
    threats = conn.execute(
        "SELECT category, description, likelihood_score, impact_operational, impact_financial, "
        "assumptions_dependencies FROM site_threats WHERE site_id = ? ORDER BY id", (site_id,),
    ).fetchall()

    assert len(threats) == 2
    assert threats[0]["category"] == "Utility Failure"
    assert threats[0]["description"] == "Power Outage"
    assert threats[0]["likelihood_score"] == 3
    assert threats[0]["impact_operational"] == 2
    assert threats[0]["impact_financial"] == 4
    assert threats[0]["assumptions_dependencies"] == (
        "Examples of previous events: 2024 substation fire\n\nGenerator maintained monthly"
    )

    assert threats[1]["category"] == "Violent Crime"
    assert threats[1]["description"] == ""
    assert threats[1]["likelihood_score"] == 1
    assert threats[1]["assumptions_dependencies"] == "None"
