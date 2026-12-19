"""Sweep solver settings over a grid and rank the cells against the defaults (#125).

Every cell runs through `bench.run_cell`; this module only expands the grid,
fans the runs out over processes, keeps a resumable CSV and judges the
differences. `scripts/grid_search.py` is the command line.
"""

from __future__ import annotations

import collections
import concurrent.futures
import csv
import io
import itertools
import json
import math
import os
import random
import statistics
import sys
import typing
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

from . import bench, get_scheduler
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
from .settings import AlnsSettings, CpSatSettings, HybridSettings, LocalSearchSettings

SETTINGS_CLASSES = {
    "local": LocalSearchSettings,
    "cpsat": CpSatSettings,
    "local+cpsat": HybridSettings,
    "alns": AlnsSettings,
}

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
    known = {
        "title",
        "solver",
        "worlds",
        "seeds",
        "iterations",
        "time_budget",
        "params",
        "cells",
        "baseline",
        "random",
        "sample_seed",
        "runs",
    }
    unknown = sorted(set(spec) - known)
    if unknown:
        raise ValueError(
            f"unknown grid spec key(s) {', '.join(unknown)} — expected {', '.join(sorted(known))}"
        )
    cells = spec.get("cells") or {}
    if not isinstance(cells, dict) or not all(
        isinstance(n, str) and isinstance(v, dict) for n, v in cells.items()
    ):
        raise ValueError(
            f'{path}: cells must map a name to a dict of settings (quote names YAML reads as booleans, like "off")'
        )
    baseline = spec.get("baseline")
    if baseline is not None and not isinstance(baseline, (str, dict)):
        raise ValueError(
            f"{path}: baseline must be a cell name or a dict of settings, got {baseline!r}"
        )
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
    low = 1 if name in ("restarts", "workers") else 0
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
    if kind is bool:
        if not isinstance(value, bool):
            raise ValueError(f"{cls.__name__}.{name}: expected true or false, got {value!r}")
        return value
    if kind is str:
        if not isinstance(value, str):
            raise ValueError(f"{cls.__name__}.{name}: expected text, got {value!r}")
        return value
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


def expand_grid(
    solver: str,
    params: dict[str, list],
    named: dict[str, dict] | None = None,
    baseline: dict | None = None,
) -> list[dict]:
    """Every combination of `params`, the `named` cells and the baseline as resolved settings dicts, duplicates merged.

    The all-defaults cell is always first, so there is a row to compare against.
    Unknown names and invalid values raise ValueError here, before any run.
    """
    for name, values in params.items():
        if not isinstance(values, list) or not values:
            raise ValueError(f"{name}: expected a non-empty list of values, got {values!r}")
    names = list(params)
    first = resolve(solver, {})
    cells: dict[str, dict] = {settings_key(first): first}
    extra = ([baseline] if baseline is not None else []) + list((named or {}).values())
    for overrides in extra:
        resolved = resolve(solver, overrides)
        cells.setdefault(settings_key(resolved), resolved)
    if params:
        for combo in itertools.product(*(params[n] for n in names)):
            resolved = resolve(solver, dict(zip(names, combo, strict=True)))
            cells.setdefault(settings_key(resolved), resolved)
    return list(cells.values())


def sample_cells(cells: list[dict], n: int, seed: int = 0, keep: Iterable[dict] = ()) -> list[dict]:
    """`n` random cells from the grid, plus the default cell (kept first) and the `keep` cells (resolved, as `expand_grid` returns them)."""
    kept = {settings_key(c) for c in keep} | {settings_key(cells[0])}
    others = [c for c in cells[1:] if settings_key(c) not in kept]
    picked = random.Random(seed).sample(range(len(others)), min(n, len(others)))
    return (
        [cells[0]]
        + [c for c in cells[1:] if settings_key(c) in kept]
        + [others[i] for i in sorted(picked)]
    )


@dataclass(frozen=True)
class Grid:
    """The runs of one spec block, and how to name and compare its cells."""

    title: str | None
    tasks: list
    # settings_key -> the spec's name for that cell.
    labels: dict[str, str]
    # settings_key of the cell the others are compared with; None is the defaults.
    baseline: str | None = None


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


# One request per world and process, built on first use: a worker started with spawn has none.
_REQUESTS: dict[str, object] = {}


def _request(world: str):
    if world not in _REQUESTS:
        _REQUESTS[world] = WORLDS[world]()
    return _REQUESTS[world]


def _run_task(task: Task) -> CellRecord:
    settings = json.loads(task.settings)

    # Built inside run_cell, so an unavailable or broken backend is a record, not a crash.
    # The default worker count is one per cell so cells do not fight over cores.
    def build(name: str):
        return get_scheduler(name, {"workers": 1, **settings})

    budget = (
        {"iterations": int(task.budget)}
        if task.budget_kind == "iterations"
        else {"time_budget_s": task.budget}
    )
    return run_cell(
        _request(task.world),
        task.solver,
        world=task.world,
        seed=task.seed,
        scheduler_factory=build,
        settings=settings,
        **budget,
    )


