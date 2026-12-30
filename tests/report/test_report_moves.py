"""Fallback moves in the report: the contingency table's rows and the page's move
badges, tooltips and ghost fixtures."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

import factories as f
import pytest
from report_support import _FixedTravel, _world, control_label, set_filter

from terminliste.contingency import ContingencyPlan, ContingencyPlanner, Fallback
from terminliste.report.contingency_view import (
    MoveIndex,
    contingency_view,
    moves_wire,
    notice_view,
    reach_phrase,
    shift_text,
)
from terminliste.report.render import render_report
from terminliste.scoring.base import EvalContext, ScheduleIndex, evaluate
from terminliste.scoring.soft import ExpectedDisruption
from terminliste.solvers.base import Candidate, SolverResult

SAT = date(2026, 6, 6)
THU = date(2026, 6, 4)
NODE = "a_m/uefa/q3"


def _commitments():
    return f.commitment_set(
        f.commitment(
            "a_m",
            THU,
            hard=False,
            probability=0.5,
            source="uefa",
            label="UEFA Champions League: Matchday 1",
            node_id=NODE,
        ),
    )


def _matches():
    return [
        f.match("elite", "a_m", "opp_m", SAT, "va", kickoff_time="18:00"),
        f.match("topp", "b_w", "opp_w", SAT, "vb"),
    ]


def _plan_for(world, season, matches, commitments):
    planner = ContingencyPlanner(
        world, season, [world.competition("elite"), world.competition("topp")], commitments
    )
    return planner, planner.analyse(ScheduleIndex(matches)).plan


# -- view data -------------------------------------------------------------------


def test_trigger_wording_and_shift_text():
    assert (
        reach_phrase("UEFA Champions League: Matchday 3")
        == "the UEFA Champions League league phase"
    )
    assert reach_phrase("NM Cupen 2026/27 (menn): Round 3") == "round 3 of NM Cupen 2026/27 (menn)"
    assert (
        reach_phrase("NM Cupen 2025/26 (menn): Quarter-final")
        == "the quarter-final of NM Cupen 2025/26 (menn)"
    )
    assert reach_phrase("UEFA Conference League: Third qualifying round (first leg)") == (
        "the third qualifying round of UEFA Conference League"
    )
    assert shift_text(-1) == "−1 day" and shift_text(2) == "+2 days" and shift_text(1) == "+1 day"


def test_a_match_gets_one_row_per_destination_with_its_triggers_as_chips():
    world, season = _world()
    commitments = _commitments()
    match = f.match("elite", "a_m", "opp_m", SAT, "va", kickoff_time="18:00")
    plan = ContingencyPlan(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "va", "18:00", (NODE,), "same_slot")}
    )

    view = contingency_view(world, plan, [match], commitments)

    assert view["moves"] == 1
    (row,) = view["rows"]
    assert (row["from"], row["to"], row["shift"], row["kind"]) == (
        "Sat 6 Jun",
        "Fri 5 Jun",
        "−1 day",
        "same round, another day",
    )
    assert row["triggers"] == [
        {
            "round": "UEFA Champions League league phase",
            "teams": [{"team": world.team_label("a_m"), "pct": "50%"}],
        }
    ]
    assert row["key"] == "elite-2026-06-06-a_m-opp_m"


def test_triggers_leading_to_the_same_day_combine_into_one_destination_with_the_planners_probability():
    world, season = _world()
    other = "a_m/uefa/q4"
    commitments = f.commitment_set(
        f.commitment(
            "a_m",
            THU,
            hard=False,
            probability=0.5,
            source="uefa",
            label="UEFA Europa League: Matchday 1",
            node_id=NODE,
        ),
        f.commitment(
            "a_m",
            date(2026, 6, 8),
            hard=False,
            probability=0.25,
            source="uefa",
            label="UEFA Conference League: Matchday 1",
            node_id=other,
        ),
    )
    match = f.match("elite", "a_m", "opp_m", SAT, "va")
    plan = ContingencyPlan(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "va", None, (NODE, other), "same_slot")}
    )

    index = MoveIndex(world, plan, [match], commitments)
    triggers, wire = moves_wire(index)

    (dest,) = wire[match.key]["g"]
    assert dest["p"] == 63  # 62.5, halves up
    assert [t[0] for t in dest["t"]] == [0, 1]
    # Each trigger is dated by the commitment nearest the match, which is what forces the move.
    assert [t[1] for t in dest["t"]] == ["2026-06-04", "2026-06-08"]
    assert [team for team, _ in triggers] == [world.team_label("a_m")] * 2
    assert "k" in dest and "h" not in dest and "v" not in dest
    assert len(contingency_view(world, plan, [match], commitments, index)["rows"]) == 1


def test_different_destinations_under_different_triggers_are_separate_rows_and_wire_entries():
    world, season = _world()
    other = "a_m/uefa/q4"
    commitments = f.commitment_set(
        f.commitment(
            "a_m",
            THU,
            hard=False,
            probability=0.5,
            source="uefa",
            label="UEFA Europa League: Matchday 1",
            node_id=NODE,
        ),
        f.commitment(
            "a_m",
            date(2026, 6, 8),
            hard=False,
            probability=0.25,
            source="uefa",
            label="UEFA Conference League: Matchday 1",
            node_id=other,
        ),
    )
    match = f.match("elite", "a_m", "opp_m", SAT, "va", kickoff_time="18:00")

    class Split(ContingencyPlan):
        def moves(self, matches):
            from terminliste.contingency import ContingencyMove

            return [
                ContingencyMove(match.key, NODE, SAT, date(2026, 6, 5), "same_slot"),
                ContingencyMove(match.key, other, SAT, date(2026, 6, 9), "next_free_slot"),
            ]

    plan = Split(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "vc", "20:00", (NODE, other), "same_slot")}
    )

    view = contingency_view(world, plan, [match], commitments)
    _, wire = moves_wire(MoveIndex(world, plan, [match], commitments))

    assert [(r["to"], r["shift"], r["kind"]) for r in view["rows"]] == [
        ("Fri 5 Jun", "−1 day", "same round, another day"),
        ("Tue 9 Jun", "+3 days", "next free slot"),
    ]
    assert view["moves"] == 1
    assert [(d["d"], d["k"], d["p"]) for d in wire[match.key]["g"]] == [
        ("2026-06-05", 0, 50),
        ("2026-06-09", 2, 25),
    ]
    # Kickoff and ground are sent only because they differ from the match's own.
    assert wire[match.key]["g"][0]["h"] == "20:00" and wire[match.key]["g"][0]["v"] == "vc"


def test_an_uncovered_match_keeps_its_triggers_and_is_listed_without_a_row():
    world, season = _world()
    commitments = _commitments()
    matches = _matches()
    key = matches[0].key
    plan = ContingencyPlan(uncovered=[key], uncovered_triggers={key: (NODE,)})

    view = contingency_view(world, plan, matches, commitments)
    _, wire = moves_wire(MoveIndex(world, plan, matches, commitments))

    assert view["rows"] == [] and view["moves"] == 0 and len(view["uncovered"]) == 1
    assert wire[key]["x"] == {"t": [[0, "2026-06-04"]], "p": 50}


def test_the_planner_records_what_exposes_a_match_it_finds_no_fallback_for():
    world, season = _world()
    league = world.competition("elite")
    final = f.match("elite", "a_m", "opp_m", SAT, "va", round_index=league.rounds - 1)

    _, plan = _plan_for(world, season, [final], _commitments())

    assert plan.uncovered == [final.key]
    assert plan.uncovered_triggers == {final.key: (NODE,)}


# -- the page ----------------------------------------------------------------------

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def moves_url(tmp_path_factory):
    world, season = _world()
    commitments = _commitments()
    matches = _matches()
    comps = [world.competition("elite"), world.competition("topp")]
    planner, plan = _plan_for(world, season, matches, commitments)
    assert matches[0].key in plan.fallbacks
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    score = evaluate(matches, [ExpectedDisruption(planner=planner)], ctx)
    candidate = Candidate(matches=matches, score=score, label="Option 1", contingency_plan=plan)
    path = render_report(
        world,
        season,
        SolverResult(candidates=[candidate], solver="test"),
        tmp_path_factory.mktemp("moves") / "report.html",
        commitments=commitments,
    )
    return path.as_uri(), plan.fallbacks[matches[0].key].date, comps


@pytest.fixture
def page(browser, moves_url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.problems = []
    page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(moves_url[0])
    yield page
    assert page.problems == []
    page.close()


def _day(iso):
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def test_the_badge_names_the_destination_and_the_chance(page, moves_url):
    badge = page.locator("#panel-1 .flag-move").first
    assert badge.inner_text() == f"{_day(moves_url[1].isoformat())} · 50%"
    label = badge.get_attribute("aria-label")
    assert label.startswith(badge.inner_text()) and "may move to" in label
    assert badge.get_attribute("data-rule") == "expected_disruption"


def test_the_badge_tooltip_is_a_from_to_card_with_its_trigger_and_chance(page):
    page.locator("#panel-1 .flag-move").first.hover()
    tip = page.locator("#flag-tooltip")
    tip.wait_for(state="visible")
    text = " ".join(tip.inner_text().split())
    assert text.startswith("May move · ")
    assert "NOW" in text and "IF MOVED" in text and "18:00" in text
    assert "same round, another day" in text
    assert "If " in text and "reaches the UEFA Champions League league phase" in text
    assert "plays Thu 4 Jun" in text
    assert "50% chance · −1.5 pts expected" in text or re.search(
        r"50% chance · −\d\.\d pts expected", text
    )
    assert "highlight this match" in text


def test_a_ghost_stands_on_the_destination_day_and_is_not_counted(page, moves_url):
    dest = moves_url[1].isoformat()
    page.select_option("#panel-1 .view-select", "by-competition")
    block = page.locator(
        "#panel-1 .view-pane[data-view='by-competition'] .round", has=page.locator(".fx-ghost")
    )
    ghost = block.locator(".fx-ghost")
    assert ghost.count() == 1 and ghost.get_attribute("data-uid") is None
    assert "may move here from Sat 6 Jun" in ghost.inner_text()
    assert any(text.startswith(_day(dest)) for text in block.locator(".day-head").all_inner_texts())
    # Ghosts are no fixture: the round still counts its real games only.
    assert block.locator("[data-uid]").count() == len(block.locator(".fx").all())
    assert "1 game" in block.locator(".rsum").inner_text()


def test_the_ghost_follows_the_filters_of_its_match(page):
    ghosts = "#panel-1 .view-pane[data-view='by-competition'] .fx-ghost"
    set_filter(page, "#panel-1 .club-select", "club_b")
    page.select_option("#panel-1 .view-select", "by-competition")
    assert page.locator(ghosts).count() == 0
    set_filter(page, "#panel-1 .club-select", "club_a")
    page.select_option("#panel-1 .view-select", "by-competition")
    assert page.locator(ghosts).count() == 1
    assert "1 of 2 fixtures shown" in page.locator("#panel-1 .lens-count").inner_text()


def test_clicking_the_badge_flashes_the_match_and_its_ghost(page):
    page.locator("#panel-1 .flag-move").first.click()
    assert page.locator("#panel-1 .flash").count() == 2
    assert page.input_value("#panel-1 .lens-select") == "expected_disruption"


def test_clicking_a_ghost_finds_its_match(page):
    page.locator("#panel-1 .fx-ghost .ghost-main").first.click()
    assert page.locator("#panel-1 .fx.flash").count() == 1


def test_the_month_calendar_marks_the_destination_day_and_lists_the_ghost(page, moves_url):
    dest = moves_url[1].isoformat()
    page.select_option("#panel-1 .view-select", "month-calendar")
    body = page.locator('#panel-1 .view-pane[data-view="month-calendar"] .pane-body')
    cell = body.locator(f'.cal-day[data-date="{dest}"]')
    assert cell.locator(".cal-move").count() == 1
    assert "may move here" in control_label(cell)
    assert body.locator(f'.cal-day[data-date="{SAT.isoformat()}"] .cal-move').count() == 0
    cell.click()
    assert body.locator(".day-detail .fx-ghost").count() == 1
    assert body.locator(".day-detail [data-uid]").count() == len(
        body.locator(".day-detail .day-row").all()
    )


def test_the_contingency_table_links_to_the_match_in_the_calendar(page, moves_url):
    page.locator("#panel-1 .summary-block > summary").click()
    page.locator("#panel-1 details.contingency > summary").click()
    row = page.locator("#panel-1 .contingency-table tbody tr").first
    cells = [c.strip() for c in row.locator("td").all_inner_texts()]
    assert cells[1] == "Sat 6 Jun" and cells[2] == _day(moves_url[1].isoformat())
    assert cells[3] in ("−1 day", "+1 day") or re.fullmatch(r"[+−]\d+ days?", cells[3])
    assert "50%" in cells[4] and cells[5] == "same round, another day"
    row.locator("a.cont-link").click()
    page.wait_for_function("document.querySelector('#panel-1 .fx.flash')")
    assert page.locator("#panel-1 .fx.flash").count() == 1


@pytest.fixture(scope="module")
def uncovered_url(tmp_path_factory):
    world, season = _world()
    commitments = _commitments()
    final = f.match(
        "elite", "a_m", "opp_m", SAT, "va", round_index=world.competition("elite").rounds - 1
    )
    planner, plan = _plan_for(world, season, [final], commitments)
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    score = evaluate([final], [ExpectedDisruption(planner=planner)], ctx)
    candidate = Candidate(matches=[final], score=score, label="Option 1", contingency_plan=plan)
    path = render_report(
        world,
        season,
        SolverResult(candidates=[candidate], solver="test"),
        tmp_path_factory.mktemp("uncovered") / "report.html",
        commitments=commitments,
    )
    return path.as_uri()


def test_a_match_with_no_fallback_says_so_on_its_badge_and_in_its_tooltip(browser, uncovered_url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(uncovered_url)
    badge = page.locator("#panel-1 .flag-nofallback").first
    assert badge.inner_text() == "no fallback"
    assert "no fallback date" in badge.get_attribute("aria-label")
    assert page.locator("#panel-1 .fx-ghost").count() == 0
    badge.hover()
    page.locator("#flag-tooltip").wait_for(state="visible")
    assert page.locator("#flag-tooltip").inner_text().startswith("No fallback")
    page.close()


def test_percentages_round_halves_up_in_the_table_and_the_wire_alike():
    world, season = _world()
    commitments = f.commitment_set(
        f.commitment(
            "a_m",
            THU,
            hard=False,
            probability=0.125,
            source="uefa",
            label="UEFA Europa League: Matchday 1",
            node_id=NODE,
        ),
    )
    match = f.match("elite", "a_m", "opp_m", SAT, "va")
    plan = ContingencyPlan(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "va", None, (NODE,), "same_slot")}
    )
    index = MoveIndex(world, plan, [match], commitments)

    row = contingency_view(world, plan, [match], commitments, index)["rows"][0]
    _, wire = moves_wire(index)

    assert row["triggers"][0]["teams"][0]["pct"] == "13%" and wire[match.key]["g"][0]["p"] == 13


def test_a_fallback_without_a_kickoff_is_told_apart_from_one_that_keeps_it():
    world, season = _world()
    match = f.match("elite", "a_m", "opp_m", SAT, "va", kickoff_time="18:00")
    unset = ContingencyPlan(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "va", None, (NODE,), "same_slot")}
    )
    kept = ContingencyPlan(
        fallbacks={match.key: Fallback(date(2026, 6, 5), "va", "18:00", (NODE,), "same_slot")}
    )

    assert (
        moves_wire(MoveIndex(world, unset, [match], _commitments()))[1][match.key]["g"][0]["h"]
        == ""
    )
    assert (
        "h" not in moves_wire(MoveIndex(world, kept, [match], _commitments()))[1][match.key]["g"][0]
    )


@pytest.fixture(scope="module")
def next_week_url(tmp_path_factory):
    # Saturday 6 June may move to Monday 8 June, the next ISO week; the original has a kickoff, the fallback none.
    world, season = _world()
    matches = _matches()
    plan = ContingencyPlan(
        fallbacks={
            matches[0].key: Fallback(date(2026, 6, 8), "va", None, (NODE,), "next_free_slot")
        }
    )
    ctx = EvalContext(world=world, season=season, travel=_FixedTravel(), detail=True)
    candidate = Candidate(
        matches=matches, score=evaluate(matches, [], ctx), label="Option 1", contingency_plan=plan
    )
    path = render_report(
        world,
        season,
        SolverResult(candidates=[candidate], solver="test"),
        tmp_path_factory.mktemp("nextweek") / "report.html",
        commitments=_commitments(),
    )
    return path.as_uri()


def test_the_week_view_puts_a_ghost_in_the_week_of_its_destination(browser, next_week_url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(next_week_url)
    page.select_option("#panel-1 .view-select", "combined-calendar")
    weeks = page.locator('#panel-1 .view-pane[data-view="combined-calendar"] .round')
    assert weeks.count() == 2
    assert weeks.nth(0).locator(".fx-ghost").count() == 0 and "Week 23" in weeks.nth(0).inner_text()
    ghost = weeks.nth(1).locator(".fx-ghost")
    assert "Week 24" in weeks.nth(1).inner_text() and ghost.count() == 1
    assert "Mon 8 Jun" in weeks.nth(1).locator(".day-head").inner_text()
    # Cards in this view carry their competition's tag, and so does the ghost; no kickoff is set to show.
    assert ghost.locator(".comp-tag").count() == 1 and ghost.locator(".d").count() == 0
    page.close()


def test_a_row_says_when_the_move_is_known_and_the_option_how_much_notice_that_is():
    matches = _matches()
    world, season = _world()
    commitments = f.commitment_set(*(replace(c, known_on=date(2026, 5, 1)) for c in _commitments()))
    _, plan = _plan_for(world, season, matches, commitments)

    rows = contingency_view(world, plan, matches, commitments)["rows"]
    notice = notice_view(plan, matches)

    assert rows and {row["known"] for row in rows} == {"Fri 1 May"}
    assert notice["dated"] == notice["moves"] == len(plan.fallbacks)
    assert notice["warning"]["min"].endswith(" days")
