"""The lint/format/type-check setup in pyproject.toml and pr-checks.yml stays consistent."""

from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
CHECKS = yaml.safe_load((REPO / ".github" / "workflows" / "pr-checks.yml").read_text("utf-8"))
RUFF_ACTION = "astral-sh/ruff-action@"


def _dev_pins() -> dict[str, str]:
    return PYPROJECT["tool"]["poetry"]["group"]["dev"]["dependencies"]


def _ruff_steps() -> list[dict]:
    steps = CHECKS["jobs"]["lint"]["steps"]
    return [s for s in steps if s.get("uses", "").startswith(RUFF_ACTION)]


def test_dev_group_pins_ruff_and_mypy_exactly():
    pins = _dev_pins()
    for tool in ("ruff", "mypy"):
        assert pins[tool].startswith("=="), f"{tool} must be an exact pin, got {pins[tool]!r}"


def test_ruff_action_reads_the_version_from_pyproject():
    steps = _ruff_steps()
    assert steps, "lint job has no ruff-action step"
    for step in steps:
        assert step["with"].get("version-file") == "pyproject.toml"
        # An explicit `version` would take precedence and drift from the pin.
        assert "version" not in step["with"]


def test_lint_job_checks_lint_and_format():
    args = [s["with"]["args"] for s in _ruff_steps()]
    assert any(a.startswith("check") for a in args)
    assert any(a.startswith("format") and "--check" in a for a in args)


def test_lint_job_asserts_the_installed_ruff_matches_the_pin():
    runs = "\n".join(s.get("run", "") for s in CHECKS["jobs"]["lint"]["steps"])
    assert "ruff --version" in runs and "pyproject.toml" in runs


def test_mypy_job_runs_mypy_and_is_not_part_of_tests_ok():
    job = CHECKS["jobs"]["mypy"]
    assert any(s.get("run") == "poetry run mypy" for s in job["steps"])
    tests = yaml.safe_load((REPO / ".github" / "workflows" / "tests.yml").read_text("utf-8"))
    assert "mypy" not in str(tests["jobs"]["tests-ok"].get("needs", []))


def test_mypy_is_scoped_to_model_and_scoring_with_the_pydantic_plugin():
    cfg = PYPROJECT["tool"]["mypy"]
    assert cfg["plugins"] == ["pydantic.mypy"]
    assert cfg["files"] == ["terminliste/model", "terminliste/scoring"]
    assert not cfg.get("strict")


def test_mypy_baseline_is_per_module_and_per_error_code():
    for override in PYPROJECT["tool"]["mypy"]["overrides"]:
        assert not override.get("ignore_errors"), "baseline by error code, not whole modules"
        modules = override["module"]
        assert isinstance(modules, str) and "*" not in modules
        assert override["disable_error_code"]


def test_blame_ignore_file_lists_full_shas():
    lines = (REPO / ".git-blame-ignore-revs").read_text(encoding="utf-8").splitlines()
    shas = [ln for ln in lines if ln and not ln.startswith("#")]
    assert shas and all(len(s) == 40 and set(s) <= set("0123456789abcdef") for s in shas)
