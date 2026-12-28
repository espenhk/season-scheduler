"""The one fixture whose ground depends on another's date (#261)."""

from datetime import date, timedelta

import factories as f
import pytest

from terminliste.alternatives import apply_moves
from terminliste.external_schedule import load_external_schedule
from terminliste.model.grounds import Grounds
from terminliste.model.loader import load_world, validate_world
from terminliste.model.schema import PairedHomeGround, VenueBlackout
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext, ScheduleIndex
from terminliste.scoring.registry import build_constraints

DAY = date(2027, 9, 11)


@pytest.fixture(scope="module")
def world():
    return load_world("data")


def _season(world, *closed: str):
    season = world.seasons["2027"]
    blackouts = [*season.venue_blackouts, *(VenueBlackout(venue=v, date=DAY) for v in closed)]
    # Validated afresh: a copy would keep the cached closed days.
    return type(season).model_validate(season.model_dump() | {"venue_blackouts": blackouts})


def _matches(women: date, men: date, women_at: str = "koteng_arena"):
    return [
        f.match("toppserien_2027", "rosenborg_w", "molde_w", women, women_at),
        f.match("eliteserien_2027", "rosenborg_m", "molde_m", men, "lerkendal_stadion"),
    ]


def test_only_2027_pairs_a_ground_and_only_one_fixture(world):
    (pair,) = world.seasons["2027"].paired_home_grounds
    assert (pair.home_team, pair.away_team) == ("rosenborg_w", "molde_w")
    assert (pair.origin, pair.note) == ("owner's choice", "28 Dec 2026")
    assert not world.seasons["2026"].paired_home_grounds


@pytest.mark.parametrize("offset", [-3, -2, -1, 0, 1, 2, 3])
def test_the_ground_follows_how_far_apart_the_two_matches_are(world, offset):
    grounds = Grounds(world, _season(world))
    women, men = grounds.settle(_matches(DAY, DAY + timedelta(days=offset)))
    assert women.venue == ("lerkendal_stadion" if abs(offset) == 1 else "koteng_arena")
    assert men.venue == "lerkendal_stadion"


def test_closed_grounds_are_respected(world):
    adjacent, apart = DAY + timedelta(days=1), DAY + timedelta(days=9)
    # Koteng closed: Lerkendal as for any closed day, pairing or not.
    assert (
        Grounds(world, _season(world, "koteng_arena")).settle(_matches(DAY, apart))[0].venue
        == "lerkendal_stadion"
    )
    assert (
        Grounds(world, _season(world, "lerkendal_stadion")).settle(_matches(DAY, adjacent))[0].venue
        == "koteng_arena"
    )


def test_no_other_match_changes_ground(world):
    grounds = Grounds(world, _season(world))
    others = [
        f.match("toppserien_2027", "rosenborg_w", "brann_w", DAY, "koteng_arena"),
        f.match("toppserien_2027", "molde_w", "rosenborg_w", DAY, "molde_idrettspark_kunstgress"),
        f.match("eliteserien_2027", "rosenborg_m", "molde_m", DAY + timedelta(days=1), "x"),
        f.match("toppserien_2027", "brann_w", "molde_w", DAY, "stemmemyren"),
    ]
    assert grounds.settle(others) == others


def test_moving_either_match_settles_the_ground_again(world):
    grounds = Grounds(world, _season(world))
    matches = _matches(DAY, DAY + timedelta(days=7))
    women, men = (m.key for m in matches)
    for moves in ({men: DAY + timedelta(days=1)}, {women: DAY + timedelta(days=6)}):
        there = apply_moves(matches, moves, grounds)
        assert there[0].venue == "lerkendal_stadion"
        assert apply_moves(there, {men: DAY + timedelta(days=30)}, grounds)[0].venue == (
            "koteng_arena"
        )
    # A named ground stays while neither of the two moves.
    named = _matches(DAY, DAY + timedelta(days=7), "lerkendal_stadion")
    assert apply_moves(named, {}, grounds) == named


def test_the_same_day_breaks_a_hard_rule(world):
    season = _season(world)
    cut = world.for_season("2027")
    competitions = [cut.competition(c) for c in season.competitions]
    rules = {r.id: r for r in build_constraints(cut, season, competitions)}
    ctx = EvalContext(world=cut, season=season, travel=ApiTravelModel(cut))
    grounds = Grounds(cut, season)
    same_day = ScheduleIndex(grounds.settle(_matches(DAY, DAY)))
    assert rules["club_home_clash"].evaluate(same_day, ctx).count == 1
    one_ground = ScheduleIndex(_matches(DAY, DAY, "lerkendal_stadion"))
    assert rules["venue_double_booking"].evaluate(one_ground, ctx).count == 1


def test_a_pairing_is_checked_when_the_data_loads(world):
    good = world.seasons["2027"].paired_home_grounds[0]

    def errors(*pairs):
        season = world.seasons["2027"].model_copy(update={"paired_home_grounds": list(pairs)})
        broken = load_world("data")
        broken.seasons["2027"] = season
        return [e for e in validate_world(broken) if "paired_home_grounds" in e]

    def bad(**changes):
        return PairedHomeGround(**{**good.model_dump(), **changes})

    assert errors(good) == []
    assert "unknown team" in errors(bad(with_away_team="nobody"))[0]
    assert "unknown venue" in errors(bad(venue="moon"))[0]
    assert "two different teams" in errors(bad(away_team="rosenborg_w"))[0]
    assert "paired twice" in errors(good, good)[0]


def test_a_schedule_file_row_without_a_ground_gets_the_paired_one(world, tmp_path):
    def venues(named: str):
        path = tmp_path / "list.csv"
        path.write_text(
            "competition,date,home_team,away_team,venue\n"
            f"toppserien_2027,2027-09-11,rosenborg_w,molde_w,{named}\n"
            "eliteserien_2027,2027-09-12,rosenborg_m,molde_m,\n"
        )
        matches, _ = load_external_schedule(path, world)
        return {m.home_team: m.venue for m in matches}

    assert venues("")["rosenborg_w"] == "lerkendal_stadion"
    assert venues("koteng_arena")["rosenborg_w"] == "koteng_arena"
