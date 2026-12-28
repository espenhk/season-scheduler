"""The landing page in a browser (#248): the report's colours in both themes, nothing wider
than a phone, and links that take a thumb and a keyboard."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")

from terminliste.model.loader import load_world  # noqa: E402
from terminliste.report.landing import render_landing  # noqa: E402

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}


@pytest.fixture(scope="module")
def landing_url(tmp_path_factory, request):
    root = request.config.rootpath
    world = load_world(root / "data")
    site = tmp_path_factory.mktemp("site")
    seasons = sorted(world.seasons, reverse=True)
    for season in seasons:
        (site / season).mkdir()
        data = {
            "generated_at": "2026-12-28T10:05:00+00:00",
            "solver": "local,alns",
            "options": [{"points": 81.0, "hard_violations": 0}] * 3,
        }
        (site / season / f"{season}.json").write_text(json.dumps(data), encoding="utf-8")
    return render_landing(world, site, seasons).as_uri()


@pytest.mark.parametrize("width", [360, 390, 430, 1280])
def test_nothing_is_wider_than_the_screen(browser, landing_url, width):
    page = browser.new_page(viewport={"width": width, "height": 844})
    page.goto(landing_url)
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    page.close()
    assert overflow <= 0


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_every_link_takes_a_thumb(browser, landing_url, viewport):
    page = browser.new_page(viewport=viewport)
    page.goto(landing_url)
    sizes = page.evaluate(
        """() => [...document.querySelectorAll('a')].map(a => {
          const box = a.getBoundingClientRect();
          return [a.textContent.trim(), box.width, box.height];
        })"""
    )
    page.close()
    assert sizes
    assert not [s for s in sizes if s[1] < 43.5 or s[2] < 43.5]


def test_the_keyboard_reaches_every_link_and_shows_where_it_is(browser, landing_url):
    page = browser.new_page(viewport=DESKTOP)
    page.goto(landing_url)
    links = page.locator("a")
    for index in range(links.count()):
        page.keyboard.press("Tab")
        assert links.nth(index).evaluate("a => a === document.activeElement")
        assert links.nth(index).evaluate("a => getComputedStyle(a).outlineStyle") == "solid"
    page.close()


def test_the_whole_card_opens_its_report(browser, landing_url):
    page = browser.new_page(viewport=DESKTOP)
    page.goto(landing_url)
    hit = page.evaluate(
        """() => {
          const card = document.querySelector('.card');
          const at = e => {
            const box = e.getBoundingClientRect();
            return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
          };
          const [primary, data] = card.querySelectorAll('a');
          return [at(card.querySelector('h2')) === primary, at(data) === data];
        }"""
    )
    page.close()
    assert hit == [True, True]


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_it_takes_the_report_colours(browser, landing_url, report_url, scheme):
    seen = []
    for url in (landing_url, report_url):
        page = browser.new_page(viewport=DESKTOP, color_scheme=scheme)
        page.goto(url)
        seen.append(
            page.evaluate(
                """() => ['body', 'h1'].map(s => {
                  const style = getComputedStyle(document.querySelector(s));
                  return [style.color, style.backgroundColor, style.fontFamily, style.fontSize];
                })"""
            )
        )
        page.close()
    assert seen[0] == seen[1]


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_text_has_contrast(browser, landing_url, scheme):
    axe = pytest.importorskip("axe_playwright_python.sync_playwright")
    page = browser.new_page(viewport=PHONE, color_scheme=scheme)
    page.goto(landing_url)
    found = axe.Axe().run(page).response["violations"]
    page.close()
    assert not found, [v["id"] for v in found]
