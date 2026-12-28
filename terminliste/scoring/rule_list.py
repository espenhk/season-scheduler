"""Every rule in force and its configured value, in words (#195).

`build_rule_list` reads the loaded world and the constraint registry; the report
and `cli.py rules` both render what it returns, so they cannot disagree.
"""

from __future__ import annotations

import dataclasses
import textwrap
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from types import ModuleType
from typing import Any

from .. import contingency, slot_planner
from ..display import short_date
from ..frame import build_season_frame
from ..model import travel
from ..model.loader import World
from ..model.schema import Competition, Season
from ..report import limits
from ..rounds.commitments import CommitmentSet
from . import base, hard, soft
from .origins import (
    DEFAULT,
    MAY_16_AGREEMENT,
    OPEN_DATES,
    OWNER,
    REQUIREMENT,
    RULES,
    SOURCE_DOC,
    Origin,
    calendar_origin,
    value_origin,
)
from .registry import CONSTRAINT_DESCRIPTIONS, build_constraints, describe, rule_name

# What a soft rule does with its weight; a rule not named here states none.
EFFECTS: dict[str, str] = {
    "preferred_weekday": "Rewards",
    "consecutive_home_days": "Rewards",
    "consecutive_away_days": "Rewards",
    "home_between_european_legs": "Rewards",
    "grass_away_round_one": "Rewards",
    "rivalry_fixture_on_date": "Rewards",
    "tv_time_spread": "Rewards the pattern and penalises clashing kickoffs",
    "rematch_gap": "Penalises meetings that are too close and rewards distance",
    "home_away_breaks": "Penalises",
    "home_away_balance": "Penalises",
    "season_start_finish": "Penalises",
    "rest_comfort": "Penalises",
    "soft_venue_preference": "Penalises",
    "grass_season_edge": "Penalises",
    "late_kickoff_long_travel": "Penalises",
    "expected_disruption": "Penalises",
    "fixed_requirement_preferred": "Penalises a miss",
    "schedule_stability": "Penalises",
}

TITLE = "Rules and their values"


@dataclass(frozen=True)
class Entry:
    title: str
    text: str = ""
    lines: tuple[str, ...] = ()
    # Empty when the entry is a project default.
    tag: str = ""
    rule_id: str = ""


@dataclass(frozen=True)
class Section:
    title: str
    intro: str = ""
    entries: tuple[Entry, ...] = ()


@dataclass(frozen=True)
class RuleList:
    season_id: str
    intro: str
    sections: tuple[Section, ...]
    source_doc: str = SOURCE_DOC

    def rule_ids(self) -> set[str]:
        return {e.rule_id for s in self.sections for e in s.entries if e.rule_id}


@dataclass(frozen=True)
class _RuleDefault:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)


def _rule_defaults(modules: Sequence[ModuleType]) -> dict[str, _RuleDefault]:
    """Kind and default parameters of every constraint class, by rule id, so a
    rule not in force this season can still be described."""
    found: dict[str, _RuleDefault] = {}
    for module in modules:
        for cls in vars(module).values():
            if not (isinstance(cls, type) and dataclasses.is_dataclass(cls)):
                continue
            if cls.__module__ != module.__name__:
                continue
            params = {
                f.name: f.default
                for f in dataclasses.fields(cls)
                if f.default is not dataclasses.MISSING
            }
            if params.get("id") and "kind" in params:
                found[params["id"]] = _RuleDefault(params["kind"], params)
    return found


def rule_kinds() -> dict[str, str]:
    """Every rule the constraint modules can produce, and whether it is hard."""
    kinds = {rule_id: d.kind for rule_id, d in _rule_defaults((hard, soft)).items()}
    # Ids set at construction rather than as a class default.
    kinds.update(dict.fromkeys(hard._CONFLICT_IDS.values(), "hard"))
    kinds["fixed_requirement_preferred"] = "soft"
    return kinds


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:g}"


def _join(items: Iterable[str]) -> str:
    return ", ".join(items)


def _tag(origin: Origin) -> str:
    if origin.origin == DEFAULT:
        return ""
    return origin.origin


def _marked(text: str, origin: Origin) -> str:
    """A line with its origin, unless it is a project default with nothing to add."""
    parts = [p for p in (_tag(origin), origin.note) if p]
    return f"{text} [{'; '.join(parts)}]" if parts else text


