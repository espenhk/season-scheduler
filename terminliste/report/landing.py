"""The site's landing page: one card per published season, in the report's style (#248).

Cards are read from each season's published JSON, which for a season copied from
the live site may predate a field or be unreadable; the card then leaves it out.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..model.loader import World
from .render import (
    PAGE_URL,
    REPO_URL,
    TEMPLATE_DIR,
    _drop_indentation,
    _league_names,
    _score_marks,
    _standalone_date,
)


def render_landing(world: World, site_dir: Path, seasons: list[str]) -> Path:
    """Write `site_dir`/index.html linking `seasons`, in the order given."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    cards = [_card(world, season, site_dir / season / f"{season}.json") for season in seasons]
    html = env.get_template("landing.html.j2").render(
        cards=cards,
        repo_url=REPO_URL,
        page_url=PAGE_URL,
        description="Proposed season fixture lists, scored against their rules.",
    )
    path = site_dir / "index.html"
    path.write_text(_drop_indentation(html), encoding="utf-8")
    return path


def _card(world: World, season_id: str, json_path: Path) -> dict:
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {}
    season = world.seasons.get(season_id)
    options = [o for o in data.get("options") or [] if isinstance(o, dict)]
    score, hard_violations = _best(options)
    return {
        "id": season_id,
        "leagues": _league_names(world, season) if season else None,
        "options": len(options),
        "score": score,
        "hard_violations": hard_violations,
        "solvers": _solvers(data),
        "generated": _generated(data.get("generated_at")),
        "json_href": f"{season_id}/{json_path.name}" if json_path.is_file() else None,
    }


def _best(options: list[dict]) -> tuple[str | None, int | None]:
    """The top-scoring option's score, worded as its report tab is, and its hard violations."""
    scored = [o for o in options if isinstance(o.get("points"), int | float)]
    if not scored:
        return None, None
    top = max(range(len(scored)), key=lambda i: scored[i]["points"])
    return _score_marks(scored)[top][0], scored[top].get("hard_violations")


def _solvers(data: dict) -> list[str]:
    """The backends that produced options; a single-solver run records only `solver` (#81)."""
    runs = data.get("solvers")
    if runs:
        return [r["solver"] for r in runs if r.get("status") == "ok"]
    return [data["solver"]] if data.get("solver") else []


def _generated(stamp: object) -> str | None:
    try:
        when = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    zone = f" {when.tzname()}" if when.tzinfo else ""
    return f"{_standalone_date(when.date())} {when:%H:%M}{zone}"
