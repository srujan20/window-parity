"""Entry point for `python -m windowparity`.

Excluded from coverage rather than left red. It is exercised by a subprocess test
in `tests/test_edges.py`, and a subprocess runs in its own interpreter where the
coverage measurement in this one cannot see it. Marking it is more honest than
either lowering the floor or writing a test that imports it and never runs it.
"""

from .cli import main

raise SystemExit(main())  # pragma: no cover
