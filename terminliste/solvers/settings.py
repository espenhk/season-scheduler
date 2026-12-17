"""Tuning values of each solver backend, in one frozen object per backend (#98).

The values are the ones the solvers shipped with; the grid-search rig (#125)
sweeps them by field name through `from_overrides`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields, replace
from typing import Any, Self


class _Overridable:
    @classmethod
    def from_overrides(cls, overrides: dict[str, Any] | None = None) -> Self:
        """The defaults with `overrides` applied; an unknown field name is an error."""
        overrides = overrides or {}
        known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        unknown = sorted(set(overrides) - known)
        if unknown:
            raise ValueError(
                f"unknown {cls.__name__} field(s) {', '.join(unknown)} — expected {', '.join(sorted(known))}"
            )
        return replace(cls(), **overrides)  # type: ignore[type-var]


@dataclass(frozen=True)
class LocalSearchSettings(_Overridable):
    restarts: int = 4
    start_temperature: float = 0.5
    end_temperature: float = 0.05
    polish_fraction: float = 0.25
    polish_end_temperature: float = 0.01


@dataclass(frozen=True)
class CpSatSettings(_Overridable):
    workers: int = max(1, os.cpu_count() or 1)
    # Share of rounds a later pass may leave in an earlier pass's slot, and of a
    # round's matches it may leave on an earlier pass's day.
    slot_reuse_share: float = 0.8
    max_level_two_retries: int = 6
    max_coverage_repairs: int = 8
    repair_budget_share: float = 0.2
    first_solve_share: float = 0.4
    shrink_budget_share: float = 0.25
    level_one_budget_share: float = 0.3
    restore_reserve_share: float = 0.1
    # The least time a pass is worth starting with: each level's solve gets a second.
    min_pass_budget_s: float = 2.0
    pass_count_slack: float = 0.05
    # What the model charges for steering that is not a scorer rule, in points
    # (soft weights come from the request's constraints instead) (#90).
    slot_drift_price: float = 0.3
    extra_slot_price: float = 2.0
    exposed_day_price: float = 1.0
    no_escape_price: float = 30.0
    # Well above any real soft weight, so a relaxed `min_rest_days` is only
    # traded away when the model has no legal alternative.
    min_rest_relax_price: float = 500.0
