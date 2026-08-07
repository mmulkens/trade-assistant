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
from stats_framework import registry, report, steps  # noqa: E402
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

    sub.add_parser("list", help="show the registry of everything tested so far")
    args = ap.parse_args()

    if args.cmd == "list":
        print(registry.summary())
        return

    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    cache_dir = os.path.join(ROOT, cfg["data_fetcher"]["cache_dir"].lstrip("./"))

    strategy = REGISTRY[args.strategy]
    df = cache_store.load(args.ticker, cache_dir)
    if df is None:
        raise SystemExit(f"no cached data for {args.ticker}")
    df = df.loc[df.index >= args.start]
    in_sample = df.loc[df.index < args.split]

    report.header(strategy, f"{args.ticker}", len(df), strategy.grid_size(),
                  args.perms, args.mode)
    print(f"  in-sample      {in_sample.index[0].date()} .. {in_sample.index[-1].date()}"
          f"   ({len(in_sample)} bars)")

    results = []

    s1 = steps.step1_in_sample(strategy, in_sample)
    report.step_line(s1)
    results.append(s1)
    if not s1.passed:
        print("      (no point permuting a strategy that cannot even fit in-sample)")

    if s1.passed:
        s2 = steps.step2_is_mcpt(strategy, in_sample, n_perm=args.perms, seed=args.seed,
                                 mode=args.mode, alpha=args.alpha,
                                 progress=_progress("step 2"))
        report.step_line(s2)
        results.append(s2)

        if s2.passed and not args.skip_wf:
            s3 = steps.step3_walk_forward(strategy, df, args.train, args.step)
            report.step_line(s3)
            results.append(s3)

            s4 = steps.step4_wf_mcpt(strategy, df, args.train, args.step,
                                     n_perm=args.perms, seed=args.seed, mode=args.mode,
                                     alpha=args.alpha, progress=_progress("step 4"))
            report.step_line(s4)
            results.append(s4)

    report.verdict(results, registry.families_tested(exclude=strategy.name))
    registry.record(strategy.name, args.ticker, results,
                    {"perms": args.perms, "mode": args.mode, "split": args.split,
                     "train": args.train, "step": args.step, "alpha": args.alpha,
                     "grid": strategy.grid_size()})


if __name__ == "__main__":
    main()
