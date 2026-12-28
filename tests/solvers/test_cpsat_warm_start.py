"""CP-SAT started from an annealed schedule, and the `local+cpsat` hybrid (#128)."""

from __future__ import annotations

import dataclasses
import hashlib
import json

import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request

from terminliste.solvers import HybridSettings, get_scheduler, parse_solver_names, solve_many
from terminliste.solvers.base import severity_of
from terminliste.solvers.local_search import LocalSearchScheduler
from terminliste.solvers.warm_start import start_fixtures

needs_ortools = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _annealed(iterations=600, seed=3, top_n=2):
    request = dataclasses.replace(_cpsat_request(top_n=top_n), seed=seed, iterations=iterations)
    return request, LocalSearchScheduler().solve(request).candidates


def _refine(request, starts, iterations=800, scheduler=None):
    from terminliste.solvers.cpsat import CpSatScheduler

    scheduler = scheduler or CpSatScheduler()
    result = scheduler.solve(dataclasses.replace(request, starts=starts, iterations=iterations))
    return scheduler, result


def _fingerprint(result) -> str:
    cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]
    return hashlib.md5(json.dumps(cells).encode()).hexdigest()


@needs_ortools
def test_a_hinted_solve_scores_at_least_as_well_as_its_start():
    request, starts = _annealed(top_n=1)
    scheduler, result = _refine(request, starts)

    assert result.best.score.sort_key <= starts[0].score.sort_key
    outcome = scheduler.start_outcomes[0]
    assert outcome.cpsat_points is not None


@needs_ortools
def test_every_match_of_an_annealed_option_is_hinted():
    request, starts = _annealed()
    scheduler, _ = _refine(request, starts)

    assert [(o.hinted, o.total) for o in scheduler.start_outcomes] == [(86, 86)] * len(starts)


@needs_ortools
def test_a_solve_that_found_nothing_returns_the_start(monkeypatch):
    from terminliste.solvers import cpsat

    request, starts = _annealed(top_n=1)
    monkeypatch.setattr(cpsat, "_run_pass", lambda *a, **k: cpsat._Failure.OTHER)
    scheduler, result = _refine(request, starts)

    assert [m.key for m in result.best.matches] == [m.key for m in starts[0].matches]
    assert result.best.score.sort_key == starts[0].score.sort_key
    assert scheduler.start_outcomes[0].kept == "start"
    assert any("kept as it was" in n for n in result.notes)


@needs_ortools
def test_a_cpsat_result_that_scores_worse_is_discarded(monkeypatch):
    from terminliste.solvers import cpsat

    request, annealed = _annealed(iterations=3000, top_n=1)
    good = annealed[0]
    poor = (
        LocalSearchScheduler()
        .solve(dataclasses.replace(request, seed=9, iterations=40))
        .candidates[0]
    )
    assert poor.score.sort_key > good.score.sort_key
    monkeypatch.setattr(
        cpsat,
        "_run_pass",
        lambda *a, **k: (None, [m.model_copy() for m in poor.matches], request.slot_plans),
    )
    scheduler, result = _refine(request, [good])

    assert scheduler.start_outcomes[0].kept == "start"
    assert scheduler.start_outcomes[0].cpsat_points < good.score.points
    assert result.best.score.sort_key == good.score.sort_key


def test_a_schedule_whose_rounds_are_not_slot_ordered_legs_cannot_be_read_back():
    request, starts = _annealed(top_n=1)
    start = starts[0]
    fixtures, reason = start_fixtures(start, request.competitions)
    assert fixtures is not None and not reason

    broken = dataclasses.replace(
        start, round_slots={k: v for k, v in start.round_slots.items() if k[1] != 0}
    )
    fixtures, reason = start_fixtures(broken, request.competitions)
    assert fixtures is None and "no slot" in reason


@needs_ortools
def test_the_hybrid_is_reproducible_for_a_fixed_seed_and_iteration_count():
    request = dataclasses.replace(_cpsat_request(top_n=2), seed=5, iterations=1200)

    first = get_scheduler("local+cpsat").solve(request)
    second = get_scheduler("local+cpsat").solve(request)

    assert first.candidates and _fingerprint(first) == _fingerprint(second)
    assert first.solver == "local+cpsat"
    note = next(n for n in first.notes if n.startswith("local+cpsat: annealed"))
    assert severity_of(note) == "info" and "matches were hinted" in note


