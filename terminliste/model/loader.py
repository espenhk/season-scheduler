"""Loads /data/*.yml into a validated, in-memory `World`.

The only place that reads the data files. Everything downstream — constraints,
solvers, the report — works off the typed result.

Referential integrity is checked here rather than at use sites, so a typo in a
venue id surfaces as one clear message from `cli.py validate` instead of a
`KeyError` twenty frames deep in the solver.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

import yaml

from .calendar import build_calendar, calendars_by_competition
from .schema import (
    NORWAY_LAT_RANGE,
    NORWAY_LON_RANGE,
    Club,
    Competition,
    CupRound,
    DiscouragedRange,
    FixedRequirement,
    GlobalBlackoutRange,
    Season,
    Team,
    TravelOverride,
    Venue,
)
from .slots import candidate_slots, max_compatible_slots


class DataError(Exception):
    """Raised for referential-integrity failures in the data files."""


@dataclass
class World:
    """Everything the scheduler knows about, resolved and cross-linked."""

    data_root: Path
    venues: dict[str, Venue]
    clubs: dict[str, Club]
    teams: dict[str, Team]
    competitions: dict[str, Competition]
    seasons: dict[str, Season]
    travel_overrides: list[TravelOverride] = field(default_factory=list)
    # Data files whose top-level `verified: false` says they were not checked
    # against a primary source, e.g. "club" or "venue" (#38).
    unverified_data: list[str] = field(default_factory=list)

    # -- lookups -----------------------------------------------------------

    def team(self, team_id: str) -> Team:
        try:
            return self.teams[team_id]
        except KeyError:
            raise DataError(f"unknown team id: {team_id!r}") from None

    def club(self, club_id: str) -> Club:
        try:
            return self.clubs[club_id]
        except KeyError:
            raise DataError(f"unknown club id: {club_id!r}") from None

    def venue(self, venue_id: str) -> Venue:
        try:
            return self.venues[venue_id]
        except KeyError:
            raise DataError(f"unknown venue id: {venue_id!r}") from None

    def competition(self, competition_id: str) -> Competition:
        try:
            return self.competitions[competition_id]
        except KeyError:
            raise DataError(f"unknown competition id: {competition_id!r}") from None

    def season(self, season_id: str) -> Season:
        try:
            return self.seasons[str(season_id)]
        except KeyError:
            raise DataError(f"unknown season id: {season_id!r}") from None

    def latest_season_id(self) -> str:
        """The newest season on file, the default wherever none is named (#183)."""
        return max(self.seasons.values(), key=lambda s: (s.year, s.id)).id

    def for_season(self, season_id: str) -> World:
        """This world cut down to one season's competitions, and the teams and
        clubs playing in them. Venues are shared and all kept (#183)."""
        season = self.season(season_id)
        listed = set(_season_competition_ids(season))
        competitions = {cid: c for cid, c in self.competitions.items() if cid in listed}
        playing = {team_id for c in competitions.values() for team_id in c.teams}
        clubs = {
            club.id: club.model_copy(update={"teams": [t for t in club.teams if t.id in playing]})
            for club in self.clubs.values()
            if any(t.id in playing for t in club.teams)
        }
        return replace(
            self,
            clubs=clubs,
            teams={tid: t for tid, t in self.teams.items() if tid in playing},
            competitions=competitions,
            seasons={season.id: season},
        )

    def club_of(self, team_id: str) -> Club:
        return self.club(self.team(team_id).club_id)

    def home_venue_of(self, team_id: str) -> Venue:
        return self.venue(self.team(team_id).home_venue)

    def team_label(self, team_id: str) -> str:
        """Display name: club name, plus a qualifier when it is not the men's senior side."""
        team = self.team(team_id)
        club = self.club(team.club_id)
        if team.level != "senior":
            return f"{club.name} ({team.level})"
        if team.gender == "women":
            # Only qualify if the club also fields a men's team, otherwise the
            # club name already unambiguously means the women's side.
            if any(t.gender == "men" for t in club.teams):
                return f"{club.name} Kvinner"
        return club.name

    def team_short_label(self, team_id: str) -> str:
        """Compact display name for dense views: short name, same qualifiers
        as `team_label` but abbreviated, so it fits a calendar cell."""
        team = self.team(team_id)
        club = self.club(team.club_id)
        if team.level != "senior":
            return f"{club.short_name} ({team.level[0].upper()})"
        if team.gender == "women" and any(t.gender == "men" for t in club.teams):
            return f"{club.short_name} K"
        return club.short_name

    def teams_sharing_venue(self, venue_id: str) -> list[Team]:
        return [t for t in self.teams.values() if t.home_venue == venue_id]

    def dual_clubs(self) -> list[Club]:
        """Clubs fielding more than one senior team — the coupled ones."""
        return [
            c for c in self.clubs.values() if len([t for t in c.teams if t.level == "senior"]) > 1
        ]


def _season_competition_ids(season: Season) -> list[str]:
    return [*season.competitions, *season.cup_competitions, *season.european_competitions]


def _report_groups(world: World) -> list[list[Competition]]:
    """Competitions that appear on one report together, so must be tellable apart."""
    if not world.seasons:
        return [list(world.competitions.values())]
    return [
        [world.competitions[c] for c in _season_competition_ids(s) if c in world.competitions]
        for s in world.seasons.values()
    ]


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise DataError(f"missing data file: {path}")
    with path.open(encoding="utf-8") as fh:
        loaded = yaml.safe_load(fh)
    if not isinstance(loaded, dict):
        raise DataError(f"{path} did not parse to a mapping")
    return loaded


def load_world(data_root: Path) -> World:
    """Read every data file under `data_root` and validate the whole graph."""
    data_root = Path(data_root)

    venues = _load_venues(data_root / "venues.yml")
    clubs, teams = _load_clubs(data_root / "clubs.yml")
    competitions = _load_competitions(data_root / "competitions")
    seasons = _load_seasons(data_root / "seasons")
    overrides = _load_travel_overrides(data_root / "travel_overrides.yml")

    world = World(
        data_root=data_root,
        venues=venues,
        clubs=clubs,
        teams=teams,
        competitions=competitions,
        seasons=seasons,
        travel_overrides=overrides,
        unverified_data=_unverified_data(data_root),
    )
    errors = validate_world(world)
    if errors:
        raise DataError("data validation failed:\n  - " + "\n  - ".join(errors))
    return world


_VERIFIABLE_FILES = {
    "clubs.yml": "club",
    "venues.yml": "venue",
    "travel_overrides.yml": "travel-time",
}


def _unverified_data(data_root: Path) -> list[str]:
    return [
        label
        for filename, label in _VERIFIABLE_FILES.items()
        if (data_root / filename).exists()
        and _read_yaml(data_root / filename).get("verified") is False
    ]


def _load_venues(path: Path) -> dict[str, Venue]:
    raw = _read_yaml(path)
    venues: dict[str, Venue] = {}
    for entry in raw.get("venues", []):
        venue = Venue.model_validate(entry)
        if venue.id in venues:
            raise DataError(f"duplicate venue id: {venue.id!r}")
        venues[venue.id] = venue
    if not venues:
        raise DataError(f"{path} declared no venues")
    return venues


def _load_clubs(path: Path) -> tuple[dict[str, Club], dict[str, Team]]:
    raw = _read_yaml(path)
    clubs: dict[str, Club] = {}
    teams: dict[str, Team] = {}
    for entry in raw.get("clubs", []):
        club = Club.model_validate(entry)
        if club.id in clubs:
            raise DataError(f"duplicate club id: {club.id!r}")
        for team in club.teams:
            team.club_id = club.id
            if team.id in teams:
                raise DataError(f"duplicate team id: {team.id!r}")
            teams[team.id] = team
        clubs[club.id] = club
    if not clubs:
        raise DataError(f"{path} declared no clubs")
    return clubs, teams


def _load_competitions(directory: Path) -> dict[str, Competition]:
    if not directory.is_dir():
        raise DataError(f"missing competitions directory: {directory}")
    competitions: dict[str, Competition] = {}
    for path in sorted(directory.glob("*.yml")):
        competition = Competition.model_validate(_read_yaml(path))
        if competition.id in competitions:
            raise DataError(f"duplicate competition id: {competition.id!r}")
        competitions[competition.id] = competition
    if not competitions:
        raise DataError(f"no competition files under {directory}")
    return competitions


def _load_seasons(directory: Path) -> dict[str, Season]:
    if not directory.is_dir():
        raise DataError(f"missing seasons directory: {directory}")
    seasons: dict[str, Season] = {}
    for path in sorted(directory.glob("*.yml")):
        season = Season.model_validate(_read_yaml(path))
        season.id = str(season.id)
        if season.id in seasons:
            raise DataError(f"duplicate season id: {season.id!r}")
        seasons[season.id] = season
    if not seasons:
        raise DataError(f"no season files under {directory}")
    return seasons


def _load_travel_overrides(path: Path) -> list[TravelOverride]:
    if not path.exists():
        return []
    raw = _read_yaml(path)
    return [TravelOverride.model_validate(e) for e in raw.get("overrides", [])]


def validate_world(world: World) -> list[str]:
    """Return every referential-integrity problem found, as readable strings.

    Returns rather than raises so `cli.py validate` can print the full list
    instead of stopping at the first one.
    """
    errors: list[str] = []

    for team in world.teams.values():
        if team.home_venue not in world.venues:
            errors.append(
                f"team {team.id!r} has home venue {team.home_venue!r}, which is not in venues.yml"
            )

    for venue in world.venues.values():
        lo, hi = NORWAY_LAT_RANGE
        if not lo <= venue.lat <= hi:
            errors.append(f"venue {venue.id!r} latitude {venue.lat} is outside Norway ({lo}-{hi})")
        lo, hi = NORWAY_LON_RANGE
        if not lo <= venue.lon <= hi:
            errors.append(f"venue {venue.id!r} longitude {venue.lon} is outside Norway ({lo}-{hi})")
        if venue.capacity <= 0:
            errors.append(f"venue {venue.id!r} has non-positive capacity {venue.capacity}")

    for competition in world.competitions.values():
        seen: set[str] = set()
        for team_id in competition.teams:
            if team_id not in world.teams:
                errors.append(f"competition {competition.id!r} lists unknown team {team_id!r}")
            if team_id in seen:
                errors.append(f"competition {competition.id!r} lists team {team_id!r} twice")
            seen.add(team_id)
            team = world.teams.get(team_id)
            if team is not None and team.gender != competition.gender:
                errors.append(
                    f"competition {competition.id!r} is {competition.gender} but team "
                    f"{team_id!r} is {team.gender}"
                )
        if len(competition.teams) != competition.team_count:
            errors.append(
                f"competition {competition.id!r} declares team_count={competition.team_count} "
                f"but lists {len(competition.teams)} teams"
            )
        if competition.min_rest_days < 1:
            errors.append(f"competition {competition.id!r} has min_rest_days < 1")
        errors.extend(_validate_cup_rounds(competition))
        errors.extend(_validate_european_rounds(competition))
        errors.extend(_validate_tie_venues(world, competition))

    errors.extend(_validate_european_cascade(world))
    errors.extend(_validate_main_tournaments(world))
    errors.extend(_validate_competition_colors(world))
    errors.extend(_validate_league_formats(world))
    errors.extend(_validate_competition_short_names(world))

    for season in world.seasons.values():
        if season.end <= season.start:
            errors.append(f"season {season.id!r} ends on or before it starts")
        for competition_id in season.competitions:
            competition = world.competitions.get(competition_id)
            if competition is None:
                errors.append(f"season {season.id!r} lists unknown competition {competition_id!r}")
                continue
            if competition.format != "league":
                errors.append(
                    f"season {season.id!r} lists {competition_id!r} under competitions, but it is "
                    f"a {competition.format} — cups belong under cup_competitions"
                )
            elif not competition.movable:
                errors.append(
                    f"season {season.id!r} lists {competition_id!r} under competitions (the "
                    f"solver-generated, movable list), but it is marked movable: false"
                )
            if competition.start is not None and competition.start < season.start:
                errors.append(
                    f"competition {competition_id!r} starts {competition.start}, before "
                    f"season {season.id!r} starts {season.start}"
                )
            if competition.end is not None and competition.end > season.end:
                errors.append(
                    f"competition {competition_id!r} ends {competition.end}, after "
                    f"season {season.id!r} ends {season.end}"
                )
        for competition_id in season.cup_competitions:
            competition = world.competitions.get(competition_id)
            if competition is None:
                errors.append(
                    f"season {season.id!r} lists unknown cup competition {competition_id!r}"
                )
            elif competition.format != "cup":
                errors.append(
                    f"season {season.id!r} lists {competition_id!r} under cup_competitions, but "
                    f"it is a {competition.format} — leagues belong under competitions"
                )
        for competition_id in season.european_competitions:
            competition = world.competitions.get(competition_id)
            if competition is None:
                errors.append(
                    f"season {season.id!r} lists unknown european competition {competition_id!r}"
                )
            elif competition.format != "european":
                errors.append(
                    f"season {season.id!r} lists {competition_id!r} under european_competitions, "
                    f"but it is a {competition.format}"
                )
        errors.extend(_validate_alternate_venues(world, season))
        errors.extend(_validate_paired_home_grounds(world, season))
        for blackout in season.venue_blackouts:
            if blackout.venue not in world.venues:
                errors.append(f"season {season.id!r} blacks out unknown venue {blackout.venue!r}")
        for blackout_range in season.venue_blackout_ranges:
            if blackout_range.venue not in world.venues:
                errors.append(
                    f"season {season.id!r} blacks out unknown venue {blackout_range.venue!r} "
                    f"(date range {blackout_range.start}..{blackout_range.end})"
                )
        errors.extend(_validate_blackout_range_scopes(world, season))
        errors.extend(_validate_fixed_requirements(world, season))
        errors.extend(_validate_full_round_requirements(world, season))
        errors.extend(_validate_rivalry_fixtures(world, season))
        errors.extend(_validate_higher_risk_matches(world, season))
        errors.extend(_validate_reserve_dates(season))
        for exemption in season.start_finish_exemptions:
            if exemption.team not in world.teams:
                errors.append(
                    f"season {season.id!r} has a start/finish exemption for unknown team "
                    f"{exemption.team!r}"
                )
        errors.extend(_validate_calendar_capacity(world, season))

    for override in world.travel_overrides:
        for venue_id in (override.a, override.b):
            if venue_id not in world.venues:
                errors.append(f"travel override references unknown venue {venue_id!r}")

    return errors


def _validate_tie_venues(world: World, competition: Competition) -> list[str]:
    named = [(r.id, t.team, t.venue) for r in competition.cup_rounds for t in r.ties]
    named += [
        (r.id, t.team, t.first_leg_venue) for r in competition.european_rounds for t in r.ties
    ]
    return [
        f"competition {competition.id!r} round {round_id!r} tie for {team!r} names unknown "
        f"venue {venue!r}"
        for round_id, team, venue in named
        if venue is not None and venue not in world.venues
    ]


def _validate_cup_rounds(competition: Competition) -> list[str]:
    """A cup must declare at least one round, with unique ids in a sane order.

    Cheap and structural: no round's whole possible range falls entirely
    before the previous round's. A window can still turn out too narrow once
    the previous round's actual placement is known — `schedule_cup` catches
    that.
    """
    errors: list[str] = []
    if competition.format != "cup":
        return errors
    if not competition.cup_rounds:
        errors.append(f"cup competition {competition.id!r} declares no cup_rounds")
        return errors

    seen_ids: set[str] = set()
    previous_round = None
    gap = max(competition.min_gap_days, 1)
    if "match_window_days" in competition.model_fields_set:
        errors.append(
            f"cup competition {competition.id!r} sets match_window_days, which only applies "
            f"to a league's fixtures — a cup round's span is its own window_start/window_end"
        )
    for round_ in competition.cup_rounds:
        if round_.id in seen_ids:
            errors.append(
                f"competition {competition.id!r} has duplicate cup round id {round_.id!r}"
            )
        seen_ids.add(round_.id)
        for team_id in round_.team_overrides:
            if team_id not in competition.teams:
                errors.append(
                    f"competition {competition.id!r} cup round {round_.id!r} overrides "
                    f"{team_id!r}, which is not one of its teams"
                )
        errors.extend(_validate_team_overrides(competition, round_, previous_round, gap))
        seen_teams: set[str] = set()
        for tie in round_.ties:
            where = f"competition {competition.id!r} cup round {round_.id!r} tie for {tie.team!r}"
            if tie.team not in competition.teams:
                errors.append(f"{where}: not one of the competition's teams")
            if tie.team in seen_teams:
                errors.append(f"{where}: listed twice")
            seen_teams.add(tie.team)
            if tie.opponent != "TBD" and tie.possible_opponents:
                errors.append(f"{where}: has both opponent and possible_opponents")
            if tie.venue and tie.home is not True:
                errors.append(f"{where}: venue is for a home tie")
        if previous_round is not None and round_.latest < previous_round.earliest:
            errors.append(
                f"competition {competition.id!r} cup round {round_.id!r} "
                f"({round_.earliest}..{round_.latest}) falls entirely before the previous "
                f"round {previous_round.id!r} ({previous_round.earliest}..{previous_round.latest})"
            )
        previous_round = round_
    return errors


def _validate_team_overrides(
    competition: Competition, round_: CupRound, previous_round: CupRound | None, gap: int
) -> list[str]:
    """An override may run later than a forced round's date (a club busy in
    Europe) but never before the round or the rest gap after the previous one;
    a windowed round also caps it at the window's end."""
    errors: list[str] = []
    floor = round_.earliest
    if previous_round is not None:
        floor = max(floor, previous_round.earliest + timedelta(days=gap))
    for team_id, day in round_.team_overrides.items():
        where = f"competition {competition.id!r} cup round {round_.id!r} override for {team_id!r}"
        if day < floor:
            errors.append(f"{where} ({day}) is before the earliest allowed date {floor}")
        elif not round_.is_forced and day > round_.latest:
            errors.append(f"{where} ({day}) is after the round's window end {round_.latest}")
    return errors


def _validate_european_rounds(competition: Competition) -> list[str]:
    """Structural check for a European competition's rounds: at least one,
    unique ids, sane order, and every `entrants` id belonging to the
    competition.

    Mirrors `_validate_cup_rounds`, plus `entrants` — a European
    competition's rounds don't all share one team list the way a cup's do.
    `_validate_main_tournament_rounds` covers a main tournament (espenhk/espenhk-hobby-projects#79) instead.
    """
    errors: list[str] = []
    if competition.format != "european":
        return errors
    if competition.is_main_tournament:
        return _validate_main_tournament_rounds(competition)
    if not competition.european_rounds:
        errors.append(f"european competition {competition.id!r} declares no european_rounds")
        return errors
    if competition.league_phase_matchdays or competition.knockout_rounds:
        errors.append(
            f"qualifying competition {competition.id!r} declares league_phase_matchdays or "
            f"knockout_rounds — set is_main_tournament: true, or move them out"
        )

    seen_ids: set[str] = set()
    previous_round = None
    for round_ in competition.european_rounds:
        if round_.id in seen_ids:
            errors.append(
                f"competition {competition.id!r} has duplicate european round id {round_.id!r}"
            )
        seen_ids.add(round_.id)
        seen_teams: set[str] = set()
        for tie in round_.ties:
            if tie.team not in competition.teams:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} lists entrant "
                    f"{tie.team!r}, which is not in the competition's teams"
                )
            if tie.team in seen_teams:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} lists {tie.team!r} twice"
                )
            seen_teams.add(tie.team)
            if tie.opponent != "TBD" and tie.possible_opponents:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} tie for {tie.team!r}: "
                    f"has both opponent and possible_opponents"
                )
            # A team's own day becomes a commitment, so it has to be one of the leg's (#268).
            for name, day, leg in (
                ("first_leg_date", tie.first_leg_date, round_.first_leg),
                ("second_leg_date", tie.second_leg_date, round_.second_leg),
            ):
                if day is not None and not leg.earliest <= day <= leg.latest:
                    errors.append(
                        f"competition {competition.id!r} round {round_.id!r} tie for "
                        f"{tie.team!r}: {name} {day} is outside the leg's "
                        f"{leg.earliest}..{leg.latest}"
                    )
        if previous_round is not None and round_.latest < previous_round.earliest:
            errors.append(
                f"competition {competition.id!r} european round {round_.id!r} "
                f"({round_.earliest}..{round_.latest}) falls entirely before the previous "
                f"round {previous_round.id!r} ({previous_round.earliest}..{previous_round.latest})"
            )
        previous_round = round_
    return errors


