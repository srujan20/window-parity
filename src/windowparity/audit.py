"""One audit: three feature computations, five checks, three verdicts.

The third verdict is the product decision this repository is really arguing for.
A parity tool handed a feature store with no ingest time column can run the schema
check, the distribution check and the backfill row check, and all three can pass
while the serving path was reading a materially different feature all along. A
tool that returns success in that situation has told its operator something false.

So the verdicts are:

`parity-holds`, exit 0. Every check that could run did run, and none fired. This
requires an ingest time, because without one the strongest checks were skipped.

`skew-detected`, exit 1. At least one check fired, and the report names which.

`not-checkable`, exit 2. The checks that ran all passed, and the checks that would
have detected a lateness skew could not run because the log carries no ingest
time. Not a pass and not a failure. This is the state most feature stores are in,
and calling it a pass is the mistake.

Ground truth is available here and is not part of the verdict, because a real
audit does not have it. It is carried alongside so the experiments can grade every
check against what actually happened, which is what makes this an audit of the
checks rather than another check.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np

from .checks import CHECKS, CheckResult, disagreements, run_check
from .config import Policy
from .events import EventLog
from .features import (
    MODE_OFFLINE,
    MODE_ONLINE_BACKFILL,
    MODE_ONLINE_REPLAY,
    FeatureFrame,
    compute,
    decide,
)

# Checks that need only the historical table, which is what a feature store
# without an ingest time column can offer. The split is the whole tier structure.
BACKFILL_CHECKS = ("schema", "distribution", "row_backfill")
REPLAY_CHECKS = ("row_replay", "decision")


class Verdict(str, Enum):
    HOLDS = "parity-holds"
    SKEW = "skew-detected"
    NOT_CHECKABLE = "not-checkable"

    @property
    def exit_code(self) -> int:
        return {
            Verdict.HOLDS: 0,
            Verdict.SKEW: 1,
            Verdict.NOT_CHECKABLE: 2,
        }[self]


@dataclass(frozen=True)
class Truth:
    """What actually happened, which a real audit does not have.

    `skew_share` is the share of requests where the value serving had differed
    from the value training was built on. `decision_flips` is the share where the
    model's output differed. `material` is the second one against the configured
    threshold, and it is the label every detection rate in the experiments is
    graded against.
    """

    skew_share: float
    decision_flips: float
    material: bool
    per_feature_share: dict[str, float]
    everything_on_time: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "skew_share": self.skew_share,
            "decision_flips": self.decision_flips,
            "material": self.material,
            "per_feature_share": self.per_feature_share,
            "everything_on_time": self.everything_on_time,
        }


@dataclass(frozen=True)
class AuditResult:
    verdict: Verdict
    checks: dict[str, CheckResult]
    skipped: tuple[str, ...]
    truth: Truth
    has_ingest_time: bool
    seed: int

    @property
    def fired(self) -> tuple[str, ...]:
        return tuple(name for name, result in self.checks.items() if result.fired)

    def as_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict.value,
            "exit_code": self.verdict.exit_code,
            "checks": {name: result.as_dict() for name, result in self.checks.items()},
            "skipped": list(self.skipped),
            "fired": list(self.fired),
            "truth": self.truth.as_dict(),
            "has_ingest_time": self.has_ingest_time,
            "seed": self.seed,
        }


def decide_verdict(checks: dict[str, CheckResult], skipped: tuple[str, ...]) -> Verdict:
    """Any firing check means skew. No firing check plus a skipped one means unknown.

    The ordering matters and is the one thing in this file worth arguing about. A
    check that fired is evidence, whatever else was skipped, so `skew-detected`
    beats `not-checkable`. Silence from a check that never ran is not evidence,
    so it cannot produce a pass.
    """
    if any(result.fired for result in checks.values()):
        return Verdict.SKEW
    if skipped:
        return Verdict.NOT_CHECKABLE
    return Verdict.HOLDS


def measure_truth(offline: FeatureFrame, replay: FeatureFrame, policy: Policy) -> Truth:
    masks = disagreements(offline.frame, replay.frame, policy)
    stacked = np.stack(list(masks.values())) if masks else np.zeros((1, len(offline.frame)), bool)
    skew_share = float(stacked.any(axis=0).mean())
    flips = decide(offline.frame, policy) != decide(replay.frame, policy)
    decision_flips = float(flips.mean())
    return Truth(
        skew_share=skew_share,
        decision_flips=decision_flips,
        material=decision_flips > policy.parity.material_decision_flips,
        per_feature_share={name: float(mask.mean()) for name, mask in masks.items()},
        everything_on_time=bool(skew_share == 0.0),
    )


def audit(log: EventLog, policy: Policy, *, has_ingest_time: bool = True) -> AuditResult:
    """Run every check the input supports, and grade them against the truth.

    `has_ingest_time` models the feature store rather than the data. The log
    always carries ingest times, because the truth has to be measurable; setting
    this to False says the audit is not allowed to read them, which is the
    situation a team with an event time only store is in.
    """
    # There is deliberately no empty log guard here. `EventLog` refuses one at
    # construction, so a guard in this function could never fire, and a guard that
    # cannot fire is a guard that misleads a reader about where the check lives.
    offline = compute(log, policy, MODE_OFFLINE)
    backfill = compute(log, policy, MODE_ONLINE_BACKFILL)
    replay = compute(log, policy, MODE_ONLINE_REPLAY)
    truth = measure_truth(offline, replay, policy)

    results: dict[str, CheckResult] = {}
    for name in BACKFILL_CHECKS:
        results[name] = run_check(name, offline, backfill, policy)

    skipped: tuple[str, ...] = ()
    if has_ingest_time:
        for name in REPLAY_CHECKS:
            results[name] = run_check(name, offline, replay, policy)
    else:
        skipped = REPLAY_CHECKS

    return AuditResult(
        verdict=decide_verdict(results, skipped),
        checks=results,
        skipped=skipped,
        truth=truth,
        has_ingest_time=has_ingest_time,
        seed=log.seed,
    )


def check_names() -> tuple[str, ...]:
    return tuple(CHECKS)
