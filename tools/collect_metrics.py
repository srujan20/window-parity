"""Re-measure every published figure and write docs/metrics.json.

Nothing in this file types a number. It runs the test suite, reads the machine
readable reports it produces, runs all five experiments, reads their JSON and the
benchmark's, and computes the derived values. `tools/check_numbers.py` then
verifies that the documents quote exactly these values.

Three details worth keeping.

The test count and the coverage percentage come from --junitxml and a JSON
coverage report rather than from parsing a progress line, because a parsed
progress line quietly becomes whatever the last run happened to print.

Every anchor phrase is checked for containing a placeholder, because an anchor
without one matches whatever the document says regardless of the value, which is
a guard that cannot fail.

The latency table is read from a committed file rather than re-measured. A
duration measured on a GitHub runner is a different measurement from one measured
on the machine the README describes, so re-timing in CI would fail the check for
the honest reason that the hardware changed.

Usage:
    python tools/collect_metrics.py [--skip-tests] [--skip-experiments]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
EXPERIMENTS = DOCS / "experiments"
REPORTS = REPO / "reports"

EXPERIMENT_SCRIPTS = (
    "exp01_the_check_that_cannot_fail.py",
    "exp02_where_lateness_lands.py",
    "exp03_the_tolerance_that_cannot_serve_both.py",
    "exp04_false_alarms_and_prevalence.py",
    "exp05_what_the_ingest_column_buys.py",
)

# The exact wording a document must use with the value substituted in. Anchors are
# alternatives: one match is enough, because the same figure reads differently in
# a table and in a paragraph. Each anchor names the number plus two or three
# words, never a whole clause. The checker collapses whitespace before matching,
# so an anchor no longer has to be lucky about where a markdown line happened to
# break.
ANCHORS: dict[str, list[str]] = {
    "tests_total": ["{} tests"],
    "coverage_line_pct": ["{} percent line coverage", "{}% line coverage"],
    "lean_tests_total": ["{} of them run"],
    "lean_coverage_line_pct": ["{} percent without it"],
    "cross_engine_tests": ["{} cross engine tests"],
    "logs_audited": ["{} logs"],
    "requests_per_log": ["{} requests"],
    "material_logs": ["material on {} of"],
    "backfill_detection": ["detects {} of"],
    "replay_detection": ["catches {} of them"],
    "decision_detection": ["decision check catches {}"],
    "backfill_false_alarms": ["false alarm rate of {}"],
    "median_skew_share": ["median of {} of requests"],
    "max_skew_share": ["as high as {}"],
    "median_decision_flips": ["decision for {} of requests"],
    "not_checkable_share": ["returns not-checkable {} of"],
    "passes_without_ingest_time": ["passes {} of them"],
    "rate_spread": ["rate varies by {} across"],
    "severity_spread": ["severity varies by {}"],
    "severity_shortest": ["loses {} of itself"],
    "severity_longest": ["against {} for the thirty"],
    "shortest_window": ["a {} day window"],
    "longest_window": ["out to {} days"],
    "engine_rows": ["{} rows per feature"],
    "engine_exact_order_independent": ["disagree on {} of rows"],
    "engine_exact_order_dependent": ["disagree on {}, and"],
    "engine_worst_float": ["worst is {}"],
    "engine_worst_float_share": ["{} of rows disagree"],
    "engine_at_tolerance": ["at the configured tolerance it is {}"],
    "smallest_clean_tolerance": ["everything agrees at {}"],
    "ulp_exact_alarm": ["fires on {} of comparisons"],
    "ulp_tolerant_alarm": ["and on {} at the configured"],
    "precision_at_declared": ["a precision of {}"],
    "declared_prevalence": ["declared prevalence of {}"],
    "resolution_floor": ["resolution floor of {}"],
    "sample_that_always_fires": ["a {} sample of requests"],
    "sample_requests_needed": ["{} requests replayed"],
    "sample_at_ten_percent": ["a tenth of them catches {}"],
    "sample_at_one_percent": ["and a hundredth catches {}"],
    "true_skew_median_for_sampling": ["true skew share of {}"],
    "bench_repeats": ["{} timed repeats"],
    "bench_python": ["Python {}"],
    "bench_smallest_entities": ["from {} entities"],
    "bench_largest_entities": ["out to {} entities"],
    "bench_offline_small_ms": ["offline pass takes {} ms"],
    "bench_offline_large_ms": ["{} ms at the largest"],
    "bench_replay_large_ms": ["replay pass takes {} ms"],
    "bench_replay_ratio": ["{} times the offline pass"],
    "bench_linearity": ["a linearity ratio of {}"],
    "bench_events_largest": ["{} events in the log"],
}

CELL_ANCHOR = ["| {} |"]


def run(command: list[str], *, cwd: Path = REPO) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)


def run_tests() -> None:
    """Run the suite twice, and publish both numbers.

    Twice, because the two runs answer different questions and quoting only one
    of them would be misleading in whichever direction was chosen. The lean run
    is what a machine with no JVM sees, and it is the number the test matrix in
    CI enforces a floor against. The full run includes the cross engine tests,
    and it is the number that describes the repository, because the Spark engine
    is real code that is really tested.

    Quoting only the lean number would understate the coverage by hiding a module
    that is tested. Quoting only the full number would let the lean install rot
    unnoticed. So both are published and the README says which is which.
    """
    REPORTS.mkdir(parents=True, exist_ok=True)
    for label, markers in (("lean", ["-m", "not spark"]), ("full", [])):
        completed = run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                *markers,
                f"--junitxml=reports/junit-{label}.xml",
                "--cov=windowparity",
                f"--cov-report=json:reports/coverage-{label}.json",
            ]
        )
        if completed.returncode != 0:
            print(completed.stdout[-4000:], file=sys.stderr)
            raise SystemExit(
                f"the {label} test run failed, so there are no figures to publish. "
                "The full run needs the spark extra and a JVM."
            )


def read_test_reports() -> tuple[int, float, int, float]:
    import xml.etree.ElementTree as ElementTree

    def read(label: str) -> tuple[int, float]:
        junit = REPORTS / f"junit-{label}.xml"
        coverage = REPORTS / f"coverage-{label}.json"
        for path in (junit, coverage):
            if not path.is_file():
                raise SystemExit(f"{path.relative_to(REPO)} is missing. Run: make test")
        root = ElementTree.parse(junit).getroot()
        suite = root if root.tag == "testsuite" else root.find("testsuite")
        total = int(suite.get("tests", 0)) - int(suite.get("skipped", 0))
        percent = json.loads(coverage.read_text(encoding="utf-8"))["totals"]["percent_covered"]
        return total, round(percent, 1)

    lean_total, lean_percent = read("lean")
    full_total, full_percent = read("full")
    return full_total, full_percent, lean_total, lean_percent


def run_experiments() -> None:
    for script in EXPERIMENT_SCRIPTS:
        completed = run([sys.executable, f"experiments/{script}"])
        if completed.returncode != 0:
            print(completed.stdout[-2000:], file=sys.stderr)
            print(completed.stderr[-2000:], file=sys.stderr)
            raise SystemExit(f"{script} failed")


def load(name: str) -> dict:
    path = EXPERIMENTS / f"{name}.json"
    if not path.is_file():
        raise SystemExit(f"{path.relative_to(REPO)} is missing. Run: make experiments")
    return json.loads(path.read_text(encoding="utf-8"))


def load_bench() -> dict:
    path = REPO / "benchmark/results/feature_latency.json"
    if not path.is_file():
        raise SystemExit(
            f"{path.relative_to(REPO)} is missing, so the latency table cannot be "
            "checked. Run: make bench"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def three(value: float) -> float:
    return round(float(value), 3)


def four(value: float) -> float:
    return round(float(value), 4)


def ms(value: float) -> float:
    """A duration rounded for prose: one decimal above a millisecond, three below."""
    return round(value, 1) if value >= 1.0 else round(value, 3)


def build_metrics(*, skip_tests: bool, skip_experiments: bool) -> dict[str, object]:
    if not skip_tests:
        run_tests()
    tests_total, coverage, lean_tests, lean_coverage = read_test_reports()
    if not skip_experiments:
        run_experiments()

    exp01 = load("exp01-the-check-that-cannot-fail")
    exp02 = load("exp02-where-lateness-lands")
    exp03 = load("exp03-the-tolerance-that-cannot-serve-both")
    exp04 = load("exp04-false-alarms-and-prevalence")
    exp05 = load("exp05-what-the-ingest-column-buys")
    bench = load_bench()

    shipped = next(
        row for row in exp02["by_share"] if row["late_share"] == exp02["shipped_late_share"]
    )
    shortest = f"count_{exp02['shortest_window']}"
    longest = f"count_{exp02['longest_window']}"

    metrics: dict[str, object] = {
        "tests_total": tests_total,
        "coverage_line_pct": coverage,
        "lean_tests_total": lean_tests,
        "lean_coverage_line_pct": lean_coverage,
        "cross_engine_tests": tests_total - lean_tests,
        "logs_audited": exp01["replications"],
        "requests_per_log": exp05["requests_per_log"],
        "material_logs": exp01["material_logs"],
        "backfill_detection": three(exp01["detection"]["row_backfill"]["value"]),
        "replay_detection": three(exp01["detection"]["row_replay"]["value"]),
        "decision_detection": three(exp01["detection"]["decision"]["value"]),
        "backfill_false_alarms": three(exp01["false_alarms"]["row_backfill"]["value"]),
        "median_skew_share": four(exp01["skew_share"]["median"]),
        "max_skew_share": four(exp01["skew_share"]["max"]),
        "median_decision_flips": four(exp01["decision_flip_share"]["median"]),
        "not_checkable_share": three(
            exp01["verdicts_without_ingest_time"]["not-checkable"] / exp01["replications"]
        ),
        "passes_without_ingest_time": three(
            exp01["verdicts_without_ingest_time"]["parity-holds"] / exp01["replications"]
        ),
        "rate_spread": round(exp02["rate_spread"], 2),
        "severity_spread": round(exp02["severity_spread"], 1),
        "severity_shortest": four(shipped["severity"][shortest]),
        "severity_longest": four(shipped["severity"][longest]),
        "shortest_window": exp02["shortest_window"],
        "longest_window": exp02["longest_window"],
        "engine_rows": exp03["rows_compared"],
        "engine_exact_order_independent": three(
            exp03["exact_disagreement_on_order_independent"]["value"]
        ),
        "engine_exact_order_dependent": three(
            exp03["exact_disagreement_on_order_dependent"]["value"]
        ),
        "engine_worst_float": exp03["worst_float_feature"],
        "engine_worst_float_share": three(exp03["worst_float_share"]),
        "engine_at_tolerance": three(exp03["disagreement_at_configured_tolerance"]["value"]),
        "smallest_clean_tolerance": exp03["smallest_tolerance_with_no_disagreement"],
        "ulp_exact_alarm": three(
            exp04["representational_alarms_at_exact"]["row_backfill"]["value"]
        ),
        "ulp_tolerant_alarm": three(
            exp04["representational_alarms_at_tolerance"]["row_backfill"]["value"]
        ),
        "precision_at_declared": three(
            exp04["precision_by_prevalence"]["row_replay"][str(exp04["declared_prevalence"])]
        ),
        "declared_prevalence": exp04["declared_prevalence"],
        "resolution_floor": four(exp04["resolution_floor"]),
        "sample_that_always_fires": exp05["smallest_sample_that_always_fires"],
        "sample_requests_needed": int(
            round(exp05["smallest_sample_that_always_fires"] * exp05["requests_per_log"])
        ),
        "sample_at_ten_percent": three(exp05["fired_by_sample"]["0.1"]["value"]),
        "sample_at_one_percent": three(exp05["fired_by_sample"]["0.01"]["value"]),
        "true_skew_median_for_sampling": four(exp05["true_skew_share"]["median"]),
    }

    small, large = bench["rows"][0], bench["rows"][-1]
    metrics["bench_repeats"] = bench["repeats"]
    metrics["bench_python"] = bench["hardware"]["python"]
    metrics["bench_smallest_entities"] = small["entities"]
    metrics["bench_largest_entities"] = large["entities"]
    metrics["bench_events_largest"] = large["events"]
    metrics["bench_offline_small_ms"] = ms(small["offline_p50_ms"])
    metrics["bench_offline_large_ms"] = ms(large["offline_p50_ms"])
    metrics["bench_replay_large_ms"] = ms(large["replay_p50_ms"])
    metrics["bench_replay_ratio"] = large["replay_over_offline"]
    metrics["bench_linearity"] = bench["linearity"]

    # Table cells. Each is guarded by the weaker claim that the value appears as a
    # table cell, because an anchor that also pinned the row label would need the
    # README to be generated rather than written.
    for name, entry in exp01["detection"].items():
        metrics[f"cell_detect_{name}"] = three(entry["value"])
    for name, entry in exp01["false_alarms"].items():
        metrics[f"cell_alarm_{name}"] = three(entry["value"])
    for row in exp02["by_share"]:
        key = str(row["late_share"]).replace(".", "_")
        for window in exp02["windows"]:
            metrics[f"cell_rate_{key}_{window}"] = four(row["rate"][f"count_{window}"])
            severity = row["severity"][f"count_{window}"]
            if severity is not None:
                metrics[f"cell_sev_{key}_{window}"] = four(severity)
    for tolerance, entry in exp03["by_tolerance"].items():
        key = tolerance.replace(".", "_").replace("-", "m").replace("+", "p")
        for feature, rate in entry.items():
            # Four decimals rather than three, because the 1e-15 row is where the
            # disagreement is smallest and rounding it to three would publish a
            # zero for a row whose whole purpose is to show a non zero.
            metrics[f"cell_tol_{key}_{feature}"] = four(rate["value"])
    for sample, entry in exp05["fired_by_sample"].items():
        metrics[f"cell_sample_{sample.replace('.', '_')}"] = three(entry["value"])
    for row in bench["rows"]:
        key = row["entities"]
        metrics[f"cell_bench_{key}_events"] = row["events"]
        metrics[f"cell_bench_{key}_offline"] = ms(row["offline_p50_ms"])
        metrics[f"cell_bench_{key}_offline_p95"] = ms(row["offline_p95_ms"])
        metrics[f"cell_bench_{key}_replay"] = ms(row["replay_p50_ms"])
        metrics[f"cell_bench_{key}_ratio"] = row["replay_over_offline"]

    for name in metrics:
        if name.startswith("cell_"):
            ANCHORS[name] = CELL_ANCHOR

    vacuous = sorted(
        name for name in metrics if any("{}" not in phrase for phrase in ANCHORS.get(name, ["{}"]))
    )
    if vacuous:
        raise SystemExit(
            "every anchor phrase must contain a placeholder, otherwise it matches any "
            "value. Offending metrics: " + ", ".join(vacuous)
        )

    missing_anchors = sorted(set(metrics) - set(ANCHORS))
    if missing_anchors:
        raise SystemExit(
            "every metric needs at least one anchor phrase, missing for: "
            + ", ".join(missing_anchors)
        )
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-experiments", action="store_true")
    args = parser.parse_args(argv)

    metrics = build_metrics(skip_tests=args.skip_tests, skip_experiments=args.skip_experiments)
    payload = {
        "metrics": metrics,
        "anchors": {name: ANCHORS[name] for name in metrics},
        "checked_documents": [
            "README.md",
            "docs/adr/ADR-001-the-third-computation-and-why-it-exists.md",
            "docs/adr/ADR-002-record-the-ingest-time-or-return-not-checkable.md",
            "docs/adr/ADR-003-two-engines-and-why-one-is-optional.md",
            "docs/adr/ADR-004-the-warm-up-period-is-part-of-the-corpus.md",
            "docs/adr/ADR-005-one-tolerance-cannot-serve-both-kinds-of-aggregate.md",
        ],
        # Checked when present, skipped when not. The defense guide is an
        # interview document rather than a deliverable, so a public checkout
        # may reasonably not carry it, and CI should not fail for that.
        "optional_documents": ["docs/defense-guide.md"],
        "note": "every value here is produced by running the suite and the five experiments",
    }
    destination = DOCS / "metrics.json"
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {destination.relative_to(REPO)} with {len(metrics)} metrics")
    for name, value in metrics.items():
        if not name.startswith("cell_"):
            print(f"  {name:<34} {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
