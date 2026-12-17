"""The retry without the contingent-domain filter gets time under the pass budget split (#121, #87)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_cpsat_contingency import _request_with_over_allowance
from test_solver_contract import HAS_ORTOOLS, _get_scheduler

pytestmark = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _attempts(monkeypatch, budget, top_n, first_cost):
    """(filtered, time given) of each pass, on a clock only the passes advance: the first
    pass spends `first_cost` and dead-ends on the filter, later ones spend their allowance."""
    from terminliste.solvers import cpsat

    clock = [0.0]
    given: list[tuple[bool, float]] = []

    def run_pass(cp_model, problem, *args):
        deadline = args[3]
        given.append((bool(problem.filtered), round(deadline - clock[0], 3)))
        if len(given) == 1:
            clock[0] += first_cost
            return cpsat._Failure.LEVEL_TWO_EXHAUSTED
        clock[0] = deadline
        return None

    monkeypatch.setattr(cpsat, "time", SimpleNamespace(perf_counter=lambda: clock[0]))
    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    request, *_ = _request_with_over_allowance({5})
    _get_scheduler("cpsat").solve(replace(request, top_n=top_n, time_budget_s=budget))
    return given


def test_the_retry_shares_the_small_budget_like_a_normal_pass(monkeypatch):
    # 2.8s left after a 0.2s dead end affords one pass, so the retry gets all of it.
    given = _attempts(monkeypatch, budget=3.0, top_n=3, first_cost=0.2)

    assert given[0][0] and not given[1][0]
    assert given[1][1] == pytest.approx(2.8)


def test_the_last_affordable_pass_holds_back_the_retry_reserve(monkeypatch):
    # Under a small budget the pass with divisor 1 is the last, though not the top_n-th.
    given = _attempts(monkeypatch, budget=3.8, top_n=3, first_cost=0.0)

    assert given[0] == (True, pytest.approx(2.0))


def test_the_reserve_is_at_least_one_pass_floor(monkeypatch):
    # 10% of 8s is below the floor; the dead end at the deadline leaves the full floor.
    given = _attempts(monkeypatch, budget=8.0, top_n=1, first_cost=6.0)

    assert given[0] == (True, pytest.approx(6.0))
    assert given[1] == (False, pytest.approx(2.0))


def test_the_reserve_never_pushes_the_first_attempt_under_the_floor(monkeypatch):
    given = _attempts(monkeypatch, budget=3.0, top_n=1, first_cost=0.0)

    assert given[0] == (True, pytest.approx(2.0))
