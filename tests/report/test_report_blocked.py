"""The month calendar greys the days no league can play, and says why on a tap (#274)."""

from __future__ import annotations

import re
from datetime import date

import factories as f
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from report_support import _base_matches, _report_url, _world, control_label  # noqa: E402

from terminliste.model.schema import (  # noqa: E402
    DatedNote,
    GlobalBlackoutRange,
    VenueBlackout,
)

WINDOW = "2026-06-23"  # both leagues, inside a FIFA window each
MAY17 = "2026-05-17"
ONE_LEAGUE = "2026-06-18"  # the men's window only
GROUND = "2026-06-26"
PRESEASON = "2026-05-02"
CUP_DAY = "2026-06-22"  # both leagues shut, a cup tie played
MATCH_DAY = "2026-06-13"  # shut for both leagues, yet an elite match is listed
BUSY = "2026-05-09"  # club A's ground is closed while others play in the elite
PLAIN = "2026-06-30"


@pytest.fixture(scope="module")
def blocked_url(tmp_path_factory):
    closures = {
        "start": date(2026, 5, 4),
        "global_blackouts": [
            DatedNote(date=date(2026, 5, 17), reason="Grunnlovsdagen — national day, no matches"),
            DatedNote(date=date(2026, 6, 13), reason="Julaften"),
        ],
        "global_blackout_ranges": [
            GlobalBlackoutRange(
                start=date(2026, 6, 18),
                end=date(2026, 6, 24),
                gender="men",
                reason="FIFA window (men)",
            ),
            GlobalBlackoutRange(
                start=date(2026, 6, 22),
                end=date(2026, 6, 24),
                gender="women",
                reason="FIFA window (women)",
            ),
        ],
        "venue_blackouts": [
            VenueBlackout(venue="va", date=day, reason="Concert")
            for day in (date(2026, 5, 9), date(2026, 6, 26))
        ],
    }
    may = f.match("elite", "b_m", "opp_m", date(2026, 5, 9), "vb", round_index=2)
    return _report_url(
        tmp_path_factory,
        _base_matches() + [may],
        closures=closures,
        world_season=_with_a_cup_only_club(),
        cup_dates={"a_m": date(2026, 6, 22), "c_m": date(2026, 6, 26)},
    )


def _with_a_cup_only_club():
    world, season = _world()
    team = f.team("c_m", "club_c", "va", gender="men")
    club = f.club("club_c", [team], color="#335577")
    return f.world(
        [*world.clubs.values(), club],
        list(world.venues.values()),
        list(world.competitions.values()),
    ), season


def _calendar(browser, url, scheme="light", width=390):
    page = browser.new_page(viewport={"width": width, "height": 844}, color_scheme=scheme)
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(url)
    button = page.locator('#panel-1 .view-btn[data-view="month-calendar"]')
    if button.get_attribute("aria-pressed") != "true":
        button.click()
    return page, page.locator('#panel-1 .view-pane[data-view="month-calendar"] .pane-body')


@pytest.fixture
def calendar(browser, blocked_url):
    page, body = _calendar(browser, blocked_url)
    yield page, body
    assert page.problems == []
    page.close()


def _cell(body, iso):
    return body.locator(f'.cal-day[data-date="{iso}"]')


def _greyed(body, iso):
    """Whether the cell is marked greyed and filled unlike a plain day."""
    fill = "e => getComputedStyle(e).backgroundColor"
    marked = _cell(body, iso).get_attribute("data-shut") is not None
    assert marked == (_cell(body, iso).evaluate(fill) != _cell(body, PLAIN).evaluate(fill))
    return marked


def _detail(body, iso):
    _cell(body, iso).click()
    return body.locator("#cal-day-detail")


def test_a_window_and_17_may_are_greyed_and_say_why(calendar):
    _, body = calendar
    for iso in (WINDOW, MAY17):
        assert _greyed(body, iso)
    lines = _detail(body, WINDOW).locator(".day-block").all_inner_texts()
    assert lines == ["Blocked for elite and topp: FIFA international window"]
    lines = _detail(body, MAY17).locator(".day-block").all_inner_texts()
    assert lines == ["Blocked for elite and topp: Constitution Day"]


def test_a_day_shut_for_one_league_is_not_greyed_but_says_so(calendar):
    _, body = calendar
    assert not _greyed(body, ONE_LEAGUE)
    assert "Blocked for elite" in control_label(_cell(body, ONE_LEAGUE))
    assert _detail(body, ONE_LEAGUE).locator(".day-block").all_inner_texts() == [
        "Blocked for elite: FIFA international window"
    ]


