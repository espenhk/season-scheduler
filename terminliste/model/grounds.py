"""Which ground a home match is played on (#244).

A team plays at its `home_venue` unless that is closed for the day and one of the
season's `alternate_venues` for it is open. The choice follows from the day alone,
so no solver searches over it.

The one exception is a `paired_home_grounds` fixture, whose ground also depends
on the date of the other fixture (#261). `repair` settles it once dates are
fixed, and whenever either match has moved. Whether the ground is free of other matches is the
`venue_double_booking` rule's business.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from datetime import date
from typing import Any

from .loader import World
from .schema import Match, Season


class Grounds:
    def __init__(self, world: World, season: Season, frozen: Collection[str] = ()) -> None:
        # A revision's frozen matches, by key: a pairing never changes their ground.
        self._frozen = frozenset(frozen)
        self._primary = {team_id: team.home_venue for team_id, team in world.teams.items()}
        self.alternates = {
            team_id: tuple(venues)
            for team_id, venues in season.alternate_venues.items()
            if team_id in world.teams
        }
        self.pairs = tuple(p for p in season.paired_home_grounds if p.home_team in world.teams)
        self.paired_homes = frozenset(
            t for p in self.pairs for t in (p.home_team, p.with_home_team)
        )
        # Teams whose ground is not always the one their match already stands at.
        self._changing = frozenset(self.alternates) | {p.home_team for p in self.pairs}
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
        """The ground `team_id` hosts on `day`, pairings aside."""
        return self._elsewhere.get((team_id, day)) or self._primary[team_id]

    def at(self, team_id: str, day: date, venue_id: str) -> str:
        """The ground for a match standing at `venue_id` once it is put on `day`.

        Only a team with alternates or a pairing changes ground; any other keeps
        `venue_id`.
        """
        return self.of(team_id, day) if team_id in self._changing else venue_id

    def by_day(
        self, team_id: str, venue_id: str, days: Iterable[date], current: date | None = None
    ) -> dict[date, str]:
        """The `days` on which the match is not at `venue_id`. On `current`, the day
        it already has, it stays unless the ground is closed."""
        if team_id not in self._changing:
            return {}
        return {
            day: ground
            for day in days
            if (day != current or self.closed(venue_id, day))
            and (ground := self.of(team_id, day)) != venue_id
        }

    def repair(
        self, matches: Sequence[Any], changed: Collection[int] | None = None
    ) -> dict[int, str]:
        """The paired matches standing at the wrong ground, as index -> ground.

        With `changed`, only pairs where one of the two matches is among those
        indexes are looked at, so a ground a published list names stays until then.
        A frozen match is left where it is.
        """
        found: dict[int, str] = {}
        for pair in self.pairs:
            match_at = other_at = None
            for i, m in enumerate(matches):
                if m.home_team == pair.home_team and m.away_team == pair.away_team:
                    match_at = i
                elif m.home_team == pair.with_home_team and m.away_team == pair.with_away_team:
                    other_at = i
            if match_at is None or (
                changed is not None and match_at not in changed and other_at not in changed
            ):
                continue
            match = matches[match_at]
            if self._frozen and match.key in self._frozen:
                continue
            other_day = None if other_at is None else matches[other_at].date
            venue = self.paired(pair.home_team, pair.away_team, match.date, other_day)
            if venue != match.venue:
                found[match_at] = venue
        return found

    def paired(self, home: str, away: str, day: date, other_day: date | None) -> str:
        """The ground of `home` v `away` on `day`, its other fixture on `other_day`."""
        for pair in self.pairs:
            if (
                (pair.home_team, pair.away_team) == (home, away)
                and other_day is not None
                and 1 <= abs((other_day - day).days) <= pair.within_days
                and not self.closed(pair.venue, day)
            ):
                return pair.venue
        return self.of(home, day)

    def settle(self, matches: list[Match], changed: Collection[int] | None = None) -> list[Match]:
        """`matches` with the paired ones on their ground (see `repair`)."""
        found = self.repair(matches, changed)
        if not found:
            return matches
        return [
            m.model_copy(update={"venue": found[i]}) if i in found else m
            for i, m in enumerate(matches)
        ]
