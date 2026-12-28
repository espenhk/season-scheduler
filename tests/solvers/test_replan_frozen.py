"""Re-planning with frozen matches, run against each solver backend (#13)."""

from __future__ import annotations

import random
from datetime import date, timedelta

import factories as f
import pytest
from test_solver_contract import HAS_ORTOOLS, _get_scheduler, _small_world

from terminliste.contingency import ContingencyPlanner
from terminliste.model.calendar import build_calendar, calendars_by_competition
from terminliste.model.schema import FixedRequirement, FixedRoundDate
from terminliste.model.travel import ApiTravelModel
from terminliste.replan import ReplanSpec, check_frozen, diff_schedules
from terminliste.rounds.commitments import CommitmentSet
from terminliste.scoring.base import EvalContext, ScheduleIndex
from terminliste.scoring.registry import build_constraints
from terminliste.solvers import AlnsSettings
from terminliste.solvers import local_search as ls
from terminliste.solvers.base import SolveRequest, resolve_slot_plans

SOLVERS = ["local"] + (["cpsat", "alns"] if HAS_ORTOOLS else [])
FREEZE = date(2026, 5, 20)


def _request(spec=None, commitments=None, seed=5, parts=None, **overrides) -> SolveRequest:
    world, season, competitions = parts or _small_world()
    commitments = commitments or CommitmentSet()
    constraints = build_constraints(
        world,
        season,
        competitions,
        commitments,
        reference=spec.reference_dates if spec else None,
        frozen=spec.frozen_keys if spec else frozenset(),
        earliest=spec.freeze_before if spec else None,
    )
    return SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        commitments=commitments,
        constraints=constraints,
        ctx=EvalContext(world=world, season=season, travel=ApiTravelModel(world)),
        seed=seed,
        top_n=1,
        time_budget_s=20.0,
        iterations=4_000,
        replan=spec,
        **overrides,
    )


@pytest.fixture(scope="module")
def base():
    """A fresh season, with a kickoff time on one frozen match that no
    assignment rule would produce. Searched with the team swap on: the out-of-date
    test below needs a base where no open match besides its victim is worth moving
    (in the base the default mix gives, five are)."""
    from terminliste.solvers import get_scheduler

    mix = (0.44, 0.16, 0.12, 0.08, 0.12, 0.08)
    result = get_scheduler("local", {"operator_base_weights": mix}).solve(_request())
    matches = list(result.best.matches)
    first = next(i for i, m in enumerate(matches) if m.date < FREEZE)
    matches[first] = matches[first].model_copy(update={"kickoff_time": "13:37"})
    return matches


def _spec(base, freeze=FREEZE, locked=frozenset()):
    return ReplanSpec.build(base, freeze, locked)


