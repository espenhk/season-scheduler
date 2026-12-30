"""CP-SAT models the fallback date of an exposed match, not only its day (#120)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import factories as f
import pytest
from test_solver_contract import HAS_ORTOOLS, _small_world

from terminliste.model.calendar import build_calendar
from terminliste.model.schema import ContingencyPolicy, CupTie, Fixture
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext, ScheduleIndex
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SolveRequest, resolve_slot_plans

pytestmark = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")

SATURDAY, SUNDAY = date(2026, 5, 9), date(2026, 5, 10)
# Three days' rest of it takes Sunday but not Saturday.
EUROPE = date(2026, 5, 13)


def _problem(known_on: date | None = None, rest: int = 3):
    """The small world, with `m0` maybe playing in Europe on `EUROPE`."""
    from terminliste.solvers.cpsat import _Problem

    world, season, competitions = _small_world()
    season = season.model_copy(
        update={"contingency_policy": ContingencyPolicy(fallback_kinds=["same_slot"])}
    )
    europe = replace(
        f.commitment("m0", EUROPE, hard=False, probability=0.01, min_rest_days=rest),
        known_on=known_on,
    )
    commitments = f.commitment_set(europe)
    # Coverage alone, so nothing else steers the match days.
    constraints = [
        c
        for c in build_constraints(world, season, competitions, commitments)
        if c.id in ("contingency_coverage", "preferred_weekday")
    ]
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=constraints,
        commitments=commitments,
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
    )
    calendar = build_calendar(world, season)
    return _Problem(request, calendar, resolve_slot_plans(request, calendar))


def _tie_problem(*certain: date):
    """The small world with a guest sharing `m0`'s ground `v0`: maybe at home there on
    the Sunday, and sure to be on each `certain` day."""
    from terminliste.solvers.cpsat import _Problem

    world, season, competitions = _small_world()
    season = season.model_copy(
        update={
            "cup_competitions": ["cup"],
            "contingency_policy": ContingencyPolicy(fallback_kinds=["same_slot"]),
        }
    )
    days = [SUNDAY, *certain]
    rounds = [f.cup_round(f"r{n}", forced_date=day) for n, day in enumerate(days)]
    for round_ in rounds:
        round_.ties = [CupTie(team="guest", opponent="Odd", home=True)]
    # A women's side, so its cup weekends are not reserved from the men's league.
    world.clubs["guest"] = f.club("guest", [f.team("guest", "guest", "v0", gender="women")])
    world.teams["guest"] = world.clubs["guest"].teams[0]
    world.competitions["cup"] = f.competition("cup", ["guest"], format="cup", cup_rounds=rounds)
    commitments = f.commitment_set(
        *(
            f.commitment(
                "guest",
                day,
                hard=n > 0,
                source="cup",
                competition_id="cup",
                node_id=f"guest/cup/r{n}",
            )
            for n, day in enumerate(days)
        )
    )
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions, commitments),
        commitments=commitments,
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
    )
    calendar = build_calendar(world, season)
    return _Problem(request, calendar, resolve_slot_plans(request, calendar))


def _placed(problem, *fixtures):
    """Level 2 items: `(home, away, round, days)` in the men's league."""
    from terminliste.solvers.cpsat import _Placed

    league = problem.by_id["men"]
    return [
        _Placed(
            i,
            Fixture(competition_id="men", home_team=home, away_team=away, leg=1, round_index=r),
            league,
            problem.world.team(home).home_venue,
            league.slots[r],
            list(days),
        )
        for i, (home, away, r, days) in enumerate(fixtures)
    ]


def _solve(problem, placed, cover: bool):
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_two, _extract

    built = _build_level_two(cp_model, problem, placed, [], relax=False, cover=cover)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20
    solver.parameters.num_search_workers = 1
    assert solver.Solve(built.model) == cp_model.OPTIMAL
    return _extract(solver, built.placed, built.days)


def _uncovered(problem, matches):
    planner = problem.coverage.planner
    return planner.analyse(ScheduleIndex(matches)).plan.uncovered


def test_a_day_with_no_possible_fallback_is_not_chosen():
    # Sunday is preferred, but known too late for any day to take the match.
    problem = _problem(known_on=SUNDAY + timedelta(days=60))
    placed = _placed(problem, ("m0", "m1", 0, [SATURDAY, SUNDAY]))

    free = _solve(problem, placed, cover=False)
    assert free[0].date == SUNDAY and _uncovered(problem, free)

    covered = _solve(problem, placed, cover=True)
    assert covered[0].date == SATURDAY and not _uncovered(problem, covered)


