# Defense guide: window-parity

**For reading before an interview.** Every number in this file is re-measured by `tools/collect_metrics.py` and checked against this text by `tools/check_numbers.py`, so a sentence that has gone stale fails the build rather than getting read aloud.

Read it in three passes. The first two sections are what to say in the first minute. The claims table and the sections under it are what to say when someone picks one. The last three sections are what to say when someone attacks it, which is the part worth rehearsing.

## The thirty second version

"A windowed feature has three computations, not two, and every training and serving parity check I have seen is built on the assumption that it has two. The offline value takes every event whose event time is in the window. The value serving actually had takes the ones that had also *arrived*. And the value a parity check compares against is the online code run over the historical table, which puts every event in front of it, so it returns the offline value byte for byte. Over **400 logs** with real skew, that check **detects 0.0 of** it."

Then stop. The question that usually comes next is "so what do you do instead", and the answer is a column rather than a better check, which is the least convenient answer available and the reason the tool has a third exit code.

## The two minute version

The structural claim first, because it does not depend on my corpus. The online feature code filters on event time, correctly, exactly as it does in production. Run over a backfill it has no way to know which of the rows in front of it had not landed yet. So the parity check compares a number against itself, and its detection rate on lateness induced skew is zero rather than small. That is one branch in one function and it is asserted with `check_exact=True` in the suite, on a log where lateness is present and doing damage.

Then the measurement, because the structural claim does not tell anyone how much it costs them. The true skew has a **median of 0.105 of requests** and reaches **as high as 0.17**, and it changes the model's **decision for 0.02 of requests**, which is **material on 367 of** four hundred logs. The check that finds it **catches 1.0 of them** and needs an ingest time per event.

Then the part that makes it a product decision rather than an observation. Audited as a feature store with only an event time, this tool **returns not-checkable 1.0 of** the time and **passes 0.0 of them**. Every one of those logs had real skew. A parity tool that exits 0 there has told its operator that parity was checked and holds, and both halves of that are false.

## The claims, and how each one is proved

| Claim | Command | The number that settles it |
| --- | --- | --- |
| The check everybody ships cannot fail on this | `python experiments/exp01_the_check_that_cannot_fail.py` | 0.0 detection against 1.0 for the replay check |
| A rate is the wrong summary for a parity report | `python experiments/exp02_where_lateness_lands.py` | rate varies 1.01 times across windows, severity 27.9 times |
| One tolerance cannot serve both kinds of aggregate | `python experiments/exp03_the_tolerance_that_cannot_serve_both.py` | 0.0 against 0.504 at exact equality, across two real engines |
| Exact equality fires on every clean pipeline | `python experiments/exp04_false_alarms_and_prevalence.py` | 1.0 of comparisons one ulp apart |
| You do not have to replay everything | `python experiments/exp05_what_the_ingest_column_buys.py` | a quarter of requests fired on every log |
| The fix costs a pass you already run | `make bench` | 0.98 times the offline pass |

### The check everybody ships cannot fail on this

Over **400 logs** with material skew, the backfill row check **detects 0.0 of** it with a **false alarm rate of 0.0**, while the replay check **catches 1.0 of them** and the **decision check catches 1.0**. The zero is exact rather than rounded: both sides of that comparison are the same frame.

**If pushed on "surely it catches something":** it catches a genuine class of bug, which is two implementations of the same feature disagreeing, and that is worth having. It cannot catch anything about arrival time, because arrival time is not one of its arguments. Those are different failure modes and only one of them is what people believe the check is protecting them from.

### A rate is the wrong summary for a parity report

At the shipped lateness the disagreement **rate varies by 1.01 across** window lengths while the **severity varies by 27.9**. Lateness costs **a 1 day window** a third of its value, since it **loses 0.3294 of itself** on the requests it touches, **against 0.0118 for the thirty** day window. One missing event is a third of a short count and a hundredth of a long one.

**If pushed on "so which should a report show":** both, and the severity first. Every parity dashboard I have seen leads with the rate, which is the number that is nearly the same for the feature that broke and the feature that did not. This tool prints the per feature table for the same reason.

### One tolerance cannot serve both kinds of aggregate

