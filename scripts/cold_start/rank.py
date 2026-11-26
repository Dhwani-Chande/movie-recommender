"""Rank catalog movies for a set of preferred genres."""

from __future__ import annotations

from typing import Iterable

LIMIT = 20


def rank_for_genres(
    genres: Iterable[str],
    catalog: list[dict],
    popular: Iterable[str] = (),
    exclude: Iterable[str] = (),
    limit: int = LIMIT,
) -> list[str]:
    """Order movies by matched genres, then popularity, padding with popular movies.

    `catalog` holds {"movie_id", "genres"} entries in descending popularity.
    """
    wanted = {genre.lower() for genre in genres}
    skipped = set(exclude)
    matches = []
    for position, entry in enumerate(catalog):
        overlap = len(wanted & {genre.lower() for genre in entry.get("genres", [])})
        if overlap and entry["movie_id"] not in skipped:
            matches.append((-overlap, position, entry["movie_id"]))
    ranked = [movie for _, _, movie in sorted(matches)]

    selected = set(ranked)
    padding = [entry["movie_id"] for entry in catalog]
    for movie in [*padding, *popular]:
        if len(ranked) >= limit:
            break
        if movie not in selected and movie not in skipped:
            ranked.append(movie)
            selected.add(movie)
    return ranked[:limit]
