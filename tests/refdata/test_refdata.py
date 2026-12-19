"""The reference-data client, cache, and diff/refresh layer.

`client.fetch_teams` is tested by monkeypatching `urllib.request.urlopen`.
Nothing here makes a real network call, so the suite runs anywhere.
"""

from __future__ import annotations

import io
import json
import time
import urllib.error
from pathlib import Path

import factories as f
import pytest

from terminliste.refdata import cache, client
from terminliste.refdata.client import FetchError, TeamRecord, VenueRecord, fetch_teams, fetch_venue
from terminliste.refdata.refresh import FieldDiff, RefreshReport, refresh_competition


class _FakeResponse:
    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_teams_payload(teams: list[dict]) -> bytes:
    return json.dumps({"teams": teams}).encode()


# -- client -------------------------------------------------------------


def test_fetch_teams_parses_the_documented_fields(monkeypatch):
    payload = _fake_teams_payload(
        [
            {
                "idTeam": "133664",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21166",
            }
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))

    records = fetch_teams("Norwegian Eliteserien")
    assert records == [
        TeamRecord(
            api_team_id="133664",
            name="Rosenborg BK",
            stadium_name="Lerkendal Stadion",
            stadium_capacity=21166,
        )
    ]


def test_fetch_teams_tolerates_missing_optional_fields(monkeypatch):
    payload = _fake_teams_payload([{"idTeam": "1", "strTeam": "Some Club"}])
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))
    records = fetch_teams("Norwegian Eliteserien")
    assert records == [
        TeamRecord(api_team_id="1", name="Some Club", stadium_name=None, stadium_capacity=None)
    ]


def test_fetch_teams_treats_explicit_nulls_as_empty_strings_not_none(monkeypatch):
    """The API can return an explicit JSON null for a field it has no value
    for, distinct from omitting the key. `raw.get(key, default)` only ever
    applies `default` for a *missing* key, so a null needs its own handling
    or it leaks a `None` into `TeamRecord.name`/`.api_team_id` — which later
    breaks `_normalize()`'s `.casefold()` call in refresh.py."""
    payload = _fake_teams_payload([{"idTeam": None, "strTeam": None}])
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))
    records = fetch_teams("Norwegian Eliteserien")
    assert records == [
        TeamRecord(api_team_id="", name="", stadium_name=None, stadium_capacity=None)
    ]


def test_fetch_teams_raises_fetch_error_on_network_failure(monkeypatch):
    import urllib.error

    def _raise(url, timeout=None):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    with pytest.raises(FetchError):
        fetch_teams("Norwegian Eliteserien")


def test_fetch_teams_raises_fetch_error_on_bad_json(monkeypatch):
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(b"not json")
    )
    with pytest.raises(FetchError):
        fetch_teams("Norwegian Eliteserien")


# -- cache ----------------------------------------------------------------


def test_cache_round_trips_a_payload(tmp_path):
    path = tmp_path / "eliteserien_2026.json"
    cache.write(path, [{"name": "Rosenborg BK"}])
    entry = cache.read(path)
    assert entry is not None
    assert entry.payload == [{"name": "Rosenborg BK"}]


def test_cache_entry_freshness_respects_ttl(tmp_path):
    path = tmp_path / "x.json"
    cache.write(path, {})
    entry = cache.read(path)
    assert entry.is_fresh(ttl_s=3600)
    assert not entry.is_fresh(ttl_s=-1)  # already "expired" the instant it was written


def test_cache_read_of_missing_file_returns_none(tmp_path):
    assert cache.read(tmp_path / "missing.json") is None


def test_cache_read_of_corrupt_file_returns_none(tmp_path):
    path = tmp_path / "corrupt.json"
    path.write_text("{not valid json")
    assert cache.read(path) is None


# -- refresh / diff ---------------------------------------------------------


@pytest.fixture
def small_world():
    import factories as f

    v1 = f.venue("lerkendal_stadion", capacity=21166)
    v2 = f.venue("brann_stadion", capacity=17317)
    t1 = f.team("rosenborg_m", "rosenborg", "lerkendal_stadion")
    t2 = f.team("brann_m", "brann", "brann_stadion")
    clubs = [f.club("rosenborg", [t1]), f.club("brann", [t2])]
    # factories.club() derives name from id.replace("_", " ").title(), which
    # doesn't match the real club names — override directly for a realistic diff.
    clubs[0].name = "Rosenborg BK"
    clubs[1].name = "SK Brann"
    comp = f.competition("eliteserien_2026", ["rosenborg_m", "brann_m"])
    return f.world(clubs, [v1, v2], [comp])


