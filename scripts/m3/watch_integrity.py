"""Review historical hourly watch concentration without collecting user identifiers."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from scripts.m3.feedback import as_utc, read_watches, utc_time
from scripts.online_eval.evaluate import sha256

MIN_TITLE_STARTS = 100
MIN_HOURLY_SHARE = 0.01
MIN_SHARE_RATIO = 3
REFERENCE_SHARE_FLOOR = 0.001


def hourly_counts(path, start, end):
    counts = defaultdict(Counter)
    for time, _, movie in read_watches(path):
        if start <= time < end:
            counts[time.replace(minute=0, second=0, microsecond=0)][movie] += 1
    return counts


def review(reference, observed):
    reference_by_hour = defaultdict(Counter)
    for hour, titles in reference.items():
        reference_by_hour[hour.hour].update(titles)
    reference_totals = {hour: counts.total() for hour, counts in reference_by_hour.items()}
    fields = {
        "movie_hours_checked": 0,
        "flagged_movie_hours": 0,
        "hours_with_a_flag": 0,
        "peak_single_title_hour_share": 0.0,
        "largest_flagged_movie_hour": None,
    }
    for hour, counts in sorted(observed.items()):
        total = counts.total()
        flagged = False
        ref_counts = reference_by_hour[hour.hour]
        ref_total = reference_totals[hour.hour]
        for movie, count in counts.items():
            fields["movie_hours_checked"] += 1
            share = count / total
            fields["peak_single_title_hour_share"] = max(fields["peak_single_title_hour_share"], share)
            reference_share = ref_counts[movie] / ref_total
            ratio = share / max(reference_share, REFERENCE_SHARE_FLOOR)
            if count < MIN_TITLE_STARTS or share < MIN_HOURLY_SHARE or ratio < MIN_SHARE_RATIO:
                continue
            fields["flagged_movie_hours"] += 1
            flagged = True
            largest = fields["largest_flagged_movie_hour"]
            if largest is None or share > largest["observed_share"]:
                fields["largest_flagged_movie_hour"] = {
                    "hour_utc": as_utc(hour), "observed_starts": count, "hour_total_starts": total,
                    "observed_share": share, "reference_share": reference_share,
                    "ratio_with_reference_floor": ratio,
                }
        fields["hours_with_a_flag"] += flagged
    return fields


def run(path, reference_start, observed_start, end):
    if not reference_start + timedelta(days=1) <= observed_start < end:
        raise ValueError("Require at least one reference day before the observation window")
    if any(t != t.replace(minute=0, second=0, microsecond=0) for t in (reference_start, observed_start, end)):
        raise ValueError("Use whole UTC hours for all three boundaries")
    counts = hourly_counts(path, reference_start, end)
    expected_hours = (end - reference_start) // timedelta(hours=1)
    if len(counts) != expected_hours:
        raise ValueError("Every reference and observed UTC hour must contain watch starts")
    reference = {time: rows for time, rows in counts.items() if time < observed_start}
    observed = {time: rows for time, rows in counts.items() if time >= observed_start}
    return {
        "input": {"name": path.name, "sha256": sha256(path)},
        "reference_start_utc": as_utc(reference_start),
        "observed_start_utc": as_utc(observed_start),
        "observed_end_utc_exclusive": as_utc(end),
        "reference_hours": len(reference),
        "observed_hours": len(observed),
        "reference_watch_pairs": sum(rows.total() for rows in reference.values()),
        "observed_watch_pairs": sum(rows.total() for rows in observed.values()),
        "decision_rule": {
            "min_title_starts_per_hour": MIN_TITLE_STARTS,
            "min_title_share_of_hour": MIN_HOURLY_SHARE,
            "min_ratio_to_reference_same_utc_hour_of_day": MIN_SHARE_RATIO,
            "reference_share_floor": REFERENCE_SHARE_FLOOR,
        },
        "results": review(reference, observed),
        "scope": "Deduplicated first watch per user and title in the snapshot. Concentration alone cannot identify manipulated watches.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watches", type=Path, required=True)
    parser.add_argument("--reference-start", type=utc_time, required=True)
    parser.add_argument("--start", type=utc_time, required=True)
    parser.add_argument("--end", type=utc_time, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args.watches, args.reference_start, args.start, args.end)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
