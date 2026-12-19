#!/usr/bin/env python3
"""Build the season schedule report into site/ for the GitHub Pages deploy.

    python scripts/publish_web.py [--season 2026] [--solver local] [--solver cpsat] [--iterations N]

Runs the same solve-and-render path as `cli.py generate`, then renames the
resulting self-contained HTML report to site/index.html. Generation happens in a
temporary directory and files move into site/ only on success, so a failed run
(including --require-feasible) leaves site/ as it was. site/ is gitignored;
the publish-pages workflow uploads it as the Pages artifact.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = PROJECT_ROOT / "site"

sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.solvers.multi import parse_solver_names  # noqa: E402


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--season", default="2026")
    parser.add_argument(
        "--solver",
        action="append",
        help="repeat or comma-separate to compare several, each with the full --time-budget "
        "(default local)",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--time-budget", type=float, default=60.0, help="seconds per solver")
    parser.add_argument(
        "--iterations",
        type=_positive_int,
        default=None,
        metavar="N",
        help="fixed work per solver instead of pacing to --time-budget, so the same --seed gives the "
        "same page on any runner (the time budget is then ignored)",
    )
    parser.add_argument(
        "--scenarios", type=int, default=200, help="cup/UEFA outcomes for the robustness section"
    )
    args = parser.parse_args()
    try:
        solvers = parse_solver_names(args.solver)
    except ValueError as exc:
        return parser.error(str(exc))

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SITE_DIR) as tmp:
        subprocess.run(
            [
                sys.executable,
                "cli.py",
                "generate",
                "--season",
                args.season,
                *(arg for name in solvers for arg in ("--solver", name)),
                "--seed",
                str(args.seed),
                *(
                    ("--iterations", str(args.iterations))
                    if args.iterations is not None
                    else ("--time-budget", str(args.time_budget))
                ),
                "--scenarios",
                str(args.scenarios),
                "--require-feasible",
                "--out",
                tmp,
            ],
            cwd=PROJECT_ROOT,
            check=True,
        )

        index_html = SITE_DIR / "index.html"
        json_name = f"{args.season}.json"
        (Path(tmp) / f"{args.season}.html").replace(index_html)
        (Path(tmp) / json_name).replace(SITE_DIR / json_name)
    print(f"\nPublished {index_html} (kept {SITE_DIR / json_name} alongside it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
