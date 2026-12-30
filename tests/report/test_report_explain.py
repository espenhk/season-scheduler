"""The page explains a schedule (#272): one test per finding of the third UX review.

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

import re
from datetime import date

import factories as f
import pytest
from report_support import _world, open_summaries, press_view

from terminliste.model.calendar import build_calendar
from terminliste.model.schema import GlobalBlackoutRange
from terminliste.report.render import possible_pairs, render_report
from terminliste.scenarios import RobustnessReport
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.hard import BlackoutDates
from terminliste.scoring.soft import ConsecutiveAwayDays, ConsecutiveHomeDays, PreferredWeekday
from terminliste.slot_planner import plan_slots
from terminliste.solvers.base import Candidate, Note, SolverResult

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
            slot_plans=plan_slots(world, season, comps, build_calendar(world, season)),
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
        SolverResult(
            candidates=candidates,
            solver="alns + cpsat",
            notes=[
                Note("alns: 400 sub-solves", "info"),
                Note(
                    "local+cpsat: cpsat level 1 (rounds -> slots), then local+cpsat again", "info"
                ),
            ],
        ),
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
    generated = phone.locator("details.generation").text_content()
    assert "Slots of Fix-and-optimise" in generated and "CP-SAT level 1" in generated
    found = re.search(r".{0,80}\b(alns|cpsat)\b.{0,80}", shown + generated, re.S)
    assert not found, found and found[0]
    # One name per algorithm, the card's.
    assert "Local search + CP-SAT" not in shown + generated


def test_robustness_is_on_each_folded_card_once(phone):
    first, second = phone.locator(".card").all()
    assert first.locator(".card-more").get_attribute("open") is None
    assert "Still so in about 78% of 200 cup/Europe outcomes" in first.inner_text()
    assert "Still so in all 200 sampled cup/Europe outcomes" in second.inner_text()
    assert first.inner_text().count("outcomes") == 1


def _counts(box):
    return [" ".join(n.split()).strip(", ") for n in box.locator(".card-number").all_inner_texts()]


def test_the_chosen_card_shows_its_counts_and_the_others_keep_them_under_more(phone):
    first, second = phone.locator(".card").all()
    assert _counts(first.locator(".tab")) == [
        "33% on their planned days (1 of 3)",
        "1 of 1 possible back-to-back home days",
        "0 of 0 possible paired away days within travel range",
    ]
    assert second.locator(".tab .card-numbers").is_hidden()
    second.locator(".card-more summary").click()
    assert "0 of 1 possible back-to-back home days" in _counts(second.locator(".card-more"))
    second.locator(".tab").click()
    assert second.locator(".tab .card-numbers").is_visible()
    assert second.locator(".card-more .card-numbers").is_hidden()
    assert first.locator(".tab .card-numbers").is_hidden()


def test_possible_days_count_only_clubs_with_a_men_s_and_a_women_s_team_playing():
    world, _ = _world()
    matches = [
        f.match("elite", "a_m", "opp_m", date(2026, 6, 6), "va"),
        f.match("elite", "a_m", "b_m", date(2026, 6, 13), "va", round_index=1),
        f.match("topp", "a_w", "opp_w", date(2026, 6, 7), "va"),
        f.match("topp", "opp_w", "a_w", date(2026, 6, 14), "vc", round_index=1),
    ]
    # Club A has two home games for its men and one for its women; club B has only a
    # men's team in these matches, so it adds nothing.
    assert possible_pairs(world, matches, "home_team") == 1
    assert possible_pairs(world, matches, "away_team") == 0
    b_only_women = f.match("topp", "b_w", "opp_w", date(2026, 6, 20), "vb", round_index=2)
    assert possible_pairs(world, [*matches, b_only_women], "home_team") == 1
    # Club B's women are only at home, so there is still no away pair to be had for it.
    assert possible_pairs(world, [*matches, b_only_women], "away_team") == 0


def test_each_folded_card_says_in_at_most_two_sentences_what_is_better_and_worse(phone):
    first, second = phone.locator(".card-summary").all_inner_texts()
    assert first == "Better: more back-to-back home days."
    assert second == "Worse: fewer back-to-back home days."


@pytest.mark.parametrize("view", ["combined-calendar", "combined-list"])
def test_the_schedule_opens_at_the_league_with_earlier_ties_in_a_block_above(phone, view):
    press_view(phone, view)
    block = phone.locator("#panel-1 .preseason")
    text = " ".join(block.inner_text().split())
    assert "Before the league starts" in text and "not drawn yet" in text
    # The club by its full name, the competition in words, the date and the side.
    assert "Cup, men Round 1 · Club A: Wed 8 Apr away" in text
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
    assert body.locator(".month > h3").all_inner_texts()[:2] == ["April 2026", "June 2026"]
    # April holds only a cup tie: the same head and week rows as the league's June.
    for month in (months.nth(0), months.nth(1)):
        assert month.locator(".month-grid-head span").count() == 7
        assert month.locator(".month-grid-row:not(.month-grid-head)").count() >= 5
        assert month.locator(".month-grid-row > .cal-day").count() % 7 == 0
    assert body.locator(f'button[data-date="{PRE_SEASON}"] .cal-comp').count() == 1
    june_day = body.locator('button[data-date="2026-06-06"] .cal-value')
    assert june_day.is_hidden()
    phone.click(".dock-schedule")
    bar = phone.locator("#panel-1 .controls").bounding_box()
    june = months.nth(1).bounding_box()
    assert abs(june["y"] - (bar["y"] + bar["height"])) < 60
    key = months.nth(1).locator(".month-key")
    assert "? only if a team advances" in key.inner_text() and key.is_visible()
    phone.locator("#panel-1 .points-box").check()
    assert june_day.is_visible()


def test_a_big_round_before_the_league_folds_its_clubs(browser, tmp_path):
    world, season = _world()
    teams = [t for t in world.teams if t.endswith(("_m", "_w"))]
    cup = f.cup_schedule(
        "cup1",
        [f.cup_placement("r1", dict.fromkeys(teams, PRE_SEASON), round_name="Round 1")],
        competition_name="NM Cup",
        competition_short_name="NM",
    )
    ctx = EvalContext(world=world, season=season, travel=None, detail=True)
    matches = [f.match("elite", "a_m", "opp_m", date(2026, 6, 6), "va")]
    candidate = Candidate(matches=matches, score=evaluate(matches, [], ctx), label="Option 1")
    path = render_report(
        world,
        season,
        SolverResult(candidates=[candidate], solver="test"),
        tmp_path / "report.html",
        cup_schedules=[cup],
    )
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(path.as_uri())
    press_view(page, "combined-calendar")
    block = page.locator("#panel-1 .preseason")
    assert f"{len(teams)} clubs: Wed 8 Apr" in block.locator("summary").inner_text()
    assert block.locator("[data-uid]").count() == len(teams)
    assert block.locator(".pre-team").first.is_hidden()
    block.locator("summary").click()
    assert block.locator(".pre-team").first.is_visible()
    page.close()


def test_the_way_to_the_schedule_is_short(phone):
    # The season table is one tap away rather than ahead of the schedule.
    assert phone.locator("#panel-1 .glance table").is_hidden()
    assert phone.locator(".card").nth(1).bounding_box()["height"] < 230


def test_views_that_keep_every_tie_have_no_block_above(phone):
    press_view(phone, "by-competition")
    assert phone.locator("#panel-1 .preseason").is_hidden()
    assert phone.locator('#panel-1 .view-pane[data-view="by-competition"] [data-uid]').count() == 4


def test_the_season_is_summed_up_by_month_with_breaks_and_double_headers(phone):
    phone.locator("#panel-1 .glance > summary").click()
    table = phone.locator("#panel-1 .glance table")
    rows = [r.split() for r in table.locator("tbody tr, tfoot tr").all_inner_texts()]
    assert rows == [
        ["Jun", "1", "1", "1"],
        ["Jul", "1", "–", "–"],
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


def test_the_comparison_is_one_tap_from_under_the_cards(phone):
    assert phone.locator("details.compare").get_attribute("open") is None
    phone.click(".compare-open")
    assert phone.locator("details.compare").get_attribute("open") is not None
    assert 0 <= phone.locator("details.compare").bounding_box()["y"] < 200


def test_a_phone_says_when_the_schedule_was_solved_at_the_top(phone):
    assert re.search(r"solved \d{1,2} \w{3} \d{4}", phone.locator("header").inner_text())
    assert phone.locator("header .made").first.is_hidden()


@pytest.mark.parametrize("width", [320, 360, 390])
def test_the_season_table_breaks_no_word(phone, width):
    phone.set_viewport_size({"width": width, "height": 844})
    phone.locator("#panel-1 .glance > summary").click()
    broken = phone.evaluate(
        """() => {
          const broken = [];
          for (const cell of document.querySelectorAll('.panel:not([hidden]) .glance-table th, .panel:not([hidden]) .glance-table td')) {
            const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
            for (let node; (node = walker.nextNode());) {
              if (node.parentElement.closest('.sr-only')) continue;
              for (const word of node.textContent.matchAll(/[^\\s-]+/g)) {
                const range = document.createRange();
                range.setStart(node, word.index);
                range.setEnd(node, word.index + word[0].length);
                if (range.getClientRects().length > 1) broken.push(word[0]);
              }
            }
          }
          return broken;
        }"""
    )
    assert broken == []
    assert phone.evaluate("document.documentElement.scrollWidth") <= width


def test_a_days_name_gives_its_rule_points_only_while_they_are_shown(phone):
    press_view(phone, "month-calendar")
    day = phone.locator('#panel-1 button[data-date="2026-06-06"]')
    assert "pts" not in day.aria_snapshot()
    phone.locator("#panel-1 .points-box").check()
    assert "pts" in day.aria_snapshot()
