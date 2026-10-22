#!/usr/bin/env python3
"""Evaluate Model C using held-out watches and ratings."""

import argparse
import json
from pathlib import Path

from threadpoolctl import threadpool_limits

from .data import file_sha256, read_ratings, read_watches
from .engine import recommend
from .experiment import load_saved, summarize_evaluation, test_metrics
from .metrics import metric_differences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-zip", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True, help="Directory containing factors and mappings")
    parser.add_argument("--results-dir", type=Path, required=True, help="Directory containing metrics.json")
    parser.add_argument("--output", type=Path, help="Write evaluation results to a new JSON file")
    args = parser.parse_args()
    metadata = json.loads((args.model_dir / "metadata.json").read_text())
    saved = json.loads((args.results_dir / "metrics.json").read_text())
    if file_sha256(args.data_zip) != metadata["data_sha256"]:
        raise ValueError("dataset checksum differs from training")
    for name, artifact in metadata["artifacts"].items():
        if file_sha256(args.model_dir / name) != artifact["sha256"]:
            raise ValueError(f"artifact checksum mismatch: {name}")
    model, inputs = load_saved(args.model_dir)
    users = set(inputs.users)
    watches = read_watches(args.data_zip, "split/train_watches.csv.gz", users)
    ratings = read_ratings(args.data_zip, "split/train_ratings.csv.gz", users)
    with threadpool_limits(limits=2):
        recommendations = recommend(model, inputs, inputs.users)
    result = summarize_evaluation(test_metrics(args.data_zip, inputs, recommendations, watches, ratings))
    differences = metric_differences(result, saved["evaluation"])
    if differences:
        raise SystemExit("changed metrics: " + ", ".join(differences))
    print(json.dumps(result, indent=2, allow_nan=False))
    if args.output:
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, allow_nan=False)
            handle.write("\n")


if __name__ == "__main__":
    main()
