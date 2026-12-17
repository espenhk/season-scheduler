"""Compare the shipped venue/club data against a live API, without touching it.

Never writes to `data/*.yml`: a capacity or coordinate feeding the scheduler
deserves a human glance before it changes, so the output is a diff report for
`cli.py refresh-reference-data` to print. Folding an accepted diff in is still
a hand edit; this only replaces "go search the web for it" with "here's what a
structured source says right now."

A cold cache or an unreachable API degrades to "no diffs to show" rather than
a crash, so this is safe to run often — including from a sandbox whose egress
policy blocks the API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..model.loader import World
from . import cache
from .client import FetchError, TeamRecord, fetch_teams, fetch_venue

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / ".refdata_cache"

# Capacity may drift a little before it's worth flagging: grounds add
# temporary seating, and providers round differently.
CAPACITY_TOLERANCE = 50

# Coordinates only count as a disagreement past this distance: the provider's
# point and ours may sit on different corners of the same ground.
COORD_TOLERANCE_KM = 1.0

# TheSportsDB team id -> local team id. The API's names ("Aalesund",
# "KFUM-Kameratene Oslo", "Brann Women") don't match club names, so the id is
# the dependable key; a team missing here falls back to name matching.
API_TEAM_IDS = {
    "133998": "aalesund_m",
    "135497": "bodo_glimt_m",
    "134571": "brann_m",
    "134749": "fredrikstad_m",
    "134753": "hamkam_m",
    "135723": "kfum_oslo_m",
    "134754": "kristiansund_m",
    "134569": "lillestrom_m",
    "133958": "molde_m",
    "133990": "rosenborg_m",
    "154680": "aalesund_w",
    "154681": "bodo_glimt_w",
    "144944": "brann_w",
    "154682": "haugesund_w",
    "154683": "honefoss_w",
    "143499": "lsk_kvinner_w",
    "143506": "lyn_w",
    "154684": "molde_w",
    "144943": "roa_w",
    "143507": "rosenborg_w",
}


@dataclass(frozen=True)
class FieldDiff:
    team_id: str
    field: str
    current: object
    fetched: object


@dataclass(frozen=True)
class RefreshReport:
    competition_id: str
    league_name: str
    source: str  # "api" | "cache" | "stale-cache" | "unavailable"
    diffs: list[FieldDiff] = field(default_factory=list)
    unmatched_api_teams: list[str] = field(default_factory=list)
    unmatched_local_teams: list[str] = field(default_factory=list)
    error: str | None = None
    api_team_count: int = 0
    local_team_count: int = 0

    @property
    def possibly_truncated(self) -> bool:
        """The API listed fewer teams than the league has locally, so some
        teams are missing from the comparison."""
        return self.api_team_count < self.local_team_count


def refresh_competition(
    world: World,
    competition_id: str,
    league_name: str,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    ttl_s: float = cache.DEFAULT_TTL_S,
    force: bool = False,
) -> RefreshReport:
    """Fetch (or reuse a cached fetch of) a league's teams and diff them
    against `world`'s data for the named competition.

    Never raises for a network failure — an unreachable API is reported in
    `RefreshReport.source`/`.error`, not surfaced as an exception, so a
    caller can always show *something* rather than crash.
    """
    cache_path = cache_dir / f"{competition_id}.json"
    records, source, error = _load_records(league_name, cache_path, ttl_s, force)

    competition = world.competitions.get(competition_id)
    if competition is None or not records:
        return RefreshReport(
            competition_id=competition_id,
            league_name=league_name,
            source=source,
            error=error,
            local_team_count=len(competition.teams) if competition is not None else 0,
        )

    diffs, unmatched_api, unmatched_local = _diff(world, competition.teams, records)
    return RefreshReport(
        competition_id=competition_id,
        league_name=league_name,
        source=source,
        diffs=diffs,
        unmatched_api_teams=unmatched_api,
        unmatched_local_teams=unmatched_local,
        error=error,
        api_team_count=len(records),
        local_team_count=len(competition.teams),
    )


def _load_records(
    league_name: str, cache_path: Path, ttl_s: float, force: bool
) -> tuple[list[TeamRecord], str, str | None]:
    if not force:
        entry = cache.read(cache_path)
        if entry is not None and entry.is_fresh(ttl_s):
            records = _records_from_payload(entry.payload)
            if records is not None:
                return records, "cache", None

    try:
        fetched = fetch_teams(league_name)
    except FetchError as exc:
        stale = cache.read(cache_path)
        records = _records_from_payload(stale.payload) if stale is not None else None
        if records is not None:
            return records, "stale-cache", str(exc)
        return [], "unavailable", str(exc)

    enriched, venue_failures = _with_venue_details(fetched)
    cache.write(cache_path, [_record_to_dict(r) for r in enriched])
    note = f"{venue_failures} venue lookup(s) failed" if venue_failures else None
    return enriched, "api", note


def _with_venue_details(records: list[TeamRecord]) -> tuple[list[TeamRecord], int]:
    """Fill capacity and coordinates from one venue lookup per team that has a
    venue id (the free team listing carries neither). A failed lookup leaves
    that team's fields empty and is counted, not raised."""
    enriched: list[TeamRecord] = []
    failures = 0
    for record in records:
        if record.venue_id is None:
            enriched.append(record)
            continue
        try:
            venue = fetch_venue(record.venue_id)
        except FetchError:
            failures += 1
            enriched.append(record)
            continue
        if venue is None:
            enriched.append(record)
            continue
        enriched.append(
            replace(
                record,
                stadium_capacity=venue.capacity or record.stadium_capacity,
                stadium_lat=venue.lat,
                stadium_lon=venue.lon,
            )
        )
    return enriched, failures


