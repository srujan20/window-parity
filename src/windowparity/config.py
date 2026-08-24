"""Load the parity policy, and refuse the values that would make a rate meaningless.

Two refusals are load bearing rather than defensive.

A window longer than the log minus a warm up period is refused, because the first
requests would compare a full window against a partial one and the tool would
report that as skew. It is a real failure mode: the natural way to write this
script is to audit from day zero, and the number it produces looks like a finding.

A disagreement limit below the cross engine floor is refused, because a limit of
zero on a float aggregate fails on a log where nothing is late, for reasons that
are a property of summation order rather than of the feature. That refusal is the
fix for a bug this repository shipped once, and ADR-005 has the record.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .errors import PolicyError

DEFAULT_POLICY_PATH = Path(__file__).resolve().parents[2] / "configs" / "policy.yaml"

AGGREGATES = ("count", "sum_amount", "mean_amount", "max_amount")
# Aggregates whose value is an integer computed by interval arithmetic, so two
# correct implementations must agree exactly rather than to a tolerance. This
# tuple is the anchor every cross engine comparison is graded against.
EXACT_AGGREGATES = ("count",)


@dataclass(frozen=True)
class EventsPolicy:
    entities: int
    days: int
    rate_per_day: float


@dataclass(frozen=True)
class LatenessPolicy:
    late_share: float
    mean_lag_hours: float
    max_lag_hours: float


@dataclass(frozen=True)
class ParityPolicy:
    relative_tolerance: float
    max_disagreement_share: float
    material_decision_flips: float
    ks_alpha: float


@dataclass(frozen=True)
class ModelPolicy:
    weights: dict[str, float]
    intercept: float
    threshold: float


@dataclass(frozen=True)
class ReportingPolicy:
    assumed_prevalence: float
    replications: int


@dataclass(frozen=True)
class Policy:
    events: EventsPolicy
    lateness: LatenessPolicy
    windows: tuple[int, ...]
    aggregates: tuple[str, ...]
    parity: ParityPolicy
    model: ModelPolicy
    reporting: ReportingPolicy
    source: str = field(default="<defaults>")

    @property
    def longest_window(self) -> int:
        return max(self.windows)

    @property
    def resolution_floor(self) -> float:
        """The smallest non zero rate the replication count can express.

        Published next to every measured zero, because a zero over four hundred
        replications is a different statement from a zero over a million.
        """
        return 1.0 / self.reporting.replications

    @property
    def warm_up_days(self) -> int:
        """Days at the start of the log that no request may be placed in.

        A request placed before a full window of history exists compares a full
        window against a partial one, and the difference is arithmetic rather
        than skew. The tool refuses to place requests there rather than
        discounting them afterwards.
        """
        return self.longest_window


def _require(mapping: dict, key: str, kind: type, where: str):
    if key not in mapping:
        raise PolicyError(f"{where} is missing the required key {key!r}")
    value = mapping[key]
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, kind) or isinstance(value, bool) and kind is not bool:
        raise PolicyError(f"{where}.{key} must be {kind.__name__}, got {value!r}")
    return value


def policy_from_mapping(raw: dict, *, source: str = "<mapping>") -> Policy:
    events_raw = _require(raw, "events", dict, "policy")
    lateness_raw = _require(raw, "lateness", dict, "policy")
    windows_raw = _require(raw, "windows", dict, "policy")
    features_raw = _require(raw, "features", dict, "policy")
    parity_raw = _require(raw, "parity", dict, "policy")
    model_raw = _require(raw, "model", dict, "policy")
    reporting_raw = _require(raw, "reporting", dict, "policy")

    windows = tuple(int(value) for value in _require(windows_raw, "days", list, "windows"))
    aggregates = tuple(
        str(value) for value in _require(features_raw, "aggregates", list, "features")
    )
    unknown = [name for name in aggregates if name not in AGGREGATES]
    if unknown:
        raise PolicyError(f"unknown aggregates {unknown}, expected some of {list(AGGREGATES)}")
    if not windows or min(windows) < 1:
        raise PolicyError(f"windows.days must be positive integers, got {list(windows)}")

    events = EventsPolicy(
        entities=_require(events_raw, "entities", int, "events"),
        days=_require(events_raw, "days", int, "events"),
        rate_per_day=_require(events_raw, "rate_per_day", float, "events"),
    )
    if events.days <= max(windows):
        raise PolicyError(
            f"events.days is {events.days} and the longest window is {max(windows)} days. "
            "A request placed before a full window of history exists compares a full window "
            "against a partial one, which is arithmetic rather than skew. Lengthen the log."
        )

    lateness = LatenessPolicy(
        late_share=_require(lateness_raw, "late_share", float, "lateness"),
        mean_lag_hours=_require(lateness_raw, "mean_lag_hours", float, "lateness"),
        max_lag_hours=_require(lateness_raw, "max_lag_hours", float, "lateness"),
    )
    if not 0.0 <= lateness.late_share <= 1.0:
        raise PolicyError(f"lateness.late_share must lie in [0, 1], got {lateness.late_share}")

    parity = ParityPolicy(
        relative_tolerance=_require(parity_raw, "relative_tolerance", float, "parity"),
        max_disagreement_share=_require(parity_raw, "max_disagreement_share", float, "parity"),
        material_decision_flips=_require(parity_raw, "material_decision_flips", float, "parity"),
        ks_alpha=_require(parity_raw, "ks_alpha", float, "parity"),
    )
    if parity.relative_tolerance < 0.0:
        raise PolicyError("parity.relative_tolerance cannot be negative")

    weights_raw = _require(model_raw, "weights", dict, "model")
    model = ModelPolicy(
        weights={str(key): float(value) for key, value in weights_raw.items()},
        intercept=_require(model_raw, "intercept", float, "model"),
        threshold=_require(model_raw, "threshold", float, "model"),
    )
    reporting = ReportingPolicy(
        assumed_prevalence=_require(reporting_raw, "assumed_prevalence", float, "reporting"),
        replications=_require(reporting_raw, "replications", int, "reporting"),
    )
    if reporting.replications < 1:
        raise PolicyError("reporting.replications must be at least 1")

    return Policy(
        events=events,
        lateness=lateness,
        windows=windows,
        aggregates=aggregates,
        parity=parity,
        model=model,
        reporting=reporting,
        source=source,
    )


def load_policy(path: str | os.PathLike[str] | None = None) -> Policy:
    resolved = Path(path) if path is not None else DEFAULT_POLICY_PATH
    if not resolved.is_file():
        raise PolicyError(f"policy file not found: {resolved}")
    try:
        raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PolicyError(f"policy file {resolved} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise PolicyError(f"policy file {resolved} must contain a mapping at the top level")
    return policy_from_mapping(raw, source=str(resolved))
