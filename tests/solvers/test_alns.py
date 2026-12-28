"""`--solver alns`: fix-and-optimise on the annealer's options (#101).

The backend contract is in `test_solver_contract.py` and the frozen-match rules in
`test_replan_frozen.py`, both parametrised over `alns`; this file holds what is particular to it.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import factories as f
import pytest
from test_solver_contract import HAS_ORTOOLS, _cpsat_request, _get_scheduler

from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.soft import SeasonStartFinish
from terminliste.solvers import AlnsSettings, cpsat, get_scheduler, parse_solver_names
from terminliste.solvers import alns as alns_module
from terminliste.solvers.base import SolverUnavailableError
from terminliste.solvers.settings import LocalSearchSettings

REPO = Path(__file__).resolve().parents[2]
ITERATIONS = 2_500

needs_ortools = pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")


def _request(**changes):
    return dataclasses.replace(_cpsat_request(top_n=2), seed=7, iterations=ITERATIONS, **changes)


def _fingerprint(result) -> str:
    cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]
    return hashlib.md5(json.dumps(cells).encode()).hexdigest()


def test_alns_is_a_named_solver_with_its_own_validated_settings():
    assert parse_solver_names(["local,alns"]) == ["local", "alns"]
    assert AlnsSettings.from_overrides({"sub_solve_s": 0.5}).sub_solve_s == 0.5
    with pytest.raises(ValueError, match="unknown AlnsSettings"):
        AlnsSettings.from_overrides({"nope": 1})
    for bad in (
        {"anneal_share": 1.0},
        {"neighbourhoods": ("window",)},
        {"sub_solve_s": 0},
        {"max_sub_solves": 0},
    ):
        with pytest.raises(ValueError):
            AlnsSettings.from_overrides(bad)


def test_without_ortools_alns_says_so(monkeypatch):
    monkeypatch.setitem(sys.modules, "ortools", None)
    monkeypatch.setitem(sys.modules, "ortools.sat", None)
    monkeypatch.setitem(sys.modules, "ortools.sat.python", None)

    with pytest.raises(SolverUnavailableError, match="OR-Tools"):
        get_scheduler("alns").solve(_request())


@needs_ortools
def test_the_same_seed_and_iterations_give_the_same_schedule():
    first = _get_scheduler("alns").solve(_request())
    second = _get_scheduler("alns").solve(_request())

    assert first.candidates and _fingerprint(first) == _fingerprint(second)
    assert first.iterations == second.iterations > 0


@needs_ortools
def test_deterministic_runs_agree_across_hash_seeds():
    script = (
        "import dataclasses, hashlib, json, sys\n"
        f"sys.path[:0] = [{str(REPO / 'tests' / 'solvers')!r}, {str(REPO / 'tests')!r}, {str(REPO)!r}]\n"
        "from test_solver_contract import _cpsat_request, _get_scheduler\n"
        f"request = dataclasses.replace(_cpsat_request(top_n=2), seed=7, iterations={ITERATIONS})\n"
        "result = _get_scheduler('alns').solve(request)\n"
        "cells = [sorted((k, str(v)) for k, v in c.assignment().items()) for c in result.candidates]\n"
        "print(hashlib.md5(json.dumps(cells).encode()).hexdigest())\n"
    )
    prints = set()
    for hash_seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        done = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        prints.add(done.stdout.strip().splitlines()[-1])

    assert len(prints) == 1


@needs_ortools
def test_no_option_scores_below_the_annealed_option_it_started_from():
    request = _request()
    result = _get_scheduler("alns").solve(request)
    anneal = dataclasses.replace(
        request, iterations=round(ITERATIONS * AlnsSettings().anneal_share)
    )
    annealed = {c.seed: c for c in get_scheduler("local").solve(anneal).candidates}

    assert result.candidates
    for candidate in result.candidates:
        assert candidate.score.sort_key <= annealed[candidate.seed].score.sort_key


def _capture_sub_solver(request, settings=None):
    """Run the annealing phase and build phase 2's state without running its loop."""
    holder = {}
    real_run = alns_module._SubSolver.run

    def capture(self, wall_started):
        holder["solver"] = self

    alns_module._SubSolver.run = capture
    try:
        scheduler = get_scheduler("alns", settings)
        scheduler.solve(request)
    finally:
        alns_module._SubSolver.run = real_run
    return scheduler, holder["solver"]


