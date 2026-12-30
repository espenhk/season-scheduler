"""Matches between European legs in the report: the section, and what ticking a box changes (#194)."""

from __future__ import annotations

import re
from datetime import date

import factories as f
import pytest
from report_support import _FixedTravel, _world, open_summaries, press_view, set_filter

from terminliste.alternatives import MoveAlternative
from terminliste.report.render import render_report
from terminliste.rounds.commitments import TwoLeggedTie
from terminliste.scoring.base import EvalContext, evaluate, points_for_soft_per_match
from terminliste.scoring.soft import ConsecutiveHomeDays, PreferredWeekday
from terminliste.solvers.base import Candidate, SolverResult

SAT_MATCH = "elite:0:a_m-opp_m"
SUN_MATCH = "topp:0:a_w-opp_w"
NEW_DATE = "Wed 15 Jul"
SOFT_DELTA = 4.0


def _matches():
    return [
        f.match("elite", "a_m", "opp_m", date(2026, 6, 6), "va", kickoff_time="18:00"),
        f.match("topp", "a_w", "opp_w", date(2026, 6, 7), "va"),
        f.match("elite", "b_m", "opp_m", date(2026, 6, 13), "vb", round_index=1),
    ]


def _tie(team, probability=0.5, name="Europa League qualifying: Second qualifying round"):
    return TwoLeggedTie(
        team_id=team,
        node_id=f"{team}/{name}",
        competition_id="uel",
        name=name,
        first_leg=date(2026, 6, 4),
        second_leg=date(2026, 6, 11),
        probability=probability,
    )


def _alternatives(matches):
    saturday, sunday, later = matches
    rules = {"consecutive_home_days": SOFT_DELTA}
    clash = ("venue_double_booking",)
    return [
        MoveAlternative(
            saturday,
            _tie("a_m"),
            date(2026, 7, 15),
            SOFT_DELTA,
            rules,
            collides_with={SUN_MATCH: clash},
        ),
        MoveAlternative(
            saturday,
            _tie("a_m", 0.3, "Conference League qualifying: Third qualifying round"),
            date(2026, 7, 15),
            SOFT_DELTA,
            rules,
            collides_with={SUN_MATCH: clash},
        ),
        MoveAlternative(
            sunday,
            _tie("a_w"),
            date(2026, 6, 10),
            -1.0,
            {"preferred_weekday": -1.0},
            collides_with={SAT_MATCH: clash},
        ),
        MoveAlternative(later, _tie("b_m"), None, reason="the venue is taken (9 dates)"),
    ]


def _render(folder, with_alternatives=True, extra_rows=0, json_name=None):
    world, season = _world()
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    comps = [world.competition("elite"), world.competition("topp")]
    constraints = [PreferredWeekday(competitions=comps), ConsecutiveHomeDays(competitions=comps)]
    candidates = []
    for label in ("Option 1", "Option 2"):
        matches = _matches()
        alternatives = _alternatives(matches) if with_alternatives else []
        for n in range(extra_rows):
            extra = f.match("elite", "b_m", "opp_m", date(2026, 8, 1 + n), "vb", round_index=2 + n)
            matches.append(extra)
            alternatives.append(MoveAlternative(extra, _tie("b_m"), None, reason="full"))
        candidates.append(
            Candidate(
                matches=matches,
                score=evaluate(matches, constraints, ctx),
                label=label,
                move_alternatives=alternatives,
            )
        )
    path = render_report(
        world,
        season,
        SolverResult(candidates=candidates, solver="test"),
        folder / "report.html",
        json_name=json_name,
    )
    return path, candidates[0].score


@pytest.fixture(scope="module")
def moves_page(tmp_path_factory):
    return _render(tmp_path_factory.mktemp("moves"))


@pytest.fixture
def page(browser, moves_page):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(moves_page[0].as_uri())
    open_summaries(page)
    yield page
    assert errors == []
    context.close()


# -- the rendered section ----------------------------------------------------


def test_the_section_lists_one_row_per_match_with_its_ties_and_choice(moves_page):
    html = moves_page[0].read_text(encoding="utf-8")

    assert "Matches between European legs: 2 that could move, 1 with no valid date" in html
    # Two options, each with three matches: two ties share the Saturday one.
    assert html.count('class="move-row"') == 6
    assert html.count('type="checkbox" class="move-box"') == 4
    assert f"Move to {NEW_DATE}" in html
    assert "50% chance the tie is played" in html and "30% chance the tie is played" in html


def test_a_match_with_no_valid_date_says_why_and_has_no_box(moves_page):
    html = moves_page[0].read_text(encoding="utf-8")

    assert "No valid date: the venue is taken (9 dates)." in html


def test_a_season_with_no_alternatives_has_no_section(tmp_path):
    html = _render(tmp_path, with_alternatives=False)[0].read_text(encoding="utf-8")

    assert "Matches between European legs:" not in html
    assert '"alternatives"' not in html


