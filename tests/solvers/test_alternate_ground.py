"""The solvers with a team that has a second home ground (#244)."""

from datetime import date

import factories as f
import pytest
from test_solver_contract import SOLVERS, _get_scheduler, _small_world

from terminliste.model.schema import PairedHomeGround, VenueBlackoutRange
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext, ScheduleIndex
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SolveRequest

# Most of the season, so that w0 cannot keep its home matches off these days.
SHUT = (date(2026, 4, 1), date(2026, 8, 31))


def _world(alternates: bool):
    """`_small_world`, but w0 has a ground of its own, closed for `SHUT`, and may
    borrow the one its club's men play on."""
    world, season, competitions = _small_world()
    world.venues["annex"] = f.venue("annex", lat=59.05, lon=10.05)
    world.teams["w0"].home_venue = "annex"
    season = season.model_copy(
        update={
            "venue_blackout_ranges": [
                VenueBlackoutRange(venue="annex", start=SHUT[0], end=SHUT[1])
            ],
            "alternate_venues": {"w0": ["v0"]} if alternates else {},
        }
    )
    return world, season, competitions


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_home_matches_on_closed_days_move_to_the_alternate(solver_name):
    world, season, competitions = _world(alternates=True)
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=3,
        top_n=1,
        time_budget_s=10.0,
        iterations=4_000,
    )
    best = _get_scheduler(solver_name).solve(request).best

    assert best.score.feasible, best.score.hard_results()
    hosted = [m for m in best.matches if m.home_team == "w0"]
    moved = [m for m in hosted if SHUT[0] <= m.date <= SHUT[1]]
    assert moved
    assert all(m.venue == ("v0" if m in moved else "annex") for m in hosted)
    taken = [(m.venue, m.date) for m in best.matches]
    assert len(taken) == len(set(taken))


def test_the_alternate_hosts_one_match_a_day():
    world, season, competitions = _world(alternates=True)
    day = date(2026, 5, 16)
    both = [f.match("men", "m0", "m1", day, "v0"), f.match("women", "w0", "w1", day, "v0")]
    rule = next(
        r for r in build_constraints(world, season, competitions) if r.id == "venue_double_booking"
    )
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    assert rule.evaluate(ScheduleIndex(both), ctx).count == 1


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_every_backend_returns_a_paired_match_on_its_ground(solver_name):
    world, season, competitions = _world(alternates=False)
    season = season.model_copy(
        update={
            "venue_blackout_ranges": [],
            "paired_home_grounds": [
                PairedHomeGround(
                    home_team="w0",
                    away_team="w1",
                    with_home_team="m0",
                    with_away_team="m1",
                    venue="v0",
                    # Wide enough that the two end up inside it for some seed.
                    within_days=200,
                    origin="test",
                )
            ],
        }
    )
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=3,
        top_n=1,
        time_budget_s=10.0,
        iterations=4_000,
    )
    best = _get_scheduler(solver_name).solve(request).best

    assert best.score.feasible, best.score.hard_results()
    paired = next(m for m in best.matches if (m.home_team, m.away_team) == ("w0", "w1"))
    other = next(m for m in best.matches if (m.home_team, m.away_team) == ("m0", "m1"))
    assert paired.date != other.date
    assert paired.venue == "v0"
