"""The feature computations, and the identity the whole repository rests on.

The first test in this file is the most valuable one here, and it is worth saying
why. It does not assert a value someone typed. It asserts that two computations
which the repository claims are identical actually are, byte for byte, on a log
where lateness is present and doing damage. If that identity ever breaks, the
central claim, that a backfill parity check cannot see a lateness skew, becomes
false, and this test is the only thing that would notice.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from windowparity.errors import UnanswerableError, UsageError
from windowparity.events import HOURS_PER_DAY, build_event_log
from windowparity.features import (
    MODE_OFFLINE,
    MODE_ONLINE_BACKFILL,
    MODE_ONLINE_REPLAY,
    compute,
    decide,
    feature_name,
    feature_names,
    score,
)


def test_the_backfill_computation_is_identical_to_the_offline_one(tiny_policy, late_log):
    """The impossibility, as an assertion rather than an argument.

    The online code path filters on event time, exactly as it does in
    production. Run over the historical table it has every event in front of it,
    including the ones that had not arrived at request time, so it returns the
    offline value. Not close to it. The same value.
    """
    offline = compute(late_log, tiny_policy, MODE_OFFLINE)
    backfill = compute(late_log, tiny_policy, MODE_ONLINE_BACKFILL)
    assert late_log.late_events > 0, "this assertion is vacuous on a log with nothing late"
    pd.testing.assert_frame_equal(offline.frame, backfill.frame, check_exact=True)


def test_nothing_late_makes_the_replay_identical_too(tiny_policy, punctual_log):
    """The exact anchor. With no lateness there is nothing for any check to find."""
    offline = compute(punctual_log, tiny_policy, MODE_OFFLINE)
    replay = compute(punctual_log, tiny_policy, MODE_ONLINE_REPLAY)
    assert punctual_log.late_events == 0
    pd.testing.assert_frame_equal(offline.frame, replay.frame, check_exact=True)


def test_lateness_makes_the_replay_differ(tiny_policy, late_log):
    offline = compute(late_log, tiny_policy, MODE_OFFLINE)
    replay = compute(late_log, tiny_policy, MODE_ONLINE_REPLAY)
    assert not offline.frame.equals(replay.frame)


def test_the_replay_never_sees_more_than_the_offline_value(tiny_policy, late_log):
    """A monotonicity that has to hold, and would catch a filter written backwards.

    The online side reads a subset of the events the offline side reads, so every
    count and every sum must be less than or equal. A mean or a maximum need not
    be, since removing an event can raise a mean, so those are excluded rather
    than fudged.
    """
    offline = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    replay = compute(late_log, tiny_policy, MODE_ONLINE_REPLAY).frame
    for window in tiny_policy.windows:
        for aggregate in ("count", "sum_amount"):
            name = feature_name(aggregate, window)
            a = np.nan_to_num(offline[name].to_numpy(), nan=0.0)
            b = np.nan_to_num(replay[name].to_numpy(), nan=0.0)
            assert np.all(b <= a + 1e-9), name


def test_a_longer_window_never_holds_fewer_events(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    ordered = sorted(tiny_policy.windows)
    for shorter, longer in zip(ordered, ordered[1:], strict=False):
        a = frame[feature_name("count", shorter)].to_numpy()
        b = frame[feature_name("count", longer)].to_numpy()
        assert np.all(b >= a)


def test_an_empty_window_gives_a_count_of_zero_and_an_undefined_mean(tiny_policy, late_log):
    """Zero and undefined are different statements and the code keeps them apart."""
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    shortest = min(tiny_policy.windows)
    empty = frame[feature_name("count", shortest)].to_numpy() == 0
    if not empty.any():
        pytest.skip("no entity had an empty window in this draw")
    means = frame[feature_name("mean_amount", shortest)].to_numpy()
    assert np.all(np.isnan(means[empty]))


def test_the_window_bound_is_half_open(tiny_policy):
    """An event exactly one window old is outside, and one at the request is inside.

    Written as a hand built log rather than a generated one, because a boundary
    convention is exactly the kind of thing a generated draw will not exercise
    and a reader cannot check by eye.
    """
    window = min(tiny_policy.windows)
    span = window * HOURS_PER_DAY
    request = 1000.0
    events = pd.DataFrame(
        {
            "entity_id": [0, 0, 0],
            "event_time": [request - span, request - span + 1e-6, request],
            "ingest_time": [request - span, request - span + 1e-6, request],
            "amount": [1.0, 2.0, 3.0],
        }
    )
    requests = pd.DataFrame({"entity_id": [0], "request_time": [request]})
    from windowparity.events import EventLog

    log = EventLog(frame=events, requests=requests, everything_on_time=True, seed=0)
    frame = compute(log, tiny_policy, MODE_OFFLINE).frame
    assert frame[feature_name("count", window)].iloc[0] == 2.0


def test_feature_names_cover_every_window_and_aggregate(tiny_policy):
    names = feature_names(tiny_policy)
    assert len(names) == len(tiny_policy.windows) * len(tiny_policy.aggregates)
    assert len(set(names)) == len(names)


def test_an_unknown_mode_is_refused(tiny_policy, late_log):
    with pytest.raises(UsageError, match="unknown mode"):
        compute(late_log, tiny_policy, "wishful")


def test_scoring_refuses_a_frame_missing_a_feature_the_model_reads(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    dropped = frame.drop(columns=[next(iter(tiny_policy.model.weights))])
    with pytest.raises(UnanswerableError, match="missing features the model reads"):
        score(dropped, tiny_policy)


def test_a_decision_is_the_score_against_the_threshold(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    probabilities = score(frame, tiny_policy)
    assert np.all((probabilities >= 0.0) & (probabilities <= 1.0))
    assert np.array_equal(decide(frame, tiny_policy), probabilities >= tiny_policy.model.threshold)


def test_the_same_seed_gives_the_same_features(tiny_policy):
    first = compute(build_event_log(tiny_policy, seed=3), tiny_policy, MODE_OFFLINE)
    second = compute(build_event_log(tiny_policy, seed=3), tiny_policy, MODE_OFFLINE)
    pd.testing.assert_frame_equal(first.frame, second.frame, check_exact=True)
