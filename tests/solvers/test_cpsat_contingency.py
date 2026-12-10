"""CP-SAT Level 1 keeps rounds off slots that many teams share with a contingent commitment (#9)."""

from __future__ import annotations

import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request

from terminliste.frame import build_season_frame
from terminliste.model.calendar import build_calendar
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.slot_planner import CONTINGENT_FREE_TEAMS
from terminliste.solvers.base import SolveRequest, resolve_slot_plans

pytestmark = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def test_level_one_slots_stay_within_the_contingent_clash_allowance(world, season, competitions):
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_one, _Problem, _read_level_one

    frame = build_season_frame(world, season)[0]
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions, frame.commitments),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        cup_schedules=frame.cup_schedules,
        commitments=frame.commitments,
        frame=frame,
    )
    problem = _Problem(request, build_calendar(world, season), resolve_slot_plans(request, build_calendar(world, season)))
    built = _build_level_one(cp_model, problem, [], [])
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 60
    status = solver.Solve(built.model)
    assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    solution = _read_level_one(solver, built, problem)

    for lg in problem.leagues:
        for r in range(lg.rounds):
            slot = lg.slots[solution.slot_of[(lg.id, r)]]
            assert slot.contingent_clashes <= CONTINGENT_FREE_TEAMS, (lg.id, r, slot.start)


def _problem_with_over_allowance(over: set[int]):
    """The small world with the men's slots at the `over` indices past the allowance."""
    from dataclasses import replace

    from terminliste.solvers.cpsat import _Problem

    request = _cpsat_request()
    calendar = build_calendar(request.world, request.season)
    plans = resolve_slot_plans(request, calendar)
    men = plans["men"]
    slots = [
        replace(s, contingent_clashes=CONTINGENT_FREE_TEAMS + 1) if i in over else s
        for i, s in enumerate(men.candidates)
    ]
    plans["men"] = replace(men, candidates=slots)
    return _Problem(request, calendar, plans), slots


def test_an_unneeded_over_allowance_slot_leaves_the_domain():
    from terminliste.solvers.cpsat import _over_allowance_notes

    problem, slots = _problem_with_over_allowance({5})
    lg = problem.by_id["men"]
    assert slots[5] not in lg.slots
    assert len(lg.slots) == len(slots) - 1
    assert lg.over_allowance == 0
    assert _over_allowance_notes(problem) == []


def test_over_allowance_slots_stay_when_the_rest_cannot_hold_the_rounds():
    from terminliste.solvers.base import severity_of
    from terminliste.solvers.cpsat import _over_allowance_notes

    problem, slots = _problem_with_over_allowance(set(range(1, 30)))
    lg = problem.by_id["men"]
    assert lg.slots == slots
    assert lg.over_allowance == 29
    (note,) = _over_allowance_notes(problem)
    assert "contingent" in note and problem.world.competition("men").name in note
    assert severity_of(note) == "info"


def test_a_slot_a_pinned_round_needs_stays_in_the_domain():
    from terminliste.model.schema import FullRoundRequirement

    problem, slots = _problem_with_over_allowance({5})
    competition = problem.by_id["men"].plan.competition
    pin = FullRoundRequirement(id="pin", date=slots[5].default_day, competition="men")
    problem.season = problem.season.model_copy(update={"full_round_requirements": [pin]})

    kept, over = problem._within_contingent_allowance(competition, slots)
    assert slots[5] in kept and over == 0
