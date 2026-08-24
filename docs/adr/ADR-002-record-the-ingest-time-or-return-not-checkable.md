# ADR-002: A log with no ingest time gets exit 2, never exit 0

Status: accepted

## Context

The check that finds a lateness skew needs to know when each event arrived. Most
feature stores record when each event happened and nothing else, because
`event_time` is what the feature definition refers to and `ingest_time` looks like
plumbing.

So the common case is a team that can run the schema check, the distribution check
and the backfill row check, and cannot run the two that work. All three of the
available checks can pass while the serving path was reading a materially
different feature the whole time.

A tool that returns success in that situation has told its operator something
false. Not something incomplete: something false, because a zero exit code from a
parity check is read as "parity was checked and it holds".

## Decision

Three verdicts, and the third exists for exactly this case.

`parity-holds`, exit 0. Every check that could run did run, and none fired. This
requires an ingest time, because without one the strongest checks were skipped.

`skew-detected`, exit 1. At least one check fired.

`not-checkable`, exit 2. The checks that ran all passed, and the checks that would
have found a lateness skew could not run. Not a pass and not a failure.

The ordering rule is that evidence outranks silence. A check that fired is
evidence whatever else was skipped, so `skew-detected` beats `not-checkable`;
silence from a check that never ran is not evidence, so it cannot produce a pass.

## Consequences

Over 400 logs audited without an ingest time, the tool **returns not-checkable 1.0
of** the time and **passes 0.0 of them**. Every one of those logs had real skew and
every available check was silent on all of them.

This makes the tool harder to adopt, and that is the intended trade. A team
wanting a green tick has to add a column first. The recommendation the repository
ends on is therefore a change to a pipeline rather than a dashboard, which is a
worse product and a more honest one.

The cost of the column is measured rather than assumed: the replay pass takes
**0.98 times the offline pass**, so the extra computation is roughly the cost of a
pass the team already runs. And it does not have to be run on everything: a **0.25
sample of requests** fired on every log in the sweep, which is **100 requests
replayed** out of four hundred.

## Alternatives rejected

**Warn and exit 0.** A warning in a build log is read by nobody, and the exit code
is the only part of a CI step most people ever see. If the distinction is worth
making it has to be in the code.

**Infer arrival order from a partition or file timestamp.** Sometimes possible and
never trustworthy, because a backfill rewrites partitions and the inferred arrival
time then describes the backfill. An inferred ingest time would make the tool
answer confidently and wrongly, which is worse than declining.

**Exit 1 when the log has no ingest time.** This makes the tool refuse to be
adopted incrementally, and it conflates "I found a problem" with "I cannot look".
The composite action defaults exit 2 to a warning annotation so a team can watch
the verdict for a fortnight before blocking on it.
