"""Time the three feature computations as the log grows, and price the fix.

The recommendation this repository ends on is that a team should record an ingest
time and replay features as of the request. That is a cost, so it gets a
measurement rather than an assurance.

The comparison is between the offline pass, which every training set build already
does, and the replay pass, which is the extra work. If the replay were an order of
magnitude more expensive the recommendation would need a much stronger argument
than it has; the point of this file is to find out which situation we are in.

Three design notes.

The log is built outside the timed region. Generating events is not work either
pass does, and at the larger sizes it dominates both.

The backfill pass is timed as well, even though it is arithmetically identical to
the offline one. Its cost is the point of comparison for the replay: a team
running a backfill parity check today is already paying for two passes, and the
question is what the third costs relative to them.

Sizes are in entities rather than events, because entities are what a team knows
about their own traffic. The event count each size produced is recorded beside it,
so the table can be read either way.

Usage:
    python benchmark/bench_features.py [--repeats 7]
        [--out benchmark/results/feature_latency.json]
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from windowparity.config import load_policy  # noqa: E402
from windowparity.events import build_event_log  # noqa: E402
from windowparity.features import (  # noqa: E402
    MODE_OFFLINE,
    MODE_ONLINE_BACKFILL,
    MODE_ONLINE_REPLAY,
    compute,
)

SIZES = (100, 400, 1600, 6400, 25600)
DEFAULT_OUT = REPO / "benchmark/results/feature_latency.json"


def percentile(values: list[float], fraction: float) -> float:
    """Nearest rank percentile, so every reported duration is one that happened."""
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def repeat(function, repeats: int) -> list[float]:
    """Times `repeats` calls after one untimed warm up.

    Stated rather than hidden. numpy and pandas both allocate scratch space on the
    first call, and including that made the first sample several times the median,
    which then became the p95 of a small sample set.
    """
    function()
    durations = []
    for _ in range(repeats):
        start = time.perf_counter()
        function()
        durations.append((time.perf_counter() - start) * 1000.0)
    return durations


def measure(repeats: int) -> dict[str, object]:
    policy = load_policy(REPO / "configs/policy.yaml")
    rows = []
    for entities in SIZES:
        sized = replace(policy, events=replace(policy.events, entities=entities))
        log = build_event_log(sized, seed=20260824)

        offline_ms = repeat(lambda log=log, p=sized: compute(log, p, MODE_OFFLINE), repeats)
        backfill_ms = repeat(
            lambda log=log, p=sized: compute(log, p, MODE_ONLINE_BACKFILL), repeats
        )
        replay_ms = repeat(lambda log=log, p=sized: compute(log, p, MODE_ONLINE_REPLAY), repeats)
        offline_p50 = statistics.median(offline_ms)
        replay_p50 = statistics.median(replay_ms)
        rows.append(
            {
                "entities": entities,
                "events": int(len(log.frame)),
                "requests": int(len(log.requests)),
                "offline_p50_ms": round(offline_p50, 3),
                "offline_p95_ms": round(percentile(offline_ms, 0.95), 3),
                "backfill_p50_ms": round(statistics.median(backfill_ms), 3),
                "replay_p50_ms": round(replay_p50, 3),
                "replay_p95_ms": round(percentile(replay_ms, 0.95), 3),
                "replay_over_offline": round(replay_p50 / offline_p50, 2),
            }
        )
        print(
            f"  {entities:>6} entities  {rows[-1]['events']:>8} events"
            f"  offline {offline_p50:>9.2f} ms  replay {replay_p50:>9.2f} ms"
            f"  ({rows[-1]['replay_over_offline']:.2f}x)"
        )

    first, last = rows[0], rows[-1]
    return {
        "hardware": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "platform": platform.system(),
        },
        "windows": list(policy.windows),
        "aggregates": list(policy.aggregates),
        "repeats": repeats,
        "rows": rows,
        # A value near 1.0 says the cost is linear in the entity count. Published
        # as a ratio rather than claimed in prose, so a change in the computation
        # shows up here instead of quietly contradicting the README.
        "linearity": round(
            (last["offline_p50_ms"] / first["offline_p50_ms"])
            / (last["entities"] / first["entities"]),
            3,
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    print(f"timing three feature passes at {len(SIZES)} log sizes, {args.repeats} repeats each")
    payload = measure(args.repeats)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
