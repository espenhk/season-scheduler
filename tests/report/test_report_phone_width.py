"""The report never scrolls sideways on a phone (#227): both real seasons, every option,
every view, with the folded sections opened.

Uses the browser fixtures of `conftest.py` and skips under the same conditions.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from report_support import STUBBED

sync_api = pytest.importorskip("playwright.sync_api")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WIDTHS = (360, 390, 430)
VIEWS = (
    "by-competition",
    "month-calendar",
    "combined-calendar",
    "combined-list",
    "club-timeline",
    "ground",
)

# The elements past the right edge (outermost only), and the boxes that scroll sideways themselves.
MEASURE = """() => {
  const width = document.documentElement.clientWidth;
  const name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.dataset.view ? '[' + e.dataset.view + ']' : '') +
    [...e.classList].map(c => '.' + c).join('');
  const path = e => [e.parentElement && e.parentElement.parentElement, e.parentElement, e]
    .filter(Boolean).map(name).join(' > ');
  // Clipped by a box that fits: an absolute element escapes boxes below its containing block.
  const contained = e => {
    let a = e;
    while (a && a !== document.body) {
      const position = getComputedStyle(a).position;
      if (position === 'fixed') return true;
      a = position === 'absolute' ? a.offsetParent : a.parentElement;
      if (a && a !== document.body && getComputedStyle(a).overflowX !== 'visible' &&
          a.getBoundingClientRect().right <= width + 0.5) return true;
    }
    return false;
  };
  const past = [], scrollers = [];
  for (const e of document.body.querySelectorAll('*')) {
    const box = e.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    const style = getComputedStyle(e);
    if (/auto|scroll/.test(style.overflowX) && e.scrollWidth > e.clientWidth + 1) scrollers.push(path(e));
    if (box.right <= width + 0.5 || contained(e)) continue;
    past.push(e);
  }
  const outer = past.filter(e => !past.includes(e.parentElement));
  return {
    overflow: document.documentElement.scrollWidth - width,
    past: outer.map(e => path(e) + ' (right ' + Math.round(e.getBoundingClientRect().right) + ')'),
    scrollers,
  };
}"""


def build_season_report(season: str, out: Path) -> str:
    """A quick real report of one season, several options from two solvers."""
    subprocess.run(
        [
            sys.executable,
            "cli.py",
            "generate",
            "--season",
            season,
            "--solver",
            "local",
            # Without OR-Tools the second solver shows its "unavailable" note instead.
            "--solver",
            "alns",
            "--iterations",
            "600",
            "--restarts",
            "2",
            "--top-n",
            "2",
            "--scenarios",
            "20",
            "--with-baseline",
            "--seed",
            "1",
            "--out",
            str(out),
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    )
    return (out / f"{season}.html").as_uri()


def _click_all(page, selector):
    page.evaluate("s => document.querySelectorAll(s).forEach(b => b.click())", selector)


def _open_details(page):
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")


def _first_visible(page, selector):
    return page.locator(selector).locator("visible=true").first


def _press(locator):
    # A script click: the walk is about width, and on a page that overflows a real one can miss.
    locator.evaluate("e => e.click()")


def _choose(select, value):
    # Set by script: on a phone the filters fold away between choices.
    select.evaluate(
        "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }", value
    )


def states(page):
    """Drives the page through what a reader can open, yielding a label for each state."""
    yield "opened"
    _open_details(page)
    yield "folded sections open"
    _press(page.locator(".rules-open"))
    yield "rules dialog"
    _press(page.locator(".rules-close"))
    for number in range(1, page.locator(".card .tab").count() + 1):
        _press(page.locator(f"#tab-{number}"))
        panel = f"#panel-{number}"
        _open_details(page)
        for view in VIEWS:
            label = f"option {number}, {view}"
            _choose(page.locator(f"{panel} .view-select"), view)
            body = f'{panel} .view-pane[data-view="{view}"]'
            _click_all(page, f"{panel} .round-toggle[aria-expanded=false]")
            _open_details(page)
            if view == "club-timeline":
                select = page.locator(f"{panel} .club-select")
                clubs = select.locator("option").evaluate_all(
                    "os => os.map(o => o.value).filter(Boolean)"
                )
                # Every club on the first option, the longest names matter; one on the rest.
                for club in clubs if number == 1 else clubs[:1]:
                    _choose(select, club)
                    _open_details(page)
                    yield f"{label}, {club}"
                _press(_first_visible(page, f"{body} .tl-main"))
                yield f"{label}, fixture detail"
                _choose(select, "")
                continue
            if view == "ground":
                _choose(page.locator(f"{body} .ground-select"), "lerkendal_stadion")
            elif view == "month-calendar":
                _press(page.locator(f"{body} .cal-day[data-date]").nth(2))
            elif view in ("by-competition", "combined-calendar"):
                main = _first_visible(page, f"{body} .fx-main")
                if main.count():
                    _press(main)
            yield label
        for toggle in ("filters-toggle", "legend-toggle", "export-toggle"):
            button = page.locator(f"{panel} .{toggle}")
            if button.is_visible():
                if button.get_attribute("aria-expanded") != "true":
                    _press(button)
                yield f"option {number}, {toggle}"
                _press(button)
        for kind in ("cup", "european"):
            button = page.locator(f'{panel} .kind-btn[data-kind="{kind}"]')
            if button.count():
                _press(button)
        yield f"option {number}, cup and European shown"
        # A rule in the lens, a match moved, and a tooltip: each adds content of its own.
        lens = page.locator(f"{panel} .lens-select")
        if lens.count():
            rule = lens.locator("option").nth(1).get_attribute("value")
            _choose(lens, rule)
            _open_details(page)
            yield f"option {number}, rule lens"
        _click_all(page, f"{panel} .move-box:not(:disabled):not(:checked)")
        _open_details(page)
        yield f"option {number}, matches moved"
        flag = _first_visible(page, f"{panel} .flag")
        if flag.count():
            _press(flag)
            yield f"option {number}, tooltip"
            page.keyboard.press("Escape")


def walk(browser, url, widths=WIDTHS):
    """Yields (width, state, measurement) for every state of the page at each width."""
    context = browser.new_context(
        viewport={"width": widths[0], "height": 844}, has_touch=True, is_mobile=True
    )
    page = context.new_page()
    page.goto(url)
    for state in states(page):
        for width in widths:
            page.set_viewport_size({"width": width, "height": 844})
            yield width, state, page.evaluate(MEASURE)
        page.set_viewport_size({"width": widths[0], "height": 844})
    context.close()


@pytest.fixture(scope="module", params=["2026", "2027"])
def season_url(request, tmp_path_factory):
    return build_season_report(request.param, tmp_path_factory.mktemp(f"width{request.param}"))


def test_the_page_never_scrolls_sideways_on_a_phone(browser, season_url):
    found = []
    for width, state, seen in walk(browser, season_url):
        if seen["overflow"] > 0 or seen["past"]:
            found.append(f"{width} px, {state}: +{seen['overflow']} px {seen['past'][:5]}")
        # Tables reflow into cards; only the dense week strip scrolls inside its own box.
        # The filter chips keep to one row and scroll in it (#283).
        boxed = [
            s for s in seen["scrollers"] if not s.endswith(("div.strip-cells", "div.bar-chips"))
        ]
        if boxed:
            found.append(f"{width} px, {state}: scrolls in a box {boxed[:5]}")
    assert not found, "\n".join(found[:40])


# The page's own controls, outside the sticky bar (its pills are 32 px, see test_report_polish.py)
# and as against links in running text and the badges and names inside a fixture card.
CONTROLS = (
    ".tab, summary, .move-btn, .dock button, .expand-all, .lens-link, .kind-hint-btn, "
    ".day-step button, .cmp-open, .month-pick select, .list-filter, .move-choice label, "
    ".view-pick select, .filters-toggle, .chip, .pop-wrap .bar-btn, .kind-btn"
)


def test_the_controls_take_a_thumb_on_a_phone(browser, season_url):
    context = browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
    )
    page = context.new_page()
    page.goto(season_url)
    small = set()
    for state in states(page):
        small.update(
            page.evaluate(
                """s => [...document.querySelectorAll(s)].filter(e => {
                    const box = e.getBoundingClientRect();
                    return box.width && getComputedStyle(e).visibility !== 'hidden' &&
                      (box.height < 43.5 || box.width < 43.5);
                }).map(e => e.tagName.toLowerCase() + '.' + e.className)""",
                CONTROLS,
            )
        )
        if state.startswith("option 2"):
            break
    context.close()
    assert not small, sorted(small)


@pytest.fixture(scope="module")
def five_tabs_url(tmp_path_factory) -> str:
    """Four solvers, one option each, and the published list: the most tabs a build has (#228)."""
    out = tmp_path_factory.mktemp("five-tabs")
    subprocess.run(
        [
            sys.executable,
            "-c",
            STUBBED,
            "generate",
            "--season",
            "2027",
            "--solver",
            "local,cpsat,local+cpsat,alns",
            "--iterations",
            "600",
            "--restarts",
            "2",
            "--seed",
            "1",
            "--with-baseline",
            "--out",
            str(out),
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    )
    return (out / "2027.html").as_uri()


# What sticks out of a card's button: anything drawn in it, or text wider than the button itself.
SPILLS = """() => [...document.querySelectorAll('.card .tab')].flatMap(tab => {
  const box = tab.getBoundingClientRect();
  const out = [...tab.querySelectorAll('*')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 1 && (r.left < box.left - 0.5 || r.right > box.right + 0.5);
  }).map(e => tab.id + ' ' + e.className + ' ' + e.textContent);
  return tab.scrollWidth > tab.clientWidth ? [...out, tab.id + ' text ' + tab.textContent] : out;
})"""


@pytest.mark.parametrize("width", WIDTHS)
def test_no_card_s_content_spills_out_of_it(browser, five_tabs_url, width):
    page = browser.new_page(viewport={"width": width, "height": 844})
    page.goto(five_tabs_url)
    tabs = page.locator(".card .tab")
    assert tabs.count() == 5
    for i in range(5):
        # The open tab is drawn differently, so each takes its turn.
        tabs.nth(i).click()
        assert page.evaluate(SPILLS) == []
    page.close()
