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
REMATCH = "rematch_gap"


def _facts(home=(400.0, 40), starts=(-50.0, 10), rematch=(-30.0, 3), **more):
    rules = {
        HOME: (*home, "Back-to-back home days"),
        STARTS: (*starts, "Season starts and finishes"),
        REMATCH: (*rematch, "Distance between meetings"),
    }
    return OptionFacts(rules=rules, **more)


def test_each_option_is_told_what_it_does_better_and_worse_than_the_others():
    first, second = describe_options(
        [_facts(home=(440.0, 44), starts=(-90.0, 18)), _facts(home=(400.0, 40))]
    )
    assert first == [
        "Better: more back-to-back home days.",
        "Worse: more lopsided season starts and finishes.",
    ]
    assert second == [
        "Better: fewer lopsided season starts and finishes.",
        "Worse: fewer back-to-back home days.",
    ]


def test_three_options_are_each_measured_against_the_best_of_the_other_two():
    one, two, three = describe_options(
        [
            _facts(home=(440.0, 44), starts=(-10.0, 2), rematch=(0.0, 0)),
            _facts(home=(420.0, 42), starts=(-50.0, 10), rematch=(-30.0, 3)),
            _facts(home=(300.0, 30), starts=(-90.0, 18), rematch=(-60.0, 6)),
        ]
    )
    # Ahead of the runner-up on all three rules: the two largest gaps are named.
    assert one == [
        "Better: fewer lopsided season starts and finishes, fewer early rematches.",
    ]
    # Ahead of the worst only, so nothing is better; the two largest shortfalls are named.
    assert two == ["Worse: more lopsided season starts and finishes, more early rematches."]
    assert three == [
        "Worse: fewer back-to-back home days, more lopsided season starts and finishes."
    ]


def test_options_level_on_every_rule_claim_no_difference():
    first, second = describe_options([_facts(), _facts()])
    assert first == second == ["Level with the others on every rule."]


def test_a_single_option_is_compared_with_nothing():
    assert describe_options([_facts()]) == [["The only schedule on this page."]]


def test_more_is_only_said_when_the_count_agrees_with_the_points():
    # More points from the same number of pairs, as with shorter trips.
    first, second = describe_options([_facts(home=(450.0, 40)), _facts(home=(400.0, 40))])
    assert first == ["Better: back-to-back home days."]
    assert second == ["Worse: back-to-back home days."]


def test_a_broken_hard_rule_is_said_first_and_two_sentences_are_the_most():
    first, _ = describe_options([_facts(hard=2, home=(440.0, 44), starts=(-90.0, 18)), _facts()])
    assert first == [
        "Breaks 2 hard rules, so it is not usable as it stands.",
        "Worse: more lopsided season starts and finishes.",
    ]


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
