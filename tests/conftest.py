"""Fixtures shared across the suite.

`tiny_policy` is small on purpose. Most of the properties asserted here are
invariants rather than values, and an invariant that holds on four hundred
entities holds on forty, while the suite runs in seconds rather than minutes.
The shipped policy is used only where the assertion is about the shipped
configuration.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from windowparity.config import load_policy
from windowparity.events import build_event_log

REPO = Path(__file__).resolve().parents[1]
POLICY_PATH = REPO / "configs" / "policy.yaml"


@pytest.fixture(scope="session")
def shipped_policy():
    return load_policy(POLICY_PATH)


@pytest.fixture
def tiny_policy(shipped_policy):
    return replace(
        shipped_policy,
        events=replace(shipped_policy.events, entities=40, days=45),
        reporting=replace(shipped_policy.reporting, replications=20),
    )


@pytest.fixture
def rng():
    return np.random.default_rng(20260824)


@pytest.fixture
def late_log(tiny_policy):
    return build_event_log(tiny_policy, seed=7)


@pytest.fixture
def punctual_log(tiny_policy):
    """The anchor: a log where nothing is late.

    Every comparison on this log has an exactly known answer, which is what makes
    a false alarm here a false alarm rather than an estimate of one.
    """
    return build_event_log(tiny_policy, seed=7, late_share=0.0)
