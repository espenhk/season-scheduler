"""Soft constraints: reward/penalty direction and the away-day travel cutoff."""

from __future__ import annotations

from datetime import date, timedelta

import factories as f
import pytest

from terminliste.external_schedule import drop_round_rules
from terminliste.model.schema import StartFinishExemption
from terminliste.model.schema import TvTimeSpread as TvTimeSpreadConfig
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.soft import (
    ConsecutiveAwayDays,
    ConsecutiveHomeDays,
    GrassAwayRoundOne,
    GrassSeasonEdge,
    HomeAwayBalance,
    HomeAwayBreaks,
    LateKickoffLongTravel,
    PreferredWeekday,
    RematchGap,
    RestComfort,
    RivalryFixtureOnDate,
    SeasonStartFinish,
    SoftVenuePreference,
    TvTimeSpread,
    calendar_order,
)


class _FixedTravel:
    """Returns caller-set hours for every pair; road time defaults to the best time."""

    def __init__(self, hours: float, road: float | None = None):
        self._hours = hours
        self._road = hours if road is None else road

    def hours(self, a, b):
        return self._hours

    def road_hours(self, a, b):
        return self._road


def _ctx(world, season, travel=None):
    return EvalContext(world=world, season=season, travel=travel or _FixedTravel(1.0), detail=True)


def _dual_club_world(venue_a="v1", venue_b="v2"):
    va, vb = f.venue(venue_a), f.venue(venue_b)
    men = f.team("dual_m", "dual", venue_a, gender="men")
    women = f.team("dual_w", "dual", venue_b, gender="women")
    opp_m = f.team("opp_m", "opp1", venue_a, gender="men")
    opp_w = f.team("opp_w", "opp2", venue_b, gender="women")
    clubs = [f.club("dual", [men, women]), f.club("opp1", [opp_m]), f.club("opp2", [opp_w])]
    comp_m = f.competition(
        "elite",
        ["dual_m", "opp_m"],
        gender="men",
        weights={"consecutive_home_days": 25.0, "consecutive_away_days": 15.0},
    )
    comp_w = f.competition(
        "topp",
        ["dual_w", "opp_w"],
        gender="women",
        weights={"consecutive_home_days": 25.0, "consecutive_away_days": 15.0},
    )
    world = f.world(clubs, [va, vb], [comp_m, comp_w])
    season = f.season(competitions=["elite", "topp"])
    return world, season, comp_m, comp_w


# -- preferred_weekday -----------------------------------------------------


def test_preferred_weekday_rewards_matches_on_the_configured_day():
    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition(
        "comp", ["t1", "t2"], preferred_weekday="sunday", weights={"preferred_weekday": 4.0}
    )
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])

    sunday = date(2026, 6, 7)
    assert sunday.weekday() == 6
    on_day = [f.match("comp", "t1", "t2", sunday, "v1")]
    result = evaluate(on_day, [PreferredWeekday(competitions=[comp])], _ctx(world, season))
    assert result.result("preferred_weekday").total == 4.0

    off_day = [f.match("comp", "t1", "t2", sunday.replace(day=8), "v1")]  # Monday
    result = evaluate(off_day, [PreferredWeekday(competitions=[comp])], _ctx(world, season))
    assert result.result("preferred_weekday").total == 0.0


# -- consecutive_home_days ---------------------------------------------------


def test_consecutive_home_days_rewards_adjacent_home_dates_either_order():
    world, season, comp_m, comp_w = _dual_club_world()
    constraint = ConsecutiveHomeDays(competitions=[comp_m, comp_w])

    women_then_men = [
        f.match("topp", "dual_w", "opp_w", date(2026, 6, 6), "v2"),
        f.match("elite", "dual_m", "opp_m", date(2026, 6, 7), "v1"),
    ]
    result = evaluate(women_then_men, [constraint], _ctx(world, season))
    assert result.result("consecutive_home_days").count == 1

    men_then_women = [
        f.match("elite", "dual_m", "opp_m", date(2026, 6, 6), "v1"),
        f.match("topp", "dual_w", "opp_w", date(2026, 6, 7), "v2"),
    ]
    result = evaluate(men_then_women, [constraint], _ctx(world, season))
    assert result.result("consecutive_home_days").count == 1


def test_consecutive_home_days_does_not_fire_two_days_apart():
    world, season, comp_m, comp_w = _dual_club_world()
    constraint = ConsecutiveHomeDays(competitions=[comp_m, comp_w])
    matches = [
        f.match("topp", "dual_w", "opp_w", date(2026, 6, 5), "v2"),
        f.match("elite", "dual_m", "opp_m", date(2026, 6, 7), "v1"),
    ]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("consecutive_home_days").count == 0


# -- consecutive_away_days ---------------------------------------------------


