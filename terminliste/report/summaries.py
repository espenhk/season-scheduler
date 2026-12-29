"""What each option does well and gives up, in two or three sentences built from its
figures (#272)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

# A rule counts as a strength or a cost from this many soft points away from the others.
GAP = 10.0
_NAMED = 2

# Rule id -> (the words when ahead, when behind, whether ahead means more of its events).
_PHRASES: dict[str, tuple[str, str, bool]] = {
    "consecutive_home_days": (
        "more back-to-back home days",
        "fewer back-to-back home days",
        True,
    ),
    "consecutive_away_days": ("more paired away days", "fewer paired away days", True),
    "preferred_weekday": (
        "more matches on the preferred weekday",
        "fewer matches on the preferred weekday",
        True,
    ),
    "season_start_finish": (
        "fewer lopsided season starts and finishes",
        "more lopsided season starts and finishes",
        False,
    ),
    "rematch_gap": (
        "fewer pairs meeting again too soon",
        "more pairs meeting again too soon",
        False,
    ),
    "home_away_breaks": (
        "fewer long runs of home or away matches",
        "more long runs of home or away matches",
        False,
    ),
    "home_away_balance": (
        "more even home and away halves",
        "less even home and away halves",
        False,
    ),
    "late_kickoff_long_travel": (
        "fewer late kickoffs after a long trip",
        "more late kickoffs after a long trip",
        False,
    ),
    "rest_comfort": ("fewer short rests", "more short rests", False),
    "fixed_requirement_preferred": (
        "fewer preferred home dates missed",
        "more preferred home dates missed",
        False,
    ),
    "soft_venue_preference": (
        "fewer matches on discouraged dates",
        "more matches on discouraged dates",
        False,
    ),
}


@dataclass(frozen=True)
class OptionFacts:
    name: str
    points: float
    hard: int = 0
    # Percent of cup and European outcomes with no hard rule broken; None when not computed.
    holds: int | None = None
    expected_moves: float | None = None
    # Rule id -> (soft points, events, rule name).
    rules: dict[str, tuple[float, int, str]] = field(default_factory=dict)


def _listed(items: Sequence[str]) -> str:
    # The comma keeps "starts and finishes, and …" readable.
    return ", and ".join(items)


def _standing(one: OptionFacts, others: list[OptionFacts]) -> str:
    if one.hard:
        rules = "rule" if one.hard == 1 else "rules"
        return f"Breaks {one.hard} hard {rules}, so it is not usable as it stands"
    mine = round(one.points, 1)
    best = max(round(other.points, 1) for other in others)
    if mine > best:
        return "Highest score"
    if mine == best:
        return "Shares the highest score"
    return f"Scores {best - mine:.1f} below the highest"


def _differences(one: OptionFacts, others: list[OptionFacts]) -> tuple[list[str], list[str]]:
    """The rules this option is clearly ahead or behind the best of the others on,
    largest first."""
    ahead: list[tuple[float, str]] = []
    behind: list[tuple[float, str]] = []
    for rule, (points, events, name) in one.rules.items():
        rivals = [other.rules[rule] for other in others if rule in other.rules]
        if not rivals:
            continue
        rival_points, rival_events, _ = max(rivals)
        gap = points - rival_points
        if abs(gap) < GAP:
            continue
        won = gap > 0
        good, bad, more_is_good = _PHRASES.get(rule, ("", "", True))
        # Points can differ without the count pointing the same way (shorter trips, say);
        # "more" or "fewer" is only said when the count agrees.
        agrees = events != rival_events and (events > rival_events) == (more_is_good == won)
        if good and agrees:
            words = good if won else bad
        else:
            words = f"{'a better' if won else 'a weaker'} result on “{name.lower()}”"
        (ahead if won else behind).append((-abs(gap), words))
    return [w for _, w in sorted(ahead)[:_NAMED]], [w for _, w in sorted(behind)[:_NAMED]]


def _robustness(one: OptionFacts, others: list[OptionFacts]) -> str:
    """How it stands up to cup and European results; the card states its own share."""
    if one.holds is None:
        return "How it copes with cup and European results was not computed."
    moves = ""
    if one.expected_moves is not None:
        moves = f"; about {one.expected_moves:.0f} matches are expected to move"
    known = [other for other in others if other.holds is not None]
    if not known:
        return f"Breaks no hard rule in {one.holds}% of cup and European outcomes{moves}."
    best = max(known, key=lambda other: other.holds)
    if one.holds > best.holds:
        return f"Sturdiest against cup and European results (next best {best.holds}%){moves}."
    if one.holds == best.holds:
        return f"As sturdy as any against cup and European results{moves}."
    return (
        f"Less sturdy against cup and European results than {best.name} ({best.holds}%){moves}."
    )


def describe_options(options: Sequence[OptionFacts]) -> list[list[str]]:
    """Two or three sentences per option, each measured against the others."""
    described = []
    for i, one in enumerate(options):
        others = [other for j, other in enumerate(options) if j != i]
        if not others:
            first = "This is the only schedule on the page."
            if one.hard:
                first += f" It breaks hard rules ({one.hard}), so it is not usable as it stands."
            described.append([first, _robustness(one, [])])
            continue
        ahead, behind = _differences(one, others)
        strength = f", with {_listed(ahead)}" if ahead else ""
        described.append(
            [
                _standing(one, others) + strength + ".",
                f"Gives up: {_listed(behind)}."
                if behind
                else "Not clearly behind the others on any rule.",
                _robustness(one, others),
            ]
        )
    return described
