#!/usr/bin/env python3
"""Evaluate popularity-based candidate reranking using BM25."""

import argparse
import csv
import gzip
import time

from collections import defaultdict
from pathlib import Path

import numpy as np

from scipy.sparse import csr_matrix
from implicit.nearest_neighbours import BM25Recommender


POPULARITY_CANDIDATES = 100
RECOMMENDATION_LIMIT = 20

# BM25 weight used to rerank popular candidates
RERANK_WEIGHTS = [0.0, 0.05, 0.10, 0.20, 0.30]


def load_history(path):
    history = defaultdict(set)

    with gzip.open(path, "rt", newline="") as file:
        for row in csv.DictReader(file):
            history[row["user_id"]].add(row["movie_id"])

    return history


def build_matrix(history):
    users = sorted(history)

    movies = sorted({
        movie
        for watched in history.values()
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

    for user, watched in history.items():
        for movie in watched:
            rows.append(user_to_idx[user])
            cols.append(movie_to_idx[movie])

    data = np.ones(len(rows), dtype=np.float32)

    matrix = csr_matrix(
        (data, (rows, cols)),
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


def initialize_metrics():
    return {
        "users": 0,
        "hits": 0,
        "relevant": 0,
        "recall_sum": 0.0
    }


def update_metrics(metrics, predictions, relevant):
    hits = len(set(predictions) & relevant)

    metrics["users"] += 1
    metrics["hits"] += hits
    metrics["relevant"] += len(relevant)
    metrics["recall_sum"] += hits / len(relevant)


def evaluate(
    model,
    matrix,
    movies,
    user_to_idx,
    validation_history
):
    start = time.perf_counter()

    # Global movie popularity
    counts = np.asarray(
        matrix.sum(axis=0)
    ).ravel()

    popular_order = sorted(
        range(len(movies)),
        key=lambda i: (-counts[i], movies[i])
    )

    results = {
        weight: initialize_metrics()
        for weight in RERANK_WEIGHTS
    }

    changed_lists = {
        weight: 0
        for weight in RERANK_WEIGHTS
    }

    eligible_users = 0

    for user_id, test_movies in validation_history.items():

        user_idx = user_to_idx.get(user_id)

        if user_idx is None:
            watched_idx = set()
            watched_movies = set()
            bm25_scores = {}

        else:
            watched_idx = set(
                matrix[user_idx].indices
            )

            watched_movies = {
                movies[i]
                for i in watched_idx
            }

            bm25_scores = {}

            # Get personalized scores when user has history
            if len(watched_idx) >= 3:
                ids, scores = model.recommend(
                    user_idx,
                    matrix[user_idx],
                    N=100,
                    filter_already_liked_items=True
                )

                for idx, score in zip(ids, scores):
                    if score > 0:
                        bm25_scores[int(idx)] = float(score)

        relevant = test_movies - watched_movies

        if not relevant:
            continue

        eligible_users += 1

        # Top 100 popular movies not previously watched
        candidates = []

        for idx in popular_order:
            if idx not in watched_idx:
                candidates.append(idx)

            if len(candidates) == POPULARITY_CANDIDATES:
                break

        # Normalize BM25 scores within the candidate pool
        maximum_bm25 = max(
            (bm25_scores.get(idx, 0.0) for idx in candidates),
            default=0.0
        )

        normalized_bm25 = {}

        if maximum_bm25 > 0:
            normalized_bm25 = {
                idx: bm25_scores.get(idx, 0.0) / maximum_bm25
                for idx in candidates
            }

        # Baseline popularity ranking
        baseline = candidates[:RECOMMENDATION_LIMIT]

        # Popularity rank score: 1.0 for first candidate,
        # decreasing toward 0 for later candidates
        denominator = max(len(candidates) - 1, 1)

        popularity_rank_scores = {
            idx: 1.0 - (rank / denominator)
            for rank, idx in enumerate(candidates)
        }

        # Evaluate different reranking strengths
        for weight in RERANK_WEIGHTS:

            ranked = sorted(
                candidates,
                key=lambda idx: (
                    -(
                        (1.0 - weight)
                        * popularity_rank_scores[idx]
                        + weight
                        * normalized_bm25.get(idx, 0.0)
                    ),
                    movies[idx]
                )
            )

            selected = ranked[:RECOMMENDATION_LIMIT]

            predictions = [
                movies[idx]
                for idx in selected
            ]

            update_metrics(
                results[weight],
                predictions,
                relevant
            )

            if selected != baseline:
                changed_lists[weight] += 1

    elapsed = time.perf_counter() - start

    print("\nBM25 Reranking Validation Results")
    print("--------------------------------------")
    print("Users evaluated:", eligible_users)
    print("Popularity candidate pool:", POPULARITY_CANDIDATES)

    for weight in RERANK_WEIGHTS:
        result = results[weight]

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

        changed_percentage = (
            changed_lists[weight] / eligible_users * 100
            if eligible_users
            else 0.0
        )

        print(
            f"BM25 Weight={weight:.0%} | "
            f"Hits={result['hits']} | "
            f"Macro Recall@20={macro:.6f} | "
            f"Micro Recall@20={micro:.6f} | "
            f"Changed lists={changed_percentage:.2f}%"
        )

    print(f"\nEvaluation time: {elapsed:.2f} seconds")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--train",
        type=Path,
        required=True
    )

    parser.add_argument(
        "--validation",
        type=Path,
        required=True
    )

    args = parser.parse_args()

    if not args.train.is_file():
        parser.error(f"Training file not found: {args.train}")

    if not args.validation.is_file():
        parser.error(f"Validation file not found: {args.validation}")

    start = time.perf_counter()

    print("Loading data...")

    history = load_history(args.train)

    matrix, users, movies, user_to_idx = build_matrix(
        history
    )

    print("Users:", len(users))
    print("Movies:", len(movies))
    print("Interactions:", matrix.nnz)

    print("\nTraining BM25...")

    model = train_bm25(matrix)

    print(
        "Preparation + training time:",
        round(time.perf_counter() - start, 2),
        "seconds"
    )

    validation = load_history(args.validation)

    evaluate(
        model,
        matrix,
        movies,
        user_to_idx,
        validation
    )


if __name__ == "__main__":
    main()