def _open(spec):
    return [m for m in spec.reference if m.key not in spec.frozen_keys]


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_frozen_matches_come_out_byte_identical(solver_name, base):
    spec = _spec(base)
    result = _get_scheduler(solver_name).solve(_request(spec))
    revised = result.best.matches

    frozen = [m for m in base if m.date < FREEZE]
    assert len(frozen) > 20 and len(revised) == len(base)
    assert check_frozen(spec, revised) == []
    by_key = {m.key: m for m in revised}
    assert all(by_key[m.key].model_dump_json() == m.model_dump_json() for m in frozen)


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_kickoff_that_came_with_a_frozen_match_survives(solver_name, base):
    spec = _spec(base)
    marked = next(m for m in base if m.kickoff_time == "13:37")
    result = _get_scheduler(solver_name).solve(_request(spec))

    assert {m.key: m for m in result.best.matches}[marked.key].kickoff_time == "13:37"


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_locked_matches_after_the_freeze_stay_too(solver_name, base):
    late = [m for m in base if m.date >= FREEZE + timedelta(days=30)][:6]
    spec = _spec(base, locked=frozenset(m.key for m in late))
    result = _get_scheduler(solver_name).solve(_request(spec))
    by_key = {m.key: m for m in result.best.matches}

    assert all(m.date >= FREEZE for m in late)
    assert all(by_key[m.key] == m for m in late)
    assert check_frozen(spec, result.best.matches) == []


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_an_untouched_frame_changes_nothing(solver_name, base):
    spec = _spec(base)
    result = _get_scheduler(solver_name).solve(_request(spec))

    diff = diff_schedules(spec, result.best.matches)
    assert diff.moved == []
    assert result.best.score.feasible


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_new_commitment_moves_only_the_match_it_hits(solver_name, base):
    """The reference puts an open match on a day its home side now has a hard
    European leg: the revision moves it, and only it."""
    spec = _spec(base)
    victim = next(m for m in _open(spec) if m.date >= FREEZE + timedelta(days=20))
    commitments = CommitmentSet(
        [f.commitment(victim.home_team, victim.date, min_rest_days=1, source="uefa")]
    )
    result = _get_scheduler(solver_name).solve(_request(spec, commitments))
    revised = result.best.matches

    diff = diff_schedules(spec, revised)
    assert result.best.score.feasible, result.best.score.hard_results()
    assert [(m.home_team, m.away_team) for m in diff.moved] == [
        (victim.home_team, victim.away_team)
    ]
    assert diff.moved[0].to_date >= FREEZE
    assert check_frozen(spec, revised) == []


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_no_open_match_lands_before_the_freeze_date(solver_name, base):
    """Mid-round freeze: the round's early days are already played, so its
    open matches may not take them."""
    mid_round = sorted({m.date for m in base})[len(base) // 8]
    spec = _spec(base, freeze=mid_round + timedelta(days=1))
    result = _get_scheduler(solver_name).solve(_request(spec))

    assert any(m.key in spec.frozen_keys for m in base if m.date == mid_round)
    assert all(
        m.date >= spec.freeze_before for m in result.best.matches if m.key not in spec.frozen_keys
    )


def test_local_search_only_ever_makes_the_moves_a_revision_may(base):
    spec = _spec(base)
    request = _request(spec)
    calendar = build_calendar(request.world, request.season)
    calendars = calendars_by_competition(calendar, request.competitions)
    slot_plans = resolve_slot_plans(request, calendar)
    working = [
        ls.WorkingMatch(
            competition_id=m.competition_id,
            home_team=m.home_team,
            away_team=m.away_team,
            leg=m.leg,
            round_index=m.round_index,
            date=m.date,
            venue=m.venue,
            slot=slot_plans[m.competition_id].slot_of(m.round_index),
        )
        for m in spec.reference
    ]
    moves = ls._MoveSet(working, set(spec.frozen_keys), request, calendars)
    frozen_before = {i: ls._snap(i, m) for i, m in enumerate(working) if m.key in spec.frozen_keys}
    rng = random.Random(3)
    operators: set[int] = set()
    applied = 0
    for _ in range(4_000):
        undo = moves.apply(rng)
        if undo is None:
            continue
        applied += 1
        operators.add(moves.last_operator)
        assert all(working[i].date >= FREEZE for i, *_ in undo)
        # Keep the move so later ones build on it.
    assert applied > 100
    assert operators <= {0, 2}
    assert {i: ls._snap(i, working[i]) for i in frozen_before} == frozen_before
    assert [(m.round_index, m.slot) for m in working] == [
        (m.round_index, slot_plans[m.competition_id].slot_of(m.round_index)) for m in working
    ]


def test_the_slot_of_each_round_is_the_one_its_dates_sit_in(base):
    spec = _spec(base)
    request = _request(spec)
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))

    for competition_id, rounds in spec.round_dates().items():
        for round_index, days in rounds.items():
            assert all(plans[competition_id].slot_of(round_index).contains(d) for d in days)


