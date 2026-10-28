# ---------------------------------------------------------------------------
# screener.py — VCP screener orchestrator (prepare / scan)
#
# Mirrors the signal engine's two-phase shape so the discipline and the
# predicates are familiar and portable:
#
#   prepare(tickers)            — load full OHLCV ONCE from the real Parquet
#                                 cache (never via the Walker) and pre-compute
#                                 every series each gate needs.  Same data-path
#                                 discipline as the signal engine.
#   scan(prepared, as_of_date)  — slice to the as-of bar and apply the pipeline
#                                 with no recomputation; emit a ranked watchlist.
#
# Pipeline (cost-driven ordering — see vcp_screener_design.md §4):
#   Step 1  Liquidity + Minervini trend template   (cheap, base-independent)
#   Step 2  Region-aware RS percentile rank         (cross-sectional)
#   Step 3  Loose contraction pre-filter            (optional; default off)
#   Step 4  Breakpoint base detector                (expensive; the argmax)
#   Step 5  Base-dependent finetune                 (needs the located base)
#   Step 6  Ranking overlay                         (a sort, never a gate)
#
# Lookahead discipline:
#   scan() evaluates as of `prev_date` — the last completed trading bar ≤ the
#   requested as_of_date — and reads only `.iloc[-1]` of the sliced series, so a
#   Day-D close is never seen before it is revealed.  min_bars is the MAX of the
#   component requirements (not the sum): SMA200 + ~1-month slope (~221),
#   breakpoint window (~200), ATR100 (100).
#
# This module is screening-only: it emits a watchlist, not orders, and is not a
# WF strategy.  EU names (by Yahoo suffix) flow through but are flagged
# non-actionable until an EU execution path exists.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from logging import Logger
from typing import Optional

import numpy as np
import pandas as pd

from data_fetcher import cache as cache_store
from signal_engine import indicators as ind

from . import gates as gt
from . import universe as uni
from .breakpoint import optimize_breakpoint
from .finetune import finetune


@dataclass
class WatchlistRow:
    """One surviving name's row in the ranked watchlist (design brief §9).

    Beyond the schema's core fields this carries extra diagnostics (prices,
    dollar volume, pivot geometry, base-length sanity) because the screener is a
    calibration proving ground — the value distributions behind every gate are
    logged whether or not a name passed, so thresholds can be set empirically.
    """
    # Identity / context
    ticker: str
    home_market: str
    actionable: bool
    scan_date: str                 # prev_date (the as-of bar) as YYYY-MM-DD
    run_timestamp: str             # UTC ISO-8601 of the screener run

    # Step 2 — relative strength
    rs_rank: Optional[float]       # cross-sectional percentile within home market (1–99)
    rs_metric: Optional[float]     # blended relative return behind the rank

    # Step 3 — contraction pre-filter (computed even when the gate is disabled)
    atr20_atr100: Optional[float]

    # Step 4 — located base geometry
    base_start: Optional[str]      # calendar date the base begins (YYYY-MM-DD)
    base_length: Optional[int]
    left_slope: Optional[float]    # log-price %/day of the advancing leg
    left_r2: Optional[float]
    right_slope: Optional[float]
    right_r2: Optional[float]
    breakpoint_jitter: Optional[int]   # max bars the base_start moved over the stability lookback

    # Step 5 — base-dependent finetune
    telescope_ok: Optional[bool]
    telescope_r1: Optional[float]
    telescope_r2: Optional[float]
    telescope_r3: Optional[float]
    tightness_ok: Optional[bool]
    max_daily_range_pct: Optional[float]
    per_contraction_dryup: Optional[float]
    dist_from_pivot_pct: Optional[float]
    final_contraction_depth_atr: Optional[float]
    base_length_ok: Optional[bool]

    # Liquidity diagnostics
    price: Optional[float]
    dollar_vol_median_ref: Optional[float]

    # Step 6 — ranking
    rank_score: Optional[float]
    rank: int = 0                  # 1 = top of the watchlist


