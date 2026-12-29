#!/usr/bin/env python3
"""Build the season schedule reports into site/ for the GitHub Pages deploy.

    python scripts/publish_web.py [--keep-from URL] [--release-from URL] [--solve] [--season S] ...

With `--keep-from` (the live site) and/or `--release-from` (the release downloads), every
season is drawn again from its stored schedule with this checkout's code and data; nothing is
solved unless the rules, solvers or data changed, `build/<season>.yml` changed, no schedule is
stored, or `--solve` asks for the chosen season to be solved with the flags given (#266). See scripts/stored_schedules.py.

Without either, one season (the newest unless `--season`) is solved with the flags given.

Each season is written to site/<season>/index.html with its JSON beside it, plus a landing
page at site/index.html. A Pages deploy replaces the whole site, so all seasons are built (#183).

Generation happens in a temporary directory and files move into site/ only on
success, so a failed run (including a stored schedule that cannot be read) leaves site/ as
it was. site/ is gitignored; the publish-pages workflow uploads it as the Pages artifact.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = PROJECT_ROOT / "site"

sys.path.insert(0, str(PROJECT_ROOT))

from scripts import stored_schedules  # noqa: E402
from terminliste.model.loader import load_world  # noqa: E402
from terminliste.report.landing import render_landing  # noqa: E402
from terminliste.solvers.multi import parse_solver_names, parse_top_n  # noqa: E402
from terminliste.stored import StoredScheduleError, read_stored  # noqa: E402


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


SOLVE_REASONS = {
    "new": "no stored schedule",
    "settings": "its settings changed",
    "changed": "the rules or data changed",
    "manual": "asked for by hand",
}


def _cli(*args: str) -> None:
    subprocess.run([sys.executable, "cli.py", *args], cwd=PROJECT_ROOT, check=True)


def _build(season: str, out: Path, solvers: list[str], args) -> None:
    """Solve one season with the flags given and write its page and JSON into `out`."""
    out.mkdir(parents=True, exist_ok=True)
    _cli(
        "generate",
        "--season",
        season,
        *(arg for name in solvers for arg in ("--solver", name)),
        *(("--top-n", args.top_n) if args.top_n else ()),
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
        *(() if args.no_baseline else ("--with-baseline",)),
        "--out",
        str(out),
    )
    (out / f"{season}.html").replace(out / "index.html")


def _solve(season: str, settings: dict, record: dict, work: Path, args) -> Path:
    """Solve with `settings` and return the JSON, which records them and `record`."""
    work.mkdir(parents=True)
    iterations = settings["iterations"]
    _cli(
        "generate",
        "--season",
        season,
        "--solver",
        ",".join(settings["solvers"]),
        "--top-n",
        ",".join(f"{name}={count}" for name, count in settings["top_n"].items()),
        "--seed",
        str(settings["seed"]),
        *(
            ("--iterations", str(iterations))
            if iterations is not None
            else ("--time-budget", str(settings["time_budget_minutes"] * 60))
        ),
        "--scenarios",
        str(args.scenarios),
        "--require-feasible",
        "--out",
        str(work),
    )
    path = work / f"{season}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    # A solver that is missing or crashed must not cost the stored schedule its option.
    missing = set(settings["solvers"]) - {o.get("solver") for o in data["options"]}
    if missing:
        raise RuntimeError(f"{season}: no schedule from {', '.join(sorted(missing))}")
    data["solve"] = {**data["solve"], "settings": settings, **record}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    # Outside the temporary folder: the workflow stores it even if the build then fails.
    kept = SITE_DIR.parent / "solved"
    kept.mkdir(exist_ok=True)
    (kept / path.name).write_bytes(path.read_bytes())
    return path


def _render(season: str, stored: Path, baseline: bool, out: Path, args) -> None:
    """Draw the schedule in `stored` into `out`, its fixtures untouched."""
    out.mkdir(parents=True, exist_ok=True)
    _cli(
        "render",
        str(stored),
        "--season",
        season,
        "--scenarios",
        str(args.scenarios),
        *(("--with-baseline",) if baseline else ()),
        "--out",
        str(out),
    )
    before, after = (
        stored_schedules.fixture_lists(json.loads(p.read_text(encoding="utf-8")))
        for p in (stored, out / f"{season}.json")
    )
    if before != after:
        raise RuntimeError(f"{season}: rendering changed the stored fixture lists")
    (out / f"{season}.html").replace(out / "index.html")


def _from_stored(world, target: str, args, tmp: Path) -> list[str]:
    """Build every season from what is stored, solving only what was asked for."""
    fetch = stored_schedules.fetch_stored
    files = {s: stored_schedules.load_settings(s) for s in world.seasons}
    current = {s: stored_schedules.fingerprint(world, s) for s in world.seasons}
    solves: dict[str, tuple[dict, str]] = {}
    for season in sorted(world.seasons):
        file = files[season]
        if args.solve and season == target:
            settings = stored_schedules.make_settings(
                args.solver or "local",
                iterations=args.iterations,
                time_budget_minutes=None if args.iterations else args.time_budget / 60,
                top_n=args.top_n,
                seed=args.seed,
            )
            solves[season] = (settings, "manual")
            print(f"{season}: solving, as asked", flush=True)
            continue
        stored = fetch(season, args.keep_from, args.release_from)
        reason = stored_schedules.solve_reason(stored, file, current[season])
        if reason:
            used = stored and (stored.data.get("solve") or {}).get("settings")
            settings = file.settings if file else used or stored_schedules.DEFAULT_SETTINGS
            solves[season] = (settings, reason)
            print(f"{season}: solving ({SOLVE_REASONS[reason]})", flush=True)
        else:
            # Read now, so a stored schedule that cannot be read fails before any solving.
            path = _save(stored, season, tmp / "check")
            read_stored(path, world.for_season(season), world.season(season))
            print(f"{season}: rendering the schedule from {stored.source}", flush=True)
    stored_schedules.check_fits(
        sum(stored_schedules.solving_minutes(settings) for settings, _ in solves.values()),
        args.job_limit,
        f"solving {', '.join(solves)}",
    )

    solved = {}
    for season, (settings, reason) in solves.items():
        file = files[season]
        record = {
            "file_settings": file.settings if file else None,
            "fingerprint": current[season],
            "reason": reason,
        }
        solved[season] = _solve(season, settings, record, tmp / "solve" / season, args)
    for season in world.seasons:
        file = files[season]
        if season in solved:
            path = solved[season]
        else:
            # Fetched after any solving, so a deploy that finished meanwhile is what is drawn.
            stored = fetch(season, args.keep_from, args.release_from)
            stored_schedules.adopt(stored.data, file, current[season])
            path = _save(stored, season, tmp / "stored")
        baseline = not args.no_baseline and (file is None or file.baseline)
        _render(season, path, baseline, tmp / season, args)
    return list(world.seasons)


def _save(stored, season: str, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{season}.json"
    path.write_text(json.dumps(stored.data, indent=2), encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--season", help="season id from data/seasons/ (default the newest)")
    parser.add_argument(
        "--keep-from",
        metavar="URL",
        help="the live site, whose stored schedules are rendered again",
    )
    parser.add_argument(
        "--release-from",
        metavar="URL",
        help="the repository's release downloads, where schedules are also stored",
    )
    parser.add_argument(
        "--solve",
        action="store_true",
        help="solve the chosen season with these flags instead of rendering its stored schedule",
    )
    parser.add_argument(
        "--job-limit",
        type=float,
        metavar="MINUTES",
        help="fail before solving if the time budgets cannot fit in this",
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
        if args.keep_from or args.release_from:
            try:
                built = _from_stored(world, season, args, Path(tmp))
            except StoredScheduleError as exc:
                print(
                    f"error: cannot read a stored schedule, so nothing is published: {exc}\n"
                    "To replace it with a new solve, run the workflow by hand for that season.",
                    file=sys.stderr,
                )
                return 1
            except (ValueError, RuntimeError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
        else:
            built = [season]
            _build(season, Path(tmp) / season, solvers, args)

        for name in built:
            target = SITE_DIR / name
            target.mkdir(exist_ok=True)
            for filename in ("index.html", f"{name}.json"):
                (Path(tmp) / name / filename).replace(target / filename)

    published = sorted((p.parent.name for p in SITE_DIR.glob("*/index.html")), reverse=True)
    render_landing(world, SITE_DIR, published)
    print(f"\nPublished {', '.join(published)} under {SITE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
