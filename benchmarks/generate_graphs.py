"""Generate performance graphs from DNS benchmark results."""

import csv
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt


RESULTS_DIR = Path("results")
FIGURES_DIR = RESULTS_DIR / "figures"

BLUE = "#2563eb"
GREEN = "#15803d"
ORANGE = "#d97706"
GRAY = "#64748b"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "axes.titlesize": 14,
    "axes.labelsize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.figsize": (8, 5),
})


def read_csv(filename):
    """Read benchmark results."""

    with (RESULTS_DIR / filename).open() as file:
        return list(csv.DictReader(file))


def save_figure(fig, name):
    """Save each graph in PNG and PDF formats."""

    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / f"{name}.png",
        dpi=300,
        bbox_inches="tight",
    )

    fig.savefig(
        FIGURES_DIR / f"{name}.pdf",
        bbox_inches="tight",
    )

    plt.close(fig)

    print(f"Generated: {name}.png and {name}.pdf")


def cache_latency_graph(rows):
    """Figure 1: Average cache-hit and cache-miss latency."""

    misses = [
        float(row["latency_ms"])
        for row in rows
        if row["cache_status"] == "MISS"
    ]

    hits = [
        float(row["latency_ms"])
        for row in rows
        if row["cache_status"] == "HIT"
    ]

    averages = [
        statistics.mean(misses),
        statistics.mean(hits),
    ]

    fig, ax = plt.subplots()

    bars = ax.bar(
        ["Cache Miss", "Cache Hit"],
        averages,
        color=[BLUE, GREEN],
        width=0.5,
    )

    ax.bar_label(
        bars,
        labels=[f"{value:.3f} ms" for value in averages],
        padding=5,
    )

    ax.set_title("DNS Cache Performance")
    ax.set_ylabel("Average Latency (ms)")
    ax.set_ylim(0, max(averages) * 1.25)
    ax.grid(axis="y", alpha=0.25)

    save_figure(fig, "01_cache_latency")


def latency_distribution_graph(rows):
    """Figure 2: Distribution of DNS query latency."""

    misses = [
        float(row["latency_ms"])
        for row in rows
        if row["cache_status"] == "MISS"
    ]

    hits = [
        float(row["latency_ms"])
        for row in rows
        if row["cache_status"] == "HIT"
    ]

    fig, ax = plt.subplots()

    boxes = ax.boxplot(
        [misses, hits],
        patch_artist=True,
        widths=0.45,
    )

    for patch, color in zip(
        boxes["boxes"], [BLUE, GREEN]
    ):
        patch.set_facecolor(color)
        patch.set_alpha(0.5)

    ax.set_xticks([1, 2])
    ax.set_xticklabels(["Cache Miss", "Cache Hit"])

    ax.set_title("DNS Query Latency Distribution")
    ax.set_ylabel("Latency (ms)")
    ax.grid(axis="y", alpha=0.25)

    save_figure(fig, "02_latency_distribution")


def throughput_graph(rows):
    """Figure 3: Throughput under increasing concurrency."""

    workers = [
        int(row["client_workers"]) for row in rows
    ]

    throughput = [
        float(row["throughput_qps"]) for row in rows
    ]

    fig, ax = plt.subplots()

    ax.plot(
        workers,
        throughput,
        marker="o",
        color=BLUE,
        linewidth=2,
    )

    peak_index = throughput.index(max(throughput))

    ax.annotate(
        f"Peak: {throughput[peak_index]:.2f} QPS",
        (workers[peak_index], throughput[peak_index]),
        xytext=(15, -35),
        textcoords="offset points",
        arrowprops={"arrowstyle": "->"},
    )

    ax.set_title("DNS Throughput vs. Client Concurrency")
    ax.set_xlabel("Concurrent Client Workers")
    ax.set_ylabel("Successful Queries per Second")
    ax.set_xticks(workers)
    ax.set_ylim(0, max(throughput) * 1.2)
    ax.grid(alpha=0.25)

    save_figure(fig, "03_throughput")


