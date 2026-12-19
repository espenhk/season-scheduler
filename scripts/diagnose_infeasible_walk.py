#!/usr/bin/env python3
"""Count how often the infeasible walk (#127) takes a move that adds hard violations.

Runs local search in this process (one worker) and tallies, per operator, the proposals
that raise the hard count, how many of those the annealer accepted, and how many of the
accepted ones cost soft score (a worsening step through infeasible space, the thing the
walk exists for, as against a violation taken for a soft gain). Also the repairs it accepted
and what they cost. Soft change = cost change with the violations' own 10000 taken out.

    PYTHONHASHSEED=0 python scripts/diagnose_infeasible_walk.py --world 2026 --seeds 1,2 --iterations 15000 \\
        --scale 1,10,30 --operators coarse
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.scoring.base import HARD_PENALTY  # noqa: E402
from terminliste.scoring.incremental import DeltaScorer  # noqa: E402
from terminliste.solvers import LocalSearchScheduler, local_search  # noqa: E402
from terminliste.solvers.bench import WORLDS, run_cell  # noqa: E402
from terminliste.solvers.settings import LocalSearchSettings  # noqa: E402

NAMES = ("shift", "round swap", "flip", "team swap", "partial round", "partial team")


@dataclass
class Tally:
    violating: int = 0
    taken: int = 0
    taken_worse: int = 0
    repairs: int = 0
    repairs_taken: int = 0
    repair_loss: float = 0.0


def measure(
    world: str, seed: int, iterations: int, overrides: dict
) -> tuple[dict[int, Tally], float, bool, list[float]]:
    tallies: dict[int, Tally] = defaultdict(Tally)
    violating_soft: list[float] = []
    state = {"operator": 0, "pending": None}
    propose, accept = DeltaScorer.propose, DeltaScorer.accept
    apply = local_search._MoveSet.apply

    def traced_apply(self, rng):
        result = apply(self, rng)
        state["operator"] = self.last_operator
        return result

    def traced_propose(self, changed, prune=False):
        before_hard, before_cost = self.hard_count, self.cost
        cost, ids = propose(self, changed, prune)
        hard = self.proposed_hard
        soft_change = (
            None
            if cost == float("inf")
            else (cost - HARD_PENALTY * hard) - (before_cost - HARD_PENALTY * before_hard)
        )
        tally = tallies[state["operator"]]
        if hard > before_hard:
            tally.violating += 1
            if soft_change is not None:
                violating_soft.append(soft_change)
        elif hard < before_hard:
            tally.repairs += 1
        state["pending"] = (state["operator"], hard - before_hard, soft_change)
        return cost, ids

    def traced_accept(self):
        operator, change, soft_change = state["pending"]
        tally = tallies[operator]
        if change > 0:
            tally.taken += 1
            tally.taken_worse += soft_change > 0
        elif change < 0:
            tally.repairs_taken += 1
            tally.repair_loss += max(0.0, soft_change)
        return accept(self)

    DeltaScorer.propose, DeltaScorer.accept = traced_propose, traced_accept
    local_search._MoveSet.apply = traced_apply
    try:
        settings = LocalSearchSettings.from_overrides({"workers": 1, **overrides})
        record = run_cell(
            WORLDS[world](),
            "local",
            world=world,
            seed=seed,
            iterations=iterations,
            scheduler=LocalSearchScheduler(settings),
        )
    finally:
        DeltaScorer.propose, DeltaScorer.accept = propose, accept
        local_search._MoveSet.apply = apply
    return tallies, record.best_points, record.feasible, violating_soft


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--world", default="2026", choices=sorted(WORLDS))
    p.add_argument("--seeds", default="1,2")
    p.add_argument("--iterations", type=int, default=15000)
    p.add_argument(
        "--scale",
        default="1",
        help="comma-separated infeasible_temperature_scale values; 0 runs the default (walk off)",
    )
    p.add_argument("--operators", default="coarse", choices=["all", "coarse", "partial"])
    p.add_argument("--share", type=float, default=0.7)
    args = p.parse_args(argv)

    for scale in (float(x) for x in args.scale.split(",")):
        overrides = (
            {}
            if scale == 0
            else {
                "infeasible_walk": True,
                "infeasible_operators": args.operators,
                "infeasible_share": args.share,
                "infeasible_temperature_scale": scale,
            }
        )
        total: dict[int, Tally] = defaultdict(Tally)
        points = []
        soft: list[float] = []
        for seed in (int(x) for x in args.seeds.split(",")):
            tallies, best, feasible, changes = measure(args.world, seed, args.iterations, overrides)
            soft += changes
            points.append(f"{best:.2f}{'' if feasible else '!'}")
            for op, t in tallies.items():
                for name in t.__dataclass_fields__:
                    setattr(total[op], name, getattr(total[op], name) + getattr(t, name))
        label = "walk off" if scale == 0 else f"{args.operators}, temperature x{scale:g}"
        print(
            f"\n{args.world}, {args.iterations} it, seeds {args.seeds}: {label}; best points {' '.join(points)}"
        )
        if soft:
            soft.sort()
            print(
                f"soft change of the {len(soft)} unpruned violating proposals: p10 {soft[len(soft) // 10]:+.1f}, median {soft[len(soft) // 2]:+.1f}"
            )
        print(
            f"{'operator':14s} {'violating':>9s} {'taken':>6s} {'taken+worse':>11s} {'repairs':>8s} {'taken':>6s} {'soft lost':>9s}"
        )
        for op in sorted(total):
            t = total[op]
            print(
                f"{NAMES[op]:14s} {t.violating:9d} {t.taken:6d} {t.taken_worse:11d} {t.repairs:8d} {t.repairs_taken:6d} {t.repair_loss:9.1f}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