class _Builder:
    def __init__(self, world: World, season: Season, commitments: CommitmentSet) -> None:
        self.world = world
        self.season = season
        self.commitments = commitments
        self.leagues = [world.competition(c) for c in season.competitions]
        self.defaults = _rule_defaults((hard, soft))
        # Notes on calendar origins, said once under their list rather than per line.
        self.notes: dict[str, dict[str, None]] = {}
        self.active = {c.id: c for c in build_constraints(world, season, self.leagues, commitments)}

    # -- formatting ---------------------------------------------------------

    def day(self, day: date) -> str:
        return short_date(day, self.season.year)

    def span(self, start: date, end: date) -> str:
        return self.day(start) if start == end else f"{self.day(start)} – {self.day(end)}"

    def team(self, team_id: str) -> str:
        return self.world.team_label(team_id)

    def competition_name(self, competition_id: str) -> str:
        competition = self.world.competitions.get(competition_id)
        return competition.name if competition else competition_id

    def scope(self, gender: str | None, competitions: Sequence[str]) -> str:
        parts = [f"{gender}'s competitions"] if gender else []
        if competitions:
            parts.append(_join(self.competition_name(c) for c in competitions))
        return "; ".join(parts) or "everyone"

    def per_league(
        self,
        label: str,
        value: Callable[[Competition], Any],
        *,
        key: str = "",
        text: Callable[[Any], str] = str,
    ) -> str:
        """One line for a per-league value: merged when the leagues agree."""
        values = [(c, value(c)) for c in self.leagues]
        if all(v == values[0][1] for _, v in values):
            who = "both leagues" if len(values) == 2 else "all leagues"
            suffix = f" ({who})" if len(values) > 1 else f" ({values[0][0].name})"
            line = f"{label}: {text(values[0][1])}{suffix}"
            return _marked(line, value_origin(key, values[0][1]))
        parts = [_marked(f"{text(v)} ({c.name})", value_origin(key, v)) for c, v in values]
        return f"{label}: {_join(parts)}"

    def weight_line(self, rule_id: str, label: str = "Weight", key: str = "", default=None) -> str:
        if default is None:
            default = self.defaults[rule_id].params.get("weight", 1.0)
        key = key or rule_id
        return self.per_league(label, lambda c: c.weights.get(key, default), text=_number)

    def param(self, rule_id: str, name: str) -> Any:
        constraint = self.active.get(rule_id)
        if constraint is not None:
            return getattr(constraint, name)
        return self.defaults[rule_id].params[name]

    # -- rules --------------------------------------------------------------

    def rule_lines(self, rule_id: str) -> list[str]:
        """The values behind one rule; a rule with no entry here shows its
        weight alone."""
        season = self.season
        policy = season.contingency_policy
        if rule_id == "min_rest_days":
            return [
                self.per_league(
                    "Rest days required between matches",
                    lambda c: c.min_rest_days,
                    key="min_rest_days",
                )
            ]
        if rule_id == "blackout_dates":
            return [
                self.per_league(
                    "League window",
                    lambda c: (c.start or season.start, c.end or season.end),
                    text=lambda v: self.span(*v),
                ),
                "Closed dates are listed under Calendar",
            ]
        if rule_id == "leg_ordering":
            return [
                self.per_league(
                    "Meetings per pair",
                    lambda c: c.rounds_per_pairing,
                    key="rounds_per_pairing",
                )
            ]
        if rule_id == "final_round_same_slot":
            return [self.per_league("Final-round kickoff", lambda c: c.final_round_kickoff_time)]
        if rule_id == "round_day_quota":
            return [
                self.per_league(
                    "Most matches of one round on a weekday",
                    lambda c: c.day_quota,
                    text=lambda quota: _join(f"{d} {n}" for d, n in quota.items()) or "no limit",
                )
            ]
        if rule_id in ("cup_round_conflict", "european_commitment_conflict"):
            source = "cup" if rule_id == "cup_round_conflict" else "uefa"
            key = "" if source == "cup" else "european_min_rest_days"
            ids = season.cup_competitions if source == "cup" else season.european_competitions
            lines = []
            for competition_id in ids:
                competition = self.world.competition(competition_id)
                lines.append(
                    _marked(
                        f"{competition.name} ({competition.gender}): "
                        f"{competition.min_rest_days} rest days",
                        value_origin(key, competition.min_rest_days),
                    )
                )
            return lines
        if rule_id == "contingency_coverage":
            return [
                f"A commitment is certain from a probability of {_number(policy.hard_threshold)}",
                f"A match moves at most {policy.max_fallback_days} days",
                "Fallbacks tried in this order: "
                + _join(k.replace("_", " ") for k in policy.fallback_kinds),
            ]
        if rule_id == "preferred_weekday":
            return [
                self.per_league(
                    "Preferred day", lambda c: c.preferred_weekday, text=str.capitalize
                ),
                self.weight_line(rule_id),
            ]
        if rule_id == "consecutive_away_days":
            return [
                self.weight_line(rule_id),
                f"Only within {_number(base.EvalContext.away_pairing_max_hours)} hours' travel, "
                "worth less the longer the trip",
            ]
        if rule_id == "home_away_breaks":
            return [
                f"Counts {self.param(rule_id, 'max_run') + 1} or more in a row",
                self.weight_line(rule_id, "Weight per extra match"),
            ]
        if rule_id == "home_away_balance":
            return [
                f"Home and away may differ by {self.param(rule_id, 'tolerance')} "
                "within a half-season",
                self.weight_line(rule_id, "Weight per match beyond that"),
            ]
        if rule_id == "season_start_finish":
            return [
                self.weight_line(rule_id),
                *(
                    f"Exempt: {self.team(e.team)} — {e.reason}"
                    for e in season.start_finish_exemptions
                ),
            ]
        if rule_id == "rematch_gap":
            return [
                self.per_league(
                    "Fewest rounds from one meeting to the next",
                    lambda c: c.min_rematch_gap_rounds,
                    key="min_rematch_gap_rounds",
                ),
                self.weight_line(rule_id, "Weight per round short"),
                self.weight_line(
                    rule_id,
                    "Most one pair can earn",
                    "rematch_gap_reward",
                    self.param(rule_id, "reward_weight"),
                ),
            ]
        if rule_id == "rest_comfort":
            return [
                self.per_league("Comfortable rest days", lambda c: c.comfortable_rest_days),
                self.weight_line(rule_id, "Weight per day short"),
            ]
        if rule_id == "soft_venue_preference":
            return [
                self.weight_line(rule_id, "Weight per match"),
                "Discouraged dates are listed under Calendar",
            ]
        if rule_id == "grass_season_edge":
            spring = date(season.year, *self.param(rule_id, "spring_cutoff"))
            autumn = date(season.year, *self.param(rule_id, "autumn_cutoff"))
            return [
                f"Playable window at {_number(self.param(rule_id, 'reference_lat'))}° north: "
                f"{self.span(spring, autumn)}",
                f"It narrows by {_number(self.param(rule_id, 'days_per_degree'))} days at each end "
                "per degree further north",
                self.weight_line(rule_id, "Weight per week outside"),
            ]
        if rule_id == "late_kickoff_long_travel":
            return [
                f"Late means a Sunday kickoff at {self.param(rule_id, 'late_from')} or later",
                self.per_league(
                    "Long trip: road hours home, at least",
                    lambda c: c.long_travel_hours,
                    key="long_travel_hours",
                    text=_number,
                ),
                self.weight_line(rule_id),
            ]
        if rule_id == "tv_time_spread":
            spreads = [(c, c.tv_time_spread) for c in self.leagues if c.tv_time_spread]
            if not spreads:
                return ["No league sets TV kickoff times this season, so it scores nothing"]
            return [
                *(
                    f"{c.name}: {s.early_kickoff_time}, {s.primary_kickoff_time} and "
                    f"{s.late_kickoff_time}"
                    for c, s in spreads
                ),
                self.weight_line(rule_id),
                self.weight_line(
                    rule_id,
                    "Weight per clashing kickoff",
                    "tv_time_spread_collision",
                    self.param(rule_id, "collision_weight"),
                ),
            ]
        if rule_id == "expected_disruption":
            return [
                f"Weight: {_number(soft.EXPECTED_DISRUPTION_WEIGHT)} per unit of move cost, "
                "times the chance of the move"
            ]
        if rule_id in (
            "fixed_requirement",
            "fixed_requirement_preferred",
            "fixed_round_dates",
            "full_round_on_date",
        ):
            return ["The dates are listed under Calendar"]
        if rule_id == "rivalry_fixture_on_date":
            return ["The pairings and weights are listed under Calendar"]
        if rule_id == "reserve_date_unused":
            return ["The reserve dates are listed under Calendar"]
        if rule_id == "schedule_stability":
            return [f"Weight per moved match: {_number(self.param(rule_id, 'weight'))}"]
        if self.defaults.get(rule_id) and self.defaults[rule_id].kind == "soft":
            return [self.weight_line(rule_id)]
        return []

    def rule_entry(self, rule_id: str, kind: str) -> Entry:
        text = describe(rule_id)
        if kind == "soft" and rule_id in EFFECTS:
            text = f"{EFFECTS[rule_id]}. {text}"
        origin = RULES.get(rule_id, Origin())
        if rule_id in self.active:
            lines = self.rule_lines(rule_id)
        else:
            why = (
                "only when an existing schedule is re-planned"
                if rule_id == "schedule_stability"
                else "nothing this season calls for it"
            )
            lines = [f"Not in force: {why}"]
        if origin.note:
            lines.append(origin.note)
        return Entry(rule_name(rule_id), text, tuple(lines), _tag(origin), rule_id)

    def rule_sections(self) -> list[Section]:
        kinds = rule_kinds() | {c.id: c.kind for c in self.active.values()}
        ids = list(dict.fromkeys([*CONSTRAINT_DESCRIPTIONS, *kinds]))
        sections = []
        for kind, title, intro in (
            ("hard", "Hard rules", "A schedule that breaks one of these is not usable."),
            (
                "soft",
                "Soft rules",
                "Preferences. The weight is the points one occurrence earns or costs.",
            ),
        ):
            entries = tuple(self.rule_entry(i, kind) for i in ids if kinds.get(i, "soft") == kind)
            sections.append(Section(title, intro, entries))
        return sections

    # -- calendar -----------------------------------------------------------

    def calendar_line(self, kind: str, start: date, end: date, reason: str, who: str = "") -> str:
        line = self.span(start, end)
        if reason:
            line += f": {reason}"
        if who and who != "everyone":
            line += f" — {who}"
        origin = calendar_origin(kind, reason)
        if origin.note:
            self.notes.setdefault(kind, {})[origin.note] = None
        return _marked(line, Origin(origin.origin))

    def closed_entries(self) -> list[tuple[date, date, str]]:
        season = self.season
        rows = [
            (b.date, b.date, self.calendar_line("closed", b.date, b.date, b.reason))
            for b in season.global_blackouts
        ]
        rows += [
            (
                r.start,
                r.end,
                self.calendar_line(
                    "closed", r.start, r.end, r.reason, self.scope(r.gender, r.competitions)
                ),
            )
            for r in season.global_blackout_ranges
        ]
        return sorted(rows)

    def venue_name(self, venue_id: str) -> str:
        venue = self.world.venues.get(venue_id)
        return venue.name if venue else venue_id

    def venue_lines(self) -> list[str]:
        season = self.season
        rows = [(b.date, b.date, b.venue, b.reason) for b in season.venue_blackouts]
        rows += [(r.start, r.end, r.venue, r.reason) for r in season.venue_blackout_ranges]
        return [
            self.calendar_line("venue", start, end, reason, self.venue_name(venue))
            for start, end, venue, reason in sorted(rows)
        ]

    def discouraged_lines(self) -> list[str]:
        season = self.season
        rows = [(n.date, n.date, n.reason, "") for n in season.discouraged_dates]
        rows += [
            (r.start, r.end, r.reason, self.scope(r.gender, r.competitions))
            for r in season.discouraged_ranges
        ]
        return [
            self.calendar_line("discouraged", start, end, reason, who)
            for start, end, reason, who in sorted(rows)
        ]

    def requirement_lines(self) -> list[str]:
        lines = []
        for r in sorted(self.season.fixed_requirements, key=lambda r: (r.date, r.home_team)):
            agreed = (r.date.month, r.date.day) == (5, 16) and r.home_team in MAY_16_AGREEMENT
            origin = Origin(REQUIREMENT) if agreed else Origin()
            if agreed:
                self.notes.setdefault("required", {})[
                    "The 16 May agreement with Rosenborg and Brann is from SINTEF's 2017 "
                    "description and may have changed"
                ] = None
            strength = "required" if r.hard else f"preferred, weight {_number(r.weight)}"
            kickoff = f" at {r.kickoff_time}" if r.kickoff_time else ""
            line = (
                f"{self.day(r.date)}{kickoff}: {self.team(r.home_team)} at home ({strength})"
                f" — {r.reason or r.id}"
            )
            lines.append(_marked(line, origin))
        return lines

    def round_lines(self) -> list[str]:
        lines = [
            f"{self.day(r.date)}: every {self.competition_name(r.competition)} team plays "
            f"({'required' if r.hard else 'not enforced'}) — {r.reason or r.id}"
            for r in self.season.full_round_requirements
        ]
        for c in self.leagues:
            lines += [
                f"{self.day(f.date)}: {c.name} round {f.round} is played whole on this date"
                + (f" — {f.reason}" if f.reason else "")
                for f in c.fixed_round_dates
            ]
            lines += [
                f"{_join(self.day(d) for d in p.dates)}: {p.label} ({c.name}), "
                + ("kept free of league rounds" if p.reserves_league else "shown for context")
                for p in c.playoff_rounds
            ]
        return lines

    def rivalry_lines(self) -> list[str]:
        even = self.season.year % 2 == 0
        lines = []
        for f in self.season.rivalry_fixtures:
            home, away = f.team_even_year_home, f.team_odd_year_home
            if not even:
                home, away = away, home
            lines.append(
                f"{self.day(f.date)}: {self.team(home)} v {self.team(away)}, "
                f"weight {_number(f.weight)} — {f.reason or f.id}"
            )
        return lines

    def grouped_dates(self, rows: Iterable[tuple[str, date]]) -> list[str]:
        """Long date lists on one line per label."""
        grouped: dict[str, list[date]] = {}
        for label, day in rows:
            grouped.setdefault(label, []).append(day)
        return [
            f"{label}: {_join(self.day(d) for d in sorted(days))}"
            for label, days in grouped.items()
        ]

    def extra_slot_lines(self) -> list[str]:
        def label(slot) -> str:
            who = self.scope(None, slot.competitions)
            text = f"{slot.reason or slot.kind}, {who}"
            return text if slot.verified else f"{text}, not a published round"

        slots = sorted(self.season.extra_round_slots, key=lambda s: s.date)
        return self.grouped_dates((label(s), s.date) for s in slots)

    def reserve_lines(self) -> list[str]:
        dates = sorted(self.season.reserve_dates, key=lambda r: r.date)
        return self.grouped_dates(
            (f"{r.reason or 'Reserve'}, room for {r.capacity} matches", r.date) for r in dates
        )

    def calendar_section(self) -> Section:
        season = self.season
        frame = [
            f"Season: {self.span(season.start, season.end)}",
            *(
                f"{c.name}: {self.span(c.start or season.start, c.end or season.end)}, "
                f"{c.rounds} rounds, matches up to {c.match_window_days} days from the round's "
                "main day"
                for c in self.leagues
            ),
            self.per_league("Kickoff times used", lambda c: c.kickoff_slots, text=_join),
        ]
        closed = [line for _, _, line in self.closed_entries()]
        open_dates = [
            _marked(f"{self.day(day)}: {what}", Origin(OWNER))
            for day, what in OPEN_DATES.items()
            if season.start <= day <= season.end and day not in season.blacked_out_dates
        ]
        venue = self.venue_lines()
        discouraged = self.discouraged_lines()
        required = self.requirement_lines()
        entries = [
            ("Season and league windows", "", frame),
            ("Closed dates (no matches)", "closed", closed),
            ("Left open on purpose", "", open_dates),
            ("Venues unavailable", "venue", venue),
            ("Discouraged dates and periods", "discouraged", discouraged),
            ("Required home matches", "required", required),
            ("Full, fixed and play-off dates", "", self.round_lines()),
            ("Rivalry fixtures", "", self.rivalry_lines()),
            ("Extra round slots", "", self.extra_slot_lines()),
            (
                "Midweeks a match may be moved forward to",
                "move",
                [
                    self.calendar_line("move", w.start, w.end, w.reason)
                    for w in season.move_midweeks
                ],
            ),
            ("Reserve dates (kept free for moved matches)", "", self.reserve_lines()),
        ]
        return Section(
            "Calendar",
            "Dates to avoid, discouraged periods and required fixtures.",
            tuple(
                Entry(title, lines=(*lines, *self.notes.get(kind, ())))
                for title, kind, lines in entries
                if lines
            ),
        )

    # -- constants ----------------------------------------------------------

    def constants_section(self) -> Section:
        overrides = len(self.world.travel_overrides)

        def entry(title: str, path: str, *lines: str, tag: str = "") -> Entry:
            return Entry(title, f"Set in {path}.", lines, tag)

        kind_costs = _join(
            f"{k.replace('_', ' ')} {_number(v)}" for k, v in contingency.KIND_COST.items()
        )
        return Section(
            "Fixed values in the code",
            "Not set in the data files.",
            (
                entry(
                    "Travel between grounds",
                    "terminliste/model/travel.py and terminliste/scoring/base.py",
                    f"A trip over {_number(travel.UNTRAVELABLE_THRESHOLD_HOURS)} hours counts as "
                    "not travelable",
                    f"Back-to-back away days count up to "
                    f"{_number(base.EvalContext.away_pairing_max_hours)} hours apart",
                    f"A flight: {_number(travel.AIR_OVERHEAD_HOURS)} hours door to door plus the "
                    f"distance at {_number(travel.AIR_CRUISE_SPEED_KMH)} km/h",
                    f"{overrides} pairs of grounds have a hand-set time in "
                    "data/travel_overrides.yml",
                ),
                entry(
                    "Score",
                    "terminliste/scoring/base.py",
                    "Score runs from 0 to 100",
                    f"One broken hard rule costs the search {_number(base.HARD_PENALTY)} soft points",
                    f"Any broken hard rule caps the score at {_number(base.INFEASIBLE_CEILING)}, "
                    f"decaying at {_number(base.INFEASIBLE_DECAY)} per violation",
                    f"Soft points per match are divided by {_number(base.SOFT_SCALE)} on the score "
                    "curve",
                ),
                entry(
                    "Cost of moving a match",
                    "terminliste/contingency.py and terminliste/scoring/soft.py",
                    f"By kind of fallback: {kind_costs}",
                    f"Plus {_number(contingency.DAY_COST)} per day moved",
                    f"Expected disruption weight: {_number(soft.EXPECTED_DISRUPTION_WEIGHT)}",
                ),
                entry(
                    "Choosing round slots",
                    "terminliste/slot_planner.py",
                    "Costs when the round dates are picked; the cheapest set wins",
                    f"Per team with a certain cup or European clash: "
                    f"{_number(slot_planner._CLASH_COST)}",
                    f"Required date not covered: {_number(slot_planner._UNCOVERED_REQUIREMENT_COST)}",
                    f"Off the preferred weekday: {_number(slot_planner._OFF_WEEKDAY_COST)}",
                    f"Holiday or midweek slot: {_number(slot_planner._EXTRA_SLOT_COST)}",
                    f"Discouraged date: {_number(slot_planner._DISCOURAGED_COST)}",
                    f"Teams that might clash beyond {slot_planner.CONTINGENT_FREE_TEAMS}: "
                    f"{_number(slot_planner.CONTINGENT_CLASH_COST)} times the square of the excess",
                ),
                entry(
                    "Size of the report page",
                    "terminliste/report/limits.py",
                    f"Under {_number(limits.MAX_BYTES)} bytes, "
                    f"{_number(limits.MAX_GZIP_BYTES)} gzipped and "
                    f"{_number(limits.MAX_NODES)} elements",
                    tag=_tag(
                        value_origin(
                            "page_limits",
                            (limits.MAX_BYTES, limits.MAX_GZIP_BYTES, limits.MAX_NODES),
                        )
                    ),
                ),
            ),
        )


