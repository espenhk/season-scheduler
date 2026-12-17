"""The grid-search rig (#125)."""

from __future__ import annotations

import csv
import io
import subprocess
import sys
from pathlib import Path

import pytest

from terminliste.solvers import CpSatSettings, LocalSearchSettings
from terminliste.solvers import grid as g
from terminliste.solvers.bench import (
    CellRecord,
    records_from_csv,
    records_to_csv,
    settings_key,
    small_request,
    summarize,
)

ROOT = Path(__file__).resolve().parents[2]
PARAMS = {"restarts": [1, 2], "start_temperature": [0.3, 0.6]}


def _tasks(cells, seeds=(1, 2), iterations=300):
    return g.make_tasks(["small"], "local", cells, list(seeds), "iterations", iterations)


def _scores(records):
    return sorted((r.settings, r.seed, r.best_points, r.mean_points) for r in records)


def test_a_grid_expands_to_its_cells_with_the_defaults_first():
    cells = g.expand_grid("local", PARAMS)
    assert cells[0] == g.resolve("local", {})
    assert len(cells) == 5
    assert g.resolve("local", {"restarts": 1, "start_temperature": 0.3}) in cells


def test_a_value_equal_to_the_default_merges_into_the_default_cell():
    cells = g.expand_grid("local", {"restarts": [LocalSearchSettings().restarts]})
    assert cells == [g.resolve("local", {})]


def test_unknown_names_and_invalid_values_fail_before_any_run():
    with pytest.raises(ValueError, match="unknown LocalSearchSettings"):
        g.expand_grid("local", {"restart": [1]})
    with pytest.raises(ValueError, match="sum"):
        g.expand_grid("local", {"operator_base_weights": [[0.9] * len(LocalSearchSettings().operator_base_weights)]})
    with pytest.raises(ValueError, match="unknown solver"):
        g.expand_grid("nope", {})


def test_param_flags_parse_numbers_and_bracketed_lists():
    assert g.parse_param("restarts=2,4,8") == ("restarts", [2, 4, 8])
    name, values = g.parse_param("operator_base_weights=[0.5,0.5],[0.4,0.6]")
    assert values == [[0.5, 0.5], [0.4, 0.6]]
    with pytest.raises(ValueError):
        g.parse_param("restarts")


def test_random_sampling_keeps_the_defaults_and_is_seeded():
    cells = g.expand_grid("local", {"restarts": [1, 2, 3, 5, 6, 7]})
    a = g.sample_cells(cells, 2, seed=5)
    assert a[0] == cells[0] and len(a) == 3
    assert a == g.sample_cells(cells, 2, seed=5)
    assert len(g.sample_cells(cells, 99)) == len(cells)


def test_resume_skips_finished_cells(tmp_path):
    path = tmp_path / "cells.csv"
    cells = g.expand_grid("local", {"restarts": [1]})
    first = g.run_grid(_tasks(cells), path, jobs=1)
    assert len(first) == 4
    ran = []
    again = g.run_grid(_tasks(cells), path, jobs=1, on_record=ran.append)
    assert ran == [] and len(again) == 4
    wider = g.run_grid(_tasks(g.expand_grid("local", {"restarts": [1, 2]})), path, jobs=1, on_record=ran.append)
    assert len(ran) == 2 and len(wider) == 6
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    assert len(rows) == 6


def test_a_failed_cell_is_run_again_and_the_summary_keeps_the_latest(tmp_path):
    path = tmp_path / "cells.csv"
    failed = CellRecord(world="small", solver="local", seed=1, budget_kind="iterations", budget=300.0,
                        status="failed", message="boom", settings=settings_key(g.resolve("local", {})))
    path.write_text(records_to_csv([failed]))
    ran = []
    records = g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert len(ran) == 1
    rows = g.grid_rows(records)[("small", "local", "iterations", 300.0)]
    assert rows[0].summary.ok == 1


def test_jobs_one_and_two_give_the_same_numbers(tmp_path):
    cells = g.expand_grid("local", PARAMS)
    one = g.run_grid(_tasks(cells), tmp_path / "one.csv", jobs=1)
    two = g.run_grid(_tasks(cells), tmp_path / "two.csv", jobs=2)
    assert len(one) == len(two) == 10
    assert _scores(one) == _scores(two)