def _validate_european_cascade(world: World) -> list[str]:
    """Every `drop_to_competition`/`drop_to_round` pointer names an existing
    competition and round, in a different competition — a cascade always
    crosses into another UEFA competition, never loops within its own."""
    errors: list[str] = []
    for competition in world.competitions.values():
        if competition.format != "european":
            continue
        for round_ in competition.european_rounds:
            if round_.drop_to_competition is None:
                continue
            if round_.drop_to_competition == competition.id:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} drops into itself — "
                    f"drop_to_competition must name a different competition"
                )
                continue
            target = world.competitions.get(round_.drop_to_competition)
            if target is None:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} drops into unknown "
                    f"competition {round_.drop_to_competition!r}"
                )
                continue
            if target.format != "european":
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} drops into "
                    f"{round_.drop_to_competition!r}, which is a {target.format}, not european"
                )
                continue
            if round_.drop_to_round not in {r.id for r in target.european_rounds}:
                errors.append(
                    f"competition {competition.id!r} round {round_.id!r} drops into "
                    f"{round_.drop_to_competition!r} round {round_.drop_to_round!r}, which does "
                    f"not exist there"
                )
    return errors


def _validate_main_tournament_rounds(competition: Competition) -> list[str]:
    """Structural check for a main tournament's (espenhk/espenhk-hobby-projects#79) `league_phase_matchdays`
    and `knockout_rounds`: one of the two non-empty, ids unique within each
    list, and the same ordering sanity `_validate_cup_rounds` applies."""
    errors: list[str] = []
    if competition.european_rounds:
        errors.append(
            f"main tournament {competition.id!r} declares european_rounds — that's the "
            f"qualifying competition's shape; set is_main_tournament: false, or move them out"
        )
    if not competition.league_phase_matchdays and not competition.knockout_rounds:
        errors.append(
            f"main tournament {competition.id!r} declares neither league_phase_matchdays nor "
            f"knockout_rounds"
        )
        return errors

    seen_ids: set[str] = set()
    previous = None
    for matchday in competition.league_phase_matchdays:
        if matchday.id in seen_ids:
            errors.append(
                f"competition {competition.id!r} has duplicate league phase matchday id "
                f"{matchday.id!r}"
            )
        seen_ids.add(matchday.id)
        if previous is not None and matchday.latest < previous.earliest:
            errors.append(
                f"competition {competition.id!r} league phase matchday {matchday.id!r} "
                f"({matchday.earliest}..{matchday.latest}) falls entirely before the previous "
                f"matchday {previous.id!r} ({previous.earliest}..{previous.latest})"
            )
        previous = matchday

    previous_round = None
    for round_ in competition.knockout_rounds:
        if round_.id in seen_ids:
            errors.append(
                f"competition {competition.id!r} has duplicate knockout round id {round_.id!r}"
            )
        seen_ids.add(round_.id)
        if previous_round is not None and round_.latest < previous_round.earliest:
            errors.append(
                f"competition {competition.id!r} knockout round {round_.id!r} "
                f"({round_.earliest}..{round_.latest}) falls entirely before the previous round "
                f"{previous_round.id!r} ({previous_round.earliest}..{previous_round.latest})"
            )
        previous_round = round_
    return errors