def test_consecutive_away_days_rewards_within_travel_range_and_not_beyond():
    world, season, comp_m, comp_w = _dual_club_world()
    constraint = ConsecutiveAwayDays(competitions=[comp_m, comp_w])
    matches = [
        f.match("elite", "opp_m", "dual_m", date(2026, 6, 6), "v1"),
        f.match("topp", "opp_w", "dual_w", date(2026, 6, 7), "v2"),
    ]

    close_ctx = _ctx(world, season, travel=_FixedTravel(2.0))
    close_result = evaluate(matches, [constraint], close_ctx)
    assert close_result.result("consecutive_away_days").total > 0

    far_ctx = _ctx(world, season, travel=_FixedTravel(20.0))
    far_result = evaluate(matches, [constraint], far_ctx)
    assert far_result.result("consecutive_away_days").total == 0


def test_consecutive_away_days_zero_hours_scores_near_full_weight():
    world, season, comp_m, comp_w = _dual_club_world()
    constraint = ConsecutiveAwayDays(competitions=[comp_m, comp_w])
    matches = [
        f.match("elite", "opp_m", "dual_m", date(2026, 6, 6), "v1"),
        f.match("topp", "opp_w", "dual_w", date(2026, 6, 7), "v2"),
    ]
    ctx = _ctx(world, season, travel=_FixedTravel(0.0))
    result = evaluate(matches, [constraint], ctx)
    assert result.result("consecutive_away_days").total == 15.0  # full weight, no falloff


# -- home_away_breaks ---------------------------------------------------


def test_home_away_breaks_fires_on_a_run_of_three_but_not_two():
    v = f.venue("v1")
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(4)]
    clubs = [f.club(f"c{i}", [teams[i]]) for i in range(4)]
    comp = f.competition("comp", [t.id for t in teams], weights={"home_away_breaks": 8.0})
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])
    constraint = HomeAwayBreaks(competitions=[comp])

    two_in_a_row = [
        f.match("comp", "t0", "t1", date(2026, 6, 1), "v1", round_index=0),
        f.match("comp", "t0", "t2", date(2026, 6, 5), "v1", round_index=1),
        f.match("comp", "t3", "t0", date(2026, 6, 9), "v1", round_index=2),
    ]
    result = evaluate(two_in_a_row, [constraint], _ctx(world, season))
    assert result.result("home_away_breaks").total == 0.0

    three_in_a_row = [
        f.match("comp", "t0", "t1", date(2026, 6, 1), "v1", round_index=0),
        f.match("comp", "t0", "t2", date(2026, 6, 5), "v1", round_index=1),
        f.match("comp", "t0", "t3", date(2026, 6, 9), "v1", round_index=2),
    ]
    result = evaluate(three_in_a_row, [constraint], _ctx(world, season))
    assert result.result("home_away_breaks").total == -8.0


# -- season_start_finish ---------------------------------------------------


def _t0_sequence(sequence: str, exempt: frozenset[str] = frozenset()):
    """Score `season_start_finish` for t0 playing `sequence` of H and A."""
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(len(sequence) + 1)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams)]
    comp = f.competition("comp", [t.id for t in teams], weights={"season_start_finish": 8.0})
    world = f.world(clubs, [f.venue("v1")], [comp])
    matches = [
        f.match(
            "comp",
            *(("t0", f"t{i + 1}") if side == "H" else (f"t{i + 1}", "t0")),
            date(2026, 6, 1 + 4 * i),
            "v1",
            round_index=i,
        )
        for i, side in enumerate(sequence)
    ]
    # Only t0 is scored: its opponents each play one match.
    constraint = SeasonStartFinish(competitions=[comp], exempt=exempt)
    season = f.season(competitions=["comp"])
    return evaluate(matches, [constraint], _ctx(world, season)).result("season_start_finish")


@pytest.mark.parametrize(
    "sequence,total",
    [
        ("HAHA", 0.0),
        ("AHAH", 0.0),
        ("HHAA", -8.0),  # opens with two home
        ("AAHH", -8.0),  # opens with two away
        ("HAAH", -8.0),  # home first and last
        ("AHHA", -8.0),  # away first and last
        ("HHAH", -16.0),
        ("AAHA", -16.0),
    ],
)
def test_season_start_finish_penalises_each_unbalanced_end(sequence, total):
    assert _t0_sequence(sequence).total == total


def test_season_start_finish_charges_a_two_match_season_once():
    result = _t0_sequence("HH")
    assert (result.total, result.count, result.opportunities) == (-8.0, 1, 1)


def test_season_start_finish_skips_an_exempt_team():
    result = _t0_sequence("AAHA", exempt=frozenset({"t0"}))
    assert (result.total, result.count, result.opportunities) == (0.0, 0, 0)