@needs_ortools
def test_an_option_the_full_score_does_not_favour_keeps_its_annealed_schedule():
    """The search cost leaves out the kickoff rules, so the last word is the full score."""
    request = _request()
    scheduler, solver = _capture_sub_solver(request)
    option = solver.options[0]
    before = list(option.candidate.matches)
    option.accepted = 1
    option.start_key = (-1, 0.0)

    scheduler._finish(option, request, scheduler.last_audit)

    assert option.candidate.matches == before
    assert scheduler.last_audit.reverted_options == 1


def _state(option):
    return [
        (m.home_team, m.away_team, m.date, m.venue, m.round_index, m.slot) for m in option.working
    ]


def _pairings(option):
    return Counter(
        (m.competition_id, m.leg, frozenset((m.home_team, m.away_team))) for m in option.working
    )


@needs_ortools
@pytest.mark.parametrize("name", ["worst", "club"])
def test_a_neighbourhood_touches_only_what_it_frees_and_leaves_a_complete_schedule(
    name, monkeypatch
):
    checked = []
    real_step = alns_module._SubSolver._step
    freed_of = {}
    for hook in ("_worst", "_club"):
        original = getattr(alns_module._SubSolver, hook)

        def recorded(self, option, count, original=original):
            freed = original(self, option, count)
            freed_of["last"] = set(freed)
            return freed

        monkeypatch.setattr(alns_module._SubSolver, hook, recorded)

    def step(self, option, step_name, count, seconds):
        before, pairings = _state(option), _pairings(option)
        result = real_step(self, option, step_name, count, seconds)
        after = _state(option)
        freed = freed_of.pop("last", set())
        checked.append(len(freed))
        assert [a for i, a in enumerate(after) if i not in freed] == [
            b for i, b in enumerate(before) if i not in freed
        ]
        assert _pairings(option) == pairings
        assert all(m.slot.contains(m.date) for m in option.working)
        return result

    monkeypatch.setattr(alns_module._SubSolver, "_step", step)
    result = get_scheduler("alns", {"neighbourhoods": (name,), "max_sub_solves": 8}).solve(
        _request()
    )

    assert any(checked), "the neighbourhood never freed anything"
    for candidate in result.candidates:
        competitions = {c.id: c for c in _cpsat_request().competitions}
        for competition_id, competition in competitions.items():
            placed = [m for m in candidate.matches if m.competition_id == competition_id]
            assert len(placed) == competition.total_matches


@needs_ortools
def test_orientation_flips_both_legs_together_and_updates_the_venue(monkeypatch):
    scheduler, solver = _capture_sub_solver(_request())
    option = solver.options[0]
    lg_rounds = {lg.id: lg.rounds for lg in solver.problem.leagues}
    indexes = next(
        v
        for _, v in sorted(option.by_pairing.items(), key=lambda kv: kv[1])
        if len(v) == 2
        and all(
            0 < option.working[i].round_index < lg_rounds[option.working[i].competition_id] - 1
            for i in v
        )
    )
    first, second = (option.working[i] for i in indexes)
    hosts = (first.home_team, second.home_team)
    flexible = solver._flexible(option, set(indexes))
    assert set(flexible) == set(indexes)
    # Reward the flipped orientation so the repair must take it.
    solver._orientation_terms = lambda o, flips: (
        lambda model, flipped, placed, days: [(10_000, flipped[flips[indexes[0]]])]
    )
    solver._club = lambda o, count: set(indexes)
    # Keep whatever the model does, so the flip is seen whatever the scorer thinks of it.
    monkeypatch.setattr(alns_module, "_EPSILON", -1e18)
    solver._step(option, "club", 0, 1.0)

    assert (first.home_team, second.home_team) == hosts[::-1]
    assert first.venue == solver.problem.world.team(first.home_team).home_venue
    assert second.venue == solver.problem.world.team(second.home_team).home_venue


