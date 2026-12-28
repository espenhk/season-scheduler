"""`scripts/fetch_real_schedule.py` — team-name matching and JSON-to-CSV conversion.

Fully offline: every test feeds synthetic API JSON through `--from-json` or
imports the conversion functions directly, so the live-fetch path is exercised
only up to the point where a real HTTP call would happen.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "fetch_real_schedule.py"

sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.model.loader import load_world  # noqa: E402


def _load_script():
    """Import the standalone script as a module: `scripts/` has no
    `__init__.py`, so `importlib` is the way in."""
    spec = importlib.util.spec_from_file_location("fetch_real_schedule", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    # Registered before exec because the script's lazily-resolved dataclass
    # annotations are looked up by module name in sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return _load_script()


@pytest.fixture(scope="module")
def world():
    return load_world(PROJECT_ROOT / "data")


def test_exact_match_ignores_diacritics_and_club_tokens(script, world):
    team_ids = world.competition("eliteserien_2026").teams
    # "Kristiansund" (bare) should still find kristiansund_m, whose full name
    # is "Kristiansund BK" — the "BK" suffix is exactly what a real API is
    # likely to drop.
    team_id, fuzzy = script.resolve_team(world, team_ids, "Kristiansund")
    assert (team_id, fuzzy) == ("kristiansund_m", False)


def test_exact_match_handles_ascii_spelling_of_diacritics(script, world):
    team_ids = world.competition("eliteserien_2026").teams
    team_id, fuzzy = script.resolve_team(world, team_ids, "FK Bodo/Glimt")
    assert (team_id, fuzzy) == ("bodo_glimt_m", False)


def test_gender_disambiguation_uses_the_competitions_own_roster(script, world):
    """ "Brann" must resolve to the men's team when matched against
    Eliteserien's roster and the women's team against Toppserien's — the
    same api_name, disambiguated purely by which competition is being
    converted, never by guessing from the name alone."""
    men = script.resolve_team(world, world.competition("eliteserien_2026").teams, "Brann")
    women = script.resolve_team(world, world.competition("toppserien_2026").teams, "Brann Kvinner")
    assert men == ("brann_m", False)
    assert women == ("brann_w", False)


def test_unmatched_name_is_reported_not_guessed(script, world):
    team_ids = world.competition("eliteserien_2026").teams
    team_id, fuzzy = script.resolve_team(world, team_ids, "Some Unknown FC")
    assert team_id is None


@pytest.mark.parametrize(
    "unrelated_name",
    [
        "Asane",  # normalizes to "asane", which contains "san" — Sandefjord's short_name
        "Sandnes Ulf",  # also contains "san"
    ],
)
def test_short_code_does_not_win_a_fuzzy_match(script, world, unrelated_name):
    """A 3-letter short_name like Sandefjord's "SAN" must never be used as a
    fuzzy substring key — it turns up inside unrelated club names by
    coincidence, and a fuzzy match is supposed to mean "probably the same
    club", not "shares three letters with it"."""
    team_ids = world.competition("eliteserien_2026").teams
    team_id, fuzzy = script.resolve_team(world, team_ids, unrelated_name)
    assert team_id is None


def test_near_miss_is_flagged_fuzzy_not_silently_accepted(script, world):
    """ "A long-form club name is a near-miss for "Aalesunds FK", and why fuzzy
    matches default to skipped-and-reported rather than auto-accepted."""
    team_ids = world.competition("toppserien_2026").teams
    team_id, fuzzy = script.resolve_team(world, team_ids, "Aalesunds Fotballklubb")
    assert (team_id, fuzzy) == ("aalesund_w", True)


def test_convert_writes_only_confident_rows_by_default(script, world):
    fixtures = [
        script.RawFixture(_d("2026-03-14"), "Hamarkameratene", "Viking FK"),
        script.RawFixture(_d("2026-03-15"), "Some Unknown FC", "Viking FK"),
    ]
    rows, problems = script.convert(world, "eliteserien_2026", fixtures, allow_fuzzy=False)
    assert rows == [
        {
            "competition": "eliteserien_2026",
            "date": "2026-03-14",
            "home_team": "hamkam_m",
            "away_team": "viking_m",
            "venue": "",
            "round": "",
            "kickoff_time": "",
        }
    ]
    assert len(problems) == 1
    assert "Some Unknown FC" in problems[0]


