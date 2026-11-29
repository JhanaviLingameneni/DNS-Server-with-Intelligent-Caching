"""Evaluate request coalescing (Member 1).

100 clients query the SAME cold-cache domain at the same instant through
the real UDP server. A controlled delayed upstream makes the misses
overlap. We compare coalescing OFF vs ON and record upstream request
count, success rate and latency.

Run from the project root:
    python -m benchmarks.coalescing_benchmark
"""

import csv
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import dns.rcode

from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer
from tests.test_request_coalescer import DelayedUpstream

CONCURRENT_CLIENTS = 100
UPSTREAM_DELAY = 0.2          # seconds
TRIALS = 5
SERVER_WORKER_SETTINGS = [8, 100]
RESULTS_DIR = Path("results")


def one_client(port, barrier):
    barrier.wait()            # release all clients together
    start = time.perf_counter()
    try:
        response, latency = query_dns("stampede.test", port=port, timeout=5.0)
        ok = (response.rcode() == dns.rcode.NOERROR and bool(response.answer)
              and response.answer[0][0].to_text() == "192.0.2.20")
        return ok, latency
    except Exception:
        return False, (time.perf_counter() - start) * 1000


def run_trial(coalesce, workers, upstream):
    resolver = DNSResolver("127.0.0.1", upstream.port, timeout=2.0,
                           coalesce=coalesce)          # fresh = cold cache
    server = DNSServer(resolver, port=0, workers=workers)
    server.start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    before = upstream.requests
    barrier = threading.Barrier(CONCURRENT_CLIENTS)
    with ThreadPoolExecutor(max_workers=CONCURRENT_CLIENTS) as pool:
        results = list(pool.map(lambda _: one_client(server.port, barrier),
                                range(CONCURRENT_CLIENTS)))
    upstream_requests = upstream.requests - before

    server.stop()
    thread.join(timeout=2)

    latencies = sorted(lat for ok, lat in results if ok)
    successes = sum(1 for ok, _ in results if ok)
    p95 = latencies[int(0.95 * (len(latencies) - 1))] if latencies else 0.0
    return {
        "coalescing": "on" if coalesce else "off",
        "server_workers": workers,
        "upstream_requests": upstream_requests,
        "success_rate_pct": round(100 * successes / CONCURRENT_CLIENTS, 2),
        "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "p95_latency_ms": round(p95, 2),
        "max_latency_ms": round(latencies[-1], 2) if latencies else 0.0,
    }


def main():
    RESULTS_DIR.mkdir(exist_ok=True)
    upstream = DelayedUpstream(delay=UPSTREAM_DELAY)
    raw = []
    try:
        for workers in SERVER_WORKER_SETTINGS:
            for coalesce in (False, True):
                for trial in range(1, TRIALS + 1):
                    row = run_trial(coalesce, workers, upstream)
                    row["trial"] = trial
                    raw.append(row)
                    print(row)
    finally:
        upstream.stop()

    with open(RESULTS_DIR / "coalescing_benchmark_raw.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["trial"] + [k for k in raw[0] if k != "trial"])
        writer.writeheader()
        writer.writerows(raw)

    summary = []
    for workers in SERVER_WORKER_SETTINGS:
        for mode in ("off", "on"):
            rows = [r for r in raw if r["coalescing"] == mode
                    and r["server_workers"] == workers]
            summary.append({
                "coalescing": mode,
                "server_workers": workers,
                "trials": len(rows),
                "concurrent_clients": CONCURRENT_CLIENTS,
                "upstream_delay_ms": int(UPSTREAM_DELAY * 1000),
                "avg_upstream_requests": round(statistics.mean(r["upstream_requests"] for r in rows), 2),
                "avg_success_rate_pct": round(statistics.mean(r["success_rate_pct"] for r in rows), 2),
                "avg_latency_ms": round(statistics.mean(r["avg_latency_ms"] for r in rows), 2),
                "avg_p95_latency_ms": round(statistics.mean(r["p95_latency_ms"] for r in rows), 2),
            })

    with open(RESULTS_DIR / "coalescing_benchmark_summary.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=summary[0].keys())
        writer.writeheader()
        writer.writerows(summary)

    print("\nSummary")
    for row in summary:
        print(row)


if __name__ == "__main__":
    main()
