# ---------------------------------------------------------------------------
# stats_framework — statistical validation of trading strategies
#
# Implements the four-step development process (in-sample excellence, in-sample
# permutation test, walk-forward, walk-forward permutation test) built on
# Timothy Masters' permutation methodology.
#
# The Dutch theory note in sandbox/statistisch_toetsingsraamwerk_NL.md is the
# reference for WHY each piece exists; stats_framework.md documents HOW this
# package implements it.
#
# Tier separation (the load-bearing design decision):
#   This package is Tier 1 — a vectorised signal->returns engine fast enough to
#   run ~100k backtests, with no position manager, risk layer or database.
#   walk_forward/ remains Tier 2: anything that survives all four steps is run
#   ONCE through WalkForwardRunner for a realistic costed simulation.
# ---------------------------------------------------------------------------
