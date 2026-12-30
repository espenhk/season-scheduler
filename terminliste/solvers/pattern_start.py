"""Joint starting draw: which team takes which line of each league's round-robin (#122).

The circle method gives every draw position a fixed home/away sequence, so
deciding which club wears which position decides, before any date is chosen,
in which rounds a club's teams are at home. `assign_placeholders` solves that
assignment for all leagues together, so the clubs fielding a team in two of
them get back-to-back home weekends, and the fixtures that depend only on team,
round and home/away land where they score.

Not a `Scheduler`: it returns team orders that `plan_competitions` takes in
place of its shuffle. The objective reads its weights off the constraint
objects in the request, so a retuned weight moves it too (#90).
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass, field
from itertools import combinations

from ..model.grounds import Grounds
from ..model.schema import Competition
from ..rounds.home_ties import home_ties
from ..rounds.round_robin import generate_fixtures
from ..scoring.base import HARD_PENALTY
from ..slot_planner import SlotPlan
from .base import SolveRequest

# CP-SAT takes integer coefficients.
_COEFFICIENT_SCALE = 100

# Time share of the request's budget, with a floor so a tiny budget still solves.
_TIME_SHARE = 0.03
_MIN_TIME_S = 0.2
# Deterministic-time limit (a machine-independent unit) when `iterations` is set.
_DETERMINISTIC_LIMIT = 1.0

_HILL_CLIMB_STARTS_PER_OPTION = 4


Key = tuple[str, str]  # (competition id, team id)


@dataclass
class _Pattern:
    """One league's draw positions: the rounds each is home and away, and who it hosts."""

    home: list[set[int]]
    away: list[set[int]]
    # (home position, away position, round) for every fixture.
    fixtures: list[tuple[int, int, int]]


def _pattern(competition: Competition) -> _Pattern:
    count = len(competition.teams)
    placeholders = [str(i) for i in range(count)]
    home: list[set[int]] = [set() for _ in placeholders]
    away: list[set[int]] = [set() for _ in placeholders]
    fixtures: list[tuple[int, int, int]] = []
    for fixture in generate_fixtures(competition.id, placeholders, competition.rounds_per_pairing):
        host, guest = int(fixture.home_team), int(fixture.away_team)
        home[host].add(fixture.round_index)
        away[guest].add(fixture.round_index)
        fixtures.append((host, guest, fixture.round_index))
    return _Pattern(home, away, fixtures)


@dataclass
class _Objective:
    """What a draw is worth, as terms on one team's position or on a pair's.

    Maximised. `unary` is keyed by team, then position; `pair` by two teams
    (a club's two sides, or a rivalry's two), then their two positions.
    """

    teams: dict[str, list[str]]
    unary: dict[Key, dict[int, float]] = field(default_factory=dict)
    pair: dict[tuple[Key, Key], dict[tuple[int, int], float]] = field(default_factory=dict)

    def add_unary(self, key: Key, position: int, value: float) -> None:
        if value:
            row = self.unary.setdefault(key, {})
            row[position] = row.get(position, 0.0) + value

    def add_pair(self, first: Key, second: Key, positions: tuple[int, int], value: float) -> None:
        if value:
            row = self.pair.setdefault((first, second), {})
            row[positions] = row.get(positions, 0.0) + value

    def value(self, orders: dict[str, list[str]]) -> float:
        position = {
            (competition, team): index
            for competition, order in orders.items()
            for index, team in enumerate(order)
        }
        total = sum(
            row.get(position[key], 0.0) for key, row in self.unary.items() if key in position
        )
        for (first, second), row in self.pair.items():
            if first in position and second in position:
                total += row.get((position[first], position[second]), 0.0)
        return total


def _team_weight(constraint, team_id: str) -> float:
    return constraint._weight_by_team.get(team_id, constraint.weight)


