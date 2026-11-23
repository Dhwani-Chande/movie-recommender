#!/usr/bin/env python3
"""Evaluate Model A using macro-averaged per-user Recall@20."""

import argparse
import gzip
import json
from pathlib import Path

if __package__:
    from .data import load_watch_history
else:  # Preserve direct execution of scripts/model_a/evaluate.py.
    from data import load_watch_history


def evaluate_model(model: dict, train_history: dict[str, set[str]],
                   test_history: dict[str, set[str]]) -> dict[str, int | float]:
    """Compare saved rankings with unique held-out movies unseen in training."""
    recommendations = model['recommendations']
    fallback = model['popular_movies']
    limit = model.get('limit', 20)
    if type(limit) is not int or limit < 1:
        raise ValueError('model limit must be a positive integer')
    k = min(20, limit)
    users = relevant_movies = hits = 0
    recall_sum = 0.0
    for user_id, test_movies in test_history.items():
        eligible = test_movies - train_history.get(user_id, set())
        if not eligible:
            continue
        ranked = recommendations.get(user_id, fallback)[:k]
        user_hits = len(eligible.intersection(ranked))
        hits += user_hits
        relevant_movies += len(eligible)
        recall_sum += user_hits / len(eligible)
        users += 1
    if not users:
        raise ValueError('no eligible test users for Recall@20')
    return {
        'users_evaluated': users,
        'relevant_user_movies': relevant_movies,
        'hits': hits,
        'macro_recall_at_20': recall_sum / users,
        'micro_recall_at_20': hits / relevant_movies,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train', type=Path,
                        default=Path('data/movielog4_data_20261021/split/train_watches.csv.gz'))
    parser.add_argument('--test', type=Path,
                        default=Path('data/movielog4_data_20261021/split/test_watches.csv.gz'))
    parser.add_argument('--model', type=Path, default=Path('models/model_a.json.gz'))
    parser.add_argument('--output', type=Path, help='Optional JSON file for evaluation results')
    args = parser.parse_args()

    opener = gzip.open if args.model.suffix == '.gz' else open
    with opener(args.model, 'rt', encoding='utf-8') as handle:
        model = json.load(handle)
    metrics = evaluate_model(model, load_watch_history(args.train), load_watch_history(args.test))
    print('\nModel A Evaluation Results')
    print('---------------------------')
    print('Users evaluated:', metrics['users_evaluated'])
    print('Relevant user-movie pairs:', metrics['relevant_user_movies'])
    print('Correct recommendations (hits):', metrics['hits'])
    print(f"Macro Recall@20: {metrics['macro_recall_at_20']:.6f}")
    print(f"Micro Recall@20: {metrics['micro_recall_at_20']:.6f}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(metrics, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
