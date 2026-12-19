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
        g.expand_grid(
            "local",
            {"operator_base_weights": [[0.9] * len(LocalSearchSettings().operator_base_weights)]},
        )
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
    wider = g.run_grid(
        _tasks(g.expand_grid("local", {"restarts": [1, 2]})), path, jobs=1, on_record=ran.append
    )
    assert len(ran) == 2 and len(wider) == 6
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    assert len(rows) == 6


def test_a_failed_cell_is_run_again_and_the_summary_keeps_the_latest(tmp_path):
    path = tmp_path / "cells.csv"
    failed = CellRecord(
        world="small",
        solver="local",
        seed=1,
        budget_kind="iterations",
        budget=300.0,
        status="failed",
        message="boom",
        settings=settings_key(g.resolve("local", {})),
    )
    path.write_text(records_to_csv([failed]))
    ran = []
    records = g.run_grid(
        _tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append
    )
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
    for bad in (
        {"restarts": 2.5},
        {"restarts": 0},
        {"restarts": -1},
        {"start_temperature": "hot"},
        {"start_temperature": 0},
        {"start_temperature": -0.1},
        {"polish_fraction": 1.5},
        {"restarts": True},
        {"operator_base_weights": "0.5,0.5"},
    ):
        with pytest.raises(ValueError, match="LocalSearchSettings"):
            g.expand_grid("local", {next(iter(bad)): [next(iter(bad.values()))]})
    with pytest.raises(ValueError, match="non-empty list"):
        g.expand_grid("local", {"restarts": 2})


def test_a_row_is_reused_only_for_the_exact_settings_it_ran_with(tmp_path):
    path = tmp_path / "cells.csv"
    old = CellRecord(
        world="small",
        solver="local",
        seed=1,
        budget_kind="iterations",
        budget=300.0,
        best_points=50.0,
        settings="{}",
    )  # "defaults" as of some other version
    path.write_text(records_to_csv([old]))
    ran = []
    g.run_grid(_tasks([g.resolve("local", {})], seeds=(1,)), path, jobs=1, on_record=ran.append)
    assert len(ran) == 1
    ran.clear()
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
    record = CellRecord(
        world="w",
        solver="local",
        seed=2,
        budget_kind="iterations",
        budget=10.0,
        best_points=80.5,
        feasible=True,
        options=3,
        settings=settings_key({"restarts": 2}),
    )
    bare = CellRecord(
        world="w", solver="local", seed=3, budget_kind="seconds", budget=1.0, status="failed"
    )
    back = records_from_csv(records_to_csv([record, bare]))
    assert back == [record, bare]


def _row(mean, sd, n=3, feasible=1.0):
    pts = [mean - sd, mean, mean + sd][:n]
    recs = [
        CellRecord(
            world="w",
            solver="s",
            seed=i,
            budget_kind="iterations",
            budget=1.0,
            best_points=p,
            feasible=feasible >= 1,
        )
        for i, p in enumerate(pts)
    ]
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
        sys.executable,
        str(ROOT / "scripts" / "grid_search.py"),
        "--world",
        "small",
        "--iterations",
        "200",
        "--seeds",
        "1,2",
        "--param",
        "restarts=1,2",
        "--param",
        "start_temperature=0.3,0.6",
        "--jobs",
        "2",
        "--out",
        str(tmp_path),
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
        [
            sys.executable,
            str(ROOT / "scripts" / "grid_search.py"),
            "--param",
            "bogus=1,2",
            "--out",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
    )
    assert done.returncode == 1 and "unknown LocalSearchSettings" in done.stderr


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
        [
            sys.executable,
            str(ROOT / "scripts" / "grid_search.py"),
            *specs,
            "--jobs",
            "1",
            "--out",
            str(out),
            "--summary-out",
            str(tmp_path / "docs" / "summary.md"),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    summary = (tmp_path / "docs" / "summary.md").read_text()
    assert summary == (out / "summary.md").read_text()
    assert summary.index("### Grid a") < summary.index("### Grid b")
    assert summary.count("small / local / 150 iter (2 seeds per cell)") == 2
    # The defaults are measured once for both grids.
    assert len(list(csv.DictReader(io.StringIO((out / "cells.csv").read_text())))) == 3 * 2 + 3


def test_cells_that_sweep_workers_run_under_a_job_pool(tmp_path):
    cells = g.expand_grid("local", {"workers": [1, 2]})
    records = g.run_grid(_tasks(cells, seeds=(1,), iterations=200), tmp_path / "c.csv", jobs=2)
    assert [r.status for r in records] == ["ok"] * 2, [r.message for r in records]


def test_a_workers_none_cell_is_not_shown_as_the_defaults():
    cells = g.expand_grid("local", {"workers": [None, 2]})
    assert [g.describe("local", settings_key(c)) for c in cells] == [
        "defaults",
        "workers=null",
        "workers=2",
    ]


def test_flags_replace_a_specs_runs_blocks(tmp_path):
    spec = tmp_path / "s.yml"
    spec.write_text(
        "solver: local\nparams:\n  restarts: [1]\nruns:\n  - {worlds: [small], seeds: [1], iterations: 100}\n"
        "  - {worlds: [small], seeds: [2], iterations: 100}\n"
    )
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "grid_search.py"),
            "--spec",
            str(spec),
            "--world",
            "small",
            "--seeds",
            "1",
            "--iterations",
            "100",
            "--jobs",
            "1",
            "--out",
            str(tmp_path / "o"),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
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


