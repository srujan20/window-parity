"""Draw the cost chart from benchmark/results/feature_latency.json.

Nothing here computes a timing. It reads the JSON the benchmark wrote and draws
it, so the chart and the table in the README are two renderings of one measurement
rather than two numbers kept in step by hand.

Matplotlib lives in the evidence extra. A parity audit should not require a
plotting library.

Usage:
    python benchmark/plot_results.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RESULTS = REPO / "benchmark/results/feature_latency.json"
DEFAULT_OUT = REPO / "docs/charts/feature-latency.png"

INK = "#1c1c1a"
MUTED = "#6b6a66"


def draw(payload: dict, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = payload["rows"]
    entities = [row["entities"] for row in rows]

    figure, (axes, ratio_axes) = plt.subplots(
        1, 2, figsize=(11.0, 4.4), dpi=150, gridspec_kw={"width_ratios": [1.6, 1.0]}
    )
    figure.patch.set_facecolor("white")
    for pane in (axes, ratio_axes):
        pane.set_facecolor("white")
        for spine in ("top", "right"):
            pane.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            pane.spines[spine].set_color(MUTED)
        pane.tick_params(colors=INK, labelsize=8)

    axes.plot(
        entities,
        [row["offline_p50_ms"] for row in rows],
        marker="o",
        markersize=4,
        linewidth=1.8,
        color="#2a78d6",
        label="offline pass, what a training build already does",
    )
    axes.plot(
        entities,
        [row["replay_p50_ms"] for row in rows],
        marker="s",
        markersize=4,
        linewidth=1.8,
        linestyle="--",
        color="#e34948",
        label="point in time replay, the extra work",
    )
    axes.set_xscale("log")
    axes.set_yscale("log")
    axes.set_xlabel("entities in the log", color=INK)
    axes.set_ylabel("one pass over every request, milliseconds", color=INK)
    axes.set_xticks(entities)
    axes.set_xticklabels([f"{value:,}" for value in entities], color=INK, fontsize=8)
    axes.grid(True, which="major", linewidth=0.4, color="#d8d7d3")
    axes.grid(True, which="minor", linewidth=0.2, color="#ebeae7")
    axes.legend(frameon=False, fontsize=8, labelcolor=INK, loc="upper left")

    # The second pane is the whole argument, so it gets its own axis rather than
    # being left for the reader to divide two curves by eye.
    ratios = [row["replay_over_offline"] for row in rows]
    ratio_axes.axhline(1.0, linewidth=1.0, color=MUTED, linestyle=":")
    ratio_axes.plot(entities, ratios, marker="D", markersize=4, linewidth=1.8, color="#1baf7a")
    ratio_axes.set_xscale("log")
    ratio_axes.set_ylim(0.0, 2.0)
    ratio_axes.set_xlabel("entities in the log", color=INK)
    ratio_axes.set_ylabel("replay cost, relative to offline", color=INK)
    ratio_axes.set_xticks(entities)
    ratio_axes.set_xticklabels([f"{value:,}" for value in entities], color=INK, fontsize=8)
    ratio_axes.grid(True, which="major", linewidth=0.4, color="#d8d7d3")
    ratio_axes.annotate(
        "the fix costs what the pass\nyou already run costs",
        xy=(entities[len(entities) // 2], 1.0),
        xytext=(entities[0] * 1.4, 1.62),
        color=INK,
        fontsize=8,
        arrowprops={"arrowstyle": "->", "color": MUTED, "linewidth": 0.8},
    )

    figure.suptitle(
        "What point in time correctness costs"
        f"  (windows {payload['windows']}, {len(payload['aggregates'])} aggregates,"
        f" {payload['repeats']} repeats, Python {payload['hardware']['python']})",
        color=INK,
        fontsize=10,
        x=0.01,
        ha="left",
    )
    figure.tight_layout(rect=(0, 0, 1, 0.94))
    out.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(out, facecolor="white")
    plt.close(figure)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    if not args.results.is_file():
        raise SystemExit(f"no benchmark results at {args.results}, run: make bench")
    draw(json.loads(args.results.read_text(encoding="utf-8")), args.out)
    print(f"wrote {args.out.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