def test_season_start_finish_exemption_comes_from_the_season_file(world, season, competitions):
    team = competitions[0].teams[0]
    declared = season.model_copy(
        update={"start_finish_exemptions": [StartFinishExemption(team=team, reason="pitch work")]}
    )
    rules = {c.id: c for c in build_constraints(world, declared, competitions)}
    assert rules["season_start_finish"].exempt == {team}


# -- rematch_gap ------------------------------------------------------------


def _rematch(second_round: int, *, moved: bool = False, day: date = date(2026, 9, 1)):
    """Score two meetings of t0 and t1, in round 1 and `second_round` of 30."""
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(16)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams)]
    comp = f.competition("comp", [t.id for t in teams])
    world = f.world(clubs, [f.venue("v1")], [comp])
    matches = [
        f.match("comp", "t0", "t1", date(2026, 4, 1), "v1", round_index=0),
        f.match("comp", "t1", "t0", day, "v1", leg=2, round_index=second_round - 1, moved=moved),
    ]
    season = f.season(competitions=["comp"])
    constraint = RematchGap(competitions=[comp])
    return evaluate(matches, [constraint], _ctx(world, season)).result("rematch_gap")


@pytest.mark.parametrize(
    "second_round,total,short",
    [
        (2, -24.0, 1),  # gap 1, three rounds short
        (4, -8.0, 1),  # gap 3
        (5, 0.0, 0),  # at the minimum of 4
        (16, 1.0, 0),  # one leg apart: the whole reward
        (30, 1.0, 0),  # capped there
    ],
)
def test_rematch_gap_penalises_short_gaps_and_rewards_distance(second_round, total, short):
    result = _rematch(second_round)
    assert (result.total, result.count) == (total, short)
    assert (result.achieved, result.opportunities) == (1 - short, 1)
    assert sum(e.delta for e in result.events) == total


def test_rematch_gap_reward_grows_with_the_distance():
    assert 0.0 < _rematch(8).total < _rematch(12).total < 1.0


@pytest.mark.parametrize("second_round", [3, 12])
def test_rematch_gap_judges_a_moved_match_by_its_original_round(second_round):
    in_slot = _rematch(second_round)
    moved = _rematch(second_round, moved=True, day=date(2026, 4, 4))
    assert moved.total == in_slot.total


def _six_rounds(order: list[int], moved_day: date | None = None):
    """t0 v t1 in rounds 0 and 5, played a week apart in `order` of round numbers."""
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(14)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams)]
    comp = f.competition("comp", [t.id for t in teams])
    world = f.world(clubs, [f.venue("v1")], [comp])
    day = {r: date(2026, 4, 1) + timedelta(weeks=i) for i, r in enumerate(order)}
    matches = [
        f.match("comp", "t0", "t1", day[0], "v1", round_index=0),
        f.match(
            "comp", "t1", "t0", moved_day or day[5], "v1",
            leg=2, round_index=5, moved=moved_day is not None,
        ),
    ]  # fmt: skip
    matches += [
        f.match("comp", f"t{2 + 2 * r}", f"t{3 + 2 * r}", day[r], "v1", round_index=r)
        for r in range(6)
    ]
    season = f.season(competitions=["comp"])
    constraint = RematchGap(competitions=[comp])
    return evaluate(matches, [constraint], _ctx(world, season)).result("rematch_gap")


def test_rematch_gap_counts_rounds_as_played_not_as_numbered():
    assert _six_rounds([0, 1, 2, 3, 4, 5]).count == 0
    # Round 5 is played second.
    swapped = _six_rounds([0, 5, 2, 3, 4, 1])
    assert (swapped.total, swapped.count) == (-24.0, 1)


def test_rematch_gap_places_a_moved_match_with_the_rest_of_its_round():
    in_slot = _six_rounds([0, 5, 2, 3, 4, 1])
    moved = _six_rounds([0, 5, 2, 3, 4, 1], moved_day=date(2026, 9, 1))
    assert (moved.total, moved.count) == (in_slot.total, 1)


def test_a_round_with_every_match_moved_stays_behind_the_one_before_it():
    days = {0: date(2026, 4, 1), 1: None, 2: date(2026, 4, 8), 3: date(2026, 4, 4)}
    assert calendar_order(days) == (0, 1, 3, 2)


def test_rematch_gap_is_dropped_for_a_league_with_unknown_rounds(world, season, competitions):
    rules = build_constraints(world, season, competitions)
    unknown = frozenset(c.id for c in competitions)
    assert "rematch_gap" not in {c.id for c in drop_round_rules(rules, unknown)}


# -- home_away_balance -----------------------------------------------------


