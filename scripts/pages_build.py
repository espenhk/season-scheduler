#!/usr/bin/env python3
"""The Pages build's entry point: turns environment variables into a publish_web.py run.

publish-pages.yml runs from main's tip but builds the tested commit, so it may name no
publish_web.py flag. This script comes from the built commit, along with the flags (#209).

    ITERATIONS           manual runs only: work per solver (default 150000), 0 to pace by time
    TIME_BUDGET_MINUTES  per solver when ITERATIONS is 0 (default 1)
    SOLVERS              comma-separated (default local)
    TOP_N                options shown per solver: a number or solver=count,...
                         (default 3 for one solver, 1 each for several)
    SEASON               season id (default the newest)
    BASELINE             0 leaves the published fixture list off the pages (default shown)
    SITE_URL             the live site, which the other seasons are copied from
    JOB_LIMIT_MINUTES    the job's timeout; a time-paced request must fit under it
    GITHUB_EVENT_NAME    set by Actions; anything but workflow_dispatch gets the fixed count

Unset and empty mean the same, and unknown variables are ignored.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Fixed work gives the same page on any runner; this much reaches feasibility in under a minute (#160).
PUSH_ITERATIONS = "150000"


def publish_args(env: Mapping[str, str]) -> list[str]:
    """The publish_web.py arguments for this environment."""
    manual = env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    iterations = (manual and env.get("ITERATIONS")) or PUSH_ITERATIONS
    minutes = float(env.get("TIME_BUDGET_MINUTES") or 1) or 1.0
    if minutes < 0:
        raise ValueError("TIME_BUDGET_MINUTES must be > 0")
    solvers = env.get("SOLVERS") or "local"
    if iterations == "0":
        _check_fits(minutes, solvers, env.get("JOB_LIMIT_MINUTES"))
        pacing = ["--time-budget", str(minutes * 60)]
    else:
        pacing = ["--iterations", iterations]
    args = [*pacing, "--solver", solvers]
    if env.get("TOP_N"):
        args += ["--top-n", env["TOP_N"]]
    if env.get("BASELINE") == "0":
        args += ["--no-baseline"]
    if env.get("SITE_URL"):
        args += ["--keep-from", env["SITE_URL"]]
    if env.get("SEASON"):
        args += ["--season", env["SEASON"]]
    return args


def _check_fits(minutes: float, solvers: str, limit: str | None) -> None:
    """Reject a time-paced request the job would be killed in the middle of (#236)."""
    if not limit:
        return
    # Each solver gets the whole budget in turn; install and report need time on top.
    count = len({name.strip() for name in solvers.split(",") if name.strip()})
    if count * minutes >= float(limit):
        raise ValueError(
            f"{count} solver(s) x {minutes:g} min each = {count * minutes:g} min of solving, "
            f"which does not fit in the job's {float(limit):g} minute limit; "
            "lower time_budget_minutes or run fewer solvers"
        )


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
