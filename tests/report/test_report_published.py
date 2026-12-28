"""The published fixture list as the report's last, unranked option (#228)."""

from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

import cli
from terminliste.external_schedule import ExternalScheduleError, load_schedule
from terminliste.model.loader import load_world

ROOT = Path(__file__).resolve().parents[2]
BASELINES = ROOT / "baselines"
SEASONS = ("2026", "2027")
LABELS = {"2026": "Played season", "2027": "NFF published list"}


def _run(*args: str) -> str:
    done = subprocess.run(
        [sys.executable, "cli.py", *args], cwd=ROOT, capture_output=True, text=True
    )
    # `score` exits 2 for a schedule that breaks a hard rule, as both lists do.
    assert done.returncode in (0, 2), done.stderr
    return done.stdout


def _generate(season: str, out: Path, *extra: str) -> dict:
    _run(
        "generate",
        "--season",
        season,
        "--iterations",
        "600",
        "--restarts",
        "2",
        "--top-n",
        "2",
        "--scenarios",
        "10",
        "--seed",
        "1",
        "--out",
        str(out),
        *extra,
    )
    return json.loads((out / f"{season}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module", params=SEASONS)
def built(request, tmp_path_factory):
    season = request.param
    out = tmp_path_factory.mktemp(f"with-{season}")
    with_list = _generate(season, out, "--with-baseline")
    without = _generate(season, tmp_path_factory.mktemp(f"without-{season}"))
    return season, out, with_list, without


def _committed(season: str) -> dict:
    path = BASELINES / "reports" / f"eliteserien_toppserien_{season}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_solver_options_are_the_same_with_and_without_it(built):
    _, _, with_list, without = built
    extra = with_list["options"].pop()
    try:
        for data in (with_list, without):
            del data["elapsed_s"], data["generated_at"]
        assert json.dumps(with_list) == json.dumps(without)
    finally:
        with_list["options"].append(extra)


def test_its_totals_are_the_committed_report_s_and_score_s(built):
    season, _, with_list, _ = built
    option, report = with_list["options"][-1], _committed(season)
    assert (option["label"], option["solver"]) == (LABELS[season], "baseline")
    for key in ("points", "hard_violations", "soft_total"):
        assert option[key] == report[key]
    assert sorted(option["breakdown"], key=lambda r: r["constraint"]) == report["breakdown"]
    for key in (
        "provisional_matches",
        "provisional_hard_violations",
        "soft_total_on_published_days",
    ):
        assert option["published"].get(key) == report.get(key)
    assert sum(bool(m.get("provisional")) for m in option["matches"]) == report.get(
        "provisional_matches", 0
    )

    path = BASELINES / "sources" / f"eliteserien_toppserien_{season}.csv"
    scored = _run("score", str(path), "--season", season, "--out", str(built[1] / "scored.html"))
    assert f"Soft score: {option['soft_total']:.1f}" in scored
    assert f"Score: {option['points']:.0f} / 100" in scored
    assert f"{option['hard_violations']} hard rule violation(s)" in scored


def test_it_is_the_last_tab_and_never_best(built):
    season, out, _, _ = built
    html = (out / f"{season}.html").read_text(encoding="utf-8")
    tabs = re.findall(r'<button class="(tab[^"]*)" role="tab".*?</button>', html, re.DOTALL)
    assert tabs == ["tab", "tab", "tab tab-published"]
    last = re.findall(r'<button class="tab[^"]*" role="tab".*?</button>', html, re.DOTALL)[-1]
    assert "comparison" in last and "top score" not in last
    table = html.split('id="compare-title"')[1].split("</table>")[0]
    cells = re.findall(rf'<td class="(cmp-cell[^"]*)" data-label="{LABELS[season]}">', table)
    assert cells and not any("is-best" in cell for cell in cells)
    assert f"Same date as in {LABELS[season]}" in table
    assert ("In its round window" in table) == (season == "2027")


def test_provisional_days_are_marked_in_every_view_and_export(built, browser):
    season, out, _, _ = built
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((out / f"{season}.html").as_uri())
    page.locator(".tab").last.click()
    panel = page.locator(".panel").last
    assert "for comparison, not a solver result" in panel.locator(".published-note").inner_text()
    marked = season == "2027"
    for view in ("by-competition", "combined-calendar", "combined-list", "month-calendar"):
        panel.locator(f'.view-btn[data-view="{view}"]').click()
        # Rounds build their fixtures when opened.
        page.evaluate(
            "() => document.querySelectorAll('.round-toggle[aria-expanded=false]')"
            ".forEach(b => b.click())"
        )
        mark = ".cal-prov" if view == "month-calendar" else ".prov-tag"
        assert (panel.locator(mark).count() > 0) == marked, view
    panel.locator('.view-btn[data-view="club-timeline"]').click()
    panel.locator(".tl-club-btn").first.click()
    assert (panel.locator(".prov-tag").count() > 0) == marked

    panel.locator(".export-toggle").click()
    with page.expect_download() as info:
        panel.locator(".export-csv").click()
    text = Path(info.value.path()).read_text(encoding="utf-8")
    assert info.value.suggested_filename.startswith(f"{season}-published-list")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert ("provisional" in rows[0]) == marked
    with page.expect_download() as info:
        panel.locator(".export-ics").click()
    assert ("(day assumed)" in Path(info.value.path()).read_text(encoding="utf-8")) == marked
    assert not errors
    page.close()


def test_a_report_s_published_option_cannot_be_planning_input(built):
    season, out, with_list, _ = built
    with pytest.raises(ExternalScheduleError):
        load_schedule(
            out / f"{season}.json",
            load_world(ROOT / "data").for_season(season),
            option=with_list["options"][-1]["label"],
        )


def test_a_season_without_a_published_list_says_so(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "BASELINE_SOURCES", tmp_path)
    assert cli._baselines_or_exit("2027") == []
    assert "no published list for season 2027" in capsys.readouterr().out
