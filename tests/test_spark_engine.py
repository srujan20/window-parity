"""Cross engine tests. These need the spark extra and a JVM, and are marked.

Marked rather than skipped conditionally, so `make test` runs everything a lean
install can run and `make spark-test` runs these, and neither one silently does
less than it appears to. A conditional skip on an import is how a suite quietly
stops testing the thing it was written for.

Two of these tests carry the repository's central engine claim in opposite
directions, and both directions matter. Counting does not depend on summation
order, so two correct implementations of a count over the same interval must
agree exactly, and the first test asserts that with a zero tolerance. Floating
point addition is not associative, so two correct implementations of a sum need
not agree at all in the last bits, and the second test asserts that they *do*
differ, because a test that only checked they were close would pass on a build
where the Spark path had quietly stopped running.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from windowparity.checks import disagreements
from windowparity.config import EXACT_AGGREGATES
from windowparity.features import (
    MODE_OFFLINE,
    MODE_ONLINE_REPLAY,
    compute,
    feature_name,
)

REPO = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.spark


@pytest.fixture(scope="module")
def spark():
    from windowparity.engines.spark import session

    built = session()
    yield built
    built.stop()


@pytest.fixture
def both_engines(tiny_policy, late_log, spark):
    from windowparity.engines.spark import compute_spark

    return (
        compute(late_log, tiny_policy, MODE_OFFLINE),
        compute_spark(late_log, tiny_policy, MODE_OFFLINE, spark=spark),
    )


def _zero_tolerance(policy):
    return replace(policy, parity=replace(policy.parity, relative_tolerance=0.0))


def test_the_count_features_agree_exactly_across_engines(tiny_policy, both_engines):
    """The anchor. Counting is order independent, so exact is the right demand."""
    pandas_frame, spark_frame = both_engines
    masks = disagreements(pandas_frame.frame, spark_frame.frame, _zero_tolerance(tiny_policy))
    for aggregate in EXACT_AGGREGATES:
        for window in tiny_policy.windows:
            name = feature_name(aggregate, window)
            assert masks[name].sum() == 0, name


def test_the_maximum_also_agrees_exactly(tiny_policy, both_engines):
    """A maximum is a selection rather than an accumulation, so it is exact too."""
    pandas_frame, spark_frame = both_engines
    masks = disagreements(pandas_frame.frame, spark_frame.frame, _zero_tolerance(tiny_policy))
    for window in tiny_policy.windows:
        name = feature_name("max_amount", window)
        assert masks[name].sum() == 0, name


def test_the_float_sums_do_not_agree_exactly(tiny_policy, both_engines):
    """The finding, asserted in the direction that can actually fail.

    If this test ever passes trivially because the two frames are identical, the
    Spark path has stopped running and the exact tests above would still be green.
    """
    pandas_frame, spark_frame = both_engines
    masks = disagreements(pandas_frame.frame, spark_frame.frame, _zero_tolerance(tiny_policy))
    longest = max(tiny_policy.windows)
    name = feature_name("sum_amount", longest)
    assert masks[name].sum() > 0, (
        "pandas and Spark agreed to the last bit on a float sum over dozens of "
        "terms, which means the two sides are not being computed independently"
    )


def test_the_float_sums_agree_at_the_configured_tolerance(tiny_policy, both_engines):
    """And the same values are equal to any tolerance anyone would set."""
    pandas_frame, spark_frame = both_engines
    masks = disagreements(pandas_frame.frame, spark_frame.frame, tiny_policy)
    for name, mask in masks.items():
        assert mask.sum() == 0, name


def test_spark_reproduces_the_backfill_identity(tiny_policy, late_log, spark):
    """The impossibility is a property of the computation, not of the library.

    If it held only in pandas it would be an artefact of my implementation. It
    holds in Spark too, on the same log, for the same reason.
    """
    from windowparity.engines.spark import compute_spark

    offline = compute_spark(late_log, tiny_policy, MODE_OFFLINE, spark=spark)
    backfill = compute_spark(late_log, tiny_policy, "online_backfill", spark=spark)
    masks = disagreements(offline.frame, backfill.frame, _zero_tolerance(tiny_policy))
    assert all(mask.sum() == 0 for mask in masks.values())


def test_spark_sees_the_skew_the_backfill_cannot(tiny_policy, late_log, spark):
    from windowparity.engines.spark import compute_spark

    offline = compute_spark(late_log, tiny_policy, MODE_OFFLINE, spark=spark)
    replay = compute_spark(late_log, tiny_policy, MODE_ONLINE_REPLAY, spark=spark)
    masks = disagreements(offline.frame, replay.frame, tiny_policy)
    stacked = np.stack(list(masks.values()))
    assert stacked.any(axis=0).mean() > 0.0


def test_the_two_engines_agree_about_the_skew_they_report(tiny_policy, late_log, spark):
    """The comparison that would catch a translation bug in either direction.

    Each engine computes its own offline and replay frames and reports its own
    skew share. Those two shares are the same quantity computed twice, so they
    have to match, and a window bound written as inclusive on one side would show
    up here rather than in a number nobody checked.
    """
    from windowparity.engines.spark import compute_spark

    pandas_share = _skew_share(
        compute(late_log, tiny_policy, MODE_OFFLINE),
        compute(late_log, tiny_policy, MODE_ONLINE_REPLAY),
        tiny_policy,
    )
    spark_share = _skew_share(
        compute_spark(late_log, tiny_policy, MODE_OFFLINE, spark=spark),
        compute_spark(late_log, tiny_policy, MODE_ONLINE_REPLAY, spark=spark),
        tiny_policy,
    )
    assert pandas_share == pytest.approx(spark_share)


def _skew_share(left, right, policy) -> float:
    masks = disagreements(left.frame, right.frame, policy)
    return float(np.stack(list(masks.values())).any(axis=0).mean())


def test_the_engines_command_reports_both_columns(capsys):
    """The CLI path, which is the only caller of the exact against tolerant split."""
    from windowparity.cli import main

    code = main(
        [
            "engines",
            "--seed",
            "4",
            "--late-share",
            "0",
            "--policy",
            str(REPO / "configs" / "policy.yaml"),
        ]
    )
    printed = capsys.readouterr().out
    assert code in (0, 1)
    assert "pandas against spark" in printed
    assert "at tolerance" in printed
    assert "count_1" in printed


def test_the_engines_command_refuses_an_unknown_mode(capsys):
    from windowparity.engines.spark import compute_spark

    with pytest.raises(Exception, match="unknown mode"):
        compute_spark(None, None, "hopeful")
