"""The five parity checks, and what each one is a function of.

The table in the README is generated from the `reads` field on each check, and
that field is the argument of the whole repository rather than documentation. A
check is a function of the data it is given. Three of these five are functions of
two feature frames computed from the same historical table, so no amount of
statistical care inside them reaches a skew that only exists between what had
happened and what had arrived.

`schema` and `distribution` are the two most teams have. `row_backfill` is the one
teams believe is the real parity test. `row_replay` is the one that works and
needs a column most feature stores do not record. `decision` is the one that says
whether anybody downstream would have noticed.

Multiplicity is corrected with Holm across features rather than left alone,
because the distribution check runs one test per feature and an uncorrected family
of twelve tests at a five percent level fires on something most of the time even
when nothing has changed. exp04 measures what the correction is worth.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .config import Policy
from .errors import UnanswerableError, UsageError
from .features import FeatureFrame, decide

# Below this, two float values are treated as equal regardless of the configured
# relative tolerance. A relative comparison against zero is undefined, and a
# count of zero against a count of zero is the most common row in the corpus.
ABSOLUTE_FLOOR = 1e-12


@dataclass(frozen=True)
class CheckResult:
    """One check's verdict on one comparison."""

    name: str
    fired: bool
    statistic: float
    threshold: float
    reads: str
    detail: dict[str, object]

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "fired": self.fired,
            "statistic": _finite(self.statistic),
            "threshold": _finite(self.threshold),
            "reads": self.reads,
            "detail": self.detail,
        }


def _finite(value: float) -> float | None:
    """Serialise a non finite float as null.

    A NaN compares unequal to itself, so a row carrying one cannot be compared to
    a copy of itself, and a determinism check on such a row fails on two runs that
    were byte identical. That is a real failure this repository hit, and the fix
    belongs at the serialisation boundary rather than in every comparison.
    """
    return None if value is None or not np.isfinite(value) else float(value)


def disagreements(left: pd.DataFrame, right: pd.DataFrame, policy: Policy) -> dict[str, np.ndarray]:
    """Per feature boolean masks of the rows where two frames disagree.

    Two NaN values agree, because both mean the same thing: no history in that
    window. A NaN against a number disagrees, because one side believes there was
    history and the other does not, which is exactly the skew being looked for.
    """
    _require_comparable(left, right)
    masks: dict[str, np.ndarray] = {}
    for name in left.columns:
        if name == "entity_id":
            continue
        a = left[name].to_numpy(dtype=float)
        b = right[name].to_numpy(dtype=float)
        both_missing = np.isnan(a) & np.isnan(b)
        one_missing = np.isnan(a) ^ np.isnan(b)
        if policy.parity.relative_tolerance == 0.0:
            # Exact means exact, and this branch exists because the version
            # without it was wrong in a way that flattered the tool. The absolute
            # floor below is there so a comparison against zero is defined, and
            # applying it at a zero tolerance quietly turned "these must be
            # identical" into "these must agree to a millionth of a millionth".
            # The cross engine experiment then reported that a float sum over a
            # hundred terms agreed exactly, which is not true and is exactly the
            # claim the experiment exists to test.
            close = a == b
        else:
            scale = np.maximum(np.abs(a), np.abs(b))
            close = np.abs(a - b) <= np.maximum(
                policy.parity.relative_tolerance * scale, ABSOLUTE_FLOOR
            )
        masks[name] = ~(both_missing | (close & ~one_missing))
    return masks


def _require_comparable(left: pd.DataFrame, right: pd.DataFrame) -> None:
    if list(left.columns) != list(right.columns):
        raise UnanswerableError(
            "the two feature frames have different columns, so there is no row wise "
            f"comparison to make. Left has {list(left.columns)}, right has {list(right.columns)}"
        )
    if len(left) != len(right):
        raise UnanswerableError(
            f"the two frames have {len(left)} and {len(right)} rows. A comparison that "
            "pads or truncates is comparing different requests and calling it skew"
        )
    if not np.array_equal(left["entity_id"].to_numpy(), right["entity_id"].to_numpy()):
        raise UnanswerableError(
            "the two frames are ordered by different entity ids, so row i on one side is "
            "not row i on the other. This is the mistake that makes a parity number "
            "meaningless without failing"
        )


def _share(masks: dict[str, np.ndarray]) -> float:
    """Share of rows disagreeing on at least one feature."""
    if not masks:
        return 0.0
    stacked = np.stack(list(masks.values()))
    return float(stacked.any(axis=0).mean())


def _row_check(
    name: str, reads: str, left: FeatureFrame, right: FeatureFrame, policy: Policy
) -> CheckResult:
    masks = disagreements(left.frame, right.frame, policy)
    share = _share(masks)
    per_feature = {feature: float(mask.mean()) for feature, mask in masks.items()}
    worst = max(per_feature, key=per_feature.get) if per_feature else None
    return CheckResult(
        name=name,
        fired=share > policy.parity.max_disagreement_share,
        statistic=share,
        threshold=policy.parity.max_disagreement_share,
        reads=reads,
        detail={
            "per_feature_share": per_feature,
            "worst_feature": worst,
            "compared": f"{left.mode} against {right.mode}",
        },
    )