Across pandas and Spark on logs with nothing late, over **3200 rows per feature**, the order independent aggregates **disagree on 0.0 of rows** at exact equality and the order dependent ones **disagree on 0.504, and** the **worst is sum_amount_30** at **0.788 of rows disagree**. **Everything agrees at 1e-12** and **at the configured tolerance it is 0.0**.

**If pushed on "that is just floating point, everyone knows that":** everyone knows it and the tolerance still gets set to exact, because exact is what a parity check *should* demand and the reason it cannot is invisible until measured. The useful part is the split: counting and taking a maximum are order independent, so exact is correct for them and anything looser hides a real defect. Naming which aggregates are which, in one place in the code, is the fix.

### Exact equality fires on every clean pipeline

Perturb one frame by a single unit in the last place, which is the smallest difference two implementations can have, and the exact check **fires on 1.0 of comparisons** while the tolerant one fires **and on 0.0 at the configured** tolerance.

**If pushed on "then your check is useless at exact":** worse than useless, because its owner will switch it off, and they will be right to. The interesting consequence is that a team who set their tolerance to exact and gave up on parity checking a year ago made a reasonable decision from a wrong premise.

### You do not have to replay everything

A **0.25 sample of requests**, **100 requests replayed** out of four hundred, fired on every log in the sweep. **A tenth of them catches 0.983** and **and a hundredth catches 0.317**.

**If pushed on "why does it not fall off linearly":** because a fair sample of a skewed population is still skewed, so what falls with the sample is the precision of the estimate rather than its centre. The sample that works is decided by the ratio of the **true skew share of 0.1037** to the threshold it has to clear, which means a pipeline with a smaller skew needs a bigger sample. Quote the ratio rather than the 0.25.

### Latency, if anyone asks

Measured **from 100 entities** **out to 25600 entities**, which is **3455521 events in the log** at the top, over **7 timed repeats** on a two vCPU container running **Python 3.11.15**. The **offline pass takes 10.5 ms** at the smallest size and **2522.9 ms at the largest**, where the **replay pass takes 2482.3 ms**, which is **0.98 times the offline pass**, with **a linearity ratio of 0.942**.

The point of that section is one sentence: the fix is not an order of magnitude more compute, it is the same pass with one more boolean in the mask. Say the caveat too, because it is the first thing a reviewer will reach for: the implementation is a per entity Python loop, it is slow, and a production version belongs in the query engine.

## Questions that are meant to be hard

**Is this just point in time correctness with extra steps?** Point in time correctness is the fix, and it is well known in feature store literature. What is mine: the observation that the *parity check* people run to catch this is structurally incapable of catching it, the three way construction that makes that provable rather than arguable, a corpus where the truth is known by construction so every check can be graded, the cross engine tolerance result, the third verdict, and the receipts pipeline that fails the build when a document quotes a number the code no longer produces. Around a thousand statements of source, **99 tests**, **99.9 percent line coverage**.

**Your corpus is generated. Does any of it transfer?** Two kinds of claim, and they transfer differently. The identity between the offline value and the backfill value is arithmetic and holds on any dataset, which is why it is asserted in Spark as well as pandas. The magnitudes do not: 0.105 is a property of a fifteen percent lateness share with a six hour mean lag, and the tool reads those from a policy file precisely so a team can put their own measured numbers in.

**What is the weakest part?** The lateness model. It has one share and one exponential lag, and real lateness is bursty and correlated, because one upstream partition fails and takes a thousand events with it. Correlated lateness would concentrate the skew on fewer entities, which changes every rate here and probably makes sampling worse, since a sample can miss a burst. Second weakest: the decision boundary is declared rather than fitted, which is deliberate and does mean the decision flip share is a property of three numbers I chose.

**Did anything go wrong while you built it?** Three things, all in the README under "Hardest problem solved". The one worth telling: my comparison function applied an absolute floor of 1e-12 whatever tolerance was asked for, so a request for exact equality became a request for agreement to within a millionth of a millionth. The cross engine experiment then reported that a float sum over a hundred terms agreed exactly across pandas and Spark. It does not, and that was the whole question. What surfaced it was noticing that the reported disagreement moved when I changed the lateness share, in a comparison of two offline frames, which lateness cannot touch.

