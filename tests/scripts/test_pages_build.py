"""scripts/pages_build.py: what each environment makes publish_web.py do (#209)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pages = _script("pages_build")
publish_web = _script("publish_web")

URL = "https://live.test/site/"
# A push: the workflow's inputs expand to empty strings.
PUSH = {
    "GITHUB_EVENT_NAME": "workflow_run",
    "ITERATIONS": "",
    "TIME_BUDGET_MINUTES": "",
    "SOLVERS": "",
    "TOP_N": "",
    "SEASON": "",
    "SITE_URL": URL,
}
MANUAL = {**PUSH, "GITHUB_EVENT_NAME": "workflow_dispatch"}
DEFAULT = ["--keep-from", URL]


def test_a_push_asks_for_no_solve():
    assert pages.publish_args(PUSH) == DEFAULT


def test_the_release_downloads_and_job_limit_are_passed_on():
    env = {**PUSH, "RELEASE_URL": "https://dl.test/r", "JOB_LIMIT_MINUTES": "180"}
    assert pages.publish_args(env) == [*DEFAULT, "--release-from", "https://dl.test/r"] + [
        "--job-limit",
        "180",
    ]


def test_a_build_without_the_live_site_is_refused():
    # Every stored schedule would look missing, and be solved over.
    with pytest.raises(ValueError, match="SITE_URL"):
        pages.publish_args({**PUSH, "SITE_URL": ""})


@pytest.mark.parametrize("event", ["workflow_run", "push", ""])
def test_only_a_manual_run_may_change_the_work_done(event):
    env = {**PUSH, "GITHUB_EVENT_NAME": event, "ITERATIONS": "0"}
    assert pages.publish_args(env) == DEFAULT


def test_top_n_is_passed_on_when_set():
    env = {**MANUAL, "SOLVERS": "local,alns", "TOP_N": "local=3,alns=1"}
    args = pages.publish_args(env)
    assert args[args.index("--top-n") + 1] == "local=3,alns=1"
    assert "--top-n" not in pages.publish_args(MANUAL)


def test_a_manual_run_takes_its_inputs():
    env = {**MANUAL, "ITERATIONS": "500", "SOLVERS": "local,alns", "SEASON": "2026"}
    assert pages.publish_args(env) == [
        *("--iterations", "500", "--solver", "local,alns", "--solve"),
        *("--keep-from", URL, "--season", "2026"),
    ]


@pytest.mark.parametrize(("minutes", "seconds"), [("", "60.0"), ("0", "60.0"), ("2.5", "150.0")])
def test_zero_iterations_paces_by_the_time_budget(minutes, seconds):
    env = {**MANUAL, "ITERATIONS": "0", "TIME_BUDGET_MINUTES": minutes}
    assert pages.publish_args(env)[:2] == ["--time-budget", seconds]


@pytest.mark.parametrize("minutes", ["-1", "soon"])
def test_a_bad_time_budget_fails_before_building(minutes, monkeypatch):
    monkeypatch.setenv("TIME_BUDGET_MINUTES", minutes)
    monkeypatch.setattr(pages.subprocess, "run", lambda *a, **kw: pytest.fail("built"))
    assert pages.main() == 2


TIMED = {**MANUAL, "ITERATIONS": "0", "JOB_LIMIT_MINUTES": "180"}


@pytest.mark.parametrize(
    ("solvers", "minutes"),
    [("local", "180"), ("local,cpsat,local+cpsat,alns", "45"), ("local, alns", "100")],
)
def test_a_time_budget_that_cannot_fit_the_job_fails_before_building(
    solvers, minutes, monkeypatch, capsys
):
    env = {**TIMED, "SOLVERS": solvers, "TIME_BUDGET_MINUTES": minutes}
    monkeypatch.setattr(pages.os, "environ", env)
    monkeypatch.setattr(pages.subprocess, "run", lambda *a, **kw: pytest.fail("built"))
    assert pages.main() == 2
    assert "does not fit in the job's 180 minute limit" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("solvers", "minutes"),
    [("local", "179"), ("local,cpsat,local+cpsat,alns", "40"), ("local,local", "100")],
)
def test_a_time_budget_under_the_job_limit_is_accepted(solvers, minutes):
    env = {**TIMED, "SOLVERS": solvers, "TIME_BUDGET_MINUTES": minutes}
    assert pages.publish_args(env)[0] == "--time-budget"


def test_a_fixed_iteration_count_is_not_checked_against_the_job_limit():
    env = {**TIMED, "ITERATIONS": "500", "TIME_BUDGET_MINUTES": "999"}
    assert pages.publish_args(env)[:2] == ["--iterations", "500"]


class _Parsed(Exception):
    pass


@pytest.mark.parametrize(
    "env",
    [
        PUSH,
        {**MANUAL, "ITERATIONS": "500", "SOLVERS": "local,alns", "SEASON": "2026"},
        {**MANUAL, "ITERATIONS": "0", "TIME_BUDGET_MINUTES": "2.5"},
        {**MANUAL, "SOLVERS": "local,alns", "TOP_N": "alns=2"},
        {**PUSH, "RELEASE_URL": "https://dl.test/r", "JOB_LIMIT_MINUTES": "180"},
    ],
)
def test_publish_web_accepts_the_arguments(env, monkeypatch):
    def stop(_path):
        raise _Parsed

    # load_world is the first thing after parsing; a rejected option exits before it.
    monkeypatch.setattr(publish_web, "load_world", stop)
    monkeypatch.setattr(publish_web.sys, "argv", ["publish_web.py", *pages.publish_args(env)])
    with pytest.raises(_Parsed):
        publish_web.main()


def test_publish_web_refuses_a_count_for_a_solver_not_run(monkeypatch, capsys):
    monkeypatch.setattr(publish_web, "load_world", lambda _path: pytest.fail("built"))
    monkeypatch.setattr(publish_web.sys, "argv", ["publish_web.py", "--top-n", "alns=1"])
    with pytest.raises(SystemExit):
        publish_web.main()
    assert "not being run" in capsys.readouterr().err


def test_unknown_variables_are_ignored():
    assert pages.publish_args({**PUSH, "ADDED_BY_A_NEWER_WORKFLOW": "x"}) == DEFAULT


def test_main_runs_publish_web_and_returns_its_status(monkeypatch):
    calls = []

    class Done:
        returncode = 3

    monkeypatch.setattr(pages.os, "environ", PUSH)
    monkeypatch.setattr(pages.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done())
    assert pages.main() == 3
    assert calls[0][1] == str(REPO / "scripts" / "publish_web.py")
    assert calls[0][2:] == DEFAULT


@pytest.mark.parametrize(("value", "left_out"), [("", False), ("1", False), ("0", True)])
def test_the_published_list_is_on_unless_turned_off(value, left_out):
    assert ("--no-baseline" in pages.publish_args({**PUSH, "BASELINE": value})) is left_out
