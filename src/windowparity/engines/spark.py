"""The same three feature computations, in Spark, so parity has a second axis.

This exists because "the offline job is Spark and the serving path is Python" is
the most common shape of a training and serving skew, and a repository about
parity that computed both sides with the same library would be measuring nothing
about engines at all.

pyspark is imported inside the functions rather than at module scope. A module
scope import would break `pip install windowparity` for anyone who does not want a
JVM, and a hygiene test walks the syntax tree to assert it stays that way.

Two configuration details are defensive rather than decorative, and both cost real
time to discover.

`spark.pyspark.python` is pinned to the interpreter that is running, because Spark
launches its Python workers from whatever `python3` resolves to on PATH. In a
virtual environment that is frequently a different minor version from the driver,
and the failure is a `PYTHON_VERSION_MISMATCH` raised from inside a task rather
than at session start, which reads as a data problem.

The join is a range join, expressed as a join on entity followed by a filter on
the window bounds. Spark has no window frame that expresses "events within N days
before this row's request time, from a different table", so writing it as a range
join is not a naive translation of the pandas version, it is the operation. It is
also the reason the benchmark shows Spark losing to pandas at this data size,
which is a finding worth publishing rather than an embarrassment to hide.
"""

from __future__ import annotations

import sys

from ..config import Policy
from ..errors import EngineUnavailable, UsageError
from ..events import HOURS_PER_DAY, EventLog
from ..features import (
    MODE_ONLINE_REPLAY,
    MODES,
    FeatureFrame,
    feature_name,
)

APP_NAME = "windowparity"


def spark_available() -> bool:
    """Whether the spark extra can be imported at all.

    Deliberately does not start a session. Starting one costs seconds and can
    succeed on a machine where a later stage fails, so a caller asking "is this
    installed" gets an import answer and a caller asking "does it run" runs it.
    """
    try:
        import pyspark  # noqa: F401
    except ImportError:
        return False
    return True


def require_spark() -> None:
    if not spark_available():
        raise EngineUnavailable(
            "the spark engine needs the spark extra and a JVM. Install it with: "
            'pip install -e ".[spark]" and make sure `java -version` works'
        )


def session(master: str = "local[2]"):
    """Build a local session with the settings that make it reproducible."""
    require_spark()
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.master(master)
        .appName(APP_NAME)
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "4")
        # See the module docstring. Without this the workers can be launched from
        # a different interpreter than the driver and the task fails with a
        # version mismatch that looks like a data error.
        .config("spark.pyspark.python", sys.executable)
        .config("spark.pyspark.driver.python", sys.executable)
    )
    built = builder.getOrCreate()
    built.sparkContext.setLogLevel("ERROR")
    return built


def compute_spark(log: EventLog, policy: Policy, mode: str, *, spark=None) -> FeatureFrame:
    """Compute every configured feature for every request, in Spark.

    Returns a pandas frame, because the comparison is against a pandas frame and
    collecting is the honest place to pay that cost rather than hiding it inside
    a comparison function.
    """
    if mode not in MODES:
        raise UsageError(f"unknown mode {mode!r}, expected one of {list(MODES)}")
    require_spark()
    from pyspark.sql import functions as F

    owned = spark is None
    active = spark if spark is not None else session()
    try:
        events = active.createDataFrame(log.frame)
        requests = active.createDataFrame(log.requests)

        joined = requests.join(events, on="entity_id", how="left")
        if mode == MODE_ONLINE_REPLAY:
            joined = joined.filter(
                F.col("ingest_time").isNull() | (F.col("ingest_time") <= F.col("request_time"))
            )

        aggregated = requests.select("entity_id")
        for window in policy.windows:
            span = window * HOURS_PER_DAY
            inside = joined.filter(
                F.col("event_time").isNull()
                | (
                    (F.col("event_time") <= F.col("request_time"))
                    & (F.col("event_time") > F.col("request_time") - F.lit(span))
                )
            )
            expressions = []
            for aggregate in policy.aggregates:
                name = feature_name(aggregate, window)
                if aggregate == "count":
                    expressions.append(F.count("amount").cast("double").alias(name))
                elif aggregate == "sum_amount":
                    expressions.append(F.sum("amount").alias(name))
                elif aggregate == "mean_amount":
                    expressions.append(F.avg("amount").alias(name))
                elif aggregate == "max_amount":
                    expressions.append(F.max("amount").alias(name))
            grouped = inside.groupBy("entity_id").agg(*expressions)
            aggregated = aggregated.join(grouped, on="entity_id", how="left")

        collected = aggregated.orderBy("entity_id").toPandas()
    finally:
        # Only when this function built the session. A caller that passed one in
        # owns its lifetime, and stopping a shared session here would break the
        # next call in a way that looks like a Spark problem.
        if owned:  # pragma: no cover - the tests always pass a shared session
            active.stop()

    # A `sum` over no rows is null in Spark and NaN in the pandas implementation,
    # and a `count` over no rows is zero in both. Aligning the null convention
    # here rather than in the comparison keeps the comparison ignorant of which
    # engine produced which frame, which is what makes it a fair test.
    frame = collected.reindex(columns=["entity_id", *_ordered_names(policy)])
    for window in policy.windows:
        name = feature_name("count", window)
        if name in frame.columns:
            frame[name] = frame[name].fillna(0.0)
    return FeatureFrame(frame=frame, mode=mode, engine="spark")


def _ordered_names(policy: Policy) -> list[str]:
    return [
        feature_name(aggregate, window)
        for window in policy.windows
        for aggregate in policy.aggregates
    ]
