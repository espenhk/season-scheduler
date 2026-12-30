"""Load an externally supplied schedule and score it against the same rules.

The scoring machinery doesn't care where a `Match` list came from, so a real
fixture list — a league's published calendar, a hand-drafted spreadsheet —
can be scored exactly like a solver's own output. That is the fastest way to
answer "what's wrong with this schedule" without touching the solver.

The format is minimal — competition, date, home team, away team, venue
optional — because a real-world source rarely carries our `round_index`/`leg`
bookkeeping. Both are inferred when absent. `leg` comes from the order each
pair meets, which is what `leg_ordering` checks — by original round instead for a
pair with a moved match. A match is moved only when its row says so (`moved`) or
the caller lists it (`rearranged`), never because of its date (#186). `round_index` comes from
grouping a league's dates into matchdays in which every team plays once; the
rules in `ROUND_KEYED_RULES`, the free off-day matches of `preferred_weekday` and
the contingency planner's final-round exemption read it, so a league whose dates
do not group that way is scored without them (`drop_round_rules`) rather than
on a guess.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from .model.grounds import Grounds
from .model.loader import World
from .model.schema import Match
from .scoring.base import Constraint

# Rules that read `Match.round_index` themselves and are dropped outright for
# a league with unknown rounds; `preferred_weekday` is kept without its free
# off-day matches.
ROUND_KEYED_RULES = (
    "final_round_same_slot",
    "fixed_round_dates",
    "round_day_quota",
    "grass_away_round_one",
    "main_day_layout",
    "off_day_layout",
    "rematch_gap",
)
# Rules built on `ContingencyPlanner`, which reads it to exempt a league's
# final round from fallbacks.
PLANNER_RULES = (
    "contingency_coverage",
    "contingency_collision",
    "expected_disruption",
    "move_notice",
)


class ExternalScheduleError(Exception):
    """Raised for a schedule file that cannot be parsed or resolved."""


@dataclass
class RawEntry:
    competition_id: str
    date: date
    home_team: str
    away_team: str
    venue: str | None = None
    # Bookkeeping a previous `generate` writes, or a hand-made file may add;
    # inferred when absent.
    round_number: int | None = None
    leg: int | None = None
    kickoff_time: str | None = None
    locked: bool = False
    moved: bool = False
    # The source publishes no day for it; `date` is an assumption within the
    # published `window`, first and last day included (#196).
    provisional: bool = False
    window: tuple[date, date] | None = None


# (competition id, date, home team id, away team id): one row of a schedule.
MatchRef = tuple[str, date, str, str]


@dataclass
class ExternalSchedule:
    """A loaded schedule plus what a re-plan needs beyond the matches (#13)."""

    matches: list[Match]
    warnings: list[str] = field(default_factory=list)
    # Keys of the rows marked `locked`.
    locked: frozenset[str] = frozenset()
    # Whether every row says which round it belongs to; a re-plan cannot use
    # inferred rounds.
    has_rounds: bool = False
    # Leagues whose rounds are neither given nor inferable; score them with
    # `drop_round_rules`.
    unknown_rounds: frozenset[str] = frozenset()
    # The notes of leagues whose rows give rounds that cannot be used.
    bad_given_rounds: tuple[str, ...] = ()
    # The rows marked `provisional`: match key -> published window.
    provisional: dict[str, tuple[date, date]] = field(default_factory=dict)


def load_external_schedule(path: Path, world: World) -> tuple[list[Match], list[str]]:
    """Parse a CSV or JSON schedule file into `Match` objects.

    Returns `(matches, warnings)`. An unknown team id or bad date raises
    `ExternalScheduleError`, since the file can't be scored at all; softer
    problems like a pair meeting the wrong number of times come back as
    warnings so the rest of the schedule still scores.
    """
    loaded = load_schedule(path, world)
    return loaded.matches, loaded.warnings


def load_schedule(
    path: Path,
    world: World,
    option: str | None = None,
    rearranged: frozenset[MatchRef] = frozenset(),
) -> ExternalSchedule:
    """`load_external_schedule` that also keeps the `locked` rows and says
    whether rounds were given. A JSON file may be a previous `generate`'s
    output; `option` names which of its options to read (the first by default).
    `rearranged` marks matches as moved; one that names no row raises.
    """
    path = Path(path)
    if not path.exists():
        raise ExternalScheduleError(f"no such file: {path}")

    if path.suffix.lower() == ".csv":
        entries = _parse_csv(path)
    elif path.suffix.lower() == ".json":
        entries = _parse_json(path, option)
    else:
        raise ExternalScheduleError(
            f"unrecognised schedule format {path.suffix!r} — use .csv or .json"
        )

    _validate_entries(world, entries, path)
    _mark_rearranged(entries, rearranged, path)
    rounds = _assign_rounds(entries, world)
    matches = _build_matches(entries, world, rounds.by_index)
    provisional = {
        m.key: e.window for m, e in zip(matches, entries, strict=True) if e.provisional and e.window
    }
    notes = list(rounds.notes)
    if provisional:
        notes.append(
            f"{len(provisional)} of {len(matches)} matches have a provisional day, assumed where "
            f"the source publishes none; what a day-level rule says about them is not a verdict "
            f"on the source"
        )
    return ExternalSchedule(
        matches=matches,
        warnings=[*_coverage_warnings(world, entries), *notes],
        locked=frozenset(m.key for m, e in zip(matches, entries, strict=True) if e.locked),
        has_rounds=bool(entries)
        and not rounds.unknown
        and all(e.round_number is not None for e in entries),
        unknown_rounds=frozenset(rounds.unknown),
        bad_given_rounds=tuple(rounds.bad_given),
        provisional=provisional,
    )


def drop_round_rules(
    constraints: list[Constraint], competition_ids: frozenset[str]
) -> list[Constraint]:
    """`constraints` with the round-keyed rules no longer covering
    `competition_ids`, a schedule's `unknown_rounds`, and the contingency
    planner told not to look for those leagues' final round."""
    if not competition_ids:
        return constraints
    kept: list[Constraint] = []
    for constraint in constraints:
        if constraint.id in PLANNER_RULES:
            constraint.planner.ignore_rounds_of(competition_ids)
        if constraint.id == "preferred_weekday":
            # Still scored by the day; only the free off-day matches need rounds.
            kept.append(
                replace(
                    constraint,
                    unshaped_competitions=constraint.unshaped_competitions | competition_ids,
                )
            )
            continue
        if constraint.id not in ROUND_KEYED_RULES:
            kept.append(constraint)
            continue
        competitions = [c for c in constraint.competitions if c.id not in competition_ids]
        if competitions:
            kept.append(replace(constraint, competitions=competitions))
    return kept


def _parse_csv(path: Path) -> list[RawEntry]:
    entries: list[RawEntry] = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        required = {"competition", "date", "home_team", "away_team"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ExternalScheduleError(
                f"{path}: missing required column(s) {sorted(missing)} — "
                f"expected competition,date,home_team,away_team[,venue]"
            )
        for line_number, row in enumerate(reader, start=2):
            entries.append(
                RawEntry(
                    competition_id=row["competition"].strip(),
                    date=_parse_date(row["date"].strip(), path, line_number),
                    home_team=row["home_team"].strip(),
                    away_team=row["away_team"].strip(),
                    venue=(row.get("venue") or "").strip() or None,
                    round_number=_optional_int(row.get("round"), path, line_number, "round"),
                    leg=_optional_int(row.get("leg"), path, line_number, "leg"),
                    kickoff_time=(row.get("kickoff_time") or "").strip() or None,
                    locked=_parse_flag(row.get("locked")),
                    moved=_parse_flag(row.get("moved")),
                    provisional=_parse_flag(row.get("provisional")),
                    window=_parse_window(row, path, line_number),
                )
            )
    return entries


def _parse_json(path: Path, option: str | None = None) -> list[RawEntry]:
    with path.open(encoding="utf-8") as fh:
        raw = json.load(fh)
    if isinstance(raw, dict) and "options" in raw:
        raw = _pick_option(raw["options"], option, path)
    rows = raw.get("matches", raw) if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ExternalScheduleError(
            f"{path}: expected a JSON list of matches, or an object with a 'matches' list"
        )
    entries: list[RawEntry] = []
    # 1-based to match CSV line numbers and `_validate_entries`'s "entry N",
    # so a parse error and a validation error name the same row.
    for i, row in enumerate(rows, start=1):
        try:
            entries.append(
                RawEntry(
                    competition_id=str(row["competition"]).strip(),
                    date=_parse_date(str(row["date"]).strip(), path, i),
                    # `generate`'s own JSON says home/away.
                    home_team=str(row["home_team"] if "home_team" in row else row["home"]).strip(),
                    away_team=str(row["away_team"] if "away_team" in row else row["away"]).strip(),
                    venue=(str(row["venue"]).strip() if row.get("venue") else None),
                    round_number=_optional_int(row.get("round"), path, i, "round"),
                    leg=_optional_int(row.get("leg"), path, i, "leg"),
                    kickoff_time=(
                        str(row["kickoff_time"]).strip() if row.get("kickoff_time") else None
                    ),
                    locked=_parse_flag(row.get("locked")),
                    moved=_parse_flag(row.get("moved")),
                    provisional=_parse_flag(row.get("provisional")),
                    window=_parse_window(row, path, i),
                )
            )
        except KeyError as exc:
            raise ExternalScheduleError(f"{path}: entry {i} is missing field {exc}") from None
    return entries


def _pick_option(options: list, label: str | None, path: Path) -> dict:
    # A published list in a report's JSON is comparison only, never planning input (#228).
    options = [o for o in options if o.get("solver") != "baseline"]
    if not options:
        raise ExternalScheduleError(f"{path}: the file holds no options")
    if label is None:
        return options[0]
    for option in options:
        if option.get("label") == label:
            return option
    # A solver's lone option is labelled by the solver alone; "cpsat 1" still finds it (#230).
    for option in options:
        if f"{option.get('solver')} {option.get('index')}" == label:
            return option
    labels = ", ".join(str(o.get("label")) for o in options)
    raise ExternalScheduleError(f"{path}: no option {label!r} (has {labels})")


def _optional_int(raw: object, path: Path, where: object, name: str) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        raise ExternalScheduleError(
            f"{path}, entry {where}: {name} {raw!r} is not a number"
        ) from None


def _parse_flag(raw: object) -> bool:
    return raw is True or str(raw).strip().lower() in ("1", "true", "yes", "y")


def _parse_window(row: dict, path: Path, where: object) -> tuple[date, date] | None:
    start, end = (str(row.get(k) or "").strip() for k in ("window_start", "window_end"))
    if not (start and end):
        return None
    return _parse_date(start, path, where), _parse_date(end, path, where)


def _parse_date(raw: str, path: Path, where: object) -> date:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ExternalScheduleError(f"{path}, entry {where}: unparseable date {raw!r}")


def _validate_entries(world: World, entries: list[RawEntry], path: Path) -> None:
    errors: list[str] = []
    for i, entry in enumerate(entries, start=1):
        competition = world.competitions.get(entry.competition_id)
        if competition is None:
            errors.append(f"entry {i}: unknown competition {entry.competition_id!r}")
        # A competition that declares no roster (a European main stage) has
        # nothing to check a team against.
        roster = set(competition.teams) if competition is not None else set()
        for side, team_id in (("home", entry.home_team), ("away", entry.away_team)):
            if team_id not in world.teams:
                errors.append(f"entry {i}: unknown {side} team {team_id!r}")
            elif roster and team_id not in roster:
                errors.append(
                    f"entry {i}: {side} team {team_id!r} is not in competition "
                    f"{entry.competition_id!r}"
                )
        if entry.home_team == entry.away_team:
            errors.append(f"entry {i}: {entry.home_team!r} scheduled to play itself")
        if entry.venue is not None and entry.venue not in world.venues:
            errors.append(f"entry {i}: unknown venue {entry.venue!r}")
        if entry.provisional and (
            entry.window is None or not entry.window[0] <= entry.date <= entry.window[1]
        ):
            errors.append(
                f"entry {i}: a provisional row needs window_start and window_end around its date"
            )
    if errors:
        preview = "\n  - ".join(errors[:20])
        more = f"\n  ... and {len(errors) - 20} more" if len(errors) > 20 else ""
        raise ExternalScheduleError(f"{path}: {len(errors)} problem(s):\n  - {preview}{more}")


def _mark_rearranged(entries: list[RawEntry], rearranged: frozenset[MatchRef], path: Path) -> None:
    unused = set(rearranged)
    for entry in entries:
        ref = (entry.competition_id, entry.date, entry.home_team, entry.away_team)
        if ref in rearranged:
            entry.moved = True
            unused.discard(ref)
    if unused:
        listed = "; ".join(f"{c} {d} {h} v {a}" for c, d, h, a in sorted(unused))
        raise ExternalScheduleError(f"{path}: no row for rearranged match(es): {listed}")


def _build_matches(
    entries: list[RawEntry], world: World, round_by_index: dict[int, int]
) -> list[Match]:
    leg_by_index = {**_assign_legs(entries), **{i: e.leg for i, e in enumerate(entries) if e.leg}}

    grounds = [(season, Grounds(world, season)) for season in world.seasons.values()]

    def unnamed(team_id: str, day: date) -> str:
        for season, of_season in grounds:
            if season.start <= day <= season.end:
                return of_season.of(team_id, day)
        return world.team(team_id).home_venue

    matches: list[Match] = []
    for i, entry in enumerate(entries):
        venue = entry.venue or unnamed(entry.home_team, entry.date)
        matches.append(
            Match(
                competition_id=entry.competition_id,
                home_team=entry.home_team,
                away_team=entry.away_team,
                leg=leg_by_index[i],
                round_index=round_by_index[i],
                date=entry.date,
                venue=venue,
                kickoff_time=entry.kickoff_time,
                moved=entry.moved,
            )
        )
    # A ground the row names stands; an unnamed one may be a paired one (#261).
    for season, of_season in grounds:
        here = [i for i, m in enumerate(matches) if season.start <= m.date <= season.end]
        for at, venue in of_season.repair([matches[i] for i in here]).items():
            if entries[here[at]].venue is None:
                matches[here[at]] = matches[here[at]].model_copy(update={"venue": venue})
    return matches


def _assign_legs(entries: list[RawEntry]) -> dict[int, int]:
    """First meeting of a pair is leg 1, second leg 2, and so on.

    A pair with a moved match is ordered by original round where every row of it
    gives one, so a postponed first meeting stays leg 1.

    Orientation-independent — A-home-v-B and B-home-v-A are the same pair
    meeting — so this reads legs correctly whichever side was drawn at home.
    """
    order: dict[tuple[str, str, str], list[int]] = {}
    for i, entry in enumerate(entries):
        pair = tuple(sorted((entry.home_team, entry.away_team)))
        key = (entry.competition_id, pair[0], pair[1])
        order.setdefault(key, []).append(i)

    leg_by_index: dict[int, int] = {}
    for indexes in order.values():
        by_round = any(entries[i].moved for i in indexes) and all(
            entries[i].round_number is not None for i in indexes
        )
        indexes_sorted = sorted(
            indexes,
            key=lambda i: (entries[i].round_number if by_round else 0, entries[i].date),
        )
        for leg, index in enumerate(indexes_sorted, start=1):
            leg_by_index[index] = leg
    return leg_by_index


@dataclass
class _Rounds:
    by_index: dict[int, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    unknown: set[str] = field(default_factory=set)
    bad_given: list[str] = field(default_factory=list)


def _assign_rounds(entries: list[RawEntry], world: World) -> _Rounds:
    """Each entry's 0-based round: the one its row gives, else inferred.

    A league with no round on any row gets its dates grouped into matchdays.
    Where that fails, or the rows give only some rounds or invalid ones, the league is reported
    as unknown and its rows fall back to date rank, which is only good enough
    to order the report.
    """
    rounds = _Rounds()
    by_competition: dict[str, list[int]] = {}
    for i, entry in enumerate(entries):
        by_competition.setdefault(entry.competition_id, []).append(i)

    for competition_id, indexes in by_competition.items():
        competition = world.competitions[competition_id]
        given = {
            i: entries[i].round_number - 1 for i in indexes if entries[i].round_number is not None
        }
        if competition.format != "league":
            usable = len(given) == len(indexes) and min(given.values()) >= 0
            rounds.by_index.update(given if usable else _date_ranks(entries, indexes))
            continue

        fallback = _date_ranks(entries, indexes)
        if len(given) == len(indexes):
            problem = _invalid_given_rounds(entries, indexes, competition.rounds)
            if problem is None:
                rounds.by_index.update(given)
                continue
        elif given:
            problem = "only some rows give a round"
            fallback.update({i: r for i, r in given.items() if r >= 0})
        else:
            matchdays = _matchdays(entries, indexes, len(competition.teams))
            if matchdays is not None and max(matchdays.values()) < competition.rounds:
                rounds.by_index.update(matchdays)
                rounds.notes.append(
                    f"{competition.name}: no round given — {max(matchdays.values()) + 1} round(s) "
                    f"inferred from the dates, numbered from 1; this assumes no match was moved "
                    f"across a round boundary"
                )
                continue
            problem = "the dates do not split into rounds in which every team plays once"
        rounds.by_index.update(fallback)
        rounds.unknown.add(competition_id)
        note = (
            f"{competition.name}: rounds unknown ({problem}), so the round-keyed rules are not "
            f"scored for it — {', '.join(ROUND_KEYED_RULES)}, and the free off-day matches "
            f"of preferred_weekday — and the final-round exemption in "
            f"{' and '.join(PLANNER_RULES)} is not applied. Add a valid `round` column to score them."
        )
        rounds.notes.append(note)
        if given:
            rounds.bad_given.append(note)
    return rounds


def _invalid_given_rounds(entries: list[RawEntry], indexes: list[int], limit: int) -> str | None:
    """Why the rounds a league's rows give cannot be used, or None."""
    playing: set[tuple[int, str]] = set()
    for i in indexes:
        number = entries[i].round_number
        if number is None or not 1 <= number <= limit:
            return f"a given round is outside 1-{limit}"
        for team in (entries[i].home_team, entries[i].away_team):
            if (number, team) in playing:
                return f"a team plays twice in round {number}"
            playing.add((number, team))
    return None


def _matchdays(
    entries: list[RawEntry], indexes: list[int], team_count: int
) -> dict[int, int] | None:
    """Consecutive dates grouped into rounds in which every team plays exactly
    once, or None when the dates do not divide that way — a postponed match
    or an incomplete round leaves no way to tell rounds apart."""
    per_round = team_count // 2
    if per_round == 0:
        return None
    by_date: dict[date, list[int]] = {}
    for i in indexes:
        by_date.setdefault(entries[i].date, []).append(i)

    round_by_index: dict[int, int] = {}
    current = -1
    size = per_round
    playing: set[str] = set()
    for day in sorted(by_date):
        teams = [t for i in by_date[day] for t in (entries[i].home_team, entries[i].away_team)]
        if size == per_round:
            current, size, playing = current + 1, 0, set()
        if len(set(teams)) != len(teams) or playing & set(teams):
            return None
        playing.update(teams)
        size += len(by_date[day])
        round_by_index.update(dict.fromkeys(by_date[day], current))
    return round_by_index if size == per_round else None


def _date_ranks(entries: list[RawEntry], indexes: list[int]) -> dict[int, int]:
    rank = {d: r for r, d in enumerate(sorted({entries[i].date for i in indexes}))}
    return {i: rank[entries[i].date] for i in indexes}


def _coverage_warnings(world: World, entries: list[RawEntry]) -> list[str]:
    """Flag pairs that met an unexpected number of times, or not at all.

    Advisory only: a partial schedule — a proposed change to a few rounds —
    is a reasonable thing to score. This just says what the coverage is
    before the reader trusts a "feasible" badge covering only part of it.
    """
    warnings: list[str] = []
    by_competition: dict[str, list[RawEntry]] = {}
    for entry in entries:
        by_competition.setdefault(entry.competition_id, []).append(entry)

    for competition_id, rows in by_competition.items():
        competition = world.competitions.get(competition_id)
        if competition is None:
            continue
        expected = competition.rounds_per_pairing
        counts: dict[tuple[str, str], int] = {}
        for entry in rows:
            pair = tuple(sorted((entry.home_team, entry.away_team)))
            counts[pair] = counts.get(pair, 0) + 1

        teams = competition.teams
        all_pairs = {tuple(sorted((a, b))) for i, a in enumerate(teams) for b in teams[i + 1 :]}
        missing = all_pairs - set(counts)
        wrong = {pair: n for pair, n in counts.items() if n != expected}

        # `min`, not `next(iter(...))`: `missing` is a set, so its iteration
        # order moves with the hash seed, and these strings land in committed
        # baseline reports where a sentence that rewrites itself every run is
        # an unreadable diff. `wrong` is already stable, sorted anyway so the
        # guarantee is stated rather than inherited.
        if missing:
            warnings.append(
                f"{competition.name}: {len(missing)} pair(s) never meet (expected {expected} "
                f"meetings each) — e.g. {_label(world, min(missing))}"
            )
        if wrong:
            example_pair, example_n = min(wrong.items())
            warnings.append(
                f"{competition.name}: {len(wrong)} pair(s) meet a different number of times "
                f"than {expected} — e.g. {_label(world, example_pair)} met {example_n} time(s)"
            )
    return warnings


def _label(world: World, pair: tuple[str, str]) -> str:
    try:
        return f"{world.team_label(pair[0])} v {world.team_label(pair[1])}"
    except Exception:
        return f"{pair[0]} v {pair[1]}"


__all__ = [
    "ROUND_KEYED_RULES",
    "ExternalSchedule",
    "ExternalScheduleError",
    "drop_round_rules",
    "load_external_schedule",
    "load_schedule",
]
