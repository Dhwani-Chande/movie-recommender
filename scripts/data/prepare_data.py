#!/usr/bin/env python3
"""Merge raw movielog files and create clean, time-based train/test data."""

from __future__ import annotations

import argparse
import csv
import re
from datetime import datetime, timezone
from pathlib import Path

WATCH_RE = re.compile(r"^GET /data/m/(.+)/(\d+)\.mpg$")
RATE_RE = re.compile(r"^GET /rate/(.+)=([0-5](?:\.[0-9]+)?)$")


def parse_event(line: str, source: str, line_number: int) -> dict[str, object] | None:
    parts = line.rstrip("\n\r").split(",", 2)
    if len(parts) != 3:
        return None
    timestamp_text, user_id, action = (part.strip() for part in parts)
    try:
        timestamp = datetime.fromisoformat(timestamp_text).replace(tzinfo=timezone.utc)
        int(user_id)
    except ValueError:
        return None

    watch = WATCH_RE.fullmatch(action)
    if watch:
        return {
            "timestamp": timestamp.isoformat(),
            "user_id": user_id,
            "movie_id": watch.group(1),
            "event_type": "watch",
            "value": "1",
            "event_key": watch.group(2),
            "source": source,
            "line_number": line_number,
        }

    rating = RATE_RE.fullmatch(action)
    if rating:
        return {
            "timestamp": timestamp.isoformat(),
            "user_id": user_id,
            "movie_id": rating.group(1),
            "event_type": "rating",
            "value": rating.group(2),
            "event_key": rating.group(2),
            "source": source,
            "line_number": line_number,
        }
    return None


def write_events(path: Path, events: list[dict[str, object]]) -> None:
    fields = ["timestamp", "user_id", "movie_id", "event_type", "value"]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({field: event[field] for field in fields} for event in events)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--test-fraction", type=float, default=0.2)
    args = parser.parse_args()
    if not 0 < args.test_fraction < 1:
        parser.error("--test-fraction must be between 0 and 1")

    raw_files = sorted(args.raw_dir.glob("*.csv"))
    if not raw_files:
        parser.error(f"no raw CSV files found in {args.raw_dir}")

    events: list[dict[str, object]] = []
    seen: set[tuple[str, str, str]] = set()
    malformed = 0
    duplicates = 0
    for raw_file in raw_files:
        with raw_file.open() as handle:
            for line_number, line in enumerate(handle, 1):
                event = parse_event(line, raw_file.name, line_number)
                if event is None:
                    malformed += 1
                    continue
                key = (
                    str(event["timestamp"]),
                    str(event["user_id"]),
                    str(event["movie_id"]),
                    str(event["event_type"]),
                    str(event["event_key"]),
                )
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
                events.append(event)

    events.sort(key=lambda event: str(event["timestamp"]))
    split_at = max(1, int(len(events) * (1 - args.test_fraction)))
    train, test = events[:split_at], events[split_at:]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_events(args.output_dir / "clean_events.csv", events)
    write_events(args.output_dir / "train.csv", train)
    write_events(args.output_dir / "test.csv", test)
    print(
        f"raw_files={len(raw_files)} events={len(events)} train={len(train)} "
        f"test={len(test)} malformed={malformed} exact_duplicates_removed={duplicates} "
        f"test_start={test[0]['timestamp'] if test else 'n/a'}"
    )


if __name__ == "__main__":
    main()