def _validate_main_tournaments(world: World) -> list[str]:
    """Every `on_win_main` / `on_loss_main` id (#8) names an existing UEFA
    main tournament: a qualifying round only ever feeds a league phase."""
    errors: list[str] = []
    for competition in world.competitions.values():
        if competition.format != "european":
            continue
        for round_ in competition.european_rounds:
            for field_name in ("on_win_main", "on_loss_main"):
                target_id = getattr(round_, field_name)
                if target_id is None:
                    continue
                target = world.competitions.get(target_id)
                where = f"{competition.id!r} round {round_.id!r} {field_name}"
                if target is None:
                    errors.append(f"{where} names unknown competition {target_id!r}")
                elif target.format != "european" or not target.is_main_tournament:
                    errors.append(f"{where} names {target_id!r}, which is not a main tournament")
    return errors


def _validate_league_formats(world: World) -> list[str]:
    """Phases, play-offs and fixed round dates of every league (#15)."""
    errors: list[str] = []
    for competition in world.competitions.values():
        cid = competition.id
        regular = sum(p.rounds for p in competition.phases if p.kind == "regular")
        if competition.phases and regular != competition.rounds:
            errors.append(
                f"competition {cid!r} declares {regular} regular-phase rounds but plays "
                f"{competition.rounds}"
            )
        playoff_ids = [p.id for p in competition.playoff_rounds]
        if len(set(playoff_ids)) != len(playoff_ids):
            errors.append(f"competition {cid!r} has duplicate play-off ids")
        fixed = competition.fixed_round_dates
        if not fixed:
            continue
        if competition.format != "league":
            errors.append(f"competition {cid!r} is not a league but fixes round dates")
            continue
        rounds = [f.round for f in fixed]
        if len(set(rounds)) != len(rounds):
            errors.append(f"competition {cid!r} fixes the same round twice")
        ordered = sorted(fixed, key=lambda f: f.round)
        for f in ordered:
            if f.round > competition.rounds:
                errors.append(
                    f"competition {cid!r} fixes round {f.round}, beyond its {competition.rounds} rounds"
                )
        for earlier, later in zip(ordered, ordered[1:], strict=False):
            if later.date <= earlier.date:
                errors.append(
                    f"competition {cid!r}: round {later.round} ({later.date}) is not after "
                    f"round {earlier.round} ({earlier.date})"
                )
        reserved = {d for p in competition.playoff_rounds if p.reserves_league for d in p.dates}
        errors.extend(
            f"competition {cid!r} fixes round {f.round} on {f.date}, a play-off date"
            for f in fixed
            if f.date in reserved
        )
    return errors