def test_home_away_balance_penalises_a_lopsided_half():
    v = f.venue("v1")
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(6)]
    clubs = [f.club(f"c{i}", [teams[i]]) for i in range(6)]
    comp = f.competition("comp", [t.id for t in teams], weights={"home_away_balance": 6.0})
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])
    constraint = HomeAwayBalance(competitions=[comp])

    # t0 plays all 5 opponents at home first, then all 5 away (a double
    # league's naive leg order, unbalanced within each half). First half is
    # 5 matches, all home -> drift 5, over the tolerance of 2 by 3.
    lopsided = [
        f.match("comp", "t0", "t1", date(2026, 6, 1), "v1", round_index=0),
        f.match("comp", "t0", "t2", date(2026, 6, 5), "v1", round_index=1),
        f.match("comp", "t0", "t3", date(2026, 6, 9), "v1", round_index=2),
        f.match("comp", "t0", "t4", date(2026, 6, 13), "v1", round_index=3),
        f.match("comp", "t0", "t5", date(2026, 6, 17), "v1", round_index=4),
        f.match("comp", "t1", "t0", date(2026, 6, 21), "v1", round_index=5),
        f.match("comp", "t2", "t0", date(2026, 6, 25), "v1", round_index=6),
        f.match("comp", "t3", "t0", date(2026, 6, 29), "v1", round_index=7),
        f.match("comp", "t4", "t0", date(2026, 7, 3), "v1", round_index=8),
        f.match("comp", "t5", "t0", date(2026, 7, 7), "v1", round_index=9),
    ]
    result = evaluate(lopsided, [constraint], _ctx(world, season))
    # Both halves are equally lopsided (5 home then 5 away), so both are
    # charged: 6.0 * (5-2) each, -36 total.
    assert result.result("home_away_balance").total == -36.0


# -- rest_comfort ---------------------------------------------------------


def test_rest_comfort_penalises_gaps_between_minimum_and_comfortable():
    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition(
        "comp",
        ["t1", "t2"],
        min_rest_days=3,
        comfortable_rest_days=6,
        weights={"rest_comfort": 3.0},
    )
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])
    constraint = RestComfort(competitions=[comp])

    # Exactly at the minimum (3 rest days): comfortable shortfall of 3.
    tight = [
        f.match("comp", "t1", "t2", date(2026, 6, 1), "v1", round_index=0),
        f.match("comp", "t2", "t1", date(2026, 6, 5), "v1", round_index=1),
    ]
    result = evaluate(tight, [constraint], _ctx(world, season))
    # Charged once per team whose own sequence has the gap — both teams see
    # the same shortfall here, so -9 (3.0 * (6-3)) each, -18 total.
    assert result.result("rest_comfort").total == -18.0

    # At the comfortable target: no penalty.
    comfortable = [
        f.match("comp", "t1", "t2", date(2026, 6, 1), "v1", round_index=0),
        f.match("comp", "t2", "t1", date(2026, 6, 8), "v1", round_index=1),
    ]
    result = evaluate(comfortable, [constraint], _ctx(world, season))
    assert result.result("rest_comfort").total == 0.0


# -- soft_venue_preference -------------------------------------------------


def test_soft_venue_preference_penalises_discouraged_dates_only():
    from terminliste.model.schema import DatedNote

    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition("comp", ["t1", "t2"], weights={"soft_venue_preference": 5.0})
    world = f.world(clubs, [v], [comp])
    discouraged_day = date(2026, 7, 4)
    season = f.season(
        competitions=["comp"], discouraged_dates=[DatedNote(date=discouraged_day, reason="holiday")]
    )
    constraint = SoftVenuePreference(competitions=[comp])

    on_discouraged = [f.match("comp", "t1", "t2", discouraged_day, "v1")]
    result = evaluate(on_discouraged, [constraint], _ctx(world, season))
    assert result.result("soft_venue_preference").total == -5.0

    elsewhere = [f.match("comp", "t1", "t2", discouraged_day.replace(day=5), "v1")]
    result = evaluate(elsewhere, [constraint], _ctx(world, season))
    assert result.result("soft_venue_preference").total == 0.0


def test_soft_venue_preference_charges_a_range_like_a_date_up_to_both_edges():
    from terminliste.model.schema import DiscouragedRange

    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition("comp", ["t1", "t2"], weights={"soft_venue_preference": 5.0})
    world = f.world(clubs, [v], [comp])
    season = f.season(
        competitions=["comp"],
        discouraged_ranges=[
            DiscouragedRange(start=date(2026, 7, 6), end=date(2026, 7, 26), reason="holiday")
        ],
    )
    constraint = SoftVenuePreference(competitions=[comp])

    for day, expected in [(5, 0.0), (6, -5.0), (26, -5.0), (27, 0.0)]:
        matches = [f.match("comp", "t1", "t2", date(2026, 7, day), "v1")]
        result = evaluate(matches, [constraint], _ctx(world, season))
        assert result.result("soft_venue_preference").total == expected

    matches = [f.match("comp", "t1", "t2", date(2026, 7, 6), "v1")]
    result = evaluate(matches, [constraint], _ctx(world, season))
    (event,) = result.result("soft_venue_preference").events
    assert event.detail.endswith("holiday (2026-07-06 to 2026-07-26)")


