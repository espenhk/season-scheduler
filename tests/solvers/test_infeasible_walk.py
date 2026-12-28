"""The infeasible walk of the local search (#127)."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import timedelta

import pytest
from test_replan_frozen import FREEZE, _spec
from test_replan_frozen import _request as _replan_request
from test_search_speedups import _request

from terminliste.model.calendar import build_calendar, calendars_by_competition
from terminliste.replan import check_frozen
from terminliste.scoring.base import HARD_PENALTY, ScheduleIndex
from terminliste.scoring.incremental import DeltaScorer
from terminliste.solvers import local_search as ls
from terminliste.solvers.acceptance import AcceptanceSpec, PenaltyWalk, WalkSpec
from terminliste.solvers.settings import LocalSearchSettings

WALK = {
    "infeasible_walk": True,
    "infeasible_operators": "all",
    "infeasible_temperature_scale": 20.0,
}


def _solve(seed: int = 7, iterations: int = 1_500, workers: int = 1, **settings):
    scheduler = ls.LocalSearchScheduler(
        LocalSearchSettings.from_overrides({"restarts": 2, "workers": workers, **settings})
    )
    result = scheduler.solve(_request(seed=seed, iterations=iterations, time_budget_s=1.0))
    return (
        [c.assignment() for c in result.candidates],
        result.iterations,
        [c.score.sort_key for c in result.candidates],
    )


def test_the_walk_is_off_by_default_and_off_changes_nothing():
    assert LocalSearchSettings().infeasible_walk is False
    assert _solve() == _solve(
        infeasible_walk=False, infeasible_operators="all", infeasible_temperature_scale=50.0
    )


def test_the_walk_changes_the_search_and_is_deterministic_at_any_worker_count():
    first = _solve(**WALK)
    assert first == _solve(**WALK)
    assert first == _solve(workers=2, **WALK)
    assert first[1] == _solve()[1]
    assert first[0] != _solve()[0]


def test_a_returned_option_is_feasible_when_the_pruned_search_finds_one():
    for seed in (7, 8):
        pruned = _solve(seed)
        walked = _solve(seed, **WALK)
        assert pruned[2][0][0] == 0  # sort_key leads with the hard-violation count
        assert walked[2][0][0] == 0


def _anneal_from_feasible(
    walk: WalkSpec, iterations: int = 600, temperature: float | None = None, seed: int = 3
):
    request = _request(seed=7, iterations=1_500, time_budget_s=1.0)
    request = replace(request, slot_plans=None)
    scheduler = ls.LocalSearchScheduler(
        LocalSearchSettings.from_overrides({"restarts": 1, "workers": 1})
    )
    from terminliste.model.calendar import build_calendar, calendars_by_competition
    from terminliste.solvers.base import resolve_slot_plans

    calendar = build_calendar(request.world, request.season)
    by_competition = calendars_by_competition(calendar, request.competitions)
    request = replace(request, slot_plans=resolve_slot_plans(request, calendar))
    job = ls._RestartJob(
        restart=0,
        restarts=1,
        seed=7,
        budget_s=1.0,
        iterations=1_500,
        start_temperature=scheduler.start_temperature,
        end_temperature=scheduler.end_temperature,
        base_weights=scheduler.operator_base_weights,
    )
    outcome = ls._run_restart(request, calendar, by_competition, job)
    state = [replace(m) for m in outcome.working]
    assert DeltaScorer(state, request.constraints, request.ctx).hard_count == 0
    best, done, _ = ls._anneal(
        state,
        outcome.pinned,
        request,
        by_competition,
        seed=seed,
        budget_s=1.0,
        start_temperature=temperature or 0.5,
        end_temperature=temperature or 0.05,
        iterations=iterations,
        walk=walk,
    )
    return best, request, outcome


def test_a_walk_that_ends_infeasible_returns_the_best_feasible_state(monkeypatch):
    # A hot run and no pruned stretch: the walk ends in infeasible territory.
    walk = WalkSpec(True, "all", 2.0)
    accepted = []
    keep = DeltaScorer.accept
    monkeypatch.setattr(
        DeltaScorer, "accept", lambda self: (accepted.append(self.proposed_hard), keep(self))[1]
    )
    # Where a run that accepts everything happens to stop depends on the seed; this one
    # stops infeasible.
    best, request, outcome = _anneal_from_feasible(walk, temperature=1e5, seed=1)
    assert accepted[-1] > 0 and sum(h > 0 for h in accepted) > 20
    scorer = DeltaScorer(best, request.constraints, request.ctx)
    start = DeltaScorer([replace(m) for m in outcome.working], request.constraints, request.ctx)
    assert scorer.hard_count == 0
    assert scorer.cost <= start.cost


def test_the_scorer_reports_hard_violations_of_a_proposal_without_pruning():
    best, request, _ = _anneal_from_feasible(WalkSpec())
    scorer = DeltaScorer(best, request.constraints, request.ctx)
    assert scorer.hard_count == 0 and scorer.cost < HARD_PENALTY / 2
    rng = random.Random(1)
    seen = 0
    for _ in range(400):
        index = rng.randrange(len(best))
        match = best[index]
        before = match.date
        match.date = before + timedelta(days=rng.choice([-2, -1, 1, 2]))
        cost, _ids = scorer.propose([index], prune=False)
        full = sum(
            c.evaluate(ScheduleIndex(best), request.ctx).count
            for c in request.constraints
            if c.kind == "hard"
        )
        assert scorer.proposed_hard == full
        assert math.isfinite(cost)  # not the pruned infinity
        seen += full > 0
        match.date = before
        scorer.reject()
    assert seen > 0


def test_pruning_still_reports_the_count_but_returns_infinity():
    best, request, _ = _anneal_from_feasible(WalkSpec())
    scorer = DeltaScorer(best, request.constraints, request.ctx)
    for index, match in enumerate(best):
        before = match.date
        match.date = before + timedelta(days=1)
        cost, _ = scorer.propose([index], prune=True)
        broke = scorer.proposed_hard > 0
        match.date = before
        scorer.reject()
        if broke:
            assert cost == float("inf")
            return
    pytest.fail("no one-day shift broke a hard rule")


def test_the_weight_adapts_once_per_stretch_and_stays_in_bounds():
    walk = PenaltyWalk(WalkSpec(True))
    stretch = WalkSpec.STRETCH
    assert walk.weight == WalkSpec.START
    for _ in range(stretch - 1):
        walk.settle(1)
    assert walk.weight == WalkSpec.START  # not mid-stretch
    walk.settle(1)
    assert walk.weight == pytest.approx(WalkSpec.START * WalkSpec.FACTOR)
    for _ in range(stretch):  # a mixed stretch leaves it alone
        walk.settle(len(str(_)) % 2)
    assert walk.weight == pytest.approx(WalkSpec.START * WalkSpec.FACTOR)
    for _ in range(100 * stretch):
        walk.settle(2)
    assert walk.weight == WalkSpec.HIGH
    for _ in range(100 * stretch):
        walk.settle(0)
    assert walk.weight == WalkSpec.LOW


def test_the_walk_prices_a_violation_at_its_weight_and_leaves_a_feasible_cost_alone():
    walk = PenaltyWalk(WalkSpec(True))
    assert walk.cost(-300.0, 0) == -300.0
    assert walk.cost(2 * HARD_PENALTY - 300.0, 2) == pytest.approx(-300.0 + 2 * WalkSpec.START)
    assert walk.cost(float("inf"), 1) == float("inf")


def test_the_operator_set_share_and_temperature_scale():
    walk = PenaltyWalk(WalkSpec(True, "partial", 0.5, 4.0))
    assert walk.may_add_violations(4) and walk.may_add_violations(5)
    assert not walk.may_add_violations(0) and not walk.may_add_violations(1)
    assert walk.active(0.4) and not walk.active(0.6)
    assert walk.temperature(0.25, 0, 0) == 0.25
    assert walk.temperature(0.25, 1, 0) == 1.0 and walk.temperature(0.25, 0, 2) == 1.0
    assert PenaltyWalk(WalkSpec(True, "all")).may_add_violations(0)
    assert not PenaltyWalk(WalkSpec(True, "coarse")).may_add_violations(2)


def test_every_decision_while_the_walk_is_active_is_priced_by_the_walk(monkeypatch):
    """From an infeasible state, a repair by any operator reaches the rule at the walk's
    weight, not at the scorer's 10000 per violation (which accepts it at any soft loss)."""
    best, request, _ = _anneal_from_feasible(WalkSpec())
    scorer = DeltaScorer(best, request.constraints, request.ctx)
    rng = random.Random(2)
    for _ in range(2000):
        index = rng.randrange(len(best))
        before = best[index].date
        best[index].date = before + timedelta(days=rng.choice([-1, 1]))
        scorer.propose([index], prune=False)
        if scorer.proposed_hard:
            break
        best[index].date = before
        scorer.reject()
    assert scorer.proposed_hard
    start = [replace(m) for m in best]  # the state with one violation

    deltas, repairs = [], []
    rule_class = type(AcceptanceSpec().build(1, 1, 0))
    keep_propose, keep_accept = DeltaScorer.propose, rule_class.accept

    def spy_propose(self, changed, prune=False):
        result = keep_propose(self, changed, prune)
        repairs.append(self.proposed_hard < self.hard_count)
        return result

    def spy_accept(self, delta, new_cost, current_cost, temperature, rng):
        deltas.append(delta)
        return keep_accept(self, delta, new_cost, current_cost, temperature, rng)

    monkeypatch.setattr(DeltaScorer, "propose", spy_propose)
    monkeypatch.setattr(rule_class, "accept", spy_accept)
    calendars = calendars_by_competition(
        build_calendar(request.world, request.season), request.competitions
    )
    ls._anneal(
        start,
        set(),
        request,
        calendars,
        seed=5,
        budget_s=1.0,
        start_temperature=0.5,
        end_temperature=0.05,
        iterations=400,
        walk=WalkSpec(True, "partial", 0.9),
    )
    during = deltas[: int(0.8 * len(deltas))]
    assert any(repairs[: len(during)]), "no repair was proposed during the walk"
    assert all(d == float("inf") or abs(d) < HARD_PENALTY / 2 for d in during)


