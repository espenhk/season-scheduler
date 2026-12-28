"""Travel time model: committed road times, air fallback, override precedence."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from terminliste.model.schema import TravelOverride
from terminliste.model.travel import (
    AIR_OVERHEAD_HOURS,
    UNTRAVELABLE_THRESHOLD_HOURS,
    ApiTravelModel,
    great_circle_km,
)


def test_self_distance_is_zero(travel, world):
    venue = next(iter(world.venues))
    assert travel.hours(venue, venue) == 0.0


def test_travel_is_symmetric(travel, world):
    venues = list(world.venues)
    a, b = venues[0], venues[1]
    assert travel.hours(a, b) == travel.hours(b, a)


def test_oslo_bergen_great_circle_is_roughly_right(world):
    """Sanity-check the great-circle helper itself (used for the air-travel
    estimate); Oslo-Bergen is ~305km as the crow flies."""
    intility = world.venue("intility_arena")
    brann = world.venue("brann_stadion")
    km = great_circle_km(intility, brann)
    assert 280 <= km <= 330


def _with_override(world, hours):
    override = TravelOverride(a="brann_stadion", b="intility_arena", hours=hours)
    return replace(world, travel_overrides=[override])


def test_override_takes_precedence_over_road_times_and_air(world):
    travel = ApiTravelModel(_with_override(world, 7.5))
    assert travel.hours("brann_stadion", "intility_arena") == 7.5
    assert travel.road_hours("brann_stadion", "intility_arena") == 7.5


def test_null_override_means_unreachable(world):
    travel = ApiTravelModel(_with_override(world, None))
    assert math.isinf(travel.hours("brann_stadion", "intility_arena"))
    assert math.isinf(travel.road_hours("brann_stadion", "intility_arena"))


def test_long_pair_is_flown_but_keeps_its_road_time(world):
    travel = ApiTravelModel(world)
    assert travel.hours("brann_stadion", "intility_arena") < 3.0
    assert travel.road_hours("brann_stadion", "intility_arena") > 7.0


def test_committed_overrides_say_why_they_differ_from_the_road_time(world):
    road = ApiTravelModel(replace(world, travel_overrides=[]))
    for override in world.travel_overrides:
        assert override.note
        measured = road.road_hours(override.a, override.b)
        assert override.hours is None or abs(override.hours - measured) >= 0.25


def test_uncovered_nearby_pair_falls_back_to_air_estimate(world, tmp_path):
    """No override and no road time on file — the only data available is
    the flight estimate, dominated by its fixed overhead even for a short
    hop. Uses an explicit, guaranteed-empty path rather than the committed
    data/travel_times.yml, which would give a real road time here."""
    travel = ApiTravelModel(world, ground_times_path=tmp_path / "travel_times.yml")
    hours = travel.hours("kfum_arena", "intility_arena")
    assert AIR_OVERHEAD_HOURS <= hours < AIR_OVERHEAD_HOURS + 1.0


def test_uncovered_distant_pair_gets_a_sensible_flight_estimate(world, tmp_path):
    """Trondheim-Stavanger without a road time on file: the model should still report a finite, reachable flight time
    rather than treating the pair as unreachable. Explicit empty path for the
    same reason as the nearby-pair test above."""
    travel = ApiTravelModel(world, ground_times_path=tmp_path / "travel_times.yml")
    hours = travel.hours("lerkendal_stadion", "sr_bank_arena")
    assert math.isfinite(hours)
    assert hours < UNTRAVELABLE_THRESHOLD_HOURS


def test_road_time_from_file_wins_when_faster_than_flying(world, tmp_path):
    path = tmp_path / "travel_times.yml"
    path.write_text("pairs:\n  - {a: kfum_arena, b: intility_arena, hours: 0.3, km: 12.0}\n")
    travel = ApiTravelModel(world, ground_times_path=path)
    assert travel.hours("kfum_arena", "intility_arena") == 0.3
    assert travel.hours("intility_arena", "kfum_arena") == 0.3


@pytest.mark.parametrize("content", ["", "pairs: nonsense", "{{{", "pairs:\n  - {a: x}\n"])
def test_malformed_road_time_file_degrades_to_air_estimate(world, tmp_path, content):
    path = tmp_path / "travel_times.yml"
    path.write_text(content)
    travel = ApiTravelModel(world, ground_times_path=path)
    assert travel.estimate("kfum_arena", "intility_arena").ground_hours is None


def test_committed_road_times_cover_every_venue_pair(world):
    """Adding a venue without re-running `refresh-travel-times` would silently
    score that venue's pairs on the flight estimate."""
    travel = ApiTravelModel(world)
    venues = sorted(world.venues)
    missing = [
        (a, b)
        for i, a in enumerate(venues)
        for b in venues[i + 1 :]
        if (a, b) not in travel._ground
    ]
    assert not missing, f"no road time in data/travel_times.yml for: {missing}"


def test_committed_road_times_are_sane(world):
    """Oslo-Bergen is a long drive and Oslo-Lillestrøm a short one; both must
    sit well inside these bounds if the file was fetched for the right pairs."""
    travel = ApiTravelModel(world)
    long_haul = travel.estimate("brann_stadion", "kfum_arena").ground_hours
    short_hop = travel.estimate("kfum_arena", "araasen_stadion").ground_hours
    assert long_haul is not None and 6.0 < long_haul < 10.0
    assert short_hop is not None and short_hop < 1.0


def test_estimate_exposes_both_ground_and_air_hours(world, tmp_path):
    travel = ApiTravelModel(world, ground_times_path=tmp_path / "travel_times.yml")
    estimate = travel.estimate("kfum_arena", "intility_arena")
    assert estimate.ground_hours is None
    assert estimate.air_hours == travel.hours("kfum_arena", "intility_arena")
    assert not estimate.unreachable


def test_unreachable_when_both_ground_and_air_exceed_threshold(world, tmp_path):
    travel = ApiTravelModel(
        world, ground_times_path=tmp_path / "travel_times.yml", threshold_hours=0.01
    )
    estimate = travel.estimate("kfum_arena", "intility_arena")
    assert estimate.unreachable
    assert math.isinf(travel.hours("kfum_arena", "intility_arena"))
