"""The report's section listing every rule and its value (#195)."""

from __future__ import annotations

import re
from html import unescape

from terminliste.report.render import render_report
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.rule_list import build_rule_list
from terminliste.solvers.base import Candidate, SolverResult


def test_the_section_shows_the_rule_list_folded(world, season, competitions, travel, tmp_path):
    constraints = build_constraints(world, season, competitions)
    ctx = EvalContext(world=world, season=season, travel=travel, detail=True)
    candidate = Candidate(matches=[], score=evaluate([], constraints, ctx), label="Option 1")
    result = SolverResult(candidates=[candidate], solver="test")

    page = render_report(world, season, result, tmp_path / "out.html").read_text(encoding="utf-8")

    section = re.search(r'<details class="rules-list">(.*?)</details>', page, re.S)
    assert section, "rules section missing or open by default"
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", section.group(1))).split())
    rules = build_rule_list(world, season)
    for part in rules.sections:
        for entry in part.entries:
            for value in (entry.title, entry.text, *entry.lines):
                assert " ".join(value.split()) in text