class VcpScreener:
    """Daily VCP screener: prepare() once, scan() to a ranked watchlist."""

    def __init__(self, config: dict, logger: Logger) -> None:
        self._logger = logger
        self._config = config
        sc = config.get("screener", {})

        self._cache_dir: str = config["data_fetcher"]["cache_dir"]

        # --- Liquidity (Step 1) ---
        self._liquidity_window: int = int(sc.get("liquidity_window", 20))
        self._min_dollar_vol_ref: float = float(sc.get("min_dollar_vol_ref", 2_000_000))
        self._min_price: float = float(sc.get("min_price", 5.0))

        # --- Trend template (Step 1) ---
        self._sma_fast: int = int(sc.get("sma_fast", 50))
        self._sma_mid: int = int(sc.get("sma_mid", 150))
        self._sma_slow: int = int(sc.get("sma_slow", 200))
        self._sma_slope_bars: int = int(sc.get("sma200_slope_bars", 21))
        self._min_above_low_pct: float = float(sc.get("min_above_52w_low_pct", 25.0))
        self._max_below_high_pct: float = float(sc.get("max_below_52w_high_pct", 25.0))
        self._hl_lookback: int = int(sc.get("high_low_lookback", 252))

        # --- Relative strength (Step 2) ---
        self._rs_lookbacks: list[int] = list(sc.get("rs_lookbacks", [63, 126, 189, 252]))
        self._rs_weights: list[float] = list(sc.get("rs_weights", [2.0, 1.0, 1.0, 1.0]))
        self._rs_rank_min: float = float(sc.get("rs_rank_min", 70.0))

        # --- Contraction pre-filter (Step 3, optional) ---
        self._enable_prefilter: bool = bool(sc.get("enable_contraction_prefilter", False))
        self._atr_fast: int = int(sc.get("atr_fast", 20))
        self._atr_slow: int = int(sc.get("atr_slow", 100))
        self._atr_ratio_max: float = float(sc.get("atr_ratio_max", 0.85))
        self._prefilter_use_volume: bool = bool(sc.get("prefilter_use_volume", False))
        self._prefilter_vol_recent: int = int(sc.get("prefilter_vol_recent_bars", 10))
        self._prefilter_vol_base: int = int(sc.get("prefilter_vol_base_bars", 50))
        self._prefilter_vol_max: float = float(sc.get("prefilter_volume_dryup_max", 1.0))

        # --- Breakpoint optimiser (Step 4) ---
        self._bp_window: int = int(sc.get("breakpoint_window", 200))
        self._min_base: int = int(sc.get("min_base", 30))
        self._max_base: int = int(sc.get("max_base", 170))
        self._min_left: int = int(sc.get("min_left", 20))
        self._flat_right_max: float = float(sc.get("flat_right_max", 0.0015))
        self._min_left_r2: float = float(sc.get("min_left_r2", 0.0))
        self._min_right_r2: float = float(sc.get("min_right_r2", 0.0))
        self._min_left_slope: float = float(sc.get("min_left_slope", 0.0))
        self._jitter_lookback: int = int(sc.get("jitter_lookback", 2))
        self._max_jitter_bars: int = int(sc.get("max_jitter_bars", 0))  # 0 = diagnostic only

        # --- Finetune (Step 5) ---
        self._telescope_fractions: list[float] = list(sc.get("telescope_fractions", [0.125, 0.25, 0.5, 1.0]))
        self._telescope_min_window: int = int(sc.get("telescope_min_window", 3))
        self._final_fraction: float = float(sc.get("final_fraction", 0.25))
        self._final_min_window: int = int(sc.get("final_min_window", 5))
        self._tightness_band_pct: float = float(sc.get("tightness_band_pct", 4.0))
        self._gate_telescope: bool = bool(sc.get("gate_telescope", True))
        self._gate_tightness: bool = bool(sc.get("gate_tightness", True))
        self._gate_dryup: bool = bool(sc.get("gate_per_contraction_dryup", False))
        self._dryup_max: float = float(sc.get("per_contraction_dryup_max", 1.0))

        # min_bars is the MAX of the component requirements, never the sum.
        self._min_bars: int = max(
            self._sma_slow + self._sma_slope_bars,   # SMA200 + ~1-month slope (~221)
            self._bp_window,                          # breakpoint window (~200)
            self._atr_slow,                           # ATR100 (100)
        )

    # -----------------------------------------------------------------------
    # Phase 1 — prepare
    # -----------------------------------------------------------------------

    def prepare(self, tickers: list[str]) -> dict[str, dict]:
        """Load full OHLCV once and pre-compute every series the gates read.

        Always reads the real Parquet cache (never the Walker) — the screener is
        a once-daily production/sim pass, not a WF hot-loop participant.  Each
        ticker is classified into its home market and the matching benchmark is
        used for its RS line; benchmarks are loaded once and memoised.

        Returns {ticker: {df, series, home, currency, actionable}}.  Names with
        fewer than min_bars of history are dropped here.
        """
        bench_cache: dict[str, Optional[pd.DataFrame]] = {}

        def _benchmark(market: str) -> Optional[pd.DataFrame]:
            bt = uni.benchmark_for(market)
            if bt is None:
                return None
            if bt not in bench_cache:
                bench_cache[bt] = cache_store.load(bt, self._cache_dir)
            return bench_cache[bt]

        prepared: dict[str, dict] = {}
        for ticker in tickers:
            df = cache_store.load(ticker, self._cache_dir)
            if df is None or len(df) < self._min_bars:
                continue
            df = df.copy()
            market = uni.home_market(ticker)
            bench = _benchmark(market)

            dv = (df["close"] * df["volume"]).rolling(self._liquidity_window).median()
            series = {
                "sma_fast": ind.sma(df["close"], self._sma_fast),
                "sma_mid": ind.sma(df["close"], self._sma_mid),
                "sma_slow": ind.sma(df["close"], self._sma_slow),
                "atr_fast": ind.atr(df, self._atr_fast),
                "atr_slow": ind.atr(df, self._atr_slow),
                "dollar_vol_median": dv,
                "vol_recent": df["volume"].rolling(self._prefilter_vol_recent).mean(),
                "vol_base": df["volume"].rolling(self._prefilter_vol_base).mean(),
                "rs_line": (
                    ind.rs_line(df["close"], bench["close"])
                    if bench is not None else pd.Series(index=df.index, dtype=float)
                ),
            }
            prepared[ticker] = {
                "df": df,
                "series": series,
                "home": market,
                "currency": uni.currency(ticker),
                "actionable": uni.is_actionable(ticker),
            }

        self._logger.info({"event": "screener_prepare", "requested": len(tickers),
                           "prepared": len(prepared), "min_bars": self._min_bars})
        return prepared

    # -----------------------------------------------------------------------
    # Phase 2 — scan
    # -----------------------------------------------------------------------

    def scan(self, prepared: dict[str, dict], as_of_date=None) -> list[WatchlistRow]:
        """Run the full pipeline and return the ranked watchlist.

        as_of_date is the last COMPLETED trading day to screen as of (D-1 for an
        intraday run, or today for an EOD run after the close).  None uses each
        name's latest cached bar.  The per-ticker slice resolves prev_date as the
        last bar ≤ as_of_date, so names that did not trade on as_of_date still
        evaluate on their own most-recent completed bar.
        """
        cutoff = pd.Timestamp(as_of_date) if as_of_date is not None else None
        run_ts = datetime.now(timezone.utc).isoformat()

        # --- Slice every name to its as-of bar once ---
        sliced: dict[str, dict] = {}
        for ticker, data in prepared.items():
            df = data["df"]
            if cutoff is not None:
                df = df[df.index <= cutoff]
            if len(df) < self._min_bars:
                continue
            s = {k: (v[v.index <= cutoff] if cutoff is not None else v) for k, v in data["series"].items()}
            sliced[ticker] = {**data, "df": df, "series": s,
                              "scan_date": df.index[-1].strftime("%Y-%m-%d")}

        # --- Steps 1 & 3: base-independent hard gates ---
        survivors: dict[str, dict] = {}
        counts = {"prepared": len(prepared), "step1_pass": 0, "step3_pass": 0}
        for ticker, data in sliced.items():
            df, s = data["df"], data["series"]
            close = float(df["close"].iloc[-1])

            liq = gt.liquidity(
                s["dollar_vol_median"], close,
                fx_to_ref=uni.fx_to_reference(data["currency"], self._config),
                min_dollar_vol_ref=self._min_dollar_vol_ref, min_price=self._min_price,
            )
            trend = gt.trend_template(
                df, s["sma_fast"], s["sma_mid"], s["sma_slow"],
                slope_bars=self._sma_slope_bars,
                min_above_low_pct=self._min_above_low_pct,
                max_below_high_pct=self._max_below_high_pct,
                high_low_lookback=self._hl_lookback,
            )
            if not (liq.passed and trend.passed):
                self._log_skip(ticker, data, liq, trend, None)
                continue
            counts["step1_pass"] += 1

            pre = None
            if self._enable_prefilter:
                pre = gt.contraction_prefilter(
                    s["atr_fast"], s["atr_slow"], s["vol_recent"], s["vol_base"],
                    atr_ratio_max=self._atr_ratio_max,
                    volume_dryup_max=self._prefilter_vol_max,
                    use_volume=self._prefilter_use_volume,
                )
                if not pre.passed:
                    self._log_skip(ticker, data, liq, trend, pre)
                    continue
                counts["step3_pass"] += 1

            # atr20/atr100 is recorded even when the pre-filter is off.
            a20, a100 = gt._last(s["atr_fast"]), gt._last(s["atr_slow"])
            atr_ratio = a20 / a100 if (not np.isnan(a20) and not np.isnan(a100) and a100 > 0) else None
            survivors[ticker] = {**data, "liq": liq, "trend": trend,
                                 "atr20_atr100": round(atr_ratio, 4) if atr_ratio is not None else None}

        # --- Step 2: cross-sectional RS percentile rank within home market ---
        self._assign_rs_rank(survivors)
        rs_survivors = {t: d for t, d in survivors.items()
                        if d.get("rs_rank") is not None and d["rs_rank"] >= self._rs_rank_min}
        counts["step2_pass"] = len(rs_survivors)

        # --- Steps 4 & 5: locate the base, then refine it ---
        rows: list[WatchlistRow] = []
        counts["step4_pass"] = 0
        counts["step5_pass"] = 0
        for ticker, data in rs_survivors.items():
            bp = self._locate_base(data)
            if bp is None:
                self._log_skip(ticker, data, data["liq"], data["trend"], None, note="step4_no_base")
                continue
            counts["step4_pass"] += 1

            ft, gate_ok, gate_reason = self._refine_base(data, bp)
            row = self._assemble_row(ticker, data, bp, ft, run_ts)
            if not gate_ok:
                self._log_skip(ticker, data, data["liq"], data["trend"], None, note=gate_reason)
                continue
            counts["step5_pass"] += 1
            rows.append(row)

        # --- Step 6: ranking overlay (a sort, never a gate) ---
        rows.sort(key=lambda r: (r.rank_score if r.rank_score is not None else -1), reverse=True)
        for i, row in enumerate(rows):
            row.rank = i + 1

        self._logger.info({"event": "screener_scan_complete", **counts,
                           "watchlist_size": len(rows)})
        return rows

    # -----------------------------------------------------------------------
    # Step 2 helper — cross-sectional RS rank
    # -----------------------------------------------------------------------

    def _assign_rs_rank(self, survivors: dict[str, dict]) -> None:
        """Percentile-rank each survivor's blended RS return within its market.

        RS rank is CROSS-SECTIONAL: a name is scored against its peers in the
        same home market (^GSPC for US, a regional index for EU), not against an
        absolute threshold.  Markets are ranked independently because a US name's
        RS keyed on ^GSPC is not comparable to an EU name's keyed on STOXX.

        Writes rs_rank (1–99 percentile) and rs_metric onto each survivor in
        place.  Names whose RS metric is nan (no benchmark, or too little
        history) get rs_rank None and fail the Step-2 gate.
        """
        by_market: dict[str, list[str]] = {}
        for ticker, data in survivors.items():
            metric = gt.rs_blended_return(data["series"]["rs_line"], self._rs_lookbacks, self._rs_weights)
            data["rs_metric"] = None if np.isnan(metric) else round(metric, 6)
            by_market.setdefault(data["home"], []).append(ticker)

        for market, tickers in by_market.items():
            vals = pd.Series({t: survivors[t]["rs_metric"] for t in tickers}, dtype="float64")
            ranks = vals.rank(pct=True) * 100.0   # NaN metrics stay NaN (unranked)
            for t in tickers:
                r = ranks.get(t)
                survivors[t]["rs_rank"] = None if pd.isna(r) else round(float(r), 1)

    # -----------------------------------------------------------------------
    # Step 4 helper — locate the base + jitter
    # -----------------------------------------------------------------------

    def _locate_base(self, data: dict):
        """Run the breakpoint optimiser on the as-of window and check stability.

        Returns a dict {bp, jitter, base_start} on a clean, quality-passing base,
        or None when Step 4 rejects the name (no base, poor fits, non-positive
        advance, or jitter beyond the configured cap).
        """
        df = data["df"]
        close = df["close"]
        window = close.iloc[-self._bp_window:]
        if len(window) < self._min_left + self._min_base:
            return None
        logp = np.log(window.to_numpy(dtype=float))
        if not np.all(np.isfinite(logp)):
            return None

        bp = optimize_breakpoint(
            logp, min_base=self._min_base, max_base=self._max_base, min_left=self._min_left,
            flat_right_max=self._flat_right_max, min_left_r2=self._min_left_r2,
        )
        if not bp.found:
            return None
        # Quality gates on the located legs (kept out of the argmax itself).
        if self._min_left_slope > 0 and (np.isnan(bp.left_slope) or bp.left_slope < self._min_left_slope):
            return None
        if self._min_right_r2 > 0 and (np.isnan(bp.right_r2) or bp.right_r2 < self._min_right_r2):
            return None

        # Stability: re-run the optimiser on windows ending 1..jitter_lookback bars
        # earlier and measure how far the base_start moves, in absolute bars.
        jitter = self._breakpoint_jitter(close, bp)
        if self._max_jitter_bars > 0 and jitter is not None and jitter > self._max_jitter_bars:
            return None

        base_start = df.index[-1 - bp.base_length].strftime("%Y-%m-%d")
        return {"bp": bp, "jitter": jitter, "base_start": base_start}

    def _breakpoint_jitter(self, close: pd.Series, bp_now) -> Optional[int]:
        """Max bars the detected base_start shifts over the stability lookback.

        Compares the base_start (absolute bar position) detected as-of the latest
        bar against those detected on windows ending 1..jitter_lookback bars
        earlier.  A large shift means the knot is unstable — the "base" is an
        artefact of exactly where the window ends, i.e. noise.  Returns None if a
        shifted window yields no base (treated as diagnostic-absent, not a fail
        unless the caller's cap is set).
        """
        n = len(close)
        now_start_abs = (n - 1) - bp_now.base_length
        max_shift = 0
        for d in range(1, self._jitter_lookback + 1):
            w = close.iloc[-(self._bp_window + d):-d] if d > 0 else close.iloc[-self._bp_window:]
            if len(w) < self._min_left + self._min_base:
                return None
            logp = np.log(w.to_numpy(dtype=float))
            if not np.all(np.isfinite(logp)):
                return None
            bp = optimize_breakpoint(
                logp, min_base=self._min_base, max_base=self._max_base, min_left=self._min_left,
                flat_right_max=self._flat_right_max, min_left_r2=self._min_left_r2,
            )
            if not bp.found:
                return None
            start_abs = ((n - 1 - d) - bp.base_length)
            max_shift = max(max_shift, abs(start_abs - now_start_abs))
        return max_shift

    # -----------------------------------------------------------------------
    # Step 5 helper — refine the located base
    # -----------------------------------------------------------------------

    def _refine_base(self, data: dict, bp_info: dict):
        """Run the finetune refinements and apply the configured hard gates.

        Returns (FinetuneResult, gate_ok, reason).  Which refinements act as hard
        gates (telescope, tightness, per-contraction dry-up) is config-driven;
        base_length_ok is always required.
        """
        df = data["df"]
        base_length = bp_info["bp"].base_length
        ft = finetune(
            df, base_length, data["series"]["atr_slow"],
            telescope_fractions=self._telescope_fractions,
            telescope_min_window=self._telescope_min_window,
            final_fraction=self._final_fraction, final_min_window=self._final_min_window,
            tightness_band_pct=self._tightness_band_pct,
            min_base=self._min_base, max_base=self._max_base,
        )
        if not ft.base_length_ok:
            return ft, False, "step5_base_length_out_of_range"
        if self._gate_telescope and not ft.telescope_ok:
            return ft, False, "step5_telescope_not_contracting"
        if self._gate_tightness and not ft.tightness_ok:
            return ft, False, "step5_not_tight"
        if self._gate_dryup and not (not np.isnan(ft.per_contraction_dryup)
                                     and ft.per_contraction_dryup <= self._dryup_max):
            return ft, False, "step5_no_volume_dryup"
        return ft, True, ""

    # -----------------------------------------------------------------------
    # Row assembly & logging
    # -----------------------------------------------------------------------

    def _assemble_row(self, ticker: str, data: dict, bp_info: dict, ft, run_ts: str) -> WatchlistRow:
        """Build the WatchlistRow from a name's gate + base + finetune outputs."""
        bp = bp_info["bp"]
        rank_score = data.get("rs_rank")   # v1 ranking key: RS rank (a sort, not a gate)

        def _f(x, nd=6):
            return None if (x is None or (isinstance(x, float) and np.isnan(x))) else round(float(x), nd)

        return WatchlistRow(
            ticker=ticker, home_market=data["home"], actionable=data["actionable"],
            scan_date=data["scan_date"], run_timestamp=run_ts,
            rs_rank=data.get("rs_rank"), rs_metric=data.get("rs_metric"),
            atr20_atr100=data.get("atr20_atr100"),
            base_start=bp_info["base_start"], base_length=bp.base_length,
            left_slope=_f(bp.left_slope), left_r2=_f(bp.left_r2, 4),
            right_slope=_f(bp.right_slope), right_r2=_f(bp.right_r2, 4),
            breakpoint_jitter=bp_info["jitter"],
            telescope_ok=ft.telescope_ok,
            telescope_r1=_f(ft.telescope_r1, 4), telescope_r2=_f(ft.telescope_r2, 4),
            telescope_r3=_f(ft.telescope_r3, 4),
            tightness_ok=ft.tightness_ok, max_daily_range_pct=_f(ft.max_daily_range_pct, 3),
            per_contraction_dryup=_f(ft.per_contraction_dryup, 4),
            dist_from_pivot_pct=_f(ft.dist_from_pivot_pct, 3),
            final_contraction_depth_atr=_f(ft.final_contraction_depth_atr, 3),
            base_length_ok=ft.base_length_ok,
            price=round(float(data["df"]["close"].iloc[-1]), 4),
            dollar_vol_median_ref=data["liq"].values.get("dollar_vol_median_ref"),
            rank_score=rank_score,
        )

    def _log_skip(self, ticker, data, liq, trend, pre, note: str = "") -> None:
        """Debug-log a rejected name with its gate values for calibration."""
        self._logger.debug({
            "event": "screener_skip", "ticker": ticker, "home": data["home"],
            "note": note or (liq.reason or trend.reason or (pre.reason if pre else "")),
            "liq": liq.values, "trend": trend.values,
            "prefilter": pre.values if pre else None,
            "rs_rank": data.get("rs_rank"),
        })

    @staticmethod
    def row_to_dict(row: WatchlistRow) -> dict:
        """WatchlistRow → plain dict (for CSV / SQLite / JSON serialisation)."""
        return asdict(row)
