"""Measure the concentration of served movie slots and subsequent watch starts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.data.ids import is_valid_movie_id, is_valid_user_id
from scripts.data.schema import check_recommendation_list
from scripts.m3.cohort import token_for
from scripts.m3.provenance import MARKER
from scripts.online_eval.evaluate import hour_of, open_csv, sha256

FOLLOW_UP = timedelta(hours=24)


@dataclass(frozen=True)
class Exposure:
    time: datetime
    movies: tuple[str, ...]
    latency_ms: float


def utc_time(value: str) -> datetime:
    """Read offset-aware values or naive snapshot timestamps as UTC."""
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.replace(tzinfo=None)


def as_utc(stamp: datetime) -> str:
    return stamp.isoformat() + "Z"


def read_watches(path):
    with open_csv(path) as handle:
        rows = csv.DictReader(handle)
        if not {"first_ts", "user_id", "movie_id"}.issubset(rows.fieldnames or ()):
            raise ValueError("Watches require first_ts, user_id and movie_id")
        for row in rows:
            yield utc_time(row["first_ts"]), row["user_id"], row["movie_id"]


def build_popularity_head(path, start, end, size):
    tallies = Counter()
    for time, _, movie in read_watches(path):
        if start <= time < end and is_valid_movie_id(movie):
            # The snapshot has one row per user and movie.
            tallies[movie] += 1
    if len(tallies) < size:
        raise ValueError(f"Need {size} distinct movies in the reference window")
    return sorted(tallies, key=lambda movie: (-tallies[movie], movie))[:size]


def first_exposures(path, start, end, served_by=None):
    """Keep at most one valid successful response per user."""
    exposures = {}
    active_hours = set()
    first = latest = None
    statuses = Counter()
    invalid = tied = unmatched = 0
    follow_up_end = end + FOLLOW_UP
    with open_csv(path) as handle:
        rows = csv.DictReader(handle)
        required = {"ts", "user_id", "status", "results", "response_time"}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError("Requests require ts, user_id, status, results and response_time")
        for row in rows:
            time = utc_time(row["ts"])
            first = min(first, time) if first is not None else time
            latest = max(latest, time) if latest is not None else time
            if start <= time <= follow_up_end:
                active_hours.add(hour_of(time))
            if not start <= time < end:
                continue
            status = row["status"]
            statuses[status] += 1
            if status != "200":
                continue
            user = row["user_id"]
            movies = tuple(sys.intern(movie.strip()) for movie in row["results"].split(","))
            latency = float(row["response_time"])
            if not is_valid_user_id(user) or check_recommendation_list(movies):
                invalid += 1
                continue
            if not math.isfinite(latency) or latency < 0:
                invalid += 1
                continue
            if served_by is not None and not served_by(user, movies, time):
                unmatched += 1
                continue
            prior = exposures.get(user)
            if prior is not None and prior.time < time:
                continue
            if prior is not None and prior.time == time:
                tied += 1
                # Deterministic when the snapshot does not order events within a timestamp.
                if (prior.movies, prior.latency_ms) <= (movies, latency):
                    continue
            exposures[user] = Exposure(time, movies, latency)
    expected_hours = set(range(hour_of(start), hour_of(follow_up_end - timedelta(microseconds=1)) + 1))
    if first is None or first > start or latest < follow_up_end or expected_hours - active_hours:
        raise ValueError("Request coverage must span the analysis plus 24-hour follow-up, with no empty UTC hours")
    if not exposures:
        raise ValueError("No valid successful responses in the analysis window")
    return exposures, {
        "status_counts": dict(statuses),
        "invalid_success_rows_considered_for_selection": invalid,
        "same_timestamp_ties_resolved": tied,
        "outside_trusted_warm_release_or_unmatched": unmatched,
    }


def warm_releases(log, key, model_sha256, start, end):
    """Match an echoed list to one audited, warm, targeted-version response."""
    traces = defaultdict(list)
    slop = timedelta(seconds=2)
    with log.open(encoding="utf-8") as lines:
        for line in lines:
            _, marker, entry = line.partition(MARKER)
            if marker:
                row = json.loads(entry)
                ts = utc_time(row["served_at_utc"])
                if start - slop <= ts < end + slop:
                    identity = (row["user_token"], row["response_sha256"])
                    traces[identity].append((ts, row["model_sha256"], row["ranking"]))

    def matches(user, movies, ts):
        identity = (token_for(key, user), hashlib.sha256(",".join(movies).encode()).hexdigest())
        nearby = [(digest, ranking) for time, digest, ranking in traces.get(identity, ())
                  if abs(time - ts) <= slop]
        return nearby == [(model_sha256, "model")]

    return matches


def summarize(exposures, watches, head):
    """Join exposures to first subsequent recorded starts and all 24-hour hits."""
    first_watch = {}
    hits = set()
    for time, user, movie in watches:
        exposure = exposures.get(user)
        if exposure is None or not exposure.time < time <= exposure.time + FOLLOW_UP:
            continue
        previous = first_watch.get(user)
        if previous is None or (time, movie) < previous:
            first_watch[user] = (time, movie)
        if movie in exposure.movies:
            hits.add(user)
    exposure_slots = sum(len(exposure.movies) for exposure in exposures.values())
    head_slots = sum(movie in head for exposure in exposures.values() for movie in exposure.movies)
    watched_head = sum(movie in head for _, movie in first_watch.values())
    latencies = sorted(exposure.latency_ms for exposure in exposures.values())
    return {
        "users_with_valid_successful_response": len(exposures),
        "recommended_slots": exposure_slots,
        "slots_in_fixed_popularity_head": head_slots,
        "head_slot_share": head_slots / exposure_slots,
        "distinct_recommended_titles": len({movie for exposure in exposures.values() for movie in exposure.movies}),
        "users_with_next_start_within_24h": len(first_watch),
        "next_starts_in_fixed_popularity_head": watched_head,
        "next_start_head_share": watched_head / len(first_watch) if first_watch else None,
        "users_with_any_recommended_start_within_24h": len(hits),
        "first_response_24h_hit_rate": len(hits) / len(exposures),
        "first_response_p95_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
    }


def run(requests, watches, start, end, reference_start, reference_end, head_size, head_from=None,
        served_by=None, model_sha256=None):
    if start >= end:
        raise ValueError("Analysis start must be before its end")
    if head_from is not None:
        reference = json.loads(head_from.read_text(encoding="utf-8"))["reference"]
        titles = reference["movie_ids"]
        if not titles or len(set(titles)) != len(titles) or not all(is_valid_movie_id(title) for title in titles):
            raise ValueError("The fixed head must contain unique valid movie IDs")
    else:
        if reference_start is None or reference_end is None or not reference_start < reference_end <= start:
            raise ValueError("Supply a reference watch interval that ends by the analysis start, or --head-from")
        if head_size < 1:
            raise ValueError("Head size must be positive")
        titles = build_popularity_head(watches, reference_start, reference_end, head_size)
        reference = {"start_utc": as_utc(reference_start), "end_utc_exclusive": as_utc(reference_end), "movie_ids": titles}
    exposures, quality = first_exposures(requests, start, end, served_by)
    return {
        "inputs": {
            "requests_file": requests.name, "requests_sha256": sha256(requests),
            "watches_file": watches.name, "watches_sha256": sha256(watches),
        },
        "reference": reference,
        "window": {
            "start_utc": as_utc(start), "end_utc_exclusive": as_utc(end),
            "follow_up_hours": FOLLOW_UP / timedelta(hours=1),
            "cohort": ("earliest valid status-200 list per user; unique warm audit match"
                       if served_by else "earliest valid status-200 list per user; all serving paths"),
            **({"model_sha256": model_sha256} if served_by else {}),
            "coverage_check": "request telemetry present in each UTC hour through follow-up",
        },
        "selection": quality,
        "metrics": summarize(exposures, read_watches(watches), set(titles)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=Path, required=True)
    parser.add_argument("--watches", type=Path, required=True)
    parser.add_argument("--start", type=utc_time, required=True)
    parser.add_argument("--end", type=utc_time, required=True)
    parser.add_argument("--reference-start", type=utc_time)
    parser.add_argument("--reference-end", type=utc_time)
    parser.add_argument("--head-size", type=int, default=20)
    parser.add_argument("--head-from", type=Path, help="Reuse the fixed popularity head from an earlier JSON result")
    parser.add_argument("--audit-log", type=Path, help="Private service logs for the warm-user release filter")
    parser.add_argument("--model-sha256", help="Hash of the release used during this comparison window")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.audit_log) != bool(args.model_sha256):
        parser.error("Supply both the audit log and model hash for a warm-user comparison.")
    try:
        served_by = None
        if args.audit_log:
            key = os.environ.get("M3_PROVENANCE_KEY", "").encode()
            if len(key) < 32:
                raise ValueError("Load the private serving key for the audit join.")
            served_by = warm_releases(args.audit_log, key, args.model_sha256, args.start, args.end)
        result = run(
            args.requests, args.watches, args.start, args.end,
            args.reference_start, args.reference_end, args.head_size, args.head_from, served_by, args.model_sha256,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