def test_without_javascript_the_alternatives_read_as_text(browser, moves_page):
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(moves_page[0].as_uri())
    section = page.locator("#panel-1 .moves")
    page.locator("#panel-1 .summary-block > summary").click()

    assert f"Move to {NEW_DATE}" in section.inner_text()
    assert section.locator(".move-box").first.is_hidden()
    assert section.locator(".moves-js").is_hidden()
    context.close()


# -- ticking -----------------------------------------------------------------


def _boxes(page, panel="#panel-1"):
    return page.locator(f"{panel} .move-box")


def _view(page, name, panel="#panel-1"):
    press_view(page, name, panel)
    return page.locator(f'{panel} .view-pane[data-view="{name}"] .pane-body')


def _points(score, delta):
    return points_for_soft_per_match((score.soft_total + delta) / score.num_matches)


def _total(page, panel="#panel-1"):
    return page.locator(f"{panel} .total").inner_text()


def test_ticking_updates_the_score_and_rule_figures_and_unticking_restores_them(page, moves_page):
    score = moves_page[1]
    before = _total(page)
    tab_before = page.locator("#tab-1 .score").inner_text()
    raw = '#panel-1 [data-raw="consecutive_home_days"]'
    raw_before = page.locator(raw).first.text_content()

    _boxes(page).first.check()

    shown = f"{_points(score, SOFT_DELTA):.1f}"
    assert _total(page).startswith(shown)
    assert shown in page.locator("#tab-1 .score").inner_text()
    assert shown in page.locator("#panel-1 .bar-score").text_content()
    status = page.locator("#panel-1 .moves-status")
    assert f"1 match moved: score {shown}" in status.inner_text()
    assert status.get_attribute("role") == "status"
    total = score.result("consecutive_home_days").total + SOFT_DELTA
    assert page.locator(raw).first.text_content() == f"{total:+.1f}"
    assert "Approximate when several are ticked" in page.locator("#panel-1 .moves").inner_text()

    _boxes(page).first.uncheck()

    assert _total(page) == before
    assert page.locator("#tab-1 .score").inner_text() == tab_before
    assert page.locator(raw).first.text_content() == raw_before
    assert "as generated" in status.inner_text()


@pytest.mark.parametrize(
    "view", ["by-competition", "combined-calendar", "combined-list", "club-timeline"]
)
def test_every_list_view_shows_the_moved_date(page, view):
    if view == "club-timeline":
        set_filter(page, "#panel-1 .club-select", "club_a")
    body = _view(page, view)
    _boxes(page).first.check()

    moved = body.locator(".moved-tag")
    assert moved.count() >= 1
    assert moved.first.inner_text() == f"moved from Sat 6 Jun · +{SOFT_DELTA} pts"
    if view == "by-competition":
        round_one = body.locator(".round").first
        assert NEW_DATE in round_one.locator(".rlabel").inner_text()
    if view == "combined-calendar":
        week = body.locator(".round", has=page.locator(".moved-tag"))
        assert "Week 29, 2026" in week.inner_text() and "15 Jul" in week.inner_text()
    if view == "combined-list":
        assert "15 Jul" in body.locator(".date-row").last.text_content()

    _boxes(page).first.uncheck()

    assert body.locator(".moved-tag").count() == 0
    assert body.locator(".fx-gone").count() == 0


def test_the_month_calendar_moves_the_match_to_its_new_day(page):
    body = _view(page, "month-calendar")
    old = body.locator('button[data-date="2026-06-06"]')
    new = body.locator('button[data-date="2026-07-15"]')
    # July holds only the possible date, in a grid like any other month (#272).
    assert "(1 game may move here)" in new.get_attribute("data-label")

    _boxes(page).first.check()

    assert "may move here" not in new.get_attribute("data-label")
    assert "1 game" in new.get_attribute("data-label")
    assert "(1 game moved from here)" in old.get_attribute("data-label")
    new.click()
    assert "moved from Sat 6 Jun" in body.locator("#cal-day-detail").inner_text()

    _boxes(page).first.uncheck()

    assert "1 game" in old.get_attribute("data-label")


def test_a_colliding_move_is_flagged_on_both_rows_and_cannot_be_ticked(page, moves_page):
    first, second = _boxes(page).nth(0), _boxes(page).nth(1)
    first.check()

    assert second.is_disabled() and not second.is_checked()
    rows = page.locator("#panel-1 .move-row.clashing")
    assert rows.count() == 2
    for i in range(2):
        assert "venue" in rows.nth(i).locator(".move-clash").inner_text().lower()
    assert _total(page).startswith(f"{_points(moves_page[1], SOFT_DELTA):.1f}")

    first.uncheck()

    assert second.is_enabled()
    assert page.locator("#panel-1 .move-row.clashing").count() == 0


def test_ticks_are_kept_per_option_across_tabs(page):
    _boxes(page).first.check()

    page.click("#tab-2")
    open_summaries(page)
    assert not _boxes(page, "#panel-2").first.is_checked()
    assert _view(page, "combined-list", "#panel-2").locator(".moved-tag").count() == 0

    page.click("#tab-1")
    assert _boxes(page).first.is_checked()
    assert page.locator("#panel-1 .view-pane:not([hidden]) .moved-tag").count() == 1