def _records_from_payload(payload: object) -> list[TeamRecord] | None:
    """Deserialize a cached payload, or `None` if its shape isn't usable.

    Valid JSON of the wrong shape — hand-edited, or left over from an older
    cache version — is exactly as unusable as a missing file, and treated the
    same rather than crashing the refresh path.
    """
    if not isinstance(payload, list):
        return None
    try:
        return [TeamRecord(**r) for r in payload]
    except (TypeError, ValueError):
        return None


def _record_to_dict(record: TeamRecord) -> dict:
    return {
        "api_team_id": record.api_team_id,
        "name": record.name,
        "stadium_name": record.stadium_name,
        "stadium_capacity": record.stadium_capacity,
        "venue_id": record.venue_id,
        "stadium_lat": record.stadium_lat,
        "stadium_lon": record.stadium_lon,
    }


def _diff(
    world: World, team_ids: list[str], records: list[TeamRecord]
) -> tuple[list[FieldDiff], list[str], list[str]]:
    # Records already assigned by id never match by name, so a men's record
    # can't be attached to the same club's women's team.
    by_normalized_name: dict[str, TeamRecord] = {
        _normalize(r.name): r for r in records if r.api_team_id not in API_TEAM_IDS
    }
    by_local_id: dict[str, TeamRecord] = {
        API_TEAM_IDS[r.api_team_id]: r for r in records if r.api_team_id in API_TEAM_IDS
    }
    matched_record_names: set[str] = set()
    diffs: list[FieldDiff] = []
    unmatched_local: list[str] = []

    for team_id in team_ids:
        club = world.club_of(team_id)
        record = by_local_id.get(team_id) or by_normalized_name.get(_normalize(club.name))
        if record is None:
            unmatched_local.append(team_id)
            continue
        matched_record_names.add(_normalize(record.name))

        venue = world.home_venue_of(team_id)
        if record.stadium_name and _normalize(record.stadium_name) != _normalize(venue.name):
            diffs.append(FieldDiff(team_id, "venue.name", venue.name, record.stadium_name))
        if (
            record.stadium_capacity is not None
            and abs(record.stadium_capacity - venue.capacity) > CAPACITY_TOLERANCE
        ):
            diffs.append(
                FieldDiff(team_id, "venue.capacity", venue.capacity, record.stadium_capacity)
            )

        if record.stadium_lat is not None and record.stadium_lon is not None:
            km = _approx_km(venue.lat, venue.lon, record.stadium_lat, record.stadium_lon)
            if km > COORD_TOLERANCE_KM:
                diffs.append(
                    FieldDiff(
                        team_id,
                        "venue.coordinates",
                        (venue.lat, venue.lon),
                        (record.stadium_lat, record.stadium_lon),
                    )
                )

    unmatched_api = [
        r.name for r in records if _normalize(r.name) not in matched_record_names
    ]
    return diffs, unmatched_api, unmatched_local


def _approx_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Flat-earth distance: plenty for a 1 km threshold within Norway."""
    dy = (lat2 - lat1) * 111.2
    dx = (lon2 - lon1) * 111.2 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _normalize(name: str) -> str:
    return "".join(ch for ch in name.casefold() if ch.isalnum())
