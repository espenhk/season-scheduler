"""A fixture the starting draw cannot place is a run note, not a warning (#234)."""

from __future__ import annotations

from test_solver_contract import _small_world

from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SolveRequest, severity_of
from terminliste.solvers.domains import DayDomains
from terminliste.solvers.local_search import LocalSearchScheduler


def test_the_first_draws_stuck_fixtures_are_an_info_note(monkeypatch):
    world, season, competitions = _small_world()
    monkeypatch.setattr(DayDomains, "empty_fixtures", lambda self, matches: list(matches)[:2])
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=1,
        top_n=1,
        iterations=200,
    )

    result = LocalSearchScheduler(restarts=1, workers=1).solve(request)

    (note,) = [n for n in result.notes if "starting draw" in str(n)]
    assert severity_of(note) == "info"
    assert "2 fixture(s) had no open day" in str(note)
