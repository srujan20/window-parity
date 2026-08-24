# ADR-004: No request is placed before a full window of history exists

Status: accepted

## Context

The natural way to write the corpus generator is to place requests uniformly over
the whole log. It runs, it produces numbers, and the numbers look like a finding.

They are arithmetic. A request placed on day two of the log, evaluating a thirty
day window, is comparing a window that contains two days of history against a
window that contains two days of history. Both sides agree, so it dilutes the
skew rate. Worse, near the boundary the offline and replay windows can contain
different fractions of a partially populated window, and the difference is about
how much history exists rather than about when it arrived.

Either way the number moves for a reason that has nothing to do with lateness, and
nothing in the output says so.

## Decision

The policy declares a warm up period equal to the longest configured window, and
no request is drawn inside it. The generator refuses rather than truncating:

```python
if events.days <= max(windows):
    raise PolicyError(
        f"events.days is {events.days} and the longest window is {max(windows)} days. "
        "A request placed before a full window of history exists compares a full window "
        "against a partial one, which is arithmetic rather than skew. Lengthen the log."
    )
```

The refusal is in the policy loader rather than in the generator, so a
configuration that cannot produce an interpretable number fails before anything is
computed rather than after.

## Consequences

Every rate published in this repository is measured on requests that had a
complete window of history available on both sides, so a disagreement between them
is about arrival time and about nothing else. That is what makes the exact anchor
exact: with nothing late, the two sides are identical to the last bit, and there is
no partial window anywhere to produce a difference that would have to be explained
away.

It also costs corpus. The log is forty five days and the longest window is thirty,
so the first thirty days exist only to be history and requests are drawn from the
remaining fifteen. That is a real cost and it buys an uncontaminated measurement.

## Alternatives rejected

**Place requests everywhere and discount the early ones afterwards.** Arithmetically
equivalent and much easier to get wrong later, because the discount lives in
analysis code rather than in the corpus, and the next person to write an
experiment does not know it is needed.

**Pad the start of the log with synthetic history.** This makes the early requests
comparable and makes every rate partly a property of the padding. The padding
would need its own lateness model, and then the headline number would depend on a
choice nobody would think to question.

**Use only the shortest window and avoid the problem.** The spread across window
lengths is a finding rather than an inconvenience: the disagreement **rate varies by
1.01 across** window lengths while the **severity varies by 27.9**. Dropping the long
window to simplify the corpus would have removed the result.
