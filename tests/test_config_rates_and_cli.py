"""The policy refusals, the rate type, and the exit codes the CLI returns.

The policy tests are the ones worth reading. Each refusal in `config.py` exists
because the configuration it rejects produces a number that looks like a finding,
and a test that only checked the happy path would let any of them back in.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from windowparity.cli import main
from windowparity.config import (
    EXACT_AGGREGATES,
    load_policy,
    policy_from_mapping,
)
from windowparity.errors import PolicyError
from windowparity.rates import Rate

REPO = Path(__file__).resolve().parents[1]
POLICY_PATH = REPO / "configs" / "policy.yaml"


@pytest.fixture
def raw_policy():
    return yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))


def test_the_shipped_policy_loads(shipped_policy):
    assert shipped_policy.events.entities > 0
    assert shipped_policy.longest_window == max(shipped_policy.windows)
    assert shipped_policy.warm_up_days == shipped_policy.longest_window


def test_a_window_longer_than_the_log_is_refused(raw_policy):
    """The refusal that stops arithmetic being reported as skew."""
    broken = copy.deepcopy(raw_policy)
    broken["windows"]["days"] = [broken["events"]["days"] + 10]
    with pytest.raises(PolicyError, match="full window"):
        policy_from_mapping(broken)


def test_an_unknown_aggregate_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["features"]["aggregates"] = ["count", "median_amount"]
    with pytest.raises(PolicyError, match="unknown aggregates"):
        policy_from_mapping(broken)


def test_a_lateness_share_outside_zero_and_one_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["lateness"]["late_share"] = 1.4
    with pytest.raises(PolicyError, match="late_share"):
        policy_from_mapping(broken)


def test_a_negative_tolerance_is_refused(raw_policy):
    broken = copy.deepcopy(raw_policy)
    broken["parity"]["relative_tolerance"] = -1.0
    with pytest.raises(PolicyError, match="tolerance"):
        policy_from_mapping(broken)


def test_a_missing_section_is_named_in_the_message(raw_policy):
    broken = copy.deepcopy(raw_policy)
    del broken["model"]
    with pytest.raises(PolicyError, match="model"):
        policy_from_mapping(broken)


def test_a_missing_policy_file_is_refused(tmp_path):
    with pytest.raises(PolicyError, match="not found"):
        load_policy(tmp_path / "nowhere.yaml")


def test_a_policy_that_is_not_a_mapping_is_refused(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text("- a list\n- not a mapping\n", encoding="utf-8")
    with pytest.raises(PolicyError, match="mapping"):
        load_policy(path)


def test_malformed_yaml_is_refused(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text("parity: [unclosed\n", encoding="utf-8")
    with pytest.raises(PolicyError, match="not valid YAML"):
        load_policy(path)


def test_count_is_the_declared_exact_aggregate():
    """The anchor is named in one place and the engine comparison reads it there."""
    assert EXACT_AGGREGATES == ("count",)


def test_a_rate_carries_its_denominator_and_its_interval():
    rate = Rate(successes=5, trials=100)
    low, high = rate.interval()
    assert low < rate.value < high
    assert rate.floor == pytest.approx(0.01)
    assert "over 100" in rate.render()


def test_a_measured_zero_reports_a_floor_rather_than_zero():
    rate = Rate(successes=0, trials=400)
    assert rate.is_measured_zero
    assert rate.value == 0.0
    assert "below 0.0025" in rate.render()
    low, high = rate.interval()
    assert low == 0.0
    assert high > 0.0


def test_an_interval_excludes_only_what_it_rules_out():
    """The method that stops a point estimate becoming a finding.

    The numbers here were computed rather than remembered, and the first version
    of this test asserted the opposite of what the arithmetic says. 8 in 100 is a
    measured rate over half again the nominal level whose interval still contains
    it, so the observation is not yet evidence. The same rate over 3000 trials is.
    The distinction is the entire reason this type exists, and getting it wrong in
    the test that guards it would have been a fitting way to lose it.
    """
    small = Rate(successes=8, trials=100)
    assert small.value > 0.05
    assert not small.excludes(0.05), "at 100 trials this observation rules nothing out"
    large = Rate(successes=240, trials=3000)
    assert large.value == small.value
    assert large.excludes(0.05), "the same rate over 3000 trials does rule it out"


def test_a_rate_with_no_trials_is_not_a_rate():
    empty = Rate(successes=0, trials=0)
    assert empty.render() == "no trials"
    assert not empty.excludes(0.5)


def test_impossible_rates_are_refused():
    with pytest.raises(ValueError, match="successes out of"):
        Rate(successes=5, trials=2)
    with pytest.raises(ValueError, match="negative"):
        Rate(successes=-1, trials=2)


def test_the_plan_command_lists_the_engines(capsys):
    assert main(["plan", "--policy", str(POLICY_PATH)]) == 0
    printed = capsys.readouterr().out
    assert "pandas" in printed
    assert "spark" in printed


def test_the_audit_command_returns_one_on_a_skewed_log(capsys):
    code = main(["audit", "--seed", "11", "--policy", str(POLICY_PATH)])
    printed = capsys.readouterr().out
    assert code == 1
    assert "row_backfill" in printed


def test_the_audit_command_returns_zero_when_nothing_is_late(capsys):
    code = main(["audit", "--seed", "11", "--late-share", "0", "--policy", str(POLICY_PATH)])
    capsys.readouterr()
    assert code == 0


def test_the_audit_command_returns_two_without_an_ingest_time(capsys):
    code = main(["audit", "--seed", "11", "--no-ingest-time", "--policy", str(POLICY_PATH)])
    printed = capsys.readouterr().out
    assert code == 2
    assert "skipped" in printed


def test_a_bad_policy_path_exits_four(capsys):
    code = main(["audit", "--policy", "/nowhere/policy.yaml"])
    assert code == 4
    assert "usage:" in capsys.readouterr().err


def test_an_impossible_lateness_exits_three(capsys):
    code = main(["audit", "--late-share", "3", "--policy", str(POLICY_PATH)])
    assert code == 3
    assert "cannot answer:" in capsys.readouterr().err


def test_the_reports_round_trip_to_disk(tmp_path, capsys):
    html_path = tmp_path / "report.html"
    json_path = tmp_path / "report.json"
    code = main(
        [
            "audit",
            "--seed",
            "3",
            "--policy",
            str(POLICY_PATH),
            "--html",
            str(html_path),
            "--json",
            str(json_path),
        ]
    )
    capsys.readouterr()
    assert code in (0, 1, 2)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["verdict"] in {"parity-holds", "skew-detected", "not-checkable"}
    assert payload["exit_code"] == code
    markup = html_path.read_text(encoding="utf-8")
    assert 'id="checks"' in markup
    assert 'id="truth"' in markup
