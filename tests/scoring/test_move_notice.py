"""Planned moves: known early, moved far enough, never before we know (#280)."""

from __future__ import annotations

from datetime import date, timedelta

import factories as f
import pytest

from terminliste.contingency import (
    ContingencyPlan,
    ContingencyPlanner,
    Fallback,
    decision_day,
)
from terminliste.model.schema import ContingencyPolicy, ReserveDate
from terminliste.rounds.outcome_tree import OutcomeNode, OutcomeTree
from terminliste.scoring.base import EvalContext, ScheduleIndex, evaluate
from terminliste.scoring.hard import ContingencyCoverage
from terminliste.scoring.soft import MoveNotice

SUN = date(2026, 8, 23)
THU = date(2026, 8, 20)
MON = date(2026, 8, 24)
EARLY = date(2026, 7, 1)


class _Travel:
    def hours(self, a, b):
        return 1.0


def _setup(known, *, commitment_day=THU, earliest=None, p=0.5, **season_args):
    teams = [f.team(f"t{i}", f"c{i}", f"v{i}") for i in range(1, 3)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams, start=1)]
    league = f.competition("league", [t.id for t in teams], min_rest_days=3)
    world = f.world(clubs, [f.venue("v1"), f.venue("v2")], [league])
    season = f.season(competitions=["league"], **season_args)
    maybe = f.commitment(
        "t1", commitment_day, hard=False, probability=p, min_rest_days=3, node_id="t1/q3"
    )
    commitments = f.commitment_set(maybe.__class__(**{**maybe.__dict__, "known_on": known}))
    planner = ContingencyPlanner(world, season, [league], commitments, earliest=earliest)
    return planner, season, world


def _match(day=SUN, round_index=0):
    return f.match("league", "t1", "t2", day, "v1", round_index=round_index)


def _evaluate(planner, season, world, matches, *rules):
    ctx = EvalContext(world=world, season=season, travel=_Travel(), detail=True)
    return evaluate(matches, list(rules), ctx)


def test_the_decision_day_is_the_last_of_the_triggers_and_a_certain_one_is_the_replans():
    early, late = date(2026, 8, 1), date(2026, 8, 9)

    assert decision_day([(0.5, early), (0.5, late)]) == late
    assert decision_day([(0.5, None)]) is None
    assert decision_day([(0.5, early)], earliest=late) == late
    assert decision_day([(0.5, late), (1.0, late)], earliest=early) == early
    assert decision_day([(1.0, late)]) is None


def test_a_commitment_knows_the_day_its_round_is_decided():
    tree = OutcomeTree("t1")
    first = date(2026, 8, 6)
    tree.add(OutcomeNode("a", "t1", "cup", "a", "cup", 2, (("a", first),), on_win="b"), root=True)
    tree.add(OutcomeNode("b", "t1", "cup", "b", "cup", 2, (("b", THU),)))

    known = {c.node_id: c.known_on for c in tree.finalize().commitments(1.0)}

    assert known == {"a": None, "b": first}


def test_the_fallback_and_the_json_carry_the_decision_day():
    planner, _, _ = _setup(EARLY)
    match = _match()

    plan = planner.analyse(ScheduleIndex([match])).plan

    assert plan.fallbacks[match.key].decided == EARLY
    [row] = plan.to_dict([match])["fallbacks"]
    assert row["decided"] == "2026-07-01"


@pytest.mark.parametrize(
    ("known", "day", "valid"),
    [
        # The Monday after a Sunday match: one day, so it only has to follow the decision.
        (SUN, MON, True),
        (MON, MON, False),
        (MON + timedelta(days=1), MON, False),
        # Longer moves need a week.
        (date(2026, 8, 30) - timedelta(days=7), date(2026, 8, 30), True),
        (date(2026, 8, 30) - timedelta(days=6), date(2026, 8, 30), False),
        (None, date(2026, 8, 30), True),
    ],
)
def test_a_date_needs_notice_after_the_decision(known, day, valid):
    planner, _, _ = _setup(known)
    match = _match()

    reason = planner.invalid_reason(match, day, ("t1/q3",), ScheduleIndex([match]))

    assert (reason is None) is valid, reason


