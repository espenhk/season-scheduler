"""Home cup ties on the page: the ground they take, and the block before the league, where a
tie between two tracked clubs is listed once and a round of several folds (#277).

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from report_support import _base_matches, _world, press_view  # noqa: E402

from terminliste.model.schema import CupTie  # noqa: E402
from terminliste.report.render import render_report  # noqa: E402
from terminliste.scoring.base import EvalContext, evaluate  # noqa: E402
from terminliste.solvers.base import Candidate, SolverResult  # noqa: E402

EARLY = date(2026, 4, 8)
# A round before the league played over two days.
SPREAD = (date(2026, 4, 15), date(2026, 4, 16))
# Club A's women host a league match this day; their men's tie takes the same ground.
LEAGUE_DAY = date(2026, 6, 7)
FREE_DAY = date(2026, 6, 20)
# Club B's men host a league match this day, their women may have a tie.
MAYBE_DAY = date(2026, 6, 13)


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    world, season = _world()
    rounds = [
        (
            "r1",
            EARLY,
            [
                CupTie(team="a_m", opponent="Club B", home=True),
                CupTie(team="b_m", opponent="Club A", home=False),
                CupTie(team="opp_m", opponent="Odd", home=True),
                CupTie(team="a_w", opponent="Molde", home=False),
            ],
        ),
        (
            "r5",
            SPREAD[0],
            [
                CupTie(team="opp_w", opponent="Lyn", home=False),
                CupTie(team="b_w", opponent="Grei", home=False),
            ],
        ),
        ("r2", LEAGUE_DAY, [CupTie(team="a_m", opponent="Odd", home=True)]),
        ("r3", MAYBE_DAY, [CupTie(team="b_w", opponent="Brann", home=True)]),
        ("r4", FREE_DAY, [CupTie(team="a_m", opponent="Start", home=True)]),
    ]
    teams = ["a_m", "b_m", "opp_m", "a_w", "b_w"]
    cup_rounds = []
    placements = []
    for round_id, day, ties in rounds:
        round_ = f.cup_round(round_id, forced_date=day)
        round_.ties = ties
        cup_rounds.append(round_)
        dates = {t.team: day for t in ties}
        if round_id == "r5":
            dates["b_w"] = SPREAD[1]
        placements.append(f.cup_placement(round_id, dates))
    world.competitions["cup1"] = f.competition("cup1", teams, format="cup", cup_rounds=cup_rounds)
    commitments = f.commitment_set(
        *(
            f.commitment(
                tie.team,
                SPREAD[1] if (round_id, tie.team) == ("r5", "b_w") else day,
                # Club B's men may yet miss the tie Club A's are sure to play.
                hard=round_id != "r3" and (round_id, tie.team) != ("r1", "b_m"),
                source="cup",
                competition_id="cup1",
                node_id=f"{tie.team}/cup1/{round_id}",
            )
            for round_id, day, ties in rounds
            for tie in ties
        )
    )
    matches = _base_matches()
    ctx = EvalContext(world=world, season=season, travel=None, detail=True)
    candidate = Candidate(matches=matches, score=evaluate(matches, [], ctx), label="Option 1")
    path = render_report(
        world,
        season,
        SolverResult(candidates=[candidate], solver="test"),
        tmp_path_factory.mktemp("ties") / "report.html",
        cup_schedules=[f.cup_schedule("cup1", placements, competition_name="NM Cup")],
        commitments=commitments,
    )
    return path.as_uri()


@pytest.fixture
def page(browser, url):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(url)
    yield page
    assert problems == []
    page.close()


def test_a_round_before_the_league_folds_and_lists_a_tie_between_two_clubs_once(page):
    press_view(page, "combined-calendar")
    block = page.locator("#panel-1 .preseason")
    first = block.locator("li").first
    summary = first.locator("summary")
    assert summary.inner_text().endswith("Wed 8 Apr: 3 ties")
    assert block.locator(".pre-team").first.is_hidden()
    summary.click()
    lines = first.locator("div").all_inner_texts()
    assert len(lines) == 3
    assert [line for line in lines if "Club B" in line] == [
        line for line in lines if "home v Club B" in line
    ]
    # Both sides of the merged tie keep an element of their own.
    assert first.locator("[data-uid]").count() == 4


def test_a_condition_on_the_line_is_about_the_club_the_line_names(page):
    press_view(page, "combined-calendar")
    first = page.locator("#panel-1 .preseason li").first
    first.locator("summary").click()
    [line] = [t for t in first.locator("div").all_inner_texts() if "home v Club B" in t]
    assert "if they advance" not in line


def test_a_folded_round_over_several_days_counts_clubs_from_its_first_day(page):
    press_view(page, "combined-calendar")
    summaries = page.locator("#panel-1 .preseason summary").all_inner_texts()
    assert [s for s in summaries if s.endswith("from Wed 15 Apr: 2 clubs")]


def test_the_ground_view_shows_a_tie_taking_the_ground(page):
    press_view(page, "ground")
    page.select_option("#panel-1 .ground-select", "va")
    rows = page.locator("#panel-1 .ground-row")
    tie = rows.filter(has_text="Takes the ground: no league match here this day.")
    assert tie.count() == 3
    clash = page.locator("#panel-1 .ground-clash")
    assert clash.count() == 1
    assert "a cup or European tie has the ground this day" in clash.inner_text()
    page.select_option("#panel-1 .ground-select", "vb")
    maybe = rows.filter(has_text="Takes the ground only if they advance")
    assert maybe.count() == 1
    assert page.locator("#panel-1 .ground-clash").count() == 0


def test_the_calendar_says_the_ground_is_taken(page):
    press_view(page, "month-calendar")
    page.locator(f'#panel-1 button[data-date="{FREE_DAY.isoformat()}"]').click()
    lines = page.locator("#panel-1 .day-closed li").all_inner_texts()
    assert lines == ["Va taken: Club A's cup tie v Start"]
    page.locator(f'#panel-1 button[data-date="{MAYBE_DAY.isoformat()}"]').click()
    assert page.locator("#panel-1 .day-closed").count() == 0
