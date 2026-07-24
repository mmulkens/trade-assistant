# ---------------------------------------------------------------------------
# indicator_cache.py — persistent Parquet cache for computed indicator series
#
# Why this exists
#   SignalEngine.prepare() recomputes every indicator (EMA/ATR/RS/VCP gates …)
#   from full price history on every run — ~37s for the full universe.  During
#   PARAMETER TUNING the price data is static and only a gate *threshold* moves,
#   so the indicator *values* are byte-identical across runs.  Persisting them
#   (like the OHLCV price cache) lets a tuning sweep skip the recompute.
#
# Layout — ONE combined file, not one per ticker
#   All tickers live in a single Parquet with a (ticker, date) MultiIndex and one
#   column per indicator (keyed by name + parameter signature).  A per-ticker-file
#   design was measured first and was IO-bound: 2124 file-opens cost ~30s, barely
#   beating the ~37s recompute.  A single file reads in ~1.6s (~23x), because the
#   cost was file-open overhead, not data volume.
#
# What it caches — and does NOT
#   It caches the indicator INPUT series (the gate values: structure_compression,
#   terminal_range_pct, ema_*, rs_line, …).  It does NOT cache the fired boolean
#   series, because that depends on the gate thresholds being tuned — deriving
#   the booleans from cached inputs is cheap; recomputing the inputs is not.
#
# Correctness — never serve stale data
#   The file is keyed on a single fingerprint = hash of every ticker's OHLCV
#   content fingerprint + a hash of indicators.py source (code_ver).  Any price
#   refresh/append/fix on ANY ticker, any change to the ticker set, or any edit
#   to indicators.py (including helper functions the registry lambdas call)
#   changes the fingerprint → full recompute.  Within the file, each column is
#   keyed by the indicator's parameter signature, so a threshold sweep (params
#   unchanged) is a pure read, while changing a window param triggers recompute.
#
# Live vs WF: the payoff is the WF tuning loop (many runs on static data).  In
#   live mode price refreshes daily → the fingerprint changes daily → it just
#   recomputes once, same as before (plus a small ~5s write).
# ---------------------------------------------------------------------------

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional

import pandas as pd

from . import indicators as ind

_OHLCV = ["open", "high", "low", "close", "volume"]


def _code_version() -> str:
    """SHA1 (truncated) of indicators.py source.

    Hashing the whole module — not each registry lambda — is deliberate: a lambda
    like `ema_21 = lambda df: ema(df.close, 21)` does not change when the `ema()`
    helper it calls changes, so per-lambda hashing would miss real formula edits.
    Any edit to indicators.py invalidates the whole cache — exactly the "rerun
    when a definition changes" contract.
    """
    try:
        return hashlib.sha1(Path(ind.__file__).read_bytes()).hexdigest()[:12]
    except OSError:
        return "nosrc"


def fingerprint(df: pd.DataFrame, columns: list[str] = _OHLCV) -> str:
    """Order-sensitive content fingerprint of a frame's columns + index."""
    cols = [c for c in columns if c in df.columns]
    h = pd.util.hash_pandas_object(df[cols], index=True).to_numpy()
    return hashlib.sha1(h.tobytes()).hexdigest()[:16]


def _colkey(name: str, kwargs: dict, bench_fp: str) -> str:
    """Deterministic column key = name + sorted param signature.

    benchmark_df is not a scalar param; when an indicator consumes it (rs_line),
    the benchmark fingerprint is folded in so a changed benchmark yields a new
    column instead of a stale hit.
    """
    parts = []
    uses_bench = False
    for k, v in sorted(kwargs.items()):
        if k == "benchmark_df":
            uses_bench = True
            continue
        parts.append(f"{k}={v}")
    if uses_bench:
        parts.append(f"bench={bench_fp}")
    return name + ("|" + ",".join(parts) if parts else "")


class IndicatorCache:
    """Single-file Parquet cache of computed indicator series for all tickers."""

    def __init__(self, cache_dir: str) -> None:
        self._dir = Path(cache_dir)
        self._pq = self._dir / "indicators.parquet"
        self._meta = self._dir / "indicators.meta.json"
        self._code_ver = _code_version()
        self.stats: dict = {}

    def prepare_all(
        self,
        ohlcv_by_ticker: "dict[str, pd.DataFrame]",
        required: list[tuple[str, dict]],
        bench_fp: str = "",
    ) -> dict[str, dict]:
        """Return {ticker: {'df': ohlcv+indicators, 'ind_cols': [...]}} for all tickers.

        Reads the combined cache when its fingerprint matches and all required
        columns are present; otherwise recomputes every indicator, writes the
        combined file, and returns the freshly computed frames.  Ticker order in
        the returned dict follows `ohlcv_by_ticker` (preserved for deterministic
        ranking tie-breaks downstream).
        """
        needed = [(_colkey(n, k, bench_fp), n, k) for n, k in required]
        needed_keys = [ck for ck, _, _ in needed]

        fps = {tk: fingerprint(df) for tk, df in ohlcv_by_ticker.items()}
        payload = "|".join(f"{tk}:{fps[tk]}" for tk in sorted(fps)) + "|" + self._code_ver
        combined_fp = hashlib.sha1(payload.encode()).hexdigest()

        # --- Try the cached combined file ---
        if self._pq.exists() and self._meta.exists():
            try:
                meta = json.loads(self._meta.read_text())
                if meta.get("fingerprint") == combined_fp and set(needed_keys) <= set(meta.get("colkeys", [])):
                    combined = pd.read_parquet(self._pq, columns=needed_keys)
                    groups = {tk: g.droplevel(0) for tk, g in combined.groupby(level=0)}
                    prepared: dict[str, dict] = {}
                    for tk, odf in ohlcv_by_ticker.items():
                        g = groups.get(tk)
                        if g is None:                    # ticker missing → fall through to recompute
                            prepared = {}
                            break
                        df = odf.copy()
                        cols = []
                        for ck, name, _ in needed:
                            df[name] = pd.Series(g[ck].to_numpy(), index=df.index)
                            cols.append(name)
                        prepared[tk] = {"df": df, "ind_cols": cols}
                    if prepared:
                        self.stats = {"mode": "hit", "tickers": len(prepared), "columns": len(needed_keys)}
                        return prepared
            except Exception:
                pass   # unreadable/corrupt/misaligned → recompute

        # --- Miss: compute everything, write the combined file ---
        prepared = {}
        parts: dict[str, pd.DataFrame] = {}
        for tk, odf in ohlcv_by_ticker.items():
            df = odf.copy()
            cols = []
            coldata: dict[str, "pd.Series"] = {}
            for ck, name, kwargs in needed:
                series = ind.compute(name, odf, **kwargs)
                df[name] = series
                cols.append(name)
                coldata[ck] = series.to_numpy()
            prepared[tk] = {"df": df, "ind_cols": cols}
            parts[tk] = pd.DataFrame(coldata, index=odf.index)

        try:
            combined = pd.concat(parts, names=["ticker", "date"])
            self._dir.mkdir(parents=True, exist_ok=True)
            combined.to_parquet(self._pq)
            self._meta.write_text(json.dumps({
                "fingerprint": combined_fp,
                "code_ver": self._code_ver,
                "colkeys": list(combined.columns),
            }))
        except Exception:
            pass   # cache write is best-effort; never fail the run over it

        self.stats = {"mode": "miss", "tickers": len(prepared), "columns": len(needed_keys)}
        return prepared
