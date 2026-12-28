"""Kickoff-time assignment for a placed schedule.

Kickoff time is not searched — both solver backends only decide dates — so
this fills in `Match.kickoff_time` once a schedule's dates are fixed:

* Every league's final round gets one shared time
  (`Competition.final_round_kickoff_time`), which is what lets
  `FinalRoundSameSlot` pass.
* A match named by a hard `FixedRequirement` with an explicit `kickoff_time`
  (Tromsø's Midnight Sun Match) gets that time.
* With a `Competition.round_layout`, a round's matches on the preferred weekday
  take the early, main and late times `MainDayLayout` requires (#249), and its
  matches on an off day that day's time.
* Everything else gets one of `Competition.kickoff_slots`, picked by a stable
  hash of the fixture key so kickoffs don't move between identical runs, and
  clear of the other league's kickoffs that day where a slot allows (#247).
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from datetime import date

from ..model.loader import World
from ..model.schema import WEEKDAYS, Competition, FixedRequirement, Match, RoundLayout, minutes


def final_round_index(competition: Competition) -> int:
    """0-based index of a league's last round — its last leg's last round."""
    return competition.rounds - 1


def away_road_hours(world: World, travel) -> Callable[[Match], float]:
    """Road hours home for a match's away team."""

    def hours(match: Match) -> float:
        home_ground = world.team(match.away_team).home_venue
        return 0.0 if home_ground == match.venue else travel.road_hours(home_ground, match.venue)

    return hours


def _digest(match: Match) -> int:
    return zlib.crc32(match.key.encode("utf-8"))


def _main_day_times(
    free: list[Match],
    kept: list[str],
    layout: RoundLayout,
    away_hours: Callable[[Match], float],
) -> dict[str, str]:
    """Kickoffs for a round-day's `free` matches, `kept` being those already set.

    The late match is the one whose away team has the shortest road home, so
    that it does not trip `late_kickoff_long_travel`, and the early one the
    longest.
    """
    total = len(free) + len(kept)
    left = sorted(free, key=lambda m: (away_hours(m), _digest(m)))
    times: dict[str, str] = {}
    if total >= 3 and layout.late_kickoff_time not in kept and left:
        times[left.pop(0).key] = layout.late_kickoff_time
    if total >= 2 and layout.early_kickoff_time not in kept and left:
        times[left.pop().key] = layout.early_kickoff_time
    times.update((m.key, layout.main_kickoff_time) for m in left)
    return times


def assign_kickoff_times(
    matches: list[Match],
    competitions: list[Competition],
    requirements: list[FixedRequirement] | None = None,
    fixed: dict[str, str | None] | None = None,
    away_hours: Callable[[Match], float] | None = None,
) -> list[Match]:
    """Return `matches` with `kickoff_time` filled in.

    `fixed` maps a match key to the kickoff it keeps, even none, for the matches
    of a re-plan that are already announced (#13). `away_hours` decides which
    match of a round gets the late kickoff (see `away_road_hours`).

    Non-destructive: returns a new list, leaving the input untouched.
    """
    by_competition = {c.id: c for c in competitions}
    explicit: dict[tuple[str, str, object], str] = {
        (r.competition, r.home_team, r.date): r.kickoff_time
        for r in requirements or []
        if r.kickoff_time is not None
    }

    times: dict[str, str | None] = {}
    main_days: dict[tuple[date, str, int], list[Match]] = {}
    # Kickoffs already set on a main day, which the shape is filled around.
    kept: dict[tuple[date, str, int], list[str]] = {}
    # Kickoffs set so far, by day, as (competition, minutes).
    taken: dict[date, list[tuple[str, int]]] = {}
    open_slots: list[Match] = []

    def put(match: Match, kickoff: str | None) -> None:
        times[match.key] = kickoff
        if kickoff is not None:
            taken.setdefault(match.date, []).append((match.competition_id, minutes(kickoff)))

    for m in matches:
        competition = by_competition.get(m.competition_id)
        layout = competition.round_layout if competition else None
        requirement = explicit.get((m.competition_id, m.home_team, m.date))
        final = competition is not None and m.round_index == final_round_index(competition)
        day_key = (m.date, m.competition_id, m.round_index)
        on_main_day = (
            layout is not None
            and not final
            and not m.moved
            and requirement is None
            and m.date.weekday() == WEEKDAYS.index(competition.preferred_weekday)
        )
        if fixed is not None and m.key in fixed:
            put(m, fixed[m.key])
            if on_main_day and fixed[m.key] is not None:
                kept.setdefault(day_key, []).append(fixed[m.key])
        elif requirement is not None:
            put(m, requirement)
        elif competition is None:
            put(m, m.kickoff_time)
        elif final:
            put(m, competition.final_round_kickoff_time)
        elif on_main_day:
            main_days.setdefault(day_key, []).append(m)
        elif layout is not None and WEEKDAYS[m.date.weekday()] in layout.off_days:
            put(m, layout.off_days[WEEKDAYS[m.date.weekday()]])
        elif layout is not None and m.date.weekday() == WEEKDAYS.index(
            competition.preferred_weekday
        ):
            put(m, layout.main_kickoff_time)
        elif competition.kickoff_slots:
            open_slots.append(m)
        else:
            put(m, m.kickoff_time)

    for day_key in sorted(main_days):
        free = main_days[day_key]
        layout = by_competition[day_key[1]].round_layout
        chosen = _main_day_times(free, kept.get(day_key, []), layout, away_hours or (lambda _: 0.0))
        for m in free:
            put(m, chosen[m.key])

    for m in sorted(open_slots, key=lambda m: (m.date, m.key)):
        competition = by_competition[m.competition_id]
        slots = competition.kickoff_slots
        start = _digest(m) % len(slots)
        # The hashed slot first, so it stands unless another one overlaps less.
        rotated = slots[start:] + slots[:start]
        others = [t for cid, t in taken.get(m.date, ()) if cid != m.competition_id]
        put(
            m,
            min(
                rotated,
                key=lambda s: sum(
                    abs(minutes(s) - t) < competition.kickoffs_apart_minutes for t in others
                ),
            ),
        )

    return [
        m if times[m.key] == m.kickoff_time else m.model_copy(update={"kickoff_time": times[m.key]})
        for m in matches
    ]


__all__ = ["assign_kickoff_times", "away_road_hours", "final_round_index"]
