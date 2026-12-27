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
            world=world,
            season=season,
            competitions=competitions,
            constraints=constraints,
            ctx=ctx,
            seed=3,
            iterations=1000,
            slot_plans=slot_plans,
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
    assert assign_placeholders(request, slot_plans, 2) == assign_placeholders(
        request, slot_plans, 2
    )


def test_heuristic_fallback_is_seeded_and_beats_a_random_draw(
    make_request, slot_plans, competitions, constraints, world, season
):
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
                world,
                season,
                competitions,
                seed=seed,
                calendar=calendar,
                slot_plans=slot_plans,
                team_order=team_order,
            )
            count = _b2b(world, season, competitions, constraints, travel, matches)
            if bucket == "aligned":
                aligned += count
            else:
                drawn += count
    assert drawn >= aligned


def test_weights_come_from_the_constraint_objects(
    make_request, slot_plans, competitions, constraints
):
    def strongest(rules):
        objective = _build_objective(
            make_request(constraints=rules), slot_plans, list(competitions)
        )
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

    patterns = {c.id: _pattern(c) for c in competitions}
    league_of = {t: c.id for c in competitions for t in c.teams}
    for club in world.dual_clubs():
        sides = [(league_of[t.id], t.id) for t in club.teams if t.id in league_of]
        if len(sides) < 2:
            continue
        a, b = sorted(sides)
        row = objective.pair[(a, b)]
        for p, home_p in enumerate(patterns[a[0]].home):
            for q, home_q in enumerate(patterns[b[0]].home):
                if 0 in home_p and 0 in home_q:
                    assert row[(p, q)] < -1000, club.name

    orders = _solve_heuristic(objective, 1, seed=1)[0]
    for club in world.dual_clubs():
        at_home = [
            league_of[t.id]
            for t in club.teams
            if t.id in league_of
            and 0 in patterns[league_of[t.id]].home[orders[league_of[t.id]].index(t.id)]
        ]
        assert len(at_home) < 2, club.name


def test_replan_and_zero_count_get_no_orders(make_request, slot_plans):
    assert assign_placeholders(make_request(), slot_plans, 0) == []
    assert assign_placeholders(make_request(replan=object()), slot_plans, 2) == []


def test_plan_competitions_takes_an_explicit_team_order(
    world, season, competitions, calendar, slot_plans
):
    men = competitions[0]
    order = list(reversed(men.teams))
    planned = plan_competitions(
        world, season, [men], calendar, slot_plans=slot_plans, team_order={men.id: order}
    )
    again = plan_competitions(
        world, season, [men], calendar, slot_plans=slot_plans, team_order={men.id: order}
    )
    assert planned[0].fixtures == again[0].fixtures
    assert (
        planned[0].fixtures
        != plan_competitions(world, season, [men], calendar, slot_plans=slot_plans)[0].fixtures
    )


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
            world,
            season,
            [men],
            calendar,
            slot_plans=slot_plans,
            team_order={men.id: list(men.teams)[:-1]},
        )


def test_circle_restarts_take_the_assignments_in_order_and_random_draw_restarts_none(
    monkeypatch, make_request, slot_plans
):
    drawn = [{"a": ["x"]}, {"a": ["y"]}]
    seen = []

    def spy(*args, **kwargs):
        seen.append((kwargs.get("random_draw"), kwargs.get("team_order")))
        raise ValueError("stop")

    monkeypatch.setattr(local_search, "assign_placeholders", lambda *a, **k: drawn[: a[2]])
    monkeypatch.setattr(local_search, "build_initial_schedule", spy)

    local_search.LocalSearchScheduler(
        restarts=4, workers=1, random_draw_share=0.5, pattern_start=True
    ).solve(make_request())
    assert seen == [(False, drawn[0]), (True, None), (False, drawn[1]), (True, None)]

    seen.clear()
    local_search.LocalSearchScheduler(
        restarts=2, workers=1, random_draw_share=0.0, pattern_start=True
    ).solve(make_request())
    assert seen == [(False, drawn[0]), (False, drawn[1])]

    seen.clear()
    local_search.LocalSearchScheduler(
        restarts=2, workers=1, random_draw_share=0.0, pattern_start=False
    ).solve(make_request())
    assert seen == [(False, None), (False, None)]


