"""The cup and European ties a team is drawn to play at home, each taking a ground
for its day (#277).

Only a tie whose home side the data states counts: a home cup tie (`CupTie.home`)
or the home leg of a European one (`EuropeanTie.home_leg`). It takes the ground the
tie names, else the team's own. A tie the team is sure to play bars every other
league match from the ground; one that depends on advancing only exposes such a
match, which then needs a fallback like any other contingent clash.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date

from ..model.grounds import Grounds
from ..model.loader import World
from ..model.schema import Season
from .commitments import Commitment, CommitmentSet


@dataclass(frozen=True)
class HomeTie:
    team_id: str
    venue: str
    date: date
    node_id: str
    source: str
    opponent: str
    probability: float
    # The team is sure to play it (`Commitment.hard`).
    certain: bool

    def words(self, world: World) -> str:
        """ "Brann's cup tie v Egersund"."""
        kind = "cup" if self.source == "cup" else "European"
        against = "" if self.opponent == "TBD" else f" v {self.opponent}"
        return f"{world.team_label(self.team_id)}'s {kind} tie{against}"

    def reason(self, world: World) -> str:
        return f"{world.venue(self.venue).name} is taken by {self.words(world)}"


class HomeTies:
    def __init__(self, ties: Iterable[HomeTie] = ()) -> None:
        self.ties = tuple(sorted(ties, key=lambda t: (t.date, t.venue, t.team_id, t.node_id)))
        cells: dict[tuple[str, date], list[HomeTie]] = {}
        for tie in self.ties:
            cells.setdefault((tie.venue, tie.date), []).append(tie)
        self._cells = {cell: tuple(found) for cell, found in cells.items()}

    def __bool__(self) -> bool:
        return bool(self.ties)

    def at(self, venue: str, day: date) -> tuple[HomeTie, ...]:
        return self._cells.get((venue, day), ())

    def blocking(self, venue: str, day: date, teams: Collection[str] = ()) -> HomeTie | None:
        """A tie sure to be played at `venue` on `day` by none of `teams`: a team's own
        tie is its commitment, which the rest rules already hold against it."""
        return next((t for t in self.at(venue, day) if t.certain and t.team_id not in teams), None)


def home_ties(world: World, season: Season, commitments: CommitmentSet) -> HomeTies:
    """The home ties among `commitments`, so one a team is out of takes no ground."""
    grounds = Grounds(world, season)
    found = []
    for commitment in commitments:
        if commitment.reached_probability <= 0 or commitment.team_id not in world.teams:
            continue
        drawn = _drawn(world, commitment)
        if drawn is None:
            continue
        opponent, venue = drawn
        found.append(
            HomeTie(
                team_id=commitment.team_id,
                venue=venue or grounds.of(commitment.team_id, commitment.date),
                date=commitment.date,
                node_id=commitment.node_id,
                source=commitment.source,
                opponent=opponent,
                probability=commitment.reached_probability,
                certain=commitment.hard,
            )
        )
    return HomeTies(found)


def _drawn(world: World, commitment: Commitment) -> tuple[str, str | None] | None:
    """(opponent, stated ground) when `commitment` is a tie drawn at home, else None."""
    competition = world.competitions.get(commitment.competition_id)
    if competition is None:
        return None
    # The outcome tree's node id is "team/competition/round".
    round_id = commitment.node_id.rsplit("/", 1)[-1]
    if commitment.source == "cup":
        cup_round = next((r for r in competition.cup_rounds if r.id == round_id), None)
        for tie in cup_round.ties if cup_round else ():
            if tie.team == commitment.team_id and tie.home is True:
                return tie.opponent_label(), tie.venue
        return None
    european_round = next((r for r in competition.european_rounds if r.id == round_id), None)
    leg = "first" if commitment.label.endswith("(first leg)") else "second"
    for european in european_round.ties if european_round else ():
        if european.team == commitment.team_id and european.home_leg == leg:
            venue = european.first_leg_venue if leg == "first" else None
            return european.opponent_label(leg), venue
    return None


__all__ = ["HomeTie", "HomeTies", "home_ties"]
