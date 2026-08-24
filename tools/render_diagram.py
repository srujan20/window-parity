"""Render the architecture diagram to a committed SVG.

Written by hand rather than through a diagramming library, for four reasons that
each cost time on other projects.

GitHub's lazily loaded Mermaid renderer sometimes reports "Unable to render rich
display" for a diagram that parses correctly everywhere else. There is nothing to
fix in the source and no way to fix it from the repository, so the diagram is
committed as an image instead.

A diagram with HTML labels is not well formed XML, because the labels end up
inside a foreignObject with unclosed br tags. It displays when injected into a
live page and fails silently as an img src, with naturalWidth 0 and nothing in
any console. This file emits text and tspan only.

An img src needs intrinsic dimensions. A percentage width with no height leaves a
browser without an aspect ratio and it picks a default.

A transparent background is not theme neutral. Node fills are light with dark
text either way, so an unfilled label comes out dark grey on near black in a dark
theme. One opaque rectangle covers the whole viewBox.

Usage:
    python tools/render_diagram.py
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

REPO = Path(__file__).resolve().parents[1]
OUTPUT = REPO / "docs" / "diagrams" / "architecture.svg"
MANIFEST = REPO / "docs" / "diagrams" / "manifest.json"

WIDTH = 1000
HEIGHT = 884
FONT = "-apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

INK = "#14171a"
MUTED = "#5b636b"
LINE = "#9aa2aa"
PAPER = "#ffffff"
PANEL = "#f2f4f6"
BLIND_FILL = "#fdf0d8"
BLIND_EDGE = "#e5c583"
SEEING_FILL = "#eef4ea"
SEEING_EDGE = "#b3cba4"
# Label inks, darker than the box edges so they clear a contrast ratio of 4.5
# against white. The edge colours do not, which is why they are not reused here.
BLIND_LABEL = "#7a5f16"
SEEING_LABEL = "#355c24"
DATA_FILL = "#e8eef5"
DATA_EDGE = "#a9bed4"
METHOD_FILL = "#ffffff"
METHOD_EDGE = "#8f9aa4"


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    width: int
    height: int
    title: str
    lines: tuple[str, ...] = ()
    fill: str = METHOD_FILL
    edge: str = METHOD_EDGE
    mono: bool = False

    @property
    def centre_x(self) -> int:
        return self.x + self.width // 2

    @property
    def bottom(self) -> int:
        return self.y + self.height


# The three computations. `EVENTS` is the input, and the three boxes under it are
# the whole argument: two of them are the same numbers and one of them is not.
EVENTS = Box(
    40,
    62,
    920,
    96,
    "The event log, with the two timestamps this repository is about",
    (
        "Every event carries an event_time, when it happened, and an ingest_time, when it became",
        "visible to a reader. Most feature stores record only the first. That single omission is",
        "why the parity check almost everyone ships cannot fail on a windowed feature.",
    ),
    fill=DATA_FILL,
    edge=DATA_EDGE,
)

OFFLINE = Box(
    40,
    212,
    290,
    186,
    "offline",
    (
        "every event whose",
        "event_time is inside",
        "the window",
        "",
        "correct about what",
        "happened",
    ),
    fill=DATA_FILL,
    edge=DATA_EDGE,
)

BACKFILL = Box(
    355,
    212,
    290,
    186,
    "online, over the backfill",
    (
        "the online code, run",
        "over the historical",
        "table. It filters on",
        "event_time, and every",
        "row is in front of it",
        "",
        "identical to offline",
    ),
    fill=BLIND_FILL,
    edge=BLIND_EDGE,
)

REPLAY = Box(
    670,
    212,
    290,
    186,
    "online, replayed",
    (
        "every event whose",
        "event_time is inside",
        "the window AND whose",
        "ingest_time is at or",
        "before the request",
        "",
        "correct about what",
        "was knowable",
    ),
    fill=SEEING_FILL,
    edge=SEEING_EDGE,
)

CHECKS = (
    Box(
        40,
        452,
        220,
        116,
        "schema",
        ("reads: names and dtypes", "", "blind to any value"),
        fill=BLIND_FILL,
        edge=BLIND_EDGE,
        mono=True,
    ),
    Box(
        275,
        452,
        220,
        116,
        "distribution",
        ("reads: two marginal", "distributions", "", "blind to a change that", "leaves them alone"),
        fill=BLIND_FILL,
        edge=BLIND_EDGE,
        mono=True,
    ),
    Box(
        510,
        452,
        220,
        116,
        "row_backfill",
        ("reads: two frames from", "the same table", "", "blind by construction"),
        fill=BLIND_FILL,
        edge=BLIND_EDGE,
        mono=True,
    ),
    Box(
        745,
        452,
        215,
        116,
        "row_replay",
        ("reads: an ingest time", "per event", "", "sees the skew"),
        fill=SEEING_FILL,
        edge=SEEING_EDGE,
        mono=True,
    ),
)

DECISION = Box(
    745,
    672,
    215,
    116,
    "decision",
    ("reads: the model, and", "both frames", "", "sees what a person did"),
    fill=SEEING_FILL,
    edge=SEEING_EDGE,
    mono=True,
)

VERDICTS = Box(
    40,
    672,
    690,
    116,
    "Three verdicts, and the third is the point",
    (
        "parity-holds, exit 0, only when every check that could run did run.",
        "skew-detected, exit 1.   not-checkable, exit 2, when the log carries no ingest time",
        "and the checks that would have found a lateness skew were skipped. That is not a pass.",
    ),
    fill=PANEL,
    edge=MUTED,
)


def element(parent: ElementTree.Element, tag: str, **attributes: object) -> ElementTree.Element:
    return ElementTree.SubElement(
        parent, tag, {key.replace("_", "-"): str(value) for key, value in attributes.items()}
    )


def text(
    parent: ElementTree.Element,
    x: int,
    y: int,
    content: str,
    *,
    size: float = 13,
    weight: str = "400",
    fill: str = INK,
    anchor: str = "start",
    family: str = FONT,
) -> None:
    node = element(
        parent,
        "text",
        x=x,
        y=y,
        fill=fill,
        font_size=size,
        font_weight=weight,
        font_family=family,
        text_anchor=anchor,
    )
    span = ElementTree.SubElement(node, "tspan")
    span.text = content


def draw_box(parent: ElementTree.Element, box: Box) -> None:
    element(
        parent,
        "rect",
        x=box.x,
        y=box.y,
        width=box.width,
        height=box.height,
        rx=6,
        fill=box.fill,
        stroke=box.edge,
        stroke_width=1.2,
    )
    text(parent, box.x + 14, box.y + 25, box.title, size=13.5, weight="650")
    for index, line in enumerate(box.lines):
        text(
            parent,
            box.x + 14,
            box.y + 46 + index * (17 if box.mono else 19),
            line,
            size=11.5,
            fill=MUTED,
            family=MONO if box.mono else FONT,
        )


def draw_arrow(parent: ElementTree.Element, x1: int, y1: int, x2: int, y2: int) -> None:
    element(
        parent,
        "line",
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
        stroke=LINE,
        stroke_width=1.2,
        marker_end="url(#arrow)",
    )


def build() -> ElementTree.Element:
    root = ElementTree.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": f"0 0 {WIDTH} {HEIGHT}",
            "width": str(WIDTH),
            "height": str(HEIGHT),
            "role": "img",
        },
    )
    element(root, "rect", x=0, y=0, width=WIDTH, height=HEIGHT, fill=PAPER)

    text(
        root,
        40,
        38,
        "Three computations of one windowed feature, and which checks tell them apart",
        size=16,
        weight="650",
    )

    draw_box(root, EVENTS)

    # The band between the log and the three computations carries the two
    # relationships this diagram exists to show, so it gets its own row rather
    # than labels squeezed into the gaps between boxes.
    text(root, 40, 190, "computed from the log", size=11, weight="600", fill=MUTED)
    first_gap = (OFFLINE.x + OFFLINE.width + BACKFILL.x) // 2
    second_gap = (BACKFILL.x + BACKFILL.width + REPLAY.x) // 2
    text(
        root,
        first_gap,
        184,
        "identical",
        size=11.5,
        weight="700",
        fill=BLIND_LABEL,
        anchor="middle",
    )
    text(root, first_gap, 200, "by construction", size=10, fill=BLIND_LABEL, anchor="middle")
    text(
        root,
        second_gap,
        184,
        "differs",
        size=11.5,
        weight="700",
        fill=SEEING_LABEL,
        anchor="middle",
    )
    text(root, second_gap, 200, "when events are late", size=10, fill=SEEING_LABEL, anchor="middle")

    for box in (OFFLINE, BACKFILL, REPLAY):
        draw_box(root, box)

    joint = OFFLINE.y + OFFLINE.height // 2
    element(
        root,
        "line",
        x1=OFFLINE.x + OFFLINE.width + 2,
        y1=joint,
        x2=BACKFILL.x - 2,
        y2=joint,
        stroke=BLIND_EDGE,
        stroke_width=3,
    )
    element(
        root,
        "line",
        x1=BACKFILL.x + BACKFILL.width + 2,
        y1=joint,
        x2=REPLAY.x - 2,
        y2=joint,
        stroke=SEEING_EDGE,
        stroke_width=3,
        stroke_dasharray="5 4",
    )

    band = OFFLINE.bottom + 30
    text(
        root,
        40,
        band,
        "the five checks, drawn under the pair each one compares",
        size=11,
        weight="600",
        fill=MUTED,
    )
    text(
        root,
        40,
        band + 18,
        "amber: a function of two frames equal by construction, so no lateness reaches it",
        size=10,
        fill=MUTED,
    )

    for box in CHECKS:
        draw_box(root, box)
        draw_arrow(root, box.centre_x, OFFLINE.bottom + 4, box.centre_x, box.y - 4)
    draw_box(root, DECISION)
    draw_box(root, VERDICTS)
    draw_arrow(root, CHECKS[3].centre_x, CHECKS[3].bottom + 2, DECISION.centre_x, DECISION.y - 4)
    for box in CHECKS[:3]:
        draw_arrow(root, box.centre_x, box.bottom + 2, box.centre_x, VERDICTS.y - 4)

    footer = VERDICTS.bottom + 30
    text(
        root,
        40,
        footer,
        "The dividing line is what each check is a function of, not how carefully it was written.",
        size=11,
        fill=MUTED,
    )
    text(
        root,
        40,
        footer + 19,
        "Nothing in the amber column reads an ingest time, so nothing in it can respond to one.",
        size=11,
        fill=MUTED,
    )
    text(
        root,
        40,
        footer + 42,
        "tools/render_diagram.py, text and tspan only, no foreignObject",
        size=10,
        fill=LINE,
        family=MONO,
    )
    return root


def main() -> int:
    svg = build()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    ElementTree.indent(svg, space="  ")
    payload = ElementTree.tostring(svg, encoding="unicode", xml_declaration=False)
    OUTPUT.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + payload + "\n", encoding="utf-8")

    # Parsing the file back is the check that matters: an img src silently fails
    # to load a document that is not well formed, with nothing in any console.
    ElementTree.parse(OUTPUT)
    MANIFEST.write_text(
        json.dumps(
            {
                "file": str(OUTPUT.relative_to(REPO)),
                "width": WIDTH,
                "height": HEIGHT,
                "generated_by": "tools/render_diagram.py",
                "labels": "text and tspan only, no foreignObject",
                "background": "one opaque rectangle covering the whole viewBox",
                "boxes": len(CHECKS) + 5,
                "bytes": OUTPUT.stat().st_size,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {OUTPUT.relative_to(REPO)} ({OUTPUT.stat().st_size} bytes, {WIDTH}x{HEIGHT})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