def test_refresh_uses_the_api_and_writes_the_cache_when_none_exists(
    monkeypatch, tmp_path, small_world
):
    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21166",
            },
            {
                "idTeam": "2",
                "strTeam": "SK Brann",
                "strStadium": "Brann Stadion",
                "intStadiumCapacity": "17317",
            },
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))

    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "api"
    assert report.diffs == []
    assert (tmp_path / "eliteserien_2026.json").exists()


def test_refresh_flags_a_capacity_beyond_tolerance(monkeypatch, tmp_path, small_world):
    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21405",
            },  # 239 above the 21166 on file
            {
                "idTeam": "2",
                "strTeam": "SK Brann",
                "strStadium": "Brann Stadion",
                "intStadiumCapacity": "17317",
            },
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))

    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.diffs == [FieldDiff("rosenborg_m", "venue.capacity", 21166, 21405)]


def test_refresh_ignores_a_capacity_within_tolerance(monkeypatch, tmp_path, small_world):
    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21170",
            },  # 4 above — within tolerance
            {
                "idTeam": "2",
                "strTeam": "SK Brann",
                "strStadium": "Brann Stadion",
                "intStadiumCapacity": "17317",
            },
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.diffs == []


def test_refresh_reports_unmatched_teams_on_both_sides(monkeypatch, tmp_path, small_world):
    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21166",
            },
            {
                "idTeam": "9",
                "strTeam": "Some Other Club",
                "strStadium": "Somewhere",
                "intStadiumCapacity": "1000",
            },
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.unmatched_local_teams == ["brann_m"]
    assert report.unmatched_api_teams == ["Some Other Club"]


def test_refresh_falls_back_to_a_fresh_cache_without_calling_the_api(
    monkeypatch, tmp_path, small_world
):
    cache_path = tmp_path / "eliteserien_2026.json"
    cache.write(
        cache_path,
        [
            {
                "api_team_id": "1",
                "name": "Rosenborg BK",
                "stadium_name": "Lerkendal Stadion",
                "stadium_capacity": 21166,
            },
            {
                "api_team_id": "2",
                "name": "SK Brann",
                "stadium_name": "Brann Stadion",
                "stadium_capacity": 17317,
            },
        ],
    )

    def _fail(url, timeout=None):
        raise AssertionError("should not hit the network when the cache is fresh")

    monkeypatch.setattr("urllib.request.urlopen", _fail)
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "cache"
    assert report.diffs == []


def test_refresh_falls_back_to_stale_cache_on_fetch_failure(monkeypatch, tmp_path, small_world):
    import urllib.error

    cache_path = tmp_path / "eliteserien_2026.json"
    cache.write(
        cache_path,
        [
            {
                "api_team_id": "1",
                "name": "Rosenborg BK",
                "stadium_name": "Lerkendal Stadion",
                "stadium_capacity": 21166,
            }
        ],
    )
    # Force it stale.
    stale = json.loads(cache_path.read_text())
    stale["fetched_at"] = time.time() - 999999
    cache_path.write_text(json.dumps(stale))

    def _raise(url, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "stale-cache"
    assert report.error is not None


def test_refresh_falls_back_to_the_api_when_the_fresh_cache_is_malformed(
    monkeypatch, tmp_path, small_world
):
    """A cache file that's valid JSON but the wrong shape — hand-edited, or
    left over from an older, incompatible cache format — must not crash the
    refresh path. It's exactly as unusable as no cache at all: fetch fresh."""
    cache_path = tmp_path / "eliteserien_2026.json"
    cache.write(cache_path, {"this": "is not a list of team records"})

    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21166",
            },
            {
                "idTeam": "2",
                "strTeam": "SK Brann",
                "strStadium": "Brann Stadion",
                "intStadiumCapacity": "17317",
            },
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=None: _FakeResponse(payload))
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "api"
    assert report.diffs == []


