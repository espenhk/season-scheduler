"""The joint starting draw: exact team-to-position assignment for both leagues (#122)."""

from __future__ import annotations

import copy
import importlib.util
from dataclasses import replace

import pytest

from terminliste.model.calendar import build_calendar
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.soft import ConsecutiveHomeDays
from terminliste.slot_planner import plan_slots
from terminliste.solvers import cpsat, local_search
from terminliste.solvers.base import SolveRequest
from terminliste.solvers.greedy import build_initial_schedule, plan_competitions
from terminliste.solvers.pattern_start import (
    _build_objective,
    _far_enough,
    _pattern,
    _solve_heuristic,
    assign_placeholders,
)

HAS_ORTOOLS = importlib.util.find_spec("ortools") is not None


@pytest.fixture(scope="module")
def calendar(world, season):
    return build_calendar(world, season)


@pytest.fixture(scope="module")
def slot_plans(world, season, competitions, calendar):
    return plan_slots(world, season, competitions, calendar)


@pytest.fixture(scope="module")
def constraints(world, season, competitions):
    return build_constraints(world, season, competitions)


@pytest.fixture(scope="module")
def make_request(world, season, competitions, constraints, travel, slot_plans):
    ctx = EvalContext(world=world, season=season, travel=travel)

    def make(**overrides) -> SolveRequest:
        fields = dict(
            world=world, season=season, competitions=competitions, constraints=constraints,
            ctx=ctx, seed=3, iterations=1000, slot_plans=slot_plans,
        )
        return SolveRequest(**{**fields, **overrides})

    return make


def _b2b(world, season, competitions, constraints, travel, matches) -> int:
    ctx = EvalContext(world=world, season=season, travel=travel)
    return evaluate(matches, constraints, ctx).result("consecutive_home_days").count


def test_returns_distinct_permutations_of_each_league(make_request, slot_plans, competitions):
    request = make_request()
    options = assign_placeholders(request, slot_plans, 3)

    assert len(options) == 3
    for orders in options:
        for competition in competitions:
            assert sorted(orders[competition.id]) == sorted(competition.teams)
    assert all(_far_enough(b, [a]) for a, b in zip(options, options[1:], strict=False))
    assert not _far_enough(options[0], [options[0]])


def test_same_seed_gives_the_same_assignments(make_request, slot_plans):
    request = make_request()
    assert assign_placeholders(request, slot_plans, 2) == assign_placeholders(request, slot_plans, 2)


def test_heuristic_fallback_is_seeded_and_beats_a_random_draw(make_request, slot_plans, competitions, constraints, world, season):
    request = make_request()
    objective = _build_objective(request, slot_plans, list(competitions))

    first = _solve_heuristic(objective, 2, seed=5)
    assert first == _solve_heuristic(objective, 2, seed=5)
    assert len(first) == 2
    assert objective.value(first[0]) >= objective.value(first[1])
    as_listed = {c.id: list(c.teams) for c in competitions}
    assert objective.value(first[0]) > objective.value(as_listed)


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_exact_assignment_is_no_worse_than_the_heuristic(make_request, slot_plans, competitions):
    request = make_request()
    objective = _build_objective(request, slot_plans, list(competitions))
    exact = assign_placeholders(request, slot_plans, 1)[0]
    heuristic = _solve_heuristic(objective, 1, seed=request.seed)[0]
    assert objective.value(exact) >= objective.value(heuristic) - 1e-6


def test_starting_draws_match_the_alignment_heuristic_on_back_to_back_home_days(
    world, season, competitions, constraints, travel, calendar, slot_plans, make_request
):
    """Before any search, over the same seeds, in total."""
    aligned = drawn = 0
    for seed in (1, 2, 3, 4):
        order = assign_placeholders(make_request(seed=seed), slot_plans, 1)[0]
        for team_order, bucket in ((None, "aligned"), (order, "drawn")):
            matches, _, _ = build_initial_schedule(
                world, season, competitions, seed=seed, calendar=calendar,
                slot_plans=slot_plans, team_order=team_order,
            )
            count = _b2b(world, season, competitions, constraints, travel, matches)
            if bucket == "aligned":
                aligned += count
            else:
                drawn += count
    assert drawn >= aligned


def test_weights_come_from_the_constraint_objects(make_request, slot_plans, competitions, constraints):
    def strongest(rules):
        objective = _build_objective(make_request(constraints=rules), slot_plans, list(competitions))
        return max(v for row in objective.pair.values() for v in row.values())

    def doubled(rule):
        heavier = copy.copy(rule)
        heavier._weight_by_team = {t: w * 2 for t, w in rule._weight_by_team.items()}
        return heavier

    heavier = [doubled(c) if isinstance(c, ConsecutiveHomeDays) else c for c in constraints]
    assert strongest(heavier) == pytest.approx(strongest(constraints) * 2)


