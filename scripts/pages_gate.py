"""Decide whether the Pages workflow may build and deploy a commit.

Reads its inputs from the environment (set by publish-pages.yml) and writes
`build` and `deploy` ("true"/"false") to $GITHUB_OUTPUT. `gh` talks to the REST API.

    workflow_run  tests passed for this push to main (checked by the workflow's `if`);
                  deploy unless everything since the live deployment is prose, or the commit is older than it.
    manual        build any ref; deploy only main at a SHA whose push test run succeeded.
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys

# Same globs as the issue's paths-ignore; `**.md` also matches nested files.
IGNORED = ("*.md", "docs/*")


def only_ignored(paths: list[str]) -> bool:
    """True when every changed path is prose (an empty change list is not)."""
    return bool(paths) and all(any(fnmatch.fnmatchcase(p, g) for g in IGNORED) for p in paths)


def decide(
    event: str,
    *,
    changed: list[str] | None,
    ref_is_main: bool,
    tests_passed: bool,
    live_relation: str | None,
) -> tuple[bool, bool, str]:
    """Return (build, deploy, reason). live_relation is the compare status of the live
    deployment's SHA against this one ("ahead"/"identical" mean this is not older), or None.
    changed lists the files between the live deployment and this commit, or is None when that
    is unknown (nothing live yet, or a diff too large to list), which always builds."""
    behind = live_relation in ("behind", "diverged")
    if event == "workflow_run":
        if changed is not None and only_ignored(changed):
            return False, False, "only docs/markdown changed; the live site is still current"
        if behind:
            return False, False, "a newer commit is already live"
        return True, True, "tests passed on main"
    if not ref_is_main:
        return True, False, "not main: building only, never deploying"
    if not tests_passed:
        return True, False, "no successful push test run for this commit: building only"
    if behind:
        return True, False, "a newer commit is already live: building only"
    return True, True, "manual run on a tested main commit"


def _gh(*args: str) -> object:
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def _live_sha(repo: str) -> str | None:
    deployments = _gh(f"repos/{repo}/deployments?environment=github-pages&per_page=1")
    return deployments[0]["sha"] if deployments else None


def _compare(repo: str, live: str | None, sha: str) -> tuple[str | None, list[str] | None]:
    """Status of live...sha and the files that differ (None when unknown or truncated)."""
    if live is None:
        return None, None
    cmp = _gh(f"repos/{repo}/compare/{live}...{sha}?per_page=100")
    files = cmp.get("files", [])
    # The API lists at most 300 files; a rename counts under both its names.
    if len(files) >= 300 or cmp.get("total_commits", 0) > 250:
        return cmp["status"], None
    names = [f["filename"] for f in files] + [
        f["previous_filename"] for f in files if "previous_filename" in f
    ]
    return cmp["status"], names


def _tests_passed(repo: str, sha: str) -> bool:
    runs = _gh(
        f"repos/{repo}/actions/workflows/tests.yml/runs?head_sha={sha}&event=push&status=success&per_page=1"
    )
    return bool(runs["workflow_runs"])


def main() -> int:
    env = os.environ
    repo, sha, event = env["REPO"], env["SHA"], env["EVENT"]
    relation, changed = _compare(repo, _live_sha(repo), sha)
    build, deploy, reason = decide(
        event,
        changed=changed,
        ref_is_main=env["REF"] == "refs/heads/main",
        tests_passed=_tests_passed(repo, sha) if event != "workflow_run" else True,
        live_relation=relation,
    )
    print(f"build={build} deploy={deploy}: {reason}")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"build={str(build).lower()}\ndeploy={str(deploy).lower()}\n")
    with open(env.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as out:
        out.write(f"Pages: build={build}, deploy={deploy} ({reason})\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
