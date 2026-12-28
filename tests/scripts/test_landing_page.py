"""The site's landing page: a card per published season, read from its JSON (#248)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from terminliste.model.loader import load_world
from terminliste.report.landing import render_landing
from terminliste.report.render import write_json
from terminliste.solvers.base import SolverResult

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def world():
    return load_world(REPO / "data")


def _publish(site: Path, season: str, data: object) -> None:
    (site / season).mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data)
    (site / season / f"{season}.json").write_text(text, encoding="utf-8")


def _cards(world, site: Path, seasons: list[str]) -> dict[str, str]:
    """Each season's card as visible text plus its link targets."""
    page = render_landing(world, site, seasons).read_text(encoding="utf-8")
    cards = re.findall(
        r'<li class="card" id="season-([^"]+)">(.*?)(?=<li class="card"|</main>)', page, re.S
    )
    return {season: " ".join(re.sub(r"<(?!a )[^>]*>", " ", body).split()) for season, body in cards}


def _run(points: float, violations: int = 0) -> dict:
    return {"points": points, "hard_violations": violations}


def test_every_season_in_the_data_gets_a_card_in_the_order_given(world, tmp_path):
    seasons = sorted(world.seasons, reverse=True)
    for season in seasons:
        _publish(tmp_path, season, {"options": [_run(70)]})
    cards = _cards(world, tmp_path, seasons)
    assert list(cards) == seasons
    for season, card in cards.items():
        assert f'href="{season}/"' in card
        assert f'href="{season}/{season}.json"' in card
        assert "Eliteserien" in card and "Toppserien" in card


def test_a_card_shows_the_best_option_and_what_built_it(world, tmp_path):
    _publish(
        tmp_path,
        "2027",
        {
            "generated_at": "2026-12-28T10:05:00+00:00",
            "solver": "local,alns",
            "solvers": [
                {"solver": "local", "status": "ok"},
                {"solver": "alns", "status": "ok"},
                {"solver": "cpsat", "status": "unavailable"},
            ],
            "options": [_run(61.4), _run(83.2), _run(75)],
        },
    )
    card = _cards(world, tmp_path, ["2027"])["2027"]
    assert "Best score 83.2 / 100" in card
    assert "feasible · 0 hard violations" in card
    assert "Options 3" in card
    assert "Built with local, alns" in card and "cpsat" not in card
    assert "Built on Mon 28 Dec 2026 10:05 UTC" in card


def test_a_published_list_is_neither_counted_nor_the_best(world, tmp_path):
    published = {**_run(99.0, 3), "solver": "baseline"}
    _publish(tmp_path, "2027", {"solver": "local", "options": [_run(70), published]})
    card = _cards(world, tmp_path, ["2027"])["2027"]
    assert "70.0" in card and "99.0" not in card
    assert "Options 1 " in card


def test_a_broken_hard_rule_is_flagged(world, tmp_path):
    _publish(tmp_path, "2027", {"solver": "local", "options": [_run(12.0, 1)]})
    card = _cards(world, tmp_path, ["2027"])["2027"]
    assert "1 hard violation" in card
    assert "feasible" not in card
    assert "Built with local" in card


def test_an_older_json_leaves_out_what_it_lacks(world, tmp_path):
    _publish(tmp_path, "2026", {"options": [{"label": "Option 1"}]})
    card = _cards(world, tmp_path, ["2026"])["2026"]
    assert 'href="2026/"' in card and "Options 1" in card
    for absent in ("/ 100", "violation", "Built", "None"):
        assert absent not in card


@pytest.mark.parametrize("content", ["not json", "[1, 2]", "{}"])
def test_an_unreadable_json_still_gets_a_card(world, tmp_path, content):
    _publish(tmp_path, "2026", content)
    card = _cards(world, tmp_path, ["2026"])["2026"]
    assert 'href="2026/"' in card
    assert "None" not in card


@pytest.mark.parametrize(
    "data",
    [
        {"options": 3},
        {"options": [_run(70)], "solvers": ["local"]},
        {"options": [_run(70)], "solvers": [{"status": "ok"}]},
        {"solvers": "local"},
    ],
)
def test_a_json_of_the_wrong_shape_gives_a_bare_card(world, tmp_path, data):
    _publish(tmp_path, "2026", data)
    card = _cards(world, tmp_path, ["2026"])["2026"]
    assert 'href="2026/"' in card and 'href="2026/2026.json"' in card
    for absent in ("/ 100", "violation", "Options", "Built", "None"):
        assert absent not in card


def test_without_a_json_there_is_no_json_link(world, tmp_path):
    card = _cards(world, tmp_path, ["2026"])["2026"]
    assert 'href="2026/"' in card
    assert ".json" not in card


def test_the_page_loads_nothing_from_outside(world, tmp_path):
    page = render_landing(world, tmp_path, ["2027"]).read_text(encoding="utf-8")
    assert not re.search(r"<(script|img|iframe)\b|\ssrc=|url\(https?:|@import", page)
    assert not re.search(r'<link rel="(stylesheet|preload|preconnect)"', page)
    assert 'href="https://github.com/espenhk/season-scheduler"' in page


def test_the_json_records_when_it_was_built(world, tmp_path):
    stamp = datetime(2026, 12, 28, 10, 5, tzinfo=UTC)
    path = write_json(
        SolverResult(candidates=[], solver="local"), tmp_path / "2027.json", generated_at=stamp
    )
    assert (
        json.loads(path.read_text(encoding="utf-8"))["generated_at"] == "2026-12-28T10:05:00+00:00"
    )
