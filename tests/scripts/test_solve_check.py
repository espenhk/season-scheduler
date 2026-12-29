"""scripts/solve_check.py: fails when a solver finds no feasible schedule (#266)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("solve_check", REPO / "scripts" / "solve_check.py")
solve_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(solve_check)


def _solver(*options: tuple[str, int]):
    """A fake solve returning one option per (solver, hard violations)."""
    data = {"options": [{"solver": s, "hard_violations": v} for s, v in options]}
    return lambda season, solvers, pacing, out: data


def test_feasible_schedules_pass():
    assert solve_check.check(["2027"], ["local"], [], _solver(("local", 0), ("local", 2)))


def test_an_infeasible_result_fails(capsys):
    assert not solve_check.check(["2027"], ["local"], [], _solver(("local", 3), ("local", 4)))
    assert "breaks 3 hard rule(s)" in capsys.readouterr().err


def test_a_solver_without_a_schedule_fails_even_when_another_is_feasible(capsys):
    assert not solve_check.check(["2027"], ["local", "alns"], [], _solver(("local", 0)))
    assert "alns: returned no schedule" in capsys.readouterr().err


def test_a_solve_that_wrote_nothing_fails():
    assert not solve_check.check(["2027"], ["local"], [], lambda *a: None)


def test_one_bad_season_fails_the_run_after_checking_all(monkeypatch):
    seen = []

    def check(seasons, solvers, pacing):
        seen.append((seasons, solvers, pacing))
        return False

    for name in ("SEASON", "SOLVERS", "ITERATIONS", "TIME_BUDGET_MINUTES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(solve_check, "check", check)
    assert solve_check.main([]) == 1
    assert seen == [(["2026", "2027"], ["local"], ["--iterations", "150000"])]


@pytest.mark.parametrize(
    ("env", "season", "solver", "iterations"),
    [
        ({"SEASON": "", "SOLVERS": "", "ITERATIONS": ""}, None, "local", 150_000),
        ({"SEASON": "2027", "SOLVERS": "local,alns", "ITERATIONS": "0"}, "2027", "local,alns", 0),
    ],
)
def test_the_workflow_inputs_come_from_the_environment(env, season, solver, iterations):
    args = solve_check.arguments([], env)
    assert (args.season, args.solver, args.iterations) == (season, solver, iterations)
