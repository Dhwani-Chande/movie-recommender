"""Compute Hit Rate, Recall, NDCG, Precision, and catalog coverage at 20."""

from __future__ import annotations

from collections import defaultdict
import math


def truth_from_watches(events) -> dict[str, set[str]]:
    """Collect each user's distinct held-out watched movies."""
    result = defaultdict(set)
    for event in events:
        result[event.user].add(event.movie)
    return dict(result)


def truth_from_ratings(events, minimum: int = 4) -> dict[str, set[str]]:
    """Collect held-out movies rated at least ``minimum`` by each user."""
    result = defaultdict(set)
    for event in events:
        if event.value >= minimum:
            result[event.user].add(event.movie)
    return dict(result)


def evaluate(recommendations: dict[str, list[str]], truth: dict[str, set[str]], seen: dict[str, set[str]], candidates: set[str], limit: int = 20) -> dict:
    """Evaluate ranked lists against unique, training-unseen targets per user.

    Hit Rate is the fraction of eligible users with at least one hit. Recall
    is the per-user fraction of targets retrieved, averaged over users. NDCG
    discounts hits by their rank. Unretrievable targets count as misses.
    """
    recalls, ndcgs, precisions = [], [], []
    total_hits = total_targets = cold = removed = skipped = 0
    users_with_hit = 0
    recommended = set()
    for user, targets in sorted(truth.items()):
        eligible = set(targets) - seen.get(user, set())
        removed += len(targets) - len(eligible)
        if not eligible:
            skipped += 1
            continue
        ranking = recommendations.get(user, [])[:limit]
        if len(set(ranking)) != len(ranking) or set(ranking) & seen.get(user, set()):
            raise ValueError("ranking contains duplicates or already-seen movies")
        hits = len(set(ranking) & eligible)
        dcg = sum(1 / math.log2(rank + 2) for rank, movie in enumerate(ranking) if movie in eligible)
        ideal = sum(1 / math.log2(rank + 2) for rank in range(min(limit, len(eligible))))
        recalls.append(hits / len(eligible))
        ndcgs.append(dcg / ideal)
        precisions.append(hits / limit)
        total_hits += hits
        users_with_hit += int(hits > 0)
        total_targets += len(eligible)
        cold += len(eligible - candidates)
        recommended.update(ranking)
    mean = lambda values: sum(values) / len(values) if values else None
    return {
        "users_evaluated": len(recalls), "users_without_eligible_targets": skipped,
        "eligible_user_movie_pairs": total_targets, "excluded_already_seen_targets": removed,
        "hits": total_hits, "macro_recall_at_20": mean(recalls),
        "users_with_hit": users_with_hit,
        "hit_rate_at_20": users_with_hit / len(recalls) if recalls else None,
        "macro_ndcg_at_20": mean(ndcgs), "macro_precision_at_20": mean(precisions),
        "micro_recall_at_20": total_hits / total_targets if total_targets else None,
        "unretrievable_target_pairs": cold,
        "unretrievable_target_fraction": cold / total_targets if total_targets else None,
        "recommended_distinct_movies": len(recommended),
        "catalog_coverage": len(recommended & candidates) / len(candidates) if candidates else None,
    }


def metric_differences(current: dict, recorded: dict, prefix: str = "") -> list[str]:
    """Find changed recorded values, allowing newly added metrics.

    Older reports contain explanatory ``note`` fields. Compare their metric
    values and counts while allowing descriptions to be updated separately.
    Float metrics use relative tolerance 1e-12 and absolute tolerance 1e-15
    for cross-version summation rounding. Integer counts are compared exactly.
    """
    differences = []
    for key, value in recorded.items():
        if key == "note":
            continue
        path = f"{prefix}.{key}" if prefix else key
        if key not in current:
            differences.append(path)
        elif isinstance(value, dict) and isinstance(current[key], dict):
            differences.extend(metric_differences(current[key], value, path))
        elif isinstance(value, float) and isinstance(current[key], (int, float)):
            if not math.isclose(current[key], value, rel_tol=1e-12, abs_tol=1e-15):
                differences.append(path)
        elif current[key] != value:
            differences.append(path)
    return differences