def _imap(tasks: list[Task], jobs: int) -> Iterator[CellRecord]:
    if jobs <= 1 or len(tasks) <= 1:
        yield from map(_run_task, tasks)
        return
    # Not multiprocessing.Pool: its daemonic workers could not start the restart pool of a
    # cell that sweeps `workers`.
    with concurrent.futures.ProcessPoolExecutor(min(jobs, len(tasks))) as pool:
        futures = [pool.submit(_run_task, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            yield future.result()


CSV_HEADER_FIELDS = [f.name for f in fields(CellRecord)]
# Files written by earlier versions lack `revision` and may carry a `hashseed` column; the
# latter is ignored, and such a file is rewritten with the current columns.
LEGACY_COLUMNS = ["hashseed"]
OPTIONAL_COLUMNS = ["revision"]


def load_done(path: Path) -> list[CellRecord]:
    """The complete rows of an earlier run's CSV; an interrupted last row is cut off the file.

    Rows whose settings do not parse are dropped too, and the count is printed.
    """
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    text = path.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(text), restkey="_extra")
    names = reader.fieldnames or []
    required = [c for c in CSV_HEADER_FIELDS if c not in OPTIONAL_COLUMNS]
    legacy = names != CSV_HEADER_FIELDS and names in (
        required,
        required + LEGACY_COLUMNS,
        CSV_HEADER_FIELDS + LEGACY_COLUMNS,
    )
    if names != CSV_HEADER_FIELDS and not legacy:
        raise ValueError(
            f"{path} has other columns than this version writes; use a new --out folder"
        )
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
    if bad or legacy:
        path.write_text(records_to_csv(good), encoding="utf-8", newline="")
    return good


def _warn_other_revisions(done: list[CellRecord], wanted: set[tuple], path: Path) -> None:
    """Say so when rows about to be reused were made by other solver code: the settings key cannot tell."""
    current = bench.code_revision()
    reused = collections.Counter(
        r.revision
        for r in done
        if r.status == "ok" and record_key(r) in wanted and r.revision != current
    )
    if reused:
        shown = ", ".join(f"{rev or 'unknown'}: {n}" for rev, n in sorted(reused.items()))
        print(
            f"grid: reusing {sum(reused.values())} row(s) in {path} made at another code revision "
            f"({shown}; this run is at {current or 'unknown'}); if the solver changed since, "
            "use a new --out folder to measure it again",
            file=sys.stderr,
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
    finished = {record_key(r) for r in done if r.status == "ok"}
    todo = [t for t in tasks if t.key not in finished]
    _warn_other_revisions(done, {t.key for t in tasks}, csv_path)
    if jobs > 1 and any(json.loads(t.settings).get("workers", 1) != 1 for t in todo):
        print(
            "grid: some cells use more than one worker (None is one per restart, up to the CPU count) "
            f"and --jobs is {jobs}, so cells will compete for cores: wall times, and the scores of "
            "time-budget runs, are not comparable; use --jobs 1",
            file=sys.stderr,
        )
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
    is_reference: bool = False
    delta: float | None = None
    delta_se: float | None = None
    verdict: str = ""
    # Per-seed differences to the reference cell, over the seeds both finished.
    paired: list[float] | None = None


def _se(row: SummaryRow) -> float | None:
    return (
        row.best_points_sd / math.sqrt(row.ok)
        if row.best_points_sd is not None and row.ok
        else None
    )


def judge(row: SummaryRow, default: SummaryRow) -> tuple[float | None, float | None, str]:
    """Difference in mean best points to the reference, its standard error, and the call."""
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


def _points_by_seed(records: list[CellRecord]) -> dict[int, float]:
    return {
        r.seed: r.best_points for r in records if r.status == "ok" and r.best_points is not None
    }


def paired_differences(cell: list[CellRecord], reference: list[CellRecord]) -> list[float]:
    """The cell's best points minus the reference's, per seed both have a finished run for."""
    mine, theirs = _points_by_seed(cell), _points_by_seed(reference)
    return [mine[s] - theirs[s] for s in sorted(mine.keys() & theirs.keys())]


def grid_rows(
    records: Iterable[CellRecord], baseline: str | None = None
) -> dict[tuple, list[GridRow]]:
    """Per (world, solver, budget): one row per settings, best mean first, with the reference's verdicts.

    The reference is the `baseline` settings if that cell ran there, else the defaults.
    Only the latest record of each key counts, so a rerun of a failed cell replaces it.
    """
    latest: dict[tuple, CellRecord] = {}
    for r in records:
        latest[record_key(r)] = r
    groups: dict[tuple, dict[str, list[CellRecord]]] = {}
    for r in latest.values():
        groups.setdefault((r.world, r.solver, r.budget_kind, r.budget), {}).setdefault(
            r.settings, []
        ).append(r)
    out = {}
    for group, by_settings in groups.items():
        default_key = settings_key(resolve(group[1], {}))
        reference_key = baseline if baseline in by_settings else default_key
        rows = [
            GridRow(s, summarize(rs)[0], s == default_key, s == reference_key)
            for s, rs in by_settings.items()
        ]
        reference = next((r for r in rows if r.is_reference), None)
        for row in rows:
            if reference is not None and not row.is_reference:
                row.delta, row.delta_se, row.verdict = judge(row.summary, reference.summary)
                row.paired = paired_differences(
                    by_settings[row.settings], by_settings[reference.settings]
                )
        rows.sort(
            key=lambda r: (r.summary.best_points_mean is None, -(r.summary.best_points_mean or 0))
        )
        out[group] = rows
    return out


def describe(solver: str, settings: str, labels: dict[str, str] | None = None) -> str:
    """The settings that differ from the current defaults, or "defaults"; a labelled cell leads with its name."""
    default = resolve(solver, {})
    full = json.loads(settings)
    changed = {k: v for k, v in full.items() if k not in default or default[k] != v}
    text = " ".join(
        f"{k}={json.dumps(v, separators=(',', ':'))}" for k, v in sorted(changed.items())
    )
    label = (labels or {}).get(settings)
    if label:
        return f"{label} ({text or 'defaults'})"
    return text or "defaults"


def _f(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def _paired_text(diffs: list[float] | None) -> str:
    if not diffs:
        return "–"
    sd = f"{statistics.stdev(diffs):.2f}" if len(diffs) > 1 else "–"
    return (
        f"{statistics.fmean(diffs):+.2f} (sd {sd}; {sum(d > 0 for d in diffs)}/{len(diffs)} ahead)"
    )


def grid_to_markdown(
    records: Iterable[CellRecord],
    level: int = 3,
    labels: dict[str, str] | None = None,
    baseline: str | None = None,
) -> str:
    """One table per world x solver x budget, ranked by mean best points; the reference row is marked.

    The reference is the defaults, or the `baseline` settings when given. The paired column
    is the per-seed difference to it: the same seeds run on both, so it removes what the
    seeds share.
    """
    blocks = []
    for (world, solver, kind, budget), rows in grid_rows(records, baseline).items():
        unit = "iter" if kind == "iterations" else "s"
        seeds = max((r.summary.ok for r in rows), default=0)
        custom = any(r.is_reference and not r.is_default for r in rows)
        ref = "baseline" if custom else "default"
        lines = [
            f"{'#' * level} {world} / {solver} / {budget:g} {unit} ({seeds} seeds per cell)",
            "",
            f"| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs {ref} (± SE) | Paired Δ vs {ref} | Verdict | Wall s |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for rank, row in enumerate(rows, 1):
            s = row.summary
            name = describe(solver, row.settings, labels)
            if row.is_default:
                name += " **(default)**"
            if row.is_reference and custom:
                name += " **(baseline)**"
            feasible = "–" if s.feasible_rate is None else f"{round(s.feasible_rate * s.ok)}/{s.ok}"
            delta = (
                "–"
                if row.is_reference or row.delta is None
                else (
                    f"{row.delta:+.2f}"
                    + (f" ± {row.delta_se:.2f}" if row.delta_se is not None else "")
                )
            )
            lines.append(
                f"| {rank} | {name} | {s.ok}/{s.cells} | {feasible} | {_f(s.best_points_mean, 2)} | "
                f"{_f(s.best_points_sd, 2)} | {_f(s.best_points_min)}–{_f(s.best_points_max)} | "
                f"{delta} | {_paired_text(row.paired)} | {'–' if row.is_reference else row.verdict} | {_f(s.elapsed_mean_s)} |"
            )
        wins = [describe(solver, r.settings, labels) for r in rows if r.verdict == "better"]
        lines += [
            "",
            f"Beats the {ref}: {'; '.join(wins) if wins else 'nothing'} "
            f"(a cell counts as better only when its mean exceeds the {ref}'s by more than "
            f"{WIN_MARGIN_SE:g} standard errors of the difference and it is not less often feasible). "
            "The paired column (the mean, over the seeds both cells finished, of the cell's points minus the "
            f"{ref}'s) is shown for information; the verdict uses the unpaired difference.",
        ]
        failed = [
            f"- {describe(solver, r.settings, labels)}: {r.summary.note}"
            for r in rows
            if r.summary.note
        ]
        if failed:
            lines += ["", "Cells with runs that did not finish or came with a warning:", *failed]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def cpu_jobs() -> int:
    return os.cpu_count() or 1


__all__ = [
    "Grid",
    "Task",
    "cpu_jobs",
    "describe",
    "expand_grid",
    "grid_to_markdown",
    "load_spec",
    "make_tasks",
    "parse_param",
    "record_key",
    "resolve",
    "run_grid",
    "sample_cells",
    "settings_key",
    "split_values",
]
