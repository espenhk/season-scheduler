"""Which ground a home match is played on (#244).

A team plays at its `home_venue` unless that is closed for the day and one of the
season's `alternate_venues` for it is open. The choice follows from the day alone,
so no solver searches over it. Whether the ground is free of other matches is the
`venue_double_booking` rule's business.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from .loader import World
from .schema import Season


class Grounds:
    def __init__(self, world: World, season: Season) -> None:
        self._primary = {team_id: team.home_venue for team_id, team in world.teams.items()}
        self.alternates = {
            team_id: tuple(venues)
            for team_id, venues in season.alternate_venues.items()
            if team_id in world.teams
        }
        self._closed = season.venue_blacked_out_dates
        self._elsewhere: dict[tuple[str, date], str] = {}
        for team_id, venues in self.alternates.items():
            for day in self._closed.get(self._primary[team_id], ()):
                spare = next((v for v in venues if not self.closed(v, day)), None)
                if spare is not None:
                    self._elsewhere[(team_id, day)] = spare

    def closed(self, venue_id: str, day: date) -> bool:
        return day in self._closed.get(venue_id, ())

    def of(self, team_id: str, day: date) -> str:
        """The ground `team_id` hosts on `day`."""
        return self._elsewhere.get((team_id, day)) or self._primary[team_id]

    def at(self, team_id: str, day: date, venue_id: str) -> str:
        """The ground for a match standing at `venue_id` once it is put on `day`.

        Only a team with alternates changes ground; any other keeps `venue_id`.
        """
        return self.of(team_id, day) if team_id in self.alternates else venue_id

    def by_day(
        self, team_id: str, venue_id: str, days: Iterable[date], current: date | None = None
    ) -> dict[date, str]:
        """The `days` on which the match is not at `venue_id`. On `current`, the day
        it already has, it stays unless the ground is closed."""
        if team_id not in self.alternates:
            return {}
        return {
            day: ground
            for day in days
            if (day != current or self.closed(venue_id, day))
            and (ground := self.of(team_id, day)) != venue_id
        }
