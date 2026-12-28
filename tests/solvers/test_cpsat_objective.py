"""CP-SAT's objective prices what the scorer scores, with the scorer's weights (#90)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import factories as f
import pytest
from test_solver_contract import HAS_ORTOOLS, _get_scheduler, _small_world

from terminliste.model.schema import (
    WEEKDAYS,
    FixedRequirement,
    HigherRiskPairing,
    RivalryFixture,
)
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.soft import PreferredWeekday, ScheduleStability
from terminliste.solvers import cpsat
from terminliste.solvers.base import SolveRequest

needs_ortools = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")

_BUDGET_S = 20.0
# How far below local search's 0-100 points CP-SAT may land on the small world.
# Measured on this world at 20s: CP-SAT 96.6-98.5, local search 86.4-87.2.
_CROSS_BACKEND_MARGIN_POINTS = 3.0


def _request(world, season, competitions, seed=1, budget=None) -> SolveRequest:
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=seed,
        top_n=1,
        time_budget_s=budget or _BUDGET_S,
    )


def test_no_soft_weight_literal_is_left_in_the_cp_sat_model():
    source = Path(cpsat.__file__).read_text()
    assert not re.search(r"weights\.get\([^)]*,\s*\d", source)
    assert not re.search(r"_dual_weight|_comfort_weight", source)
    assert not re.search(r"^_[A-Z_]*WEIGHT\s*=", source, re.MULTILINE)


def test_prices_come_from_the_request_constraints():
    _, _, competitions = _small_world()
    men, women = competitions
    women = women.model_copy(update={"weights": {"preferred_weekday": 9.0}})
    prices = cpsat._Prices(
        [
            PreferredWeekday(competitions=[men, women], weight=2.5),
            ScheduleStability(reference={}, weight=7.0),
        ],
        [men, women],
    )

    assert prices.competition("preferred_weekday", men) == 2.5
    assert prices.competition("preferred_weekday", women) == 9.0
    assert prices.team("preferred_weekday", "m0") == 2.5
    assert prices.team("preferred_weekday", "w0") == 9.0
    assert prices.base("schedule_stability") == 7.0
    assert prices.teams_max("preferred_weekday", ["m0", "w0"]) == 9.0


def test_a_rule_missing_from_the_request_costs_nothing():
    _, _, (men, women) = _small_world()
    prices = cpsat._Prices([], [men, women])

    assert prices.competition("home_away_breaks", men) == 0.0
    assert prices.team("rest_comfort", "m0") == 0.0
    assert prices.base("expected_disruption") == 0.0
    assert prices.rule("grass_season_edge") is None


# Every soft weight the CP-SAT objective reads, bar the one rule under test.
_SOFT_WEIGHTS = (
    "preferred_weekday",
    "consecutive_home_days",
    "home_away_breaks",
    "home_away_balance",
    "season_start_finish",
    "rest_comfort",
    "soft_venue_preference",
    "grass_away_round_one",
    "grass_season_edge",
    "higher_risk_match_day",
)


@cache
def _isolated(rule_id: str, priced: bool):
    """The rule's score in a CP-SAT solve where it is the only soft rule with a
    weight, with the rule in the request's constraints or left out of them.

    Alone the model is small enough to solve to optimality in about a second, so
    a result that differs between `priced` and not is the term's doing, not
    search noise. Both are scored with every rule."""
    world, season, competitions = _small_world()
    kept = {rule_id} if rule_id in _SOFT_WEIGHTS else set()
    competitions = [
        c.model_copy(update={"weights": {k: 0.0 for k in _SOFT_WEIGHTS if k not in kept}})
        for c in competitions
    ]
    venues = [
        v.model_copy(update={"surface": "artificial"}) if v.id in {"v0", "v1", "v2"} else v
        for v in world.venues.values()
    ]
    world = f.world(list(world.clubs.values()), venues, competitions)
    season = f.season(
        competitions=["men", "women"],
        start=date(2026, 3, 1),
        end=date(2026, 9, 30),
        fixed_requirements=[
            FixedRequirement(
                id="m1_june", date=date(2026, 6, 14), home_team="m1", competition="men", hard=False
            )
        ],
        rivalry_fixtures=[
            RivalryFixture(
                id="m2_m3",
                date=date(2026, 6, 21),
                competition="men",
                team_even_year_home="m2",
                team_odd_year_home="m3",
            )
        ],
        # Sunday is the one day left to the pair, so only pricing gets it every time.
        higher_risk_matches=[
            HigherRiskPairing(
                home_team="m4",
                away_team="m5",
                avoid_weekdays=[d for d in WEEKDAYS if d != "sunday"],
                reason="test",
            )
        ],
    )
    request = _request(world, season, competitions, budget=10.0)
    everything = request.constraints
    if not priced:
        request.constraints = [c for c in everything if c.id != rule_id]
    result = _get_scheduler("cpsat").solve(request)
    assert result.best.score.hard_violations == 0
    scored = evaluate(result.best.matches, everything, request.ctx)
    return next(r for r in scored.results if r.constraint_id == rule_id)


@needs_ortools
def test_pricing_grass_away_round_one_puts_more_grass_clubs_away():
    priced, unpriced = (
        _isolated("grass_away_round_one", True),
        _isolated("grass_away_round_one", False),
    )

    assert priced.total > unpriced.total


@needs_ortools
def test_pricing_season_start_finish_cuts_the_penalty():
    priced, unpriced = (
        _isolated("season_start_finish", True),
        _isolated("season_start_finish", False),
    )

    assert priced.total > unpriced.total


@needs_ortools
def test_pricing_grass_season_edge_cuts_the_penalty():
    priced, unpriced = _isolated("grass_season_edge", True), _isolated("grass_season_edge", False)

    assert priced.total > unpriced.total


@needs_ortools
def test_pricing_a_preferred_requirement_gets_its_date():
    priced, unpriced = (
        _isolated("fixed_requirement_preferred", True),
        _isolated("fixed_requirement_preferred", False),
    )

    assert (priced.count, unpriced.count) == (0, 1)


@needs_ortools
def test_pricing_a_rivalry_fixture_lands_it_on_its_date():
    priced, unpriced = (
        _isolated("rivalry_fixture_on_date", True),
        _isolated("rivalry_fixture_on_date", False),
    )

    assert (priced.count, unpriced.count) == (1, 0)


@needs_ortools
def test_pricing_a_higher_risk_match_keeps_it_off_the_avoided_days():
    priced, unpriced = (
        _isolated("higher_risk_match_day", True),
        _isolated("higher_risk_match_day", False),
    )

    assert priced.count == 0
    assert unpriced.count > 0


@needs_ortools
def test_cp_sat_scores_no_worse_than_local_search_on_the_small_world():
    world, season, competitions = _small_world()
    scores = {}
    for name in ("cpsat", "local"):
        result = _get_scheduler(name).solve(_request(world, season, competitions, budget=_BUDGET_S))
        assert result.best.score.hard_violations == 0
        scores[name] = result.best.score.points

    assert scores["cpsat"] >= scores["local"] - _CROSS_BACKEND_MARGIN_POINTS, scores


@needs_ortools
def test_pricing_home_between_european_legs_puts_more_teams_at_home_between_them():
    world, season, competitions = _small_world()
    competitions = [
        c.model_copy(update={"weights": {k: 0.0 for k in _SOFT_WEIGHTS}}) for c in competitions
    ]
    # Thursday legs round spring weekends; not every team, or one side of each match always scores.
    legs = f.commitment_set(
        *(
            f.commitment(
                team, day, node_id=f"{team}/{first}", tie_legs=(first, first + timedelta(days=7))
            )
            for team in competitions[0].teams[:2]
            for first in (date(2026, 4, 9), date(2026, 5, 14), date(2026, 6, 11))
            for day in (first, first + timedelta(days=7))
        )
    )
    everything = build_constraints(world, season, competitions, legs)
    rule_id = "home_between_european_legs"

    def solve(priced: bool):
        request = _request(world, season, competitions, budget=10.0)
        request.commitments = legs
        request.constraints = [c for c in everything if priced or c.id != rule_id]
        best = _get_scheduler("cpsat").solve(request).best
        assert best.score.hard_violations == 0
        return evaluate(best.matches, everything, request.ctx).result(rule_id)

    assert solve(True).total > solve(False).total


@needs_ortools
def test_pricing_home_between_european_legs_picks_the_day_between_them():
    world, season, competitions = _small_world()
    competitions = [
        c.model_copy(update={"weights": {k: 0.0 for k in _SOFT_WEIGHTS}}) for c in competitions
    ]
    # Only the Sunday of each week lies between the legs, so every weekend slot
    # is worth the same to Level 1 and the reward rests on Level 2's choice of day.
    saturdays = [date(2026, 3, 7) + timedelta(weeks=week) for week in range(29)]
    legs = f.commitment_set(
        *(
            f.commitment(
                team,
                day,
                node_id=f"{team}/{saturday}",
                min_rest_days=0,
                hard=False,
                probability=1.0,
                tie_legs=(saturday, saturday + timedelta(days=2)),
            )
            for team in competitions[0].teams[:2]
            for saturday in saturdays
            for day in (saturday, saturday + timedelta(days=2))
        )
    )
    rule = next(
        c
        for c in build_constraints(world, season, competitions, legs)
        if c.id == "home_between_european_legs"
    )

    def solve(priced: bool):
        request = _request(world, season, competitions, budget=10.0)
        if priced:
            request.constraints = [*request.constraints, rule]
        best = _get_scheduler("cpsat").solve(request).best
        assert best.score.hard_violations == 0
        return evaluate(best.matches, [rule], request.ctx).result(rule.id)

    assert solve(True).total > solve(False).total
