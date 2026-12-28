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
    SITE_URL             the live site, which the other seasons are copied from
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
    pacing = (
        ["--time-budget", str(minutes * 60)] if iterations == "0" else ["--iterations", iterations]
    )
    args = [*pacing, "--solver", env.get("SOLVERS") or "local"]
    if env.get("TOP_N"):
        args += ["--top-n", env["TOP_N"]]
    if env.get("SITE_URL"):
        args += ["--keep-from", env["SITE_URL"]]
    if env.get("SEASON"):
        args += ["--season", env["SEASON"]]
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
