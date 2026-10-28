# ---------------------------------------------------------------------------
# universe.py — Region / currency / benchmark / FX seams for the VCP screener
#
# Responsibilities:
#   - Classify a ticker into a home market (US / EU-*) from its Yahoo suffix.
#   - Map a ticker to its trading currency.
#   - Map a home market to the benchmark its relative strength is keyed on.
#   - Decide whether a hit is actionable (an execution path exists) or
#     watchlist-only.
#   - Convert a native-currency figure into the one reference currency the
#     liquidity gate is expressed in.
#
# Why this file exists as a seam:
#   v1 runs against a US-only cache (US tickers + ^GSPC).  The design (§5)
#   requires the screener to generalise to EU names later, which needs
#   per-exchange calendars, a region-aware benchmark, and FX normalisation.
#   Rather than hard-code "everything is US / ^GSPC / USD" throughout the
#   pipeline, every region-dependent decision is funnelled through the small
#   pure functions here.  When EU OHLCV, an EU benchmark, and an FX feed are
#   added, this is the file that changes — the gates and the orchestrator do
#   not.  Today the EU branches are reachable (an ".AS" ticker classifies as
#   Euronext Amsterdam) but produce watchlist-only, non-actionable rows because
#   no EU data, no EU benchmark, and no live FX feed exist yet.
#
# Design rules:
#   - Pure functions: no I/O, no logging, no config mutation.  Config is read
#     from a plain dict passed in by the caller.
#   - FX is a STATIC map in config in v1 (not a live feed).  For an all-US
#     universe this is a single scalar on the liquidity threshold and therefore
#     changes no relative ordering; it exists so the threshold is meaningful in
#     the owner's home currency (EUR) and so the EU seam is already wired.
# ---------------------------------------------------------------------------

from __future__ import annotations

# Yahoo-Finance exchange suffix → (home_market code, trading currency).
# Plain US tickers carry no suffix and fall through to the US default below.
# Only the venues in scope for the EU expansion are listed; extend here (and
# add the matching calendar/benchmark/FX entries) when a new venue is onboarded.
_SUFFIX_MARKET: dict[str, tuple[str, str]] = {
    "AS": ("EU_AMS", "EUR"),   # Euronext Amsterdam
    "BR": ("EU_BRU", "EUR"),   # Euronext Brussels
    "PA": ("EU_PAR", "EUR"),   # Euronext Paris
    "DE": ("EU_XETRA", "EUR"),  # XETRA (Deutsche Börse)
    "MI": ("EU_MIL", "EUR"),   # Borsa Italiana
    "MC": ("EU_MAD", "EUR"),   # BME Madrid
    "L":  ("EU_LSE", "GBP"),   # London Stock Exchange (quoted in pence — see note)
    "SW": ("EU_SIX", "CHF"),   # SIX Swiss Exchange
}

# Markets for which a live execution path exists today.  EU is screening-only
# until an EU execution path (and its TOB/tax handling) is built, so EU hits are
# flagged non-actionable in the output and never blur into tradable signals.
_ACTIONABLE_MARKETS: frozenset[str] = frozenset({"US"})

# Home market → the benchmark ticker its relative strength is measured against.
# ^GSPC is meaningful only for US names; an EU name's RS keyed on ^GSPC would be
# noise, so each region resolves to its own index.  EU entries are placeholders
# (the indices are not in the cache yet) and are resolved lazily — a missing
# benchmark degrades that region to "no RS gate" rather than crashing the run.
_MARKET_BENCHMARK: dict[str, str] = {
    "US":       "^GSPC",     # S&P 500
    "EU_AMS":   "^STOXX",    # STOXX Europe 600 (placeholder — not cached in v1)
    "EU_BRU":   "^STOXX",
    "EU_PAR":   "^STOXX",
    "EU_XETRA": "^STOXX",
    "EU_MIL":   "^STOXX",
    "EU_MAD":   "^STOXX",
    "EU_LSE":   "^STOXX",
    "EU_SIX":   "^STOXX",
}


def _suffix(ticker: str) -> str:
    """Return the upper-cased Yahoo exchange suffix, or '' for a plain US ticker.

    'ASML.AS' -> 'AS'; 'BRK-B' -> '' (the hyphen is a share-class marker, not an
    exchange suffix); 'AAPL' -> ''.  Only the substring after the final '.' is
    treated as a venue suffix, matching Yahoo's convention.
    """
    if "." not in ticker:
        return ""
    return ticker.rsplit(".", 1)[1].upper()


def home_market(ticker: str) -> str:
    """Classify a ticker into its home market code ('US', 'EU_AMS', …).

    The suffix drives the classification; an unrecognised suffix falls back to
    'US' so a stray symbol never silently acquires EU (non-actionable) status —
    the conservative default is the one market that is actionable today.
    """
    return _SUFFIX_MARKET.get(_suffix(ticker), ("US", "USD"))[0]


def currency(ticker: str) -> str:
    """Return the trading currency of a ticker ('USD', 'EUR', 'GBP', …)."""
    return _SUFFIX_MARKET.get(_suffix(ticker), ("US", "USD"))[1]


def is_actionable(ticker: str) -> bool:
    """True when a live execution path exists for this ticker's home market.

    US is actionable in v1; EU names are screening-only (watchlist flagged
    non-actionable) until an EU execution path and its tax handling are built.
    """
    return home_market(ticker) in _ACTIONABLE_MARKETS


def benchmark_for(market: str) -> str | None:
    """Return the RS benchmark ticker for a home market, or None if unmapped."""
    return _MARKET_BENCHMARK.get(market)


def reference_currency(config: dict) -> str:
    """The single currency the liquidity threshold is expressed in (home ccy).

    Defaults to EUR — the owner's home currency — so the dollar-volume floor is
    read in the currency risk is actually measured in.  Range/ATR ratios are
    scale-free and unaffected by this choice; only the liquidity gate is.
    """
    return str(config.get("screener", {}).get("reference_currency", "EUR"))


def fx_to_reference(native_currency: str, config: dict) -> float | None:
    """Static FX multiplier converting `native_currency` into the reference ccy.

    Reads screener.fx_rates from config — a hand-maintained map {CCY: rate},
    where `rate` multiplies an amount in CCY to produce the reference currency
    (e.g. with reference EUR, fx_rates.USD = 0.92 means $1 = €0.92).  The
    reference currency itself always maps to 1.0 even if omitted.

    Returns None when the rate is unknown, so the caller can decide how to treat
    an unconvertible name (the liquidity gate skips FX and compares natively,
    logging the gap) rather than silently applying a wrong rate.

    v1 deliberately uses a STATIC map, not a live feed: for an all-US universe
    this is one constant that shifts the absolute threshold but changes no
    relative ordering.  A live FX feed is a deferred data-layer item (§5); when
    it lands, only this function changes.
    """
    ref = reference_currency(config)
    if native_currency == ref:
        return 1.0
    rates = config.get("screener", {}).get("fx_rates", {}) or {}
    rate = rates.get(native_currency)
    return float(rate) if rate is not None else None
