#!/usr/bin/env python3
"""Compare `alns` with `local` at one budget, paired per seed, and say what its sub-solves did (#101).

    python scripts/bench_alns.py --world small --seeds 1,2,3,4,5,6,7,8 --iterations 8000
    python scripts/bench_alns.py --world 2026 --seeds 1,2,3,4,5,6,7,8 --seconds 90

Runs through `run_cell`, one cell per solver and seed, like `scripts/bench_solvers.py`, and then
prints each solver's mean best-option points, the paired `alns - local` difference with its
standard error, and `alns`'s audit summed over the seeds. `--iterations` is the same count for
both, which is not the same compute: `alns` spends 30% of it as CP-SAT sub-solves, which take
more wall-clock time than the moves they stand for. `--seconds` is the same wall clock for both.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.solvers import get_scheduler  # noqa: E402
from terminliste.solvers.bench import WORLDS, run_cell  # noqa: E402

AUDIT_FIELDS = (
    "sub_solves",
    "improved",
    "model_only",
    "neutral",
    "unchanged",
    "infeasible",
    "timed_out",
    "at_limit",
    "worse",
    "fallbacks",
    "skipped_empty",
    "reverted_options",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--world", choices=sorted(WORLDS), default="small")
    p.add_argument("--seeds", default="1,2,3")
    budget = p.add_mutually_exclusive_group(required=True)
    budget.add_argument("--iterations", type=int)
    budget.add_argument("--seconds", type=float)
    p.add_argument("--top-n", type=int, default=3)
    return p.parse_args(argv)


def run(args: argparse.Namespace) -> dict:
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    base = WORLDS[args.world]()
    base.top_n = args.top_n
    budget = {"iterations": args.iterations} if args.iterations else {"time_budget_s": args.seconds}
    cells: dict[str, dict[int, object]] = {"local": {}, "alns": {}}
    audits = []
    for seed in seeds:
        for solver in ("local", "alns"):
            scheduler = get_scheduler(solver)
            cells[solver][seed] = run_cell(
                base, solver, world=args.world, seed=seed, scheduler=scheduler, **budget
            )
            if solver == "alns":
                audits.append(scheduler.last_audit)
            print(
                f"{args.world} {solver} seed {seed}: {cells[solver][seed].best_points}",
                file=sys.stderr,
            )
    return {"cells": cells, "audits": audits}


def report(result: dict) -> str:
    cells, audits = result["cells"], result["audits"]
    lines = ["| solver | best pts (mean) | feasible | wall s (mean) |", "|---|---|---|---|"]
    for solver, by_seed in cells.items():
        ok = [c for c in by_seed.values() if c.best_points is not None]
        lines.append(
            f"| {solver} | {statistics.fmean(c.best_points for c in ok):.2f} | "
            f"{sum(1 for c in ok if c.feasible)}/{len(by_seed)} | "
            f"{statistics.fmean(c.elapsed_s for c in by_seed.values()):.1f} |"
        )
    diffs = [
        cells["alns"][s].best_points - cells["local"][s].best_points
        for s in cells["alns"]
        if cells["alns"][s].best_points is not None and cells["local"][s].best_points is not None
    ]
    if len(diffs) > 1:
        se = statistics.stdev(diffs) / len(diffs) ** 0.5
        lines.append(
            f"\nalns - local: {statistics.fmean(diffs):+.2f} ({se:.2f} se), ahead on "
            f"{sum(d > 0 for d in diffs)}/{len(diffs)} seeds"
        )
    totals = {f: sum(getattr(a, f) for a in audits) for f in AUDIT_FIELDS}
    lines.append(
        "\nalns sub-solves, summed over the seeds: "
        + ", ".join(f"{k} {v}" for k, v in totals.items())
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    print(report(run(parse_args(argv))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