def test_a_frozen_match_gets_no_fallback():
    world, league = (
        f.world(
            [f.club(f"c{i}", [f.team(f"t{i}", f"c{i}", f"v{i}")]) for i in range(1, 5)],
            [f.venue(f"v{i}") for i in range(1, 5)],
            [f.competition("league", [f"t{i}" for i in range(1, 5)], min_rest_days=3)],
        ),
        None,
    )
    league = world.competition("league")
    season = f.season(competitions=["league"])
    maybe = f.commitment("t1", date(2026, 8, 20), hard=False, min_rest_days=3, node_id="t1/uecl/a")
    commitments = f.commitment_set(maybe)
    match = f.match("league", "t1", "t2", date(2026, 8, 23), "v1")
    matches = [match]

    open_plan = ContingencyPlanner(world, season, [league], commitments).analyse(
        ScheduleIndex(matches)
    )
    frozen_plan = ContingencyPlanner(
        world, season, [league], commitments, frozen=frozenset({match.key})
    ).analyse(ScheduleIndex(matches))

    assert match.key in open_plan.plan.fallbacks
    assert frozen_plan.plan.fallbacks == {} and frozen_plan.plan.uncovered == []


def test_a_fallback_is_never_planned_for_a_day_before_the_freeze():
    world = f.world(
        [f.club(f"c{i}", [f.team(f"t{i}", f"c{i}", f"v{i}")]) for i in range(1, 5)],
        [f.venue(f"v{i}") for i in range(1, 5)],
        [f.competition("league", [f"t{i}" for i in range(1, 5)], min_rest_days=3)],
    )
    league = world.competition("league")
    season = f.season(competitions=["league"])
    # Thu 20 Aug is within three days of Sun 23 Aug, so Fri and Sat are out.
    commitments = f.commitment_set(
        f.commitment("t1", date(2026, 8, 20), hard=False, min_rest_days=3, node_id="t1/uecl/a")
    )
    match = f.match("league", "t1", "t2", date(2026, 8, 23), "v1")
    freeze = date(2026, 8, 25)

    index = ScheduleIndex([match])
    anytime = ContingencyPlanner(world, season, [league], commitments).analyse(index).plan
    after = (
        ContingencyPlanner(world, season, [league], commitments, earliest=freeze)
        .analyse(index)
        .plan
    )

    # Monday the 24th clears it, but with the freeze on the 25th it is past.
    assert anytime.fallbacks[match.key].date == date(2026, 8, 24)
    assert after.fallbacks[match.key].date >= freeze


def test_a_stability_penalty_charges_each_displaced_fixture(base):
    spec = _spec(base)
    request = _request(spec)
    rule = next(c for c in request.constraints if c.id == "schedule_stability")
    assert rule.evaluate(ScheduleIndex(list(base)), request.ctx).total == 0

    shifted = list(base)
    shifted[-1] = shifted[-1].model_copy(update={"date": shifted[-1].date - timedelta(days=1)})
    result = rule.evaluate(ScheduleIndex(shifted), request.ctx)
    assert (result.count, result.total) == (1, -rule.weight)


def test_settling_the_frame_keeps_only_commitments_that_can_still_touch_an_open_day():
    from terminliste.frame import SeasonFrame, build_uefa_weeks
    from terminliste.replan import settle_frame

    freeze = date(2026, 8, 18)
    over = f.commitment("t1", date(2026, 8, 6), min_rest_days=2)
    reaches = f.commitment("t1", date(2026, 8, 16), min_rest_days=2)  # rest days run to the 18th
    ahead = f.commitment("t2", date(2026, 8, 25), hard=False)
    commitments = CommitmentSet([over, reaches, ahead])
    frame = SeasonFrame(commitments=commitments, uefa_weeks=build_uefa_weeks(commitments))

    settled = settle_frame(frame, freeze)

    assert [c.date for c in settled.commitments] == [reaches.date, ahead.date]
    assert {w.date for w in settled.uefa_weeks} == {reaches.date, ahead.date}
    assert settle_frame(frame, None) is frame


