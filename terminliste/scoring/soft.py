"""Soft constraints — preferences that shape a schedule rather than gate it.

Signed by convention: rules that reward good structure return positive totals,
rules that discourage bad structure return negative ones. The report reads the
same list from both ends to build "biggest upsides" and "biggest problems".

Weights come from the competition YAML, so tuning the character of a season —
more Sundays, or more back-to-back home weekends — is a data edit.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import ClassVar

from ..contingency import ContingencyPlanner, is_one_day
from ..model.schema import (
    WEEKDAYS,
    Competition,
    HigherRiskPairing,
    Match,
    RivalryFixture,
    minutes,
)
from ..rounds.commitments import TwoLeggedTie
from .base import ConstraintResult, EvalContext, Event, ScheduleIndex

# Per unit of probability-weighted move cost; also prices CP-SAT's steering
# away from days near a commitment a team only maybe reaches (#9).
EXPECTED_DISRUPTION_WEIGHT = 3.0


def _off_and_main(
    matches: list[Match], competition: Competition
) -> dict[int, tuple[list[Match], list[Match]]]:
    """Per round, its (off-day matches, main-day matches), moved matches and the
    one-date final round aside."""
    layout = competition.round_layout
    rounds: dict[int, tuple[list[Match], list[Match]]] = {}
    if layout is None:
        return rounds
    preferred = WEEKDAYS.index(competition.preferred_weekday)
    off_days = {WEEKDAYS.index(d) for d in layout.off_days}
    for m in matches:
        if m.moved or m.round_index == competition.rounds - 1:
            continue
        off, main = rounds.setdefault(m.round_index, ([], []))
        weekday = m.date.weekday()
        if weekday == preferred:
            main.append(m)
        elif weekday in off_days:
            off.append(m)
    return rounds


@dataclass
class PreferredWeekday:
    """Reward matches landing on the league's preferred day.

    A reward rather than a penalty for missing, so a competition with no strong
    preference just earns fewer points instead of being punished. With a
    `round_layout`, a round with matches on the preferred day earns the same for
    up to `off_day_matches` on its off days (#249).
    """

    delta_scope: ClassVar[str | None] = "round"
    competitions: list[Competition]
    id: str = "preferred_weekday"
    kind: str = "soft"
    weight: float = 1.0
    # Leagues whose rounds are unknown: no off-day match is free for them.
    unshaped_competitions: frozenset[str] = frozenset()
    _by_competition: dict[str, tuple[Competition, int, float]] = field(
        default_factory=dict, init=False
    )

    def __post_init__(self) -> None:
        for competition in self.competitions:
            weight = competition.weights.get("preferred_weekday", self.weight)
            self._by_competition[competition.id] = (
                competition,
                WEEKDAYS.index(competition.preferred_weekday),
                weight,
            )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        opportunities = 0
        events: list[Event] = []

        for competition_id, matches in index.by_competition.items():
            config = self._by_competition.get(competition_id)
            if config is None:
                continue
            competition, weekday_index, weight = config
            on_day_matches = [m for m in matches if m.date.weekday() == weekday_index]
            on_day = len(on_day_matches)
            free: list[Match] = []
            if competition.round_layout and competition_id not in self.unshaped_competitions:
                allowed = competition.round_layout.off_day_matches
                for off, main in _off_and_main(matches, competition).values():
                    if main:
                        free += sorted(off, key=lambda m: (m.date, m.home_team))[:allowed]
            rewarded = on_day + len(free)
            total += weight * rewarded
            count += rewarded
            opportunities += len(matches)
            if ctx.detail and matches:
                share = 100.0 * on_day / len(matches)
                detail = (
                    f"{competition.name}: {on_day}/{len(matches)} matches "
                    f"({share:.0f}%) on {competition.preferred_weekday.capitalize()}"
                )
                if free:
                    detail += f", and {len(free)} on an off day that cost nothing"
                events.append(
                    Event(
                        delta=weight * rewarded,
                        detail=detail,
                        # Only the rewarded matches; the report badges the rest.
                        match_keys=tuple(m.key for m in [*on_day_matches, *free]),
                    )
                )

        return ConstraintResult(
            self.id, "soft", total, count, events, achieved=count, opportunities=opportunities
        )


@dataclass
class OffDayLayout:
    """A small bonus for a round with its configured off-day matches: exactly
    `off_day_matches` of them, spread over the off days, the rest of the round
    on the preferred weekday (#249)."""

    delta_scope: ClassVar[str | None] = "round"
    competitions: list[Competition]
    id: str = "off_day_layout"
    kind: str = "soft"
    weight: float = 4.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        opportunities = 0
        events: list[Event] = []

        for competition in self.competitions:
            layout = competition.round_layout
            if layout is None or not layout.off_days or not layout.off_day_matches:
                continue
            weight = competition.weights.get("off_day_layout", self.weight)
            matches = index.by_competition.get(competition.id, [])
            in_round: dict[int, int] = {}
            for m in matches:
                if not m.moved:
                    in_round[m.round_index] = in_round.get(m.round_index, 0) + 1
            spread = min(len(layout.off_days), layout.off_day_matches)
            for round_index, (off, main) in sorted(_off_and_main(matches, competition).items()):
                opportunities += 1
                if (
                    len(off) != layout.off_day_matches
                    or len({m.date.weekday() for m in off}) < spread
                    or not main
                    or len(off) + len(main) != in_round[round_index]
                ):
                    continue
                total += weight
                count += 1
                if ctx.detail:
                    days = " and ".join(sorted({f"{m.date:%A}" for m in off}))
                    events.append(
                        Event(
                            delta=weight,
                            detail=(
                                f"{competition.name} round {round_index + 1}: "
                                f"{len(off)} matches on {days}"
                            ),
                            match_keys=tuple(m.key for m in off),
                        )
                    )

        return ConstraintResult(
            self.id, "soft", total, count, events, achieved=count, opportunities=opportunities
        )


@dataclass
class ConsecutiveHomeDays:
    """Reward a club's two teams playing at home on back-to-back days.

    The headline win of scheduling the leagues together: one trip into town
    buys a supporter two matches, and the club runs one match weekend.
    """

    delta_scope: ClassVar[str | None] = "club"
    competitions: list[Competition]
    id: str = "consecutive_home_days"
    kind: str = "soft"
    weight: float = 25.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(
            self.competitions, "consecutive_home_days", self.weight
        )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []
        # Home matches in a back-to-back pair, as (team, date), against every
        # home match the dual clubs' teams have.
        paired_home: set[tuple[str, date]] = set()
        opportunities = 0

        for club in ctx.world.dual_clubs():
            for first, second in _team_pairs(club):
                first_days = index.home_dates_by_team.get(first, set())
                second_days = index.home_dates_by_team.get(second, set())
                if not first_days or not second_days:
                    continue
                # Only a club with both teams playing could have paired them (#268).
                opportunities += len(first_days) + len(second_days)
                weight = max(
                    self._weight_by_team.get(first, self.weight),
                    self._weight_by_team.get(second, self.weight),
                )
                # Both orders count — either team may take the Saturday — and
                # each adjacency is still visited once, since `day` ranges only
                # over the first team's home dates.
                for day in sorted(first_days):
                    for earlier, later, other_day in (
                        (first, second, day + _ONE_DAY),
                        (second, first, day - _ONE_DAY),
                    ):
                        if other_day not in second_days:
                            continue
                        total += weight
                        count += 1
                        first_day = min(day, other_day)
                        paired_home.add((earlier, first_day))
                        paired_home.add((later, first_day + _ONE_DAY))
                        if ctx.detail:
                            pair = (
                                index.match_on(earlier, first_day, home=True),
                                index.match_on(later, first_day + _ONE_DAY, home=True),
                            )
                            events.append(
                                Event(
                                    delta=weight,
                                    detail=(
                                        f"{club.name}: {ctx.world.team_label(earlier)} home "
                                        f"{first_day}, {ctx.world.team_label(later)} home "
                                        f"{first_day + _ONE_DAY}"
                                    ),
                                    match_keys=tuple(m.key for m in pair if m is not None),
                                    team_ids=(earlier, later),
                                )
                            )

        return ConstraintResult(
            self.id,
            "soft",
            total,
            count,
            events,
            achieved=len(paired_home),
            opportunities=opportunities,
        )


@dataclass
class ConsecutiveAwayDays:
    """Reward back-to-back away days when the two venues are close enough.

    Scaled by how easy the hop is, by road or air; anything past the limit
    earns nothing.
    """

    delta_scope: ClassVar[str | None] = "club"
    competitions: list[Competition]
    id: str = "consecutive_away_days"
    kind: str = "soft"
    weight: float = 15.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(
            self.competitions, "consecutive_away_days", self.weight
        )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []
        max_hours = ctx.away_pairing_max_hours

        away_venue = index.away_venue_by_team_date

        for club in ctx.world.dual_clubs():
            for first, second in _team_pairs(club):
                first_days = index.away_dates_by_team.get(first, set())
                second_days = index.away_dates_by_team.get(second, set())
                if not first_days or not second_days:
                    continue
                weight = max(
                    self._weight_by_team.get(first, self.weight),
                    self._weight_by_team.get(second, self.weight),
                )
                for day in sorted(first_days):
                    for earlier, later, other_day in (
                        (first, second, day + _ONE_DAY),
                        (second, first, day - _ONE_DAY),
                    ):
                        if other_day not in second_days:
                            continue
                        first_day = min(day, other_day)
                        venue_a = away_venue.get((earlier, first_day))
                        venue_b = away_venue.get((later, first_day + _ONE_DAY))
                        if venue_a is None or venue_b is None:
                            continue
                        hours = ctx.travel.hours(venue_a, venue_b)  # type: ignore[attr-defined]
                        if not math.isfinite(hours) or hours > max_hours:
                            continue
                        # Linear falloff to nothing at the limit.
                        factor = 1.0 - (hours / max_hours)
                        total += weight * factor
                        count += 1
                        if ctx.detail:
                            events.append(
                                Event(
                                    delta=weight * factor,
                                    detail=(
                                        f"{club.name}: {ctx.world.team_label(earlier)} away at "
                                        f"{ctx.world.venue(venue_a).name} {first_day}, "
                                        f"{ctx.world.team_label(later)} away at "
                                        f"{ctx.world.venue(venue_b).name} "
                                        f"{first_day + _ONE_DAY} ({hours:.1f}h apart)"
                                    ),
                                    match_keys=tuple(
                                        m.key
                                        for m in (
                                            index.match_on(earlier, first_day, home=False),
                                            index.match_on(later, first_day + _ONE_DAY, home=False),
                                        )
                                        if m is not None
                                    ),
                                    team_ids=(earlier, later),
                                )
                            )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class HomeBetweenEuropeanLegs:
    """Reward a home league match between the legs of a European qualifying
    tie, so the team travels abroad only once in the two weeks (#188).

    The weight is scaled by the chance the tie is played; alternative ties are
    mutually exclusive, so their rewards add up to the expected value.
    """

    delta_scope: ClassVar[str | None] = "team"
    competitions: list[Competition]
    ties: list[TwoLeggedTie]
    id: str = "home_between_european_legs"
    kind: str = "soft"
    weight: float = 10.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)
    _ties_by_team: dict[str, list[TwoLeggedTie]] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(
            self.competitions, "home_between_european_legs", self.weight
        )
        for tie in self.ties:
            self._ties_by_team.setdefault(tie.team_id, []).append(tie)

    def reward(self, tie: TwoLeggedTie) -> float:
        """What one home match between the legs of `tie` earns."""
        return self._weight_by_team.get(tie.team_id, self.weight) * tie.probability

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        opportunities = 0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            for tie in self._ties_by_team.get(team_id, ()):
                for match in tie.matches_between(matches):
                    opportunities += 1
                    if match.home_team != team_id:
                        continue
                    delta = self.reward(tie)
                    total += delta
                    count += 1
                    if ctx.detail:
                        events.append(
                            Event(
                                delta=delta,
                                detail=(
                                    f"{ctx.world.team_label(team_id)} at home on {match.date}, "
                                    f"between the legs of {tie.name} "
                                    f"(p={tie.probability:.2f})"
                                ),
                                match_keys=(match.key,),
                                team_ids=(team_id,),
                            )
                        )

        return ConstraintResult(
            self.id, "soft", total, count, events, achieved=count, opportunities=opportunities
        )


@dataclass
class HomeAwayBreaks:
    """Penalise runs of three or more consecutive home or away matches — the
    classic measure of schedule quality in the round-robin literature."""

    delta_scope: ClassVar[str | None] = "team"
    delta_order_only: ClassVar[bool] = True
    competitions: list[Competition]
    id: str = "home_away_breaks"
    kind: str = "soft"
    weight: float = 8.0
    max_run: int = 2
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(self.competitions, "home_away_breaks", self.weight)

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            weight = self._weight_by_team.get(team_id)
            if weight is None:
                continue
            run: list[Match] = []
            run_is_home: bool | None = None

            for match in matches:
                is_home = match.home_team == team_id
                if is_home == run_is_home:
                    run.append(match)
                else:
                    total, count = self._close_run(
                        run, run_is_home, weight, team_id, ctx, events, total, count
                    )
                    run_is_home, run = is_home, [match]

            total, count = self._close_run(
                run, run_is_home, weight, team_id, ctx, events, total, count
            )

        return ConstraintResult(self.id, "soft", total, count, events)

    def _close_run(
        self,
        run: list[Match],
        run_is_home: bool | None,
        weight: float,
        team_id: str,
        ctx: EvalContext,
        events: list[Event],
        total: float,
        count: int,
    ) -> tuple[float, int]:
        run_length = len(run)
        if run_is_home is None or run_length <= self.max_run:
            return total, count
        excess = run_length - self.max_run
        total -= weight * excess
        count += 1
        if ctx.detail:
            where = "home" if run_is_home else "away"
            events.append(
                Event(
                    delta=-weight * excess,
                    detail=(
                        f"{ctx.world.team_label(team_id)} plays {run_length} consecutive "
                        f"{where} matches from {run[0].date}"
                    ),
                    # The matches extending the run past what is tolerated.
                    match_keys=tuple(m.key for m in run[self.max_run :]),
                    team_ids=(team_id,),
                )
            )
        return total, count


@dataclass
class HomeAwayBalance:
    """Penalise a home/away split that drifts within either half of the season.

    A double league ends level by construction, so the only thing worth
    measuring is whether a team got there smoothly or played fifteen home
    matches and then fifteen away. Looks only at within-half drift, never the
    season-end total, so an odd `rounds_per_pairing` needs no special case.
    """

    delta_scope: ClassVar[str | None] = "team"
    delta_order_only: ClassVar[bool] = True
    competitions: list[Competition]
    id: str = "home_away_balance"
    kind: str = "soft"
    weight: float = 6.0
    tolerance: int = 2
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(self.competitions, "home_away_balance", self.weight)

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        balanced = 0
        opportunities = 0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            weight = self._weight_by_team.get(team_id)
            if weight is None or not matches:
                continue
            midpoint = len(matches) // 2
            for label, half in (("first", matches[:midpoint]), ("second", matches[midpoint:])):
                if not half:
                    continue
                opportunities += 1
                home = sum(1 for m in half if m.home_team == team_id)
                drift = abs(home - (len(half) - home))
                if drift <= self.tolerance:
                    balanced += 1
                    continue
                excess = drift - self.tolerance
                total -= weight * excess
                count += 1
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-weight * excess,
                            detail=(
                                f"{ctx.world.team_label(team_id)} plays {home} home and "
                                f"{len(half) - home} away in the {label} half"
                            ),
                            # Half-season drift has no culprit fixture, so it stays unpinned.
                            team_ids=(team_id,),
                        )
                    )

        return ConstraintResult(
            self.id, "soft", total, count, events, achieved=balanced, opportunities=opportunities
        )


