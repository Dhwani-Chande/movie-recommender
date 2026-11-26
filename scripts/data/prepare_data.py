#!/usr/bin/env python3
"""Merge raw movielog files and create clean, time-based train/test data.

Parsing and validation come from ``scripts.data.kafka_parser`` and
``scripts.data.schema``, so this script, the snapshot build and the quality
checks agree on what a valid event is. Output columns are unchanged:
``timestamp,user_id,movie_id,event_type,value`` with event_type ``watch``
(value 1) or ``rating`` (value 1-5).
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from pathlib import Path
from typing import Iterable

from scripts.data.kafka_parser import ParseFailure, RateEvent, RecommendationEvent, WatchEvent, iter_events
from scripts.data.schema import check_event

FIELDS = ["timestamp", "user_id", "movie_id", "event_type", "value"]


def to_record(event: WatchEvent | RateEvent) -> dict[str, str]:
    if isinstance(event, WatchEvent):
        event_type, value, key = "watch", "1", str(event.minute)
    else:
        event_type, value, key = "rating", str(event.rating), str(event.rating)
    return {
        "timestamp": event.timestamp.isoformat(),
        "user_id": event.user_id,
        "movie_id": event.movie_id,
        "event_type": event_type,
        "value": value,
        "_key": key,  # minute or rating: two watches of different minutes are different events
    }


def clean_events(lines: Iterable[str], stats: Counter[str]) -> list[dict[str, str]]:
    """Parse, validate and deduplicate one raw file's lines. Updates ``stats`` in place."""
    events = []
    seen: set[tuple[str, ...]] = set()
    for result in iter_events(lines):
        if isinstance(result, ParseFailure):
            stats["malformed"] += 1
            stats[f"malformed.{result.reason}"] += 1
            continue
        if isinstance(result, RecommendationEvent):
            stats["requests_skipped"] += 1
            continue
        if check_event(result):
            stats["invalid"] += 1
            continue
        record = to_record(result)
        key = tuple(record[f] for f in ("timestamp", "user_id", "movie_id", "event_type", "_key"))
        if key in seen:
            stats["exact_duplicates_removed"] += 1
            continue
        seen.add(key)
        events.append(record)
    return events


def write_events(path: Path, events: list[dict[str, str]]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(events)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--test-fraction", type=float, default=0.2)
    args = parser.parse_args(argv)
    if not 0 < args.test_fraction < 1:
        parser.error("--test-fraction must be between 0 and 1")

    raw_files = sorted(args.raw_dir.glob("*.csv"))
    if not raw_files:
        parser.error(f"no raw CSV files found in {args.raw_dir}")

    stats: Counter[str] = Counter()
    events: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for raw_file in raw_files:
        with raw_file.open(encoding="utf-8", errors="replace") as handle:
            for record in clean_events(handle, stats):
                key = tuple(record[f] for f in ("timestamp", "user_id", "movie_id", "event_type", "_key"))
                if key in seen:  # the same event in two overlapping raw files
                    stats["exact_duplicates_removed"] += 1
                    continue
                seen.add(key)
                events.append(record)

    events.sort(key=lambda event: event["timestamp"])
    split_at = max(1, int(len(events) * (1 - args.test_fraction)))
    train, test = events[:split_at], events[split_at:]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_events(args.output_dir / "clean_events.csv", events)
    write_events(args.output_dir / "train.csv", train)
    write_events(args.output_dir / "test.csv", test)
    print(
        f"raw_files={len(raw_files)} events={len(events)} train={len(train)} "
        f"test={len(test)} malformed={stats['malformed']} invalid={stats['invalid']} "
        f"requests_skipped={stats['requests_skipped']} "
        f"exact_duplicates_removed={stats['exact_duplicates_removed']} "
        f"test_start={test[0]['timestamp'] if test else 'n/a'}"
    )


if __name__ == "__main__":
    main()