def test_the_diff_names_a_turned_fixture_and_a_moved_one(base):
    spec = _spec(base)
    revised = list(base)
    first, second, *_ = (i for i, m in enumerate(base) if m.key not in spec.frozen_keys)
    revised[first] = base[first].model_copy(update={"date": base[first].date + timedelta(days=1)})
    revised[second] = base[second].model_copy(
        update={"home_team": base[second].away_team, "away_team": base[second].home_team}
    )

    diff = diff_schedules(spec, revised)

    assert sorted(m.flipped for m in diff.moved) == [False, True]
    assert (diff.total, diff.frozen) == (len(base), len(spec.frozen_keys))


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_frozen_match_that_came_without_a_kickoff_stays_without_one(solver_name, base):
    """A published CSV rarely has kickoff times; frozen rows are still output
    exactly as read, and the open ones get theirs."""
    bare = [m.model_copy(update={"kickoff_time": None}) for m in base]
    spec = _spec(bare)
    revised = _get_scheduler(solver_name).solve(_request(spec)).best.matches

    assert check_frozen(spec, revised) == []
    assert all(m.kickoff_time is None for m in revised if m.key in spec.frozen_keys)
    assert any(m.kickoff_time for m in revised if m.key not in spec.frozen_keys)


def _swap_two_rounds(base):
    """`base` with the dates of two rounds of one league exchanged, as
    `swap_rounds` leaves a searched schedule: round order no longer follows
    date order. Returns the schedule, the round now in the later slot and the
    day before the earlier slot starts."""
    by_round: dict[int, list] = {}
    for m in base:
        if m.competition_id == "men":
            by_round.setdefault(m.round_index, []).append(m.date)
    chronological = sorted(by_round, key=lambda r: min(by_round[r]))
    first, second = chronological[4], chronological[6]
    shift = 7 * round((min(by_round[second]) - min(by_round[first])).days / 7)
    out = []
    for m in base:
        if m.competition_id == "men" and m.round_index == first:
            m = m.model_copy(update={"date": m.date + timedelta(days=shift)})
        elif m.competition_id == "men" and m.round_index == second:
            m = m.model_copy(update={"date": m.date - timedelta(days=shift)})
        out.append(m)
    return out, first, min(by_round[first]) - timedelta(days=1)


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_rounds_out_of_date_order_keep_their_other_days(solver_name, base):
    """Slot days are trimmed against the neighbouring weekends by date. By round
    index the swapped rounds' neighbours are wrong, almost every day is cut and
    an open match cannot leave its reference date."""
    from terminliste.model.calendar import build_calendar

    swapped, later_round, freeze = _swap_two_rounds(base)
    spec = _spec(swapped, freeze=freeze)
    victim = next(
        m for m in _open(spec) if m.competition_id == "men" and m.round_index == later_round
    )
    commitments = CommitmentSet(
        [f.commitment(victim.home_team, victim.date, min_rest_days=1, source="uefa")]
    )
    request = _request(spec, commitments)
    plans = resolve_slot_plans(request, build_calendar(request.world, request.season))
    slot = plans["men"].slot_of(later_round)
    assert len(slot.days) > 1

    result = _get_scheduler(solver_name).solve(request)

    moved = diff_schedules(spec, result.best.matches).moved
    assert result.best.score.feasible, result.best.score.hard_results()
    assert [(m.home_team, m.away_team) for m in moved] == [(victim.home_team, victim.away_team)]
    assert slot.contains(moved[0].to_date)


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_only_matches_of_movable_teams_move(solver_name, base):
    spec = _spec(base)
    open_matches = [m for m in _open(spec) if m.date >= FREEZE + timedelta(days=20)]
    victim = open_matches[0]
    other = next(
        m
        for m in open_matches
        if {m.home_team, m.away_team}.isdisjoint((victim.home_team, victim.away_team))
    )
    clashes = [
        f.commitment(m.home_team, m.date, min_rest_days=1, source="uefa") for m in (victim, other)
    ]
    movable = frozenset({victim.home_team})
    spec = spec.with_movable_teams(movable)
    result = _get_scheduler(solver_name).solve(_request(spec, CommitmentSet(clashes)))

    moved = diff_schedules(spec, result.best.matches).moved
    assert moved
    assert all(not movable.isdisjoint((m.home_team, m.away_team)) for m in moved)
    assert other.key in spec.pinned_keys and victim.key not in spec.pinned_keys


