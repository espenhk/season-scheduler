#!/usr/bin/env python3
"""Compare solvers on solution quality, feasibility and time (#97).

For every world x solver x seed x budget it runs one solve and records the
best and mean option score, whether the best option is feasible, time to first
feasible, iterations and how far apart the options are. Writes a CSV of every
cell and a Markdown summary table.

    python scripts/bench_solvers.py --world small
    python scripts/bench_solvers.py --world 2026 --solver local --seeds 1,2,3 --iterations 20000
    python scripts/bench_solvers.py --world small --seconds 5 --out schedules/bench

`--iterations` gives every solver a fixed amount of work (local search moves;
CP-SAT's deterministic single-worker mode, 0.005 deterministic seconds each), so
scores are the same on any machine; `--seconds` paces every solver by
wall-clock. `--cpsat-seconds` keeps CP-SAT on a wall-clock budget (all its
workers) in `--iterations` mode. Solvers that are not
installed show up as skipped rather than stopping the run.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.solvers import parse_solver_names  # noqa: E402
from terminliste.solvers.bench import (  # noqa: E402
    WORLDS,
    CellRecord,
    records_to_csv,
    run_cell,
    summarize,
    summary_to_markdown,
)
from terminliste.solvers.multi import SOLVER_NAMES  # noqa: E402


def _numbers(text: str, cast) -> list:
    return [cast(part) for part in text.split(",") if part.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--world", action="append", choices=sorted(WORLDS), help="repeatable; default small"
    )
    p.add_argument(
        "--solver",
        action="append",
        help=f"comma-separated or repeated ({', '.join(SOLVER_NAMES)}); default: all of them",
    )
    p.add_argument("--seeds", default="1,2,3", help="comma-separated seeds (default 1,2,3)")
    budget = p.add_mutually_exclusive_group()
    budget.add_argument(
        "--iterations",
        help=(
            "comma-separated iteration budgets (default 4000): local search moves, and CP-SAT's "
            "deterministic single-worker budget (0.005 deterministic s each, at least 400) "
            "unless --cpsat-seconds is given"
        ),
    )
    budget.add_argument("--seconds", help="comma-separated wall-clock budgets for every solver")
    p.add_argument(
        "--cpsat-seconds",
        type=float,
        default=None,
        help="with --iterations, run CP-SAT on this wall-clock budget instead of the iteration count",
    )
    p.add_argument("--top-n", type=int, default=3)
    p.add_argument("--out", help="write cells.csv and summary.md into this folder")
    return p.parse_args(argv)


def run(args: argparse.Namespace, scheduler_factory=None) -> list[CellRecord]:
    solvers = parse_solver_names(args.solver or [",".join(SOLVER_NAMES)])
    seeds = _numbers(args.seeds, int)
    by_time = args.seconds is not None
    budgets = _numbers(args.seconds, float) if by_time else _numbers(args.iterations or "4000", int)
    records: list[CellRecord] = []
    for world in args.world or ["small"]:
        base = WORLDS[world]()
        base.top_n = args.top_n
        for solver in solvers:
            if by_time:
                cell_budgets = [{"time_budget_s": b} for b in budgets]
            elif solver != "local" and args.cpsat_seconds is not None:
                # Once per seed: the wall-clock budget does not vary with the iteration list.
                cell_budgets = [{"time_budget_s": args.cpsat_seconds}]
            else:
                cell_budgets = [{"iterations": b} for b in budgets]
            for kwargs in cell_budgets:
                for seed in seeds:
                    record = run_cell(
                        base,
                        solver,
                        world=world,
                        seed=seed,
                        scheduler_factory=scheduler_factory,
                        **kwargs,
                    )
                    records.append(record)
                    print(
                        f"{world} {solver} seed {seed} {record.budget_kind} {record.budget:g}: "
                        f"{record.status} best={record.best_points} feasible={record.feasible} "
                        f"{record.elapsed_s:.1f}s",
                        file=sys.stderr,
                    )
    return records


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        records = run(args)
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    table = summary_to_markdown(summarize(records))
    print(table)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "cells.csv").write_text(records_to_csv(records), encoding="utf-8")
        (out / "summary.md").write_text(table, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
