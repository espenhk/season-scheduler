"""Fallback dates for matches a later cup or UEFA round may displace (#9).

A league match is *exposed* when a commitment the team only maybe reaches (a
contingent one, see `rounds/commitments.py`) sits too close to it. Each exposed
match gets one pre-designated `Fallback`, valid in the scenario where its
trigger rounds are reached and after the day that is known. The planner is deterministic, so every solver and
rule sees the same plan for the same schedule.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from statistics import median
from typing import TYPE_CHECKING, Any

from .model.grounds import Grounds
from .model.loader import World
from .model.schema import WEEKDAYS, Competition, FallbackKind, Match, PairedHomeGround, Season
from .model.slots import reserved_by_frame
from .rounds.commitments import CommitmentSet, is_hard
from .rounds.home_ties import home_ties

if TYPE_CHECKING:
    from .scoring.base import ScheduleIndex

# Soft cost of a move by kind, plus the policy's `move_day_cost` per day moved; the
# order mirrors the preference order in the policy.
KIND_COST: dict[str, float] = {"same_slot": 1.0, "reserve_date": 2.0, "next_free_slot": 3.0}
# Prices a match with no date at all: the dearest kind plus this for every day of the
# fallback horizon.
NO_DATE_DAY_COST = 0.25
_CERTAIN = 1e-9

# Friday to Monday: the span a league round occupies; a midweek round's is
# Tuesday to Thursday.
_WEEKEND_SPAN = 4
_TUESDAY = 1
_MIDWEEK_SPAN = 3


@dataclass(frozen=True)
class Fallback:
    date: date
    venue: str
    kickoff_time: str | None
    trigger_node_ids: tuple[str, ...]
    kind: FallbackKind
    # `ContingencyPlanner.residual_risk` of `date` (#262).
    residual_risk: float = 0.0
    # `decision_day` of the triggers, None when nothing dates it (#280).
    decided: date | None = None


@dataclass(frozen=True)
class ContingencyMove:
    """What happens to one match when one trigger round is reached."""

    match_key: str
    trigger: str
    from_date: date
    to_date: date
    kind: FallbackKind
    decided: date | None = None


def decision_day(
    triggers: Iterable[tuple[float, date | None]], earliest: date | None = None
) -> date | None:
    """The day it is known whether a match must move, from each trigger's chance
    and the day it is settled: the last of those days, never before `earliest` (a
    re-plan's own), which is the answer once a trigger is certain (#220, #280)."""
    days: list[date | None] = [earliest]
    for probability, known in triggers:
        if probability >= 1.0 - _CERTAIN:
            return earliest
        days.append(known)
    return max((day for day in days if day is not None), default=None)


def _spread(days: list[int]) -> dict[str, float] | None:
    return {"median": float(median(days)), "min": min(days)} if days else None


@dataclass
class ContingencyPlan:
    """Every exposed match's fallback, keyed by match key; `uncovered` lists
    the exposed matches no valid fallback was found for."""

    fallbacks: dict[str, Fallback] = field(default_factory=dict)
    uncovered: list[str] = field(default_factory=list)
    # The triggers of each uncovered match, so a report can say what exposes it.
    uncovered_triggers: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def moves(self, matches: list[Match]) -> list[ContingencyMove]:
        by_key = {m.key: m for m in matches}
        return [
            ContingencyMove(
                key, trigger, by_key[key].date, fallback.date, fallback.kind, fallback.decided
            )
            for key, fallback in self.fallbacks.items()
            if key in by_key
            for trigger in fallback.trigger_node_ids
        ]

    def notice(self, matches: list[Match]) -> dict[str, Any]:
        """Days of warning before the original date, and days to rebook before
        the new one, over the planned moves whose decision day is known (#280)."""
        dated = [
            (m.date, self.fallbacks[m.key].date, decided)
            for m in matches
            if m.key in self.fallbacks and (decided := self.fallbacks[m.key].decided)
        ]
        return {
            "moves": sum(m.key in self.fallbacks for m in matches),
            "dated": len(dated),
            "warning_days": _spread([(old - decided).days for old, _, decided in dated]),
            "rebook_days": _spread([(new - decided).days for _, new, decided in dated]),
        }

    def to_dict(self, matches: list[Match]) -> dict[str, Any]:
        return {
            "fallbacks": [
                {
                    "match": move.match_key,
                    "trigger": move.trigger,
                    "from": move.from_date.isoformat(),
                    "to": move.to_date.isoformat(),
                    "kind": move.kind,
                    "decided": move.decided.isoformat() if move.decided else None,
                    "venue": self.fallbacks[move.match_key].venue,
                    "kickoff_time": self.fallbacks[move.match_key].kickoff_time,
                    "residual_risk": round(self.fallbacks[move.match_key].residual_risk, 4),
                }
                for move in self.moves(matches)
            ],
            "uncovered": list(self.uncovered),
            "notice": self.notice(matches),
        }


@dataclass
class ContingencyAnalysis:
    """A plan plus what is wrong with it: fallbacks that are not valid, and
    pairs of fallbacks that can both be needed and clash."""

    plan: ContingencyPlan
    # Trigger nodes of every exposed match, keyed by match key.
    triggers: dict[str, tuple[str, ...]] = field(default_factory=dict)
    invalid: list[tuple[str, str]] = field(default_factory=list)
    collisions: list[tuple[str, str, str]] = field(default_factory=list)
    # The exposed matches with their triggers, in planning order.
    exposed: list[tuple[Match, tuple[str, ...]]] = field(default_factory=list)


@dataclass(frozen=True)
class PlanFootprint:
    """What planning reads of the schedule besides the exposed matches
    themselves: a change outside it cannot alter the plan (#11).

    `team_days[team]` are dates on which another match of `team` could make a
    candidate fallback date invalid for lack of rest; `venue_days` and
    `home_days` the (venue, day) and (sibling team, day) cells a candidate date
    is checked against; `leg_edges` the (competition, leg, "start"|"end")
    extremes the leg-order check reads; `keys` the exposed matches' keys, which
    the plan looks matches up by; `rounds` the round indexes whose days a
    `day_quota` check counts.
    """

    team_days: dict[str, frozenset[date]]
    venue_days: frozenset[tuple[str, date]]
    home_days: frozenset[tuple[str, date]]
    leg_edges: frozenset[tuple[str, int, str]]
    keys: frozenset[str]
    rounds: frozenset[int] = frozenset()

    @classmethod
    def union(cls, parts: list[PlanFootprint]) -> PlanFootprint:
        team_days: dict[str, set[date]] = {}
        for part in parts:
            for team, days in part.team_days.items():
                team_days.setdefault(team, set()).update(days)
        return cls(
            team_days={team: frozenset(days) for team, days in team_days.items()},
            venue_days=frozenset().union(*(p.venue_days for p in parts)),
            home_days=frozenset().union(*(p.home_days for p in parts)),
            leg_edges=frozenset().union(*(p.leg_edges for p in parts)),
            keys=frozenset().union(*(p.keys for p in parts)),
            rounds=frozenset().union(*(p.rounds for p in parts)),
        )


def combined_probability(probabilities: Iterable[float]) -> float:
    """Chance at least one of several independent events happens."""
    stay = 1.0
    for p in probabilities:
        stay *= 1.0 - p
    return 1.0 - stay


def is_one_day(match: Match, day: date) -> bool:
    """At most a day from its date, which needs no new travel plans (#220)."""
    return abs((day - match.date).days) <= 1


def _date_of(match: Match) -> date:
    return match.date


def _weekend_anchor(day: date) -> date | None:
    """The Friday starting `day`'s Fri-Mon weekend, None for Tue-Thu."""
    offset = (day.weekday() - _WEEKEND_SPAN) % 7
    return day - timedelta(days=offset) if offset < _WEEKEND_SPAN else None


class _Chosen:
    """The fallbacks picked so far, indexed by team and by date: two fallbacks
    can only clash through a shared team or a shared date, so a candidate is
    only tested against those (#11)."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[Match, Fallback]] = {}
        self._by_team: dict[str, list[str]] = {}
        self._by_day: dict[date, list[str]] = {}

    def add(self, match: Match, fallback: Fallback) -> None:
        key = match.key
        self.entries[key] = (match, fallback)
        for team_id in {match.home_team, match.away_team}:
            self._by_team.setdefault(team_id, []).append(key)
        self._by_day.setdefault(fallback.date, []).append(key)

    def near(self, match: Match, fallback: Fallback):
        """Entries sharing a team or the fallback date with the candidate."""
        seen: set[str] = set()
        for keys in (
            self._by_team.get(match.home_team, ()),
            self._by_team.get(match.away_team, ()),
            self._by_day.get(fallback.date, ()),
        ):
            for key in keys:
                if key not in seen:
                    seen.add(key)
                    yield self.entries[key]


class ReasonCache:
    """`invalid_reason` results by (match, day), reused while nothing the match's
    footprint covers has changed (#11).

    `committed` holds the results valid for the schedule as it stands. A match
    in `stale` was touched by the proposal being scored, so its results go to
    `scratch` instead and only replace the committed ones if the proposal is
    kept; the rest are valid either way and are shared.
    """

    def __init__(
        self,
        committed: dict[int, dict[date, str | None]],
        stale: frozenset[int] = frozenset(),
    ) -> None:
        self.committed = committed
        self.stale = stale
        self.scratch: dict[int, dict[date, str | None]] = {}

    def of(self, match: Match) -> dict[date, str | None]:
        key = id(match)
        target = self.scratch if key in self.stale else self.committed
        reasons = target.get(key)
        if reasons is None:
            reasons = target[key] = {}
        return reasons


class ContingencyPlanner:
    def __init__(
        self,
        world: World,
        season: Season,
        competitions: list[Competition],
        commitments: CommitmentSet,
        frozen: frozenset[str] = frozenset(),
        earliest: date | None = None,
    ) -> None:
        self.world = world
        self.season = season
        self.policy = season.contingency_policy
        self.grounds = Grounds(world, season)
        self.commitments = commitments
        self._ties = home_ties(world, season, commitments)
        # (ground, day) -> the ties there a team only maybe plays (#277).
        self._tie_cells: dict[tuple[str, date], tuple[tuple[str, str], ...]] = {}
        for tie in self._ties.ties:
            if not tie.certain:
                cell = (tie.venue, tie.date)
                self._tie_cells[cell] = (
                    *self._tie_cells.get(cell, ()),
                    (tie.team_id, tie.node_id),
                )
        # Matches that stay as announced are never exposed: they get no
        # fallback, and so need none (#13).
        self._frozen = frozen
        # A fallback on a day already gone is no fallback.
        self._earliest = earliest
        # Leagues whose `round_index` is not a real round, so their final
        # round cannot be told apart (#85).
        self._unknown_rounds: frozenset[str] = frozenset()
        self._competitions = {c.id: c for c in competitions}
        self._reserve_capacity = {r.date: r.capacity for r in season.reserve_dates}
        self._scoped_blackouts = {c.id: season.scoped_blackout_dates(c) for c in competitions}
        # The play-off reservations and hard cup weekends the slot planner keeps
        # league rounds off (#92).
        self._skip_dates = {
            c.id: self._frame_dates(c, commitments) for c in competitions if c.format == "league"
        }

        self._min_rest: dict[str, int] = {}
        for competition in competitions:
            for team_id in competition.teams:
                self._min_rest[team_id] = max(
                    self._min_rest.get(team_id, 0), competition.min_rest_days
                )

        self._siblings: dict[str, tuple[str, ...]] = {}
        for club in world.dual_clubs():
            seniors = [t.id for t in club.teams if t.level == "senior"]
            for team_id in seniors:
                self._siblings[team_id] = tuple(t for t in seniors if t != team_id)

        self._contingent = {
            team_id: tuple(
                c for c in commitments.contingent_for(team_id) if c.reached_probability > 0
            )
            for team_id in commitments.team_ids
        }
        # (ordinal, rest days, node) per team: `triggers_of` is the hot loop.
        self._contingent_flat = {
            team_id: tuple((c.date.toordinal(), c.min_rest_days, c.node_id) for c in items)
            for team_id, items in self._contingent.items()
        }
        # What `invalid_reason` scans per trigger: (ordinal, rest days, node,
        # label), so the loop needs no method call per commitment.
        self._clash_flat = {
            team_id: tuple((c.date.toordinal(), c.min_rest_days, c.node_id, c.label) for c in items)
            for team_id, items in self._contingent.items()
        }
        # Every day too close to a hard commitment, so `blocked` is one lookup.
        self._hard_blocked = {
            team_id: frozenset(
                c.date + timedelta(days=offset)
                for c in commitments.hard_for(team_id)
                for offset in range(-c.min_rest_days, c.min_rest_days + 1)
            )
            for team_id in commitments.team_ids
        }
        self._candidate_days: dict[tuple[date, str], tuple[date, ...]] = {}
        self._risk: dict[tuple[str, str, str, date, tuple[str, ...]], float] = {}
        self._node_team: dict[str, str] = {}
        self._node_exclusive: dict[str, frozenset[str]] = {}
        self._node_probability: dict[str, float] = {}
        self._node_known: dict[str, date | None] = {}
        self._decided: dict[tuple[str, ...], date | None] = {}
        self._ordered_days: dict[tuple[date, date | None], tuple[tuple[date, str], ...]] = {}
        self._node_group: dict[str, tuple[str, int]] = {}
        teams_in_group: dict[str, set[str]] = {}
        for items in self._contingent.values():
            for c in items:
                self._node_team[c.node_id] = c.team_id
                self._node_exclusive[c.node_id] = c.exclusive_with
                self._node_probability[c.node_id] = c.reached_probability
                self._node_known[c.node_id] = c.known_on
                if c.source == "cup":
                    teams_in_group.setdefault(c.node_id.split("/", 1)[1], set()).add(c.team_id)
        # Days (as ordinals) too close to a commitment that comes with each
        # node, so a clear day is one lookup and only a clash scans for its label.
        self._node_forbidden = {
            node_id: frozenset(
                day
                for ordinal, rest, other_node, _ in self._clash_flat.get(team_id, ())
                if other_node not in self._node_exclusive[node_id]
                for day in range(ordinal - rest, ordinal + rest + 1)
            )
            for node_id, team_id in self._node_team.items()
        }
        # Top-flight sides can meet in a cup round, so at most half of those
        # alive in it get through together: a reserve date is sized for that.
        self._bracket_cap = {
            group: max(1, math.ceil(len(teams) / 2)) for group, teams in teams_in_group.items()
        }

        self._pinned = {
            (r.date, r.home_team, r.competition) for r in season.fixed_requirements if r.hard
        }
        self._full_round_dates = {
            (r.date, r.competition) for r in season.full_round_requirements if r.hard
        }

    def _frame_dates(self, competition: Competition, commitments: CommitmentSet) -> frozenset[date]:
        playoffs = {day for p in competition.playoff_rounds if p.reserves_league for day in p.dates}
        cup_weekends = {
            c.date
            for c in commitments
            if c.source == "cup"
            and c.hard
            and _weekend_anchor(c.date) is not None
            and c.team_id in self.world.teams
            and self.world.teams[c.team_id].gender == competition.gender
        }
        return frozenset(playoffs | cup_weekends)

    # -- exposure -------------------------------------------------------------

    def triggers_of(self, match: Match) -> tuple[str, ...]:
        """Outcome-tree nodes whose commitments sit too close to `match`, or whose
        home tie would take its ground that day."""
        if self._frozen and match.key in self._frozen:
            return ()
        day = match.date.toordinal()
        nodes: set[str] = set()
        for team_id in (match.home_team, match.away_team):
            for ordinal, rest, node_id in self._contingent_flat.get(team_id, ()):
                if abs(day - ordinal) - 1 < rest:
                    nodes.add(node_id)
        if self._tie_cells:
            # A team's own tie is already one of its commitments.
            for team_id, node_id in self._tie_cells.get((match.venue, match.date), ()):
                if team_id not in (match.home_team, match.away_team):
                    nodes.add(node_id)
        return tuple(sorted(nodes))

    def disruption_probability(self, triggers: tuple[str, ...]) -> float:
        """Chance at least one trigger is reached, treating them as independent."""
        return combined_probability(self._node_probability[node_id] for node_id in triggers)

    def ignore_rounds_of(self, competition_ids: frozenset[str]) -> None:
        """Stop reading `round_index` for these leagues: with no known final
        round, none of their matches is exempt from a fallback."""
        self._unknown_rounds = self._unknown_rounds | competition_ids

    # -- notice ---------------------------------------------------------------

    def decision_day(self, triggers: tuple[str, ...]) -> date | None:
        """`decision_day` of these trigger rounds (#280)."""
        if triggers not in self._decided:
            self._decided[triggers] = decision_day(
                ((self._node_probability[n], self._node_known[n]) for n in triggers),
                self._earliest,
            )
        return self._decided[triggers]

    def notice_reason(self, match: Match, day: date, decided: date | None) -> str | None:
        """Why `day` gives travelling fans too little notice (#280)."""
        if decided is None:
            return None
        if day <= decided:
            return "on or before the day it is known that the match must move"
        short = (day - decided).days < self.policy.reschedule_min_notice_days
        if short and not is_one_day(match, day):
            return "too little notice after it is known that the match must move"
        return None

    def _preferred(self, match: Match, decided: date | None) -> tuple[tuple[date, str], ...]:
        """Every (day, kind) a fallback could take, best first: a one-day move,
        then more notice up to the full figure, then the policy's order of kinds,
        nearest first (#280)."""
        key = (match.date, decided)
        found = self._ordered_days.get(key)
        if found is None:
            full = self.policy.reschedule_full_notice_days

            def rank(option: tuple[date, str]) -> tuple[bool, int]:
                day = option[0]
                if decided is None:
                    return not is_one_day(match, day), 0
                notice = min((day - decided).days, full)
                return not (is_one_day(match, day) and day > decided), -notice

            options = [
                (day, kind)
                for kind in self.policy.fallback_kinds
                for day in self._candidates(match, kind)
            ]
            found = self._ordered_days[key] = tuple(sorted(options, key=rank))
        return found

    def movable(self, match: Match) -> bool:
        """Whether the match may leave its date: not a final round, a pinned
        fixture or part of a required full round."""
        competition = self._competitions.get(match.competition_id)
        if competition is None:
            return False
        if (
            competition.format == "league"
            and match.competition_id not in self._unknown_rounds
            and match.round_index == competition.rounds - 1
        ):
            return False
        if (match.date, match.home_team, match.competition_id) in self._pinned:
            return False
        return (match.date, match.competition_id) not in self._full_round_dates

    # -- validity -------------------------------------------------------------

    def invalid_reason(
        self,
        match: Match,
        day: date,
        triggers: tuple[str, ...],
        index: ScheduleIndex,
        leg_bounds: dict[str, dict[int, tuple[date, date]]] | None = None,
    ) -> str | None:
        """Why `match` cannot be played on `day` once `triggers` are reached,
        or None when it can."""
        competition = self._competitions[match.competition_id]
        season = self.season
        if day == match.date:
            return "same date as the base fixture"
        if triggers:
            early = self.notice_reason(match, day, self.decision_day(triggers))
            if early is not None:
                return early
        if not (competition.start or season.start) <= day <= (competition.end or season.end):
            return "outside the competition window"
        if day in season.blacked_out_dates or day in self._scoped_blackouts[match.competition_id]:
            return "blackout date"
        ground = self.grounds.at(match.home_team, day, match.venue)
        if self.grounds.closed(ground, day):
            return "venue blackout"
        taken = self._tie_reason(match, ground, day, triggers)
        if taken is not None:
            return taken
        skip = self._skip_dates.get(match.competition_id, frozenset())
        if reserved_by_frame(day, competition.id, season, skip):
            return "cup weekend or play-off reservation"
        if self._over_day_quota(match, day, competition, index):
            return "day quota of the round is full"

        key = match.key
        for team_id in (match.home_team, match.away_team):
            minimum = self._min_rest.get(team_id, 0)
            dated = index.by_team.get(team_id, ())
            # Sorted by date, so only the window around `day` can be too close.
            start = bisect_left(dated, day - timedelta(days=minimum), key=_date_of)
            for other in dated[start:]:
                if (other.date - day).days > minimum:
                    break
                if other.key != key:
                    return f"too close to {other.key} for {team_id}"
            if day in self._hard_blocked.get(team_id, ()):
                return f"too close to a hard commitment of {team_id}"

        ordinal = day.toordinal()
        for node_id in triggers:
            if ordinal not in self._node_forbidden[node_id]:
                continue
            team_id = self._node_team[node_id]
            # Another team's round, whose tie takes the ground, keeps only that ground.
            if team_id not in (match.home_team, match.away_team):
                continue
            excluded = self._node_exclusive[node_id]
            for other_ordinal, rest, other_node, label in self._clash_flat.get(team_id, ()):
                if other_node not in excluded and abs(ordinal - other_ordinal) - 1 < rest:
                    return f"too close to {label} of {team_id}, which comes with {node_id}"

        # One branch or another, as with two league phases: a date no contingent
        # commitment blocks alone can still be certain to be taken (#262).
        for team_id in (match.home_team, match.away_team):
            if triggers and is_hard(
                self._team_risk(team_id, day, triggers), self.policy.hard_threshold
            ):
                return f"too close to a round {team_id} is sure to play, in one branch or another"

        if any(m.key != match.key for m in index.by_venue_date.get((ground, day), ())):
            return "venue already booked"
        for sibling in self._siblings.get(match.home_team, ()):
            if day in index.home_dates_by_team.get(sibling, ()):
                return f"{sibling} is at home the same day"

        if leg_bounds is not None and not match.moved:
            bounds = leg_bounds.get(match.competition_id, {})
            previous = bounds.get(match.leg - 1)
            if previous is not None and day <= previous[1]:
                return "before the previous leg ends"
            following = bounds.get(match.leg + 1)
            if following is not None and day >= following[0]:
                return "after the next leg starts"
        return None

    def _tie_reason(
        self, match: Match, ground: str, day: date, triggers: tuple[str, ...]
    ) -> str | None:
        """Why a cup or European tie keeps `match` off `ground` on `day`: one sure to
        be played, or one that comes with a trigger (#277)."""
        for tie in self._ties.at(ground, day):
            if tie.team_id in (match.home_team, match.away_team):
                continue
            if tie.certain or any(
                tie.node_id == node_id
                or (
                    tie.team_id == self._node_team[node_id]
                    and tie.node_id not in self._node_exclusive[node_id]
                )
                for node_id in triggers
            ):
                return tie.reason(self.world)
        return None

    def residual_risk(self, match: Match, day: date, triggers: tuple[str, ...]) -> float:
        """Chance that a fallback on `day`, when needed, is too close to a cup or
        European date either team only maybe reaches (#262), or on a ground another
        team's tie may take (#277).

        Teams count as independent. Depends on no other match, so it is
        remembered for good.
        """
        teams = (match.home_team, match.away_team)
        ground = self.grounds.at(match.home_team, day, match.venue) if self._tie_cells else ""
        key = (*teams, ground, day, triggers)
        found = self._risk.get(key)
        if found is None:
            risks = [self._team_risk(team_id, day, triggers) for team_id in teams]
            risks += [
                self._node_probability[node_id]
                for team_id, node_id in self._tie_cells.get((ground, day), ())
                if team_id not in teams and self._co_triggerable(triggers, (node_id,))
            ]
            found = self._risk[key] = combined_probability(risks)
        return found

    def _team_risk(self, team_id: str, day: date, triggers: tuple[str, ...]) -> float:
        """Chance `team_id` plays too close to `day` in a round that can come
        together with one of `triggers`."""
        ordinal = day.toordinal()
        return self._reach_probability(
            {
                node_id
                for other, rest, node_id, _ in self._clash_flat.get(team_id, ())
                if abs(ordinal - other) - 1 < rest and self._co_triggerable(triggers, (node_id,))
            }
        )

    def _reach_probability(self, nodes: set[str]) -> float:
        """Chance one team reaches any of `nodes`: exclusive branches add up, a
        round that comes with a likelier one adds nothing."""
        counted: list[str] = []
        for node_id in sorted(nodes, key=lambda n: (-self._node_probability[n], n)):
            if all(other in self._node_exclusive[node_id] for other in counted):
                counted.append(node_id)
        return min(1.0, math.fsum(self._node_probability[n] for n in counted))

    def _over_day_quota(
        self, match: Match, day: date, competition: Competition, index: ScheduleIndex
    ) -> bool:
        weekday = WEEKDAYS[day.weekday()]
        if (
            weekday not in competition.day_quota
            or match.round_index in competition.day_quota_exempt_rounds
        ):
            return False
        others = sum(
            1
            for m in index.by_competition.get(competition.id, ())
            if m.round_index == match.round_index
            and m.date.weekday() == day.weekday()
            and m.key != match.key
        )
        return others >= competition.day_quota[weekday]

    def _clash(self, a: tuple[Match, Fallback], b: tuple[Match, Fallback]) -> str | None:
        """Why two fallbacks cannot both be played, or None. Fallbacks whose
        triggers are mutually exclusive never both happen, so never clash."""
        (match_a, fb_a), (match_b, fb_b) = a, b
        reason = None
        for team_id in {match_a.home_team, match_a.away_team} & {
            match_b.home_team,
            match_b.away_team,
        }:
            if abs((fb_a.date - fb_b.date).days) - 1 < self._min_rest.get(team_id, 0):
                reason = f"{team_id} plays both with too little rest"
                break
        if reason is None and fb_a.date == fb_b.date:
            if fb_a.venue == fb_b.venue:
                reason = "same venue the same day"
            elif match_b.home_team in self._siblings.get(match_a.home_team, ()):
                reason = "a club's teams both at home the same day"
        # The triggers test is the dear one, so it only runs for a real clash.
        if reason is None or not self._co_triggerable(a[1].trigger_node_ids, b[1].trigger_node_ids):
            return None
        return reason

    def _co_triggerable(self, left: tuple[str, ...], right: tuple[str, ...]) -> bool:
        return any(
            not (
                self._node_team[a] == self._node_team[b] and a != b and b in self._node_exclusive[a]
            )
            for a in left
            for b in right
        )

    def _reserve_load(self, entries: list[Fallback]) -> int:
        """Matches one reserve date may have to host at once: those whose
        triggers are one cup round count at most the bracket cap."""
        per_group: dict[str, int] = {}
        load = 0
        for fallback in entries:
            group = fallback.trigger_node_ids[0].split("/", 1)[1]
            if group in self._bracket_cap:
                per_group[group] = per_group.get(group, 0) + 1
            else:
                load += 1
        return load + sum(min(n, self._bracket_cap[g]) for g, n in per_group.items())

    # -- what a solver models -------------------------------------------------

    def static_fallbacks(self, match: Match) -> list[tuple[date, FallbackKind]]:
        """The days `match` could move to whatever the rest of the schedule holds: every
        check of `invalid_reason` that reads no other match. Empty when it cannot move."""
        from .scoring.base import ScheduleIndex

        if not self.movable(match):
            return []
        triggers = self.triggers_of(match)
        empty = ScheduleIndex([])
        found: dict[date, FallbackKind] = {}
        for day, kind in self._preferred(match, self.decision_day(triggers)):
            if day not in found and self.invalid_reason(match, day, triggers, empty) is None:
                found[day] = kind
        return list(found.items())

    def min_rest(self, team_id: str) -> int:
        return self._min_rest.get(team_id, 0)

    def siblings(self, team_id: str) -> tuple[str, ...]:
        return self._siblings.get(team_id, ())

    def clashes(self, a: tuple[Match, Fallback], b: tuple[Match, Fallback]) -> bool:
        """Whether two fallbacks cannot both be played."""
        return self._clash(a, b) is not None

    def reserve_limits(self, day: date) -> tuple[int, dict[str, int]]:
        """A reserve date's capacity, and the most each cup round can put on it."""
        return self._reserve_capacity[day], self._bracket_cap

    # -- planning -------------------------------------------------------------

    def _candidates(self, match: Match, kind: FallbackKind) -> tuple[date, ...]:
        """Where a fallback of `kind` could go, nearest first; a function of the
        match's date alone, so remembered."""
        key = (match.date, kind)
        found = self._candidate_days.get(key)
        if found is None:
            found = self._candidate_days[key] = tuple(
                d
                for d in self._candidates_for(match.date, kind)
                if self._earliest is None or d >= self._earliest
            )
        return found

    def _candidates_for(self, base: date, kind: FallbackKind) -> list[date]:
        horizon = base + timedelta(days=self.policy.max_fallback_days)
        if kind == "same_slot":
            anchor = _weekend_anchor(base)
            if anchor is None:
                tuesday = base - timedelta(days=base.weekday() - _TUESDAY)
                span = [tuesday + timedelta(days=n) for n in range(_MIDWEEK_SPAN)]
                # Reserve dates are their own kind, with a capacity.
                span = [d for d in span if d not in self._reserve_capacity]
            else:
                span = [anchor + timedelta(days=n) for n in range(_WEEKEND_SPAN)]
            days = [d for d in span if d != base]
            return sorted(days, key=lambda d: (abs((d - base).days), d < base))
        if kind == "reserve_date":
            return sorted(d for d in self._reserve_capacity if base < d <= horizon)
        days = (base + timedelta(days=n) for n in range(1, self.policy.max_fallback_days + 1))
        return [d for d in days if d.weekday() in (5, 6) and d not in self._reserve_capacity]

    def footprint(self, exposed: list[tuple[Match, tuple[str, ...]]]) -> PlanFootprint:
        """The `PlanFootprint` of planning and checking `exposed`: what
        `invalid_reason` reads on any candidate date."""
        team_days: dict[str, set[date]] = {}
        venue_days: set[tuple[str, date]] = set()
        home_days: set[tuple[str, date]] = set()
        leg_edges: set[tuple[str, int, str]] = set()
        rounds: set[int] = set()
        for match, _triggers in exposed:
            competition = self._competitions.get(match.competition_id)
            if competition is not None and competition.day_quota:
                rounds.add(match.round_index)
            candidates: set[date] = set()
            for kind in self.policy.fallback_kinds:
                candidates.update(self._candidates(match, kind))
            for team_id in (match.home_team, match.away_team):
                reach = self._min_rest.get(team_id, 0)
                near = team_days.setdefault(team_id, set())
                for day in candidates:
                    near.update(day + timedelta(days=n) for n in range(-reach, reach + 1))
            venue_days.update(
                (self.grounds.at(match.home_team, day, match.venue), day) for day in candidates
            )
            for sibling in self._siblings.get(match.home_team, ()):
                home_days.update((sibling, day) for day in candidates)
            # A paired fallback's ground reads the other fixture's day (#261).
            for pair in self.grounds.pairs:
                if (match.home_team, match.away_team) == (pair.home_team, pair.away_team):
                    near = team_days.setdefault(pair.with_home_team, set())
                    for day in candidates:
                        reach = range(-pair.within_days, pair.within_days + 1)
                        near.update(day + timedelta(days=n) for n in reach)
            leg_edges.add((match.competition_id, match.leg - 1, "end"))
            leg_edges.add((match.competition_id, match.leg + 1, "start"))
        return PlanFootprint(
            team_days={team: frozenset(days) for team, days in team_days.items()},
            venue_days=frozenset(venue_days),
            home_days=frozenset(home_days),
            leg_edges=frozenset(leg_edges),
            keys=frozenset(match.key for match, _ in exposed),
            rounds=frozenset(rounds),
        )

    def leg_bounds_of(self, index: ScheduleIndex) -> dict[str, dict[int, tuple[date, date]]]:
        by_leg: dict[str, dict[int, list[date]]] = {}
        for competition_id, matches in index.by_competition.items():
            legs = by_leg.setdefault(competition_id, {})
            for m in matches:
                if not m.moved:
                    legs.setdefault(m.leg, []).append(m.date)
        return {
            competition_id: {leg: (min(days), max(days)) for leg, days in legs.items()}
            for competition_id, legs in by_leg.items()
        }

    def exposed(self, index: ScheduleIndex) -> list[tuple[Match, tuple[str, ...]]]:
        found = [(m, t) for m in index.matches if (t := self.triggers_of(m))]
        found.sort(key=lambda item: (item[0].date, item[0].key))
        return found

    def plan(
        self,
        index: ScheduleIndex,
        exposed: list[tuple[Match, tuple[str, ...]]] | None = None,
        leg_bounds: dict[str, dict[int, tuple[date, date]]] | None = None,
        cache: ReasonCache | None = None,
    ) -> ContingencyPlan:
        if leg_bounds is None:
            leg_bounds = self.leg_bounds_of(index)
        if exposed is None:
            exposed = self.exposed(index)

        plan = ContingencyPlan()
        chosen = _Chosen()
        on_reserve: dict[date, list[Fallback]] = {}
        for match, triggers in exposed:
            fallback = None
            if self.movable(match):
                fallback = self._pick(match, triggers, index, leg_bounds, chosen, on_reserve, cache)
            if fallback is None:
                plan.uncovered.append(match.key)
                plan.uncovered_triggers[match.key] = triggers
                continue
            plan.fallbacks[match.key] = fallback
            chosen.add(match, fallback)
            if fallback.kind == "reserve_date":
                on_reserve.setdefault(fallback.date, []).append(fallback)
        self._settle_paired(plan, index)
        return plan

    def _settle_paired(self, plan: ContingencyPlan, index: ScheduleIndex) -> None:
        """Give a paired match's fallback the ground its new day has, against the
        other fixture's scheduled day (#261). Validity does not turn on it."""
        for pair in self.grounds.pairs:
            for match in index.by_team.get(pair.home_team, ()):
                if (match.home_team, match.away_team) != (pair.home_team, pair.away_team):
                    continue
                fallback = plan.fallbacks.get(match.key)
                if fallback is None:
                    continue
                other_day = self._other_day(pair, index)
                venue = self.grounds.paired(
                    pair.home_team, pair.away_team, fallback.date, other_day
                )
                plan.fallbacks[match.key] = replace(fallback, venue=venue)

    def _other_day(self, pair: PairedHomeGround, index: ScheduleIndex) -> date | None:
        return next(
            (
                m.date
                for m in index.by_team.get(pair.with_home_team, ())
                if (m.home_team, m.away_team) == (pair.with_home_team, pair.with_away_team)
            ),
            None,
        )

    def _reason(
        self, match, day, triggers, index, leg_bounds, cache: ReasonCache | None
    ) -> str | None:
        if cache is None:
            return self.invalid_reason(match, day, triggers, index, leg_bounds)
        reasons = cache.of(match)
        if day in reasons:
            return reasons[day]
        reason = reasons[day] = self.invalid_reason(match, day, triggers, index, leg_bounds)
        return reason

    def _pick(
        self, match, triggers, index, leg_bounds, chosen, on_reserve, cache=None
    ) -> Fallback | None:
        """The first valid date, in order of preference, that is clear of what
        either team may yet reach; else the valid date least likely to be lost to
        it (#262)."""
        best: Fallback | None = None
        decided = self.decision_day(triggers)
        for day, kind in self._preferred(match, decided):
            risk = self.residual_risk(match, day, triggers)
            if best is not None and risk >= best.residual_risk:
                continue
            if self._reason(match, day, triggers, index, leg_bounds, cache) is not None:
                continue
            ground = self.grounds.at(match.home_team, day, match.venue)
            fallback = Fallback(day, ground, match.kickoff_time, triggers, kind, risk, decided)
            if kind == "reserve_date" and (
                self._reserve_load([*on_reserve.get(day, ()), fallback])
                > self._reserve_capacity[day]
            ):
                continue
            if any(self._clash((match, fallback), other) for other in chosen.near(match, fallback)):
                continue
            if not risk:
                return fallback
            best = fallback
        return best

    # -- checking -------------------------------------------------------------

    def check(
        self,
        index: ScheduleIndex,
        plan: ContingencyPlan,
        leg_bounds: dict[str, dict[int, tuple[date, date]]] | None = None,
        cache: ReasonCache | None = None,
    ) -> ContingencyAnalysis:
        """Re-verify `plan` against the schedule, independently of how it was made."""
        analysis = ContingencyAnalysis(plan)
        if leg_bounds is None:
            leg_bounds = self.leg_bounds_of(index)
        by_key = {m.key: m for m in index.matches}
        entries: list[tuple[Match, Fallback]] = []
        for key, fallback in sorted(plan.fallbacks.items()):
            match = by_key.get(key)
            if match is None:
                analysis.invalid.append((key, "no such match"))
                continue
            reason = self._reason(
                match, fallback.date, fallback.trigger_node_ids, index, leg_bounds, cache
            )
            if reason is not None:
                analysis.invalid.append((key, reason))
            entries.append((match, fallback))

        # Only entries sharing a team or a fallback date can clash.
        buckets: list[list[int]] = []
        by_team: dict[str, list[int]] = {}
        by_day: dict[date, list[int]] = {}
        for n, (match, fallback) in enumerate(entries):
            for team_id in {match.home_team, match.away_team}:
                by_team.setdefault(team_id, []).append(n)
            by_day.setdefault(fallback.date, []).append(n)
        buckets.extend(by_team.values())
        buckets.extend(by_day.values())
        pairs = {
            (bucket[x], bucket[y])
            for bucket in buckets
            for x in range(len(bucket))
            for y in range(x + 1, len(bucket))
        }
        for i, j in sorted(pairs):
            a, b = entries[i], entries[j]
            reason = self._clash(a, b)
            if reason is not None:
                analysis.collisions.append((a[0].key, b[0].key, reason))

        reserve: dict[date, list[Fallback]] = {}
        for _, fallback in entries:
            if fallback.date in self._reserve_capacity:
                reserve.setdefault(fallback.date, []).append(fallback)
        for day, items in reserve.items():
            if self._reserve_load(items) > self._reserve_capacity[day]:
                keys = sorted(k for k, f in plan.fallbacks.items() if f.date == day)
                analysis.invalid.append((keys[-1], f"reserve date {day} is over capacity"))
        return analysis

    def analyse(self, index: ScheduleIndex) -> ContingencyAnalysis:
        """The plan for `index`, checked; computed once per schedule index."""
        cached = index.contingency
        if cached is not None and cached[0] is self:
            return cached[1]
        exposed = self.exposed(index)
        leg_bounds = self.leg_bounds_of(index)
        analysis = self.check(index, self.plan(index, exposed, leg_bounds), leg_bounds)
        analysis.triggers = {m.key: t for m, t in exposed}
        analysis.exposed = exposed
        index.contingency = (self, analysis)
        return analysis

    def move_cost(self, match: Match, fallback: Fallback | None) -> float:
        """The cost of the move; a match with no fallback costs the most, and so does
        the share of a fallback's outcomes in which its date is lost (#262)."""
        worst = max(KIND_COST.values()) + NO_DATE_DAY_COST * self.policy.max_fallback_days
        if fallback is None:
            return worst
        days = abs((fallback.date - match.date).days)
        cost = KIND_COST[fallback.kind] + self.policy.move_day_cost * days
        return cost + fallback.residual_risk * (worst - cost)


def plan_for(matches: list[Match], constraints: list[Any]) -> ContingencyPlan | None:
    """The contingency plan of `matches` under the planner the constraint list
    carries, None when the season has no contingent commitments."""
    from .scoring.base import ScheduleIndex

    planner = next((p for p in (getattr(c, "planner", None) for c in constraints) if p), None)
    if planner is None:
        return None
    return planner.analyse(ScheduleIndex(matches)).plan


__all__ = [
    "ContingencyAnalysis",
    "ContingencyMove",
    "ContingencyPlan",
    "ContingencyPlanner",
    "Fallback",
    "PlanFootprint",
    "ReasonCache",
    "combined_probability",
    "decision_day",
    "is_one_day",
    "plan_for",
]