@needs_ortools
def test_a_sub_solve_that_only_the_model_likes_is_not_kept(monkeypatch):
    """CP-SAT's objective is not the judge: a step the scorer prices higher is undone."""
    request = _request()
    scheduler = get_scheduler("alns", {"max_sub_solves": 6})
    # Make every step look bad to the scorer by refusing every improvement.
    monkeypatch.setattr(alns_module, "_EPSILON", 1e18)
    result = scheduler.solve(request)
    annealed = get_scheduler("local").solve(
        dataclasses.replace(request, iterations=round(ITERATIONS * AlnsSettings().anneal_share))
    )

    assert scheduler.last_audit.improved == 0
    assert {c.seed: c.assignment() for c in result.candidates} == {
        c.seed: c.assignment() for c in annealed.candidates
    }


@needs_ortools
def test_progress_is_reported_once_per_sub_solve():
    updates = []
    scheduler = get_scheduler("alns", {"max_sub_solves": 5})
    scheduler.solve(_request(progress=updates.append))

    audit = scheduler.last_audit
    mine = [u for u in updates if u.total_iterations == 5]
    assert len(mine) == audit.sub_solves + audit.skipped_empty > 0
    assert [u.iterations for u in mine] == list(range(1, len(mine) + 1))


@needs_ortools
def test_the_notes_count_what_the_sub_solves_did():
    result = get_scheduler("alns", {"max_sub_solves": 5}).solve(_request())

    note = next(n for n in result.notes if str(n).startswith("alns:") and "sub-solves" in n)
    assert "improved the score" in note and "only raised CP-SAT's objective" in note


@needs_ortools
def test_relax_min_rest_is_ignored_with_a_note():
    result = get_scheduler("alns", {"max_sub_solves": 2}).solve(_request(relax_min_rest=True))

    assert [n for n in result.notes if "relax_min_rest is ignored" in n]


@needs_ortools
def test_the_cpsat_passes_build_no_flip_variables():
    from ortools.sat.python import cp_model

    from terminliste.model.calendar import build_calendar
    from terminliste.solvers.base import resolve_slot_plans
    from terminliste.solvers.cpsat import _build_level_two, _LevelOneSolution, _place, _Problem

    request = _cpsat_request()
    calendar = build_calendar(request.world, request.season)
    problem = _Problem(request, calendar, resolve_slot_plans(request, calendar))
    solution = _LevelOneSolution(
        slot_of={(lg.id, r): r for lg in problem.leagues for r in range(lg.rounds)},
        flipped={(lg.id, frozenset(pair)): False for lg in problem.leagues for pair in lg.pairs},
    )
    placed, error = _place(problem, solution)
    assert error is None
    built = _build_level_two(cp_model, problem, placed, [], relax=False)

    assert all(item.flip_group is None for item in placed)
    assert not [v for v in built.model.Proto().variables if v.name.startswith("flip_")]


def test_the_annealing_phase_uses_the_local_search_defaults_bar_the_workers():
    assert LocalSearchSettings.from_overrides({"workers": None}) == LocalSearchSettings()


@needs_ortools
def test_a_sub_solve_at_its_limit_never_comes_back_below_the_incumbent():
    """The incumbent is hinted in full and bounds the objective, so a solve cut short by its
    limit returns the incumbent or better in CP-SAT's own objective."""
    scheduler = get_scheduler("alns", {"max_sub_solves": 40, "sub_solve_s": 0.01})
    scheduler.solve(_request())

    audit = scheduler.last_audit
    assert audit.at_limit > 0, "no sub-solve hit its limit; the test would prove nothing"
    assert audit.worse == 0


