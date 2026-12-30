"""The data the report page's client-side renderer draws from.

Every fixture is encoded once, here, and the page builds each view from that
list in the browser (`templates/report.js`) instead of the server repeating the
same fixture as markup per view per option (#42).

Fixtures share one id space per option, `uid`: cup and European entries (the
same in every option) come first, then the option's own league matches. Every
view refers to fixtures by `uid` only.

Wire shapes, one per fixture kind (short keys: league matches dominate the size):

    league    {d, t?, c, r, h, a, v?, f?, q?, g?, x?}  date, kickoff, competition, round number,
                                         home/away team, venue if not the home team's own
                                         ground, f=badges, q=quiet rewards (below), g=where
                                         the match goes if a later round is reached, x=no
                                         fallback (below), p=[first, last] day of the
                                         published window of a match on an assumed day,
                                         mv=moved out of its round's slot (published list only)
    cup       {k: "cup", d, c, n, t, vt, vl, o?, s?, g?}
    european  {k: "eu",  d, c, n, t, vt, vl, o, s=1 certain | 0 if they advance,
                                                        g=venue id when not the team's own}
              round name, team, venue type (home/away/neutral/unknown), venue label,
              opponent

Scoring flags (#29). `rules` is a table of {id, label, desc, hard?}; a flag is
`[rule, delta, note?, n?]` with `rule` an index into it and `note` one into the
option's `notes` (the event's detail text, stored once however many fixtures
share it; 0 is the empty text). `delta` is this
fixture's share of the scoring event (events pinned to several fixtures are
split equally, `n` of them), so per rule the deltas over `f` and `q` add up to
the rule's total minus any events pinned to no fixture. `f` flags are drawn;
`q` flags (`[rule, delta]`) are rewards for the common case that stay quiet
(`preferred_weekday` on its day), kept so those sums still hold.

Rule lens (#30). An `f` flag may end with `group`, an index into the option's
`groups` (the team or club the event is about, shown as the group header when
a rule's fixtures are listed; 0 is none), so a flag carrying one always spells
out `note` and `n` before it. The option's `totals` are `[rule, total]` for
each rule that has drawn flags: the full rule total, which fixtures alone
cannot give (unpinned events, and the quiet rewards of an inverse rule). A rule
in the rule table marked `inv` is shown inversely, its drawn flags being the
fixtures that missed the reward.

Club scope (#33). With a club selected the page restates the scorecard from the
flags above: a club's share of a rule is the flags on its fixtures whose `group`
names one of its teams (or the club). Season-level events that no fixture
carries cannot be derived that way, so `clubUnpinned` gives them per club as
`[rule, total, count]`. `clubRanks` gives each club's place in the fairness
rows (`{id, by, of, found: [[label, count, rank]]}`). `order` is the rules in breakdown order, `limit` how
many upsides or problems the scorecard lists, and `full` whether it is the
every-rule diagnostic.

Fallback moves. `moveTriggers` is the sentence of each cup or European round that can displace a
match. A league match's `g` lists its destinations, each `{d, k, t, p, h?, v?}`: date, kind (an
index into the page's `moveKinds`), the triggers as `[moveTriggers index, date of the commitment
forcing the move]`, the whole percent chance one of them is reached, and the kickoff ("" when the
fallback has none) and venue when they differ from the match's. `x` is `{t, p}` for an exposed
match no fallback was found for. The page draws a ghost of the match on each destination day.

Moved matches (#194). `alternatives`, only for an option that has a match to move, is
`{moves, score}`: `moves` lists `[uid, date, delta, [[rule, delta]], [colliding uid]]`, and `score`
`{raw, n, feasible, points, soft: [[rule, total]]}` is what the page needs to restate the score
and rule figures with ticked moves applied.

Fairness (#23, #42). `fairness` is one `[rule, flagged, [[label, count], ...]]` per rule that
compares teams or dual clubs, entries most events first; the page draws the rows when the section
is opened.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..model.grounds import Grounds
from ..model.loader import World
from ..model.schema import Competition
from ..scoring.registry import badge_label, describe, rule_name


def css_id(raw: str) -> str:
    """An id made safe to use inside a CSS class name."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw)


