#!/usr/bin/env python3
"""Evaluate Model B with macro-averaged per-user Recall@20."""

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


def load_model(path: Path) -> dict:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", type=Path, default=Path("data/processed/train.csv"))
    parser.add_argument("--test", type=Path, default=Path("data/processed/test.csv"))
    parser.add_argument("--model", type=Path, default=Path("models/model_b/model_b.json.gz"))
    parser.add_argument("--output", type=Path, help="Optional JSON evaluation results")
    args = parser.parse_args()

    model = load_model(args.model)
    recommendations = model["recommendations"]
    fallback = model["popular_movies"]
    limit = model.get("limit", 20)
    if type(limit) is not int or limit < 1:
        raise ValueError("model limit must be a positive integer")
    train_history = load_watch_history(args.train)
    test_history = load_watch_history(args.test)

    user_recalls: list[float] = []
    relevant_movies = hits = 0
    for user_id, test_movies in test_history.items():
        eligible = test_movies - train_history.get(user_id, set())
        if not eligible:
            continue
        predicted = recommendations.get(user_id, fallback)[:min(limit, 20)]
        user_hits = len(eligible.intersection(predicted))
        relevant_movies += len(eligible)
        hits += user_hits
        user_recalls.append(user_hits / len(eligible))

    if not user_recalls:
        raise ValueError("no eligible test users; Recall@20 cannot be measured")
    metrics = {
        "users_evaluated": len(user_recalls),
        "relevant_user_movies": relevant_movies,
        "hits": hits,
        "macro_recall_at_20": sum(user_recalls) / len(user_recalls),
        "micro_recall_at_20": hits / relevant_movies,
    }
    print("\nModel B Evaluation Results")
    print("---------------------------")
    print("Users evaluated:", metrics["users_evaluated"])
    print("Relevant user-movie pairs:", metrics["relevant_user_movies"])
    print("Correct recommendations (hits):", metrics["hits"])
    print(f"Macro Recall@20: {metrics['macro_recall_at_20']:.6f}")
    print(f"Micro Recall@20: {metrics['micro_recall_at_20']:.6f}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
