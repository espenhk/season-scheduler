"""`higher_risk_match_day`: a configured fixture keeps off its listed weekdays (#246)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import factories as f
import pytest
from pydantic import ValidationError

from terminliste.model.loader import validate_world
from terminliste.model.schema import HigherRiskPairing
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.incremental import DeltaScorer
from terminliste.scoring.registry import build_constraints

SATURDAY, SUNDAY = date(2026, 8, 8), date(2026, 8, 9)


def _setup(**pairing):
    venues = [f.venue("v1"), f.venue("v2")]
    teams = [f.team("t1", "c1", "v1"), f.team("t2", "c2", "v2")]
    clubs = [f.club("c1", teams[:1]), f.club("c2", teams[1:])]
    comp = f.competition(
        "comp", ["t1", "t2"], weights={"preferred_weekday": 0.0, "higher_risk_match_day": 7.0}
    )
    world = f.world(clubs, venues, [comp])
    season = f.season(
        competitions=["comp"],
        higher_risk_matches=[
            HigherRiskPairing(
                **{
                    "home_team": "t1",
                    "away_team": "t2",
                    "avoid_weekdays": ["saturday"],
                    "reason": "police",
                    **pairing,
                }
            )
        ],
    )
    constraints = build_constraints(world, season, [comp])
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world), detail=True)
    return world, season, constraints, ctx


def _match(home, away, day):
    return f.match("comp", home, away, day, "v1" if home == "t1" else "v2")


@pytest.mark.parametrize(("home", "away"), [("t1", "t2"), ("t2", "t1")])
def test_saturday_scores_lower_than_sunday_by_the_weight_either_way_round(home, away):
    _, _, constraints, ctx = _setup()

    saturday = evaluate([_match(home, away, SATURDAY)], constraints, ctx)
    sunday = evaluate([_match(home, away, SUNDAY)], constraints, ctx)

    assert sunday.soft_total - saturday.soft_total == pytest.approx(7.0)
    (event,) = saturday.result("higher_risk_match_day").events
    assert event.match_keys == (_match(home, away, SATURDAY).key,)
    assert "Saturday" in event.detail and "police" in event.detail


def test_a_one_way_pairing_leaves_the_return_match_alone():
    _, _, constraints, ctx = _setup(both_ways=False)

    score = evaluate([_match("t2", "t1", SATURDAY)], constraints, ctx)

    assert score.result("higher_risk_match_day").count == 0


def test_delta_scoring_follows_the_match_on_and_off_the_day():
    _, _, constraints, ctx = _setup()
    matches = [_match("t2", "t1", SUNDAY)]
    scorer = DeltaScorer(matches, constraints, ctx)
    before = scorer.cost

    matches[0].date = SATURDAY

    assert scorer.propose([0])[0] == pytest.approx(before + 7.0)


def test_unknown_team_is_a_validation_error():
    world, season, _, _ = _setup(away_team="ghost")

    errors = validate_world(replace(world, seasons={season.id: season}))

    assert any("higher-risk" in e and "unknown team 'ghost'" in e for e in errors)


def test_unknown_weekday_is_rejected():
    with pytest.raises(ValidationError, match="unknown weekday"):
        _setup(avoid_weekdays=["caturday"])


def test_both_seasons_list_lillestrom_v_rosenborg_on_saturday(world):
    for season in world.seasons.values():
        (pairing,) = season.higher_risk_matches
        assert set(pairing.orientations) == {
            ("lillestrom_m", "rosenborg_m"),
            ("rosenborg_m", "lillestrom_m"),
        }
        assert pairing.avoid_weekdays == ["saturday"]
