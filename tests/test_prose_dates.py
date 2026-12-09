from import_existing import _prose_date_to_iso


def test_ordinal_prose_dates_convert_to_iso():
    assert _prose_date_to_iso("3rd November 2026") == "2026-11-03"
    assert _prose_date_to_iso("30th June 2026") == "2026-06-30"
    assert _prose_date_to_iso("21st October 2025") == "2025-10-21"


def test_unparseable_date_is_returned_unchanged():
    assert _prose_date_to_iso("Richmond") == "Richmond"
    assert _prose_date_to_iso("") == ""
