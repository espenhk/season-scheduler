"""CP-SAT prices the off-day matches as the scorer does (#249)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import factories as f
import pytest

from terminliste.model.schema import RoundLayout
from terminliste.solvers import cpsat

cp_model = pytest.importorskip("ortools.sat.python.cp_model")

FRIDAY, SUNDAY, MONDAY = date(2026, 6, 5), date(2026, 6, 7), date(2026, 6, 8)


def test_the_best_round_has_one_friday_and_one_monday_match():
    comp = f.competition(
        "comp",
        [f"t{i}" for i in range(1, 9)],
        round_layout=RoundLayout(off_days={"friday": "19:00", "monday": "19:00"}),
        weights={"preferred_weekday": 4.0, "off_day_layout": 4.0},
    )
    model = cp_model.CpModel()
    placed, days, terms = [], {}, []
    for i in range(4):
        placed.append(
            SimpleNamespace(
                index=i,
                fixture=SimpleNamespace(competition_id="comp", round_index=0),
                flip_group=None,
                moved=False,
            )
        )
        days[i] = {d: model.NewBoolVar(f"d{i}_{d}") for d in (FRIDAY, SUNDAY, MONDAY)}
        model.AddExactlyOne(days[i].values())
        terms.append((cpsat._scaled(4.0), days[i][SUNDAY]))
    problem = SimpleNamespace(
        planned=[SimpleNamespace(competition=comp)],
        prices=SimpleNamespace(competition=lambda rule, c: c.weights[rule]),
    )

    cpsat._price_off_days(cp_model, problem, model, placed, days, terms)
    model.Maximize(sum(weight * var for weight, var in terms))
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL

    chosen = sorted(d for by_day in days.values() for d, v in by_day.items() if solver.Value(v))
    assert chosen == [FRIDAY, SUNDAY, SUNDAY, MONDAY]
    assert solver.ObjectiveValue() == cpsat._scaled(4.0) * 5
