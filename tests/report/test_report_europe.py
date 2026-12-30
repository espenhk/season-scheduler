"""European ties before the league season on the page (#268).

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from report_support import _base_matches, _FixedTravel, _world  # noqa: E402

from terminliste.report.render import render_report  # noqa: E402
from terminliste.scoring.base import EvalContext, evaluate  # noqa: E402
from terminliste.scoring.soft import ConsecutiveHomeDays  # noqa: E402
from terminliste.solvers.base import Candidate, SolverResult  # noqa: E402

# The league fixtures are all in June.
CERTAIN = date(2026, 1, 14)
CONDITIONAL = date(2026, 2, 11)


@pytest.fixture(scope="module")
def preseason_url(tmp_path_factory):
    world, season = _world()
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    comps = [world.competition("elite"), world.competition("topp")]
    matches = _base_matches()
    score = evaluate(matches, [ConsecutiveHomeDays(competitions=comps)], ctx)
    rounds = [
        f.european_round(
            "md",
            forced_date=CERTAIN,
            ties=[f.european_tie("a_m", opponent="Ajax", home_leg="first")],
        ),
        f.european_round("po", forced_date=CONDITIONAL, ties=[f.european_tie("b_m")]),
    ]
    europe = f.competition("cl", ["a_m", "b_m"], format="european", european_rounds=rounds)
    path = render_report(
        world,
        season,
        SolverResult(candidates=[Candidate(matches, score, "Option 1")], solver="test"),
        tmp_path_factory.mktemp("europe") / "report.html",
        european_competitions=[europe],
        resolved_legs={("cl", "md"): (CERTAIN, CERTAIN), ("cl", "po"): (CONDITIONAL,) * 2},
        commitments=f.commitment_set(
            f.commitment("a_m", CERTAIN, competition_id="cl"),
            f.commitment("b_m", CONDITIONAL, competition_id="cl", hard=False, probability=0.4),
        ),
    )
    return path.as_uri()


@pytest.fixture
def page(browser, preseason_url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(preseason_url)
    yield page
    assert problems == []
    page.close()


def _show(page, view):
    page.select_option("#panel-1 .view-select", f"{view}")
    hint = page.locator("#panel-1 .kind-hint-btn:visible")
    if hint.count():
        hint.first.click()
    return page.locator(f'#panel-1 .view-pane[data-view="{view}"]')


def test_only_conditional_european_entries_are_marked(page):
    _show(page, "combined-list")
    lines = page.locator("#panel-1 .preseason li")
    assert "(" not in lines.filter(has_text="Ajax").inner_text()
    assert "(if they advance)" in lines.filter(has_text="po").inner_text()


def test_no_view_says_a_tie_is_certain(page):
    for view in page.locator("#panel-1 .view-select option").evaluate_all(
        "items => items.map(o => o.value)"
    ):
        _show(page, view)
        assert "certain" not in page.locator("body").inner_text().lower(), view


def test_the_months_of_ties_before_the_league_are_drawn_as_months(page):
    body = _show(page, "month-calendar")
    headings = body.locator(".month > h3").all_inner_texts()
    assert headings[:2] == ["January 2026", "February 2026"]
    body.locator(f'button[data-date="{CERTAIN.isoformat()}"]').click()
    day = body.locator(".day-details")
    assert "Ajax" in day.inner_text()
    assert day.locator(".cert-tag").count() == 0
    assert "certain" not in day.text_content()
    body.locator(f'button[data-date="{CONDITIONAL.isoformat()}"]').click()
    assert day.locator(".cert-tag").inner_text() == "if they advance"
    assert "if they advance" in day.locator(".sr-only").first.text_content()