def schema_check(left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:  # noqa: ARG001
    """Column names and dtypes only. What a contract test in CI already does."""
    left_schema = {name: str(dtype) for name, dtype in left.frame.dtypes.items()}
    right_schema = {name: str(dtype) for name, dtype in right.frame.dtypes.items()}
    mismatches = {
        name: (left_schema.get(name), right_schema.get(name))
        for name in set(left_schema) | set(right_schema)
        if left_schema.get(name) != right_schema.get(name)
    }
    return CheckResult(
        name="schema",
        fired=bool(mismatches),
        statistic=float(len(mismatches)),
        threshold=0.0,
        reads="column names and dtypes",
        detail={"mismatches": {k: list(v) for k, v in sorted(mismatches.items())}},
    )


def distribution_check(left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:
    """A two sample Kolmogorov Smirnov test per feature, Holm corrected.

    This is what a feature store's monitoring page shows: the two distributions
    side by side with a test underneath. It is a function of the two marginal
    distributions and of nothing else, so a skew that moves individual rows while
    leaving the distribution alone is outside what it can answer.
    """
    _require_comparable(left.frame, right.frame)
    raw: dict[str, float] = {}
    for name in left.frame.columns:
        if name == "entity_id":
            continue
        a = left.frame[name].to_numpy(dtype=float)
        b = right.frame[name].to_numpy(dtype=float)
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        if a.size == 0 or b.size == 0:
            raw[name] = 1.0
            continue
        # Asymptotic rather than exact, pinned explicitly: these samples carry
        # heavy ties on the count features, scipy abandons the exact calculation
        # at this size anyway, and a published p value should not depend on that
        # decision being taken silently inside a library.
        raw[name] = float(stats.ks_2samp(a, b, method="asymp").pvalue)
    corrected = holm(raw)
    smallest = min(corrected.values()) if corrected else 1.0
    return CheckResult(
        name="distribution",
        fired=smallest < policy.parity.ks_alpha,
        statistic=smallest,
        threshold=policy.parity.ks_alpha,
        reads="the two marginal distributions",
        detail={"corrected_p": corrected, "features_tested": len(corrected)},
    )


def holm(p_values: dict[str, float]) -> dict[str, float]:
    """Holm step down correction, returning corrected p values in the input order.

    Holm rather than Bonferroni because it is uniformly more powerful and no
    harder to write, and because a family of twelve features is exactly the size
    where the difference between the two is worth having.
    """
    if not p_values:
        return {}
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    total = len(ordered)
    running = 0.0
    corrected: dict[str, float] = {}
    for index, (name, value) in enumerate(ordered):
        adjusted = min(1.0, (total - index) * value)
        running = max(running, adjusted)
        corrected[name] = running
    return {name: corrected[name] for name in p_values}


def backfill_row_check(left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:
    """Row by row equality between the offline value and the online code on a backfill.

    The check nearly every team means when they say they have training and
    serving parity. Both sides read the same historical table, so on a windowed
    feature the online code returns the offline value by construction, and this
    check's detection rate on lateness induced skew is exactly zero rather than
    small. exp01 measures it rather than asserting it.
    """
    return _row_check(
        "row_backfill", "two frames from the same historical table", left, right, policy
    )


def replay_row_check(left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:
    """Row by row equality against the values serving actually had.

    The check that works, and the one that needs an ingest time column. Most
    feature stores record when an event happened and not when it arrived, and
    that single omission is what makes this check unavailable to them.
    """
    return _row_check(
        "row_replay", "an ingest time per event, replayed as of the request", left, right, policy
    )


def decision_check(left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:
    """Whether the model's decision changed, which is what anybody downstream sees.

    A feature difference that moves no decision is a real difference and not an
    incident. Reporting the two as the same thing is the overclaim this check
    exists to avoid.
    """
    _require_comparable(left.frame, right.frame)
    left_decision = decide(left.frame, policy)
    right_decision = decide(right.frame, policy)
    flipped = left_decision != right_decision
    share = float(flipped.mean())
    return CheckResult(
        name="decision",
        fired=share > policy.parity.material_decision_flips,
        statistic=share,
        threshold=policy.parity.material_decision_flips,
        reads="the model, and both feature frames",
        detail={
            "flipped": int(flipped.sum()),
            "rows": int(flipped.size),
            "to_action": int((~left_decision & right_decision).sum()),
            "from_action": int((left_decision & ~right_decision).sum()),
        },
    )


CHECKS: dict[str, Callable[[FeatureFrame, FeatureFrame, Policy], CheckResult]] = {
    "schema": schema_check,
    "distribution": distribution_check,
    "row_backfill": backfill_row_check,
    "row_replay": replay_row_check,
    "decision": decision_check,
}


def run_check(name: str, left: FeatureFrame, right: FeatureFrame, policy: Policy) -> CheckResult:
    if name not in CHECKS:
        raise UsageError(f"unknown check {name!r}, expected one of {list(CHECKS)}")
    return CHECKS[name](left, right, policy)