@pytest.mark.parametrize(
    "path", sorted((ROOT / "docs" / "grids").glob("*.yml")), ids=lambda p: p.name
)
def test_every_committed_spec_loads_and_expands_against_the_current_settings(path):
    spec = g.load_spec(path)
    named = spec.get("cells")
    baseline = (
        named[spec["baseline"]] if isinstance(spec.get("baseline"), str) else spec.get("baseline")
    )
    cells = g.expand_grid(spec["solver"], spec.get("params", {}), named, baseline)
    assert cells[0] == g.resolve(spec["solver"], {})
    assert len(cells) > 1


# --- start method, hash seed, legacy files -------------------------------------------


def test_a_spawned_worker_builds_its_own_request_and_matches_an_in_process_run():
    import concurrent.futures
    import multiprocessing

    task = _tasks([g.resolve("local", {"restarts": 2})], seeds=(1,), iterations=200)[0]
    here = g._run_task(task)
    with concurrent.futures.ProcessPoolExecutor(
        1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        there = pool.submit(g._run_task, task).result()
    assert there.status == "ok"
    assert (there.best_points, there.mean_points, there.iterations) == (
        here.best_points,
        here.mean_points,
        here.iterations,
    )


def test_a_file_written_with_the_old_hashseed_column_loads_and_is_rewritten_without_it(tmp_path):
    path = tmp_path / "cells.csv"
    record = CellRecord(
        world="small",
        solver="local",
        seed=1,
        budget_kind="iterations",
        budget=300.0,
        best_points=50.0,
        settings=settings_key(g.resolve("local", {})),
    )
    header, row = records_to_csv([record]).splitlines()
    header, row = (
        header.removesuffix(",revision"),
        row.removesuffix(","),
    )  # a file from before `revision`
    path.write_text(f"{header},hashseed\n{row},0\n")
    done = g.load_done(path)
    assert done == [record]
    assert path.read_text() == records_to_csv([record])
    ran = []
    g.run_grid(
        _tasks([g.resolve("local", {})], seeds=(1, 2), iterations=300),
        path,
        jobs=1,
        on_record=ran.append,
    )
    assert [r.seed for r in ran] == [2]
    assert len(g.load_done(path)) == 2


# --- named cells, baseline and paired differences --------------------------------------


def _rec(settings, seed, points, status="ok"):
    return CellRecord(
        world="w",
        solver="local",
        seed=seed,
        budget_kind="iterations",
        budget=1.0,
        best_points=points if status == "ok" else None,
        feasible=True,
        status=status,
        settings=settings,
    )


def test_the_paired_difference_uses_only_seeds_both_cells_finished():
    cell = [_rec("a", 1, 80.0), _rec("a", 2, 82.0), _rec("a", 3, 90.0), _rec("a", 4, 0, "failed")]
    ref = [_rec("b", 1, 79.0), _rec("b", 2, 83.0), _rec("b", 4, 70.0), _rec("b", 5, 60.0)]
    assert g.paired_differences(cell, ref) == [1.0, -1.0]


def test_named_cells_and_the_baseline_are_in_the_grid_and_the_table_compares_with_the_baseline():
    named = {"off": {"random_draw_share": 0}, "on": {"random_draw_share": 1.0}}
    cells = g.expand_grid("local", {}, named, baseline=named["off"])
    assert [c["random_draw_share"] for c in cells] == [0.5, 0.0, 1.0]
    labels = {settings_key(g.resolve("local", o)): n for n, o in named.items()}
    keys = {n: settings_key(g.resolve("local", o)) for n, o in named.items()}
    default = settings_key(g.resolve("local", {}))
    records = [_rec(keys["off"], s, p) for s, p in [(1, 80.0), (2, 82.0), (3, 81.0)]]
    records += [_rec(keys["on"], s, p) for s, p in [(1, 81.0), (2, 82.5), (3, 80.0)]]
    records += [_rec(default, s, p) for s, p in [(1, 90.0), (2, 91.0), (3, 92.0)]]
    table = g.grid_to_markdown(records, labels=labels, baseline=keys["off"])
    assert "Δ vs baseline" in table and "Paired Δ vs baseline" in table
    off_row = next(line for line in table.splitlines() if line.startswith("| 3 |"))
    assert "off (random_draw_share=0.0) **(baseline)**" in off_row
    on_row = next(line for line in table.splitlines() if "on (random_draw_share=1.0)" in line)
    assert "+0.17 (sd 1.04; 2/3 ahead)" in on_row
    # The default row is the best one but is compared with the baseline like any other cell.
    default_row = next(line for line in table.splitlines() if "**(default)**" in line)
    assert "better" in default_row and "+10.00 (sd 1.00; 3/3 ahead)" in default_row
    assert "Beats the baseline:" in table


def test_without_a_baseline_the_paired_column_is_against_the_defaults():
    default = settings_key(g.resolve("local", {}))
    other = settings_key(g.resolve("local", {"restarts": 2}))
    records = [_rec(default, s, 80.0) for s in (1, 2)] + [_rec(other, s, 81.0 + s) for s in (1, 2)]
    table = g.grid_to_markdown(records)
    assert "Paired Δ vs default" in table
    assert "+2.50 (sd 0.71; 2/2 ahead)" in table


def test_a_baseline_naming_no_cell_fails_before_any_run(tmp_path):
    spec = tmp_path / "s.yml"
    spec.write_text("solver: local\ncells:\n  a: {restarts: 1}\nbaseline: b\n")
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "grid_search.py"),
            "--spec",
            str(spec),
            "--out",
            str(tmp_path / "o"),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
    )
    assert done.returncode == 1 and "baseline 'b'" in done.stderr


