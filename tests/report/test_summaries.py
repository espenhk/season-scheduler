"""The plain-words summary of each option and the names the page uses (#272)."""

from __future__ import annotations

import factories as f

from terminliste.report.names import (
    competition_tag,
    drop_later_editions,
    name_solvers,
    option_titles,
)
from terminliste.report.summaries import OptionFacts, describe_options

HOME, STARTS = "consecutive_home_days", "season_start_finish"


def _facts(name, points, home=(400.0, 40), starts=(-50.0, 10), holds=None, **more):
    rules = {
        HOME: (*home, "Back-to-back home days"),
        STARTS: (*starts, "Season starts and finishes"),
    }
    return OptionFacts(name=name, points=points, holds=holds, rules=rules, **more)


def test_each_option_is_told_what_it_wins_and_gives_up_against_the_others():
    first, second = describe_options(
        [
            _facts("A", 91.8, home=(440.0, 44), starts=(-90.0, 18), holds=78, expected_moves=4.9),
            _facts("B", 91.2, holds=100, expected_moves=5.2),
        ]
    )
    assert first == [
        "Highest score, with more back-to-back home days.",
        "Gives up: more lopsided season starts and finishes.",
        (
            "Less sturdy against cup and European results than B (100%); "
            "about 5 matches are expected to move."
        ),
    ]
    assert second == [
        "Scores 0.6 below the highest, with fewer lopsided season starts and finishes.",
        "Gives up: fewer back-to-back home days.",
        (
            "Sturdiest against cup and European results (next best 78%); "
            "about 5 matches are expected to move."
        ),
    ]


def test_level_options_share_the_top_score_and_claim_no_difference():
    first, second = describe_options([_facts("A", 90.0, holds=80), _facts("B", 90.04, holds=80)])
    assert first == second
    assert first == [
        "Shares the highest score.",
        "Not clearly behind the others on any rule.",
        "As sturdy as any against cup and European results.",
    ]


def test_a_single_option_is_compared_with_nothing():
    ((first, second),) = describe_options([_facts("A", 90.0)])
    assert first == "This is the only schedule on the page."
    assert second == "How it copes with cup and European results was not computed."
    ((_, robust),) = describe_options([_facts("A", 90.0, holds=64, expected_moves=3.0)])
    assert robust == (
        "Breaks no hard rule in 64% of cup and European outcomes; "
        "about 3 matches are expected to move."
    )


def test_more_is_only_said_when_the_count_agrees_with_the_points():
    # More points from the same number of pairs, as with shorter trips.
    first, _ = describe_options(
        [_facts("A", 91.0, home=(450.0, 40)), _facts("B", 90.0, home=(400.0, 40))]
    )
    assert first[0] == "Highest score, with a better result on “back-to-back home days”."


def test_a_broken_hard_rule_is_said_first():
    first, _ = describe_options([_facts("A", 30.0, hard=2), _facts("B", 90.0)])
    assert first[0] == "Breaks 2 hard rules, so it is not usable as it stands."


def test_options_are_titled_by_their_algorithm_written_out():
    assert option_titles("cpsat", "cpsat 2") == (
        "Constraint programming (CP-SAT) 2",
        "Constraint programming 2",
    )
    assert option_titles("local+cpsat", "local+cpsat")[0] == "Local search, then CP-SAT"
    assert option_titles("", "Option 1") == ("Option 1", "Option 1")
    assert name_solvers("alns: 3 rounds; cpsat 2 moved") == (
        "Fix-and-optimise: 3 rounds; Constraint programming 2 moved"
    )


def test_competition_tags_are_words_and_no_later_edition_is_named():
    cup = f.competition("cup", ["a"], gender="women")
    cup.format = "cup"
    assert competition_tag(cup) == "Cup, women"
    europe = f.competition("ecl", ["a"])
    europe.format, europe.name = "european", "UEFA Conference League qualifying"
    assert competition_tag(europe) == "Conference League qual."
    assert drop_later_editions("NM Cupen 2027/28 (menn), 2026/27", 2027) == (
        "NM Cupen, next edition (menn), 2026/27"
    )
