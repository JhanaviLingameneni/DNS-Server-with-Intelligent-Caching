"""Measure DNS cache expiration and refresh behavior."""

import csv
import threading
import time
from pathlib import Path

import dns.rcode

from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer
from tests.test_integration import LocalUpstream


DOMAIN = "expiry.test"
QUERY_INTERVAL = 0.5
TOTAL_QUERIES = 21
RESULTS_DIR = Path("results")


def save_results(rows):
    """Save TTL lifecycle measurements."""

    RESULTS_DIR.mkdir(exist_ok=True)

    path = RESULTS_DIR / "ttl_benchmark.csv"

    with path.open("w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0].keys()),
        )

        writer.writeheader()
        writer.writerows(rows)

    print(f"\nResults saved to: {path}")


def run_benchmark():
    """Observe repeated cache expiration and refresh cycles."""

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

    rows = []

    try:
        print("DNS TTL EXPIRATION BENCHMARK")
        print(f"Domain: {DOMAIN}")
        print("Original TTL: 2 seconds")
        print(f"Query interval: {QUERY_INTERVAL} seconds")
        print(f"Total queries: {TOTAL_QUERIES}")

        print(
            f"\n{'Query':>6}"
            f"{'Time(s)':>10}"
            f"{'TTL(s)':>10}"
            f"{'Status':>12}"
            f"{'Latency(ms)':>15}"
            f"{'Upstream':>10}"
        )

        start = time.perf_counter()

        for index in range(TOTAL_QUERIES):

            scheduled_time = start + index * QUERY_INTERVAL

            remaining = scheduled_time - time.perf_counter()

            if remaining > 0:
                time.sleep(remaining)

            elapsed = time.perf_counter() - start
            upstream_before = upstream.requests

            response, latency = query_dns(
                DOMAIN,
                port=server.port,
            )

            assert response.rcode() == dns.rcode.NOERROR
            assert response.answer

            ttl = response.answer[0].ttl

            upstream_after = upstream.requests

            if upstream_after > upstream_before:
                status = "MISS" if index == 0 else "REFRESH"
            else:
                status = "HIT"

            row = {
                "query_number": index + 1,
                "elapsed_seconds": elapsed,
                "remaining_ttl": ttl,
                "cache_status": status,
                "latency_ms": latency,
                "upstream_requests": upstream_after,
            }

            rows.append(row)

            print(
                f"{index + 1:>6}"
                f"{elapsed:>10.3f}"
                f"{ttl:>10}"
                f"{status:>12}"
                f"{latency:>15.3f}"
                f"{upstream_after:>10}"
            )

        hits = sum(
            row["cache_status"] == "HIT"
            for row in rows
        )

        misses = sum(
            row["cache_status"] == "MISS"
            for row in rows
        )

        refreshes = sum(
            row["cache_status"] == "REFRESH"
            for row in rows
        )

        hit_ratio = hits / TOTAL_QUERIES * 100

        print("\n========== FINAL SUMMARY ==========")

        print(f"Total queries      : {TOTAL_QUERIES}")
        print(f"Initial misses     : {misses}")
        print(f"Cache hits         : {hits}")
        print(f"Cache refreshes    : {refreshes}")
        print(f"Upstream requests  : {upstream.requests}")
        print(f"Cache hit ratio    : {hit_ratio:.2f}%")

        assert misses == 1
        assert hits > 0
        assert refreshes > 0
        assert upstream.requests == misses + refreshes

        for row in rows:
            assert 0 <= row["remaining_ttl"] <= 2

            if row["cache_status"] in ("MISS", "REFRESH"):
                assert row["remaining_ttl"] == 2

        print("TTL lifecycle verification: PASSED")

        save_results(rows)

    finally:
        server.stop()
        thread.join(timeout=2)
        upstream.stop()


if __name__ == "__main__":
    run_benchmark()