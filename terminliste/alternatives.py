"""Single matches moved on their own to a date outside their round's slot.

Both teams move and the rest of the round stays. A date must break no hard rule
the schedule does not already break. Computed on a finished schedule, which is
left untouched. Two callers: the other dates for a league match between two
European qualifying legs, the one costing the least soft score (#193), and a
re-plan's way out for a match no slot day gives a fallback, which also has to
give travelling fans notice (#220).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import combinations
from typing import Any

from .contingency import ContingencyPlanner, plan_for
from .model.loader import World
from .model.schema import Competition, Match, Season
from .rounds.commitments import CommitmentSet, TwoLeggedTie, qualifying_ties
from .rounds.outcome_tree import OutcomeTree
from .scoring.base import Constraint, EvalContext, ScheduleIndex, Score, evaluate

_WEEKEND = frozenset({4, 5, 6, 0})  # Fri-Mon
_MIDWEEK = frozenset({1, 2, 3})  # Tue-Thu
# Float noise from re-summing a rule whose value did not change.
_NO_CHANGE = 1e-9


@dataclass(frozen=True)
class MoveAlternative:
    """Where one match between the legs of one team's tie could go instead.

    `to_date` is None when no date is valid, and `reason` then says why. `total`
    and `rules` are the changes in soft score from applying this move alone.
    `collides_with` maps another alternative's match key to the hard rules that
    break when both are applied.
    """

    match: Match
    tie: TwoLeggedTie
    to_date: date | None
    total: float = 0.0
    rules: dict[str, float] = field(default_factory=dict)
    reason: str | None = None
    collides_with: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        m, tie = self.match, self.tie
        return {
            "match": m.key,
            "competition": m.competition_id,
            "round": m.round_index + 1,
            "home": m.home_team,
            "away": m.away_team,
            "from": m.date.isoformat(),
            "to": self.to_date.isoformat() if self.to_date else None,
            "venue": m.venue,
            "kickoff_time": m.kickoff_time,
            "tie": {
                "team": tie.team_id,
                "competition": tie.competition_id,
                "node": tie.node_id,
                "name": tie.name,
                "first_leg": tie.first_leg.isoformat(),
                "second_leg": tie.second_leg.isoformat(),
                "probability": tie.probability,
            },
            "delta": {"total": self.total, "rules": self.rules} if self.to_date else None,
            "reason": self.reason,
            "collides_with": [
                {"match": key, "rules": list(rules)} for key, rules in self.collides_with.items()
            ],
        }


def apply_moves(matches: list[Match], moves: dict[str, date]) -> list[Match]:
    """A copy of `matches` with each match in `moves` (key -> date) moved there;
    it keeps its round and counts as moved (#186)."""
    return [
        m.model_copy(update={"date": moves[m.key], "moved": True}) if m.key in moves else m
        for m in matches
    ]


@dataclass(frozen=True)
class _Notice:
    """What a forced move owes travelling fans (#220): `decided` is the day the
    need for it is known, None when nothing dates it."""

    decided: date | None
    min_days: int
    full_days: int
    weight: float

    def one_day(self, match: Match, day: date) -> bool:
        """A move to the day before or after needs no new travel plans, so it
        is preferred and owes no notice beyond falling after the decision."""
        return abs((day - match.date).days) == 1 and (self.decided is None or day > self.decided)

    def too_short(self, match: Match, day: date) -> bool:
        if self.decided is None or self.one_day(match, day):
            return False
        return (day - self.decided).days < self.min_days

    def bonus(self, day: date) -> float:
        """Nothing at `min_days` of notice, `weight` from `full_days` on."""
        if self.decided is None:
            return 0.0
        over = (day - self.decided).days - self.min_days
        return self.weight * min(max(over / (self.full_days - self.min_days), 0.0), 1.0)


class _Finder:
    def __init__(
        self,
        world: World,
        season: Season,
        competitions: list[Competition],
        commitments: CommitmentSet,
        constraints: list[Constraint],
        ctx: EvalContext,
        matches: list[Match],
        frozen: frozenset[str],
        earliest: date | None,
    ) -> None:
        self.season = season
        self.competitions = {c.id: c for c in competitions}
        self.constraints = constraints
        self.ctx = ctx
        self.matches = matches
        self.frozen = frozen
        self.earliest = earliest
        self.planner = ContingencyPlanner(world, season, competitions, commitments)
        self.index = ScheduleIndex(matches)
        self.base = evaluate(matches, constraints, ctx)
        self.ties = qualifying_ties(commitments)
        self.tie_rest: dict[tuple[str, str], int] = {}
        for c in commitments:
            if c.tie_legs is not None:
                self.tie_rest[(c.team_id, c.node_id)] = c.min_rest_days
        self.reserve = season.reserve_date_set

    def _near_a_tie(self, match: Match) -> set[date]:
        """Days between the legs of any tie of either team, or too close to a
        leg: moving the match there would not give the rest it is moved for."""
        days: set[date] = set()
        for tie in self.ties:
            if tie.team_id not in (match.home_team, match.away_team):
                continue
            rest = timedelta(days=self.tie_rest[(tie.team_id, tie.node_id)])
            day, last = tie.first_leg - rest, tie.second_leg + rest
            while day <= last:
                days.add(day)
                day += timedelta(days=1)
        return days

    def _in_slot_structure(self, day: date, competition: Competition) -> bool:
        if day.weekday() in _WEEKEND or day in self.reserve:
            return True
        if any(
            extra.date == day and (not extra.competitions or competition.id in extra.competitions)
            for extra in self.season.extra_round_slots
        ):
            return True
        return day.weekday() in _MIDWEEK and any(
            w.start <= day <= w.end for w in self.season.move_midweeks
        )

    def _candidates(self, match: Match) -> list[date]:
        competition = self.competitions[match.competition_id]
        start = competition.start or self.season.start
        end = competition.end or self.season.end
        if self.earliest is not None:
            start = max(start, self.earliest)
        excluded = self._near_a_tie(match)
        days = (start + timedelta(days=n) for n in range((end - start).days + 1))
        return [
            d
            for d in days
            if d != match.date and d not in excluded and self._in_slot_structure(d, competition)
        ]

    def _new_violations(self, score: Score) -> tuple[str, ...]:
        return tuple(
            after.constraint_id
            for before, after in zip(self.base.results, score.results, strict=True)
            if after.kind == "hard" and after.count > before.count
        )

    def _score(self, moves: dict[str, date]) -> Score:
        return evaluate(apply_moves(self.matches, moves), self.constraints, self.ctx)

    def best_date(
        self, match: Match, notice: _Notice | None = None
    ) -> tuple[date | None, Score | None, str | None]:
        """The valid date with the best soft score. With `notice`, for a forced
        move: the date must lower the number of hard violations and be far
        enough ahead, a one-day move comes first, and the notice it gives counts
        with the score."""
        if match.key in self.frozen or (self.earliest and match.date < self.earliest):
            return None, None, "the match is frozen by the re-plan"
        if not self.planner.movable(match):
            return None, None, "a final round, pinned fixture or required full round cannot move"
        best: tuple[tuple[bool, float, int, date], date, Score] | None = None
        blocked: dict[str, int] = {}
        for day in self._candidates(match):
            # No leg bounds: the match moved counts in its original round (#186).
            reason = self.planner.invalid_reason(match, day, (), self.index)
            if reason is None and notice is not None and notice.too_short(match, day):
                reason = "too little notice"
            if reason is not None:
                reason = _category(reason)
            else:
                score = self._score({match.key: day})
                broken = self._new_violations(score)
                if broken:
                    reason = f"breaks {', '.join(broken)}"
                elif notice and score.hard_violations >= self.base.hard_violations:
                    reason = "still no fallback"
                else:
                    distance = abs((day - match.date).days)
                    later, value = False, score.soft_total
                    if notice:
                        later = not notice.one_day(match, day)
                        value += notice.bonus(day)
                    rank = (later, -value, distance, day)
                    if best is None or rank < best[0]:
                        best = (rank, day, score)
                    continue
            blocked[reason] = blocked.get(reason, 0) + 1
        if best is not None:
            return best[1], best[2], None
        if not blocked:
            return None, None, "no date in the league's slots is clear of the European legs"
        top = sorted(blocked.items(), key=lambda item: (-item[1], item[0]))[:3]
        return None, None, "; ".join(f"{reason} ({n} dates)" for reason, n in top)

    def deltas(self, score: Score) -> tuple[float, dict[str, float]]:
        rules = {
            after.constraint_id: after.total - before.total
            for before, after in zip(self.base.results, score.results, strict=True)
            if after.kind == "soft"
            and not math.isclose(after.total, before.total, rel_tol=0.0, abs_tol=_NO_CHANGE)
        }
        return score.soft_total - self.base.soft_total, rules

    def collisions(self, moves: dict[str, date]) -> dict[str, dict[str, tuple[str, ...]]]:
        found: dict[str, dict[str, tuple[str, ...]]] = {}
        for a, b in combinations(sorted(moves), 2):
            broken = self._new_violations(self._score({a: moves[a], b: moves[b]}))
            if broken:
                found.setdefault(a, {})[b] = broken
                found.setdefault(b, {})[a] = broken
        return found


def _category(reason: str) -> str:
    """An `invalid_reason` without the match or team it names, for counting."""
    if reason.startswith("too close to a hard commitment"):
        return "too close to a cup or European date"
    if reason.startswith("too close to"):
        return "too close to another league match"
    if reason.endswith("is at home the same day"):
        return "the club's other team is at home"
    return reason


def repair_uncovered(
    world: World,
    season: Season,
    competitions: list[Competition],
    commitments: CommitmentSet,
    constraints: list[Constraint],
    ctx: EvalContext,
    matches: list[Match],
    pinned: frozenset[str],
    earliest: date | None = None,
    trees: Sequence[Mapping[str, OutcomeTree]] = (),
) -> dict[str, date]:
    """Match key -> new date for each match left without a fallback that a move
    out of its round's slot fixes; `pinned` matches stay. `trees` date the
    outcomes that force a move; `earliest` is when results already in were."""
    policy = season.contingency_policy
    moves: dict[str, date] = {}
    while True:
        current = apply_moves(matches, moves)
        plan = plan_for(current, constraints)
        if plan is None or not plan.uncovered:
            return moves
        finder = _Finder(
            world, season, competitions, commitments, constraints, ctx, current, pinned, earliest
        )
        by_key = {m.key: m for m in current}
        for key in plan.uncovered:
            notice = _Notice(
                _decision_day(trees, plan.uncovered_triggers[key], earliest),
                policy.reschedule_min_notice_days,
                policy.reschedule_full_notice_days,
                policy.reschedule_notice_weight,
            )
            day = finder.best_date(by_key[key], notice)[0]
            if day is not None:
                moves[key] = day
                break
        else:
            return moves


def _decision_day(
    trees: Sequence[Mapping[str, OutcomeTree]],
    triggers: tuple[str, ...],
    earliest: date | None,
) -> date | None:
    """The day it is known whether a match must move: the last of its triggers'
    days, and never before the re-plan's own (#220)."""
    days = [
        tree.known_on(node_id)
        for by_team in trees
        for tree in by_team.values()
        for node_id in triggers
        if node_id in tree.nodes
    ]
    return max((day for day in [earliest, *days] if day is not None), default=None)


def find_move_alternatives(
    world: World,
    season: Season,
    competitions: list[Competition],
    commitments: CommitmentSet,
    constraints: list[Constraint],
    ctx: EvalContext,
    matches: list[Match],
    frozen: frozenset[str] = frozenset(),
    earliest: date | None = None,
) -> list[MoveAlternative]:
    """One entry per team, tie and league match between its legs, in tie order.

    `constraints` are the rules the schedule was scored with; `frozen` and
    `earliest` are a re-plan's (#13). Entries naming one match share one move.
    """
    leagues = {c.id for c in competitions if c.format == "league"}
    between = [
        (tie, match)
        for tie in qualifying_ties(commitments)
        for match in tie.matches_between(matches)
        if match.competition_id in leagues
    ]
    if not between:
        return []
    finder = _Finder(
        world, season, competitions, commitments, constraints, ctx, matches, frozen, earliest
    )

    best: dict[str, MoveAlternative] = {}
    moves: dict[str, date] = {}
    for tie, match in between:
        if match.key in best:
            continue
        day, score, reason = finder.best_date(match)
        total, rules = finder.deltas(score) if score else (0.0, {})
        best[match.key] = MoveAlternative(match, tie, day, total, rules, reason)
        if day is not None:
            moves[match.key] = day

    clashes = finder.collisions(moves)
    found = [
        replace(best[match.key], tie=tie, collides_with=clashes.get(match.key, {}))
        for tie, match in between
    ]
    found.sort(key=lambda a: (a.tie.first_leg, a.tie.team_id, a.tie.node_id, a.match.date))
    return found


__all__ = ["MoveAlternative", "apply_moves", "find_move_alternatives", "repair_uncovered"]
