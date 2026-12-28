"""Partial round swap and partial team swap, and the random starting draw (#99)."""

from __future__ import annotations

import hashlib
import importlib.util
import random
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_search_speedups import _request

from terminliste.rounds.round_robin import generate_fixtures
from terminliste.solvers import LocalSearchScheduler, get_scheduler, greedy
from terminliste.solvers import local_search as ls
from terminliste.solvers.base import Candidate, divergence
from terminliste.solvers.settings import LocalSearchSettings
from terminliste.solvers.warm_start import start_fixtures

_BENCH = Path(__file__).resolve().parents[2] / "scripts" / "bench_scoring.py"
_OFF = {"operator_base_weights": (0.55, 0.20, 0.15, 0.10, 0.0, 0.0), "random_draw_share": 0.0}


def _load_bench():
    spec = importlib.util.spec_from_file_location("bench_scoring", _BENCH)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("bench_scoring", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module", params=[False, True], ids=["circle-draw", "random-draw"])
def state(request):
    return _load_bench().build_state(seed=5, random_draw=request.param)


def _assert_valid_double_round_robin(working) -> None:
    """Every team plays once per round, every pair once per leg with the legs
    mirrored, and each round's matches sit in one slot."""
    by_competition: dict[str, list] = {}
    for match in working:
        by_competition.setdefault(match.competition_id, []).append(match)
    for competition_id, matches in by_competition.items():
        teams = {t for m in matches for t in (m.home_team, m.away_team)}
        rounds: dict[int, list] = {}
        for match in matches:
            rounds.setdefault(match.round_index, []).append(match)
        for round_index, members in rounds.items():
            playing = [t for m in members for t in (m.home_team, m.away_team)]
            assert sorted(playing) == sorted(teams), (competition_id, round_index)
            assert len({m.slot for m in members}) == 1
            assert len({m.leg for m in members}) == 1
        legs = {m.leg for m in matches}
        per_leg = {
            leg: Counter(frozenset((m.home_team, m.away_team)) for m in matches if m.leg == leg)
            for leg in legs
        }
        for counts in per_leg.values():
            assert set(counts.values()) == {1}
            assert len(counts) == len(teams) * (len(teams) - 1) // 2
        first = {(m.home_team, m.away_team) for m in matches if m.leg == 1}
        second = {(m.away_team, m.home_team) for m in matches if m.leg == 2}
        assert first == second


def _only_partial_moves(state):
    request, working, pinned, calendars = state
    working = [ls.WorkingMatch(**{f: getattr(m, f) for f in m.__slots__}) for m in working]
    moves = ls._MoveSet(
        working, pinned, request, calendars, base_weights=(0.1, 0.0, 0.0, 0.0, 0.45, 0.45)
    )
    return working, pinned, moves


def test_any_sequence_of_partial_moves_leaves_a_valid_double_round_robin(state):
    working, pinned, moves = _only_partial_moves(state)
    pinned_before = {i: ls._snap(i, m) for i, m in enumerate(working) if m.key in pinned}
    rng = random.Random(8)
    renumbered = Counter()
    leagues = Counter()
    for step in range(1_500):
        before = [m.round_index for m in working]
        undo = moves.apply(rng)
        if undo is None:
            assert [m.round_index for m in working] == before
            continue
        if moves.last_operator >= 4:
            renumbered[moves.last_operator] += 1
            leagues[working[undo[0][0]].competition_id] += 1
        # Keep every other move and undo the rest, as the annealer's rejections do.
        if rng.random() < 0.5:
            ls._restore(working, undo)
        if step % 100 == 0:
            _assert_valid_double_round_robin(working)
    _assert_valid_double_round_robin(working)

    assert renumbered[4] > 20 and renumbered[5] > 20
    assert len(leagues) == 2
    assert {i: ls._snap(i, working[i]) for i in pinned_before} == pinned_before


def test_the_partial_moves_reach_new_pairing_structures_only_through_a_varied_draw():
    """On the circle draw the 12-team league's every round pair is one loop, so
    its partial round swap never fires; the 16-team league's does."""
    request, working, pinned, calendars = _load_bench().build_state(seed=5)
    working = [ls.WorkingMatch(**{f: getattr(m, f) for f in m.__slots__}) for m in working]
    moves = ls._MoveSet(
        working, pinned, request, calendars, base_weights=(0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    )
    rng = random.Random(2)
    moved = Counter()
    for _ in range(600):
        undo = moves.apply(rng)
        if undo:
            moved[working[undo[0][0]].competition_id] += 1
    sizes = Counter(m.competition_id for m in working if m.leg == 1 and m.round_index == 0)
    small, large = sorted(sizes, key=sizes.get)
    assert moved[large] > 0
    assert moved[small] == 0


def test_a_run_with_the_partial_moves_and_the_random_draw_off_is_pinned_to_its_options():
    """With the partial moves and the random draw off, the run keeps returning the
    same options; they are ordered by score after polishing."""
    scheduler = LocalSearchScheduler(restarts=2, workers=1, **_OFF)
    result = scheduler.solve(_request(seed=7, iterations=2_000, time_budget_s=1.0))
    fingerprint = sorted(sorted((m.key, str(m.date)) for m in c.matches) for c in result.candidates)
    # Change the hash only when the four-operator search is meant to change.
    assert hashlib.sha256(repr(fingerprint).encode()).hexdigest() == (
        "de97a91cc0e2864f137356e397ff530c146a6c4563a968ab211095d56ff0d66e"
    )


def test_the_default_run_differs_from_the_old_one_and_is_stable_for_a_seed():
    request = _request(seed=7, iterations=2_000, time_budget_s=1.0)

    def run(**overrides):
        result = LocalSearchScheduler(restarts=2, workers=1, **overrides).solve(request)
        return [c.assignment() for c in result.candidates]

    assert run() == run()
    assert run() != run(**_OFF)


def test_the_new_moves_do_not_break_the_worker_count_guarantee():
    request = _request(seed=3, iterations=1_200, time_budget_s=5.0)

    def run(workers):
        result = LocalSearchScheduler(restarts=4, workers=workers).solve(request)
        return [sorted((m.key, str(m.date)) for m in c.matches) for c in result.candidates]

    assert run(1) == run(2)


@pytest.mark.parametrize(
    ("restarts", "share", "expected"),
    [
        (4, 0.5, [False, True, False, True]),
        (4, 0.0, [False] * 4),
        (4, 1.0, [True] * 4),
        (1, 0.5, [False]),
    ],
)
def test_the_random_draw_goes_to_a_share_of_the_restarts_spread_evenly(restarts, share, expected):
    assert [ls._random_draw_restart(r, share) for r in range(restarts)] == expected


def test_divergence_ignores_which_round_a_fixture_moved_to():
    request = _request(seed=7, iterations=300, time_budget_s=1.0)
    match = LocalSearchScheduler(restarts=1, workers=1).solve(request).best.matches
    renumbered = [m.model_copy(update={"round_index": m.round_index + 1}) for m in match]
    a = Candidate(matches=match, score=None)  # type: ignore[arg-type]
    b = Candidate(matches=renumbered, score=None)  # type: ignore[arg-type]
    assert divergence(a, b) == 0.0


def test_settings_validate_the_six_weights_and_the_draw_share():
    assert LocalSearchSettings().random_draw_share == 0.5
    for bad in [(0.5, 0.5), (0.5, 0.2, 0.1, 0.1, 0.1, 0.1), (1.2, -0.2, 0, 0, 0, 0)]:
        with pytest.raises(ValueError, match="operator_base_weights"):
            LocalSearchSettings.from_overrides({"operator_base_weights": bad})
    for bad in (-0.1, 1.5):
        with pytest.raises(ValueError, match="random_draw_share"):
            get_scheduler("local", {"random_draw_share": bad})


# -- swap_teams on pinned rounds (#148) ----------------------------------------


def _small_moves(**request_changes):
    """A `_MoveSet` that draws only `swap_teams`, on the small two-league world."""

    from terminliste.model.calendar import build_calendar
    from terminliste.solvers.bench import small_request
    from terminliste.solvers.greedy import build_initial_schedule

    request = replace(small_request(seed=1), **request_changes)
    calendar = build_calendar(request.world, request.season)
    initial, pinned, _ = build_initial_schedule(
        request.world, request.season, request.competitions, 1, calendar
    )
    working = [
        ls.WorkingMatch(
            competition_id=m.competition_id,
            home_team=m.home_team,
            away_team=m.away_team,
            leg=m.leg,
            round_index=m.round_index,
            date=m.date,
            venue=m.venue,
        )
        for m in initial
    ]
    plans = request.slot_plans or ls.resolve_slot_plans(request, calendar)
    ls._assign_missing_slots(working, plans)
    calendars = {c.id: calendar for c in request.competitions}
    moves = ls._MoveSet(working, pinned, request, calendars, base_weights=(0, 0, 0, 1.0, 0, 0))
    return request, working, pinned, moves


def test_swap_teams_proposes_a_swap_although_every_team_plays_in_a_pinned_round():
    _, working, pinned, moves = _small_moves()
    pinned_dates = {i: m.date for i, m in enumerate(working) if m.key in pinned}
    assert pinned_dates
    rng = random.Random(1)
    proposed = 0
    for _ in range(200):
        undo = moves.apply(rng)
        if undo is None:
            continue
        proposed += 1
        assert {i: working[i].date for i in pinned_dates} == pinned_dates
        _assert_valid_double_round_robin(working)
        ls._restore(working, undo)
    assert proposed > 0


def test_swap_teams_leaves_a_hard_fixed_requirement_match_alone():
    from terminliste.model.schema import FixedRequirement

    request, working, pinned, _ = _small_moves()
    held = next(m for m in working if m.key in pinned)
    requirement = FixedRequirement(
        id="r", date=held.date, home_team=held.home_team, competition=held.competition_id
    )
    season = request.season.model_copy(update={"fixed_requirements": [requirement]})
    _, working, pinned, moves = _small_moves(season=season)
    index = next(i for i, m in enumerate(working) if m.key == held.key)
    assert moves._requirement_indexes == {index}
    rng = random.Random(2)
    for _ in range(300):
        undo = moves.apply(rng)
        if undo is not None:
            assert {working[index].home_team, working[index].away_team} == {
                held.home_team,
                held.away_team,
            } and working[index].home_team == held.home_team
            ls._restore(working, undo)


def test_a_restart_hands_the_polish_phase_the_keys_its_pinned_matches_have_after_team_swaps():

    from terminliste.model.calendar import build_calendar, calendars_by_competition
    from terminliste.solvers.base import resolve_slot_plans
    from terminliste.solvers.bench import small_request

    request = small_request(seed=1)
    calendar = build_calendar(request.world, request.season)
    request = replace(request, slot_plans=resolve_slot_plans(request, calendar))
    job = ls._RestartJob(
        restart=0,
        restarts=1,
        seed=3,
        budget_s=5.0,
        iterations=1_500,
        start_temperature=0.5,
        end_temperature=0.05,
        base_weights=(0, 0, 0, 1.0, 0, 0),
    )
    outcome = ls._run_restart(
        request, calendar, calendars_by_competition(calendar, request.competitions), job
    )
    assert outcome.error is None
    assert len(outcome.pinned) == 7
    assert outcome.pinned <= {m.key for m in outcome.working}


def test_the_swap_diagnosis_script_counts_proposals_on_the_small_world(capsys):
    spec = importlib.util.spec_from_file_location(
        "diagnose_swap_teams",
        Path(__file__).resolve().parents[2] / "scripts" / "diagnose_swap_teams.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main(["--world", "small", "--seeds", "1", "--iterations", "300", "--restarts", "1"])
    out = capsys.readouterr().out
    assert "| proposed |" in out and "refused before #148" in out


def _leg_in_date_order(matches, competition_id: str, leg: int) -> list[frozenset]:
    """Each round's pairings, the leg's rounds in the order they are played."""
    rounds: dict[int, list] = {}
    for match in matches:
        if match.competition_id == competition_id and match.leg == leg:
            rounds.setdefault(match.round_index, []).append(match)
    ordered = sorted(rounds.values(), key=lambda ms: min(m.date for m in ms))
    return [frozenset(frozenset((m.home_team, m.away_team)) for m in ms) for ms in ordered]


def test_a_generated_schedule_need_not_mirror_its_second_half():
    scheduler = LocalSearchScheduler(restarts=1, workers=1)
    request = _request(seed=7, iterations=2_000, time_budget_s=1.0)
    # `rematch_gap`'s reward is highest for a mirrored order, which a world this small keeps.
    rules = [c for c in request.constraints if c.id != "rematch_gap"]
    result = scheduler.solve(replace(request, constraints=rules))
    matches = result.candidates[0].matches
    _assert_valid_double_round_robin(
        [
            ls.WorkingMatch(**{f: getattr(m, f) for f in ls.WorkingMatch.__slots__ if f != "slot"})
            for m in matches
        ]
    )
    competitions = {m.competition_id for m in matches}
    assert any(
        _leg_in_date_order(matches, c, 1) != _leg_in_date_order(matches, c, 2) for c in competitions
    )

    # CP-SAT starts from this order, not the mirrored draw's.
    fixtures, reason = start_fixtures(result.candidates[0], _request().competitions)
    assert fixtures is not None, reason
    for competition_id, league in fixtures.items():
        for leg in (1, 2):
            renumbered: dict[int, set] = {}
            for f in league:
                if f.leg == leg:
                    renumbered.setdefault(f.round_index, set()).add(
                        frozenset((f.home_team, f.away_team))
                    )
            assert [frozenset(renumbered[r]) for r in sorted(renumbered)] == _leg_in_date_order(
                matches, competition_id, leg
            )


def test_round_reorders_and_orientation_flips_keep_the_reverse_fixtures(state):
    request, working, pinned, calendars = state
    working = [ls.WorkingMatch(**{f: getattr(m, f) for f in m.__slots__}) for m in working]
    moves = ls._MoveSet(
        working, pinned, request, calendars, base_weights=(0.0, 0.5, 0.5, 0.0, 0.0, 0.0)
    )
    rng = random.Random(4)
    applied = Counter()
    for _ in range(600):
        if moves.apply(rng) is not None:
            applied[moves.last_operator] += 1
    assert applied[1] > 20 and applied[2] > 20
    _assert_valid_double_round_robin(working)


def test_flip_orientation_finds_the_other_meeting_in_any_round(state):
    request, working, _, calendars = state
    working = [ls.WorkingMatch(**{f: getattr(m, f) for f in m.__slots__}) for m in working]
    # Reverse each second leg's round numbers, so pairs no longer meet again N rounds later.
    second: dict[str, set[int]] = {}
    for m in working:
        if m.leg == 2:
            second.setdefault(m.competition_id, set()).add(m.round_index)
    for m in working:
        if m.leg == 2:
            rounds = second[m.competition_id]
            m.round_index = min(rounds) + max(rounds) - m.round_index
    moves = ls._MoveSet(working, set(), request, calendars)

    rng = random.Random(4)
    off_pattern = 0
    for _ in range(200):
        undo = moves._flip_orientation(rng)
        if undo is None:
            continue
        first, other = (working[entry[0]] for entry in undo)
        assert (first.home_team, first.away_team) == (other.away_team, other.home_team)
        assert {first.leg, other.leg} == {1, 2}
        gap = abs(first.round_index - other.round_index)
        off_pattern += gap != len(second[first.competition_id])
        ls._restore(working, undo)
    assert off_pattern > 20


def test_the_greedy_home_repair_flips_the_pairs_other_meeting_in_any_round():
    teams = [f"t{i}" for i in range(6)]
    fixtures = generate_fixtures("c", teams)
    # Reverse the second leg's round order, so no pair meets again N rounds later.
    fixtures = [
        f.model_copy(update={"round_index": 14 - f.round_index}) if f.leg == 2 else f
        for f in fixtures
    ]
    plan = SimpleNamespace(fixtures=list(fixtures))
    away_team = fixtures[0].away_team

    greedy._ensure_home_in_round(plan, away_team, 0)

    ordered = [(f.home_team, f.away_team) for f in plan.fixtures]
    assert (away_team, fixtures[0].home_team) == ordered[0]
    assert len(set(ordered)) == len(ordered) == len(teams) * (len(teams) - 1)
