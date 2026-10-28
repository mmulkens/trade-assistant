# ---------------------------------------------------------------------------
# screener — Standalone daily VCP screener
#
# A once-daily screener that surfaces US (and, once the data layer exists, EU)
# equities exhibiting a Volatility Contraction Pattern (VCP), ranked for manual
# review.  It emits a *watchlist*, not executable orders — it is deliberately
# NOT registered as a Walk-Forward strategy (A/B/C/D) and never enters the WF
# hot loop, because its breakpoint base-detector is O(candidate-knots) per name
# and belongs in a once-daily pass only.
#
# This module is also the proving ground for the breakpoint base-detector:
# metrics that empirically earn their place here may later be promoted into an
# executable WF gate (out of scope for v1).
#
# See screener/vcp_screener.md for the narrative walk-through and
# screener/vcp_screener_design.md for the original design brief.
# ---------------------------------------------------------------------------
