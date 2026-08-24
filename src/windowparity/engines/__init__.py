"""Alternative engines for the same feature computation.

Each one is behind an optional extra and is imported lazily. The package's
runtime dependencies are numpy, pandas, scipy and a YAML parser, and a hygiene
test asserts that nothing under `src` imports an engine at module scope.
"""
