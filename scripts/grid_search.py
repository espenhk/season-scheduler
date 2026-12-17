#!/usr/bin/env python3
"""Sweep a solver's settings over a grid and rank the cells against the defaults (#125).

Each (settings, seed) pair is one run of the benchmark harness (#97); results
append to <out>/cells.csv, so a rerun skips finished cells, and the ranked
table goes to <out>/summary.md.

    python scripts/grid_search.py --spec docs/grids/local-schedule.yml --world small --out schedules/grid
    python scripts/grid_search.py --world small --iterations 4000 --seeds 1,2,3 \\
        --param restarts=2,4,8 --param start_temperature=0.25,0.5,1
    python scripts/grid_search.py --spec docs/grids/local-schedule.yml --spec docs/grids/local-tail.yml --out schedules/grid
    python scripts/grid_search.py --world 2026 --param 'operator_base_weights=[0.55,0.2,0.15,0.1,0,0],[0.4,0.3,0.2,0.1,0,0]'

Parameters are field names of the solver's settings object; a value may be a
`[a,b,...]` list. The default settings are always run as the reference. Each
cell's solver gets one worker. In `--iterations` mode the numbers do not depend
on `--jobs`; `--time-budget` cells compete for cores, so keep `--jobs` low.
Local search depends on string hash order (#143): set PYTHONHASHSEED to compare
runs made in separate invocations.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.solvers.bench import WORLDS  # noqa: E402
from terminliste.solvers.grid import (  # noqa: E402
    cpu_jobs,
    describe,
    expand_grid,
    grid_to_markdown,
    load_spec,
    make_tasks,
    parse_param,
    record_key,
    run_grid,
    sample_cells,
    split_values,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spec", type=Path, action="append", default=[], help="YAML grid (repeatable): title, solver, worlds, seeds, iterations, time_budget, params, random, runs")
    p.add_argument("--param", action="append", default=[], metavar="NAME=V1,V2", help="repeatable; adds to the spec's params")
    p.add_argument("--solver", help="local or cpsat (default local)")
    p.add_argument("--world", action="append", choices=sorted(WORLDS), help="repeatable (default small)")
    p.add_argument("--seeds", help="comma-separated (default 1,2,3)")
    budget = p.add_mutually_exclusive_group()
    budget.add_argument("--iterations", type=int, help="local search move count per run (default 4000)")
    budget.add_argument("--time-budget", type=float, help="wall-clock seconds per run")
    p.add_argument("--random", type=int, metavar="N", help="run N cells sampled from the grid, plus the defaults")
    p.add_argument("--sample-seed", type=int, help="seed of the --random sample (default 0)")
    p.add_argument("--jobs", type=int, default=cpu_jobs(), help="parallel cells (default: cpu count)")
    p.add_argument("--summary-out", type=Path, help="also write the summary here (to commit it)")
    p.add_argument("--out", type=Path, default=PROJECT_ROOT / "schedules" / "grid", help="folder for cells.csv and summary.md")
    return p.parse_args(argv)


def _grids(args: argparse.Namespace) -> list[tuple[str | None, list]]:
    """(title, tasks) per grid: one per --spec, or the one the flags describe."""
    specs = [(path.stem, load_spec(path)) for path in args.spec] or [(None, {})]
    # Flags that set worlds, seeds or the budget replace every `runs` block, which would all be one grid.
    flagged = any(v is not None for v in (args.world, args.seeds, args.iterations, args.time_budget))
    grids = []
    for stem, spec in specs:
        # `runs` gives a spec its own worlds, seeds and budget per block.
        for block in [{}] if flagged else spec.get("runs") or [{}]:
            grids.append((spec.get("title", stem), _tasks(args, {**spec, **block})))
    return grids


def _tasks(args: argparse.Namespace, spec: dict) -> list:
    solver = args.solver or spec.get("solver", "local")
    worlds = args.world or spec.get("worlds") or ["small"]
    unknown = [w for w in worlds if w not in WORLDS]
    if unknown:
        raise ValueError(f"unknown world {', '.join(map(str, unknown))} — expected {', '.join(sorted(WORLDS))}")
    seeds = [int(s) for s in split_values(args.seeds)] if args.seeds else spec.get("seeds", [1, 2, 3])
    iterations = args.iterations if args.iterations is not None else spec.get("iterations")
    time_budget = args.time_budget if args.time_budget is not None else spec.get("time_budget")
    if iterations is not None and time_budget is not None:
        raise ValueError("give iterations or time_budget, not both")
    if iterations is None and time_budget is None:
        iterations = 4000
    if iterations is not None and solver != "local":
        raise ValueError(f"{solver} ignores iterations — use --time-budget")
    params = dict(spec.get("params", {}))
    for flag in args.param:
        name, values = parse_param(flag)
        params[name] = values
    cells = expand_grid(solver, params)
    n_random = args.random if args.random is not None else spec.get("random")
    if n_random is not None:
        sample_seed = args.sample_seed if args.sample_seed is not None else spec.get("sample_seed", 0)
        cells = sample_cells(cells, n_random, sample_seed)
    kind, budget = ("iterations", iterations) if iterations is not None else ("seconds", time_budget)
    return make_tasks(worlds, solver, cells, seeds, kind, budget)


def run(args: argparse.Namespace) -> str:
    grids = _grids(args)
    # The same run in two grids (the defaults, usually) is measured once.
    unique = {t.key: t for _, tasks in grids for t in tasks}
    print(f"grid: {len(grids)} grid(s), {len(unique)} runs", file=sys.stderr)

    def progress(r) -> None:
        print(f"{r.world} {describe(r.solver, r.settings)} seed {r.seed}: {r.status} best={r.best_points} {r.elapsed_s:.1f}s", file=sys.stderr)

    records = run_grid(list(unique.values()), args.out / "cells.csv", args.jobs, progress)
    by_key = {record_key(r): r for r in records}
    blocks, last_title = [], None
    for title, tasks in grids:
        chosen = [by_key[t.key] for t in tasks if t.key in by_key]
        table = grid_to_markdown(chosen, level=4 if title else 3)
        heading = f"### {title}\n\n" if title and title != last_title else ""
        blocks.append(heading + table)
        last_title = title
    table = "\n".join(blocks)
    (args.out / "summary.md").write_text(table, encoding="utf-8")
    if args.summary_out:
        args.summary_out.parent.mkdir(parents=True, exist_ok=True)
        args.summary_out.write_text(table, encoding="utf-8")
    return table


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        print(run(args))
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
