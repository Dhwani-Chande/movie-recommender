#!/usr/bin/env python3
"""Train Model C using confidence-weighted implicit ALS."""

import argparse
from pathlib import Path

from .engine import Features
from .experiment import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-zip", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True, help="Create a directory for factors, mappings, and recommendations")
    parser.add_argument("--results-dir", type=Path, required=True, help="Create a directory for metrics and run reports")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--users", type=int, default=25000)
    selection.add_argument("--all-users", action="store_true", help="Use every user in training watches or ratings")
    parser.add_argument("--subset-seed", default="model-c-v1")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--factors", type=int, default=32)
    parser.add_argument("--regularization", type=float, default=0.1)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--threads", type=int, choices=(1, 2, 3, 4), default=2)
    parser.add_argument("--confidence-scale", type=float, default=10)
    parser.add_argument("--rating-weight", type=float, default=2)
    parser.add_argument("--negative-weight", type=float, default=2)
    parser.add_argument("--half-life-days", type=float, default=7)
    parser.add_argument("--engagement-weight", type=float, default=0.25)
    parser.add_argument("--no-tune", action="store_true", help="Single configuration, still evaluated on validation first")
    args = parser.parse_args()
    features = Features(confidence_scale=args.confidence_scale, rating_weight=args.rating_weight, negative_weight=args.negative_weight, half_life_days=args.half_life_days, engagement_weight=args.engagement_weight)
    run(args.data_zip, args.model_dir, args.results_dir, None if args.all_users else args.users, args.subset_seed, args.seed, args.factors, args.regularization, args.iterations, args.threads, features, not args.no_tune)


if __name__ == "__main__":
    main()
