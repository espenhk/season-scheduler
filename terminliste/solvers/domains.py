"""Which days a fixture may statically take (#11).

A day passes when it clears the blackouts and both teams' hard commitments
plus rest, finds the ground free of other teams' certain home ties (#277), and falls on or after `earliest` (a re-plan's freeze date, #13).
None of that depends on the rest of the schedule, so it is looked up rather
than recomputed per proposed move, and a fixture with no such day inside its
round's slot is a data or planning problem worth reporting before any search
runs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from ..model.calendar import SeasonCalendar
from ..model.grounds import Grounds
from ..model.slots import RoundSlot
from ..rounds.commitments import CommitmentSet
from ..rounds.home_ties import HomeTies


class DayDomains:
    def __init__(
        self,
        calendars: dict[str, SeasonCalendar],
        commitments: CommitmentSet,
        earliest: date | None = None,
        grounds: Grounds | None = None,
        ties: HomeTies | None = None,
    ) -> None:
        self._calendars = calendars
        self._grounds = grounds
        self._ties = ties or HomeTies()
        self._commitments = commitments
        self._earliest = earliest
        self._allowed: dict[tuple[str, str, str, str, date], bool] = {}
        # Keyed by slot identity: slots are shared, long-lived plan objects.
        self._days: dict[tuple[int, str, str, str], tuple[date, ...]] = {}
        self._slots: dict[int, RoundSlot] = {}

    def allows(self, home: str, away: str, venue: str, competition_id: str, day: date) -> bool:
        """Whether `day` clears the blackouts and the hard commitments of both
        teams."""
        key = (competition_id, home, away, venue, day)
        cached = self._allowed.get(key)
        if cached is None:
            if self._grounds is not None:
                venue = self._grounds.at(home, day, venue)
            commitments = self._commitments
            cached = (
                (self._earliest is None or day >= self._earliest)
                and self._calendars[competition_id].is_allowed(day, venue)
                and not (commitments.blocked(home, day) or commitments.blocked(away, day))
                and self._ties.blocking(venue, day, (home, away)) is None
            )
            self._allowed[key] = cached
        return cached

    def days(self, slot: RoundSlot, home: str, away: str, venue: str) -> tuple[date, ...]:
        """The slot's days this fixture may statically be played on."""
        key = (id(slot), home, away, venue)
        cached = self._days.get(key)
        if cached is None:
            self._slots[id(slot)] = slot  # keeps the id from being reused
            cached = tuple(
                day for day in slot.days if self.allows(home, away, venue, slot.competition_id, day)
            )
            self._days[key] = cached
        return cached

    def empty_fixtures(self, matches: Sequence) -> list:
        """Matches with no admissible day in their round's slot."""
        return [
            m
            for m in matches
            if m.slot is not None and not self.days(m.slot, m.home_team, m.away_team, m.venue)
        ]
