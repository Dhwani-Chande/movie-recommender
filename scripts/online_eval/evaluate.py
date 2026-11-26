#!/usr/bin/env python3
"""Online hit rate: did users watch a recommended movie soon after the request?

A successful recommendation request is a hit when the same user starts watching
one of the returned movies within the follow-up window. Requests are excluded
when their window runs past the end of the data or overlaps an hour with no
logged requests (a collection gap), so missing data never counts as a miss.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator

DEFAULT_WINDOW_HOURS = 24
EPOCH = datetime(1970, 1, 1)


@dataclass(frozen=True)
class Request:
    ts: datetime
    user_id: str
    movies: tuple[str, ...]


@dataclass
class RequestScan:
    """First-pass summary of a requests file."""

    statuses: Counter = field(default_factory=Counter)
    successful: int = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    hours: set[int] = field(default_factory=set)
    users: set[str] = field(default_factory=set)
    lists: Counter = field(default_factory=Counter)

    @property
    def fallback_list(self) -> tuple[str, ...]:
        return parse_movies(self.lists.most_common(1)[0][0]) if self.lists else ()


def parse_ts(value: str) -> datetime | None:
    """Parse stream timestamps, which may lack seconds or carry nanoseconds."""
    value = (value or "").strip()
    if "." in value:
        value = value[: value.index(".") + 7]  # keep at most microseconds
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_movies(results: str) -> tuple[str, ...]:
    return tuple(movie.strip() for movie in (results or "").split(",") if movie.strip())


def hour_of(ts: datetime) -> int:
    return int((ts - EPOCH).total_seconds() // 3600)


def open_csv(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    return opener(path, "rt", encoding="utf-8", newline="")


def read_requests(path: Path, statuses: Counter | None = None) -> Iterator[tuple[datetime, str, str, str]]:
    """Yield (ts, user_id, status, results) per valid row; count statuses, malformed rows as 'invalid'."""
    with open_csv(path) as handle:
        for row in csv.DictReader(handle):
            ts = parse_ts(row.get("ts", ""))
            user_id = (row.get("user_id") or "").strip()
            status = (row.get("status") or "").strip()
            if ts is None or not user_id:
                if statuses is not None:
                    statuses["invalid"] += 1
                continue
            if statuses is not None:
                statuses[status] += 1
            yield ts, user_id, status, row.get("results") or ""


def scan_requests(path: Path, start: datetime | None = None) -> RequestScan:
    """Pass 1: statuses, time range, active hours, users and list counts, without keeping requests."""
    scan = RequestScan()
    for ts, user_id, status, results in read_requests(path, scan.statuses):
        scan.hours.add(hour_of(ts))
        scan.first_ts = ts if scan.first_ts is None or ts < scan.first_ts else scan.first_ts
        scan.last_ts = ts if scan.last_ts is None or ts > scan.last_ts else scan.last_ts
        if status != "200" or (start is not None and ts < start) or not results.strip():
            continue
        scan.successful += 1
        scan.users.add(user_id)
        scan.lists[results.replace(" ", "")] += 1
    return scan


def iter_requests(path: Path, start: datetime | None = None) -> Iterator[Request]:
    """Pass 2: successful requests at or after `start`, one at a time."""
    for ts, user_id, status, results in read_requests(path):
        movies = parse_movies(results)
        if status == "200" and movies and (start is None or ts >= start):
            yield Request(ts, user_id, movies)


def load_requests(path: Path) -> tuple[list[Request], Counter[str]]:
    """Successful requests and a count of every status (for small files and tests)."""
    statuses: Counter[str] = Counter()
    requests = [
        Request(ts, user_id, parse_movies(results))
        for ts, user_id, status, results in read_requests(path, statuses)
        if status == "200" and parse_movies(results)
    ]
    return requests, statuses


def load_watches(path: Path, users: set[str] | None = None) -> dict[str, list[tuple[datetime, str]]]:
    """Each user's (first watch time, movie) pairs sorted by time."""
    watches: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    movie_ids: dict[str, str] = {}  # share one string per movie to save memory
    with open_csv(path) as handle:
        for row in csv.DictReader(handle):
            user_id = (row.get("user_id") or "").strip()
            movie_id = (row.get("movie_id") or "").strip()
            ts = parse_ts(row.get("first_ts", ""))
            if ts is None or not user_id or not movie_id or (users is not None and user_id not in users):
                continue
            watches[user_id].append((ts, movie_ids.setdefault(movie_id, movie_id)))
    for events in watches.values():
        events.sort()
    return dict(watches)


def gap_hours(active_hours: set[int]) -> set[int]:
    """Hours between the first and last active hour with no logged requests."""
    if not active_hours:
        return set()
    return set(range(min(active_hours), max(active_hours) + 1)) - active_hours


