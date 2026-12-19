"""The OSRM table client and the refresh that writes data/travel_times.yml,
tested against a recorded real response (tests/refdata/fixtures/).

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
import yaml

from terminliste.model.travel import ApiTravelModel
from terminliste.refdata import cache
from terminliste.refdata.travel_client import FetchError, fetch_route_matrix
from terminliste.refdata.travel_refresh import refresh_travel_times

FIXTURE = Path(__file__).parent / "fixtures" / "osrm_table_brann_oslo_trondheim.json"
POINTS = [(5.348747, 60.357097), (10.790032, 59.912975), (10.402959, 63.412933)]


class _FakeResponse:
    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def recorded(monkeypatch):
    """Serve the recorded response and record the requests made."""
    requests: list = []

    def _urlopen(request, timeout=None):
        requests.append(request)
        return _FakeResponse(FIXTURE.read_bytes())

    monkeypatch.setattr("urllib.request.urlopen", _urlopen)
    return requests


# -- client -----------------------------------------------------------------


def test_fetch_route_matrix_parses_the_recorded_response(recorded):
    matrix = fetch_route_matrix(POINTS)

    assert matrix.durations_s[0][1] == pytest.approx(28071.5)
    assert matrix.distances_m[1][2] == pytest.approx(
        json.loads(FIXTURE.read_text())["distances"][1][2]
    )
    assert len(matrix.snap_distances_m) == 3
    assert len(recorded) == 1
    request = recorded[0]
    assert "5.348747,60.357097;10.790032,59.912975;10.402959,63.412933" in request.full_url
    assert "annotations=duration,distance" in request.full_url
    assert "season-scheduler" in request.get_header("User-agent")


def test_fetch_route_matrix_keeps_unroutable_pairs_as_none(monkeypatch):
    body = json.loads(FIXTURE.read_text())
    body["durations"][0][2] = None
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout=None: _FakeResponse(json.dumps(body).encode()),
    )
    assert fetch_route_matrix(POINTS).durations_s[0][2] is None


def test_fetch_route_matrix_raises_on_network_failure(monkeypatch):
    def _raise(request, timeout=None):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    with pytest.raises(FetchError):
        fetch_route_matrix(POINTS)


def test_fetch_route_matrix_raises_on_bad_json(monkeypatch):
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda request, timeout=None: _FakeResponse(b"not json")
    )
    with pytest.raises(FetchError):
        fetch_route_matrix(POINTS)


@pytest.mark.parametrize(
    "body",
    [
        {"code": "InvalidQuery", "message": "Query string malformed"},
        {"code": "Ok", "durations": [[0]], "distances": [[0]], "sources": [{"distance": 1}]},
    ],
)
def test_fetch_route_matrix_raises_on_an_error_or_misshapen_response(monkeypatch, body):
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout=None: _FakeResponse(json.dumps(body).encode()),
    )
    with pytest.raises(FetchError):
        fetch_route_matrix(POINTS)


def test_fetch_route_matrix_refuses_more_points_than_the_server_allows(recorded):
    with pytest.raises(FetchError):
        fetch_route_matrix([(10.0, 60.0)] * 101)
    assert recorded == []


# -- refresh ------------------------------------------------------------------


@pytest.fixture
def small_world():
    v1 = f.venue("intility_arena", lat=59.912975, lon=10.790032)
    v2 = f.venue("brann_stadion", lat=60.357097, lon=5.348747)
    v3 = f.venue("lerkendal_stadion", lat=63.412933, lon=10.402959)
    t1 = f.team("valerenga_m", "valerenga", "intility_arena")
    t2 = f.team("brann_m", "brann", "brann_stadion")
    t3 = f.team("rosenborg_m", "rosenborg", "lerkendal_stadion")
    clubs = [f.club("valerenga", [t1]), f.club("brann", [t2]), f.club("rosenborg", [t3])]
    comp = f.competition("eliteserien_2026", ["valerenga_m", "brann_m", "rosenborg_m"])
    return f.world(clubs, [v1, v2, v3], [comp])


def test_refresh_writes_a_deterministic_sorted_file_from_one_request(
    recorded, tmp_path, small_world
):
    out = tmp_path / "travel_times.yml"
    report = refresh_travel_times(small_world, cache_path=tmp_path / "c.json", output_path=out)

    assert (report.pairs_total, report.written, report.requests_made) == (3, 3, 1)
    assert report.failed == []
    assert len(recorded) == 1
    data = yaml.safe_load(out.read_text())
    assert str(data["retrieved"]) == time.strftime("%Y-%m-%d", time.gmtime())
    assert "OSRM" in data["source"]
    # Venues sort brann < intility < lerkendal; each pair is a < b.
    assert [(p["a"], p["b"]) for p in data["pairs"]] == [
        ("brann_stadion", "intility_arena"),
        ("brann_stadion", "lerkendal_stadion"),
        ("intility_arena", "lerkendal_stadion"),
    ]
    # Mean of the two directions (28071.5 s and 28092.7 s), in hours.
    assert data["pairs"][0]["hours"] == 7.8
    assert data["pairs"][0]["km"] == pytest.approx(
        (
            json.loads(FIXTURE.read_text())["distances"][0][1]
            + json.loads(FIXTURE.read_text())["distances"][1][0]
        )
        / 2000,
        abs=0.05,
    )

    first = out.read_text()
    refresh_travel_times(small_world, cache_path=tmp_path / "c.json", output_path=out)
    assert out.read_text() == first


def test_the_written_file_is_what_the_travel_model_reads(recorded, tmp_path, small_world):
    out = tmp_path / "travel_times.yml"
    refresh_travel_times(small_world, cache_path=tmp_path / "c.json", output_path=out)

    model = ApiTravelModel(small_world, ground_times_path=out)
    assert model.estimate("brann_stadion", "intility_arena").ground_hours == 7.8


def test_refresh_reuses_a_fresh_cache_without_calling_the_api(
    monkeypatch, recorded, tmp_path, small_world
):
    cache_path = tmp_path / "c.json"
    refresh_travel_times(small_world, cache_path=cache_path, output_path=tmp_path / "a.yml")

    def _fail(request, timeout=None):
        raise AssertionError("should not hit the network when the cache is fresh")

    monkeypatch.setattr("urllib.request.urlopen", _fail)
    report = refresh_travel_times(
        small_world, cache_path=cache_path, output_path=tmp_path / "b.yml"
    )

    assert report.requests_made == 0
    assert (tmp_path / "b.yml").read_text() == (tmp_path / "a.yml").read_text()


def test_refresh_refetches_once_the_cache_is_stale(recorded, tmp_path, small_world):
    cache_path = tmp_path / "c.json"
    refresh_travel_times(small_world, cache_path=cache_path, output_path=tmp_path / "a.yml")
    stale = json.loads(cache_path.read_text())
    stale["fetched_at"] = time.time() - 40 * 24 * 60 * 60  # past the 30-day TTL
    cache_path.write_text(json.dumps(stale))

    report = refresh_travel_times(
        small_world, cache_path=cache_path, output_path=tmp_path / "a.yml"
    )
    assert report.requests_made == 1


def test_refresh_refetches_when_a_venue_has_moved(recorded, tmp_path, small_world):
    cache_path = tmp_path / "c.json"
    refresh_travel_times(small_world, cache_path=cache_path, output_path=tmp_path / "a.yml")
    small_world.venue("brann_stadion").lat += 0.01

    report = refresh_travel_times(
        small_world, cache_path=cache_path, output_path=tmp_path / "a.yml"
    )
    assert report.requests_made == 1


def test_refresh_force_ignores_a_fresh_cache(recorded, tmp_path, small_world):
    cache_path = tmp_path / "c.json"
    refresh_travel_times(small_world, cache_path=cache_path, output_path=tmp_path / "a.yml")
    report = refresh_travel_times(
        small_world, cache_path=cache_path, output_path=tmp_path / "a.yml", force=True
    )
    assert report.requests_made == 1


def test_refresh_leaves_the_existing_file_alone_when_the_api_is_unreachable(
    monkeypatch, tmp_path, small_world
):
    def _raise(request, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    out = tmp_path / "travel_times.yml"
    out.write_text("pairs: []\n")

    report = refresh_travel_times(small_world, cache_path=tmp_path / "c.json", output_path=out)

    assert report.written == 0
    assert len(report.failed) == 1
    assert out.read_text() == "pairs: []\n"


def test_refresh_omits_and_reports_a_pair_with_no_route(monkeypatch, tmp_path, small_world):
    body = json.loads(FIXTURE.read_text())
    body["durations"][0][2] = None
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout=None: _FakeResponse(json.dumps(body).encode()),
    )
    out = tmp_path / "travel_times.yml"
    report = refresh_travel_times(small_world, cache_path=tmp_path / "c.json", output_path=out)

    assert report.written == 2
    assert report.failed == ["brann_stadion-lerkendal_stadion: no route returned"]
    pairs = yaml.safe_load(out.read_text())["pairs"]
    assert ("brann_stadion", "lerkendal_stadion") not in [(p["a"], p["b"]) for p in pairs]


def test_refresh_ignores_a_malformed_cache(recorded, tmp_path, small_world):
    cache_path = tmp_path / "c.json"
    cache.write(cache_path, {"brann_stadion|intility_arena": {"duration_hours": 7.5}})
    report = refresh_travel_times(
        small_world, cache_path=cache_path, output_path=tmp_path / "a.yml"
    )
    assert report.requests_made == 1
