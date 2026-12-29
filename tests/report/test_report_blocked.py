"""The month calendar greys the days a league cannot play, and says why on a tap (#274)."""

from __future__ import annotations

from datetime import date

import factories as f
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from report_support import _base_matches, _report_url, control_label  # noqa: E402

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
PLAIN = "2026-06-30"


@pytest.fixture(scope="module")
def blocked_url(tmp_path_factory):
    closures = {
        "start": date(2026, 5, 4),
        "global_blackouts": [
            DatedNote(date=date(2026, 5, 17), reason="Grunnlovsdagen — national day, no matches")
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
        "venue_blackouts": [VenueBlackout(venue="va", date=date(2026, 6, 26), reason="Concert")],
    }
    may = f.match("elite", "b_m", "opp_m", date(2026, 5, 9), "vb", round_index=2)
    return _report_url(tmp_path_factory, _base_matches() + [may], closures=closures)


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


def _halves(body, iso):
    return _cell(body, iso).evaluate("e => [e.dataset.left || '', e.dataset.right || '']")


def _painted(body, iso):
    """Whether each half of the cell draws a pattern."""
    return _cell(body, iso).evaluate(
        "e => ['::before', '::after'].map(p => getComputedStyle(e, p).backgroundImage !== 'none')"
    )


def _detail(body, iso):
    _cell(body, iso).click()
    return body.locator("#cal-day-detail")


def test_a_window_and_17_may_are_greyed_and_say_why(calendar):
    _, body = calendar
    for iso in (WINDOW, MAY17):
        assert _halves(body, iso) == ["shut", "shut"]
        assert _painted(body, iso)[0]
    assert _halves(body, PLAIN) == ["", ""]
    assert _painted(body, PLAIN) == [False, False]
    lines = _detail(body, WINDOW).locator(".day-block").all_inner_texts()
    assert lines == ["Blocked for elite and topp: FIFA international window"]
    lines = _detail(body, MAY17).locator(".day-block").all_inner_texts()
    assert lines == ["Blocked for elite and topp: Constitution Day"]


def test_a_one_league_block_greys_half_and_names_the_league(calendar):
    _, body = calendar
    assert _halves(body, ONE_LEAGUE) == ["shut", ""]
    assert _painted(body, ONE_LEAGUE) == [True, False]
    detail = _detail(body, ONE_LEAGUE)
    assert detail.locator(".day-block").all_inner_texts() == [
        "Blocked for elite: FIFA international window"
    ]


def test_a_day_before_the_season_is_dotted_not_hatched(calendar):
    _, body = calendar
    assert _halves(body, PRESEASON) == ["out", "out"]
    assert "outside the elite season" in _detail(body, PRESEASON).inner_text()


def test_a_closed_ground_is_listed_but_greys_nothing(calendar):
    _, body = calendar
    assert _halves(body, GROUND) == ["", ""]
    assert "closed: Concert" in _detail(body, GROUND).locator(".day-shut").inner_text()


def test_a_picked_club_is_greyed_when_its_ground_is_closed(calendar):
    page, body = calendar
    page.click("#panel-1 .filters-toggle")
    page.select_option("#panel-1 .club-select", "club_a")
    assert _halves(body, GROUND) == ["shut", "shut"]
    assert "home ground closed" in _detail(body, GROUND).inner_text()


def test_the_keyboard_opens_a_greyed_day_and_its_name_says_it_is_blocked(calendar):
    page, body = calendar
    day = _cell(body, ONE_LEAGUE)
    assert "Blocked for elite: FIFA international window" in control_label(day)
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
    _detail(body, ONE_LEAGUE)
    assert axe_api.Axe().run(page).response["violations"] == []
    # axe cannot see through a pattern, so the day number is held against the pattern's colours.
    ink, muted, *grounds = page.evaluate(
        """() => ['--ink', '--muted', '--shut-bg', '--shut-line', '--out-bg', '--out-dot'].map(
            v => getComputedStyle(document.documentElement).getPropertyValue(v).trim())"""
    )
    for ground in grounds:
        assert _contrast(ink, ground) >= 4.5, (ink, ground)
    for ground in grounds[:3]:
        assert _contrast(muted, ground) >= 4.0, (muted, ground)
    page.close()


def _contrast(a: str, b: str) -> float:
    def luminance(colour):
        parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)
