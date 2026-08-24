"""Compare pandas against Spark on a log where nothing is late, and price the tolerance.

This experiment needs the spark extra and a JVM, and refuses rather than degrading
if either is missing. A cross engine experiment that quietly produced a one engine
result would publish a disagreement rate of zero and call it a finding, which is
the worst available outcome.

The log has no lateness at all, so there is nothing for a correct implementation
to disagree about. Everything measured here is therefore a property of the two
implementations rather than of the data, which is what makes it interpretable.

Two results come out of it and they point in opposite directions. Counting and
taking a maximum do not depend on the order terms are combined in, so the two
engines agree exactly, and a parity check demanding exact equality is correct for
those features. Floating point addition is not associative, so a sum over dozens
of terms combined in a different order is a different number in the last bits, and
a check demanding exact equality fails on most rows with nothing wrong. One
tolerance cannot serve both, which is ADR-005.

Usage:
    python experiments/exp03_the_tolerance_that_cannot_serve_both.py [--replications N]
"""

from __future__ import annotations

import argparse
from dataclasses import replace

from _shared import banner, policy, rate_dict, write

from windowparity.checks import disagreements
from windowparity.config import EXACT_AGGREGATES
from windowparity.errors import EngineUnavailable
from windowparity.events import build_event_log
from windowparity.features import MODE_OFFLINE, compute, feature_name

NAME = "exp03-the-tolerance-that-cannot-serve-both"
# Tolerances swept, from demanding exact equality up to a millionth. The first is
# the value a parity check ships with when nobody has thought about it.
TOLERANCES = (0.0, 1e-15, 1e-12, 1e-09, 1e-06)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replications", type=int, default=8)
    args = parser.parse_args(argv)

    settings = policy()
    try:
        from windowparity.engines.spark import compute_spark, session
    except ImportError as error:  # pragma: no cover - import is available in this package
        raise SystemExit(f"the spark engine could not be imported: {error}") from error

    try:
        spark = session()
    except EngineUnavailable as error:
        raise SystemExit(
            f"{error}\n\nThis experiment is the cross engine one and has no single engine "
            "fallback. A fallback here would publish a disagreement rate of zero and call "
            "it a measurement."
        ) from error

    banner(f"pandas against spark over {args.replications} logs with nothing late")
    try:
        counts = {tolerance: dict.fromkeys(_feature_names(settings), 0) for tolerance in TOLERANCES}
        rows = 0
        for index in range(args.replications):
            # Nothing late, so any disagreement is between the two implementations
            # rather than between what happened and what had arrived.
            log = build_event_log(settings, seed=9000 + index, late_share=0.0)
            pandas_frame = compute(log, settings, MODE_OFFLINE)
            spark_frame = compute_spark(log, settings, MODE_OFFLINE, spark=spark)
            rows += len(pandas_frame.frame)
            for tolerance in TOLERANCES:
                at = replace(
                    settings, parity=replace(settings.parity, relative_tolerance=tolerance)
                )
                for name, mask in disagreements(pandas_frame.frame, spark_frame.frame, at).items():
                    counts[tolerance][name] += int(mask.sum())
    finally:
        spark.stop()

    exact_names = [
        feature_name(aggregate, window)
        for window in settings.windows
        for aggregate in settings.aggregates
        if aggregate in EXACT_AGGREGATES or aggregate == "max_amount"
    ]
    float_names = [name for name in _feature_names(settings) if name not in exact_names]

    payload = {
        "replications": args.replications,
        "rows_compared": rows,
        "tolerances": list(TOLERANCES),
        "by_tolerance": {
            str(tolerance): {
                name: rate_dict(counts[tolerance][name], rows) for name in _feature_names(settings)
            }
            for tolerance in TOLERANCES
        },
        "order_independent_features": exact_names,
        "order_dependent_features": float_names,
        "exact_disagreement_on_order_independent": rate_dict(
            sum(counts[0.0][name] for name in exact_names), rows * len(exact_names)
        ),
        "exact_disagreement_on_order_dependent": rate_dict(
            sum(counts[0.0][name] for name in float_names), rows * len(float_names)
        ),
        "worst_float_feature": max(float_names, key=lambda name: counts[0.0][name]),
        "worst_float_share": counts[0.0][max(float_names, key=lambda name: counts[0.0][name])]
        / rows,
        "configured_tolerance": settings.parity.relative_tolerance,
        "disagreement_at_configured_tolerance": rate_dict(
            sum(counts[settings.parity.relative_tolerance].values()),
            rows * len(_feature_names(settings)),
        )
        if settings.parity.relative_tolerance in counts
        else None,
        "smallest_tolerance_with_no_disagreement": _smallest_clean(counts, TOLERANCES),
    }
    write(NAME, payload)

    print()
    header = "".join(f"{name:>17}" for name in _feature_names(settings))
    print(f"  {'tolerance':>10}{header}")
    for tolerance in TOLERANCES:
        cells = "".join(
            f"{counts[tolerance][name] / rows:>17.4f}" for name in _feature_names(settings)
        )
        print(f"  {tolerance:>10.0e}{cells}")
    print()
    print(f"  rows compared per feature: {rows}")
    print(
        "  at exact equality the order independent features disagree on "
        f"{payload['exact_disagreement_on_order_independent']['value']:.4f} of rows and the "
        f"order dependent ones on {payload['exact_disagreement_on_order_dependent']['value']:.4f}"
    )
    return 0


def _feature_names(settings) -> list[str]:
    return [
        feature_name(aggregate, window)
        for window in settings.windows
        for aggregate in settings.aggregates
    ]


def _smallest_clean(counts: dict, tolerances: tuple[float, ...]) -> float | None:
    """The smallest swept tolerance at which nothing disagrees at all.

    Reported rather than asserted, because the answer is a property of this data
    and this pair of engines. A reader who wants to know whether a tolerance is
    safe on their own numbers has to run this on their own numbers.
    """
    for tolerance in sorted(tolerances):
        if sum(counts[tolerance].values()) == 0:
            return float(tolerance)
    return None


if __name__ == "__main__":
    raise SystemExit(main())
