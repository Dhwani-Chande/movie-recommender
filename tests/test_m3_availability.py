import argparse
from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest

from scripts.m3.availability import (
    Attempt,
    read_csv_attempts,
    read_raw_attempts,
    submission_time,
    summarize,
)


def test_72_hours_are_elapsed_minutes_and_end_is_exclusive():
    end = submission_time("2026-12-11T20:00:30-06:00")
    start = end - timedelta(hours=72)
    attempts = [
        Attempt(start - timedelta(microseconds=1), 200, ("alien+1979",), 1),
        Attempt(start, 200, ("alien+1979",), 799.9),
        Attempt(start + timedelta(seconds=59), 400, (), 12),
        Attempt(start + timedelta(minutes=1), 200, ("alien+1979",), 800),
        Attempt(start + timedelta(minutes=2), 200, ("a+1", "a+1"), 12),
        Attempt(end - timedelta(microseconds=1), 200, ("alien+1979",), 30),
        Attempt(end, 200, ("alien+1979",), 1),
        Attempt(None, 200, ("alien+1979",), 1),
    ]
    report = summarize(attempts, end)

    assert report["window_start_utc"] == "2026-12-09T02:00:30+00:00"
    assert report["submission_utc"] == "2026-12-12T02:00:30+00:00"
    assert report["requests_in_window"] == 5
    assert report["outcomes"] == {
        "timely_success": 2,
        "over_deadline": 1,
        "non_200": 1,
        "invalid_recommendations": 1,
        "invalid_telemetry": 0,
    }
    assert report["fraction_of_attempts_timely"] == 2 / 5
    assert report["minutes"] == {
        "total": 4320,
        "with_timely_success": 2,
        "with_attempts_without_timely_success": 2,
        "without_observed_attempts": 4316,
        "fraction_with_timely_success": 2 / 4320,
    }
    assert report["valid_200_latency_ms"] == {"p95": 800, "p99": 800}
    assert report["request_rows_without_usable_time_in_input"] == 1


def test_csv_handles_quoted_lists_timestamp_offsets_and_malformed_rows():
    data = StringIO(
        'ts,user_id,server,status,results,response_time\n'
        '2026-12-11T12:00:00.5555555,1,x,200,"alien+1979, up+2009",37\n'
        '2026-12-11T12:01:00+00:00,1,x,200,alien+1979,NaN\n'
        '2026-12-11T12:02:00Z,1,x,0,"failure, timeout",800\n'
        '2026-12-11T12:03:00,1,x,bad-status,,4\n'
        'bad-time,1,x,0,timeout,800\n'
    )
    report = summarize(read_csv_attempts(data), submission_time("2026-12-11T13:00:00Z"))
    assert report["statuses"] == {"0": 1, "200": 2}
    assert report["outcomes"]["timely_success"] == 1
    assert report["outcomes"]["invalid_telemetry"] == 2
    assert report["outcomes"]["non_200"] == 1
    assert report["request_rows_without_usable_time_in_input"] == 1


def test_raw_kafka_rejoins_errors_and_counts_timestamped_truncation():
    data = StringIO(
        '2026-12-11T15:00:01,1,GET /data/m/alien+1979/0.mpg\n'
        '2026-12-11T15:00:02,1,recommendation request team:8082, status 200, result: alien+1979, 2 ms\n'
        '2026-12-11T15:00:03,1,recommendation request team:8082, status 400, result: movie x\n'
        ' not found, 3 ms\n'
        '2026-12-11T15:00:04,1,recommendation request team:8082, status 200, result: truncated\n'
    )
    report = summarize(read_raw_attempts(data), submission_time("2026-12-11T16:00:00Z"))
    assert report["requests_in_window"] == 3
    assert report["outcomes"]["timely_success"] == 1
    assert report["outcomes"]["non_200"] == 1
    assert report["outcomes"]["invalid_telemetry"] == 1


def test_no_attempts_are_no_evidence():
    report = summarize([], datetime(2026, 12, 11, tzinfo=timezone.utc))
    assert report["fraction_of_attempts_timely"] is None
    assert report["valid_200_latency_ms"] == {"p95": None, "p99": None}
    assert report["minutes"]["without_observed_attempts"] == 4320
    assert report["minutes"]["fraction_with_timely_success"] == 0


def test_reject_ambiguous_submission_and_wrong_csv_schema():
    with pytest.raises(argparse.ArgumentTypeError):
        submission_time("2026-12-11T20:00:00")
    with pytest.raises(ValueError, match="missing request CSV columns"):
        list(read_csv_attempts(StringIO("ts,foo\n")))
