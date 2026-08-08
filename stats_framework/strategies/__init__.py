# ---------------------------------------------------------------------------
# strategies — pluggable definitions for the statistical framework
#
# Two of these are CALIBRATION CONTROLS and must stay: they pin the framework down
# from both sides before any real idea is fed through it.
#
#   volscale — known POSITIVE.  Volatility clustering is real serial structure,
#              exploitable with past data only, and permutation destroys it.
#              Must PASS, or the null is too wide to see anything.
#   marubozu — known NEGATIVE.  Shown to have no edge in the 2026-08 study.
#              Must FAIL (p ~ 0.5), or the framework manufactures significance.
#
# Everything else is a real hypothesis under test and counts toward the
# multiple-testing tally in registry.py.
#
#   trend    — SMA regime filter.  NOT a control: the 2026-07 benchmark study
#              already found it underperformed buy-and-hold on both return and
#              return/drawdown, so its outcome here was genuinely open.
#   vcp_compression — the structure/volume compression subset of Strategy C,
#              run on a panel of liquid names.
#   gapfade  — buy after a large downward opening gap.  Chosen because a one-bar
#              condition keeps the signal count matched under permutation.
#   thrust   — volume-backed bullish Marubozu preceded by a green bar; the prior
#              bar's shape (solid / indecision / any) is a grid dimension.
#   hawkes_vol — volatility-expansion breakout; direction taken from the quiet
#              phase that preceded it.  Long/short, scored on Sharpe.
# ---------------------------------------------------------------------------

from .gapfade import GapFade
from .hawkes_vol import HawkesVol
from .marubozu import MarubozuBracket
from .thrust import Thrust
from .trend import TrendFilter
from .vcp_compression import VCPCompression
from .volscale import VolScale

CALIBRATION = ("volscale", "marubozu")

REGISTRY = {s.name: s for s in (VolScale(), MarubozuBracket(), TrendFilter(),
                                VCPCompression(), GapFade(), Thrust(), HawkesVol())}
