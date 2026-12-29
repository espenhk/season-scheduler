"""Scored events, notes and reasons as a reader would write them (#267).

The rules name matches, teams and rounds by id and dates in ISO form. This rewrites
that text where it is shown, so the rules (and what re-solves a season) stay as they are.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from datetime import date

from ..display import short_date
from ..model.loader import World
from ..model.schema import FallbackKind, Season
from ..rounds.commitments import Commitment
from ..scoring.base import Score
from ..scoring.registry import RULE_NAMES, rule_name

# Plain-words fallback kinds, as the table and the badge's tooltip say them.
KIND_LABELS: dict[FallbackKind, str] = {
    "same_slot": "same round, another day",
    "reserve_date": "reserve date",
    "next_free_slot": "next free slot",
}

_LEG_SUFFIX = re.compile(r" \((?:first|second) leg\)$")
_MATCHDAY = re.compile(r"^(.*): Matchday \d+$")

_NODE = r"\b\w+/\w+/\w+\b"
_TRIGGERS = re.compile(rf"if ({_NODE}(?:, {_NODE})*) is reached")
_ONE_NODE = re.compile(_NODE)
_FIXTURE_KEY = re.compile(r"\b(\w+):(\d+):(\w+)-(\w+)\b")
_WEEKDAY_DATE = re.compile(r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day (?=\d{4}-\d{2}-\d{2})")
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_PROBABILITY = r"p=([01](?:\.\d+)?)"


# The data's reasons for days no ground is open, where they are not already plain English.
_CLOSURE_REASONS = {
    "FIFA window": "FIFA international window",
    "Grunnlovsdagen — national day, no matches": "Constitution Day",
    "Julaften": "Christmas Eve",
    "Langfredag (Good Friday)": "Good Friday",
    "Første påskedag (Easter Sunday)": "Easter Sunday",
    "Sankthansaften": "Midsummer Eve",
}
# The page says which league a closure shuts, so the reason need not.
_CLOSURE_SCOPE = re.compile(r" \((?:men|women|Eliteserien|Toppserien)\)$")


def closure_reason(reason: str) -> str:
    """A season-wide closure's reason as a reader would write it (#274)."""
    plain = _CLOSURE_SCOPE.sub("", reason)
    return _CLOSURE_REASONS.get(plain, plain)


def percent(probability: float) -> str:
    """A probability as whole percent, halves up; "<1%" for a small but real chance."""
    whole = int(100 * probability + 0.5)
    if not whole and probability > 1e-4:
        return "<1%"
    return f"{whole}%"


def either(names: Iterable[str]) -> str:
    """ "A", "A or B", "A, B or C"."""
    listed = list(names)
    if len(listed) < 2:
        return "".join(listed)
    return f"{', '.join(listed[:-1])} or {listed[-1]}"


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
    # A stage that names its own tournament stands alone, capitals and all.
    if re.search(r"\b(?:League|Cup) [a-z]", stage):
        return f"the {stage}"
    if stage.startswith("Round "):
        return f"{stage[0].lower()}{stage[1:]} of {competition}"
    return f"the {stage[0].lower()}{stage[1:]} of {competition}"


class Wording:
    """Rewrites ids, ISO dates and probabilities in one season's messages."""

    def __init__(
        self, world: World, season: Season, commitments: Iterable[Commitment] = ()
    ) -> None:
        self.world = world
        self.season = season
        self._nodes: dict[str, Commitment] = {}
        for c in sorted(commitments, key=lambda c: c.date):
            self._nodes.setdefault(c.node_id, c)
        names = {team: world.team_label(team) for team in world.teams}
        names |= {cid: c.name for cid, c in world.competitions.items()}
        names |= {rule: rule_name(rule) for rule in RULE_NAMES}
        # Only ids with an underscore or digit, so an ordinary word is never taken for one.
        self._names = {key: name for key, name in names.items() if "_" in key}
        ids = "|".join(sorted(map(re.escape, self._names), key=len, reverse=True))
        # Not inside a file name or path, which is left as written.
        self._ids = re.compile(rf"(?<![/.\w])(?:{ids})(?![\w/]|\.\w)") if ids else None

    def __call__(self, text: str) -> str:
        text = _TRIGGERS.sub(lambda m: f"if {self._triggers(m[1].split(', '))}", text)
        text = _ONE_NODE.sub(self._node, text)
        text = _FIXTURE_KEY.sub(self._fixture, text)
        text = text.replace("has no valid fallback", "has no date to move to")
        text = re.sub(r"\bthe fallback(s?) for\b", r"the fallback date\1 for", text)
        text = re.sub(rf"\bwith {_PROBABILITY}", lambda m: f"({self._chance(m)} chance)", text)
        text = re.sub(
            rf"; {_PROBABILITY} that date", lambda m: f"; {self._chance(m)} chance that date", text
        )
        text = re.sub(_PROBABILITY, self._chance, text)
        for kind, label in KIND_LABELS.items():
            text = text.replace(f"({kind})", f"({label})")
        text = _WEEKDAY_DATE.sub("", text)
        text = _ISO_DATE.sub(self._date, text)
        text = re.sub(r"(\d [A-Z][a-z]{2}(?: \d{4})?)\.\.(?=[A-Z])", r"\1 to ", text)
        if self._ids:
            text = self._ids.sub(lambda m: self._names[m[0]], text)
        return text

    def score(self, score: Score) -> Score:
        """A copy of `score` with every event worded; the figures are untouched."""
        return replace(
            score,
            results=[
                replace(r, events=[replace(e, detail=self(e.detail)) for e in r.events])
                for r in score.results
            ],
        )

    def _chance(self, found: re.Match) -> str:
        return percent(float(found[1]))

    def _date(self, found: re.Match) -> str:
        return short_date(date.fromisoformat(found[0]), self.season.year)

    def _fixture(self, found: re.Match) -> str:
        competition, round_index, home, away = found.groups()
        if (
            competition not in self.world.competitions
            or not {home, away} <= self.world.teams.keys()
        ):
            return found[0]
        return (
            f"{self.world.team_label(home)} v {self.world.team_label(away)} "
            f"({self.world.competition(competition).name} round {int(round_index) + 1})"
        )

    def _triggers(self, nodes: list[str]) -> str:
        """ "Viking or Brann reaches round 3 of NM Cupen", one clause per round."""
        rounds: dict[str, set[str]] = {}
        unknown: list[str] = []
        for node in nodes:
            anchor = self._nodes.get(node)
            if anchor is None:
                unknown.append(self._node_text(node) + " is played")
                continue
            team = self.world.team_label(anchor.team_id)
            rounds.setdefault(reach_phrase(anchor.label), set()).add(team)
        clauses = [
            f"{either(sorted(teams))} {'reaches' if len(teams) == 1 else 'reach'} {phrase}"
            for phrase, teams in rounds.items()
        ]
        return ", or ".join(clauses + unknown)

    def _node_text(self, node: str) -> str:
        anchor = self._nodes.get(node)
        if anchor is not None:
            return f"{self.world.team_label(anchor.team_id)}’s {round_label(anchor.label)}"
        team, competition, round_id = node.split("/")
        if team not in self.world.teams:
            return node
        known = self.world.competitions.get(competition)
        name = known.name if known else competition.replace("_", " ")
        return f"{self.world.team_label(team)}’s {name} {round_id.replace('_', ' ')}"

    def _node(self, found: re.Match) -> str:
        return self._node_text(found[0])
