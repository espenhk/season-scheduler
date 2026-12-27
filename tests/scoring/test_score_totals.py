"""`evaluate` totals a schedule's soft score the same on every Python version (#154).

The builtin `sum` of floats is compensated from Python 3.12, so a plain `sum`
of the per-rule totals differs from 3.11 in the last bit; `evaluate` uses
`math.fsum`. Full-precision pins below were taken on 3.11.18, 3.12.3 and
3.13.18; CI runs one interpreter, so they hold on the others by construction
of `fsum`, not by CI.
"""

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
    # Plain `sum` gives 0.9999999999999999 on 3.11 and 1.0 on 3.12+.
    score = evaluate([], [_Fixed(0.1) for _ in range(10)], EvalContext(None, None, None))
    assert repr(score.soft_total) == "1.0"


def test_seeded_starting_schedule_total_to_full_precision():
    spec = importlib.util.spec_from_file_location("bench_scoring", _BENCH)
    bench = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("bench_scoring", bench)
    spec.loader.exec_module(bench)
    request, working, _, _ = bench.build_state(seed=3)
    score = evaluate([m.to_match() for m in working], request.constraints, request.ctx)
    assert repr(score.soft_total) == "1694.5621642827243"
