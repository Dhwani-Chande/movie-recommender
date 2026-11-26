"""Analyze self-descriptions in the background and serve cached cold-start rankings."""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable

from scripts.cold_start.llm import GENRES, GenreResult, description_to_genres
from scripts.cold_start.rank import LIMIT, rank_for_genres

LOGGER = logging.getLogger(__name__)


class ColdStartStore:
    """Per-process cache of genres derived from new users' self-descriptions.

    `add_description` returns immediately and runs the LLM on a worker thread, so
    request handling only ever reads the cache through `rank`.
    """

    def __init__(
        self,
        catalog: list[dict],
        popular: Iterable[str] = (),
        genres: Iterable[str] | None = None,
        analyze: Callable[..., GenreResult] = description_to_genres,
        max_workers: int = 2,
        limit: int = LIMIT,
    ) -> None:
        self.catalog = catalog
        self.popular = list(popular)
        self.genres = list(genres) if genres else list(GENRES)
        self.limit = limit
        self._analyze = analyze
        self._user_genres: dict[str, list[str]] = {}
        self._pending: set[str] = set()
        self._usage = {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cold-start")

    @classmethod
    def from_file(cls, path: Path | str, popular: Iterable[str] = (), **kwargs) -> "ColdStartStore":
        """Load a catalog written by build_catalog.py."""
        with Path(path).open(encoding="utf-8") as handle:
            data = json.load(handle)
        movies = data.get("movies")
        if not isinstance(movies, list) or not all(isinstance(entry, dict) and "movie_id" in entry for entry in movies):
            raise ValueError("catalog movies must be a list of objects with movie_id")
        return cls(movies, popular=popular, genres=data.get("genres"), **kwargs)

    def add_description(self, user_id: str, text: str) -> Future | None:
        """Queue a description for analysis; ignore users already known or pending."""
        with self._lock:
            if user_id in self._user_genres or user_id in self._pending:
                return None
            self._pending.add(user_id)
        return self._executor.submit(self._run, user_id, text)

    def _run(self, user_id: str, text: str) -> None:
        try:
            result = self._analyze(text, allowed=self.genres)
        except Exception as exc:
            LOGGER.warning("cold_start_analyze user_failed error=%s", type(exc).__name__)
            result = GenreResult([], error=type(exc).__name__)
        with self._lock:
            self._pending.discard(user_id)
            self._usage["calls"] += 1
            self._usage["failures"] += result.error is not None
            self._usage["prompt_tokens"] += result.prompt_tokens
            self._usage["completion_tokens"] += result.completion_tokens
            if result.genres:
                self._user_genres[user_id] = result.genres

    def genres_for(self, user_id: str) -> list[str] | None:
        with self._lock:
            genres = self._user_genres.get(user_id)
        return list(genres) if genres else None

    def rank(self, user_id: str, exclude: Iterable[str] = ()) -> list[str] | None:
        """Cold-start ranking for the user, or None so the caller uses its fallback."""
        genres = self.genres_for(user_id)
        if genres is None:
            return None
        return rank_for_genres(genres, self.catalog, self.popular, exclude, self.limit)

    def usage(self) -> dict[str, int]:
        with self._lock:
            return dict(self._usage)

    def close(self) -> None:
        self._executor.shutdown(wait=True)