def test_a_team_order_cannot_be_combined_with_a_random_draw(
    world, season, competitions, calendar, slot_plans
):
    import random

    men = competitions[0]
    with pytest.raises(ValueError, match="random_draw"):
        plan_competitions(
            world,
            season,
            [men],
            calendar,
            random.Random(1),
            slot_plans=slot_plans,
            random_draw=True,
            team_order={men.id: list(men.teams)},
        )


def test_both_features_on_give_valid_schedules_identical_at_one_and_two_workers():
    """Draws for the circle restarts, random draws for the rest, on the small world."""
    from collections import Counter

    from test_search_speedups import _request

    request = _request(seed=3, iterations=1_200, time_budget_s=5.0)

    def run(workers):
        scheduler = local_search.LocalSearchScheduler(
            restarts=4, workers=workers, random_draw_share=0.5, pattern_start=True
        )
        return scheduler.solve(request)

    one, two, again = run(1), run(2), run(1)
    keys = [
        [sorted((m.key, str(m.date)) for m in c.matches) for c in r.candidates]
        for r in (one, two, again)
    ]
    assert keys[0] == keys[1] == keys[2]
    for candidate in one.candidates:
        assert candidate.score.feasible
        for competition in request.competitions:
            matches = [m for m in candidate.matches if m.competition_id == competition.id]
            assert len(matches) == competition.total_matches
            per_round = Counter(
                (m.round_index, t) for m in matches for t in (m.home_team, m.away_team)
            )
            assert set(per_round.values()) == {1}
            assert set(
                Counter(frozenset((m.home_team, m.away_team)) for m in matches).values()
            ) == {2}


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
        cpsat.CpSatScheduler(pattern_start=True).solve(make_request())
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
        "from terminliste.solvers.cpsat import CpSatScheduler\n"
        "from terminliste.solvers.settings import CpSatSettings\n"
        "request = dataclasses.replace(_cpsat_request(top_n=2), seed=7, time_budget_s=20.0)\n"
        "result = CpSatScheduler(CpSatSettings.from_overrides({'deterministic': True}), pattern_start=True).solve(request)\n"
        "cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]\n"
        "print(hashlib.md5(json.dumps(cells).encode()).hexdigest())\n"
    )
    prints = []
    for hash_seed in ("1", "1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        done = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        prints.append(done.stdout.strip().splitlines()[-1])
    assert len(set(prints)) == 1, prints


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
@pytest.mark.parametrize("iterations", [400, 1000])
def test_the_draw_stays_inside_the_iteration_budget_plus_its_cap(monkeypatch, iterations):
    from test_solver_contract import _cpsat_request

    from terminliste.solvers.pattern_start import _MIN_TIME_S, _TIME_SHARE

    meters = []
    real = cpsat._Meter

    class Spy(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            meters.append(self)

    monkeypatch.setattr(cpsat, "_Meter", Spy)
    request = replace(_cpsat_request(top_n=2), seed=7, iterations=iterations)
    result = cpsat.CpSatScheduler(pattern_start=True).solve(request)

    meter = meters[0]
    cap = max(_MIN_TIME_S, _TIME_SHARE * meter.budget_s)
    assert result.candidates and result.best.score.feasible
    # CP-SAT may run a deterministic limit over by a half, and the passes keep a one-second floor.
    assert meter.now() <= meter.budget_s + 2 * cap


def test_two_teams_on_one_ground_are_not_both_home_in_the_pinned_final_round():
    """m0 and m7 share a venue, and a league's final round is pinned to one day."""
    from test_search_speedups import _request

    from terminliste.solvers.base import resolve_slot_plans

    request = _request(seed=3, iterations=400)
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))
    league = next(c for c in request.competitions if "m0" in c.teams)
    orders = _solve_heuristic(
        _build_objective(request, plans, list(request.competitions)), 1, seed=1
    )[0]
    pattern = _pattern(league)
    final = league.rounds - 1
    at_home = [
        t
        for t in ("m0", "m7")
        if orders[league.id].index(t)
        in {p for p, rounds in enumerate(pattern.home) if final in rounds}
    ]
    assert len(at_home) < 2


