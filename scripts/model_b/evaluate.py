#!/usr/bin/env python3
"""Evaluate Model B with macro-averaged per-user recall@20."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path


def open_csv(path: Path):
    return gzip.open(path, "rt", newline="") if path.suffix == ".gz" else path.open(newline="")


def load_watch_history(path: Path) -> dict[str, set[str]]:
    history: dict[str, set[str]] = defaultdict(set)
    with open_csv(path) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") == "watch":
                history[row["user_id"]].add(row["movie_id"])
    return history


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--train", type=Path, default=Path("data/processed/train.csv"),
        help="Training watches used to exclude already-seen movies.",
    )
    parser.add_argument("--test", type=Path, default=Path("data/processed/test.csv"))
    parser.add_argument("--model", type=Path, default=Path("models/model_b/model_b.json"))
    args = parser.parse_args()

    model = json.loads(args.model.read_text())
    recommendations = model["recommendations"]
    fallback = model["popular_movies"]
    train_history = load_watch_history(args.train)
    test_history: dict[str, set[str]] = defaultdict(set)
    with open_csv(args.test) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") != "watch":
                continue
            test_history[row["user_id"]].add(row["movie_id"])

    user_recalls: list[float] = []
    relevant_movies = hits = 0
    for user_id, test_movies in test_history.items():
        eligible = test_movies - train_history.get(user_id, set())
        if not eligible:
            continue
        predicted = recommendations.get(user_id, fallback)
        user_hits = len(eligible.intersection(predicted))
        relevant_movies += len(eligible)
        hits += user_hits
        user_recalls.append(user_hits / len(eligible))

    macro_recall = sum(user_recalls) / len(user_recalls) if user_recalls else 0.0
    micro_recall = hits / relevant_movies if relevant_movies else 0.0
    print(
        f"users_evaluated={len(user_recalls)} relevant_user_movies={relevant_movies} "
        f"hits={hits} macro_recall_at_20={macro_recall:.6f} "
        f"micro_recall_at_20={micro_recall:.6f}"
    )


if __name__ == "__main__":
    main()
