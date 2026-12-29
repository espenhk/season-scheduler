#!/usr/bin/env python3
"""Solve and check, publishing nothing: every solver returns a schedule with no broken hard
rule, for every season checked (#266).

    python scripts/solve_check.py [--season S] [--solver local] [--iterations N]

Options not given come from SEASON, SOLVERS, ITERATIONS and TIME_BUDGET_MINUTES, as
solve-check.yml sets them; empty means the default: every season, `local`, 150000 iterations.
ITERATIONS 0 paces each solver to TIME_BUDGET_MINUTES instead.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.model.loader import load_world  # noqa: E402
from terminliste.solvers.multi import parse_solver_names  # noqa: E402

ITERATIONS = 150_000


def problems(data: dict | None, solvers: list[str]) -> list[str]:
    """What is wrong with one season's solve: `data` is `generate`'s JSON, None if it
    wrote none."""
    if data is None:
        return ["the solve wrote no result"]
    found = []
    for name in solvers:
        options = [o for o in data["options"] if o.get("solver") == name]
        if not options:
            found.append(f"{name}: returned no schedule")
            continue
        broken = min(o["hard_violations"] for o in options)
        if broken:
            found.append(f"{name}: its best schedule breaks {broken} hard rule(s)")
    return found


def generate(season: str, solvers: list[str], pacing: list[str], out: Path) -> dict | None:
    """Solve with `cli.py generate` and return its JSON."""
    done = subprocess.run(
        [
            sys.executable,
            "cli.py",
            "generate",
            "--season",
            season,
            "--solver",
            ",".join(solvers),
            "--top-n",
            "1",
            *pacing,
            "--out",
            str(out),
        ],  # fmt: skip
        cwd=PROJECT_ROOT,
    )
    path = out / f"{season}.json"
    if done.returncode or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def check(seasons: list[str], solvers: list[str], pacing: list[str], solve=generate) -> bool:
    ok = True
    for season in seasons:
        with tempfile.TemporaryDirectory() as tmp:
            found = problems(solve(season, solvers, pacing, Path(tmp)), solvers)
        for problem in found:
            print(f"FAIL {season}: {problem}", file=sys.stderr, flush=True)
        if not found:
            print(f"OK {season}: every solver found a schedule with no broken hard rule")
        ok &= not found
    return ok


def arguments(argv: list[str], env: Mapping[str, str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--season", default=env.get("SEASON") or None)
    parser.add_argument("--solver", default=env.get("SOLVERS") or "local")
    parser.add_argument("--iterations", type=int, default=int(env.get("ITERATIONS") or ITERATIONS))
    parser.add_argument(
        "--time-budget-minutes",
        type=float,
        default=float(env.get("TIME_BUDGET_MINUTES") or 1),
        help="per solver, when --iterations is 0",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = arguments(sys.argv[1:] if argv is None else argv, os.environ)
    world = load_world(PROJECT_ROOT / "data")
    seasons = [args.season] if args.season else sorted(world.seasons)
    pacing = (
        ["--iterations", str(args.iterations)]
        if args.iterations
        else ["--time-budget", str(args.time_budget_minutes * 60)]
    )
    return 0 if check(seasons, parse_solver_names([args.solver]), pacing) else 1


if __name__ == "__main__":
    raise SystemExit(main())
