"""Explain the 24-hour hit-rate gap between users with short and long watch histories.

scripts.m3.fairness reports the gap. This splits it by whether the user started any movie in the
24 hours, and by whether their list was the single most common list. Responses are not tagged with
the path that made them in the archive, so the most common list stands in for the popularity fallback.
"""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.m3.fairness import read_cohort
from scripts.m3.feedback import FOLLOW_UP, as_utc, read_watches, utc_time
from scripts.online_eval.evaluate import sha256

BANDS = ((0, "0"), (1, "1"), (4, "2-4"), (9, "5-9"))


def band_of(history):
    return next((name for upper, name in BANDS if history <= upper), "10+")


def describe(users, exposures, history, watched, hits, common):
    count = len(users)
    started = sum(user in watched for user in users)
    hit = sum(user in hits for user in users)
    same = [user for user in users if exposures[user][1] == common]
    same_hit = sum(user in hits for user in same)
    return {
        "users": count,
        "hits": hit,
        "hit_rate": hit / count if count else None,
        "started_any_movie_rate": started / count if count else None,
        "hit_rate_among_users_who_started_a_movie": hit / started if started else None,
        "share_given_most_common_list": len(same) / count if count else None,
        "hit_rate_most_common_list": same_hit / len(same) if same else None,
        "hit_rate_other_lists": (hit - same_hit) / (count - len(same)) if count > len(same) else None,
    }


def analyze(cohort, watches):
    """Split users by movies first watched before their first timely answer."""
    exposures = {user: row.first_success for user, row in cohort.items() if row.first_success}
    if not exposures:
        raise ValueError("No user in the window received a timely answer")
    history, watched, hits = Counter(), set(), set()
    for time, user, movie in watches:
        if user not in exposures:
            continue
        shown_at, movies = exposures[user]
        if time < shown_at:
            history[user] += 1
        elif shown_at < time <= shown_at + FOLLOW_UP:
            watched.add(user)
            if movie in movies:
                hits.add(user)
    lists = Counter(movies for _, movies in exposures.values())
    common, common_users = lists.most_common(1)[0]
    groups = {"all": list(exposures)}
    for user in exposures:
        groups.setdefault(f"history {band_of(history[user])}", []).append(user)
        groups.setdefault("history 0-1" if history[user] <= 1 else "history 2+", []).append(user)
    table = {name: describe(users, exposures, history, watched, hits, common)
             for name, users in sorted(groups.items())}
    return {"distinct_lists": len(lists), "users_given_most_common_list": common_users, "groups": table}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--watches", required=True, type=Path)
    parser.add_argument("--start", required=True, type=utc_time)
    parser.add_argument("--end", required=True, type=utc_time)
    parser.add_argument("--sample-percent", type=float, default=100)
    args = parser.parse_args()
    cohort = read_cohort(args.requests, args.start, args.end, args.sample_percent)
    result = {
        "start_utc": as_utc(args.start), "end_utc_exclusive": as_utc(args.end), "follow_up_hours": 24,
        "sample_percent": args.sample_percent,
        "requests_sha256": sha256(args.requests), "watches_sha256": sha256(args.watches),
        **analyze(cohort, read_watches(args.watches)),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
