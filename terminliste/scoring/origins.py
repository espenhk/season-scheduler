"""Who settled each value in the rules list, per docs/nff-scheduling-rules.md (#195).

Anything not named here is a project default. An entry holds the value it
settled, so a value changed in the data stops carrying a mark that no longer
applies to it.
"""

from __future__ import annotations

from datetime import date
from typing import NamedTuple

REQUIREMENT = "NFF/FIFA requirement"
OWNER = "owner's choice"
DEFAULT = "project default"
# A calendar entry the data files mark `verified: false`.
UNVERIFIED = "not verified"

SOURCE_DOC = "docs/nff-scheduling-rules.md"


class Origin(NamedTuple):
    origin: str = DEFAULT
    note: str = ""


class Settled(NamedTuple):
    value: object
    origin: str
    note: str = ""


VALUES: dict[str, Settled] = {
    "min_rest_days": Settled(
        2,
        DEFAULT,
        "NFF's regulations ask for one free day; two is deliberately stricter",
    ),
    "european_min_rest_days": Settled(
        2,
        REQUIREMENT,
        "SINTEF's 2017 description of NFF's list, for European qualifiers",
    ),
    "rounds_per_pairing": Settled(2, REQUIREMENT),
    "final_round_kickoff_time": Settled("14:00", OWNER, "28 Dec 2026"),
    "long_travel_hours": Settled(4.0, OWNER),
    "min_rematch_gap_rounds": Settled(4, OWNER, "NFF states no number"),
    "byte_limits": Settled((5_000_000, 900_000), OWNER),
    "node_limit": Settled(25_000, OWNER, "28 Dec 2026"),
    "reschedule_min_notice_days": Settled(7, OWNER, "28 Dec 2026"),
    "reschedule_full_notice_days": Settled(28, OWNER, "28 Dec 2026"),
    "reschedule_notice_weight": Settled(20.0, OWNER, "28 Dec 2026"),
    "higher_risk_match_day": Settled(10.0, OWNER, "28 Dec 2026"),
}

# The rule itself, whatever its weight.
RULES: dict[str, Origin] = {
    "one_match_per_team_per_day": Origin(REQUIREMENT),
    "main_day_layout": Origin(
        OWNER,
        "28 Dec 2026; the 14:30 early match and Toppserien's afternoon kickoffs follow "
        "NFF's usual times",
    ),
    "move_notice": Origin(
        OWNER,
        "30 Dec 2026, one-day moves costing nothing; charging for missing notice and the weight are ours",
    ),
    "off_day_layout": Origin(OWNER, "28 Dec 2026; the size of the bonus is ours"),
    "kickoffs_apart": Origin(OWNER, "A small preference, after NTF's aim; its size is ours"),
    "final_round_same_slot": Origin(REQUIREMENT),
    "higher_risk_match_day": Origin(
        OWNER,
        "28 Dec 2026, after the police had Lillestrøm v Rosenborg moved off a Saturday in "
        "August 2026",
    ),
    "home_away_breaks": Origin(REQUIREMENT, "NFF minimises three in a row; the weight is ours"),
    "season_start_finish": Origin(
        REQUIREMENT,
        "A team that starts at home finishes away: SINTEF 2017. Avoiding two home or two away "
        "matches to open is partly our reading. The weight is ours",
    ),
}

# (calendar list, text in the entry's reason) -> origin; the first match wins.
CALENDAR: list[tuple[str, str, Origin]] = [
    (
        "closed",
        "FIFA window",
        Origin(OWNER, "FIFA sets the windows; closing their first day too is ours"),
    ),
    (
        "closed",
        "Women's World Cup",
        Origin(OWNER, "Toppserien restarts with NFF, before the World Cup ends"),
    ),
    ("closed", "Summer break (Eliteserien)", Origin(REQUIREMENT)),
    (
        "closed",
        "World Cup break (Eliteserien)",
        Origin(DEFAULT, "The 3 July end of the Eliteserien World Cup break is unconfirmed"),
    ),
    ("discouraged", "Fellesferie", Origin(OWNER)),
    ("discouraged", "Easter Sunday", Origin(OWNER)),
]

# Teams whose home match on 16 May rests on a stated agreement (SINTEF 2017).
MAY_16_AGREEMENT = frozenset({"rosenborg_m", "brann_m"})
# Home requirements the owner has kept hard with no such source (#229).
OWNER_HOME_DATES = frozenset({(date(2027, 5, 16), "valerenga_m"), (date(2027, 5, 16), "viking_m")})

# Dates deliberately left open, listed only while no blackout covers them.
OPEN_DATES: dict[date, str] = {date(2027, 6, 23): "Sankthansaften is not closed"}


def value_origin(key: str, value: object) -> Origin:
    settled = VALUES.get(key)
    if settled is None or settled.value != value:
        return Origin()
    return Origin(settled.origin, settled.note)


def calendar_origin(kind: str, reason: str) -> Origin:
    for listed, text, origin in CALENDAR:
        if listed == kind and text in reason:
            return origin
    return Origin()
