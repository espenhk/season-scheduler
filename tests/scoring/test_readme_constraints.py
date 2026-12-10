"""The README's "Constraints implemented" section names every registered rule."""

from __future__ import annotations

import re
from pathlib import Path

from terminliste.scoring.registry import CONSTRAINT_DESCRIPTIONS, build_constraints

README = Path(__file__).resolve().parents[2] / "README.md"


def _documented_ids() -> set[str]:
    section = README.read_text(encoding="utf-8").split("## Constraints implemented")[1]
    return set(re.findall(r"`([a-z_]+)`", section.split("\n## ")[0]))


def test_readme_lists_every_registered_constraint():
    assert set(CONSTRAINT_DESCRIPTIONS) - _documented_ids() == set()


def test_rules_in_force_for_the_season_are_registered_and_documented(world, season, competitions):
    in_force = {c.id for c in build_constraints(world, season, competitions)}
    assert in_force - set(CONSTRAINT_DESCRIPTIONS) == set()
    assert in_force - _documented_ids() == set()
