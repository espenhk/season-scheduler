"""What each option does better and worse than the others, in two short sentences built
from its figures (#272)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

# A rule counts as better or worse from this many soft points away from the others.
GAP = 10.0
_NAMED = 2


@dataclass(frozen=True)
class _Words:
    # What a reader is told when ahead or behind by the number of events.
    ahead: str
    behind: str
    more_is_good: bool
    # Named alone when the count does not show which way.
    noun: str


_PHRASES: dict[str, _Words] = {
    # Counts the planned other-day matches along with those on the preferred weekday.
    "preferred_weekday": _Words(
        "more matches on their planned days",
        "fewer matches on their planned days",
        True,
        "choice of match days",
    ),
    "off_day_layout": _Words(
        "more rounds with their match days spread as planned",
        "fewer rounds with their match days spread as planned",
        True,
        "spread of match days within rounds",
    ),
    "consecutive_home_days": _Words(
        "more back-to-back home days",
        "fewer back-to-back home days",
        True,
        "back-to-back home days",
    ),
    "consecutive_away_days": _Words(
        "more paired away days", "fewer paired away days", True, "away-day pairing"
    ),
    "home_between_european_legs": _Words(
        "more home league games between European legs",
        "fewer home league games between European legs",
        True,
        "timing around European ties",
    ),
    "home_away_breaks": _Words(
        "fewer long home or away runs",
        "more long home or away runs",
        False,
        "home and away runs",
    ),
    "home_away_balance": _Words(
        "more even half-seasons",
        "less even half-seasons",
        False,
        "home and away balance",
    ),
    "season_start_finish": _Words(
        "fewer lopsided season starts and finishes",
        "more lopsided season starts and finishes",
        False,
        "season starts and finishes",
    ),
    "rematch_gap": _Words(
        "fewer early rematches", "more early rematches", False, "spacing of rematches"
    ),
    "rest_comfort": _Words("fewer short rests", "more short rests", False, "rest between games"),
    "soft_venue_preference": _Words(
        "fewer games on discouraged dates",
        "more games on discouraged dates",
        False,
        "choice of dates",
    ),
    "higher_risk_match_day": _Words(
        "fewer higher-risk games on days to avoid",
        "more higher-risk games on days to avoid",
        False,
        "days for higher-risk games",
    ),
    "grass_away_round_one": _Words(
        "more grass-pitch teams starting away",
        "fewer grass-pitch teams starting away",
        True,
        "start for grass pitches",
    ),
    "grass_season_edge": _Words(
        "fewer games on grass in cold weeks",
        "more games on grass in cold weeks",
        False,
        "timing on grass pitches",
    ),
    "late_kickoff_long_travel": _Words(
        "fewer late Sunday kickoffs far from home",
        "more late Sunday kickoffs far from home",
        False,
        "kickoff times for long trips home",
    ),
    "rivalry_fixture_on_date": _Words(
        "more yearly fixtures on their set date",
        "fewer yearly fixtures on their set date",
        True,
        "dates of yearly fixtures",
    ),
    "kickoffs_apart": _Words(
        "fewer men’s and women’s kickoffs close together",
        "more men’s and women’s kickoffs close together",
        False,
        "spacing of kickoffs",
    ),
    "expected_disruption": _Words(
        "fewer matches likely to move",
        "more matches likely to move",
        False,
        "resilience to moved matches",
    ),
    "move_notice": _Words(
        "easier moves for travelling fans",
        "harder moves for travelling fans",
        False,
        "ease of moved matches for travelling fans",
    ),
    "schedule_stability": _Words(
        "fewer moved matches", "more moved matches", False, "schedule stability"
    ),
    "fixed_requirement_preferred": _Words(
        "more preferred home dates met",
        "fewer preferred home dates met",
        False,
        "preferred home dates",
    ),
}


@dataclass(frozen=True)
class OptionFacts:
    hard: int = 0
    # Rule id -> (soft points, events, rule name).
    rules: dict[str, tuple[float, int, str]] = field(default_factory=dict)


def _differences(one: OptionFacts, others: list[OptionFacts]) -> tuple[list[str], list[str]]:
    """The rules this option is clearly ahead or behind the best of the others on,
    the two largest of each."""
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
        words = _PHRASES.get(rule) or _Words("", "", True, f"“{name.lower()}”")
        # Points can differ without the count pointing the same way (shorter trips, say);
        # "more" or "fewer" is only said when the count agrees.
        agrees = events != rival_events and (events > rival_events) == (words.more_is_good == won)
        said = words.ahead if won else words.behind
        if not (said and agrees):
            # Under "Better:" or "Worse:", what it is about says enough.
            said = words.noun
        (ahead if won else behind).append((-abs(gap), said))
    return [w for _, w in sorted(ahead)[:_NAMED]], [w for _, w in sorted(behind)[:_NAMED]]


def describe_options(options: Sequence[OptionFacts]) -> list[list[str]]:
    """At most two sentences per option, each measured against the best of the others."""
    described = []
    for i, one in enumerate(options):
        others = [other for j, other in enumerate(options) if j != i]
        sentences = []
        if one.hard:
            rules = "rule" if one.hard == 1 else "rules"
            sentences.append(f"Breaks {one.hard} hard {rules}, so it is not usable as it stands.")
        ahead, behind = _differences(one, others)
        # Beside a broken hard rule there is room for one sentence: what is worse.
        if ahead and not (one.hard and behind):
            sentences.append(f"Better: {', '.join(ahead)}.")
        if behind:
            sentences.append(f"Worse: {', '.join(behind)}.")
        if not sentences:
            sentences.append(
                "Level with the others on every rule."
                if others
                else "The only schedule on this page."
            )
        described.append(sentences[:2])
    return described
