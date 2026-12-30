"""`evaluate` totals a schedule's soft score with `math.fsum`, exactly rounded (#154)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from terminliste.scoring.base import ConstraintResult, EvalContext, evaluate

_BENCH = Path(__file__).resolve().parents[2] / "scripts" / "bench_scoring.py"


class _Fixed:
    kind = "soft"
    weight = 1.0

    def __init__(self, total: float) -> None:
        self.id = f"fixed_{total}"
        self._total = total

    def evaluate(self, index, ctx) -> ConstraintResult:
        return ConstraintResult(self.id, "soft", self._total, 0)


def test_ten_tenths_total_exactly_one():
    # Naive left-to-right addition gives 0.9999999999999999.
    score = evaluate([], [_Fixed(0.1) for _ in range(10)], EvalContext(None, None, None))
    assert repr(score.soft_total) == "1.0"


def test_seeded_starting_schedule_total_to_full_precision():
    spec = importlib.util.spec_from_file_location("bench_scoring", _BENCH)
    bench = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("bench_scoring", bench)
    spec.loader.exec_module(bench)
    request, working, _, _ = bench.build_state(seed=3)
    score = evaluate([m.to_match() for m in working], request.constraints, request.ctx)
    assert repr(score.soft_total) == "1872.6638584414993"
