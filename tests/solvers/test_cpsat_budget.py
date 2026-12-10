"""How CP-SAT splits its time budget over the passes that each produce an option (#87)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request, _get_scheduler

pytestmark = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _allowances(monkeypatch, budget, top_n, setup_s=0.0):
    """The time each pass is given, on a clock only the passes advance: every
    pass spends its whole allowance and finds nothing but a conflict to resume from.
    setup_s is the time between the solve starting and its first pass."""
    from terminliste.solvers import cpsat

    clock = [0.0]
    given: list[float] = []

    def run_pass(*args):
        deadline, learned = args[5], args[-1]
        given.append(deadline - clock[0])
        clock[0] = deadline
        learned.append(None)
        return None

    calls = [0]

    def perf_counter():
        calls[0] += 1
        if calls[0] == 2:
            clock[0] += setup_s
        return clock[0]

    monkeypatch.setattr(cpsat, "time", SimpleNamespace(perf_counter=perf_counter))
    monkeypatch.setattr(cpsat, "_run_pass", run_pass)
    result = _get_scheduler("cpsat").solve(_cpsat_request(top_n=top_n, budget=budget))
    return given, [n for n in result.notes if "options attempted" in n]


def test_a_budget_too_small_to_split_goes_to_the_first_pass(monkeypatch):
    given, notes = _allowances(monkeypatch, budget=3.0, top_n=3)

    assert given == [3.0]
    assert len(notes) == 1 and notes[0].startswith("1 of 3 options attempted")


def test_a_budget_for_some_of_the_passes_is_split_over_those(monkeypatch):
    given, notes = _allowances(monkeypatch, budget=5.0, top_n=3)

    assert given == [2.5, 2.5]
    assert len(notes) == 1 and notes[0].startswith("2 of 3 options attempted")


def test_setup_time_does_not_cost_an_exact_multiple_of_the_floor_a_pass(monkeypatch):
    given, notes = _allowances(monkeypatch, budget=6.0, top_n=3, setup_s=0.004)

    assert len(given) == 3
    assert all(1.9 < g < 2.0 for g in given)
    assert notes == []


def test_a_budget_for_every_pass_is_split_evenly_without_a_note(monkeypatch):
    given, notes = _allowances(monkeypatch, budget=12.0, top_n=3)

    assert given == [4.0, 4.0, 4.0]
    assert notes == []


def test_a_small_budget_still_solves_instead_of_returning_at_once():
    """The size note is written after the first Level 1 solve, so it shows one ran;
    whether an option comes out of so little time is up to the solver."""
    result = _get_scheduler("cpsat").solve(_cpsat_request(top_n=3, budget=3.0))

    assert any("level 1" in n and "variables" in n for n in result.notes), result.notes
    assert not any("pass 0: time budget ran out" in n for n in result.notes), result.notes
