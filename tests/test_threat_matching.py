from import_existing import _best_threat_match, _normalize


def test_distinct_threats_match_correctly():
    """The general case category+description matching is meant to handle: threats whose combined
    text is genuinely different should each match their own incident text, not each other's."""
    threats = [
        {"id": 1, "category": "Utility Failure", "description": "Power Outage"},
        {"id": 2, "category": "Natural Disaster", "description": "Flooding"},
    ]

    power_match, _ = _best_threat_match(threats, "Power Outage / electrical supply failure")
    flood_match, _ = _best_threat_match(threats, "Severe flooding at the site")

    assert power_match["id"] == 1
    assert flood_match["id"] == 2


def test_power_outage_and_water_outage_are_not_reliably_distinguished_by_text_alone():
    """Documents a known limitation, confirmed here rather than just in a comment: matching on
    category + description (the fix for the original bug, where an *empty* description let an
    unrelated row win outright) does NOT reliably tell "Power Outage" and "Water Outage" apart from
    each other - "Outage" dominates the similarity ratio and the one differing word is short. This
    is exactly why import_richmond_bcp() uses positional matching instead of this function for
    Richmond's Recovery Solutions rows (see test_richmond_import.py for the regression test that
    actually guards that pair, end-to-end, through the positional-matching code path). If this test
    ever starts failing because _best_threat_match() has genuinely gotten better at telling these
    two apart, that's good news - but it means the positional-matching justification in
    import_richmond_bcp() should be re-examined, not silently left as dead code either way."""
    threats = [
        {"id": 1, "category": "Utility Failure", "description": "Power Outage"},
        {"id": 2, "category": "Utility Failure", "description": "Water Outage"},
    ]

    power_match, _ = _best_threat_match(threats, "Power Outage / electrical supply failure")
    water_match, _ = _best_threat_match(threats, "Water Outage / mains supply failure")

    assert power_match["id"] != 1 or water_match["id"] != 2


def test_empty_description_does_not_win_by_default():
    """The root cause of the original bug: matching against a threat with an empty description
    scores 0 in SequenceMatcher, which isn't just a false "unmatched" - it can let a different,
    unrelated row win the comparison outright. Some sites (e.g. Richmond) have bare single-word
    categories like "Violent Crime" with no natural category/description split, leaving
    description empty, so this case is real, not hypothetical."""
    threats = [
        {"id": 1, "category": "Violent Crime", "description": ""},
        {"id": 2, "category": "Utility Failure", "description": "Power Outage"},
    ]

    match, score = _best_threat_match(threats, "Power Outage / electrical supply failure")

    assert match["id"] == 2
    assert score > 0


def test_normalize_strips_punctuation_and_case():
    assert _normalize("Power Outage: Electrical Supply Failure!") == "power outage electrical supply failure"
    assert _normalize("") == ""
    assert _normalize(None) == ""
