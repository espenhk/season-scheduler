"""The fs-tests-*.yml callers, tests/README.md's path table and the tree agree.

A path-filtered workflow that matches nothing reports nothing, so a file left
out of every `paths:` list merges without a single test having run.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
README = REPO / "tests" / "README.md"


def _caller_paths() -> dict[str, list[str]]:
    callers = {}
    for workflow in sorted(WORKFLOWS.glob("fs-tests-*.yml")):
        doc = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        # YAML 1.1 reads the bare key `on` as the boolean True.
        triggers = doc.get("on", doc.get(True))
        callers[workflow.name] = triggers["pull_request"]["paths"]
    return callers


def _matches(pattern: str, path: str) -> bool:
    """GitHub's `paths:` globbing: `*` stops at a slash, `**` does not."""
    regex = "".join(
        ".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part)
        for part in re.split(r"(\*\*|\*)", pattern)
    )
    return re.fullmatch(regex, path) is not None


def _tracked_files() -> list[str]:
    roots = ["terminliste", "tests", "scripts", "cli.py", "conftest.py"]
    try:
        listed = subprocess.run(
            ["git", "ls-files", "--", *roots],
            cwd=REPO, check=True, capture_output=True, text=True,
        ).stdout.splitlines()
        return sorted(listed)
    except (OSError, subprocess.CalledProcessError):
        # No git (e.g. a source tarball): walk the disk, skipping editor and cache litter.
        files = [p for root in roots if (REPO / root).exists() for p in _walk(REPO / root)]
        rels = [p.relative_to(REPO) for p in files]
        return sorted(
            rel.as_posix()
            for rel in rels
            if not any(part.startswith(".") or part == "__pycache__" for part in rel.parts)
            and rel.suffix != ".pyc"
        )


def _walk(root: Path) -> list[Path]:
    return [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]


def _unmapped(files: list[str], callers: dict[str, list[str]]) -> list[str]:
    patterns = [pattern for paths in callers.values() for pattern in paths]
    return [f for f in files if not any(_matches(p, f) for p in patterns)]


def _readme_table_paths() -> set[str]:
    section = README.read_text(encoding="utf-8").split("## Which folders to run for a given change")[1]
    rows = [line for line in section.split("\n## ")[0].splitlines() if line.startswith("| `")]
    return {path for row in rows for path in re.findall(r"`([^`]+)`", row.split("|")[1])}


def test_glob_matching_follows_github_rules():
    assert _matches("terminliste/model/**", "terminliste/model/sub/schema.py")
    assert _matches(".github/workflows/fs-tests-*.yml", ".github/workflows/fs-tests-all.yml")
    assert not _matches("scripts/*.py", "scripts/sub/tool.py")
    assert not _matches("terminliste/display.py", "terminliste/displayxpy")


def test_every_source_and_test_file_triggers_a_workflow():
    assert _unmapped(_tracked_files(), _caller_paths()) == []


def test_an_unmapped_file_is_reported():
    files = [*_tracked_files(), "terminliste/brand_new_module.py"]
    assert _unmapped(files, _caller_paths()) == ["terminliste/brand_new_module.py"]


def test_readme_table_lists_the_same_paths_as_the_workflows():
    in_workflows = {
        pattern
        for name, paths in _caller_paths().items()
        for pattern in paths
        # A caller watching its own suites' tests and its own file needs no table row.
        if not re.fullmatch(r"tests/\w+/\*\*", pattern) and pattern != f".github/workflows/{name}"
    }
    assert in_workflows == _readme_table_paths()


@pytest.mark.parametrize("name", sorted(_caller_paths()))
def test_caller_runs_only_existing_suites(name):
    doc = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    suites = doc["jobs"]["test"]["with"]["suites"].split()
    assert all((REPO / "tests" / suite).is_dir() for suite in suites)


def test_full_suite_runs_on_push_to_main_with_cpsat():
    doc = yaml.safe_load((WORKFLOWS / "fs-tests-all.yml").read_text(encoding="utf-8"))
    push = doc.get("on", doc.get(True))["push"]
    assert push == {"branches": ["main"]}
    assert doc["jobs"]["test"]["with"] == {"suites": ".", "with-cpsat": True}