def test_an_off_spec_builds_no_walk():
    assert WalkSpec().build() is None
    assert WalkSpec(True).build() is not None


def test_the_polish_phase_stays_pruned(monkeypatch):
    seen = []
    keep = ls._anneal
    monkeypatch.setattr(
        ls, "_anneal", lambda *a, **k: (seen.append(k.get("walk")), keep(*a, **k))[1]
    )
    _solve(**WALK)
    assert seen[-1] is None or not seen[-1].enabled
    assert any(w is not None and w.enabled for w in seen)


@pytest.mark.parametrize(
    "overrides",
    [
        {"infeasible_walk": 1},
        {"infeasible_operators": "shift"},
        {"infeasible_share": 1.0},
        {"infeasible_share": 0.0},
        {"infeasible_temperature_scale": 0.0},
        {"infeasible_walk": True, "acceptance": "late_acceptance"},
    ],
)
def test_invalid_walk_settings_are_refused(overrides):
    with pytest.raises(ValueError):
        LocalSearchSettings.from_overrides(overrides)


def test_a_replan_with_the_walk_on_never_moves_a_frozen_match():
    base = (
        ls.LocalSearchScheduler(LocalSearchSettings.from_overrides({"restarts": 1, "workers": 1}))
        .solve(_replan_request())
        .best.matches
    )
    spec = _spec(list(base))
    scheduler = ls.LocalSearchScheduler(
        LocalSearchSettings.from_overrides({"restarts": 2, "workers": 1, **WALK})
    )
    revised = scheduler.solve(_replan_request(spec)).best.matches
    assert check_frozen(spec, revised) == []
    assert any(m.date < FREEZE for m in revised)


def test_the_default_acceptance_spec_is_untouched_by_the_walk_fields():
    assert LocalSearchSettings().acceptance_spec() == AcceptanceSpec()


def test_the_walk_diagnosis_script_prints_its_operator_table_on_the_small_world(
    capsys, monkeypatch
):
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "diagnose_infeasible_walk",
        Path(__file__).resolve().parents[2] / "scripts" / "diagnose_infeasible_walk.py",
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # its dataclass looks the module up
    spec.loader.exec_module(module)
    module.main(["--world", "small", "--seeds", "1", "--iterations", "300", "--scale", "0,10"])
    out = capsys.readouterr().out
    assert "walk off" in out and "temperature x10" in out
    assert out.count("operator ") == 2 and "round swap" in out
    assert "soft change of the" in out and "median" in out