@needs_ortools
def test_the_hybrid_never_returns_an_option_below_the_annealed_one():
    request = dataclasses.replace(_cpsat_request(top_n=1), seed=2, iterations=1000)
    annealed = (
        LocalSearchScheduler().solve(dataclasses.replace(request, iterations=500)).candidates[0]
    )
    hybrid = get_scheduler("local+cpsat").solve(request)

    assert hybrid.best.score.sort_key <= annealed.score.sort_key


def test_local_says_it_ignores_starting_schedules():
    request, starts = _annealed(iterations=100, top_n=1)
    result = LocalSearchScheduler().solve(dataclasses.replace(request, starts=starts))

    assert any("starts is ignored" in n for n in result.notes)


def test_the_hybrid_is_one_solver_name_that_the_comma_split_leaves_alone():
    assert parse_solver_names(["local+cpsat"]) == ["local+cpsat"]
    assert parse_solver_names(["local,local+cpsat", "cpsat"]) == ["local", "local+cpsat", "cpsat"]
    assert get_scheduler("local+cpsat").name == "local+cpsat"


def test_hybrid_settings_validate_and_override_by_name():
    assert HybridSettings().anneal_share == 0.5
    assert HybridSettings.from_overrides({"anneal_share": 0.25}).anneal_share == 0.25
    for bad in (0.0, 1.0, 1.5):
        with pytest.raises(ValueError, match="anneal_share"):
            HybridSettings(anneal_share=bad)
    with pytest.raises(ValueError, match="unknown HybridSettings"):
        HybridSettings.from_overrides({"nope": 1})


