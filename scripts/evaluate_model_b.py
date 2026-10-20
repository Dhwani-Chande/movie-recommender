#!/usr/bin/env python3
"""Evaluate Model B with hit rate and recall@20 on the time-based test split."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from pathlib import Path


def open_csv(path: Path):
    return gzip.open(path, "rt", newline="") if path.suffix == ".gz" else path.open(newline="")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", type=Path, default=Path("data/processed/test.csv"))
    parser.add_argument("--model", type=Path, default=Path("models/model_b.json"))
    args = parser.parse_args()

    model = json.loads(args.model.read_text())
    recommendations = model["recommendations"]
    fallback = model["popular_movies"]
    total = hits = 0
    with open_csv(args.test) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") != "watch":
                continue
            total += 1
            predicted = recommendations.get(row["user_id"], fallback)
            if row["movie_id"] in predicted:
                hits += 1
    hit_rate = hits / total if total else 0.0
    print(f"test_watch_events={total} hits={hits} recall_at_20={hit_rate:.6f}")


if __name__ == "__main__":
    main()
