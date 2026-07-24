# Walk-Forward Tuning Speed: Indicator Cache + Sweep Harness

Two pieces of infrastructure make the parameter-tuning loop faster without ever
changing a result. Both were validated to produce **byte-identical** simulations
to the un-optimised path — speed is the only thing they change.

- **`signal_engine/indicator_cache.py`** — persists computed indicator series to a
  single Parquet, so a run on unchanged price data skips the indicator recompute.
- **`walk_forward/sweep.py`** — runs a whole threshold sweep in one process,
  computing the shared setup (price load + indicators) once instead of per run.

They attack the same problem (redundant work across tuning runs) from two angles —
persistence across separate invocations, and reuse within one invocation.

---

## Why this exists

`SignalEngine.prepare()` recomputes every indicator from full price history on
every run. During tuning the price data is static and usually only a gate
*threshold* moves — and thresholds don't touch indicator *values*, only the
boolean comparison applied to them. So the expensive part (the rolling indicator
math, and the price parquet loads that feed it) is identical run to run.

A 5-year Strategy C run is ~70 s, of which the threshold-independent setup —
loading 2124 price parquet + computing ~15 indicators — is roughly half.
Repeating it for every point in a sweep is the waste both tools remove.

---

## The indicator cache

**Layout — one combined file.** `<indicator_cache_dir>/indicators.parquet` holds
every ticker in a single frame with a `(ticker, date)` MultiIndex and one column
per indicator, keyed by the indicator's *parameter signature* (e.g.
`structure_compression|long_bars=20,short_bars=5`). A sidecar
`indicators.meta.json` records the invalidation fingerprints.

> A per-ticker-file design was built and measured **first**, and rejected: 2124
> separate `read_parquet` calls cost ~30 s — barely under the ~37 s recompute,
> because the cost was *file-open overhead*, not data volume. One combined file
> reads in **~1.6 s** (~23× faster). The bottleneck was never the data.

**What it caches — and deliberately does not.** It caches the indicator *input*
series (the gate values). It does **not** cache the fired boolean series: that
depends on the gate thresholds being tuned, so it would invalidate on exactly the
change we want to accelerate. Re-applying a threshold to cached inputs is cheap;
recomputing the inputs is not.

**Correctness (the whole point).** The file is keyed on one fingerprint =
`hash(every ticker's OHLCV content fingerprint) + hash(indicators.py source)`.
Any of these invalidates it and forces a full recompute:

- a price refresh/append/correction on **any** ticker (content hash changes),
- a change to the **ticker set** (fingerprint spans all tickers),
- **any edit to `indicators.py`** — the whole module is hashed, not each lambda,
  because `ema_21 = lambda df: ema(df.close, 21)` does not textually change when
  the `ema()` helper it calls changes. Hashing the module catches helper edits
  that per-lambda hashing would silently miss.

Within a valid file, each column is keyed by parameter signature, so a threshold
sweep (indicator params unchanged) is a pure read, while changing a *window* param
computes the new column. Validated bit-identical across all 2124 tickers /
31,860 columns, and a full cache-on run reproduces the pre-cache baseline exactly.

**Honest payoff.** ~1.6× on `prepare()` warm (23 s vs 37 s), ~1.2× on a full run.
The ceiling is that `prepare()` still loads all 2124 **price** parquet (~20 s)
every run — the same file-open wall, one layer down. Cold write penalty is small
(~5 s). Enabled via `signal_engine.indicator_cache_dir`; empty string disables it.
**Live mode gains nothing** (price refreshes daily → invalidates daily → it just
recomputes once), so the value is entirely the WF tuning loop.

---

## The sweep harness

`run_sweep(config, logger, tickers, variants)` builds the threshold-independent
resources **once** via `WalkForwardRunner.build_shared()` — the walker (all price
loads), the prepared indicators, the benchmark regime series — then runs each
variant with `runner.run(tickers, shared=...)`, which reuses them and reruns only
the threshold-dependent work (the signal index + the portfolio day loop).

```python
from walk_forward.sweep import run_sweep
variants = [("6%", {"signal_engine.terminal_range_max_pct": 6.0}),
            ("7%", {"signal_engine.terminal_range_max_pct": 7.0})]
results = run_sweep(config, logger, tickers, variants)   # [{label, run_id, summary}, ...]
```

Each variant writes a normal run to `wf_sim.db` (fresh `run_id`, cleared RL
state) — indistinguishable from running the CLI once per variant, just faster.

**Constraint — thresholds only.** The shared `prepared_data` is built with one
indicator parameter set, so variants may vary only gate *thresholds*, not
indicator *windows*. This is enforced, not assumed: `SharedSetup` carries the
indicator-param *signature* it was built with, and `run(shared=...)` raises if a
variant's signature differs — a window change fails loudly instead of silently
reusing the wrong indicators.

**Reusing the walker is safe** because `DataFrameWalker.advance()` only sets a
date bound (no incremental state), so re-seeding it back to the start each variant
is a no-op-safe reset. Variants run sequentially and only ever *read* (slice) the
shared prepared frames, so there is no mutation or concurrency hazard.

**Honest payoff.** ~1.6-1.9× for a small sweep, growing with variant count as the
one-time shared setup amortises. Validated: a 3-variant sweep reproduced the three
equivalent standalone runs bit-for-bit.

---

## Which to use

| Situation | Use |
|---|---|
| A batch of thresholds in one go | **sweep harness** (best; shared setup once) |
| Separate `python -m walk_forward run` invocations over time | **indicator cache** (persists across processes) |
| Both | they compose — combined ≈ 2× vs the original per-run-prepare path |

Neither is dramatic alone: indicator compute is simply cheap relative to the
IO/index floors. Together they roughly halve the tuning-loop wall-clock, and — the
non-negotiable part — both are provably lossless.
