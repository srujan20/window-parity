"""Photograph the real HTML report with Chromium, and check it is legible.

Three rules, each from a failure on an earlier project.

Frame by heading, not by pixel offset. The tool scrolls to a named h2, reads its
document offset, and clips from there to the next named heading. A hard coded
crop drifts silently the first time a paragraph gets longer, and then the README
shows half a table. A missing heading fails the run, because it means the report
changed shape and the shot is now meaningless.

Pass full_page even when a clip is given. Without it Chromium clamps the clip to
the viewport and every shot comes out exactly one viewport tall with the bottom
of the section missing.

Read back the computed style of the verdict badge and fail if it is invisible. A
badge class and a table cell class once collided at equal specificity, the later
rule won, and the verdict rendered green on green. The Python was correct, the
HTML was correct, the tests passed, and the headline number was invisible. A
screenshot tool is the only thing in the pipeline that can see pixels.

Usage:
    python tools/capture_screenshots.py
"""

from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[1]
SHOTS = REPO / "docs" / "screenshots"
BUILD = REPO / ".cache" / "reports"

VIEWPORT = {"width": 1120, "height": 900}
SCALE = 2

SHOT_PLAN = (
    {
        "name": "audit-skew-detected",
        "report": "skewed",
        "from_heading": "What each check decided, and what it was able to read",
        "to_heading": "What actually happened, which a real audit does not have",
        "caption": "Five checks on one log, with what each one could read beside its verdict",
    },
    {
        "name": "audit-truth",
        "report": "skewed",
        "from_heading": "What actually happened, which a real audit does not have",
        "to_heading": "Where the skew landed, by feature",
        "caption": "The truth a real audit does not have, which is what grades the checks",
    },
    {
        "name": "audit-per-feature",
        "report": "skewed",
        "from_heading": "Where the skew landed, by feature",
        "to_heading": None,
        "caption": "The same rate across every window, and severity that is not the same at all",
    },
    {
        "name": "audit-not-checkable",
        "report": "blind",
        "from_heading": "What each check decided, and what it was able to read",
        "to_heading": "What actually happened, which a real audit does not have",
        "caption": (
            "A log with no ingest time: the strongest checks skipped, exit 2 rather than 0"
        ),
    },
)


def build_reports() -> dict[str, Path]:
    """Produce the real reports the shots are taken of.

    Two of them, and the second is the one the README is really about: the same
    log audited as a feature store with no ingest time column would see it, where
    the checks that could have found the skew are skipped and the verdict is
    `not-checkable` rather than a pass.
    """
    import sys

    sys.path.insert(0, str(REPO / "src"))

    from windowparity.audit import audit
    from windowparity.config import load_policy
    from windowparity.events import build_event_log
    from windowparity.report import html_report

    BUILD.mkdir(parents=True, exist_ok=True)
    policy = load_policy()
    log = build_event_log(policy, seed=11)

    skewed = BUILD / "skewed.html"
    skewed.write_text(html_report(audit(log, policy), policy), encoding="utf-8")

    blind = BUILD / "blind.html"
    blind.write_text(
        html_report(audit(log, policy, has_ingest_time=False), policy), encoding="utf-8"
    )
    return {"skewed": skewed, "blind": blind}


BADGE_PROBE = """() => {
  const badge = document.querySelector('.badge');
  if (!badge) return null;
  const style = getComputedStyle(badge);
  return {
    colour: style.color,
    background: style.backgroundColor,
    border: style.borderColor,
    visible: badge.offsetWidth > 0 && badge.offsetHeight > 0,
    text: badge.textContent.trim(),
  };
}"""

HEADING_PROBE = """(title) => {
  const found = Array.from(document.querySelectorAll('h2'))
    .find(node => node.textContent.trim() === title);
  if (!found) return null;
  const box = found.getBoundingClientRect();
  return {top: box.top + window.scrollY, height: document.body.scrollHeight};
}"""


def luminance(colour: str) -> float:
    numbers = [float(part) for part in colour.replace("rgba", "rgb").strip("rgb()").split(",")[:3]]
    channels = []
    for value in numbers:
        scaled = value / 255.0
        channels.append(scaled / 12.92 if scaled <= 0.03928 else ((scaled + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(foreground: str, background: str) -> float:
    first, second = luminance(foreground), luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def main() -> int:
    reports = build_reports()
    SHOTS.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, object]] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport=VIEWPORT, device_scale_factor=SCALE)
        badges: dict[str, dict[str, object]] = {}

        for name, path in reports.items():
            page.goto(path.resolve().as_uri())
            page.wait_for_load_state("load")
            badge = page.evaluate(BADGE_PROBE)
            if badge is None or not badge["visible"]:
                raise SystemExit(f"the verdict badge is missing or invisible in the {name} report")
            ratio = contrast(str(badge["colour"]), str(badge["background"]))
            if ratio < 4.5:
                raise SystemExit(
                    f"the verdict badge in the {name} report has a contrast ratio of "
                    f"{ratio:.2f}, below the 4.5 needed to read it"
                )
            badges[name] = {**badge, "contrast_ratio": round(ratio, 2)}

        for plan in SHOT_PLAN:
            path = reports[plan["report"]]
            page.goto(path.resolve().as_uri())
            page.wait_for_load_state("load")
            start = page.evaluate(HEADING_PROBE, plan["from_heading"])
            if start is None:
                raise SystemExit(
                    f"heading {plan['from_heading']!r} is gone, so the shot would be meaningless"
                )
            if plan["to_heading"] is None:
                end_top = start["height"]
            else:
                end = page.evaluate(HEADING_PROBE, plan["to_heading"])
                if end is None:
                    raise SystemExit(f"heading {plan['to_heading']!r} is gone")
                end_top = end["top"]
            top = max(start["top"] - 18, 0)
            height = max(end_top - top - 12, 80)
            destination = SHOTS / f"{plan['name']}.png"
            page.screenshot(
                path=str(destination),
                full_page=True,
                clip={"x": 40, "y": top, "width": VIEWPORT["width"] - 80, "height": height},
            )
            manifest.append(
                {
                    "image": str(destination.relative_to(REPO)),
                    "report": str(path.relative_to(REPO)),
                    "framed_by": [plan["from_heading"], plan["to_heading"]],
                    "caption": plan["caption"],
                    "device_scale_factor": SCALE,
                    "badge": badges[plan["report"]],
                    "bytes": destination.stat().st_size,
                }
            )
            print(f"wrote {destination.relative_to(REPO)} ({destination.stat().st_size} bytes)")

        browser.close()

    (SHOTS / "manifest.json").write_text(
        json.dumps({"shots": manifest}, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {(SHOTS / 'manifest.json').relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
