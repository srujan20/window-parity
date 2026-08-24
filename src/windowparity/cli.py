"""The commands, and the exit codes they carry.

Exit codes are the interface. A tool that communicates through stdout and always
returns zero cannot be a build step, and the distinction this repository is about
is precisely a distinction between exit codes: 0 for a parity that holds, 2 for a
parity that could not be checked, and never the first when it is the second.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .audit import audit, check_names
from .checks import disagreements
from .config import AGGREGATES, load_policy
from .errors import PolicyError, UnanswerableError, UsageError, WindowParityError
from .events import build_event_log
from .features import MODE_OFFLINE, MODE_ONLINE_REPLAY, compute, feature_names
from .report import html_report, json_report, text_report

EXIT_UNANSWERABLE = 3
EXIT_USAGE = 4


def command_plan(args: argparse.Namespace) -> int:
    """What this configuration will compute, before it computes anything."""
    policy = load_policy(args.policy)
    print(f"windowparity {__version__}, policy from {policy.source}")
    print()
    print(f"log: {policy.events.entities} entities over {policy.events.days} days")
    print(
        f"     lateness {policy.lateness.late_share:.4g} of events, "
        f"mean lag {policy.lateness.mean_lag_hours:.4g}h, capped at "
        f"{policy.lateness.max_lag_hours:.4g}h"
    )
    print(f"     warm up {policy.warm_up_days} days, so no request sees a partial window")
    print()
    print("features")
    for name in feature_names(policy):
        aggregate = name.rsplit("_", 1)[0]
        exact = " exact across engines by construction" if aggregate == "count" else ""
        print(f"  {name:<16}{exact}")
    print()
    print("checks, and what each one is a function of")
    from .checks import CHECKS

    for name in check_names():
        print(f"  {name:<14}{CHECKS[name].__doc__.splitlines()[0]}")
    print()
    print("engines")
    from .engines.spark import spark_available

    print("  pandas          always available")
    print(
        "  spark           "
        + ("installed" if spark_available() else "not installed, needs the spark extra")
    )
    return 0


def command_audit(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy)
    log = build_event_log(policy, seed=args.seed, late_share=args.late_share)
    result = audit(log, policy, has_ingest_time=not args.no_ingest_time)
    print(text_report(result, policy), end="")
    if args.html:
        Path(args.html).write_text(html_report(result, policy), encoding="utf-8")
        print(f"\nwrote {args.html}")
    if args.json:
        Path(args.json).write_text(json_report(result, policy), encoding="utf-8")
        print(f"wrote {args.json}")
    return result.verdict.exit_code


def command_engines(args: argparse.Namespace) -> int:
    """Compute the same features in both engines and compare them exactly."""
    from .engines.spark import compute_spark, require_spark, session

    policy = load_policy(args.policy)
    require_spark()
    log = build_event_log(policy, seed=args.seed, late_share=args.late_share)
    mode = MODE_ONLINE_REPLAY if args.mode == "online_replay" else MODE_OFFLINE

    pandas_frame = compute(log, policy, mode)
    spark = session(args.master)
    try:
        spark_frame = compute_spark(log, policy, mode, spark=spark)
    finally:
        spark.stop()

    tolerant = disagreements(pandas_frame.frame, spark_frame.frame, policy)
    exact_policy = _with_zero_tolerance(policy)
    exact = disagreements(pandas_frame.frame, spark_frame.frame, exact_policy)

    print(f"pandas against spark, mode {mode}, seed {args.seed}")
    print(f"  {'feature':<16}{'exact':>10}{'at tolerance':>15}")
    for name in sorted(tolerant):
        print(f"  {name:<16}{exact[name].mean():>10.4f}{tolerant[name].mean():>15.4f}")
    print()
    print(
        "  count and max agree exactly because counting and taking a maximum do not "
        "depend on summation order. The float aggregates do."
    )
    worst = max(tolerant, key=lambda name: tolerant[name].mean())
    return 1 if tolerant[worst].mean() > policy.parity.max_disagreement_share else 0


def _with_zero_tolerance(policy):
    from dataclasses import replace

    return replace(policy, parity=replace(policy.parity, relative_tolerance=0.0))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="windowparity",
        description="Audit training and serving parity for windowed features.",
    )
    parser.add_argument("--version", action="version", version=f"windowparity {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan = subparsers.add_parser("plan", help="what this configuration will compute")
    plan.add_argument("--policy", help="path to a policy YAML file")
    plan.set_defaults(handler=command_plan)

    audit_parser = subparsers.add_parser("audit", help="run every check on one log")
    audit_parser.add_argument("--seed", type=int, default=11, help="log seed (default 11)")
    audit_parser.add_argument(
        "--late-share",
        type=float,
        default=None,
        dest="late_share",
        help="override the policy's lateness. 0 is the exact anchor: nothing late",
    )
    audit_parser.add_argument(
        "--no-ingest-time",
        action="store_true",
        dest="no_ingest_time",
        help="model a feature store that records only event time",
    )
    audit_parser.add_argument("--policy", help="path to a policy YAML file")
    audit_parser.add_argument("--html", help="write the HTML report here")
    audit_parser.add_argument("--json", help="write a JSON summary here")
    audit_parser.set_defaults(handler=command_audit)

    engines = subparsers.add_parser(
        "engines", help="compute the same features in pandas and spark and compare"
    )
    engines.add_argument("--seed", type=int, default=11)
    engines.add_argument("--late-share", type=float, default=None, dest="late_share")
    engines.add_argument("--mode", default=MODE_OFFLINE, choices=[MODE_OFFLINE, MODE_ONLINE_REPLAY])
    engines.add_argument("--master", default="local[2]")
    engines.add_argument("--policy", help="path to a policy YAML file")
    engines.set_defaults(handler=command_engines)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except UnanswerableError as error:
        print(f"cannot answer: {error}", file=sys.stderr)
        return EXIT_UNANSWERABLE
    except (UsageError, PolicyError) as error:
        print(f"usage: {error}", file=sys.stderr)
        return EXIT_USAGE
    except WindowParityError as error:  # pragma: no cover - defensive
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE


__all__ = ["AGGREGATES", "build_parser", "main"]
