"""The report's section listing every rule and its value (#195)."""

from __future__ import annotations

import re
from html import unescape

from terminliste.report.names import drop_later_editions
from terminliste.report.render import _within_year, render_report
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.rule_list import build_rule_list
from terminliste.solvers.base import Candidate, SolverResult


def test_the_whole_rule_list_is_in_the_page_folded(world, season, competitions, travel, tmp_path):
    constraints = build_constraints(world, season, competitions)
    ctx = EvalContext(world=world, season=season, travel=travel, detail=True)
    candidate = Candidate(matches=[], score=evaluate([], constraints, ctx), label="Option 1")
    result = SolverResult(candidates=[candidate], solver="test")

    page = render_report(world, season, result, tmp_path / "out.html").read_text(encoding="utf-8")

    section = re.search(r'<details class="rules-page">(.*?)</details>', page, re.S)
    assert section, "rules section missing or open by default"
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", section.group(1))).split())
    # The page lists the season's own calendar year only (#267).
    rules = build_rule_list(world, _within_year(season))
    for part in rules.sections:
        for entry in part.entries:
            for value in (entry.title, entry.text, *entry.lines):
                # An edition running into next year goes without its years (#272).
                shown = drop_later_editions(value, season.year)
                assert " ".join(shown.split()) in text
