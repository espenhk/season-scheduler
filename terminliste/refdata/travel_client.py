"""HTTP client for ground travel times, via OSRM's free public routing API.

OSRM's no-signup demo server routes real road networks — actual driving time
and distance, not a straight-line guess. Its `table` service returns every
pairwise time and distance in one request, which is what keeps this polite: the
demo server asks for about one request per second, and a route call per venue
pair would need hundreds. Same posture as `client.py`: a thin `urllib.request`
wrapper, called only by `cli.py refresh-travel-times`; `validate`, `generate`
and `score` never touch the network.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

API_BASE = "https://router.project-osrm.org/table/v1/driving"
TIMEOUT_S = 60.0
USER_AGENT = "season-scheduler-refresh/1.0 (hobby project; one request per run)"

# The demo server's default limit on coordinates in one table request.
MAX_COORDINATES = 100


class FetchError(Exception):
    """The API could not be reached, or returned something unparseable.

    Callers catch this and fall back to cached data: a refresh failing is
    never worse than not refreshing.
    """


@dataclass(frozen=True)
class RouteMatrix:
    """Driving time and distance between every ordered pair of the requested
    points, in request order. `None` is a pair OSRM found no route for."""

    durations_s: list[list[float | None]]
    distances_m: list[list[float | None]]
    snap_distances_m: list[float]  # how far each point was moved onto the road network


def fetch_route_matrix(points: list[tuple[float, float]]) -> RouteMatrix:
    """Driving durations and distances between `points` given as (lon, lat).

    Raises `FetchError` on any network, HTTP, or parsing failure — never
    returns a partial or best-guess result silently.
    """
    if len(points) < 2:
        raise FetchError("need at least two points")
    if len(points) > MAX_COORDINATES:
        raise FetchError(f"{len(points)} points exceeds the {MAX_COORDINATES}-point table limit")

    coords = ";".join(f"{lon},{lat}" for lon, lat in points)
    url = f"{API_BASE}/{coords}?annotations=duration,distance"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise FetchError(f"{API_BASE} answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise FetchError(f"could not reach {API_BASE}: {exc}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise FetchError(f"response from {API_BASE} was not valid JSON: {exc}") from exc

    if not isinstance(payload, dict) or payload.get("code") != "Ok":
        detail = payload.get("message", payload) if isinstance(payload, dict) else payload
        raise FetchError(f"OSRM table request failed: {detail}")

    n = len(points)
    try:
        durations = payload["durations"]
        distances = payload["distances"]
        snaps = [float(s["distance"]) for s in payload["sources"]]
        shape_ok = all(
            len(m) == n and all(len(row) == n for row in m) for m in (durations, distances)
        )
        if not shape_ok or len(snaps) != n:
            raise ValueError("matrix is not square in the number of points requested")
        return RouteMatrix(
            durations_s=[[_number(v) for v in row] for row in durations],
            distances_m=[[_number(v) for v in row] for row in distances],
            snap_distances_m=snaps,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise FetchError(f"unexpected table shape from {API_BASE}: {exc}") from exc


def _number(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]