def test_a_box_is_ticked_from_the_keyboard_and_the_tick_is_in_the_link(page):
    _boxes(page).first.focus()
    page.keyboard.press("Space")

    assert _boxes(page).first.is_checked()
    assert "moved=elite-2026-06-06-a_m-opp_m" in page.evaluate("location.hash")

    page.reload()
    open_summaries(page)
    assert _boxes(page).first.is_checked()
    assert page.locator("#panel-1 .moves-status").inner_text().startswith("1 match moved")


def test_the_export_carries_the_ticked_dates(page):
    _boxes(page).first.check()
    page.click("#panel-1 .export-toggle")
    with page.expect_download() as download:
        page.click("#panel-1 .export-csv")
    text = download.value.path().read_text(encoding="utf-8")

    assert re.search(r"elite,2026-07-15,a_m,opp_m", text)
    assert "2026-06-06,a_m" not in text


def test_the_section_has_no_accessibility_violations_when_ticked(page):
    axe_api = pytest.importorskip("axe_playwright_python.sync_playwright")
    _boxes(page).first.check()
    page.locator("#panel-1 .move-rules summary").first.click()

    found = axe_api.Axe().run(page).response["violations"]

    assert [(v["id"], [n["target"] for n in v["nodes"]]) for v in found] == []


def test_a_moved_match_drops_its_old_badges_and_net_until_unticked(page):
    body = _view(page, "combined-list")
    row = body.locator('[id="fx-elite-2026-06-06-a_m-opp_m"]')
    before = row.inner_text()
    assert row.locator(".flag").count() > 0

    _boxes(page).first.check()

    assert row.locator(".flag").count() == 0
    assert row.get_attribute("data-rules") == "" and row.get_attribute("data-delta") == "0"
    assert row.locator(".fx-score").inner_text() == "–"
    assert f"+{SOFT_DELTA} pts" in row.locator(".moved-tag").inner_text()
    card = _view(page, "by-competition").locator('[id="fx-elite-2026-06-06-a_m-opp_m"]')
    assert "Net " not in card.locator(".sr-only").first.text_content()
    assert f"a change of +{SOFT_DELTA} points" in card.text_content()

    _boxes(page).first.uncheck()

    _view(page, "combined-list")
    assert row.inner_text() == before


def test_a_linked_tick_opens_the_folded_section_and_is_noted_beside_the_score(browser, tmp_path):
    path, score = _render(tmp_path, extra_rows=4, json_name="report.json")
    page = browser.new_page()
    page.goto(path.as_uri())
    section, note = (
        page.locator("#panel-1 .moves"),
        page.locator("#panel-1 .summary-block .moved-note"),
    )
    assert section.get_attribute("open") is None and note.is_hidden()

    page.goto(path.as_uri() + "#option=1&view=combined-list&moved=elite-2026-06-06-a_m-opp_m")
    page.reload()

    assert section.get_attribute("open") is not None
    assert f"Includes 1 moved match; {score.points:.1f} as generated" in note.inner_text()

    section.locator(":scope > summary").click()
    assert note.is_visible()
    page.click("#panel-1 .export-toggle")
    assert (
        "JSON is the schedule as generated" in page.locator("#panel-1 .export-panel").inner_text()
    )
    page.close()


def _rule_list(page):
    """The preferred-weekday fixture list in the full breakdown: the Saturday match is on it."""
    breakdown = page.locator("#panel-1 details.season-part", has=page.locator("table.breakdown"))
    return breakdown.locator('details.fx-list[data-rule="preferred_weekday"]')


def _open_list(rules):
    """Opens a list and returns its text once the toggle handler has filled it."""
    rules.locator(":scope > summary").click()
    rules.locator(".occ-row").first.wait_for()
    return rules.inner_text()


def _open_breakdown(page):
    page.click("#panel-1 summary:has-text('Full score breakdown')")


def test_a_rule_list_opened_while_ticked_is_whole_again_after_unticking(page):
    _open_breakdown(page)
    rules = _rule_list(page)
    generated = _open_list(rules)
    assert "Sat 6 Jun" in generated

    page.goto(page.url.split("#")[0])
    page.reload()
    open_summaries(page)
    _boxes(page).first.check()
    _open_breakdown(page)
    assert "6 Jun" not in _open_list(rules)

    _boxes(page).first.uncheck()

    assert rules.inner_text() == generated


def test_a_rule_list_already_open_follows_the_ticks(page):
    _open_breakdown(page)
    rules = _rule_list(page)
    summary = rules.locator(":scope > summary")
    generated = _open_list(rules)

    _boxes(page).first.check()

    assert "6 Jun" not in rules.inner_text() and summary.inner_text() != generated.split("\n")[0]

    # A list that is shut when the ticks change is rebuilt on the next open.
    summary.click()
    _boxes(page).first.uncheck()

    assert _open_list(rules) == generated