def _build_objective(
    request: SolveRequest, slot_plans: dict[str, SlotPlan], leagues: list[Competition]
) -> _Objective:
    world, season = request.world, request.season
    by_id = {c.id: c for c in request.constraints}
    patterns = {league.id: _pattern(league) for league in leagues}
    objective = _Objective({league.id: list(league.teams) for league in leagues})
    league_of_team = {team: league.id for league in leagues for team in league.teams}

    grass = by_id.get("grass_away_round_one")
    blackout = by_id.get("blackout_dates")
    requirements = [
        (by_id[rule_id], by_id[rule_id].kind)
        for rule_id in ("fixed_requirement", "fixed_requirement_preferred")
        if rule_id in by_id
    ]
    venue_blackouts = season.venue_blacked_out_dates
    grounds = Grounds(world, season)
    ties = home_ties(world, season, request.commitments)

    for league in leagues:
        pattern, plan = patterns[league.id], slot_plans[league.id]
        for team in league.teams:
            key = (league.id, team)
            # Days with no ground open to the team (#244).
            blocked = {
                day
                for day in venue_blackouts.get(world.team(team).home_venue, ())
                if grounds.closed(grounds.of(team, day), day)
            }
            blocked |= {
                tie.date
                for tie in ties.ties
                if tie.certain and tie.team_id != team and tie.venue == grounds.of(team, tie.date)
            }
            for position in range(len(league.teams)):
                if grass is not None and world.home_venue_of(team).surface == "grass":
                    if 0 in pattern.away[position]:
                        objective.add_unary(key, position, _team_weight(grass, team))
                if blackout is not None and blocked:
                    shut = sum(
                        1
                        for round_index in pattern.home[position]
                        if (days := plan.slot_of(round_index).days)
                        and all(day in blocked for day in days)
                    )
                    objective.add_unary(key, position, -shut * blackout.weight * HARD_PENALTY)
                for constraint, kind in requirements:
                    for requirement in constraint.requirements:
                        if requirement.competition != league.id or requirement.home_team != team:
                            continue
                        if any(
                            plan.slot_of(r).contains(requirement.date)
                            for r in pattern.home[position]
                        ):
                            reward = (
                                requirement.weight
                                if kind == "soft"
                                else constraint.weight * HARD_PENALTY
                            )
                            objective.add_unary(key, position, reward)

    rivalry = by_id.get("rivalry_fixture_on_date")
    if rivalry is not None:
        even_year = rivalry.season_year % 2 == 0
        for fixture in rivalry.fixtures:
            league = next((lg for lg in leagues if lg.id == fixture.competition), None)
            if league is None:
                continue
            host = fixture.team_even_year_home if even_year else fixture.team_odd_year_home
            guest = fixture.team_odd_year_home if even_year else fixture.team_even_year_home
            plan = slot_plans[league.id]
            for position_host, position_guest, round_index in patterns[league.id].fixtures:
                if plan.slot_of(round_index).contains(fixture.date):
                    objective.add_pair(
                        (league.id, host),
                        (league.id, guest),
                        (position_host, position_guest),
                        fixture.weight,
                    )

    back_to_back = by_id.get("consecutive_home_days")
    clash = by_id.get("club_home_clash")
    venue_clash = by_id.get("venue_double_booking")
    final_pinned = "final_round_same_slot" in by_id
    rounds_of = {league.id: league.rounds for league in leagues}

    league_by_id = {league.id: league for league in leagues}
    pinned_dates: dict[tuple[str, int], object] = {}
    if "fixed_round_dates" in by_id:
        for league in leagues:
            for fixed in league.fixed_round_dates:
                pinned_dates[(league.id, fixed.round - 1)] = fixed.date
    if "full_round_on_date" in by_id:
        for requirement in season.full_round_requirements:
            if requirement.hard and requirement.competition in league_by_id:
                plan = slot_plans[requirement.competition]
                for round_index in range(len(plan.chosen)):
                    if plan.slot_of(round_index).contains(requirement.date):
                        pinned_dates.setdefault(
                            (requirement.competition, round_index), requirement.date
                        )

    def one_day(league_id: str, round_index: int):
        """What a round's matches are all pinned to: its fixed or full-round date, its slot's
        only day, or (for a pinned final round of unknown date) a marker that holds within the
        league; None when the day can still vary."""
        pinned = pinned_dates.get((league_id, round_index))
        if pinned is not None:
            return pinned
        days = slot_plans[league_id].slot_of(round_index).days
        if len(days) == 1:
            return days[0]
        if final_pinned and round_index == rounds_of[league_id] - 1:
            return (league_id, "final")
        return None

    # Two teams on one ground, or one club's two sides, both at home in rounds pinned to the
    # same day, make a forced clash.
    pairs: list[tuple[str, str, object]] = []
    teams = list(league_of_team)
    for i, first in enumerate(teams):
        for second in teams[i + 1 :]:
            if world.team(first).home_venue == world.team(second).home_venue:
                pairs.append((first, second, venue_clash))
    same_ground = {(a, b) for a, b, _ in pairs}
    for club in world.dual_clubs():
        seniors = [t.id for t in club.teams if t.level == "senior" and t.id in league_of_team]
        for first, second in combinations(seniors, 2):
            if (first, second) not in same_ground and (second, first) not in same_ground:
                pairs.append((first, second, clash))

    dual_pairs = {
        (first, second)
        for club in world.dual_clubs()
        for first, second in combinations(
            [t.id for t in club.teams if t.level == "senior" and t.id in league_of_team], 2
        )
        if league_of_team[first] != league_of_team[second]
    }
    for first, second, clash_rule in pairs:
        first_league, second_league = league_of_team[first], league_of_team[second]
        first_anchors, second_anchors = (
            slot_plans[first_league].anchors,
            slot_plans[second_league].anchors,
        )
        cross = (first, second) in dual_pairs or (second, first) in dual_pairs
        weight = (
            max(_team_weight(back_to_back, first), _team_weight(back_to_back, second))
            if back_to_back is not None and cross
            else 0.0
        )
        first_days = [one_day(first_league, r) for r in range(rounds_of[first_league])]
        second_days = [one_day(second_league, r) for r in range(rounds_of[second_league])]
        for p, home_p in enumerate(patterns[first_league].home):
            for q, home_q in enumerate(patterns[second_league].home):
                if first_league == second_league and p == q:
                    continue
                adjacent = (
                    sum(
                        1
                        for r in home_p
                        for s in home_q
                        if abs((first_anchors[r] - second_anchors[s]).days) == 1
                    )
                    if weight and first_league != second_league
                    else 0
                )
                forced = 0
                if clash_rule is not None:
                    forced = sum(
                        1
                        for r in home_p
                        for s in home_q
                        if first_days[r] is not None
                        and first_days[r] == second_days[s]
                        and (first_league != second_league or r == s)
                    )
                value = adjacent * weight - forced * (
                    clash_rule.weight * HARD_PENALTY if clash_rule else 0
                )
                objective.add_pair((first_league, first), (second_league, second), (p, q), value)
    return objective


