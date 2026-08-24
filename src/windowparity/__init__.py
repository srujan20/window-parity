"""A training and serving parity audit for windowed features.

The claim this package exists to measure: a parity test run over a backfill
compares two computations of the same historical table, so it cannot detect the
one skew a windowed feature actually has, which is that the online value was
computed from the events that had arrived rather than the events that had
happened.
"""

__version__ = "0.1.0"
