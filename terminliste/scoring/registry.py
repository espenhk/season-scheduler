"""Assembles the constraint list for a season.

One place decides which rules are in play. Both solver backends and the report
consume the same list, so a constraint added here is immediately live
everywhere — the point of declaring rules as objects rather than writing them
into a solver.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date

from ..contingency import ContingencyPlanner
from ..model.loader import World
from ..model.schema import Competition, Season
from ..rounds.commitments import CommitmentSet, qualifying_ties
from ..rounds.home_ties import home_ties
from .base import Constraint
from .hard import (
    BlackoutDates,
    ClubHomeClash,
    CommitmentConflict,
    ContingencyCollision,
    ContingencyCoverage,
    FinalRoundSameSlot,
    FixedDateRequirement,
    FixedRoundDates,
    FullRoundOnDate,
    LegOrdering,
    MainDayLayout,
    MinRestDays,
    OneMatchPerTeamPerDay,
    ReserveDateUnused,
    RoundDayQuota,
    VenueDoubleBooking,
)
from .soft import (
    ConsecutiveAwayDays,
    ConsecutiveHomeDays,
    ExpectedDisruption,
    GrassAwayRoundOne,
    GrassSeasonEdge,
    HigherRiskMatchDay,
    HomeAwayBalance,
    HomeAwayBreaks,
    HomeBetweenEuropeanLegs,
    KickoffsApart,
    LateKickoffLongTravel,
    MoveNotice,
    OffDayLayout,
    PreferredWeekday,
    RematchGap,
    RestComfort,
    RivalryFixtureOnDate,
    ScheduleStability,
    SeasonStartFinish,
    SoftVenuePreference,
)


def build_constraints(
    world: World,
    season: Season,
    competitions: list[Competition],
    commitments: CommitmentSet | None = None,
    *,
    reference: Mapping[str, date] | None = None,
    frozen: frozenset[str] = frozenset(),
    earliest: date | None = None,
) -> list[Constraint]:
    """Every rule in force for this season, hard first.

    `competitions` are the league(s) being scheduled. `commitments` are the
    already-resolved cup and UEFA dates of teams sharing them — never
    scheduled here, only kept clear of: the hard ones by `CommitmentConflict`,
    the contingent ones by the fallback rules over a `ContingencyPlanner` (#9).

    A re-plan (#13) passes `reference`, each fixture's date in the schedule
    being revised, which adds the stability rule, and `frozen`, the keys of
    matches that stay as they are and so are never given a fallback;
    `earliest` is the freeze date, before which no fallback is planned.
    """
    hard_requirements = [r for r in season.fixed_requirements if r.hard]

    constraints: list[Constraint] = [
        OneMatchPerTeamPerDay(),
        MinRestDays(competitions=competitions),
        BlackoutDates(),
        VenueDoubleBooking(ties=home_ties(world, season, commitments or CommitmentSet())),
        ClubHomeClash(),
        LegOrdering(),
        FinalRoundSameSlot(competitions=competitions),
    ]
    if hard_requirements:
        constraints.append(FixedDateRequirement(requirements=hard_requirements))
    hard_full_rounds = [r for r in season.full_round_requirements if r.hard]
    if hard_full_rounds:
        constraints.append(FullRoundOnDate(requirements=hard_full_rounds))
    if any(c.fixed_round_dates for c in competitions):
        constraints.append(FixedRoundDates(competitions=competitions))
    if any(c.day_quota for c in competitions):
        constraints.append(RoundDayQuota(competitions=competitions))
    if any(c.round_layout for c in competitions):
        constraints.append(
            MainDayLayout(
                competitions=competitions, requirements=season.fixed_requirements, frozen=frozen
            )
        )
    if season.reserve_dates:
        constraints.append(ReserveDateUnused())
    commitments = commitments or CommitmentSet()
    for source in ("cup", "uefa"):
        if any(c.source == source for c in commitments):
            constraints.append(CommitmentConflict(commitments=commitments, source=source))
    planner = None
    if any(not c.hard for c in commitments):
        planner = ContingencyPlanner(
            world, season, competitions, commitments, frozen=frozen, earliest=earliest
        )
        constraints.append(ContingencyCoverage(planner=planner))
        constraints.append(ContingencyCollision(planner=planner))

    constraints.extend(
        [
            PreferredWeekday(competitions=competitions),
            ConsecutiveHomeDays(competitions=competitions),
            ConsecutiveAwayDays(competitions=competitions),
            HomeAwayBreaks(competitions=competitions),
            HomeAwayBalance(competitions=competitions),
            SeasonStartFinish(
                competitions=competitions,
                exempt=frozenset(e.team for e in season.start_finish_exemptions),
            ),
            RematchGap(competitions=competitions),
            RestComfort(competitions=competitions),
            SoftVenuePreference(competitions=competitions),
            GrassAwayRoundOne(competitions=competitions),
            GrassSeasonEdge(competitions=competitions),
            LateKickoffLongTravel(competitions=competitions),
            OffDayLayout(competitions=competitions),
            KickoffsApart(competitions=competitions),
        ]
    )
    ties = qualifying_ties(commitments)
    if ties:
        constraints.append(HomeBetweenEuropeanLegs(competitions=competitions, ties=ties))
    if planner is not None:
        constraints.append(ExpectedDisruption(planner=planner))
        constraints.append(
            MoveNotice(planner=planner, weight=season.contingency_policy.move_notice_weight)
        )

    # Soft fixed requirements ride on the same constraint as hard ones, scored
    # rather than enforced.
    soft_requirements = [r for r in season.fixed_requirements if not r.hard]
    if soft_requirements:
        constraints.append(
            FixedDateRequirement(
                requirements=soft_requirements, id="fixed_requirement_preferred", kind="soft"
            )
        )

    if season.rivalry_fixtures:
        constraints.append(
            RivalryFixtureOnDate(fixtures=season.rivalry_fixtures, season_year=season.year)
        )

    if season.higher_risk_matches:
        constraints.append(
            HigherRiskMatchDay(pairings=season.higher_risk_matches, competitions=competitions)
        )

    if reference is not None:
        constraints.append(ScheduleStability(reference=dict(reference)))

    return constraints


# Human-readable descriptions, shown beside each rule in the HTML report so the
# score breakdown explains itself without the reader opening the source.
CONSTRAINT_DESCRIPTIONS: dict[str, str] = {
    "one_match_per_team_per_day": "A team plays at most one match per day.",
    "min_rest_days": "At least {days} days off between a team's matches, counting only the days in between (Thursday to Sunday is two).",
    "blackout_dates": "No match on a closed date, whether it is closed for everyone or for one ground.",
    "venue_double_booking": (
        "A venue hosts at most one match per day; a home cup or European tie a team is sure "
        "to play counts as one."
    ),
    "club_home_clash": "A club's teams are never both at home on the same day.",
    "leg_ordering": "Every pair meets once before any pair meets a second time, moved matches aside.",
    "fixed_requirement": "A named team must be at home on a named date.",
    "cup_round_conflict": "A team's league matches keep clear of the cup rounds it is sure to play.",
    "european_commitment_conflict": "A team's league matches keep clear of the European matches it is sure to play.",
    "reserve_date_unused": "No league match on a spare (reserve) date unless it was moved there.",
    "contingency_coverage": "Every match that a later cup or European round could force to move has a spare date ready.",
    "contingency_collision": "Two matches that share a team, ground or club may be given the same spare date only if they can never both have to move.",
    "expected_disruption": "Matches avoid dates they are likely to be moved from because a team goes further in a cup or in Europe.",
    "move_notice": "A match that has to move goes one day, or to a date long after it is known that it must.",
    "fixed_requirement_preferred": "A named team should be at home on a named date.",
    "preferred_weekday": "Matches on the league's preferred weekday.",
    "consecutive_home_days": "A club's two teams at home on back-to-back days.",
    "consecutive_away_days": "A club's two teams away on back-to-back days, within travel range.",
    "home_away_breaks": "No team plays three or more home matches, or away matches, in a row.",
    "home_away_balance": "Home and away spread evenly within each half of the season.",
    "home_between_european_legs": "A team plays a home league match between the two matches of a European qualifying or play-off tie.",
    "season_start_finish": "A team opens with one home and one away match, and finishes on the other side from where it started.",
    "rematch_gap": "Two teams do not meet again too soon, and the further apart their meetings the better.",
    "rest_comfort": "Teams get a comfortable number of days off between matches, not just the minimum.",
    "soft_venue_preference": "Matches avoid dates that are allowed but discouraged.",
    "final_round_same_slot": "Every league's final round shares one date and kickoff time.",
    "fixed_round_dates": "A round whose date is fixed (by TV) is played entirely on that date.",
    "round_day_quota": "No weekday has more matches of one round than the league allows.",
    "full_round_on_date": "Every team in a competition has a match on a named date.",
    "grass_away_round_one": "Grass-pitch clubs play away in round 1.",
    "grass_season_edge": "Home matches on grass stay clear of the coldest weeks of the season; the good period is shorter further north.",
    "late_kickoff_long_travel": "Away teams with a long trip avoid late Sunday kickoffs.",
    "rivalry_fixture_on_date": "A fixed yearly pairing is played on its date, with the home side alternating from year to year.",
    "main_day_layout": "A round's matches on its main day kick off early, at the main time and late: from four matches, one late, at least one early and more at the main time than early.",
    "off_day_layout": "A round has its matches on other days, one on each.",
    "kickoffs_apart": "The two leagues do not kick off close together. No solver searches kickoff times: only the choice of slot for a match with no set time can follow this.",
    "higher_risk_match_day": "A higher-risk match keeps off the weekdays listed for it.",
    "schedule_stability": "When a schedule is revised, matches keep the dates they had.",
}


# Display names for the report's scorecards, lens and fairness rows. The raw
# constraint id is a code identifier; these are what a reader sees.
RULE_NAMES: dict[str, str] = {
    "one_match_per_team_per_day": "One match per team per day",
    "min_rest_days": "Minimum rest between matches",
    "blackout_dates": "Blackout dates",
    "venue_double_booking": "Venue double-booking",
    "club_home_clash": "Club home clash",
    "leg_ordering": "Leg ordering",
    "fixed_requirement": "Fixed home date",
    "cup_round_conflict": "Cup round clash",
    "european_commitment_conflict": "European clash",
    "reserve_date_unused": "Reserve date used",
    "contingency_coverage": "Fallback coverage",
    "contingency_collision": "Fallback collision",
    "expected_disruption": "Expected disruption",
    "move_notice": "Notice of moved matches",
    "fixed_requirement_preferred": "Preferred home date",
    "preferred_weekday": "Preferred weekday",
    "consecutive_home_days": "Back-to-back home days",
    "consecutive_away_days": "Back-to-back away days",
    "home_away_breaks": "Long home or away runs",
    "home_away_balance": "Home and away balance",
    "home_between_european_legs": "Home between European legs",
    "season_start_finish": "Season start and finish",
    "rematch_gap": "Distance between meetings",
    "rest_comfort": "Comfortable rest",
    "soft_venue_preference": "Discouraged dates",
    "final_round_same_slot": "Final round in one slot",
    "fixed_round_dates": "TV-fixed round dates",
    "round_day_quota": "Weekday quota per round",
    "full_round_on_date": "Full round on one date",
    "grass_away_round_one": "Grass pitch away in round one",
    "grass_season_edge": "Grass pitch at season edges",
    "late_kickoff_long_travel": "Late kickoff on long trips",
    "rivalry_fixture_on_date": "Rivalry fixture date",
    "main_day_layout": "Main-day kickoff layout",
    "off_day_layout": "Matches on other days",
    "kickoffs_apart": "Kickoffs apart",
    "higher_risk_match_day": "Higher-risk match day",
    "schedule_stability": "Schedule stability",
}


# Short badge text for a fixture the rule fired on (#29); the full wording
# stays in the fixture's tooltip.
BADGE_LABELS: dict[str, str] = {
    "one_match_per_team_per_day": "double-booked",
    "min_rest_days": "rest below minimum",
    "blackout_dates": "blackout",
    "venue_double_booking": "venue clash",
    "club_home_clash": "club home clash",
    "leg_ordering": "leg order",
    "fixed_requirement": "fixed date",
    "cup_round_conflict": "cup clash",
    "european_commitment_conflict": "Europe clash",
    "reserve_date_unused": "reserve date",
    "contingency_coverage": "no fallback",
    "contingency_collision": "fallback clash",
    "expected_disruption": "may move",
    "move_notice": "short notice",
    "fixed_requirement_preferred": "preferred date",
    "preferred_weekday": "off-day",
    "consecutive_home_days": "home pair",
    "consecutive_away_days": "away pair",
    "home_away_breaks": "long run",
    "home_away_balance": "imbalance",
    "home_between_european_legs": "home between legs",
    "season_start_finish": "start/finish",
    "rematch_gap": "quick rematch",
    "rest_comfort": "short rest",
    "soft_venue_preference": "discouraged date",
    "final_round_same_slot": "final-round slot",
    "fixed_round_dates": "off TV date",
    "round_day_quota": "day over quota",
    "full_round_on_date": "round date",
    "grass_away_round_one": "grass: away R1",
    "grass_season_edge": "cold grass",
    "late_kickoff_long_travel": "late + long trip",
    "rivalry_fixture_on_date": "rivalry date",
    "main_day_layout": "kickoff layout",
    "off_day_layout": "off-day layout",
    "kickoffs_apart": "kickoffs clash",
    "higher_risk_match_day": "higher-risk day",
    "schedule_stability": "moved",
}


def badge_label(constraint_id: str) -> str:
    return BADGE_LABELS.get(constraint_id, constraint_id.replace("_", " "))


def describe(constraint_id: str, leagues: Iterable[Competition] = ()) -> str:
    """The rule in words; `leagues` supplies the numbers a description states."""
    text = CONSTRAINT_DESCRIPTIONS.get(constraint_id, "")
    if "{days}" not in text:
        return text
    days = sorted({c.min_rest_days for c in leagues})
    return text.format(days=" or ".join(map(str, days)) or "the league's minimum of")


# What a rule's achieved-of-opportunities count is counting, for rules that
# report one (#34).
COVERAGE_UNITS: dict[str, str] = {
    "preferred_weekday": "matches",
    "off_day_layout": "rounds",
    "consecutive_home_days": "home matches of two-team clubs",
    "rest_comfort": "gaps",
    "home_between_european_legs": "matches between European legs",
    "rematch_gap": "rematches",
    "home_away_balance": "team half-seasons",
    "season_start_finish": "season starts and finishes",
}


def rule_name(constraint_id: str) -> str:
    return RULE_NAMES.get(constraint_id, constraint_id.replace("_", " "))
