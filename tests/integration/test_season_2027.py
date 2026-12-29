"""The 2027 frame's own decisions (#191): breaks, holidays and who plays."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

import cli
from terminliste.alternatives import apply_moves
from terminliste.external_schedule import load_external_schedule
from terminliste.frame import build_season_frame
from terminliste.model.loader import load_world
from terminliste.report.render import _cup_entries, _european_entries
from terminliste.rounds.european_schedule import resolve_all_legs, resolve_european_commitments
from terminliste.scoring.base import evaluate

DATA_ROOT = Path(__file__).resolve().parent.parent.parent / "data"


def _frame():
    world = load_world(DATA_ROOT).for_season("2027")
    season = world.season("2027")
    return world, season


def _blocked(world, season, competition_id: str, day: date) -> bool:
    competition = world.competition(competition_id)
    scoped = season.scoped_blackout_dates(competition)
    return day in scoped or day in season.blacked_out_dates


def test_the_promoted_clubs_replace_the_relegated_ones():
    world, _ = _frame()
    men = set(world.competition("eliteserien_2027").teams)
    assert {"stromsgodset_m", "haugesund_m"} <= men
    assert not {"aalesund_m", "start_m"} & men
    assert "toppserien_2026" not in world.competitions


def test_toppserien_restarts_before_the_womens_world_cup_ends():
    world, season = _frame()
    assert _blocked(world, season, "toppserien_2027", date(2027, 7, 16))
    assert not _blocked(world, season, "toppserien_2027", date(2027, 7, 17))
    # Eliteserien plays on: it restarts after its own break while the World Cup runs.
    assert not _blocked(world, season, "eliteserien_2027", date(2027, 7, 17))


def test_easter_sunday_is_discouraged_and_23_june_is_open():
    world, season = _frame()
    easter = date(2027, 3, 28)
    assert easter not in season.blacked_out_dates
    assert easter in season.discouraged_dates_for(None)
    assert not _blocked(world, season, "eliteserien_2027", date(2027, 6, 23))


def test_the_cup_winner_slot_splits_a_third_placed_clubs_entry():
    frame, _ = build_season_frame(*_frame())
    tree = frame.uefa_trees["rosenborg_m"]
    europa = "rosenborg_m/europa_league_2027/q3"
    conference = "rosenborg_m/conference_league_2027/q2"
    assert tree.probabilities[europa] + tree.probabilities[conference] == pytest.approx(1.0)
    assert not tree.co_occur(europa, conference)


def test_cup_results_already_played_cut_the_eliminated_clubs():
    frame, _ = build_season_frame(*_frame())
    assert "rosenborg_m/cup_men_2027/r4" not in frame.cup_trees["rosenborg_m"].nodes
    assert frame.cup_trees["brann_m"].probabilities["brann_m/cup_men_2027/r4"] == 1.0


def test_lillestrom_is_not_at_home_while_the_pitch_is_laid():
    world, season = _frame()
    blocked = season.venue_blacked_out_dates[world.team("lillestrom_m").home_venue]
    assert {date(2027, 3, 12), date(2027, 4, 3)} <= set(blocked)
    assert date(2027, 4, 4) not in blocked


def test_a_ground_is_closed_on_the_days_of_its_events_only():
    _, season = _frame()
    closed = season.venue_blacked_out_dates
    jentecup = {day for day, why in closed["koteng_arena"].items() if "Jentecup" in why}
    assert jentecup == {date(2027, 5, 28), date(2027, 5, 29), date(2027, 5, 30)}
    assert date(2027, 4, 11) in closed["color_line_stadion"]
    assert date(2027, 4, 10) not in closed["color_line_stadion"]
    assert set(closed["romssa_arena"]) == {date(2027, 3, 21)}


def test_the_leagues_keep_their_report_colours():
    world = load_world(DATA_ROOT)
    for league in ("eliteserien", "toppserien"):
        new, old = (world.competition(f"{league}_{year}") for year in (2027, 2026))
        assert new.color == old.color


def test_a_short_run_finds_a_schedule_with_no_hard_violations(tmp_path, monkeypatch):
    searches = []
    real = cli.find_move_alternatives

    def spy(*args, **kwargs):
        searches.append((args, real(*args, **kwargs)))
        return searches[-1][1]

    monkeypatch.setattr(cli, "find_move_alternatives", spy)
    argv = ["generate", "--season", "2027", "--seed", "42", "--iterations", "20000"]
    argv += ["--restarts", "1", "--workers", "1", "--top-n", "1", "--scenarios", "0"]
    assert cli.main([*argv, "--require-feasible", "--out", str(tmp_path)]) == 0
    option = json.loads((tmp_path / "2027.json").read_text(encoding="utf-8"))["options"][0]
    assert option["hard_violations"] == 0

    [((_, _, _, _, constraints, ctx, matches), found)] = searches
    assert option["move_alternatives"] == [a.to_dict() for a in found] != []
    before = evaluate(matches, constraints, ctx)
    for alternative in found:
        assert alternative.to_date is not None, alternative.reason
        after = evaluate(
            apply_moves(matches, {alternative.match.key: alternative.to_date}), constraints, ctx
        )
        assert all(
            a.count <= b.count
            for b, a in zip(before.results, after.results, strict=True)
            if a.kind == "hard"
        )
        assert alternative.total == after.soft_total - before.soft_total


def test_rosenborgs_women_play_at_lerkendal_while_koteng_has_the_youth_cup(tmp_path):
    """A schedule naming no ground gets the one open that day; a named one stands (#244)."""
    world, season = _frame()
    path = tmp_path / "schedule.csv"
    path.write_text(
        "competition,date,home_team,away_team,venue\n"
        "toppserien_2027,2027-05-29,rosenborg_w,valerenga_w,\n"
        "toppserien_2027,2027-06-19,rosenborg_w,brann_w,\n"
        "toppserien_2027,2027-04-04,rosenborg_w,lyn_w,lerkendal_stadion\n",
        encoding="utf-8",
    )
    matches, _ = load_external_schedule(path, world)
    assert {m.date: m.venue for m in matches} == {
        date(2027, 5, 29): "lerkendal_stadion",
        date(2027, 6, 19): "koteng_arena",
        date(2027, 4, 4): "lerkendal_stadion",
    }
    assert season.alternate_venues == {"rosenborg_w": ["lerkendal_stadion"]}
    lerkendal = season.venue_blacked_out_dates.get("lerkendal_stadion", {})
    assert date(2027, 5, 29) not in lerkendal


def test_preseason_european_ties_carry_opponents_and_each_clubs_own_day():
    world, season = _frame()
    competitions = [world.competition(c) for c in season.european_competitions]
    resolved, _ = resolve_all_legs(competitions, set(season.blacked_out_dates))
    commitments, _ = resolve_european_commitments(competitions, season)
    entries = _european_entries(world, competitions, resolved, {}, commitments)
    preseason = {
        (e["team_id"], e["date"]): (e["opponent"], e["venue_type"], e["certain"])
        for e in entries
        if e["date"] < season.start
    }

    brann = "AGF or Ajax"
    assert preseason["brann_m", date(2027, 2, 18)] == (brann, "away", True)
    assert preseason["brann_m", date(2027, 2, 25)] == (brann, "home", True)
    assert preseason["brann_w", date(2027, 2, 3)] == ("Torreense", "home", True)
    assert preseason["bodo_glimt_m", date(2027, 1, 19)] == ("Atlético Madrid", "home", True)
    assert preseason["viking_m", date(2027, 1, 20)] == ("PSV Eindhoven", "home", True)
    assert preseason["viking_m", date(2027, 1, 27)] == ("Napoli", "away", True)
    assert preseason["lillestrom_m", date(2027, 1, 28)] == ("Celta Vigo", "away", True)
    assert preseason["viking_m", date(2027, 2, 16)] == ("TBD", "unknown", False)
    # The commitments rest-day rules read use the same days.
    assert date(2027, 1, 20) in {c.date for c in commitments if c.team_id == "viking_m"}


def test_every_drawn_cup_tie_names_its_opponent_and_eliminated_clubs_have_none():
    world, season = _frame()
    frame, _ = build_season_frame(world, season)
    entries = _cup_entries(world, frame.cup_schedules, {}, frame.commitments)
    by_tie = {(e["team_id"], e["competition_id"], e["date"]): e for e in entries}

    drawn = 0
    for competition in (world.competition(c) for c in season.cup_competitions):
        for schedule in (s for s in frame.cup_schedules if s.competition_id == competition.id):
            placed = {p.round_id: p.dates for p in schedule.rounds}
            for round_ in competition.cup_rounds:
                for tie in round_.ties:
                    day = placed[round_.id][tie.team]
                    entry = by_tie.get((tie.team, competition.id, day))
                    # A team out before this round has no entry for it.
                    if entry is None:
                        continue
                    drawn += 1
                    assert entry["opponent"] != "TBD", (tie.team, competition.id, round_.id)
                    assert entry["venue_type"] == ("home" if tie.home else "away")
    assert drawn >= 25
    assert by_tie["brann_m", "cup_men_2027", date(2027, 3, 7)]["opponent"] == "Egersund"
    assert ("rosenborg_m", "cup_men_2027", date(2027, 3, 7)) not in by_tie
    assert ("bodo_glimt_w", "cup_women_2027", date(2027, 3, 21)) not in by_tie
    # Every tie of the tracked clubs on a date before the league starts is drawn.
    early = [e for e in entries if date(season.year, 1, 1) <= e["date"] < season.start]
    assert early and all(e["opponent"] != "TBD" for e in early)