# -- hard pinned dates on open fixtures (#89) ----------------------------------

REQUIRED = date(2026, 7, 11)  # a Saturday; the men prefer Sundays
TV_DAY = date(2026, 8, 2)  # a Sunday; the women prefer Saturdays
TV_ROUND = 7


def _pinned_world():
    """The small world with a hard fixed requirement and a TV-fixed round, both
    after the freeze date."""
    world, season, (men, women) = _small_world()
    women = women.model_copy(
        update={"fixed_round_dates": [FixedRoundDate(round=TV_ROUND + 1, date=TV_DAY)]}
    )
    season = season.model_copy(
        update={
            "fixed_requirements": [
                FixedRequirement(id="pin", date=REQUIRED, home_team="m0", competition="men")
            ]
        }
    )
    world = f.world(list(world.clubs.values()), list(world.venues.values()), [men, women])
    return world, season, [men, women]


@pytest.fixture(scope="module")
def pinned_base():
    result = _get_scheduler("local").solve(_request(parts=_pinned_world()))
    assert result.best.score.feasible, result.best.score.hard_results()
    return list(result.best.matches)


def _required_match(matches):
    return next(
        m
        for m in matches
        if m.competition_id == "men"
        and m.home_team == "m0"
        and REQUIRED - timedelta(days=1) <= m.date <= REQUIRED + timedelta(days=2)
    )


def _tv_round(matches):
    return [m for m in matches if m.competition_id == "women" and m.round_index == TV_ROUND]


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_tempting_frame_change_leaves_a_tv_fixed_round_on_its_date(solver_name, pinned_base):
    """Every side of the TV round may now play two days after it, so its Sunday
    is exposed while the Saturday is clear and preferred: more than a match
    gains by staying where it was."""
    spec = _spec(pinned_base)
    tv = _tv_round(pinned_base)
    assert {m.date for m in tv} == {TV_DAY} and _required_match(pinned_base).date == REQUIRED
    commitments = CommitmentSet(
        [
            f.commitment(
                team,
                TV_DAY + timedelta(days=2),
                hard=False,
                probability=0.9,
                min_rest_days=2,
                node_id=f"{team}/uecl/a",
            )
            for m in tv
            for team in (m.home_team, m.away_team)
        ]
    )
    result = _get_scheduler(solver_name).solve(_request(spec, commitments, parts=_pinned_world()))
    by_key = {m.key: m for m in result.best.matches}

    assert result.best.score.feasible, result.best.score.hard_results()
    assert {by_key[m.key].date for m in tv} == {TV_DAY}
    assert by_key[_required_match(pinned_base).key].date == REQUIRED


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_revision_puts_open_matches_on_their_hard_required_dates(solver_name, pinned_base):
    """The reference predates the pinned dates: staying put would break them."""
    required, tv = _required_match(pinned_base), _tv_round(pinned_base)
    shift = {required.key: 1, tv[0].key: -1, tv[1].key: -1}
    reference = [
        m.model_copy(update={"date": m.date + timedelta(days=shift.get(m.key, 0))})
        for m in pinned_base
    ]
    spec = _spec(reference)
    result = _get_scheduler(solver_name).solve(_request(spec, parts=_pinned_world()))
    by_key = {m.key: m for m in result.best.matches}

    assert result.best.score.feasible, result.best.score.hard_results()
    assert by_key[required.key].date == REQUIRED
    assert {by_key[m.key].date for m in tv} == {TV_DAY}
    assert check_frozen(spec, result.best.matches) == []


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_cpsat_gives_an_open_pinned_fixture_only_its_required_day(pinned_base):
    from terminliste.solvers.cpsat import _place_replan, _Problem

    request = _request(_spec(pinned_base), parts=_pinned_world())
    calendar = build_calendar(request.world, request.season)
    placed, note = _place_replan(_Problem(request, calendar, resolve_slot_plans(request, calendar)))
    assert note is None
    days = {p.key: p.days for p in placed}

    required, tv = _required_match(pinned_base), _tv_round(pinned_base)
    assert days[required.key] == [REQUIRED]
    assert all(days[m.key] == [TV_DAY] for m in tv)
    unpinned = next(
        m
        for m in pinned_base
        if m.competition_id == "men" and m.round_index == required.round_index and m is not required
    )
    assert len(days[unpinned.key]) > 1


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
def test_cpsat_does_not_force_a_required_date_the_freeze_has_passed(pinned_base):
    """Frozen up to the Sunday, with the required Saturday match still open on
    the Monday: the Saturday cannot be played any more, the later days can."""
    from terminliste.solvers.cpsat import _place_replan, _Problem

    required = _required_match(pinned_base)
    late = [
        m.model_copy(update={"date": REQUIRED + timedelta(days=2)}) if m.key == required.key else m
        for m in pinned_base
    ]
    freeze = REQUIRED + timedelta(days=1)
    request = _request(_spec(late, freeze=freeze), parts=_pinned_world())
    calendar = build_calendar(request.world, request.season)
    placed, note = _place_replan(_Problem(request, calendar, resolve_slot_plans(request, calendar)))

    assert note is None
    days = next(p.days for p in placed if p.key == required.key)
    assert days and all(d >= freeze for d in days)


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_blocked_required_date_still_returns_a_revision_that_shows_the_broken_rule(
    solver_name, pinned_base
):
    tv = _tv_round(pinned_base)
    commitments = CommitmentSet(
        [f.commitment(tv[0].home_team, TV_DAY, min_rest_days=1, source="uefa")]
    )
    result = _get_scheduler(solver_name).solve(
        _request(_spec(pinned_base), commitments, parts=_pinned_world())
    )

    assert result.candidates
    hard_broken = {r.constraint_id for r in result.best.score.hard_results() if r.count}
    assert not result.best.score.feasible
    assert hard_broken & {"fixed_round_dates", "european_commitment_conflict"}
    if solver_name == "cpsat":
        assert any(
            f"{tv[0].home_team} v {tv[0].away_team}" in n
            and str(TV_DAY) in n
            and getattr(n, "severity", "warning") == "warning"
            for n in result.notes
        )


