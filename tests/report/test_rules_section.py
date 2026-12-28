"""The report's section listing every rule and its value (#195)."""

from __future__ import annotations

import re
from html import unescape

from terminliste.report.render import render_report
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.scoring.rule_list import build_rule_list
from terminliste.solvers.base import Candidate, SolverResult


def test_the_dialog_holds_the_whole_rule_list_closed(world, season, competitions, travel, tmp_path):
    constraints = build_constraints(world, season, competitions)
    ctx = EvalContext(world=world, season=season, travel=travel, detail=True)
    candidate = Candidate(matches=[], score=evaluate([], constraints, ctx), label="Option 1")
    result = SolverResult(candidates=[candidate], solver="test")

    page = render_report(world, season, result, tmp_path / "out.html").read_text(encoding="utf-8")

    section = re.search(r'<dialog class="rules-dialog"[^>]*>(.*?)</dialog>', page, re.S)
    assert section, "rules dialog missing or open by default"
    assert " open" not in section.group(0).split(">")[0]
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", section.group(1))).split())
    rules = build_rule_list(world, season)
    for part in rules.sections:
        for entry in part.entries:
            for value in (entry.title, entry.text, *entry.lines):
                assert " ".join(value.split()) in text
