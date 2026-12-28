#!/usr/bin/env python3
"""Build the season schedule reports into site/ for the GitHub Pages deploy.

    python scripts/publish_web.py [--season S] [--keep-from URL] [--solver local] [--iterations N]

Runs the same solve-and-render path as `cli.py generate` for one season (the newest
unless `--season` names another) and writes it to site/<season>/index.html, with its
JSON beside it, plus a landing page at site/index.html linking every season in site/.

A Pages deploy replaces the whole site, so `--keep-from` carries every other season
over from the live one, rebuilding only those it does not have yet (#183).

Generation happens in a temporary directory and files move into site/ only on
success, so a failed run (including --require-feasible) leaves site/ as it was.
site/ is gitignored; the publish-pages workflow uploads it as the Pages artifact.
"""

from __future__ import annotations

import argparse
import html
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = PROJECT_ROOT / "site"

sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.model.loader import load_world  # noqa: E402
from terminliste.solvers.multi import parse_solver_names, parse_top_n  # noqa: E402


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


# A season missing from the live site is rebuilt reproducibly, whatever this run asked for.
REBUILD_ITERATIONS = 150_000
FETCH_ATTEMPTS = 3


def _build(
    season: str,
    out: Path,
    solvers: list[str],
    args,
    iterations: int | None,
    top_n: str | None = None,
) -> None:
    """Generate one season's page and JSON into `out`."""
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            "cli.py",
            "generate",
            "--season",
            season,
            *(arg for name in solvers for arg in ("--solver", name)),
            *(("--top-n", top_n) if top_n else ()),
            "--seed",
            str(args.seed),
            *(
                ("--iterations", str(iterations))
                if iterations is not None
                else ("--time-budget", str(args.time_budget))
            ),
            "--scenarios",
            str(args.scenarios),
            "--require-feasible",
            *(() if args.no_baseline else ("--with-baseline",)),
            "--out",
            str(out),
        ],
        cwd=PROJECT_ROOT,
        check=True,
    )
    (out / f"{season}.html").replace(out / "index.html")


def _download(url: str) -> bytes | None:
    """The body at `url`, None if there is nothing there. Any other failure raises:
    taking an outage for a missing page would replace what was deployed."""
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if attempt == FETCH_ATTEMPTS:
                raise
        except OSError:
            if attempt == FETCH_ATTEMPTS:
                raise
        time.sleep(5 * attempt)
    raise AssertionError("unreachable")


def _keep(base_url: str, season: str, out: Path) -> bool:
    """Copy a season's deployed files into `out`; False if the live site lacks any."""
    files = {}
    for name in ("index.html", f"{season}.json"):
        # The query gets past the CDN's cache of the previous deployment.
        body = _download(f"{base_url.rstrip('/')}/{season}/{name}?t={time.time_ns()}")
        if body is None:
            return False
        files[name] = body
    out.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (out / name).write_bytes(body)
    return True


def _landing_page(seasons: list[str]) -> str:
    links = "\n".join(
        f'  <li><a href="{html.escape(s)}/">{html.escape(s)} season</a> '
        f'(<a href="{html.escape(s)}/{html.escape(s)}.json">JSON</a>)</li>'
        for s in seasons
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Terminliste: proposed fixture lists</title>
<style>body {{ font: 1.1rem/1.6 system-ui, sans-serif; max-width: 40rem; margin: 2rem auto; padding: 0 1rem; }}</style>
</head>
<body>
<main>
<h1>Proposed fixture lists</h1>
<ul>
{links}
</ul>
</main>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--season", help="season id from data/seasons/ (default the newest)")
    parser.add_argument(
        "--keep-from",
        metavar="URL",
        help="the live site; other seasons are copied from it, or rebuilt if it lacks them",
    )
    parser.add_argument(
        "--solver",
        action="append",
        help="repeat or comma-separate to compare several, each with the full --time-budget "
        "(default local)",
    )
    parser.add_argument(
        "--top-n",
        metavar="N|SOLVER=N,...",
        help="options shown per solver, as for `cli.py generate` (default: 3 for one solver, "
        "1 each for several)",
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
    parser.add_argument(
        "--no-baseline",
        action="store_true",
        help="leave out the published fixture list, which is otherwise each page's last tab (#228)",
    )
    args = parser.parse_args()
    try:
        solvers = parse_solver_names(args.solver)
        parse_top_n(args.top_n, solvers)  # a bad value fails before any solving
    except ValueError as exc:
        return parser.error(str(exc))
    world = load_world(PROJECT_ROOT / "data")
    season = args.season or world.latest_season_id()
    if season not in world.seasons:
        return parser.error(f"unknown season id: {season!r}")

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SITE_DIR) as tmp:
        built = [season]
        _build(season, Path(tmp) / season, solvers, args, args.iterations, args.top_n)
        # After the build, so a deploy that finished meanwhile is the one copied.
        for other in sorted(set(world.seasons) - {season}) if args.keep_from else []:
            if not _keep(args.keep_from, other, Path(tmp) / other):
                print(f"{other}: not on the live site, building it")
                _build(other, Path(tmp) / other, ["local"], args, REBUILD_ITERATIONS)
            built.append(other)

        for name in built:
            target = SITE_DIR / name
            target.mkdir(exist_ok=True)
            for filename in ("index.html", f"{name}.json"):
                (Path(tmp) / name / filename).replace(target / filename)

    published = sorted((p.parent.name for p in SITE_DIR.glob("*/index.html")), reverse=True)
    (SITE_DIR / "index.html").write_text(_landing_page(published), encoding="utf-8")
    print(f"\nPublished {', '.join(published)} under {SITE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
