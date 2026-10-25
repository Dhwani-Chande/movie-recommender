#!/usr/bin/env python3
"""Measure Model B using the same Flask workload as Model A."""
import argparse
import json
from pathlib import Path
import statistics
import time

from service import create_app


def benchmark(model_path):
    client = create_app(model_path).test_client()
    for user_id in range(1, 101):
        if client.get(f"/recommend/{user_id}").status_code != 200:
            raise RuntimeError("warm-up request failed")
    latencies = []
    started = time.perf_counter()
    for index in range(10000):
        user_id = (index % 1000) + 1
        request_started = time.perf_counter()
        response = client.get(f"/recommend/{user_id}")
        elapsed_ms = (time.perf_counter() - request_started) * 1000
        if response.status_code != 200:
            raise RuntimeError(f"request failed: HTTP {response.status_code}")
        latencies.append(elapsed_ms)
    elapsed = time.perf_counter() - started
    latencies.sort()
    return {
        "warmup_requests": 100,
        "requests": 10000,
        "mean_latency_ms": statistics.mean(latencies),
        "median_latency_ms": statistics.median(latencies),
        "p95_latency_ms": latencies[9499],
        "p99_latency_ms": latencies[9899],
        "throughput_requests_per_second": 10000 / elapsed,
        "method": "Flask in-process test client; load excluded; warm-up IDs 1-100; measured IDs cycle 1-1000. Network and production-server overhead excluded.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = benchmark(args.model)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
