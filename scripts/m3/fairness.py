"""Compare 24-hour hits and serving timeliness across sampled user cohorts."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import time

from scripts.data.api_client import ApiError, ApiUnavailable, MetadataClient
from scripts.data.ids import is_valid_user_id
from scripts.data.schema import SchemaError
from scripts.m3.availability import Attempt, classify
from scripts.m3.feedback import FOLLOW_UP, as_utc, read_watches, utc_time
from scripts.online_eval.evaluate import hour_of, open_csv, sha256


@dataclass
class Observation:
    first_attempt: datetime
    timely: bool
    first_success: tuple[datetime, tuple[str, ...]] | None = None
    history: int = 0
    hit: bool = False


def sampled(user, percentage):
    seed = hashlib.blake2b(user.encode("ascii"), digest_size=8, person=b"team04-fairness").digest()
    return int.from_bytes(seed, "big") < percentage / 100 * (1 << 64)


def read_cohort(requests, start, end, percentage):
    observations = {}
    covered = set()
    first = latest = None
    with open_csv(requests) as handle:
        rows = csv.DictReader(handle)
        if not {"ts", "user_id", "status", "results", "response_time"}.issubset(rows.fieldnames or ()):
            raise ValueError("Requests require ts, user_id, status, results and response_time")
        for row in rows:
            time = utc_time(row["ts"])
            first = time if first is None else min(first, time)
            latest = time if latest is None else max(latest, time)
            if start <= time <= end + FOLLOW_UP:
                covered.add(hour_of(time))
            if not start <= time < end:
                continue
            user = row["user_id"]
            if not is_valid_user_id(user) or not sampled(user, percentage):
                continue
            movies = tuple(movie.strip() for movie in (row["results"] or "").split(","))
            try:
                timely = classify(Attempt(time, int(row["status"]), movies, float(row["response_time"]))) == "timely_success"
            except (ValueError, TypeError):
                timely = False
            record = observations.setdefault(user, Observation(time, timely))
            if time < record.first_attempt:
                record.first_attempt, record.timely = time, timely
            if timely and (record.first_success is None or time < record.first_success[0]):
                record.first_success = (time, movies)
    expected = set(range(hour_of(start), hour_of(end + FOLLOW_UP - timedelta(microseconds=1)) + 1))
    if first is None or first > start or latest < end + FOLLOW_UP or expected - covered:
        raise ValueError("Request coverage must span the analysis and each UTC hour through 24-hour follow-up")
    if not observations:
        raise ValueError("No sampled users requested recommendations in that interval")
    return observations


def join_watches(observations, watches):
    for time, user, movie in watches:
        record = observations.get(user)
        if record is None:
            continue
        if time < record.first_attempt:
            record.history += 1
        if record.first_success is not None:
            exposure, movies = record.first_success
            if exposure < time <= exposure + FOLLOW_UP and movie in movies:
                record.hit = True


def load_metadata(path, users):
    profiles = {}
    with open_csv(path) as handle:
        rows = csv.DictReader(handle)
        if not {"user_id", "age", "gender"}.issubset(rows.fieldnames or ()):
            raise ValueError("Metadata requires user_id, age and gender")
        for row in rows:
            user = row["user_id"]
            if user not in users:
                continue
            try:
                age = int(row["age"] or "")
            except ValueError:
                age = None
            gender = (row["gender"] or "").strip().upper()
            band = next((name for upper, name in [(17, "under 18"), (24, "18–24"), (44, "25–44"),
                                                    (64, "45–64"), (120, "65+")] if age and 0 < age <= upper), None)
            profile = (band, gender if gender in {"M", "F"} else None)
            if user in profiles and profiles[user] != profile:
                raise ValueError("Conflicting group attributes for a sampled user")
            profiles[user] = profile
    return profiles


def export_metadata(users, base_url, output, delay):
    """Fetch the two attributes needed for the audit through the approved course tunnel."""
    client = MetadataClient(base_url=base_url, timeout=2, retries=1)
    failed = 0
    with output.open("x", encoding="utf-8", newline="") as handle:
        output.chmod(0o600)
        writer = csv.writer(handle)
        writer.writerow(["user_id", "age", "gender"])
        for user in users:
            try:
                profile = client.get_user(user)
            except ApiUnavailable:
                failed += 1
                if failed >= 5:
                    raise ValueError("Metadata feed unavailable five times. Check the course tunnel.")
            except (ApiError, SchemaError):
                failed = 0
            else:
                failed = 0
                if profile is not None:
                    writer.writerow([user, profile.age, profile.gender])
            time.sleep(delay)
    return dict(client.stats)


def summarize(outcomes, minimum):
    totals = Counter()
    successes = Counter()
    missing = 0
    for group, outcome in outcomes:
        if group is None:
            missing += 1
        elif outcome is not None:
            totals[group] += 1
            successes[group] += outcome
    groups = {}
    for group, count in sorted(totals.items()):
        if count < minimum:
            continue
        rate = successes[group] / count
        z = 1.96
        scale = 1 + z ** 2 / count
        center = (rate + z ** 2 / (2 * count)) / scale
        radius = z * math.sqrt(rate * (1 - rate) / count + z ** 2 / (4 * count ** 2)) / scale
        groups[group] = {
            "users": count, "successes": successes[group], "rate": rate,
            "wilson_95": [max(0.0, center - radius), min(1.0, center + radius)],
        }
    rates = [group["rate"] for group in groups.values()]
    return {
        "groups": groups,
        "missing_attribute_users": missing,
        "suppressed_groups": len(totals) - len(groups),
        "observed_rate_gap": max(rates) - min(rates) if len(rates) >= 2 else None,
    }


def run(requests, watches, metadata, start, end, percentage, minimum):
    if not start < end or not 0 < percentage <= 100 or minimum < 1:
        raise ValueError("Require start before end, sample percentage in (0, 100] and positive minimum group size")
    cohort = read_cohort(requests, start, end, percentage)
    join_watches(cohort, read_watches(watches))
    output = {
        "start_utc": as_utc(start), "end_utc_exclusive": as_utc(end), "follow_up_hours": 24,
        "sample_percent": percentage, "minimum_group_users": minimum, "sampled_users": len(cohort),
        "requests_sha256": sha256(requests), "watches_sha256": sha256(watches),
    }
    if metadata:
        profiles = load_metadata(metadata, cohort)
        output.update(
            scope="Available user metadata",
            metadata_sha256=sha256(metadata),
            age_band_hit_rate=summarize(
                ((profiles.get(user, (None, None))[0], row.hit if row.first_success else None)
                 for user, row in cohort.items()), minimum),
            gender_timeliness=summarize(
                ((profiles.get(user, (None, None))[1], row.timely) for user, row in cohort.items()), minimum),
        )
    else:
        labels = {user: "0–1 earlier watch pairs" if row.history <= 1 else "2+ earlier watch pairs"
                  for user, row in cohort.items()}
        output.update(
            scope="History-depth rehearsal without protected attributes",
            history_depth_hit_rate=summarize(
                ((labels[user], row.hit if row.first_success else None) for user, row in cohort.items()), minimum),
            history_depth_timeliness=summarize(
                ((labels[user], row.timely) for user, row in cohort.items()), minimum),
        )
    return output, cohort


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--watches", required=True, type=Path)
    parser.add_argument("--start", required=True, type=utc_time)
    parser.add_argument("--end", required=True, type=utc_time)
    parser.add_argument("--metadata", type=Path, help="authorized CSV with user_id,age,gender")
    parser.add_argument("--sample-percent", type=float, default=2)
    parser.add_argument("--min-group", type=int, default=50)
    parser.add_argument("--export-users", type=Path, help="new private CSV for obtaining course metadata")
    parser.add_argument("--fetch-metadata-to", type=Path, help="new private CSV populated from the approved course tunnel")
    parser.add_argument("--metadata-url", default="http://127.0.0.1:8085")
    parser.add_argument("--metadata-pause", type=float, default=.1, help="seconds between metadata requests")
    args = parser.parse_args()
    if args.metadata and args.fetch_metadata_to:
        parser.error("Supply an existing metadata file or fetch a fresh sample.")
    if args.metadata_pause < 0 or not math.isfinite(args.metadata_pause):
        parser.error("Metadata pause must be finite and nonnegative.")
    try:
        metadata = args.metadata
        status = None
        if args.fetch_metadata_to:
            users = read_cohort(args.requests, args.start, args.end, args.sample_percent)
            metadata = args.fetch_metadata_to
            status = export_metadata(sorted(users), args.metadata_url, metadata, args.metadata_pause)
        result, cohort = run(args.requests, args.watches, metadata, args.start, args.end,
                             args.sample_percent, args.min_group)
        if status is not None:
            result["metadata_api_outcomes"] = status
        if args.export_users:
            with args.export_users.open("x", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["user_id"])
                writer.writerows([user] for user in sorted(cohort))
    except (OSError, csv.Error, ValueError) as exc:
        parser.exit(1, f"Fairness audit failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
