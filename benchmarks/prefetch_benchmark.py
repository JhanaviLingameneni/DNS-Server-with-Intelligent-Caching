"""Compare traditional caching with intelligent DNS prefetching."""

import csv
import socket
import statistics
import threading
import time
from pathlib import Path

import dns.message
import dns.rcode
import dns.rrset

from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer


TTL = 5
UPSTREAM_DELAY = 0.100
QUERY_INTERVAL = 0.200
TOTAL_QUERIES = 150
DOMAIN = "popular.test."
RESULTS_DIR = Path("results")


class DelayedUpstream:
    """Controlled upstream DNS server with simulated latency."""

    def __init__(self):
        self.sock = socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        )
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)

        self.port = self.sock.getsockname()[1]
        self.requests = 0
        self.running = threading.Event()
        self.running.set()

        self.thread = threading.Thread(
            target=self.serve,
            daemon=True,
        )
        self.thread.start()

    def serve(self):
        while self.running.is_set():
            try:
                data, address = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break

            self.requests += 1
            time.sleep(UPSTREAM_DELAY)

            request = dns.message.from_wire(data)
            response = dns.message.make_response(request)

            response.answer.append(
                dns.rrset.from_text(
                    request.question[0].name,
                    TTL,
                    "IN",
                    "A",
                    "192.0.2.10",
                )
            )

            self.sock.sendto(response.to_wire(), address)

    def stop(self):
        self.running.clear()
        self.thread.join(timeout=2)
        self.sock.close()


def percentile(values, p):
    """Calculate a percentile using linear interpolation."""
    ordered = sorted(values)

    if len(ordered) == 1:
        return ordered[0]

    index = (len(ordered) - 1) * p / 100
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)

    return (
        ordered[lower]
        + (ordered[upper] - ordered[lower])
        * (index - lower)
    )


def run_experiment(enabled):
    mode = "prefetch" if enabled else "traditional"

    upstream = DelayedUpstream()

    resolver = DNSResolver(
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
        timeout=1.0,
        prefetch_enabled=enabled,
        prefetch_min_hits=5,
        prefetch_threshold=0.20,
        prefetch_workers=2,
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
    latencies = []

    print(f"\nRunning {mode.upper()} experiment")

    start = time.monotonic()

    try:
        for i in range(TOTAL_QUERIES):
            target = start + i * QUERY_INTERVAL
            delay = target - time.monotonic()

            if delay > 0:
                time.sleep(delay)

            elapsed = time.monotonic() - start
            before = resolver.stats()

            success = False
            latency = None

            try:
                response, latency = query_dns(
                    DOMAIN,
                    port=server.port,
                    timeout=2.0,
                )

                success = (
                    response.rcode() == dns.rcode.NOERROR
                    and bool(response.answer)
                    and response.answer[0][0].to_text()
                    == "192.0.2.10"
                )

            except Exception as exc:
                print(f"Query {i + 1} failed: {exc}")

            after = resolver.stats()

            if after["cache_hits"] > before["cache_hits"]:
                cache_status = "HIT"
            elif after["cache_misses"] > before["cache_misses"]:
                cache_status = "MISS"
            else:
                cache_status = "UNKNOWN"

            if success:
                latencies.append(latency)

            rows.append({
                "mode": mode,
                "query_number": i + 1,
                "elapsed_seconds": round(elapsed, 4),
                "latency_ms": (
                    round(latency, 4)
                    if latency is not None else ""
                ),
                "cache_status": cache_status,
                "success": int(success),
                "upstream_requests": upstream.requests,
                "prefetch_success": after.get(
                    "prefetch_success", 0
                ),
            })

            if (i + 1) % 25 == 0:
                print(
                    f"Completed {i + 1}/{TOTAL_QUERIES}"
                )

    finally:
        server.stop()
        thread.join(timeout=2)
        upstream.stop()

    stats = resolver.stats()

    hits = stats["cache_hits"]
    misses = stats["cache_misses"]

    if not latencies:
        raise RuntimeError("No successful queries")

    summary = {
        "mode": mode,
        "total_queries": TOTAL_QUERIES,
        "successful_queries": len(latencies),
        "success_rate_pct": (
            100 * len(latencies) / TOTAL_QUERIES
        ),
        "average_latency_ms": statistics.mean(latencies),
        "median_latency_ms": statistics.median(latencies),
        "p95_latency_ms": percentile(latencies, 95),
        "p99_latency_ms": percentile(latencies, 99),
        "max_latency_ms": max(latencies),
        "cache_hits": hits,
        "cache_misses": misses,
        "cache_hit_ratio_pct": (
            100 * hits / (hits + misses)
            if hits + misses else 0
        ),
        "expiration_related_misses": max(0, misses - 1),
        "upstream_requests": upstream.requests,
        "prefetch_scheduled": stats.get(
            "prefetch_scheduled", 0
        ),
        "prefetch_success": stats.get(
            "prefetch_success", 0
        ),
        "prefetch_failed": stats.get(
            "prefetch_failed", 0
        ),
    }

    print(f"\n{mode.upper()} RESULTS")

    for key, value in summary.items():
        if isinstance(value, float):
            print(f"{key}: {value:.4f}")
        else:
            print(f"{key}: {value}")

    return rows, summary


def write_csv(path, rows):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0].keys()),
        )
        writer.writeheader()
        writer.writerows(rows)


def main():
    RESULTS_DIR.mkdir(exist_ok=True)

    traditional_rows, traditional = run_experiment(False)
    prefetch_rows, prefetch = run_experiment(True)

    write_csv(
        RESULTS_DIR / "prefetch_benchmark_raw.csv",
        traditional_rows + prefetch_rows,
    )

    write_csv(
        RESULTS_DIR / "prefetch_benchmark_summary.csv",
        [traditional, prefetch],
    )

    baseline = traditional["average_latency_ms"]
    enhanced = prefetch["average_latency_ms"]

    reduction = 100 * (baseline - enhanced) / baseline

    print("\n" + "=" * 55)
    print("FINAL PERFORMANCE COMPARISON")
    print("=" * 55)

    print(f"Traditional average: {baseline:.4f} ms")
    print(f"Prefetch average:    {enhanced:.4f} ms")
    print(f"Latency reduction:   {reduction:.2f}%")

    print(
        "Traditional cache hit ratio: "
        f'{traditional["cache_hit_ratio_pct"]:.2f}%'
    )

    print(
        "Prefetch cache hit ratio: "
        f'{prefetch["cache_hit_ratio_pct"]:.2f}%'
    )

    print(
        "Traditional upstream requests: "
        f'{traditional["upstream_requests"]}'
    )

    print(
        "Prefetch upstream requests: "
        f'{prefetch["upstream_requests"]}'
    )

    print("\nResults saved successfully.")


if __name__ == "__main__":
    main()
