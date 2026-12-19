"""CP-SAT Level 1 keeps rounds off slots that many teams share with a contingent commitment (#9)."""

from __future__ import annotations

from dataclasses import replace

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
    problem = _Problem(
        request,
        build_calendar(world, season),
        resolve_slot_plans(request, build_calendar(world, season)),
    )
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


def _request_with_over_allowance(over, fixed_round=None):
    """The small world's request with the men's slots at the `over` indices past the
    allowance, and optionally `(round, slot index)` TV-fixed to that slot's day."""

    from terminliste.model.schema import FixedRoundDate

    request = _cpsat_request()
    calendar = build_calendar(request.world, request.season)
    if fixed_round is not None:
        number, index = fixed_round
        day = resolve_slot_plans(request, calendar)["men"].candidates[index].default_day
        competitions = [
            c.model_copy(update={"fixed_round_dates": [FixedRoundDate(round=number, date=day)]})
            if c.id == "men"
            else c
            for c in request.competitions
        ]
        request = replace(request, competitions=competitions)
    plans = resolve_slot_plans(request, calendar)
    men = plans["men"]
    slots = [
        replace(s, contingent_clashes=CONTINGENT_FREE_TEAMS + 1) if i in over else s
        for i, s in enumerate(men.candidates)
    ]
    plans["men"] = replace(men, candidates=slots)
    return replace(request, slot_plans=plans), calendar, plans, slots


def _problem_with_over_allowance(over: set[int]):
    from terminliste.solvers.cpsat import _Problem

    request, calendar, plans, slots = _request_with_over_allowance(over)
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


def test_a_needed_over_allowance_slot_is_used_in_the_solved_schedule():
    from terminliste.solvers.cpsat import CpSatScheduler

    over = set(range(1, 30))
    request, _, _, slots = _request_with_over_allowance(over)
    request = replace(request, time_budget_s=20.0)

    result = CpSatScheduler().solve(request)

    assert result.best is not None, result.notes
    used = {result.best.round_slots[("men", r)] for r in range(request.competitions[0].rounds)}
    assert used & {slots[i] for i in over}


def test_a_slot_a_pinned_round_needs_stays_in_the_domain():
    from terminliste.model.schema import FullRoundRequirement

    problem, slots = _problem_with_over_allowance({5})
    competition = problem.by_id["men"].plan.competition
    pin = FullRoundRequirement(id="pin", date=slots[5].default_day, competition="men")
    problem.season = problem.season.model_copy(update={"full_round_requirements": [pin]})

    kept, over, dropped = problem._within_contingent_allowance(competition, slots)
    assert slots[5] in kept and over == 0 and not dropped


def test_a_filter_that_would_strand_a_tv_fixed_round_is_undone():
    from terminliste.solvers.base import severity_of
    from terminliste.solvers.cpsat import CpSatScheduler

    # Round 10 is fixed to slot 12, so slots 1-11 are where the first nine rounds go;
    # counting alone says the other 20 slots hold 14 rounds, but only slot 0 lies before.
    request, _, _, _ = _request_with_over_allowance(set(range(1, 12)), fixed_round=(10, 12))
    request = replace(request, time_budget_s=30.0)

    result = CpSatScheduler().solve(request)

    assert result.best is not None and result.best.score.feasible, result.notes
    name = request.world.competition("men").name
    warnings = [n for n in result.notes if severity_of(n) == "warning" and "restored" in n]
    assert len(warnings) == 1 and warnings[0].startswith(name)
    assert "level 1 proved" in warnings[0]
    assert any("infeasible at level 1" in n for n in result.notes)
    assert not any("slot(s) left out for" in n for n in result.notes)


def _filtered_request(top_n, budget):
    request, _, _, _ = _request_with_over_allowance({5})
    return replace(request, top_n=top_n, time_budget_s=budget)


