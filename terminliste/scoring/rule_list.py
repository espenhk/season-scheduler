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
from ..model.schema import Competition, CupRound, MainTournamentRound, Season
from ..report import limits
from ..rounds.commitments import CommitmentSet
from ..rounds.home_ties import home_ties
from . import base, hard, soft
from .origins import (
    DEFAULT,
    MAY_16_AGREEMENT,
    OPEN_DATES,
    OWNER,
    OWNER_HOME_DATES,
    REQUIREMENT,
    RULES,
    SOURCE_DOC,
    UNVERIFIED,
    Origin,
    calendar_origin,
    value_origin,
)
from .registry import CONSTRAINT_DESCRIPTIONS, build_constraints, describe, rule_name

# What a soft rule does with its weight, as the sentence shown after its description.
EFFECTS: dict[str, str] = {
    "preferred_weekday": "Earns {points} for each match on that day.",
    "consecutive_home_days": "Earns {points} each time it is met.",
    "consecutive_away_days": "Earns up to {points} each time it is met, less the longer the trip.",
    "home_between_european_legs": (
        "Earns {points} each time it is met, scaled down by the chance the tie is played."
    ),
    "grass_away_round_one": "Earns {points} for each grass-pitch team that is away in round 1.",
    "rivalry_fixture_on_date": "Earns {points} when it is met.",
    "off_day_layout": "Earns {points} for each round that does.",
    "kickoffs_apart": "Costs {points} for each pair of matches that does, up to a daily cap.",
    "rematch_gap": (
        "Costs {points} for each round they meet too soon, and earns up to {extra} per pair "
        "the further apart they are."
    ),
    "home_away_breaks": "Costs {points} for each match beyond {limit} in a row.",
    "home_away_balance": (
        "Costs {points} for each match by which home and away differ by more than {limit} "
        "in half a season."
    ),
    "season_start_finish": "Costs {points} each time it is broken.",
    "rest_comfort": "Costs {points} for each day a team falls short.",
    "soft_venue_preference": "Costs {points} for each match on such a date.",
    "higher_risk_match_day": "Costs {points} for each such match on one of those days.",
    "grass_season_edge": "Costs {points} for each week outside the good period.",
    "late_kickoff_long_travel": "Costs {points} each time it is broken.",
    "expected_disruption": (
        "Costs more the likelier the move: {points} times the cost of the move times its chance."
    ),
    "move_notice": (
        "Costs up to {points} for each such match, times the chance it has to move: nothing for "
        "a move of one day or one known the full figure ahead, all of it at the fewest days of "
        "notice allowed. A match that never has to move costs nothing."
    ),
    "fixed_requirement_preferred": "Costs {points} each time it is broken.",
    "schedule_stability": "Costs {points} for each match that moves.",
}
# For a soft rule without a sentence of its own.
_PLAIN_EFFECT = "Counts for {points}."

TITLE = "Rules and their values"


@dataclass(frozen=True)
class Entry:
    title: str
    text: str = ""
    lines: tuple[str, ...] = ()
    # Empty when the entry is a project default.
    tag: str = ""
    rule_id: str = ""

    @property
    def heading(self) -> str:
        return f"{self.title} [{self.tag}]" if self.tag else self.title

    @property
    def body(self) -> str:
        """The description and values, one per line."""
        lines = [f"• {line}" for line in self.lines]
        return "\n".join([self.text, *lines] if self.text else lines)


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


def _points(value: float) -> str:
    return f"{_number(value)} point{'' if value == 1 else 's'}"


def _percent(value: float) -> str:
    return f"{_number(round(value * 100, 1))}%"


def _tag(origin: Origin) -> str:
    if origin.origin == DEFAULT:
        return ""
    return origin.origin


def _marked(text: str, origin: Origin) -> str:
    """A line with its origin, unless it is a project default with nothing to add."""
    parts = [p for p in (_tag(origin), origin.note) if p]
    return f"{text} [{'; '.join(parts)}]" if parts else text


