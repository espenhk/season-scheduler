#!/usr/bin/env python3
"""Compare `local`, `cpsat` and `local+cpsat` at an equal wall-clock budget, paired per seed (#128).

    python scripts/bench_hybrid.py --world small --seeds 1,2,3,4,5,6,7,8 --seconds 10
    python scripts/bench_hybrid.py --world 2026 --seeds 1,2,3,4,5,6,7,8 --seconds 60
    python scripts/bench_hybrid.py --world small --seeds 1,2,3,4,5,6,7,8 --iterations 4000

`--iterations` is the reproducible mode: local search moves and CP-SAT's deterministic single-worker
budget (0.005 deterministic s each), the same numbers on any machine; the hybrid splits it.

Every solver gets the same request and the same total budget; the hybrid splits it
(`--anneal-share`) between its annealing and CP-SAT phases. Prints a Markdown report: one row per
solver, the per-seed differences against the hybrid, and what the hybrid's CP-SAT phase did with
the annealed options (how many matches it could hint, how often its result scored no better than
its start and was discarded).
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.solvers import get_scheduler  # noqa: E402
from terminliste.solvers.bench import (  # noqa: E402
    WORLDS,
    CellRecord,
    run_cell,
    summarize,
    summary_to_markdown,
)
from terminliste.solvers.hybrid import HybridScheduler  # noqa: E402
from terminliste.solvers.settings import HybridSettings  # noqa: E402

SOLVERS = ("local", "cpsat", "local+cpsat")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--world", choices=sorted(WORLDS), default="small")
    p.add_argument("--seeds", default="1,2,3,4,5,6,7,8")
    budget = p.add_mutually_exclusive_group()
    budget.add_argument(
        "--seconds", type=float, help="total wall-clock budget of every solver (default 10)"
    )
    budget.add_argument(
        "--iterations", type=int, help="total iteration budget of every solver (reproducible)"
    )
    p.add_argument("--anneal-share", type=float, default=HybridSettings().anneal_share)
    p.add_argument("--top-n", type=int, default=3)
    return p.parse_args(argv)


def paired(cells: dict[str, dict[int, CellRecord]], left: str, right: str) -> str:
    """Per-seed difference `left - right` in best points: mean ± standard error, the range, the
    wins / ties / losses, and the 2-SE verdict the grid rig uses."""
    diffs = [
        cells[left][seed].best_points - cells[right][seed].best_points
        for seed in cells[left]
        if seed in cells[right]
        and cells[left][seed].best_points is not None
        and cells[right][seed].best_points is not None
    ]
    if len(diffs) < 2:
        return f"| {left} − {right} | – | – | – | – |"
    mean = statistics.fmean(diffs)
    se = statistics.stdev(diffs) / len(diffs) ** 0.5
    wins, losses = sum(d > 1e-9 for d in diffs), sum(d < -1e-9 for d in diffs)
    verdict = "better" if mean > 2 * se else "worse" if mean < -2 * se else "within noise"
    return (
        f"| {left} − {right} | {mean:+.2f} ± {se:.2f} | {min(diffs):+.2f} … {max(diffs):+.2f} | "
        f"{wins} / {len(diffs) - wins - losses} / {losses} of {len(diffs)} | {verdict} |"
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    base = WORLDS[args.world]()
    base.top_n = args.top_n
    cells: dict[str, dict[int, CellRecord]] = {name: {} for name in SOLVERS}
    outcomes = []
    for seed in seeds:
        for name in SOLVERS:
            scheduler = (
                HybridScheduler(HybridSettings(anneal_share=args.anneal_share))
                if name == "local+cpsat"
                else get_scheduler(name)
            )
            budget = (
                {"iterations": args.iterations}
                if args.iterations
                else {"time_budget_s": args.seconds or 10.0}
            )
            record = run_cell(
                base, name, world=args.world, seed=seed, scheduler=scheduler, **budget
            )
            cells[name][seed] = record
            if name == "local+cpsat":
                outcomes.extend(scheduler.start_outcomes)
            print(
                f"{args.world} {name} seed {seed}: {record.status} best={record.best_points} "
                f"feasible={record.feasible} {record.elapsed_s:.1f}s",
                file=sys.stderr,
            )
    records = [r for name in SOLVERS for r in cells[name].values()]
    print(summary_to_markdown(summarize(records)))
    print(
        "\n| Paired per seed | Mean ± SE | Range | Wins / ties / losses | At 2 SE |\n|---|---|---|---|---|"
    )
    print(paired(cells, "local+cpsat", "local"))
    print(paired(cells, "local+cpsat", "cpsat"))
    print(paired(cells, "local", "cpsat"))

    ran = [o for o in outcomes if o.cpsat_points is not None]
    hinted, total = sum(o.hinted for o in outcomes), sum(o.total for o in outcomes)
    print(
        f"\nHybrid, {len(seeds)} seeds x {args.top_n} annealed options = {len(outcomes)} starts: "
        f"{hinted} of {total} matches hinted ({hinted / total:.1%}); CP-SAT produced a schedule for {len(ran)}, "
        f"which scored better than its start for {sum(o.kept == 'cpsat' for o in ran)} and no better "
        f"(discarded) for {sum(o.kept == 'start' for o in ran)}; "
        f"{len(outcomes) - len(ran)} starts got no CP-SAT schedule; "
        f"{sum(o.fallbacks for o in outcomes)} of {sum(o.solves for o in outcomes)} hinted solves "
        "fell back to a partial hint (the hint could not be completed)."
        if total
        else "\nNo hybrid starts were solved."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
