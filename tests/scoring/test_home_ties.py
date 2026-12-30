"""A cup or European tie drawn at home takes its ground (#277)."""

from __future__ import annotations

from datetime import date, timedelta

import factories as f
import pytest

from terminliste.alternatives import repair_stuck
from terminliste.contingency import ContingencyPlan, ContingencyPlanner
from terminliste.model.calendar import build_calendar, calendars_by_competition
from terminliste.model.grounds import Grounds
from terminliste.model.schema import CupTie, VenueBlackout
from terminliste.model.travel import ApiTravelModel
from terminliste.rounds.home_ties import home_ties
from terminliste.scenarios import ScenarioEvaluator
from terminliste.scoring.base import EvalContext, ScheduleIndex, evaluate
from terminliste.scoring.incremental import DeltaScorer
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.domains import DayDomains

DAY = date(2026, 6, 7)


def _cup(*ties: CupTie):
    round_ = f.cup_round("r1", forced_date=DAY)
    round_.ties = list(ties)
    teams = [t.team for t in ties]
    return f.competition("cup", teams, format="cup", cup_rounds=[round_], min_rest_days=2)


def _world(*cup_ties: CupTie, extra=()):
    """Clubs `ab` (men and women, ground `shared`) and `c`, `d`, `e` with grounds of
    their own; `spare` is nobody's."""
    venues = [f.venue(v) for v in ("shared", "vc", "vd", "ve", "spare")]
    clubs = [
        f.club("ab", [f.team("a", "ab", "shared"), f.team("b", "ab", "shared", gender="women")]),
        *(f.club(c, [f.team(c, c, f"v{c}")]) for c in "cde"),
    ]
    league = f.competition("elite", ["b", "c", "d", "e"], min_rest_days=2)
    competitions = [league, _cup(*cup_ties), *extra]
    return f.world(clubs, venues, competitions), league


def _commitment(team="a", day=DAY, *, hard=True, competition="cup", round_id="r1", **kwargs):
    return f.commitment(
        team,
        day,
        hard=hard,
        source=kwargs.pop("source", "cup"),
        competition_id=competition,
        node_id=f"{team}/{competition}/{round_id}",
        **kwargs,
    )


def _season():
    return f.season(competitions=["elite"], cup_competitions=["cup"])


def _score(world, league, commitments, matches, **season):
    built = _season().model_copy(update=season)
    constraints = build_constraints(world, built, [league], f.commitment_set(*commitments))
    ctx = EvalContext(world=world, season=built, travel=ApiTravelModel(world), detail=True)
    return evaluate(matches, constraints, ctx)


def _home(team, away, day=DAY, venue=None, **kwargs):
    return f.match("elite", team, away, day, venue or f"v{team}", **kwargs)


def test_a_home_tie_takes_the_teams_own_ground_from_a_club_sharing_it():
    world, league = _world(CupTie(team="a", opponent="Odd", home=True))
    score = _score(world, league, [_commitment()], [_home("b", "c", venue="shared")])
    result = score.result("venue_double_booking")
    assert result.count == 1
    assert "Shared is taken by Ab's cup tie v Odd" in result.events[0].detail


def test_a_stated_ground_is_taken_instead_of_the_home_ground():
    world, league = _world(CupTie(team="a", opponent="Odd", home=True, venue="vc"))
    at_stated = _score(world, league, [_commitment()], [_home("c", "d")])
    at_own = _score(world, league, [_commitment()], [_home("b", "d", venue="shared")])
    assert at_stated.result("venue_double_booking").count == 1
    assert at_own.result("venue_double_booking").count == 0


@pytest.mark.parametrize("home", [False, None])
def test_an_away_tie_or_an_undrawn_side_takes_no_ground(home):
    # A non-tracked home side's ground is only a name, even a tracked one's.
    world, league = _world(CupTie(team="a", opponent="Odd", home=home, ground="Vc"))
    season = _season()
    commitments = f.commitment_set(_commitment())
    assert not home_ties(world, season, commitments)


def test_a_tie_the_team_is_out_of_takes_no_ground():
    world, _ = _world(CupTie(team="a", opponent="Odd", home=True))
    out = f.commitment_set(_commitment(hard=False, probability=0.0))
    assert not home_ties(world, _season(), out)


def test_the_ties_own_team_is_left_to_the_commitment_rule():
    world, league = _world(CupTie(team="b", opponent="Odd", home=True))
    score = _score(world, league, [_commitment("b")], [_home("b", "c", venue="shared")])
    assert score.result("venue_double_booking").count == 0
    assert score.result("cup_round_conflict").count == 1


def test_a_home_tie_follows_the_team_to_its_alternate_ground():
    world, _ = _world(CupTie(team="a", opponent="Odd", home=True))
    season = _season().model_copy(
        update={
            "alternate_venues": {"a": ["spare"]},
            "venue_blackouts": [VenueBlackout(venue="shared", date=DAY, reason="concert")],
        }
    )
    [tie] = home_ties(world, season, f.commitment_set(_commitment())).ties
    assert tie.venue == "spare"


