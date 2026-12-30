"""Pydantic models mirroring the YAML files under /data/.

Pure data containers — no scheduling logic, no I/O. `loader.py` reads the YAML
into these and cross-checks referential integrity; everything downstream works
off the validated result and never touches the raw YAML.

The shape is deliberately wider than needed: `Team.level` makes reserve sides a
data edit rather than a refactor, and `Competition.format` discriminates so cups
sit alongside leagues without disturbing the league path.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from functools import cached_property
from itertools import combinations_with_replacement
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Gender = Literal["men", "women"]
TeamLevel = Literal["senior", "second", "youth"]
Surface = Literal["grass", "artificial", "hybrid"]
CompetitionFormat = Literal["league", "cup", "european"]

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Rough bounding box for mainland Norway, used by the data validator to catch
# swapped or mistyped coordinates.
NORWAY_LAT_RANGE = (57.0, 72.0)
NORWAY_LON_RANGE = (4.0, 32.0)


def minutes(kickoff: str) -> int:
    """A `HH:MM` kickoff as minutes after midnight."""
    hours, _, mins = kickoff.partition(":")
    return int(hours) * 60 + int(mins)


def _validate_hh_mm(v: str | None) -> str | None:
    """Shared 24h `HH:MM` check for every kickoff-time field."""
    if v is None:
        return v
    hour, sep, minute = v.partition(":")
    if sep != ":" or not (hour.isdigit() and minute.isdigit()):
        raise ValueError(f"kickoff_time {v!r} must be 24h HH:MM")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError(f"kickoff_time {v!r} must be 24h HH:MM")
    return v


class Venue(BaseModel):
    id: str
    name: str
    city: str
    lat: float
    lon: float
    capacity: int
    surface: Surface = "grass"


class Team(BaseModel):
    id: str
    gender: Gender
    level: TeamLevel = "senior"
    home_venue: str

    # Filled in by the loader once the owning club is known, so a Team can be
    # passed around on its own without dragging the club along.
    club_id: str = ""


class Club(BaseModel):
    id: str
    name: str
    short_name: str
    city: str
    # Fills the club's team markers in the report. One colour per club, not per
    # team, so a dual club's men's and women's markers always match.
    color: str
    teams: list[Team]

    @field_validator("color")
    @classmethod
    def _color_is_hex(cls, v: str) -> str:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            raise ValueError(f"club color {v!r} must be a 6-digit hex code, e.g. '#c0392b'")
        return v.lower()


RoundGranularity = Literal["week", "month", "quarter"]


class _DateSpec(BaseModel):
    """Shared mechanics for a date that may still be imprecise (espenhk/espenhk-hobby-projects#30).

    A near-term date may be confirmed (`forced_date`); a distant one is known
    only to the week, month or quarter (`window_start`/`window_end`, with
    `granularity` recording which). Exactly one of the two must be set, so
    narrowing a window once the real date is announced is a data edit.

    Carries no identity of its own: `_ScheduledRound` adds that for a whole
    round, while `EuropeanLeg` uses this bare — a leg is "first" or "second"
    within its `EuropeanRound`.
    """

    forced_date: date | None = None
    window_start: date | None = None
    window_end: date | None = None
    granularity: RoundGranularity | None = None

    @model_validator(mode="after")
    def _forced_xor_window(self) -> _DateSpec:
        has_forced = self.forced_date is not None
        has_window = self.window_start is not None or self.window_end is not None
        if has_forced and has_window:
            raise ValueError("set forced_date OR a window, not both")
        if not has_forced and not has_window:
            raise ValueError("needs either forced_date or a window")
        if has_window and (self.window_start is None or self.window_end is None):
            raise ValueError("a window needs both window_start and window_end")
        if has_window and self.window_end < self.window_start:
            raise ValueError(
                f"window_end ({self.window_end}) is before window_start ({self.window_start})"
            )
        return self

    @property
    def is_forced(self) -> bool:
        return self.forced_date is not None

    @property
    def earliest(self) -> date:
        """The earliest date this could conceivably land on."""
        return self.forced_date if self.forced_date is not None else self.window_start

    @property
    def latest(self) -> date:
        """The latest date this could conceivably land on."""
        return self.forced_date if self.forced_date is not None else self.window_end


class _ScheduledRound(_DateSpec):
    """`_DateSpec` plus the identity a whole round needs.

    One date (or window) for the round, unlike `EuropeanRound`, which needs
    one per leg of a two-legged tie.
    """

    id: str
    name: str
    note: str = ""


class CupTie(BaseModel):
    """What the draw has said about one team's tie in a `CupRound` (#275). The
    round still sets the date; an opponent is a name only."""

    model_config = ConfigDict(extra="forbid")

    team: str
    opponent: str = "TBD"
    # Who the winner of a tie still to be played can be.
    possible_opponents: list[str] = Field(default_factory=list)
    home: bool | None = None
    # A `Venue.id`, for a home tie away from the team's own ground.
    venue: str | None = None
    # The name of an away ground, as the fixture list gives it.
    ground: str | None = None

    def opponent_label(self) -> str:
        return " or ".join(self.possible_opponents) or self.opponent


class CupRound(_ScheduledRound):
    """One round of a knockout cup: when it may be played, not who plays whom.

    Pairings are drawn round by round, so this only describes *when*;
    `rounds/cup_schedule.py` resolves it to a per-team date.

    A windowed round resolves to one date for every entrant, on
    `preferred_weekday` when the window offers it. `team_overrides` pins a
    team elsewhere, e.g. a later date for a club busy in Europe.
    """

    preferred_weekday: Weekday = "wednesday"
    team_overrides: dict[str, date] = Field(default_factory=dict)
    # Chance an entrant gets through this round; `None` falls back to the
    # competition's `advance_probability` (#8). Set high on early rounds a
    # top-flight side plays against lower divisions.
    advance_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    # Teams known to have reached this round: their commitment for it, and for
    # every round before it, is certain (#8).
    reached_teams: list[str] = Field(default_factory=list)
    ties: list[CupTie] = Field(default_factory=list)
    # When the draw that names the opponents is made (#275).
    draw_date: date | None = None


class EuropeanLeg(_DateSpec):
    """One leg's date (or window) within a two-legged `EuropeanRound`.

    UEFA schedules first legs on one window and second legs on another — two
    separate dates, not one span covering both, so the domestic scheduler need
    only clear each leg date plus `min_rest_days`, leaving the days between
    free for a league match (a Thu-Sun-Thu week).
    """


EuropeanHomeLeg = Literal["first", "second"]
# `mini_tournament` is played at one host within days, `knockout` belongs to the
# tournament proper: neither is a two-legged qualifying tie (#188).
EuropeanStage = Literal["qualifying", "mini_tournament", "knockout"]


class EuropeanTie(BaseModel):
    """One entrant's specific two-legged tie within a `EuropeanRound`.

    More than one of a competition's teams can enter the same round, each
    against a different opponent, so opponent and home/away are per-tie.
    `opponent` stays `"TBD"` while it depends on another fixture in the draw
    (espenhk/espenhk-hobby-projects#32), and `home_leg` is `None` when even that isn't settled.
    """

    # A misspelt key would otherwise be dropped without a word (#268).
    model_config = ConfigDict(extra="forbid")

    team: str
    opponent: str = "TBD"
    home_leg: EuropeanHomeLeg | None = None
    # Who the draw can still give, shown instead of `opponent` (#268).
    possible_opponents: list[str] = Field(default_factory=list)
    # A league-phase pair has two opponents; `opponent` is then the first leg's (#268).
    second_leg_opponent: str | None = None
    # This team's own day, where the round's window covers more than one (#268).
    first_leg_date: date | None = None
    second_leg_date: date | None = None
    # A `Venue.id`, for a home first leg away from the team's own ground.
    first_leg_venue: str | None = None
    # Chance this team wins the tie (#8); the outcome tree weights its win and
    # loss branches by it.
    win_probability: float = Field(default=0.5, ge=0.0, le=1.0)
    # The team is known to be in this round, so it and every earlier round of
    # its path are certain.
    reached: bool = False
    # Chance the team gets this place at all, on the round it enters by: a
    # cup-winner slot before the final. Otherwise it enters by `otherwise_*`, or
    # not at all (#192).
    entry_probability: float = Field(default=1.0, ge=0.0, le=1.0)
    otherwise_competition: str | None = None
    otherwise_round: str | None = None
    # The day `entry_probability` is settled, such as the cup final (#280).
    entry_decided: date | None = None

    @model_validator(mode="after")
    def _otherwise_is_paired(self) -> EuropeanTie:
        if (self.otherwise_competition is None) != (self.otherwise_round is None):
            raise ValueError(
                f"tie for {self.team!r}: otherwise_competition and otherwise_round must be "
                f"set together, or not at all"
            )
        if self.otherwise_competition is not None and self.entry_probability >= 1.0:
            raise ValueError(f"tie for {self.team!r}: otherwise_* needs entry_probability below 1")
        if self.entry_decided is not None and self.entry_probability >= 1.0:
            raise ValueError(
                f"tie for {self.team!r}: entry_decided needs entry_probability below 1"
            )
        return self

    def leg_dates(self, resolved: tuple[date, date]) -> tuple[date, date]:
        first, second = resolved
        return self.first_leg_date or first, self.second_leg_date or second

    def opponent_label(self, leg: str | None) -> str:
        if self.possible_opponents:
            return " or ".join(self.possible_opponents)
        if leg == "second" and self.second_leg_opponent is not None:
            return self.second_leg_opponent
        return self.opponent


class EuropeanRound(BaseModel):
    """One qualifying round of a UEFA competition, for the Norwegian team(s)
    entered in it (espenhk/espenhk-hobby-projects#29, espenhk/espenhk-hobby-projects#32).

    Unlike a cup round, not every team on the competition enters every round —
    a Champions League runner-up enters at the third qualifying round while
    the champion enters at the play-off — so `ties` names which of
    `Competition.teams` play this one.

    `drop_to_competition`/`drop_to_round` model the cascade: where an entrant
    losing here lands instead. Both are `None` when a loss has no further
    *qualifying* round to model: the team is out, or `on_loss_main` sends it
    into a main tournament's league phase.

    Outcomes are unknown ahead of time, so `rounds/european_schedule.py` builds
    an outcome tree from these edges and weights each branch by the tie's
    `win_probability` (#8). Once a result is known, set the tie's `reached`,
    or delete the rounds on the branch not taken.
    """

    id: str
    name: str
    first_leg: EuropeanLeg
    second_leg: EuropeanLeg
    draw_date: date | None = None
    # A play-off round counts as qualifying.
    stage: EuropeanStage = "qualifying"
    ties: list[EuropeanTie] = Field(default_factory=list)
    note: str = ""
    drop_to_competition: str | None = None
    drop_to_round: str | None = None
    # Where a winner / loser of this round goes when it is straight into a main
    # tournament's league phase rather than another qualifying round (#8).
    # Without them a win continues to the team's next round in this
    # competition, and a loss is elimination unless `drop_to_*` says otherwise.
    on_win_main: str | None = None
    on_loss_main: str | None = None

    @model_validator(mode="after")
    def _loss_has_one_destination(self) -> EuropeanRound:
        if self.on_loss_main is not None and self.drop_to_competition is not None:
            raise ValueError(
                f"european round {self.id!r}: a loss goes either to drop_to_* or on_loss_main, "
                f"not both"
            )
        return self

    @model_validator(mode="after")
    def _drop_to_is_paired(self) -> EuropeanRound:
        has_competition = self.drop_to_competition is not None
        has_round = self.drop_to_round is not None
        if has_competition != has_round:
            raise ValueError(
                f"european round {self.id!r}: drop_to_competition and drop_to_round must be "
                f"set together, or not at all"
            )
        return self

    @property
    def entrants(self) -> list[str]:
        return [tie.team for tie in self.ties]

    @property
    def earliest(self) -> date:
        """The earliest date this round (either leg) could conceivably land on."""
        return min(self.first_leg.earliest, self.second_leg.earliest)

    @property
    def latest(self) -> date:
        """The latest date this round (either leg) could conceivably land on."""
        return max(self.first_leg.latest, self.second_leg.latest)


class EuropeanMatchday(_ScheduledRound):
    """One league-phase matchday of a UEFA main tournament (espenhk/espenhk-hobby-projects#79) — a single
    date (or window), like a `CupRound`, since a matchday is one fixture per
    team rather than a two-legged tie."""


class MainTournamentRound(BaseModel):
    """One knockout round of a UEFA main tournament, following the league
    phase (espenhk/espenhk-hobby-projects#79).

    Two legs, like `EuropeanRound`, except the final: `second_leg` is `None`
    for a single-match round, and `venue_name` then names where it's played,
    since UEFA fixes a final's venue years ahead of either finalist. That
    venue is freeform text, not a `Venue.id` — it's almost always outside
    Norway, and there's no reason to carry foreign stadium coordinates just to
    print a name.
    """

    id: str
    name: str
    first_leg: EuropeanLeg
    second_leg: EuropeanLeg | None = None
    venue_name: str | None = None
    note: str = ""
    # Chance of getting through this round; `None` uses the competition's (#8).
    advance_probability: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _venue_only_for_single_match(self) -> MainTournamentRound:
        if self.venue_name is not None and self.second_leg is not None:
            raise ValueError(
                f"main tournament round {self.id!r}: venue_name is only meaningful for a "
                f"single-match round (omit second_leg) — a two-legged tie has no one shared venue"
            )
        return self

    @property
    def earliest(self) -> date:
        """The earliest date this round could conceivably land on."""
        if self.second_leg is None:
            return self.first_leg.earliest
        return min(self.first_leg.earliest, self.second_leg.earliest)

    @property
    def latest(self) -> date:
        """The latest date this round could conceivably land on."""
        if self.second_leg is None:
            return self.first_leg.latest
        return max(self.first_leg.latest, self.second_leg.latest)


class RoundLayout(BaseModel):
    """How a league's round is laid out: the kickoffs of its matches on the
    preferred weekday, a hard shape (#249), and the matches wanted on other days.
    """

    early_kickoff_time: str
    main_kickoff_time: str
    late_kickoff_time: str
    # Each off day and the kickoff of a match played on it.
    off_days: dict[Weekday, str] = Field(default_factory=dict)
    off_day_matches: int = Field(default=2, ge=0)

    @field_validator("off_days")
    @classmethod
    def _off_day_times_are_hh_mm(cls, v: dict[str, str]) -> dict[str, str]:
        for kickoff in v.values():
            _validate_hh_mm(kickoff)
        return v

    @field_validator("early_kickoff_time", "main_kickoff_time", "late_kickoff_time")
    @classmethod
    def _times_are_hh_mm(cls, v: str) -> str:
        _validate_hh_mm(v)
        return v

    def main_day_fault(self, kickoffs: list[str], moved: int = 0) -> str | None:
        """What is wrong with the kickoffs of a round's main-day matches, or None.

        One match takes the main time, two add the early one and three the late
        one. Four or more have exactly one late, at least one early and more at
        the main time than at the early one. Up to `moved` matches taken out of the round may
        be the ones that would complete the shape.
        """
        early, main, late = (
            self.early_kickoff_time,
            self.main_kickoff_time,
            self.late_kickoff_time,
        )

        def shaped(times: list[str]) -> bool:
            n = len(times)
            counts = (times.count(early), times.count(main), times.count(late))
            if n == 1:
                return counts == (0, 1, 0)
            if n == 2:
                return counts == (1, 1, 0)
            early_count, main_count, late_count = counts
            if sum(counts) != n or late_count != 1 or early_count < 1:
                return False
            return main_count > early_count if n > 3 else main_count == 1

        if any(
            shaped([*kickoffs, *missing])
            for extra in range(moved + 1)
            for missing in combinations_with_replacement((early, main, late), extra)
        ):
            return None
        n = len(kickoffs)
        found = ", ".join(f"{kickoffs.count(t)} at {t}" for t in sorted(set(kickoffs)))
        wanted = (
            f"1 at {main}"
            if n == 1
            else f"1 at {early} and 1 at {main}"
            if n == 2
            else f"1 each at {early}, {main} and {late}"
            if n == 3
            else f"1 at {late}, at least 1 at {early} and more at {main} than at {early}"
        )
        return f"{found}; wanted {wanted}"


class LeaguePhase(BaseModel):
    """One stretch of a league's rounds: the regular double round-robin, or a
    split after it. `rounds` counts the rounds in this phase; the regular
    phases must add up to the league's double round-robin, and a split's
    rounds come on top. A league with no declared phases is one regular phase.

    A split phase is recorded, not generated: its pairings depend on the
    regular-season table, so only the dates it occupies are planned (#15).
    """

    kind: Literal["regular", "split"] = "regular"
    rounds: int
    label: str = ""

    @field_validator("rounds")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("a phase needs at least one round")
        return v


PlayoffKind = Literal["relegation_playoff", "promotion_playoff", "championship_playoff"]


class PlayoffRound(BaseModel):
    """Dates reserved for a play-off after (or between) the league rounds.

    `reserves_league` is False when the dates belong to another division's
    teams and are listed for the frame only. A reserved date is never used by
    a regular-season round, wherever it falls (#15).
    """

    id: str
    kind: PlayoffKind = "relegation_playoff"
    label: str
    dates: list[date]
    reserves_league: bool = True
    # Where the date was confirmed, e.g. an NFF page.
    source: str = ""

    @field_validator("dates")
    @classmethod
    def _has_dates(cls, v: list[date]) -> list[date]:
        if not v:
            raise ValueError("a play-off round needs at least one date")
        return sorted(set(v))


class FixedRoundDate(BaseModel):
    """A round whose date is fixed from outside, typically by the broadcaster.

    `round` is 1-based. The round sits in the slot holding `date` and every
    match of it is played that day (#15).
    """

    round: int
    date: date
    reason: str = ""

    @field_validator("round")
    @classmethod
    def _round_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("round is 1-based")
        return v


class Competition(BaseModel):
    """A league or a cup. `format` discriminates the two.

    A league's fixtures are generated and dated by the solver; a cup's rounds
    are real-world fixed dates the solver schedules around.
    """

    id: str
    name: str
    season: int
    gender: Gender
    format: CompetitionFormat = "league"

    # Short label used everywhere the report is cramped; headings and the
    # legend fall back to `name`. `None` until set, which the loader requires
    # of the shipped data.
    short_name: str | None = None

    # This competition's colour for the report's dots and tags (espenhk/espenhk-hobby-projects#77). Declared in
    # the data rather than cycled through a palette, so the mapping stays
    # stable across renders and the loader can catch two competitions sharing
    # one. `None` falls back to a neutral grey.
    color: str | None = None

    @field_validator("color")
    @classmethod
    def _color_is_hex(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            raise ValueError(f"competition color {v!r} must be a 6-digit hex code, e.g. '#c0392b'")
        return v.lower()

    # Whether the solver may place this competition's fixtures, or must
    # schedule *around* its given dates (espenhk/espenhk-hobby-projects#31). Explicit rather than inferred
    # from `format` so the flag is visible in the data itself.
    movable: bool = True

    rounds_per_pairing: int = 2
    team_count: int
    teams: list[str]

    # Narrower fixture window than the season's outer envelope, e.g. Toppserien
    # finishing well before Eliteserien. None uses the season's start/end.
    start: date | None = None
    end: date | None = None

    preferred_weekday: Weekday = "sunday"
    # A European competition's real match nights, most preferred first: a
    # windowed leg resolves to the first of these it contains (espenhk/espenhk-hobby-projects#112).
    matchday_weekdays: list[Weekday] = Field(default_factory=list)
    # Days strictly between two of a team's matchdays, counting neither:
    # Thursday to Sunday is two.
    min_rest_days: int = 2
    match_window_days: int = 3
    comfortable_rest_days: int = 5
    # Rounds from one meeting of two teams to the next, below which `rematch_gap` penalises (#190).
    min_rematch_gap_rounds: int = Field(default=4, ge=1)
    weights: dict[str, float] = Field(default_factory=dict)
    # Road hours home from which a late Sunday kickoff is penalised (#137).
    long_travel_hours: float = 4.0

    # The whole final round plays at this one time, so no team gains an edge
    # from kicking off after its rivals. Forced by `resolve_round_pins` and
    # checked by `FinalRoundSameSlot`.
    final_round_kickoff_time: str = "18:00"

    # Candidate kickoff times for a non-final-round match, earliest first.
    kickoff_slots: list[str] = Field(default_factory=lambda: ["14:00", "18:00", "20:00"])

    @field_validator("final_round_kickoff_time")
    @classmethod
    def _final_round_kickoff_time_is_hh_mm(cls, v: str) -> str:
        _validate_hh_mm(v)
        return v

    @field_validator("kickoff_slots")
    @classmethod
    def _kickoff_slots_are_hh_mm(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("kickoff_slots must not be empty")
        for slot in v:
            _validate_hh_mm(slot)
        return v

    # Regular season plus an optional split; empty means one regular phase.
    phases: list[LeaguePhase] = Field(default_factory=list)

    # Play-off dates that stay clear of regular-season rounds (#15).
    playoff_rounds: list[PlayoffRound] = Field(default_factory=list)

    # Rounds whose date is fixed from outside, e.g. by TV (#15).
    fixed_round_dates: list[FixedRoundDate] = Field(default_factory=list)

    # Most matches of one round on a weekday, e.g. {saturday: 2, sunday: 5,
    # monday: 1}. A weekday not listed is unlimited. The final round and fixed
    # rounds are played on one date and exempt (#15).
    day_quota: dict[Weekday, int] = Field(default_factory=dict)

    # Where the format (phases, play-offs) was confirmed.
    format_source: str = ""

    @field_validator("day_quota")
    @classmethod
    def _quota_not_negative(cls, v: dict[str, int]) -> dict[str, int]:
        if any(n < 0 for n in v.values()):
            raise ValueError("day_quota entries must not be negative")
        return v

    # `None` leaves every kickoff to `kickoff_slots` and the layout rules silent.
    round_layout: RoundLayout | None = None

    # An Eliteserien and a Toppserien kickoff on one day closer than this count
    # against `kickoffs_apart`, up to the cap in points for the day (#247).
    kickoffs_apart_minutes: int = Field(default=120, ge=0)
    kickoffs_apart_daily_cap: float = Field(default=3.0, ge=0.0)

    @model_validator(mode="after")
    def _off_days_are_not_the_main_day(self) -> Competition:
        if self.round_layout and self.preferred_weekday in self.round_layout.off_days:
            raise ValueError("round_layout.off_days must not hold the preferred weekday")
        return self

    # Cup-only: the real-world rounds this competition's teams are entered
    # into, in playing order.
    cup_rounds: list[CupRound] = Field(default_factory=list)

    # European-only: the UEFA qualifying rounds this competition's Norwegian
    # entrant(s) play, in playing order (espenhk/espenhk-hobby-projects#29). Empty for a main tournament,
    # which uses `league_phase_matchdays`/`knockout_rounds` instead.
    european_rounds: list[EuropeanRound] = Field(default_factory=list)

    # Separates a UEFA competition's qualifying rounds from its main
    # tournament (espenhk/espenhk-hobby-projects#79). Explicit rather than inferred from which field group
    # is populated, same reasoning as `movable`.
    is_main_tournament: bool = False

    # Main-tournament-only: every league-phase matchday of the competition. Who
    # plays them comes from the qualifying rounds' `on_win_main`/`on_loss_main`.
    league_phase_matchdays: list[EuropeanMatchday] = Field(default_factory=list)

    # Main-tournament-only: the knockout rounds following the league phase, in
    # playing order.
    knockout_rounds: list[MainTournamentRound] = Field(default_factory=list)

    # Chance of getting through a cup round or a main tournament stage that
    # does not set its own (#8). 0.5 suits a bracket of equals; early rounds
    # against lower divisions override it.
    advance_probability: float = Field(default=0.5, ge=0.0, le=1.0)

    @property
    def day_quota_exempt_rounds(self) -> frozenset[int]:
        """Round indexes played on a single date, which `day_quota` cannot
        split: the final round and any round with a fixed date."""
        return frozenset({self.rounds - 1, *(f.round - 1 for f in self.fixed_round_dates)})

    @property
    def min_gap_days(self) -> int:
        """Calendar days required between two matches: `min_rest_days` full
        rest days, plus the two matchdays themselves that bookend them."""
        return self.min_rest_days + 1

    @property
    def comfortable_gap_days(self) -> int:
        """Calendar-day equivalent of `comfortable_rest_days`, on the same
        matchday-inclusive footing as `min_gap_days`."""
        return self.comfortable_rest_days + 1

    @field_validator("rounds_per_pairing")
    @classmethod
    def _at_least_one_round(cls, v: int) -> int:
        if v < 1:
            raise ValueError("rounds_per_pairing must be at least 1")
        return v

    @model_validator(mode="after")
    def _window_is_ordered(self) -> Competition:
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError(f"{self.id}: end ({self.end}) is before start ({self.start})")
        return self

    @model_validator(mode="after")
    def _non_league_is_not_movable(self) -> Competition:
        """A cup or European competition claiming `movable: true` is a data
        error: the solver never dates its fixtures, so the flag would be
        lying. A league may still set `movable: false` deliberately."""
        if self.format != "league" and self.movable:
            raise ValueError(
                f"{self.id}: a {self.format} competition cannot be movable — the solver never "
                f"generates or dates its fixtures, so set movable: false"
            )
        return self

    @property
    def rounds(self) -> int:
        """Total rounds — (n-1) per leg for an even league, n for an odd one
        (bye rounds); for a cup or European competition, the number of
        real-world rounds tracked."""
        if self.format == "cup":
            return len(self.cup_rounds)
        if self.format == "european":
            return (
                len(self.european_rounds)
                + len(self.league_phase_matchdays)
                + len(self.knockout_rounds)
            )
        n = self.team_count
        per_leg = n - 1 if n % 2 == 0 else n
        return per_leg * self.rounds_per_pairing

    @property
    def matches_per_leg(self) -> int:
        return self.team_count * (self.team_count - 1) // 2

    @property
    def total_matches(self) -> int:
        """League only: a cup's or European competition's opponents are drawn
        rather than modelled as fixtures, so this is 0 for them."""
        if self.format != "league":
            return 0
        return self.matches_per_leg * self.rounds_per_pairing


class DatedNote(BaseModel):
    """A date carrying a human-readable reason, for blackouts and the like."""

    date: date
    reason: str = ""
    verified: bool = True


class VenueBlackout(BaseModel):
    venue: str
    date: date
    reason: str = ""
    verified: bool = True


class _DateRangeNote(BaseModel):
    """A closed span of blackout dates — the multi-day counterpart to
    `DatedNote`'s single date."""

    start: date
    end: date
    reason: str = ""
    verified: bool = True

    @model_validator(mode="after")
    def _end_not_before_start(self) -> _DateRangeNote:
        if self.end < self.start:
            raise ValueError(f"date range end ({self.end}) is before start ({self.start})")
        return self

    @property
    def dates(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]


class _ScopedRange(_DateRangeNote):
    """A range that `gender` and/or `competitions` can narrow to matching
    competitions; with neither set it applies to all."""

    gender: Gender | None = None
    competitions: list[str] = Field(default_factory=list)

    @property
    def is_scoped(self) -> bool:
        return self.gender is not None or bool(self.competitions)

    def applies_to(self, competition: Competition) -> bool:
        if self.gender is not None and competition.gender != self.gender:
            return False
        return not self.competitions or competition.id in self.competitions


class GlobalBlackoutRange(_ScopedRange):
    """A closed span of dates off-limits season-wide — holiday periods, FIFA
    international breaks. `Season.blacked_out_dates` expands it into the same
    date->reason mapping every global-blackout consumer reads.

    A scoped one (men's and women's FIFA windows differ) is read through
    `Season.scoped_blackout_dates` instead."""


class DiscouragedRange(_ScopedRange):
    """A closed span of dates that are legal but discouraged, read through
    `Season.discouraged_dates_for` (#184)."""


class VenueBlackoutRange(_DateRangeNote):
    """A closed span of dates one venue is unavailable — a concert run, ground
    works spanning a week. Only venue-scoped consumers see it; cup and
    European round resolution book no venues, so they never consult it."""

    venue: str


class MidweekWindow(_DateRangeNote):
    """A span whose Tuesdays to Thursdays a single league match may be moved
    to; no round is planned there (#193)."""


class FullRoundRequirement(BaseModel):
    """Every team in a competition must have a match on this date — May 16 in
    Eliteserien is a full round, not just the marquee fixtures a
    `FixedRequirement` can pin.

    `hard=True` makes it a solver constraint (`FullRoundOnDate`);
    `resolve_round_pins` forces the nearest round onto the date.
    """

    id: str
    date: date
    competition: str
    hard: bool = True
    reason: str = ""


class ExtraRoundSlot(BaseModel):
    """A single-day round slot outside the Fri-Mon weekends: a public holiday
    (Easter Monday, Ascension Day) or a declared midweek round. Empty
    `competitions` means every league may use it.

    It is only a candidate; the slot planner takes it when the weekends alone
    run short or it fits better (#6).
    """

    date: date
    kind: Literal["holiday", "midweek"] = "holiday"
    competitions: list[str] = Field(default_factory=list)
    reason: str = ""
    verified: bool = True


class RivalryFixture(BaseModel):
    """A specific pairing that should land on a fixed date, home side
    alternating by year parity.

    Scored as a preference by `RivalryFixtureOnDate` — nothing pins the
    pairing to the date the way a hard requirement would.
    """

    id: str
    date: date
    competition: str
    team_even_year_home: str
    team_odd_year_home: str
    weight: float = 20.0
    reason: str = ""


FallbackKind = Literal["same_slot", "reserve_date", "next_free_slot"]


class ContingencyPolicy(BaseModel):
    """How the season treats commitments it may not reach (#8).

    A commitment is a hard reservation only when the team reaches it with at
    least `hard_threshold` probability. 1.0 plans for elimination: only entry
    rounds and rounds already reached block the league calendar. Commitments
    that can never both be played (a team's Europa League and Conference
    League league phases) are never both hard: at a low threshold the likelier
    one stays hard, the other becomes contingent, and a warning is raised.
    """

    hard_threshold: float = Field(default=1.0, ge=0.0, le=1.0)
    # How far after its base date a match may be moved when a later round is
    # reached (#9).
    max_fallback_days: int = Field(default=21, ge=1)
    # Preference order for a match's fallback: a different day of its own
    # round weekend, a reserve date, or the next free weekend day.
    fallback_kinds: list[FallbackKind] = Field(
        default_factory=lambda: ["same_slot", "reserve_date", "next_free_slot"]
    )
    # The days between the outcome that forces a move being known and the new
    # date: the fewest allowed (a one-day move aside), and how many are preferred.
    # A re-plan's move earns `reschedule_notice_weight`, from none at the minimum to
    # all at full. A planned fallback costs `move_notice_weight` times its chance at
    # the minimum, falling to nothing at full or for a one-day move (#220, #280).
    reschedule_min_notice_days: int = Field(default=7, ge=0)
    reschedule_full_notice_days: int = Field(default=28, ge=1)
    reschedule_notice_weight: float = Field(default=20.0, ge=0.0)
    move_notice_weight: float = Field(default=10.0, ge=0.0)
    # What `expected_disruption` adds to a move's cost per day from the match's date.
    # Nothing by default: a later date gives travelling fans longer to rebook (#280).
    move_day_cost: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _full_notice_is_longer(self) -> ContingencyPolicy:
        if self.reschedule_full_notice_days <= self.reschedule_min_notice_days:
            raise ValueError("reschedule_full_notice_days must be above the minimum")
        return self

    @field_validator("fallback_kinds")
    @classmethod
    def _kinds_are_distinct(cls, v: list[FallbackKind]) -> list[FallbackKind]:
        if not v or len(set(v)) != len(v):
            raise ValueError("fallback_kinds must be non-empty and list each kind once")
        return v


class ReserveDate(BaseModel):
    """A catch-up date kept free of league fixtures (#9): only a fallback
    for a match displaced by a later cup or UEFA round may land here.

    `capacity` is how many displaced matches one such date can host.
    """

    date: date
    capacity: int = Field(default=3, ge=1)
    reason: str = ""
    verified: bool = False


class FixedRequirement(BaseModel):
    """A date that must carry a match, with a named team at home.

    `hard=True` makes it a constraint the solver must satisfy; `hard=False`
    demotes it to a scored preference.
    """

    id: str
    date: date
    home_team: str
    competition: str
    hard: bool = True
    reason: str = ""
    weight: float = 50.0
    verified: bool = True

    # Copied onto the winning `Match` by `assign_kickoff_times`, for
    # requirements like Tromsø's Midnight Sun Match where the late kickoff is
    # the whole point.
    kickoff_time: str | None = None

    @field_validator("kickoff_time")
    @classmethod
    def _kickoff_time_is_hh_mm(cls, v: str | None) -> str | None:
        return _validate_hh_mm(v)


class StartFinishExemption(BaseModel):
    """A team excused from `season_start_finish`, e.g. for pitch work (#189)."""

    team: str
    reason: str = Field(min_length=1)


class HigherRiskPairing(BaseModel):
    """A fixture that should not be played on certain weekdays, e.g. on police
    advice (#246)."""

    home_team: str
    away_team: str
    avoid_weekdays: list[str] = Field(min_length=1)
    # Either team at home; false limits it to `home_team` hosting.
    both_ways: bool = True
    reason: str = Field(min_length=1)

    @field_validator("avoid_weekdays")
    @classmethod
    def _are_weekdays(cls, v: list[str]) -> list[str]:
        days = [day.lower() for day in v]
        unknown = [day for day in days if day not in WEEKDAYS]
        if unknown:
            raise ValueError(f"unknown weekday(s) {unknown}; use one of {list(WEEKDAYS)}")
        return days

    @property
    def orientations(self) -> list[tuple[str, str]]:
        """Every (home, away) it covers."""
        listed = [(self.home_team, self.away_team)]
        return listed + [(self.away_team, self.home_team)] if self.both_ways else listed


class PairedHomeGround(BaseModel):
    """`home_team`'s match against `away_team` is played at `venue` when the
    `with_` fixture is 1 to `within_days` days before or after it (#261)."""

    home_team: str
    away_team: str
    with_home_team: str
    with_away_team: str
    venue: str
    within_days: int = Field(1, ge=1)
    # Who settled it, and when, for the rules list.
    origin: str
    note: str = ""


class Season(BaseModel):
    # Coerced to str so `id: 2026` in YAML — the natural way to write it —
    # loads without ceremony.
    id: str
    year: int

    @field_validator("id", mode="before")
    @classmethod
    def _id_to_str(cls, v: object) -> str:
        return str(v)

    start: date
    end: date
    competitions: list[str]
    # Cup competitions, kept out of `competitions` because their rounds are
    # fixed real-world dates rather than something to schedule. A cup round
    # may fall outside `start`..`end` — the 2027 Norwegian Cup starts in
    # August 2026 — which is expected, not a data error.
    cup_competitions: list[str] = Field(default_factory=list)
    # UEFA qualifying competitions, separate for the same reason: resolved
    # once up front, never fed to the solver pipeline.
    european_competitions: list[str] = Field(default_factory=list)
    global_blackouts: list[DatedNote] = Field(default_factory=list)
    discouraged_dates: list[DatedNote] = Field(default_factory=list)
    discouraged_ranges: list[DiscouragedRange] = Field(default_factory=list)
    venue_blackouts: list[VenueBlackout] = Field(default_factory=list)
    global_blackout_ranges: list[GlobalBlackoutRange] = Field(default_factory=list)
    venue_blackout_ranges: list[VenueBlackoutRange] = Field(default_factory=list)
    # Other home grounds of a team, in order of preference, for days its
    # `home_venue` is closed (`model/grounds.py`, #244).
    alternate_venues: dict[str, list[str]] = Field(default_factory=dict)
    paired_home_grounds: list[PairedHomeGround] = Field(default_factory=list)
    fixed_requirements: list[FixedRequirement] = Field(default_factory=list)
    full_round_requirements: list[FullRoundRequirement] = Field(default_factory=list)
    rivalry_fixtures: list[RivalryFixture] = Field(default_factory=list)
    higher_risk_matches: list[HigherRiskPairing] = Field(default_factory=list)
    extra_round_slots: list[ExtraRoundSlot] = Field(default_factory=list)
    contingency_policy: ContingencyPolicy = Field(default_factory=ContingencyPolicy)
    reserve_dates: list[ReserveDate] = Field(default_factory=list)
    start_finish_exemptions: list[StartFinishExemption] = Field(default_factory=list)
    # Results already played when the data was written, as team -> competition ->
    # round -> won/lost/reached; `--outcomes` adds to them (#192).
    known_outcomes: dict[str, dict[str, dict[str, str]]] = Field(default_factory=dict)
    move_midweeks: list[MidweekWindow] = Field(default_factory=list)

    @cached_property
    def reserve_date_set(self) -> frozenset[date]:
        return frozenset(r.date for r in self.reserve_dates)

    @cached_property
    def blacked_out_dates(self) -> dict[date, str]:
        """Every date blacked out season-wide, mapped to a reason: single
        dates plus every day inside a range. The one place every
        global-blackout consumer reads, so a multi-day exclusion behaves
        exactly like a run of single-day ones.

        Cached because `BlackoutDates.evaluate` runs in the annealer's inner
        loop and a season is never mutated after loading.
        """
        result: dict[date, str] = {}
        for excluded in self.global_blackout_ranges:
            if excluded.is_scoped:
                continue
            for day in excluded.dates:
                result[day] = excluded.reason
        for blackout in self.global_blackouts:
            result[blackout.date] = blackout.reason
        return result

    def scoped_blackout_dates(self, competition: Competition) -> dict[date, str]:
        """Dates blacked out for `competition` only, by gender- or
        competition-scoped ranges; `blacked_out_dates` excludes these."""
        result: dict[date, str] = {}
        for excluded in self.global_blackout_ranges:
            if excluded.is_scoped and excluded.applies_to(competition):
                for day in excluded.dates:
                    result[day] = excluded.reason
        return result

    @cached_property
    def _discouraged_by_competition(self) -> dict[str | None, dict[date, str]]:
        return {}

    def discouraged_dates_for(self, competition: Competition | None) -> dict[date, str]:
        """Dates discouraged for `competition`, mapped to the reason to report;
        `None` gets only what applies to every competition.

        Cached because `SoftVenuePreference` reads it in the annealer's inner
        loop.
        """
        key = competition.id if competition is not None else None
        cached = self._discouraged_by_competition.get(key)
        if cached is not None:
            return cached
        result: dict[date, str] = {}
        for period in self.discouraged_ranges:
            if period.is_scoped and (competition is None or not period.applies_to(competition)):
                continue
            label = f"{period.reason or 'discouraged period'} ({period.start} to {period.end})"
            for day in period.dates:
                result[day] = label
        for note in self.discouraged_dates:
            result[note.date] = note.reason
        self._discouraged_by_competition[key] = result
        return result

    @cached_property
    def venue_blacked_out_dates(self) -> dict[str, dict[date, str]]:
        """Every (venue, date) blacked out, keyed by venue then mapped to a
        reason. `blacked_out_dates`'s venue-scoped counterpart: cup and
        European round resolution book no venues and never read this."""
        result: dict[str, dict[date, str]] = {}
        for excluded in self.venue_blackout_ranges:
            for day in excluded.dates:
                result.setdefault(excluded.venue, {})[day] = excluded.reason
        for blackout in self.venue_blackouts:
            result.setdefault(blackout.venue, {})[blackout.date] = blackout.reason
        return result


class TravelOverride(BaseModel):
    a: str
    b: str
    # None means "no reasonable surface connection" — treated as infinite.
    hours: float | None = None
    note: str = ""


# -- scheduling artefacts ---------------------------------------------------


class Fixture(BaseModel):
    """An unscheduled pairing: who plays whom, in which leg and round."""

    competition_id: str
    home_team: str
    away_team: str
    leg: int
    round_index: int

    @property
    def key(self) -> str:
        return f"{self.competition_id}:{self.round_index}:{self.home_team}-{self.away_team}"


class Match(BaseModel):
    """A fixture placed on the calendar."""

    competition_id: str
    home_team: str
    away_team: str
    leg: int
    # The original round: a match keeps it when it is moved.
    round_index: int
    date: date
    venue: str
    # Played outside its round's slot. Set by whatever moves the match, or given
    # by the source of an external schedule; never worked out from the date (#186).
    moved: bool = False

    # Not searched — filled in by `assign_kickoff_times` once dates are fixed,
    # so it is `None` on a freshly built `Match`.
    kickoff_time: str | None = None

    @field_validator("kickoff_time")
    @classmethod
    def _kickoff_time_is_hh_mm(cls, v: str | None) -> str | None:
        return _validate_hh_mm(v)

    @property
    def key(self) -> str:
        return f"{self.competition_id}:{self.round_index}:{self.home_team}-{self.away_team}"