def _validate_competition_colors(world: World) -> list[str]:
    """Every competition declares its own report colour (espenhk/espenhk-hobby-projects#77), and no two
    in one season share one — matching colours would be indistinguishable as dots
    on the season report's month calendar."""
    errors = [
        f"competition {c.id!r} has no color set"
        for c in world.competitions.values()
        if c.color is None
    ]
    return errors + _duplicates_within_seasons(world, "color")


def _validate_competition_short_names(world: World) -> list[str]:
    """Every competition declares its own short label: the report's cramped
    spots use it instead of the much longer full name."""
    errors = [
        f"competition {c.id!r} has no short_name set"
        for c in world.competitions.values()
        if c.short_name is None
    ]
    return errors + _duplicates_within_seasons(world, "short_name")


def _duplicates_within_seasons(world: World, field_name: str) -> list[str]:
    """Clashes on `field_name` between competitions of the same season; another
    season may reuse the value (#183)."""
    clashes: dict[tuple[str, tuple[str, ...]], None] = {}
    for group in _report_groups(world):
        by_value: dict[str, list[str]] = defaultdict(list)
        for competition in group:
            value = getattr(competition, field_name)
            if value is not None:
                by_value[value].append(competition.id)
        for value, ids in sorted(by_value.items()):
            if len(ids) > 1:
                clashes[value, tuple(sorted(ids))] = None
    return [
        f"competitions {', '.join(ids)} all use {field_name} {value!r} — "
        f"give each competition its own {field_name}"
        for value, ids in clashes
    ]


