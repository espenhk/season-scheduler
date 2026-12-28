"""scripts/pages_build.py: what each environment makes publish_web.py do (#209)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("pages_build", REPO / "scripts" / "pages_build.py")
pages = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pages)

URL = "https://live.test/site/"
# A push: the workflow's inputs expand to empty strings.
PUSH = {
    "GITHUB_EVENT_NAME": "workflow_run",
    "ITERATIONS": "",
    "TIME_BUDGET_MINUTES": "",
    "SOLVERS": "",
    "SEASON": "",
    "SITE_URL": URL,
}
MANUAL = {**PUSH, "GITHUB_EVENT_NAME": "workflow_dispatch"}
DEFAULT = ["--iterations", "150000", "--solver", "local", "--keep-from", URL]


def test_a_push_builds_with_the_fixed_iteration_count():
    assert pages.publish_args(PUSH) == DEFAULT


@pytest.mark.parametrize("event", ["workflow_run", "push", ""])
def test_only_a_manual_run_may_change_the_work_done(event):
    env = {**PUSH, "GITHUB_EVENT_NAME": event, "ITERATIONS": "0"}
    assert pages.publish_args(env) == DEFAULT


def test_a_manual_run_takes_its_inputs():
    env = {**MANUAL, "ITERATIONS": "500", "SOLVERS": "local,alns", "SEASON": "2026"}
    assert pages.publish_args(env) == [
        *("--iterations", "500", "--solver", "local,alns"),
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
