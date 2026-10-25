#!/usr/bin/env python3
"""Train Model B: watch-frequency popularity with seen-movie filtering."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import time
from collections import Counter, defaultdict
from itertools import islice
from pathlib import Path


def open_csv(path: Path):
    return gzip.open(path, "rt", newline="") if path.suffix == ".gz" else path.open(newline="")


def open_json(path: Path):
    return gzip.open(path, "wt", encoding="utf-8") if path.suffix == ".gz" else path.open("w", encoding="utf-8")


def valid_movie_id(movie: str) -> bool:
    return bool(movie) and not bool(re.search(r"[\s,/\\\x00-\x1f\x7f]", movie))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", type=Path, default=Path("data/processed/train.csv"))
    parser.add_argument("--output", type=Path, default=Path("models/model_b/model_b.json.gz"))
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.limit <= 20:
        parser.error("--limit must be between 1 and 20")

    started = time.perf_counter()
    popularity: Counter[str] = Counter()
    user_movies: defaultdict[str, set[str]] = defaultdict(set)
    with open_csv(args.train) as handle:
        for row in csv.DictReader(handle):
            if row.get("event_type", "watch") != "watch":
                continue
            movie_id = row["movie_id"]
            user_id = row["user_id"]
            if not valid_movie_id(movie_id):
                continue
            if re.fullmatch(r"[0-9]{1,64}", user_id) is None:
                raise ValueError("training user IDs must contain 1 to 64 decimal digits")
            popularity[movie_id] += 1
            user_movies[user_id].add(movie_id)

    popular_movies = sorted(popularity, key=lambda movie: (-popularity[movie], movie))
    if not popular_movies:
        raise ValueError("training data contains no valid watch events")
    recommendations: dict[str, list[str]] = {}
    for user_id, watched in user_movies.items():
        recommendations[user_id] = list(islice(
            (movie for movie in popular_movies if movie not in watched), args.limit
        )) or popular_movies[:args.limit]

    model = {
        "model": "popularity-with-unseen-filter",
        "limit": args.limit,
        "popular_movies": popular_movies[:args.limit],
        "recommendations": recommendations,
        "training_rows": sum(popularity.values()),
        "users": len(user_movies),
        "movies": len(popularity),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open_json(args.output) as handle:
        json.dump(model, handle, separators=(",", ":"))
    elapsed = time.perf_counter() - started
    print(
        f"model={args.output} users={len(user_movies)} movies={len(popularity)} "
        f"watch_events={sum(popularity.values())}"
    )
    print(f"Training + export seconds: {elapsed:.6f}")
    print(f"Serving artifact bytes: {args.output.stat().st_size}")


if __name__ == "__main__":
    main()
