PY ?= python3

.PHONY: help install lint test spark-test full-test experiments bench charts receipts verify verify-lean evidence pdf clean

help:
	@echo "install      editable install with the dev extra"
	@echo "lint         ruff check and format check"
	@echo "test         pytest with coverage, writing reports/"
	@echo "spark-test   the cross engine tests, which need the spark extra and a JVM"
	@echo "full-test    both suites together, which is where the published coverage comes from"
	@echo "experiments  re-run all five, writing docs/experiments/*.json"
	@echo "bench        time the three feature computations at five log sizes"
	@echo "charts       redraw the cost chart from the benchmark json"
	@echo "receipts     re-measure every figure, then check it against the documents"
	@echo "verify       lint, both suites, receipts. Needs the spark extra and a JVM"
	@echo "verify-lean  lint and the lean suite, for a machine with no JVM"
	@echo "evidence     diagram, screenshots, demo video and the README image check."
	@echo "             Needs the evidence extra: pip install -e '.[evidence]'"
	@echo "pdf          lay out the defense guide for offline reading"
	@echo "delta        what moved since the last release, read out of the tag"

install:
	$(PY) -m pip install -e ".[dev]"

lint:
	$(PY) -m ruff check src tests tools experiments benchmark
	$(PY) -m ruff format --check src tests tools experiments benchmark

# The spark marker is deselected here rather than in addopts, so the lean install
# runs everything it can and the cross engine tests are one explicit target away.
test:
	$(PY) -m pytest -q -m "not spark" --junitxml=reports/junit-lean.xml \
		--cov=windowparity --cov-report=json:reports/coverage-lean.json \
		--cov-report=xml:reports/coverage.xml --cov-report=term-missing

spark-test:
	$(PY) -m pytest -q -m spark

# The run that produces the published coverage number, because it is the one that
# exercises the Spark engine. Needs the spark extra and a JVM.
full-test:
	$(PY) -m pytest -q --junitxml=reports/junit-full.xml \
		--cov=windowparity --cov-report=json:reports/coverage-full.json

experiments:
	$(PY) experiments/exp01_the_check_that_cannot_fail.py
	$(PY) experiments/exp02_where_lateness_lands.py
	$(PY) experiments/exp03_the_tolerance_that_cannot_serve_both.py
	$(PY) experiments/exp04_false_alarms_and_prevalence.py
	$(PY) experiments/exp05_what_the_ingest_column_buys.py

bench:
	$(PY) benchmark/bench_features.py

# Reads benchmark/results/feature_latency.json rather than timing anything, so the
# chart and the README table can never disagree about a number.
charts:
	$(PY) benchmark/plot_results.py

# Reads the reports that `make test` produced rather than running pytest again,
# so a red test surfaces as a failing test target and not as a traceback from a
# metrics script.
receipts:
	$(PY) tools/collect_metrics.py --skip-tests
	$(PY) tools/check_numbers.py --strict

# `verify` needs the spark extra and a JVM, and that is stated rather than
# discovered: one of the five experiments is the cross engine one, and it refuses
# to run on a single engine rather than publishing a disagreement rate of zero.
# `verify-lean` is what a machine without a JVM can check.
verify: lint test full-test receipts

verify-lean: lint test

evidence:
	$(PY) tools/render_diagram.py
	$(PY) tools/capture_screenshots.py
	$(PY) tools/record_demo.py
	$(PY) tools/check_readme.py README.md

# Reads docs/metrics.json out of the newest v* tag and compares it against the
# working tree. Needs tags in the checkout: git fetch --tags. A release whose
# figures all held is a release that changed how the work is checked rather than
# what it found, and this is what lets a CHANGELOG say so checkably.
delta:
	$(PY) tools/compare_releases.py
	$(PY) tools/compare_releases.py --check CHANGELOG.md

pdf:
	$(PY) tools/build_pdf.py docs/defense-guide.md

clean:
	rm -rf reports .cache .pytest_cache .ruff_cache spark-warehouse metastore_db derby.log
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