def _min_distance(team_count: int) -> int:
    return max(2, team_count // 4)


def _distance(a: list[str], b: list[str]) -> int:
    return sum(1 for x, y in zip(a, b, strict=True) if x != y)


def _far_enough(orders: dict[str, list[str]], earlier: list[dict[str, list[str]]]) -> bool:
    return all(
        _distance(orders[league], previous[league]) >= _min_distance(len(orders[league]))
        for previous in earlier
        for league in orders
    )


def _hill_climb(objective: _Objective, rng: random.Random) -> dict[str, list[str]]:
    """Pairwise exchanges within a league until none improves, from a random draw."""
    orders = {league: rng.sample(teams, len(teams)) for league, teams in objective.teams.items()}
    best = objective.value(orders)
    improved = True
    while improved:
        improved = False
        for order in orders.values():
            for i, j in combinations(range(len(order)), 2):
                order[i], order[j] = order[j], order[i]
                candidate = objective.value(orders)
                if candidate > best + 1e-9:
                    best, improved = candidate, True
                else:
                    order[i], order[j] = order[j], order[i]
    return orders


def _solve_heuristic(objective: _Objective, count: int, seed: int) -> list[dict[str, list[str]]]:
    rng = random.Random(seed)
    found: list[dict[str, list[str]]] = []
    for _ in range(count * _HILL_CLIMB_STARTS_PER_OPTION):
        orders = _hill_climb(objective, rng)
        if _far_enough(orders, found):
            found.append(orders)
        if len(found) == count:
            break
    found.sort(key=objective.value, reverse=True)
    return found


def _solve_exact(
    cp_model,
    objective: _Objective,
    request: SolveRequest,
    count: int,
    warm_start: dict[str, list[str]],
    meter=None,
) -> list[dict[str, list[str]]]:
    """The first option never scores below `warm_start`: a short solve can end
    short of a hill climb's optimum."""
    model = cp_model.CpModel()
    x: dict[tuple[str, str, int], object] = {}
    for league, teams in objective.teams.items():
        for team in teams:
            for position in range(len(teams)):
                x[(league, team, position)] = model.NewBoolVar(f"x_{league}_{team}_{position}")
        for team in teams:
            model.AddExactlyOne(x[(league, team, p)] for p in range(len(teams)))
        for position in range(len(teams)):
            model.AddExactlyOne(x[(league, team, position)] for team in teams)

    terms = []
    for (league, team), row in objective.unary.items():
        for position, value in row.items():
            terms.append(round(value * _COEFFICIENT_SCALE) * x[(league, team, position)])
    for ((league_a, team_a), (league_b, team_b)), row in objective.pair.items():
        for (p, q), value in row.items():
            coefficient = round(value * _COEFFICIENT_SCALE)
            if not coefficient:
                continue
            both = model.NewBoolVar(f"y_{team_a}_{p}_{team_b}_{q}")
            first, second = x[(league_a, team_a, p)], x[(league_b, team_b, q)]
            if coefficient > 0:
                model.AddImplication(both, first)
                model.AddImplication(both, second)
            else:
                model.AddBoolOr([first.Not(), second.Not(), both])
            terms.append(coefficient * both)
    model.Maximize(sum(terms))
    for league, order in warm_start.items():
        for position, team in enumerate(order):
            model.AddHint(x[(league, team, position)], 1)

    deterministic = meter.deterministic if meter is not None else request.iterations is not None
    budget = meter.budget_s if meter is not None else request.time_budget_s
    per_solve = max(_MIN_TIME_S, _TIME_SHARE * budget) / count
    found: list[dict[str, list[str]]] = []
    for index in range(count):
        seconds = (
            per_solve if (meter is not None or not deterministic) else _DETERMINISTIC_LIMIT / count
        )
        if meter is not None:
            solver = meter.solver(cp_model, seconds, request.seed + index)
            status = meter.solve(solver, model)
        else:
            solver = cp_model.CpSolver()
            solver.parameters.random_seed = request.seed + index
            if deterministic:
                solver.parameters.num_workers = 1
                solver.parameters.max_deterministic_time = seconds
            else:
                solver.parameters.num_workers = min(4, os.cpu_count() or 1)
                solver.parameters.max_time_in_seconds = seconds
            status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        orders = {
            league: [
                next(t for t in teams if solver.Value(x[(league, t, position)]))
                for position in range(len(teams))
            ]
            for league, teams in objective.teams.items()
        }
        if index == 0 and objective.value(warm_start) > objective.value(orders):
            orders = warm_start
        found.append(orders)
        for league, teams in objective.teams.items():
            kept = [x[(league, team, orders[league].index(team))] for team in teams]
            model.Add(sum(kept) <= len(teams) - _min_distance(len(teams)))
    return found


def assign_placeholders(
    request: SolveRequest,
    slot_plans: dict[str, SlotPlan],
    count: int,
    meter=None,
) -> list[dict[str, list[str]]]:
    """Up to `count` team orders per league, best first, each differing from
    the ones before it.

    An order lists the league's teams by draw position: position *i* is
    `order[i]`, the form `plan_competitions(team_order=...)` takes. Each option
    moves at least a quarter of every league's teams off the earlier ones'
    positions.

    `request.seed` breaks ties and seeds the solver. With `request.iterations`
    set the solve is single-worker under a deterministic limit, so the same
    seed gives the same orders; otherwise it is capped at a few percent of
    `time_budget_s`. A re-plan reuses its fixtures, so it gets no orders. Falls
    back to a pairwise-exchange hill climb on the same objective when OR-Tools
    is missing or finds nothing.

    `meter` is CP-SAT's budget meter: when given, the solve is built and run
    through it, so deterministic mode (one worker, deterministic limit) and its
    virtual clock cover the draw too. Under a meter the draw is capped at 3% of
    the meter's budget (at least 0.2 s, wall or deterministic), and CP-SAT may
    overshoot a deterministic limit slightly. If it finds nothing in that time the
    hill-climb's answer, which is deterministic for the seed, stands.
    """
    if request.replan is not None or count < 1:
        return []
    leagues = [
        c for c in request.competitions if c.format == "league" and c.id in slot_plans and c.teams
    ]
    if not leagues:
        return []
    objective = _build_objective(request, slot_plans, leagues)
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return _solve_heuristic(objective, count, request.seed)
    heuristic = _solve_heuristic(objective, count, request.seed)
    return _solve_exact(cp_model, objective, request, count, heuristic[0], meter) or heuristic