@dataclass
class SeasonStartFinish:
    """Penalise a team opening the season with two home or two away matches, or
    opening and closing it on the same side (#189)."""

    delta_scope: ClassVar[str | None] = "team"
    delta_order_only: ClassVar[bool] = True
    competitions: list[Competition]
    # Teams the season file excuses, e.g. for pitch work.
    exempt: frozenset[str] = frozenset()
    id: str = "season_start_finish"
    kind: str = "soft"
    weight: float = 8.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(
            self.competitions, "season_start_finish", self.weight
        )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        opportunities = 0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            weight = self._weight_by_team.get(team_id)
            if weight is None or team_id in self.exempt or len(matches) < 2:
                continue
            first = matches[0]
            ends = [(matches[1], "opens the season with two {} matches")]
            # With two matches the finish is the same pair as the start.
            if len(matches) > 2:
                ends.append((matches[-1], "opens and closes the season {}"))
            for other, what in ends:
                opportunities += 1
                is_home = first.home_team == team_id
                if (other.home_team == team_id) != is_home:
                    continue
                total -= weight
                count += 1
                if ctx.detail:
                    where = "home" if is_home else "away"
                    events.append(
                        Event(
                            delta=-weight,
                            detail=f"{ctx.world.team_label(team_id)} {what.format(where)}",
                            match_keys=(other.key,),
                            team_ids=(team_id,),
                        )
                    )

        return ConstraintResult(
            self.id,
            "soft",
            total,
            count,
            events,
            achieved=opportunities - count,
            opportunities=opportunities,
        )


