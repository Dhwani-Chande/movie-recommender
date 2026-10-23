
#!/usr/bin/env python3
"""Benchmark Model A recommendation latency."""

import statistics
import time

from service import create_app


MODEL_PATH = "models/model_a/model_a.json.gz"


def main():
    # Load the model before measuring request latency
    app = create_app(MODEL_PATH)
    client = app.test_client()

    # Warm up the application
    for user_id in range(1, 101):
        client.get(f"/recommend/{user_id}")

    latencies = []
    total_requests = 10000

    print("Running inference benchmark...")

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

    latencies.sort()

    print("\nModel A Inference Benchmark")
    print("---------------------------")
    print("Requests:", total_requests)
    print(
        f"Mean latency: {statistics.mean(latencies):.4f} ms"
    )
    print(
        f"Median latency: {statistics.median(latencies):.4f} ms"
    )
    print(
        f"P95 latency: {latencies[int(0.95 * total_requests) - 1]:.4f} ms"
    )
    print(
        f"P99 latency: {latencies[int(0.99 * total_requests) - 1]:.4f} ms"
    )
    print(
        f"Throughput: {total_requests / total_time:.2f} requests/sec"
    )


if __name__ == "__main__":
    main()