@pytest.mark.parametrize("home_leg, taken", [("first", DAY), ("second", DAY + timedelta(days=7))])
def test_a_european_tie_takes_the_ground_on_its_home_leg_only(home_leg, taken):
    second = DAY + timedelta(days=7)
    europe = f.competition(
        "uecl",
        ["a"],
        format="european",
        european_rounds=[
            f.european_round(
                "q1",
                first_leg=f.european_leg(DAY),
                second_leg=f.european_leg(second),
                ties=[f.european_tie("a", opponent="Ajax", home_leg=home_leg, reached=True)],
            )
        ],
    )
    world, _ = _world(CupTie(team="c"), extra=[europe])
    commitments = f.commitment_set(
        *(
            _commitment(
                day=day,
                competition="uecl",
                round_id="q1",
                source="uefa",
                label=f"Conference League: q1 ({leg} leg)",
            )
            for leg, day in (("first", DAY), ("second", second))
        )
    )
    [tie] = home_ties(world, _season(), commitments).ties
    assert (tie.venue, tie.date) == ("shared", taken)
    assert tie.words(world) == "Ab's European tie v Ajax"


def test_no_search_day_is_offered_on_a_taken_ground():
    world, league = _world(CupTie(team="a", opponent="Odd", home=True))
    season = _season()
    commitments = f.commitment_set(_commitment())
    calendars = calendars_by_competition(build_calendar(world, season), [league])
    domains = DayDomains(
        calendars,
        commitments,
        grounds=Grounds(world, season),
        ties=home_ties(world, season, commitments),
    )
    assert not domains.allows("b", "c", "shared", "elite", DAY)
    assert domains.allows("b", "c", "shared", "elite", DAY + timedelta(days=1))
    assert domains.allows("c", "d", "vc", "elite", DAY)


def _conditional():
    """`a` may play at home on `DAY`; `b`, sharing its ground, has a league match there."""
    world, league = _world(CupTie(team="a", opponent="Odd", home=True))
    season = _season()
    commitments = f.commitment_set(_commitment(hard=False, probability=0.5))
    matches = [_home("b", "c", venue="shared")]
    return world, season, league, commitments, matches


def test_a_conditional_tie_breaks_nothing_and_needs_a_fallback_off_the_ground():
    world, season, league, commitments, matches = _conditional()
    planner = ContingencyPlanner(world, season, [league], commitments)
    assert planner.triggers_of(matches[0]) == ("a/cup/r1",)
    analysis = planner.analyse(ScheduleIndex(matches))
    [fallback] = analysis.plan.fallbacks.values()
    assert not analysis.plan.uncovered and not analysis.invalid
    assert (fallback.venue, fallback.date) != ("shared", DAY)
    score = _score(world, league, list(commitments), matches)
    assert score.result("venue_double_booking").count == 0
    assert score.result("contingency_coverage").count == 0


def test_a_conditional_tie_on_another_ground_exposes_nothing():
    world, season, league, commitments, _ = _conditional()
    planner = ContingencyPlanner(world, season, [league], commitments)
    assert planner.triggers_of(_home("c", "d")) == ()


def test_a_fallback_never_lands_on_a_certain_tie_and_avoids_a_conditional_one():
    world, league = _world(
        CupTie(team="a", opponent="Odd", home=True), CupTie(team="e", home=True, venue="vd")
    )
    season = _season()
    other = DAY + timedelta(days=1)
    for hard, expected in ((True, "taken by E's cup tie"), (False, None)):
        commitments = f.commitment_set(
            _commitment(hard=False), _commitment("e", other, hard=hard, probability=None)
        )
        planner = ContingencyPlanner(world, season, [league], commitments)
        match = _home("d", "c", day=DAY - timedelta(days=21))
        index = ScheduleIndex([match])
        reason = planner.invalid_reason(match, other, (), index)
        if expected:
            assert expected in reason
        else:
            assert reason is None
            assert planner.residual_risk(match, other, ("a/cup/r1",)) == 0.5


def test_a_certain_tie_forces_a_re_plan_to_move_the_match():
    world, league = _world(CupTie(team="a", opponent="Odd", home=True))
    season = _season()
    commitments = f.commitment_set(_commitment())
    constraints = build_constraints(world, season, [league], commitments)
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    matches = [_home("b", "c", venue="shared")]
    moves, stuck = repair_stuck(
        world, season, [league], commitments, constraints, ctx, matches, frozenset()
    )
    assert list(moves) == [matches[0].key] and not stuck
    assert moves[matches[0].key] != DAY


def test_an_outcome_that_brings_the_tie_takes_the_ground_in_the_robustness_check():
    world, season, league, commitments, matches = _conditional()
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    evaluator = ScenarioEvaluator(world, season, [league], [], commitments, ctx)
    played, _ = evaluator.score(matches, ContingencyPlan(), frozenset({"a/cup/r1"}))
    out, _ = evaluator.score(matches, ContingencyPlan(), frozenset())
    assert played.result("venue_double_booking").count == 1
    assert out.result("venue_double_booking").count == 0


@pytest.mark.parametrize("hard", [True, False])
def test_delta_scoring_agrees_with_the_full_evaluation(hard):
    world, season, league, _, _ = _conditional()
    commitments = f.commitment_set(_commitment(hard=hard, probability=None))
    constraints = build_constraints(world, season, [league], commitments)
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    away = DAY + timedelta(days=14)
    matches = [_home("b", "c", day=away, venue="shared"), _home("d", "e", day=away)]
    scorer = DeltaScorer(matches, constraints, ctx)
    for day in (DAY, DAY + timedelta(days=1), DAY, away):
        matches[0].date = day
        cost, _ = scorer.propose([0])
        scorer.accept()
        full = evaluate(list(scorer.matches), constraints, ctx)
        assert cost == pytest.approx(full.search_cost)
