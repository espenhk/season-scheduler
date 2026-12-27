#!/usr/bin/env python3
"""What the joint starting draw is worth on the 2026 data (#122).

`draws` compares back-to-back home days of the initial schedule, before any
search, for a shuffle, a shuffle plus `align_dual_clubs`, and the draw from
`assign_placeholders`. `local` and `cpsat` run the benchmark harness's cells
(`terminliste/solvers/bench.py`, #97) with and without the draw and report each
arm's mean and sd of the best option's points and the paired per-seed difference.
Small on purpose: a handful of seeds.

    python scripts/measure_pattern_start.py draws [--seeds 10]
    python scripts/measure_pattern_start.py local [--seeds 8] [--iterations 4000 | --seconds 40]
                                            [--random-draw-share 0] [--world 2026]
    python scripts/measure_pattern_start.py cpsat [--seeds 5] [--budget 40]
"""

from __future__ import annotations

import argparse
import math
import os
import statistics
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.model.calendar import build_calendar  # noqa: E402
from terminliste.model.loader import load_world  # noqa: E402
from terminliste.model.travel import ApiTravelModel  # noqa: E402
from terminliste.scoring.base import EvalContext, evaluate  # noqa: E402
from terminliste.scoring.registry import build_constraints  # noqa: E402
from terminliste.slot_planner import plan_slots  # noqa: E402
from terminliste.solvers.base import SolveRequest  # noqa: E402
from terminliste.solvers.bench import WORLDS, run_cell, summarize, summary_to_markdown  # noqa: E402
from terminliste.solvers.cpsat import CpSatScheduler  # noqa: E402
from terminliste.solvers.greedy import build_initial_schedule  # noqa: E402
from terminliste.solvers.local_search import LocalSearchScheduler  # noqa: E402
from terminliste.solvers.pattern_start import assign_placeholders  # noqa: E402


def _setup():
    world = load_world(PROJECT_ROOT / "data")
    season, world = world.season("2026"), world.for_season("2026")
    competitions = [world.competition(c) for c in season.competitions]
    constraints = build_constraints(world, season, competitions)
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    plans = plan_slots(world, season, competitions, build_calendar(world, season))
    return world, season, competitions, constraints, ctx, plans


def _request(setup, seed, **kwargs):
    world, season, competitions, constraints, ctx, plans = setup
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=constraints,
        ctx=ctx,
        seed=seed,
        slot_plans=plans,
        **kwargs,
    )


def _report(label: str, rows: list[tuple[float, int]]) -> None:
    totals = [r[0] for r in rows]
    spread = statistics.pstdev(totals) if len(totals) > 1 else 0.0
    print(
        f"{label:>16}: soft mean {statistics.mean(totals):8.1f} (sd {spread:6.1f}), "
        f"back-to-back mean {statistics.mean(r[1] for r in rows):5.1f}, n={len(rows)}"
    )


def draws(seeds: int) -> None:
    setup = _setup()
    world, season, competitions, constraints, ctx, plans = setup
    calendar = build_calendar(world, season)
    rows: dict[str, list[tuple[float, int]]] = {"shuffle": [], "shuffle+align": [], "draw": []}
    elapsed = []
    for seed in range(1, seeds + 1):
        started = time.perf_counter()
        order = assign_placeholders(_request(setup, seed, iterations=1000), plans, 1)[0]
        elapsed.append(time.perf_counter() - started)
        for label, kwargs in (
            ("shuffle", {"align": False}),
            ("shuffle+align", {}),
            ("draw", {"team_order": order}),
        ):
            matches, _, _ = build_initial_schedule(
                world,
                season,
                competitions,
                seed=seed,
                calendar=calendar,
                slot_plans=plans,
                **kwargs,
            )
            score = evaluate(matches, constraints, ctx)
            rows[label].append((score.soft_total, score.result("consecutive_home_days").count))
    for label, found in rows.items():
        _report(label, found)
    print(f"assign_placeholders: {statistics.mean(elapsed):.1f}s per call (mean)")


