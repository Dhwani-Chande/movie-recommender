#!/usr/bin/env python3
"""Train Model B: personalized popularity recommendations with cold-start fallback."""

from __future__ import annotations

import argparse
import csv
import json
import gzip
from collections import Counter, defaultdict
from pathlib import Path


def open_csv(path: Path):
    return gzip.open(path, "rt", newline="") if path.suffix == ".gz" else path.open(newline="")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", type=Path, default=Path("data/processed/train.csv"))
    parser.add_argument("--output", type=Path, default=Path("models/model_b/model_b.json"))
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")

    popularity: Counter[str] = Counter()
    user_movies: defaultdict[str, set[str]] = defaultdict(set)
    with open_csv(args.train) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") != "watch":
                continue
            movie_id = row["movie_id"]
            user_id = row["user_id"]
            popularity[movie_id] += 1
            user_movies[user_id].add(movie_id)

    popular_movies = [movie for movie, _ in popularity.most_common()]
    recommendations: dict[str, list[str]] = {}
    for user_id, watched in user_movies.items():
        recommendations[user_id] = [
            movie for movie in popular_movies if movie not in watched
        ][: args.limit]

    model = {
        "model": "popularity-with-unseen-filter",
        "limit": args.limit,
        "popular_movies": popular_movies[: args.limit],
        "recommendations": recommendations,
        "training_rows": sum(popularity.values()),
        "users": len(user_movies),
        "movies": len(popularity),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(model, separators=(",", ":")))
    print(
        f"model={args.output} users={len(user_movies)} movies={len(popularity)} "
        f"watch_events={sum(popularity.values())}"
    )


if __name__ == "__main__":
    main()
