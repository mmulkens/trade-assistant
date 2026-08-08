# ---------------------------------------------------------------------------
# __main__.py — CLI for the statistical framework
#
#   python -m stats_framework run trend --ticker ^GSPC --perms 200
#   python -m stats_framework run marubozu --perms 200
#   python -m stats_framework list
#
# Steps 1 and 2 run on the in-sample slice (everything before --split).  Steps 3
# and 4 roll their own train/test windows across the full series, so the OOS
# region is only ever touched by walk-forward machinery — never by the optimiser
# directly.
# ---------------------------------------------------------------------------

from __future__ import annotations

import argparse
import os
import sys
import time

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from data_fetcher import cache as cache_store  # noqa: E402
from stats_framework import registry, report, results, steps  # noqa: E402
from stats_framework.strategies import REGISTRY  # noqa: E402


def _progress(label: str):
    start = time.time()

    def tick(k: int, n: int) -> None:
        if k % 10 == 0 or k == n:
            el = time.time() - start
            eta = el / k * (n - k)
            print(f"\r      {label}: {k}/{n}   elapsed {el:5.0f}s   eta {eta:5.0f}s",
                  end="", flush=True)
        if k == n:
            print()
    return tick


def main() -> None:
    ap = argparse.ArgumentParser(prog="stats_framework")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run the four-step study on a strategy")
    r.add_argument("strategy", choices=sorted(REGISTRY))
    r.add_argument("--ticker", default="^GSPC")
    r.add_argument("--universe", type=int, default=0,
                   help="panel mode: use the N most liquid cached names")
    r.add_argument("--start", default="2013-01-01")
    r.add_argument("--split", default="2021-01-01", help="in-sample / OOS boundary")
    r.add_argument("--perms", type=int, default=200)
    r.add_argument("--mode", default="component", choices=["component", "bar"])
    r.add_argument("--train", type=int, default=1000, help="walk-forward train bars")
    r.add_argument("--step", type=int, default=125, help="walk-forward test bars")
    r.add_argument("--alpha", type=float, default=0.05)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--skip-wf", action="store_true",
                   help="steps 1-2 only (step 4 is the expensive one)")
    r.add_argument("--step1-only", action="store_true",
                   help="stop after the in-sample sieve, before spending permutations")
    r.add_argument("--no-save", action="store_true",
                   help="skip writing the grids to results/")

    sub.add_parser("list", help="show the registry of everything tested so far")
    args = ap.parse_args()

    if args.cmd == "list":
        print(registry.summary())
        return

    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    cache_dir = os.path.join(ROOT, cfg["data_fetcher"]["cache_dir"].lstrip("./"))

    strategy = REGISTRY[args.strategy]
    bench = cache_store.load("^GSPC", cache_dir)
    cal = bench.loc[bench.index >= args.start].index

    if args.universe:
        # Panel: every frame reindexed onto one calendar, which permute() requires
        # so the shared shuffle can preserve cross-sectional structure.
        snap = os.path.join(ROOT, "sandbox", "out",
                            f"liquidity_{cal[0].date()}_{cal[-1].date()}.csv")
        if not os.path.exists(snap):
            raise SystemExit(f"liquidity ranking not found: {snap}")
        import pandas as pd
        names = pd.read_csv(snap)["ticker"].head(args.universe).tolist()
        data = {}
        for t in names:
            d = cache_store.load(t, cache_dir)
            if d is not None:
                data[t] = d.loc[d.index >= args.start].reindex(cal)
        df = data
        label = f"{len(data)} names"
        in_sample = {k: v.loc[v.index < args.split] for k, v in data.items()}
        n_bars = len(cal)
        is_bars = int((cal < args.split).sum())
    else:
        df = cache_store.load(args.ticker, cache_dir)
        if df is None:
            raise SystemExit(f"no cached data for {args.ticker}")
        df = df.loc[df.index >= args.start]
        in_sample = df.loc[df.index < args.split]
        label = args.ticker
        n_bars, is_bars = len(df), len(in_sample)

    is_floor = strategy.trade_floor(is_bars)
    report.header(strategy, label, n_bars, strategy.grid_size(), args.perms, args.mode,
                  floor=is_floor)
    print(f"  in-sample      {cal[0].date()} .. "
          f"{cal[cal < args.split][-1].date()}   ({is_bars} bars)")

    out = []
    save = not args.no_save
    run_dir = results.new_run(strategy.name) if save else None
    if run_dir:
        results.save_meta(run_dir, {
            "strategy": strategy.name, "dataset": label, "start": args.start,
            "split": args.split, "grid": strategy.grid_size(), "perms": args.perms,
            "mode": args.mode, "seed": args.seed, "alpha": args.alpha,
            "min_trades": strategy.min_trades,
            "min_trades_per_year": strategy.min_trades_per_year,
            "min_trades_effective_in_sample": is_floor, "warmup": strategy.warmup,
            "objective": strategy.objective, "bars": n_bars, "in_sample_bars": is_bars,
            "param_space": {k: list(v) for k, v in strategy.param_space.items()},
        })

    grid1 = [] if save else None
    s1 = steps.step1_in_sample(strategy, in_sample, collect=grid1)
    report.step_line(s1)
    out.append(s1)
    step1_df = results.save_step1(run_dir, grid1) if run_dir else None
    if run_dir:
        print(f"      grid written     {os.path.relpath(run_dir, ROOT)}")
    if not s1.passed:
        print("      (no point permuting a strategy that cannot even fit in-sample)")

    if s1.passed and not args.step1_only:
        sink = {} if save else None
        s2 = steps.step2_is_mcpt(strategy, in_sample, n_perm=args.perms, seed=args.seed,
                                 mode=args.mode, alpha=args.alpha,
                                 progress=_progress("step 2"), sink=sink)
        report.step_line(s2)
        out.append(s2)
        if run_dir and sink:
            results.save_step2(run_dir, sink["order"], sink["scores"],
                               sink["trades"], sink["best"])
            pc = results.per_config_pvalues(run_dir, step1_df)
            n_sig = int((pc["p"] <= 0.05).sum())
            n_val = int(pc["p"].notna().sum())
            print(f"      null written     {sink['scores'].shape[0]}x"
                  f"{sink['scores'].shape[1]} surface; per-config map: "
                  f"{n_sig}/{n_val} at p<=0.05, median p {pc['p'].median():.3f}")
            print("                       (a map, not a test — adjacent configs are "
                  "near-identical, so no clean chance baseline applies)")

        if s2.passed and not args.skip_wf:
            s3 = steps.step3_walk_forward(strategy, df, args.train, args.step)
            report.step_line(s3)
            out.append(s3)

            s4 = steps.step4_wf_mcpt(strategy, df, args.train, args.step,
                                     n_perm=args.perms, seed=args.seed, mode=args.mode,
                                     alpha=args.alpha, progress=_progress("step 4"))
            report.step_line(s4)
            out.append(s4)

    report.verdict(out, registry.families_tested(exclude=strategy.name),
                   complete=not args.step1_only)
    registry.record(strategy.name, label, out,
                    {"perms": args.perms, "mode": args.mode, "split": args.split,
                     "train": args.train, "step": args.step, "alpha": args.alpha,
                     "grid": strategy.grid_size()})


if __name__ == "__main__":
    main()
