#!/usr/bin/env python3
"""Map changed paths to the test suites CI must run (the `changes` job in tests.yml).

    python scripts/select_test_suites.py --all
    python scripts/select_test_suites.py terminliste/scoring/soft.py cli.py
    git diff --name-only --no-renames HEAD^1 HEAD | python scripts/select_test_suites.py -

Prints a GitHub Actions matrix as JSON: `{"include": [{"suite": ..., "cpsat": ..., "python": ...}]}`,
one entry per suite, so a suite several rules ask for still runs once. `.` means the
whole `tests/` tree, which also runs on the newest Python. The rules below are the table
in tests/README.md; the two are kept in step by tests/scripts/test_workflow_paths.py.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ALL = "."

# Oldest supported interpreter (pyproject's `^3.11`) and the newest one OR-Tools ships wheels for.
PYTHON_FLOOR = "3.11"
PYTHON_LATEST = "3.13"

# Suites that use OR-Tools; the others skip that install.
CPSAT_SUITES = frozenset({"solvers", "integration"})

# (paths, suites). A changed file runs the union over every rule it matches.
RULES: list[tuple[list[str], list[str]]] = [
    (
        [
            "terminliste/__init__.py",
            "terminliste/display.py",
            "terminliste/model/**",
            "terminliste/rounds/__init__.py",
            "terminliste/rounds/cup_schedule.py",
            "terminliste/rounds/european_schedule.py",
            "data/**",
            "tests/model/**",
            "tests/conftest.py",
            "tests/factories.py",
            "conftest.py",
            "pyproject.toml",
            "poetry.lock",
            "scripts/select_test_suites.py",
            ".github/workflows/tests-reusable.yml",
            ".github/workflows/tests.yml",
        ],
        [ALL],
    ),
    (
        [
            "terminliste/external_schedule.py",
            "terminliste/baseline.py",
            "cli.py",
            "baselines/**",
            "scripts/**",
            "tests/scripts/**",
            "tests/integration/**",
            "tests/README.md",
        ],
        ["scripts", "integration"],
    ),
    (
        ["terminliste/refdata/**", "tests/refdata/**", "tests/scripts/**"],
        ["refdata", "scripts"],
    ),
    (["terminliste/report/**", "tests/report/**"], ["report"]),
    ([".github/workflows/publish-pages.yml"], ["scripts"]),
    (
        [
            "terminliste/rounds/round_robin.py",
            "terminliste/rounds/kickoff.py",
            "terminliste/rounds/known_outcomes.py",
            "terminliste/rounds/commitments.py",
            "terminliste/rounds/outcome_tree.py",
            "tests/rounds/**",
            "tests/solvers/**",
            "tests/integration/**",
        ],
        ["rounds", "solvers", "integration"],
    ),
    (
        [
            "terminliste/scoring/**",
            "terminliste/contingency.py",
            "terminliste/alternatives.py",
            "terminliste/scenarios.py",
            "terminliste/rounds/commitments.py",
            "terminliste/rounds/outcome_tree.py",
            "scripts/bench_scoring.py",
            "terminliste/solvers/local_search.py",
            "terminliste/solvers/domains.py",
            "tests/scoring/**",
            "tests/report/**",
            "tests/solvers/**",
            "tests/integration/**",
        ],
        ["scoring", "solvers", "report", "integration"],
    ),
    (
        [
            "terminliste/solvers/**",
            "scripts/bench_solvers.py",
            "scripts/bench_hybrid.py",
            "scripts/diagnose_swap_teams.py",
            "scripts/diagnose_infeasible_walk.py",
            "scripts/grid_search.py",
            "docs/grids/**",
            "terminliste/slot_planner.py",
            "terminliste/frame.py",
            "terminliste/replan.py",
            "tests/solvers/**",
            "tests/integration/**",
        ],
        ["solvers", "integration"],
    ),
]

# Changes that cannot affect a test: prose, CI for other jobs, repo housekeeping.
NO_TESTS = [
    "README.md",
    "CLAUDE.md",
    ".gitignore",
    ".claude/**",
    "docs/**",
    ".github/workflows/pr-checks.yml",
    ".github/workflows/codeql.yml",
    ".github/dependabot.yml",
]


def matches(pattern: str, path: str) -> bool:
    """GitHub's `paths:` globbing: `*` stops at a slash, `**` does not."""
    regex = "".join(
        ".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part)
        for part in re.split(r"(\*\*|\*)", pattern)
    )
    return re.fullmatch(regex, path) is not None


def all_patterns() -> set[str]:
    return {p for paths, _ in RULES for p in paths}


def suites_for(path: str) -> set[str]:
    found: set[str] = set()
    for paths, suites in RULES:
        if any(matches(p, path) for p in paths):
            found.update(suites)
    area = re.match(r"tests/([^/]+)/", path)
    if area and (REPO / "tests" / area.group(1)).is_dir():
        found.add(area.group(1))
    if found:
        return found
    if any(matches(p, path) for p in NO_TESTS):
        return set()
    # A path nothing claims is tested rather than silently skipped.
    return {ALL}


def select(paths: list[str]) -> list[str]:
    suites: set[str] = set()
    for path in paths:
        suites |= suites_for(path)
    if ALL in suites:
        return [ALL]
    return sorted(suites)


def matrix(suites: list[str]) -> dict:
    cpsat = ALL in suites or None
    include = [
        {"suite": s, "cpsat": bool(cpsat or s in CPSAT_SUITES), "python": PYTHON_FLOOR}
        for s in suites
    ]
    if ALL in suites:
        # Only the full run pays for the extra interpreter.
        include.append({"suite": ALL, "cpsat": True, "python": PYTHON_LATEST})
    return {"include": include}


def main(argv: list[str]) -> int:
    if argv == ["--all"]:
        suites = [ALL]
    elif argv == ["-"]:
        suites = select([line.strip() for line in sys.stdin if line.strip()])
    else:
        suites = select(argv)
    print(json.dumps(matrix(suites)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
