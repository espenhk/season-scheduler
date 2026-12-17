"""The grid-search rig (#125)."""

from __future__ import annotations

import csv
import io
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

import pytest

from terminliste.solvers import LocalSearchSettings
from terminliste.solvers import grid as g
from terminliste.solvers.bench import (
    CellRecord,
    records_from_csv,
    records_to_csv,
    settings_key,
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
    assert cells[0] == {}
    assert len(cells) == 5
    assert {"restarts": 1, "start_temperature": 0.3} in cells


def test_a_value_equal_to_the_default_merges_into_the_default_cell():
    cells = g.expand_grid("local", {"restarts": [LocalSearchSettings().restarts]})
    assert cells == [{}]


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
    assert a[0] == {} and len(a) == 3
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
                        status="failed", message="boom")
    path.write_text(records_to_csv([failed]))
    ran = []
    records = g.run_grid(_tasks([{}], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert len(ran) == 1
    rows = g.grid_rows(records)[("small", "local", "iterations", 300.0)]
    assert rows[0].summary.ok == 1


def test_jobs_one_and_two_give_the_same_numbers(tmp_path):
    cells = g.expand_grid("local", PARAMS)
    one = g.run_grid(_tasks(cells), tmp_path / "one.csv", jobs=1)
    two = g.run_grid(_tasks(cells), tmp_path / "two.csv", jobs=2)
    assert len(one) == len(two) == 10
    assert _scores(one) == _scores(two)


def test_cells_are_held_to_one_worker_when_the_field_exists():
    names = {f.name for f in fields(LocalSearchSettings)}
    got = g._solver_overrides("local", {"restarts": 2})
    if "workers" in names:
        assert got == {"workers": 1, "restarts": 2}
        assert g._solver_overrides("local", {"workers": 3})["workers"] == 3
    else:
        assert got == {"restarts": 2}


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


def test_the_table_ranks_by_mean_and_marks_the_default(tmp_path):
    cells = g.expand_grid("local", {"restarts": [1]})
    records = g.run_grid(_tasks(cells), tmp_path / "c.csv", jobs=1)
    table = g.grid_to_markdown(records)
    assert "### small / local / 300 iter (2 seeds per cell)" in table
    assert "defaults **(default)**" in table and "restarts=1" in table
    assert "Beats the default:" in table


def test_the_script_runs_a_grid_resumes_and_reports(tmp_path):
    cmd = [
        sys.executable, str(ROOT / "scripts" / "grid_search.py"), "--world", "small", "--iterations", "200",
        "--seeds", "1,2", "--param", "restarts=1,2", "--param", "start_temperature=0.3,0.6",
        "--jobs", "2", "--out", str(tmp_path),
    ]
    first = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=300)
    assert first.returncode == 0, first.stderr
    assert "5 cells x 2 seeds x 1 worlds = 10 runs" in first.stderr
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
