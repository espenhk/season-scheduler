"""HTTP client for a free, no-signup sports-data API.

Uses TheSportsDB's public test key (`123`) — the key their docs publish, not a
secret. The free key
is capped at 10 teams per league and its team records carry no capacity, so
capacity and coordinates come from a per-venue lookup. Only
`refresh-reference-data` and `scripts/fetch_real_schedule.py` call it;
`validate`, `generate` and `score` never do.

A thin `urllib.request` wrapper rather than a `requests`/`httpx` dependency:
stdlib is enough for a handful of GET-JSON endpoints.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

API_KEY = "123"
API_BASE = f"https://www.thesportsdb.com/api/v1/json/{API_KEY}"
TIMEOUT_S = 30.0
USER_AGENT = "season-scheduler-refresh/1.0 (hobby project; low volume)"

# A free public service: keep consecutive requests at least this far apart.
MIN_REQUEST_INTERVAL_S = 2.0

# Most teams the free key returns for one league; a league listing this long
# may be truncated.
FREE_TIER_TEAM_CAP = 10


class _Pacer:
    """Sleeps just long enough to keep requests `MIN_REQUEST_INTERVAL_S` apart."""

    def __init__(self) -> None:
        self.last_request_at = 0.0

    def wait(self) -> None:
        remaining = MIN_REQUEST_INTERVAL_S - (time.monotonic() - self.last_request_at)
        if remaining > 0:
            time.sleep(remaining)
        self.last_request_at = time.monotonic()


_pacer = _Pacer()


class FetchError(Exception):
    """The API could not be reached, or returned something unparseable.

    Callers catch this and fall back to cached data: a refresh failing is
    never worse than not refreshing.
    """


def fetch_json(url: str) -> dict:
    """GET a URL and parse the body as JSON. The one place any HTTP call happens.

    Raises `FetchError` uniformly for a network failure, a non-2xx response,
    or an unparseable body, so every caller handles "the API didn't work"
    exactly one way.
    """
    _pacer.wait()

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:200].decode("utf-8", "replace").strip()
        raise FetchError(f"{url} answered HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise FetchError(f"could not reach {url}: {exc}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise FetchError(f"response from {url} was not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise FetchError(f"response from {url} was not a JSON object")
    return payload


@dataclass(frozen=True)
class TeamRecord:
    """What the API told us about one team. `None` means "field not given" —
    distinct from a value we chose not to trust."""

    api_team_id: str
    name: str
    stadium_name: str | None
    stadium_capacity: int | None
    venue_id: str | None = None
    stadium_lat: float | None = None
    stadium_lon: float | None = None


@dataclass(frozen=True)
class VenueRecord:
    capacity: int | None
    lat: float | None
    lon: float | None


def fetch_teams(league_name: str) -> list[TeamRecord]:
    """All teams the API lists for a league, e.g. "Norwegian Eliteserien".

    Raises `FetchError` on any network, HTTP, or parsing failure — never
    returns a partial or best-guess result silently.
    """
    url = f"{API_BASE}/search_all_teams.php?l={urllib.parse.quote(league_name)}"
    payload = fetch_json(url)
    teams = payload.get("teams") or []
    return [_parse_team(t) for t in teams]


def fetch_venue(venue_id: str) -> VenueRecord | None:
    """Capacity and coordinates for one venue id, or `None` if the API has no
    such venue. Fields the API leaves empty come back as `None`."""
    payload = fetch_json(f"{API_BASE}/lookupvenue.php?id={urllib.parse.quote(venue_id)}")
    venues = payload.get("venues") or []
    if not venues:
        return None
    raw = venues[0]
    lat, lon = _parse_map(raw.get("strMap"))
    return VenueRecord(capacity=_parse_capacity(raw.get("intCapacity")), lat=lat, lon=lon)


def _parse_capacity(value: object) -> int | None:
    if value in (None, "", "0", 0):
        return None
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def _parse_map(value: object) -> tuple[float | None, float | None]:
    """`strMap` is "lat,lon" when present, empty or missing otherwise."""
    if not isinstance(value, str) or "," not in value:
        return None, None
    try:
        lat, lon = (float(part) for part in value.split(",", 1))
    except ValueError:
        return None, None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None
    return lat, lon


def _parse_team(raw: dict) -> TeamRecord:
    team_id = raw.get("idTeam")
    venue_id = raw.get("idVenue")
    return TeamRecord(
        api_team_id=str(team_id) if team_id is not None else "",
        name=raw.get("strTeam") or "",
        stadium_name=raw.get("strStadium") or None,
        stadium_capacity=_parse_capacity(raw.get("intStadiumCapacity")),
        # "0" is how the API says a team has no venue on file.
        venue_id=str(venue_id) if venue_id not in (None, "", "0", 0) else None,
    )
