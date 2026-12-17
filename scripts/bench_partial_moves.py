#!/usr/bin/env python3
"""Compare local search with and without the partial moves and the random draw (#99).

Four arms of `LocalSearchSettings` (`off`, `moves`, `draw`, `both`) run on the same
seeds through the benchmark harness's `run_cell`, one scheduler per arm. Prints each
arm's best-option points (mean, sd), every arm's per-seed difference from `off`
(mean, sd, seeds ahead), and how often each operator was drawn, proposed a move and
had it accepted.

    PYTHONHASHSEED=0 python scripts/bench_partial_moves.py --world 2026 --seeds 1,2,3,4,5,6,7,8 --iterations 15000
    PYTHONHASHSEED=0 python scripts/bench_partial_moves.py --world 2026 --seeds 1,2,3,4,5,6,7,8 --seconds 40

`PYTHONHASHSEED` no longer changes the result (#143); the commands keep it so a run is
the same on any interpreter. Restarts run in this process (one worker) so the operator
counts are complete.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.scoring.incremental import DeltaScorer  # noqa: E402
from terminliste.solvers import LocalSearchScheduler, local_search  # noqa: E402
from terminliste.solvers.bench import WORLDS, run_cell  # noqa: E402
from terminliste.solvers.settings import LocalSearchSettings  # noqa: E402

OLD_WEIGHTS = (0.55, 0.20, 0.15, 0.10, 0.0, 0.0)
NEW_WEIGHTS = LocalSearchSettings().operator_base_weights
ARMS = {
    "off": {"operator_base_weights": OLD_WEIGHTS, "random_draw_share": 0.0},
    "moves": {"operator_base_weights": NEW_WEIGHTS, "random_draw_share": 0.0},
    "draw": {"operator_base_weights": OLD_WEIGHTS, "random_draw_share": 0.5},
    "both": {"operator_base_weights": NEW_WEIGHTS, "random_draw_share": 0.5},
}
OPERATORS = ["shift_day", "swap_rounds", "flip_orientation", "swap_teams", "swap_round_loop", "swap_team_chain"]


class _OperatorCounts:
    """Counts per operator, by wrapping the move picker and the scorer's accept."""

    def __init__(self) -> None:
        self.counts: dict[str, list[list[int]]] = defaultdict(lambda: [[0, 0, 0] for _ in OPERATORS])
        self.arm = ""
        self._last: int | None = None

    def install(self) -> None:
        apply, accept = local_search._MoveSet.apply, DeltaScorer.accept
        counts = self

        def counted_apply(moves, rng):
            undo = apply(moves, rng)
            row = counts.counts[counts.arm][moves.last_operator]
            row[0] += 1
            counts._last = moves.last_operator if undo is not None else None
            row[1] += undo is not None
            return undo

        def counted_accept(scorer):
            if counts._last is not None:
                counts.counts[counts.arm][counts._last][2] += 1
                counts._last = None
            return accept(scorer)

        local_search._MoveSet.apply = counted_apply
        DeltaScorer.accept = counted_accept


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--world", default="2026", choices=sorted(WORLDS))
    p.add_argument("--seeds", default="1,2,3,4,5,6,7,8")
    budget = p.add_mutually_exclusive_group(required=True)
    budget.add_argument("--iterations", type=int)
    budget.add_argument("--seconds", type=float)
    p.add_argument("--arms", default=",".join(ARMS), help="comma-separated; `off` is the reference")
    p.add_argument("--restarts", type=int, default=4)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    arms = args.arms.split(",")
    seeds = [int(s) for s in args.seeds.split(",")]
    request = WORLDS[args.world]()
    tally = _OperatorCounts()
    tally.install()
    points: dict[str, dict[int, float]] = {arm: {} for arm in arms}
    feasible: dict[str, int] = dict.fromkeys(arms, 0)
    # Seed-major, so a time-budgeted run shares the machine's load across the arms.
    for seed in seeds:
        for arm in arms:
            tally.arm = arm
            scheduler = LocalSearchScheduler(
                LocalSearchSettings.from_overrides({**ARMS[arm], "restarts": args.restarts, "workers": 1})
            )
            record = run_cell(
                request, arm, world=args.world, seed=seed, scheduler=scheduler,
                iterations=args.iterations, time_budget_s=args.seconds,
            )
            if record.status != "ok":
                print(f"{arm} seed {seed}: {record.status} {record.message}", file=sys.stderr)
                continue
            points[arm][seed] = record.best_points
            feasible[arm] += record.feasible
            print(f"seed {seed} {arm}: {record.best_points:.2f} ({record.iterations} moves)", file=sys.stderr)

    budget = f"{args.iterations} iterations" if args.iterations else f"{args.seconds:g} s"
    print(f"\n{args.world}, {budget}, seeds {args.seeds}, {args.restarts} restarts, one worker\n")
    print("| Arm | Best pts mean | sd | Feasible | Diff vs off, mean | Diff sd | Seeds ahead |")
    print("|---|---|---|---|---|---|---|")
    for arm in arms:
        values = list(points[arm].values())
        paired = [points[arm][s] - points["off"][s] for s in seeds if s in points[arm] and s in points.get("off", {})]
        sd = statistics.stdev(values) if len(values) > 1 else float("nan")
        diff = (
            f"{statistics.fmean(paired):+.2f} | {statistics.stdev(paired) if len(paired) > 1 else float('nan'):.2f}"
            f" | {sum(d > 0 for d in paired)}/{len(paired)}"
            if arm != "off" and paired
            else "– | – | –"
        )
        print(f"| {arm} | {statistics.fmean(values):.2f} | {sd:.2f} | {feasible[arm]}/{len(values)} | {diff} |")
    print("\nOperator draws / proposals / accepted, summed over seeds\n")
    print("| Operator | " + " | ".join(arms) + " |")
    print("|---|" + "---|" * len(arms))
    for index, name in enumerate(OPERATORS):
        cells = (" / ".join(str(n) for n in tally.counts[arm][index]) for arm in arms)
        print(f"| {name} | " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
