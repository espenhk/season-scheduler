"""One option's season at a glance: rounds and home double-headers per month, and each
league's breaks (#272)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from ..display import short_date
from ..model.loader import World
from ..model.schema import Season
from ..solvers.base import Candidate

# A shorter closure is a holiday, not a break in the season.
_BREAK_DAYS = 5


def _break_name(reason: str) -> str:
    text = re.sub(r"\s*\([^)]*\)$", "", reason).replace("FIFA window", "international break")
    text = text or "closed"
    return text[0].lower() + text[1:] if text.startswith("Summer") else text


def _span(start: date, end: date) -> str:
    first = short_date(start).split(" ", 1)[1]
    last = short_date(end).split(" ", 1)[1]
    if start.month == end.month:
        first = first.split(" ")[0]
    return f"{first}–{last}"


def _breaks(season: Season, competition_id: str, gender: str, first: date, last: date) -> list:
    found = [
        r
        for r in season.global_blackout_ranges
        if (r.gender is None or r.gender == gender)
        and (not r.competitions or competition_id in r.competitions)
        and (r.end - r.start).days + 1 >= _BREAK_DAYS
        and r.start <= last
        and r.end >= first
    ]
    # A window inside a longer break adds nothing.
    outer = [
        r
        for r in found
        if not any(
            o is not r
            and o.start <= r.start
            and r.end <= o.end
            and (o.start, o.end) != (r.start, r.end)
            for o in found
        )
    ]
    spans = {(r.start, r.end): _break_name(r.reason) for r in sorted(outer, key=lambda r: r.start)}
    return [{"dates": _span(*span), "name": name} for span, name in spans.items()]


def season_glance(world: World, season: Season, candidate: Candidate) -> dict | None:
    matches = candidate.matches
    if not matches:
        return None
    leagues = [c for c in season.competitions if any(m.competition_id == c for m in matches)]
    days: dict[tuple[str, int], Counter] = {}
    for match in matches:
        days.setdefault((match.competition_id, match.round_index), Counter())[match.date] += 1
    # A round counts in the month of its main day.
    rounds = Counter(
        (competition, counts.most_common(1)[0][0].month)
        for (competition, _), counts in days.items()
    )
    home = candidate.score.result("consecutive_home_days")
    dates = {m.key: m.date for m in matches}
    doubles = Counter(
        min(dates[key] for key in event.match_keys).month
        for event in (home.events if home else [])
        if event.match_keys and all(key in dates for key in event.match_keys)
    )
    months = sorted({month for _, month in rounds})
    return {
        "leagues": [world.competition(c).name for c in leagues],
        "months": [
            {
                "label": date(season.year, month, 1).strftime("%B"),
                "rounds": [rounds[(c, month)] for c in leagues],
                "doubles": doubles[month],
            }
            for month in range(months[0], months[-1] + 1)
        ],
        "doubles": sum(doubles.values()) if home else None,
        "breaks": [
            {
                "league": world.competition(c).name,
                "items": _breaks(
                    season,
                    c,
                    world.competition(c).gender,
                    min(m.date for m in matches if m.competition_id == c),
                    max(m.date for m in matches if m.competition_id == c),
                ),
            }
            for c in leagues
        ],
    }