def test_refresh_reports_unavailable_when_the_stale_cache_is_malformed(
    monkeypatch, tmp_path, small_world
):
    import urllib.error

    cache_path = tmp_path / "eliteserien_2026.json"
    cache.write(cache_path, [{"unexpected_shape": True}])
    stale = json.loads(cache_path.read_text())
    stale["fetched_at"] = time.time() - 999999
    cache_path.write_text(json.dumps(stale))

    def _raise(url, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "unavailable"
    assert report.diffs == []


def test_refresh_reports_unavailable_with_no_cache_and_no_network(
    monkeypatch, tmp_path, small_world
):
    import urllib.error

    def _raise(url, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )
    assert report.source == "unavailable"
    assert report.diffs == []
    assert report.error is not None


def test_refresh_force_ignores_a_fresh_cache(monkeypatch, tmp_path, small_world):
    cache_path = tmp_path / "eliteserien_2026.json"
    cache.write(
        cache_path,
        [
            {
                "api_team_id": "1",
                "name": "Rosenborg BK",
                "stadium_name": "Lerkendal Stadion",
                "stadium_capacity": 21166,
            }
        ],
    )

    payload = _fake_teams_payload(
        [
            {
                "idTeam": "1",
                "strTeam": "Rosenborg BK",
                "strStadium": "Lerkendal Stadion",
                "intStadiumCapacity": "21166",
            },
            {
                "idTeam": "2",
                "strTeam": "SK Brann",
                "strStadium": "Brann Stadion",
                "intStadiumCapacity": "17317",
            },
        ]
    )
    calls = []

    def _urlopen(url, timeout=None):
        calls.append(url)
        return _FakeResponse(payload)

    monkeypatch.setattr("urllib.request.urlopen", _urlopen)
    report = refresh_competition(
        small_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path, force=True
    )
    assert report.source == "api"
    assert calls  # the network path was actually used, not the cache


# -- real response shape (recorded from TheSportsDB's free test key) ----------

FIXTURES = Path(__file__).parent / "fixtures"


def _serve(monkeypatch, routes: dict[str, bytes]):
    """Answer each request with the fixture whose key is in the URL; record URLs."""
    seen: list = []

    def _urlopen(request, timeout=None):
        seen.append(request)
        for needle, body in routes.items():
            if needle in request.full_url:
                return _FakeResponse(body)
        raise AssertionError(f"unexpected request {request.full_url}")

    monkeypatch.setattr("urllib.request.urlopen", _urlopen)
    return seen


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_free_key_team_records_have_a_venue_id_but_no_capacity(monkeypatch):
    seen = _serve(monkeypatch, {"search_all_teams": _fixture("thesportsdb_eliteserien_teams.json")})

    records = fetch_teams("Norwegian Eliteserien")

    brann = next(r for r in records if r.name == "Brann")
    assert (brann.stadium_name, brann.stadium_capacity, brann.venue_id) == (
        "Brann Stadion",
        None,
        "17301",
    )
    assert "/json/123/" in seen[0].full_url
    assert "season-scheduler" in seen[0].get_header("User-agent")


def test_fetch_venue_parses_capacity_and_coordinates(monkeypatch):
    _serve(monkeypatch, {"lookupvenue": _fixture("thesportsdb_venue_brann.json")})
    assert fetch_venue("17301") == VenueRecord(capacity=17500, lat=60.36694, lon=5.3575)


def test_fetch_venue_treats_an_empty_map_as_no_coordinates(monkeypatch):
    _serve(monkeypatch, {"lookupvenue": _fixture("thesportsdb_venue_kfum.json")})
    assert fetch_venue("17274") == VenueRecord(capacity=3300, lat=None, lon=None)


def test_fetch_venue_returns_none_for_an_unknown_id(monkeypatch):
    _serve(monkeypatch, {"lookupvenue": b'{"venues": null}'})
    assert fetch_venue("1") is None


def test_http_error_carries_the_servers_explanation(monkeypatch):
    def _urlopen(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 403, "Forbidden", {}, io.BytesIO(b"The old '3' key is disabled")
        )

    monkeypatch.setattr("urllib.request.urlopen", _urlopen)
    with pytest.raises(FetchError, match="403.*old '3' key"):
        fetch_teams("Norwegian Eliteserien")


def test_requests_are_spaced_out(monkeypatch):
    _serve(monkeypatch, {"lookupvenue": _fixture("thesportsdb_venue_brann.json")})
    monkeypatch.setattr(client, "MIN_REQUEST_INTERVAL_S", 5.0)
    monkeypatch.setattr(client, "_pacer", client._Pacer())
    now = [100.0]
    sleeps: list[float] = []
    monkeypatch.setattr(client.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(client.time, "sleep", sleeps.append)

    fetch_venue("1")
    assert sleeps == []  # nothing earlier to wait for

    now[0] += 2.0
    fetch_venue("2")
    assert sleeps == [3.0]  # the remaining part of the 5 s interval


@pytest.fixture
def real_shape_world():
    venues = [
        f.venue("brann_stadion", lat=60.3572, lon=5.3487, capacity=17317),
        f.venue("kfum_arena", lat=59.9, lon=10.77, capacity=3300),
        f.venue("bodo_stadion", lat=67.27, lon=14.39, capacity=8270),
    ]
    teams = [
        f.team("brann_m", "brann", "brann_stadion"),
        f.team("kfum_oslo_m", "kfum_oslo", "kfum_arena"),
        f.team("bodo_glimt_m", "bodo_glimt", "bodo_stadion"),
        f.team("viking_m", "viking", "brann_stadion"),
    ]
    clubs = [f.club(t.club_id, [t]) for t in teams]
    comp = f.competition("eliteserien_2026", [t.id for t in teams])
    return f.world(clubs, venues, [comp])


def test_refresh_matches_by_api_team_id_and_flags_a_possible_truncation(
    monkeypatch, tmp_path, real_shape_world
):
    teams = json.loads(_fixture("thesportsdb_eliteserien_teams.json"))
    # Only Brann and KFUM have a venue fixture; Bodø's lookup is a failure.
    _serve(
        monkeypatch,
        {
            "search_all_teams": json.dumps(teams).encode(),
            "id=17301": _fixture("thesportsdb_venue_brann.json"),
            "id=17274": _fixture("thesportsdb_venue_kfum.json"),
            "id=17297": b"not json",
        },
    )

    report = refresh_competition(
        real_shape_world, "eliteserien_2026", "Norwegian Eliteserien", cache_dir=tmp_path
    )

    assert report.source == "api"
    assert report.error == "1 venue lookup(s) failed"
    assert (report.api_team_count, report.local_team_count) == (3, 4)
    assert report.possibly_truncated
    assert report.unmatched_local_teams == ["viking_m"]
    assert report.unmatched_api_teams == []
    # Brann's capacity is 183 off (> tolerance) and its coordinates ~1 km off;
    # KFUM matches by id even though its club name ("Kfum Oslo") differs from
    # the API's "KFUM-Kameratene Oslo".
    assert {(d.team_id, d.field) for d in report.diffs} == {
        ("brann_m", "venue.capacity"),
        ("brann_m", "venue.coordinates"),
        ("bodo_glimt_m", "venue.name"),
    }


def test_a_full_league_listing_is_not_flagged_as_truncated():
    report = RefreshReport("c", "l", "api", api_team_count=10, local_team_count=10)
    assert not report.possibly_truncated


def test_any_listing_shorter_than_the_local_roster_is_flagged_as_incomplete():
    report = RefreshReport("c", "l", "api", api_team_count=9, local_team_count=16)
    assert report.possibly_truncated


def test_a_record_assigned_by_id_is_never_matched_to_another_team_by_name(monkeypatch, tmp_path):
    club = f.club("brann", [f.team("brann_w", "brann", "brann_stadion", gender="women")])
    club.name = "SK Brann"
    comp = f.competition("toppserien_2026", ["brann_w"])
    world = f.world([club], [f.venue("brann_stadion")], [comp])
    # Brann's men's record (id-mapped to brann_m) has the club's name; the
    # women's record is absent from the listing.
    payload = _fake_teams_payload(
        [{"idTeam": "134571", "strTeam": "SK Brann", "strStadium": "Brann Stadion"}]
    )
    _serve(monkeypatch, {"search_all_teams": payload})

    report = refresh_competition(
        world, "toppserien_2026", "Norwegian Toppserien", cache_dir=tmp_path
    )

    assert report.unmatched_local_teams == ["brann_w"]
    assert report.diffs == []