def test_convert_fuzzy_gate(script, world):
    fixtures = [script.RawFixture(_d("2026-03-21"), "Valerenga Kvinner", "Aalesunds Fotballklubb")]

    skipped, problems = script.convert(world, "toppserien_2026", fixtures, allow_fuzzy=False)
    assert skipped == []
    assert "aalesund_w (fuzzy)" in problems[0]
    assert "valerenga_w (exact)" in problems[0]

    accepted, _ = script.convert(world, "toppserien_2026", fixtures, allow_fuzzy=True)
    assert accepted == [
        {
            "competition": "toppserien_2026",
            "date": "2026-03-21",
            "home_team": "valerenga_w",
            "away_team": "aalesund_w",
            "venue": "",
            "round": "",
            "kickoff_time": "",
        }
    ]


def test_parse_thesportsdb_schema(script):
    payload = {
        "events": [
            {
                "idEvent": "1",
                "dateEvent": "2026-03-14",
                "strHomeTeam": "A",
                "strAwayTeam": "B",
                "intRound": "1",
            },
            {"idEvent": "2", "dateEvent": "not-a-date", "strHomeTeam": "A", "strAwayTeam": "B"},
            {"idEvent": "3", "strHomeTeam": "A", "strAwayTeam": "B"},
        ]
    }
    fixtures = script._parse_thesportsdb(payload)
    assert len(fixtures) == 1
    assert fixtures[0].event_date.isoformat() == "2026-03-14"


def test_parse_api_football_schema(script):
    payload = {
        "response": [
            {
                "fixture": {"date": "2026-03-14T16:00:00+00:00"},
                "teams": {"home": {"name": "A"}, "away": {"name": "B"}},
            },
            {"fixture": {}, "teams": {"home": {"name": "A"}, "away": {"name": "B"}}},
        ]
    }
    fixtures = script._parse_api_football(payload)
    assert len(fixtures) == 1
    assert fixtures[0].event_date.isoformat() == "2026-03-14"


def test_thesportsdb_round_and_local_kickoff(script):
    payload = {
        "events": [
            # Winter: Oslo is UTC+1.
            {
                "dateEvent": "2026-03-14",
                "strTime": "17:00:00",
                "strHomeTeam": "A",
                "strAwayTeam": "B",
                "intRound": "1",
            },
            # Summer: UTC+2.
            {
                "dateEvent": "2026-07-11",
                "strTime": "20:00:00",
                "strHomeTeam": "A",
                "strAwayTeam": "B",
                "intRound": "14",
            },
            {
                "dateEvent": "2026-08-01",
                "strTime": "00:00:00",
                "strHomeTeam": "A",
                "strAwayTeam": "B",
                "intRound": "0",
            },
            {"dateEvent": "2026-08-02", "strHomeTeam": "A", "strAwayTeam": "B"},
        ]
    }
    fixtures = script._parse_thesportsdb(payload)
    assert [(f.event_date.isoformat(), f.round_number, f.kickoff_time) for f in fixtures] == [
        ("2026-03-14", 1, "18:00"),
        ("2026-07-11", 14, "22:00"),
        ("2026-08-01", None, None),
        ("2026-08-02", None, None),
    ]


def test_api_football_round_and_local_kickoff(script):
    def row(stamp, label):
        return {
            "fixture": {"date": stamp},
            "league": {"round": label},
            "teams": {"home": {"name": "A"}, "away": {"name": "B"}},
        }

    payload = {
        "response": [
            row("2026-03-14T17:00:00+00:00", "Regular Season - 1"),
            row("2026-07-11T22:00:00+02:00", "Regular Season - 14"),
            row("2026-11-29T16:00:00+00:00", "Relegation Round"),
            {
                "fixture": {"date": "2026-05-16T18:00:00+02:00"},
                "teams": {"home": {"name": "A"}, "away": {"name": "B"}},
            },
        ]
    }
    fixtures = script._parse_api_football(payload)
    assert [(f.event_date.isoformat(), f.round_number, f.kickoff_time) for f in fixtures] == [
        ("2026-03-14", 1, "18:00"),
        ("2026-07-11", 14, "22:00"),
        ("2026-11-29", None, "17:00"),
        ("2026-05-16", None, "18:00"),
    ]


