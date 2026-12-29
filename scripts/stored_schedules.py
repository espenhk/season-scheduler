"""Where a season's published schedule is stored, and when it is solved again (#266).

The live site and, per season, the release `schedules-<season>` hold each schedule's JSON.
`build/<season>.yml` says how to solve it. Publishing renders the stored schedule; it solves
only when there is none anywhere, the file's settings differ from those last seen, or the
fingerprint of the rules, solvers and data it was solved with no longer matches.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.model.loader import World  # noqa: E402
from terminliste.solvers.multi import parse_solver_names, parse_top_n  # noqa: E402
from terminliste.stored import StoredScheduleError  # noqa: E402

SETTINGS_DIR = PROJECT_ROOT / "build"
DEFAULT_ITERATIONS = 150_000
DEFAULT_SEED = 42
FETCH_ATTEMPTS = 3
# A schedule written before its JSON recorded the commit has it in the page's header.
_PAGE_COMMIT = re.compile(r"generated [^<]*from <code>([0-9a-f]{7,40})</code>")


def make_settings(
    solvers: str | list[str],
    *,
    iterations: int | None = None,
    time_budget_minutes: float | None = None,
    top_n: int | str | None = None,
    seed: int = DEFAULT_SEED,
    run: int | None = None,
) -> dict:
    """Settings in the one form they are stored and compared in."""
    names = parse_solver_names([solvers] if isinstance(solvers, str) else solvers)
    if (iterations is None) == (time_budget_minutes is None):
        raise ValueError("give exactly one of iterations and time_budget_minutes")
    amount = iterations if iterations is not None else time_budget_minutes
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise ValueError("iterations and time_budget_minutes must be positive numbers")
    return {
        "run": run,
        "solvers": names,
        "iterations": iterations,
        "time_budget_minutes": None if time_budget_minutes is None else float(time_budget_minutes),
        "top_n": parse_top_n(None if top_n is None else str(top_n), names),
        "seed": seed,
    }


DEFAULT_SETTINGS = make_settings("local", iterations=DEFAULT_ITERATIONS)


@dataclass
class SettingsFile:
    settings: dict
    baseline: bool = True


def load_settings(season: str, directory: Path = SETTINGS_DIR) -> SettingsFile | None:
    """`build/<season>.yml`, or None when the season has none."""
    path = directory / f"{season}.yml"
    if not path.exists():
        return None
    try:
        raw = dict(yaml.safe_load(path.read_text(encoding="utf-8")))
        baseline = raw.pop("baseline", True)
        if not isinstance(baseline, bool):
            raise ValueError("baseline must be true or false")
        return SettingsFile(make_settings(raw.pop("solvers"), **raw), baseline)
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def download(url: str) -> bytes | None:
    """The body at `url`, None if there is nothing there. Any other failure raises:
    taking an outage for a missing schedule would solve over the one deployed."""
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


# What decides a solve's result, besides its settings and the data: a change solves again. Report,
# scripts and CLI are left out.
SOLVING_CODE = (
    "solvers/**/*.py",
    "scoring/**/*.py",
    "rounds/**/*.py",
    "model/**/*.py",
    "alternatives.py",
    "contingency.py",
    "frame.py",
    "slot_planner.py",
)
# Text about the rules, and the benchmark rigs no solve imports.
NOT_SOLVING = (
    "scoring/origins.py",
    "scoring/rule_list.py",
    "solvers/bench.py",
    "solvers/grid.py",
)


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _plain(value: object) -> object:
    """`value` as JSON types, the same in every process."""
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(v) for v in value), key=json.dumps)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value.isoformat() if isinstance(value, date) else value


def _strings(value: object) -> set[str]:
    if isinstance(value, dict):
        return _strings([*value, *value.values()])
    if isinstance(value, list):
        return set().union(*map(_strings, value))
    return {value} if isinstance(value, str) else set()


def data_fingerprint(world: World, season_id: str) -> str:
    """The season's loaded data: its competitions, clubs and teams, and the grounds it names
    with their travel times. Comments and layout in the YAML are not data."""
    cut = world.for_season(season_id)
    content = _plain(
        {
            "season": cut.seasons[season_id],
            "competitions": cut.competitions,
            "clubs": cut.clubs,
            "teams": cut.teams,
            "travel_overrides": cut.travel_overrides,
        }
    )
    named = _strings(content)
    content["venues"] = _plain({k: v for k, v in cut.venues.items() if k in named})
    times = Path(cut.data_root) / "travel_times.yml"
    pairs = yaml.safe_load(times.read_text(encoding="utf-8"))["pairs"] if times.exists() else []
    content["travel_times"] = _plain(
        sorted(
            (p for p in pairs if p["a"] in named and p["b"] in named),
            key=lambda p: (p["a"], p["b"]),
        )
    )
    return _digest(content)


def code_fingerprint(package: Path = PROJECT_ROOT / "terminliste") -> str:
    """The solving code's syntax trees, so comments, docstrings and layout are not changes."""
    paths = sorted({p for pattern in SOLVING_CODE for p in package.glob(pattern)})
    trees = {}
    for path in paths:
        name = path.relative_to(package).as_posix()
        if name in NOT_SOLVING:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if (
                isinstance(body, list)
                and body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                del body[0]
        trees[name] = ast.dump(tree)
    return _digest(trees)


def fingerprint(world: World, season_id: str) -> dict:
    return {"data": data_fingerprint(world, season_id), "code": code_fingerprint()}


@dataclass
class Stored:
    data: dict
    source: str


def _parse(body: bytes, source: str) -> Stored:
    try:
        data = json.loads(body)
        datetime.fromisoformat(data["generated_at"])
        dict(data.get("solve") or {})
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise StoredScheduleError(f"{source}: {type(exc).__name__}: {exc}") from exc
    return Stored(data, source)


def _solved_at(stored: Stored) -> datetime:
    return datetime.fromisoformat(stored.data["generated_at"])


def fetch_stored(season: str, site_url: str | None, release_url: str | None) -> Stored | None:
    """The season's newest stored schedule, or None when neither place has one. On a tie, the
    copy with a fingerprint, else the live site's. A release asset newer than the live site means a solve was never deployed,
    or an older build overwrote it."""
    found = []
    page = None
    if site_url:
        base = f"{site_url.rstrip('/')}/{season}"
        # The query gets past the CDN's cache of the previous deployment.
        query = f"?t={time.time_ns()}"
        body = download(f"{base}/{season}.json{query}")
        page = download(f"{base}/index.html{query}")
        if body is not None:
            stored = _parse(body, f"{base}/{season}.json")
            commit = _PAGE_COMMIT.search(page.decode("utf-8", "replace")) if page else None
            if commit and not (stored.data.get("solve") or {}).get("commit"):
                stored.data["solve"] = {**(stored.data.get("solve") or {}), "commit": commit[1]}
            found.append(stored)
    if release_url:
        url = f"{release_url.rstrip('/')}/schedules-{season}/{season}.json"
        asset = download(url)
        if asset is not None:
            found.append(_parse(asset, url))
    if not found and page is not None:
        raise StoredScheduleError(
            f"{season}: the live site has a page but no {season}.json, and there is no release "
            "asset; refusing to solve over it"
        )
    return max(
        found,
        key=lambda s: (_solved_at(s), "fingerprint" in (s.data.get("solve") or {})),
        default=None,
    )


# What the schedules published without a fingerprint were solved with (main 8fda550). Only a
# checkout that still matches may take them as current: after any change they are solved again.
UNRECORDED = {
    "2026": {"data": "298354d653f8b487", "code": "9b09324da45c838b"},
    "2027": {"data": "fc71260dfe549bc6", "code": "9b09324da45c838b"},
}


def solve_reason(stored: Stored | None, file: SettingsFile | None, current: dict) -> str | None:
    """Why the season must be solved, as recorded in the JSON, or None to render what is stored.
    A schedule that records no settings takes the file's as applied; one that records no
    fingerprint is taken to have `UNRECORDED`'s."""
    if stored is None:
        return "new"
    solve = stored.data.get("solve") or {}
    seen = solve.get("file_settings") or solve.get("settings")
    if file is not None and seen is not None and seen != file.settings:
        return "settings"
    solved_with = solve.get("fingerprint") or UNRECORDED.get(str(stored.data.get("season")))
    return "changed" if solved_with != current else None


def adopt(data: dict, file: SettingsFile | None, current: dict) -> None:
    """Record the present fingerprint and file settings on a schedule that has none and that
    `solve_reason` let through; the settings also as those it was solved with, where the
    schedule's own facts agree."""
    solve = dict(data.get("solve") or {})
    solve.setdefault("fingerprint", current)
    if file is not None and "file_settings" not in solve:
        solve["file_settings"] = file.settings
        ran = [r["solver"] for r in data.get("solvers", [])] or [data.get("solver")]
        if (
            "settings" not in solve
            and ran == file.settings["solvers"]
            and data.get("requested_iterations") == file.settings["iterations"]
        ):
            solve["settings"] = file.settings
    data["solve"] = solve


def solving_minutes(settings: dict) -> float:
    """Wall time a time-paced solve takes; a fixed iteration count has no bound."""
    return len(settings["solvers"]) * (settings["time_budget_minutes"] or 0)


def check_fits(minutes: float, limit: float | None, what: str) -> None:
    """Reject solves the job would be killed in the middle of (#236)."""
    if limit and minutes >= limit:
        raise ValueError(
            f"{what} = {minutes:g} min of solving, which does not fit in the job's "
            f"{limit:g} minute limit; lower time_budget_minutes or run fewer solvers"
        )


FIXTURE_FIELDS = ("date", "competition", "round", "leg", "home", "away", "venue", "kickoff_time")


def fixture_lists(data: dict) -> list[tuple]:
    """Each solver option's fixtures, to compare a render with what it was drawn from."""
    return [
        (
            option["label"],
            [(*(m[f] for f in FIXTURE_FIELDS), m.get("moved", False)) for m in option["matches"]],
        )
        for option in data["options"]
        if option.get("solver") != "baseline"
    ]
