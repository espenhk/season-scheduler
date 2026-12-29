"""Read a season's published JSON back, to draw it again without solving (#266).

Only what the solver chose is taken from the file: the fixture lists, each option's round
slots and the run's facts. Scores, fallbacks, robustness and move alternatives are worked out
again under the current rules and data.

Format 1 is the JSON as written without a `format` field; format 2 adds `format`, `solve`
(commit and settings) and each option's `round_slots`.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from .model.loader import World
from .model.schema import Match, Season
from .slot_planner import SlotPlan
from .solvers.base import Note, SearchStats, SolverResult, SolverRun, plans_with_slots

FORMAT = 2
BASELINE_SOLVER = "baseline"


class StoredScheduleError(Exception):
    """A stored schedule that cannot be read; never a reason to solve again over it."""


@dataclass
class StoredOption:
    label: str
    solver: str
    index: int
    seed: int
    matches: list[Match]
    # Keys of the rows marked locked by a re-plan.
    locked: frozenset[str] = frozenset()
    # Competition id -> (kind, start, end, days) of each round in order; empty in format 1.
    round_slots: dict[str, list[list]] = field(default_factory=dict)


@dataclass
class StoredSchedule:
    # The run's own facts; its candidates are filled in once the options are scored.
    result: SolverResult
    options: list[StoredOption]
    solved_at: datetime
    solve: dict
    robustness_seed: int | None = None
    robustness_scenarios: int | None = None


def read_stored(path: Path, world: World, season: Season) -> StoredSchedule:
    """The schedule stored at `path`, checked against `season`'s teams and grounds."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return _parse(data, world, season)
    except StoredScheduleError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise StoredScheduleError(f"{path}: {type(exc).__name__}: {exc}") from exc


def _parse(data: dict, world: World, season: Season) -> StoredSchedule:
    version = data.get("format", 1)
    if version not in range(1, FORMAT + 1):
        raise StoredScheduleError(f"format {version!r} is newer than this code reads ({FORMAT})")
    if str(data["season"]) != season.id:
        raise StoredScheduleError(f"holds season {data['season']!r}, not {season.id!r}")
    # A published list is read afresh from baselines/, never from here (#228).
    rows = [o for o in data["options"] if o.get("solver") != BASELINE_SOLVER]
    if not rows:
        raise StoredScheduleError("holds no solver options")
    options = [_option(row, world, season) for row in rows]
    robustness = next((o["robustness"] for o in rows if o.get("robustness")), {})

    result = SolverResult(
        solver=data["solver"],
        iterations=data.get("iterations", 0),
        elapsed_s=data["elapsed_s"],
        notes=[Note(n["text"], n["severity"]) for n in data["notes"]],
        search_stats=_stats(data.get("search_stats")),
        runs=[
            SolverRun(
                run["solver"],
                run["status"],
                run.get("elapsed_s", 0.0),
                run.get("iterations", 0),
                run["options"],
                run.get("top_n"),
                run.get("message", ""),
                _stats(run.get("search_stats")),
            )
            for run in data.get("solvers", [])
        ],
        top_n=data.get("top_n"),
        base_seed=data.get("base_seed"),
        requested_iterations=data.get("requested_iterations"),
    )
    return StoredSchedule(
        result=result,
        options=options,
        solved_at=datetime.fromisoformat(data["generated_at"]),
        solve=dict(data.get("solve") or {}),
        robustness_seed=robustness.get("seed"),
        robustness_scenarios=robustness.get("requested"),
    )


def _option(row: dict, world: World, season: Season) -> StoredOption:
    matches = []
    locked = set()
    for m in row["matches"]:
        match = Match(
            competition_id=m["competition"],
            home_team=m["home"],
            away_team=m["away"],
            leg=m["leg"],
            round_index=m["round"] - 1,
            date=m["date"],
            venue=m["venue"],
            kickoff_time=m["kickoff_time"],
            moved=m.get("moved", False),
        )
        unknown = [
            name
            for name, known in (
                (match.competition_id, season.competitions),
                (match.home_team, world.teams),
                (match.away_team, world.teams),
                (match.venue, world.venues),
            )
            if name not in known
        ]
        if unknown:
            raise StoredScheduleError(
                f"{match.key} on {match.date} names {', '.join(unknown)}, "
                f"which season {season.id} does not have"
            )
        matches.append(match)
        if m.get("locked"):
            locked.add(match.key)
    if not matches:
        raise StoredScheduleError(f"option {row['label']!r} has no matches")
    return StoredOption(
        label=row["label"],
        solver=row.get("solver", ""),
        index=row.get("index", 0),
        seed=row["seed"],
        matches=matches,
        locked=frozenset(locked),
        round_slots=row.get("round_slots", {}),
    )


def _stats(data: dict | None) -> SearchStats:
    if not data:
        return SearchStats()
    return SearchStats(
        investigated=data["investigated"],
        feasible=data["feasible"],
        hard_violation_scenarios=data["hard_violation_scenarios"],
        hard_violation_counts=Counter(data["hard_violation_counts"]),
        samples_scenarios=data.get("samples_scenarios", True),
    )


def restore_slot_plans(plans: dict[str, SlotPlan], option: StoredOption) -> dict[str, SlotPlan]:
    """`plans` with each round in the slot the option used: as stored, else the slot holding
    most of the round's matches, keeping the planner's own on a tie."""
    chosen = {}
    for league, plan in plans.items():
        stored = option.round_slots.get(league, [])
        for round_index, default in enumerate(plan.chosen):
            slot = None
            if round_index < len(stored):
                kind, start, end, allowed = stored[round_index]
                slot = next(
                    (
                        s
                        for s in plan.candidates
                        if (s.kind, s.start.isoformat(), s.end.isoformat()) == (kind, start, end)
                    ),
                    None,
                )
                if slot is not None:
                    slot = replace(slot, days=tuple(map(date.fromisoformat, allowed)))
            if slot is None:
                days = [
                    m.date
                    for m in option.matches
                    if m.competition_id == league and m.round_index == round_index and not m.moved
                ]
                if not days:
                    continue
                slot = max(
                    [default, *plan.candidates],
                    key=lambda s: (sum(map(s.contains, days)), sum(d in s.days for d in days)),
                )
                # A solver may have used a day of the slot the planner did not list.
                slot = replace(slot, days=tuple(sorted({*slot.days, *filter(slot.contains, days)})))
            chosen[(league, round_index)] = slot
    return plans_with_slots(plans, chosen)


__all__ = [
    "FORMAT",
    "StoredOption",
    "StoredSchedule",
    "StoredScheduleError",
    "read_stored",
    "restore_slot_plans",
]
