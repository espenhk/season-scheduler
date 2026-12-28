"""Kickoff-time assignment: final round forced, requirements honoured, rest deterministic."""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

from terminliste.model.schema import FixedRequirement
from terminliste.rounds.kickoff import assign_kickoff_times, final_round_index


def test_final_round_index_is_the_last_round_of_the_last_leg():
    comp = f.competition("comp", ["t1", "t2", "t3", "t4"], rounds_per_pairing=2)
    assert final_round_index(comp) == comp.rounds - 1 == 5


def test_assign_kickoff_times_forces_the_final_round_slot():
    comp = f.competition(
        "comp", ["t1", "t2"], rounds_per_pairing=2, final_round_kickoff_time="19:00"
    )
    final_round = final_round_index(comp)
    matches = [
        f.match("comp", "t1", "t2", date(2026, 3, 1), "v1", round_index=0),
        f.match("comp", "t2", "t1", date(2026, 12, 6), "v2", round_index=final_round),
    ]
    result = assign_kickoff_times(matches, [comp])
    assert result[1].kickoff_time == "19:00"


def test_assign_kickoff_times_is_deterministic_and_stable():
    comp = f.competition("comp", ["t1", "t2", "t3", "t4"], kickoff_slots=["14:00", "20:00"])
    matches = [
        f.match("comp", "t1", "t2", date(2026, 4, 5), "v1", round_index=0),
        f.match("comp", "t3", "t4", date(2026, 4, 5), "v3", round_index=0),
    ]
    first = assign_kickoff_times(matches, [comp])
    second = assign_kickoff_times(matches, [comp])
    assert [m.kickoff_time for m in first] == [m.kickoff_time for m in second]
    for m in first:
        assert m.kickoff_time in comp.kickoff_slots


def test_assign_kickoff_times_honours_an_explicit_fixed_requirement():
    comp = f.competition("comp", ["t1", "t2"])
    requirement = FixedRequirement(
        id="midnight_sun",
        date=date(2026, 7, 11),
        home_team="t1",
        competition="comp",
        hard=True,
        kickoff_time="22:00",
    )
    matches = [f.match("comp", "t1", "t2", date(2026, 7, 11), "v1", round_index=3)]
    result = assign_kickoff_times(matches, [comp], requirements=[requirement])
    assert result[0].kickoff_time == "22:00"


# -- round_layout (#249) ----------------------------------------------------

SUNDAY = date(2026, 6, 7)


def _league(**kwargs):
    kwargs.setdefault(
        "round_layout", f.round_layout(off_days={"friday": "19:00", "monday": "19:00"})
    )
    return f.competition("comp", [f"t{i}" for i in range(1, 17)], **kwargs)


def _round(n: int, day: date = SUNDAY, **kwargs):
    return [
        f.match("comp", f"t{2 * i + 1}", f"t{2 * i + 2}", day, f"v{i}", round_index=0, **kwargs)
        for i in range(n)
    ]


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, ["17:00"]),
        (2, ["14:00", "17:00"]),
        (3, ["14:00", "17:00", "19:15"]),
        (8, ["14:00"] + ["17:00"] * 6 + ["19:15"]),
    ],
)
def test_main_day_matches_always_get_the_hard_shape(n, expected):
    comp = _league()

    times = [m.kickoff_time for m in assign_kickoff_times(_round(n), [comp])]

    assert sorted(times) == expected
    assert comp.round_layout.main_day_fault(times) is None


def test_the_late_kickoff_goes_to_the_shortest_trip_home_and_the_early_to_the_longest():
    hours = {"t2": 5.0, "t4": 1.0, "t6": 9.0, "t8": 3.0}

    result = assign_kickoff_times(_round(4), [_league()], away_hours=lambda m: hours[m.away_team])

    by_away = {m.away_team: m.kickoff_time for m in result}
    assert by_away == {"t4": "19:15", "t6": "14:00", "t2": "17:00", "t8": "17:00"}


def test_assignment_does_not_depend_on_the_order_of_the_matches():
    comp = _league()

    forward = {m.key: m.kickoff_time for m in assign_kickoff_times(_round(8), [comp])}
    backward = {m.key: m.kickoff_time for m in assign_kickoff_times(_round(8)[::-1], [comp])}

    assert forward == backward


def test_off_day_matches_kick_off_at_their_days_time():
    layout = f.round_layout(off_days={"friday": "19:00", "monday": "12:00"})
    comp = _league(round_layout=layout, kickoff_slots=["11:00"])
    friday, saturday, monday = date(2026, 6, 5), date(2026, 6, 6), date(2026, 6, 8)
    matches = _round(3, friday)
    matches[1] = matches[1].model_copy(update={"date": saturday})
    matches[2] = matches[2].model_copy(update={"date": monday})

    result = assign_kickoff_times(matches, [comp])

    assert [m.kickoff_time for m in result] == ["19:00", "11:00", "12:00"]


def test_a_fixed_kickoff_stays_and_the_rest_of_the_day_keeps_the_shape():
    comp = _league()
    matches = _round(4)
    requirement = FixedRequirement(
        id="midnight_sun",
        date=SUNDAY,
        home_team="t1",
        competition="comp",
        hard=True,
        kickoff_time="22:00",
    )

    result = assign_kickoff_times(matches, [comp], requirements=[requirement])

    assert result[0].kickoff_time == "22:00"
    assert sorted(m.kickoff_time for m in result[1:]) == ["14:00", "17:00", "19:15"]


def test_announced_kickoffs_are_kept_and_the_shape_is_filled_around_them():
    comp = _league()
    matches = _round(4)

    result = assign_kickoff_times(matches, [comp], fixed={matches[0].key: "19:15"})

    assert result[0].kickoff_time == "19:15"
    assert sorted(m.kickoff_time for m in result[1:]) == ["14:00", "17:00", "17:00"]


def test_the_final_round_keeps_its_one_shared_kickoff():
    comp = _league(final_round_kickoff_time="18:00")
    final_round = final_round_index(comp)
    matches = [
        m.model_copy(update={"round_index": final_round}) for m in _round(4, date(2026, 12, 6))
    ]

    result = assign_kickoff_times(matches, [comp])

    assert {m.kickoff_time for m in result} == {"18:00"}


def test_a_free_slot_avoids_the_other_leagues_kickoffs():
    comp = _league()
    other = f.competition("other", ["a", "b"], kickoff_slots=["21:30", "18:00"])
    match = f.match("other", "a", "b", SUNDAY, "v9")

    alone = assign_kickoff_times([match], [other])
    together = assign_kickoff_times([*_round(3), match], [comp, other])

    # Its hashed slot is within two hours of 17:00 and 19:15; 21:30 is clear of all.
    assert alone[0].kickoff_time == "18:00"
    assert together[-1].kickoff_time == "21:30"