def test_restarts_reach_the_annealer():
    assert AlnsSettings.from_overrides({"restarts": 2}).restarts == 2
    with pytest.raises(ValueError):
        AlnsSettings.from_overrides({"restarts": 0})


@needs_ortools
def test_the_alns_benchmark_script_reports_the_pairing_and_the_audit(capsys):
    import importlib.util

    spec = importlib.util.spec_from_file_location("bench_alns", REPO / "scripts" / "bench_alns.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    script.main(["--world", "small", "--seeds", "1,2", "--iterations", "1500", "--top-n", "1"])

    out = capsys.readouterr().out
    assert "alns - local:" in out and "sub_solves" in out and "worse 0" in out


@needs_ortools
def test_orientation_terms_price_season_start_finish_as_the_scorer_does():
    """For every combination of flipped pairings, the model's terms move by what the
    scorer's `season_start_finish` total moves by (#189)."""
    from ortools.sat.python import cp_model

    world, competition, matches = _double_round_robin()
    rule = SeasonStartFinish(competitions=[competition], exempt=frozenset({"t3"}))
    by_team: dict[str, list[int]] = {}
    by_pairing: dict[frozenset, list[int]] = {}
    for i, match in enumerate(matches):
        by_pairing.setdefault(frozenset((match.home_team, match.away_team)), []).append(i)
        for team in (match.home_team, match.away_team):
            by_team.setdefault(team, []).append(i)
    flexible = {i: key for key, indexes in by_pairing.items() for i in indexes}
    solver = SimpleNamespace(
        problem=SimpleNamespace(prices=cpsat._Prices([rule], [competition]), world=world),
        _away_pairs=lambda model, placed, days: [],
    )
    terms = alns_module._SubSolver._orientation_terms(
        solver, SimpleNamespace(working=matches, by_team=by_team), flexible
    )
    ctx = EvalContext(world=world, season=f.season(), travel=None)

    def priced(flipped: tuple[bool, ...]) -> tuple[float, float]:
        model = cp_model.CpModel()
        flips = {key: model.NewBoolVar("") for key in by_pairing}
        for literal, value in zip(flips.values(), flipped, strict=True):
            model.Add(literal == value)
        model.Maximize(sum(w * lit for w, lit in terms(model, flips, [], {})))
        solver_ = cp_model.CpSolver()
        assert solver_.Solve(model) == cp_model.OPTIMAL
        turned = {key for key, value in zip(by_pairing, flipped, strict=True) if value}
        played = [
            m.model_copy(update={"home_team": m.away_team, "away_team": m.home_team})
            if flexible[i] in turned
            else m
            for i, m in enumerate(matches)
        ]
        scored = evaluate(played, [rule], ctx).soft_total
        return solver_.ObjectiveValue(), cpsat._scaled(scored)

    model_base, score_base = priced((False,) * len(by_pairing))
    seen = set()
    for flipped in itertools.product((False, True), repeat=len(by_pairing)):
        model_value, score = priced(flipped)
        assert model_value - model_base == score - score_base, flipped
        seen.add(score)
    assert len(seen) > 1


def _double_round_robin():
    """Four teams, six match days: round 4-6 repeats round 1-3 with sides swapped."""
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(4)]
    competition = f.competition("comp", [t.id for t in teams], weights={"season_start_finish": 8.0})
    world = f.world(
        [f.club(f"c{i}", [t]) for i, t in enumerate(teams)], [f.venue("v1")], [competition]
    )
    first_leg = [
        [("t0", "t1"), ("t2", "t3")],
        [("t2", "t0"), ("t3", "t1")],
        [("t0", "t3"), ("t1", "t2")],
    ]
    rounds = first_leg + [[(away, home) for home, away in pairs] for pairs in first_leg]
    matches = [
        f.match("comp", home, away, date(2026, 6, 1 + 4 * r), "v1", round_index=r)
        for r, pairs in enumerate(rounds)
        for home, away in pairs
    ]
    return world, competition, matches
