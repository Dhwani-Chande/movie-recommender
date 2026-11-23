"""Stream precomputed recommendations into the compressed Flask serving artifact."""

import gzip
import json
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

LIMIT = 20


def save_model(path: Path, fallback: list[str], ranked_users: Iterable[tuple[str, list[str]]]) -> None:
    """Publish a complete gzip file, even when replacing a previous artifact."""
    if not fallback:
        raise ValueError('cannot save a model with an empty fallback')
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as stage:
        candidate = Path(stage) / path.name
        with gzip.open(candidate, 'wt', encoding='utf-8') as handle:
            handle.write(f'{{"model":"popularity-bm25-hybrid","limit":{LIMIT},"popular_movies":')
            handle.write(json.dumps(fallback))
            handle.write(',"recommendations":{')
            for index, (user_id, ranking) in enumerate(ranked_users):
                if index:
                    handle.write(',')
                handle.write(json.dumps(user_id))
                handle.write(':')
                handle.write(json.dumps(ranking))
                if (index + 1) % 50000 == 0:
                    print(f'Processed {index + 1:,} users...')
            handle.write('}}')
        candidate.replace(path)
