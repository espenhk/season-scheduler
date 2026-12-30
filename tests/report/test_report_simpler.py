"""The simpler page (#267): one test or more per requirement of the second UX review.

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import factories as f
import pytest
from report_support import _FixedTravel, _world, open_summaries, press_view, set_filter

from terminliste.contingency import ContingencyPlanner
from terminliste.report.render import render_report
from terminliste.scoring.base import EvalContext, ScheduleIndex, evaluate
from terminliste.scoring.hard import ContingencyCoverage
from terminliste.scoring.soft import ConsecutiveHomeDays, ExpectedDisruption, PreferredWeekday
from terminliste.solvers.base import Candidate, SolverResult

pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[2]
SAT = date(2026, 6, 6)
# Two matches that a cup round may move, and a cup round in the year after the season's.
ADVANCE = date(2026, 6, 4)
NEXT_YEAR = date(2027, 2, 18)


def _commitments():
    return f.commitment_set(
        *[
            f.commitment(
                team,
                ADVANCE,
                hard=False,
                probability=probability,
                source="cup",
                label="NM Cup: Round 3",
                node_id=f"{team}/cup/r3",
            )
            for team, probability in (("a_m", 0.5), ("b_m", 0.4))
        ]
    )


@pytest.fixture(scope="module")
def simple_url(tmp_path_factory):
    world, season = _world()
    matches = [
        f.match("elite", "a_m", "opp_m", SAT, "va", kickoff_time="18:00"),
        f.match("topp", "a_w", "opp_w", date(2026, 6, 7), "va"),
        f.match("elite", "b_m", "opp_m", SAT, "vb", round_index=1),
        f.match("topp", "b_w", "opp_w", date(2026, 7, 4), "vb", round_index=1),
    ]
    commitments = _commitments()
    comps = [world.competition("elite"), world.competition("topp")]
    planner = ContingencyPlanner(world, season, comps, commitments)
    constraints = [
        PreferredWeekday(competitions=comps),
        ConsecutiveHomeDays(competitions=comps),
        ExpectedDisruption(planner=planner),
        ContingencyCoverage(planner=planner),
    ]
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    plan = planner.analyse(ScheduleIndex(matches)).plan
    candidates = [
        Candidate(
            matches=matches,
            score=evaluate(matches, constraints[: n or None], ctx),
            label=label,
            contingency_plan=plan,
        )
        for n, label in ((0, "Option 1"), (2, "Option 2"))
    ]
    cup = f.cup_schedule(
        "cup1",
        [
            f.cup_placement("r1", {"a_m": date(2026, 7, 8)}, round_name="Round 1"),
            f.cup_placement("r2", {"a_m": NEXT_YEAR}, round_name="Round 2"),
        ],
        competition_name="NM Cup",
        competition_short_name="NM",
    )
    path = render_report(
        world,
        season,
        SolverResult(candidates=candidates, solver="test"),
        tmp_path_factory.mktemp("simple") / "report.html",
        cup_schedules=[cup],
        commitments=commitments,
        scorer=lambda moved: evaluate(moved, constraints, ctx),
    )
    return path.as_uri()


def _open(browser, url, width=1280, height=900):
    context = browser.new_context(
        viewport={"width": width, "height": height}, reduced_motion="reduce"
    )
    page = context.new_page()
    page.problems = []
    page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(url)
    return page


@pytest.fixture
def page(browser, simple_url):
    page = _open(browser, simple_url)
    yield page
    assert page.problems == []
    page.context.close()


def _view(page, name):
    page.select_option("#panel-1 .view-select", f"{name}")
    return page.locator(f'#panel-1 .view-pane[data-view="{name}"] .pane-body')


def _all_text(page):
    """Every word the page can show: drawn or folded, tooltips and the rules included."""
    open_summaries(page)
    text = []
    for view in ("combined-calendar", "month-calendar", "combined-list", "by-competition"):
        text.append(_view(page, view).text_content())
    text.append(page.evaluate("document.querySelector('main').textContent"))
    return " ".join(text)


def test_nothing_dated_after_the_seasons_year_is_shown(page):
    text = _all_text(page)
    assert "2027" not in text and "18 Feb" not in text
    months = page.eval_on_selector_all("#panel-1 .month-select option", "o => o.map(x => x.value)")
    assert months == ["", "2026-06", "2026-07"]


def test_cup_matches_show_from_the_start_in_date_order_with_nothing_to_unfold(page):
    body = _view(page, "combined-calendar")
    assert body.locator("details").count() == 0
    assert body.locator(".fx", has_text="NM").is_visible()
    dates = body.locator(".day-head").all_inner_texts()
    assert [d.split(" — ")[0] for d in dates if "8 Jul" in d or "4 Jul" in d] == [
        "Sat 4 Jul",
        "Wed 8 Jul",
    ]
    pressed = page.locator("#panel-1 .kind-btn[data-kind]").evaluate_all(
        "b => b.map(x => x.getAttribute('aria-pressed'))"
    )
    assert pressed == ["true"] * 3


def test_a_month_is_picked_from_one_list_and_cleared_beside_it(page):
    assert page.locator(".month-jump, .season-strip, .comp-jump").count() == 0
    clear = page.locator("#panel-1 .month-clear")
    assert clear.is_disabled()
    page.select_option("#panel-1 .month-select", "2026-07")
    for view in ("combined-calendar", "month-calendar", "combined-list", "by-competition"):
        body = _view(page, view)
        assert "Jun" not in body.inner_text().replace("June", "Jun"), view
    assert "month=2026-07" in page.url
    clear.click()
    assert page.input_value("#panel-1 .month-select") == ""
    assert "Jun" in _view(page, "combined-calendar").inner_text()


def test_a_card_shows_the_score_and_counts_and_unfolds_to_leads_in_occurrences(page):
    card = page.locator(".card").first
    assert card.locator(".card-number").count() >= 1 and card.locator(".score").is_visible()
    assert (
        not card.locator(".card-holds, .card-list").first.is_visible()
        if card.locator(".card-list").count()
        else True
    )
    card.locator(".card-more > summary").click()
    assert "pts" not in card.locator(".card-more").inner_text()


def test_messages_name_teams_rounds_dates_and_percentages(page):
    text = _all_text(page)
    for raw in ("a_m", "b_w", "cup/r3", "2026-06", "p=0", "elite:0"):
        assert raw not in page.evaluate("document.querySelector('main').innerText"), raw
    assert "50% chance" in text or "50%" in text


def test_the_way_to_the_schedule_is_on_screen_wherever_the_reader_is(browser, simple_url):
    page = _open(browser, simple_url, width=390, height=700)
    for scroll in (0, 100000):
        page.evaluate(f"window.scrollTo(0, {scroll})")
        box = page.locator(".dock-schedule").bounding_box()
        assert box["height"] >= 44 and 0 <= box["y"] <= 700 - box["height"]
    page.evaluate("window.scrollTo(0, 0)")
    page.click(".dock-schedule")
    assert 0 <= page.locator("#panel-1 .controls").bounding_box()["y"] < 700
    assert page.problems == []
    page.context.close()


def test_how_an_option_scores_is_folded_under_the_cards_with_the_rules_folded_inside(page):
    block = page.locator("#panel-1 .summary-block")
    assert block.get_attribute("open") is None
    assert not page.locator("#panel-1 .scoreline").is_visible()
    block.locator(":scope > summary").click()
    for part in (".scoreline", ".how-scored", ".headlines", ".cols"):
        assert block.locator(part).is_visible(), part
    rules = block.locator(".rules-breakdown")
    assert rules.get_attribute("open") is None and not rules.locator(".all-soft").is_visible()
    rules.locator(":scope > summary").click()
    assert rules.locator(".all-soft").is_visible()


def test_teams_that_play_the_same_round_if_they_advance_share_its_line(page):
    body = _view(page, "month-calendar")
    body.locator('button[data-date="2026-06-04"]').click()
    lines = body.locator(".day-maybe li").all_inner_texts()
    assert lines == ["NM Cup: Round 3 — Club A (50%), Club B (40%)"]


def _score(page):
    return page.locator("#tab-1 .score").inner_text().split()[-1]


def test_a_match_moves_from_the_schedule_and_back_and_the_score_follows(page):
    before = _score(page)
    body = _view(page, "combined-calendar")
    first = body.locator(".fx .move-btn").first
    label = first.inner_text()
    assert label.startswith("Move to ")
    first.click()

    moved = body.locator(".fx", has=page.locator(".moved-tag"))
    assert moved.locator(".move-btn").inner_text() == "Move back"
    gone = body.locator(".fx-gone")
    assert "moved from here to" in gone.inner_text()
    assert gone.locator(".move-btn").inner_text() == "Move back"
    note = page.locator("#tab-1 .before-moves")
    assert note.is_visible() and note.inner_text().startswith("before moves: ")
    assert "≈" not in _score(page)

    gone.locator(".move-btn").click()
    assert body.locator(".fx-gone, .moved-tag").count() == 0
    assert _score(page) == before and note.is_hidden()


def test_the_possible_date_and_the_contingency_list_move_the_match_too(page):
    body = _view(page, "combined-calendar")
    ghost = body.locator(".fx-ghost").first
    ghost.locator(".move-btn").click()
    assert body.locator(".fx-gone").count() == 1

    open_summaries(page)
    page.locator("#panel-1 details.contingency > summary").click()
    table = page.locator("#panel-1 .contingency-table .move-btn:visible")
    assert "Move back" in table.all_inner_texts()
    table.filter(has_text="Move to").first.click()
    assert body.locator(".fx-gone").count() == 2
    assert "≈" in _score(page)
    assert "approximate" in page.locator("#tab-1 .before-moves").inner_text()


def test_moves_are_kept_on_the_device_until_reset(page):
    before = _score(page)
    _view(page, "combined-calendar").locator(".fx .move-btn").first.click()
    after = _score(page)
    page.goto(page.url.split("#")[0])
    page.reload()
    assert _score(page) == after
    assert page.locator("#panel-1 .moved-tag").count() == 1
    page.locator("#panel-1 .moved-bar-schedule .moves-reset").click()
    assert _score(page) == before and page.locator("#panel-1 .moved-tag").count() == 0
    page.reload()
    assert _score(page) == before


def test_fairness_lists_only_clubs_with_a_team_in_both_leagues(page):
    open_summaries(page)
    section = page.locator("#panel-1 details.fairness")
    section.locator(":scope > summary").click()
    labels = section.locator(".flabel").all_inner_texts()
    assert labels and all(label.startswith(("Club A", "Club B")) for label in labels)


@pytest.fixture(scope="module", params=["2026", "2027"])
def season_page(request, tmp_path_factory):
    """A real season as the build draws it: closed days, warnings, round notes and the
    published list included."""
    out = tmp_path_factory.mktemp("real")
    args = ["generate", "--season", request.param, "--iterations", "600", "--restarts", "2"]
    subprocess.run(
        [sys.executable, "cli.py", *args, "--seed", "1", "--with-baseline", "--out", str(out)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return int(request.param), out / f"{request.param}.html"


def _later_dates(text: str, year: int) -> list[str]:
    """What in `text` dates something after `year`, with some words around it."""
    later = rf"(?<![\w/.-]){year + 1}(?![\w/]|-(?!\d\d-))"
    return [text[max(0, m.start() - 60) : m.end() + 20] for m in re.finditer(later, text)]


class _PageWords(HTMLParser):
    """Everything a page says or holds: its text, its attributes and the data its script
    draws from. Code (the script and the style) and the header, which dates the build
    itself, are left out."""

    def __init__(self) -> None:
        super().__init__()
        self.words: list[str] = []
        self._skipped = ""

    def handle_starttag(self, tag, attrs):
        if self._skipped:
            return
        code = tag == "style" or (tag == "script" and dict(attrs).get("type") is None)
        if code or tag == "header":
            self._skipped = tag
            return
        self.words += [value for _, value in attrs if value]

    def handle_endtag(self, tag):
        if tag == self._skipped:
            self._skipped = ""

    def handle_data(self, data):
        if not self._skipped:
            self.words.append(data)


def test_a_real_seasons_page_holds_no_date_after_its_own_year(season_page):
    year, path = season_page
    parser = _PageWords()
    parser.feed(path.read_text(encoding="utf-8"))
    # When the schedules were solved is no date of the season's.
    text = re.sub(r'"solved":"[^"]*"', "", "\n".join(parser.words))
    assert '"closures"' in text  # the data the script draws from is read too
    assert _later_dates(text, year) == []


def test_no_view_of_a_real_season_shows_a_later_date(browser, season_page):
    year, path = season_page
    page = _open(browser, path.as_uri())
    open_summaries(page)
    panel = "#panel-1"
    page.locator(f"{panel} .view-select").select_option("ground")
    grounds = page.eval_on_selector_all(
        f"{panel} .ground-select option", "o => o.map(x => x.value)"
    )
    drawn: list[str] = []
    for ground in filter(None, grounds):
        page.select_option(f"{panel} .ground-select", ground)
        drawn += page.eval_on_selector_all(
            f"{panel} .ground-row", "rows => rows.map(r => r.getAttribute('data-date'))"
        )
    assert drawn and max(drawn) <= f"{year}-12-31"
    clubs = page.eval_on_selector_all(f"{panel} .club-select option", "o => o.map(x => x.value)")
    for club in filter(None, clubs):
        set_filter(page, f"{panel} .club-select", club)
        for view in ("club-timeline", "ground"):
            page.locator(f"{panel} .view-select").select_option(f"{view}")
    set_filter(page, f"{panel} .club-select", "")
    words = []
    for view in ("combined-calendar", "month-calendar", "combined-list", "by-competition"):
        page.locator(f"{panel} .view-select").select_option(f"{view}")
        words.append(page.locator(f"{panel} .view-pane[data-view='{view}']").inner_text())
        words += page.eval_on_selector_all(f"{panel} [title]", "n => n.map(x => x.title)")
    page.click(".rules-open")
    words.append(page.locator("dialog.rules-dialog").inner_text())
    assert _later_dates(" ".join(words), year) == []
    assert page.problems == []
    page.context.close()


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
@pytest.mark.parametrize("width", [620, 640, 761, 768, 820, 900, 1024, 1100, 1110])
def test_the_page_does_not_scroll_sideways_between_phone_and_desktop(
    browser, season_page, width, touch
):
    year, path = season_page
    context = browser.new_context(
        viewport={"width": width, "height": 900}, has_touch=touch, is_mobile=touch
    )
    page = context.new_page()
    page.goto(path.as_uri())
    open_summaries(page)
    fits = "document.documentElement.scrollWidth <= window.innerWidth"
    bar = page.locator("#panel-1 .controls")
    for moved in range(4):
        if moved:
            press_view(page, "combined-calendar")
            page.locator("#panel-1 .fx .move-btn:enabled", has_text="Move to").first.click()
            assert page.locator("#panel-1 .moved-bar-schedule").is_visible()
        assert page.evaluate(fits), f"{year}, {moved} moved"
        # A touch window wider than a tablet keeps the full bar with 44 px targets (212 px);
        # views squeezed into a column would stand near 290.
        assert bar.bounding_box()["height"] <= 220, f"{year}, {moved} moved"
    assert page.locator("#panel-1 .moved-tag").count() == 3
    context.close()


def test_a_moved_matchs_tag_fits_its_card_on_a_phone(browser, simple_url):
    page = _open(browser, simple_url, width=390)
    press_view(page, "combined-calendar")
    body = page.locator('#panel-1 .view-pane[data-view="combined-calendar"]')
    body.locator(".fx .move-btn").first.click()
    card = body.locator(".fx", has=page.locator(".moved-tag"))
    tag, box = card.locator(".moved-tag").bounding_box(), card.bounding_box()
    assert tag["x"] >= box["x"] and tag["x"] + tag["width"] <= min(box["x"] + box["width"], 390)
    assert "rule points" in page.locator("#tab-1 .before-moves").text_content()
    page.context.close()
