#!/usr/bin/env python3
"""The Pages build's entry point: turns environment variables into a publish_web.py run.

publish-pages.yml runs from main's tip but builds the tested commit, so it may name no
publish_web.py flag. This script comes from the built commit, along with the flags (#209).

    ITERATIONS           manual runs only: work per solver (default 150000), 0 to pace by time
    TIME_BUDGET_MINUTES  manual runs only: per solver when ITERATIONS is 0 (default 1)
    SOLVERS              manual runs only: comma-separated (default local)
    TOP_N                manual runs only: options shown per solver, a number or solver=count,...
                         (default 3 for one solver, 1 each for several)
    SEASON               manual runs only: the season to solve (default the newest)
    BASELINE             0 leaves the published fixture list off the pages (default: each
                         season's settings file)
    SITE_URL             the live site, which holds the stored schedules
    RELEASE_URL          the repository's release downloads, which hold them too
    JOB_LIMIT_MINUTES    the job's timeout; time-paced solves must fit under it
    GITHUB_EVENT_NAME    set by Actions; workflow_dispatch solves, anything else renders

A manual run solves its season with these inputs. Anything else renders the stored schedules
and solves only where build/<season>.yml says so (#266).

Unset and empty mean the same, and unknown variables are ignored.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.stored_schedules import DEFAULT_ITERATIONS, check_fits  # noqa: E402


def publish_args(env: Mapping[str, str]) -> list[str]:
    """The publish_web.py arguments for this environment."""
    if not env.get("SITE_URL"):
        # Without it every stored schedule would look missing and be solved over.
        raise ValueError("SITE_URL must be set")
    manual = env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    args = _solve_args(env) if manual else []
    if env.get("BASELINE") == "0":
        args += ["--no-baseline"]
    args += ["--keep-from", env["SITE_URL"]]
    if env.get("RELEASE_URL"):
        args += ["--release-from", env["RELEASE_URL"]]
    if env.get("JOB_LIMIT_MINUTES"):
        args += ["--job-limit", env["JOB_LIMIT_MINUTES"]]
    if manual and env.get("SEASON"):
        args += ["--season", env["SEASON"]]
    return args


def _solve_args(env: Mapping[str, str]) -> list[str]:
    """The flags of an explicit solve, from a manual run's inputs."""
    iterations = env.get("ITERATIONS") or str(DEFAULT_ITERATIONS)
    minutes = float(env.get("TIME_BUDGET_MINUTES") or 1) or 1.0
    if minutes < 0:
        raise ValueError("TIME_BUDGET_MINUTES must be > 0")
    solvers = env.get("SOLVERS") or "local"
    if iterations == "0":
        # Each solver gets the whole budget in turn; install and report need time on top.
        count = len({name.strip() for name in solvers.split(",") if name.strip()})
        limit = float(env.get("JOB_LIMIT_MINUTES") or 0)
        check_fits(count * minutes, limit, f"{count} solver(s) x {minutes:g} min each")
        pacing = ["--time-budget", str(minutes * 60)]
    else:
        pacing = ["--iterations", iterations]
    args = [*pacing, "--solver", solvers, "--solve"]
    if env.get("TOP_N"):
        args += ["--top-n", env["TOP_N"]]
    return args


def main() -> int:
    try:
        args = publish_args(os.environ)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"publish_web.py {' '.join(args)}", flush=True)
    script = str(PROJECT_ROOT / "scripts" / "publish_web.py")
    return subprocess.run([sys.executable, script, *args], cwd=PROJECT_ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
