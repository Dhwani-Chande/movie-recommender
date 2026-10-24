#!/usr/bin/env python3
"""Evaluate popularity, BM25 hybrid, and adaptive hybrid recommendations."""

import argparse
import csv
import gzip
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from implicit.nearest_neighbours import BM25Recommender


# Fixed popularity weights
FIXED_WEIGHTS = [1.0, 0.99, 0.95, 0.90, 0.75, 0.50]


def load_history(path):
    """Load user-movie watch history."""

    history = defaultdict(set)

    with gzip.open(path, "rt", newline="") as file:
        for row in csv.DictReader(file):
            history[row["user_id"]].add(row["movie_id"])

    return history


def build_matrix(user_history):
    """Create sparse user-movie interaction matrix."""

    users = sorted(user_history)

    movies = sorted({
        movie
        for watched in user_history.values()
        for movie in watched
    })

    user_to_idx = {
        user: idx
        for idx, user in enumerate(users)
    }

    movie_to_idx = {
        movie: idx
        for idx, movie in enumerate(movies)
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
    """Train BM25 Item-KNN recommender."""

    model = BM25Recommender(
        K=100,
        K1=1.2,
        B=0.75,
        num_threads=4
    )

    model.fit(matrix, show_progress=False)

    return model


def get_adaptive_weight(watch_count):
    """
    Choose popularity weight based on user history.

    Users with fewer watches receive more popularity weight.
    """

    if watch_count <= 2:
        return 1.0

    if watch_count <= 4:
        return 0.95

    if watch_count <= 9:
        return 0.90

    return 0.75


def calculate_scores(
    candidates,
    alpha,
    popularity_scores,
    bm25_scores,
    movies
):
    """Rank candidates using weighted popularity and BM25."""

    ranked = sorted(
        candidates,
        key=lambda idx: (
            -(
                alpha * float(popularity_scores[idx])
                + (1.0 - alpha)
                * bm25_scores.get(idx, 0.0)
            ),
            movies[idx]
        )
    )

    return [
        movies[idx]
        for idx in ranked[:20]
    ]


def create_result():
    """Initialize evaluation metrics."""

    return {
        "hits": 0,
        "relevant": 0,
        "recall_sum": 0.0,
        "users": 0
    }


def update_result(result, recommended, eligible):
    """Update Recall@20 metrics for one user."""

    hits = len(
        eligible.intersection(recommended)
    )

    result["hits"] += hits
    result["relevant"] += len(eligible)
    result["recall_sum"] += hits / len(eligible)
    result["users"] += 1


def display_result(name, result):
    """Display evaluation results."""

    macro = (
        result["recall_sum"] / result["users"]
        if result["users"]
        else 0.0
    )

    micro = (
        result["hits"] / result["relevant"]
        if result["relevant"]
        else 0.0
    )

    print(
        f"{name} | "
        f"Users={result['users']} | "
        f"Hits={result['hits']} | "
        f"Macro Recall@20={macro:.6f} | "
        f"Micro Recall@20={micro:.6f}"
    )


def evaluate_models(
    model,
    matrix,
    movies,
    user_to_idx,
    validation_history
):
    """Compare popularity, fixed hybrids, and adaptive hybrid."""

    start_time = time.perf_counter()

    # Step 1: Calculate global popularity
    popularity = np.asarray(
        matrix.sum(axis=0)
    ).ravel()

    log_popularity = np.log1p(popularity)

    max_popularity = (
        log_popularity.max()
        if len(log_popularity)
        else 0.0
    )

    popularity_scores = (
        log_popularity / max_popularity
        if max_popularity > 0
        else log_popularity
    )

    # Step 2: Top 200 globally popular movies
    popular_candidates = sorted(
        range(len(movies)),
        key=lambda idx: (
            -popularity_scores[idx],
            movies[idx]
        )
    )[:200]

    # Step 3: Initialize evaluation results
    fixed_results = {
        alpha: create_result()
        for alpha in FIXED_WEIGHTS
    }

    adaptive_result = create_result()

    # Track performance for different user groups
    group_results = {
        "1-2 movies": create_result(),
        "3-4 movies": create_result(),
        "5-9 movies": create_result(),
        "10+ movies": create_result()
    }

    cold_start_users = 0

    # Step 4: Evaluate every validation user
    for user_id, test_movies in validation_history.items():

        user_index = user_to_idx.get(user_id)

        if user_index is None:
            cold_start_users += 1

            watched_indices = set()
            watched_movies = set()
            bm25_normalized = {}
            watch_count = 0

        else:
            watched_indices = set(
                matrix[user_index].indices
            )

            watched_movies = {
                movies[idx]
                for idx in watched_indices
            }

            watch_count = len(watched_indices)

            # Obtain personalized BM25 candidates
            bm25_ids, bm25_raw_scores = model.recommend(
                user_index,
                matrix[user_index],
                N=100,
                filter_already_liked_items=True
            )

            positive_scores = np.maximum(
                np.asarray(bm25_raw_scores, dtype=float),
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

        # Step 5: Exclude already-watched movies
        eligible = test_movies - watched_movies

        if not eligible:
            continue

        # Step 6: Create candidate set
        candidates = (
            set(popular_candidates)
            | set(bm25_normalized)
        )

        candidates -= watched_indices

        # Step 7: Evaluate fixed-weight hybrids
        for alpha in FIXED_WEIGHTS:

            recommended = calculate_scores(
                candidates,
                alpha,
                popularity_scores,
                bm25_normalized,
                movies
            )

            update_result(
                fixed_results[alpha],
                set(recommended),
                eligible
            )

        # Step 8: Evaluate adaptive hybrid
        adaptive_alpha = get_adaptive_weight(
            watch_count
        )

        adaptive_recommendations = calculate_scores(
            candidates,
            adaptive_alpha,
            popularity_scores,
            bm25_normalized,
            movies
        )

        update_result(
            adaptive_result,
            set(adaptive_recommendations),
            eligible
        )

        # Step 9: Track performance by watch-history group
        if watch_count <= 2:
            group = "1-2 movies"
        elif watch_count <= 4:
            group = "3-4 movies"
        elif watch_count <= 9:
            group = "5-9 movies"
        else:
            group = "10+ movies"

        update_result(
            group_results[group],
            set(adaptive_recommendations),
            eligible
        )

    elapsed = time.perf_counter() - start_time

    # Step 10: Display results
    print("\nValidation Dataset")
    print("---------------------------")
    print("Validation users:", len(validation_history))
    print("Cold-start users:", cold_start_users)

    print("\nFixed-Weight Hybrid Results")
    print("---------------------------")

    for alpha in FIXED_WEIGHTS:
        name = (
            f"Popularity={alpha:.0%}, "
            f"BM25={1-alpha:.0%}"
        )

        display_result(
            name,
            fixed_results[alpha]
        )

    print("\nAdaptive Hybrid Results")
    print("---------------------------")

    display_result(
        "Adaptive Hybrid",
        adaptive_result
    )

    print("\nAdaptive Hybrid: Results by User History")
    print("---------------------------")

    for group, result in group_results.items():
        display_result(group, result)

    print(
        f"\nTotal evaluation time: "
        f"{elapsed:.2f} seconds"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate Model A hybrid configurations."
    )

    parser.add_argument(
        "--train",
        type=Path,
        default=Path(
            "data/validation/train_watches.csv.gz"
        ),
        help="Path to validation training watches."
    )

    parser.add_argument(
        "--validation",
        type=Path,
        default=Path(
            "data/validation/validation_watches.csv.gz"
        ),
        help="Path to validation watches."
    )

    args = parser.parse_args()

    if not args.train.is_file():
        parser.error(
            f"Training file not found: {args.train}"
        )

    if not args.validation.is_file():
        parser.error(
            f"Validation file not found: {args.validation}"
        )

    start_time = time.perf_counter()

    print("Loading training data...")
    print("Training file:", args.train)
    print("Validation file:", args.validation)

    train_history = load_history(args.train)

    matrix, users, movies, user_to_idx = build_matrix(
        train_history
    )

    print("\nDataset Statistics")
    print("---------------------------")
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
        args.validation
    )

    evaluate_models(
        model,
        matrix,
        movies,
        user_to_idx,
        validation_history
    )


if __name__ == "__main__":
    main()