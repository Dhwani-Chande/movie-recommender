"""Compare the first eligible production exposure per user after a 10-hour follow-up."""

import argparse
import csv
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

from scipy.stats import fisher_exact
from scipy.stats.contingency import odds_ratio

from scripts.data.ids import is_valid_user_id
from scripts.data.schema import check_recommendation_list
from scripts.m3.cohort import Cohort, arm_for, token_for
from scripts.m3.feedback import Exposure, FOLLOW_UP, as_utc, read_watches, utc_time
from scripts.m3.provenance import MARKER
from scripts.online_eval.evaluate import hour_of, open_csv
from datetime import timedelta
FOLLOW_UP = timedelta(hours=10)


def read_exposures(log, cohort):
    """Keep the first audited response per enrolled user and enforce the pinned release."""
    first = {}
    for line in log:
        _, marker, entry = line.partition(MARKER)
        if not marker:
            continue
        row = json.loads(entry)
        experiment = row.get("experiment", {})
        if experiment.get("id") != cohort.study:
            continue
        user = row["user_token"]
        if (experiment.get("cohort_sha256") != cohort.digest or row["model_sha256"] != cohort.model_sha256
                or user not in cohort.genres or experiment.get("arm") != arm_for(cohort.key, cohort.study, user)):
            raise ValueError("Audit record does not match the fixed enrollment, arm or model")
        stamp = utc_time(row["served_at_utc"])
        if not utc_time(cohort.start.isoformat()) <= stamp < utc_time(cohort.end.isoformat()):
            continue
        if user not in first or stamp < first[user][0]:
            first[user] = (stamp, row["response_sha256"], experiment["arm"], row["ranking"])
    return first


def join_kafka(path, cohort, first):
    """Join unique timely echoes and count uncertain exposures separately."""
    start, end = (utc_time(stamp.isoformat()) for stamp in (cohort.start, cohort.end))
    required_end = end + FOLLOW_UP
    coverage = set()
    matches = defaultdict(list)
    arms = defaultdict(Counter)
    user_tokens = {}
    latest = None
    with open_csv(path) as handle:
        rows = csv.DictReader(handle)
        if not {"ts", "user_id", "status", "results", "response_time"}.issubset(rows.fieldnames or ()):
            raise ValueError("Kafka export requires ts, user_id, status, results and response_time")
        for row in rows:
            stamp = utc_time(row["ts"])
            if latest is None or stamp > latest:
                latest = stamp
            if hour_of(start) <= hour_of(stamp) <= hour_of(required_end):
                coverage.add(hour_of(stamp))
            user = row["user_id"]
            if not start <= stamp < end or row["status"] != "200" or not is_valid_user_id(user):
                continue
            token = user_tokens.get(user)
            if token is None:
                token = token_for(cohort.key, user)
                if token in first:
                    user_tokens[user] = token
            tracked = first.get(token)
            if tracked is None or abs((stamp - tracked[0]).total_seconds()) > 2:
                continue
            movies = tuple(movie.strip() for movie in row["results"].split(","))
            latency = float(row["response_time"])
            if not 0 <= latency < 800 or check_recommendation_list(movies):
                continue
            if hashlib.sha256(",".join(movies).encode()).hexdigest() == tracked[1]:
                matches[token].append(Exposure(stamp, movies, latency))
    expected = range(hour_of(start), hour_of(required_end))
    if latest is None or latest < required_end or any(hour not in coverage for hour in expected):
        raise ValueError("Kafka requests do not cover enrollment and the full follow-up")
    assignments = {user: (arm, stamp) for user, (stamp, _, arm, _) in first.items()}
    exposures = {}
    for user, (_, _, arm, ranking) in first.items():
        matches_for_user = matches[user]
        key = "matched" if len(matches_for_user) == 1 else "ambiguous" if matches_for_user else "unmatched"
        arms[arm][key] += 1
        if key == "matched":
            echo = matches_for_user[0]
            assignments[user] = (arm, echo.time)
            exposures[user] = echo
            arms[arm]["genre_ranked" if ranking == "cold_start" else "popularity_ranked"] += 1
    token_to_user = {token: user for user, token in user_tokens.items() if token in exposures}
    return assignments, exposures, token_to_user, dict(arms)


