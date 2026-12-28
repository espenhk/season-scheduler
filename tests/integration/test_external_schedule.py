"""Loading and scoring an externally supplied schedule (the `score` command)."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from terminliste.external_schedule import (
    ExternalScheduleError,
    load_external_schedule,
    load_schedule,
)
from terminliste.report.render import write_json
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import Candidate, SolverResult

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["competition", "date", "home_team", "away_team", "venue"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def test_loads_a_minimal_csv_schedule(tmp_path, world):
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            },
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-12",
                "home_team": "viking_m",
                "away_team": "brann_m",
                "venue": "",
            },
        ],
    )
    matches, warnings = load_external_schedule(path, world)
    assert len(matches) == 2
    assert matches[0].venue == "brann_stadion"  # defaulted to the home team's venue
    assert {m.leg for m in matches} == {1, 2}


def test_unknown_team_raises_a_clear_error(tmp_path, world):
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "not_a_team",
                "away_team": "viking_m",
                "venue": "",
            }
        ],
    )
    with pytest.raises(ExternalScheduleError, match="not_a_team"):
        load_external_schedule(path, world)


def test_a_team_outside_the_rows_competition_raises_a_clear_error(tmp_path, world):
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "toppserien_2026",
                "date": "2026-04-18",
                "home_team": "viking_m",
                "away_team": "brann_w",
                "venue": "",
            },
            {
                "competition": "toppserien_2026",
                "date": "2026-04-19",
                "home_team": "roa_w",
                "away_team": "brann_m",
                "venue": "",
            },
        ],
    )
    with pytest.raises(ExternalScheduleError) as excinfo:
        load_external_schedule(path, world)
    message = str(excinfo.value)
    assert "2 problem(s)" in message
    assert "entry 1: home team 'viking_m' is not in competition 'toppserien_2026'" in message
    assert "entry 2: away team 'brann_m' is not in competition 'toppserien_2026'" in message


def test_missing_csv_column_raises_a_clear_error(tmp_path, world):
    path = tmp_path / "schedule.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["competition", "date", "home_team"])
        writer.writeheader()
        writer.writerow(
            {"competition": "eliteserien_2026", "date": "2026-04-05", "home_team": "brann_m"}
        )
    with pytest.raises(ExternalScheduleError, match="missing required column"):
        load_external_schedule(path, world)


def test_json_schedule_loads_equivalently(tmp_path, world):
    path = tmp_path / "schedule.json"
    path.write_text(
        json.dumps(
            {
                "matches": [
                    {
                        "competition": "eliteserien_2026",
                        "date": "2026-04-05",
                        "home_team": "brann_m",
                        "away_team": "viking_m",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    matches, _ = load_external_schedule(path, world)
    assert len(matches) == 1
    assert matches[0].home_team == "brann_m"


def test_json_entry_numbers_in_errors_are_1_based_like_csv(tmp_path, world):
    """A bad second entry should be reported as 'entry 2', matching the
    1-based numbering CSV parsing and _validate_entries both use — not the
    0-based index enumerate() hands back by default."""
    path = tmp_path / "schedule.json"
    path.write_text(
        json.dumps(
            [
                {
                    "competition": "eliteserien_2026",
                    "date": "2026-04-05",
                    "home_team": "brann_m",
                    "away_team": "viking_m",
                },
                {
                    "competition": "eliteserien_2026",
                    "date": "not-a-date",
                    "home_team": "brann_m",
                    "away_team": "viking_m",
                },
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ExternalScheduleError, match="entry 2"):
        load_external_schedule(path, world)


def test_coverage_warning_flags_a_pair_that_never_meets(tmp_path, world):
    path = tmp_path / "schedule.csv"
    # Only one match from the whole Eliteserien: every other pair is missing.
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            }
        ],
    )
    _, warnings = load_external_schedule(path, world)
    assert any("never meet" in w for w in warnings)


def test_coverage_warning_text_is_stable_across_hash_seeds(tmp_path, world):
    """The example pair named in a warning must not move with the hash seed.

    `missing` is a set, so an unordered pick would give different text each
    run — a spurious diff on every baseline-report refresh.
    """
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            }
        ],
    )
    script = (
        "import sys, json;"
        "sys.path.insert(0, {!r});"
        "from pathlib import Path;"
        "from terminliste.model.loader import load_world;"
        "from terminliste.external_schedule import load_external_schedule;"
        "w = load_world(Path({!r}));"
        "print(json.dumps(load_external_schedule(Path({!r}), w)[1]))"
    ).format(str(PROJECT_ROOT), str(PROJECT_ROOT / "data"), str(path))

    outputs = set()
    for seed in ("0", "1", "2"):
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        assert result.returncode == 0, result.stderr
        outputs.add(result.stdout.strip())
    assert len(outputs) == 1, f"warning text varies with PYTHONHASHSEED: {outputs}"


def test_leg_inferred_from_meeting_order_not_input_order(tmp_path, world):
    """The second file lists the away-first meeting before the home-first one;
    leg assignment should still follow chronological date, not row order."""
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-09-01",
                "home_team": "viking_m",
                "away_team": "brann_m",
                "venue": "",
            },
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            },
        ],
    )
    matches, _ = load_external_schedule(path, world)
    by_date = {m.date: m for m in matches}
    early = by_date[__import__("datetime").date(2026, 4, 5)]
    late = by_date[__import__("datetime").date(2026, 9, 1)]
    assert early.leg == 1
    assert late.leg == 2


def test_a_broken_real_schedule_scores_hard_violations(world, season):
    """The whole point of this feature: feed in a schedule with an obvious
    flaw and see it surface as a named hard-rule violation."""
    competitions = [world.competition(c) for c in season.competitions]
    constraints = build_constraints(world, season, competitions)

    matches = [
        # Brann's men's and women's teams share Brann Stadion, so both home on
        # the same day is a venue double booking (club_home_clash only fires
        # when a dual club's teams play at two *different* venues).
        _entry_match(world, "eliteserien_2026", "brann_m", "viking_m", "2026-04-08"),
        _entry_match(world, "toppserien_2026", "brann_w", "stabak_w", "2026-04-08"),
        # Viking play again two days later: min_rest_days (needs 3).
        _entry_match(world, "eliteserien_2026", "kristiansund_m", "viking_m", "2026-04-10"),
    ]
    from terminliste.model.travel import ApiTravelModel

    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world), detail=True)
    score = evaluate(matches, constraints, ctx)

    assert not score.feasible
    violated_ids = {r.constraint_id for r in score.hard_results() if r.count}
    assert "venue_double_booking" in violated_ids
    assert "min_rest_days" in violated_ids


def _entry_match(world, competition_id, home, away, date_str):
    from datetime import datetime

    from terminliste.model.schema import Match

    day = datetime.strptime(date_str, "%Y-%m-%d").date()
    return Match(
        competition_id=competition_id,
        home_team=home,
        away_team=away,
        leg=1,
        round_index=0,
        date=day,
        venue=world.team(home).home_venue,
    )


def test_round_leg_kickoff_and_locked_columns_are_read_when_given(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    path = tmp_path / "schedule.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "competition",
                "date",
                "home_team",
                "away_team",
                "round",
                "leg",
                "kickoff_time",
                "locked",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "round": "3",
                "leg": "1",
                "kickoff_time": "18:30",
                "locked": "true",
            }
        )
        writer.writerow(
            {
                "competition": "eliteserien_2026",
                "date": "2026-07-12",
                "home_team": "viking_m",
                "away_team": "brann_m",
                "round": "17",
                "leg": "2",
                "kickoff_time": "",
                "locked": "",
            }
        )
    loaded = load_schedule(path, world)

    assert [(m.round_index, m.leg, m.kickoff_time) for m in loaded.matches] == [
        (2, 1, "18:30"),
        (16, 2, None),
    ]
    assert loaded.locked == {loaded.matches[0].key}
    assert loaded.has_rounds


def test_a_schedule_without_rounds_says_so(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            }
        ],
    )

    assert not load_schedule(path, world).has_rounds


def test_a_generate_json_reads_its_chosen_option(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    def row(home, away, day):
        return {
            "date": day,
            "competition": "eliteserien_2026",
            "round": 1,
            "leg": 1,
            "home": home,
            "away": away,
            "venue": None,
            "kickoff_time": None,
        }

    path = tmp_path / "2026.json"
    path.write_text(
        json.dumps(
            {
                "options": [
                    {"label": "Option 1", "matches": [row("brann_m", "viking_m", "2026-04-05")]},
                    {"label": "Option 2", "matches": [row("viking_m", "brann_m", "2026-04-06")]},
                ]
            }
        )
    )

    assert load_schedule(path, world).matches[0].home_team == "brann_m"
    assert load_schedule(path, world, "Option 2").matches[0].home_team == "viking_m"
    with pytest.raises(ExternalScheduleError, match="Option 3"):
        load_schedule(path, world, "Option 3")


def test_replan_spec_needs_a_complete_round_numbered_season(tmp_path, world, season):
    from terminliste.external_schedule import ExternalSchedule, load_schedule
    from terminliste.replan import ReplanError, build_replan_spec

    competitions = [world.competition(c) for c in season.competitions]
    path = tmp_path / "schedule.csv"
    _write_csv(
        path,
        [
            {
                "competition": "eliteserien_2026",
                "date": "2026-04-05",
                "home_team": "brann_m",
                "away_team": "viking_m",
                "venue": "",
            }
        ],
    )
    with pytest.raises(ReplanError, match="round number"):
        build_replan_spec(competitions, load_schedule(path, world), None)

    numbered = ExternalSchedule(matches=load_schedule(path, world).matches, has_rounds=True)
    with pytest.raises(ReplanError, match="not a complete season"):
        build_replan_spec(competitions, numbered, None)


# -- rounds --------------------------------------------------------------

# Round 1 of both 2026 leagues, in the shape the loader reads; a fixed input of
# these tests, independent of whichever schedule the baseline holds.
_ROUND_ONE = """\
eliteserien_2026,2026-03-14,hamkam_m,viking_m,,1
eliteserien_2026,2026-03-14,molde_m,rosenborg_m,,1
eliteserien_2026,2026-03-15,kristiansund_m,brann_m,,1
eliteserien_2026,2026-03-15,aalesund_m,lillestrom_m,,1
eliteserien_2026,2026-03-15,kfum_oslo_m,start_m,,1
eliteserien_2026,2026-03-15,sarpsborg08_m,bodo_glimt_m,,1
eliteserien_2026,2026-03-15,valerenga_m,sandefjord_m,,1
eliteserien_2026,2026-03-15,tromso_m,fredrikstad_m,,1
toppserien_2026,2026-03-20,bodo_glimt_w,honefoss_w,,1
toppserien_2026,2026-03-20,molde_w,brann_w,,1
toppserien_2026,2026-03-21,lsk_kvinner_w,roa_w,,1
toppserien_2026,2026-03-21,rosenborg_w,haugesund_w,,1
toppserien_2026,2026-03-21,stabak_w,lyn_w,,1
toppserien_2026,2026-03-21,valerenga_w,aalesund_w,,1
"""


def _baseline_rows() -> list[dict]:
    fields = ["competition", "date", "home_team", "away_team", "venue", "round"]
    return list(csv.DictReader(_ROUND_ONE.splitlines(), fieldnames=fields))


def _write_rows(path: Path, rows: list[dict], *, rounds: bool) -> None:
    fieldnames = ["competition", "date", "home_team", "away_team", "venue"] + (
        ["round"] if rounds else []
    )
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _score(path: Path, world, season):
    from terminliste.external_schedule import drop_round_rules, load_schedule

    schedule = load_schedule(path, world)
    competitions = [world.competition(c) for c in season.competitions]
    constraints = drop_round_rules(
        build_constraints(world, season, competitions), schedule.unknown_rounds
    )
    ctx = EvalContext(world=world, season=season, travel=_NoTravel(), detail=True)
    return schedule, evaluate(schedule.matches, constraints, ctx)


class _NoTravel:
    def hours(self, a, b):
        return 1.0


@pytest.mark.parametrize("rounds", [True, False])
def test_a_round_spread_over_two_days_is_one_round(tmp_path, world, season, rounds):
    rows = _baseline_rows()
    assert len({(r["competition"], r["date"]) for r in rows}) == 4  # two days per league
    path = tmp_path / "schedule.csv"
    _write_rows(path, rows, rounds=rounds)

    schedule, score = _score(path, world, season)

    assert {m.round_index for m in schedule.matches} == {0}
    assert not schedule.unknown_rounds
    assert schedule.has_rounds == rounds
    assert any("inferred from the dates" in w for w in schedule.warnings) != rounds
    grass = score.result("grass_away_round_one")
    assert (grass.total, grass.count) == (16.0, 4)


def test_consecutive_full_rounds_are_told_apart_without_a_round_column(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    first = [r for r in _baseline_rows() if r["competition"] == "toppserien_2026"]
    second = [
        {
            **r,
            "home_team": r["away_team"],
            "away_team": r["home_team"],
            "date": "2026-03-28" if i % 2 else "2026-03-29",
        }
        for i, r in enumerate(first)
    ]
    path = tmp_path / "schedule.csv"
    _write_rows(path, first + second, rounds=False)

    schedule = load_schedule(path, world)

    assert [m.round_index for m in schedule.matches] == [0] * 6 + [1] * 6
    assert not schedule.unknown_rounds


def test_rounds_that_cannot_be_inferred_skip_the_round_keyed_rules(tmp_path, world, season):
    from terminliste.external_schedule import PLANNER_RULES, ROUND_KEYED_RULES

    rows = _baseline_rows()
    # One Toppserien match postponed: its round is no longer complete.
    postponed = next(r for r in rows if r["competition"] == "toppserien_2026")
    path = tmp_path / "schedule.csv"
    _write_rows(path, [r for r in rows if r is not postponed], rounds=False)

    schedule, score = _score(path, world, season)

    assert schedule.unknown_rounds == {"toppserien_2026"}
    note = next(w for w in schedule.warnings if "rounds unknown" in w)
    assert note.startswith("Toppserien")
    assert all(rule in note for rule in (*ROUND_KEYED_RULES, *PLANNER_RULES))
    assert "contingency_collision" in note
    # Eliteserien's round still scores; Toppserien's grass clubs no longer do.
    grass = score.result("grass_away_round_one")
    assert grass is not None
    assert {
        m.competition_id
        for m in schedule.matches
        if any(m.key in e.match_keys for e in grass.events)
    } == {"eliteserien_2026"}


def test_a_round_on_only_some_rows_leaves_the_rounds_unknown(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    rows = [dict(r) for r in _baseline_rows() if r["competition"] == "eliteserien_2026"]
    rows[0]["round"] = ""
    path = tmp_path / "schedule.csv"
    _write_rows(path, rows, rounds=True)

    schedule = load_schedule(path, world)

    assert schedule.unknown_rounds == {"eliteserien_2026"}
    assert any("only some rows give a round" in w for w in schedule.warnings)


def _elite_rows() -> list[dict]:
    return [dict(r) for r in _baseline_rows() if r["competition"] == "eliteserien_2026"]


def _bad_round_zero(rows):
    rows[0]["round"] = "0"


def _bad_round_past_the_last(rows):
    rows[0]["round"] = "31"


def _bad_negative_round(rows):
    rows[0]["round"] = "-1"


def _bad_team_twice_in_a_round(rows):
    rows.append(dict(rows[0]))


@pytest.mark.parametrize(
    ("corrupt", "problem"),
    [
        (_bad_round_zero, "outside 1-30"),
        (_bad_round_past_the_last, "outside 1-30"),
        (_bad_negative_round, "outside 1-30"),
        (_bad_team_twice_in_a_round, "plays twice in round 1"),
    ],
)
def test_an_invalid_given_round_leaves_the_league_unknown(tmp_path, world, corrupt, problem):
    from terminliste.external_schedule import load_schedule

    rows = _elite_rows()
    corrupt(rows)
    path = tmp_path / "schedule.csv"
    _write_rows(path, rows, rounds=True)

    schedule = load_schedule(path, world)

    assert schedule.unknown_rounds == {"eliteserien_2026"}
    assert not schedule.has_rounds
    assert any("rounds unknown" in w and problem in w for w in schedule.warnings)


def test_a_valid_given_round_still_counts(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    path = tmp_path / "schedule.csv"
    _write_rows(path, _elite_rows(), rounds=True)

    schedule = load_schedule(path, world)

    assert not schedule.unknown_rounds
    assert schedule.has_rounds


def test_the_inferred_rounds_note_states_its_assumption(tmp_path, world):
    from terminliste.external_schedule import load_schedule

    path = tmp_path / "schedule.csv"
    _write_rows(path, _elite_rows(), rounds=False)

    note = next(w for w in load_schedule(path, world).warnings if "inferred" in w)

    assert "no match was moved across a round boundary" in note


def test_unknown_rounds_keep_the_tv_time_collision_penalty():
    from datetime import date

    import factories as f

    from terminliste.external_schedule import drop_round_rules
    from terminliste.model.schema import TvTimeSpread
    from terminliste.scoring.soft import TvTimeSpread as TvTimeSpreadRule

    teams = [f.team(f"t{i}", f"c{i}", f"v{i}") for i in range(1, 5)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams, start=1)]
    spread = TvTimeSpread()
    comps = [
        f.competition("a", ["t1", "t2"], preferred_weekday="sunday", tv_time_spread=spread),
        f.competition("b", ["t3", "t4"], preferred_weekday="sunday", tv_time_spread=spread),
    ]
    world = f.world(clubs, [f.venue(f"v{i}") for i in range(1, 5)], comps)
    sunday = date(2026, 6, 7)
    matches = [
        f.match("a", "t1", "t2", sunday, "v1", kickoff_time="17:00"),
        f.match("b", "t3", "t4", sunday, "v3", kickoff_time="17:00"),
    ]
    ctx = EvalContext(
        world=world, season=f.season(competitions=["a", "b"]), travel=_NoTravel(), detail=True
    )

    shaped = evaluate(matches, [TvTimeSpreadRule(competitions=comps)], ctx)
    kept = drop_round_rules([TvTimeSpreadRule(competitions=comps)], frozenset({"a", "b"}))
    unshaped = evaluate(matches, kept, ctx)

    # Two shaped single-match rounds (+3 each) and one collision (-2).
    assert (shaped.result("tv_time_spread").total, shaped.result("tv_time_spread").count) == (
        4.0,
        3,
    )
    assert (unshaped.result("tv_time_spread").total, unshaped.result("tv_time_spread").count) == (
        -2.0,
        1,
    )


def _two_meetings(tmp_path, moved: str) -> Path:
    """Round 8's match, played after the reverse fixture of round 24."""
    path = tmp_path / "moved.csv"
    rows = [
        "competition,date,home_team,away_team,round,moved",
        f"eliteserien_2026,2026-05-20,brann_m,viking_m,8,{moved}",
        "eliteserien_2026,2026-04-30,viking_m,brann_m,24,",
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_the_moved_column_is_read_and_orders_the_legs_by_round(tmp_path, world):
    plain, _ = load_external_schedule(_two_meetings(tmp_path, ""), world)
    assert [(m.moved, m.leg) for m in plain] == [(False, 2), (False, 1)]

    marked, _ = load_external_schedule(_two_meetings(tmp_path, "true"), world)
    assert [(m.moved, m.leg, m.round_index) for m in marked] == [(True, 1, 7), (False, 2, 23)]


def test_rearranged_matches_are_marked_and_must_name_a_row(tmp_path, world):
    path = _two_meetings(tmp_path, "")
    ref = ("eliteserien_2026", date(2026, 5, 20), "brann_m", "viking_m")

    loaded = load_schedule(path, world, rearranged=frozenset({ref}))
    assert [m.moved for m in loaded.matches] == [True, False]

    wrong = ("eliteserien_2026", date(2026, 5, 21), "brann_m", "viking_m")
    with pytest.raises(ExternalScheduleError, match="no row for rearranged"):
        load_schedule(path, world, rearranged=frozenset({wrong}))


def test_the_schedule_json_carries_moved(tmp_path, world, season):
    matches, _ = load_external_schedule(_two_meetings(tmp_path, "true"), world)
    score = evaluate(matches, [], EvalContext(world=world, season=season, travel=None))
    result = SolverResult(candidates=[Candidate(matches, score, "Option 1")], solver="local")

    out = write_json(result, tmp_path / "out.json", season_id=season.id)
    again, _ = load_external_schedule(out, world)

    assert [m.moved for m in again] == [True, False]
