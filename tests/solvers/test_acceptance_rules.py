"""Acceptance rules of the local search's move loop (#126)."""

from __future__ import annotations

import hashlib
import json
import random

import pytest
from test_search_speedups import _request

from terminliste.solvers import local_search as ls
from terminliste.solvers.acceptance import AcceptanceSpec
from terminliste.solvers.grid import coerce_value, resolve
from terminliste.solvers.settings import LocalSearchSettings

# Digest of the schedules, move counts and scores two seeds give with the annealing rule, taken
# on main at f387c99 without the seam (the same digest comes out of that tree and of this one). The settings the seam does not touch
# are pinned below, including the team swap off, since an operator's own behaviour is part of what the digest
# covers (#151 changed it). Supported Pythons: the digest is the same on 3.11, 3.12 and 3.13. It
# changes only when the annealing rule or the search it drives changes on purpose (the
# Metropolis test, the cooling, an RNG draw in `_anneal`) or when something the pinned settings
# cannot pin does (the restarts' starting schedule, #140). To print a new one:
#   python -c "import sys; sys.path[:0]=['tests','tests/solvers','.']; import test_acceptance_rules as t; print(t.default_digest())"
_DEFAULT_DIGEST = "9241d0a58fb94ac1d5a7d5a948a3bd7071d5f0923f82c698f3a896e78c6e881c"


_PINNED = {
    "operator_base_weights": (0.48, 0.17, 0.13, 0.0, 0.13, 0.09),
    "random_draw_share": 0.5,
    "pattern_start": False,
}


def _solve(seed: int = 7, iterations: int = 1_500, **settings):
    scheduler = ls.LocalSearchScheduler(
        LocalSearchSettings.from_overrides({**_PINNED, "restarts": 2, "workers": 1, **settings})
    )
    result = scheduler.solve(_request(seed=seed, iterations=iterations, time_budget_s=1.0))
    return (
        [c.assignment() for c in result.candidates],
        result.iterations,
        [c.score.sort_key for c in result.candidates],
    )


def _rounded(value):
    """Scores to six places: Python 3.12 sums floats with compensated summation, so a final
    `evaluate` differs from 3.11's in the last bit while the search itself is identical."""
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [_rounded(v) for v in value]
    return value


def default_digest() -> str:
    out = []
    for seed in (7, 8):
        assignments, moves, keys = _solve(seed)
        out += [assignments, moves, _rounded(keys)]
    return hashlib.sha256(json.dumps(out, default=str, sort_keys=True).encode()).hexdigest()


def test_the_default_rule_gives_the_schedule_it_gave_before_the_seam():
    assert default_digest() == _DEFAULT_DIGEST


@pytest.mark.parametrize("workers", [2, 4])
def test_the_default_schedule_does_not_depend_on_the_worker_count(workers):
    assert _solve(workers=workers) == _solve(workers=1)


@pytest.mark.parametrize(
    "settings",
    [
        {"acceptance": "late_acceptance", "history_length": 50},
        {"acceptance": "step_counting", "history_length": 50},
    ],
    ids=["late_acceptance", "step_counting"],
)
def test_each_rule_is_deterministic_and_runs_the_requested_moves(settings):
    first = _solve(**settings)
    assert first == _solve(**settings)
    # The same exact move count as the default: the rule changes decisions, not pacing.
    assert first[1] == _solve()[1]


@pytest.mark.parametrize("kind", ["late_acceptance", "step_counting"])
def test_a_history_rule_differs_from_annealing(kind):
    assert _solve(acceptance=kind, history_length=50)[0] != _solve()[0]


def test_late_acceptance_compares_with_the_cost_a_history_length_ago():
    rule = AcceptanceSpec("late_acceptance", history_length=2).build(0.5, 0.05, 10.0)
    rng = random.Random(0)
    # History starts at the initial cost 10: a worse move is taken only up to that.
    assert rule.accept(1.0, 11.0, 10.0, 0.5, rng) is False
    rule.settle(10.0, False)
    assert rule.accept(-3.0, 7.0, 10.0, 0.5, rng) is True
    rule.settle(7.0, True)
    # Slot 0 now holds 10, slot 1 still 10; after slot 1 is refilled with 7, slot 0 (10) is next.
    assert rule.accept(2.0, 9.0, 7.0, 0.5, rng) is True
    rule.settle(9.0, False)
    # Slot 0 now holds 9, so 12 is rejected.
    assert rule.accept(3.0, 12.0, 9.0, 0.5, rng) is False
    assert rule.accept(float("inf"), float("inf"), 9.0, 0.5, rng) is False


def test_step_counting_refreshes_its_bound_every_history_length_moves():
    rule = AcceptanceSpec("step_counting", history_length=3).build(0.5, 0.05, 10.0)
    rng = random.Random(0)
    assert rule.accept(0.5, 10.5, 10.0, 0.5, rng) is False
    rule.settle(8.0, True)
    rule.settle(8.0, False)
    assert rule.accept(1.5, 9.5, 8.0, 0.5, rng) is True  # still bound 10
    rule.settle(9.5, False)  # third move: bound becomes 9.5
    assert rule.accept(1.0, 10.5, 9.5, 0.5, rng) is False
    rule.rebase(-1.0)
    assert rule.accept(0.5, 9.0, 8.5, 0.5, rng) is False  # bound is now 8.5
    assert rule.accept(0.0, 8.5, 8.5, 0.5, rng) is True


def test_history_rules_draw_no_random_numbers():
    for kind in ("late_acceptance", "step_counting"):
        rule = AcceptanceSpec(kind, history_length=5).build(0.5, 0.05, 0.0)
        rng = random.Random(1)
        state = rng.getstate()
        rule.accept(1.0, 1.0, 0.0, 0.5, rng)
        assert rng.getstate() == state


@pytest.mark.parametrize(
    "overrides",
    [
        {"acceptance": "tabu"},
        {"history_length": 0},
        {"history_length": 2.5},
    ],
)
def test_invalid_acceptance_settings_are_refused(overrides):
    with pytest.raises(ValueError):
        LocalSearchSettings.from_overrides(overrides)


def test_the_grid_rig_sweeps_the_acceptance_fields():
    cls = LocalSearchSettings
    assert coerce_value(cls, "acceptance", "late_acceptance") == "late_acceptance"
    assert coerce_value(cls, "history_length", "1e2") == 100
    with pytest.raises(ValueError):
        coerce_value(cls, "acceptance", 3)
    for bad in ({"history_length": 0}, {"acceptance": "tabu"}):
        with pytest.raises(ValueError):
            resolve("local", bad)
    cell = resolve("local", {"acceptance": "step_counting"})
    assert cell["acceptance"] == "step_counting"