def test_a_first_attempt_that_runs_out_of_time_is_not_retried_without_the_filter(monkeypatch):
    from terminliste.solvers import cpsat
    from terminliste.solvers.base import severity_of

    timeout = "pass 0: time budget ran out before a schedule was found"
    calls = []

    def run_pass(
        cp_model, problem, previous, previous_dates, pass_index, deadline, stats, notes, learned
    ):
        calls.append(problem.filtered)
        notes.append(timeout)
        return cpsat._Failure.OTHER

    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    result = cpsat.CpSatScheduler().solve(_filtered_request(top_n=3, budget=30.0))

    assert len(calls) == 1 and calls[0]
    assert timeout in result.notes
    assert not any(severity_of(n) == "warning" and "restored" in n for n in result.notes)


@pytest.mark.parametrize(
    ("failure", "wording"),
    [
        ("LEVEL_ONE_INFEASIBLE", "level 1 proved the other slots could not hold its rounds"),
        ("LEVEL_TWO_INFEASIBLE", "level 1 proved no slot choice was left"),
        ("LEVEL_TWO_EXHAUSTED", "level 2 rejected every one of the 6 slot choices tried"),
    ],
)
def test_a_dead_end_on_the_filtered_slots_is_retried_and_its_notes_follow_the_warning(
    monkeypatch, failure, wording
):
    from terminliste.solvers import cpsat
    from terminliste.solvers.base import severity_of

    real_run_pass = cpsat._run_pass
    reason = "pass 0: infeasible at level 1 (stubbed)"
    calls = []

    def run_pass(cp_model, problem, *rest):
        calls.append(problem.filtered)
        if len(calls) == 1:
            rest[-2].append(reason)
            rest[-2].append(
                "cpsat level 1 (rounds -> slots, home/away): 1 variables, 1 constraints"
            )
            return getattr(cpsat._Failure, failure)
        return real_run_pass(cp_model, problem, *rest)

    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    result = cpsat.CpSatScheduler().solve(_filtered_request(top_n=1, budget=30.0))

    assert len(calls) == 2 and calls[0] and not calls[1]
    restored = [i for i, n in enumerate(result.notes) if "restored because" in n]
    assert restored and all(wording in result.notes[i] for i in restored)
    assert all(severity_of(result.notes[i]) == "warning" for i in restored)
    (kept,) = [i for i, n in enumerate(result.notes) if reason in n]
    assert kept > max(restored) and severity_of(result.notes[kept]) == "info"
    assert result.notes[kept].startswith("with the over-allowance slots left out, ")
    assert sum("cpsat level 1 " in n for n in result.notes) == 1


@pytest.mark.parametrize(("top_n", "reserved"), [(1, True), (3, False)])
def test_only_the_last_pass_holds_back_time_for_the_retry(monkeypatch, top_n, reserved):
    import time

    from terminliste.solvers import cpsat

    budget = 100.0
    left = []

    def run_pass(
        cp_model, problem, previous, previous_dates, pass_index, deadline, stats, notes, learned
    ):
        left.append(deadline - time.perf_counter())
        return cpsat._Failure.OTHER

    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    cpsat.CpSatScheduler().solve(_filtered_request(top_n=top_n, budget=budget))

    expected = (
        budget * (1 - cpsat.CpSatSettings().restore_reserve_share) if reserved else budget / top_n
    )
    assert left[0] == pytest.approx(expected, abs=2.0)


def test_dropped_slots_are_named_in_a_note_and_in_the_infeasibility_report():
    from terminliste.solvers.cpsat import _dropped_slot_notes, _level_one_report

    problem, slots = _problem_with_over_allowance({5})
    (note,) = _dropped_slot_notes(problem)
    assert problem.world.competition("men").name in note
    assert f"{CONTINGENT_FREE_TEAMS + 1} clashes" in note and f"{slots[5].start:%d %b}" in note

    class _Infeasible:
        @staticmethod
        def StatusName(status):
            return "INFEASIBLE"

    class _Model:
        INFEASIBLE = 3

    report = _level_one_report(problem, _Infeasible, _Model.INFEASIBLE, [], _Model, 0)
    assert any("left out of men" in line and f"{slots[5].start:%d %b}" in line for line in report)
