"""Run ALS validation, final training, ranking evaluation, and artifact export."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import gc
import gzip
import json
from pathlib import Path
import resource
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np
from scipy.sparse import load_npz, save_npz
from threadpoolctl import threadpool_limits

from .data import audit_test_order, file_sha256, read_ratings, read_watches, select_users, validation_split
from .engine import Features, Inputs, build_inputs, fit, recommend
from .metrics import evaluate, truth_from_ratings, truth_from_watches


def write_json(path: Path, value) -> None:
    """Write a formatted experiment report."""
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def save_gzip_json(path: Path, value) -> None:
    # Fixed gzip timestamp avoids embedding wall-clock time in artifact bytes.
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(value, separators=(",", ":"), allow_nan=False).encode())


def candidate_movies(inputs: Inputs) -> set[str]:
    return {movie for movie, allowed in zip(inputs.movies, inputs.candidates) if allowed}


def summarize_evaluation(metrics: dict) -> dict:
    """Keep the main ranking metrics for watches and high-rated movies."""
    keys = ("users_evaluated", "hit_rate_at_20", "macro_recall_at_20", "macro_ndcg_at_20")
    def rounded(value):
        return round(value, 6) if isinstance(value, float) else value
    summary = {group: {key: rounded(metrics[group][key]) for key in keys} for group in ("watch", "high_rating_4_or_5")}
    summary["watch"]["catalog_coverage"] = rounded(metrics["watch"]["catalog_coverage"])
    return summary


def summarize_report(report: dict) -> dict:
    """Build the single results file for a completed run."""
    return {
        "model": "implicit_als",
        "dataset": Path(report["data"]["archive"]).name,
        "training": {
            "users": report["data"]["selected_users"],
            "watch_pairs": report["data"]["train_watch_pairs"],
            "ratings": report["data"]["train_rating_pairs"],
            "factors": report["configuration"]["factors"],
            "iterations": report["configuration"]["iterations"],
            "regularization": report["configuration"]["regularization"],
        },
        "evaluation": summarize_evaluation(report["test"]),
        "performance": {
            "training_seconds": round(report["cost"]["final_fit_seconds"], 3),
            "pipeline_seconds": round(report["cost"]["end_to_end_seconds"], 3),
            "ranking_p99_ms": round(report["cost"]["factor_ranking"]["latency_ms"]["p99"], 3),
            "training_peak_memory_mib": round(report["cost"]["training_process_peak_rss_mib"], 1),
            "serving_artifact_bytes": report["artifacts"]["model_c.json.gz"]["bytes"],
        },
    }


def test_metrics(archive: Path, inputs: Inputs, recommendations: dict, train_watches, train_ratings) -> dict:
    """Evaluate held-out watches, high ratings, and low-rated movie retrieval."""
    selected = set(inputs.users)
    test_watches = read_watches(archive, "split/test_watches.csv.gz", selected)
    test_ratings = read_ratings(archive, "split/test_ratings.csv.gz", selected)
    audit_test_order(train_watches, train_ratings, test_watches, test_ratings)
    candidates = candidate_movies(inputs)
    low = {}
    for event in test_ratings:
        if event.value <= 2:
            low.setdefault(event.user, set()).add(event.movie)
    negative = evaluate(recommendations, low, inputs.seen, candidates)
    return {
        "watch": evaluate(recommendations, truth_from_watches(test_watches), inputs.seen, candidates),
        "high_rating_4_or_5": evaluate(recommendations, truth_from_ratings(test_ratings), inputs.seen, candidates),
        "low_rating_diagnostic": {
            "eligible_low_rated_pairs": negative["eligible_user_movie_pairs"],
            "low_rated_pairs_recommended": negative["hits"],
            "fraction_low_rated_pairs_recommended": negative["micro_recall_at_20"],
        },
        "test_watch_pairs_loaded": len(test_watches), "test_rating_pairs_loaded": len(test_ratings),
    }


def load_saved(directory: Path):
    """Load factors, user/movie mappings, confidence matrix, and seen sets."""
    with gzip.open(directory / "mapping.json.gz", "rt") as handle:
        mapping = json.load(handle)
    with np.load(directory / "factors.npz", allow_pickle=False) as factors:
        model = SimpleNamespace(user_factors=factors["user_factors"], item_factors=factors["item_factors"])
    inputs = Inputs(
        mapping["users"], mapping["movies"], load_npz(directory / "confidence.npz"),
        {user: set(movies) for user, movies in mapping["seen"].items()},
        np.asarray(mapping["candidates"], dtype=bool), mapping["popularity"],
        set(mapping["positive_users"]), mapping["stats"],
    )
    if model.user_factors.shape[0] != len(inputs.users) or model.item_factors.shape[0] != len(inputs.movies):
        raise ValueError("factor/mapping shape mismatch")
    return model, inputs


def ranking_benchmark(model, inputs: Inputs, count: int = 200) -> dict:
    """Time full-catalog top-20 ranking for individual users after warmup."""
    users = inputs.users[:min(count, len(inputs.users))]
    # Warm index caches and numerical libraries before measuring singleton calls.
    recommend(model, inputs, users[:1])
    durations = []
    for user in users:
        started = time.perf_counter()
        recommend(model, inputs, [user], batch_size=1)
        durations.append((time.perf_counter() - started) * 1000)
    return {
        "users": len(users), "method": "Warm singleton ALS scoring, seen filtering, and top-20 selection for the first sorted users.",
        "latency_ms": {name: float(np.percentile(durations, q, method="inverted_cdf")) for name, q in (("p50", 50), ("p95", 95), ("p99", 99), ("max", 100))},
        "sequential_requests_per_second": 1000 * len(users) / sum(durations),
    }


def serving_benchmark(path: Path) -> dict:
    """Measure artifact loading, serving-process RSS, and 500 Flask lookups."""
    code = """
