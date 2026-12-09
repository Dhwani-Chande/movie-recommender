from scripts.m3.discovery import discover


def test_discovery_preserves_order_and_checks_watched_and_served():
    original = [f"film-{i}" for i in range(20)]
    revised = discover(original, {"seen"}, ["seen", "film-4", "unseen"])
    assert revised == [*original[:19], "unseen"]
    assert original[-1] == "film-19"


def test_discovery_keeps_short_lists_and_no_eligible_choice():
    short = ["film"]
    assert discover(short, set(), ["unseen"]) is short
    full = [f"film-{i}" for i in range(20)]
    assert discover(full, {"seen"}, ["seen", "film-19"]) is full
