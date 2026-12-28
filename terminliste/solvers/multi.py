"""Run several solvers on one request and merge their options (#81).

Each backend gets its own diversity: local search restarts from different
seeds, CP-SAT re-solves with a hard cap on how many rounds may reuse an earlier
pass's slot. Both end in `select_diverse`, so every solver contributes `top_n`
options that differ from each other. All options are scored by the same
constraints, which is what makes them comparable. `keep` limits how many of each
solver's options are kept, without narrowing its search (#230).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace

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

# Options kept per solver without `--top-n`: one solver's run, and each solver's in a
# comparison, which would otherwise grow unreadable (#230).
DEFAULT_TOP_N = SolveRequest.top_n
DEFAULT_TOP_N_EACH = 1

# A note about two options, capturing the later one's number.
_PAIR = re.compile(r"\boptions \d+ and (\d+)\b")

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


def parse_top_n(value: str | None, names: list[str]) -> dict[str, int]:
    """How many options to keep for each of `names`, from a number for all of them or a
    `solver=count` list; unnamed solvers keep the default (#230)."""
    default = DEFAULT_TOP_N if len(names) == 1 else DEFAULT_TOP_N_EACH
    counts = dict.fromkeys(names, default)
    if value is None:
        return counts
    if "=" not in value:
        return dict.fromkeys(names, _count(value))
    named: set[str] = set()
    for part in value.split(","):
        name, separator, count = (piece.strip() for piece in part.partition("="))
        if not separator:
            raise ValueError(f"--top-n {value!r}: {part.strip()!r} is not solver=count")
        if name not in counts:
            raise ValueError(
                f"--top-n names {name!r}, which is not being run — expected one of {', '.join(names)}"
            )
        if name in named:
            raise ValueError(f"--top-n names {name!r} twice")
        named.add(name)
        counts[name] = _count(count)
    return counts


def _count(text: str) -> int:
    try:
        number = int(text)
    except ValueError:
        number = 0
    if number < 1:
        raise ValueError(
            f"--top-n counts must be whole numbers of at least 1, got {text!r}; "
            "give one number, or solver=count pairs such as local=3,cpsat=1"
        )
    return number


def solve_many(
    names: list[str],
    request: SolveRequest,
    get_scheduler: Callable[[str], Scheduler],
    on_start: Callable[[Scheduler], None] | None = None,
    keep: dict[str, int] | None = None,
) -> SolverResult:
    """Solve with each named backend and merge. A backend that cannot start
    ("unavailable") or raises while solving ("failed") is recorded in `runs` and
    the notes; the others still go ahead. A lone solver's error propagates.

    `keep` is `parse_top_n`'s count per solver; without it `request.top_n` stands."""
    outcomes: list[Outcome] = []
    for name in names:
        try:
            scheduler = get_scheduler(name)
            if on_start:
                on_start(scheduler)
            if keep is None:
                result = scheduler.solve(request)
            else:
                # Searching for fewer would change the search, not just what is shown.
                asked = replace(request, top_n=max(keep[name], DEFAULT_TOP_N))
                result = _keep_best(scheduler.solve(asked), keep[name])
            outcomes.append((name, result, "ok", ""))
        except (SolverUnavailableError, ImportError) as exc:
            if len(names) == 1:
                raise
            outcomes.append((name, None, "unavailable", str(exc)))
        except Exception as exc:
            if len(names) == 1:
                raise
            outcomes.append((name, None, "failed", f"{type(exc).__name__}: {exc}"))
    merged = merge_results(outcomes, multi=len(names) > 1)
    if keep is not None:
        if merged.runs:
            for name, run in zip(names, merged.runs, strict=True):
                run.top_n = keep[name]
        elif keep[names[0]] != DEFAULT_TOP_N:
            merged.top_n = keep[names[0]]
    return merged


def _keep_best(result: SolverResult, count: int) -> SolverResult:
    """`result` with only its first `count` options, and without the notes on the others,
    including a warning about a pair of options (alns) unless both are kept."""
    dropped = tuple(f"{c.label}:" for c in result.candidates[count:])
    if dropped:
        result.candidates = result.candidates[:count]
        result.notes = [
            n
            for n in result.notes
            if not str(n).startswith(dropped)
            and all(int(second) <= count for second in _PAIR.findall(str(n)))
        ]
    return result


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
                # A lone option needs no number.
                alone = len(result.candidates) == 1
                renames[candidate.label] = solver if alone else f"{solver} {index}"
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
        merged.slot_plans = merged.slot_plans or result.slot_plans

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
    if not text.startswith((f"{solver} ", f"{solver}:")):
        text = f"{solver}: {text}"
    return Note(text, severity_of(note))