def test_a_day_before_the_season_is_greyed_like_any_other(calendar):
    _, body = calendar
    assert _greyed(body, PRESEASON)
    assert "outside the elite season" in _detail(body, PRESEASON).inner_text()


def test_a_greyed_day_still_shows_its_cup_tie(calendar):
    _, body = calendar
    assert _greyed(body, CUP_DAY)
    assert _cell(body, CUP_DAY).locator(".cal-dot").is_visible()


def test_a_closed_ground_is_listed_but_greys_nothing(calendar):
    _, body = calendar
    assert not _greyed(body, GROUND)
    assert "closed: Concert" in _detail(body, GROUND).locator(".day-shut").inner_text()


def _pick(page, control, value):
    toggle = page.locator("#panel-1 .filters-toggle")
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    page.select_option(f"#panel-1 {control}", value)


@pytest.mark.parametrize("iso", [GROUND, BUSY])
def test_a_picked_clubs_closed_ground_is_said_but_greys_nothing(calendar, iso):
    page, body = calendar
    assert not _greyed(body, iso)
    _pick(page, ".club-select", "club_a")
    assert not _greyed(body, iso)
    line = "No home match for Club A: ground closed (Concert)"
    assert line in control_label(_cell(body, iso))
    assert _detail(body, iso).locator(".day-block").all_inner_texts() == [line]


def test_a_listed_league_match_keeps_that_league_from_being_blocked(calendar):
    _, body = calendar
    assert not _greyed(body, MATCH_DAY)
    assert _detail(body, MATCH_DAY).locator(".day-block").all_inner_texts() == [
        "Blocked for topp: Christmas Eve"
    ]


def test_a_club_without_a_league_team_has_no_league_to_block(calendar):
    page, body = calendar
    _pick(page, ".club-select", "club_c")
    assert body.locator(".cal-day[data-shut]").count() == 0
    assert "Blocked for" not in body.inner_html()


def test_the_men_and_women_filter_narrows_the_leagues_that_count(calendar):
    page, body = calendar
    _pick(page, ".club-select", "club_a")
    page.click('#panel-1 .gender-btn[data-gender="men"]')
    assert _greyed(body, ONE_LEAGUE)


def test_the_keyboard_opens_a_greyed_day_and_its_name_says_it_is_blocked(calendar):
    page, body = calendar
    day = _cell(body, WINDOW)
    assert "Blocked for elite and topp: FIFA international window" in control_label(day)
    day.focus()
    page.keyboard.press("Enter")
    assert "Blocked for elite" in body.locator("#cal-day-detail .day-block").inner_text()
    assert "Blocked for elite" in body.locator('[role="status"]').inner_text()
    page.keyboard.press("Space")
    assert body.locator("#cal-day-detail").count() == 0


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_greyed_days_pass_axe_and_keep_their_numbers_readable(browser, blocked_url, scheme):
    axe_api = pytest.importorskip("axe_playwright_python.sync_playwright")
    page, body = _calendar(browser, blocked_url, scheme)
    _detail(body, CUP_DAY)
    assert axe_api.Axe().run(page).response["violations"] == []
    # Every piece of text on every greyed day, against the fill actually painted behind it.
    pairs = body.evaluate(
        """root => {
          const pairs = [];
          root.querySelectorAll('.cal-day[data-shut]').forEach(cell => {
            cell.querySelectorAll('*').forEach(node => {
              const text = [...node.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
              if (!text || node.closest('.day-desc') || !node.getClientRects().length) return;
              let back = node;
              while (getComputedStyle(back).backgroundColor === 'rgba(0, 0, 0, 0)') back = back.parentElement;
              pairs.push([getComputedStyle(node).color, getComputedStyle(back).backgroundColor]);
            });
          });
          return pairs;
        }"""
    )
    assert pairs
    for ink, fill in pairs:
        assert _contrast(ink, fill) >= 4.5, (ink, fill)
    page.close()


def _contrast(a: str, b: str) -> float:
    def luminance(colour):
        rgba = [float(part) for part in re.findall(r"[\d.]+", colour)]
        assert len(rgba) == 3 or rgba[3] == 1, colour  # a see-through colour would need blending
        parts = [value / 255 for value in rgba[:3]]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)
