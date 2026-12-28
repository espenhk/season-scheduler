"""The restart pool shuts down however much progress its workers still have queued (#219)."""

from __future__ import annotations

import multiprocessing
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]

# Runs `_run_restarts` over stand-in restarts that each queue far more than a pipe holds.
_SCRIPT = """
import multiprocessing, sys, time
from dataclasses import dataclass

from terminliste.solvers import local_search as ls

@dataclass(frozen=True)
class Request:
    progress: object = None

def restart(request, calendar, by_competition, job):
    if job == "fail":
        raise RuntimeError("worker failed")
    if job == "late":
        time.sleep(1.0)
    if request.progress is None:
        return "silent"
    for _ in range(500):
        request.progress(b"x" * 1000)
    return "sent"

def broken(update):
    raise RuntimeError("callback failed")

multiprocessing.set_start_method("fork")
ls._run_restart = restart
case = sys.argv[1]
seen = []
jobs = ["fail", "late", "late"] if case == "worker_error" else ["now"] * 4
callback = {"silent": None, "callback_error": broken}.get(case, seen.append)
try:
    for _ in range(5 if case == "delivered" else 1):
        seen.clear()
        outcomes = ls._run_restarts(Request(callback), None, None, jobs, 2)
        assert outcomes == ["silent" if case == "silent" else "sent"] * 4, outcomes
        assert len(seen) == (2000 if case == "delivered" else 0), len(seen)
except RuntimeError as error:
    print(error)
"""


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="the stand-in restart reaches the workers by forking",
)
@pytest.mark.parametrize(
    ("case", "raised"),
    [
        ("delivered", ""),
        ("silent", ""),
        ("worker_error", "worker failed"),
        ("callback_error", "callback failed"),
    ],
)
def test_the_pool_shuts_down_and_keeps_errors(case, raised):
    # A separate process, so that a hang fails the test instead of stalling the suite.
    run = subprocess.run(
        [sys.executable, "-c", _SCRIPT, case],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == raised
