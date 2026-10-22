"""Build weighted watch/rating interactions, fit ALS, and rank unseen movies."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
import math

from implicit.cpu.als import AlternatingLeastSquares
import numpy as np
from scipy.sparse import csr_matrix
from threadpoolctl import threadpool_limits

from .data import Rating, Watch


@dataclass(frozen=True)
class Features:
    confidence_scale: float = 10.0
    rating_weight: float = 2.0
    negative_weight: float = 2.0
    half_life_days: float = 7.0
    engagement_weight: float = 0.25
    engagement_cap_minutes: int = 90

    def __post_init__(self):
        values = (self.confidence_scale, self.rating_weight, self.negative_weight, self.engagement_weight)
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("feature weights must be finite and nonnegative")
        if not math.isfinite(self.half_life_days) or self.half_life_days <= 0 or self.engagement_cap_minutes < 1:
            raise ValueError("half life and engagement cap must be positive")


@dataclass
class Inputs:
    users: list[str]
    movies: list[str]
    confidence: csr_matrix
    seen: dict[str, set[str]]
    candidates: np.ndarray
    popularity: list[str]
    positive_users: set[str]
    stats: dict

    @cached_property
    def user_index(self):
        return {user: i for i, user in enumerate(self.users)}

    @cached_property
    def movie_index(self):
        return {movie: i for i, movie in enumerate(self.movies)}


def build_inputs(watches: list[Watch], ratings: list[Rating], users: list[str], features: Features, cutoffs: dict[str, datetime] | None = None) -> Inputs:
    """Combine recency, engagement, and ratings into a signed confidence matrix."""
    user_set = set(users)
    if len(user_set) != len(users) or not users:
        raise ValueError("users must be nonempty and unique")
    if any(event.user not in user_set for event in [*watches, *ratings]):
        raise ValueError("event user not in selected users")
    if len({(e.user, e.movie) for e in watches}) != len(watches) or len({(e.user, e.movie) for e in ratings}) != len(ratings):
        raise ValueError("duplicate interactions")
    references = {}
    for event in [*watches, *ratings]:
        when = event.first if isinstance(event, Watch) else event.timestamp
        references[event.user] = max(references.get(event.user, when), when)
    for user, cutoff in (cutoffs or {}).items():
        if user in references and references[user] >= cutoff:
            raise ValueError("training event at or after validation cutoff")
        references[user] = cutoff

    def decay(user: str, when: datetime) -> float:
        days = (references[user] - when).total_seconds() / 86400
        if days < 0:
            raise ValueError("event after reference cutoff")
        return 2 ** (-days / features.half_life_days)

    strengths = {}
    seen = defaultdict(set)
    stats = Counter(watch_pairs=len(watches), rating_pairs=len(ratings))
    for event in watches:
        weight = 1.0
        if event.last <= references[event.user]:
            engagement = math.log1p(min(event.max_minute, features.engagement_cap_minutes)) / math.log1p(features.engagement_cap_minutes)
            weight += features.engagement_weight * engagement
            stats["engagement_summaries_available"] += 1
        else:
            stats["engagement_summaries_embargoed"] += 1
        strengths[event.user, event.movie] = weight * decay(event.user, event.first)
        seen[event.user].add(event.movie)
    for event in ratings:
        key = (event.user, event.movie)
        seen[event.user].add(event.movie)
        if event.value >= 4:
            stats["positive_ratings"] += 1
            strengths[key] = strengths.get(key, 0) + features.rating_weight * (event.value - 3) * decay(event.user, event.timestamp)
        elif event.value <= 2:
            stats["negative_ratings"] += 1
            stats["negative_overrides_watch"] += int(key in strengths)
            strengths[key] = -features.negative_weight * (3 - event.value) * decay(event.user, event.timestamp)
        else:
            stats["neutral_ratings"] += 1
    # Neutral rating-only pairs are excluded from confidence but remain seen.
    strengths = {key: value for key, value in strengths.items() if value != 0}
    movies = sorted({movie for history in seen.values() for movie in history})
    if not strengths or not movies:
        raise ValueError("no usable training interactions")
    user_index = {user: i for i, user in enumerate(users)}
    movie_index = {movie: i for i, movie in enumerate(movies)}
    row_ids, columns, values = [], [], []
    popularity = Counter()
    positive_users = set()
    for (user, movie), strength in strengths.items():
        row_ids.append(user_index[user])
        columns.append(movie_index[movie])
        # Library alpha=1: encode complete confidence here, exactly once.
        values.append(math.copysign(1 + features.confidence_scale * abs(strength), strength))
        if strength > 0:
            popularity[movie] += 1
            positive_users.add(user)
    if not popularity:
        raise ValueError("training requires positive interactions")
    confidence = csr_matrix((np.asarray(values, dtype=np.float32), (row_ids, columns)), shape=(len(users), len(movies)))
    confidence.sort_indices()
    candidate_mask = np.array([movie in popularity for movie in movies], dtype=bool)
    popular = sorted(popularity, key=lambda movie: (-popularity[movie], movie))
    stats.update(users=len(users), movies=len(movies), confidence_nonzeros=confidence.nnz, positive_pairs=sum(value > 0 for value in strengths.values()), negative_pairs=sum(value < 0 for value in strengths.values()), candidate_movies=int(candidate_mask.sum()), seen_pairs=sum(map(len, seen.values())))
    return Inputs(users, movies, confidence, dict(seen), candidate_mask, popular, positive_users, dict(stats))


def fit(inputs: Inputs, factors: int, regularization: float, iterations: int, threads: int, seed: int):
    """Fit user/movie vectors using CPU ALS with a single BLAS thread."""
    if factors < 1 or iterations < 1 or threads < 1 or regularization <= 0:
        raise ValueError("invalid ALS configuration")
    # Native ALS already parallelizes across users/items. Nested BLAS threads
    # would oversubscribe the shared VM; scoring can still use two BLAS threads.
    with threadpool_limits(limits=1, user_api="blas"):
        model = AlternatingLeastSquares(factors=factors, regularization=regularization, iterations=iterations, alpha=1.0, num_threads=threads, random_state=seed, dtype=np.float32)
        model.fit(inputs.confidence, show_progress=False)
    if not np.isfinite(model.user_factors).all() or not np.isfinite(model.item_factors).all():
        raise ValueError("non-finite ALS factors")
    return model


def top_indices(scores: np.ndarray, limit: int) -> np.ndarray:
    """Exact top k, including deterministic movie-index tie breaking."""
    eligible = np.flatnonzero(np.isfinite(scores))
    if len(eligible) > limit:
        threshold = np.partition(scores[eligible], -limit)[-limit]
        eligible = eligible[scores[eligible] >= threshold]
    return eligible[np.lexsort((eligible, -scores[eligible]))][:limit]


def recommend(model, inputs: Inputs, users: list[str], limit: int = 20, batch_size: int = 128) -> dict[str, list[str]]:
    """Rank the candidate catalog by dot product and filter training-seen movies."""
    if not 1 <= limit <= 20 or batch_size < 1:
        raise ValueError("invalid ranking limit or batch size")
    user_index = inputs.user_index
    movie_index = inputs.movie_index
    result = {}
    for start in range(0, len(users), batch_size):
        batch = users[start:start + batch_size]
        known = [user for user in batch if user in user_index and user in inputs.positive_users]
        for user in batch:
            if user not in known:
                result[user] = [movie for movie in inputs.popularity if movie not in inputs.seen.get(user, set())][:limit]
        if not known:
            continue
        scores = model.user_factors[[user_index[user] for user in known]] @ model.item_factors.T
        if not np.isfinite(scores).all():
            raise ValueError("non-finite recommendation scores")
        scores[:, ~inputs.candidates] = -np.inf
        for row, user in enumerate(known):
            excluded = [movie_index[movie] for movie in inputs.seen.get(user, set())]
            scores[row, excluded] = -np.inf
            result[user] = [inputs.movies[index] for index in top_indices(scores[row], limit)]
    return result