@pytest.mark.skipif(not HAS_ORTOOLS, reason="needs ortools")
@pytest.mark.parametrize("name", ["worst", "club"])
def test_alns_changes_open_matches_and_never_touches_a_pinned_one(name, base, monkeypatch):
    """Every sub-solve is made to move something (a reward for a different day, any change kept),
    so the write-back path runs: pinned matches must stay as they are and out of `freed`."""
    from terminliste.solvers import alns as alns_module

    spec = _spec(base)
    changed_steps, freed_sets = [], []
    real_step = alns_module._SubSolver._step

    for hook in ("_worst", "_club"):
        original = getattr(alns_module._SubSolver, hook)

        def recorded(self, option, count, original=original):
            freed = original(self, option, count)
            freed_sets.append((set(freed), option.pinned))
            return freed

        monkeypatch.setattr(alns_module._SubSolver, hook, recorded)

    def reward_other_days(self, option, flexible):
        def terms(model, flips, placed, days):
            return [
                (1000, list(days[p.index].values())[-1]) for p in placed if len(days[p.index]) > 1
            ]

        return terms

    def step(self, option, step_name, count, seconds):
        def state():
            return [(m.home_team, m.away_team, m.date, m.venue) for m in option.working]

        before = state()
        result = real_step(self, option, step_name, count, seconds)
        after = state()
        if after != before:
            changed_steps.append(1)
        for i in option.pinned:
            assert after[i] == before[i]
        return result

    monkeypatch.setattr(alns_module._SubSolver, "_orientation_terms", reward_other_days)
    monkeypatch.setattr(alns_module._SubSolver, "_step", step)
    monkeypatch.setattr(alns_module, "_EPSILON", -1e18)
    scheduler = alns_module.AlnsScheduler(AlnsSettings(neighbourhoods=(name,), max_sub_solves=8))
    result = scheduler.solve(_request(spec))

    assert changed_steps, "no sub-solve changed the schedule"
    assert freed_sets and all(not freed & pinned for freed, pinned in freed_sets)
    by_key = {m.key: m for m in result.best.matches}
    for key in spec.pinned_keys:
        assert by_key[key] == next(m for m in spec.reference if m.key == key).model_copy(
            update={"kickoff_time": by_key[key].kickoff_time}
        )


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_moved_match_keeps_its_date_and_its_mark(solver_name, base):
    spec = _spec(base)
    victim = next(m for m in _open(spec) if m.date >= FREEZE + timedelta(days=20))
    taken = {m.date for m in base}
    day = next(d for d in (victim.date + timedelta(days=n) for n in range(1, 60)) if d not in taken)
    reference = [
        m.model_copy(update={"date": day, "moved": True}) if m.key == victim.key else m
        for m in base
    ]
    spec = _spec(reference)

    assert victim.key in spec.pinned_keys
    assert day not in spec.round_dates()[victim.competition_id][victim.round_index]
    result = _get_scheduler(solver_name).solve(_request(spec))

    kept = {m.key: m for m in result.best.matches}[victim.key]
    assert (kept.date, kept.moved) == (day, True)


