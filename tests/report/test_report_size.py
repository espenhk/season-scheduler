"""A weight budget for the report page (#42), so it does not quietly grow back.

The 2026 season and the newest one are built for real (a one-second search is enough: the
page's size depends on the fixtures and their badges, not on how well they were placed), and the
newest one once more as a four-solver comparison (#230), each with the published list's
tab (#228), and the pages measured. The limits, in `terminliste/report/limits.py`, are a sanity ceiling
against runaway growth, such as an accidental per-fixture duplication, not a target.

Live nodes are counted for every option in its default view and in the busiest one, the
combined list, on desktop and phone (#223). Every tab is opened first, since an opened
option's panel stays in the DOM.

If one fails, look for markup repeated per fixture or per option before raising a limit.
"""

from __future__ import annotations

import gzip
import subprocess
import sys
from pathlib import Path

import pytest

from terminliste.model.loader import load_world
from terminliste.report.limits import MAX_BYTES, MAX_GZIP_BYTES, MAX_NODES

ROOT = Path(__file__).resolve().parents[2]
SEASONS = sorted({"2026", load_world(ROOT / "data").latest_season_id()})
VIEWPORTS = {"desktop": {"width": 1280, "height": 900}, "phone": {"width": 390, "height": 844}}
BUSIEST = "combined-list"
COUNT = "document.querySelectorAll('*').length"


# The four solvers' page, one option each. Local search stands in for each backend, under its
# name: the page's size does not depend on who placed the matches, and CI's report suite has no
# OR-Tools.
STUBBED = """
import sys, cli
real = cli.get_scheduler

class Stub:
    def __init__(self, name):
        self.name = name

    def solve(self, request):
        result = real("local").solve(request)
        result.solver = self.name
        return result

cli.get_scheduler = lambda name, _overrides=None: Stub(name)
sys.exit(cli.main(sys.argv[1:]))
"""


@pytest.fixture(
    scope="module",
    params=[(season, False) for season in SEASONS] + [(SEASONS[-1], True)],
    ids=[*SEASONS, f"{SEASONS[-1]}-four-solvers"],
)
def season_page(request, tmp_path_factory):
    season, compared = request.param
    out = tmp_path_factory.mktemp("season")
    command = ["-c", STUBBED] if compared else ["cli.py"]
    solvers = "local,cpsat,local+cpsat,alns" if compared else "local"
    subprocess.run(
        [
            sys.executable,
            *command,
            "generate",
            "--season",
            season,
            "--solver",
            solvers,
            "--seed",
            "42",
            "--time-budget",
            "1",
            # As the Pages build has it (#228).
            "--with-baseline",
            "--out",
            str(out),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return out / f"{season}.html"


def node_counts(browser, url: str) -> dict[tuple[int, str, str], int]:
    """Live nodes by (option, viewport, view)."""
    counts = {}
    for device, viewport in VIEWPORTS.items():
        page = browser.new_page(viewport=viewport)
        page.goto(url)
        tabs = page.locator(".tab")
        options = tabs.count()
        assert options > 1
        for i in range(options):
            tabs.nth(i).click()
        # The view carries over between tabs, so the default is read off the first load.
        default = "month-calendar" if device == "phone" else "by-competition"
        for i in range(options):
            tabs.nth(i).click()
            for view in (default, BUSIEST):
                page.click(f'#panel-{i + 1} .view-btn[data-view="{view}"]')
                shown = page.get_attribute(f"#panel-{i + 1}", "data-current-view")
                assert shown == view
                counts[i + 1, device, view] = page.evaluate(COUNT)
        page.close()
    return counts


def test_the_page_stays_under_its_byte_budget(season_page):
    assert season_page.stat().st_size < MAX_BYTES


def test_the_page_compresses_to_under_the_limit(season_page):
    assert len(gzip.compress(season_page.read_bytes())) < MAX_GZIP_BYTES


def test_every_option_stays_under_the_node_limit(browser, season_page):
    counts = node_counts(browser, season_page.as_uri())
    option, device, view = max(counts, key=counts.__getitem__)
    table = "\n".join(f"  option {o}, {d}, {v}: {n:,}" for (o, d, v), n in sorted(counts.items()))
    assert counts[option, device, view] < MAX_NODES, (
        f"season {season_page.stem}: option {option} in the {view} view ({device}) has "
        f"{counts[option, device, view]:,} nodes, limit {MAX_NODES:,}\n{table}"
    )