def _stages(competition: Competition) -> list[tuple[str, bool]]:
    """(name, is it European qualifying) for each kind of round the competition has."""
    if competition.is_main_tournament:
        return [(f"{competition.name} main tournament", False)]
    qualifying = [r.stage != "knockout" for r in competition.european_rounds]
    if any(qualifying) and not all(qualifying):
        return [
            (f"{competition.name} (qualifying rounds)", True),
            (f"{competition.name} (later rounds)", False),
        ]
    return [(competition.name, bool(qualifying) and all(qualifying))]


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

    def points(self, key: str, default: float) -> str:
        """A per-league weight in words: merged when the leagues agree."""
        values = [(c, c.weights.get(key, default)) for c in self.leagues]
        if all(v == values[0][1] for _, v in values):
            return _points(values[0][1])
        return " or ".join(f"{_points(v)} ({c.name})" for c, v in values)

    def param(self, rule_id: str, name: str) -> Any:
        constraint = self.active.get(rule_id)
        if constraint is not None:
            return getattr(constraint, name)
        return self.defaults[rule_id].params[name]

    # -- rules --------------------------------------------------------------

    def effect(self, rule_id: str) -> str:
        """What the rule earns or costs, with its weight in the sentence."""
        template = EFFECTS.get(rule_id, _PLAIN_EFFECT)
        default = (
            self.defaults[rule_id].params.get("weight", 1.0) if rule_id in self.defaults else 1.0
        )
        extra = limit = ""
        if rule_id == "rematch_gap":
            extra = self.points("rematch_gap_reward", self.param(rule_id, "reward_weight"))
        elif rule_id == "home_away_breaks":
            limit = str(self.param(rule_id, "max_run"))
        elif rule_id == "home_away_balance":
            limit = str(self.param(rule_id, "tolerance"))

        if rule_id == "expected_disruption":
            points = _points(soft.EXPECTED_DISRUPTION_WEIGHT)
        elif rule_id == "move_notice":
            points = _points(self.season.contingency_policy.move_notice_weight)
        elif rule_id == "schedule_stability":
            points = _points(self.param(rule_id, "weight"))
        elif rule_id == "rivalry_fixture_on_date":
            weights = sorted({f.weight for f in self.season.rivalry_fixtures})
            points = " or ".join(map(_points, weights)) or "the pairing's own points"
        elif rule_id == "fixed_requirement_preferred":
            weights = sorted({r.weight for r in self.season.fixed_requirements if not r.hard})
            points = " or ".join(map(_points, weights)) or "the date's own points"
        else:
            points = self.points(rule_id, default)
        return template.format(points=points, extra=extra, limit=limit)

    def reschedule_lines(self) -> list[str]:
        """What governs a re-plan's move of a match with no spare date (#220)."""
        policy = self.season.contingency_policy
        low = policy.reschedule_min_notice_days
        full = policy.reschedule_full_notice_days
        weight = policy.reschedule_notice_weight
        return [
            "A revision moves a match with no spare date out of its round: one day earlier or "
            "later if that works",
            _marked(
                f"Otherwise at least {low} days after it is known that it must move",
                value_origin("reschedule_min_notice_days", low),
            ),
            _marked(
                f"Notice counts for more up to {full} days",
                value_origin("reschedule_full_notice_days", full),
            ),
            _marked(
                f"Full notice is worth {_points(weight)} when the dates are compared",
                value_origin("reschedule_notice_weight", weight),
            ),
        ]

    def notice_lines(self) -> list[str]:
        """How long before its new date a planned move must be known (#280)."""
        policy = self.season.contingency_policy
        low = policy.reschedule_min_notice_days
        full = policy.reschedule_full_notice_days
        return [
            "A spare date falls after the day it is known that the match must move; where UEFA "
            "gives two days for a second leg, that is the later one",
            _marked(
                f"It is at least {low} days after that day, unless it moves the match one day only",
                value_origin("reschedule_min_notice_days", low),
            ),
            _marked(
                f"Between dates equally clear, a one-day move comes first, then more notice up to {full} days",
                value_origin("reschedule_full_notice_days", full),
            ),
        ]

    def day_cost_line(self) -> str:
        cost = self.season.contingency_policy.move_day_cost
        if cost:
            return f"Plus {_number(cost)} per day moved"
        return (
            "Nothing per day moved: a later date gives travelling fans longer to rebook "
            "[owner's choice; 30 Dec 2026]"
        )

    def layout_lines(self, label: str, value: Callable[[Any], str]) -> list[str]:
        if not any(c.round_layout for c in self.leagues):
            return ["No league sets a round layout this season, so it scores nothing"]
        return [
            self.per_league(
                label, lambda c: value(c.round_layout) if c.round_layout else "none set"
            )
        ]

    def home_tie_lines(self) -> list[str]:
        """The grounds cup and European ties take within the season (#277)."""
        lines = [
            "A home cup or European tie a team is sure to play takes its ground that day",
            (
                "One it plays only if it advances leaves the ground open; a match there that day "
                "then needs a spare date"
            ),
        ]
        for tie in home_ties(self.world, self.season, self.commitments).ties:
            if self.season.start <= tie.date <= self.season.end:
                condition = "" if tie.certain else ", if they advance"
                ground = self.venue_name(tie.venue)
                lines.append(f"{self.day(tie.date)}: {ground} — {tie.words(self.world)}{condition}")
        return lines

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
        if rule_id == "venue_double_booking":
            return self.home_tie_lines()
        if rule_id == "leg_ordering":
            return [
                self.per_league(
                    "Meetings per pair",
                    lambda c: c.rounds_per_pairing,
                    key="rounds_per_pairing",
                )
            ]
        if rule_id == "final_round_same_slot":
            return [
                self.per_league(
                    "Final-round kickoff",
                    lambda c: c.final_round_kickoff_time,
                    key="final_round_kickoff_time",
                )
            ]
        if rule_id == "round_day_quota":
            return [
                self.per_league(
                    "Most matches of one round on a weekday",
                    lambda c: c.day_quota,
                    text=lambda quota: _join(f"{d} {n}" for d, n in quota.items()) or "no limit",
                )
            ]
        if rule_id == "cup_round_conflict":
            return self.commitment_rest_lines(season.cup_competitions)
        if rule_id == "european_commitment_conflict":
            return self.commitment_rest_lines(season.european_competitions)
        if rule_id == "contingency_coverage":
            sure = (
                "Only rounds a team is sure to play block a date outright"
                if policy.hard_threshold >= 1
                else "A round blocks a date outright once the chance of playing it is "
                f"{_percent(policy.hard_threshold)} or more"
            )
            kinds = {
                "same_slot": "another day the same weekend or midweek",
                "reserve_date": "a reserve date",
                "next_free_slot": "the next free round date",
            }
            return [
                sure,
                f"A match moves at most {policy.max_fallback_days} days",
                "Between spare dates equal in every other way, the order is: "
                + _join(kinds[k] for k in policy.fallback_kinds),
                (
                    "A date a team is sure to play around, in one competition or another, "
                    "is no spare date"
                ),
                (
                    "A spare date clear of what either team may still reach comes first, "
                    "else the one least likely to be lost to it"
                ),
                *self.notice_lines(),
                *self.reschedule_lines(),
            ]
        if rule_id == "preferred_weekday":
            return [
                self.per_league("Preferred day", lambda c: c.preferred_weekday, text=str.capitalize)
            ]
        if rule_id == "consecutive_away_days":
            hours = _number(base.EvalContext.away_pairing_max_hours)
            return [f"Only when the two grounds are within {hours} hours of each other"]
        if rule_id == "season_start_finish":
            return [
                f"Exempt: {self.team(e.team)} — {e.reason}" for e in season.start_finish_exemptions
            ]
        if rule_id == "rematch_gap":
            return [
                self.per_league(
                    "Fewest rounds from one meeting to the next",
                    lambda c: c.min_rematch_gap_rounds,
                    key="min_rematch_gap_rounds",
                )
            ]
        if rule_id == "rest_comfort":
            return [self.per_league("Comfortable days off", lambda c: c.comfortable_rest_days)]
        if rule_id == "higher_risk_match_day":
            weights = sorted(
                {
                    c.weights.get(rule_id, self.defaults[rule_id].params["weight"])
                    for c in self.leagues
                }
            )
            lines = [
                f"{self.team(p.home_team)} v {self.team(p.away_team)}"
                f"{' (either at home)' if p.both_ways else ''}: avoid "
                f"{_join(d.capitalize() for d in p.avoid_weekdays)} — {p.reason}"
                for p in season.higher_risk_matches
            ]
            return lines + [
                _marked(f"Weight: {_points(w)}", value_origin(rule_id, w)) for w in weights
            ]
        if rule_id == "soft_venue_preference":
            return ["Discouraged dates are listed under Calendar"]
        if rule_id == "grass_season_edge":
            spring = date(season.year, *self.param(rule_id, "spring_cutoff"))
            autumn = date(season.year, *self.param(rule_id, "autumn_cutoff"))
            return [
                f"Good period at {_number(self.param(rule_id, 'reference_lat'))}° north: "
                f"{self.span(spring, autumn)}",
                f"It is {_number(self.param(rule_id, 'days_per_degree'))} days shorter at each end "
                "for each degree further north",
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
            ]
        if rule_id == "main_day_layout":
            return [
                *self.layout_lines(
                    "Early, main and late kickoff",
                    lambda r: _join(
                        (r.early_kickoff_time, r.main_kickoff_time, r.late_kickoff_time)
                    ),
                ),
                "One match takes the main time, two add the early one and three the late one",
                (
                    "The final round keeps its one shared time, a match with a set kickoff keeps it "
                    "and a moved match is outside the rule"
                ),
            ]
        if rule_id == "off_day_layout":
            return [
                *self.layout_lines(
                    "Matches a round on other days",
                    lambda r: (
                        f"{r.off_day_matches}, on "
                        + _join(f"{day.capitalize()} at {time}" for day, time in r.off_days.items())
                    ),
                ),
                "These still count as on the preferred day for that rule",
            ]
        if rule_id == "kickoffs_apart":
            return [
                self.per_league(
                    "Too close: kickoffs fewer minutes apart than",
                    lambda c: c.kickoffs_apart_minutes,
                ),
                self.per_league(
                    "Most points a day can cost",
                    lambda c: c.kickoffs_apart_daily_cap,
                    text=_number,
                ),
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
        return []

    def commitment_rest_lines(self, competition_ids: Sequence[str]) -> list[str]:
        """The rest each cup or European competition asks for, equal values on one line."""
        grouped: dict[tuple[int, Origin], list[str]] = {}
        for competition_id in competition_ids:
            competition = self.world.competition(competition_id)
            for name, qualifier in _stages(competition):
                # SINTEF's two days cover qualifiers, not the main tournaments.
                key = "european_min_rest_days" if qualifier else ""
                origin = value_origin(key, competition.min_rest_days)
                grouped.setdefault((competition.min_rest_days, origin), []).append(name)
        return [
            _marked(f"{days} days off around: {_join(names)}", origin)
            for (days, origin), names in grouped.items()
        ]

    def why_not_in_force(self, rule_id: str) -> str:
        reasons = {
            "cup_round_conflict": "no cup dates are on file for this season",
            "european_commitment_conflict": "no European matches are on file for this season",
            "home_between_european_legs": "no European qualifying ties are on file for this season",
            "contingency_coverage": "there is no cup or European round that a team may or may not reach",
            "contingency_collision": "there is no cup or European round that a team may or may not reach",
            "expected_disruption": "there is no cup or European round that a team may or may not reach",
            "move_notice": "there is no cup or European round that a team may or may not reach",
            "fixed_requirement_preferred": "every required home match is compulsory",
            "fixed_round_dates": "no round has a fixed date",
            "higher_risk_match_day": "no higher-risk match is configured this season",
            "round_day_quota": "no league sets a limit",
            "schedule_stability": "it applies only when an existing schedule is revised",
        }
        return reasons.get(rule_id, "nothing this season calls for it")

    def rule_entry(self, rule_id: str, kind: str) -> Entry:
        text = describe(rule_id, self.leagues)
        if kind == "soft":
            text = f"{text} {self.effect(rule_id)}"
        origin = RULES.get(rule_id, Origin())
        lines = self.rule_lines(rule_id)
        if rule_id not in self.active:
            # A pointer to the calendar has nothing to point at.
            values = [line for line in lines if "listed under Calendar" not in line]
            lines = [f"Not in force: {self.why_not_in_force(rule_id)}", *values]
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
                "Preferences. Each one earns or costs points; more points make a better schedule.",
            ),
        ):
            entries = tuple(self.rule_entry(i, kind) for i in ids if kinds.get(i, "soft") == kind)
            sections.append(Section(title, intro, entries))
        return sections

    # -- calendar -----------------------------------------------------------

    def calendar_line(
        self,
        kind: str,
        start: date,
        end: date,
        reason: str,
        who: str = "",
        *,
        verified: bool = True,
    ) -> str:
        line = self.span(start, end)
        if reason:
            line += f": {reason}"
        if who and who != "everyone":
            line += f" — {who}"
        origin = calendar_origin(kind, reason)
        if origin.note:
            self.notes.setdefault(kind, {})[origin.note] = None
        return _marked(line, Origin(origin.origin, "" if verified else UNVERIFIED))

    def closed_entries(self) -> list[tuple[date, date, str]]:
        season = self.season
        rows = [
            (
                b.date,
                b.date,
                self.calendar_line("closed", b.date, b.date, b.reason, verified=b.verified),
            )
            for b in season.global_blackouts
        ]
        rows += [
            (
                r.start,
                r.end,
                self.calendar_line(
                    "closed",
                    r.start,
                    r.end,
                    r.reason,
                    self.scope(r.gender, r.competitions),
                    verified=r.verified,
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
        rows = [(b.date, b.date, b.venue, b.reason, b.verified) for b in season.venue_blackouts]
        rows += [
            (r.start, r.end, r.venue, r.reason, r.verified) for r in season.venue_blackout_ranges
        ]
        # Single days of one kind of event at one ground share a line (#235).
        groups: dict[tuple[str, str, bool], list[tuple[date, date, str, str, bool]]] = {}
        for row in sorted(rows):
            start, end, venue, reason, verified = row
            kind = reason.partition(":")[0]
            key = (venue, kind if start == end else f"{start} {reason}", verified)
            groups.setdefault(key, []).append(row)
        lines = []
        for (venue, kind, verified), group in groups.items():
            start, end, _, reason, _ = group[0]
            if len(group) == 1:
                lines.append(
                    self.calendar_line(
                        "venue", start, end, reason, self.venue_name(venue), verified=verified
                    )
                )
                continue
            label = f"{kind} — {self.venue_name(venue)}"
            if not verified:
                label += f", {UNVERIFIED}"
            lines += self.grouped_dates((label, row[0]) for row in group)
        # Where a team goes instead when its own ground is one of the above (#244).
        for team_id, venues in sorted(season.alternate_venues.items()):
            if team_id in self.world.teams:
                grounds = " or ".join(self.venue_name(v) for v in venues)
                home = self.venue_name(self.world.team(team_id).home_venue)
                lines.append(
                    f"{self.world.team_label(team_id)} plays at {grounds} on days "
                    f"{home} is unavailable"
                )
        for pair in season.paired_home_grounds:
            if pair.home_team not in self.world.teams:
                continue
            name = self.world.team_label
            span = "day" if pair.within_days == 1 else f"{pair.within_days} days"
            line = (
                f"{name(pair.home_team)} v {name(pair.away_team)} is played at "
                f"{self.venue_name(pair.venue)} when {name(pair.with_home_team)} v "
                f"{name(pair.with_away_team)} is the {span} before or after"
            )
            lines.append(_marked(line, Origin(pair.origin, pair.note)))
        return lines

    def discouraged_lines(self) -> list[str]:
        season = self.season
        rows = [(n.date, n.date, n.reason, "", n.verified) for n in season.discouraged_dates]
        rows += [
            (r.start, r.end, r.reason, self.scope(r.gender, r.competitions), r.verified)
            for r in season.discouraged_ranges
        ]
        return [
            self.calendar_line("discouraged", start, end, reason, who, verified=verified)
            for start, end, reason, who, verified in sorted(rows)
        ]

    def requirement_lines(self) -> list[str]:
        lines = []
        for r in sorted(self.season.fixed_requirements, key=lambda r: (r.date, r.home_team)):
            agreed = (r.date.month, r.date.day) == (5, 16) and r.home_team in MAY_16_AGREEMENT
            origin = Origin(REQUIREMENT) if agreed else Origin()
            if r.hard and (r.date, r.home_team) in OWNER_HOME_DATES:
                origin = Origin(OWNER)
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
            if not r.verified:
                origin = Origin(origin.origin, UNVERIFIED)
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
            (
                f"{r.reason or 'Reserve'}, room for {r.capacity} matches"
                + ("" if r.verified else f", {UNVERIFIED}"),
                r.date,
            )
            for r in dates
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
            self.per_league(
                "Kickoff times for other matches", lambda c: c.kickoff_slots, text=_join
            ),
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
            ("Extra round dates", "", self.extra_slot_lines()),
            (
                "Midweeks a match may be moved forward to",
                "move",
                [
                    self.calendar_line("move", w.start, w.end, w.reason, verified=w.verified)
                    for w in season.move_midweeks
                ],
            ),
            ("Reserve dates (kept free for moved matches)", "", self.reserve_lines()),
            ("Chances of going further in the cups and Europe", "", self.chance_lines()),
            ("Results already known", "", self.result_lines()),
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

    def chance_lines(self) -> list[str]:
        """How likely a team is to reach each cup or European round; equal lines merged."""
        season = self.season
        grouped: dict[str, list[str]] = {}
        ties: dict[str, list[str]] = {}
        for competition_id in (*season.cup_competitions, *season.european_competitions):
            competition = self.world.competition(competition_id)
            rounds: list[CupRound | MainTournamentRound] = [
                *competition.cup_rounds,
                *competition.knockout_rounds,
            ]
            if rounds:
                text = f"{_percent(competition.advance_probability)} to get through a round"
                own = [
                    f"{r.name} {_percent(r.advance_probability)}"
                    for r in rounds
                    if r.advance_probability is not None
                ]
                if own:
                    text += f", except {_join(own)}"
                grouped.setdefault(text, []).append(competition.name)
            for round_ in competition.european_rounds:
                for tie in round_.ties:
                    # Only ties that differ from "sure to be in it, even chance to win".
                    at = f"{competition.name} {round_.name}"
                    if tie.entry_probability != 1.0:
                        odds = f"{_percent(tie.entry_probability)} to be in {at}"
                        ties.setdefault(self.team(tie.team), []).append(odds)
                    if tie.win_probability != 0.5:
                        odds = f"{_percent(tie.win_probability)} to get through {at}"
                        ties.setdefault(self.team(tie.team), []).append(odds)
        lines = [f"{_join(names)}: {text}" for text, names in grouped.items()]
        if season.european_competitions:
            lines.append("A European tie is an even chance unless listed here")
            lines += [f"{team}: {'; '.join(odds)}" for team, odds in ties.items()]
        return lines

    def result_lines(self) -> list[str]:
        """Results already known when the season was written, one line per round and result."""
        grouped: dict[tuple[str, str, str], list[str]] = {}
        for team_id, competitions in self.season.known_outcomes.items():
            for competition_id, rounds in competitions.items():
                for round_id, result in rounds.items():
                    key = (competition_id, round_id, result)
                    grouped.setdefault(key, []).append(self.team(team_id))
        wording = {"won": "won", "lost": "went out", "reached": "are in it, not yet played"}
        lines = []
        for (competition_id, round_id, result), teams in grouped.items():
            competition = self.world.competition(competition_id)
            names = {r.id: r.name for r in competition.cup_rounds}
            names.update({r.id: r.name for r in competition.european_rounds})
            name = names.get(round_id, round_id)
            lines.append(
                f"{competition.name}, {name} — {wording.get(result, result)}: {_join(teams)}"
            )
        return lines

    # -- constants ----------------------------------------------------------

    def constants_section(self) -> Section:
        overrides = len(self.world.travel_overrides)

        def entry(title: str, path: str, *lines: str) -> Entry:
            return Entry(title, f"Set in {path}.", lines)

        move_names = {
            "same_slot": "same weekend",
            "reserve_date": "reserve date",
            "next_free_slot": "next free date",
        }
        kind_costs = _join(
            f"{move_names[k]} {_number(v)}" for k, v in contingency.KIND_COST.items()
        )
        return Section(
            "Fixed values in the code",
            "Not set in the data files.",
            (
                entry(
                    "Travel between grounds",
                    "terminliste/model/travel.py and terminliste/scoring/base.py",
                    f"A trip over {_number(travel.UNTRAVELABLE_THRESHOLD_HOURS)} hours counts as "
                    "too far",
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
                    f"While searching, one broken hard rule counts as {_number(base.HARD_PENALTY)} "
                    "lost points",
                    f"With any broken hard rule the score is at most "
                    f"{_number(base.INFEASIBLE_CEILING)}, and falls further with each one "
                    f"(rate {_number(base.INFEASIBLE_DECAY)})",
                    "Otherwise it rises with the points per match; dividing them by "
                    f"{_number(base.SOFT_SCALE)} sets how steeply",
                ),
                entry(
                    "Cost of moving a match",
                    "terminliste/contingency.py and terminliste/scoring/soft.py",
                    f"Cost of a move by where it goes: {kind_costs}",
                    "A match with no spare date, or a spare date lost to a later round, costs "
                    f"{_number(max(contingency.KIND_COST.values()))} plus "
                    f"{_number(contingency.NO_DATE_DAY_COST)} for each of the "
                    f"{self.season.contingency_policy.max_fallback_days} days a match may move",
                    self.day_cost_line(),
                    f"Expected disruption weight: {_number(soft.EXPECTED_DISRUPTION_WEIGHT)}",
                ),
                entry(
                    "Choosing the date of each round",
                    "terminliste/slot_planner.py",
                    "Costs when the round dates are picked; the cheapest set wins",
                    f"Per team with a certain cup or European clash: "
                    f"{_number(slot_planner._CLASH_COST)}",
                    f"Required date not covered: {_number(slot_planner._UNCOVERED_REQUIREMENT_COST)}",
                    f"Off the preferred weekday: {_number(slot_planner._OFF_WEEKDAY_COST)}",
                    f"Holiday or midweek date: {_number(slot_planner._EXTRA_SLOT_COST)}",
                    f"Discouraged date: {_number(slot_planner._DISCOURAGED_COST)}",
                    f"More than {slot_planner.CONTINGENT_FREE_TEAMS} teams that might clash: "
                    f"{_number(slot_planner.CONTINGENT_CLASH_COST)} times the number over, squared",
                ),
                entry(
                    "Size of the report page",
                    "terminliste/report/limits.py",
                    _marked(
                        f"Under {_number(limits.MAX_BYTES)} bytes and "
                        f"{_number(limits.MAX_GZIP_BYTES)} gzipped",
                        value_origin("byte_limits", (limits.MAX_BYTES, limits.MAX_GZIP_BYTES)),
                    ),
                    _marked(
                        f"Under {_number(limits.MAX_NODES)} elements",
                        value_origin("node_limit", limits.MAX_NODES),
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
            f"that way (see {SOURCE_DOC}); everything else is a {DEFAULT}."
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
            out += ["", *wrap(entry.heading, "", "  ")]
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
