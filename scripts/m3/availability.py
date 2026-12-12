"""Summarize Kafka-observed serving availability before a submission timestamp."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import gzip
import json
import math
from pathlib import Path

from scripts.data.kafka_parser import ParseFailure, RecommendationEvent, iter_events, parse_timestamp
from scripts.data.schema import check_recommendation_list


MINUTE = timedelta(minutes=1)
WINDOW = timedelta(hours=72)
LATENCY_LIMIT_MS = 800
CSV_FIELDS = {"ts", "status", "results", "response_time"}


@dataclass(frozen=True)
class Attempt:
    timestamp: datetime | None
    status: int | None = None
    movies: tuple[str, ...] = ()
    latency_ms: float | None = None


def request_time(value: str | None) -> datetime | None:
    """Read Kafka timestamps as UTC, allowing explicit offsets in CSV exports."""
    if not value:
        return None
    try:
        return parse_timestamp(value)
    except ValueError:
        try:
            timestamp = datetime.fromisoformat(value)
        except ValueError:
            return None
        return timestamp.astimezone(timezone.utc) if timestamp.utcoffset() is not None else None


def submission_time(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected ISO 8601 date and time with a UTC offset") from exc
    if timestamp.utcoffset() is None:
        raise argparse.ArgumentTypeError("supply an explicit UTC offset, such as Z or -06:00")
    return timestamp.astimezone(timezone.utc)


def read_csv_attempts(handle):
    rows = csv.DictReader(handle, strict=True)
    if missing := CSV_FIELDS.difference(rows.fieldnames or []):
        raise ValueError(f"missing request CSV columns: {', '.join(sorted(missing))}")
    for row in rows:
        timestamp = request_time(row["ts"])
        try:
            status = int(row["status"] or "")
            latency = float(row["response_time"] or "")
        except ValueError:
            yield Attempt(timestamp)
            continue
        if None in row or any(row[name] is None for name in CSV_FIELDS):
            yield Attempt(timestamp)
            continue
        results = row["results"]
        movies = tuple(item.strip() for item in results.split(",")) if results else ()
        yield Attempt(timestamp, status, movies, latency)


def read_raw_attempts(handle):
    for event in iter_events(handle):
        if isinstance(event, RecommendationEvent):
            yield Attempt(event.timestamp, event.status, event.results, event.response_time_ms)
        elif isinstance(event, ParseFailure):
            fields = event.line.split(",", 2)
            if len(fields) == 3 and fields[2].startswith("recommendation request "):
                yield Attempt(request_time(fields[0]))


def classify(attempt: Attempt) -> str:
    if attempt.status is None or not 0 <= attempt.status <= 599:
        return "invalid_telemetry"
    if attempt.status != 200:
        return "non_200"
    latency = attempt.latency_ms
    if latency is None or not math.isfinite(latency) or latency < 0:
        return "invalid_telemetry"
    if check_recommendation_list(attempt.movies):
        return "invalid_recommendations"
    if latency >= LATENCY_LIMIT_MS:
        return "over_deadline"
    return "timely_success"


def summarize(attempts, submission: datetime) -> dict:
    """Bin exact elapsed minutes in [submission - 72 hours, submission)."""
    if submission.utcoffset() is None:
        raise ValueError("submission must have a UTC offset")
    submission = submission.astimezone(timezone.utc)
    start = submission - WINDOW
    minute_count = WINDOW // MINUTE
    observed_minutes = set()
    successful_minutes = set()
    outcomes = Counter(dict.fromkeys(
        ("timely_success", "over_deadline", "non_200", "invalid_recommendations", "invalid_telemetry"), 0
    ))
    statuses = Counter()
    untimed = 0
    valid_latencies = []

    for attempt in attempts:
        if attempt.timestamp is None:
            untimed += 1
            continue
        if not start <= attempt.timestamp < submission:
            continue
        minute = (attempt.timestamp - start) // MINUTE
        observed_minutes.add(minute)
        outcome = classify(attempt)
        outcomes[outcome] += 1
        if attempt.status is not None and 0 <= attempt.status <= 599:
            statuses[str(attempt.status)] += 1
        if outcome == "timely_success":
            successful_minutes.add(minute)
        if outcome in {"timely_success", "over_deadline"}:
            valid_latencies.append(attempt.latency_ms)

    valid_latencies.sort()

    def latency_percentile(fraction):
        if not valid_latencies:
            return None
        return valid_latencies[math.ceil(fraction * len(valid_latencies)) - 1]

    in_window = outcomes.total()
    return {
        "window_start_utc": start.isoformat(),
        "submission_utc": submission.isoformat(),
        "deadline_ms_exclusive": LATENCY_LIMIT_MS,
        "requests_in_window": in_window,
        "statuses": dict(sorted(statuses.items(), key=lambda item: int(item[0]))),
        "outcomes": dict(outcomes),
        "fraction_of_attempts_timely": outcomes["timely_success"] / in_window if in_window else None,
        "valid_200_latency_ms": {"p95": latency_percentile(.95), "p99": latency_percentile(.99)},
        "minutes": {
            "total": minute_count,
            "with_timely_success": len(successful_minutes),
            "with_attempts_without_timely_success": len(observed_minutes - successful_minutes),
            "without_observed_attempts": minute_count - len(observed_minutes),
            "fraction_with_timely_success": len(successful_minutes) / minute_count,
        },
        "request_rows_without_usable_time_in_input": untimed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requests", type=Path, help="frozen request CSV or raw Kafka capture (plain or gzip)")
    parser.add_argument("--format", choices=("csv", "raw"), default="csv")
    parser.add_argument("--submission", required=True, type=submission_time, help="ISO 8601 with explicit offset")
    args = parser.parse_args()

    opener = gzip.open if args.requests.suffix == ".gz" else open
    reader = read_raw_attempts if args.format == "raw" else read_csv_attempts
    try:
        with opener(args.requests, "rt", encoding="utf-8", newline="") as handle:
            report = summarize(reader(handle), args.submission)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Availability report failed: {exc}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
