"""Load snapshot CSVs, select users, and create chronological validation data."""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
import hashlib
import io
from pathlib import Path
import re
from typing import Iterator
import zipfile


@dataclass(frozen=True)
class Watch:
    user: str
    movie: str
    first: datetime
    last: datetime
    max_minute: int


@dataclass(frozen=True)
class Rating:
    user: str
    movie: str
    value: int
    timestamp: datetime


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def validate_ids(user: str, movie: str) -> None:
    if not isinstance(user, str) or re.fullmatch(r"[0-9]{1,64}", user) is None:
        raise ValueError("invalid user ID")
    if not isinstance(movie, str) or not movie or any(
        c.isspace() or c in ",/\\" or ord(c) < 32 or ord(c) == 127 for c in movie
    ):
        raise ValueError("invalid movie ID")


def rows(archive: Path, member: str, required: set[str]) -> Iterator[dict]:
    with zipfile.ZipFile(archive) as packed:
        with packed.open(member) as compressed:
            with gzip.GzipFile(fileobj=compressed) as data:
                with io.TextIOWrapper(data, encoding="utf-8", newline="") as text:
                    reader = csv.DictReader(text)
                    if not required.issubset(reader.fieldnames or []):
                        raise ValueError(f"{member}: missing columns {sorted(required)}")
                    for number, row in enumerate(reader, 2):
                        if any(row.get(key) in (None, "") for key in required):
                            raise ValueError(f"{member}:{number}: missing value")
                        yield row


def read_watches(archive: Path, member: str, users: set[str]) -> list[Watch]:
    result = []
    seen = set()
    for row in rows(archive, member, {"user_id", "movie_id", "first_ts", "last_ts", "max_minute"}):
        if row["user_id"] not in users:
            continue
        validate_ids(row["user_id"], row["movie_id"])
        event = Watch(row["user_id"], row["movie_id"], timestamp(row["first_ts"]), timestamp(row["last_ts"]), int(row["max_minute"]))
        if event.last < event.first or event.max_minute < 0:
            raise ValueError("invalid watch timestamps or minute")
        key = (event.user, event.movie)
        if key in seen:
            raise ValueError("duplicate watch pair: release must be deduplicated")
        seen.add(key)
        result.append(event)
    return result


def read_ratings(archive: Path, member: str, users: set[str]) -> list[Rating]:
    result = []
    seen = set()
    for row in rows(archive, member, {"user_id", "movie_id", "rating", "ts"}):
        if row["user_id"] not in users:
            continue
        validate_ids(row["user_id"], row["movie_id"])
        event = Rating(row["user_id"], row["movie_id"], int(row["rating"]), timestamp(row["ts"]))
        if not 1 <= event.value <= 5:
            raise ValueError("ratings must be integers from 1 to 5")
        key = (event.user, event.movie)
        if key in seen:
            raise ValueError("duplicate rating pair: release must keep latest rating")
        seen.add(key)
        result.append(event)
    return result


def select_users(archive: Path, count: int | None, seed: str) -> list[str]:
    if count is not None and count < 1:
        raise ValueError("user count must be positive")
    users = {row["user_id"] for row in rows(archive, "split/train_watches.csv.gz", {"user_id"})}
    if count is None:
        # Full-data selection includes both watch and rating users.
        users.update(row["user_id"] for row in rows(archive, "split/train_ratings.csv.gz", {"user_id"}))
    if any(re.fullmatch(r"[0-9]{1,64}", user) is None for user in users):
        raise ValueError("invalid user ID in training snapshot")
    if count is None:
        return sorted(users)
    chosen = sorted(users, key=lambda user: (hashlib.sha256(f"{seed}:{user}".encode()).digest(), user))[:count]
    return sorted(chosen)


def validation_split(watches: list[Watch], ratings: list[Rating]):
    """Hold out the latest distinct start time; embargo all later ratings."""
    by_user = defaultdict(list)
    for event in watches:
        by_user[event.user].append(event)
    cutoffs = {}
    for user, history in by_user.items():
        times = {event.first for event in history}
        if len(times) >= 2:
            cutoffs[user] = max(times)
    fit, heldout = [], []
    for event in watches:
        (heldout if event.user in cutoffs and event.first >= cutoffs[event.user] else fit).append(event)
    fit_ratings = [event for event in ratings if event.user not in cutoffs or event.timestamp < cutoffs[event.user]]
    # Latest-only rating snapshots cannot recover an older rating if the
    # retained rating is after the cutoff: dropping it is conservative.
    return fit, fit_ratings, heldout, cutoffs


def audit_test_order(watches: list[Watch], ratings: list[Rating], test_watches: list[Watch], test_ratings: list[Rating]) -> None:
    latest = {}
    train_pairs = {(event.user, event.movie) for event in watches}
    for event in watches:
        latest[event.user] = max(latest.get(event.user, event.first), event.first)
    for event in ratings:
        latest[event.user] = max(latest.get(event.user, event.timestamp), event.timestamp)
    for event in test_watches:
        if (event.user, event.movie) in train_pairs:
            raise ValueError("watch train/test pair overlap")
    for event in [*test_watches, *test_ratings]:
        when = event.first if isinstance(event, Watch) else event.timestamp
        if event.user in latest and when < latest[event.user]:
            raise ValueError("test event precedes same-user training event")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
