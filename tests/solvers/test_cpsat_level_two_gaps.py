"""CP-SAT Level 1 leaves Level 2 nothing it cannot repair, and a Level 2
failure names what closed it (#93)."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import timedelta

import factories as f
import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request, _get_scheduler, _small_world

from terminliste.model.calendar import build_calendar
from terminliste.model.schema import DatedNote, VenueBlackout
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SearchStats, SolveRequest, resolve_slot_plans

pytestmark = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _problem(request=None):
    from terminliste.solvers.cpsat import _Problem

    request = request or _cpsat_request()
    calendar = build_calendar(request.world, request.season)
    return _Problem(request, calendar, resolve_slot_plans(request, calendar))


def _request(season=None, men_update=None):
    world, base_season, (men, women) = _small_world()
    season = season or base_season
    if men_update:
        men = men.model_copy(update=men_update)
        world = f.world(list(world.clubs.values()), list(world.venues.values()), [men, women])
    competitions = [men, women]
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=1,
        top_n=1,
        time_budget_s=20.0,
    )


def _sundays_only():
    """The small world with every other day blacked out, so each slot is one day."""
    _, season, _ = _small_world()
    days = [season.start + timedelta(days=i) for i in range((season.end - season.start).days + 1)]
    return _request(
        season.model_copy(
            update={"global_blackouts": [DatedNote(date=d) for d in days if d.weekday() != 6]}
        )
    )


def _hosts(built, lg, team, round_index):
    fixture = lg.team_fixture[(team, round_index)]
    keep = built.orient[(lg.id, frozenset((fixture.home_team, fixture.away_team)))]
    return keep if fixture.home_team == team else keep.Not()


def _level_one_status(problem, pin):
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_one, _culprits

    built = _build_level_one(cp_model, problem, [], [])
    for literal in pin(built):
        built.model.Add(literal == 1)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20
    status = solver.Solve(built.model)
    return solver.StatusName(status), _culprits(solver, status, built.assumptions, cp_model)


def test_venue_sharers_cannot_both_host_the_final_round():
    """m0 and m7 share v0, and the final round is played on one day."""
    problem = _problem()
    men = problem.by_id["men"]
    last = men.rounds - 1
    assert problem.world.team("m0").home_venue == problem.world.team("m7").home_venue

    status, culprits = _level_one_status(
        problem, lambda built: [_hosts(built, men, "m0", last), _hosts(built, men, "m7", last)]
    )
    assert status == "INFEASIBLE" and "venue_double_booking" in culprits

    earlier, _ = _level_one_status(
        problem, lambda built: [_hosts(built, men, "m0", 3), _hosts(built, men, "m7", 3)]
    )
    assert earlier in ("OPTIMAL", "FEASIBLE")


def test_venue_sharers_of_two_leagues_cannot_both_host_on_a_slots_only_day():
    """m7 and w0 are different clubs at one venue, so `club_home_clash` does not cover them."""
    problem = _problem(_sundays_only())
    men, women = problem.by_id["men"], problem.by_id["women"]
    assert problem.world.team("m7").home_venue == problem.world.team("w0").home_venue
    assert men.slots[0].days == women.slots[0].days and len(men.slots[0].days) == 1

    status, culprits = _level_one_status(
        problem,
        lambda built: [
            built.x[("men", 0, 0)],
            built.x[("women", 0, 0)],
            _hosts(built, men, "m7", 0),
            _hosts(built, women, "w0", 0),
        ],
    )
    assert status == "INFEASIBLE" and "venue_double_booking" in culprits

    apart, _ = _level_one_status(
        problem,
        lambda built: [
            built.x[("men", 0, 0)],
            built.x[("women", 0, 1)],
            _hosts(built, men, "m7", 0),
            _hosts(built, women, "w0", 0),
        ],
    )
    assert apart in ("OPTIMAL", "FEASIBLE")


def test_level_two_is_not_handed_a_round_it_cannot_fit(monkeypatch):
    """Seed 1 used to put both v0 sides at home in the final round, a conflict
    the shrink narrowed to that one round."""
    from terminliste.solvers import cpsat

    conflicts: list = []
    real = cpsat._conflicting_rounds

    def spy(*args, **kwargs):
        conflicts.append(real(*args, **kwargs))
        return conflicts[-1]

    monkeypatch.setattr(cpsat, "_conflicting_rounds", spy)
    result = _get_scheduler("cpsat").solve(_cpsat_request(budget=30.0))

    assert result.best is not None, result.notes
    assert all(len(rounds) > 1 for rounds in conflicts), conflicts


def _trivial_placement(problem):
    from terminliste.solvers.cpsat import _LevelOneSolution, _place

    solution = _LevelOneSolution(
        slot_of={(lg.id, r): r for lg in problem.leagues for r in range(lg.rounds)},
        flipped={(lg.id, frozenset(pair)): False for lg in problem.leagues for pair in lg.pairs},
    )
    placed, error = _place(problem, solution)
    assert error is None
    return placed


def _level_two_culprits(problem, placed, previous_dates):
    from ortools.sat.python import cp_model

    from terminliste.solvers.cpsat import _build_level_two, _culprits

    built = _build_level_two(cp_model, problem, placed, previous_dates, relax=False)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20
    status = solver.Solve(built.model)
    return solver.StatusName(status), _culprits(solver, status, built.assumptions, cp_model)


def test_level_two_names_the_day_quota_when_it_closes_a_round():
    problem = _problem(_request(men_update={"day_quota": {"sunday": 1}}))
    placed = _trivial_placement(problem)
    squeezed = [
        replace(p, days=[d for d in p.days if d.weekday() == 6])
        if p.league.id == "men" and p.fixture.round_index == 2
        else p
        for p in placed
    ]

    status, culprits = _level_two_culprits(problem, squeezed, [])

    assert status == "INFEASIBLE" and "round_day_quota" in culprits


def test_level_two_names_the_diversity_cap_when_it_closes_the_assignment():
    from terminliste.solvers.cpsat import _DIVERSITY

    problem = _problem(_sundays_only())
    men = problem.by_id["men"]
    # One league's rounds with a venue per match, so nothing but the cap stands
    # in the way of repeating the dates.
    by_round: dict[int, list] = {}
    for p in _trivial_placement(problem):
        if p.league is men:
            by_round.setdefault(p.fixture.round_index, []).append(p)
    placed = [
        p
        for items in by_round.values()
        if len({i.venue for i in items}) == len(items)
        for p in items
    ]
    assert len(placed) > 8 and all(len(p.days) == 1 for p in placed)
    earlier = {p.key: p.days[0] for p in placed}

    assert _level_two_culprits(problem, placed, [])[0] in ("OPTIMAL", "FEASIBLE")
    status, culprits = _level_two_culprits(problem, placed, [earlier])
    assert status == "INFEASIBLE" and _DIVERSITY in culprits


def test_a_failure_owed_to_the_diversity_cap_is_not_learned_as_a_conflict():
    """With one day per slot, a round left in its slot repeats its dates, which
    the cap on repeated dates forbids: true of this pass, not of the slots."""
    from ortools.sat.python import cp_model

    from terminliste.solvers import cpsat

    problem = _problem(_sundays_only())
    stats, notes, learned = SearchStats(), [], []
    first = cpsat._run_pass(
        cp_model, problem, [], [], 0, time.perf_counter() + 8, stats, notes, learned
    )
    assert first is not None, notes
    level_one, matches, _ = first
    assert learned == []

    again = cpsat._run_pass(
        cp_model,
        problem,
        [level_one],
        [{m.key: m.date for m in matches}],
        1,
        time.perf_counter() + 12,
        stats,
        notes,
        learned,
    )

    assert learned == []
    assert not stats.hard_violation_counts
    if again is None:
        assert any("distinct enough" in n for n in notes), notes


@pytest.mark.parametrize("closed_side", ["home_team", "away_team"])
def test_a_closed_ground_leaves_level_one_only_the_other_orientation(closed_side):
    """A blackout closes one orientation of a pairing, unlike a team's commitment (#231)."""
    problem = _problem()
    men = problem.by_id["men"]
    fixture = men.round_fixtures[0][0]
    closed = getattr(fixture, closed_side)
    venue = problem.world.team(closed).home_venue
    _, season, _ = _small_world()
    days = men.slots[0].days
    problem = _problem(
        _request(
            season.model_copy(
                update={"venue_blackouts": [VenueBlackout(venue=venue, date=d) for d in days]}
            )
        )
    )
    men = problem.by_id["men"]
    other = fixture.away_team if closed == fixture.home_team else fixture.home_team

    def status(host):
        return _level_one_status(
            problem, lambda built: [built.x[("men", 0, 0)], _hosts(built, men, host, 0)]
        )[0]

    assert status(closed) == "INFEASIBLE"
    assert status(other) in ("OPTIMAL", "FEASIBLE")
