"""What each check costs when nothing is wrong, under two different kinds of nothing.

Two measurements, and the second is the one that decides whether any of these
checks belongs in a pipeline.

The first is the false alarm rate, and it is measured against two separate
constructions because the obvious one turns out to be uninformative on its own.

`identical` is a log where nothing is late. The offline and online values are the
same numbers, so every check is a deterministic function of two identical frames
and the false alarm rate is not merely measured to be zero, it is zero by
construction. That is worth stating rather than presenting as a result: a tool
reporting its own false alarm rate as zero on inputs it cannot distinguish has
reported a property of the construction.

`representational` is the same log with the online frame perturbed by one unit in
the last place on the float features. Nothing has changed in any sense a person
would recognise, and it is the difference a real pipeline always has, because two
implementations of the same aggregate combine terms in different orders. This is
where a parity check's false alarm rate actually comes from, and exp03 measures
the same effect across two real engines rather than through a simulated
perturbation.

The second is precision at a declared prevalence. A check with a high detection
rate and a moderate false alarm rate is still mostly noise if the thing it detects
is rare, and that is a fact about the base rate rather than about the check. It is
published across a range of prevalences rather than at one flattering point.

Usage:
    python experiments/exp04_false_alarms_and_prevalence.py [--replications N]
"""

from __future__ import annotations

import argparse
from dataclasses import replace

from _shared import banner, policy, rate_dict, write

from windowparity.audit import BACKFILL_CHECKS, REPLAY_CHECKS, audit
from windowparity.checks import run_check
from windowparity.events import build_event_log
from windowparity.features import MODE_OFFLINE, MODE_ONLINE_BACKFILL, compute

NAME = "exp04-false-alarms-and-prevalence"
ALL_CHECKS = (*BACKFILL_CHECKS, *REPLAY_CHECKS)
PREVALENCES = (0.01, 0.05, 0.10, 0.25, 0.50)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replications", type=int, default=None)
    args = parser.parse_args(argv)

    settings = policy()
    replications = args.replications or settings.reporting.replications
    banner(f"false alarms over {replications} logs where nothing is late")

    alarms = dict.fromkeys(ALL_CHECKS, 0)
    ulp_alarms = dict.fromkeys(BACKFILL_CHECKS, 0)
    ulp_alarms_exact = dict.fromkeys(BACKFILL_CHECKS, 0)
    detections = dict.fromkeys(ALL_CHECKS, 0)
    material = 0

    exact_policy = replace(settings, parity=replace(settings.parity, relative_tolerance=0.0))

    for index in range(replications):
        seed = 3000 + index
        punctual_log = build_event_log(settings, seed=seed, late_share=0.0)
        punctual = audit(punctual_log, settings)
        for name in ALL_CHECKS:
            if punctual.checks[name].fired:
                alarms[name] += 1

        # The representational difference: the same numbers, one unit in the last
        # place apart. This is what two implementations of one aggregate produce.
        offline = compute(punctual_log, settings, MODE_OFFLINE)
        perturbed = replace(offline, frame=_nudge(offline.frame), mode=MODE_ONLINE_BACKFILL)
        for name in BACKFILL_CHECKS:
            if run_check(name, offline, perturbed, settings).fired:
                ulp_alarms[name] += 1
            if run_check(name, offline, perturbed, exact_policy).fired:
                ulp_alarms_exact[name] += 1

        skewed = audit(build_event_log(settings, seed=seed), settings)
        if skewed.truth.material:
            material += 1
            for name in ALL_CHECKS:
                if skewed.checks[name].fired:
                    detections[name] += 1

    false_alarm = {name: rate_dict(alarms[name], replications) for name in ALL_CHECKS}
    detection = {name: rate_dict(detections[name], material) for name in ALL_CHECKS}
    precision = {
        name: {
            str(prevalence): _precision(
                detection[name]["value"], false_alarm[name]["value"], prevalence
            )
            for prevalence in PREVALENCES
        }
        for name in ALL_CHECKS
    }

    payload = {
        "replications": replications,
        "material_logs": material,
        "resolution_floor": settings.resolution_floor,
        "false_alarms": false_alarm,
        "detection": detection,
        "precision_by_prevalence": precision,
        "declared_prevalence": settings.reporting.assumed_prevalence,
        "prevalences": list(PREVALENCES),
        "representational_alarms_at_tolerance": {
            name: rate_dict(ulp_alarms[name], replications) for name in BACKFILL_CHECKS
        },
        "representational_alarms_at_exact": {
            name: rate_dict(ulp_alarms_exact[name], replications) for name in BACKFILL_CHECKS
        },
        "features_in_the_family": len(settings.windows) * len(settings.aggregates),
        "ks_alpha": settings.parity.ks_alpha,
    }
    write(NAME, payload)

    declared = str(settings.reporting.assumed_prevalence)
    print()
    print(f"  {'check':<14}{'false alarms':>14}{'detects':>10}{'precision':>12}")
    for name in ALL_CHECKS:
        value = precision[name][declared]
        rendered = "undefined" if value is None else f"{value:.4f}"
        print(
            f"  {name:<14}{false_alarm[name]['value']:>14.4f}"
            f"{detection[name]['value']:>10.4f}{rendered:>12}"
        )
    print()
    print(f"  precision quoted at a declared prevalence of {declared}")
    print(f"  every rate above has a resolution floor of {settings.resolution_floor:.4g}")
    print()
    print("  the same checks on frames one ulp apart, which is what two implementations give")
    print(f"  {'check':<14}{'at tolerance':>14}{'at exact':>10}")
    for name in BACKFILL_CHECKS:
        print(
            f"  {name:<14}{payload['representational_alarms_at_tolerance'][name]['value']:>14.4f}"
            f"{payload['representational_alarms_at_exact'][name]['value']:>10.4f}"
        )
    return 0


def _nudge(frame):
    """One unit in the last place on every float feature, up.

    Not random noise. A ulp is the smallest difference two float computations of
    the same quantity can have, so this is the mildest possible representational
    difference, and a check that fires on it fires on everything.
    """
    import numpy as np

    nudged = frame.copy()
    for name in nudged.columns:
        if name == "entity_id" or name.startswith("count_"):
            continue
        values = nudged[name].to_numpy(dtype=float)
        nudged[name] = np.nextafter(values, np.inf)
    return nudged


def _precision(detection: float, false_alarm: float, prevalence: float) -> float | None:
    """Positive predictive value at a declared prevalence.

    Undefined rather than zero when a check raises no alarms at all, because a
    precision of zero would claim every alarm it raised was wrong and it raised
    none. That distinction is the same one the rate type makes about a measured
    zero, and collapsing it here would undo the work done there.
    """
    positives = detection * prevalence
    negatives = false_alarm * (1.0 - prevalence)
    total = positives + negatives
    return None if total == 0.0 else positives / total


if __name__ == "__main__":
    raise SystemExit(main())
