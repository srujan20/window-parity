"""Shared plumbing for the five experiments.

Every experiment writes one JSON file into docs/experiments/ and prints a short
summary. Nothing here computes a published figure; `tools/collect_metrics.py`
reads these files and derives the numbers the documents quote, so a figure has
exactly one source and the documents cannot drift from it.

The corpus cache is here rather than in the package because it is a property of
running experiments repeatedly, not of auditing a log. Building four hundred
entities of history is a second or two, and the sweeps do it thousands of times.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs" / "experiments"
sys.path.insert(0, str(REPO / "src"))

from windowparity.config import load_policy  # noqa: E402

POLICY_PATH = REPO / "configs" / "policy.yaml"


def policy():
    return load_policy(POLICY_PATH)


def write(name: str, payload: dict) -> Path:
    DOCS.mkdir(parents=True, exist_ok=True)
    destination = DOCS / f"{name}.json"
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {destination.relative_to(REPO)}")
    return destination


def rate_dict(successes: int, trials: int) -> dict:
    from windowparity.rates import Rate

    return Rate(successes=successes, trials=trials).as_dict()


def banner(title: str) -> None:
    print(title)
    print("-" * len(title))
