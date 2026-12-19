"""Turn a finished schedule into what CP-SAT needs to start from it (#128).

CP-SAT builds its own round-robin draw, and a hint only fits a model whose
pairings sit in the same rounds. Local search changes both: it draws a random
round robin in some restarts and its partial moves move pairings between
rounds. So instead of asking CP-SAT to reproduce the draw, the draw is read off
the schedule: `start_fixtures` gives the schedule's own pairings, with rounds
renumbered in slot order (CP-SAT keeps round order), and the model is built on
those. `hints_for` then maps each match to the Level 1 slot and Level 2 day it
sits in and says which it could not place.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from ..model.schema import Competition, Fixture
from .base import Candidate


@dataclass
class StartHints:
    """What `hints_for` found in a start schedule, by the model's own names."""

    # (league, round) -> index into the league's `slots`.
    slot_of: dict[tuple[str, int], int] = field(default_factory=dict)
    # Match key (`league:round:home-away`) -> its date, for matches whose day the model offers.
    dates: dict[str, date] = field(default_factory=dict)
    total: int = 0
    skipped: list[str] = field(default_factory=list)
    # Hinted solves made, and those that fell back to a partial hint with no objective bound
    # because the hint could not be completed.
    solves: int = 0
    fallbacks: int = 0

    @property
    def hinted(self) -> int:
        return len(self.dates)


@dataclass
class StartOutcome:
    """What CP-SAT did with one start schedule, for reports and the measurement."""

    label: str
    start_points: float
    hinted: int = 0
    total: int = 0
    # Points of CP-SAT's own schedule, None when it found none or was not run.
    cpsat_points: float | None = None
    # "start" when the start stayed (CP-SAT lost, tied or found nothing), "cpsat" when CP-SAT's schedule won.
    kept: str = "start"
    # Hinted solves (Level 1 and 2 attempts) and how many of them could not complete the hint.
    solves: int = 0
    fallbacks: int = 0


def start_fixtures(
    start: Candidate, competitions: list[Competition]
) -> tuple[dict[str, list[Fixture]] | None, str]:
    """The schedule's pairings as fixtures, each league's rounds renumbered in slot order.

    Returns `(None, reason)` when a league's matches cannot be read back as
    rounds a model can place: a round split over slots, two rounds in one slot,
    a leg's rounds not before the next leg's, or a count that differs from the
    competition's.
    """
    by_league: dict[str, list] = defaultdict(list)
    for match in start.matches:
        by_league[match.competition_id].append(match)
    fixtures: dict[str, list[Fixture]] = {}
    for competition in competitions:
        if competition.format != "league":
            continue
        matches = by_league.get(competition.id, [])
        slot_of_round: dict[int, object] = {}
        for match in matches:
            slot = start.round_slots.get((competition.id, match.round_index))
            if slot is None:
                return None, f"{competition.id}: round {match.round_index + 1} has no slot"
            slot_of_round.setdefault(match.round_index, slot)
        if len(slot_of_round) != competition.rounds:
            return (
                None,
                f"{competition.id}: {len(slot_of_round)} rounds, expected {competition.rounds}",
            )
        if len({s for s in slot_of_round.values()}) != len(slot_of_round):
            return None, f"{competition.id}: two rounds share a slot"
        order = sorted(slot_of_round, key=lambda r: (slot_of_round[r].default_day, r))
        new_index = {old: new for new, old in enumerate(order)}
        league: list[Fixture] = []
        for match in matches:
            league.append(
                Fixture(
                    competition_id=match.competition_id,
                    home_team=match.home_team,
                    away_team=match.away_team,
                    leg=match.leg,
                    round_index=new_index[match.round_index],
                )
            )
        league.sort(key=lambda f: (f.round_index, f.home_team))
        per_round = len(league) // competition.rounds
        legs = defaultdict(set)
        for fixture in league:
            legs[fixture.leg].add(fixture.round_index)
        spans = sorted((min(rs), max(rs)) for rs in legs.values())
        if any(a[1] >= b[0] for a, b in zip(spans, spans[1:], strict=False)) or any(
            len([f for f in league if f.round_index == r]) != per_round
            for r in range(competition.rounds)
        ):
            return None, f"{competition.id}: rounds are not grouped by leg"
        fixtures[competition.id] = league
    return fixtures, ""


def hints_for(problem, start: Candidate) -> StartHints:
    """Level 1 slots and Level 2 days of `start` in `problem`'s (built from `start_fixtures`) model.

    A round whose slot the model dropped, and a match whose date is not among
    the days the model offers it, are left out and named in `skipped`.
    """
    hints = StartHints()
    date_of = {(m.competition_id, m.home_team, m.away_team, m.leg): m for m in start.matches}
    for lg in problem.leagues:
        # Rounds were renumbered in slot order; read each one's slot off its first fixture's match.
        slot_of: dict[int, object] = {}
        for fixture in lg.plan.fixtures:
            match = date_of[
                (fixture.competition_id, fixture.home_team, fixture.away_team, fixture.leg)
            ]
            slot_of.setdefault(fixture.round_index, start.round_slots[(lg.id, match.round_index)])
        # The schedule's slot may have fewer days than the planner's candidate (a cup day taken
        # out), so a slot is found by where it sits, not by equality.
        index_of = {(slot.kind, slot.start, slot.end): i for i, slot in enumerate(lg.slots)}
        for round_index, slot in slot_of.items():
            if (slot.kind, slot.start, slot.end) in index_of:
                hints.slot_of[(lg.id, round_index)] = index_of[(slot.kind, slot.start, slot.end)]
        for fixture in lg.plan.fixtures:
            hints.total += 1
            match = date_of[
                (fixture.competition_id, fixture.home_team, fixture.away_team, fixture.leg)
            ]
            if (lg.id, fixture.round_index) not in hints.slot_of:
                hints.skipped.append(f"{match.key}: its slot is not among the model's")
            elif match.date not in problem.fixture_days(
                lg,
                fixture.home_team,
                fixture.away_team,
                lg.slots[hints.slot_of[(lg.id, fixture.round_index)]],
            ):
                hints.skipped.append(f"{match.key}: {match.date} is not a day the model offers")
            else:
                hints.dates[fixture.key] = match.date
    return hints