def _small_request_with(**competition_changes):
    from datetime import date

    from test_solver_contract import _small_world

    world, season, competitions = _small_world()
    men = competitions[0].model_copy(update=competition_changes.get("men", {}))
    competitions = [men, competitions[1]]
    world.competitions[men.id] = men
    constraints = build_constraints(world, season, competitions)
    from terminliste.model.travel import ApiTravelModel

    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=constraints,
        ctx=ctx,
        seed=3,
        iterations=400,
    ), date


def _both_home_in(request, plans, round_index) -> list[str]:
    men = request.competitions[0]
    objective = _build_objective(request, plans, list(request.competitions))
    orders = _solve_heuristic(objective, 1, seed=1)[0]
    pattern = _pattern(men)
    homes = {p for p, rounds in enumerate(pattern.home) if round_index in rounds}
    return [t for t in ("m0", "m7") if orders[men.id].index(t) in homes]


def test_two_teams_on_one_ground_are_not_both_home_in_a_round_with_a_fixed_date():
    from terminliste.model.schema import FixedRoundDate
    from terminliste.solvers.base import resolve_slot_plans

    request, date = _small_request_with(
        men={"fixed_round_dates": [FixedRoundDate(round=2, date=date_of_round_two())]}
    )
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))
    assert len(_both_home_in(request, plans, 1)) < 2


def date_of_round_two():
    from datetime import date

    return date(2026, 3, 15)


def test_two_teams_on_one_ground_are_not_both_home_in_a_full_round_date():
    from datetime import date

    from terminliste.model.schema import FullRoundRequirement
    from terminliste.solvers.base import resolve_slot_plans

    request, _ = _small_request_with()
    request.season.full_round_requirements.append(
        FullRoundRequirement(
            id="fr", date=date(2026, 3, 15), competition=request.competitions[0].id
        )
    )
    request.constraints[:] = build_constraints(request.world, request.season, request.competitions)
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))
    pinned = [
        r
        for r in range(len(plans["men"].chosen))
        if plans["men"].slot_of(r).contains(date(2026, 3, 15))
    ]
    assert pinned and len(_both_home_in(request, plans, pinned[0])) < 2


def test_when_cpsat_finds_nothing_the_hill_climbs_answer_stands(monkeypatch):
    from terminliste.solvers import pattern_start

    request = make_request_for_fallback()
    plans = request[1]
    request = request[0]
    monkeypatch.setattr(pattern_start, "_solve_exact", lambda *args, **kwargs: [])
    objective = _build_objective(
        request, plans, [c for c in request.competitions if c.format == "league"]
    )
    expected = _solve_heuristic(objective, 2, request.seed)
    first = assign_placeholders(request, plans, 2)
    assert first == expected == assign_placeholders(request, plans, 2)


def make_request_for_fallback():
    from test_search_speedups import _request

    from terminliste.solvers.base import resolve_slot_plans

    request = _request(seed=3, iterations=400)
    return request, resolve_slot_plans(request, build_calendar(request.world, request.season))


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_cpsat_retries_on_the_data_order_when_the_draws_order_leaves_no_schedule():
    """Bench `small` world, 400 iterations, seed 1: the draw's order closed level 2 (#122)."""
    from terminliste.solvers.bench import small_request

    request = replace(small_request(seed=1), iterations=400)
    for scheduler in (cpsat.CpSatScheduler(pattern_start=True), cpsat.CpSatScheduler()):
        result = scheduler.solve(request)
        assert result.best is not None, result.notes
    drawn = cpsat.CpSatScheduler(pattern_start=True).solve(request)
    again = cpsat.CpSatScheduler(pattern_start=True).solve(request)
    assert [c.assignment() for c in drawn.candidates] == [c.assignment() for c in again.candidates]