def test_another_match_is_moved_off_the_only_fallback():
    # The first match can only be played on Sunday, so it needs Friday or Saturday as
    # its fallback; `m1` playing on Wednesday would leave neither rested.
    problem = _problem()
    wednesday, tuesday = SUNDAY - timedelta(days=4), SUNDAY - timedelta(days=5)
    exposed = ("m0", "m1", 1, [SUNDAY])

    stuck = _solve(problem, _placed(problem, exposed, ("m2", "m1", 0, [wednesday])), cover=True)
    assert _uncovered(problem, stuck)

    moved = _solve(
        problem, _placed(problem, exposed, ("m2", "m1", 0, [tuesday, wednesday])), cover=True
    )
    assert next(m for m in moved if m.home_team == "m2").date == tuesday
    assert not _uncovered(problem, moved)


def test_a_match_on_a_conditional_ties_ground_gets_a_fallback_off_certain_ones():
    friday, monday = SUNDAY - timedelta(days=2), SUNDAY + timedelta(days=1)
    problem = _tie_problem(SATURDAY, monday)
    placed = _placed(problem, ("m0", "m1", 0, [SUNDAY]))

    matches = _solve(problem, placed, cover=True)

    plan = problem.coverage.planner.analyse(ScheduleIndex(matches)).plan
    assert not plan.uncovered
    assert plan.fallbacks[placed[0].key].date == friday

    taken = _tie_problem(friday, SATURDAY, monday)
    assert _uncovered(taken, _solve(taken, _placed(taken, ("m0", "m1", 0, [SUNDAY])), cover=True))


def test_a_slot_choice_that_cannot_be_covered_is_proven_before_it_is_optimised():
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_two, _covers_all, _solve_covering

    problem = _problem()
    wednesday = SUNDAY - timedelta(days=4)
    placed = _placed(problem, ("m0", "m1", 1, [SUNDAY]), ("m2", "m1", 0, [wednesday]))
    built = _build_level_two(cp_model, problem, placed, [], relax=False, cover=True)
    solver = problem.meter.solver(cp_model, 10.0, 1)

    _, status, lost = _solve_covering(cp_model, problem, solver, built, 10.0, skip_if_lost=True)

    assert status == cp_model.OPTIMAL
    assert lost == [placed[0].key]
    deadline = problem.meter.now() + 20.0
    assert not _covers_all(cp_model, problem, placed, deadline, problem.request)
    assert _covers_all(cp_model, problem, placed[:1], deadline, problem.request)


def test_level_one_charges_a_slot_with_no_covered_day():
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_one, _lost, _read_level_one

    # Six days' rest takes a whole weekend, and it is known too late to move.
    problem = _problem(known_on=EUROPE + timedelta(days=60), rest=6)
    league = problem.by_id["men"]
    built = _build_level_one(cp_model, problem, [], [], cover=True)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20
    assert solver.Solve(built.model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    solution = _read_level_one(solver, built, problem)

    assert any(
        all(_lost(problem, league, league.team_fixture[("m0", r)], d) for d in slot.days)
        for slot in league.slots
        for r in range(league.rounds)
    )
    for r in range(league.rounds):
        slot = league.slots[solution.slot_of[("men", r)]]
        fixture = league.team_fixture[("m0", r)]
        assert not all(_lost(problem, league, fixture, d) for d in slot.days), (r, slot.start)


def test_an_option_breaking_a_hard_rule_is_left_out_when_another_keeps_them_all(monkeypatch):
    from test_solver_contract import _cpsat_request

    from terminliste.solvers import cpsat

    real_evaluate = cpsat.evaluate
    scores = []

    def evaluate(matches, constraints, ctx):
        score = real_evaluate(matches, constraints, ctx)
        # The first pass breaks a hard rule but scores higher than any other.
        if not scores:
            score = replace(score, hard_violations=1, soft_total=score.soft_total + 1000)
        scores.append(score)
        return score

    monkeypatch.setattr(cpsat, "evaluate", evaluate)
    result = cpsat.CpSatScheduler().solve(_cpsat_request(top_n=2, budget=30.0))

    assert len(scores) == 2
    assert [c.score.feasible for c in result.candidates] == [True]
    assert any("left out for breaking a hard rule" in n for n in result.notes)


def test_only_an_unhinted_pass_builds_level_two_with_fallbacks(monkeypatch):
    from terminliste.solvers import cpsat

    request = replace(_problem().request, time_budget_s=20.0, top_n=1)
    start = cpsat.CpSatScheduler().solve(request).best
    real_build = cpsat._build_level_two
    covers = []

    def build(*args, **kwargs):
        covers.append(kwargs.get("cover", False))
        return real_build(*args, **kwargs)

    monkeypatch.setattr(cpsat, "_build_level_two", build)

    cpsat.CpSatScheduler().solve(request)
    assert covers and covers[0]

    covers.clear()
    cpsat.CpSatScheduler().solve(replace(request, starts=[start]))
    assert covers and not any(covers)
