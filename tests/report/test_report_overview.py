"""The overview cards, the ground view and the way from a match to a rule's value (#234).

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

from datetime import date

import pytest
from report_support import _base_matches, _report_url, set_filter

from terminliste.model.schema import GlobalBlackoutRange, VenueBlackout, VenueBlackoutRange

pytest.importorskip("playwright.sync_api")

PAIR = "consecutive_home_days"


@pytest.fixture(scope="module")
def closed_url(tmp_path_factory):
    # Club B's ground is closed on the day of its one match, and club A's for a concert.
    return _report_url(
        tmp_path_factory,
        _base_matches(),
        closures={
            "venue_blackouts": [
                VenueBlackout(venue="vb", date=date(2026, 6, 13), reason="Pitch relaid")
            ],
            "global_blackout_ranges": [
                GlobalBlackoutRange(
                    start=date(2026, 7, 1),
                    end=date(2026, 7, 10),
                    reason="World Cup break",
                    competitions=["topp"],
                )
            ],
            "venue_blackout_ranges": [
                VenueBlackoutRange(
                    venue="va", start=date(2026, 6, 20), end=date(2026, 6, 22), reason="Concert"
                )
            ],
        },
    )


def _open(browser, url, width=1280, **context):
    page = browser.new_page(
        viewport={"width": width, "height": 900}, reduced_motion="reduce", **context
    )
    page.problems = []
    page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(url)
    return page


@pytest.fixture
def page(browser, closed_url):
    page = _open(browser, closed_url)
    yield page
    assert page.problems == []
    page.close()


def _ground(page, venue):
    page.select_option("#panel-1 .view-select", "ground")
    page.select_option("#panel-1 .ground-select", venue)
    return page.locator("#panel-1 .ground-row")


def _dialog_entry(page, rule):
    assert page.locator("dialog.rules-dialog").evaluate("d => d.open")
    entry = page.locator(f"#rule-{rule}")
    assert entry.evaluate("e => e === document.activeElement")
    return entry


def test_a_card_picks_its_option_and_the_dock_opens_its_schedule(page):
    cards = page.locator(".card")
    assert cards.count() == 2
    cards.first.locator(".card-more > summary").click()
    assert "Cup and European outcomes: not computed" in cards.first.inner_text()
    cards.nth(1).locator(".tab").click()
    assert page.get_attribute("#tab-2", "aria-pressed") == "true"
    assert page.evaluate("window.scrollY") < 200  # choosing does not move the page
    assert page.locator(".dock-schedule").inner_text() == "Option 2 schedule ↓"
    page.click(".dock-schedule")
    # Scrolled to the schedule: the bar is near the top, as far as the short page allows.
    assert page.locator("#panel-2 .controls").bounding_box()["y"] < 120
    assert page.evaluate("document.activeElement.value") == "combined-calendar"


def test_the_ground_view_lists_matches_beside_the_days_the_ground_is_closed(page):
    rows = _ground(page, "va")
    text = [" ".join(row.split()) for row in rows.all_inner_texts()]
    concert = next(row for row in text if "Concert" in row)
    assert "Sat 20 Jun – Mon 22 Jun" in concert and "Closed:" in concert
    # League matches of both of club A's teams, though the filters would hide one.
    assert sum("Club A" in row for row in text) >= 2
    assert page.locator("#panel-1 .ground-clash").count() == 0


def test_a_match_on_a_closed_day_is_marked_as_a_collision(page):
    rows = _ground(page, "vb")
    assert "Pitch relaid" in " ".join(rows.all_inner_texts())
    clash = page.locator("#panel-1 .ground-clash")
    assert clash.count() == 1 and "the ground is closed this day" in clash.inner_text()


def test_the_ground_follows_the_club_and_the_link_brings_both_back(page):
    set_filter(page, "#panel-1 .club-select", "club_b")
    page.select_option("#panel-1 .view-select", "ground")
    assert page.input_value("#panel-1 .ground-select") == "vb"
    page.select_option("#panel-1 .ground-select", "va")
    set_filter(page, '#panel-1 .gender-btn[data-gender="women"]')
    url = page.url
    assert "view=ground" in url and "ground=va" in url and "gender=women" in url
    page.goto("about:blank")
    page.goto(url)
    assert page.input_value("#panel-1 .ground-select") == "va"
    assert page.input_value("#panel-1 .club-select") == "club_b"
    assert page.get_attribute('#panel-1 .gender-btn[data-gender="women"]', "aria-pressed") == "true"


def test_a_link_naming_a_team_still_picks_its_side(browser, closed_url):
    page = _open(browser, closed_url + "#option=1&view=combined-list&club=club_a&team=a_w")
    assert page.get_attribute('#panel-1 .gender-btn[data-gender="women"]', "aria-pressed") == "true"
    assert page.problems == []
    page.close()


def test_a_desktops_rules_button_opens_at_the_highlighted_rule(page):
    set_filter(page, "#panel-1 .lens-select", PAIR)
    page.click(".rules-open")
    _dialog_entry(page, PAIR)


def test_a_badge_leads_to_its_rules_value_and_the_rule_back_to_its_matches(page):
    page.select_option("#panel-1 .view-select", "combined-list")
    page.locator(f'#panel-1 .fx-table .flag[data-rule="{PAIR}"]').first.click()
    page.locator("#panel-1 .lens-caption .value-link").click()
    entry = _dialog_entry(page, PAIR)
    assert "point" in entry.inner_text()
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.classList.contains('value-link')")

    page.click("#panel-1 .lens-clear")
    page.click(".rules-open")
    entry = page.locator(f"#rule-{PAIR}")
    entry.locator(".lens-link").click()
    assert not page.locator("dialog.rules-dialog").evaluate("d => d.open")
    assert page.input_value("#panel-1 .lens-select") == PAIR
    assert page.locator("#panel-1 .lens-clear").inner_text().startswith("Rule: ")
    assert page.locator("#panel-1 .view-pane:not([hidden]) .lens-hit").count() > 0


def test_a_rule_figure_and_a_card_detail_link_to_the_rule(page):
    page.click(".compare > summary")
    page.click(f'.compare a.rule-link[href="#rule-{PAIR}"]')
    _dialog_entry(page, PAIR)
    page.click(".rules-close")
    page.locator("#panel-1 .view-pane:not([hidden]) .fx .fx-main").first.click()
    page.locator(f'#panel-1 .detail-rules a[href="#rule-{PAIR}"]').click()
    _dialog_entry(page, PAIR)


def test_the_rules_button_is_on_screen_wherever_the_reader_is(browser, closed_url):
    page = _open(browser, closed_url, width=390, has_touch=True)
    for scroll in (0, 100000):
        page.evaluate(f"window.scrollTo(0, {scroll})")
        box = page.locator(".rules-open").bounding_box()
        assert box["height"] >= 44 and 0 <= box["y"] <= 900 - box["height"]
    assert page.problems == []
    page.close()


def test_the_bar_targets_are_full_size_on_a_phone_with_the_filters_open(browser, closed_url):
    page = _open(browser, closed_url, width=390, has_touch=True)
    closed = page.locator("#panel-1 .controls").bounding_box()["height"]
    page.evaluate("document.querySelector('#panel-1 .controls').scrollIntoView()")
    page.click("#panel-1 .filters-toggle")
    heights = page.evaluate(
        """[...document.querySelectorAll('#panel-1 .controls :is(button, select, a, .lens-only)')]
           .filter(e => e.offsetParent && !e.closest('.legend-panel, .export-panel'))
           .map(e => e.getBoundingClientRect().height)"""
    )
    assert heights and min(heights) >= 43.5
    assert page.locator("#panel-1 .controls").bounding_box()["height"] == closed
    page.close()


def test_a_break_for_one_league_names_it(page):
    rows = _ground(page, "va")
    text = [" ".join(row.split()) for row in rows.all_inner_texts()]
    closed = next(row for row in text if "World Cup break" in row)
    assert "No topp matches anywhere:" in closed and "No league matches" not in closed


def test_showing_a_rules_matches_goes_to_the_first_of_them(page):
    page.click(".rules-open")
    page.locator(f"#rule-{PAIR} .lens-link").click()
    flashed = page.locator("#panel-1 .view-pane:not([hidden]) .flash").first
    flashed.wait_for()
    assert "lens-hit" in flashed.get_attribute("class")
    assert f"rule={PAIR}" in page.url


def test_the_rules_are_in_the_page_between_uses_of_the_dialog(page):
    body = "document.querySelector('.rules-body').parentElement.className"
    assert page.evaluate(body) == "rules-page"
    page.click(".rules-open")
    assert page.evaluate(body) == "rules-dialog"
    page.keyboard.press("Escape")
    page.wait_for_function(f"() => {body} === 'rules-page'")


@pytest.mark.parametrize(
    "width,height,most", [(390, 844, 111), (601, 900, 116), (844, 390, 111), (768, 1024, 111)]
)
def test_a_club_and_a_rule_add_one_chip_row_to_the_bar(browser, closed_url, width, height, most):
    page = _open(browser, closed_url, width=width, has_touch=True)
    page.set_viewport_size({"width": width, "height": height})
    bare = page.locator("#panel-1 .controls").bounding_box()["height"]
    assert bare <= most
    page.goto(closed_url + f"#option=1&view=combined-list&club=club_a&rule={PAIR}")
    page.reload()
    assert page.locator("#panel-1 .filters-toggle").inner_text() == "Filters · 2"
    assert page.locator("#panel-1 .controls").bounding_box()["height"] <= bare + 50
    # The corner button is the way to the highlighted rule's value.
    page.click(".rules-open")
    _dialog_entry(page, PAIR)
    assert page.problems == []
    page.close()
