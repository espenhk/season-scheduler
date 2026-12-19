"""CP-SAT's deterministic mode, and what each backend says about options it ignores (#91)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request, _get_scheduler

from terminliste.solvers import get_scheduler
from terminliste.solvers.base import ProgressUpdate, SearchStats, severity_of

REPO = Path(__file__).resolve().parents[2]
# Small enough to finish in seconds, large enough for two passes to run.
ITERATIONS = 800

needs_ortools = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _request(**changes):
    return dataclasses.replace(_cpsat_request(top_n=2), seed=7, iterations=ITERATIONS, **changes)


def _fingerprint(result) -> str:
    cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]
    return hashlib.md5(json.dumps(cells).encode()).hexdigest()


@needs_ortools
def test_two_deterministic_runs_with_one_seed_give_identical_schedules():
    first = _get_scheduler("cpsat").solve(_request())
    second = _get_scheduler("cpsat").solve(_request())

    assert first.candidates and len(first.candidates) == len(second.candidates)
    assert _fingerprint(first) == _fingerprint(second)
    assert first.iterations == second.iterations > 0


@needs_ortools
def test_the_deterministic_flag_without_iterations_is_reproducible_too():
    scheduler = get_scheduler("cpsat", {"deterministic": True})
    request = dataclasses.replace(_request(), iterations=None, time_budget_s=4.0)

    assert _fingerprint(scheduler.solve(request)) == _fingerprint(scheduler.solve(request))


@needs_ortools
def test_iterations_set_the_budget_in_deterministic_seconds():
    from terminliste.solvers.cpsat import _Meter
    from terminliste.solvers.settings import CpSatSettings

    meter = _Meter(_request(), CpSatSettings())

    assert meter.deterministic
    assert meter.budget_s == ITERATIONS * CpSatSettings().deterministic_seconds_per_iteration
    assert not _Meter(
        dataclasses.replace(_request(), iterations=None), CpSatSettings()
    ).deterministic


@needs_ortools
def test_deterministic_runs_agree_across_hash_seeds():
    script = (
        "import dataclasses, hashlib, json, sys\n"
        f"sys.path[:0] = [{str(REPO / 'tests' / 'solvers')!r}, {str(REPO / 'tests')!r}, {str(REPO)!r}]\n"
        "from test_solver_contract import _cpsat_request, _get_scheduler\n"
        f"request = dataclasses.replace(_cpsat_request(top_n=2), seed=7, iterations={ITERATIONS})\n"
        "result = _get_scheduler('cpsat').solve(request)\n"
        "cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]\n"
        "print(hashlib.md5(json.dumps(cells).encode()).hexdigest())\n"
    )
    prints = set()
    for hash_seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        done = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        prints.add(done.stdout.strip().splitlines()[-1])

    assert len(prints) == 1


@needs_ortools
def test_cpsat_reports_progress_and_an_iteration_figure():
    updates: list[ProgressUpdate] = []
    result = _get_scheduler("cpsat").solve(_request(progress=updates.append))

    assert result.iterations > 0
    assert len(updates) >= 2 * len(result.candidates)
    assert updates[-1].iterations == result.iterations
    assert all(u.total_restarts == 2 for u in updates)
    assert any(u.stats.feasible for u in updates)


@needs_ortools
def test_cpsat_has_no_difficulty_read_out():
    result = _get_scheduler("cpsat").solve(_request())

    assert not result.search_stats.samples_scenarios
    assert result.search_stats.investigated and result.search_stats.difficulty == "unknown"


def test_summed_stats_stay_unsampled_when_any_part_is():
    total = SearchStats(investigated=3, feasible=3)
    total += SearchStats(investigated=1, feasible=1, samples_scenarios=False)

    assert total.difficulty == "unknown" and total.copy().samples_scenarios is False
    assert SearchStats(investigated=4, feasible=4).difficulty == "easy"


def test_the_report_view_relabels_unsampled_stats():
    from terminliste.report.render import _search_stats_view

    view = _search_stats_view(SearchStats(investigated=2, feasible=2, samples_scenarios=False))

    assert view["sampled"] is False and view["difficulty"] == "unknown"
    assert view["unit"] == "solved pass"


def test_local_search_says_it_ignores_relax_min_rest():
    request = dataclasses.replace(_cpsat_request(), seed=7, iterations=300, relax_min_rest=True)
    result = _get_scheduler("local").solve(request)
    quiet = _get_scheduler("local").solve(dataclasses.replace(request, relax_min_rest=False))

    noted = [n for n in result.notes if "relax_min_rest" in n]
    assert len(noted) == 1 and severity_of(noted[0]) == "warning"
    assert not [n for n in quiet.notes if "relax_min_rest" in n]


@needs_ortools
@pytest.mark.parametrize("iterations", [1, 200])
def test_iterations_under_the_minimum_still_search_and_say_so(iterations):
    result = _get_scheduler("cpsat").solve(
        dataclasses.replace(_request(), top_n=1, iterations=iterations)
    )

    assert result.candidates
    assert any("least CP-SAT can search" in n and severity_of(n) == "warning" for n in result.notes)


@needs_ortools
def test_the_minimum_is_one_pass_floor_and_larger_budgets_are_unchanged():
    from terminliste.solvers.cpsat import _Meter
    from terminliste.solvers.settings import CpSatSettings

    settings = CpSatSettings()
    at = _Meter(dataclasses.replace(_request(), iterations=400), settings)
    above = _Meter(dataclasses.replace(_request(), iterations=401), settings)

    assert at.minimum_iterations == 400
    assert at.budget_s == settings.min_pass_budget_s and not at.clamped
    assert above.budget_s > at.budget_s and not above.clamped
    assert _Meter(dataclasses.replace(_request(), iterations=399), settings).clamped


@needs_ortools
def test_the_short_budget_note_counts_deterministic_seconds():
    request = dataclasses.replace(_request(), top_n=3, iterations=400)
    result = _get_scheduler("cpsat").solve(request)

    short = [n for n in result.notes if "options attempted" in n]
    assert short and "deterministic-second budget" in short[0] and "time budget" not in short[0]


def _cli(*args):
    return subprocess.run(
        [sys.executable, str(REPO / "cli.py"), "generate", *args],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=120,
    )


def test_deterministic_with_an_annealing_solver_and_no_iterations_is_refused():
    for solver in ("local", "alns", "local,cpsat"):
        done = _cli("--solver", solver, "--deterministic")
        assert done.returncode == 1 and "--iterations" in done.stderr
