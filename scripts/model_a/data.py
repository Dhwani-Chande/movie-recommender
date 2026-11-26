"""Read the prepared watch pairs used by Model A training and evaluation."""

import csv
import gzip
import re
from collections import defaultdict
from pathlib import Path


def valid_movie_id(movie: str) -> bool:
    """Use the same movie ID rules as the recommendation service."""
    return bool(movie) and not re.search(r'[\s,/\\\x00-\x1f\x7f]', movie)


def load_watch_history(path: Path) -> dict[str, set[str]]:
    """Load unique watched movies per user from a plain or gzipped CSV."""
    history: dict[str, set[str]] = defaultdict(set)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', newline='') as handle:
        reader = csv.DictReader(handle)
        if not {'user_id', 'movie_id'}.issubset(reader.fieldnames or []):
            raise ValueError(f'{path}: missing user_id or movie_id column')
        for row in reader:
            if row.get('event_type', 'watch') != 'watch':
                continue
            user = row['user_id']
            movie = row['movie_id']
            if not re.fullmatch(r'[0-9]{1,64}', user or '') or not valid_movie_id(movie):
                raise ValueError(f'{path}:{reader.line_num}: invalid user_id or movie_id')
            history[user].add(movie)
    return history