def test_sampling_keeps_the_named_cells():
    named = {"a": {"restarts": 7}}
    cells = g.expand_grid("local", {"restarts": [1, 2, 3, 5, 6]}, named)
    picked = g.sample_cells(cells, 1, seed=3, keep=[g.resolve("local", o) for o in named.values()])
    assert g.resolve("local", {"restarts": 7}) in picked and len(picked) == 3


def test_a_string_valued_settings_field_is_taken_as_text():
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Settings:
        rule: str = "greedy"
        size: int = 1

    assert g.coerce_value(Settings, "rule", "metropolis") == "metropolis"
    for bad in (3, None, ["a"]):
        with pytest.raises(ValueError, match="Settings.rule"):
            g.coerce_value(Settings, "rule", bad)
    assert g.coerce_value(Settings, "size", "2") == 2


# --- CP-SAT cells in iterations mode ----------------------------------------------------


def test_a_cpsat_cell_in_iterations_mode_is_deterministic_single_worker_and_says_when_clamped(
    tmp_path, monkeypatch
):
    pytest.importorskip("ortools")
    seen = _spy_get_scheduler(monkeypatch)
    # 100 iterations is under CP-SAT's 400 minimum, so the run is clamped.
    tasks = g.make_tasks(["small"], "cpsat", [g.resolve("cpsat", {})], [1, 2], "iterations", 100)
    one = g.run_grid(tasks, tmp_path / "one.csv", jobs=1)
    assert [r.status for r in one] == ["ok", "ok"], [r.message for r in one]
    assert all(s["workers"] == 1 for s in seen)
    assert all(
        "--iterations 100 is below the least CP-SAT can search (400 iterations" in r.message
        for r in one
    )
    table = g.grid_to_markdown(one)
    assert "came with a warning" in table and "below the least CP-SAT can search" in table
    two = g.run_grid(tasks, tmp_path / "two.csv", jobs=2)
    assert _scores(one) == _scores(two)
    assert [r.message for r in sorted(one, key=lambda r: r.seed)] == [
        r.message for r in sorted(two, key=lambda r: r.seed)
    ]


