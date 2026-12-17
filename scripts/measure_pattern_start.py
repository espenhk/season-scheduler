#!/usr/bin/env python3
"""What the joint starting draw is worth on the 2026 data (#122).

`draws` compares back-to-back home days of the initial schedule, before any
search, for a shuffle, a shuffle plus `align_dual_clubs`, and the draw from
`assign_placeholders`. `local` and `cpsat` compare a full solve with and
without the draw. Small on purpose: a handful of seeds, so read the spread
before the mean.

    python scripts/measure_pattern_start.py draws [--seeds 10]
    python scripts/measure_pattern_start.py local [--seeds 8] [--iterations 4000]
    python scripts/measure_pattern_start.py cpsat [--seeds 5] [--budget 40]
"""

from __future__ import annotations

import argparse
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
from terminliste.solvers import cpsat, local_search  # noqa: E402
from terminliste.solvers.base import SolveRequest  # noqa: E402
from terminliste.solvers.greedy import build_initial_schedule  # noqa: E402
from terminliste.solvers.pattern_start import assign_placeholders  # noqa: E402


def _setup():
    world = load_world(PROJECT_ROOT / "data")
    season = world.season("2026")
    competitions = [world.competition(c) for c in season.competitions]
    constraints = build_constraints(world, season, competitions)
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    plans = plan_slots(world, season, competitions, build_calendar(world, season))
    return world, season, competitions, constraints, ctx, plans


def _request(setup, seed, **kwargs):
    world, season, competitions, constraints, ctx, plans = setup
    return SolveRequest(
        world=world, season=season, competitions=competitions, constraints=constraints,
        ctx=ctx, seed=seed, slot_plans=plans, **kwargs,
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
                world, season, competitions, seed=seed, calendar=calendar, slot_plans=plans, **kwargs
            )
            score = evaluate(matches, constraints, ctx)
            rows[label].append((score.soft_total, score.result("consecutive_home_days").count))
    for label, found in rows.items():
        _report(label, found)
    print(f"assign_placeholders: {statistics.mean(elapsed):.1f}s per call (mean)")


def _solves(label_runs, seeds: int, run) -> None:
    for label, patch in label_runs:
        rows = []
        for seed in range(1, seeds + 1):
            score = run(seed, patch)
            rows.append((score.soft_total, score.result("consecutive_home_days").count))
            print(f"{label} seed {seed}: soft {rows[-1][0]:.1f}, back-to-back {rows[-1][1]}, "
                  f"hard violations {score.hard_violations}", flush=True)
        _report(label, rows)


def local(seeds: int, iterations: int) -> None:
    setup = _setup()

    def run(seed, pattern_start):
        request = _request(setup, seed, top_n=1, iterations=iterations, time_budget_s=60)
        result = local_search.LocalSearchScheduler(pattern_start=pattern_start).solve(request)
        return result.best.score

    _solves([("local", False), ("local+draw", True)], seeds, run)


def cp_sat(seeds: int, budget: float) -> None:
    setup = _setup()
    real = cpsat.assign_placeholders

    def run(seed, enabled):
        cpsat.assign_placeholders = real if enabled else (lambda *a, **k: [])
        request = _request(setup, seed, top_n=1, time_budget_s=budget)
        return cpsat.CpSatScheduler().solve(request).best.score

    _solves([("cpsat", False), ("cpsat+draw", True)], seeds, run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("draws").add_argument("--seeds", type=int, default=10)
    p = sub.add_parser("local")
    p.add_argument("--seeds", type=int, default=8)
    p.add_argument("--iterations", type=int, default=4000)
    p = sub.add_parser("cpsat")
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--budget", type=float, default=40.0)
    args = parser.parse_args()
    if args.mode == "draws":
        draws(args.seeds)
    elif args.mode == "local":
        local(args.seeds, args.iterations)
    else:
        cp_sat(args.seeds, args.budget)
