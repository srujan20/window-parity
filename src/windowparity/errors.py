"""The three failure kinds this tool distinguishes, and why they are separate.

`UsageError` is the caller's mistake: an unknown aggregate, a window longer than
the log, a policy file that will not load. It exits 4 and the fix is to change the
invocation.

`UnanswerableError` is a question this tool cannot answer with the input it was
given: an event log with no ingest time column, two frames scored on different
request keys, a window with no warm up period behind it. It exits 3, and the
distinction from a clean pass is the point of the whole repository. A parity tool
that returns the same code for "the two sides agree" and "I could not compare
them" has a green tick that means nothing.

`EngineUnavailable` is a subclass of `UsageError` rather than a separate kind,
because a missing optional engine is an invocation problem with a known remedy.
It is separate from `UsageError` only so a caller can catch it and fall back
without swallowing a typo in an aggregate name.
"""

from __future__ import annotations


class WindowParityError(Exception):
    """Base for everything this package raises deliberately."""


class UsageError(WindowParityError):
    """The invocation was wrong. Exit 4."""


class EngineUnavailable(UsageError):
    """A requested engine is not installed. Exit 4, with the extra named."""


class UnanswerableError(WindowParityError):
    """The comparison cannot be made with this input. Exit 3."""


class PolicyError(UsageError):
    """The policy file is missing, malformed, or contains an impossible value."""
