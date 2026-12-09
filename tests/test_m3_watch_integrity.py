from collections import Counter

import pytest

from scripts.m3.feedback import utc_time
from scripts.m3.watch_integrity import review, run


def test_review_uses_time_of_day_and_releases_no_identifiers():
    reference = {
        utc_time("2026-11-16T00:00:00Z"): Counter({"stable-title": 300, "other-title": 10, "rest": 9690}),
        utc_time("2026-11-16T01:00:00Z"): Counter({"other-title": 2000, "rest": 8000}),
    }
    observed = {
        utc_time("2026-11-19T00:00:00Z"): Counter({"stable-title": 300, "other-title": 140, "rest": 9560}),
    }
    results = review(reference, observed)
    assert results["movie_hours_checked"] == 3
    assert results["flagged_movie_hours"] == 1
    assert results["hours_with_a_flag"] == 1
    assert results["largest_flagged_movie_hour"]["reference_share"] == pytest.approx(0.001)
    assert results["largest_flagged_movie_hour"]["ratio_with_reference_floor"] == pytest.approx(14)
    assert "other-title" not in str(results)


def test_reject_partial_watch_coverage(tmp_path):
    watches = tmp_path / "watches.csv"
    watches.write_text("first_ts,user_id,movie_id\n2026-11-16T00:00:00,1,film\n")
    with pytest.raises(ValueError, match="Every reference and observed UTC hour"):
        run(watches, utc_time("2026-11-16"), utc_time("2026-11-17"), utc_time("2026-11-18"))