def round_day(matches: Sequence[Match]) -> date | None:
    """The day a round is played: the middle one of its matches still in their
    slot, or None when every match has been moved."""
    days = sorted(m.date for m in matches if not m.moved)
    return days[(len(days) - 1) // 2] if days else None


def calendar_order(days: Mapping[int, date | None]) -> tuple[int, ...]:
    """Round indexes in the order they are played. A round with no day of its own
    stays behind the round numbered before it."""
    placed: dict[int, date] = {}
    latest = date.min
    for round_index in sorted(days):
        latest = days[round_index] or latest
        placed[round_index] = latest
    return tuple(sorted(placed, key=lambda r: (placed[r], r)))


@dataclass
class RematchGap:
    """The distance between a pair's meetings, in rounds as scheduled (#190).
    Penalises each round short of the competition's minimum and rewards distance
    above it.

    A round's number names its pairings, not its place in the calendar, so the
    distance is read off the calendar order. A moved match keeps the place of the
    round it belongs to.

    The reward saturates at one leg's length: with legs kept apart the mean gap is
    fixed, so only a capped reward prefers one schedule over another.
    """

    delta_scope: ClassVar[str | None] = "calendar"
    competitions: list[Competition]
    id: str = "rematch_gap"
    kind: str = "soft"
    # Per round short of the minimum.
    weight: float = 8.0
    # The most one pair of meetings can earn.
    reward_weight: float = 1.0
    _by_competition: dict[str, Competition] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._by_competition = {c.id: c for c in self.competitions}

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        opportunities = 0
        events: list[Event] = []
        rewards: dict[str, float] = {}

        for competition_id, matches in index.by_competition.items():
            competition = self._by_competition.get(competition_id)
            if competition is None:
                continue
            by_round: dict[int, list[Match]] = {}
            pairs: dict[tuple[str, ...], list[Match]] = {}
            for match in matches:
                by_round.setdefault(match.round_index, []).append(match)
                pairs.setdefault(tuple(sorted((match.home_team, match.away_team))), []).append(
                    match
                )
            order = calendar_order({r: round_day(ms) for r, ms in by_round.items()})
            # The round numbers present, dealt out in playing order, so a schedule
            # holding only some rounds keeps the holes between them.
            position = dict(zip(order, sorted(by_round), strict=True))

            minimum = competition.min_rematch_gap_rounds
            penalty = competition.weights.get("rematch_gap", self.weight)
            reward = competition.weights.get("rematch_gap_reward", self.reward_weight)
            span = competition.rounds // competition.rounds_per_pairing - minimum
            for (team_id, other), meetings in pairs.items():
                meetings = sorted(meetings, key=lambda m: position[m.round_index])
                for first, second in zip(meetings, meetings[1:], strict=False):
                    opportunities += 1
                    gap = position[second.round_index] - position[first.round_index]
                    if gap >= minimum:
                        if span > 0:
                            earned = reward * min(gap - minimum, span) / span
                            total += earned
                            rewards[competition_id] = rewards.get(competition_id, 0.0) + earned
                        continue
                    short = penalty * (minimum - gap)
                    total -= short
                    count += 1
                    if ctx.detail:
                        events.append(
                            Event(
                                delta=-short,
                                detail=(
                                    f"{ctx.world.team_label(team_id)} and "
                                    f"{ctx.world.team_label(other)} meet again after {gap} "
                                    f"round(s), under the minimum of {minimum}"
                                ),
                                match_keys=(second.key,),
                                team_ids=(team_id, other),
                            )
                        )

        if ctx.detail:
            # One line per league: an event per pair would swamp the report.
            events.extend(
                Event(
                    delta=earned,
                    detail=f"{self._by_competition[cid].name}: distance between meetings",
                )
                for cid, earned in sorted(rewards.items())
                if earned
            )

        return ConstraintResult(
            self.id,
            "soft",
            total,
            count,
            events,
            achieved=opportunities - count,
            opportunities=opportunities,
        )


@dataclass
class RestComfort:
    """Penalise rest counts that clear the hard minimum but are still short —
    what pushes the solver towards a humane calendar once feasibility is
    settled."""

    delta_scope: ClassVar[str | None] = "team"
    competitions: list[Competition]
    id: str = "rest_comfort"
    kind: str = "soft"
    weight: float = 3.0
    _config_by_team: dict[str, tuple[int, int, float]] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        for competition in self.competitions:
            weight = competition.weights.get("rest_comfort", self.weight)
            for team_id in competition.teams:
                self._config_by_team[team_id] = (
                    competition.min_rest_days,
                    competition.comfortable_rest_days,
                    weight,
                )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        comfortable_gaps = 0
        opportunities = 0
        events: list[Event] = []

        for team_id, matches in index.by_team.items():
            config = self._config_by_team.get(team_id)
            if config is None:
                continue
            minimum, comfortable, weight = config
            for earlier, later in zip(matches, matches[1:], strict=False):
                rest_days = (later.date - earlier.date).days - 1
                opportunities += 1
                if rest_days >= comfortable:
                    comfortable_gaps += 1
                # Below the minimum is min_rest_days' business, not ours.
                if rest_days < minimum or rest_days >= comfortable:
                    continue
                shortfall = comfortable - rest_days
                total -= weight * shortfall
                count += 1
                if ctx.detail:
                    events.append(
                        Event(
                            delta=-weight * shortfall,
                            detail=(
                                f"{ctx.world.team_label(team_id)} gets {rest_days} days' rest "
                                f"before {later.date} (comfortable is {comfortable})"
                            ),
                            match_keys=(later.key,),
                            team_ids=(team_id,),
                        )
                    )

        return ConstraintResult(
            self.id,
            "soft",
            total,
            count,
            events,
            achieved=comfortable_gaps,
            opportunities=opportunities,
        )


@dataclass
class SoftVenuePreference:
    """Penalise matches on dates that are legal but discouraged."""

    delta_scope: ClassVar[str | None] = "match"
    competitions: list[Competition]
    id: str = "soft_venue_preference"
    kind: str = "soft"
    weight: float = 5.0
    _weight_by_competition: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        for competition in self.competitions:
            self._weight_by_competition[competition.id] = competition.weights.get(
                "soft_venue_preference", self.weight
            )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        if not (ctx.season.discouraged_dates or ctx.season.discouraged_ranges):
            return ConstraintResult(self.id, "soft", 0.0, 0, [])

        total = 0.0
        count = 0
        events: list[Event] = []

        for match in index.matches:
            competition = ctx.world.competitions.get(match.competition_id)
            reason = ctx.season.discouraged_dates_for(competition).get(match.date)
            if reason is None:
                continue
            weight = self._weight_by_competition.get(match.competition_id, self.weight)
            total -= weight
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=-weight,
                        detail=(
                            f"{ctx.world.team_label(match.home_team)} v "
                            f"{ctx.world.team_label(match.away_team)} on {match.date} — {reason}"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class HigherRiskMatchDay:
    """Penalise a configured higher-risk fixture on a weekday it should avoid (#246)."""

    delta_scope: ClassVar[str | None] = "match"
    pairings: list[HigherRiskPairing]
    competitions: list[Competition]
    id: str = "higher_risk_match_day"
    kind: str = "soft"
    weight: float = 10.0
    _avoided: dict[tuple[str, str], HigherRiskPairing] = field(default_factory=dict, init=False)
    _weight_by_competition: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        for pairing in self.pairings:
            for sides in pairing.orientations:
                self._avoided[sides] = pairing
        for competition in self.competitions:
            self._weight_by_competition[competition.id] = competition.weights.get(
                "higher_risk_match_day", self.weight
            )

    def avoided(self, home_team: str, away_team: str, day: date) -> HigherRiskPairing | None:
        """The pairing this match on `day` goes against, if any."""
        pairing = self._avoided.get((home_team, away_team))
        if pairing is None or WEEKDAYS[day.weekday()] not in pairing.avoid_weekdays:
            return None
        return pairing

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for match in index.matches:
            pairing = self.avoided(match.home_team, match.away_team, match.date)
            if pairing is None:
                continue
            weight = self._weight_by_competition.get(match.competition_id, self.weight)
            total -= weight
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=-weight,
                        detail=(
                            f"{ctx.world.team_label(match.home_team)} v "
                            f"{ctx.world.team_label(match.away_team)} on "
                            f"{WEEKDAYS[match.date.weekday()].capitalize()} {match.date} — "
                            f"{pairing.reason}"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class GrassAwayRoundOne:
    """Reward a grass-pitch club playing away in round 1 — natural turf often
    isn't match-ready by the first weekend of the season."""

    delta_scope: ClassVar[str | None] = "match"
    competitions: list[Competition]
    id: str = "grass_away_round_one"
    kind: str = "soft"
    weight: float = 4.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(
            self.competitions, "grass_away_round_one", self.weight
        )

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for match in index.matches:
            if match.round_index != 0:
                continue
            weight = self._weight_by_team.get(match.away_team)
            if weight is None:
                continue
            if ctx.world.home_venue_of(match.away_team).surface != "grass":
                continue
            total += weight
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=weight,
                        detail=(
                            f"{ctx.world.team_label(match.away_team)} (grass pitch) starts the "
                            f"season away, at {ctx.world.venue(match.venue).name}"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.away_team,),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class GrassSeasonEdge:
    """Penalise grass-venue home matches outside the playable window, with cutoffs shifted by latitude (#16)."""

    delta_scope: ClassVar[str | None] = "match"
    competitions: list[Competition]
    id: str = "grass_season_edge"
    kind: str = "soft"
    weight: float = 1.5
    spring_cutoff: tuple[int, int] = (4, 15)
    autumn_cutoff: tuple[int, int] = (11, 15)
    reference_lat: float = 60.0
    days_per_degree: float = 4.0
    _weight_by_team: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._weight_by_team = _weights_by_team(self.competitions, "grass_season_edge", self.weight)

    def days_outside_window(self, match_date: date, lat: float) -> int:
        shift = timedelta(days=round((lat - self.reference_lat) * self.days_per_degree))
        year = match_date.year
        spring = date(year, *self.spring_cutoff) + shift
        autumn = date(year, *self.autumn_cutoff) - shift
        if match_date < spring:
            return (spring - match_date).days
        if match_date > autumn:
            return (match_date - autumn).days
        return 0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for match in index.matches:
            weight = self._weight_by_team.get(match.home_team)
            if weight is None:
                continue
            venue = ctx.world.venue(match.venue)
            if venue.surface != "grass":
                continue
            days = self.days_outside_window(match.date, venue.lat)
            if days == 0:
                continue
            penalty = weight * days / 7
            total -= penalty
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=-penalty,
                        detail=(
                            f"{ctx.world.team_label(match.home_team)} v "
                            f"{ctx.world.team_label(match.away_team)} on {match.date} at grass "
                            f"{venue.name} — {days} days outside its playable window"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class LateKickoffLongTravel:
    """Penalise a late Sunday kickoff for an away team with a long trip home.

    Fires only when both line up: a late finish or a long journey alone is
    fine, the combination is what makes for a bad night. The journey is measured
    by road, as a late finish can leave no flight home; each competition sets the
    threshold in `long_travel_hours` (#137).
    """

    delta_scope: ClassVar[str | None] = "kickoff"
    competitions: list[Competition]
    id: str = "late_kickoff_long_travel"
    kind: str = "soft"
    weight: float = 6.0
    late_from: str = "19:00"
    _weight_by_competition: dict[str, float] = field(default_factory=dict, init=False)
    _hours_by_competition: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        for competition in self.competitions:
            self._weight_by_competition[competition.id] = competition.weights.get(
                "late_kickoff_long_travel", self.weight
            )
            self._hours_by_competition[competition.id] = competition.long_travel_hours

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for match in index.matches:
            if match.competition_id not in self._weight_by_competition:
                continue
            if match.date.weekday() != WEEKDAYS.index("sunday"):
                continue
            if match.kickoff_time is None or match.kickoff_time < self.late_from:
                continue
            away_venue = ctx.world.team(match.away_team).home_venue
            if away_venue == match.venue:
                continue
            hours = ctx.travel.road_hours(away_venue, match.venue)  # type: ignore[attr-defined]
            threshold = self._hours_by_competition[match.competition_id]
            if not math.isfinite(hours) or hours < threshold:
                continue
            weight = self._weight_by_competition[match.competition_id]
            total -= weight
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=-weight,
                        detail=(
                            f"{ctx.world.team_label(match.away_team)} kick off at "
                            f"{match.kickoff_time} at {ctx.world.venue(match.venue).name} on "
                            f"{match.date}, {hours:.1f}h from home by road"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.away_team,),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class RivalryFixtureOnDate:
    """Reward a fixed annual pairing landing on its date with the right home
    side, home advantage alternating by year.

    Nothing pins the pairing to the date; this only scores it when the
    schedule happens to land there.
    """

    fixtures: list[RivalryFixture]
    season_year: int
    id: str = "rivalry_fixture_on_date"
    kind: str = "soft"

    def sides(self, fixture: RivalryFixture) -> tuple[str, str]:
        """(home, away) of `fixture` this season."""
        if self.season_year % 2 == 0:
            return fixture.team_even_year_home, fixture.team_odd_year_home
        return fixture.team_odd_year_home, fixture.team_even_year_home

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []

        for fixture in self.fixtures:
            home_team, away_team = self.sides(fixture)
            satisfied = next(
                (
                    m
                    for m in index.by_date.get(fixture.date, ())
                    if m.competition_id == fixture.competition
                    and m.home_team == home_team
                    and m.away_team == away_team
                ),
                None,
            )
            if satisfied is None:
                continue
            total += fixture.weight
            count += 1
            if ctx.detail:
                events.append(
                    Event(
                        delta=fixture.weight,
                        detail=(
                            f"{ctx.world.team_label(home_team)} host "
                            f"{ctx.world.team_label(away_team)} on {fixture.date}"
                        ),
                        match_keys=(satisfied.key,),
                        team_ids=(home_team, away_team),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class KickoffsApart:
    """Penalise two leagues kicking off close together on one day (#247).

    Each pair of matches from different leagues whose kickoffs are less than
    `kickoffs_apart_minutes` apart costs the weight, up to
    `kickoffs_apart_daily_cap` points a day. A match without a kickoff is
    ignored, which during annealing is all of them: the search cannot act on
    this rule, only the kickoff assignment can, and only where it has a free
    choice of slot.
    """

    delta_scope: ClassVar[str | None] = "kickoff"
    competitions: list[Competition]
    id: str = "kickoffs_apart"
    kind: str = "soft"
    weight: float = 1.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []
        by_id = {c.id: c for c in self.competitions}

        for day, matches in index.by_date.items():
            timed = [
                (m, minutes(m.kickoff_time))
                for m in matches
                if m.kickoff_time is not None and m.competition_id in by_id
            ]
            pairs: list[tuple[Match, Match, float]] = []
            cap = 0.0
            for i, (first, at) in enumerate(timed):
                for second, other in timed[i + 1 :]:
                    if first.competition_id == second.competition_id:
                        continue
                    leagues = by_id[first.competition_id], by_id[second.competition_id]
                    if abs(at - other) >= max(c.kickoffs_apart_minutes for c in leagues):
                        continue
                    weight = max(c.weights.get("kickoffs_apart", self.weight) for c in leagues)
                    cap = max(cap, *(c.kickoffs_apart_daily_cap for c in leagues))
                    pairs.append((first, second, weight))
            if not pairs:
                continue
            penalty = min(cap, math.fsum(w for _, _, w in pairs))
            total -= penalty
            count += len(pairs)
            if ctx.detail:
                shown = ", ".join(
                    f"{ctx.world.team_label(a.home_team)} at {a.kickoff_time} and "
                    f"{ctx.world.team_label(b.home_team)} at {b.kickoff_time}"
                    for a, b, _ in pairs[:3]
                )
                more = f" and {len(pairs) - 3} more" if len(pairs) > 3 else ""
                events.append(
                    Event(
                        delta=-penalty,
                        detail=f"Kickoffs close together on {day}: {shown}{more}",
                        match_keys=tuple(dict.fromkeys(m.key for p in pairs for m in p[:2])),
                    )
                )

        return ConstraintResult(self.id, "soft", total, count, events)


_ONE_DAY = timedelta(days=1)


def _team_pairs(club) -> list[tuple[str, str]]:
    """Ordered pairs of a club's senior teams, each unordered pair once."""
    seniors = [t.id for t in club.teams if t.level == "senior"]
    return [(a, b) for i, a in enumerate(seniors) for b in seniors[i + 1 :]]


def _weights_by_team(competitions: list[Competition], key: str, default: float) -> dict[str, float]:
    weights: dict[str, float] = {}
    for competition in competitions:
        weight = competition.weights.get(key, default)
        for team_id in competition.teams:
            weights[team_id] = weight
    return weights


@dataclass
class ExpectedDisruption:
    """Expected cost of the fallback moves the plan may have to make (#9).

    Each exposed match costs the chance its trigger rounds are reached times
    the move's cost, so the base plan avoids likely moves when a cheaper date
    exists. A match with no fallback is priced as the worst move, as is the
    share of outcomes in which a fallback's date is lost (#262); the hard
    `contingency_coverage` rule is what forbids it.
    """

    delta_scope: ClassVar[str | None] = "contingency"
    planner: ContingencyPlanner
    id: str = "expected_disruption"
    kind: str = "soft"
    weight: float = EXPECTED_DISRUPTION_WEIGHT

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        analysis = self.planner.analyse(index)
        plan = analysis.plan
        total = 0.0
        events: list[Event] = []
        count = 0
        for match, triggers in analysis.exposed:
            probability = self.planner.disruption_probability(triggers)
            fallback = plan.fallbacks.get(match.key)
            delta = -self.weight * probability * self.planner.move_cost(match, fallback)
            total += delta
            count += 1
            if ctx.detail:
                move = (
                    f"moves to {fallback.date} ({fallback.kind})" if fallback else "has no fallback"
                )
                lost = (
                    f"; p={fallback.residual_risk:.2f} that date is too close to a later "
                    "cup or European round"
                    if fallback and fallback.residual_risk
                    else ""
                )
                events.append(
                    Event(
                        delta=delta,
                        detail=(
                            f"{match.key} on {match.date} {move} with p={probability:.2f} "
                            f"if {', '.join(triggers)} is reached{lost}"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )
        return ConstraintResult(self.id, "soft", total, count, events)


@dataclass
class MoveNotice:
    """What planned moves cost in missing notice (#280).

    Each fallback costs the chance its move is needed times a share of the weight:
    nothing for a one-day move, which keeps fans on the same weekend, or for full
    notice, rising to all of it at the minimum notice. A charge, so that a match no
    later round touches is never worse off than one that may have to move.
    """

    delta_scope: ClassVar[str | None] = "contingency"
    planner: ContingencyPlanner
    weight: float
    id: str = "move_notice"
    kind: str = "soft"

    def missing(self, match: Match, decided: date | None, new: date) -> float:
        # Nothing dates an undated trigger, so no notice can be shown missing.
        if decided is None or is_one_day(match, new):
            return 0.0
        policy = self.planner.policy
        low, full = policy.reschedule_min_notice_days, policy.reschedule_full_notice_days
        return min(max((full - (new - decided).days) / (full - low), 0.0), 1.0)

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        analysis = self.planner.analyse(index)
        events: list[Event] = []
        deltas: list[float] = []
        for match, triggers in analysis.exposed:
            fallback = analysis.plan.fallbacks.get(match.key)
            if fallback is None or fallback.decided is None:
                continue
            missing = self.missing(match, fallback.decided, fallback.date)
            if not missing:
                continue
            delta = -self.weight * self.planner.disruption_probability(triggers) * missing
            deltas.append(delta)
            if ctx.detail:
                events.append(
                    Event(
                        delta=delta,
                        detail=(
                            f"{match.key}: the move to {fallback.date} is known only "
                            f"{(fallback.date - fallback.decided).days} days ahead"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )
        return ConstraintResult(self.id, "soft", math.fsum(deltas), len(deltas), events)


@dataclass
class ScheduleStability:
    """Penalise each fixture a re-plan places differently from the schedule it
    revises, so what the new frame does not touch stays where it was (#13).

    `reference` maps a fixture key (which includes the home side, so turning a
    fixture round counts too) to its date there.
    """

    delta_scope: ClassVar[str | None] = "match"
    reference: dict[str, date]
    id: str = "schedule_stability"
    kind: str = "soft"
    weight: float = 10.0

    def evaluate(self, index: ScheduleIndex, ctx: EvalContext) -> ConstraintResult:
        total = 0.0
        count = 0
        events: list[Event] = []
        for match in index.matches:
            before = self.reference.get(match.key)
            if before == match.date:
                continue
            total -= self.weight
            count += 1
            if ctx.detail:
                was = f"moved from {before}" if before else "home and away swapped"
                events.append(
                    Event(
                        delta=-self.weight,
                        detail=(
                            f"{ctx.world.team_label(match.home_team)} v "
                            f"{ctx.world.team_label(match.away_team)} on {match.date}, {was}"
                        ),
                        match_keys=(match.key,),
                        team_ids=(match.home_team, match.away_team),
                    )
                )
        return ConstraintResult(self.id, "soft", total, count, events)


__all__ = [
    "ConsecutiveAwayDays",
    "ConsecutiveHomeDays",
    "ExpectedDisruption",
    "GrassAwayRoundOne",
    "GrassSeasonEdge",
    "HomeAwayBalance",
    "HomeAwayBreaks",
    "HomeBetweenEuropeanLegs",
    "LateKickoffLongTravel",
    "PreferredWeekday",
    "RematchGap",
    "RestComfort",
    "RivalryFixtureOnDate",
    "ScheduleStability",
    "SeasonStartFinish",
    "SoftVenuePreference",
    "KickoffsApart",
    "OffDayLayout",
]
