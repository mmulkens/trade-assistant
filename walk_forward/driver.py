# ---------------------------------------------------------------------------
# driver.py — Shared per-bar position driver (Walk-Forward Sim + Report Generator)
#
# Why this module exists
#   Advancing one open position by one trading bar has two layers of logic:
#
#     Layer 1 — pure primitives (utils/pm_math.py): cost floor, volatility
#               bucket, ATR multiplier, trail level, active stop, trigger test.
#               Already shared by the live PM and the WF sim.
#
#     Layer 2 — the *orchestration* that feeds those primitives: derive today's
#               running peak (highest CLOSE since entry), compute ATR14 on the
#               truncated history, then call SimPositionManager.evaluate().
#
#   Layer 2 used to live inline inside walk_forward/runner.py.  The Report
#   Generator needs to replay exactly the same sequence to reconstruct the
#   trailing-stop progression for its per-trade charts.  Duplicating the
#   feeding loop would create a silent drift surface: change how the WF sim
#   derives the peak or the ATR, and the diary chart would quietly disagree
#   with what the simulation actually did.
#
#   So Layer 2 is extracted here.  Both the runner and the Report Generator
#   import advance_one_bar(); there is exactly one code path, driven entirely
#   by config.yaml.  The function is pure with respect to the database — it
#   mutates only the in-memory position dict (peak_price) and returns the
#   evaluation result; the *caller* decides what to persist.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from signal_engine import indicators as ind

from .sim_pm import ExitResult, SimPositionManager


@dataclass
class BarAdvance:
    """Result of advancing one position by one bar.

    result        — the SimPositionManager.evaluate() outcome (exit or stop/trail
                    update for the caller to persist).
    peak_updated  — True if today's close set a new running high; the caller is
                    responsible for persisting position['peak_price'] when so.
    atr_value     — ATR14 used for this bar (exposed for logging / debugging).
    """

    result: ExitResult
    peak_updated: bool
    atr_value: float


def advance_one_bar(
    sim: SimPositionManager,
    position: dict,
    df: pd.DataFrame,
    config: dict,
    atr_period: int,
    signal_queue: list,
    all_open_positions: list,
    trading_days: int,
    regime_red: bool = False,
) -> BarAdvance:
    """Advance one open position by one trading bar.

    Reproduces, in a single shared place, the three steps the walk-forward
    runner performs for every open position on every simulation day:

        1. Update the running peak — peak_price tracks the highest CLOSE seen
           since entry (note: close, not high — this is what the live and sim
           trail both key off via pm_math.atr_trail_level).
        2. Compute ATR14 on the (already truncated) history so there is no
           look-ahead beyond today's bar.
        3. Call SimPositionManager.evaluate() to detect exits, advance the
           trail, and test the time-exit gate.

    Parameters
        sim          — a SimPositionManager built from `config`.
        position     — open-position dict (must carry entry_price, stop_price,
                       shares, risk_per_share, trail_triggered, peak_price).
                       This function mutates position['peak_price'] in place.
        df           — OHLCV history truncated so df.iloc[-1] is today's bar.
        config       — live config dict (portfolio_value_stub kept current by
                       the caller in simulation).
        atr_period   — ATR lookback (position_manager.atr_period).
        signal_queue — signals pending entry today; gates the time-exit (PM-11).
                       The Report Generator passes [] so a replay never exits
                       early — it only reconstructs the trail.
        all_open_positions — all open positions, for the open-risk gate.
        trading_days — trading sessions elapsed since entry.
        regime_red — True when the benchmark MACD regime is red today (the
                       protection trigger, runner-computed).  When red and
                       protection is enabled, the position's OWN daily-low MACD
                       is computed here and forwarded to evaluate() as the exit
                       condition.  The Report Generator leaves this False
                       (default) so a replay only reconstructs the trail.

    Returns a BarAdvance.
    """
    today_bar = df.iloc[-1]
    current_price = float(today_bar["close"])

    # Step 1 — running peak (highest close since entry)
    current_peak = float(
        position.get("peak_price")
        or position.get("fill_price")
        or position["entry_price"]
    )
    peak_updated = current_price > current_peak
    if peak_updated:
        position["peak_price"] = current_price

    # Step 2 — ATR14 on the truncated history (no look-ahead past today)
    atr_value = float(ind.atr(df, atr_period).iloc[-1])

    pm_cfg = config["position_manager"]

    # Step 2b — position's OWN daily-low MACD, the per-position exit condition.
    # Only needed (and only computed) when the regime is red and protection is
    # on; otherwise it is irrelevant and skipped to save the EMA cost.
    own_macd_negative = False
    if regime_red and bool(pm_cfg.get("macd_protect_enabled", False)):
        own_sig = ind.macd_low_signal(
            df,
            int(pm_cfg.get("macd_protect_fast", 3)),
            int(pm_cfg.get("macd_protect_slow", 21)),
            int(pm_cfg.get("macd_protect_signal", 3)),
        )
        own_macd_negative = ind.sustained_negative(
            own_sig, int(pm_cfg.get("macd_protect_confirm_days", 1))
        )

    # Step 2c — Recent lows window for the N-day low trail (only sliced when
    # the feature is enabled; the max window = intercept bars from config).
    recent_lows = None
    if bool(pm_cfg.get("trail_n_day_enabled", False)):
        max_n = int(pm_cfg.get("trail_n_day_intercept", 15))
        recent_lows = df["low"].iloc[-max_n:]

    # Step 3 — evaluate exits / trail / time-exit
    result = sim.evaluate(
        position=position,
        bar=today_bar,
        signal_queue=signal_queue,
        all_open_positions=all_open_positions,
        config=config,
        atr_value=atr_value,
        trading_days=trading_days,
        regime_red=regime_red,
        own_macd_negative=own_macd_negative,
        recent_lows=recent_lows,
    )

    return BarAdvance(result=result, peak_updated=peak_updated, atr_value=atr_value)