def club_class(club_id: str) -> str:
    return f"k-{css_id(club_id)}"


def competition_class(competition_id: str) -> str:
    return f"c-{css_id(competition_id)}"


def json_for_script(value: Any) -> str:
    """JSON safe to inline in a `<script>` element.

    `<`, `>` and `&` are written as unicode escapes, so no data string can
    close the element (`</script>`) or open a comment (`<!--`); U+2028/2029
    are escaped for older JS engines. The escapes are plain JSON, so
    `JSON.parse` reads the original text back.
    """
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    for char, escape in (
        ("&", "\\u0026"),
        ("<", "\\u003c"),
        (">", "\\u003e"),
        ("\u2028", "\\u2028"),
        ("\u2029", "\\u2029"),
    ):
        text = text.replace(char, escape)
    return text


def _channel(value: float) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_colour: str) -> float:
    r, g, b = (_channel(int(hex_colour[i : i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def ink_for(fg: str, bg: str) -> str:
    """The colour a competition's tag and label text is set in: its own colour,
    darkened only as far as it takes to read at 4.5:1 on the tint behind it. A
    light shade keeps its hue as a dot while its text stays legible (#36)."""
    if not (fg.startswith("#") and len(fg) == 7 and bg.startswith("#") and len(bg) == 7):
        return fg
    if _contrast(fg, bg) >= 4.5:
        return fg
    r, g, b = (int(fg[i : i + 2], 16) for i in (1, 3, 5))
    for step in range(1, 101):
        k = 1 - step / 100
        candidate = f"#{round(r * k):02x}{round(g * k):02x}{round(b * k):02x}"
        if _contrast(candidate, bg) >= 4.5:
            return candidate
    return "#000000"


def palette_css(club_colors: dict[str, str], competitions: dict[str, dict]) -> str:
    """One rule per club and competition setting its colour custom properties;
    the stylesheet's marker/tag/dot rules read them, so no element carries an
    inline colour."""
    rules = [
        f".{club_class(club_id)}{{--club:{color}}}"
        for club_id, color in sorted(club_colors.items())
        if color
    ]
    rules += [
        f".{competition_class(cid)}{{--comp-fg:{c['fg']};--comp-bg:{c['bg']};"
        f"--comp-ink:{ink_for(c['fg'], c['bg'])}}}"
        for cid, c in sorted(competitions.items())
    ]
    return "\n".join(rules)


def competition_table(entries: list[dict], extra: list[dict] | None = None) -> dict[str, dict]:
    """Display data per competition id, collected from the entries (and any
    `extra` rows, e.g. the calendar legend) so a competition the world does
    not declare still gets its colours."""
    table: dict[str, dict] = {}
    for entry in entries:
        table.setdefault(
            entry["competition_id"],
            {
                "name": entry["competition_name"],
                "short": entry["competition_short"],
                "fg": entry["comp_fg"],
                "bg": entry["comp_bg"],
            },
        )
    for row in extra or []:
        table.setdefault(
            row["id"],
            {"name": row["name"], "short": row["short"], "fg": row["color"], "bg": row["bg"]},
        )
    return table


def team_table(world: World, grounds: Grounds | None = None) -> dict[str, dict]:
    alternates = grounds.alternates if grounds else {}
    return {
        team.id: {
            "label": world.team_label(team.id),
            "short": world.team_short_label(team.id),
            "club": team.club_id,
            "venue": team.home_venue,
            "gender": team.gender,
            **({"alt": list(alternates[team.id])} if team.id in alternates else {}),
        }
        for team in world.teams.values()
    }


def rule_table(
    rule_ids: list[str],
    hard_ids: set[str],
    leagues: list[Competition],
    inverse_ids: frozenset[str] = frozenset(),
) -> list[dict]:
    """The rules fixture flags refer to, by position."""
    return [
        {
            "id": rule_id,
            "name": rule_name(rule_id),
            "label": badge_label(rule_id),
            "desc": describe(rule_id, leagues),
            **({"hard": 1} if rule_id in hard_ids else {}),
            **({"inv": 1} if rule_id in inverse_ids else {}),
        }
        for rule_id in rule_ids
    ]


def shared_tables(
    world: World,
    club_colors: dict[str, str],
    competitions: dict[str, dict],
    rules: list[dict],
    dual_club_ids: set[str],
    grounds: Grounds | None = None,
) -> dict:
    return {
        "rules": rules,
        "clubs": {club_id: club_class(club_id) for club_id in club_colors},
        "clubNames": {club.id: club.name for club in world.clubs.values()},
        "dualClubs": sorted(dual_club_ids, key=lambda club_id: world.club(club_id).name),
        "competitions": {
            cid: {"name": c["name"], "short": c["short"], "cls": competition_class(cid)}
            for cid, c in competitions.items()
        },
        "teams": team_table(world, grounds),
        "venues": {venue.id: venue.name for venue in world.venues.values()},
    }


def shared_entry_wire(entry: dict) -> dict:
    """A cup or European entry, which every option shares."""
    wire = {
        "k": "eu" if entry.get("is_european") else "cup",
        "d": entry["date"].isoformat(),
        "c": entry["competition_id"],
        "n": entry["round_name"],
        "t": entry["team_id"],
        "vt": entry["venue_type"],
        "vl": entry["venue_label"],
    }
    opponent = entry.get("opponent", "TBD")
    if opponent == "TBD" and entry.get("draw_date"):
        opponent = f"TBD (draw {entry['draw_date'].day} {entry['draw_date']:%b})"
    if entry.get("is_european") or opponent != "TBD":
        wire["o"] = opponent
    if entry.get("certain") is not None:
        wire["s"] = int(entry["certain"])
    if entry.get("venue_id"):
        wire["g"] = entry["venue_id"]
    if entry.get("opponent_teams"):
        wire["f"] = entry["opponent_teams"]
    return wire


class NoteTable:
    """Strings stored once and referred to by position; index 0 is ""."""

    def __init__(self) -> None:
        self.notes: list[str] = [""]
        self._index: dict[str, int] = {"": 0}

    def index(self, text: str) -> int:
        if text not in self._index:
            self._index[text] = len(self.notes)
            self.notes.append(text)
        return self._index[text]


def _flag_wire(flag: dict, rule_index: dict[str, int], notes: NoteTable, groups: NoteTable) -> list:
    wire: list[Any] = [rule_index[flag["rule_id"]], round(flag["delta"], 2)]
    group = groups.index(flag.get("group", ""))
    if flag["detail"] or flag["shared_by"] > 1 or group:
        wire.append(notes.index(flag["detail"]))
    if flag["shared_by"] > 1 or group:
        wire.append(flag["shared_by"])
    if group:
        wire.append(group)
    return wire


def league_entry_wire(
    entry: dict,
    teams: dict[str, dict],
    rule_index: dict[str, int],
    notes: NoteTable,
    groups: NoteTable,
) -> dict:
    wire: dict[str, Any] = {
        "d": entry["date"].isoformat(),
        "c": entry["competition_id"],
        "r": entry["round_index"] + 1,
        "h": entry["home_team"],
        "a": entry["away_team"],
    }
    if entry.get("kickoff_time"):
        wire["t"] = entry["kickoff_time"]
    if entry.get("moved"):
        wire["mv"] = 1
    if entry.get("window"):
        wire["p"] = [day.isoformat() for day in entry["window"]]
    if entry["venue_id"] != teams[entry["home_team"]]["venue"]:
        wire["v"] = entry["venue_id"]
    shown = [
        _flag_wire(flag, rule_index, notes, groups) for flag in entry["flags"] if not flag["quiet"]
    ]
    quiet = [
        _flag_wire(flag, rule_index, notes, groups)[:2] for flag in entry["flags"] if flag["quiet"]
    ]
    if entry.get("moves"):
        wire.update(entry["moves"])
    if shown:
        wire["f"] = shown
    if quiet:
        wire["q"] = quiet
    return wire


def _uids(entries: list[dict]) -> list[int]:
    return [entry["uid"] for entry in entries]


def by_competition_wire(views: list[dict]) -> list[dict]:
    """The "By competition" view: each competition's rounds as heading text
    plus the `uid`s of the fixtures in it."""
    wire = []
    for view in views:
        wire.append(
            {
                "id": view["id"],
                "kind": view["kind"],
                "name": view["name"],
                "meta": view["meta"],
                "rounds": [
                    {
                        "title": round_["title"],
                        "text": round_["text"],
                        **({"note": round_["note"]} if round_.get("note") else {}),
                        "ids": _uids(
                            round_["fixtures"] if "fixtures" in round_ else round_["matches"]
                        ),
                    }
                    for round_ in view["rounds"]
                ],
            }
        )
    return wire


def option_wire(
    *,
    entries: list[dict],
    teams: dict[str, dict],
    rule_index: dict[str, int],
    headlines: list[dict],
    club_headlines: dict[str, list[dict]],
    league_views: list[dict],
    combined_calendar: list[dict],
    combined_list: list[dict],
    month_calendar: list[dict],
    month_calendar_details: list[dict],
    rule_totals: dict[str, float],
    gross: float,
    score_order: list[int],
    club_unpinned: dict[str, list[list]],
    club_ranks: dict[str, list[dict]],
    fairness: list[dict],
    limit: int,
    full: bool,
    move_triggers: list[str] | None = None,
    alternatives: dict | None = None,
    published: bool = False,
) -> dict:
    """Everything one option's views need on top of the shared tables and
    shared entries."""
    notes = NoteTable()
    groups = NoteTable()
    matches = [league_entry_wire(entry, teams, rule_index, notes, groups) for entry in entries]
    drawn = {
        rule_index[flag["rule_id"]]
        for entry in entries
        for flag in entry["flags"]
        if not flag["quiet"]
    }
    return {
        **({"alternatives": alternatives} if alternatives else {}),
        **({"published": 1} if published else {}),
        "matches": matches,
        "notes": notes.notes,
        "groups": groups.notes,
        "totals": [
            [rule_index[rule_id], round(total, 2)]
            for rule_id, total in rule_totals.items()
            if rule_index[rule_id] in drawn
        ],
        "headlines": headlines,
        "clubHeadlines": club_headlines,
        "gross": round(gross, 2),
        # Rules in breakdown order, the scorecard's per-club figures, and how
        # many entries each club's lists show.
        "order": score_order,
        "clubUnpinned": club_unpinned,
        "clubRanks": club_ranks,
        "fairness": [
            [
                rule_index[row["id"]],
                int(row["flagged"]),
                [[entry["label"], entry["count"]] for entry in row["entries"]],
            ]
            for row in fairness
        ],
        "limit": limit,
        "full": full,
        "moveTriggers": move_triggers or [],
        "byCompetition": by_competition_wire(league_views),
        "weeks": [
            {
                "label": week["label"],
                "dates": week["dates"],
                "start": week["start"].isoformat(),
                "ids": _uids(week["matches"]),
            }
            for week in combined_calendar
        ],
        "list": _uids(combined_list),
        "months": [
            {
                "label": month["label"],
                "key": month["key"],
                "weeks": month["weeks"],
            }
            for month in month_calendar
        ],
        "days": [
            {
                "date": day["date_iso"],
                "label": day["label"],
                "ids": _uids(day["matches"]),
                "comps": day["competition_ids"],
            }
            for day in month_calendar_details
        ],
    }
