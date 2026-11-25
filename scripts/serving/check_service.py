#!/usr/bin/env python3
"""Check recommendation API responses and latency."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import platform
import time
from urllib.request import urlopen


def percentile(values: list[float], percent: float) -> float:
    """Nearest-rank percentile of request durations in milliseconds."""
    return sorted(values)[max(0, math.ceil(len(values) * percent / 100) - 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8083")
    parser.add_argument("--model", type=Path, default=Path(__file__).resolve().parents[2] / "models/model_a/model_a_20261024.json.gz")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.requests <= 10000 or not 1 <= args.concurrency <= 32:
        parser.error("requests must be 1..10000 and concurrency 1..32")
    opener = gzip.open if args.model.suffix == ".gz" else open
    with opener(args.model, "rt", encoding="utf-8") as handle:
        model = json.load(handle)
    digest = hashlib.sha256(args.model.read_bytes()).hexdigest()
    recommendations = model["recommendations"]
    fallback = model["popular_movies"]
    limit = min(model.get("limit", 20), 20)
    # Deliberately include distinct known-user rankings and an unknown user.
    users = []
    rankings = set()
    for user, movies in recommendations.items():
        ranking = tuple(movies[:limit])
        if ranking not in rankings:
            users.append(user)
            rankings.add(ranking)
        if len(users) == 20:
            break
    unknown = "999999999"
    while unknown in recommendations:
        unknown += "9"
    users.append(unknown)
    base = args.base_url.rstrip("/")
    with urlopen(base + "/health", timeout=5) as response:
        if response.status != 200 or response.read() != b"ok\n":
            raise SystemExit("health check failed")

    def check(index: int) -> dict:
        user = users[index % len(users)]
        expected = ",".join(recommendations.get(user, fallback)[:limit])
        started = time.perf_counter()
        try:
            with urlopen(base + "/recommend/" + user, timeout=5) as response:
                body = response.read().decode("utf-8")
                valid = (
                    response.status == 200
                    and response.headers.get_content_type() == "text/plain"
                    and response.headers.get("X-Model-SHA256") == digest
                    and body == expected
                )
            error = None if valid else "response differs from expected artifact/contract"
        except Exception as exc:
            error = str(exc)
        return {"duration_ms": (time.perf_counter() - started) * 1000, "error": error}

    # Warmup is excluded from measurement, and failures abort the check.
    for index in range(len(users)):
        result = check(index)
        if result["error"]:
            raise SystemExit("warmup failed: " + result["error"])
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(check, range(args.requests)))
    elapsed = time.perf_counter() - started
    durations = [result["duration_ms"] for result in results]
    failures = [result["error"] for result in results if result["error"]]
    slow = sum(duration >= 800 for duration in durations)
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(), "python": platform.python_version(),
        "base_url": base, "model_sha256": digest,
        "requests": args.requests, "concurrency": args.concurrency,
        "warmup_requests": len(users), "sample_users": len(users),
        "sample_distinct_rankings": len(rankings | {tuple(fallback[:limit])}),
        "valid_responses": args.requests - len(failures), "failures": len(failures),
        "requests_at_or_above_800ms": slow,
        "elapsed_seconds": round(elapsed, 3),
        "requests_per_second": round(args.requests / elapsed, 2),
        "latency_ms": {name: round(percentile(durations, value), 3) for name, value in (("p50", 50), ("p95", 95), ("p99", 99), ("max", 100))},
        "error_examples": failures[:5],
        "method": "Known/unknown-user requests; warmup excluded; nearest-rank latency percentiles.",
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    raise SystemExit(1 if failures or slow else 0)


if __name__ == "__main__":
    main()