@pytest.mark.parametrize("scope", [{"gender": "women"}, {"competitions": ["women"]}])
def test_soft_venue_preference_range_is_scoped_to_its_competitions(scope):
    from terminliste.model.schema import DiscouragedRange

    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    men = f.competition("men", ["t1", "t2"], gender="men")
    women = f.competition("women", ["t1", "t2"], gender="women")
    world = f.world(clubs, [v], [men, women])
    day = date(2026, 7, 11)
    season = f.season(
        competitions=["men", "women"],
        discouraged_ranges=[DiscouragedRange(start=day, end=day, **scope)],
    )
    constraint = SoftVenuePreference(competitions=[men, women])

    matches = [f.match(c, "t1", "t2", day, "v1") for c in ("men", "women")]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("soft_venue_preference").count == 1
    assert result.result("soft_venue_preference").events[0].match_keys == (matches[1].key,)


# -- grass_away_round_one --------------------------------------------------


def test_grass_away_round_one_rewards_a_grass_club_playing_away_in_round_one():
    v_grass, v_artificial = (
        f.venue("v_grass", surface="grass"),
        f.venue("v_artificial", surface="artificial"),
    )
    t_grass = f.team("t_grass", "c1", "v_grass")
    t_artificial = f.team("t_artificial", "c2", "v_artificial")
    clubs = [f.club("c1", [t_grass]), f.club("c2", [t_artificial])]
    comp = f.competition("comp", ["t_grass", "t_artificial"], weights={"grass_away_round_one": 4.0})
    world = f.world(clubs, [v_grass, v_artificial], [comp])
    season = f.season(competitions=["comp"])
    constraint = GrassAwayRoundOne(competitions=[comp])

    grass_away = [
        f.match("comp", "t_artificial", "t_grass", date(2026, 3, 15), "v_artificial", round_index=0)
    ]
    result = evaluate(grass_away, [constraint], _ctx(world, season))
    assert result.result("grass_away_round_one").total == 4.0

    grass_home = [
        f.match("comp", "t_grass", "t_artificial", date(2026, 3, 15), "v_grass", round_index=0)
    ]
    result = evaluate(grass_home, [constraint], _ctx(world, season))
    assert result.result("grass_away_round_one").total == 0.0


def test_grass_away_round_one_is_silent_outside_round_one():
    v_grass, v_artificial = (
        f.venue("v_grass", surface="grass"),
        f.venue("v_artificial", surface="artificial"),
    )
    t_grass = f.team("t_grass", "c1", "v_grass")
    t_artificial = f.team("t_artificial", "c2", "v_artificial")
    clubs = [f.club("c1", [t_grass]), f.club("c2", [t_artificial])]
    comp = f.competition("comp", ["t_grass", "t_artificial"], weights={"grass_away_round_one": 4.0})
    world = f.world(clubs, [v_grass, v_artificial], [comp])
    season = f.season(competitions=["comp"])
    constraint = GrassAwayRoundOne(competitions=[comp])

    later_round = [
        f.match("comp", "t_artificial", "t_grass", date(2026, 3, 22), "v_artificial", round_index=1)
    ]
    result = evaluate(later_round, [constraint], _ctx(world, season))
    assert result.result("grass_away_round_one").total == 0.0


# -- grass_season_edge ------------------------------------------------------


def _grass_edge_world(surface="grass", lat=60.0, weight=2.0):
    v_home, v_away = f.venue("v_home", lat=lat, surface=surface), f.venue("v_away")
    home, away = f.team("home", "c1", "v_home"), f.team("away", "c2", "v_away")
    clubs = [f.club("c1", [home]), f.club("c2", [away])]
    comp = f.competition("comp", ["home", "away"], weights={"grass_season_edge": weight})
    return f.world(clubs, [v_home, v_away], [comp]), f.season(competitions=["comp"]), comp


def _edge_score(day, **world_kwargs):
    world, season, comp = _grass_edge_world(**world_kwargs)
    matches = [f.match("comp", "home", "away", day, "v_home")]
    return evaluate(matches, [GrassSeasonEdge(competitions=[comp])], _ctx(world, season)).result(
        "grass_season_edge"
    )


def test_grass_season_edge_penalises_by_days_outside_the_window():
    result = _edge_score(date(2026, 4, 1))  # 14 days before the Apr 15 cutoff
    assert result.total == -4.0
    assert result.count == 1
    assert _edge_score(date(2026, 11, 29)).total == -4.0  # 14 days after Nov 15


def test_grass_season_edge_is_silent_inside_the_window_and_on_artificial_turf():
    assert _edge_score(date(2026, 6, 7)).total == 0.0
    assert _edge_score(date(2026, 4, 1), surface="artificial").total == 0.0


