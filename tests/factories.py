"""Small hand-built worlds for constraint unit tests.

The full-data fixtures in conftest.py suit integration tests but bury *why* a
constraint fired — one violation among 240 matches. These build minimal worlds
with exactly the shape a single test needs, so a constraint test states its
scenario in four or five lines.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from terminliste.model.loader import World
from terminliste.model.schema import (
    Club,
    Competition,
    CupRound,
    EuropeanLeg,
    EuropeanMatchday,
    EuropeanRound,
    EuropeanTie,
    FixedRequirement,
    FullRoundRequirement,
    MainTournamentRound,
    Match,
    RivalryFixture,
    RoundLayout,
    Season,
    Team,
    Venue,
)
from terminliste.rounds.commitments import Commitment, CommitmentSet
from terminliste.rounds.cup_schedule import CupRoundPlacement, CupSchedule

# `color=None` stays meaningful — a test may want a colourless competition —
# so "derive one" needs its own sentinel.
_AUTO_COLOR = object()

# Same idea as `_AUTO_COLOR`, for `competition(short_name=...)`.
_AUTO_SHORT_NAME = object()


def venue(
    id: str,
    lat: float = 60.0,
    lon: float = 10.0,
    capacity: int = 1000,
    surface: str = "grass",
) -> Venue:
    return Venue(
        id=id,
        name=id.replace("_", " ").title(),
        city=id,
        lat=lat,
        lon=lon,
        capacity=capacity,
        surface=surface,
    )


def team(
    id: str, club_id: str, home_venue: str, gender: str = "men", level: str = "senior"
) -> Team:
    t = Team(id=id, gender=gender, level=level, home_venue=home_venue)
    t.club_id = club_id
    return t


def club(id: str, teams: list[Team], color: str = "#336699") -> Club:
    return Club(
        id=id,
        name=id.replace("_", " ").title(),
        short_name=id[:3].upper(),
        city=id,
        color=color,
        teams=teams,
    )


def round_layout(**kwargs) -> RoundLayout:
    """A layout with 14:00, 17:00 and 19:15 as its main-day times."""
    times = {
        "early_kickoff_time": "14:00",
        "main_kickoff_time": "17:00",
        "late_kickoff_time": "19:15",
    }
    return RoundLayout(**(times | kwargs))


def competition(
    id: str,
    teams: list[str],
    gender: str = "men",
    preferred_weekday: str = "sunday",
    matchday_weekdays: list[str] | None = None,
    min_rest_days: int = 3,
    match_window_days: int | None = None,
    comfortable_rest_days: int = 5,
    weights: dict | None = None,
    rounds_per_pairing: int = 2,
    format: str = "league",
    movable: bool | None = None,
    cup_rounds: list[CupRound] | None = None,
    european_rounds: list[EuropeanRound] | None = None,
    is_main_tournament: bool = False,
    league_phase_matchdays: list[EuropeanMatchday] | None = None,
    knockout_rounds: list[MainTournamentRound] | None = None,
    advance_probability: float = 0.5,
    start: date | None = None,
    end: date | None = None,
    final_round_kickoff_time: str = "18:00",
    kickoff_slots: list[str] | None = None,
    round_layout: RoundLayout | None = None,
    phases: list | None = None,
    playoff_rounds: list | None = None,
    fixed_round_dates: list | None = None,
    day_quota: dict | None = None,
    color: str | None = _AUTO_COLOR,  # type: ignore[assignment]
    short_name: str | None = _AUTO_SHORT_NAME,  # type: ignore[assignment]
) -> Competition:
    optional = {} if match_window_days is None else {"match_window_days": match_window_days}
    return Competition(
        **optional,
        id=id,
        name=id,
        short_name=(id[:3].upper() if short_name is _AUTO_SHORT_NAME else short_name),
        season=2026,
        gender=gender,
        format=format,
        movable=movable if movable is not None else (format == "league"),
        team_count=len(teams),
        teams=teams,
        preferred_weekday=preferred_weekday,
        matchday_weekdays=matchday_weekdays or [],
        min_rest_days=min_rest_days,
        comfortable_rest_days=comfortable_rest_days,
        weights=weights or {},
        rounds_per_pairing=rounds_per_pairing,
        cup_rounds=cup_rounds or [],
        european_rounds=european_rounds or [],
        is_main_tournament=is_main_tournament,
        league_phase_matchdays=league_phase_matchdays or [],
        knockout_rounds=knockout_rounds or [],
        advance_probability=advance_probability,
        start=start,
        end=end,
        final_round_kickoff_time=final_round_kickoff_time,
        kickoff_slots=kickoff_slots or ["14:00", "18:00", "20:00"],
        round_layout=round_layout,
        phases=phases or [],
        playoff_rounds=playoff_rounds or [],
        fixed_round_dates=fixed_round_dates or [],
        day_quota=day_quota or {},
        # Derived from `id` so several colourless competitions in one test
        # world still get distinct colours and pass
        # `_validate_competition_colors` (espenhk/espenhk-hobby-projects#77).
        color=(f"#{abs(hash(id)) % 0xFFFFFF:06x}" if color is _AUTO_COLOR else color),
    )


def cup_round(
    id: str,
    forced_date: date | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
    granularity: str | None = None,
    name: str | None = None,
    note: str = "",
    preferred_weekday: str = "wednesday",
    team_overrides: dict[str, date] | None = None,
    advance_probability: float | None = None,
    reached_teams: list[str] | None = None,
) -> CupRound:
    return CupRound(
        id=id,
        name=name or id,
        forced_date=forced_date,
        window_start=window_start,
        window_end=window_end,
        granularity=granularity,
        note=note,
        preferred_weekday=preferred_weekday,
        team_overrides=team_overrides or {},
        advance_probability=advance_probability,
        reached_teams=reached_teams or [],
    )


def european_leg(
    forced_date: date | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
    granularity: str | None = None,
) -> EuropeanLeg:
    return EuropeanLeg(
        forced_date=forced_date,
        window_start=window_start,
        window_end=window_end,
        granularity=granularity,
    )


def european_tie(
    team: str,
    opponent: str = "TBD",
    home_leg: str | None = None,
    win_probability: float = 0.5,
    reached: bool = False,
) -> EuropeanTie:
    return EuropeanTie(
        team=team,
        opponent=opponent,
        home_leg=home_leg,
        win_probability=win_probability,
        reached=reached,
    )


def european_round(
    id: str,
    entrants: list[str] | None = None,
    forced_date: date | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
    granularity: str | None = None,
    first_leg: EuropeanLeg | None = None,
    second_leg: EuropeanLeg | None = None,
    ties: list[EuropeanTie] | None = None,
    name: str | None = None,
    note: str = "",
    drop_to_competition: str | None = None,
    drop_to_round: str | None = None,
    on_win_main: str | None = None,
    on_loss_main: str | None = None,
) -> EuropeanRound:
    """`forced_date`/`window_*` give both legs the same date/window — the
    common case for a test that doesn't care about leg-level granularity.
    Pass `first_leg`/`second_leg` explicitly for one that does. `entrants`
    builds a plain `EuropeanTie` (opponent "TBD") per team; pass `ties`
    directly for a test that needs opponent/home_leg detail."""
    if first_leg is None:
        first_leg = european_leg(forced_date, window_start, window_end, granularity)
    if second_leg is None:
        second_leg = european_leg(forced_date, window_start, window_end, granularity)
    return EuropeanRound(
        id=id,
        name=name or id,
        first_leg=first_leg,
        second_leg=second_leg,
        ties=ties if ties is not None else [european_tie(team) for team in (entrants or [])],
        note=note,
        drop_to_competition=drop_to_competition,
        drop_to_round=drop_to_round,
        on_win_main=on_win_main,
        on_loss_main=on_loss_main,
    )


def european_matchday(
    id: str,
    forced_date: date | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
    granularity: str | None = None,
    name: str | None = None,
    note: str = "",
) -> EuropeanMatchday:
    return EuropeanMatchday(
        id=id,
        name=name or id,
        forced_date=forced_date,
        window_start=window_start,
        window_end=window_end,
        granularity=granularity,
        note=note,
    )


def main_tournament_round(
    id: str,
    first_leg: EuropeanLeg | None = None,
    second_leg: EuropeanLeg | None = None,
    forced_date: date | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
    granularity: str | None = None,
    venue_name: str | None = None,
    name: str | None = None,
    note: str = "",
) -> MainTournamentRound:
    """`forced_date`/`window_*` build a two-legged round with both legs on
    the same date/window — pass `first_leg`/`second_leg` explicitly for one
    that needs leg-level detail, or `second_leg=None` (the default when
    neither is given a date) for a single-match round like a final."""
    if first_leg is None:
        first_leg = european_leg(forced_date, window_start, window_end, granularity)
    return MainTournamentRound(
        id=id,
        name=name or id,
        first_leg=first_leg,
        second_leg=second_leg,
        venue_name=venue_name,
        note=note,
    )


def cup_placement(
    round_id: str,
    dates: dict[str, date],
    round_name: str | None = None,
    venue_type: str = "away",
    note: str = "",
) -> CupRoundPlacement:
    return CupRoundPlacement(
        round_id=round_id,
        round_name=round_name or round_id,
        dates=dates,
        venue_type=venue_type,
        note=note,
    )


def cup_schedule(
    competition_id: str,
    rounds: list[CupRoundPlacement],
    min_rest_days: int = 3,
    competition_name: str | None = None,
    competition_short_name: str | None = None,
) -> CupSchedule:
    return CupSchedule(
        competition_id=competition_id,
        competition_name=competition_name or competition_id,
        competition_short_name=competition_short_name or competition_name or competition_id,
        min_rest_days=min_rest_days,
        rounds=rounds,
    )


def season(
    id: str = "test",
    competitions: list[str] | None = None,
    cup_competitions: list[str] | None = None,
    european_competitions: list[str] | None = None,
    global_blackouts=None,
    venue_blackouts=None,
    global_blackout_ranges=None,
    venue_blackout_ranges=None,
    fixed_requirements: list[FixedRequirement] | None = None,
    full_round_requirements: list[FullRoundRequirement] | None = None,
    rivalry_fixtures: list[RivalryFixture] | None = None,
    discouraged_dates=None,
    discouraged_ranges=None,
    extra_round_slots=None,
    start: date = date(2026, 1, 1),
    end: date = date(2026, 12, 31),
    year: int = 2026,
    contingency_policy=None,
    reserve_dates=None,
    move_midweeks=None,
    higher_risk_matches=None,
) -> Season:
    return Season(
        id=id,
        year=year,
        start=start,
        end=end,
        competitions=competitions or [],
        cup_competitions=cup_competitions or [],
        european_competitions=european_competitions or [],
        global_blackouts=global_blackouts or [],
        venue_blackouts=venue_blackouts or [],
        global_blackout_ranges=global_blackout_ranges or [],
        venue_blackout_ranges=venue_blackout_ranges or [],
        fixed_requirements=fixed_requirements or [],
        full_round_requirements=full_round_requirements or [],
        rivalry_fixtures=rivalry_fixtures or [],
        **({"contingency_policy": contingency_policy} if contingency_policy is not None else {}),
        discouraged_dates=discouraged_dates or [],
        discouraged_ranges=discouraged_ranges or [],
        extra_round_slots=extra_round_slots or [],
        reserve_dates=reserve_dates or [],
        move_midweeks=move_midweeks or [],
        higher_risk_matches=higher_risk_matches or [],
    )


def world(clubs: list[Club], venues: list[Venue], competitions: list[Competition]) -> World:
    return World(
        data_root=Path("."),
        venues={v.id: v for v in venues},
        clubs={c.id: c for c in clubs},
        teams={t.id: t for c in clubs for t in c.teams},
        competitions={c.id: c for c in competitions},
        seasons={},
    )


def match(
    competition_id: str,
    home: str,
    away: str,
    day: date,
    venue_id: str,
    leg: int = 1,
    round_index: int = 0,
    kickoff_time: str | None = None,
    moved: bool = False,
) -> Match:
    return Match(
        competition_id=competition_id,
        home_team=home,
        away_team=away,
        leg=leg,
        round_index=round_index,
        date=day,
        venue=venue_id,
        kickoff_time=kickoff_time,
        moved=moved,
    )


def commitment(
    team_id: str,
    day: date,
    *,
    hard: bool = True,
    probability: float | None = None,
    min_rest_days: int = 2,
    source: str = "uefa",
    label: str | None = None,
    competition_id: str = "uecl",
    node_id: str | None = None,
    exclusive_with: frozenset[str] = frozenset(),
    tie_legs: tuple[date, date] | None = None,
) -> Commitment:
    """One commitment; `probability` defaults to 1.0 when hard, 0.5 otherwise."""
    if probability is None:
        probability = 1.0 if hard else 0.5
    return Commitment(
        team_id=team_id,
        date=day,
        min_rest_days=min_rest_days,
        label=label or f"{competition_id}: {day}",
        source=source,  # type: ignore[arg-type]
        competition_id=competition_id,
        node_id=node_id or f"{team_id}/{competition_id}/{day}",
        reached_probability=probability,
        exclusive_with=exclusive_with,
        tie_legs=tie_legs,
        hard=hard,
    )


def commitment_set(*commitments: Commitment) -> CommitmentSet:
    return CommitmentSet(commitments)