def _sd(values: list[float]) -> float:
    return statistics.stdev(values) if len(values) > 1 else 0.0


class _Noting:
    """Wraps a scheduler and remembers whether its run had to retry on the data order."""

    def __init__(self, inner, log: list) -> None:
        self.inner, self.log, self.name = inner, log, inner.name

    def solve(self, request):
        result = self.inner.solve(request)
        self.log.append(any("retried" in str(n) for n in result.notes))
        return result


def solves(solver: str, world: str, seeds: int, overrides: dict | None = None, **budget) -> None:
    """The harness's cells for `solver` without and with the draw, per seed."""
    request = WORLDS[world]()
    request.top_n = 1
    arms = {}
    retried: dict[str, list[bool]] = {}
    for label, flag in (("without", False), ("with", True)):
        cls = LocalSearchScheduler if solver == "local" else CpSatScheduler
        # One worker, so a run does not depend on the machine's core count.
        extra = {"workers": 1, **(overrides or {})} if solver == "local" else {}
        retried[label] = []
        arms[label] = [
            run_cell(
                request,
                solver,
                world=world,
                seed=seed,
                scheduler=_Noting(cls(pattern_start=flag, **extra), retried[label]),
                **budget,
            )
            for seed in range(1, seeds + 1)
        ]
        print(summary_to_markdown(summarize(arms[label])), flush=True)
    print(f"load average at the end: {os.getloadavg()[0]:.1f} on {os.cpu_count()} cores")
    for seed, a, b in zip(range(1, seeds + 1), arms["without"], arms["with"], strict=True):

        def show(c):
            if c.best_points is None:
                return "no schedule"
            return f"{c.best_points:.2f} ({'feasible' if c.feasible else 'INFEASIBLE'})"

        print(
            f"seed {seed}: without {show(a)}, with {show(b)}{' [retried on the data order]' if retried['with'][seed - 1] else ''}"
        )
    print(f"runs with the draw that retried on the data order: {sum(retried['with'])} of {seeds}")
    points = {k: [c.best_points or 0.0 for c in v] for k, v in arms.items()}
    off, on = points["without"], points["with"]
    diffs = [b - a for a, b in zip(off, on, strict=True)]
    se = _sd(diffs) / math.sqrt(len(diffs))
    gain = statistics.mean(diffs)
    print(
        f"{solver} on {world}: best points without {statistics.mean(off):.2f} (sd {_sd(off):.2f}), "
        f"with {statistics.mean(on):.2f} (sd {_sd(on):.2f}); paired difference {gain:+.2f} "
        f"(sd {_sd(diffs):.2f}, se {se:.2f}, {gain / se if se else float('nan'):.1f} se), "
        f"ahead on {sum(d > 0 for d in diffs)} of {len(diffs)} seeds"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("draws").add_argument("--seeds", type=int, default=10)
    p = sub.add_parser("local")
    p.add_argument("--seeds", type=int, default=8)
    p.add_argument("--iterations", type=int, default=4000)
    p.add_argument(
        "--seconds", type=float, help="wall-clock budget per run instead of --iterations"
    )
    p.add_argument(
        "--random-draw-share", type=float, help="override LocalSearchSettings.random_draw_share"
    )
    p = sub.add_parser("cpsat")
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--budget", type=float, default=40.0)
    p.add_argument(
        "--iterations", type=int, help="deterministic budget (iterations) instead of --budget"
    )
    for p in sub.choices.values():
        p.add_argument("--world", choices=sorted(WORLDS), default="2026")
    args = parser.parse_args()
    if args.mode == "draws":
        draws(args.seeds)
    elif args.mode == "local":
        overrides = (
            {} if args.random_draw_share is None else {"random_draw_share": args.random_draw_share}
        )
        budget = (
            {"time_budget_s": args.seconds} if args.seconds else {"iterations": args.iterations}
        )
        solves("local", args.world, args.seeds, overrides, **budget)
    else:
        budget = (
            {"iterations": args.iterations} if args.iterations else {"time_budget_s": args.budget}
        )
        solves("cpsat", args.world, args.seeds, **budget)