**Why is the false alarm rate zero, and why should I believe anything else you measured?** Because on the exact anchor the two frames are identical and every check is a deterministic function of them, so the zero is a property of the construction rather than a measurement of the tool. I say that in the README next to the number rather than three sections later. The real false alarm source is representational difference, which is measured two ways: a one ulp perturbation, and two actual engines.

**Why did you not just use a stream processor with a watermark?** Because a watermark is a better answer and most feature pipelines are batch and do not have one. If you have a watermark and a late data policy, use them; this tool is for the case where the arrival time was never written down. That is in the out of scope section with the trigger left blank on purpose.

**Would this have caught a real incident?** It would catch the class where a windowed feature was served from data that had not landed. It would not catch a feature that was wrong for any other reason, and it cannot tell you whether the changed decisions were worse, only that they changed. Both of those limits are in the repository rather than in this answer.

## What this repository cannot establish

Its own section, because it is the part a senior reviewer reads first, and offering it before being asked is worth more than any of the claims above.

- **The corpus is generated.** The identity that everything rests on is arithmetic and transfers. The magnitudes are properties of the lateness parameters in the policy file.
- **The lateness model is independent across events.** Real lateness is bursty, and a burst concentrated on few entities would change every rate here, most likely for the worse.
- **The decision boundary is declared, not fitted.** That keeps the published rates from being statements about a fit, and it does mean the decision flip share is a property of three chosen weights.
- **The false alarm rate on the exact anchor is zero by construction.** It is not evidence about the tool, and the representational scenario exists because of that.
- **Whether a changed decision was wrong is not measured.** It needs an outcome nobody has at serving time.
- **The implementation is deliberately slow.** A per entity Python loop, chosen so the code resembles the thing it models, and the benchmark says what that costs.

## Things to say, and things not to say

Say:

- "the parity check compares a number against itself, and that is one line you can go and read."
- "0.105 of requests, on a fifteen percent lateness share with a six hour mean lag" rather than a bare rate.
- "the fix is a column, not a better check, and the replay costs the pass you already run."
- "counting is order independent and summing is not, so one tolerance cannot serve both."
- "I do not know whether the changed decisions were worse. Nobody at serving time does."

Do not say:

- **"the backfill check is weak."** Its detection rate on this failure mode is zero rather than small, and calling it weak is a category error.
- **"my false alarm rate is zero."** Say it is zero on inputs the checks cannot distinguish, which is a property of the construction, and point at the representational number instead.
- **"Spark is slower than pandas."** Say a local Spark session pays a fixed startup cost that dwarfs a few seconds of pandas at every size in this corpus, which is a finding about small data.
- **"99.9 percent coverage means it is correct."** It means the lines ran, and **90.3 percent without it** is what a machine with no JVM sees. The identity test is the one that means something.
- **"this catches training and serving skew."** Say it catches the lateness class, which is one class, and that the other classes need other checks.

## The live demo, four commands

```bash
# 1. What this configuration computes, before it computes anything.
python -m windowparity plan

# 2. A log where events arrive late. The backfill check reports exactly zero. Exit 1.
python -m windowparity audit --seed 11

# 3. The same log at a store with no ingest time. Exit 2, and not a pass.
python -m windowparity audit --seed 11 --no-ingest-time

# 4. Nothing late, so the two sides are identical by construction. Exit 0.
python -m windowparity audit --seed 11 --late-share 0
```

If there is a JVM on the machine, `python -m windowparity engines --late-share 0` is the fifth, and it prints the exact against tolerant columns that ADR-005 is about. `make bench` and `make charts` regenerate the latency table and its chart from the same JSON, which is the shortest demonstration that no figure in either document was typed by hand.

## Where to look in the code

| Question | File |
| --- | --- |
| The two timestamps, and why a lateness share of zero is a supported configuration | `src/windowparity/events.py` |
| The three computations, and the one branch that is the whole claim | `src/windowparity/features.py`, `compute` |
| The five checks and what each one reads | `src/windowparity/checks.py` |
| The comparison that had to be fixed, and the exact branch | `src/windowparity/checks.py`, `disagreements` |
| The three verdicts and the ordering rule between them | `src/windowparity/audit.py`, `decide_verdict` |
| The second engine, imported only at call time | `src/windowparity/engines/spark.py` |
| Every threshold, with a comment on who chooses it and how | `configs/policy.yaml` |
| The five decisions and their rejected alternatives | `docs/adr/` |
