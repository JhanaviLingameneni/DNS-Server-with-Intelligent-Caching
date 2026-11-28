"""Evaluate DNS server performance under concurrent client workloads."""

import csv
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import dns.rcode

from benchmarks.cache_benchmark import calculate_metrics
from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer
from tests.test_integration import LocalUpstream


CONCURRENCY_LEVELS = [1, 5, 10, 25, 50, 100]
TOTAL_QUERIES = 1000
SERVER_WORKERS = 8
RESULTS_DIR = Path("results")


def send_query(port):
    """Send one DNS query and record its result."""

    start = time.perf_counter()

    try:
        response, latency = query_dns(
            "load.test",
            port=port,
            timeout=5.0,
        )

        success = (
            response.rcode() == dns.rcode.NOERROR
            and bool(response.answer)
            and response.answer[0][0].to_text() == "192.0.2.10"
        )

        return {
            "success": success,
            "latency_ms": latency,
            "error": "" if success else "Unexpected response",
        }

    except Exception as exc:
        return {
            "success": False,
            "latency_ms": (
                time.perf_counter() - start
            ) * 1000,
            "error": f"{type(exc).__name__}: {exc}",
        }


def run_load_test(server, upstream, concurrency):
    """Execute one concurrent workload."""

    print(f"\nRunning with {concurrency} client workers...")

    # Warm the cache before measuring performance.
    response, _ = query_dns("load.test", port=server.port)
    assert response.rcode() == dns.rcode.NOERROR

    upstream_before = upstream.requests

    with ThreadPoolExecutor(
        max_workers=concurrency
    ) as executor:

        start = time.perf_counter()

        results = list(
            executor.map(
                lambda _: send_query(server.port),
                range(TOTAL_QUERIES),
            )
        )

        duration = time.perf_counter() - start

    successful = [
        result for result in results
        if result["success"]
    ]

    success_count = len(successful)
    failure_count = TOTAL_QUERIES - success_count

    latencies = [
        result["latency_ms"]
        for result in successful
    ]

    metrics = (
        calculate_metrics(latencies)
        if latencies else {}
    )

    summary = {
        "client_workers": concurrency,
        "server_workers": SERVER_WORKERS,
        "total_queries": TOTAL_QUERIES,
        "successful_queries": success_count,
        "failed_queries": failure_count,
        "success_rate_percent": (
            success_count / TOTAL_QUERIES * 100
        ),
        "failure_rate_percent": (
            failure_count / TOTAL_QUERIES * 100
        ),
        "duration_seconds": duration,
        "throughput_qps": success_count / duration,
        "average_ms": metrics.get("average_ms"),
        "median_ms": metrics.get("median_ms"),
        "minimum_ms": metrics.get("minimum_ms"),
        "maximum_ms": metrics.get("maximum_ms"),
        "std_dev_ms": metrics.get("std_dev_ms"),
        "p95_ms": metrics.get("p95_ms"),
        "upstream_requests": (
            upstream.requests - upstream_before
        ),
    }

    for name, value in summary.items():
        if isinstance(value, float):
            print(f"{name:25}: {value:.3f}")
        else:
            print(f"{name:25}: {value}")

    return summary, results


def save_csv(filename, rows):
    """Save benchmark measurements to a CSV file."""

    RESULTS_DIR.mkdir(exist_ok=True)

    path = RESULTS_DIR / filename

    with path.open("w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0].keys()),
        )

        writer.writeheader()
        writer.writerows(rows)

    print(f"Saved: {path}")


def run_benchmark():
    """Run all concurrency experiments."""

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
        workers=SERVER_WORKERS,
    )

    server.start()

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
    )
    thread.start()

    summaries = []
    raw_results = []

    try:
        print("DNS CONCURRENT LOAD BENCHMARK")
        print(f"Server workers: {SERVER_WORKERS}")
        print(f"Queries per experiment: {TOTAL_QUERIES}")

        for concurrency in CONCURRENCY_LEVELS:

            summary, results = run_load_test(
                server,
                upstream,
                concurrency,
            )

            summaries.append(summary)

            for index, result in enumerate(results, start=1):
                raw_results.append({
                    "client_workers": concurrency,
                    "query_number": index,
                    **result,
                })

        print("\n========== FINAL SUMMARY ==========")

        print(
            f"{'Workers':>8}"
            f"{'QPS':>12}"
            f"{'Avg(ms)':>12}"
            f"{'P95(ms)':>12}"
            f"{'Success%':>12}"
        )

        for row in summaries:

            average = row["average_ms"]
            p95 = row["p95_ms"]

            average_text = (
                f"{average:.3f}"
                if average is not None else "N/A"
            )

            p95_text = (
                f"{p95:.3f}"
                if p95 is not None else "N/A"
            )

            print(
                f"{row['client_workers']:>8}"
                f"{row['throughput_qps']:>12.2f}"
                f"{average_text:>12}"
                f"{p95_text:>12}"
                f"{row['success_rate_percent']:>12.2f}"
            )

        save_csv("load_benchmark_summary.csv", summaries)
        save_csv("load_benchmark_raw.csv", raw_results)

    finally:
        server.stop()
        thread.join(timeout=2)
        upstream.stop()


if __name__ == "__main__":
    run_benchmark()