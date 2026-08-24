"""The five checks, the three verdicts, and the refusals that keep a number honest.

Two groups of test here are doing different jobs. The first group pins the
detection behaviour: what each check reports on a log where the answer is known.
The second group pins the refusals, which matter more than they look. A parity
number computed over two frames that were not aligned is not a wrong number, it
is a number about nothing, and it does not announce itself.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from windowparity.audit import (
    BACKFILL_CHECKS,
    REPLAY_CHECKS,
    Verdict,
    audit,
    check_names,
    decide_verdict,
    measure_truth,
)
from windowparity.checks import CHECKS, disagreements, holm, run_check
from windowparity.errors import UnanswerableError, UsageError
from windowparity.events import build_event_log
from windowparity.features import (
    MODE_OFFLINE,
    MODE_ONLINE_BACKFILL,
    MODE_ONLINE_REPLAY,
    compute,
)


@pytest.fixture
def frames(tiny_policy, late_log):
    return {
        MODE_OFFLINE: compute(late_log, tiny_policy, MODE_OFFLINE),
        MODE_ONLINE_BACKFILL: compute(late_log, tiny_policy, MODE_ONLINE_BACKFILL),
        MODE_ONLINE_REPLAY: compute(late_log, tiny_policy, MODE_ONLINE_REPLAY),
    }


def test_the_backfill_check_reports_exactly_zero_on_a_skewed_log(tiny_policy, frames, late_log):
    """The headline, as a test.

    The log has real skew, the replay check finds it, and the backfill check
    reports exactly zero. Not a small number that rounds to zero. Zero.
    """
    backfill = run_check(
        "row_backfill", frames[MODE_OFFLINE], frames[MODE_ONLINE_BACKFILL], tiny_policy
    )
    replay = run_check("row_replay", frames[MODE_OFFLINE], frames[MODE_ONLINE_REPLAY], tiny_policy)
    assert late_log.late_events > 0
    assert replay.statistic > 0.0
    assert backfill.statistic == 0.0
    assert backfill.fired is False


def test_every_check_is_silent_when_nothing_is_late(tiny_policy, punctual_log):
    result = audit(punctual_log, tiny_policy)
    assert result.verdict is Verdict.HOLDS
    assert result.fired == ()
    assert result.truth.skew_share == 0.0
    assert result.truth.decision_flips == 0.0


def test_no_ingest_time_means_not_checkable_rather_than_a_pass(tiny_policy, late_log):
    """The product decision. A store with no ingest time cannot return success."""
    result = audit(late_log, tiny_policy, has_ingest_time=False)
    assert result.verdict is Verdict.NOT_CHECKABLE
    assert result.verdict.exit_code == 2
    assert set(result.skipped) == set(REPLAY_CHECKS)
    assert set(result.checks) == set(BACKFILL_CHECKS)


def test_a_firing_check_beats_a_skipped_one(tiny_policy, frames):
    """Ordering: evidence outranks silence, whatever else was skipped."""
    fired = run_check("row_replay", frames[MODE_OFFLINE], frames[MODE_ONLINE_REPLAY], tiny_policy)
    assert decide_verdict({"row_replay": fired}, ("decision",)) is Verdict.SKEW
    silent = run_check(
        "row_backfill", frames[MODE_OFFLINE], frames[MODE_ONLINE_BACKFILL], tiny_policy
    )
    assert decide_verdict({"row_backfill": silent}, ("decision",)) is Verdict.NOT_CHECKABLE
    assert decide_verdict({"row_backfill": silent}, ()) is Verdict.HOLDS


def test_the_schema_check_notices_a_dtype_change(tiny_policy, frames):
    left = frames[MODE_OFFLINE]
    altered = frames[MODE_ONLINE_BACKFILL].frame.copy()
    column = next(name for name in altered.columns if name != "entity_id")
    altered[column] = altered[column].astype("float32")
    right = replace(frames[MODE_ONLINE_BACKFILL], frame=altered)
    result = run_check("schema", left, right, tiny_policy)
    assert result.fired is True
    assert column in result.detail["mismatches"]


def test_two_missing_values_agree_and_a_missing_against_a_number_does_not(tiny_policy, frames):
    left = frames[MODE_OFFLINE].frame.copy()
    right = left.copy()
    column = next(name for name in left.columns if name.startswith("mean_amount"))
    left.loc[0, column] = np.nan
    right.loc[0, column] = np.nan
    assert not disagreements(left, right, tiny_policy)[column][0]
    right.loc[0, column] = 1.0
    assert disagreements(left, right, tiny_policy)[column][0]


def test_a_zero_tolerance_means_exact_rather_than_nearly_exact(tiny_policy, frames):
    """Pins the fix for a comparison that could not fail the way it was asked to.

    The first version applied an absolute floor of 1e-12 whatever the configured
    relative tolerance, so a request for exact equality became a request for
    agreement to within a millionth of a millionth. Two float sums differing in
    their last bits passed, and the cross engine experiment duly reported that
    they agreed exactly. They do not.
    """
    left = frames[MODE_OFFLINE].frame.copy()
    right = left.copy()
    column = next(name for name in left.columns if name.startswith("sum_amount"))
    value = float(left.loc[0, column])
    right.loc[0, column] = np.nextafter(value, np.inf)

    exact = replace(tiny_policy, parity=replace(tiny_policy.parity, relative_tolerance=0.0))
    assert disagreements(left, right, exact)[column][0], "one ulp apart is not identical"
    assert not disagreements(left, right, tiny_policy)[column][0], "and it is within tolerance"


def test_a_comparison_across_different_entities_is_refused(tiny_policy, frames):
    left = frames[MODE_OFFLINE].frame
    shuffled = left.iloc[::-1].reset_index(drop=True)
    with pytest.raises(UnanswerableError, match="ordered by different entity ids"):
        disagreements(left, shuffled, tiny_policy)


def test_a_comparison_of_different_lengths_is_refused(tiny_policy, frames):
    left = frames[MODE_OFFLINE].frame
    with pytest.raises(UnanswerableError, match="rows"):
        disagreements(left, left.iloc[:-1], tiny_policy)


def test_a_comparison_of_different_columns_is_refused(tiny_policy, frames):
    left = frames[MODE_OFFLINE].frame
    with pytest.raises(UnanswerableError, match="different columns"):
        disagreements(left, left.drop(columns=[left.columns[-1]]), tiny_policy)


def test_holm_is_monotone_and_never_reduces_a_p_value():
    raw = {"a": 0.001, "b": 0.02, "c": 0.4, "d": 0.9}
    corrected = holm(raw)
    assert list(corrected) == list(raw)
    for name, value in raw.items():
        assert corrected[name] >= value
    ordered = sorted(raw, key=lambda name: raw[name])
    values = [corrected[name] for name in ordered]
    assert values == sorted(values)


def test_holm_on_an_empty_family_is_empty():
    assert holm({}) == {}


def test_the_decision_check_splits_the_direction_of_each_flip(tiny_policy, frames):
    result = run_check("decision", frames[MODE_OFFLINE], frames[MODE_ONLINE_REPLAY], tiny_policy)
    detail = result.detail
    assert detail["to_action"] + detail["from_action"] == detail["flipped"]


def test_a_measured_truth_of_zero_is_marked_as_such(tiny_policy, punctual_log):
    offline = compute(punctual_log, tiny_policy, MODE_OFFLINE)
    replay = compute(punctual_log, tiny_policy, MODE_ONLINE_REPLAY)
    truth = measure_truth(offline, replay, tiny_policy)
    assert truth.everything_on_time is True
    assert truth.material is False


def test_an_unknown_check_is_refused(tiny_policy, frames):
    with pytest.raises(UsageError, match="unknown check"):
        run_check("vibes", frames[MODE_OFFLINE], frames[MODE_ONLINE_REPLAY], tiny_policy)


def test_check_names_matches_the_registry():
    assert set(check_names()) == set(CHECKS)
    assert set(BACKFILL_CHECKS) | set(REPLAY_CHECKS) == set(CHECKS)


def test_an_empty_log_is_refused_at_construction(late_log):
    """The refusal lives in the type, not in the audit, and the test says where.

    An earlier version of this test called `audit` on an empty log and passed,
    which read as though the audit did the checking. It does not: `EventLog`
    refuses one before an audit can be asked for it, so the guard that used to sit
    in `audit` could never fire and has been removed rather than left as
    decoration.
    """
    with pytest.raises(UnanswerableError, match="no events"):
        replace(late_log, frame=late_log.frame.iloc[:0])


def test_a_log_whose_ingest_precedes_its_event_is_refused(late_log):
    broken = late_log.frame.copy()
    broken.loc[0, "ingest_time"] = broken.loc[0, "event_time"] - 1.0
    with pytest.raises(UnanswerableError, match="clock"):
        replace(late_log, frame=broken)


def test_two_audits_of_the_same_seed_agree_column_for_column(tiny_policy):
    """Determinism, compared through the serialised form.

    Compared as dictionaries rather than as objects because a non finite float
    compares unequal to itself, so two byte identical runs can fail a naive
    equality check. The serialiser turns those into null, which is the whole
    reason it exists.
    """
    first = audit(build_event_log(tiny_policy, seed=5), tiny_policy).as_dict()
    second = audit(build_event_log(tiny_policy, seed=5), tiny_policy).as_dict()
    assert first == second