def _spy_get_scheduler(monkeypatch):
    seen = []
    real = g.get_scheduler

    def spy(name, overrides=None):
        seen.append(overrides)
        return real(name, overrides)

    monkeypatch.setattr(g, "get_scheduler", spy)
    return seen


def test_each_cells_solver_is_held_to_one_worker(monkeypatch):
    seen = _spy_get_scheduler(monkeypatch)
    g._REQUESTS["small"] = small_request()
    task = _tasks([g.resolve("local", {"restarts": 2})], seeds=(1,), iterations=50)[0]
    assert g._run_task(task).status == "ok"
    assert seen[0]["workers"] == 1 and seen[0]["restarts"] == 2
    # The built settings really carry it.
    assert LocalSearchSettings.from_overrides(seen[0]).workers == 1


def test_sweeping_workers_is_not_overridden_and_one_worker_is_the_default_cell():
    cells = g.expand_grid("local", {"workers": [1, 2, 4]})
    assert [c.get("workers") for c in cells] == [None, 2, 4]
    default = LocalSearchSettings().workers
    # A value equal to the settings object's own default is a different cell from the rig's one-worker default.
    cells = g.expand_grid("cpsat", {"workers": [1, 2, CpSatSettings().workers]})
    assert len(cells) == (3 if CpSatSettings().workers > 2 else 2)
    assert default is None or isinstance(default, int)


def test_equal_settings_are_one_cell_however_they_are_written():
    assert len(g.expand_grid("local", {"start_temperature": [1, 1.0, "1", "1.0"]})) == 2
    assert len(g.expand_grid("local", {"restarts": [2, 2.0, "2"]})) == 2


def test_values_are_coerced_and_checked_against_the_field_types():
    assert g.resolve("local", {"start_temperature": "1e-2"})["start_temperature"] == 0.01
    for bad in ({"restarts": 2.5}, {"restarts": 0}, {"restarts": -1}, {"start_temperature": "hot"},
                {"start_temperature": 0}, {"start_temperature": -0.1}, {"polish_fraction": 1.5},
                {"restarts": True}, {"operator_base_weights": "0.5,0.5"}):
        with pytest.raises(ValueError, match="LocalSearchSettings"):
            g.expand_grid("local", {next(iter(bad)): [next(iter(bad.values()))]})
    with pytest.raises(ValueError, match="non-empty list"):
        g.expand_grid("local", {"restarts": 2})


def test_a_row_is_reused_only_for_the_exact_settings_it_ran_with(tmp_path):
    path = tmp_path / "cells.csv"
    old = CellRecord(world="small", solver="local", seed=1, budget_kind="iterations", budget=300.0,
                     best_points=50.0, settings="{}")  # "defaults" as of some other version
    path.write_text(records_to_csv([old]))
    ran = []
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert len(ran) == 1
    ran.clear()
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert ran == []


def test_rows_made_under_another_hash_seed_are_refused(tmp_path, monkeypatch):
    path = tmp_path / "cells.csv"
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1)
    monkeypatch.setenv("PYTHONHASHSEED", "5")
    with pytest.raises(ValueError, match="PYTHONHASHSEED '0'"):
        g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1)
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    ran = []
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert ran == []