def build_rule_list(world: World, season: Season) -> RuleList:
    """The season's rules, calendar inputs and fixed values, ready to render."""
    commitments = build_season_frame(world, season)[0].commitments
    builder = _Builder(world, season, commitments)
    return RuleList(
        season_id=season.id,
        intro=(
            f"The {season.year} season. Values marked “{REQUIREMENT}” or “{OWNER}” were settled "
            f"that way (see {SOURCE_DOC}); everything unmarked is a {DEFAULT}."
        ),
        sections=(
            *builder.rule_sections(),
            builder.calendar_section(),
            builder.constants_section(),
        ),
    )


def format_rule_list(rules: RuleList, width: int = 100) -> str:
    """Plain text of the same content, in the same order."""

    def wrap(text: str, first: str, rest: str) -> list[str]:
        return textwrap.wrap(
            text,
            width=width,
            initial_indent=first,
            subsequent_indent=rest,
            break_long_words=False,
            break_on_hyphens=False,
        )

    out = [TITLE, "=" * len(TITLE), *wrap(rules.intro, "", "")]
    for section in rules.sections:
        out += ["", section.title, "-" * len(section.title), *wrap(section.intro, "", "")]
        for entry in section.entries:
            title = f"{entry.title} [{entry.tag}]" if entry.tag else entry.title
            out += ["", *wrap(title, "", "  ")]
            if entry.text:
                out += wrap(entry.text, "  ", "  ")
            for line in entry.lines:
                out += wrap(line, "  - ", "    ")
    return "\n".join(out) + "\n"


__all__ = [
    "EFFECTS",
    "Entry",
    "RuleList",
    "Section",
    "build_rule_list",
    "format_rule_list",
    "rule_kinds",
]
