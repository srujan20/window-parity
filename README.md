# window-parity

**A training and serving parity audit for windowed features, which shows that the parity check almost everyone ships cannot detect the one skew a windowed feature actually has, and returns "not checkable" rather than a green tick when the data needed to detect it was never recorded.**

[![ci](https://github.com/srujan20/window-parity/actions/workflows/ci.yml/badge.svg)](https://github.com/srujan20/window-parity/actions/workflows/ci.yml)
[![tests 99](https://img.shields.io/badge/tests-99-2a78d6)](#tests-coverage-and-receipts)
[![coverage 99.9%](https://img.shields.io/badge/coverage-99.9%25-2a78d6)](#tests-coverage-and-receipts)
[![readme numbers machine checked](https://img.shields.io/badge/readme%20numbers-machine%20checked-1baf7a)](#every-number-here-is-checked-by-ci)
[![the shipped check detects none of it](https://img.shields.io/badge/demo-the%20shipped%20check%20detects%20none%20of%20it-e34948)](#the-three-verdicts-on-real-runs)
[![license MIT](https://img.shields.io/badge/license-MIT-52514e)](LICENSE)

## What this solves

- **Your training and serving parity check passes, and cannot do anything else.** A windowed feature has three computations, not two, and the one a parity test compares against is byte for byte identical to the offline value by construction. Over **400 logs** with real, material skew, the backfill row check **detects 0.0 of** it. That is not a weak check. It is a function of two frames that are equal by construction, so no lateness could ever reach it.
- **The fix needs a column most feature stores never recorded.** Detecting the skew means knowing when each event *arrived*, not only when it happened. Audited as a store with only an event time, this tool **returns not-checkable 1.0 of** the time and **passes 0.0 of them**, on logs that all had real skew. Every available check was silent on all of them, and a tool that exits 0 there has told its operator something false.
- **A parity check demanding exact equality fires on every clean run.** Measured across pandas and Spark on logs where nothing is late, over **3200 rows per feature**, order independent aggregates **disagree on 0.0 of rows** while order dependent ones **disagree on 0.504, and** the **worst is sum_amount_30** at **0.788 of rows disagree**. One tolerance cannot serve both, which is a decision record rather than a setting.

## Executive summary

A windowed feature is an aggregate over the events belonging to an entity inside a time window ending at the request: how many transactions in **a 1 day window**, how much spent **out to 30 days**. Every team that serves one has a training and serving parity check, and the check runs the online feature code over the historical table and compares it against the offline value row by row. It passes. It has always passed. The reason is not that the pipeline is correct, it is that the online code filters on event time exactly as it does in production, and running it over a backfill puts every event in front of it, including the ones that had not arrived when the request was served. So it returns the offline value, and the check compares a number against itself.

The skew that is actually there is between what had *happened* and what had *arrived*. This repository builds an event log where each event carries both timestamps, so the value serving really had is computable and the truth is known by construction. On the shipped configuration the true skew has a **median of 0.105 of requests** and reaches **as high as 0.17**, and it changes the model's **decision for 0.02 of requests**, which is **material on 367 of** four hundred logs. The commercial version of that is a share of traffic receiving a decision made from data that was not there yet, and how much a wrong decision costs is an assumption this repository cannot make for you. Every other number in this paragraph is measured and re-measured in CI.

The uncomfortable finding is what the fix requires and what it does not. It does not require much compute: the point in time replay costs **0.98 times the offline pass** a training build already runs, and a **0.25 sample of requests**, which is **100 requests replayed** out of four hundred, fired on every log in the sweep. What it requires is an ingest time per event, and that is a change to a pipeline rather than to a dashboard. So this tool has a third verdict. Where the ingest time is missing it returns exit 2 and says the strongest checks were skipped, rather than exit 0 and a green tick nobody earned. **99 tests**, **99.9 percent line coverage**, and `make verify` re-measures every figure quoted in this document, in the defense guide, in the policy file and in five decision records, and fails if any of them has moved.

## Watch it work (30 seconds)

![Animated replay: the plan, a log with late events where the backfill check reports exactly zero and the replay check fires, the same log at a store with no ingest time exiting 2, and a log with nothing late exiting 0](docs/video/demo.gif)

Every line of terminal text above is real captured stdout from a command that ran, with each segment paced by that command's measured wall time. It is a replay of a captured session rather than a live screen recording, and [`docs/video/manifest.json`](docs/video/manifest.json) lists each command with its exit code and measured duration. Higher quality MP4: [`docs/video/demo.mp4`](docs/video/demo.mp4).

## The three verdicts on real runs

**Skew detected, and the check everybody ships is silent. Exit code 1.** Five checks on one log. The one that fires needs an ingest time. The one that does not fire is the one nearly every team means when they say they have parity.

![Audit report showing five checks with what each one could read beside its verdict, the backfill row check silent at exactly zero and the replay check fired](docs/screenshots/audit-skew-detected.png)

```
$ python -m windowparity audit --seed 11
verdict: skew-detected

what each check decided, and what it was able to read
  check           fired   statistic  threshold  reads
  schema          False    0.000000          0  column names and dtypes
  distribution    False    1.000000       0.05  the two marginal distributions
  row_backfill    False    0.000000       0.02  two frames from the same historical table
  row_replay       True    0.102500       0.02  an ingest time per event, replayed as of the request
  decision         True    0.012500       0.01  the model, and both feature frames
$ echo $?
1
```

The right hand column is the argument. Three of those five are functions of two frames computed from the same historical table, so a skew that exists only between what had happened and what had arrived is outside what they are functions of.

**The truth, which a real audit does not have.** The corpus owns its own arrival times, so it can grade every check against what actually happened. That is what makes this an audit of the checks rather than another check.

![The truth panel, showing the share of requests where serving read a different value, the share where the decision differed, and whether that was material](docs/screenshots/audit-truth.png)

**Not checkable. Exit code 2.** The same log, audited as a feature store that records only an event time. The checks that ran all passed, the checks that would have found the skew were skipped, and the tool says so.

![The same audit without an ingest time, showing row_replay and decision marked skipped and the verdict badge reading not-checkable](docs/screenshots/audit-not-checkable.png)

```
$ python -m windowparity audit --seed 11 --no-ingest-time
verdict: not-checkable
$ echo $?
2
```

**Where the skew landed, which is not where a rate would tell you.** The share of requests touched is nearly identical across window lengths. The damage is not.

![The per feature panel, showing the share of requests skewed for every window and aggregate](docs/screenshots/audit-per-feature.png)

[`docs/screenshots/manifest.json`](docs/screenshots/manifest.json) records which report each image came from, the headings it was framed by, and the measured contrast ratio of the verdict badge in it. The capture script fails the run if a badge is invisible or falls below a contrast ratio of 4.5, because the screenshot tool is the only thing in this pipeline that can see pixels.

## Architecture

<img src="docs/diagrams/architecture.svg" alt="Architecture diagram: three computations of one windowed feature, which pair each check compares, and the three verdicts" width="100%">

<details>
<summary>the diagram source, and why this is a committed image</summary>

There is no mermaid fence here, and that is a decision rather than an omission. GitHub renders mermaid itself, and when it works the source is the picture, which is the better arrangement. It does not always work: a diagram that parses under mermaid versions ten and eleven locally can still come back from GitHub as "Unable to render rich display", which is a failure inside their renderer that nothing in this repository can fix. Three smaller traps pushed the same way. A diagram with HTML labels is not well formed XML, because the labels sit in a `foreignObject` with unclosed `br` tags, and it then displays when injected into a live page and fails silently as an `img src`, with `naturalWidth` 0 and nothing in any console. An `img src` with a percentage width and no intrinsic height leaves the browser without an aspect ratio. And a transparent background is not theme neutral, because light node fills with dark text come out as dark grey on near black in a dark theme.

So `tools/render_diagram.py` emits the SVG by hand, with `text` and `tspan` only, intrinsic dimensions, and one opaque rectangle covering the whole viewBox. It renders identically on GitHub, in an editor preview, in the PDF and offline. The layout it draws, which is the source in the sense that matters:

```diagram-source name=architecture
the event log
  entity_id, event_time, ingest_time, amount
  event_time  = when it happened
  ingest_time = when it became visible to a reader
  most feature stores record only the first

three computations of the same windowed feature
  offline                every event whose event_time is inside the window
  online, over backfill  the online code run over the historical table.
                         Filters on event_time, every row in front of it.
                         IDENTICAL TO OFFLINE, by construction
  online, replayed       event_time inside the window AND
                         ingest_time at or before the request.
                         What serving actually had

the five checks, each drawn under the pair it compares
  schema         names and dtypes            blind to any value
  distribution   two marginal distributions  blind to a change that leaves them alone
  row_backfill   two frames from one table   blind by construction
  row_replay     an ingest time per event    sees the skew
  decision       the model and both frames   sees what a person experienced

three verdicts
  parity-holds    exit 0   only when every check that could run did run
  skew-detected   exit 1
  not-checkable   exit 2   the strongest checks were skipped. Not a pass
```

Regenerating the image after editing that layout is one command: `python tools/render_diagram.py`.

</details>

The dividing line is what each check is a function of, not how carefully it was written. Nothing in the first three reads an ingest time, so nothing in them can respond to one.

## What the measurement told me to throw away

This is the section I would most want reviewed, because two of these were things I had already written down and one was a defect in the comparison function this whole repository is built on.

**Rejected: exact equality as the parity criterion.** It is the obvious rule, it is what I shipped, and it is correct for exactly half the aggregates here. Counting does not depend on the order terms are combined in, and neither does taking a maximum, so two correct implementations must agree exactly. Floating point addition is not associative, so two correct implementations of a sum over the same fifty numbers do not. Measured across pandas and Spark on logs where nothing is late:

| tolerance | sum_amount_1 | sum_amount_7 | sum_amount_30 | mean_amount_1 | mean_amount_7 | mean_amount_30 |
| --- | --- | --- | --- | --- | --- | --- |
| exact | 0.1797 | 0.615 | 0.7884 | 0.1659 | 0.5603 | 0.7159 |
| 1e-15 | 0.0 | 0.0 | 0.0003 | 0.0 | 0.0 | 0.0 |
| 1e-12 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| 1e-09 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| 1e-06 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

The count and maximum columns are omitted from that table only because every cell in them is zero at every tolerance including exact, which is the point: they belong to a different kind of arithmetic. In the other direction, **everything agrees at 1e-12**, and the required tolerance grows with the number of terms summed, which is why the thirty day sum is the worst column. Reproduce with `python experiments/exp03_the_tolerance_that_cannot_serve_both.py`, which needs the spark extra and refuses rather than degrading without it.

**Rejected: a disagreement rate as the summary a parity report should lead with.** It is the number every parity dashboard shows and it is the least informative one available. The share of requests lateness touches is nearly the same for every window length; the size of the damage is not remotely the same.

| lateness | 1 day, rate | 1 day, severity | 7 day, rate | 7 day, severity | 30 day, rate | 30 day, severity |
| --- | --- | --- | --- | --- | --- | --- |
| 0.0 | 0.0 | none | 0.0 | none | 0.0 | none |
| 0.05 | 0.0324 | 0.3175 | 0.0332 | 0.0487 | 0.0332 | 0.0113 |
| 0.15 | 0.107 | 0.3294 | 0.1084 | 0.0502 | 0.1084 | 0.0118 |
| 0.3 | 0.1955 | 0.3553 | 0.1993 | 0.0533 | 0.1993 | 0.0124 |
| 0.6 | 0.3606 | 0.3921 | 0.3653 | 0.0589 | 0.3653 | 0.0137 |

At the shipped lateness the **rate varies by 1.01 across** window lengths and the **severity varies by 27.9**. The events that had not arrived cost **a 1 day window** a third of its value, since it **loses 0.3294 of itself** on the requests they touch, **against 0.0118 for the thirty** day window. One missing event is a third of a short count and a hundredth of a long one. Severity is undefined rather than zero where nothing was touched, because a zero would claim the damage was measured and found to be nothing. Reproduce with `python experiments/exp02_where_lateness_lands.py`.

**Rejected: my own comparison function, which could not fail the way it was asked to.** The first implementation applied an absolute floor of 1e-12 whatever the configured relative tolerance. The floor exists so a comparison against zero is defined, which is a real need, and applying it at a zero tolerance quietly converted "these must be identical" into "these must agree to within a millionth of a millionth". The cross engine experiment then reported that a float sum over a hundred terms agreed exactly across two engines, which is false and was the exact question the experiment existed to answer. The full story is below and in ADR-005.

**Kept: the model, so the audit can ask whether anybody would have noticed.** A feature difference that moves no decision is a real difference and not an incident, and reporting the two as the same thing is the overclaim this tool exists to avoid. Its weights are declared in the policy file rather than fitted, because a fitted boundary would make every published rate a statement about a fit. The **decision check catches 1.0** of the material logs, and the median log has its **decision for 0.02 of requests** changed by events that had not arrived.

## Method: what each check is a function of

A check is a function of the data it is given. That bounds what it can possibly answer, whatever statistics sit on top, so the table is mechanical rather than a matter of opinion.

| Check | Reads | May therefore claim | May not claim |
| --- | --- | --- | --- |
| `schema` | column names and dtypes | the two sides have the same shape | anything about a value |
| `distribution` | the two marginal distributions | the distributions differ, with a Holm corrected family | anything about which rows moved, or a change that leaves the marginals alone |
| `row_backfill` | two frames from the same historical table | the two implementations of the feature disagree | anything about lateness, because both its sides are equal by construction |
| `row_replay` | an ingest time per event, replayed as of the request | the value serving had differed from the value training used | to be available to a store that never recorded an ingest time |
| `decision` | the model, and both feature frames | a person downstream got a different answer | that the different answer was the wrong one, which needs a label |

That last row is the honest boundary. This repository measures whether a decision changed and never whether it got worse, because whether a changed decision is damage needs an outcome nobody has at serving time.

### The exact anchor, which is what makes the rest measurements

With no lateness at all, the offline value and the replayed value are the same numbers, computed from the same events. Not close: identical, to the last bit, and asserted as such with `check_exact=True` in the suite. So every alarm raised on such a log is a false alarm rather than an estimate of one, and the false alarm rates in this repository are measurements rather than models.

The caveat belongs next to the number rather than three sections later. On that construction the false alarm rate is zero *because the two frames are identical and every check is a deterministic function of them*. A tool reporting its own false alarm rate as zero on inputs it cannot distinguish has reported a property of the construction, It implies **a precision of 1.0** at the **declared prevalence of 0.05**, over a **resolution floor of 0.0025**, and none of that is a claim about how this tool would behave in a pipeline. What a real pipeline's false alarms are made of is the representational difference below, and the cross engine measurement above.

### What a parity check does when the only difference is representational

Take the same log, perturb one frame by a single unit in the last place on the float features, and nothing has changed in any sense a person would recognise. This is the mildest difference two implementations of one aggregate can have, and it is the difference a real pipeline always has.

The row check demanding exact equality **fires on 1.0 of comparisons**, **and on 0.0 at the configured** tolerance. A check set to exact will fire on every run of a healthy pipeline, its owner will conclude it is broken, and they will switch it off. They will be wrong about the cause and right about the remedy. Reproduce with `python experiments/exp04_false_alarms_and_prevalence.py`.

### How much of the fix you actually have to buy

Recording an ingest time and replaying features as of the request is a pipeline change, so the first sensible question is whether it has to be done for everything. It does not.

| share of requests replayed | requests | fires on a skewed log |
| --- | --- | --- |
| 0.01 | 4 | 0.317 |
| 0.05 | 20 | 0.883 |
| 0.1 | 40 | 0.983 |
| 0.25 | 100 | 1.0 |
| 0.5 | 200 | 1.0 |
| 1.0 | 400 | 1.0 |

Replaying **a 0.25 sample of requests**, which is **100 requests replayed** of the **400 requests** in each log, fired on every log in the sweep. Replaying **a tenth of them catches 0.983**, **and a hundredth catches 0.317**. The shape is worth understanding rather than memorising: a fair sample of a skewed population is still skewed, so what falls with the sample is the precision of the estimate rather than its centre, and the sample size that works is decided by the ratio of the **true skew share of 0.1037** to the threshold it has to clear. On a pipeline with a smaller skew share, a larger sample is needed. Reproduce with `python experiments/exp05_what_the_ingest_column_buys.py`.

## Tech stack

| Technology | Role in this project | Why chosen here |
| --- | --- | --- |
| Python 3.11, 3.12, 3.13 | the whole tool | it has to install into the environment that serves the features, and the suite runs on all three because it asserts properties rather than values |
| pandas | the event log, the feature frames, the comparisons | the thing being audited is a pandas or Spark feature pipeline, so reimplementing the frame would make every figure a statement about my own container type |
| numpy | the window masks and the per feature comparisons | the window filter is two boolean arrays and their conjunction, which is why a pass over three and a half million events takes a couple of seconds |
| PySpark, optional | the second engine, really run | "the offline job is Spark and the serving path is Python" is the most common shape of a training and serving skew, so a parity repository computing both sides with one library would measure nothing about engines. ADR-003 explains why it is an extra and how CI still runs it |
| scipy.stats | the Kolmogorov Smirnov test in the distribution check | pinned to the asymptotic method explicitly, because these samples carry heavy ties on the count features and a published p value should not depend on a library heuristic being applied silently |
| PyYAML | the policy file | the thresholds are the subject of this repository, so they cannot live in code where a reader has to trust a diff to find them |
| pytest, pytest-cov | **99 tests**, **99.9 percent line coverage**, of which **90 of them run** without a JVM | the identity between two of the three computations is a test with `check_exact=True`, and it is the only thing that would notice if the central claim became false |
| ruff | lint and format, on `src`, `tests`, `tools`, `experiments` and `benchmark` | one tool, one config, and no argument about style in review |
| GitHub Actions | three Pythons, a separate Spark job, then a pinned receipts job | the lean matrix is the configuration that catches an optional dependency imported at module scope; the Spark job runs the **9 cross engine tests** for real; the receipts job re-measures every published figure with exact pins |
| GitHub Actions composite action | distribution | `action.yml` makes this five lines in another repository, which is the difference between a demo and a tool |
| Playwright with Chromium | the report screenshots in `tools/` | the only way to check that a verdict badge is legible is to look at the pixels, and the capture asserts a contrast ratio before it saves |
| ffmpeg | the replay video | paced by measured wall time from a captured session, so the video cannot drift from the behaviour |
| matplotlib | the cost chart, in the evidence extra | drawn from `benchmark/results/feature_latency.json` and never by hand |
| cmark-gfm with Chromium | the defense guide PDF | one markdown source, two renderings, no second copy of the text to keep in step |

## Quickstart

Prerequisites: Python 3.11, 3.12 or 3.13, and `git`. No API keys, no cloud credentials, no network access at runtime. A JVM only if you want the second engine.

```bash
git clone https://github.com/srujan20/window-parity.git
cd window-parity
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m windowparity plan                          # what this configuration computes, before it computes anything
python -m windowparity audit --seed 11               # the headline: the backfill check reports exactly zero. Exit 1
python -m windowparity audit --no-ingest-time        # the same log at a store with only an event time. Exit 2, not a pass
python -m windowparity audit --late-share 0          # nothing late, so the two sides are identical. Exit 0
make verify-lean                                     # lint and the suite, on a machine with no JVM
```

`make help` lists every target. Everything is seeded and deterministic, so any figure in this document can be reproduced from a fresh clone rather than taken on trust.

For the second engine and the cross engine comparison:

```bash
pip install -e ".[dev,spark]"                        # needs a JVM: check java -version first
make spark-test                                      # the cross engine tests
python -m windowparity engines --late-share 0        # pandas against Spark, exact and at tolerance
make verify                                          # lint, both suites, and every published figure re-measured
```

`make verify` needs the spark extra, and that is stated here rather than left to be discovered. One of the five experiments is the cross engine one, and it refuses to run on a single engine rather than publishing a disagreement rate of zero and calling it a measurement. `make verify-lean` is what a machine without a JVM can check.

To audit your own pipeline, the input is an event log with two timestamps per event. That is the one requirement and it is the one most feature stores do not meet:

```bash
cp configs/policy.yaml my-policy.yaml       # then set your windows, aggregates, and measured lateness
python -m windowparity plan -c my-policy.yaml
python -m windowparity audit -c my-policy.yaml
```

If your events carry only an event time, this tool will tell you so and exit 2 rather than passing. Adding an ingest time is usually one column in an ingestion job, and the section above measures how much of your traffic you have to replay once you have it.

In another repository, as a step:

```yaml
- uses: srujan20/window-parity@v1.0.0
  with:
    policy: configs/policy.yaml
    not-checkable-fails: "false"    # exit 2 warns rather than blocks, until you have the column
```

`action.yml` is a composite action, and the reason it exists rather than a bare `run:` line is the third exit code. Exit 1 is a detected skew and fails the step. Exit 2 means the strongest checks could not run, which is neither a pass nor a failure, so the action lets the caller decide and defaults to a warning annotation: a team that has just adopted this needs to see that verdict before it starts blocking merges. Exit 3 and 4 always fail, because they mean the audit did not run. The verdict and the raw exit code are both step outputs, and the full report is appended to the job summary either way.

## Performance under load

Method: `benchmark/bench_features.py` times the three feature passes over every request in the log, at five sizes **from 100 entities** **out to 25600 entities**, which at the shipped event rate is **3455521 events in the log** at the top. The log is built outside the timed region, because generating events is not work any of the passes does and at the larger sizes it dominates all three. Sizes are given in entities rather than events because entities are what a team knows about their own traffic, and the event count each size produced is in the table beside it. **7 timed repeats** per size after one untimed warm up. Hardware: 2 vCPU, 7 GB RAM container, and the interpreter the benchmark recorded for itself, **Python 3.11.15**.

![Two panes: the offline and replay passes plotted against log size on a log log scale and indistinguishable, and their ratio against log size hugging one](docs/charts/feature-latency.png)

| entities | events | offline p50 ms | offline p95 ms | replay p50 ms | replay over offline |
| --- | --- | --- | --- | --- | --- |
| 100 | 13618 | 10.5 | 11.4 | 9.7 | 0.93 |
| 400 | 54114 | 36.3 | 42.3 | 38.0 | 1.05 |
| 1600 | 215525 | 148.5 | 174.1 | 143.7 | 0.97 |
| 6400 | 862955 | 613.1 | 651.1 | 622.0 | 1.01 |
| 25600 | 3455521 | 2522.9 | 2556.6 | 2482.3 | 0.98 |

This section exists because the recommendation this repository ends on is a pipeline change, and a pipeline change deserves a cost. At the smallest size the **offline pass takes 10.5 ms**; at the largest, **2522.9 ms at the largest** size, where the **replay pass takes 2482.3 ms**, which is **0.98 times the offline pass**. Across the whole range the ratio never leaves the band between 0.93 and 1.05, and there is **a linearity ratio of 0.942** on the offline pass, slightly sublinear because per call overheads dominate at the small end.

So the replay is not an additional order of magnitude. It is the same pass with one more boolean in the mask, and a team already building a training set is already paying that cost once. The barrier to point in time correctness is the missing column, not the compute.

Where it degrades, honestly. The implementation is a per entity Python loop rather than a vectorised range join, and that is a deliberate cost: the online visibility mask is not a contiguous range in event time order, so a range join would have needed a second index and the code would have stopped resembling the thing it is modelling. Reading a source file and being able to check the claim against it is worth more here than the constant factor. Past a few million events the loop is the wall, and a production implementation would push the whole thing into the query engine, which is what the Spark path does. The Spark path is slower than pandas at every size in this repository, because a local session pays a fixed startup cost that dwarfs a few seconds of pandas, and the crossover is well beyond any log this corpus generates. That is a finding about small data rather than about Spark, and quoting it as a benchmark result without that clause would be misleading.

## Tests, coverage, and receipts

**99 tests** and **99.9 percent line coverage**, measured with `pytest --cov=windowparity`. Two numbers rather than one, because the two runs answer different questions: **90 of them run** on a machine with no JVM, at **90.3 percent without it**, and the **9 cross engine tests** cover the Spark engine that the lean number leaves untouched. Quoting only the full number would hide that the lean install is less covered. Quoting only the lean number would hide a module that is genuinely tested. CI enforces a floor against both.

The most valuable test in the suite is the one that asserts an identity rather than a value. `test_the_backfill_computation_is_identical_to_the_offline_one` compares two frames with `check_exact=True` on a log where lateness is present and doing damage, and first asserts that the log really does contain late events so the comparison cannot pass vacuously. If that identity ever breaks, the central claim of this repository becomes false, and nothing else would notice.

The cross engine tests are written to fail in both directions for the same reason. One asserts that a float sum across two engines does *not* agree exactly, because a test that only checked they were close would pass on a build where the Spark path had quietly stopped running and returned the pandas frame.

### Every number here is checked by CI

A README quotes a measurement, the code changes, the number stays, and a year later the document is confidently wrong. So the numbers in this file are not maintained by hand:

```bash
make receipts     # or: python tools/collect_metrics.py --skip-tests && python tools/check_numbers.py --strict
```

`tools/collect_metrics.py` runs both suites, reads their machine readable reports, runs all five experiments, reads the benchmark's JSON, and writes every resulting value to `docs/metrics.json`. `tools/check_numbers.py` then checks it both ways. Nothing in either file types a number.

Three properties of the check matter more than the idea of it, and each one is there because the version without it failed to catch something:

- **Values are pinned to the phrase that makes the claim, not to the file.** A metric registers an anchor such as `"detects {} of"`, and the check requires that exact string with the value substituted in. Searching a long document for a short number always succeeds, which is how a sentence quoting the wrong figure survives a check that reports "every number matches".
- **An anchor with no placeholder in it is refused at collection time.** Such an anchor matches whatever the document says regardless of the value, which is a guard that cannot fail.
- **The reverse direction is load bearing in CI.** The forward check catches a deleted figure. The reverse check reports any number in the prose that no metric explains, and `--strict` makes that a failure. Fenced blocks, inline code, HTML attributes and link targets are excluded, so an example invocation may contain a made up count without training the reader to ignore the section.

One family of figures is deliberately not re-measured on every push: the latency table. A duration measured on a GitHub runner is a different measurement from one measured on the machine described above, so re-timing in CI would fail the check for the honest reason that the hardware changed. `benchmark/results/feature_latency.json` is the measurement, it is committed, `make bench` rewrites it, and its diff gets reviewed like any other file. The collector reads it and refuses to run if it is missing.

Every table above is guarded cell by cell, which is deliberately a weaker claim than the prose anchors: a cell is checked for its value appearing as a table cell, not for appearing in its own row. Guarding the row label too would mean generating this document rather than writing it.

## Architecture Decision Records

Full records in [`docs/adr/`](docs/adr/):

- [ADR-001: there are three computations of a windowed feature, not two](docs/adr/ADR-001-the-third-computation-and-why-it-exists.md). The impossibility this repository is built on, written as one branch in one function so a reader can check it.
- [ADR-002: a log with no ingest time gets exit 2, never exit 0](docs/adr/ADR-002-record-the-ingest-time-or-return-not-checkable.md). The product decision, and why it makes the tool harder to adopt on purpose.
- [ADR-003: two engines, and pyspark is an optional extra that CI really runs](docs/adr/ADR-003-two-engines-and-why-one-is-optional.md). Why the second engine is behind an extra, and why a marker rather than a conditional skip.
- [ADR-004: no request is placed before a full window of history exists](docs/adr/ADR-004-the-warm-up-period-is-part-of-the-corpus.md). The warm up period, and the number that looks like a finding without it.
- [ADR-005: one comparison tolerance cannot serve both kinds of aggregate](docs/adr/ADR-005-one-tolerance-cannot-serve-both-kinds-of-aggregate.md). The cross engine result, and the absolute floor that turned an exact comparison into a loose one.

## Intentionally out of scope

- **Whether a changed decision was the wrong one.** This tool measures that a decision moved and never that it got worse, because that needs an outcome nobody has at serving time. Trigger to add it: labels arriving inside the decision horizon, which is rare and worth building for when it happens.
- **Feature types that are not windowed aggregates.** An embedding, a join against a slowly changing dimension, and a call to another service all have their own skew, and none of them has the structure this repository exploits. Trigger: the same three way construction being writable for one of them, which for a slowly changing dimension it is.
- **Repairing the skew.** The audit reports and exits. It does not rewrite features, backfill an ingest time, or adjust a model, and a tool that silently corrected the training set would be worse than the check it replaced. Trigger: a team that has decided what the correct repair is, at which point the exit code is already the signal.
- **Streaming and watermarks.** A stream processor has an explicit watermark and a late data policy, which is a much better answer to this problem than an audit. This repository is about batch feature pipelines, where the same problem exists and there is no watermark to consult. Trigger: none. If you have a watermark, use it.
- **Choosing the tolerance for you.** ADR-005 shows that one value cannot serve both kinds of aggregate and stops there. The right relative tolerance for a float aggregate depends on how many terms it sums and how much precision the downstream model needs, and both are properties of a pipeline this repository cannot see.
- **Optimising the feature computation.** The per entity loop is slow and readable, and the section above says by how much. A production implementation belongs in the query engine, which is where the Spark path already is.

## Security and compliance

- **Secrets.** There are none to handle. No credential is read from a config file or from the environment, no network call is made at runtime, and a hygiene test walks `src`, `experiments` and `benchmark` asserting that no network library is imported anywhere, so the offline claim is enforced rather than promised.
- **What is never logged.** Reports carry counts, rates, timings and feature names. No event amount and no entity identifier from a real log needs to leave the process: the audit works on aggregates and their comparison, and the report prints shares rather than rows. A parity report that quoted the rows it found suspicious would be a data export with a dashboard on top.
- **The one sensitive input is the event log itself.** Auditing a real pipeline means the tool reads production events, which is why it is designed to install into the environment that already has them rather than to pull them somewhere else. That is the main reason pyspark is an extra rather than a runtime dependency: a serving image should not have to grow a JVM to be auditable.
- **The policy artifact is reviewable and inert.** `configs/policy.yaml` is YAML loaded with `safe_load`, so a policy file cannot execute code, and a tolerance or window change shows up as a readable one line diff in a pull request.
- **No pickles anywhere.** Reports are JSON and HTML, the policy is YAML, and the model is three declared weights in that file. Nothing this tool loads can execute code.
- **Least privilege in CI.** The audit needs write access to nothing. It reads the repository, writes files into the workspace, and communicates through an exit code.
- **Supply chain.** Four runtime dependencies: numpy, pandas, scipy and PyYAML. PySpark, Playwright, matplotlib and cmark-gfm are all behind extras, so a consumer running this in their own pipeline installs none of them.
- **Data.** The corpus is generated from a seeded process. No customer data, no scraped content, no licensing question, and no personal data of any kind passes through this repository.

## Failure modes

| Failure | Detection | Behaviour | Recovery |
| --- | --- | --- | --- |
| A log with no ingest time | The audit is told which columns it may read | Exit 2 and the verdict `not-checkable`, with the skipped checks named. Never exit 0 | Record an ingest time in the ingestion job. This is the point of the repository rather than an inconvenience |
| An ingest time earlier than its event time | Validated when the log is constructed | Refused, because that is a clock problem rather than lateness and every rate here assumes otherwise | Fix the clock or the column mapping. Silently clamping would make the skew rate a statement about the clamp |
| Two frames ordered by different entity ids | Compared element wise before any statistic | Exit 3, naming it as the mistake that makes a parity number meaningless without failing | Sort both sides by the request key. This is the most dangerous input a parity tool can be handed |
| Two frames of different lengths, or with different columns | The same guard | Exit 3 rather than padding or intersecting | Decide deliberately which requests are being compared. A comparison that pads is comparing different requests and calling it skew |
| A window longer than the history available | Validated at policy load, before anything is computed | Refused, with the window and the log length in the message | Lengthen the log or shorten the window. ADR-004 explains why the alternative produces a number that looks like a finding |
| An empty window | Handled in the aggregate rather than at the edges | A count of zero and a mean of NaN, because those are different statements | None needed. A zero mean would claim the entity's average was zero rather than that it had no history |
| Two missing values compared | Explicit in the comparison | They agree, because both mean no history. A missing against a number disagrees | None needed. That asymmetry is the skew being looked for |
| An exact comparison on a float aggregate | Not detected automatically, and this is the honest gap | The check fires on every clean run | Set a relative tolerance. ADR-005 measures what happens if you do not, and the policy file's comment records the value this repository shipped first |
| The spark extra requested but not installed | Import attempted at call time, never at module scope, and asserted by a hygiene test that walks the syntax tree | Exit 4, naming the extra and reminding you to check `java -version` | Install the extra. The cross engine experiment refuses rather than falling back, because a single engine fallback would publish a disagreement rate of zero and call it a measurement |
| Flaky figures across re-runs | Not possible by construction: the log is seeded, the sampling in exp05 is seeded, and no component has an unseeded random source | Identical inputs always produce identical figures | If a figure changes, the inputs changed. The determinism test compares two full audits through their serialised form |

## Hardest problem solved

Three, and the first is the one I would want to be asked about, because it is a defect in the function everything else in this repository is measured with.

### A comparison that could not fail the way it was asked to

`disagreements` decides when two feature values differ. Its first implementation was one line:

```python
close = np.abs(a - b) <= np.maximum(rtol * scale, ABSOLUTE_FLOOR)
```

with `ABSOLUTE_FLOOR = 1e-12`. The floor is there so a comparison against zero is defined, which is a real need, and a count of zero against a count of zero is the most common row in the corpus.

Applied at a relative tolerance of zero it converts the strictest demand available into a loose one. A caller asking for exact equality gets agreement to within a millionth of a millionth, which for a sum in the hundreds is several units in the last place. So the cross engine experiment ran, compared pandas against Spark on a float sum over a hundred terms, and reported that they agreed exactly. That was the question the experiment existed to answer, and it answered it wrongly and confidently.

What surfaced it was not a failing test. It was that the reported disagreement changed shape when I changed the lateness share, in a comparison of two *offline* frames, which lateness cannot touch. A number moving when nothing it depends on has moved is the same signal as a recall above a ceiling: not a result, a broken measurement.

The fix is a branch, and exact now means exact. The test that pins it takes one value, moves it by a single unit in the last place with `np.nextafter`, and asserts that the exact comparison sees the difference and the configured tolerance does not. The number it changed is the headline of ADR-005: at exact equality the order dependent aggregates go from apparently agreeing to **disagree on 0.504, and** the worst column reaches **0.788 of rows disagree**.

The lesson I would carry is about where to look. The bug was not in the experiment, the engine, or the data. It was in the comparison, which is the one piece of code every measurement in the repository passes through, and therefore the one place where a defect is invisible in every individual result.

### A decision boundary that made the most interesting check unfireable

The model exists so the audit can ask whether a feature difference moved a decision. Its first weights were written by hand, leaning on a seven day count, with an intercept chosen to look reasonable.

Measured, the decision check never fired. Not rarely: never, across every seed. The linear predictor had a median of about eight against a boundary at zero, so every entity sat far above the threshold and a change of one or two events moved nobody across it. The check was working correctly on a configuration where it could not possibly have anything to report, and because it never fired it also never failed, so nothing complained.

That is worse than a broken check. The materiality label every detection rate in the experiments is graded against is defined by that check, so a boundary nobody could cross would have made every detection rate a rate of detecting nothing.

The fix required measuring the score distribution rather than guessing at it, and moving the model's weight onto the one day count. That second part is not a fudge, it is the realistic configuration: short windows are what a risk or fraud model leans on, and short windows are exactly the ones lateness damages most, which the severity table above shows at **0.3294 of itself** against **0.0118 for the thirty** day window. The shipped boundary now puts a reasonable share of entities near it, the flip share has a median of **0.02 of requests**, and the material threshold sits below that so the check fires on most logs and not all of them.

### A false alarm rate that was a property of the construction

The exact anchor is a log where nothing is late, so the offline and replayed values are the same numbers. Every check is a deterministic function of two identical frames, so every false alarm rate measured on it is exactly zero.

I wrote that down as a result. It is not one. A zero there says nothing about the tool, because there is no input for the checks to distinguish; it is the arithmetic reporting that a thing equals itself. Publishing it as a false alarm rate, next to a detection rate that *is* a measurement, would have implied a precision figure the tool has not earned.

The repair was to add a second construction rather than to delete the first. The representational scenario perturbs one frame by a single unit in the last place, which is the smallest difference two implementations of one aggregate can have and the difference a real pipeline always has. There the exact check **fires on 1.0 of comparisons** and the tolerant one **and on 0.0 at the configured** tolerance, which is a measurement of something. The cross engine experiment measures the same effect with two real engines instead of a simulated nudge.

Both are published, and the section above says plainly which one is a property of the construction. That sentence is the part I would defend: a number that cannot come out any other way is not evidence, however carefully it was computed.

## Future work

- **Read a real event log rather than generating one.** Every magnitude here is a property of the lateness model in the policy file. What transfers without a real log is the structure, which is arithmetic, and the method. First metric to watch after adoption: the share of real feature pipelines whose event log still carries an arrival timestamp, because a pipeline that discarded it cannot be helped by any of this.
- **Extend the three way construction to a slowly changing dimension**, where the same shape exists: the offline join sees the current row, serving saw whichever version was live, and a backfill comparison sees the offline value twice.
- **Report severity per feature in the audit output**, not only in the experiments, since the rate is the number a report currently leads with and the severity is the one that decides whether anybody cares.
- **Push the feature computation into the query engine** so the audit runs where the data already is, which is what the Spark path does and what a production implementation would need at every size above this corpus.
- **Before real production use**: record an ingest time in the ingestion job, set the sampling share from your own measured skew share rather than from the 0.25 here, and set the relative tolerance per aggregate rather than per repository, because ADR-005 shows one value cannot serve both kinds.
- **First metric to watch after adoption**: the share of audits returning `not-checkable`. If it stays high, the ingest time is still missing and nothing else in this tool is doing any work, which is a measurable and fixable condition rather than a suspicion.