def test_a_forced_clash_outweighs_the_adjacencies_sharing_its_positions(
    world, make_request, slot_plans, competitions
):
    """Both leagues' round 0 is one shared day, so two sides of a club at home
    there is a forced clash; no number of back-to-back weekends buys it."""
    first = slot_plans[competitions[0].id].chosen[0]
    day = first.default_day
    squeezed = {}
    for competition in competitions:
        plan = slot_plans[competition.id]
        only = replace(plan.chosen[0], start=day, end=day, days=(day,), default_day=day)
        squeezed[competition.id] = replace(plan, chosen=[only, *plan.chosen[1:]])
    request = make_request(slot_plans=squeezed)
    objective = _build_objective(request, squeezed, list(competitions))
    assert any(v < -1000 for row in objective.pair.values() for v in row.values())

    orders = _solve_heuristic(objective, 1, seed=1)[0]
    patterns = {c.id: _pattern(c) for c in competitions}
    position = {
        (league, team): i for league, order in orders.items() for i, team in enumerate(order)
    }
    for club in world.dual_clubs():
        at_home = [
            league.id
            for league in competitions
            for team in club.teams
            if team.id in league.teams
            and position[(league.id, team.id)] in patterns[league.id].home[0]
        ]
        assert len(at_home) < 2, club.name


def test_replan_and_zero_count_get_no_orders(make_request, slot_plans):
    assert assign_placeholders(make_request(), slot_plans, 0) == []
    assert assign_placeholders(make_request(replan=object()), slot_plans, 2) == []


def test_plan_competitions_takes_an_explicit_team_order(world, season, competitions, calendar, slot_plans):
    men = competitions[0]
    order = list(reversed(men.teams))
    planned = plan_competitions(
        world, season, [men], calendar, slot_plans=slot_plans, team_order={men.id: order}
    )
    again = plan_competitions(
        world, season, [men], calendar, slot_plans=slot_plans, team_order={men.id: order}
    )
    assert planned[0].fixtures == again[0].fixtures
    assert planned[0].fixtures != plan_competitions(
        world, season, [men], calendar, slot_plans=slot_plans
    )[0].fixtures


def test_explicit_team_order_replaces_the_shuffle_only_for_named_competitions(
    world, season, competitions, calendar, slot_plans
):
    import random

    men, women = competitions
    order = list(men.teams)
    kwargs = dict(slot_plans=slot_plans, team_order={men.id: order})
    one = plan_competitions(world, season, competitions, calendar, random.Random(1), **kwargs)
    two = plan_competitions(world, season, competitions, calendar, random.Random(2), **kwargs)
    assert one[0].fixtures == two[0].fixtures
    assert one[1].fixtures != two[1].fixtures


def test_team_order_must_be_a_permutation(world, season, competitions, calendar, slot_plans):
    men = competitions[0]
    with pytest.raises(ValueError, match="exactly once"):
        plan_competitions(
            world, season, [men], calendar, slot_plans=slot_plans,
            team_order={men.id: list(men.teams)[:-1]},
        )


def test_local_restart_takes_the_matching_assignment(monkeypatch, make_request, slot_plans):
    drawn = [{"a": ["x"]}, {"a": ["y"]}]
    seen = []

    def spy(*args, **kwargs):
        seen.append(kwargs.get("team_order"))
        raise ValueError("stop")

    monkeypatch.setattr(local_search, "assign_placeholders", lambda *a, **k: drawn)
    monkeypatch.setattr(local_search, "build_initial_schedule", spy)
    local_search.LocalSearchScheduler(restarts=3, workers=1).solve(make_request())
    assert seen == [drawn[0], drawn[1], None]

    seen.clear()
    local_search.LocalSearchScheduler(restarts=2, workers=1, pattern_start=False).solve(make_request())
    assert seen == [None, None]


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_cpsat_takes_the_first_assignment(monkeypatch, make_request):
    class Stop(Exception):
        pass

    captured = {}

    def spy(*args, **kwargs):
        captured.update(kwargs)
        raise Stop

    monkeypatch.setattr(cpsat, "assign_placeholders", lambda *a, **k: [{"a": ["x"]}])
    monkeypatch.setattr(cpsat, "_Problem", spy)
    with pytest.raises(Stop):
        cpsat.CpSatScheduler().solve(make_request())
    assert captured["team_order"] == {"a": ["x"]}


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_the_draw_runs_on_the_cpsat_meter_and_charges_its_virtual_time():
    from test_solver_contract import _cpsat_request

    from terminliste.solvers.base import resolve_slot_plans
    from terminliste.solvers.cpsat import _Meter
    from terminliste.solvers.settings import CpSatSettings

    request = replace(_cpsat_request(), iterations=None, time_budget_s=20.0)
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))

    def draw():
        meter = _Meter(request, CpSatSettings(deterministic=True))
        return assign_placeholders(request, plans, 1, meter), meter

    (first, meter), (second, _) = draw(), draw()
    assert meter.deterministic and meter.solves >= 1 and meter.now() > 0
    assert first == second


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_deterministic_flag_with_the_draw_gives_identical_schedules_across_hash_seeds():
    import os
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    script = (
        "import dataclasses, hashlib, json, sys\n"
        f"sys.path[:0] = [{str(repo / 'tests' / 'solvers')!r}, {str(repo / 'tests')!r}, {str(repo)!r}]\n"
        "from test_solver_contract import _cpsat_request\n"
        "from terminliste.solvers import get_scheduler\n"
        "request = dataclasses.replace(_cpsat_request(top_n=2), seed=7, time_budget_s=20.0)\n"
        "result = get_scheduler('cpsat', {'deterministic': True}).solve(request)\n"
        "cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]\n"
        "print(hashlib.md5(json.dumps(cells).encode()).hexdigest())\n"
    )
    prints = []
    for hash_seed in ("1", "1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        done = subprocess.run(
            [sys.executable, "-c", script], env=env, cwd=repo, capture_output=True, text=True, check=True
        )
        prints.append(done.stdout.strip().splitlines()[-1])
    assert len(set(prints)) == 1, prints
