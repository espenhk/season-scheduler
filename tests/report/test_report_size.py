"""A weight budget for the report page (#42), so it does not quietly grow back.

The 2026 season and the newest one are built for real (a one-second search is enough: the
page's size depends on the fixtures and their badges, not on how well they were placed) and
the pages measured.
The limits are a sanity ceiling against runaway growth, such as an accidental per-fixture
duplication, not a target. The owner set the byte limits on 28 Dec 2026 (#215); the figures
in brackets are from then:

    page          under 5 MB          (about 1.0 MB)
    gzipped       under 900 kB        (about 155 kB)
    live nodes    under 10,000        (about 6,800 desktop and 3,700 phone in the default view,
                                       8,700 in the busiest desktop view, the combined list)

The 2027 page, with many more possible dates, was about 1.16 MB, 174 kB gzipped, 8,100 nodes
by default and 9,400 in the combined list (#192).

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


@pytest.fixture(scope="module", params=SEASONS)
def season_page(request, tmp_path_factory):
    out = tmp_path_factory.mktemp("season")
    subprocess.run(
        [
            sys.executable,
            "cli.py",
            "generate",
            "--season",
            request.param,
            "--solver",
            "local",
            "--seed",
            "42",
            "--time-budget",
            "1",
            "--out",
            str(out),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return out / f"{request.param}.html"


def test_the_page_stays_under_its_byte_budget(season_page):
    assert season_page.stat().st_size < MAX_BYTES


def test_the_page_compresses_to_under_the_limit(season_page):
    assert len(gzip.compress(season_page.read_bytes())) < MAX_GZIP_BYTES


@pytest.mark.parametrize(
    "viewport", [{"width": 1280, "height": 900}, {"width": 390, "height": 844}]
)
def test_the_default_view_draws_fewer_than_ten_thousand_nodes(browser, season_page, viewport):
    page = browser.new_page(viewport=viewport)
    page.goto(season_page.as_uri())
    nodes = page.evaluate("document.querySelectorAll('*').length")
    page.close()
    assert nodes < MAX_NODES


def test_the_busiest_view_stays_under_the_node_limit(browser, season_page):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(season_page.as_uri())
    page.click('#panel-1 .view-btn[data-view="combined-list"]')
    nodes = page.evaluate("document.querySelectorAll('*').length")
    page.close()
    assert nodes < MAX_NODES
