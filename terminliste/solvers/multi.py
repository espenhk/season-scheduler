"""Run several solvers on one request and merge their options (#81).

Each backend gets its own diversity: local search restarts from different
seeds, CP-SAT re-solves with a hard cap on how many rounds may reuse an earlier
pass's slot. Both end in `select_diverse`, so every solver contributes `top_n`
options that differ from each other. All options are scored by the same
constraints, which is what makes them comparable.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .base import (
    Note,
    Scheduler,
    SolveRequest,
    SolverResult,
    SolverRun,
    SolverUnavailableError,
    error,
    severity_of,
)

# "local+cpsat" is one name: `--solver` splits on commas only (#128).
SOLVER_NAMES = ("local", "cpsat", "local+cpsat", "alns")

# (solver name, its result or None, status, message) for each requested solver.
Outcome = tuple[str, SolverResult | None, str, str]


def parse_solver_names(values: list[str] | None) -> list[str]:
    """Flatten repeated and comma-separated `--solver` values, keeping first-seen order."""
    names: list[str] = []
    for value in values or ["local"]:
        for name in value.split(","):
            name = name.strip()
            if name not in SOLVER_NAMES:
                raise ValueError(
                    f"unknown solver {name!r} — expected one of {', '.join(SOLVER_NAMES)}"
                )
            if name not in names:
                names.append(name)
    return names


def solve_many(
    names: list[str],
    request: SolveRequest,
    get_scheduler: Callable[[str], Scheduler],
    on_start: Callable[[Scheduler], None] | None = None,
) -> SolverResult:
    """Solve with each named backend and merge. A backend that cannot start
    ("unavailable") or raises while solving ("failed") is recorded in `runs` and
    the notes; the others still go ahead. A lone solver's error propagates."""
    outcomes: list[Outcome] = []
    for name in names:
        try:
            scheduler = get_scheduler(name)
            if on_start:
                on_start(scheduler)
            outcomes.append((name, scheduler.solve(request), "ok", ""))
        except (SolverUnavailableError, ImportError) as exc:
            if len(names) == 1:
                raise
            outcomes.append((name, None, "unavailable", str(exc)))
        except Exception as exc:
            if len(names) == 1:
                raise
            outcomes.append((name, None, "failed", f"{type(exc).__name__}: {exc}"))
    return merge_results(outcomes, multi=len(names) > 1)


def merge_results(outcomes: list[Outcome], *, multi: bool = True) -> SolverResult:
    """One result from the per-solver ones, options ranked best first.

    Each option keeps its solver and its place among that solver's options;
    stats and iterations stay on the per-solver `runs`, since a "scenario" means
    something different to each backend.
    """
    merged = SolverResult(solver=" + ".join(name for name, *_ in outcomes))
    ran: list[tuple[str, SolverResult, dict[str, str]]] = []
    for name, result, status, message in outcomes:
        if result is None:
            merged.runs.append(SolverRun(name, status, message=message))
            verb = "skipped" if status == "unavailable" else "failed"
            merged.notes.append(error(f"{name}: {verb} — {message}"))
            continue
        solver = result.solver or name
        renames: dict[str, str] = {}
        for index, candidate in enumerate(result.candidates, start=1):
            candidate.solver = solver
            candidate.index = index
            if multi:
                renames[candidate.label] = f"{solver} {index}"
                candidate.label = renames[candidate.label]
        ran.append((solver, result, renames))
        merged.candidates.extend(result.candidates)
        merged.elapsed_s += result.elapsed_s
        merged.runs.append(
            SolverRun(
                solver,
                "ok",
                result.elapsed_s,
                result.iterations,
                len(result.candidates),
                search_stats=result.search_stats,
            )
        )
        if result.slot_plans and not merged.slot_plans:
            merged.slot_plans = result.slot_plans
            merged.slot_plans_solver = solver

    if multi:
        for solver, result, renames in ran:
            merged.notes.extend(_qualified(note, solver, renames) for note in result.notes)
        # Stable, so equal scores keep solver order.
        merged.candidates.sort(key=lambda c: c.score.sort_key)
        return merged

    # A lone solver's result goes through as it came, bar the per-option tags.
    return ran[0][1] if ran else merged


def _qualified(note: str, solver: str, renames: dict[str, str]) -> Note:
    """`note` naming the merged option labels and tagged with its solver,
    keeping its severity."""
    text = str(note)
    if renames:
        pattern = "|".join(re.escape(old) for old in sorted(renames, key=len, reverse=True))
        text = re.sub(rf"(?<!\w)(?:{pattern})(?!\d)", lambda m: renames[m.group(0)], text)
    if not text.startswith(f"{solver} "):
        text = f"{solver}: {text}"
    return Note(text, severity_of(note))
