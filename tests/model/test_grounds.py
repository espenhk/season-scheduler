"""Which ground a home match is played on when a team has alternates (#244)."""

from datetime import date, timedelta

import factories as f

from terminliste.model.grounds import Grounds
from terminliste.model.loader import validate_world
from terminliste.model.schema import VenueBlackout

CLOSED, BOTH_CLOSED, OPEN = date(2026, 5, 29), date(2026, 5, 30), date(2026, 6, 5)


def _setup(**season_overrides):
    clubs = [
        f.club("city", [f.team("m", "city", "big"), f.team("w", "city", "small", "women")]),
        f.club("town", [f.team("other", "town", "yard", "women")]),
    ]
    world = f.world(clubs, [f.venue("big"), f.venue("small"), f.venue("yard")], [])
    fields = {
        "alternate_venues": {"w": ["big"]},
        "venue_blackouts": [
            VenueBlackout(venue="small", date=CLOSED),
            VenueBlackout(venue="small", date=BOTH_CLOSED),
            VenueBlackout(venue="big", date=BOTH_CLOSED),
        ],
    }
    season = f.season().model_copy(update=fields | season_overrides)
    world.seasons[season.id] = season
    return world, season


def test_the_alternate_is_used_only_while_the_home_ground_is_closed():
    grounds = Grounds(*_setup())
    assert grounds.of("w", OPEN) == "small"
    assert grounds.of("w", CLOSED) == "big"
    # Neither open: the match stays at home, where `blackout_dates` reports it.
    assert grounds.of("w", BOTH_CLOSED) == "small"
    assert grounds.of("m", CLOSED) == "big"
    assert grounds.of("other", CLOSED) == "yard"


def test_only_a_team_with_alternates_changes_ground_with_the_day():
    grounds = Grounds(*_setup())
    assert grounds.at("other", OPEN, "somewhere") == "somewhere"
    assert grounds.at("w", OPEN, "somewhere") == "small"
    days = [OPEN - timedelta(days=1), OPEN, CLOSED]
    assert grounds.by_day("w", "small", days) == {CLOSED: "big"}
    # A ground named for the day the match already has is kept while it is open.
    assert grounds.by_day("w", "big", [OPEN], current=OPEN) == {}
    assert grounds.by_day("other", "yard", days) == {}


def test_alternates_are_checked_when_the_data_loads():
    def errors(alternates):
        world, _ = _setup(alternate_venues=alternates)
        return [e for e in validate_world(world) if "alternate_venues" in e]

    assert errors({"w": ["big"]}) == []
    assert "unknown team" in errors({"nobody": ["big"]})[0]
    assert "unknown venue" in errors({"w": ["moon"]})[0]
    assert "already its home venue" in errors({"w": ["small"]})[0]
    assert "listed twice" in errors({"w": ["big", "big"]})[0]
    # The men's ground is another team's alternate, so theirs could be taken.
    assert "also used by w" in errors({"w": ["big"], "m": ["yard"]})[0]
