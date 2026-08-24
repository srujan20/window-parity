# ADR-003: Two engines, and pyspark is an optional extra that CI really runs

Status: accepted

## Context

"The offline job is Spark and the serving path is Python" is the most common shape
of a training and serving skew, so a repository about parity that computed both
sides with one library would be measuring nothing about engines at all.

Against that: pyspark is a large dependency that needs a JVM. Making it a runtime
requirement would mean a team cannot `pip install windowparity` into a serving
image to audit their own pipeline, which is the main way this tool would be used.

## Decision

Spark is a real second engine, behind an optional extra, imported only at call
time, and exercised for real in CI.

`src/windowparity/engines/spark.py` imports pyspark inside its functions.
`tests/test_repo_hygiene.py` walks the syntax tree of every module under `src` and
fails on a module scope import of it, so the lean install cannot rot. A second
hygiene test makes pyspark unimportable and asserts that `spark_available()` still
answers and `require_spark()` raises with the extra named.

The cross engine tests carry a `spark` marker rather than a conditional skip. A
conditional skip on an import is how a suite quietly stops testing the thing it
was written for: it goes green on a machine without the dependency and nobody
notices for a year. The marker means `make test` runs what a lean install can run,
`make spark-test` runs the rest, and neither one silently does less than it says.

Two coverage numbers are published for the same reason. **99.9 percent line
coverage** with the engine tests, and **90.3 percent without it**, over **99 tests**
of which **9 cross engine tests** need the extra. Quoting only the first would hide
that the lean install is less covered; quoting only the second would hide a module
that is genuinely tested.

## Consequences

The session builder pins `spark.pyspark.python` to the running interpreter. Spark
launches its Python workers from whatever `python3` resolves to on PATH, which in
a virtual environment is frequently a different minor version from the driver, and
the failure is a `PYTHON_VERSION_MISMATCH` raised from inside a task rather than at
session start. It reads as a data error and it is a path error. That cost an hour
and the fix is one line, so it is one line with a paragraph above it.

The Spark implementation is a range join rather than a window frame, because Spark
has no frame that expresses "events within N days before this row's request time,
from a different table". That is the operation rather than a naive translation.

## Alternatives rejected

**Write the Spark path and never run it.** An earlier project in this portfolio had
to do exactly that, because the model weights host was unreachable from the build
environment, and it was disclosed rather than hidden. Here the JVM is available, so
declining to run it would have been a choice rather than a constraint, and an
unrun engine cannot produce the cross engine result in ADR-005.

**Make pyspark a runtime dependency.** It would make the cross engine claim easier
to verify and the tool much harder to adopt. The hygiene tests exist so the second
half of that trade is not quietly lost.

**Use a third engine, or DuckDB, as a tiebreaker.** Two engines are enough to show
that the exactness of an aggregate is a property of the aggregate rather than of
the implementation. A third would add install surface without adding an argument.