def test_a_match_whose_only_date_is_too_early_is_uncovered():
    reserve = date(2026, 8, 30)
    policy = ContingencyPolicy(fallback_kinds=["reserve_date"])
    planner, season, world = _setup(
        reserve - timedelta(days=6),
        contingency_policy=policy,
        reserve_dates=[ReserveDate(date=reserve)],
    )
    match = _match()

    result = _evaluate(planner, season, world, [match], ContingencyCoverage(planner=planner))

    assert result.hard_violations == 1


def test_coverage_rejects_a_planned_date_before_the_decision():
    planner, season, world = _setup(MON)
    match = _match()
    plan = ContingencyPlan({match.key: Fallback(MON, "v1", None, ("t1/q3",), "same_slot")})

    [(_, reason)] = planner.check(ScheduleIndex([match]), plan).invalid

    assert "it is known" in reason


def test_a_one_day_move_comes_first():
    planner, _, _ = _setup(
        EARLY - timedelta(days=30), reserve_dates=[ReserveDate(date=date(2026, 9, 9))]
    )
    match = _match()

    assert planner.analyse(ScheduleIndex([match])).plan.fallbacks[match.key].date == MON


def test_between_longer_moves_the_one_with_more_notice_wins():
    sooner, later = date(2026, 9, 2), date(2026, 9, 9)
    args = dict(
        commitment_day=date(2026, 8, 22),
        contingency_policy=ContingencyPolicy(fallback_kinds=["reserve_date"]),
        reserve_dates=[ReserveDate(date=sooner), ReserveDate(date=later)],
    )
    match = _match()

    def chosen(known):
        planner, _, _ = _setup(known, **args)
        return planner.analyse(ScheduleIndex([match])).plan.fallbacks[match.key].date

    assert chosen(date(2026, 8, 20)) == later
    # Both past full notice, so the nearer one.
    assert chosen(date(2026, 8, 1)) == sooner


@pytest.mark.parametrize(
    ("days", "share"), [(7, 0.0), (17, 10 / 21), (18, 11 / 21), (28, 1.0), (60, 1.0), (3, 0.0)]
)
def test_the_soft_rules_share_of_the_weight(days, share):
    planner, _, _ = _setup(EARLY)
    rule = MoveNotice(planner=planner, weight=10.0)
    match = _match(date(2026, 6, 1))

    assert rule.share(match, EARLY, EARLY + timedelta(days=days)) == pytest.approx(share)
    assert rule.share(match, None, EARLY) == 0.0


@pytest.mark.parametrize("known", [SUN, SUN - timedelta(days=60), None])
def test_a_one_day_move_earns_all_of_it_however_late_it_is_known(known):
    planner, season, world = _setup(known, p=0.25)
    match = _match()
    rule = MoveNotice(planner=planner, weight=10.0)

    result = _evaluate(planner, season, world, [match], rule)

    assert planner.analyse(ScheduleIndex([match])).plan.fallbacks[match.key].date == MON
    assert result.soft_total == pytest.approx(2.5)


def test_the_soft_rule_weights_notice_by_the_chance_of_the_move():
    # Known on 15 August, moved to 2 September: 18 days ahead.
    reserve = date(2026, 9, 2)
    planner, season, world = _setup(
        date(2026, 8, 15),
        p=0.25,
        contingency_policy=ContingencyPolicy(fallback_kinds=["reserve_date"]),
        reserve_dates=[ReserveDate(date=reserve)],
    )
    match = _match()

    result = _evaluate(planner, season, world, [match], MoveNotice(planner=planner, weight=10.0))

    assert result.soft_total == pytest.approx(10.0 * 0.25 * 11 / 21)


def test_the_notice_figures_are_the_median_and_least_of_both_spans():
    matches = [_match(date(2026, 8, day), day) for day in (2, 9, 16)] + [_match()]
    decided = date(2026, 7, 26)
    plan = ContingencyPlan(
        {
            m.key: Fallback(m.date + timedelta(days=1), "v1", None, ("x",), "same_slot", 0, decided)
            for m in matches[:3]
        }
    )
    plan.fallbacks[matches[3].key] = Fallback(MON, "v1", None, ("x",), "same_slot")

    assert plan.notice(matches) == {
        "moves": 4,
        "dated": 3,
        "warning_days": {"median": 14.0, "min": 7},
        "rebook_days": {"median": 15.0, "min": 8},
    }