def test_grass_season_edge_cutoffs_shift_with_latitude():
    south = _edge_score(date(2026, 4, 20), lat=58.0)
    north = _edge_score(date(2026, 4, 20), lat=69.0)  # spring cutoff moves 36 days later
    assert south.total == 0.0
    assert north.total < 0.0
    assert _edge_score(date(2026, 11, 1), lat=69.0).total < 0.0


def test_grass_season_edge_cutoff_days_themselves_are_inside_the_window():
    assert _edge_score(date(2026, 4, 15)).total == 0.0
    assert _edge_score(date(2026, 11, 15)).total == 0.0


def test_grass_season_edge_southern_venue_gets_a_later_autumn_cutoff():
    assert _edge_score(date(2026, 11, 20), lat=58.0).total == 0.0


def test_grass_season_edge_weight_is_per_competition():
    assert _edge_score(date(2026, 4, 1), weight=4.0).total == -8.0


# -- late_kickoff_long_travel -----------------------------------------------


def _late_kickoff_world():
    v_home, v_away = f.venue("v_home"), f.venue("v_away")
    home = f.team("home", "c1", "v_home")
    away = f.team("away", "c2", "v_away")
    clubs = [f.club("c1", [home]), f.club("c2", [away])]
    comp = f.competition("comp", ["home", "away"], weights={"late_kickoff_long_travel": 6.0})
    world = f.world(clubs, [v_home, v_away], [comp])
    season = f.season(competitions=["comp"])
    return world, season, comp


def test_late_kickoff_long_travel_fires_only_when_both_late_and_far():
    world, season, comp = _late_kickoff_world()
    constraint = LateKickoffLongTravel(competitions=[comp])
    sunday = date(2026, 6, 7)

    late_and_far = [f.match("comp", "home", "away", sunday, "v_home", kickoff_time="20:00")]
    result = evaluate(late_and_far, [constraint], _ctx(world, season, travel=_FixedTravel(8.0)))
    assert result.result("late_kickoff_long_travel").total == -6.0

    early_and_far = [f.match("comp", "home", "away", sunday, "v_home", kickoff_time="14:00")]
    result = evaluate(early_and_far, [constraint], _ctx(world, season, travel=_FixedTravel(8.0)))
    assert result.result("late_kickoff_long_travel").total == 0.0

    late_and_close = [f.match("comp", "home", "away", sunday, "v_home", kickoff_time="20:00")]
    result = evaluate(late_and_close, [constraint], _ctx(world, season, travel=_FixedTravel(1.0)))
    assert result.result("late_kickoff_long_travel").total == 0.0


@pytest.mark.parametrize(("road", "expected"), [(8.0, -6.0), (4.0, -6.0), (3.9, 0.0)])
def test_late_kickoff_long_travel_judges_the_trip_by_road(road, expected):
    world, season, comp = _late_kickoff_world()
    match = f.match("comp", "home", "away", date(2026, 6, 7), "v_home", kickoff_time="20:00")
    travel = _FixedTravel(1.0, road=road)
    ctx = _ctx(world, season, travel=travel)
    result = evaluate([match], [LateKickoffLongTravel(competitions=[comp])], ctx)
    assert result.result("late_kickoff_long_travel").total == expected


def test_late_kickoff_long_travel_threshold_is_per_competition():
    world, season, comp = _late_kickoff_world()
    comp = comp.model_copy(update={"long_travel_hours": 6.0})
    match = f.match("comp", "home", "away", date(2026, 6, 7), "v_home", kickoff_time="20:00")
    ctx = _ctx(world, season, travel=_FixedTravel(5.0))
    result = evaluate([match], [LateKickoffLongTravel(competitions=[comp])], ctx)
    assert result.result("late_kickoff_long_travel").total == 0.0


def test_late_kickoff_long_travel_is_silent_off_sunday_or_without_a_kickoff():
    world, season, comp = _late_kickoff_world()
    constraint = LateKickoffLongTravel(competitions=[comp])

    saturday = date(2026, 6, 6)
    on_saturday = [f.match("comp", "home", "away", saturday, "v_home", kickoff_time="20:00")]
    result = evaluate(on_saturday, [constraint], _ctx(world, season, travel=_FixedTravel(8.0)))
    assert result.result("late_kickoff_long_travel").total == 0.0

    sunday = date(2026, 6, 7)
    no_kickoff = [f.match("comp", "home", "away", sunday, "v_home")]
    result = evaluate(no_kickoff, [constraint], _ctx(world, season, travel=_FixedTravel(8.0)))
    assert result.result("late_kickoff_long_travel").total == 0.0


# -- rivalry_fixture_on_date -------------------------------------------------


