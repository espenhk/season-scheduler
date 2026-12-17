"""Sweep solver settings over a grid and rank the cells against the defaults (#125).

Every cell runs through `bench.run_cell`; this module only expands the grid,
fans the runs out over processes, keeps a resumable CSV and judges the
differences. `scripts/grid_search.py` is the command line.
"""

from __future__ import annotations

import concurrent.futures
import csv
import io
import itertools
import json
import math
import multiprocessing
import os
import random
import sys
import typing
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

from . import get_scheduler
from .bench import (
    WORLDS,
    CellRecord,
    SummaryRow,
    record_from_row,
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
    known = {"title", "solver", "worlds", "seeds", "iterations", "time_budget", "params", "random", "sample_seed", "runs"}
    unknown = sorted(set(spec) - known)
    if unknown:
        raise ValueError(f"unknown grid spec key(s) {', '.join(unknown)} — expected {', '.join(sorted(known))}")
    return spec


_NONE = type(None)


def _number(cls_name: str, name: str, value, kind: type):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{cls_name}.{name}: expected a number, got {value!r}")
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except ValueError:
        raise ValueError(f"{cls_name}.{name}: expected a number, got {value!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"{cls_name}.{name}: expected a finite number, got {value!r}")
    if kind is int:
        if not number.is_integer():
            raise ValueError(f"{cls_name}.{name}: expected a whole number, got {value!r}")
        return int(number)
    return number


def _check_range(cls_name: str, name: str, value) -> None:
    low = 1 if name in ("restarts", "workers", "history_length") else 0
    if value < low or (value == 0 and "temperature" in name):
        raise ValueError(f"{cls_name}.{name}: {value!r} is out of range")
    if ("share" in name or "fraction" in name) and value > 1:
        raise ValueError(f"{cls_name}.{name}: {value!r} is out of range (a share is at most 1)")


def coerce_value(cls, name: str, value):
    """`value` as the settings field `name` holds it, or ValueError naming the field.

    YAML 1.1 reads `1e-2` as a string and `--param` values are text, so every value
    is converted to the field's annotated type here rather than trusted as parsed.
    """
    if name not in {f.name for f in fields(cls)}:
        cls.from_overrides({name: value})  # raises, naming the valid fields
    hint = typing.get_type_hints(cls)[name]
    args = typing.get_args(hint)
    if value is None and _NONE in args:
        return None
    kind = next(a for a in args if a is not _NONE) if _NONE in args else hint
    if kind is str:
        if not isinstance(value, str):
            raise ValueError(f"{cls.__name__}.{name}: expected text, got {value!r}")
        return value.strip()
    if kind is bool:
        flag = value.strip().lower() if isinstance(value, str) else value
        if flag in (True, "true", "yes", "on"):
            return True
        if flag in (False, "false", "no", "off"):
            return False
        raise ValueError(f"{cls.__name__}.{name}: expected true or false, got {value!r}")
    if typing.get_origin(kind) is tuple:
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{cls.__name__}.{name}: expected a list of numbers, got {value!r}")
        out = tuple(_number(cls.__name__, name, v, float) for v in value)
        for v in out:
            _check_range(cls.__name__, name, v)
        return out
    out = _number(cls.__name__, name, value, kind)
    _check_range(cls.__name__, name, out)
    return out


def resolve(solver: str, overrides: dict | None = None) -> dict:
    """Every setting a cell runs with, as plain values: the cell's identity.

    The rig holds each cell's solver to one worker unless the grid sets `workers`
    itself; a value of 1 is then the common case and is left out of the identity.
    """
    cls = SETTINGS_CLASSES.get(solver)
    if cls is None:
        raise ValueError(f"unknown solver {solver!r} — expected {', '.join(SETTINGS_CLASSES)}")
    coerced = {n: coerce_value(cls, n, v) for n, v in (overrides or {}).items()}
    built = cls.from_overrides({"workers": 1, **coerced})
    resolved = {f.name: _plain(getattr(built, f.name)) for f in fields(cls)}
    if resolved["workers"] == 1:
        del resolved["workers"]
    return resolved


def expand_grid(solver: str, params: dict[str, list]) -> list[dict]:
    """Every combination of `params` as a resolved settings dict, duplicates merged.

    The all-defaults cell is always first, so there is a row to compare against.
    Unknown names and invalid values raise ValueError here, before any run.
    """
    for name, values in params.items():
        if not isinstance(values, list) or not values:
            raise ValueError(f"{name}: expected a non-empty list of values, got {values!r}")
    names = list(params)
    first = resolve(solver, {})
    cells: dict[str, dict] = {settings_key(first): first}
    for combo in itertools.product(*(params[n] for n in names)):
        resolved = resolve(solver, dict(zip(names, combo, strict=True)))
        cells.setdefault(settings_key(resolved), resolved)
    return list(cells.values())


def sample_cells(cells: list[dict], n: int, seed: int = 0) -> list[dict]:
    """`n` random cells from the grid, plus the default cell (kept first)."""
    others = cells[1:]
    picked = random.Random(seed).sample(range(len(others)), min(n, len(others)))
    return [cells[0]] + [others[i] for i in sorted(picked)]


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


# Requests are built before the pool forks and found here by the children, never pickled.
_REQUESTS: dict[str, object] = {}


def _run_task(task: Task) -> CellRecord:
    settings = json.loads(task.settings)
    # Built inside run_cell, so an unavailable or broken backend is a record, not a crash.
    # The default worker count is one per cell so cells do not fight over cores.
    def build(name: str):
        return get_scheduler(name, {"workers": 1, **settings})

    budget = {"iterations": int(task.budget)} if task.budget_kind == "iterations" else {"time_budget_s": task.budget}
    return run_cell(
        _REQUESTS[task.world], task.solver, world=task.world, seed=task.seed,
        scheduler_factory=build, settings=settings, **budget,
    )


def _imap(tasks: list[Task], jobs: int) -> Iterator[CellRecord]:
    # Local search depends on string hash order; only forked workers share the parent's (#143).
    if jobs > 1 and "fork" not in multiprocessing.get_all_start_methods():
        print("grid: fork is unavailable here, running in one process", file=sys.stderr)
        jobs = 1
    if jobs <= 1 or len(tasks) <= 1:
        yield from map(_run_task, tasks)
        return
    # Not multiprocessing.Pool: its daemonic workers could not start the restart pool of a
    # cell that sweeps `workers`.
    context = multiprocessing.get_context("fork")
    with concurrent.futures.ProcessPoolExecutor(min(jobs, len(tasks)), mp_context=context) as pool:
        futures = [pool.submit(_run_task, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            yield future.result()


CSV_HEADER_FIELDS = [f.name for f in fields(CellRecord)]


def load_done(path: Path) -> list[CellRecord]:
    """The complete rows of an earlier run's CSV; an interrupted last row is cut off the file.

    Rows whose settings do not parse are dropped too, and the count is printed.
    """
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    text = path.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(text), restkey="_extra")
    if reader.fieldnames != CSV_HEADER_FIELDS:
        raise ValueError(f"{path} has other columns than this version writes; use a new --out folder")
    rows = list(reader)
    # A last line without its newline was cut short, whatever it happens to parse as.
    cut = 0 if text.endswith("\n") else 1
    good, bad = [], cut
    for row in rows[: len(rows) - cut]:
        try:
            if "_extra" in row or None in row.values():
                raise ValueError("wrong column count")
            record = record_from_row(row)
            json.loads(record.settings)
            good.append(record)
        except (ValueError, TypeError):
            bad += 1
    if bad:
        print(f"grid: dropped {bad} incomplete row(s) from {path}", file=sys.stderr)
        path.write_text(records_to_csv(good), encoding="utf-8", newline="")
    return good


def _check_hash_seed(done: list[CellRecord], path: Path) -> None:
    """Local search depends on string hash order (#143): rows made under another seed do not resume."""
    current = os.environ.get("PYTHONHASHSEED", "")
    others = sorted({r.hashseed for r in done if r.hashseed != current})
    if others:
        shown = ", ".join(repr(o) if o else "unset" for o in others)
        raise ValueError(
            f"{path} holds rows made with PYTHONHASHSEED {shown}, this run has "
            f"{current or 'it unset'}; set it to match or use a new --out folder"
        )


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
    _check_hash_seed(done, csv_path)
    finished = {record_key(r) for r in done if r.status == "ok"}
    todo = [t for t in tasks if t.key not in finished]
    if done and todo and "PYTHONHASHSEED" not in os.environ:
        print(
            f"grid: PYTHONHASHSEED is unset, so the {len(done)} rows already in {csv_path} used another "
            "string hash order than the new ones; the table cannot be reproduced until #143 is fixed "
            "(set PYTHONHASHSEED to a fixed value)",
            file=sys.stderr,
        )
    if jobs > 1 and any(json.loads(t.settings).get("workers", 1) != 1 for t in todo):
        print(
            "grid: some cells use more than one worker (None is one per restart, up to the CPU count) "
            f"and --jobs is {jobs}, so cells will compete for cores: wall times, and the scores of "
            "time-budget runs, are not comparable; use --jobs 1",
            file=sys.stderr,
        )
    for world in {t.world for t in todo}:
        if world not in _REQUESTS:
            _REQUESTS[world] = WORLDS[world]()
    fresh = not done and not (csv_path.exists() and csv_path.stat().st_size)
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
    # Per-seed differences to the default over the seeds both ran: mean, standard error, seeds ahead.
    paired: tuple[float, float | None, int, int] | None = None
    # Mean over the ok runs of moves made per wall second (setup and polish included).
    moves_per_s: float | None = None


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
    se = math.hypot(ses[0], ses[1])
    if (row.feasible_rate or 0) < (default.feasible_rate or 0):
        return delta, se, "less often feasible"
    if se == 0:
        return delta, se, "better" if delta > 0 else "worse" if delta < 0 else "same"
    if delta > WIN_MARGIN_SE * se:
        return delta, se, "better"
    if delta < -WIN_MARGIN_SE * se:
        return delta, se, "worse"
    return delta, se, "within noise"


def paired_difference(
    cell: Iterable[CellRecord], default: Iterable[CellRecord]
) -> tuple[float, float | None, int, int] | None:
    """(mean, standard error, seeds ahead, seeds compared) of cell minus default, seed by seed.

    Every cell runs the same seeds, so this takes out the spread between seeds that the
    unpaired comparison carries; None when no seed ran in both.
    """
    base = {r.seed: r.best_points for r in default if r.status == "ok" and r.best_points is not None}
    diffs = [
        r.best_points - base[r.seed]
        for r in cell
        if r.status == "ok" and r.best_points is not None and r.seed in base
    ]
    if not diffs:
        return None
    mean = sum(diffs) / len(diffs)
    se = None
    if len(diffs) > 1:
        se = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (len(diffs) - 1) / len(diffs))
    return mean, se, sum(d > 0 for d in diffs), len(diffs)


def _moves_per_s(records: Iterable[CellRecord]) -> float | None:
    rates = [r.iterations / r.elapsed_s for r in records if r.status == "ok" and r.elapsed_s > 0 and r.iterations]
    return sum(rates) / len(rates) if rates else None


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
        default_key = settings_key(resolve(group[1], {}))
        rows = [
            GridRow(s, summarize(rs)[0], s == default_key, moves_per_s=_moves_per_s(rs))
            for s, rs in by_settings.items()
        ]
        default = next((r for r in rows if r.is_default), None)
        for row in rows:
            if default is not None and not row.is_default:
                row.delta, row.delta_se, row.verdict = judge(row.summary, default.summary)
                row.paired = paired_difference(by_settings[row.settings], by_settings[default.settings])
        rows.sort(key=lambda r: (r.summary.best_points_mean is None, -(r.summary.best_points_mean or 0)))
        out[group] = rows
    return out


def describe(solver: str, settings: str) -> str:
    """The settings that differ from the current defaults, or "defaults"."""
    default = resolve(solver, {})
    full = json.loads(settings)
    changed = {k: v for k, v in full.items() if k not in default or default[k] != v}
    text = " ".join(f"{k}={json.dumps(v, separators=(',', ':'))}" for k, v in sorted(changed.items()))
    return text or "defaults"


def _f(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def grid_to_markdown(records: Iterable[CellRecord], level: int = 3) -> str:
    """One table per world x solver x budget, ranked by mean best points; the default row is marked."""
    blocks = []
    for (world, solver, kind, budget), rows in grid_rows(records).items():
        unit = "iter" if kind == "iterations" else "s"
        seeds = max((r.summary.ok for r in rows), default=0)
        lines = [
            f"{'#' * level} {world} / {solver} / {budget:g} {unit} ({seeds} seeds per cell)",
            "",
            "| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s | Moves/s | First feasible s (median) |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for rank, row in enumerate(rows, 1):
            s = row.summary
            name = describe(solver, row.settings) + (" **(default)**" if row.is_default else "")
            feasible = "–" if s.feasible_rate is None else f"{round(s.feasible_rate * s.ok)}/{s.ok}"
            delta = "–" if row.is_default or row.delta is None else (
                f"{row.delta:+.2f}" + (f" ± {row.delta_se:.2f}" if row.delta_se is not None else "")
            )
            if row.is_default or row.paired is None:
                paired, ahead = "–", "–"
            else:
                mean, se, wins, n = row.paired
                paired = f"{mean:+.2f}" + (f" ± {se:.2f}" if se is not None else "")
                ahead = f"{wins}/{n}"
            lines.append(
                f"| {rank} | {name} | {s.ok}/{s.cells} | {feasible} | {_f(s.best_points_mean, 2)} | "
                f"{_f(s.best_points_sd, 2)} | {_f(s.best_points_min)}–{_f(s.best_points_max)} | "
                f"{delta} | {paired} | {ahead} | {'–' if row.is_default else row.verdict} | {_f(s.elapsed_mean_s)} | "
                f"{_f(row.moves_per_s, 0)} | {_f(s.first_feasible_median_s, 2)} |"
            )
        wins = [describe(solver, r.settings) for r in rows if r.verdict == "better"]
        lines += [
            "",
            f"Beats the default: {'; '.join(wins) if wins else 'nothing'} "
            f"(a cell counts as better only when its mean exceeds the default's by more than "
            f"{WIN_MARGIN_SE:g} standard errors of the difference and it is not less often feasible). "
            "The paired columns difference each seed against the default's run of the same seed.",
        ]
        failed = [f"- {describe(solver, r.settings)}: {r.summary.note}" for r in rows if r.summary.note]
        if failed:
            lines += ["", "Cells with runs that did not finish:", *failed]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def cpu_jobs() -> int:
    return os.cpu_count() or 1


__all__ = [
    "Task", "expand_grid", "grid_to_markdown", "load_spec", "make_tasks", "parse_param", "record_key", "run_grid",
    "sample_cells", "split_values",
]
