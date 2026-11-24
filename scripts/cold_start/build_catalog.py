#!/usr/bin/env python3
"""Build the genre catalog used for cold-start ranking.

Counts distinct viewers per movie in a training watch file, then looks up the
genres of the most-watched movies once through the movie metadata API.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import logging
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

LOGGER = logging.getLogger(__name__)
DEFAULT_API_URL = "http://localhost:8085"
DEFAULT_OUTPUT = Path("models/cold_start/genre_catalog.json")


def count_viewers(path: Path) -> list[str]:
    """Movie IDs ordered by distinct viewers, ties broken by movie ID."""
    opener = gzip.open if path.suffix == ".gz" else open
    viewers: Counter[str] = Counter()
    seen: set[tuple[str, str]] = set()
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            pair = ((row.get("user_id") or "").strip(), (row.get("movie_id") or "").strip())
            if all(pair) and pair not in seen:
                seen.add(pair)
                viewers[pair[1]] += 1
    return [movie for movie, _ in sorted(viewers.items(), key=lambda item: (-item[1], item[0]))]


def extract_genres(payload: object) -> list[str]:
    """Genre names from a /movie response, accepting names, {"name": ...} objects, or a comma string."""
    raw = payload.get("genres") if isinstance(payload, dict) else None
    if isinstance(raw, str):
        raw = raw.split(",")
    genres: list[str] = []
    for value in raw if isinstance(raw, list) else []:
        name = value.get("name") if isinstance(value, dict) else value
        if isinstance(name, str) and name.strip() and name.strip() not in genres:
            genres.append(name.strip())
    return genres


def fetch_movie(api_url: str, movie_id: str, timeout: float = 5.0) -> dict | None:
    """Fetch one movie's metadata; return None on any HTTP, network, or JSON error."""
    url = f"{api_url.rstrip('/')}/movie/{quote(movie_id, safe='+')}"
    try:
        with urlopen(url, timeout=timeout) as response:
            payload = json.load(response)
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        LOGGER.warning("movie_lookup_failed movie=%s error=%s", movie_id, type(exc).__name__)
        return None
    return payload if isinstance(payload, dict) else None


def build_catalog(movies: Iterable[str], fetch: Callable[[str], dict | None], delay: float = 0.0) -> dict:
    """Catalog entries in popularity order; movies without genres are skipped."""
    entries = []
    for movie_id in movies:
        genres = extract_genres(fetch(movie_id))
        if genres:
            entries.append({"movie_id": movie_id, "genres": genres})
        if delay:
            time.sleep(delay)
    all_genres = sorted({genre for entry in entries for genre in entry["genres"]})
    return {"genres": all_genres, "movies": entries}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True, help="Training watches CSV with user_id and movie_id")
    parser.add_argument("--top", type=int, default=500, help="Number of most-watched movies to look up")
    parser.add_argument("--api-url", default=os.environ.get("MOVIE_API_URL", DEFAULT_API_URL))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds between API calls")
    args = parser.parse_args()
    if not 1 <= args.top <= 5000:
        parser.error("--top must be 1..5000")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    movies = count_viewers(args.train)[: args.top]
    catalog = build_catalog(movies, lambda movie: fetch_movie(args.api_url, movie), args.delay)
    catalog["source"] = {
        "train": str(args.train),
        "train_sha256": hashlib.sha256(args.train.read_bytes()).hexdigest(),
        "top": args.top,
        "api_url": args.api_url,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalog, indent=1) + "\n", encoding="utf-8")
    LOGGER.info("catalog_written movies=%d genres=%d path=%s", len(catalog["movies"]), len(catalog["genres"]), args.output)


if __name__ == "__main__":
    main()
