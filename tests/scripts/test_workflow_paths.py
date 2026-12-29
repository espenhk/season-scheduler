"""scripts/select_test_suites.py, tests/README.md's path table, the tree and tests.yml agree.

A changed file that selects no suite merges without a single test having run, so
every tracked source or test file must be claimed by a rule (or be listed as test-free).
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"
README = REPO / "tests" / "README.md"
PUBLISH = REPO / ".github" / "workflows" / "publish-pages.yml"

_spec = importlib.util.spec_from_file_location(
    "select_test_suites", REPO / "scripts" / "select_test_suites.py"
)
sel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sel)

_gate_spec = importlib.util.spec_from_file_location(
    "pages_gate", REPO / "scripts" / "pages_gate.py"
)
gate = importlib.util.module_from_spec(_gate_spec)
_gate_spec.loader.exec_module(gate)


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(doc: dict) -> dict:
    # YAML 1.1 reads the bare key `on` as the boolean True.
    return doc.get("on", doc.get(True))


def _tracked_files() -> list[str]:
    roots = ["terminliste", "tests", "scripts", "cli.py", "conftest.py"]
    try:
        listed = subprocess.run(
            ["git", "ls-files", "--", *roots],
            cwd=REPO,
            check=True,
            capture_output=True,
            text=True,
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


def _unclaimed(files: list[str]) -> list[str]:
    patterns = sel.all_patterns() | set(sel.NO_TESTS)
    return [f for f in files if not any(sel.matches(p, f) for p in patterns)]


def _readme_table_paths() -> set[str]:
    section = README.read_text(encoding="utf-8").split(
        "## Which folders to run for a given change"
    )[1]
    rows = [line for line in section.split("\n## ")[0].splitlines() if line.startswith("| `")]
    return {path for row in rows for path in re.findall(r"`([^`]+)`", row.split("|")[1])}


def test_glob_matching_follows_github_rules():
    assert sel.matches("terminliste/model/**", "terminliste/model/sub/schema.py")
    assert sel.matches(".github/workflows/tests.yml", ".github/workflows/tests.yml")
    assert not sel.matches("scripts/*.py", "scripts/sub/tool.py")
    assert not sel.matches("terminliste/display.py", "terminliste/displayxpy")


def test_every_source_and_test_file_is_claimed_by_a_rule():
    assert _unclaimed(_tracked_files()) == []


def test_an_unclaimed_file_is_reported():
    files = [*_tracked_files(), "terminliste/brand_new_module.py"]
    assert _unclaimed(files) == ["terminliste/brand_new_module.py"]


def test_readme_table_lists_the_same_paths_as_the_rules():
    in_rules = {p for p in sel.all_patterns() if not re.fullmatch(r"tests/\w+/\*\*", p)}
    assert in_rules == _readme_table_paths()


def test_rules_run_only_existing_suites():
    suites = {s for _, group in sel.RULES for s in group} - {sel.ALL}
    assert all((REPO / "tests" / suite).is_dir() for suite in suites)


def test_a_suite_asked_for_by_several_rules_runs_once():
    # scoring/** and solvers/local_search.py both ask for solvers, report and integration.
    chosen = sel.select(
        ["terminliste/scoring/soft.py", "terminliste/solvers/local_search.py", "cli.py"]
    )
    assert chosen == sorted(set(chosen))
    assert chosen == ["integration", "report", "scoring", "scripts", "solvers"]


def test_global_paths_collapse_to_the_whole_tree():
    assert sel.select(["data/clubs.yaml", "terminliste/report/render.py"]) == ["."]
    assert sel.matrix(["."])["include"] == [{"suite": ".", "cpsat": True, "python": "3.13"}]


def test_unclaimed_paths_run_everything_and_prose_runs_nothing():
    assert sel.select(["brand_new_top_level.py"]) == ["."]
    assert sel.select(["README.md", "docs/solver-research.md"]) == []
    assert sel.select([".github/workflows/publish-pages.yml"]) == ["scripts"]
    assert sel.matrix([]) == {"include": []}


def test_only_the_solver_and_integration_suites_get_cpsat():
    got = {
        e["suite"]: e["cpsat"]
        for e in sel.matrix(["report", "solvers", "integration", "scripts"])["include"]
    }
    assert got == {"report": False, "solvers": True, "integration": True, "scripts": False}


def test_main_prints_a_matrix(capsys):
    assert sel.main(["terminliste/report/x.py"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "include": [{"suite": "report", "cpsat": False, "python": "3.13"}]
    }


def test_the_full_suite_runs_on_push_to_main():
    assert _triggers(_workflow())["push"] == {"branches": ["main"]}
    step = next(s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "select")
    assert "select_test_suites.py --all" in step["run"]


def test_pull_requests_are_not_path_filtered():
    # A path filter would make the workflow, and so `tests-ok`, skip on some PRs.
    assert "paths" not in _triggers(_workflow())["pull_request"]


def test_tests_ok_always_runs_after_every_other_job():
    jobs = _workflow()["jobs"]
    assert jobs["tests-ok"]["name"] == "tests-ok"
    assert jobs["tests-ok"]["if"] == "always()"
    assert set(jobs["tests-ok"]["needs"]) == set(jobs) - {"tests-ok"}


def test_each_selected_suite_runs_through_the_reusable_workflow():
    job = _workflow()["jobs"]["test"]
    assert job["uses"] == "./.github/workflows/tests-reusable.yml"
    assert job["with"] == {
        "suites": "${{ matrix.suite }}",
        "with-cpsat": "${{ matrix.cpsat }}",
        "python-version": "${{ matrix.python }}",
    }


def test_every_external_action_is_pinned_to_a_commit_sha():
    # A floating tag can be moved to different code; Dependabot bumps the SHA and its comment.
    unpinned = []
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:-\s+)?uses:\s*(\S+)(.*)", line)
            if not m or m.group(1).startswith("./"):
                continue
            if not re.search(r"@[0-9a-f]{40}$", m.group(1)) or not m.group(2).strip().startswith(
                "# v"
            ):
                unpinned.append(f"{path.name}: {line.strip()}")
    assert unpinned == []


def test_dependabot_watches_actions_and_python_weekly():
    cfg = yaml.safe_load((REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    updates = {u["package-ecosystem"]: u for u in cfg["updates"]}
    assert set(updates) == {"github-actions", "pip"}
    assert all(u["schedule"]["interval"] == "weekly" and u["groups"] for u in updates.values())


def test_codeql_scans_main_on_push_and_weekly():
    triggers = _triggers(
        yaml.safe_load((REPO / ".github" / "workflows" / "codeql.yml").read_text(encoding="utf-8"))
    )
    assert triggers["push"] == {"branches": ["main"]}
    assert len(triggers["schedule"]) == 1


def _publish() -> dict:
    return yaml.safe_load(PUBLISH.read_text(encoding="utf-8"))


def test_pages_is_built_only_after_the_tests_workflow_completes_on_main():
    triggers = _triggers(_publish())
    assert "push" not in triggers
    assert triggers["workflow_run"] == {
        "workflows": [_workflow()["name"]],
        "types": ["completed"],
        "branches": ["main"],
    }
    assert "inputs" in triggers["workflow_dispatch"]


def test_the_gate_demands_a_green_push_run_on_main_of_this_repo():
    cond = " ".join(_publish()["jobs"]["gate"]["if"].split())
    for needed in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_branch == 'main'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert needed in cond


def test_pages_builds_the_commit_the_tests_ran_on_and_deploys_only_what_the_gate_allows():
    doc = _publish()
    assert "github.event.workflow_run.head_sha" in doc["env"]["SHA"]
    checkout = doc["jobs"]["build"]["steps"][0]
    assert checkout["with"]["ref"] == "${{ env.SHA }}"
    assert doc["jobs"]["build"]["needs"] == "gate"
    assert doc["jobs"]["deploy"]["needs"] == ["gate", "build"]
    assert "needs.gate.outputs.deploy == 'true'" in doc["jobs"]["deploy"]["if"]
    assert "github.ref == 'refs/heads/main'" in doc["jobs"]["deploy"]["if"]


def test_pages_keeps_the_other_seasons_and_takes_a_season_by_hand():
    doc = _publish()
    assert "season" in _triggers(doc)["workflow_dispatch"]["inputs"]
    (step,) = [s for s in doc["jobs"]["build"]["steps"] if "pages_build.py" in s.get("run", "")]
    assert step["env"]["SEASON"] == "${{ inputs.season }}"
    assert step["env"]["SITE_URL"].startswith("https://")


# A repo script run by path or as a module.
_REPO_SCRIPT = re.compile(r"\bscripts[/.]|\bcli\.py|-m\s+cli\b")


@pytest.mark.parametrize(
    "command",
    [
        "python3 scripts/pages_gate.py --x",
        "python -m scripts.publish_web --season 2026",
        "python cli.py generate",
        "poetry run python -m cli generate",
    ],
)
def test_every_way_of_running_a_repo_script_is_noticed(command):
    assert _REPO_SCRIPT.search(command)


def test_pages_calls_repo_scripts_without_flags_or_inline_logic():
    # The workflow is main's and the scripts are the tested commit's, so any flag or logic here can
    # outrun them (#209).
    runs = [
        [line.strip() for line in step["run"].splitlines() if not line.strip().startswith("#")]
        for job in _publish()["jobs"].values()
        for step in job["steps"]
        if _REPO_SCRIPT.search(step.get("run", ""))
    ]
    assert runs == [
        ["python3 scripts/pages_gate.py"],
        [
            "if [ -f scripts/pages_build.py ]; then",
            "poetry run python scripts/pages_build.py",
            "else",
            'echo "::error::no scripts/pages_build.py at $SHA: not building it"',
            "exit 1",
            "fi",
        ],
        ["python3 scripts/store_schedules.py site solved"],
    ]


def test_pages_build_may_run_three_hours_and_tells_the_script_the_same_limit():
    # A push whose settings file changed solves as long as a manual run does (#266).
    build = _publish()["jobs"]["build"]
    assert build["timeout-minutes"] == 180
    (step,) = [s for s in build["steps"] if "pages_build.py" in s.get("run", "")]
    assert step["env"]["JOB_LIMIT_MINUTES"] == 180
    assert step["env"]["RELEASE_URL"].endswith("/releases/download")


def test_releases_are_written_by_the_build_job_and_only_on_a_deploying_run():
    doc = _publish()
    writers = [
        n for n, j in doc["jobs"].items() if j.get("permissions", {}).get("contents") == "write"
    ]
    assert writers == ["build"]
    steps = doc["jobs"]["build"]["steps"]
    assert steps[0]["with"]["persist-credentials"] is False
    # In the job that holds the build queue, so the next build cannot miss a fresh solve.
    (store,) = [s for s in steps if "store_schedules.py" in s.get("run", "")]
    assert store == steps[-1]
    assert store["if"].startswith("always() && ")
    assert "needs.gate.outputs.deploy == 'true'" in store["if"]
    assert "github.ref == 'refs/heads/main'" in store["if"]
    assert store["continue-on-error"] is True
    assert [s for s in steps if "GH_TOKEN" in s.get("env", {})] == [store]


def _solve_check() -> dict:
    path = REPO / ".github" / "workflows" / "solve-check.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_the_solve_check_runs_on_changes_to_what_is_solved_and_deploys_nothing():
    doc = _solve_check()
    paths = _triggers(doc)["pull_request"]["paths"]
    for area in ("solvers", "scoring", "rounds", "model"):
        assert f"terminliste/{area}/**" in paths
    assert "data/**" in paths
    assert not any(p.startswith("terminliste/report") for p in paths)
    assert "workflow_dispatch" in _triggers(doc)
    assert doc["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in doc["jobs"].values())
    text = (REPO / ".github" / "workflows" / "solve-check.yml").read_text(encoding="utf-8")
    assert "deploy-pages" not in text and "upload-pages-artifact" not in text


def test_pages_write_permissions_are_on_the_deploy_job_only():
    doc = _publish()
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}
    for name in ("gate", "build"):
        assert not {"pages", "id-token"} & set(doc["jobs"][name].get("permissions", {}))


def test_pages_queues_are_on_build_and_deploy_only_and_never_cancel_a_running_job():
    # A workflow-level group would let a run whose gate skips everything replace an older pending
    # run that still has code to build.
    doc = _publish()
    assert "concurrency" not in doc
    assert "concurrency" not in doc["jobs"]["gate"]
    assert doc["jobs"]["build"]["concurrency"] == {
        "group": "pages-build-${{ github.event_name }}",
        "cancel-in-progress": False,
    }
    assert doc["jobs"]["deploy"]["concurrency"] == {
        "group": "pages-deploy",
        "cancel-in-progress": False,
    }


def test_gate_skips_prose_only_pushes_and_only_those():
    assert gate.only_ignored(
        ["README.md", "docs/solver-research.md", "docs/grids/x.yml", "a/b/NOTES.md"]
    )
    assert not gate.only_ignored(["README.md", "terminliste/report/render.py"])
    assert not gate.only_ignored([])


def _run(event, **kw):
    args = {
        "changed": ["terminliste/x.py"],
        "ref_is_main": True,
        "tests_passed": True,
        "live_relation": "ahead",
    }
    return gate.decide(event, **{**args, **kw})[:2]


def test_gate_builds_when_the_diff_since_live_is_unknown():
    assert _run("workflow_run", changed=None, live_relation=None) == (True, True)
    assert _run("workflow_run", changed=None) == (True, True)
    # An earlier undeployed code commit makes a docs-only head build: the diff is live..head.
    assert _run("workflow_run", changed=["terminliste/x.py", "README.md"]) == (True, True)


def test_gate_decisions_for_a_push_that_passed_its_tests():
    assert _run("workflow_run") == (True, True)
    assert _run("workflow_run", live_relation=None) == (True, True)
    assert _run("workflow_run", changed=["README.md"]) == (False, False)
    assert _run("workflow_run", live_relation="behind") == (False, False)


def test_gate_decisions_for_a_manual_run():
    assert _run("workflow_dispatch") == (True, True)
    assert _run("workflow_dispatch", live_relation="identical") == (True, True)
    assert _run("workflow_dispatch", tests_passed=False) == (True, False)
    assert _run("workflow_dispatch", ref_is_main=False) == (True, False)
    assert _run("workflow_dispatch", live_relation="behind") == (True, False)