def test_the_script_accepts_iterations_for_cpsat(tmp_path):
    pytest.importorskip("ortools")
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "grid_search.py"),
            "--solver",
            "cpsat",
            "--world",
            "small",
            "--iterations",
            "400",
            "--seeds",
            "1",
            "--jobs",
            "1",
            "--out",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    assert "small / cpsat / 400 iter" in done.stdout and "defaults **(default)**" in done.stdout


def test_a_cell_name_yaml_reads_as_a_boolean_is_rejected(tmp_path):
    spec = tmp_path / "s.yml"
    spec.write_text("solver: local\ncells:\n  off: {restarts: 1}\n")
    with pytest.raises(ValueError, match="quote names"):
        g.load_spec(spec)
    spec.write_text('solver: local\ncells:\n  "off": {restarts: 1}\nbaseline: "off"\n')
    assert g.load_spec(spec)["baseline"] == "off"


def test_the_footer_says_the_paired_column_is_not_what_the_verdict_uses():
    default = settings_key(g.resolve("local", {}))
    other = settings_key(g.resolve("local", {"restarts": 2}))
    records = [_rec(default, s, 80.0 + s) for s in (1, 2, 3)] + [
        _rec(other, s, 81.0 + s + (s % 2)) for s in (1, 2, 3)
    ]
    table = g.grid_to_markdown(records)
    assert "shown for information; the verdict uses the unpaired difference" in table


def test_rows_record_the_code_revision(monkeypatch):
    from terminliste.solvers import bench

    monkeypatch.setattr(bench, "code_revision", lambda: "abc123")
    task = _tasks([g.resolve("local", {})], seeds=(1,), iterations=50)[0]
    assert g._run_task(task).revision == "abc123"
    assert isinstance(bench.code_revision(), str)


def test_reusing_rows_from_another_revision_warns_with_the_count_but_does_not_refuse(
    tmp_path, monkeypatch, capsys
):
    from terminliste.solvers import bench

    path = tmp_path / "cells.csv"
    tasks = _tasks([g.resolve("local", {})], seeds=(1, 2), iterations=50)
    monkeypatch.setattr(bench, "code_revision", lambda: "aaa111")
    g.run_grid(tasks, path, jobs=1)
    assert "another code revision" not in capsys.readouterr().err
    g.run_grid(tasks, path, jobs=1)
    assert "another code revision" not in capsys.readouterr().err
    monkeypatch.setattr(bench, "code_revision", lambda: "bbb222")
    ran = []
    g.run_grid(tasks, path, jobs=1, on_record=ran.append)
    err = capsys.readouterr().err
    assert ran == [] and "reusing 2 row(s)" in err and "aaa111: 2" in err and "bbb222" in err
    # Rows from a file without the column count as unknown.
    legacy = tmp_path / "old.csv"
    legacy.write_text(
        "\n".join(line.rsplit(",", 1)[0] for line in path.read_text().splitlines()) + "\n"
    )
    g.run_grid(tasks, legacy, jobs=1)
    assert "unknown: 2" in capsys.readouterr().err


def test_a_boolean_settings_field_takes_true_and_false_only():
    name, values = g.parse_param("deterministic=true,false")
    assert [g.coerce_value(CpSatSettings, name, v) for v in values] == [True, False]
    for bad in (1, 0, "yes", "true", None):
        with pytest.raises(ValueError, match="CpSatSettings.deterministic"):
            g.coerce_value(CpSatSettings, "deterministic", bad)
    cells = g.expand_grid("cpsat", {"deterministic": [True, False]})
    assert [c["deterministic"] for c in cells] == [False, True]