def test_api_football_blanks_a_kickoff_without_a_time(script):
    def row(stamp, status="NS"):
        return {
            "fixture": {"date": stamp, "status": {"short": status}},
            "teams": {"home": {"name": "A"}, "away": {"name": "B"}},
        }

    fixtures = script._parse_api_football(
        {
            "response": [
                row("2026-03-14T00:00:00+00:00"),
                row("2026-07-11T18:30:00+00:00", status="TBD"),
                row("2026-07-12T18:30:00+00:00"),
            ]
        }
    )
    assert [(f.event_date.isoformat(), f.kickoff_time) for f in fixtures] == [
        ("2026-03-14", None),
        ("2026-07-11", None),
        ("2026-07-12", "20:30"),
    ]


def test_convert_writes_round_and_kickoff(script, world):
    fixtures = [
        script.RawFixture(
            _d("2026-03-14"), "Hamarkameratene", "Viking FK", round_number=1, kickoff_time="18:00"
        ),
        script.RawFixture(
            _d("2026-12-05"), "Viking FK", "Hamarkameratene", round_number=31, kickoff_time="14:00"
        ),
    ]
    rows, problems = script.convert(world, "eliteserien_2026", fixtures, allow_fuzzy=False)
    assert [(r["round"], r["kickoff_time"]) for r in rows] == [("1", "18:00"), ("", "14:00")]
    assert len(problems) == 1
    assert "round 31" in problems[0]