def test_rivalry_fixture_on_date_rewards_the_right_pairing_and_home_side():
    from terminliste.model.schema import RivalryFixture

    v1, v2 = f.venue("v1"), f.venue("v2")
    t1 = f.team("t1", "c1", "v1")
    t2 = f.team("t2", "c2", "v2")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition("comp", ["t1", "t2"])
    world = f.world(clubs, [v1, v2], [comp])
    rivalry = RivalryFixture(
        id="derby",
        date=date(2026, 5, 16),
        competition="comp",
        team_even_year_home="t1",
        team_odd_year_home="t2",
        weight=20.0,
    )
    even_season = f.season(competitions=["comp"], rivalry_fixtures=[rivalry], year=2026)
    odd_season = f.season(competitions=["comp"], rivalry_fixtures=[rivalry], year=2027)
    constraint = RivalryFixtureOnDate(fixtures=[rivalry], season_year=2026)

    t1_home = [f.match("comp", "t1", "t2", date(2026, 5, 16), "v1")]
    assert (
        evaluate(t1_home, [constraint], _ctx(world, even_season))
        .result("rivalry_fixture_on_date")
        .total
        == 20.0
    )

    # Same pairing, wrong home side for an even year: no reward.
    t2_home = [f.match("comp", "t2", "t1", date(2026, 5, 16), "v2")]
    assert (
        evaluate(t2_home, [constraint], _ctx(world, even_season))
        .result("rivalry_fixture_on_date")
        .total
        == 0.0
    )

    # An odd-year constraint wants t2 at home instead.
    odd_constraint = RivalryFixtureOnDate(fixtures=[rivalry], season_year=2027)
    assert (
        evaluate(t2_home, [odd_constraint], _ctx(world, odd_season))
        .result("rivalry_fixture_on_date")
        .total
        == 20.0
    )

    # No match at all on the date: no reward.
    assert (
        evaluate([], [constraint], _ctx(world, even_season)).result("rivalry_fixture_on_date").total
        == 0.0
    )


# -- tv_time_spread (issue espenhk/espenhk-hobby-projects#76) ----------------------------------------------


def _tv_spread_world():
    v = f.venue("v1")
    teams = [f.team(f"t{i}", f"c{i}", "v1") for i in range(1, 9)]
    clubs = [f.club(f"c{i}", [teams[i - 1]]) for i in range(1, 9)]
    spread = TvTimeSpreadConfig(
        primary_kickoff_time="17:00", early_kickoff_time="14:30", late_kickoff_time="19:15"
    )
    comp = f.competition(
        "comp",
        [t.id for t in teams],
        preferred_weekday="sunday",
        tv_time_spread=spread,
        weights={"tv_time_spread": 3.0},
    )
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])
    return world, season, comp


def test_tv_time_spread_rewards_a_correctly_shaped_round():
    world, season, comp = _tv_spread_world()
    constraint = TvTimeSpread(competitions=[comp])
    sunday = date(2026, 6, 7)
    matches = [
        f.match("comp", "t1", "t2", sunday, "v1", kickoff_time="14:30"),
        f.match("comp", "t3", "t4", sunday, "v1", kickoff_time="19:15"),
        f.match("comp", "t5", "t6", sunday, "v1", kickoff_time="17:00"),
        f.match("comp", "t7", "t8", sunday, "v1", kickoff_time="17:00"),
    ]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 3.0
    assert result.result("tv_time_spread").count == 1


def test_tv_time_spread_does_not_reward_a_round_missing_the_early_or_late_slot():
    world, season, comp = _tv_spread_world()
    constraint = TvTimeSpread(competitions=[comp])
    sunday = date(2026, 6, 7)
    # A fixed requirement or similar override could bump the early match to
    # primary instead — no early slot left, so the round is not shaped.
    matches = [
        f.match("comp", "t1", "t2", sunday, "v1", kickoff_time="17:00"),
        f.match("comp", "t3", "t4", sunday, "v1", kickoff_time="19:15"),
        f.match("comp", "t5", "t6", sunday, "v1", kickoff_time="17:00"),
        f.match("comp", "t7", "t8", sunday, "v1", kickoff_time="17:00"),
    ]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 0.0


def test_tv_time_spread_rewards_a_single_on_day_match_at_the_primary_time():
    world, season, comp = _tv_spread_world()
    constraint = TvTimeSpread(competitions=[comp])
    sunday = date(2026, 6, 7)
    # `kickoff.py::_tv_time_spread_assignments` gives a round's lone
    # preferred-weekday match the primary time — no room for an early/late
    # split — and this is the shaped state, not a miss.
    matches = [f.match("comp", "t1", "t2", sunday, "v1", kickoff_time="17:00")]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 3.0
    assert result.result("tv_time_spread").count == 1


def test_tv_time_spread_is_silent_when_not_configured():
    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition("comp", ["t1", "t2"], preferred_weekday="sunday")
    world = f.world(clubs, [v], [comp])
    season = f.season(competitions=["comp"])
    constraint = TvTimeSpread(competitions=[comp])

    matches = [f.match("comp", "t1", "t2", date(2026, 6, 7), "v1", kickoff_time="17:00")]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 0.0
    assert result.result("tv_time_spread").count == 0