def evaluate(
    requests: Iterable[Request],
    watches: dict[str, list[tuple[datetime, str]]],
    window: timedelta = timedelta(hours=DEFAULT_WINDOW_HOURS),
    data_end: datetime | None = None,
    fallback_list: tuple[str, ...] | None = None,
    missing_hours: set[int] = frozenset(),
) -> dict:
    """Request- and user-level hit rates, overall and for personalized vs fallback answers."""
    if data_end is None or fallback_list is None:
        requests = list(requests)
        if not requests:
            raise ValueError("no successful recommendation requests")
        if data_end is None:
            data_end = max([r.ts for r in requests] + [ts for events in watches.values() for ts, _ in events])
        if fallback_list is None:
            # The most common list is the popularity fallback, as in the M1 personalization check.
            fallback_list = Counter(request.movies for request in requests).most_common(1)[0][0]
    cutoff = data_end - window
    window_hours = math.ceil(window.total_seconds() / 3600)
    gap_starts = {hour - offset for hour in missing_hours for offset in range(window_hours + 1)}

    totals = {group: Counter() for group in ("all", "personalized", "fallback")}
    excluded = Counter()
    user_hit: dict[str, bool] = {}
    first_request = None
    for request in requests:
        first_request = request.ts if first_request is None or request.ts < first_request else first_request
        if request.ts > cutoff:
            excluded["window_past_data_end"] += 1
            continue
        if hour_of(request.ts) in gap_starts:
            excluded["window_overlaps_gap"] += 1
            continue
        events = watches.get(request.user_id, [])
        start = bisect.bisect_right(events, (request.ts, "￿"))
        watched = {movie for ts, movie in events[start:] if ts <= request.ts + window}
        hit = bool(watched & set(request.movies))
        group = "fallback" if request.movies == fallback_list else "personalized"
        for name in ("all", group):
            totals[name]["requests"] += 1
            totals[name]["followed_by_watch"] += bool(watched)
            totals[name]["hits"] += hit
        user_hit[request.user_id] = user_hit.get(request.user_id, False) or hit
    if first_request is None:
        raise ValueError("no successful recommendation requests")

    def summary(counts: Counter) -> dict:
        requests_n, followed, hits = counts["requests"], counts["followed_by_watch"], counts["hits"]
        return {
            "requests": requests_n,
            "followed_by_watch": followed,
            "hits": hits,
            "hit_rate": hits / requests_n if requests_n else None,
            "hit_rate_given_watch": hits / followed if followed else None,
        }

    return {
        "window_hours": window.total_seconds() / 3600,
        "first_request": first_request.isoformat(),
        "data_end": data_end.isoformat(),
        "eligible_cutoff": cutoff.isoformat(),
        "excluded_requests": dict(excluded),
        "gap_hours": len(missing_hours),
        "overall": summary(totals["all"]),
        "personalized": summary(totals["personalized"]),
        "fallback": summary(totals["fallback"]),
        "users": len(user_hit),
        "users_with_hit": sum(user_hit.values()),
        "user_hit_rate": sum(user_hit.values()) / len(user_hit) if user_hit else None,
        "fallback_list_size": len(fallback_list),
    }


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=Path, required=True, help="requests.csv(.gz) from a data snapshot")
    parser.add_argument("--watches", type=Path, required=True, help="watches.csv(.gz) from the same snapshot")
    parser.add_argument("--start", type=parse_ts, help="Only count requests at or after this UTC time (model deploy time)")
    parser.add_argument("--window-hours", type=float, default=DEFAULT_WINDOW_HOURS)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.window_hours <= 0:
        parser.error("--window-hours must be positive")

    scan = scan_requests(args.requests, args.start)
    if not scan.successful:
        parser.error("no successful requests in the selected period")
    watches = load_watches(args.watches, scan.users)
    last_watch = max((events[-1][0] for events in watches.values()), default=scan.last_ts)
    missing = gap_hours(scan.hours)
    results = evaluate(
        iter_requests(args.requests, args.start),
        watches,
        timedelta(hours=args.window_hours),
        data_end=max(scan.last_ts, last_watch),
        fallback_list=scan.fallback_list,
        missing_hours=missing,
    )
    results["start"] = args.start.isoformat() if args.start else None
    results["successful_requests"] = scan.successful
    results["request_statuses"] = dict(scan.statuses)
    results["inputs"] = {
        "requests": str(args.requests), "requests_sha256": sha256(args.requests),
        "watches": str(args.watches), "watches_sha256": sha256(args.watches),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    overall = results["overall"]
    print(f"hit_rate={overall['hit_rate']:.4f} hits={overall['hits']} requests={overall['requests']} -> {args.output}")


if __name__ == "__main__":
    main()
