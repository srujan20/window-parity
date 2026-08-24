"""Three computations of the same windowed feature, and why the third one exists.

A windowed feature is an aggregate over the events belonging to an entity inside
a time window ending at the request. There are three ways to compute it and the
distinction between the second and the third is the whole repository.

`offline` is what a training set builder produces. It reads the historical table
and takes every event whose `event_time` falls inside the window. It is correct
about what happened.

`online_replay` is what serving actually had. It takes every event whose
`event_time` falls inside the window *and* whose `ingest_time` is at or before the
request, because an event that had not arrived could not be read. It is correct
about what was knowable.

`online_backfill` is what a training and serving parity test computes when it runs
the online code path over the historical table. The online code is not wrong: it
filters on `event_time` exactly as it does in production, and it has no way to
know that some of the rows in front of it were not there at the time. So it
returns the offline value. Not approximately, not usually, but by construction,
which is why the parity check built on it has a detection rate of exactly zero on
the one skew windowed features actually have.

The implementation is a per entity loop rather than a vectorised join, and that is
deliberate. The online mask is not a contiguous range in event time order, so a
range join would have needed a second index and the code would have stopped
resembling the thing it is modelling. The benchmark prices the loop.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Policy
from .errors import UnanswerableError, UsageError
from .events import HOURS_PER_DAY, EventLog

MODE_OFFLINE = "offline"
MODE_ONLINE_REPLAY = "online_replay"
MODE_ONLINE_BACKFILL = "online_backfill"
MODES = (MODE_OFFLINE, MODE_ONLINE_REPLAY, MODE_ONLINE_BACKFILL)


def feature_name(aggregate: str, window_days: int) -> str:
    return f"{aggregate}_{window_days}"


def feature_names(policy: Policy) -> tuple[str, ...]:
    return tuple(
        feature_name(aggregate, window)
        for window in policy.windows
        for aggregate in policy.aggregates
    )


@dataclass(frozen=True)
class FeatureFrame:
    """Feature values for every request, plus how they were computed."""

    frame: pd.DataFrame
    mode: str
    engine: str

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise UsageError(f"unknown mode {self.mode!r}, expected one of {list(MODES)}")
        if "entity_id" not in self.frame.columns:
            raise UnanswerableError("a feature frame must carry entity_id to be comparable")

    @property
    def features(self) -> list[str]:
        return [name for name in self.frame.columns if name != "entity_id"]


def _aggregate(aggregate: str, amounts: np.ndarray) -> float:
    """One aggregate over the selected amounts.

    The empty window is not an edge case to tidy away. A count over no events is
    zero, and a mean or a maximum over no events is undefined, so they are
    reported as NaN rather than as zero. A zero mean would be a claim that the
    entity's average amount was zero, and downstream that is a different
    statement from having no history.
    """
    if aggregate == "count":
        return float(amounts.size)
    if amounts.size == 0:
        return float("nan")
    if aggregate == "sum_amount":
        return float(amounts.sum())
    if aggregate == "mean_amount":
        return float(amounts.mean())
    if aggregate == "max_amount":
        return float(amounts.max())
    raise UsageError(f"unknown aggregate {aggregate!r}")


def compute(log: EventLog, policy: Policy, mode: str) -> FeatureFrame:
    """Compute every configured feature for every request, in one of the three modes."""
    if mode not in MODES:
        raise UsageError(f"unknown mode {mode!r}, expected one of {list(MODES)}")

    events = log.frame
    requests = log.requests
    by_entity: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for entity_id, group in events.groupby("entity_id", sort=True):
        by_entity[int(entity_id)] = (
            group["event_time"].to_numpy(),
            group["ingest_time"].to_numpy(),
            group["amount"].to_numpy(),
        )

    columns: dict[str, list[float]] = {name: [] for name in feature_names(policy)}
    empty = (np.empty(0), np.empty(0), np.empty(0))

    for entity_id, request_time in zip(
        requests["entity_id"].to_numpy(), requests["request_time"].to_numpy(), strict=True
    ):
        event_time, ingest_time, amount = by_entity.get(int(entity_id), empty)
        # The online mode is the only one that reads ingest time, and the
        # backfill mode is the online code path with no ingest time available,
        # which is the same filter as offline. Writing it as one branch rather
        # than as two functions keeps the identity visible in the source.
        visible = (
            ingest_time <= request_time
            if mode == MODE_ONLINE_REPLAY
            else np.ones(event_time.shape, dtype=bool)
        )
        for window in policy.windows:
            span = window * HOURS_PER_DAY
            inside = (event_time <= request_time) & (event_time > request_time - span)
            selected = amount[inside & visible]
            for aggregate in policy.aggregates:
                columns[feature_name(aggregate, window)].append(_aggregate(aggregate, selected))

    frame = pd.DataFrame({"entity_id": requests["entity_id"].to_numpy(), **columns})
    return FeatureFrame(frame=frame, mode=mode, engine="pandas")


def score(frame: pd.DataFrame, policy: Policy) -> np.ndarray:
    """The frozen linear boundary, applied to a feature frame.

    Declared weights rather than a fitted model, so every published rate is a
    statement about the features rather than about a fit. A feature the model
    needs and the frame does not have is refused rather than imputed, because
    scoring a frame with an imputed column produces a decision that is a
    statement about the imputation.
    """
    missing = [name for name in policy.model.weights if name not in frame.columns]
    if missing:
        raise UnanswerableError(
            f"the frame is missing features the model reads: {missing}. Scoring it with "
            "those columns imputed would produce decisions that describe the imputation"
        )
    logit = np.full(len(frame), policy.model.intercept, dtype=float)
    for name, weight in policy.model.weights.items():
        column = frame[name].to_numpy(dtype=float)
        # A NaN feature means no history in that window, which the model treats as
        # a zero contribution rather than as a missing decision. That choice is
        # stated here because the alternative, refusing to decide, is what a real
        # serving path usually cannot do.
        logit = logit + weight * np.nan_to_num(column, nan=0.0)
    return 1.0 / (1.0 + np.exp(-logit))


def decide(frame: pd.DataFrame, policy: Policy) -> np.ndarray:
    return score(frame, policy) >= policy.model.threshold