@pytest.mark.parametrize("solver_name", SOLVERS)
def test_a_wholly_moved_round_keeps_its_own_dates(solver_name, base):
    competition = base[0].competition_id
    middle = max(m.round_index for m in base if m.competition_id == competition) // 2

    def in_round(m):
        return m.competition_id == competition and m.round_index == middle

    # Whole weeks past the season's end, so the round's own clashes stay as they were.
    first = min(m.date for m in base if in_round(m))
    shift = timedelta(weeks=(max(m.date for m in base) - first).days // 7 + 2)
    reference = [
        m.model_copy(update={"date": m.date + shift, "moved": True}) if in_round(m) else m
        for m in base
    ]
    spec = _spec(reference)

    assert spec.round_dates()[competition][middle] == tuple(
        sorted({m.date + shift for m in base if in_round(m)})
    )
    revised = _get_scheduler(solver_name).solve(_request(spec)).best.matches
    assert check_frozen(spec, revised) == []


@pytest.mark.parametrize(
    "solver_name, stood_at, within_days",
    [(s, at, days) for s in SOLVERS for at, days in (("annex", 200), ("v0", 1))],
)
def test_a_paired_ground_never_changes_a_frozen_match(solver_name, stood_at, within_days, base):
    """The other fixture has to move, which puts the pair inside the window
    (frozen at its own ground) or outside it (frozen at the paired one) (#261)."""
    world, season, competitions = _small_world()
    world.venues["annex"] = f.venue("annex", lat=59.05, lon=10.05)
    world.teams["w0"].home_venue = "annex"
    reference = [
        m.model_copy(update={"venue": "annex"}) if m.home_team == "w0" else m for m in base
    ]
    paired = next(m for m in reference if (m.home_team, m.away_team) == ("w0", "w1"))
    other = next(m for m in reference if (m.home_team, m.away_team) == ("m0", "m1"))
    reference[reference.index(paired)] = paired.model_copy(update={"venue": stood_at})
    season = type(season).model_validate(
        season.model_dump()
        | {
            "venue_blackouts": [{"venue": "v0", "date": other.date}],
            "paired_home_grounds": [
                {
                    "home_team": "w0",
                    "away_team": "w1",
                    "with_home_team": "m0",
                    "with_away_team": "m1",
                    "venue": "v0",
                    "within_days": within_days,
                    "origin": "test",
                }
            ],
        }
    )
    spec = ReplanSpec.build(reference, None, frozenset({paired.key}))
    request = _request(spec, parts=(world, season, competitions))

    revised = _get_scheduler(solver_name).solve(request).best.matches

    now = next(m for m in revised if m.key == other.key)
    assert now.date != other.date
    if within_days == 1:
        assert abs((now.date - paired.date).days) > 1
    assert check_frozen(spec, revised) == []
