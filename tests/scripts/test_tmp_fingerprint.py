"""Temporary: CI's interpreter and packages compute the committed constants. Removed next commit."""

from pathlib import Path

from scripts import stored_schedules as stored
from terminliste.model.loader import load_world


def test_constants_match_this_environment():
    world = load_world(Path(__file__).resolve().parents[2] / "data")
    assert {s: stored.fingerprint(world, s) for s in world.seasons} == stored.UNRECORDED
