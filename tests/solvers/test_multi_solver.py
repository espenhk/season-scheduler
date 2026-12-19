"""Running several solvers side by side (#81)."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pytest

from terminliste.model.travel import ApiTravelModel
from terminliste.report.render import render_report, write_json
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers import get_scheduler, parse_solver_names, solve_many
from terminliste.solvers.base import Note, SolveRequest, SolverResult, SolverUnavailableError, info
from tests.solvers.test_solver_contract import _small_world


def _request(iterations: int = 400):
    world, season, competitions = _small_world()
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        constraints=build_constraints(world, season, competitions),
        ctx=ctx,
        seed=1,
        top_n=3,
        iterations=iterations,
    )
    return world, season, request


class _SecondLocal:
    """A second backend that is local search under another name."""

    name = "local-b"

    def solve(self, request):
        result = get_scheduler("local").solve(request)
        result.solver = self.name
        return result


class _NoIterations:
    """A backend that, like CP-SAT, does not count iterations."""

    name = "b"

    def solve(self, request):
        result = get_scheduler("local").solve(request)
        result.solver = self.name
        result.iterations = 0
        return result


class _Missing:
    name = "cpsat"

    def solve(self, request):
        raise SolverUnavailableError("OR-Tools is not installed")


class _Crashing:
    name = "cpsat"

    def __init__(self, exc: Exception):
        self.exc = exc

    def solve(self, request):
        raise self.exc


class _Stronger:
    """A backend whose options all outscore local search's, with an info note
    naming one of its options by the label it carries before merging."""

    name = "strong"

    def solve(self, request):
        result = get_scheduler("local").solve(request)
        result.solver = self.name
        for candidate in result.candidates:
            candidate.score = replace(candidate.score, soft_total=candidate.score.soft_total + 1000)
        result.notes = [info("Option 2: a routine remark"), Note("Option 20 is unrelated")]
        return result


def _factory(name):
    return {
        "local": get_scheduler("local"),
        "cpsat": _Missing(),
        "b": _SecondLocal(),
        "noiter": _NoIterations(),
        "strong": _Stronger(),
        "boom": _Crashing(ValueError("model is infeasible")),
    }[name]


def test_parse_accepts_repeats_and_commas_and_dedupes():
    assert parse_solver_names(None) == ["local"]
    assert parse_solver_names(["local", "cpsat,local"]) == ["local", "cpsat"]
    with pytest.raises(ValueError):
        parse_solver_names(["nope"])


def test_each_solver_contributes_three_distinct_tagged_options():
    _, _, request = _request()
    result = solve_many(["local", "b"], request, _factory)

    assert len(result.candidates) == 6
    assert [r.options for r in result.runs] == [3, 3]
    for solver in ("local", "local-b"):
        own = [c for c in result.candidates if c.solver == solver]
        assert [c.index for c in own] == [1, 2, 3]
        assert len({tuple(sorted(c.assignment().items())) for c in own}) == 3


def test_unavailable_solver_is_reported_without_failing_the_others():
    _, _, request = _request()
    result = solve_many(["cpsat", "local"], request, _factory)

    assert len(result.candidates) == 3
    assert [(r.solver, r.status) for r in result.runs] == [
        ("cpsat", "unavailable"),
        ("local", "ok"),
    ]
    assert any("OR-Tools" in str(n) and "cpsat" in str(n) for n in result.notes)


def test_a_solver_that_raises_is_failed_not_unavailable_and_the_others_still_run():
    _, _, request = _request()
    result = solve_many(["boom", "local"], request, _factory)

    assert len(result.candidates) == 3
    assert [(r.solver, r.status) for r in result.runs] == [("boom", "failed"), ("local", "ok")]
    assert "ValueError: model is infeasible" in result.runs[0].message
    assert any("failed" in str(n) and "model is infeasible" in str(n) for n in result.notes)


def test_no_candidates_when_every_solver_is_down():
    _, _, request = _request()
    result = solve_many(["cpsat", "boom"], request, _factory)

    assert result.candidates == []
    assert [r.status for r in result.runs] == ["unavailable", "failed"]


def test_single_solver_run_is_untouched():
    _, _, request = _request()
    result = solve_many(["local"], request, _factory)

    assert result.runs == []
    assert result.solver == "local"
    assert all(c.label.startswith("Option") for c in result.candidates)
    with pytest.raises(RuntimeError):
        solve_many(["cpsat"], request, _factory)


def test_json_and_report_group_options_by_solver(tmp_path):
    world, season, request = _request()
    result: SolverResult = solve_many(["local", "b"], request, _factory)
    write_json(result, tmp_path / "s.json")
    render_report(world, season, result, tmp_path / "s.html")

    data = json.loads((tmp_path / "s.json").read_text())
    assert sorted((o["solver"], o["index"]) for o in data["options"]) == [
        (solver, index) for solver in ("local", "local-b") for index in (1, 2, 3)
    ]
    assert [s["solver"] for s in data["solvers"]] == ["local", "local-b"]
    html = (tmp_path / "s.html").read_text()
    assert "Solvers side by side" in html


def test_options_are_ranked_across_solvers_but_keep_their_own_index():
    world, season, request = _request()
    result = solve_many(["local", "strong"], request, _factory)

    keys = [c.score.sort_key for c in result.candidates]
    assert keys == sorted(keys)
    assert result.best.solver == "strong"
    assert [c.label for c in result.candidates[:3]] == [
        f"strong {c.index}" for c in result.candidates[:3]
    ]
    for solver in ("local", "strong"):
        own = [c for c in result.candidates if c.solver == solver]
        assert sorted(c.index for c in own) == [1, 2, 3]
    assert [r.solver for r in result.runs] == ["local", "strong"]


def test_report_tabs_and_json_follow_the_ranked_order(tmp_path):
    world, season, request = _request()
    result = solve_many(["local", "strong"], request, _factory)
    write_json(result, tmp_path / "s.json")
    render_report(world, season, result, tmp_path / "s.html")

    data = json.loads((tmp_path / "s.json").read_text())
    assert [o["label"] for o in data["options"]] == [c.label for c in result.candidates]
    assert data["options"][0]["solver"] == "strong"
    assert [s["solver"] for s in data["solvers"]] == ["local", "strong"]

    html = (tmp_path / "s.html").read_text()
    section = html[html.index('id="solvers-title"') : html.index('id="compare-title"')]
    opens = re.findall(r'data-option="(\d+)">([^<]+)</button>', section)
    labels = [c.label for c in result.candidates]
    assert opens and all(labels[int(index)] == label for index, label in opens)
    assert [label for _, label in opens].index("local 1") < [label for _, label in opens].index(
        "strong 1"
    )


def test_notes_use_the_merged_labels_and_keep_their_severity():
    _, _, request = _request()
    result = solve_many(["local", "strong"], request, _factory)

    assert not any("Option 2:" in str(n) for n in result.notes)
    renamed = next(n for n in result.notes if "a routine remark" in str(n))
    assert str(renamed) == "strong 2: a routine remark"
    assert renamed.severity == "info"
    unrelated = next(n for n in result.notes if "unrelated" in str(n))
    assert str(unrelated) == "strong: Option 20 is unrelated"
    assert unrelated.severity == "warning"


def test_stats_and_iterations_stay_per_solver(tmp_path):
    world, season, request = _request()
    result = solve_many(["local", "b"], request, _factory)

    assert result.search_stats.investigated == 0
    assert result.iterations == 0
    assert all(run.search_stats.investigated > 0 and run.iterations > 0 for run in result.runs)

    write_json(result, tmp_path / "s.json")
    render_report(world, season, result, tmp_path / "s.html")
    data = json.loads((tmp_path / "s.json").read_text())
    assert "iterations" not in data and "search_stats" not in data
    assert all(s["search_stats"]["investigated"] > 0 for s in data["solvers"])
    html = (tmp_path / "s.html").read_text()
    assert "How hard was this to schedule?" not in html
    assert html.count("scenarios investigated") >= 2
    assert "combined" in html


def test_a_run_with_zero_iterations_shows_no_iteration_count(tmp_path, capsys):
    import cli

    world, season, request = _request()
    result = solve_many(["local", "noiter"], request, _factory)
    assert [run.iterations > 0 for run in result.runs] == [True, False]

    cli._print_summary(result)
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("  local:") and " iterations" in line for line in lines)
    noiter_line = next(line for line in lines if line.startswith("  b:"))
    assert "iterations" not in noiter_line

    render_report(world, season, result, tmp_path / "s.html")
    html = (tmp_path / "s.html").read_text()
    assert "0 iterations" not in html
    assert "scenarios investigated" in html
    write_json(result, tmp_path / "s.json")
    assert [s["iterations"] for s in json.loads((tmp_path / "s.json").read_text())["solvers"]][
        1
    ] == 0


def test_slot_overview_says_whose_plan_it_shows(tmp_path):
    world, season, request = _request()
    result = solve_many(["local", "b"], request, _factory)
    assert result.slot_plans_solver == "local"

    render_report(world, season, result, tmp_path / "s.html")
    assert "Slots planned by local" in (tmp_path / "s.html").read_text()


def test_unavailable_solver_heading_has_no_time(tmp_path):
    world, season, request = _request()
    result = solve_many(["cpsat", "local"], request, _factory)

    render_report(world, season, result, tmp_path / "s.html")
    html = (tmp_path / "s.html").read_text()
    assert "Unavailable: OR-Tools is not installed" in html
    assert "<h3>cpsat</h3>" in html


def test_parser_takes_repeated_and_comma_separated_solvers():
    import cli

    parser = cli.build_parser()
    assert parse_solver_names(parser.parse_args(["generate"]).solver) == ["local"]
    args = parser.parse_args(["generate", "--solver", "local", "--solver", "cpsat,local"])
    assert parse_solver_names(args.solver) == ["local", "cpsat"]
    assert parse_solver_names(parser.parse_args(["generate", "--solver", "cpsat"]).solver) == [
        "cpsat"
    ]


def test_generate_exits_non_zero_only_when_no_solver_produced_an_option(monkeypatch, tmp_path):
    import cli

    def run(factory):
        monkeypatch.setattr(cli, "get_scheduler", factory)
        return cli.main(
            [
                "generate",
                "--solver",
                "cpsat,local",
                "--iterations",
                "200",
                "--top-n",
                "2",
                "--out",
                str(tmp_path),
            ]
        )

    assert (
        run(
            lambda name, _overrides=None: (
                _Missing() if name == "cpsat" else _Crashing(ValueError("boom"))
            )
        )
        == 1
    )
    assert (
        run(lambda name, _overrides=None: _Missing() if name == "cpsat" else get_scheduler("local"))
        == 0
    )


def test_real_local_and_cpsat_side_by_side():
    pytest.importorskip("ortools")
    _, _, request = _request()
    request.time_budget_s = 20.0
    result = solve_many(["local", "cpsat"], request, get_scheduler)

    assert [r.status for r in result.runs] == ["ok", "ok"]
    assert len([c for c in result.candidates if c.solver == "local"]) == 3
    # How many options CP-SAT finds depends on how far its search got, so none is required.
    assert {c.solver for c in result.candidates} <= {"local", "cpsat"}
    assert all(c.index >= 1 and c.label == f"{c.solver} {c.index}" for c in result.candidates)
    keys = [c.score.sort_key for c in result.candidates]
    assert keys == sorted(keys)
