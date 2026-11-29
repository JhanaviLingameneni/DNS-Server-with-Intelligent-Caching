"""Generate figures from the integrated coalescing benchmark."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt


def main():
    source = Path(
        "results/integrated/coalescing_benchmark_summary.csv"
    )
    output = Path("results/figures")
    output.mkdir(parents=True, exist_ok=True)

    with source.open() as file:
        rows = list(csv.DictReader(file))

    workers = [8, 100]

    metrics = [
        (
            "avg_upstream_requests",
            "Average Upstream Requests",
            "Upstream Requests",
            "14_coalescing_upstream_requests",
        ),
        (
            "avg_latency_ms",
            "Average Response Latency",
            "Latency (ms)",
            "15_coalescing_average_latency",
        ),
        (
            "avg_p95_latency_ms",
            "P95 Response Latency",
            "Latency (ms)",
            "16_coalescing_p95_latency",
        ),
    ]

    for metric, title, ylabel, filename in metrics:
        off = [
            float(next(
                row[metric] for row in rows
                if int(row["server_workers"]) == w
                and row["coalescing"] == "off"
            ))
            for w in workers
        ]

        on = [
            float(next(
                row[metric] for row in rows
                if int(row["server_workers"]) == w
                and row["coalescing"] == "on"
            ))
            for w in workers
        ]

        fig, ax = plt.subplots(figsize=(8, 5))

        positions = range(len(workers))
        width = 0.35

        first = ax.bar(
            [x - width / 2 for x in positions],
            off, width,
            label="Coalescing OFF",
            color="#64748b",
        )

        second = ax.bar(
            [x + width / 2 for x in positions],
            on, width,
            label="Coalescing ON",
            color="#2563eb",
        )

        ax.bar_label(first, fmt="%.2f", padding=3)
        ax.bar_label(second, fmt="%.2f", padding=3)

        ax.set_xticks(list(positions), ["8 workers", "100 workers"])
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.set_ylim(0, max(off + on) * 1.20)
        ax.legend()
        ax.grid(axis="y", alpha=0.2)

        fig.tight_layout()

        for extension in ("png", "pdf"):
            fig.savefig(
                output / f"{filename}.{extension}",
                dpi=300,
                bbox_inches="tight",
            )

        plt.close(fig)
        print(f"Generated {filename}")


if __name__ == "__main__":
    main()