@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (
            "thesportsdb",
            {
                "events": [
                    {
                        "dateEvent": "2026-03-14",
                        "strTime": "15:00:00",
                        "intRound": "1",
                        "strHomeTeam": "Hamarkameratene",
                        "strAwayTeam": "Viking FK",
                    },
                    {
                        "dateEvent": "2026-03-15",
                        "strTime": "17:00:00",
                        "intRound": "1",
                        "strHomeTeam": "Molde FK",
                        "strAwayTeam": "Rosenborg BK",
                    },
                ]
            },
        ),
        (
            "api-football",
            {
                "response": [
                    {
                        "fixture": {"date": "2026-03-14T15:00:00+00:00"},
                        "league": {"round": "Regular Season - 1"},
                        "teams": {
                            "home": {"name": "Hamarkameratene"},
                            "away": {"name": "Viking FK"},
                        },
                    },
                    {
                        "fixture": {"date": "2026-03-15T17:00:00+00:00"},
                        "league": {"round": "Regular Season - 1"},
                        "teams": {"home": {"name": "Molde FK"}, "away": {"name": "Rosenborg BK"}},
                    },
                ]
            },
        ),
    ],
)
def test_cli_csv_carries_round_and_kickoff_and_loads_as_one_round(tmp_path, world, schema, payload):
    from terminliste.external_schedule import load_schedule

    in_path = tmp_path / "source.json"
    in_path.write_text(json.dumps(payload), encoding="utf-8")
    out_path = tmp_path / "out.csv"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            "eliteserien_2026",
            "--schema",
            schema,
            "--from-json",
            str(in_path),
            "--out",
            str(out_path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert out_path.read_text(encoding="utf-8").splitlines() == [
        "competition,date,home_team,away_team,venue,round,kickoff_time",
        "eliteserien_2026,2026-03-14,hamkam_m,viking_m,,1,16:00",
        "eliteserien_2026,2026-03-15,molde_m,rosenborg_m,,1,18:00",
    ]

    loaded = load_schedule(out_path, world)
    assert loaded.has_rounds
    assert not loaded.unknown_rounds
    assert [(m.round_index, m.kickoff_time) for m in loaded.matches] == [(0, "16:00"), (0, "18:00")]


def test_cli_end_to_end_via_from_json(tmp_path):
    payload = {
        "events": [
            {
                "idEvent": "1",
                "dateEvent": "2026-03-14",
                "strHomeTeam": "Hamarkameratene",
                "strAwayTeam": "Viking FK",
            },
            {
                "idEvent": "2",
                "dateEvent": "2026-03-14",
                "strHomeTeam": "Molde FK",
                "strAwayTeam": "Rosenborg BK",
            },
        ]
    }
    in_path = tmp_path / "raw.json"
    in_path.write_text(json.dumps(payload), encoding="utf-8")
    out_path = tmp_path / "out.csv"

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            "eliteserien_2026",
            "--from-json",
            str(in_path),
            "--out",
            str(out_path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert out_path.exists()
    lines = out_path.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0] == "competition,date,home_team,away_team,venue,round,kickoff_time"
    assert len(lines) == 3


def test_cli_append_merges_into_existing_file(tmp_path):
    out_path = tmp_path / "combined.csv"
    first = {
        "events": [
            {
                "idEvent": "1",
                "dateEvent": "2026-03-14",
                "strHomeTeam": "Viking FK",
                "strAwayTeam": "Molde FK",
            }
        ]
    }
    second = {
        "events": [
            {
                "idEvent": "2",
                "dateEvent": "2026-03-20",
                "strHomeTeam": "Bodo/Glimt",
                "strAwayTeam": "Honefoss BK",
            }
        ]
    }
    (tmp_path / "a.json").write_text(json.dumps(first), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps(second), encoding="utf-8")

    for competition, name in (("eliteserien_2026", "a.json"), ("toppserien_2026", "b.json")):
        args = [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            competition,
            "--from-json",
            str(tmp_path / name),
            "--out",
            str(out_path),
        ]
        if competition == "toppserien_2026":
            args.append("--append")
        result = subprocess.run(args, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    lines = out_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3  # header + one row per competition
    assert any("eliteserien_2026" in line for line in lines)
    assert any("toppserien_2026" in line for line in lines)


def test_cli_append_with_incompatible_columns_leaves_original_file_untouched(tmp_path):
    """A file with an extra column (e.g. a hand-added `kickoff`) must fail
    the --append cleanly rather than being truncated to a bare header —
    `csv.DictWriter.writerows` raising mid-write, after the header was
    already flushed to the real destination, is exactly the bug this guards."""
    out_path = tmp_path / "existing.csv"
    original = "competition,date,home_team,away_team,venue,kickoff\neliteserien_2026,2026-03-14,hamkam_m,viking_m,,16:00\n"
    out_path.write_text(original, encoding="utf-8")

    payload = {
        "events": [
            {
                "idEvent": "1",
                "dateEvent": "2026-03-20",
                "strHomeTeam": "Bodo/Glimt",
                "strAwayTeam": "Honefoss BK",
            }
        ]
    }
    in_path = tmp_path / "new.json"
    in_path.write_text(json.dumps(payload), encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            "toppserien_2026",
            "--from-json",
            str(in_path),
            "--out",
            str(out_path),
            "--append",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "kickoff" in result.stderr
    assert out_path.read_text(encoding="utf-8") == original
    # No temp file left behind either.
    assert not (tmp_path / ".existing.csv.tmp").exists()


def test_cli_fails_clearly_on_unknown_competition(tmp_path):
    in_path = tmp_path / "raw.json"
    in_path.write_text(json.dumps({"events": []}), encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            "not_a_real_competition",
            "--from-json",
            str(in_path),
            "--out",
            str(tmp_path / "out.csv"),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "unknown competition" in result.stderr


def test_cli_requires_league_id_and_season_without_from_json(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--competition",
            "eliteserien_2026",
            "--out",
            str(tmp_path / "out.csv"),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "--from-json" in result.stderr or "required" in result.stderr


def _d(iso: str):
    from datetime import date

    return date.fromisoformat(iso)


# -- NFF calendar export, aliases, per-round fetch ------------------------

NFF_SAMPLE = """\
| Runde | Dato | Tid | Hjemmelag | Bortelag | Bane |
| --- | --- | --- | --- | --- | --- |
| 1 | 2026-03-14 | 16:00 | HamKam | Viking | Briskeby |
| 1 | 2026-04-15 | 19:00 | Sarpsborg 08 | Bodø/Glimt | Sarpsborg st KG |
| 2 | 2026-03-21 | 9:30 | KFUM | Aalesund | KFUM-Arena |
| 2 | not-a-date | 18:00 | Molde | Start | Aker |
"""


def test_parse_nff_table_keeps_round_date_played_and_local_time(script):
    fixtures = script._parse_nff({"text": NFF_SAMPLE})

    assert [(f.round_number, f.event_date.isoformat(), f.kickoff_time) for f in fixtures] == [
        (1, "2026-03-14", "16:00"),
        (1, "2026-04-15", "19:00"),
        (2, "2026-03-21", "09:30"),
    ]


@pytest.mark.parametrize(
    ("competition", "name", "expected"),
    [
        ("eliteserien_2026", "HamKam", "hamkam_m"),
        ("eliteserien_2026", "KFUM-Kameratene Oslo", "kfum_oslo_m"),
        ("toppserien_2026", "Røa Fotball Elite", "roa_w"),
        ("toppserien_2026", "AaFK Kvinner", "aalesund_w"),
        ("eliteserien_2026", "KFUM", "kfum_oslo_m"),
        ("eliteserien_2026", "Aalesund", "aalesund_m"),
    ],
)
def test_reviewed_spellings_resolve_exactly(script, world, competition, name, expected):
    team_ids = list(world.competition(competition).teams)

    assert script.resolve_team(world, team_ids, name) == (expected, False)


def test_alias_does_not_cross_leagues(script, world):
    men = list(world.competition("eliteserien_2026").teams)

    assert script.resolve_team(world, men, "Røa Fotball Elite") == (None, False)


def test_multiple_files_are_merged_before_conversion(tmp_path, script):
    first = tmp_path / "r1.json"
    second = tmp_path / "r2.json"
    first.write_text(
        json.dumps(
            {
                "events": [
                    {"dateEvent": "2026-03-14", "strHomeTeam": "Molde", "strAwayTeam": "Viking"}
                ]
            }
        )
    )
    second.write_text(
        json.dumps(
            {
                "events": [
                    {"dateEvent": "2026-03-21", "strHomeTeam": "Viking", "strAwayTeam": "Molde"}
                ]
            }
        )
    )

    merged = script._merge_payloads("thesportsdb", [first, second])

    assert [e["dateEvent"] for e in merged["events"]] == ["2026-03-14", "2026-03-21"]


def test_live_fetch_goes_round_by_round_with_the_current_key(monkeypatch, script, world):
    urls = []

    def fake_fetch(url):
        urls.append(url)
        return {
            "events": [{"dateEvent": "2026-03-14", "strHomeTeam": "Molde", "strAwayTeam": "Viking"}]
        }

    monkeypatch.setattr(script, "fetch_json", fake_fetch)
    monkeypatch.setattr(script.time, "sleep", lambda _s: None)
    args = script.argparse.Namespace(
        from_files=None, schema="thesportsdb", thesportsdb_league_id="5208", season="2026"
    )

    payload = script._load_payload(args, world.competition("toppserien_2026"))

    assert len(urls) == len(payload["events"]) == 22
    assert urls[0].endswith("/json/123/eventsround.php?id=5208&r=1&s=2026")
    assert urls[-1].endswith("&r=22&s=2026")


@pytest.mark.parametrize(
    ("competition", "raw_name"),
    [
        ("eliteserien_2026", "nff_eliteserien_2026.md"),
        ("toppserien_2026", "nff_toppserien_2026.md"),
    ],
)
def test_committed_raw_tables_resolve_without_fuzzy_matching(script, world, competition, raw_name):
    payload = script._merge_payloads("nff", [PROJECT_ROOT / "baselines" / "raw" / raw_name])
    fixtures = script._parse_nff(payload)

    rows, problems = script.convert(world, competition, fixtures, allow_fuzzy=False)

    assert problems == []
    assert len(rows) == len(fixtures)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Koteng Arena", "koteng_arena"),
        ("Strømmen stadion kg", "strommen_stadion"),
        ("Gamle Nadderud stadion (inngang fra Haukeveien v/tennisbanen)", "gamle_nadderud"),
        ("Nye Nadderud stadion", "nadderud_stadion"),
        ("Somewhere Arena", None),
    ],
)
def test_resolve_venue(script, world, name, expected):
    assert script.resolve_venue(world, name) == expected


def test_convert_keeps_the_ground_and_reports_an_unknown_one(script, world):
    fixtures = [
        script.RawFixture(_d("2026-03-14"), "Hamarkameratene", "Viking FK", venue_name="Briskeby"),
        script.RawFixture(_d("2026-03-15"), "Molde FK", "Viking FK", venue_name="Somewhere Arena"),
    ]
    rows, problems = script.convert(world, "eliteserien_2026", fixtures, allow_fuzzy=False)
    assert [row["venue"] for row in rows] == ["briskeby_arena", ""]
    assert len(problems) == 1
    assert "Somewhere Arena" in problems[0]