def _validate_fixed_requirements(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for requirement in season.fixed_requirements:
        if requirement.id in seen:
            errors.append(f"season {season.id!r} has duplicate requirement id {requirement.id!r}")
        seen.add(requirement.id)
        if requirement.home_team not in world.teams:
            errors.append(
                f"requirement {requirement.id!r} names unknown team {requirement.home_team!r}"
            )
        if requirement.competition not in world.competitions:
            errors.append(
                f"requirement {requirement.id!r} names unknown competition "
                f"{requirement.competition!r}"
            )
        elif requirement.home_team not in world.competitions[requirement.competition].teams:
            errors.append(
                f"requirement {requirement.id!r} wants {requirement.home_team!r} at home in "
                f"{requirement.competition!r}, but that team does not play in it"
            )
        window_start, window_end = season.start, season.end
        competition = world.competitions.get(requirement.competition)
        if competition is not None:
            window_start = competition.start or season.start
            window_end = competition.end or season.end
        if not window_start <= requirement.date <= window_end:
            errors.append(
                f"requirement {requirement.id!r} falls on {requirement.date}, outside the "
                f"{requirement.competition!r} window {window_start}..{window_end}"
            )
        if any(b.date == requirement.date for b in season.global_blackouts):
            errors.append(
                f"requirement {requirement.id!r} demands a match on {requirement.date}, which is "
                f"also a global blackout — these cannot both hold"
            )
        if any(
            r.start <= requirement.date <= r.end and _range_applies(r, competition)
            for r in season.global_blackout_ranges
        ):
            errors.append(
                f"requirement {requirement.id!r} demands a match on {requirement.date}, which "
                f"falls inside a global blackout range — these cannot both hold"
            )
    return errors


def _validate_reserve_dates(season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[date] = set()
    required = {r.date for r in season.fixed_requirements if r.hard} | {
        r.date for r in season.full_round_requirements if r.hard
    }
    for reserve in season.reserve_dates:
        if reserve.date in seen:
            errors.append(f"reserve date {reserve.date} is listed twice")
        seen.add(reserve.date)
        if not season.start <= reserve.date <= season.end:
            errors.append(
                f"reserve date {reserve.date} is outside the season {season.start}..{season.end}"
            )
        if reserve.date in season.blacked_out_dates:
            errors.append(f"reserve date {reserve.date} is also a global blackout")
        if reserve.date in required:
            errors.append(f"reserve date {reserve.date} is also a hard required match date")
    return errors


def _range_applies(blackout_range: GlobalBlackoutRange, competition: Competition | None) -> bool:
    """Whether a blackout range bites `competition`; an unscoped range always
    does, and any range does when the competition is unknown."""
    if competition is None or not blackout_range.is_scoped:
        return True
    return blackout_range.applies_to(competition)


def _validate_alternate_venues(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    for team_id, venues in season.alternate_venues.items():
        where = f"season {season.id!r}: alternate_venues of {team_id!r}"
        team = world.teams.get(team_id)
        if team is None:
            errors.append(f"{where}: unknown team")
            continue
        for venue_id in venues:
            if venue_id not in world.venues:
                errors.append(f"{where}: unknown venue {venue_id!r}")
        if team.home_venue in venues:
            errors.append(f"{where}: {team.home_venue!r} is already its home venue")
        if len(set(venues)) != len(venues):
            errors.append(f"{where}: a venue is listed twice")
        # The choice of ground looks at blackouts only, so no other team may be
        # able to take the one it falls back from (#244).
        sharing = sorted(
            other.id
            for other in world.teams.values()
            if other.id != team_id
            and (
                other.home_venue == team.home_venue
                or team.home_venue in season.alternate_venues.get(other.id, ())
            )
        )
        if sharing:
            errors.append(f"{where}: its home venue is also used by {', '.join(sharing)}")
    return errors


def _validate_paired_home_grounds(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for pair in season.paired_home_grounds:
        where = f"season {season.id!r}: paired_home_grounds of {pair.home_team!r}"
        teams = (pair.home_team, pair.away_team, pair.with_home_team, pair.with_away_team)
        errors.extend(f"{where}: unknown team {t!r}" for t in teams if t not in world.teams)
        if pair.venue not in world.venues:
            errors.append(f"{where}: unknown venue {pair.venue!r}")
        if pair.home_team == pair.away_team or pair.with_home_team == pair.with_away_team:
            errors.append(f"{where}: a fixture needs two different teams")
        # One ground per fixture, so the order of the entries never matters.
        if (pair.home_team, pair.away_team) in seen:
            errors.append(f"{where}: the fixture is paired twice")
        seen.add((pair.home_team, pair.away_team))
    return errors


def _validate_blackout_range_scopes(world: World, season: Season) -> list[str]:
    scoped: list[tuple[str, GlobalBlackoutRange | DiscouragedRange]] = [
        ("global blackout", r) for r in season.global_blackout_ranges
    ] + [("discouraged", r) for r in season.discouraged_ranges]
    return [
        f"{kind} range {r.start}..{r.end} names unknown competition {competition_id!r}"
        for kind, r in scoped
        for competition_id in r.competitions
        if competition_id not in world.competitions
    ]


def _validate_full_round_requirements(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for requirement in season.full_round_requirements:
        if requirement.id in seen:
            errors.append(
                f"season {season.id!r} has duplicate full-round requirement id {requirement.id!r}"
            )
        seen.add(requirement.id)
        competition = world.competitions.get(requirement.competition)
        if competition is None:
            errors.append(
                f"full-round requirement {requirement.id!r} names unknown competition "
                f"{requirement.competition!r}"
            )
            continue
        if competition.format != "league":
            errors.append(
                f"full-round requirement {requirement.id!r} names {requirement.competition!r}, "
                f"which is a {competition.format}, not a league"
            )
        window_start = competition.start or season.start
        window_end = competition.end or season.end
        if not window_start <= requirement.date <= window_end:
            errors.append(
                f"full-round requirement {requirement.id!r} falls on {requirement.date}, outside "
                f"the {requirement.competition!r} window {window_start}..{window_end}"
            )
        if any(b.date == requirement.date for b in season.global_blackouts):
            errors.append(
                f"full-round requirement {requirement.id!r} demands a round on "
                f"{requirement.date}, which is also a global blackout — these cannot both hold"
            )
        if any(
            r.start <= requirement.date <= r.end and _range_applies(r, competition)
            for r in season.global_blackout_ranges
        ):
            errors.append(
                f"full-round requirement {requirement.id!r} demands a round on "
                f"{requirement.date}, which falls inside a global blackout range — these cannot "
                f"both hold"
            )
    return errors


def _validate_higher_risk_matches(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    leagues = [world.competitions[c] for c in season.competitions if c in world.competitions]
    for pairing in season.higher_risk_matches:
        home, away = pairing.home_team, pairing.away_team
        label = f"season {season.id!r} higher-risk match {home!r} v {away!r}"
        unknown = [t for t in (home, away) if t not in world.teams]
        if unknown:
            errors.extend(f"{label} names unknown team {t!r}" for t in unknown)
            continue
        if home == away:
            errors.append(f"{label} pairs a team with itself")
        elif not any(home in c.teams and away in c.teams for c in leagues):
            errors.append(f"{label}: the two teams share no league this season")
        if seen.intersection(pairing.orientations):
            errors.append(f"{label} is listed twice")
        seen.update(pairing.orientations)
    return errors


def _validate_rivalry_fixtures(world: World, season: Season) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for fixture in season.rivalry_fixtures:
        if fixture.id in seen:
            errors.append(f"season {season.id!r} has duplicate rivalry fixture id {fixture.id!r}")
        seen.add(fixture.id)
        competition = world.competitions.get(fixture.competition)
        if competition is None:
            errors.append(
                f"rivalry fixture {fixture.id!r} names unknown competition {fixture.competition!r}"
            )
            continue
        for team_id in (fixture.team_even_year_home, fixture.team_odd_year_home):
            if team_id not in world.teams:
                errors.append(f"rivalry fixture {fixture.id!r} names unknown team {team_id!r}")
            elif team_id not in competition.teams:
                errors.append(
                    f"rivalry fixture {fixture.id!r} names {team_id!r}, which does not play in "
                    f"{fixture.competition!r}"
                )
        window_start = competition.start or season.start
        window_end = competition.end or season.end
        if not window_start <= fixture.date <= window_end:
            errors.append(
                f"rivalry fixture {fixture.id!r} falls on {fixture.date}, outside the "
                f"{fixture.competition!r} window {window_start}..{window_end}"
            )
    return errors


def _validate_calendar_capacity(world: World, season: Season) -> list[str]:
    """Catch a league with fewer usable round slots than rounds. Cup weekends
    need the resolved cups, so `cli.py validate` checks those via the planner."""
    errors: list[str] = []
    calendar = build_calendar(world, season)
    for competition_id in season.competitions:
        competition = world.competitions.get(competition_id)
        if competition is None or competition.format != "league":
            continue
        scoped = calendars_by_competition(calendar, [competition])[competition.id]
        slots = candidate_slots(season, competition, scoped)
        usable = max_compatible_slots(slots, competition.min_gap_days)
        if usable < competition.rounds:
            window_start = competition.start or season.start
            window_end = competition.end or season.end
            errors.append(
                f"{competition_id!r} has {usable} usable round slots in "
                f"{window_start}..{window_end} but needs {competition.rounds} "
                f"(slots at least {competition.min_gap_days} days apart, after blackouts) — "
                f"widen the window, declare `extra_round_slots`, or reduce rounds"
            )
    return errors


__all__ = [
    "DataError",
    "FixedRequirement",
    "World",
    "load_world",
    "validate_world",
]
