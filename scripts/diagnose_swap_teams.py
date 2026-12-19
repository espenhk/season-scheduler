#!/usr/bin/env python3
"""Count why `swap_teams` returns no proposal, and how often its proposals are accepted (#148).

Runs local search through the benchmark harness, one worker, with `--restarts` restarts per
seed, once with `random_draw_share=0` (every restart on the circle draw) and once with 0.5 (restart 1 of 3 on the random draw), on the team-swap-on mix
(0.44, 0.16, 0.12, 0.08, 0.12, 0.08). Every draw of the operator is classified by the first rule
that refuses it, in the order the operator checks them; "touches a pinned match" counts the draws
the pre-#148 rule would have refused, whatever else applies.

    PYTHONHASHSEED=0 python scripts/diagnose_swap_teams.py --world 2026 --seeds 1,2 --iterations 3000 --restarts 3
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.scoring.incremental import DeltaScorer  # noqa: E402
from terminliste.solvers import LocalSearchScheduler, local_search  # noqa: E402
from terminliste.solvers.bench import WORLDS, run_cell  # noqa: E402
from terminliste.solvers.settings import LocalSearchSettings  # noqa: E402

MIX = (0.44, 0.16, 0.12, 0.08, 0.12, 0.08)
SWAP_TEAMS = 3


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--world", default="2026", choices=sorted(WORLDS))
    p.add_argument("--seeds", default="1,2")
    p.add_argument("--iterations", type=int, default=3000)
    p.add_argument("--restarts", type=int, default=3)
    args = p.parse_args(argv)

    reasons: Counter[str] = Counter()
    touches_pinned = 0
    outcome = {"draws": 0, "proposed": 0, "accepted": 0, "last": False}
    original = local_search._MoveSet._swap_teams
    apply, accept = local_search._MoveSet.apply, DeltaScorer.accept

    def counted_swap(self, rng):
        nonlocal touches_pinned
        state = rng.getstate()
        competition_id = rng.choice(list(self._indexes_by_competition))
        competition = self._competitions[competition_id]
        team_a, team_b = rng.sample(list(competition.teams), 2)
        rng.setstate(state)  # the operator makes the same draws
        pair = {team_a, team_b}
        involved = [
            i
            for i in self._indexes_by_competition[competition_id]
            if pair & {self._matches[i].home_team, self._matches[i].away_team}
        ]
        touches_pinned += any(i in self._pinned_indexes for i in involved)
        if any(i in self._requirement_indexes for i in involved):
            reasons["a hard fixed requirement names a team in the pair"] += 1
            original(self, rng)  # keeps the random stream the operator's own
            return None
        undo = original(self, rng)
        if undo is not None:
            reasons["proposed"] += 1
            return undo
        reasons["lands on a blackout, cup or European date"] += 1
        return None

    def counted_apply(self, rng):
        undo = apply(self, rng)
        is_swap = self.last_operator == SWAP_TEAMS
        outcome["draws"] += is_swap
        outcome["proposed"] += is_swap and undo is not None
        outcome["last"] = is_swap and undo is not None
        return undo

    def counted_accept(scorer):
        outcome["accepted"] += outcome["last"]
        outcome["last"] = False
        return accept(scorer)

    local_search._MoveSet._swap_teams = counted_swap
    local_search._MoveSet.apply = counted_apply
    DeltaScorer.accept = counted_accept
    try:
        request = WORLDS[args.world]()
        for seed in (int(s) for s in args.seeds.split(",")):
            for share in (0.0, 0.5):
                scheduler = LocalSearchScheduler(
                    LocalSearchSettings.from_overrides(
                        {
                            "operator_base_weights": MIX,
                            "random_draw_share": share,
                            "restarts": args.restarts,
                            "workers": 1,
                        }
                    )
                )
                run_cell(
                    request,
                    "x",
                    world=args.world,
                    seed=seed,
                    scheduler=scheduler,
                    iterations=args.iterations,
                    time_budget_s=None,
                )
    finally:
        local_search._MoveSet._swap_teams = original
        local_search._MoveSet.apply, DeltaScorer.accept = apply, accept

    total = sum(reasons.values())
    print(
        f"{args.world}, seeds {args.seeds}, {args.restarts} restarts, {args.iterations} iterations, mix {MIX}\n"
    )
    print("| Draw of swap_teams | Count | Share |\n|---|---|---|")
    for reason, count in reasons.most_common():
        print(f"| {reason} | {count} | {100 * count / total:.1f}% |")
    print(
        f"\nDraws whose pair touches a pinned match (refused before #148): {touches_pinned} of {total}"
    )
    print(
        f"Operator draws {outcome['draws']}, proposals {outcome['proposed']}, accepted {outcome['accepted']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
