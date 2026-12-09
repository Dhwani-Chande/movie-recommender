import csv
from datetime import timedelta

import pytest

from scripts.m3.feedback import Exposure, build_popularity_head, first_exposures, summarize, utc_time


def test_first_request_is_stable_and_never_uses_a_failed_or_invalid_response(tmp_path):
    path = tmp_path / "requests.csv"
    start = utc_time("2026-11-19T00:00:00Z")
    end = start + timedelta(hours=1)
    with path.open("w") as out:
        writer = csv.writer(out)
        writer.writerow(["ts", "user_id", "status", "results", "response_time"])
        for hour in range(26):
            writer.writerow([start + timedelta(hours=hour), "3", "0", "", "1"])
        writer.writerows([
            [start + timedelta(seconds=50), "1", "200", "latest", "300"],
            [start + timedelta(seconds=10), "1", "200", "z-first", "20"],
            [start + timedelta(seconds=10), "1", "200", "a-first", "25"],
            [start + timedelta(seconds=9), "1", "200", "invalid,id,invalid", "30"],
        ])
    exposures, quality = first_exposures(path, start, end)
    assert exposures == {"1": Exposure(start + timedelta(seconds=10), ("a-first",), 25)}
    assert quality["same_timestamp_ties_resolved"] == 1
    assert quality["invalid_success_rows_considered_for_selection"] == 1

    with pytest.raises(ValueError, match="coverage"):
        first_exposures(path, start, end + timedelta(hours=1))


def test_reference_intervals_and_join_use_only_strictly_later_watches(tmp_path):
    path = tmp_path / "watches.csv"
    start = utc_time("2026-11-19T00:00:00Z")
    with path.open("w") as out:
        writer = csv.writer(out)
        writer.writerow(["first_ts", "user_id", "movie_id"])
        writer.writerows([
            [start - timedelta(seconds=1), "1", "head"],
            [start - timedelta(seconds=2), "2", "head"],
            [start, "2", "other"],
        ])
    assert build_popularity_head(path, start - timedelta(hours=24), start, 1) == ["head"]

    one_hour = timedelta(hours=1)
    exposures = {
        "1": Exposure(start, ("head", "tail"), 10),
        "2": Exposure(start, ("other",), 22),
    }
    result = summarize(exposures, [
        (start, "1", "head"),
        (start + 25 * one_hour, "1", "other"),
        (start + one_hour, "1", "off-list"),
        (start + 24 * one_hour, "1", "tail"),
        (start + one_hour, "2", "head"),
    ], {"head"})
    assert result["head_slot_share"] == pytest.approx(1 / 3)
    assert result["next_start_head_share"] == 0.5
    assert result["first_response_24h_hit_rate"] == 0.5
    assert result["first_response_p95_ms"] == 22
