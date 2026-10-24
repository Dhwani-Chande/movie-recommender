#!/usr/bin/env python3
"""Benchmark Model A recommendation latency."""

import argparse
import statistics
import time
from pathlib import Path

from service import create_app


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark Model A recommendation latency."
    )

    parser.add_argument(
        "--model",
        type=Path,
        default=Path("models/model_a/model_a.json.gz"),
        help="Path to the saved Model A artifact."
    )

    parser.add_argument(
        "--requests",
        type=int,
        default=10000,
        help="Number of requests to benchmark."
    )

    args = parser.parse_args()

    if not args.model.is_file():
        parser.error(
            f"Model file not found: {args.model}"
        )

    if args.requests <= 0:
        parser.error("--requests must be greater than zero.")

    # Step 1: Load the model before measuring latency
    print("Loading model:", args.model)

    app = create_app(str(args.model))
    client = app.test_client()

    # Step 2: Warm up the application
    for user_id in range(1, 101):
        response = client.get(f"/recommend/{user_id}")

        if response.status_code != 200:
            raise RuntimeError(
                f"Warmup request failed: {response.status_code}"
            )

    # Step 3: Run benchmark
    latencies = []
    total_requests = args.requests

    print("\nRunning inference benchmark...")

    start_time = time.perf_counter()

    for i in range(total_requests):
        user_id = (i % 1000) + 1

        request_start = time.perf_counter()

        response = client.get(
            f"/recommend/{user_id}"
        )

        elapsed_ms = (
            time.perf_counter() - request_start
        ) * 1000

        if response.status_code != 200:
            raise RuntimeError(
                f"Request failed: {response.status_code}"
            )

        latencies.append(elapsed_ms)

    total_time = time.perf_counter() - start_time

    # Step 4: Calculate performance metrics
    latencies.sort()

    mean_latency = statistics.mean(latencies)
    median_latency = statistics.median(latencies)

    p95_index = max(
        0,
        int(0.95 * total_requests) - 1
    )

    p99_index = max(
        0,
        int(0.99 * total_requests) - 1
    )

    p95_latency = latencies[p95_index]
    p99_latency = latencies[p99_index]

    throughput = total_requests / total_time

    # Step 5: Display results
    print("\nModel A Inference Benchmark")
    print("---------------------------")

    print("Model:", args.model)
    print("Requests:", total_requests)

    print(
        f"Mean latency: {mean_latency:.4f} ms"
    )

    print(
        f"Median latency: {median_latency:.4f} ms"
    )

    print(
        f"P95 latency: {p95_latency:.4f} ms"
    )

    print(
        f"P99 latency: {p99_latency:.4f} ms"
    )

    print(
        f"Throughput: {throughput:.2f} requests/sec"
    )

    print(
        f"Total benchmark time: {total_time:.2f} seconds"
    )


if __name__ == "__main__":
    main()