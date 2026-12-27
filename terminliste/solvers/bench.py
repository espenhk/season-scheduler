"""Measure what a solver delivers: quality, feasibility and time, per seed and budget (#97).

`run_cell` runs one solver on one request at one seed and budget and returns a
`CellRecord`; `summarize` folds records into one row per (world, solver,
budget). `scripts/bench_solvers.py` is the command line over both; a grid
search can import them directly. A cell takes a pre-built scheduler or a
factory, so a tuned backend is benchmarked without touching this module.
"""

from __future__ import annotations

import csv
import functools
import io
import json
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, fields, replace
from itertools import combinations
from pathlib import Path

from . import get_scheduler
from .base import (
    ProgressUpdate,
    Scheduler,
    SolveRequest,
    SolverUnavailableError,
    divergence,
    severity_of,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

SchedulerFactory = Callable[[str], Scheduler]

# Only the status "ok" cells carry measurements; the others say why not.
STATUSES = ("ok", "unavailable", "failed")


@dataclass
class CellRecord:
    """One solver x seed x budget run. Fields that did not apply are None."""

    world: str
    solver: str
    seed: int
    # "iterations" for a fixed move count (machine-independent), "seconds" for wall-clock.
    budget_kind: str
    budget: float
    status: str = "ok"
    message: str = ""
    options: int = 0
    # Best option's 0-100 points and hard violations; mean points over all options.
    best_points: float | None = None
    best_hard: int | None = None
    mean_points: float | None = None
    feasible_options: int = 0
    # The best option has no hard violation. Options come ranked feasible first.
    feasible: bool = False
    # Wall time until the search first reported a feasible state; None where the
    # backend reports no progress (CP-SAT) or never got there.
    first_feasible_s: float | None = None
    iterations: int = 0
    elapsed_s: float = 0.0
    # Pairwise share of fixtures placed on different dates across the options.
    divergence_mean: float | None = None
    divergence_min: float | None = None
    # The solver-settings overrides this run used, as sorted compact JSON ("{}" = defaults).
    settings: str = "{}"
    # Git commit of the working tree the run was made with, "+dirty" when `terminliste/` or
    # `data/` had uncommitted changes; empty outside a git checkout.
    revision: str = ""


@functools.cache
def code_revision() -> str:
    """The commit the solver code is at, so rows made by other code can be told apart."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=20, check=True
        ).stdout.strip()

    try:
        head = git("rev-parse", "--short=12", "HEAD")
        dirty = git("status", "--porcelain", "--untracked-files=no", "--", "terminliste", "data")
    except (OSError, subprocess.SubprocessError):
        return ""
    return head + ("+dirty" if dirty else "")


def _plain(value):
    return [_plain(v) for v in value] if isinstance(value, (list, tuple)) else value


def settings_key(settings: dict | None) -> str:
    """Canonical text of a settings-overrides dict, so equal settings compare equal."""
    plain = {k: _plain(v) for k, v in (settings or {}).items()}
    return json.dumps(plain, sort_keys=True, separators=(",", ":"))


def run_cell(
    request: SolveRequest,
    solver: str = "local",
    *,
    world: str = "",
    seed: int | None = None,
    iterations: int | None = None,
    time_budget_s: float | None = None,
    scheduler: Scheduler | None = None,
    scheduler_factory: SchedulerFactory | None = None,
    settings: dict | None = None,
) -> CellRecord:
    """Solve `request` once and measure it.

    The scheduler is `scheduler` if given, else `scheduler_factory(solver)`, else
    the registered one. With `iterations` the budget is a fixed amount of work: a
    move count for local search, deterministic single-worker search for CP-SAT.
    `settings` is only recorded, so a caller that built the scheduler from overrides
    can say which.
    """
    if iterations is None and time_budget_s is None:
        raise ValueError("give iterations or time_budget_s")
    seed = request.seed if seed is None else seed
    budget_kind = "iterations" if iterations is not None else "seconds"
    record = CellRecord(
        world=world,
        solver=solver,
        seed=seed,
        budget_kind=budget_kind,
        budget=float(iterations if iterations is not None else time_budget_s),
        settings=settings_key(settings),
        revision=code_revision(),
    )

    started = time.perf_counter()
    first_feasible: list[float] = []

    def on_progress(update: ProgressUpdate) -> None:
        if not first_feasible and update.stats.feasible:
            first_feasible.append(time.perf_counter() - started)

    cell_request = replace(
        request,
        seed=seed,
        iterations=iterations,
        time_budget_s=time_budget_s if time_budget_s is not None else request.time_budget_s,
        progress=on_progress,
    )
    try:
        instance = scheduler or (scheduler_factory or get_scheduler)(solver)
        record.solver = solver if solver else instance.name
        result = instance.solve(cell_request)
    except (SolverUnavailableError, ImportError) as exc:
        record.status, record.message = "unavailable", str(exc)
        return record
    except Exception as exc:
        record.status, record.message = "failed", f"{type(exc).__name__}: {exc}"
        return record

    record.elapsed_s = time.perf_counter() - started
    record.iterations = result.iterations
    record.options = len(result.candidates)
    if not result.candidates:
        record.status, record.message = "failed", "no options returned"
        return record
    scores = [c.score for c in result.candidates]
    record.best_points = scores[0].points
    record.best_hard = scores[0].hard_violations
    record.mean_points = statistics.fmean(s.points for s in scores)
    record.feasible_options = sum(1 for s in scores if not s.hard_violations)
    record.feasible = not scores[0].hard_violations
    # What qualifies the figures (a clamped budget, a pass cut short), so a table can say so.
    record.message = "; ".join(sorted({str(n) for n in result.notes if severity_of(n) != "info"}))
    record.first_feasible_s = first_feasible[0] if first_feasible else None
    gaps = [divergence(a, b) for a, b in combinations(result.candidates, 2)]
    if gaps:
        record.divergence_mean = statistics.fmean(gaps)
        record.divergence_min = min(gaps)
    return record


@dataclass
class SummaryRow:
    """The cells of one world x solver x budget folded together."""

    world: str
    solver: str
    budget_kind: str
    budget: float
    cells: int
    ok: int
    # Share of ok cells whose best option is feasible.
    feasible_rate: float | None
    best_points_mean: float | None
    best_points_min: float | None
    best_points_max: float | None
    # Sample standard deviation across the ok cells; None below two.
    best_points_sd: float | None
    mean_points_mean: float | None
    # Median over the cells that reported one, and how many did.
    first_feasible_median_s: float | None
    first_feasible_cells: int
    iterations_mean: float | None
    elapsed_mean_s: float | None
    divergence_mean: float | None
    note: str = ""


def _mean(values: Iterable[float | None]) -> float | None:
    kept = [v for v in values if v is not None]
    return statistics.fmean(kept) if kept else None


def summarize(records: Iterable[CellRecord]) -> list[SummaryRow]:
    """One row per (world, solver, budget kind, budget), in first-seen order."""
    groups: dict[tuple[str, str, str, float], list[CellRecord]] = {}
    for record in records:
        key = (record.world, record.solver, record.budget_kind, record.budget)
        groups.setdefault(key, []).append(record)
    rows = []
    for (world, solver, kind, budget), cells in groups.items():
        ok = [c for c in cells if c.status == "ok"]
        firsts = [c.first_feasible_s for c in ok if c.first_feasible_s is not None]
        points = [c.best_points for c in ok if c.best_points is not None]
        problems = sorted({c.message for c in cells if c.message})
        rows.append(
            SummaryRow(
                world=world,
                solver=solver,
                budget_kind=kind,
                budget=budget,
                cells=len(cells),
                ok=len(ok),
                feasible_rate=(sum(c.feasible for c in ok) / len(ok)) if ok else None,
                best_points_mean=_mean(points),
                best_points_min=min(points) if points else None,
                best_points_max=max(points) if points else None,
                best_points_sd=statistics.stdev(points) if len(points) > 1 else None,
                mean_points_mean=_mean(c.mean_points for c in ok),
                first_feasible_median_s=statistics.median(firsts) if firsts else None,
                first_feasible_cells=len(firsts),
                iterations_mean=_mean(c.iterations for c in ok),
                elapsed_mean_s=_mean(c.elapsed_s for c in ok),
                divergence_mean=_mean(c.divergence_mean for c in ok),
                note="; ".join(problems),
            )
        )
    return rows


def records_to_csv(records: Iterable[CellRecord]) -> str:
    """One CSV line per cell, empty where a field did not apply."""
    out = io.StringIO()
    writer = csv.DictWriter(
        out, fieldnames=[f.name for f in fields(CellRecord)], lineterminator="\n"
    )
    writer.writeheader()
    for record in records:
        writer.writerow({k: "" if v is None else v for k, v in asdict(record).items()})
    return out.getvalue()


def record_from_row(row: dict[str, str]) -> CellRecord:
    """One CSV row back into a record; absent columns keep their defaults, bad values raise ValueError."""
    kinds = {f.name: f.type for f in fields(CellRecord)}
    values = {}
    for name, raw in row.items():
        kind = kinds.get(name)
        if kind is None or raw is None or (raw == "" and "None" in kind):
            continue
        if kind == "str":
            values[name] = raw
        elif kind == "bool":
            values[name] = raw == "True"
        elif kind == "int":
            values[name] = int(raw)
        else:
            values[name] = float(raw)
    return CellRecord(**values)


def records_from_csv(text: str) -> list[CellRecord]:
    """Read back what `records_to_csv` wrote."""
    return [record_from_row(row) for row in csv.DictReader(io.StringIO(text))]


def _cell(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def summary_to_markdown(rows: list[SummaryRow]) -> str:
    """A Markdown table, one line per summary row."""
    header = (
        "| World | Solver | Budget | Cells ok | Feasible | Best pts (mean, min–max) | "
        "Mean option pts | First feasible, median | Iterations | Wall s | Divergence |"
    )
    lines = [header, "|" + "---|" * 11]
    for r in rows:
        budget = f"{r.budget:g} {'iter' if r.budget_kind == 'iterations' else 's'}"
        feasible = "–" if r.feasible_rate is None else f"{round(r.feasible_rate * r.ok)}/{r.ok}"
        spread = (
            f"{_cell(r.best_points_mean)} ({_cell(r.best_points_min)}–{_cell(r.best_points_max)})"
            if r.best_points_mean is not None
            else "–"
        )
        first = (
            f"{_cell(r.first_feasible_median_s)} s ({r.first_feasible_cells}/{r.ok})"
            if r.first_feasible_median_s is not None
            else "–"
        )
        lines.append(
            f"| {r.world} | {r.solver} | {budget} | {r.ok}/{r.cells} | {feasible} | {spread} | "
            f"{_cell(r.mean_points_mean)} | {first} | {_cell(r.iterations_mean, 0)} | "
            f"{_cell(r.elapsed_mean_s)} | {_cell(r.divergence_mean, 2)} |"
        )
    notes = [f"- {r.world} / {r.solver}: {r.note}" for r in rows if r.note]
    return "\n".join(lines + ([""] + notes if notes else [])) + "\n"


def season_request(season_id: str = "2026", seed: int = 1) -> SolveRequest:
    """The request `generate` would build for a season of the committed data."""
    from ..frame import build_season_frame
    from ..model.calendar import build_calendar
    from ..model.loader import load_world
    from ..model.travel import ApiTravelModel
    from ..scoring.base import EvalContext
    from ..scoring.registry import build_constraints
    from ..slot_planner import plan_slots

    world = load_world(PROJECT_ROOT / "data")
    season, world = world.season(season_id), world.for_season(season_id)
    competitions = [world.competition(c) for c in season.competitions]
    frame, _ = build_season_frame(world, season)
    slot_plans = plan_slots(world, season, competitions, build_calendar(world, season), frame)
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        cup_schedules=frame.cup_schedules,
        commitments=frame.commitments,
        frame=frame,
        slot_plans=slot_plans,
        constraints=build_constraints(world, season, competitions, frame.commitments),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=seed,
    )


def small_request(seed: int = 1) -> SolveRequest:
    """Two leagues of 8 and 6 teams over a seven-month season, the world the
    solver contract tests use: seconds per run, with six clubs in both leagues."""
    from datetime import date

    from ..model.travel import ApiTravelModel
    from ..scoring.base import EvalContext
    from ..scoring.registry import build_constraints

    tests_dir = str(PROJECT_ROOT / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    import factories as f

    venues = [f.venue(f"v{i}", lat=59.0 + i * 0.3, lon=10.0 + i * 0.3) for i in range(7)]
    men = [f.team(f"m{i}", f"club{i}", f"v{i % 7}", gender="men") for i in range(8)]
    women = [f.team(f"w{i}", f"club{i}", f"v{i % 7}", gender="women") for i in range(6)]
    clubs = [f.club(f"club{i}", [men[i], women[i]]) for i in range(6)]
    clubs += [f.club(f"club{i}", [men[i]]) for i in range(6, 8)]
    comp_m = f.competition(
        "men", [t.id for t in men], gender="men", preferred_weekday="sunday", min_rest_days=3
    )
    comp_w = f.competition(
        "women",
        [t.id for t in women],
        gender="women",
        preferred_weekday="saturday",
        min_rest_days=3,
    )
    world = f.world(clubs, venues, [comp_m, comp_w])
    season = f.season(competitions=["men", "women"], start=date(2026, 3, 1), end=date(2026, 9, 30))
    competitions = [comp_m, comp_w]
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=seed,
    )


WORLDS: dict[str, Callable[[], SolveRequest]] = {"small": small_request, "2026": season_request}
