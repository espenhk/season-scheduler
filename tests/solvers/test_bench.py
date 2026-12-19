"""The solver benchmark harness (#97)."""

from __future__ import annotations

import csv
import io
import subprocess
import sys
from pathlib import Path

import pytest

from terminliste.solvers import get_scheduler
from terminliste.solvers.base import SolverUnavailableError
from terminliste.solvers.bench import (
    CellRecord,
    records_to_csv,
    run_cell,
    small_request,
    summarize,
    summary_to_markdown,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def request_():
    return small_request()


def test_a_cell_measures_a_local_run(request_):
    record = run_cell(request_, "local", world="small", seed=3, iterations=600)
    assert record.status == "ok"
    assert (record.world, record.solver, record.seed) == ("small", "local", 3)
    assert (record.budget_kind, record.budget) == ("iterations", 600.0)
    assert record.options >= 2
    assert record.best_points is not None and record.mean_points <= record.best_points
    assert record.feasible == (record.best_hard == 0)
    assert 0 < record.divergence_mean <= 1 and record.divergence_min <= record.divergence_mean
    assert record.iterations > 0 and record.elapsed_s > 0


def test_fixed_iterations_give_the_same_scores_on_every_run(request_):
    a = run_cell(request_, "local", seed=2, iterations=500)
    b = run_cell(request_, "local", seed=2, iterations=500)
    assert (a.best_points, a.mean_points, a.divergence_mean) == (
        b.best_points,
        b.mean_points,
        b.divergence_mean,
    )


def test_wall_clock_budget_is_recorded_as_seconds(request_):
    record = run_cell(request_, "local", seed=1, time_budget_s=1.0)
    assert (record.budget_kind, record.budget) == ("seconds", 1.0)
    assert record.status == "ok"


def test_a_cell_needs_a_budget(request_):
    with pytest.raises(ValueError):
        run_cell(request_, "local")


def test_time_to_first_feasible_is_reported_for_local_search(request_):
    record = run_cell(request_, "local", seed=1, iterations=800)
    assert record.feasible
    assert 0 <= record.first_feasible_s <= record.elapsed_s


def test_a_prebuilt_scheduler_and_a_factory_both_plug_in(request_):
    built = []

    class Tuned:
        name = "tuned"

        def solve(self, request):
            built.append(request.seed)
            return get_scheduler("local").solve(request)

    by_instance = run_cell(request_, "tuned", seed=4, iterations=300, scheduler=Tuned())
    by_factory = run_cell(
        request_, "tuned", seed=5, iterations=300, scheduler_factory=lambda name: Tuned()
    )
    assert (by_instance.status, by_factory.status) == ("ok", "ok")
    assert built == [4, 5]


def test_missing_backend_and_crash_are_records_not_exceptions(request_):
    class Missing:
        name = "m"

        def solve(self, request):
            raise SolverUnavailableError("no OR-Tools")

    class Broken:
        name = "b"

        def solve(self, request):
            raise RuntimeError("boom")

    missing = run_cell(request_, "m", iterations=1, scheduler=Missing())
    broken = run_cell(request_, "b", iterations=1, scheduler=Broken())
    assert (missing.status, missing.message) == ("unavailable", "no OR-Tools")
    assert broken.status == "failed" and "boom" in broken.message
    rows = summarize([missing])
    assert rows[0].ok == 0 and rows[0].feasible_rate is None and "no OR-Tools" in rows[0].note


def _record(**kw):
    base = dict(world="w", solver="s", seed=1, budget_kind="iterations", budget=100.0)
    return CellRecord(**{**base, **kw})


def test_summary_groups_by_world_solver_and_budget():
    records = [
        _record(
            seed=1,
            best_points=80.0,
            mean_points=70.0,
            feasible=True,
            first_feasible_s=2.0,
            iterations=100,
            elapsed_s=1.0,
        ),
        _record(
            seed=2,
            best_points=90.0,
            mean_points=80.0,
            feasible=True,
            first_feasible_s=4.0,
            iterations=100,
            elapsed_s=3.0,
        ),
        _record(seed=3, best_points=10.0, mean_points=10.0, feasible=False, elapsed_s=0.0),
        _record(solver="t", best_points=50.0, mean_points=50.0, feasible=True),
        _record(budget=200.0, best_points=95.0, mean_points=90.0, feasible=True),
    ]
    rows = summarize(records)
    assert [(r.solver, r.budget) for r in rows] == [("s", 100.0), ("t", 100.0), ("s", 200.0)]
    first = rows[0]
    assert (first.cells, first.ok) == (3, 3)
    assert first.feasible_rate == pytest.approx(2 / 3)
    assert (first.best_points_min, first.best_points_max) == (10.0, 90.0)
    assert first.best_points_mean == pytest.approx(60.0)
    assert (first.first_feasible_median_s, first.first_feasible_cells) == (3.0, 2)
    assert first.elapsed_mean_s == pytest.approx(1.33, abs=0.01)


def test_csv_and_markdown_render_every_record():
    records = [
        _record(best_points=80.0, feasible=True),
        _record(seed=2, status="failed", message="x"),
    ]
    rows = list(csv.DictReader(io.StringIO(records_to_csv(records))))
    assert [r["seed"] for r in rows] == ["1", "2"]
    assert rows[0]["best_points"] == "80.0" and rows[1]["best_points"] == ""
    table = summary_to_markdown(summarize(records))
    assert table.splitlines()[0].startswith("| World")
    assert "| w | s | 100 iter | 1/2 |" in table


def test_script_smoke_run_on_the_small_world(tmp_path):
    out = tmp_path / "bench"
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "bench_solvers.py"),
            "--world",
            "small",
            "--solver",
            "local",
            "--seeds",
            "1,2",
            "--iterations",
            "400",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    assert "| small | local | 400 iter | 2/2 |" in done.stdout
    cells = list(csv.DictReader(io.StringIO((out / "cells.csv").read_text())))
    summary = (out / "summary.md").read_text()
    assert len(cells) == 2
    assert summary.startswith("| World")


def test_a_non_local_solver_runs_once_per_seed_across_iteration_budgets(monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bench_solvers", ROOT / "scripts" / "bench_solvers.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    class Stub:
        name = "stub"

        def solve(self, request):
            return get_scheduler("local").solve(request)

    def factory(name):
        return Stub() if name == "stub" else get_scheduler(name)

    monkeypatch.setattr(script, "parse_solver_names", lambda values: ["local", "stub"])
    args = script.parse_args(["--seeds", "1,2", "--iterations", "100,200", "--cpsat-seconds", "1"])
    records = script.run(args, scheduler_factory=factory)

    assert sorted((r.seed, r.budget) for r in records if r.solver == "local") == [
        (1, 100.0),
        (1, 200.0),
        (2, 100.0),
        (2, 200.0),
    ]
    assert [(r.seed, r.budget_kind, r.budget) for r in records if r.solver == "stub"] == [
        (1, "seconds", 1.0),
        (2, "seconds", 1.0),
    ]


def test_every_solver_gets_the_iteration_budget_unless_cpsat_seconds_is_given(monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bench_solvers", ROOT / "scripts" / "bench_solvers.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    class Stub:
        name = "stub"

        def solve(self, request):
            return get_scheduler("local").solve(request)

    monkeypatch.setattr(script, "parse_solver_names", lambda values: ["stub"])
    args = script.parse_args(["--seeds", "1", "--iterations", "100,200"])
    records = script.run(args, scheduler_factory=lambda name: Stub())

    assert [(r.budget_kind, r.budget) for r in records] == [
        ("iterations", 100.0),
        ("iterations", 200.0),
    ]