def test_the_draw_is_off_by_default_so_a_default_local_run_is_the_old_run():
    """A default `local` run gives the schedules `pattern_start=False` gives, which is what main did
    before the draw existed (`test_partial_moves` pins the digest of that run)."""
    from test_search_speedups import _request

    request = _request(seed=7, iterations=1_200, time_budget_s=2.0)

    def options(scheduler):
        result = scheduler.solve(request)
        return [sorted((m.key, str(m.date)) for m in c.matches) for c in result.candidates]

    assert not local_search.LocalSearchScheduler().pattern_start
    assert not cpsat.CpSatScheduler().pattern_start
    assert options(local_search.LocalSearchScheduler(restarts=2, workers=1)) == options(
        local_search.LocalSearchScheduler(restarts=2, workers=1, pattern_start=False)
    )


@pytest.mark.parametrize("solver", ["local", "cpsat"])
def test_the_setting_reaches_the_draw_through_get_scheduler(monkeypatch, make_request, solver):
    if solver == "cpsat" and not HAS_ORTOOLS:
        pytest.skip("needs ortools")
    from terminliste.solvers import get_scheduler

    module = local_search if solver == "local" else cpsat
    calls = []

    def spy(*args, **kwargs):
        calls.append(args[2])
        raise RuntimeError("stop")

    monkeypatch.setattr(module, "assign_placeholders", spy)
    request = make_request(iterations=400)
    with pytest.raises(RuntimeError, match="stop"):
        get_scheduler(solver, {"pattern_start": True}).solve(request)
    assert calls
    calls.clear()
    try:
        get_scheduler(solver).solve(replace(request, iterations=400, top_n=1))
    except RuntimeError:  # pragma: no cover - would mean the default reached the draw
        pass
    assert calls == []


def test_pattern_start_must_be_a_real_bool():
    from terminliste.solvers.settings import CpSatSettings, LocalSearchSettings

    for settings in (LocalSearchSettings, CpSatSettings):
        assert settings.from_overrides({"pattern_start": True}).pattern_start is True
        assert settings().pattern_start is False
        with pytest.raises(ValueError, match="true or false"):
            settings.from_overrides({"pattern_start": "yes"})


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_the_draw_retry_after_a_slot_restore_keeps_the_restore_warning(monkeypatch):
    """Both the filtered attempt and the restored one fail; only the restored attempt's notes go."""
    from types import SimpleNamespace

    from test_solver_contract import _cpsat_request

    real_run = cpsat._run_pass
    calls = []

    def run_pass(*args):
        calls.append(1)
        if len(calls) == 1:
            args[7].append("probe note from the filtered attempt")
            return cpsat._Failure.LEVEL_ONE_INFEASIBLE
        if len(calls) == 2:
            return cpsat._Failure.OTHER
        return real_run(*args)

    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    monkeypatch.setattr(
        cpsat._Problem,
        "filtered",
        property(lambda self: [] if self.unfiltered else [SimpleNamespace(id="men", dropped=[])]),
    )
    request = replace(_cpsat_request(top_n=1), seed=7, iterations=1000)
    result = cpsat.CpSatScheduler(pattern_start=True).solve(request)

    texts = [str(n) for n in result.notes]
    assert any("were restored because" in t for t in texts), texts
    assert any("rebuilt on the data order" in t for t in texts), texts
    assert any("with the over-allowance slots left out, probe note" in t for t in texts), texts
    assert result.best is not None