def wilson(hits, count):
    rate = hits / count
    z = 1.95996398454
    scale = 1 + z * z / count
    center = (rate + z * z / (2 * count)) / scale
    margin = z / scale * math.sqrt(rate * (1 - rate) / count + z * z / (4 * count * count))
    return max(0, center - margin), min(1, center + margin)


def compare(assignments, exposures, watches):
    exposed = {}
    totals = Counter()
    enrolled = Counter(arm for arm, _ in assignments.values())
    for user, (arm, assigned_at) in assignments.items():
        exposure = exposures.get(user)
        if exposure is not None and assigned_at <= exposure.time:
            totals[arm] += 1
            exposed[user] = exposure
    hits = set()
    for stamp, user, movie in watches:
        exposure = exposed.get(user)
        if exposure and exposure.time < stamp <= exposure.time + FOLLOW_UP and movie in exposure.movies:
            hits.add(user)
    hit_counts = Counter(assignments[user][0] for user in hits)
    groups = {
        arm: {"assigned": enrolled[arm], "scored": totals[arm], "hits": hit_counts[arm]}
        for arm in ("control", "treatment")
    }
    if not (totals["control"] and totals["treatment"]):
        return {"arms": groups, "outcome": "insufficient eligible observations"}
    control_rate = hit_counts["control"] / totals["control"]
    treatment_rate = hit_counts["treatment"] / totals["treatment"]
    table = [
        [hit_counts[arm], totals[arm] - hit_counts[arm]]
        for arm in ("treatment", "control")
    ]
    estimate = odds_ratio(table)
    interval = estimate.confidence_interval()
    control_low, control_high = wilson(hit_counts["control"], totals["control"])
    treatment_low, treatment_high = wilson(hit_counts["treatment"], totals["treatment"])
    difference = treatment_rate - control_rate
    return {
        "arms": groups,
        "outcome": "scored",
        "control_hit_rate": control_rate,
        "treatment_hit_rate": treatment_rate,
        "difference_percentage_points": 100 * difference,
        "difference_ci_95_percentage_points": [
            100 * (difference - math.hypot(treatment_rate - treatment_low, control_high - control_rate)),
            100 * (difference + math.hypot(treatment_high - treatment_rate, control_rate - control_low)),
        ],
        "fisher_two_sided_p": float(fisher_exact(table).pvalue),
        "odds_ratio_ci_95": [
            bound if float("-inf") < bound < float("inf") else None
            for bound in (interval.low, interval.high)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("cohort", "audit_log", "requests", "watches"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    try:
        key = os.environ.get("M3_PROVENANCE_KEY", "").encode()
        if len(key) < 32:
            raise ValueError("Load the private experiment key from the serving environment")
        cohort = Cohort(args.cohort, key)
        with args.audit_log.open(encoding="utf-8") as source:
            first = read_exposures(source, cohort)
        assignments, exposures, users, quality = join_kafka(args.requests, cohort, first)
        eligible_tokens = {user: token for token, user in users.items()}
        watch_rows = ((stamp, eligible_tokens[user], movie)
                      for stamp, user, movie in read_watches(args.watches) if user in eligible_tokens)
        result = compare(assignments, exposures, watch_rows if eligible_tokens else ())
    except (OSError, ValueError, KeyError, csv.Error) as error:
        parser.error(str(error))
    result["experiment"] = cohort.study
    result["eligible_from_description_feed"] = dict(Counter(
        arm_for(cohort.key, cohort.study, user) for user in cohort.genres
    ))
    result["match_quality"] = quality
    result["enrollment_utc"] = [cohort.start.isoformat(), cohort.end.isoformat()]
    result["full_follow_up_at_utc"] = as_utc(utc_time(cohort.end.isoformat()) + FOLLOW_UP)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
