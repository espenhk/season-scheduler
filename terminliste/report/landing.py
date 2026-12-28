"""The site's landing page: one card per published season, in the report's style (#248).

Cards are read from each season's published JSON, which for a season copied from
the live site may predate a field or be unreadable; the card then leaves it out.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from ..baseline import BASELINE_SOLVER
from ..model.loader import World
from . import payload
from .render import (
    PAGE_URL,
    REPO_URL,
    TEMPLATE_DIR,
    _competition_colors,
    _drop_indentation,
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
        # CSS built from the data's colours, as in the report.
        palette_css=Markup(payload.palette_css({}, _chip_colors(world, cards))),
        repo_url=REPO_URL,
        page_url=PAGE_URL,
        description="Proposed season fixture lists, scored against their rules.",
    )
    path = site_dir / "index.html"
    path.write_text(_drop_indentation(html), encoding="utf-8")
    return path


def _chip_colors(world: World, cards: list[dict]) -> dict[str, dict]:
    return _competition_colors(world) if any(card["leagues"] for card in cards) else {}


def _card(world: World, season_id: str, json_path: Path) -> dict:
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {}
    try:
        facts = _facts(data)
    except (AttributeError, KeyError, TypeError, ValueError):
        # Valid JSON of another shape must not fail the site build.
        facts = _facts({})
    season = world.seasons.get(season_id)
    return {
        "id": season_id,
        "leagues": [
            {"name": world.competition(c).name, "cls": payload.competition_class(c)}
            for c in (season.competitions if season else [])
        ],
        **facts,
        "json_href": f"{season_id}/{json_path.name}" if json_path.is_file() else None,
    }


def _facts(data: dict) -> dict:
    """What a card says about the run."""
    # A published list is comparison only: not one of the run's options, nor its best (#228).
    options = [
        o
        for o in data.get("options") or []
        if isinstance(o, dict) and o.get("solver") != BASELINE_SOLVER
    ]
    score, hard_violations = _best(options)
    return {
        "options": len(options),
        "score": score,
        "hard_violations": hard_violations,
        "solvers": _solvers(data),
        "generated": _generated(data.get("generated_at")),
    }


def _best(options: list[dict]) -> tuple[str | None, int | None]:
    """The top-scoring option's score and its hard violations."""
    scored = [o for o in options if isinstance(o.get("points"), int | float)]
    if not scored:
        return None, None
    best = max(scored, key=lambda o: o["points"])
    violations = best.get("hard_violations")
    return f"{best['points']:.1f}", violations if isinstance(violations, int) else None


def _solvers(data: dict) -> list[str]:
    """The backends that produced options; a single-solver run records only `solver` (#81)."""
    runs = data.get("solvers")
    if runs:
        return [str(r["solver"]) for r in runs if r.get("status") == "ok"]
    return [str(data["solver"])] if data.get("solver") else []


def _generated(stamp: object) -> str | None:
    try:
        when = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    zone = f" {when.tzname()}" if when.tzinfo else ""
    return f"{_standalone_date(when.date())} {when:%H:%M}{zone}"
