# ADR-001: There are three computations of a windowed feature, not two

Status: accepted

## Context

A training and serving parity check compares the feature value a model was trained
on against the value it was served. Written that way it sounds like two things,
and every parity tool I have seen is built on that assumption.

For a windowed feature there are three, and conflating two of them is what makes
the usual check useless.

The **offline** value takes every event whose `event_time` falls inside the
window. It is correct about what happened.

The **online replay** value takes every event whose `event_time` falls inside the
window and whose `ingest_time` is at or before the request. It is correct about
what was knowable. This is the value serving actually used.

The **online backfill** value is what the online code produces when a parity test
runs it over the historical table. The online code is not wrong. It filters on
`event_time`, exactly as it does in production, and it has no way to know that
some of the rows in front of it had not arrived yet. So it returns the offline
value.

## Decision

The package computes all three explicitly, as a single function with a mode, and
the mode is the only thing that differs between them. Writing them as three
separate functions would have hidden the identity that matters:

```python
visible = (
    ingest_time <= request_time
    if mode == MODE_ONLINE_REPLAY
    else np.ones(event_time.shape, dtype=bool)
)
```

The backfill mode and the offline mode take the same branch. That is not a
shortcut. It is the claim, in one line, where a reader can check it.

`tests/test_features.py::test_the_backfill_computation_is_identical_to_the_offline_one`
asserts the two frames are equal with `check_exact=True`, on a log where lateness
is present and doing damage. If that assertion ever fails, the central claim of
this repository becomes false and the test is the only thing that would notice.

## Consequences

The measured consequence is the headline. Over 400 logs, the backfill row check
**detects 0.0 of** the material skew present, with a **false alarm rate of 0.0**,
while the replay check **catches 1.0 of them**. Those are not a strong check and a
weak one. One of them is a function of two frames that are equal by construction.

The same identity holds in Spark, which matters more than it looks. If it held
only in pandas it would be an artefact of my implementation;
`tests/test_spark_engine.py::test_spark_reproduces_the_backfill_identity` shows it
is a property of the computation.

## Alternatives rejected

**Compare against a stored snapshot of the online feature.** Some feature stores
log the served value, and comparing against that does detect the skew. It also
requires the store to have logged it, changes the question from "is my pipeline
correct" to "does my log match my log", and cannot be run on a pipeline that has
not shipped yet. The replay is available before deployment, which is when a parity
check is worth the most.

**Treat the backfill check as a useful weaker signal.** It is not weaker. Its
detection rate on this failure mode is zero rather than small, so calling it
partial protection would be a category error rather than a rounding.
