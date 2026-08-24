"""The event log, with the two timestamps the whole repository is about.

Every event carries an `event_time`, when it happened, and an `ingest_time`, when
it became visible to a reader. Most feature stores record only the first, and that
omission is the reason the parity check in the next module cannot fail.

The generator is deterministic in its seed and offline by construction. Three
details in it are decisions rather than conveniences.

Lateness is applied to a share of events rather than to all of them, with an
exponential lag. A model where every event is a little late is a clock skew
problem and is uninteresting; the real shape is that most events arrive
immediately and a minority arrive hours later, because one upstream partition was
retried.

The lag is capped. An event that never arrives is data loss, which is a different
problem with a different fix, and letting a single unbounded draw turn a lateness
question into a loss question would make every rate here uninterpretable.

A lateness share of exactly zero is a supported and important configuration, not
an edge case. It is the anchor: with nothing late, the offline and online feature
values are identical to the last bit, so every disagreement a parity check reports
is a false alarm rather than an estimate of one.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Policy
from .errors import UnanswerableError

HOURS_PER_DAY = 24.0
# Amounts are drawn from a lognormal so the float aggregates have a heavy tail.
# A symmetric distribution would have made the mean aggregate agree across
# engines far more often than it does in practice, which would have flattered the
# cross engine comparison this repository is partly about.
AMOUNT_LOG_MEAN = 3.2
AMOUNT_LOG_SIGMA = 0.9


@dataclass(frozen=True)
class EventLog:
    """Events plus the request times the features are evaluated at.

    `frame` has one row per event with columns entity_id, event_time, ingest_time
    and amount, all times in hours since the start of the log. `requests` has one
    row per request with entity_id and request_time.

    `everything_on_time` is carried rather than recomputed because it is the
    property that makes a comparison exact, and a caller that has to derive it
    from the frame will eventually derive it wrongly.
    """

    frame: pd.DataFrame
    requests: pd.DataFrame
    everything_on_time: bool
    seed: int

    def __post_init__(self) -> None:
        if (self.frame["ingest_time"] < self.frame["event_time"]).any():
            raise UnanswerableError(
                "an event has an ingest time before its event time, which is a clock "
                "problem rather than lateness. Every rate in this tool assumes ingest "
                "time is at or after event time"
            )
        if self.frame.empty:
            raise UnanswerableError("an event log with no events has no features to compare")
        if self.requests.empty:
            raise UnanswerableError("no requests to evaluate features at")

    @property
    def late_events(self) -> int:
        return int((self.frame["ingest_time"] > self.frame["event_time"]).sum())

    @property
    def late_share(self) -> float:
        return self.late_events / len(self.frame)


def build_event_log(policy: Policy, seed: int, *, late_share: float | None = None) -> EventLog:
    """Generate an event log and the requests to evaluate features at.

    `late_share` overrides the policy so a caller can ask for the exact anchor,
    a log where nothing is late, without editing the policy file.
    """
    share = policy.lateness.late_share if late_share is None else late_share
    if not 0.0 <= share <= 1.0:
        raise UnanswerableError(f"late_share must lie in [0, 1], got {share}")

    rng = np.random.default_rng(seed)
    entities = policy.events.entities
    horizon_hours = policy.events.days * HOURS_PER_DAY

    # One Poisson draw per entity rather than a single global draw, so an entity
    # with no events at all is possible. Those entities are the ones where a
    # count feature is zero on both sides regardless of lateness, and excluding
    # them would quietly raise every disagreement rate.
    counts = rng.poisson(policy.events.rate_per_day * policy.events.days, size=entities)
    total = int(counts.sum())
    if total == 0:
        raise UnanswerableError("the generated log contains no events at all")

    entity_ids = np.repeat(np.arange(entities), counts)
    event_time = rng.uniform(0.0, horizon_hours, size=total)
    amount = rng.lognormal(AMOUNT_LOG_MEAN, AMOUNT_LOG_SIGMA, size=total)

    is_late = rng.random(size=total) < share
    lag = np.zeros(total)
    if is_late.any():
        drawn = rng.exponential(policy.lateness.mean_lag_hours, size=int(is_late.sum()))
        lag[is_late] = np.minimum(drawn, policy.lateness.max_lag_hours)
    ingest_time = event_time + lag

    frame = pd.DataFrame(
        {
            "entity_id": entity_ids.astype(np.int64),
            "event_time": event_time,
            "ingest_time": ingest_time,
            "amount": amount,
        }
    )
    # Sorted by event time and then by a stable secondary key. Summation order is
    # the thing the cross engine comparison is sensitive to, so leaving the order
    # to whatever the generator happened to produce would have made the engine
    # disagreement rate a property of the random draw.
    frame = frame.sort_values(["event_time", "entity_id"], kind="stable").reset_index(drop=True)

    requests = _draw_requests(policy, rng, entities, horizon_hours)
    return EventLog(
        frame=frame,
        requests=requests,
        everything_on_time=bool(share == 0.0 or not is_late.any()),
        seed=seed,
    )


def _draw_requests(
    policy: Policy, rng: np.random.Generator, entities: int, horizon_hours: float
) -> pd.DataFrame:
    """One request per entity, placed after the warm up period.

    The warm up exists so no request compares a full window against a partial
    one. Placing requests from hour zero is the natural way to write this and it
    reports the missing history as skew, which is a number that looks like a
    finding and is arithmetic.
    """
    earliest = policy.warm_up_days * HOURS_PER_DAY
    if earliest >= horizon_hours:
        raise UnanswerableError(
            f"the warm up period is {earliest} hours and the log is {horizon_hours} hours, "
            "so there is no time at which a full window of history exists"
        )
    request_time = rng.uniform(earliest, horizon_hours, size=entities)
    return (
        pd.DataFrame(
            {"entity_id": np.arange(entities, dtype=np.int64), "request_time": request_time}
        )
        .sort_values("entity_id", kind="stable")
        .reset_index(drop=True)
    )
