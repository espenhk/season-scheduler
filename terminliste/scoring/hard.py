"""Hard constraints — rules a finished schedule must not break.

Each one counts violations. The count, not the weight, is what makes a schedule
infeasible; `weight` is only used to shape the gradient the annealer follows
while it is still in infeasible territory.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import ClassVar

from ..contingency import ContingencyPlanner
from ..display import competition_name, event_date, fixture_name
from ..model.schema import (
    WEEKDAYS,
    Competition,
    FixedRequirement,
    FullRoundRequirement,
    Match,
)
from ..rounds.commitments import Commitment, CommitmentSet, CommitmentSource
from .base import Constraint, ConstraintResult, EvalContext, Event, ScheduleIndex


@dataclass
class MinRestDays:
    """At least N full days off between any team's matches.

    N counts only the days strictly between two matchdays, so Thursday to
    Sunday is two rest days. Gaps against a European leg belong to
    `EuropeanCommitmentConflict`, which reads its minimum from the European
    competition — that split is what makes a Thu-Sun-Thu week legal on both
    sides without either rule knowing about the other.
    """

    delta_scope: ClassVar[str | None] = "team"
    competitions: list[Competition]
    id: str = "min_rest_days"
    kind: str = "hard"
    weight: float = 1.0
    _minimum_by_team: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        # Strictest applicable minimum, so this stays correct once a team can
        # play in a league and a cup at once.
        for competition in self.competitions:
            for team_id in competition.teams:
                current = self._minimum_by_team.get(team_id)
                if current is None or competition.min_rest_days > current:
                    self._minimum_by_team[team_id] = competition.min_rest_days

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            minimum = self._minimum_by_team.get(team_id)
            if minimum is None:
                continue
            for earlier, later in zip(matches, matches[1:], strict=False):
                rest_days = (later.date - earlier.date).days - 1
                if rest_days >= minimum:
                    continue
                count += 1
                # Deeper shortfalls hurt more, so the annealer fixes a same-day
                # double-booking before a one-day-short gap.
                shortfall = minimum - rest_days
                penalty -= self.weight * shortfall
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight * shortfall,
                            detail=(
                                f"{ctx.world.team_label(team_id)} has {rest_days} rest day(s) "
                                f"between {event_date(ctx, earlier.date)} and "
                                f"{event_date(ctx, later.date)} — needs {minimum}"
                            ),
                            match_keys=(later.key,),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class BlackoutDates:
    """No match on a globally blacked-out date (a single one, or any day
    inside an excluded date range), or at a blacked-out venue."""

    delta_scope: ClassVar[str | None] = "match"
    id: str = "blackout_dates"
    kind: str = "hard"
    weight: float = 1.0

    def _tables(self, ctx: EvalContext):
        """Blackout lookups, built once per season: this rule is scored per
        match during search, so rebuilding them per call would dominate (#11)."""
        cached = self.__dict__.get("_cached")
        if cached is not None and cached[0] is ctx.season:
            return cached[1]
        season = ctx.season
        required_dates = {r.date for r in season.fixed_requirements if r.hard}
        global_blackouts = {
            day: reason
            for day, reason in season.blacked_out_dates.items()
            if day not in required_dates
        }
        venue_blackouts: dict[tuple[str, date], str] = {
            (venue_id, day): reason
            for venue_id, dated in season.venue_blacked_out_dates.items()
            for day, reason in dated.items()
        }
        scoped_by_competition = {
            competition_id: {
                day: reason
                for day, reason in season.scoped_blackout_dates(competition).items()
                if day not in required_dates
            }
            for competition_id, competition in ctx.world.competitions.items()
        }
        tables = (global_blackouts, venue_blackouts, scoped_by_competition)
        self.__dict__["_cached"] = (season, tables)
        return tables

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        season = ctx.season
        global_blackouts, venue_blackouts, scoped_by_competition = self._tables(ctx)

        count = 0
        penalty = 0.0
        events: list[Event] = []

        for match in index.matches:
            reason = global_blackouts.get(match.date)
            if reason is None:
                reason = scoped_by_competition.get(match.competition_id, {}).get(match.date)
            if reason is not None:
                if reason:
                    reason = f"season blackout: {reason}"
            else:
                reason = venue_blackouts.get((match.venue, match.date))
                if reason is not None:
                    reason = f"{ctx.world.venue(match.venue).name} unavailable: {reason}"

            if reason is None:
                competition = ctx.world.competitions.get(match.competition_id)
                window_start = season.start
                window_end = season.end
                if competition is not None:
                    window_start = competition.start or season.start
                    window_end = competition.end or season.end
                if not (window_start <= match.date <= window_end):
                    count += 1
                    penalty -= self.weight
                    if ctx.detail:
                        events.append(
                            Event(
                                delta=-self.weight,
                                detail=(
                                    f"{fixture_name(ctx.world, match)} on "
                                    f"{event_date(ctx, match.date)} falls outside the "
                                    f"{competition_name(ctx.world, match.competition_id)} season "
                                    f"({event_date(ctx, window_start)} to "
                                    f"{event_date(ctx, window_end)})"
                                ),
                                match_keys=(match.key,),
                            )
                        )
                continue

            count += 1
            penalty -= self.weight
            if ctx.detail:
                events.append(
                    Event(
                        delta=-self.weight,
                        detail=(
                            f"{ctx.world.team_label(match.home_team)} v "
                            f"{ctx.world.team_label(match.away_team)} on "
                            f"{event_date(ctx, match.date)} — {reason}"
                        ),
                        match_keys=(match.key,),
                    )
                )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class VenueDoubleBooking:
    """One venue cannot host two matches on the same day.

    Judged on the ground each match is played on, so it binds any two teams,
    of one club or not.
    """

    delta_scope: ClassVar[str | None] = "venue_date"
    id: str = "venue_double_booking"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for (venue_id, day), matches in index.by_venue_date.items():
            if len(matches) < 2:
                continue
            # Three matches at one venue is two clashes, not one.
            clashes = len(matches) - 1
            count += clashes
            penalty -= self.weight * clashes
            if ctx.detail:
                names = ", ".join(
                    f"{ctx.world.team_label(m.home_team)} v {ctx.world.team_label(m.away_team)}"
                    for m in matches
                )
                events.append(
                    Event(
                        delta=-self.weight * clashes,
                        detail=(
                            f"{ctx.world.venue(venue_id).name} hosts {len(matches)} matches on "
                            f"{event_date(ctx, day)}: {names}"
                        ),
                        match_keys=tuple(m.key for m in matches),
                    )
                )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class ClubHomeClash:
    """A club's teams must not both be at home on the same day.

    Only fires when the two matches are at *different* venues — the same-venue
    case is already a `venue_double_booking`, and counting it twice would make
    the score breakdown misleading.
    """

    delta_scope: ClassVar[str | None] = "club"
    id: str = "club_home_clash"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for club in ctx.world.dual_clubs():
            team_ids = [t.id for t in club.teams]
            home_days: dict[date, list[str]] = {}
            for team_id in team_ids:
                for day in index.home_dates_by_team.get(team_id, ()):  # type: ignore[arg-type]
                    home_days.setdefault(day, []).append(team_id)

            for day, teams_at_home in home_days.items():
                if len(teams_at_home) < 2:
                    continue
                found = (index.match_on(t, day, home=True) for t in teams_at_home)
                clash_matches = [m for m in found if m is not None]
                venues = {m.venue for m in clash_matches}
                if len(venues) < len(teams_at_home):
                    continue  # same venue — venue_double_booking owns this one
                clashes = len(teams_at_home) - 1
                count += clashes
                penalty -= self.weight * clashes
                if ctx.detail:
                    labels = " and ".join(ctx.world.team_label(t) for t in teams_at_home)
                    events.append(
                        Event(
                            delta=-self.weight * clashes,
                            detail=(
                                f"{club.name}: {labels} both at home on {event_date(ctx, day)}"
                            ),
                            match_keys=tuple(m.key for m in clash_matches),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class LegOrdering:
    """In a double league, every first meeting precedes every second meeting.

    The round generator guarantees this in round order; this guards the
    calendar, where a stretched round window could let a late first-leg match
    slip past an early second-leg one. A moved match counts in its original
    round, so its date is not compared (#132).
    """

    delta_scope: ClassVar[str | None] = "competition"
    id: str = "leg_ordering"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        by_leg = getattr(index, "by_leg", None)
        if by_leg and not ctx.detail:
            # Search path: the leg partitions never change, so this is C-level max/sum (#11).
            for (competition_id, leg), matches in by_leg.items():
                previous = by_leg.get((competition_id, leg - 1))
                if leg < 2 or not previous:
                    continue
                previous_end = max(m.date for m in previous)
                count += sum(1 for m in matches if m.date <= previous_end)
            return ConstraintResult(self.id, "hard", -self.weight * count, count, events)

        for competition_id, matches in index.by_competition.items():
            last_of_leg: dict[int, date] = {}
            matches = [m for m in matches if not m.moved]
            for match in matches:
                current = last_of_leg.get(match.leg)
                if current is None or match.date > current:
                    last_of_leg[match.leg] = match.date

            for match in matches:
                if match.leg < 2:
                    continue
                previous_end = last_of_leg.get(match.leg - 1)
                # "Precedes" excludes ties: a leg-2 match on the same day the
                # previous leg ends is a violation, not a pass.
                if previous_end is None or match.date > previous_end:
                    continue
                count += 1
                penalty -= self.weight
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight,
                            detail=(
                                f"{fixture_name(ctx.world, match)} (leg {match.leg}) on "
                                f"{event_date(ctx, match.date)} is played before leg "
                                f"{match.leg - 1} of the "
                                f"{competition_name(ctx.world, competition_id)} ends "
                                f"({event_date(ctx, previous_end)})"
                            ),
                            match_keys=(match.key,),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class FixedDateRequirement:
    """A named team must be at home on a named date — May 16 in the shipped
    data, the eve of the national day.

    Built with `kind="soft"` it scores the season's `hard: false` requirements
    instead, each miss costing that requirement's own weight.
    """

    requirements: list[FixedRequirement]
    id: str = "fixed_requirement"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for requirement in self.requirements:
            satisfied = any(
                m.home_team == requirement.home_team and m.competition_id == requirement.competition
                for m in index.by_date.get(requirement.date, ())
            )
            if satisfied:
                continue
            weight = requirement.weight if self.kind == "soft" else self.weight
            count += 1
            penalty -= weight
            if ctx.detail:
                kickoff = f" at {requirement.kickoff_time}" if requirement.kickoff_time else ""
                events.append(
                    Event(
                        delta=-weight,
                        detail=(
                            f"{ctx.world.team_label(requirement.home_team)} is not at home on "
                            f"{event_date(ctx, requirement.date)}{kickoff} — "
                            f"{requirement.reason or 'a fixed requirement'}"
                        ),
                        match_keys=(),
                    )
                )

        return ConstraintResult(self.id, self.kind, penalty, count, events)


@dataclass
class OneMatchPerTeamPerDay:
    """A team plays at most once a day.

    Implied by `min_rest_days` at any minimum of 1 or more, but stated
    separately to survive a competition that sets a very short minimum, and to
    read plainly in the report.
    """

    delta_scope: ClassVar[str | None] = "team"
    id: str = "one_match_per_team_per_day"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            seen: dict[date, int] = {}
            for match in matches:
                seen[match.date] = seen.get(match.date, 0) + 1
            for day, total in seen.items():
                if total < 2:
                    continue
                count += total - 1
                penalty -= self.weight * (total - 1)
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight * (total - 1),
                            detail=(
                                f"{ctx.world.team_label(team_id)} plays {total} matches on "
                                f"{event_date(ctx, day)}"
                            ),
                            match_keys=tuple(m.key for m in matches if m.date == day),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


_CONFLICT_IDS = {"cup": "cup_round_conflict", "uefa": "european_commitment_conflict"}


def clash_table(commitments) -> dict[date, tuple[float, int]]:
    """Day -> (summed rest shortfall, number of commitments clashed with):
    what `CommitmentConflict` would find for a match on that day."""
    table: dict[date, tuple[float, int]] = {}
    for commitment in commitments:
        reach = commitment.min_rest_days
        for offset in range(-reach - 1, reach + 2):
            shortfall = reach - (abs(offset) - 1)
            if shortfall <= 0:
                continue
            day = commitment.date + timedelta(days=offset)
            total, count = table.get(day, (0.0, 0))
            table[day] = (total + shortfall, count + 1)
    return table


@dataclass
class CommitmentConflict:
    """No league match too close to a team's hard commitment (#8).

    One rule for both sources, split into two ids so the report names which
    one a clash came from: `cup_round_conflict` for cup rounds and
    `european_commitment_conflict` for UEFA legs. Cup ties are not `Match`
    objects — real opponents are unknown — and a UEFA leg is one date rather
    than a span, so a normal Thu-Sun-Thu week stays legal.

    Only commitments the season's `contingency_policy` makes hard count;
    `ContingentCommitmentConflict` scores the rest.
    """

    delta_scope: ClassVar[str | None] = "match"
    commitments: CommitmentSet
    source: CommitmentSource
    id: str = ""
    kind: str = "hard"
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.id:
            self.id = _CONFLICT_IDS[self.source]
        self._by_team = {
            team_id: [c for c in self.commitments.hard_for(team_id) if c.source == self.source]
            for team_id in self.commitments.team_ids
        }
        self._clash_by_team = {
            team_id: clash_table(commitments)
            for team_id, commitments in self._by_team.items()
            if commitments
        }

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        if not ctx.detail:
            # Search path: one lookup per match instead of one per commitment (#11).
            for team_id, matches in index.by_team.items():
                table = self._clash_by_team.get(team_id)
                if table is None:
                    continue
                for match in matches:
                    hit = table.get(match.date)
                    if hit is not None:
                        count += hit[1]
                        penalty -= self.weight * hit[0]
            return ConstraintResult(self.id, "hard", penalty, count, events)

        for team_id, match, commitment in self.clashes(index):
            rest_days = abs((match.date - commitment.date).days) - 1
            count += 1
            shortfall = commitment.min_rest_days - rest_days
            penalty -= self.weight * shortfall
            events.append(
                Event(
                    delta=-self.weight * shortfall,
                    detail=(
                        f"{ctx.world.team_label(team_id)} plays "
                        f"{event_date(ctx, match.date)} in "
                        f"{competition_name(ctx.world, match.competition_id)}, {rest_days} "
                        f"rest day(s) from {commitment.label} on "
                        f"{event_date(ctx, commitment.date)} — needs "
                        f"{commitment.min_rest_days}"
                    ),
                    match_keys=(match.key,),
                )
            )

        return ConstraintResult(self.id, "hard", penalty, count, events)

    def clashes(self, index: ScheduleIndex) -> Iterator[tuple[str, Match, Commitment]]:
        """Every (team, match, commitment) closer than the commitment allows."""
        for team_id, commitments in self._by_team.items():
            for match in index.by_team.get(team_id, ()):
                for commitment in commitments:
                    if abs((match.date - commitment.date).days) - 1 < commitment.min_rest_days:
                        yield team_id, match, commitment


@dataclass
class ReserveDateUnused:
    """No league fixture on a reserve date: those are kept for fallbacks (#9).
    A moved match may use one, which is what they are held for (#133)."""

    id: str = "reserve_date_unused"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        events: list[Event] = []
        for day in sorted(ctx.season.reserve_date_set):
            for match in index.by_date.get(day, ()):
                if match.moved:
                    continue
                count += 1
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight,
                            detail=(
                                f"{fixture_name(ctx.world, match)} is on "
                                f"{event_date(ctx, day)}, a reserve date"
                            ),
                            match_keys=(match.key,),
                        )
                    )
        return ConstraintResult(self.id, "hard", 0.0 - self.weight * count, count, events)


def _named(ctx: EvalContext, by_key: dict[str, Match], key: str) -> str:
    match = by_key.get(key)
    return fixture_name(ctx.world, match) if match else "a match no longer scheduled"


@dataclass
class ContingencyCoverage:
    """Every match a possible later cup or UEFA round could displace has a
    fallback that is valid once that round is reached (#9).

    Valid means rest, one match per day, venue and global blackouts, venue
    booking, club home clashes and leg order all hold on the fallback date,
    counting the commitments that come along with the trigger, and neither team
    being sure to play around it in one branch or another (#262).
    """

    delta_scope: ClassVar[str | None] = "contingency"
    planner: ContingencyPlanner
    id: str = "contingency_coverage"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        analysis = self.planner.analyse(index)
        by_key = {m.key: m for m in index.matches} if ctx.detail else {}
        events: list[Event] = []
        count = len(analysis.plan.uncovered) + len(analysis.invalid)
        if ctx.detail:
            for key in analysis.plan.uncovered:
                match = by_key[key]
                events.append(
                    Event(
                        delta=-self.weight,
                        detail=(
                            f"{fixture_name(ctx.world, match)} on "
                            f"{self.planner.day_text(match.date)} has no date to move to if "
                            f"{self.planner.trigger_phrase(analysis.triggers[key])}"
                        ),
                        match_keys=(key,),
                    )
                )
            for key, reason in analysis.invalid:
                events.append(
                    Event(
                        delta=-self.weight,
                        detail=(
                            f"the fallback date for {_named(ctx, by_key, key)} "
                            f"is not valid: {reason}"
                        ),
                        match_keys=(key,),
                    )
                )
        return ConstraintResult(self.id, "hard", 0.0 - self.weight * count, count, events)


@dataclass
class ContingencyCollision:
    """Two fallbacks may share a team, venue or club date only when their
    triggers can never both fire, e.g. one team's Europa League play-off and
    Conference League play-off. Independent teams' wins can (#9)."""

    delta_scope: ClassVar[str | None] = "contingency"
    planner: ContingencyPlanner
    id: str = "contingency_collision"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        collisions = self.planner.analyse(index).collisions
        by_key = {m.key: m for m in index.matches} if ctx.detail else {}
        events = [
            Event(
                delta=-self.weight,
                detail=(
                    f"the fallback dates for {_named(ctx, by_key, a)} and "
                    f"{_named(ctx, by_key, b)} clash: {reason}"
                ),
                match_keys=(a, b),
            )
            for a, b, reason in collisions
            if ctx.detail
        ]
        return ConstraintResult(
            self.id, "hard", 0.0 - self.weight * len(collisions), len(collisions), events
        )


@dataclass
class FinalRoundSameSlot:
    """Every league's final round lands on one date, at one kickoff time, so
    no team gains an edge from kicking off after its rivals have finished.

    Checks the outcome only; `solvers/greedy.py::resolve_round_pins` and
    `rounds/kickoff.py` are what make it achievable.
    """

    delta_scope: ClassVar[str | None] = "round"
    competitions: list[Competition]
    id: str = "final_round_same_slot"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for competition in self.competitions:
            if competition.format != "league":
                continue
            final_round = competition.rounds - 1
            matches = [
                m
                for m in index.by_competition.get(competition.id, ())
                if m.round_index == final_round
            ]
            if len(matches) < 2:
                continue
            dates = {m.date for m in matches}
            kickoffs = {m.kickoff_time for m in matches}
            if len(dates) <= 1 and len(kickoffs) <= 1:
                continue
            offenders = max(len(dates) - 1, 0) + max(len(kickoffs) - 1, 0)
            count += offenders
            penalty -= self.weight * offenders
            if ctx.detail:
                events.append(
                    Event(
                        delta=-self.weight * offenders,
                        detail=(
                            f"{competition.name}: final round spread across {len(dates)} "
                            f"date(s) and {len(kickoffs)} kickoff time(s)"
                        ),
                        match_keys=tuple(m.key for m in matches),
                    )
                )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class MainDayLayout:
    """A round's matches on the league's preferred weekday kick off in the shape
    of `RoundLayout.main_day_fault` (#249).

    The final round keeps its shared kickoff, a match a requirement gives a
    kickoff keeps that, and a moved match is outside the shape, the day it left
    being excused what that match would have given it. A day is not
    judged when any of its matches lacks a kickoff, as a published list may, or
    is `frozen`: already announced in a re-plan.
    """

    delta_scope: ClassVar[str | None] = "kickoff"
    competitions: list[Competition]
    requirements: list[FixedRequirement] = field(default_factory=list)
    frozen: frozenset[str] = frozenset()
    id: str = "main_day_layout"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []
        own_kickoff = {
            (r.competition, r.home_team, r.date)
            for r in self.requirements
            if r.kickoff_time is not None
        }

        for competition in self.competitions:
            layout = competition.round_layout
            if layout is None:
                continue
            preferred = WEEKDAYS.index(competition.preferred_weekday)
            days: dict[tuple[int, date], list[Match]] = {}
            moved: dict[int, int] = {}
            for m in index.by_competition.get(competition.id, ()):
                if m.moved:
                    moved[m.round_index] = moved.get(m.round_index, 0) + 1
                elif (
                    m.round_index != competition.rounds - 1
                    and m.date.weekday() == preferred
                    and (competition.id, m.home_team, m.date) not in own_kickoff
                ):
                    days.setdefault((m.round_index, m.date), []).append(m)

            for (round_index, day), matches in sorted(days.items()):
                if any(m.kickoff_time is None or m.key in self.frozen for m in matches):
                    continue
                fault = layout.main_day_fault(
                    [m.kickoff_time or "" for m in matches], moved.get(round_index, 0)
                )
                if fault is None:
                    continue
                count += 1
                penalty -= self.weight
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight,
                            detail=(
                                f"{competition.name} round {round_index + 1} on "
                                f"{event_date(ctx, day)}: {fault}"
                            ),
                            match_keys=tuple(m.key for m in matches),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class FullRoundOnDate:
    """Every team in a competition has a match on a named date — May 16 in
    Eliteserien is a full round, not just the marquee fixtures
    `FixedDateRequirement` pins."""

    requirements: list[FullRoundRequirement]
    id: str = "full_round_on_date"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for requirement in self.requirements:
            competition = ctx.world.competition(requirement.competition)
            playing: set[str] = set()
            for match in index.by_date.get(requirement.date, ()):
                if match.competition_id != requirement.competition:
                    continue
                playing.add(match.home_team)
                playing.add(match.away_team)
            missing = [t for t in competition.teams if t not in playing]
            if not missing:
                continue
            count += len(missing)
            penalty -= self.weight * len(missing)
            if ctx.detail:
                names = ", ".join(ctx.world.team_label(t) for t in missing)
                events.append(
                    Event(
                        delta=-self.weight * len(missing),
                        detail=(
                            f"{competition.name}: {len(missing)} team(s) without a match on "
                            f"{event_date(ctx, requirement.date)} — {names}"
                        ),
                        match_keys=(),
                    )
                )

        return ConstraintResult(self.id, "hard", penalty, count, events)


def _day_after(day: date) -> date:
    return day + timedelta(days=1)


@dataclass
class FixedRoundDates:
    """Every match of a round fixed from outside (TV) is played on its date."""

    delta_scope: ClassVar[str | None] = "round"
    competitions: list[Competition]
    id: str = "fixed_round_dates"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for competition in self.competitions:
            for fixed in competition.fixed_round_dates:
                matches = [
                    m
                    for m in index.by_competition.get(competition.id, ())
                    if m.round_index == fixed.round - 1
                ]
                off = [m for m in matches if m.date != fixed.date]
                if not off:
                    continue
                count += len(off)
                penalty -= self.weight * len(off)
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight * len(off),
                            detail=(
                                f"{competition.name}: round {fixed.round} is fixed on "
                                f"{event_date(ctx, fixed.date)}, but {len(off)} match(es) "
                                f"are elsewhere"
                            ),
                            match_keys=tuple(m.key for m in off),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


@dataclass
class RoundDayQuota:
    """No weekday hosts more matches of one round than the league's
    `day_quota` allows. Rounds played on one date are exempt."""

    delta_scope: ClassVar[str | None] = "round"
    competitions: list[Competition]
    id: str = "round_day_quota"
    kind: str = "hard"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        count = 0
        penalty = 0.0
        events: list[Event] = []

        for competition in self.competitions:
            if not competition.day_quota:
                continue
            per_day: dict[tuple[int, str], list] = {}
            for match in index.by_competition.get(competition.id, ()):
                weekday = WEEKDAYS[match.date.weekday()]
                if (
                    weekday in competition.day_quota
                    and match.round_index not in competition.day_quota_exempt_rounds
                ):
                    per_day.setdefault((match.round_index, weekday), []).append(match)
            for (round_index, weekday), matches in sorted(per_day.items()):
                excess = len(matches) - competition.day_quota[weekday]
                if excess <= 0:
                    continue
                count += excess
                penalty -= self.weight * excess
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-self.weight * excess,
                            detail=(
                                f"{competition.name}: round {round_index + 1} has "
                                f"{len(matches)} matches on {weekday}, quota "
                                f"{competition.day_quota[weekday]}"
                            ),
                            match_keys=tuple(m.key for m in matches),
                        )
                    )

        return ConstraintResult(self.id, "hard", penalty, count, events)


__all__: list[str] = [
    "BlackoutDates",
    "ClubHomeClash",
    "Constraint",
    "CommitmentConflict",
    "ContingencyCollision",
    "ContingencyCoverage",
    "FinalRoundSameSlot",
    "FixedDateRequirement",
    "FixedRoundDates",
    "FullRoundOnDate",
    "LegOrdering",
    "MainDayLayout",
    "MinRestDays",
    "OneMatchPerTeamPerDay",
    "ReserveDateUnused",
    "RoundDayQuota",
    "VenueDoubleBooking",
]