def test_tv_time_spread_is_silent_before_kickoff_times_are_assigned():
    world, season, comp = _tv_spread_world()
    constraint = TvTimeSpread(competitions=[comp])
    sunday = date(2026, 6, 7)
    matches = [
        f.match("comp", "t1", "t2", sunday, "v1"),
        f.match("comp", "t3", "t4", sunday, "v1"),
    ]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 0.0
    assert result.result("tv_time_spread").count == 0


def test_tv_time_spread_penalises_a_collision_with_another_competition():
    v = f.venue("v1")
    t1, t2 = f.team("t1", "c1", "v1"), f.team("t2", "c2", "v1")
    t3, t4 = f.team("t3", "c3", "v1"), f.team("t4", "c4", "v1")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2]), f.club("c3", [t3]), f.club("c4", [t4])]
    spread = TvTimeSpreadConfig(primary_kickoff_time="17:00")
    elite = f.competition(
        "elite",
        ["t1", "t2"],
        preferred_weekday="sunday",
        tv_time_spread=spread,
        # Zero out the shape reward so this test isolates the collision
        # penalty — elite's lone match is otherwise correctly shaped
        # (primary time) and would earn its own reward too.
        weights={"tv_time_spread": 0.0, "tv_time_spread_collision": 2.0},
    )
    topp = f.competition("topp", ["t3", "t4"], preferred_weekday="sunday")
    world = f.world(clubs, [v], [elite, topp])
    season = f.season(competitions=["elite", "topp"])
    constraint = TvTimeSpread(competitions=[elite, topp])

    sunday = date(2026, 6, 7)
    matches = [
        f.match("elite", "t1", "t2", sunday, "v1", kickoff_time="17:00"),
        f.match("topp", "t3", "t4", sunday, "v1", kickoff_time="17:00"),
    ]
    result = evaluate(matches, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == -2.0

    clear = [
        f.match("elite", "t1", "t2", sunday, "v1", kickoff_time="17:00"),
        f.match("topp", "t3", "t4", sunday, "v1", kickoff_time="18:00"),
    ]
    result = evaluate(clear, [constraint], _ctx(world, season))
    assert result.result("tv_time_spread").total == 0.0


# -- fixed_requirement_preferred ------------------------------------------


def test_a_missed_soft_fixed_requirement_costs_its_own_weight_and_stays_feasible():
    from terminliste.model.schema import FixedRequirement
    from terminliste.scoring.registry import build_constraints

    v1, v2 = f.venue("v1"), f.venue("v2")
    t1 = f.team("t1", "c1", "v1")
    t2 = f.team("t2", "c2", "v2")
    clubs = [f.club("c1", [t1]), f.club("c2", [t2])]
    comp = f.competition("comp", ["t1", "t2"])
    world = f.world(clubs, [v1, v2], [comp])
    cheap = FixedRequirement(
        id="cheap",
        date=date(2026, 5, 16),
        home_team="t1",
        competition="comp",
        hard=False,
        weight=7.0,
    )
    dear = FixedRequirement(
        id="dear",
        date=date(2026, 6, 20),
        home_team="t2",
        competition="comp",
        hard=False,
        weight=40.0,
    )
    season = f.season(competitions=["comp"], fixed_requirements=[cheap, dear])
    constraints = build_constraints(world, season, [comp])
    assert "fixed_requirement" not in {c.id for c in constraints}

    def preferred(matches):
        score = evaluate(matches, constraints, _ctx(world, season))
        result = score.result("fixed_requirement_preferred")
        assert result.kind == "soft"
        assert score.hard_violations == 0
        return result

    both_met = [
        f.match("comp", "t1", "t2", date(2026, 5, 16), "v1", leg=1, round_index=0),
        f.match("comp", "t2", "t1", date(2026, 6, 20), "v2", leg=2, round_index=1),
    ]
    assert preferred(both_met).total == 0

    cheap_missed = [
        f.match("comp", "t1", "t2", date(2026, 5, 17), "v1", leg=1, round_index=0),
        f.match("comp", "t2", "t1", date(2026, 6, 20), "v2", leg=2, round_index=1),
    ]
    result = preferred(cheap_missed)
    assert (result.total, result.count) == (-7.0, 1)
    assert [e.delta for e in result.events] == [-7.0]

    both_missed = [
        f.match("comp", "t1", "t2", date(2026, 5, 17), "v1", leg=1, round_index=0),
        f.match("comp", "t2", "t1", date(2026, 6, 21), "v2", leg=2, round_index=1),
    ]
    result = preferred(both_missed)
    assert (result.total, result.count) == (-47.0, 2)
    assert sorted(e.delta for e in result.events) == [-40.0, -7.0]
