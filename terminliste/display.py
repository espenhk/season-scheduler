"""Reader-facing formatting shared by warning builders, so a note says
"Sat 22 Aug" and a team's name rather than an ISO date and a raw id."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model.loader import World
    from .model.schema import Match

_LEG_SUFFIX = re.compile(r" \((?:first|second) leg\)$")
_MATCHDAY = re.compile(r"^(.*): Matchday \d+$")


def short_date(day: date, season_year: int | None = None) -> str:
    """ "Sat 22 Aug"; the year is added when it differs from `season_year`, as
    for a cup round that runs into the next calendar year."""
    text = f"{day.strftime('%a')} {day.day} {day.strftime('%b')}"
    if season_year is not None and day.year != season_year:
        text += f" {day.year}"
    return text


def percent(probability: float) -> str:
    """A probability as whole percent, halves up; "<1%" for a small but real chance."""
    whole = int(100 * probability + 0.5)
    if not whole and probability > 1e-4:
        return "<1%"
    return f"{whole}%"


def fixture_name(world: World, match: Match) -> str:
    return f"{world.team_label(match.home_team)} v {world.team_label(match.away_team)}"


def either(names: Iterable[str], last: str = "or") -> str:
    """ "A", "A or B", "A, B or C"."""
    listed = list(names)
    if len(listed) < 2:
        return "".join(listed)
    return f"{', '.join(listed[:-1])} {last} {listed[-1]}"


def round_label(label: str) -> str:
    """A commitment label as a round name: no leg suffix, and a league phase's
    matchdays read as one."""
    label = _LEG_SUFFIX.sub("", label)
    matchday = _MATCHDAY.match(label)
    return f"{matchday.group(1)} league phase" if matchday else label


def reach_phrase(label: str) -> str:
    """What reaching a round reads as in a sentence: "the UEFA Champions League
    league phase", "round 3 of NM Cupen"."""
    name = round_label(label)
    if name.endswith(" league phase"):
        return f"the {name}"
    competition, _, stage = name.partition(": ")
    if not stage:
        return f"the {name}"
    if stage.startswith("Round "):
        return f"{stage[0].lower()}{stage[1:]} of {competition}"
    return f"the {stage[0].lower()}{stage[1:]} of {competition}"


def event_date(ctx: object, day: date) -> str:
    """A date in a scored event's detail, with the year when it is not the season's."""
    season = getattr(ctx, "season", None)
    return short_date(day, getattr(season, "year", None))


def competition_name(world: World, competition_id: str) -> str:
    competition = world.competitions.get(competition_id)
    return competition.name if competition else competition_id
