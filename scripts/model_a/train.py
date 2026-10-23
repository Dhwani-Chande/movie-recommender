
#!/usr/bin/env python3
"""Train Model A hybrid and export recommendations for serving."""

import argparse
import gzip
import json
import re
import time

from pathlib import Path

import numpy as np

from scripts.model_a.experiment import (
    load_history,
    build_matrix,
    train_bm25,
)


POPULARITY_WEIGHT = 0.75
BM25_WEIGHT = 0.25
LIMIT = 20


def valid_movie_id(movie):
    """Check that a movie ID is accepted by the serving API."""
    return bool(movie) and not bool(
        re.search(r'[\s,/\\\x00-\x1f\x7f]', movie)
    )


def generate_recommendations(
    model,
    matrix,
    movies,
    popularity_scores,
    popular_indices,
    user_index,
):
    """Generate 20 unseen movies using popularity and BM25."""

    # Find movies already watched by this user
    watched = set(matrix[user_index].indices)

    # Get the user's top 100 BM25 candidates
    bm25_ids, bm25_scores = model.recommend(
        user_index,
        matrix[user_index],
        N=100,
        filter_already_liked_items=True,
    )

    # Normalize positive BM25 scores
    positive_scores = np.maximum(
        np.asarray(bm25_scores, dtype=float),
        0.0,
    )

    max_score = (
        float(positive_scores.max())
        if len(positive_scores)
        else 0.0
    )

    bm25_normalized = {}

    if max_score > 0:
        for movie_idx, score in zip(
            bm25_ids,
            positive_scores,
        ):
            if score > 0:
                bm25_normalized[int(movie_idx)] = (
                    float(score) / max_score
                )

    # Combine popular and BM25 candidates
    candidates = (
        set(popular_indices[:200])
        | set(bm25_normalized)
    )

    candidates -= watched

    # Rank using the selected hybrid weights
    ranked = sorted(
        candidates,
        key=lambda idx: (
            -(
                POPULARITY_WEIGHT
                * float(popularity_scores[idx])
                + BM25_WEIGHT
                * bm25_normalized.get(idx, 0.0)
            ),
            movies[idx],
        ),
    )

    # Select valid recommendations
    recommendations = []
    selected = set()

    for idx in ranked:
        movie = movies[idx]

        if valid_movie_id(movie) and movie not in selected:
            recommendations.append(movie)
            selected.add(movie)

        if len(recommendations) == LIMIT:
            break

    # Fill missing slots with popular unseen movies
    if len(recommendations) < LIMIT:
        for idx in popular_indices:
            if idx in watched:
                continue

            movie = movies[idx]

            if not valid_movie_id(movie):
                continue

            if movie not in selected:
                recommendations.append(movie)
                selected.add(movie)

            if len(recommendations) == LIMIT:
                break

    return recommendations


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--train",
        type=Path,
        default=Path(
            "data/movielog4_data_20261021/split/"
            "train_watches.csv.gz"
        ),
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "models/model_a/model_a.json.gz"
        ),
    )

    args = parser.parse_args()

    start_time = time.perf_counter()

    print("Loading Model A training data...")

    train_history = load_history(args.train)

    matrix, users, movies, user_to_idx = build_matrix(
        train_history
    )

    print("Users:", len(users))
    print("Movies:", len(movies))
    print("Training interactions:", matrix.nnz)

    # Train BM25 Item-KNN
    print("\nTraining BM25...")
    model = train_bm25(matrix)

    # Calculate global movie popularity
    popularity = np.asarray(
        matrix.sum(axis=0)
    ).ravel()

    log_popularity = np.log1p(popularity)
    max_popularity = float(log_popularity.max())

    popularity_scores = (
        log_popularity / max_popularity
        if max_popularity > 0
        else log_popularity
    )

    # Sort valid movies by popularity
    popular_indices = sorted(
        (
            idx for idx in range(len(movies))
            if valid_movie_id(movies[idx])
        ),
        key=lambda idx: (
            -popularity_scores[idx],
            movies[idx],
        ),
    )

    # Top 20 movies for unknown users
    fallback = [
        movies[idx]
        for idx in popular_indices[:LIMIT]
    ]

    args.output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("\nGenerating and saving recommendations...")

    # Stream JSON to disk to avoid storing all recommendations
    # in a large Python dictionary
    with gzip.open(
        args.output,
        "wt",
        encoding="utf-8",
    ) as file:
        file.write("{")

        file.write(
            '"model":"popularity-bm25-hybrid",'
        )

        file.write('"limit":20,')

        file.write(
            '"popular_movies":'
            + json.dumps(fallback)
            + ","
        )

        file.write('"recommendations":{')

        for index, user_id in enumerate(users):
            recommendations = generate_recommendations(
                model,
                matrix,
                movies,
                popularity_scores,
                popular_indices,
                index,
            )

            # Ensure service receives a nonempty list
            if not recommendations:
                recommendations = fallback

            if index > 0:
                file.write(",")

            file.write(json.dumps(user_id))
            file.write(":")
            file.write(json.dumps(recommendations))

            if (index + 1) % 50000 == 0:
                print(
                    f"Processed {index + 1:,} users..."
                )

        file.write("}}")

    elapsed = time.perf_counter() - start_time

    print("\nModel A training completed!")
    print("Model saved to:", args.output)
    print("Users processed:", len(users))
    print("Training + export time:", round(elapsed, 2), "seconds")
    print(
        "Model size:",
        round(args.output.stat().st_size / 1024**2, 2),
        "MiB",
    )


if __name__ == "__main__":
    main()