@needs_ortools
def test_the_hybrid_benchmark_script_prints_the_paired_report(capsys):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "bench_hybrid.py"
    spec = importlib.util.spec_from_file_location("bench_hybrid", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    assert (
        script.main(["--world", "small", "--seeds", "1", "--iterations", "400", "--top-n", "1"])
        == 0
    )
    out = capsys.readouterr().out

    assert "local+cpsat − local" in out and "matches hinted" in out


def _hinted_level_one(request, start):
    """Level 1 built on the start's pairings with its hint, and that problem."""
    from ortools.sat.python import cp_model

    from terminliste.model.calendar import build_calendar
    from terminliste.solvers import cpsat
    from terminliste.solvers.base import resolve_slot_plans
    from terminliste.solvers.warm_start import hints_for

    calendar = build_calendar(request.world, request.season)
    plans = resolve_slot_plans(request, calendar)
    fixtures, _ = start_fixtures(start, request.competitions)
    problem = cpsat._Problem(
        request, calendar, plans, frozenset(c.id for c in request.competitions), fixtures=fixtures
    )
    level_one = cpsat._build_level_one(cp_model, problem, [], [])
    cpsat._hint_level_one(level_one, hints_for(problem, start))
    return cp_model, cpsat, problem, level_one


@needs_ortools
def test_level_one_starts_from_the_hint_and_never_returns_worse_than_it():
    request, starts = _annealed(top_n=1)
    cp_model, cpsat, problem, level_one = _hinted_level_one(request, starts[0])
    held = cp_model.CpSolver()
    held.parameters.num_search_workers = 1
    held.parameters.fix_variables_to_their_hinted_value = True
    assert held.Solve(level_one.model) == cp_model.OPTIMAL

    assert cpsat._complete_hint(cp_model, problem, level_one.model, 1)
    assert len(level_one.model.Proto().solution_hint.vars) == len(level_one.model.Proto().variables)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_deterministic_time = 1.0
    assert solver.Solve(level_one.model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)

    assert solver.ObjectiveValue() >= held.ObjectiveValue() - 1e-6


@needs_ortools
def test_with_next_to_no_time_the_hinted_solve_returns_the_start(monkeypatch):
    from terminliste.solvers import cpsat

    request, starts = _annealed(top_n=1)
    solve = cpsat._Meter.solve

    def hurried(self, solver, model):
        if not solver.parameters.fix_variables_to_their_hinted_value:
            solver.parameters.max_deterministic_time = 0.05
        return solve(self, solver, model)

    monkeypatch.setattr(cpsat._Meter, "solve", hurried)
    scheduler, result = _refine(request, starts)

    assert result.best.assignment() == starts[0].assignment()
    assert result.best.score.sort_key == starts[0].score.sort_key
    assert scheduler.start_outcomes[0].cpsat_points in (None, pytest.approx(starts[0].score.points))


@needs_ortools
def test_the_hybrid_refuses_a_replan():
    request = dataclasses.replace(_cpsat_request(), seed=1, iterations=400, replan=object())

    with pytest.raises(ValueError, match="cannot revise"):
        get_scheduler("local+cpsat").solve(request)


@needs_ortools
def test_the_hybrid_keeps_the_severity_of_the_notes_it_prefixes():
    request = dataclasses.replace(_cpsat_request(top_n=1), seed=7, iterations=600)
    result = get_scheduler("local+cpsat").solve(request)

    polish = [n for n in result.notes if "polish phase" in n]
    assert polish and all(severity_of(n) == "info" and n.startswith("local: ") for n in polish)
    assert all(
        severity_of(n) == "info" for n in result.notes if n.startswith("cpsat deterministic mode")
    )


def test_hybrid_settings_reach_the_phases_and_the_grid_rig_knows_them():
    from terminliste.solvers import grid

    assert HybridSettings.from_overrides({"restarts": 2}).restarts == 2
    with pytest.raises(ValueError, match="restarts"):
        HybridSettings(restarts=0)
    assert grid.resolve("local+cpsat", {"anneal_share": 0.3}) == {
        "anneal_share": 0.3,
        "restarts": None,
    }


@needs_ortools
def test_the_grid_script_runs_the_hybrid(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        [
            sys.executable,
            str(root / "scripts" / "grid_search.py"),
            "--solver",
            "local+cpsat",
            "--world",
            "small",
            "--seeds",
            "1",
            "--iterations",
            "400",
            "--param",
            "anneal_share=0.3",
            "--jobs",
            "1",
            "--out",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        cwd=root,
        timeout=600,
    )
    assert done.returncode == 0, done.stderr
    assert "anneal_share" in done.stdout


@needs_ortools
def test_a_hint_that_cannot_be_completed_is_counted_noted_and_never_worse(monkeypatch):
    from terminliste.solvers import cpsat

    request, starts = _annealed(top_n=1)
    monkeypatch.setattr(cpsat, "_complete_hint", lambda *a, **k: False)
    scheduler, result = _refine(request, starts, iterations=400)

    outcome = scheduler.start_outcomes[0]
    assert outcome.solves >= 1 and outcome.fallbacks == outcome.solves
    assert any("could not be completed" in n and severity_of(n) == "info" for n in result.notes)
    assert result.best.score.sort_key <= starts[0].score.sort_key


@needs_ortools
def test_a_completed_hint_reports_no_fallback():
    request, starts = _annealed(top_n=1)
    scheduler, result = _refine(request, starts, iterations=400)

    assert scheduler.start_outcomes[0].solves >= 2 and scheduler.start_outcomes[0].fallbacks == 0
    assert not any("could not be completed" in n for n in result.notes)


@needs_ortools
def test_start_notes_name_the_annealed_option_not_a_kept_one(monkeypatch):
    from terminliste.solvers import cpsat

    monkeypatch.setattr(cpsat, "_run_pass", lambda *a, **k: cpsat._Failure.OTHER)
    request = dataclasses.replace(_cpsat_request(top_n=3), seed=3, iterations=600)
    result = solve_many(
        ["local+cpsat", "local"], request, get_scheduler, keep={"local+cpsat": 1, "local": 1}
    )

    kept = [str(n) for n in result.notes if "kept as it was" in n]
    assert kept == [
        f"local+cpsat: cpsat: annealed option {i}: kept as it was, CP-SAT found no schedule"
        for i in (1, 2, 3)
    ]
