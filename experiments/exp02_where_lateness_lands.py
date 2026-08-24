"""Sweep the lateness share and the window length, and separate rate from severity.

The result worth having is that these two are not the same thing and a parity
report almost always quotes the wrong one. The share of requests touched by
lateness is nearly flat across window lengths, because it is driven by whether an
entity had any late event nearby. The size of the damage is not flat at all: one
missing event is a third of a one day count and a hundredth of a thirty day count.

So a parity dashboard reporting "2% of rows disagree" has chosen the summary that
is the same for the feature that broke and the feature that did not.

Usage:
    python experiments/exp02_where_lateness_lands.py [--replications N]
"""

from __future__ import annotations

import argparse

import numpy as np
from _shared import banner, policy, write

from windowparity.checks import disagreements
from windowparity.events import build_event_log
from windowparity.features import (
    MODE_OFFLINE,
    MODE_ONLINE_REPLAY,
    compute,
    feature_name,
)

NAME = "exp02-where-lateness-lands"
LATE_SHARES = (0.0, 0.05, 0.15, 0.30, 0.60)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replications", type=int, default=40)
    args = parser.parse_args(argv)

    settings = policy()
    banner(f"sweeping {len(LATE_SHARES)} lateness shares over {args.replications} logs each")

    by_share = []
    for share in LATE_SHARES:
        rates: dict[str, list[float]] = {}
        severities: dict[str, list[float]] = {}
        for index in range(args.replications):
            log = build_event_log(settings, seed=5000 + index, late_share=share)
            offline = compute(log, settings, MODE_OFFLINE).frame
            replay = compute(log, settings, MODE_ONLINE_REPLAY).frame
            masks = disagreements(offline, replay, settings)
            for window in settings.windows:
                name = feature_name("count", window)
                mask = masks[name]
                rates.setdefault(name, []).append(float(mask.mean()))
                severities.setdefault(name, []).append(
                    _relative_severity(offline[name].to_numpy(), replay[name].to_numpy(), mask)
                )
        by_share.append(
            {
                "late_share": share,
                "rate": {name: float(np.mean(values)) for name, values in rates.items()},
                # Undefined rather than zero when nothing was touched. A severity
                # of zero would claim the damage was measured and found to be
                # nothing, and at a lateness share of zero nothing was measured at
                # all. Averaging an all NaN column with nanmean warns and returns
                # NaN, so the case is handled here rather than suppressed.
                "severity": {name: _mean_or_none(values) for name, values in severities.items()},
            }
        )

    shipped = next(row for row in by_share if row["late_share"] == settings.lateness.late_share)
    rates = list(shipped["rate"].values())
    severities = [value for value in shipped["severity"].values() if value is not None]
    payload = {
        "replications": args.replications,
        "late_shares": list(LATE_SHARES),
        "windows": list(settings.windows),
        "by_share": by_share,
        "shipped_late_share": settings.lateness.late_share,
        # The two summaries this experiment exists to contrast. A spread near one
        # means the quantity is flat across window lengths.
        "rate_spread": float(max(rates) / min(rates)) if min(rates) > 0 else None,
        "severity_spread": float(max(severities) / min(severities))
        if min(severities) > 0
        else None,
        "shortest_window": min(settings.windows),
        "longest_window": max(settings.windows),
    }
    write(NAME, payload)

    print()
    print(f"  {'late share':>12}" + "".join(f"{name:>18}" for name in shipped["rate"]))
    for row in by_share:
        cells = "".join(
            f"{row['rate'][name]:>8.4f}/"
            + ("     none" if row["severity"][name] is None else f"{row['severity'][name]:>8.4f}")
            for name in row["rate"]
        )
        print(f"  {row['late_share']:>12.2f}{cells}")
    print()
    print("  each cell is the share of requests touched, then the mean relative size")
    print(
        f"  at the shipped lateness the rate varies by {payload['rate_spread']:.2f}x across "
        f"windows and the severity by {payload['severity_spread']:.2f}x"
    )
    return 0


def _mean_or_none(values: list[float]) -> float | None:
    finite = [value for value in values if np.isfinite(value)]
    return float(np.mean(finite)) if finite else None


def _relative_severity(offline: np.ndarray, replay: np.ndarray, mask: np.ndarray) -> float:
    """Mean absolute difference on the touched rows, relative to the offline value.

    Computed only on the rows that actually disagree. Averaging over every row
    would confound the size of the damage with how often it happens, which is the
    exact confusion this experiment exists to separate.
    """
    if not mask.any():
        return float("nan")
    a = offline[mask]
    b = replay[mask]
    scale = np.where(np.abs(a) > 0, np.abs(a), np.nan)
    return float(np.nanmean(np.abs(a - b) / scale))


if __name__ == "__main__":
    raise SystemExit(main())
