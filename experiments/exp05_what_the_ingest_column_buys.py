"""If recording an ingest time is the fix, what does a partial fix buy?

The recommendation this repository ends on is a column: record when each event
arrived, not only when it happened, and replay features as of the request. That is
a change to a pipeline, and the first question anybody sensible asks is whether
they have to do it for everything.

So this sweeps the share of requests replayed. Sampling a share s of requests and
replaying only those is cheaper in proportion, and the question is what detection
it leaves. The answer has a shape worth knowing: detection at the audit level does
not fall linearly with the sample, because an audit fires when the *share* of
sampled requests that disagree clears a threshold, and a fair sample of a skewed
population is still skewed. What falls with the sample is the precision of the
estimate, not its centre, and below a certain size the estimate is too noisy to
clear a threshold reliably.

What this does not answer, and a first draft of this docstring claimed it did:
how far back an ingest time has to go. A team starting to record one today has
none for its history, and that is a real question with a different experiment
behind it. The sentence is removed rather than left as a promise the code does
not keep.

Usage:
    python experiments/exp05_what_the_ingest_column_buys.py [--replications N]
"""

from __future__ import annotations

import argparse

import numpy as np
from _shared import banner, policy, rate_dict, write

from windowparity.checks import disagreements
from windowparity.events import build_event_log
from windowparity.features import MODE_OFFLINE, MODE_ONLINE_REPLAY, compute

NAME = "exp05-what-the-ingest-column-buys"
SAMPLES = (0.01, 0.05, 0.10, 0.25, 0.50, 1.00)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replications", type=int, default=60)
    args = parser.parse_args(argv)

    settings = policy()
    banner(f"sweeping {len(SAMPLES)} replay sample sizes over {args.replications} logs")

    fired = dict.fromkeys(SAMPLES, 0)
    estimates: dict[float, list[float]] = {sample: [] for sample in SAMPLES}
    material = 0
    truths: list[float] = []

    for index in range(args.replications):
        rng = np.random.default_rng(7000 + index)
        log = build_event_log(settings, seed=7000 + index)
        offline = compute(log, settings, MODE_OFFLINE).frame
        replay = compute(log, settings, MODE_ONLINE_REPLAY).frame
        masks = disagreements(offline, replay, settings)
        per_row = np.stack(list(masks.values())).any(axis=0)
        truth = float(per_row.mean())
        truths.append(truth)
        if truth > settings.parity.max_disagreement_share:
            material += 1

        rows = per_row.size
        for sample in SAMPLES:
            size = max(1, int(round(sample * rows)))
            chosen = rng.choice(rows, size=size, replace=False)
            estimate = float(per_row[chosen].mean())
            estimates[sample].append(estimate)
            if estimate > settings.parity.max_disagreement_share:
                fired[sample] += 1

    payload = {
        "replications": args.replications,
        "samples": list(SAMPLES),
        "requests_per_log": settings.events.entities,
        "material_logs": material,
        "true_skew_share": {
            "median": float(np.median(truths)),
            "min": float(min(truths)),
            "max": float(max(truths)),
        },
        "fired_by_sample": {
            str(sample): rate_dict(fired[sample], args.replications) for sample in SAMPLES
        },
        "estimate_by_sample": {
            str(sample): {
                "median": float(np.median(estimates[sample])),
                "sd": float(np.std(estimates[sample])),
                "min": float(min(estimates[sample])),
                "max": float(max(estimates[sample])),
            }
            for sample in SAMPLES
        },
        "threshold": settings.parity.max_disagreement_share,
        "smallest_sample_that_always_fires": _smallest_reliable(fired, SAMPLES, args.replications),
    }
    write(NAME, payload)

    print()
    print(f"  {'sample':>8}{'requests':>10}{'fires':>9}{'median est':>13}{'sd of est':>12}")
    for sample in SAMPLES:
        size = max(1, int(round(sample * settings.events.entities)))
        row = payload["estimate_by_sample"][str(sample)]
        print(
            f"  {sample:>8.2f}{size:>10}{payload['fired_by_sample'][str(sample)]['value']:>9.4f}"
            f"{row['median']:>13.4f}{row['sd']:>12.4f}"
        )
    print()
    print(f"  the true skew share has a median of {payload['true_skew_share']['median']:.4f}")
    print(f"  the audit threshold is {settings.parity.max_disagreement_share}")
    smallest = payload["smallest_sample_that_always_fires"]
    print(
        "  smallest sample that fired on every log: "
        + ("none of those swept" if smallest is None else f"{smallest:.2f}")
    )
    return 0


def _smallest_reliable(fired: dict, samples: tuple[float, ...], replications: int) -> float | None:
    for sample in sorted(samples):
        if fired[sample] == replications:
            return float(sample)
    return None


if __name__ == "__main__":
    raise SystemExit(main())
