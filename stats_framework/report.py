# ---------------------------------------------------------------------------
# report.py — printing a study's verdict
#
# One table, four rows, and a verdict that is deliberately blunt.  The framework
# is only useful if a failure reads as a failure; a hedged summary invites the
# "let me just tweak it and rerun" that destroys the statistics (registry.py).
# ---------------------------------------------------------------------------

from __future__ import annotations

W = 84


def header(strategy, dataset: str, bars: int, grid: int, n_perm: int, mode: str) -> None:
    print("=" * W)
    print(f"STATISTICAL STUDY — {strategy.name}")
    print("=" * W)
    print(f"  dataset        {dataset}   ({bars} bars)")
    print(f"  grid           {grid} configurations   min_trades {strategy.min_trades}"
          f"   warmup {strategy.warmup}")
    print(f"  permutations   {n_perm}   mode '{mode}'   "
          f"(p floor {1 / (n_perm + 1):.4f})")


def step_line(r) -> None:
    print("-" * W)
    verdict = "" if r.passed is None else ("  PASS" if r.passed else "  FAIL")
    p = "" if r.p_value is None else f"   p = {r.p_value:.4f}"
    print(f"  {r.name:<34} stat = {r.stat:>8.3f}{p}{verdict}")
    d = r.detail
    if "params" in d:
        print(f"      best params      {d['params']}")
    if "trades" in d and d["trades"] is not None:
        print(f"      trades {d['trades']}   exposure "
              f"{d.get('exposure', float('nan')):.2f}   "
              f"total {d.get('total', float('nan')):+.1%}   "
              f"maxDD {d.get('maxdd', float('nan')):+.1%}")
    if "null_mean" in d:
        print(f"      null mean {d['null_mean']:.3f}   "
              f"over {d['n_perm']} permutations")
    if "real_trades" in d and d.get("null_trades") is not None:
        # Diagnostic for the volatility-clustering caveat: if the synthetic world
        # produces a very different trade count, the two sides are not comparable
        # and the p-value deserves scepticism.
        print(f"      trade-count check   real {d['real_trades']}  vs  "
              f"permuted mean {d['null_trades']:.0f}")
    if "folds" in d:
        print(f"      {d['folds']} folds   parameters changed {d['param_changes']}x"
              f"   {d['trades']} trades")


def verdict(results, n_prior: int) -> str:
    """Overall call, with a reminder of how many families we have already tried."""
    print("=" * W)
    gated = [r for r in results if r.passed is not None]
    survived = all(r.passed for r in gated) and bool(gated)
    if survived:
        line = "SURVIVED all gates — candidate for Tier 2 (walk_forward/) confirmation"
    else:
        first = next(r for r in gated if not r.passed)
        line = f"DEAD at '{first.name}' — the family is finished, do not tweak and retest"
    print(f"  {line}")
    if n_prior:
        print(f"  NOTE: {n_prior} strategy famil{'y' if n_prior == 1 else 'ies'} already "
              f"tested. At alpha=0.05 the chance of at least one false positive across "
              f"{n_prior + 1} attempts is ~{1 - 0.95 ** (n_prior + 1):.0%}.")
    print("=" * W)
    return line
