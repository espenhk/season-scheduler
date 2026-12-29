"""Running several solvers side by side (#81)."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pytest

from terminliste.external_schedule import load_schedule
from terminliste.model.travel import ApiTravelModel
from terminliste.report.render import render_report, write_json
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers import get_scheduler, parse_solver_names, parse_top_n, solve_many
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
    section = html[html.index('id="solvers-title"') : html.index('<details class="generation">')]
    opens = re.findall(r'data-option="(\d+)">([^<]+)</button>', section)
    # The page names a known solver in words; the JSON keeps its labels (#272).
    labels = [c.label.replace("local", "Simulated annealing") for c in result.candidates]
    assert opens and all(labels[int(index)] == label for index, label in opens)
    shown = [label for _, label in opens]
    assert shown.index("Simulated annealing 1") < shown.index("strong 1")
    # The option cards follow the ranked order.
    cards = re.findall(r'class="tab" id="tab-(\d+)"', html)
    assert [int(i) for i in cards] == list(range(1, len(labels) + 1))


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


def test_unavailable_solver_heading_has_no_time(tmp_path):
    world, season, request = _request()
    result = solve_many(["cpsat", "local"], request, _factory)

    render_report(world, season, result, tmp_path / "s.html")
    html = (tmp_path / "s.html").read_text()
    assert "Unavailable: OR-Tools is not installed" in html
    assert "<h3>Constraint programming (CP-SAT)</h3>" in html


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
    for c in result.candidates:
        alone = sum(o.solver == c.solver for o in result.candidates) == 1
        assert c.label == (c.solver if alone else f"{c.solver} {c.index}")
    keys = [c.score.sort_key for c in result.candidates]
    assert keys == sorted(keys)


@pytest.mark.parametrize(
    ("value", "names", "expected"),
    [
        (None, ["local"], {"local": 3}),
        (None, ["local", "cpsat", "alns"], {"local": 1, "cpsat": 1, "alns": 1}),
        ("2", ["local", "cpsat"], {"local": 2, "cpsat": 2}),
        ("local=3", ["local", "cpsat"], {"local": 3, "cpsat": 1}),
        ("cpsat=2, local+cpsat=4", ["cpsat", "local+cpsat"], {"cpsat": 2, "local+cpsat": 4}),
    ],
)
def test_top_n_is_a_number_or_a_count_per_solver(value, names, expected):
    assert parse_top_n(value, names) == expected


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("0", "at least 1"),
        ("many", "at least 1"),
        ("local=0", "at least 1"),
        ("local=", "at least 1"),
        ("alns=2", "not being run"),
        ("local=2,cpsat", "not solver=count"),
        ("local=2,local=3", "twice"),
        ("local:2", "solver=count"),
        ("3,4", "solver=count"),
    ],
)
def test_a_bad_top_n_is_refused(value, message):
    with pytest.raises(ValueError, match=message):
        parse_top_n(value, ["local", "cpsat"])


def test_keep_limits_each_solvers_options_and_records_the_count(tmp_path):
    world, season, request = _request()
    result = solve_many(["local", "b"], request, _factory, keep={"local": 2, "b": 1})

    assert sorted(c.label for c in result.candidates) == ["local 1", "local 2", "local-b"]
    assert [(r.options, r.top_n) for r in result.runs] == [(2, 2), (1, 1)]
    write_json(result, tmp_path / "s.json")
    data = json.loads((tmp_path / "s.json").read_text())
    assert [(s["solver"], s["top_n"]) for s in data["solvers"]] == [("local", 2), ("local-b", 1)]
    render_report(world, season, result, tmp_path / "s.html")
    assert ">local-b</button>" in (tmp_path / "s.html").read_text()


def test_keeping_fewer_does_not_change_the_search():
    _, _, request = _request()
    all_three = solve_many(["local"], request, _factory)
    one = solve_many(["local"], request, _factory, keep={"local": 1})

    assert [c.assignment() for c in one.candidates] == [all_three.candidates[0].assignment()]
    assert one.iterations == all_three.iterations


def test_the_default_count_leaves_a_single_solver_json_as_it_was(tmp_path):
    _, _, request = _request()
    for name, keep in (("plain", None), ("default", {"local": 3}), ("one", {"local": 1})):
        write_json(solve_many(["local"], request, _factory, keep=keep), tmp_path / f"{name}.json")
    plain, default, one = (
        json.loads((tmp_path / f"{name}.json").read_text()) for name in ("plain", "default", "one")
    )

    assert "top_n" not in plain and "top_n" not in default
    assert one["top_n"] == 1
    for data in (plain, default):
        del data["elapsed_s"]
        data.pop("generated_at", None)
    assert plain == default


def test_an_unavailable_solver_still_records_its_count():
    _, _, request = _request()
    result = solve_many(["cpsat", "local"], request, _factory, keep={"cpsat": 2, "local": 1})

    assert [(r.status, r.top_n) for r in result.runs] == [("unavailable", 2), ("ok", 1)]


def test_a_numbered_name_still_picks_a_lone_option(tmp_path):
    world, _, request = _request()
    result = solve_many(["local", "b"], request, _factory, keep={"local": 1, "b": 1})
    write_json(result, tmp_path / "s.json")

    by_label = load_schedule(tmp_path / "s.json", world, "local-b")
    by_number = load_schedule(tmp_path / "s.json", world, "local-b 1")
    assert by_label.matches == by_number.matches


class _ClosePair:
    """Local search warning about its first two options, as alns does."""

    name = "alns"

    def solve(self, request):
        result = get_scheduler("local").solve(request)
        result.solver = self.name
        result.notes.append(
            Note("alns: options 1 and 2 are now closer than the 5% diversity bar", "warning")
        )
        return result


@pytest.mark.parametrize(("count", "warned"), [(1, False), (2, True)])
def test_a_warning_about_two_options_needs_both_kept(count, warned):
    _, _, request = _request()
    result = solve_many(["alns"], request, lambda _: _ClosePair(), keep={"alns": count})

    assert any("diversity bar" in str(n) for n in result.notes) == warned