def concurrent_latency_graph(rows):
    """Figure 4: Average and P95 latency under load."""

    workers = [
        int(row["client_workers"]) for row in rows
    ]

    average = [
        float(row["average_ms"]) for row in rows
    ]

    p95 = [
        float(row["p95_ms"]) for row in rows
    ]

    fig, ax = plt.subplots()

    ax.plot(
        workers,
        average,
        marker="o",
        color=BLUE,
        linewidth=2,
        label="Average Latency",
    )

    ax.plot(
        workers,
        p95,
        marker="s",
        color=ORANGE,
        linestyle="--",
        linewidth=2,
        label="P95 Latency",
    )

    ax.set_title("DNS Latency vs. Client Concurrency")
    ax.set_xlabel("Concurrent Client Workers")
    ax.set_ylabel("Latency (ms)")
    ax.set_xticks(workers)
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(alpha=0.25)

    save_figure(fig, "04_concurrent_latency")


def success_rate_graph(rows):
    """Figure 5: Successful queries under load."""

    workers = [
        row["client_workers"] for row in rows
    ]

    rates = [
        float(row["success_rate_percent"])
        for row in rows
    ]

    fig, ax = plt.subplots()

    bars = ax.bar(
        workers,
        rates,
        color=GREEN,
        width=0.6,
    )

    ax.bar_label(
        bars,
        labels=[f"{rate:.0f}%" for rate in rates],
        padding=4,
    )

    ax.set_title("DNS Query Success Rate Under Load")
    ax.set_xlabel("Concurrent Client Workers")
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 110)
    ax.grid(axis="y", alpha=0.25)

    save_figure(fig, "05_success_rate")


def ttl_lifecycle_graph(rows):
    """Figure 6: TTL expiration and cache refresh."""

    elapsed = [
        float(row["elapsed_seconds"]) for row in rows
    ]

    ttl = [
        int(row["remaining_ttl"]) for row in rows
    ]

    fig, ax = plt.subplots()

    ax.step(
        elapsed,
        ttl,
        where="post",
        color=BLUE,
        linewidth=2,
        label="Returned TTL",
    )

    styles = {
        "MISS": (GRAY, "s", "Initial Miss"),
        "HIT": (GREEN, "o", "Cache Hit"),
        "REFRESH": (ORANGE, "^", "Cache Refresh"),
    }

    for status, style in styles.items():

        color, marker, label = style

        selected = [
            row for row in rows
            if row["cache_status"] == status
        ]

        ax.scatter(
            [
                float(row["elapsed_seconds"])
                for row in selected
            ],
            [
                int(row["remaining_ttl"])
                for row in selected
            ],
            color=color,
            marker=marker,
            s=65,
            label=label,
            zorder=3,
        )

    ax.set_title("DNS Cache TTL Expiration and Refresh")
    ax.set_xlabel("Elapsed Time (seconds)")
    ax.set_ylabel("Returned TTL (seconds)")
    ax.set_yticks([0, 1, 2])
    ax.set_ylim(-0.1, 2.5)
    ax.legend(loc="lower right")
    ax.grid(alpha=0.25)

    save_figure(fig, "06_ttl_lifecycle")


def upstream_requests_graph(rows):
    """Figure 7: Cumulative upstream DNS requests."""

    elapsed = [
        float(row["elapsed_seconds"]) for row in rows
    ]

    requests = [
        int(row["upstream_requests"]) for row in rows
    ]

    query_count = [
        int(row["query_number"]) for row in rows
    ]

    fig, ax = plt.subplots()

    ax.step(
        elapsed,
        requests,
        where="post",
        color=GREEN,
        linewidth=2,
        label="With Caching (Measured)",
    )

    ax.step(
        elapsed,
        query_count,
        where="post",
        color=GRAY,
        linestyle="--",
        linewidth=2,
        label="Without Caching (Theoretical)",
    )

    ax.set_title("Impact of Caching on Upstream Requests")
    ax.set_xlabel("Elapsed Time (seconds)")
    ax.set_ylabel("Cumulative Upstream Requests")
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(alpha=0.25)

    save_figure(fig, "07_upstream_requests")


def main():
    """Generate all project performance figures."""

    print("DNS PERFORMANCE GRAPH GENERATION\n")

    cache_rows = read_csv("cache_benchmark.csv")
    load_rows = read_csv("load_benchmark_summary.csv")
    ttl_rows = read_csv("ttl_benchmark.csv")

    cache_latency_graph(cache_rows)
    latency_distribution_graph(cache_rows)
    throughput_graph(load_rows)
    concurrent_latency_graph(load_rows)
    success_rate_graph(load_rows)
    ttl_lifecycle_graph(ttl_rows)
    upstream_requests_graph(ttl_rows)

    print("\nAll 7 figures generated successfully.")
    print(f"Output directory: {FIGURES_DIR}")


if __name__ == "__main__":
    main()