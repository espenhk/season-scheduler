"""Small visual details of the report page (#166): each is a computed style or a head tag, so
only a real browser sees it. Drives the same small world as the other report page tests."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from report_support import _base_matches, _report_url  # noqa: E402

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def _open(browser, url, viewport, scheme="light", view=None):
    page = browser.new_page(viewport=viewport, color_scheme=scheme)
    page.goto(url)
    if view:
        page.select_option(".view-select", f"{view}")
    return page


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_footer_link_uses_the_theme_ink_colour(browser, report_url, scheme):
    page = _open(browser, report_url, DESKTOP, scheme)
    colours = page.evaluate(
        """() => {
          const probe = document.createElement('span');
          probe.style.color = 'var(--ink)';
          document.body.appendChild(probe);
          return [getComputedStyle(document.querySelector('footer a')).color, getComputedStyle(probe).color];
        }"""
    )
    page.close()
    assert colours[0] == colours[1]


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_calendar_net_figures_are_readable(browser, report_url, viewport):
    page = _open(browser, report_url, viewport, view="month-calendar")
    sizes = page.evaluate(
        "() => [...document.querySelectorAll('.cal-value')].map(e => parseFloat(getComputedStyle(e).fontSize))"
    )
    page.close()
    assert sizes
    assert min(sizes) >= 11


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_phone_toolbar_pills_are_tall_enough_to_tap(browser, report_url, scheme):
    page = _open(browser, report_url, PHONE, scheme)
    heights = page.evaluate(
        """() => [...document.querySelectorAll('.controls .bar-btn, .controls .view-pick select, .pop-wrap .bar-btn')]
          .filter(e => e.offsetParent).map(e => e.getBoundingClientRect().height)"""
    )
    page.close()
    assert len(heights) >= 3
    assert min(heights) >= 32


def test_a_round_scrolled_to_clears_the_sticky_competition_header(browser, report_url):
    page = _open(browser, report_url, DESKTOP, view="by-competition")
    gap = page.evaluate(
        """() => {
          document.body.style.paddingBottom = '4000px'; // room to scroll a round to the top
          const round = document.querySelector('.view-pane[data-view="by-competition"] .round');
          round.scrollIntoView({ block: 'start', behavior: 'instant' });
          const head = round.closest('.comp').querySelector(':scope > summary');
          return round.getBoundingClientRect().top - head.getBoundingClientRect().bottom;
        }"""
    )
    page.close()
    assert gap >= 0


def test_head_names_the_page_and_its_theme_colours(browser, report_url):
    page = _open(browser, report_url, DESKTOP)
    head = page.evaluate(
        """() => ({
          canonical: document.querySelector('link[rel=canonical]')?.href,
          ogUrl: document.querySelector('meta[property="og:url"]')?.content,
          themes: [...document.querySelectorAll('meta[name=theme-color]')].map(m => [m.media, m.content]),
        })"""
    )
    page.close()
    assert head["canonical"] == head["ogUrl"]
    assert head["canonical"].startswith("https://") and head["canonical"].endswith("/")
    assert dict(head["themes"]) == {
        "(prefers-color-scheme: light)": "#f7f7f5",
        "(prefers-color-scheme: dark)": "#141413",
    }


def test_print_starts_the_fixtures_on_a_new_page_and_repeats_table_headers(browser, report_url):
    page = _open(browser, report_url, DESKTOP, view="combined-list")
    page.emulate_media(media="print")
    styles = page.evaluate(
        """() => ({
          before: getComputedStyle(document.querySelector('.panel:not([hidden]) .controls')).breakBefore,
          thead: getComputedStyle(document.querySelector('.view-pane[data-view="combined-list"] thead')).display,
        })"""
    )
    page.close()
    assert styles == {"before": "page", "thead": "table-header-group"}


def test_the_coverage_notes_are_folded_on_screen_and_printed_in_full(browser, tmp_path_factory):
    url = _report_url(tmp_path_factory, _base_matches(), warnings=["a coverage gap"])
    page = _open(browser, url, DESKTOP)
    note = page.get_by_text("a coverage gap")
    on_screen = note.is_visible()
    page.emulate_media(media="print")
    printed = note.is_visible()
    page.close()
    assert (on_screen, printed) == (False, True)
