"""Text and HTML reports, with what each check could see printed above its verdict.

The ordering is the argument. Every report puts the `reads` column next to the
result, because a check that passed while unable to see the thing you care about
is not the same event as a check that passed having looked. Printing the verdict
first and the capability second would reproduce the mistake this tool exists to
catch.

The HTML is hand written rather than templated through a library, for one reason
that matters and one that does not. The one that matters: the screenshots in the
README are captured from this output by a headless browser that frames on named
headings and asserts a contrast ratio on the verdict badge, so the heading ids and
the badge colours are part of the contract rather than styling. The one that does
not: a templating dependency for four hundred lines of markup is not worth the
install.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass

from .audit import AuditResult, Verdict
from .config import Policy

BADGE_COLOURS = {
    # Foreground and background per verdict. Chosen and then measured: the
    # capture script computes the contrast ratio of the rendered badge and fails
    # the run below 4.5, so these are not decorative choices.
    Verdict.HOLDS: ("#0b3d2c", "#d6f3e6"),
    Verdict.SKEW: ("#5c1111", "#fbdcdc"),
    Verdict.NOT_CHECKABLE: ("#4a3708", "#fdf0d3"),
}

VERDICT_SENTENCE = {
    Verdict.HOLDS: "Every check that could run did run, and none of them fired.",
    Verdict.SKEW: "At least one check fired. The rows below name which, and on what.",
    Verdict.NOT_CHECKABLE: (
        "The checks that ran all passed, and the checks that would have detected a "
        "lateness skew could not run, because this log carries no ingest time. This "
        "is not a pass."
    ),
}


@dataclass(frozen=True)
class ReportContext:
    result: AuditResult
    policy: Policy


def text_report(result: AuditResult, policy: Policy) -> str:  # noqa: ARG001
    lines: list[str] = []
    add = lines.append
    add(f"verdict: {result.verdict.value}")
    add(f"exit code: {result.verdict.exit_code}, seed {result.seed}")
    add("")
    add(VERDICT_SENTENCE[result.verdict])
    add("")

    add("what each check decided, and what it was able to read")
    add(f"  {'check':<14}{'fired':>7}{'statistic':>12}{'threshold':>11}  reads")
    for name, check in result.checks.items():
        add(
            f"  {name:<14}{str(check.fired):>7}{check.statistic:>12.6f}"
            f"{check.threshold:>11.4g}  {check.reads}"
        )
    for name in result.skipped:
        add(f"  {name:<14}{'skipped':>7}{'':>12}{'':>11}  no ingest time in this log")
    add("")

    add("what actually happened, which a real audit does not have")
    truth = result.truth
    add(f"  requests where serving read a different value : {truth.skew_share:.4f}")
    add(f"  requests where the decision differed          : {truth.decision_flips:.4f}")
    add(f"  material at the configured threshold          : {truth.material}")
    if truth.everything_on_time:
        add("  nothing was late, so the two sides are identical by construction")
    add("")

    backfill = result.checks.get("row_backfill")
    if backfill is not None:
        add("the row this report exists for")
        add(
            f"  the backfill parity check compared {truth.skew_share:.4f} of skewed requests "
            f"and reported a disagreement share of {backfill.statistic:.6f}"
        )
        add(
            "  both of its sides are computed from the same historical table, so on a "
            "windowed feature it cannot report anything else"
        )
    return "\n".join(lines) + "\n"


def html_report(result: AuditResult, policy: Policy) -> str:  # noqa: ARG001
    foreground, background = BADGE_COLOURS[result.verdict]
    truth = result.truth
    rows = []
    for name, check in result.checks.items():
        state = "fired" if check.fired else "silent"
        css = "fired" if check.fired else "silent"
        rows.append(
            f'<tr><td class="name">{html.escape(name)}</td>'
            f'<td class="{css}">{state}</td>'
            f"<td class='num'>{check.statistic:.6f}</td>"
            f"<td class='num'>{check.threshold:.4g}</td>"
            f"<td>{html.escape(check.reads)}</td></tr>"
        )
    for name in result.skipped:
        rows.append(
            f'<tr><td class="name">{html.escape(name)}</td>'
            f'<td class="skipped">skipped</td><td class="num">&mdash;</td>'
            f'<td class="num">&mdash;</td><td>no ingest time in this log</td></tr>'
        )

    per_feature = "".join(
        f"<tr><td class='name'>{html.escape(name)}</td><td class='num'>{share:.4f}</td></tr>"
        for name, share in sorted(truth.per_feature_share.items())
    )

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>windowparity audit, seed {result.seed}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ background:#ffffff; color:#14171a; margin:0; padding:32px 40px;
         font:15px/1.55 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
  h1 {{ font-size:20px; margin:0 0 4px; }}
  h2 {{ font-size:15px; margin:28px 0 8px; color:#3d4348; letter-spacing:.01em; }}
  .badge {{ display:inline-block; padding:6px 14px; border-radius:6px; font-weight:650;
            color:{foreground}; background:{background}; }}
  .lead {{ max-width:60em; color:#3d4348; margin:10px 0 0; }}
  table {{ border-collapse:collapse; margin-top:6px; }}
  th, td {{ padding:6px 14px 6px 0; text-align:left; border-bottom:1px solid #eceff1; }}
  th {{ color:#5b636b; font-weight:600; font-size:13px; }}
  td.num {{ font-variant-numeric:tabular-nums;
            font-family:ui-monospace, Menlo, Consolas, monospace; }}
  td.name {{ font-family:ui-monospace, Menlo, Consolas, monospace; }}
  .fired {{ color:#8c1d1d; font-weight:650; }}
  .silent {{ color:#3d4348; }}
  .skipped {{ color:#7a5a10; font-weight:650; }}
  .note {{ max-width:60em; color:#5b636b; margin-top:10px; }}
</style></head><body>
<h1>Training and serving parity, windowed features</h1>
<p><span class="badge">{html.escape(result.verdict.value)}</span>
   &nbsp;exit code {result.verdict.exit_code}, seed {result.seed}</p>
<p class="lead">{html.escape(VERDICT_SENTENCE[result.verdict])}</p>

<h2 id="checks">What each check decided, and what it was able to read</h2>
<table><thead><tr><th>check</th><th>result</th><th>statistic</th><th>threshold</th>
<th>reads</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<p class="note">The right hand column is the argument. Three of these checks are
functions of two frames computed from the same historical table, so a skew that
exists only between what had happened and what had arrived is outside what they
are functions of.</p>

<h2 id="truth">What actually happened, which a real audit does not have</h2>
<table><tbody>
<tr><td>requests where serving read a different value</td>
    <td class="num">{truth.skew_share:.4f}</td></tr>
<tr><td>requests where the decision differed</td>
    <td class="num">{truth.decision_flips:.4f}</td></tr>
<tr><td>material at the configured threshold</td>
    <td class="num">{truth.material}</td></tr>
</tbody></table>

<h2 id="per-feature">Where the skew landed, by feature</h2>
<table><thead><tr><th>feature</th><th>share of requests skewed</th></tr></thead>
<tbody>{per_feature}</tbody></table>
<p class="note">The rate is nearly flat across window lengths and the severity is
not. A one day count loses a third of itself to one late event; a thirty day count
loses a percent of itself to the same event. A parity report that quotes only the
disagreement rate has chosen the least informative summary available.</p>
</body></html>
"""


def json_report(result: AuditResult, policy: Policy) -> str:
    payload = result.as_dict()
    payload["policy_source"] = policy.source
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"
