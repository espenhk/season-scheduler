"""The page explains a schedule (#272): one test per finding of the third UX review.

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

import re
from datetime import date

import factories as f
import pytest
from report_support import _world, open_summaries, press_view

from terminliste.model.schema import GlobalBlackoutRange
from terminliste.report.render import render_report
from terminliste.scenarios import RobustnessReport
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.hard import BlackoutDates
from terminliste.scoring.soft import ConsecutiveAwayDays, ConsecutiveHomeDays, PreferredWeekday
from terminliste.solvers.base import Candidate, SolverResult

pytest.importorskip("playwright.sync_api")

PRE_SEASON = date(2026, 4, 8)


def _robustness(share):
    return RobustnessReport(
        seed=1,
        requested=200,
        exhaustive=False,
        outcomes=200,
        feasible_share=share,
        expected_moves=3.0,
        max_moves=5,
        mean_points=70.0,
        min_points=20.0,
        base_points=80.0,
    )


@pytest.fixture(scope="module")
def explain_url(tmp_path_factory):
    world, season = _world()
    world.competitions["cup1"] = f.competition("cup1", [], format="cup")
    season = f.season(
        competitions=["elite", "topp"],
        global_blackout_ranges=[
            GlobalBlackoutRange(
                start=date(2026, 6, 15), end=date(2026, 6, 30), reason="Summer break (Eliteserien)"
            )
        ],
    )
    comps = [world.competition("elite"), world.competition("topp")]
    constraints = [
        BlackoutDates(),
        PreferredWeekday(competitions=comps),
        ConsecutiveHomeDays(competitions=comps),
        ConsecutiveAwayDays(competitions=comps),
    ]

    class Travel:
        def hours(self, a, b):
            return 1.0

    ctx = EvalContext(world=world, season=season, travel=Travel(), detail=True)
    paired = [
        f.match("elite", "a_m", "opp_m", date(2026, 6, 6), "va"),
        f.match("topp", "a_w", "opp_w", date(2026, 6, 7), "va"),
        f.match("elite", "b_m", "opp_m", date(2026, 7, 4), "vb", round_index=1),
    ]
    apart = [*paired[:1], f.match("topp", "a_w", "opp_w", date(2026, 6, 13), "va"), paired[2]]
    candidates = [
        Candidate(
            matches=matches,
            score=evaluate(matches, constraints, ctx),
            label=solver,
            solver=solver,
            robustness=_robustness(share),
        )
        for solver, matches, share in (("alns", paired, 0.78), ("cpsat", apart, 1.0))
    ]
    cup = f.cup_schedule(
        "cup1",
        [f.cup_placement("r1", {"a_m": PRE_SEASON}, round_name="Round 1")],
        competition_name="NM Cup 2026/27",
        competition_short_name="NM",
    )
    path = render_report(
        world,
        season,
        SolverResult(candidates=candidates, solver="alns + cpsat"),
        tmp_path_factory.mktemp("explain") / "report.html",
        cup_schedules=[cup],
    )
    return path.as_uri()


@pytest.fixture
def phone(browser, explain_url):
    context = browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, reduced_motion="reduce"
    )
    page = context.new_page()
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(explain_url)
    yield page
    assert problems == []
    context.close()


def test_options_are_titled_by_their_algorithm_and_never_by_code_name(phone):
    assert phone.locator(".card-name").all_inner_texts() == [
        "Fix-and-optimise (adaptive large neighbourhood search),",
        "Constraint programming (CP-SAT),",
    ]
    assert phone.locator(".dock-schedule").inner_text() == "Fix-and-optimise schedule ↓"
    assert phone.locator("#panel-1 .bar-opt").inner_text() == "Fix-and-optimise"
    open_summaries(phone)
    shown = phone.locator("body").inner_text() + phone.locator(".rules-page").text_content()
    found = re.search(r".{80}\b(alns|cpsat)\b.{80}", shown, re.S)
    assert not found, found and found[0]


def test_robustness_is_on_the_folded_card(phone):
    card = phone.locator(".card").first
    assert card.locator(".card-more").get_attribute("open") is None
    assert (
        "Still breaks no hard rule in about 78% of 200 sampled cup and European outcomes"
        in card.locator(".tab").inner_text()
    )


def test_each_count_on_a_card_says_out_of_how_many(phone):
    numbers = phone.locator(".card").first.locator(".card-number").all_inner_texts()
    assert [" ".join(n.split()).rstrip(",") for n in numbers] == [
        "33% on the preferred weekday (1 of 3 matches)",
        "1 back-to-back home days (2 of 3 home matches)",
        "0 paired away days within travel range",
    ]


def test_each_folded_card_says_in_words_what_it_wins_and_gives_up(phone):
    first, second = phone.locator(".card-summary").all_inner_texts()
    assert first.startswith("Highest score, with more back-to-back home days.")
    assert "Less sturdy against cup and European results than Constraint programming" in first
    assert "Gives up: fewer back-to-back home days." in second


@pytest.mark.parametrize("view", ["combined-calendar", "combined-list"])
def test_the_schedule_opens_at_the_league_with_earlier_ties_in_a_block_above(phone, view):
    press_view(phone, view)
    block = phone.locator("#panel-1 .preseason")
    text = " ".join(block.inner_text().split())
    assert "Before the league starts" in text and "it is not drawn yet" in text
    # The club by its full name, the competition in words, the date and the side.
    assert "Cup, men Round 1 Club A: Wed 8 Apr away" in text
    body = phone.locator(f'#panel-1 .view-pane[data-view="{view}"] .pane-body')
    assert body.locator('[data-competition="cup1"]').count() == 0
    assert block.bounding_box()["y"] < body.bounding_box()["y"]
    months = phone.eval_on_selector_all("#panel-1 .month-select option", "o => o.map(x => x.value)")
    assert "2026-04" not in months
    ids = phone.eval_on_selector_all("#panel-1 [id^='fx-']", "n => n.map(x => x.id)")
    assert len(ids) == len(set(ids))


def test_every_month_is_the_same_calendar_and_the_jump_lands_on_the_league(phone):
    press_view(phone, "month-calendar")
    assert phone.locator("#panel-1 .preseason").is_hidden()
    body = phone.locator('#panel-1 .view-pane[data-view="month-calendar"] .pane-body')
    months = body.locator(".month")
    assert months.locator("h3").all_inner_texts()[:2] == ["April 2026", "June 2026"]
    # April holds only a cup tie: the same head and week rows as the league's June.
    for month in (months.nth(0), months.nth(1)):
        assert month.locator(".month-grid-head span").count() == 7
        assert month.locator(".month-grid-row:not(.month-grid-head)").count() >= 5
        assert month.locator(".month-grid-row > .cal-day").count() % 7 == 0
    assert body.locator(f'button[data-date="{PRE_SEASON}"] .cal-comp').count() == 1
    phone.click(".dock-schedule")
    bar = phone.locator("#panel-1 .controls").bounding_box()
    june = months.nth(1).bounding_box()
    assert abs(june["y"] - (bar["y"] + bar["height"])) < 60


def test_views_that_keep_every_tie_have_no_block_above(phone):
    press_view(phone, "by-competition")
    assert phone.locator("#panel-1 .preseason").is_hidden()
    assert phone.locator('#panel-1 .view-pane[data-view="by-competition"] [data-uid]').count() == 4


def test_the_season_is_summed_up_by_month_with_breaks_and_double_headers(phone):
    table = phone.locator("#panel-1 .glance table")
    rows = [r.split() for r in table.locator("tbody tr, tfoot tr").all_inner_texts()]
    assert rows == [
        ["June", "1", "1", "1"],
        ["July", "1", "–", "–"],
        ["Season", "2", "1", "1"],
    ]
    assert "League rounds and home double-headers" in table.locator("caption").text_content()
    assert "15–30 Jun summer break" in phone.locator("#panel-1 .glance-breaks").inner_text()
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390


def test_the_rules_are_reached_by_section_and_every_pointer_leads_somewhere(phone):
    phone.click(".rules-open")
    dialog = phone.locator("#rules")
    jumps = dialog.locator(".rules-jump button").all_inner_texts()
    assert [j.split()[0] for j in jumps] == ["Hard", "Soft", "Calendar", "Fixed"]
    pointers = dialog.locator(".jump-link")
    assert pointers.count()
    for target in dialog.locator("[data-jump]").all():
        target.click()
        wanted = target.get_attribute("data-jump")
        assert phone.evaluate("document.activeElement.id") == wanted
        assert phone.locator(f"#{wanted}").is_visible()


def test_no_competition_is_named_by_a_later_year(phone):
    page_text = phone.locator("body").text_content()
    assert "NM Cup, next edition" in page_text
    assert "2026/27" not in phone.content()
