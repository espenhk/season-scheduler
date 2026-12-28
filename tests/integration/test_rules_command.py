"""`cli.py rules` (#195)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from terminliste.scoring.rule_list import build_rule_list, format_rule_list

ROOT = Path(__file__).resolve().parents[2]


def _run(*args: str) -> str:
    done = subprocess.run(
        [sys.executable, "cli.py", "rules", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def test_the_command_prints_the_newest_season_by_default(world):
    newest = world.latest_season_id()
    expected = format_rule_list(build_rule_list(world, world.season(newest)))
    assert _run() == expected


def test_the_command_takes_a_season(world):
    expected = format_rule_list(build_rule_list(world, world.season("2026")))
    assert _run("--season", "2026") == expected
