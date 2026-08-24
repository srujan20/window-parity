"""Grade every check against a truth it cannot see, over a corpus of logs.

The headline this experiment produces is the detection rate of the backfill row
check on logs with real, material skew. It is exactly zero, and the word exactly
is load bearing: the check is not weak, it is a function of two frames that are
equal by construction, so there is no lateness it could ever respond to.

The false alarm column comes from logs where nothing is late, where the two sides
are identical to the last bit. Every alarm there is a false alarm rather than an
estimate of one, which is what makes those rates measurements.

Usage:
    python experiments/exp01_the_check_that_cannot_fail.py [--replications N]
"""

from __future__ import annotations

import argparse

from _shared import banner, policy, rate_dict, write

from windowparity.audit import BACKFILL_CHECKS, REPLAY_CHECKS, Verdict, audit
from windowparity.events import build_event_log

NAME = "exp01-the-check-that-cannot-fail"
ALL_CHECKS = (*BACKFILL_CHECKS, *REPLAY_CHECKS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replications", type=int, default=None)
    args = parser.parse_args(argv)

    settings = policy()
    replications = args.replications or settings.reporting.replications
    banner(f"grading {len(ALL_CHECKS)} checks over {replications} logs, twice")

    fired = dict.fromkeys(ALL_CHECKS, 0)
    fired_on_material = dict.fromkeys(ALL_CHECKS, 0)
    false_alarms = dict.fromkeys(ALL_CHECKS, 0)
    material = 0
    verdicts = {verdict.value: 0 for verdict in Verdict}
    verdicts_without_ingest = {verdict.value: 0 for verdict in Verdict}
    skew_shares: list[float] = []
    flip_shares: list[float] = []

    for index in range(replications):
        seed = 1000 + index
        skewed = audit(build_event_log(settings, seed=seed), settings)
        skew_shares.append(skewed.truth.skew_share)
        flip_shares.append(skewed.truth.decision_flips)
        verdicts[skewed.verdict.value] += 1
        if skewed.truth.material:
            material += 1
        for name in ALL_CHECKS:
            check = skewed.checks[name]
            if check.fired:
                fired[name] += 1
                if skewed.truth.material:
                    fired_on_material[name] += 1

        # The anchor. Nothing late, so the two sides are identical by
        # construction and any alarm is a false alarm.
        punctual = audit(build_event_log(settings, seed=seed, late_share=0.0), settings)
        for name in ALL_CHECKS:
            if punctual.checks[name].fired:
                false_alarms[name] += 1

        without = audit(build_event_log(settings, seed=seed), settings, has_ingest_time=False)
        verdicts_without_ingest[without.verdict.value] += 1

    payload = {
        "replications": replications,
        "material_logs": material,
        "detection": {name: rate_dict(fired_on_material[name], material) for name in ALL_CHECKS},
        "fired_overall": {name: rate_dict(fired[name], replications) for name in ALL_CHECKS},
        "false_alarms": {name: rate_dict(false_alarms[name], replications) for name in ALL_CHECKS},
        "verdicts": verdicts,
        "verdicts_without_ingest_time": verdicts_without_ingest,
        "skew_share": _summary(skew_shares),
        "decision_flip_share": _summary(flip_shares),
        "checks_that_need_an_ingest_time": list(REPLAY_CHECKS),
    }
    write(NAME, payload)

    print()
    print(f"  {'check':<14}{'detects':>10}{'false alarms':>15}")
    for name in ALL_CHECKS:
        detection = payload["detection"][name]["value"]
        alarm = payload["false_alarms"][name]["value"]
        print(f"  {name:<14}{detection:>10.4f}{alarm:>15.4f}")
    print()
    print(f"  material logs: {material} of {replications}")
    print(f"  verdicts with an ingest time    : {verdicts}")
    print(f"  verdicts without an ingest time : {verdicts_without_ingest}")
    return 0


def _summary(values: list[float]) -> dict[str, float]:
    import numpy as np

    array = np.array(values, dtype=float)
    return {
        "median": float(np.median(array)),
        "mean": float(array.mean()),
        "min": float(array.min()),
        "max": float(array.max()),
        "p95": float(np.percentile(array, 95)),
    }


if __name__ == "__main__":
    raise SystemExit(main())
