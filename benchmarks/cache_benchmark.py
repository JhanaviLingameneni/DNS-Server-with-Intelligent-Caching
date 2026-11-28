"""Benchmark DNS cache-hit and cache-miss performance."""

import csv
import math
import statistics
import threading
from pathlib import Path

import dns.rcode

from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer
from tests.test_integration import LocalUpstream


NUM_QUERIES = 100
RESULTS_DIR = Path("results")


def calculate_metrics(latencies):
    """Calculate latency statistics."""

    ordered = sorted(latencies)
    p95_index = math.ceil(0.95 * len(ordered)) - 1

    return {
        "queries": len(latencies),
        "average_ms": statistics.mean(latencies),
        "median_ms": statistics.median(latencies),
        "minimum_ms": min(latencies),
        "maximum_ms": max(latencies),
        "std_dev_ms": statistics.pstdev(latencies),
        "p95_ms": ordered[p95_index],
    }


def display_metrics(label, metrics):
    """Print benchmark statistics."""

    print(f"\n========== {label} ==========")

    for name, value in metrics.items():
        if isinstance(value, float):
            print(f"{name:20}: {value:.3f}")
        else:
            print(f"{name:20}: {value}")


def save_results(rows):
    """Save raw latency measurements to CSV."""

    RESULTS_DIR.mkdir(exist_ok=True)

    path = RESULTS_DIR / "cache_benchmark.csv"

    with path.open("w", newline="") as file:
        writer = csv.writer(file)

        writer.writerow([
            "query_number",
            "domain",
            "cache_status",
            "latency_ms",
        ])

        writer.writerows(rows)

    print(f"\nResults saved to: {path}")


def run_benchmark():
    """Run controlled cache-miss and cache-hit experiments."""

    upstream = LocalUpstream()

    resolver = DNSResolver(
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
        timeout=0.5,
    )

    server = DNSServer(
        resolver=resolver,
        host="127.0.0.1",
        port=0,
        workers=8,
    )

    server.start()

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
    )
    thread.start()

    miss_latencies = []
    hit_latencies = []
    rows = []

    try:
        print("DNS CACHE PERFORMANCE BENCHMARK")
        print(f"Queries per experiment: {NUM_QUERIES}")

        print("\nRunning cache-miss experiment...")

        for index in range(NUM_QUERIES):
            domain = f"benchmark-{index}.test"

            response, latency = query_dns(
                domain,
                port=server.port,
            )

            assert response.rcode() == dns.rcode.NOERROR

            miss_latencies.append(latency)

            rows.append([
                index + 1,
                domain,
                "MISS",
                latency,
            ])

        miss_requests = upstream.requests

        print("Running cache-hit experiment...")

        for index in range(NUM_QUERIES):
            domain = f"benchmark-{index}.test"

            response, latency = query_dns(
                domain,
                port=server.port,
            )

            assert response.rcode() == dns.rcode.NOERROR

            hit_latencies.append(latency)

            rows.append([
                index + 1,
                domain,
                "HIT",
                latency,
            ])

        hit_requests = upstream.requests - miss_requests

        assert miss_requests == NUM_QUERIES
        assert hit_requests == 0

        miss_metrics = calculate_metrics(miss_latencies)
        hit_metrics = calculate_metrics(hit_latencies)

        display_metrics("CACHE MISS", miss_metrics)
        display_metrics("CACHE HIT", hit_metrics)

        miss_avg = miss_metrics["average_ms"]
        hit_avg = hit_metrics["average_ms"]

        speedup = miss_avg / hit_avg
        reduction = (1 - hit_avg / miss_avg) * 100

        print("\n========== COMPARISON ==========")

        print(f"Speedup             : {speedup:.2f}x")
        print(f"Latency reduction   : {reduction:.2f}%")
        print(f"Miss upstream calls : {miss_requests}")
        print(f"Hit upstream calls  : {hit_requests}")
        print(f"Total queries       : {2 * NUM_QUERIES}")
        print("Cache hit ratio     : 50.00%")
        print("Warm-cache hit ratio: 100.00%")

        save_results(rows)

    finally:
        server.stop()
        thread.join(timeout=2)
        upstream.stop()


if __name__ == "__main__":
    run_benchmark()