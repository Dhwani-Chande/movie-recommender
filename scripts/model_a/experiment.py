
#!/usr/bin/env python3
"""Evaluate popularity + BM25 hybrid movie recommendations."""

import csv
import gzip
import math
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from implicit.nearest_neighbours import BM25Recommender


DATA_DIR = Path("data/validation")

# Fraction of the final score assigned to popularity
POPULARITY_WEIGHTS = [1.0, 0.99, 0.95, 0.90, 0.75]


def load_history(path):
    history = defaultdict(set)

    with gzip.open(path, "rt") as file:
        for row in csv.DictReader(file):
            history[row["user_id"]].add(row["movie_id"])

    return history


def build_matrix(user_history):
    users = sorted(user_history)

    movies = sorted({
        movie
        for watched in user_history.values()
        for movie in watched
    })

    user_to_idx = {
        user: idx for idx, user in enumerate(users)
    }

    movie_to_idx = {
        movie: idx for idx, movie in enumerate(movies)
    }

    rows = []
    cols = []

    for user, watched in user_history.items():
        for movie in watched:
            rows.append(user_to_idx[user])
            cols.append(movie_to_idx[movie])

    values = np.ones(len(rows), dtype=np.float32)

    matrix = csr_matrix(
        (values, (rows, cols)),
        shape=(len(users), len(movies))
    )

    matrix.sum_duplicates()
    matrix.data[:] = 1.0

    return matrix, users, movies, user_to_idx


def train_bm25(matrix):
    model = BM25Recommender(
        K=100,
        K1=1.2,
        B=0.75,
        num_threads=4
    )

    model.fit(matrix, show_progress=False)

    return model


def evaluate_hybrid(
    model,
    matrix,
    users,
    movies,
    user_to_idx,
    validation_history
):
    # Calculate global movie popularity
    popularity = np.asarray(
        matrix.sum(axis=0)
    ).ravel()

    # Normalize popularity using logarithmic scaling
    log_popularity = np.log1p(popularity)

    max_popularity = log_popularity.max()

    popularity_scores = (
        log_popularity / max_popularity
        if max_popularity > 0
        else log_popularity
    )

    # Get the top 200 popular movie candidates
    popular_candidates = sorted(
        range(len(movies)),
        key=lambda idx: (
            -popularity_scores[idx],
            movies[idx]
        )
    )[:200]

    # Store results for each hybrid weight
    results = {
        alpha: {
            "hits": 0,
            "relevant": 0,
            "recalls": []
        }
        for alpha in POPULARITY_WEIGHTS
    }

    start_time = time.perf_counter()

    for user_id, test_movies in validation_history.items():
        user_index = user_to_idx.get(user_id)

        if user_index is None:
            continue

        watched_indices = set(
            matrix[user_index].indices
        )

        watched_movies = {
            movies[idx] for idx in watched_indices
        }

        eligible = test_movies - watched_movies

        if not eligible:
            continue

        # Obtain the top 100 personalized BM25 candidates
        bm25_ids, bm25_scores = model.recommend(
            user_index,
            matrix[user_index],
            N=100,
            filter_already_liked_items=True
        )

        # Normalize positive BM25 scores for this user
        positive_scores = np.maximum(
            np.asarray(bm25_scores, dtype=float),
            0.0
        )

        max_bm25 = (
            positive_scores.max()
            if len(positive_scores)
            else 0.0
        )

        bm25_normalized = {}

        if max_bm25 > 0:
            for idx, score in zip(
                bm25_ids,
                positive_scores
            ):
                if score > 0:
                    bm25_normalized[int(idx)] = (
                        float(score) / max_bm25
                    )

        # Combine popular and personalized candidates
        candidates = (
            set(popular_candidates)
            | set(bm25_normalized)
        )

        candidates -= watched_indices

        # Evaluate each popularity/BM25 mixture
        for alpha in POPULARITY_WEIGHTS:
            ranked = sorted(
                candidates,
                key=lambda idx: (
                    -(
                        alpha * float(popularity_scores[idx])
                        + (1.0 - alpha)
                        * bm25_normalized.get(idx, 0.0)
                    ),
                    movies[idx]
                )
            )

            recommended = {
                movies[idx] for idx in ranked[:20]
            }

            hits = len(
                eligible.intersection(recommended)
            )

            results[alpha]["hits"] += hits
            results[alpha]["relevant"] += len(eligible)
            results[alpha]["recalls"].append(
                hits / len(eligible)
            )

    elapsed = time.perf_counter() - start_time

    print("\nHybrid Validation Results")
    print("---------------------------")

    for alpha in POPULARITY_WEIGHTS:
        result = results[alpha]

        user_recalls = result["recalls"]

        macro = (
            sum(user_recalls) / len(user_recalls)
            if user_recalls else 0.0
        )

        micro = (
            result["hits"] / result["relevant"]
            if result["relevant"] else 0.0
        )

        print(
            f"Popularity={alpha:.0%}, "
            f"BM25={1-alpha:.0%} | "
            f"Hits={result['hits']} | "
            f"Macro Recall@20={macro:.6f} | "
            f"Micro Recall@20={micro:.6f}"
        )

    print(f"\nTotal evaluation time: {elapsed:.2f} seconds")


def main():
    train_path = DATA_DIR / "train_watches.csv.gz"
    validation_path = (
        DATA_DIR / "validation_watches.csv.gz"
    )

    start_time = time.perf_counter()

    print("Loading training data...")

    train_history = load_history(train_path)

    matrix, users, movies, user_to_idx = build_matrix(
        train_history
    )

    print("Users:", len(users))
    print("Movies:", len(movies))
    print("Training interactions:", matrix.nnz)

    print("\nTraining BM25...")

    model = train_bm25(matrix)

    training_time = time.perf_counter() - start_time

    print(
        f"Preparation + training time: "
        f"{training_time:.2f} seconds"
    )

    validation_history = load_history(
        validation_path
    )

    evaluate_hybrid(
        model,
        matrix,
        users,
        movies,
        user_to_idx,
        validation_history
    )


if __name__ == "__main__":
    main()
