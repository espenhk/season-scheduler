"""Sweep solver settings over a grid and rank the cells against the defaults (#125).

Every cell runs through `bench.run_cell`; this module only expands the grid,
fans the runs out over processes, keeps a resumable CSV and judges the
differences. `scripts/grid_search.py` is the command line.
"""

from __future__ import annotations

import itertools
import json
import math
import multiprocessing
import os
import random
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

from . import get_scheduler
from .bench import (
    WORLDS,
    CellRecord,
    SummaryRow,
    records_from_csv,
    records_to_csv,
    run_cell,
    settings_key,
    summarize,
)
from .settings import CpSatSettings, LocalSearchSettings

SETTINGS_CLASSES = {"local": LocalSearchSettings, "cpsat": CpSatSettings}

# A cell must beat the default's mean by this many standard errors of the difference to
# count as better (or fall short by as many to count as worse).
WIN_MARGIN_SE = 2.0


def _plain(value):
    return [_plain(v) for v in value] if isinstance(value, (list, tuple)) else value


def split_values(text: str) -> list:
    """`1,2,3` or `[0.5,0.5],[0.4,0.6]` -> parsed values, commas inside brackets kept."""
    parts, depth, current = [], 0, ""
    for ch in text:
        depth += ch in "[("
        depth -= ch in "])"
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    return [yaml.safe_load(part) for part in parts if part.strip()]


def parse_param(flag: str) -> tuple[str, list]:
    name, sep, values = flag.partition("=")
    if not sep or not name.strip() or not values.strip():
        raise ValueError(f"--param expects name=v1,v2,... — got {flag!r}")
    return name.strip(), split_values(values)


def load_spec(path: Path) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    known = {"solver", "worlds", "seeds", "iterations", "time_budget", "params", "random", "sample_seed"}
    unknown = sorted(set(spec) - known)
    if unknown:
        raise ValueError(f"unknown grid spec key(s) {', '.join(unknown)} — expected {', '.join(sorted(known))}")
    return spec


def expand_grid(solver: str, params: dict[str, list]) -> list[dict]:
    """Every combination of `params` as an overrides dict, defaults dropped, duplicates merged.

    The all-defaults cell is always first, so there is a row to compare against.
    Unknown names and invalid values raise ValueError here, before any run.
    """
    cls = SETTINGS_CLASSES.get(solver)
    if cls is None:
        raise ValueError(f"unknown solver {solver!r} — expected {', '.join(SETTINGS_CLASSES)}")
    default = cls()
    names = list(params)
    cells: dict[str, dict] = {"{}": {}}
    for combo in itertools.product(*(params[n] for n in names)):
        overrides = dict(zip(names, combo, strict=True))
        built = cls.from_overrides(overrides)
        kept = {n: v for n, v in overrides.items() if _plain(getattr(built, n)) != _plain(getattr(default, n))}
        cells.setdefault(settings_key(kept), {n: _plain(v) for n, v in kept.items()})
    return list(cells.values())


def sample_cells(cells: list[dict], n: int, seed: int = 0) -> list[dict]:
    """`n` random cells from the grid, plus the default cell (kept first)."""
    others = [c for c in cells if c]
    picked = random.Random(seed).sample(others, min(n, len(others)))
    return [{}] + [c for c in others if c in picked]


@dataclass(frozen=True)
class Task:
    world: str
    solver: str
    settings: str  # settings_key text
    seed: int
    budget_kind: str
    budget: float

    @property
    def key(self) -> tuple:
        return (self.world, self.solver, self.settings, self.seed, self.budget_kind, self.budget)


def record_key(r: CellRecord) -> tuple:
    return (r.world, r.solver, r.settings, r.seed, r.budget_kind, r.budget)


def make_tasks(worlds, solver, cells, seeds, budget_kind, budget) -> list[Task]:
    return [
        Task(w, solver, settings_key(c), s, budget_kind, float(budget))
        for w in worlds
        for c in cells
        for s in seeds
    ]


def _solver_overrides(solver: str, overrides: dict) -> dict:
    """The overrides a cell's solver runs with: one worker, so cells do not fight over cores."""
    names = {f.name for f in fields(SETTINGS_CLASSES[solver])}
    return {"workers": 1, **overrides} if "workers" in names else overrides


# Requests are built before the pool forks and found here by the children, never pickled.
_REQUESTS: dict[str, object] = {}


def _run_task(task: Task) -> CellRecord:
    overrides = json.loads(task.settings)
    scheduler = get_scheduler(task.solver, _solver_overrides(task.solver, overrides))
    budget = {"iterations": int(task.budget)} if task.budget_kind == "iterations" else {"time_budget_s": task.budget}
    return run_cell(
        _REQUESTS[task.world], task.solver, world=task.world, seed=task.seed,
        scheduler=scheduler, settings=overrides, **budget,
    )


def _imap(tasks: list[Task], jobs: int) -> Iterator[CellRecord]:
    # Local search depends on string hash order; only forked workers share the parent's (#143).
    if jobs > 1 and "fork" not in multiprocessing.get_all_start_methods():
        print("grid: fork is unavailable here, running in one process", file=sys.stderr)
        jobs = 1
    if jobs <= 1 or len(tasks) <= 1:
        yield from map(_run_task, tasks)
        return
    with multiprocessing.get_context("fork").Pool(min(jobs, len(tasks))) as pool:
        yield from pool.imap_unordered(_run_task, tasks)


CSV_HEADER_FIELDS = [f.name for f in fields(CellRecord)]


def load_done(path: Path) -> list[CellRecord]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    text = path.read_text(encoding="utf-8")
    if text.splitlines()[0].split(",") != CSV_HEADER_FIELDS:
        raise ValueError(f"{path} has other columns than this version writes; use a new --out folder")
    return records_from_csv(text)


