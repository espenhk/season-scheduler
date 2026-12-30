"""Every backend keeps league matches off a ground a certain cup tie takes (#277)."""

from datetime import date, timedelta

import factories as f
import pytest
from test_solver_contract import SOLVERS, _get_scheduler, _small_world

from terminliste.model.schema import CupTie
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SolveRequest

# Every Sunday, the men's preferred day, from May to July.
TAKEN = [date(2026, 5, 3) + timedelta(weeks=n) for n in range(13)]


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_no_league_match_shares_a_ground_with_a_certain_home_tie(solver_name):
    world, season, competitions = _small_world()
    world.clubs["guest"] = f.club("guest", [f.team("guest", "guest", "v0")])
    world.teams["guest"] = world.clubs["guest"].teams[0]
    rounds = [f.cup_round(f"r{n}", forced_date=day) for n, day in enumerate(TAKEN)]
    for round_ in rounds:
        round_.ties = [CupTie(team="guest", opponent="Odd", home=True)]
    world.competitions["cup"] = f.competition("cup", ["guest"], format="cup", cup_rounds=rounds)
    season = season.model_copy(update={"cup_competitions": ["cup"]})
    commitments = f.commitment_set(
        *(
            f.commitment(
                "guest", day, source="cup", competition_id="cup", node_id=f"guest/cup/r{n}"
            )
            for n, day in enumerate(TAKEN)
        )
    )
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions, commitments),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        commitments=commitments,
        seed=3,
        top_n=1,
        time_budget_s=10.0,
        iterations=4_000,
    )
    best = _get_scheduler(solver_name).solve(request).best

    assert best.score.feasible, best.score.hard_results()
    assert not [m for m in best.matches if m.venue == "v0" and m.date in TAKEN]
