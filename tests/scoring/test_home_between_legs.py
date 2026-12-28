"""`home_between_european_legs` and the tie lookup behind it (#188)."""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

from terminliste.frame import build_season_frame
from terminliste.replan import settle_frame
from terminliste.rounds.commitments import CommitmentSet, qualifying_ties
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.soft import HomeBetweenEuropeanLegs

FIRST, BETWEEN, SECOND = date(2026, 8, 6), date(2026, 8, 9), date(2026, 8, 13)


def _legs(probability=1.0, node_id="t1/q3", team="t1", qualifying=True):
    return [
        f.commitment(
            team,
            day,
            probability=probability,
            node_id=node_id,
            label=f"UECL: Q3 ({leg} leg)",
            tie_legs=(FIRST, SECOND) if qualifying else None,
        )
        for leg, day in (("first", FIRST), ("second", SECOND))
    ]


def _score(matches, commitments, weights=None):
    venues = [f.venue("v1"), f.venue("v2")]
    clubs = [
        f.club("c1", [f.team("t1", "c1", "v1")]),
        f.club("c2", [f.team("t2", "c2", "v2")]),
    ]
    comp = f.competition(
        "comp", ["t1", "t2"], weights=weights or {"home_between_european_legs": 10.0}
    )
    world = f.world(clubs, venues, [comp])
    rule = HomeBetweenEuropeanLegs(competitions=[comp], ties=qualifying_ties(commitments))
    ctx = EvalContext(world=world, season=f.season(competitions=["comp"]), travel=None, detail=True)
    return evaluate(matches, [rule], ctx).result("home_between_european_legs")


def _home(day):
    return f.match("comp", "t1", "t2", day, "v1")


def test_home_between_the_legs_scores_the_weight():
    result = _score([_home(BETWEEN)], _legs())

    assert (result.total, result.count, result.opportunities) == (10.0, 1, 1)
    (event,) = result.events
    assert event.team_ids == ("t1",)
    assert event.match_keys == (_home(BETWEEN).key,)


def test_away_between_the_legs_scores_nothing():
    result = _score([f.match("comp", "t2", "t1", BETWEEN, "v2")], _legs())

    assert (result.total, result.count, result.opportunities) == (0.0, 0, 1)


@pytest.mark.parametrize("day", [date(2026, 8, 2), FIRST, SECOND, date(2026, 8, 16)])
def test_no_match_between_the_legs_is_neutral(day):
    result = _score([_home(day)], _legs())

    assert (result.total, result.count, result.opportunities) == (0.0, 0, 0)


def test_the_reward_is_scaled_by_the_chance_of_playing_the_tie():
    assert _score([_home(BETWEEN)], _legs(probability=0.25)).total == 2.5


def test_alternative_ties_add_up_to_the_expected_reward():
    commitments = [*_legs(0.3, "t1/el"), *_legs(0.45, "t1/uecl")]

    assert _score([_home(BETWEEN)], commitments).total == pytest.approx(7.5)


def test_a_tie_with_no_chance_or_no_qualifying_leg_is_ignored():
    assert qualifying_ties(_legs(probability=0.0)) == []
    assert qualifying_ties(_legs(qualifying=False)) == []


def test_the_tie_carries_both_leg_dates():
    (tie,) = qualifying_ties(_legs(probability=0.5))

    assert (tie.team_id, tie.first_leg, tie.second_leg, tie.probability, tie.name) == (
        "t1",
        FIRST,
        SECOND,
        0.5,
        "UECL: Q3",
    )
    assert tie.matches_between([_home(BETWEEN), _home(SECOND)]) == [_home(BETWEEN)]


def test_2026_ties_are_qualifying_rounds_and_play_offs_only(world, season):
    frame, _ = build_season_frame(world, season)

    nodes = {tie.node_id for tie in qualifying_ties(frame.commitments)}

    assert "brann_m/conference_league_2026/q2" in nodes
    assert "viking_m/champions_league_2026/playoff" in nodes
    assert {node.split("/")[1] for node in nodes}.isdisjoint(
        world.competition(c).id
        for c in season.european_competitions
        if world.competition(c).is_main_tournament
    )
    # Neither the one-host mini-tournament nor the Europa Cup's last 16.
    assert not any(n.endswith("womens_champions_league_2026/q2") for n in nodes)
    assert not any(n.endswith("womens_europa_cup_2026/r16") for n in nodes)


def test_the_rule_is_only_built_when_there_is_a_qualifying_tie(world, season):
    competitions = [world.competition(c) for c in season.competitions]
    frame, _ = build_season_frame(world, season)

    def ids(commitments):
        return {c.id for c in build_constraints(world, season, competitions, commitments)}

    assert "home_between_european_legs" in ids(frame.commitments)
    assert "home_between_european_legs" not in ids(
        CommitmentSet(c for c in frame.commitments if c.source == "cup")
    )


def test_a_surviving_leg_still_carries_the_whole_tie():
    for leg in _legs():
        (tie,) = qualifying_ties([leg])
        assert (tie.first_leg, tie.second_leg, tie.name) == (FIRST, SECOND, "UECL: Q3")


@pytest.mark.parametrize(
    ("freeze", "team", "day"),
    [
        (date(2026, 8, 29), "rosenborg_w", date(2026, 8, 30)),
        (date(2026, 8, 29), "valerenga_w", date(2026, 8, 29)),
        (date(2026, 8, 9), "brann_m", date(2026, 8, 9)),
    ],
)
def test_a_freeze_between_the_legs_keeps_the_open_home_match_scoring(
    world, season, freeze, team, day
):
    frame, _ = build_season_frame(world, season)
    competitions = [world.competition(c) for c in season.competitions]

    def ties(commitments):
        return [t for t in qualifying_ties(commitments) if t.team_id == team and t.between(day)]

    settled = settle_frame(frame, freeze).commitments
    first_legs = {t.first_leg for t in ties(frame.commitments)}
    # The first leg itself is gone, yet the ties are the ones the season had.
    assert not first_legs & {c.date for c in settled.for_team(team)}
    assert ties(settled) == ties(frame.commitments) != []

    rule = next(
        c
        for c in build_constraints(world, season, competitions, settled)
        if c.id == "home_between_european_legs"
    )
    competition = next(c for c in competitions if team in c.teams)
    opponent = next(t for t in competition.teams if t != team)
    match = f.match(competition.id, team, opponent, day, world.team(team).home_venue)
    ctx = EvalContext(world=world, season=season, travel=None)
    assert evaluate([match], [rule], ctx).result(rule.id).total > 0