def test_an_interrupted_last_row_is_cut_off_and_rerun(tmp_path, capsys):
    path = tmp_path / "cells.csv"
    cells = g.expand_grid("local", {"restarts": [1]})
    g.run_grid(_tasks(cells, seeds=(1,)), path, jobs=1)
    text = path.read_text()
    path.write_text(text[: text.rindex("\n", 0, len(text) - 1) + 40])  # cut inside the last row
    ran = []
    records = g.run_grid(_tasks(cells, seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert len(ran) == 1 and len(records) == 2
    assert "dropped 1 incomplete row" in capsys.readouterr().err
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    assert len(rows) == 2 and all(r["settings"].startswith("{") for r in rows)
    assert g.grid_to_markdown(records)


def test_an_unavailable_backend_is_a_record_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "terminliste.solvers.cpsat", None)
    g._REQUESTS["small"] = small_request()
    task = g.make_tasks(["small"], "cpsat", [g.resolve("cpsat", {})], [1], "seconds", 1)[0]
    records = g.run_grid([task], tmp_path / "c.csv", jobs=1)
    assert [r.status for r in records] == ["unavailable"]
    table = g.grid_to_markdown(records)
    assert "did not finish" in table and "cpsat" in table.split("did not finish")[1]


def test_records_round_trip_through_csv():
    record = CellRecord(world="w", solver="local", seed=2, budget_kind="iterations", budget=10.0,
                        best_points=80.5, feasible=True, options=3, settings=settings_key({"restarts": 2}),
                        hashseed="0")
    bare = CellRecord(world="w", solver="local", seed=3, budget_kind="seconds", budget=1.0, status="failed")
    back = records_from_csv(records_to_csv([record, bare]))
    assert back == [record, bare]


def test_the_hash_seed_is_recorded_when_set(monkeypatch):
    from terminliste.solvers.bench import run_cell, small_request

    monkeypatch.setenv("PYTHONHASHSEED", "7")
    assert run_cell(small_request(), "local", seed=1, iterations=50).hashseed == "7"


def _row(mean, sd, n=3, feasible=1.0):
    pts = [mean - sd, mean, mean + sd][:n]
    recs = [CellRecord(world="w", solver="s", seed=i, budget_kind="iterations", budget=1.0,
                       best_points=p, feasible=feasible >= 1) for i, p in enumerate(pts)]
    return summarize(recs)[0]


def test_a_cell_inside_the_seed_spread_is_not_a_win():
    default = _row(80.0, 2.0)
    assert g.judge(_row(81.0, 2.0), default)[2] == "within noise"
    assert g.judge(_row(90.0, 0.5), default)[2] == "better"
    assert g.judge(_row(70.0, 0.5), default)[2] == "worse"
    assert g.judge(_row(90.0, 0.5, n=1), default)[2] == "too few seeds"
    assert g.judge(_row(90.0, 0.5, feasible=0.0), default)[2] == "less often feasible"


def test_paired_differences_are_taken_seed_by_seed():
    def runs(points):
        return [CellRecord(world="small", solver="local", seed=i, budget_kind="iterations", budget=1, best_points=p)
                for i, p in points.items()]

    default = runs({1: 80.0, 2: 90.0, 3: 70.0})
    mean, se, ahead, n = g.paired_difference(runs({1: 81.0, 2: 91.0, 3: 71.0, 4: 5.0}), default)
    assert (mean, se, ahead, n) == (1.0, 0.0, 3, 3)  # seed 4 has no partner; a constant gain has no spread
    mean, se, ahead, n = g.paired_difference(runs({1: 82.0, 2: 89.0}), default)
    assert (mean, ahead, n) == (0.5, 1, 2) and se == pytest.approx(1.5)
    assert g.paired_difference(runs({9: 1.0}), default) is None


def test_the_table_ranks_by_mean_and_marks_the_default(tmp_path):
    cells = g.expand_grid("local", {"restarts": [1]})
    records = g.run_grid(_tasks(cells), tmp_path / "c.csv", jobs=1)
    table = g.grid_to_markdown(records)
    assert "### small / local / 300 iter (2 seeds per cell)" in table
    assert "defaults **(default)**" in table and "restarts=1" in table
    assert "Beats the default:" in table
    assert "Paired Δ" in table


def test_the_script_runs_a_grid_resumes_and_reports(tmp_path):
    cmd = [
        sys.executable, str(ROOT / "scripts" / "grid_search.py"), "--world", "small", "--iterations", "200",
        "--seeds", "1,2", "--param", "restarts=1,2", "--param", "start_temperature=0.3,0.6",
        "--jobs", "2", "--out", str(tmp_path),
    ]
    first = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=300)
    assert first.returncode == 0, first.stderr
    assert "1 grid(s), 10 runs" in first.stderr
    assert "defaults **(default)**" in first.stdout
    assert (tmp_path / "summary.md").read_text().startswith("### small / local")
    second = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=300)
    assert second.returncode == 0 and "seed" not in second.stderr.split("runs", 1)[1]
    assert len(list(csv.DictReader(io.StringIO((tmp_path / "cells.csv").read_text())))) == 10


def test_the_script_rejects_a_bad_param_with_a_message(tmp_path):
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "grid_search.py"), "--param", "bogus=1,2", "--out", str(tmp_path)],
        capture_output=True, text=True, cwd=ROOT, timeout=60,
    )
    assert done.returncode == 1 and "unknown LocalSearchSettings" in done.stderr


