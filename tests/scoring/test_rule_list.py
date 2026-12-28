"""The list of rules and their values (#195)."""

from __future__ import annotations

import pytest

from terminliste.model.schema import DatedNote
from terminliste.scoring import registry, rule_list
from terminliste.scoring.origins import OWNER, REQUIREMENT, value_origin
from terminliste.scoring.rule_list import build_rule_list, format_rule_list, rule_kinds

SEASONS = ("2026", "2027")


def _text(world, season_id: str) -> str:
    return format_rule_list(build_rule_list(world, world.season(season_id)), width=10_000)


@pytest.mark.parametrize("season_id", SEASONS)
def test_every_rule_appears(world, season_id):
    season = world.season(season_id)
    competitions = [world.competition(c) for c in season.competitions]
    built = {c.id for c in registry.build_constraints(world, season, competitions)}

    listed = build_rule_list(world, season).rule_ids()

    assert set(rule_kinds()) | set(registry.CONSTRAINT_DESCRIPTIONS) | built <= listed


def test_every_constraint_class_has_a_name_and_a_description():
    """Without them a new rule would be listed with its bare id."""
    assert set(rule_kinds()) <= set(registry.CONSTRAINT_DESCRIPTIONS)
    assert set(rule_kinds()) <= set(registry.RULE_NAMES)


def test_every_soft_rule_says_whether_it_rewards_or_penalises():
    soft = {rule_id for rule_id, kind in rule_kinds().items() if kind == "soft"}
    assert soft <= set(rule_list.EFFECTS)


def test_single_closed_days_at_a_ground_share_a_line(world):
    text = _text(world.for_season("2027"), "2027")
    assert "- OBOS-ligaen — Sparebanken Norge Arena Kristiansand: Mon 12 Apr, Sun 25 Apr, " in text
    assert "- Sun 21 Mar: Women's cup: Tromsø v Brann — Romssa Arena" in text


def test_a_rule_added_to_the_registry_is_listed(world, monkeypatch):
    monkeypatch.setitem(registry.CONSTRAINT_DESCRIPTIONS, "brand_new_rule", "Something new.")
    assert "Something new." in _text(world, "2027")


def test_the_values_come_from_the_loaded_world(world):
    season = world.season("2027")
    season_world = world.for_season("2027")
    before = format_rule_list(build_rule_list(season_world, season), width=10_000)
    assert "Long trip: road hours home, at least: 4 (both leagues) [owner's choice]" in before

    changed = {c: season_world.competition(c).model_copy(deep=True) for c in season.competitions}
    for competition in changed.values():
        competition.weights["preferred_weekday"] = 77.0
        competition.long_travel_hours = 5.0
    season_world.competitions.update(changed)
    season = season.model_copy(
        update={
            "global_blackouts": [
                *season.global_blackouts,
                DatedNote(date=season.start, reason="Test closure"),
            ]
        }
    )

    after = format_rule_list(build_rule_list(season_world, season), width=10_000)

    assert "Earns 77 points for each match on that day." in after
    assert "Long trip: road hours home, at least: 5 (both leagues)\n" in after
    assert "Test closure" in after


def test_a_changed_value_loses_the_mark_that_settled_it():
    assert value_origin("min_rematch_gap_rounds", 4).origin == OWNER
    assert value_origin("min_rematch_gap_rounds", 6).origin != OWNER


@pytest.mark.parametrize("season_id", SEASONS)
def test_the_full_world_and_the_season_world_give_the_same_list(world, season_id):
    season = world.season(season_id)
    assert build_rule_list(world, season) == build_rule_list(world.for_season(season_id), season)


@pytest.mark.parametrize("season_id", SEASONS)
def test_the_text_holds_every_entry_within_100_columns(world, season_id):
    rules = build_rule_list(world, world.season(season_id))
    text = format_rule_list(rules)
    assert max(map(len, text.splitlines())) <= 100

    flat = " ".join(text.split())
    for section in rules.sections:
        assert section.title in flat
        for entry in section.entries:
            for part in (entry.title, entry.text, *entry.lines):
                assert " ".join(part.split()) in flat


@pytest.mark.parametrize("season_id", SEASONS)
def test_changing_any_weight_changes_the_list(world, season_id):
    season = world.season(season_id)
    season_world = world.for_season(season_id)
    originals = {c: season_world.competition(c) for c in season.competitions}
    before = _text(season_world, season_id)
    keys = {key for c in originals.values() for key in c.weights} | {
        "grass_away_round_one",
        "late_kickoff_long_travel",
        "tv_time_spread",
        "tv_time_spread_collision",
    }

    unchanged = []
    for key in sorted(keys):
        for league_id, original in originals.items():
            season_world.competitions[league_id] = original.model_copy(
                update={"weights": {**original.weights, key: 77.5}}
            )
        if _text(season_world, season_id) == before:
            unchanged.append(key)
        season_world.competitions.update(originals)

    assert not unchanged


@pytest.mark.parametrize("season_id", SEASONS)
def test_two_free_days_are_a_requirement_for_qualifiers_only(world, season_id):
    season = world.season(season_id)
    entry = next(
        e
        for s in build_rule_list(world, season).sections
        for e in s.entries
        if e.rule_id == "european_commitment_conflict"
    )
    marked = [
        name
        for line in entry.lines
        if REQUIREMENT in line
        for name in line.split(": ", 1)[1].split(" [")[0].split(", ")
    ]
    assert marked
    for competition_id in season.european_competitions:
        competition = world.competition(competition_id)
        stages = [r.stage != "knockout" for r in competition.european_rounds]
        if competition.is_main_tournament or not any(stages):
            assert not any(name.startswith(f"{competition.name} main") for name in marked)
            assert competition.name not in marked
        elif all(stages):
            assert competition.name in marked
        else:
            assert f"{competition.name} (qualifying rounds)" in marked
            assert f"{competition.name} (later rounds)" not in marked
