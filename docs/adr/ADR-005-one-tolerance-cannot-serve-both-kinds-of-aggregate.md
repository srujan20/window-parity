# ADR-005: One comparison tolerance cannot serve both kinds of aggregate

Status: accepted

## Context

A row level parity check needs to decide when two numbers differ. The obvious
answer, and the one this repository shipped first, is that they differ when they
are not equal. Any difference is a bug, so demand exact equality.

That is correct for some aggregates and wrong for others, and the split is not
about the feature, it is about the arithmetic.

Counting does not depend on the order the terms are combined in. Neither does
taking a maximum. Two correct implementations of a count over the same interval
must produce the same integer, so exact equality is the right demand and anything
looser hides a real defect.

Floating point addition is not associative. Two correct implementations of a sum
over the same fifty numbers, combining them in different orders, produce different
values in the last bits. Demanding exact equality there fails on a pipeline where
nothing is wrong.

## Decision

The policy carries a relative tolerance, the aggregates whose value is exact by
construction are declared in one place, and the documents quote both comparisons
rather than picking one.

```python
EXACT_AGGREGATES = ("count",)
```

Exact means exact. An earlier version applied an absolute floor of 1e-12 whatever
the configured relative tolerance, so a request for exact equality silently became
a request for agreement to within a millionth of a millionth. That is the second
war story below and it is the reason `disagreements` now branches.

## Consequences

Measured across two real engines on logs where nothing is late, over **3200 rows per
feature**, the order independent features **disagree on 0.0 of rows** at exact
equality and the order dependent ones **disagree on 0.504, and** the worst case is
worse than that: the **worst is sum_amount_30**, where **0.788 of rows disagree**.
**Everything agrees at 1e-12**, and **at the configured tolerance it is 0.0**.

The same effect measured without an engine, by perturbing one frame by a single
unit in the last place, is starker still. A row check demanding exact equality
**fires on 1.0 of comparisons** where nothing has changed in any sense a person
would recognise, **and on 0.0 at the configured** tolerance.

So a team that ships a parity check demanding exact equality on float aggregates
will see it fire on every run, will conclude the check is broken, and will switch
it off. The check was not broken and the conclusion is reasonable.

## The bug this records

The first implementation of `disagreements` computed

```python
close = np.abs(a - b) <= np.maximum(rtol * scale, ABSOLUTE_FLOOR)
```

with `ABSOLUTE_FLOOR = 1e-12`. The floor exists so a comparison against zero is
defined, which is a real need. Applied at a zero tolerance it converted the
strictest available demand into a loose one, and the cross engine experiment duly
reported that a float sum over a hundred terms agreed exactly across pandas and
Spark. It does not, and the whole point of that experiment was to find out whether
it does.

It was caught by noticing that the reported disagreement changed shape when the
lateness share changed, which it had no business doing in a comparison of two
offline frames. The fix is a branch, and
`test_a_zero_tolerance_means_exact_rather_than_nearly_exact` pins it by nudging one
value by one ulp and asserting that exact sees it and the tolerance does not.

## Alternatives rejected

**Pick one tolerance per repository and document it.** That is what the first
version did. It cannot be right for both kinds of aggregate at once, and the
consequence of getting it wrong in the loose direction is that a real defect in a
count goes unreported.

**Compare with `math.isclose` defaults.** A relative tolerance of 1e-09 is a
reasonable default and it is the shipped value. Taking it from a library default
rather than declaring it would have meant the exact aggregates were never treated
exactly, since `isclose` has no exact mode short of setting both tolerances to
zero.

**Round both sides before comparing.** Rounding turns a comparison into a
comparison of two rounded numbers, which has its own boundary problem: two values
either side of a rounding boundary are reported as differing by a whole unit in the
last displayed digit. It moves the problem rather than solving it.
