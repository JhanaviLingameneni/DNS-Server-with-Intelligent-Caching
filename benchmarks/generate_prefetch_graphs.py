"""Generate performance graphs for intelligent DNS prefetching."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt


RESULTS = Path("results")
FIGURES = RESULTS / "figures"


COLORS = ["#64748b", "#2563eb"]
LABELS = ["Traditional", "Prefetching"]




def read_csv(filename):
    with (RESULTS / filename).open() as file:
        return list(csv.DictReader(file))





def values(metric):
    return [
        float(summary[mode][metric])
        for mode in modes
    ]


def save(fig, filename):
    fig.tight_layout()

    fig.savefig(
        FIGURES / f"{filename}.png",
        dpi=300,
        bbox_inches="tight",
    )

    fig.savefig(
        FIGURES / f"{filename}.pdf",
        bbox_inches="tight",
    )

    plt.close(fig)

    print(f"Generated {filename}.png and .pdf")


def grouped_bar(metrics, names, title, ylabel, filename,
                decimals=2):

    fig, ax = plt.subplots(figsize=(8, 5))

    positions = list(range(len(metrics)))
    width = 0.35

    for i, mode in enumerate(modes):
        heights = [
            float(summary[mode][metric])
            for metric in metrics
        ]

        bars = ax.bar(
            [x + (i - 0.5) * width for x in positions],
            heights,
            width,
            label=LABELS[i],
            color=COLORS[i],
        )

        ax.bar_label(
            bars,
            fmt=f"%.{decimals}f",
            padding=3,
        )

    ax.set_xticks(positions, names)
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    ax.legend()
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)
    ax.margins(y=0.20)

    save(fig, filename)


def main():
    """Generate all six prefetch performance figures."""

    global summary, raw, modes

    FIGURES.mkdir(parents=True, exist_ok=True)

    plt.rcParams.update({
        "font.size": 11,
        "axes.titlesize": 13,
        "axes.labelsize": 11,
        "figure.dpi": 150,
        "axes.spines.top": False,
        "axes.spines.right": False,
    })

    summary = {
        row["mode"]: row
        for row in read_csv("prefetch_benchmark_summary.csv")
    }

    raw = read_csv("prefetch_benchmark_raw.csv")

    modes = ["traditional", "prefetch"]

    # Figure 08: Average and median latency

    grouped_bar(
        ["average_latency_ms", "median_latency_ms"],
        ["Average", "Median"],
        "Client Response Latency Comparison",
        "Latency (ms)",
        "08_prefetch_average_latency",
    )


    # Figure 09: Tail latency

    grouped_bar(
        ["p95_latency_ms", "p99_latency_ms"],
        ["P95", "P99"],
        "Tail Latency Comparison",
        "Latency (ms)",
        "09_prefetch_tail_latency",
    )


    # Figure 10: Latency over time

    fig, ax = plt.subplots(figsize=(11, 5))

    for i, mode in enumerate(modes):
        rows = [
            row for row in raw
            if row["mode"] == mode
            and row["success"] == "1"
        ]

        times = [
            float(row["elapsed_seconds"])
            for row in rows
        ]

        latencies = [
            float(row["latency_ms"])
            for row in rows
        ]

        ax.plot(
            times,
            latencies,
            label=LABELS[i],
            color=COLORS[i],
            linewidth=1.2,
            alpha=0.85,
        )

    ax.set_title("DNS Response Latency Over Time")
    ax.set_xlabel("Elapsed time (seconds)")
    ax.set_ylabel("Response latency (ms)")
    ax.legend()
    ax.grid(alpha=0.2)

    save(fig, "10_prefetch_latency_timeline")


    # Figure 11: Cache hit ratio

    fig, ax = plt.subplots(figsize=(7, 5))

    bars = ax.bar(
        LABELS,
        values("cache_hit_ratio_pct"),
        color=COLORS,
        width=0.5,
    )

    ax.bar_label(bars, fmt="%.2f%%", padding=4)

    ax.set_ylim(0, 110)
    ax.set_ylabel("Cache hit ratio (%)")
    ax.set_title("Cache Hit Ratio Comparison")
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)

    save(fig, "11_prefetch_hit_ratio")


    # Figure 12: Upstream request distribution

    fig, ax = plt.subplots(figsize=(8, 5))

    background = values("prefetch_success")

    foreground = [
        total - bg
        for total, bg in zip(
            values("upstream_requests"),
            background,
        )
    ]

    bars1 = ax.bar(
        LABELS,
        foreground,
        label="Foreground requests",
        color=COLORS[0],
        width=0.5,
    )

    bars2 = ax.bar(
        LABELS,
        background,
        bottom=foreground,
        label="Background refreshes",
        color=COLORS[1],
        width=0.5,
    )

    ax.bar_label(
        bars1,
        labels=[str(int(v)) for v in foreground],
        label_type="center",
        color="white",
    )

    ax.bar_label(
        bars2,
        labels=[
            str(int(v)) if v else ""
            for v in background
        ],
        label_type="center",
        color="white",
    )

    for i, total in enumerate(values("upstream_requests")):
        ax.text(
            i,
            total + 0.15,
            f"Total: {int(total)}",
            ha="center",
        )

    ax.set_ylim(0, 10)
    ax.set_title("Upstream DNS Request Distribution")
    ax.set_ylabel("Number of requests")
    ax.legend()
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)

    save(fig, "12_prefetch_upstream_requests")


    # Figure 13: Cache misses

    grouped_bar(
        ["cache_misses", "expiration_related_misses"],
        ["Total misses", "Expiration misses"],
        "Cache Miss Comparison",
        "Number of cache misses",
        "13_prefetch_cache_misses",
        decimals=0,
    )


    print("\nAll six prefetching graphs generated successfully.")


if __name__ == "__main__":
    main()