def run_grid(
    tasks: list[Task],
    csv_path: Path,
    jobs: int,
    on_record: Callable[[CellRecord], None] | None = None,
) -> list[CellRecord]:
    """Run the tasks whose key is not already an ok row of `csv_path`, appending each as it finishes.

    Returns every record in the file afterwards (earlier runs included).
    """
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    done = load_done(csv_path)
    finished = {record_key(r) for r in done if r.status == "ok"}
    todo = [t for t in tasks if t.key not in finished]
    for world in {t.world for t in todo}:
        if world not in _REQUESTS:
            _REQUESTS[world] = WORLDS[world]()
    fresh = not csv_path.exists() or not csv_path.read_text(encoding="utf-8").strip()
    records = list(done)
    with csv_path.open("a", encoding="utf-8", newline="") as handle:
        for record in _imap(todo, jobs):
            text = records_to_csv([record])
            handle.write(text if fresh else text.split("\n", 1)[1])
            handle.flush()
            fresh = False
            records.append(record)
            if on_record:
                on_record(record)
    return records


# --- summary -----------------------------------------------------------------------


@dataclass
class GridRow:
    settings: str
    summary: SummaryRow
    is_default: bool
    delta: float | None = None
    delta_se: float | None = None
    verdict: str = ""


def _se(row: SummaryRow) -> float | None:
    return row.best_points_sd / math.sqrt(row.ok) if row.best_points_sd is not None and row.ok else None


def judge(row: SummaryRow, default: SummaryRow) -> tuple[float | None, float | None, str]:
    """Difference in mean best points to the default, its standard error, and the call."""
    if row.best_points_mean is None or default.best_points_mean is None:
        return None, None, "no data"
    delta = row.best_points_mean - default.best_points_mean
    ses = [_se(row), _se(default)]
    if None in ses:
        return delta, None, "too few seeds"
    se = math.sqrt(ses[0] ** 2 + ses[1] ** 2)
    if (row.feasible_rate or 0) < (default.feasible_rate or 0):
        return delta, se, "less often feasible"
    if se == 0:
        return delta, se, "better" if delta > 0 else "worse" if delta < 0 else "same"
    if delta > WIN_MARGIN_SE * se:
        return delta, se, "better"
    if delta < -WIN_MARGIN_SE * se:
        return delta, se, "worse"
    return delta, se, "within noise"


def grid_rows(records: Iterable[CellRecord]) -> dict[tuple, list[GridRow]]:
    """Per (world, solver, budget): one row per settings, best mean first, with the default's verdicts.

    Only the latest record of each key counts, so a rerun of a failed cell replaces it.
    """
    latest: dict[tuple, CellRecord] = {}
    for r in records:
        latest[record_key(r)] = r
    groups: dict[tuple, dict[str, list[CellRecord]]] = {}
    for r in latest.values():
        groups.setdefault((r.world, r.solver, r.budget_kind, r.budget), {}).setdefault(r.settings, []).append(r)
    out = {}
    for group, by_settings in groups.items():
        rows = [GridRow(s, summarize(rs)[0], s == "{}") for s, rs in by_settings.items()]
        default = next((r for r in rows if r.is_default), None)
        for row in rows:
            if default is not None and not row.is_default:
                row.delta, row.delta_se, row.verdict = judge(row.summary, default.summary)
        rows.sort(key=lambda r: (r.summary.best_points_mean is None, -(r.summary.best_points_mean or 0)))
        out[group] = rows
    return out


def describe(settings: str) -> str:
    overrides = json.loads(settings)
    return "defaults" if not overrides else " ".join(f"{k}={json.dumps(v, separators=(',', ':'))}" for k, v in overrides.items())


def _f(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def grid_to_markdown(records: Iterable[CellRecord]) -> str:
    """One table per world x solver x budget, ranked by mean best points; the default row is marked."""
    blocks = []
    for (world, solver, kind, budget), rows in grid_rows(records).items():
        unit = "iter" if kind == "iterations" else "s"
        seeds = max((r.summary.ok for r in rows), default=0)
        lines = [
            f"### {world} / {solver} / {budget:g} {unit} ({seeds} seeds per cell)",
            "",
            "| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for rank, row in enumerate(rows, 1):
            s = row.summary
            name = describe(row.settings) + (" **(default)**" if row.is_default else "")
            feasible = "–" if s.feasible_rate is None else f"{round(s.feasible_rate * s.ok)}/{s.ok}"
            delta = "–" if row.is_default or row.delta is None else (
                f"{row.delta:+.2f}" + (f" ± {row.delta_se:.2f}" if row.delta_se is not None else "")
            )
            lines.append(
                f"| {rank} | {name} | {s.ok}/{s.cells} | {feasible} | {_f(s.best_points_mean, 2)} | "
                f"{_f(s.best_points_sd, 2)} | {_f(s.best_points_min)}–{_f(s.best_points_max)} | "
                f"{delta} | {'–' if row.is_default else row.verdict} | {_f(s.elapsed_mean_s)} |"
            )
        wins = [describe(r.settings) for r in rows if r.verdict == "better"]
        lines += [
            "",
            f"Beats the default: {'; '.join(wins) if wins else 'nothing'} "
            f"(a cell counts as better only when its mean exceeds the default's by more than "
            f"{WIN_MARGIN_SE:g} standard errors of the difference and it is not less often feasible).",
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def cpu_jobs() -> int:
    return os.cpu_count() or 1


__all__ = [
    "Task", "expand_grid", "grid_to_markdown", "load_spec", "make_tasks", "parse_param", "record_key", "run_grid",
    "sample_cells", "split_values",
]
