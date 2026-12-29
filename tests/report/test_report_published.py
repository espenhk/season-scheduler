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
from report_support import open_summaries

import cli
from terminliste.external_schedule import ExternalScheduleError, load_schedule
from terminliste.model.loader import load_world
from terminliste.scoring.registry import rule_name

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
    buttons = re.findall(r'<button type="button" class="tab[^"]*".*?</button>', html, re.DOTALL)
    tabs = [re.search(r'class="([^"]*)"', button)[1] for button in buttons]
    assert tabs == ["tab", "tab", "tab tab-published"]
    last = buttons[-1]
    assert "comparison" in last and "top score" not in last
    table = html.split('id="compare-title"')[1].split("</table>")[0]
    cells = re.findall(rf'<td class="(cmp-cell[^"]*)" data-label="{LABELS[season]}">', table)
    assert cells and not any("is-best" in cell for cell in cells)
    assert f"Same date as in {LABELS[season]}" in table
    assert ("In its round window" in table) == (season == "2027")


def test_the_tab_says_why_it_scores_low_and_leaves_out_what_would_mislead(built, browser):
    season, out, with_list, _ = built
    option = with_list["options"][-1]
    page = browser.new_page()
    page.goto((out / f"{season}.html").as_uri())
    page.locator(".tab").last.click()
    open_summaries(page)
    panel = page.locator(".panel").last
    why = panel.locator(".why-low").inner_text()
    broken = [r for r in option["breakdown"] if r["kind"] == "hard" and r["count"]]
    assert f"This list breaks {option['hard_violations']}:" in why
    for row in broken:
        assert f"{rule_name(row['constraint'])} {row['count']}" in why
    assumed = option["published"].get("provisional_hard_violations")
    assert (f"{assumed} of the {option['hard_violations']} exist" in why) == bool(assumed)
    assert ("rest on days we assumed" in why) == (season == "2027")
    assert "Fix the broken rules" not in panel.locator(".how-scored").inner_html()
    assert panel.locator(".moves, .robustness").count() == 0
    assert "solver options only" in panel.locator(".published-note").inner_text()
    assert "robustness" not in option and option["move_alternatives"] == []
    page.close()


def test_a_published_list_that_fails_does_not_lose_the_run(monkeypatch, tmp_path, capsys):
    def broken(*_):
        raise RuntimeError("no such luck")

    monkeypatch.setattr(cli, "evaluate_baseline", broken)
    args = ["generate", "--season", "2027", "--iterations", "600", "--restarts", "2"]
    assert cli.main([*args, "--seed", "1", "--with-baseline", "--out", str(tmp_path)]) == 0
    assert "WARNING: the report has no published list: no such luck" in capsys.readouterr().err
    data = json.loads((tmp_path / "2027.json").read_text(encoding="utf-8"))
    assert data["options"] and all(o.get("solver") != "baseline" for o in data["options"])
    assert 'tab-published"' not in (tmp_path / "2027.html").read_text(encoding="utf-8")


def test_provisional_days_are_marked_in_every_view_and_export(built, browser):
    season, out, _, _ = built
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((out / f"{season}.html").as_uri())
    page.locator(".tab").last.click()
    open_summaries(page)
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

    # The export follows the club filter.
    panel.locator(".club-select").evaluate(
        "s => { s.value = ''; s.dispatchEvent(new Event('change')); }"
    )
    panel.locator(".export-toggle").click()
    with page.expect_download() as info:
        panel.locator(".export-csv").click()
    text = Path(info.value.path()).read_text(encoding="utf-8")
    assert info.value.suggested_filename.startswith(f"{season}-published-list")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert sum(row["provisional"] == "true" for row in rows) == (234 if marked else 0)
    # Scored again, the export gives the tab's figures (the sidecar beside it is not needed).
    exported = out / "exported.csv"
    exported.write_text(text, encoding="utf-8")
    scored = _run("score", str(exported), "--season", season, "--out", str(out / "scored.html"))
    option = built[2]["options"][-1]
    assert f"Soft score: {option['soft_total']:.1f}" in scored
    assert f"Score: {option['points']:.0f} / 100" in scored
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
    assert cli._find_baselines("2027") == []
    assert "no published list for season 2027" in capsys.readouterr().out
