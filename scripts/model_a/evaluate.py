
#!/usr/bin/env python3
"""Evaluate Model A using macro-averaged per-user Recall@20."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path


def open_csv(path: Path):
    # Read compressed or regular CSV files
    if path.suffix == ".gz":
        return gzip.open(path, "rt", newline="")
    return path.open(newline="")


def load_watch_history(path: Path) -> dict[str, set[str]]:
    # Store movies watched by each user
    history: dict[str, set[str]] = defaultdict(set)

    with open_csv(path) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") == "watch":
                history[row["user_id"]].add(row["movie_id"])

    return history


def main() -> None:
    parser = argparse.ArgumentParser()

    # Training dataset
    parser.add_argument(
        "--train",
        type=Path,
        default=Path(
            "data/movielog4_data_20261021/split/train_watches.csv.gz"
        ),
        help="Training data used to exclude already-watched movies."
    )

    # Testing dataset
    parser.add_argument(
        "--test",
        type=Path,
        default=Path(
            "data/movielog4_data_20261021/split/test_watches.csv.gz"
        )
    )

    # Trained Model A
    parser.add_argument(
        "--model",
        type=Path,
        default=Path("models/model_a.json.gz")
    )

    args = parser.parse_args()

    # Step 1: Load the trained Model A
    if args.model.suffix == ".gz":
        with gzip.open(args.model, "rt") as file:
            model = json.load(file)
    else:
        with args.model.open("r") as file:
            model = json.load(file)

    recommendations = model["recommendations"]
    fallback = model["popular_movies"]

    # Step 2: Load training watch history
    train_history = load_watch_history(args.train)

    # Step 3: Load testing watch history
    test_history = load_watch_history(args.test)

    # Step 4: Evaluate recommendations
    user_recalls: list[float] = []
    relevant_movies = 0
    hits = 0

    for user_id, test_movies in test_history.items():

        # Only evaluate new movies not previously watched
        eligible = test_movies - train_history.get(user_id, set())

        if not eligible:
            continue

        # Get recommendations for the user
        predicted = recommendations.get(user_id, fallback)[:20]

        # Count correctly recommended movies
        user_hits = len(eligible.intersection(predicted))

        relevant_movies += len(eligible)
        hits += user_hits

        # Calculate Recall@20 for this user
        user_recalls.append(user_hits / len(eligible))

    # Step 5: Calculate final metrics
    macro_recall = (
        sum(user_recalls) / len(user_recalls)
        if user_recalls else 0.0
    )

    micro_recall = (
        hits / relevant_movies
        if relevant_movies else 0.0
    )

    # Step 6: Display evaluation results
    print("\nModel A Evaluation Results")
    print("---------------------------")
    print("Users evaluated:", len(user_recalls))
    print("Relevant user-movie pairs:", relevant_movies)
    print("Correct recommendations (hits):", hits)
    print(f"Macro Recall@20: {macro_recall:.6f}")
    print(f"Micro Recall@20: {micro_recall:.6f}")


if __name__ == "__main__":
    main()