@pytest.mark.parametrize("spec", sorted((ROOT / "docs" / "grids").glob("*.yml")), ids=lambda p: p.name)
def test_the_committed_grid_specs_are_valid_for_the_current_settings(spec):
    loaded = g.load_spec(spec)
    assert len(g.expand_grid(loaded["solver"], loaded["params"])) >= 2


def test_several_specs_with_per_world_runs_write_one_combined_summary(tmp_path):
    specs = []
    for name, param in (("a", "restarts: [1]"), ("b", "restarts: [2]")):
        path = tmp_path / f"{name}.yml"
        path.write_text(
            f"title: Grid {name}\nsolver: local\nparams:\n  {param}\n"
            "runs:\n  - {worlds: [small], seeds: [1, 2], iterations: 150}\n"
            "  - {worlds: [small], seeds: [1], iterations: 100}\n"
        )
        specs += ["--spec", str(path)]
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "grid_search.py"), *specs, "--jobs", "1", "--out", str(out),
         "--summary-out", str(tmp_path / "docs" / "summary.md")],
        capture_output=True, text=True, cwd=ROOT, timeout=300,
    )
    assert done.returncode == 0, done.stderr
    summary = (tmp_path / "docs" / "summary.md").read_text()
    assert summary == (out / "summary.md").read_text()
    assert summary.index("### Grid a") < summary.index("### Grid b")
    assert summary.count("small / local / 150 iter (2 seeds per cell)") == 2
    # The defaults are measured once for both grids.
    assert len(list(csv.DictReader(io.StringIO((out / "cells.csv").read_text())))) == 3 * 2 + 3


def test_resuming_with_the_hash_seed_unset_warns_that_hash_orders_are_mixed(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    path = tmp_path / "cells.csv"
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1)
    assert "PYTHONHASHSEED is unset" not in capsys.readouterr().err
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1, 2)), path, jobs=1)
    assert "PYTHONHASHSEED is unset" in capsys.readouterr().err
    assert len(g.load_done(path)) == 2


def test_cells_that_sweep_workers_run_under_a_job_pool(tmp_path):
    cells = g.expand_grid("local", {"workers": [1, 2]})
    records = g.run_grid(_tasks(cells, seeds=(1,), iterations=200), tmp_path / "c.csv", jobs=2)
    assert [r.status for r in records] == ["ok"] * 2, [r.message for r in records]


def test_a_workers_none_cell_is_not_shown_as_the_defaults():
    cells = g.expand_grid("local", {"workers": [None, 2]})
    assert [g.describe("local", settings_key(c)) for c in cells] == ["defaults", "workers=null", "workers=2"]


def test_flags_replace_a_specs_runs_blocks(tmp_path):
    spec = tmp_path / "s.yml"
    spec.write_text("solver: local\nparams:\n  restarts: [1]\nruns:\n  - {worlds: [small], seeds: [1], iterations: 100}\n"
                    "  - {worlds: [small], seeds: [2], iterations: 100}\n")
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "grid_search.py"), "--spec", str(spec), "--world", "small",
         "--seeds", "1", "--iterations", "100", "--jobs", "1", "--out", str(tmp_path / "o")],
        capture_output=True, text=True, cwd=ROOT, timeout=300,
    )
    assert done.returncode == 0, done.stderr
    assert "1 grid(s)" in done.stderr
    assert done.stdout.count("small / local / 100 iter") == 1


def test_a_workers_sweep_under_several_jobs_prints_a_core_competition_note(tmp_path, capsys):
    cells = g.expand_grid("local", {"workers": [2]})
    g.run_grid(_tasks(cells, seeds=(1,), iterations=100), tmp_path / "a.csv", jobs=2)
    assert "compete for cores" in capsys.readouterr().err
    g.run_grid(_tasks(cells, seeds=(1,), iterations=100), tmp_path / "b.csv", jobs=1)
    assert "compete for cores" not in capsys.readouterr().err
    g.run_grid(_tasks([cells[0]], seeds=(1,), iterations=100), tmp_path / "c.csv", jobs=2)
    assert "compete for cores" not in capsys.readouterr().err


@pytest.mark.parametrize("path", sorted((ROOT / "docs" / "grids").glob("*.yml")), ids=lambda p: p.name)
def test_every_committed_spec_loads_and_expands_against_the_current_settings(path):
    spec = g.load_spec(path)
    cells = g.expand_grid(spec["solver"], spec.get("params", {}))
    assert cells[0] == g.resolve(spec["solver"], {})
    assert len(cells) > 1
