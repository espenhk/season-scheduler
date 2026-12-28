"""The hard main-day kickoff shape (#249)."""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

from terminliste.model.schema import FixedRequirement, RoundLayout
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.hard import MainDayLayout

SUNDAY = date(2026, 6, 7)
COMP = f.competition(
    "comp", [f"t{i}" for i in range(1, 13)], round_layout=RoundLayout(off_days={"friday": "19:00"})
)


def _round(*kickoffs: str | None, day: date = SUNDAY, round_index: int = 0):
    return [
        f.match(
            "comp",
            f"t{2 * i + 1}",
            f"t{2 * i + 2}",
            day,
            "v1",
            round_index=round_index,
            kickoff_time=kickoff,
        )
        for i, kickoff in enumerate(kickoffs)
    ]


def _broken(matches, **kwargs) -> int:
    ctx = EvalContext(world=None, season=None, travel=None, detail=True)
    rule = MainDayLayout(competitions=[COMP], **kwargs)
    return evaluate(matches, [rule], ctx).hard_violations


@pytest.mark.parametrize(
    "kickoffs",
    [
        ("17:00",),
        ("14:00", "17:00"),
        ("14:00", "17:00", "19:15"),
        ("14:00", "14:00", "17:00", "17:00", "17:00", "19:15"),
    ],
)
def test_shapes_that_pass(kickoffs):
    assert _broken(_round(*kickoffs)) == 0


@pytest.mark.parametrize(
    "kickoffs",
    [
        ("14:00",),
        ("17:00", "19:15"),
        ("17:00", "17:00", "19:15"),
        ("14:00", "17:00", "17:00"),
        ("14:00", "17:00", "19:15", "19:15"),
        ("14:00", "14:00", "17:00", "19:15"),
        ("14:00", "14:00", "17:00", "17:00", "19:15"),
        ("14:00", "14:00", "14:00", "17:00", "17:00", "17:00", "19:15"),
        ("14:30", "17:00", "19:15"),
    ],
)
def test_shapes_that_break_the_rule(kickoffs):
    assert _broken(_round(*kickoffs)) == 1


def test_a_day_with_a_match_without_a_kickoff_is_not_judged():
    assert _broken(_round("18:00", None, "18:00")) == 0


def test_other_days_the_final_round_and_moved_matches_are_outside_the_shape():
    assert _broken(_round("18:00", "18:00", day=date(2026, 6, 6))) == 0
    assert _broken(_round("18:00", "18:00", round_index=COMP.rounds - 1)) == 0
    moved = [m.model_copy(update={"moved": True}) for m in _round("18:00", "18:00")]
    assert _broken(moved) == 0


def test_a_match_with_a_set_kickoff_is_outside_the_shape():
    matches = _round("22:00", "14:00", "17:00", "19:15")
    requirement = FixedRequirement(
        id="midnight_sun",
        date=SUNDAY,
        home_team="t1",
        competition="comp",
        hard=True,
        kickoff_time="22:00",
    )

    assert _broken(matches) == 1
    assert _broken(matches, requirements=[requirement]) == 0


def test_a_day_with_an_announced_match_is_not_judged():
    matches = _round("18:00", "17:00")

    assert _broken(matches, frozen=frozenset({matches[0].key})) == 0


def test_a_match_moved_out_of_the_round_excuses_its_place_in_the_shape():
    left = _round("14:00", "17:00", "17:00")
    moved = _round("19:00", day=date(2026, 6, 10))[0].model_copy(update={"moved": True})

    assert _broken([*left, moved]) == 0
    assert _broken([*_round("18:00", "17:00", "17:00"), moved]) == 1
