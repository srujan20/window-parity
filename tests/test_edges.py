"""The branches that only run when something is wrong, and the ones nobody calls.

A refusal that has never been executed is a refusal nobody has read the message
of, and the message is most of its value: it is what the person who tripped it
gets to work with. So each of these runs a guard and checks that the message names
the thing that went wrong, rather than only that an exception was raised.
"""

from __future__ import annotations

import copy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from windowparity.checks import CheckResult, _share, run_check
from windowparity.config import policy_from_mapping
from windowparity.errors import PolicyError, UnanswerableError, UsageError
from windowparity.events import EventLog, build_event_log
from windowparity.features import (
    MODE_OFFLINE,
    MODE_ONLINE_BACKFILL,
    FeatureFrame,
    _aggregate,
    compute,
)
from windowparity.rates import Rate
from windowparity.report import html_report

REPO = Path(__file__).resolve().parents[1]
POLICY_PATH = REPO / "configs" / "policy.yaml"


@pytest.fixture
def raw_policy():
    return yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))


def test_a_log_with_no_requests_is_refused(late_log):
    with pytest.raises(UnanswerableError, match="no requests"):
        replace(late_log, requests=late_log.requests.iloc[:0])


def test_the_late_share_of_a_log_is_a_share_of_its_events(late_log, punctual_log):
    assert 0.0 < late_log.late_share <= 1.0
    assert punctual_log.late_share == 0.0


def test_a_configuration_that_generates_no_events_is_refused(tiny_policy):
    """Not a hypothetical: a rate of zero events per day is a valid number."""
    barren = replace(tiny_policy, events=replace(tiny_policy.events, rate_per_day=0.0))
    with pytest.raises(UnanswerableError, match="no events at all"):
        build_event_log(barren, seed=1)


def test_a_warm_up_longer_than_the_log_is_refused(tiny_policy):
    """The policy loader catches this, so the generator is the second line."""
    impossible = replace(tiny_policy, windows=(tiny_policy.events.days + 5,))
    with pytest.raises(UnanswerableError, match="full window of history"):
        build_event_log(impossible, seed=1)


def test_an_unknown_feature_frame_mode_is_refused(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame
    with pytest.raises(UsageError, match="unknown mode"):
        FeatureFrame(frame=frame, mode="hopeful", engine="pandas")


def test_a_feature_frame_without_entity_id_is_refused(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE).frame.drop(columns=["entity_id"])
    with pytest.raises(UnanswerableError, match="carry entity_id"):
        FeatureFrame(frame=frame, mode=MODE_OFFLINE, engine="pandas")


def test_the_feature_list_excludes_the_key(tiny_policy, late_log):
    frame = compute(late_log, tiny_policy, MODE_OFFLINE)
    assert "entity_id" not in frame.features
    assert len(frame.features) == len(tiny_policy.windows) * len(tiny_policy.aggregates)


def test_an_unknown_aggregate_is_refused():
    with pytest.raises(UsageError, match="unknown aggregate"):
        _aggregate("median_amount", np.array([1.0, 2.0]))


def test_the_share_of_an_empty_family_is_zero():
    assert _share({}) == 0.0


def test_a_feature_that_is_missing_on_both_sides_gives_a_neutral_p_value(tiny_policy, late_log):
    """A column of NaN on both sides has no distribution to compare.

    Reported as a p value of one rather than skipped, because skipping would
    silently shrink the family the multiplicity correction is applied over.
    """
    offline = compute(late_log, tiny_policy, MODE_OFFLINE)
    blank = offline.frame.copy()
    column = next(name for name in blank.columns if name.startswith("mean_amount"))
    blank[column] = np.nan
    left = replace(offline, frame=blank)
    right = replace(offline, frame=blank.copy(), mode=MODE_ONLINE_BACKFILL)
    result = run_check("distribution", left, right, tiny_policy)
    assert result.detail["corrected_p"][column] == 1.0


def test_a_check_result_serialises_a_non_finite_statistic_as_null():
    result = CheckResult(
        name="synthetic",
        fired=False,
        statistic=float("nan"),
        threshold=0.0,
        reads="nothing",
        detail={},
    )
    assert result.as_dict()["statistic"] is None


def test_a_rate_serialises_its_interval(tmp_path):
    payload = Rate(successes=3, trials=50).as_dict()
    assert payload["trials"] == 50
    assert payload["low"] < payload["value"] < payload["high"]
    assert payload["measured_zero"] is False


def test_a_rate_with_no_trials_serialises_its_bounds_as_null():
    payload = Rate(successes=0, trials=0).as_dict()
    assert payload["low"] is None
    assert payload["high"] is None


def test_the_resolution_floor_is_one_over_the_replications(shipped_policy):
    assert shipped_policy.resolution_floor == 1.0 / shipped_policy.reporting.replications


def test_an_integer_where_a_float_is_expected_is_accepted(raw_policy):
    """YAML writes 6 rather than 6.0 and a policy should not care."""
    relaxed = copy.deepcopy(raw_policy)
    relaxed["lateness"]["mean_lag_hours"] = 6
    assert policy_from_mapping(relaxed).lateness.mean_lag_hours == 6.0


def test_a_string_where_a_number_is_expected_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["events"]["entities"] = "four hundred"
    with pytest.raises(PolicyError, match="must be int"):
        policy_from_mapping(broken)


def test_a_zero_length_window_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["windows"]["days"] = [0, 7]
    with pytest.raises(PolicyError, match="positive integers"):
        policy_from_mapping(broken)


def test_a_replication_count_below_one_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["reporting"]["replications"] = 0
    with pytest.raises(PolicyError, match="at least 1"):
        policy_from_mapping(broken)


def test_the_html_report_renders_the_skipped_rows(tiny_policy, late_log):
    """The not-checkable report is the one with a row for a check that never ran."""
    from windowparity.audit import audit

    result = audit(late_log, tiny_policy, has_ingest_time=False)
    markup = html_report(result, tiny_policy)
    assert "skipped" in markup
    assert "no ingest time" in markup


def test_the_module_entry_point_runs(tmp_path):
    """`python -m windowparity` has to work, and nothing else executes that file."""
    completed = subprocess.run(
        [sys.executable, "-m", "windowparity", "plan", "--policy", str(POLICY_PATH)],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    assert completed.returncode == 0
    assert "features" in completed.stdout


def test_an_event_log_built_by_hand_round_trips(tiny_policy):
    """The type is constructible without the generator, which a caller will need."""
    events = pd.DataFrame(
        {
            "entity_id": [0, 0],
            "event_time": [10.0, 20.0],
            "ingest_time": [10.0, 25.0],
            "amount": [1.0, 2.0],
        }
    )
    requests = pd.DataFrame({"entity_id": [0], "request_time": [30.0]})
    log = EventLog(frame=events, requests=requests, everything_on_time=False, seed=0)
    assert log.late_events == 1
    assert log.late_share == 0.5