import json, os, subprocess, sys, time
from pathlib import Path
from service import create_app
t = time.perf_counter()
app = create_app(Path(sys.argv[1]))
load_seconds = time.perf_counter() - t
client = app.test_client()
client.get('/recommend/999999999')
times = []
for _ in range(500):
    t = time.perf_counter()
    response = client.get('/recommend/999999999')
    assert response.status_code == 200
    times.append((time.perf_counter() - t) * 1000)
times.sort()
rss_kib = int(subprocess.check_output(['ps', '-o', 'rss=', '-p', str(os.getpid())], text=True).strip())
print(json.dumps({'model_load_seconds': load_seconds, 'loaded_process_rss_mib': rss_kib / 1024, 'requests': 500, 'latency_ms': {'p50': times[249], 'p95': times[474], 'p99': times[494], 'max': times[-1]}, 'method': 'Fresh-process Flask test-client benchmark using fallback requests. RSS includes the interpreter, Flask, artifact, and test client.'}))
"""
    completed = subprocess.run([sys.executable, "-c", code, str(path.resolve())], text=True, capture_output=True, check=True)
    return json.loads(completed.stdout)


def run(archive: Path, model_dir: Path, results_dir: Path, user_count: int | None = 25000, subset_seed: str = "model-c-v1", seed: int = 42, factors: int = 32, regularization: float = 0.1, iterations: int = 20, threads: int = 2, features: Features | None = None, tune: bool = True) -> dict:
    """Prepare data, fit ALS, evaluate top-20 rankings, and save run artifacts."""
    features = features or Features()
    if model_dir.resolve() == results_dir.resolve():
        raise ValueError("model and results directories must be different")
    for directory in (model_dir, results_dir):
        if directory.exists():
            raise FileExistsError(directory)
    model_dir.mkdir(parents=True, exist_ok=False)
    results_dir.mkdir(parents=True, exist_ok=False)
    overall = time.perf_counter()
    archive_hash = file_sha256(archive)
    started = time.perf_counter()
    users = select_users(archive, user_count, subset_seed)
    watches = read_watches(archive, "split/train_watches.csv.gz", set(users))
    ratings = read_ratings(archive, "split/train_ratings.csv.gz", set(users))
    fit_watches, fit_ratings, validation, cutoffs = validation_split(watches, ratings)
    if not validation:
        raise ValueError("no validation users with distinct training timestamps")
    validation_inputs = build_inputs(fit_watches, fit_ratings, users, features, cutoffs)
    preprocess_seconds = time.perf_counter() - started
    configurations = [{"factors": factors, "regularization": regularization}]
    if tune:
        for config in ({"factors": factors, "regularization": regularization * 5}, {"factors": factors * 2, "regularization": regularization}):
            if config not in configurations:
                configurations.append(config)
    validation_results = []
    heldout = truth_from_watches(validation)
    with threadpool_limits(limits=threads):
        for config in configurations:
            started = time.perf_counter()
            model = fit(validation_inputs, iterations=iterations, threads=threads, seed=seed, **config)
            fit_seconds = time.perf_counter() - started
            started = time.perf_counter()
            rankings = recommend(model, validation_inputs, sorted(heldout))
            ranking_seconds = time.perf_counter() - started
            metrics = evaluate(rankings, heldout, validation_inputs.seen, candidate_movies(validation_inputs))
            result = {"configuration": config, "fit_seconds": fit_seconds, "ranking_seconds": ranking_seconds, "metrics": metrics}
            validation_results.append(result)
            print(json.dumps({"phase": "validation", "configuration": config, "fit_seconds": round(fit_seconds, 3), "ndcg_at_20": metrics["macro_ndcg_at_20"], "recall_at_20": metrics["macro_recall_at_20"]}), flush=True)
            del model, rankings
            gc.collect()
        eligible_results = [result for result in validation_results if result["metrics"]["macro_ndcg_at_20"] is not None]
        if not eligible_results:
            raise ValueError("no eligible validation targets")
        best = max(eligible_results, key=lambda result: result["metrics"]["macro_ndcg_at_20"])["configuration"]
        # Refit the selected configuration on the complete training selection.
        del validation_inputs
        gc.collect()
        started = time.perf_counter()
        inputs = build_inputs(watches, ratings, users, features)
        final_matrix_seconds = time.perf_counter() - started
        started = time.perf_counter()
        model = fit(inputs, iterations=iterations, threads=threads, seed=seed, **best)
        final_fit_seconds = time.perf_counter() - started
        started = time.perf_counter()
        rankings = recommend(model, inputs, users)
        precompute_seconds = time.perf_counter() - started
        if any(not ranking for ranking in rankings.values()):
            raise ValueError("empty ranking: insufficient unseen candidates to export")
        # Evaluate the final model on the held-out split.
        test = test_metrics(archive, inputs, rankings, watches, ratings)
        factor_ranking = ranking_benchmark(model, inputs)

    np.savez_compressed(model_dir / "factors.npz", user_factors=model.user_factors, item_factors=model.item_factors)
    save_npz(model_dir / "confidence.npz", inputs.confidence)
    save_gzip_json(model_dir / "mapping.json.gz", {
        "users": users, "movies": inputs.movies, "seen": {user: sorted(movies) for user, movies in inputs.seen.items()},
        "candidates": inputs.candidates.tolist(), "popularity": inputs.popularity,
        "positive_users": sorted(inputs.positive_users), "stats": inputs.stats,
    })
    serving = {
        "model": "implicit-als-confidence", "limit": 20,
        "popular_movies": inputs.popularity[:20], "recommendations": rankings,
        "users": len(users), "movies": len(inputs.movies),
        "training_rows": len(watches) + len(ratings),
        "data_sha256": archive_hash, "configuration": best, "features": asdict(features),
    }
    save_gzip_json(model_dir / "model_c.json.gz", serving)
    report = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "paths": {"model_dir": str(model_dir.resolve()), "results_dir": str(results_dir.resolve())},
        "data": {"archive": str(archive.resolve()), "sha256": archive_hash, "selection_mode": "all_training_users" if user_count is None else "hashed_training_watch_users", "subset_seed": subset_seed if user_count is not None else None, "requested_users": user_count, "selected_users": len(users), "train_watch_pairs": len(watches), "train_rating_pairs": len(ratings)},
        "features": asdict(features), "configuration": {**best, "iterations": iterations, "seed": seed, "threads": threads, "fit_blas_threads": 1, "ranking_blas_threads": threads, "library_alpha": 1.0},
        "validation": {"watch_targets": len(validation), "users": len(cutoffs), "training_watch_pairs": len(fit_watches), "training_rating_pairs": len(fit_ratings), "ratings_embargoed": len(ratings) - len(fit_ratings), "selection_metric": "macro_ndcg_at_20", "trials": validation_results},
        "final_training": inputs.stats, "test": test,
        "cost": {"preprocessing_seconds": preprocess_seconds, "final_matrix_seconds": final_matrix_seconds, "final_fit_seconds": final_fit_seconds, "validation_fit_seconds_total": sum(result["fit_seconds"] for result in validation_results), "precompute_all_users_seconds": precompute_seconds, "precomputed_users_per_second": len(users) / precompute_seconds, "factor_ranking": factor_ranking, "factor_arrays_bytes": model.user_factors.nbytes + model.item_factors.nbytes, "training_process_peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)},
        "artifacts": {name: {"bytes": (model_dir / name).stat().st_size, "sha256": file_sha256(model_dir / name)} for name in ("factors.npz", "confidence.npz", "mapping.json.gz", "model_c.json.gz")},
    }
    report["cost"]["serving_lookup"] = serving_benchmark(model_dir / "model_c.json.gz")
    report["cost"]["end_to_end_seconds"] = time.perf_counter() - overall
    write_json(model_dir / "metadata.json", {
        "data_sha256": archive_hash, "artifacts": report["artifacts"],
        "configuration": report["configuration"], "features": report["features"],
    })
    summary = summarize_report(report)
    write_json(results_dir / "metrics.json", summary)
    print(json.dumps({"phase": "complete", "results": str(results_dir / "metrics.json"), **summary["evaluation"]["watch"]}), flush=True)
    return report
