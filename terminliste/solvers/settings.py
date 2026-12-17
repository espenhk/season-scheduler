"""Tuning values of each solver backend, in one frozen object per backend (#98).

The values are the ones the solvers shipped with; the grid-search rig (#125)
sweeps them by field name through `from_overrides`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields, replace
from typing import Any, Self

from .acceptance import KINDS, WALK_OPERATORS, AcceptanceSpec, WalkSpec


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
    # Restarts run this many at a time; `None` is one per restart, up to the CPU count.
    workers: int | None = None
    # Shift, round swap, orientation flip, team swap, partial round swap, partial team
    # swap: the share of draws each gets before the adaptive reweighting starts. A
    # zero switches an operator off (#99).
    operator_base_weights: tuple[float, float, float, float, float, float] = (
        0.44,
        0.16,
        0.12,
        0.08,
        0.12,
        0.08,
    )
    # Share of restarts that start from a random round-robin draw instead of the
    # circle-method one, spread evenly across the restarts (#99).
    random_draw_share: float = 0.5
    # How a move is accepted (#126): "annealing" (Metropolis), "late_acceptance" or
    # "step_counting"; the last two use `history_length` moves of memory and no temperature.
    acceptance: str = "annealing"
    history_length: int = 200
    # Annealing only: jump back to `reheat_temperature_share` of the start temperature
    # after `reheat_idle_share` of the planned moves without a new best.
    reheat: bool = False
    reheat_idle_share: float = 0.2
    reheat_temperature_share: float = 0.5
    # The infeasible walk (#127), off by default: for the first `infeasible_share` of each
    # restart's moves, the operators in `infeasible_operators` ("all", "coarse": round swap,
    # team swap and the partial moves, or "partial") may take a move that adds hard violations,
    # at `infeasible_penalty` per violation, raised or lowered by `infeasible_rate` per move
    # while the current state is infeasible or feasible, within the two bounds. The rest of
    # the restart, and the polish phase, rejects such moves as before. Annealing only.
    infeasible_walk: bool = False
    infeasible_operators: str = "coarse"
    infeasible_share: float = 0.7
    infeasible_penalty: float = 10.0
    infeasible_rate: float = 0.01
    infeasible_penalty_min: float = 1.0
    infeasible_penalty_max: float = 1000.0

    def __post_init__(self) -> None:
        weights = tuple(self.operator_base_weights)
        if len(weights) != 6 or min(weights) < 0 or abs(sum(weights) - 1.0) > 1e-6:
            raise ValueError(
                f"operator_base_weights must be six non-negative numbers summing to 1, got {weights}"
            )
        # A re-plan runs only shift and flip, so one of them must have a share.
        if weights[0] + weights[2] <= 0:
            raise ValueError(
                "operator_base_weights must give the shift or the flip operator a weight: "
                f"a re-plan runs only those two, got {weights}"
            )
        object.__setattr__(self, "operator_base_weights", weights)
        if not 0.0 <= self.random_draw_share <= 1.0:
            raise ValueError(f"random_draw_share must be within 0..1, got {self.random_draw_share}")
        if self.acceptance not in KINDS:
            raise ValueError(f"acceptance must be one of {', '.join(KINDS)}, got {self.acceptance!r}")
        if isinstance(self.history_length, bool) or not isinstance(self.history_length, int) or self.history_length < 1:
            raise ValueError(f"history_length must be a whole number of at least 1, got {self.history_length!r}")
        if not isinstance(self.reheat, bool):
            raise ValueError(f"reheat must be true or false, got {self.reheat!r}")
        if self.reheat and self.acceptance != "annealing":
            raise ValueError(f"reheat applies to annealing only, not {self.acceptance}")
        for name in ("reheat_idle_share", "reheat_temperature_share"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ValueError(f"{name} must be above 0 and at most 1, got {getattr(self, name)}")
        if not isinstance(self.infeasible_walk, bool):
            raise ValueError(f"infeasible_walk must be true or false, got {self.infeasible_walk!r}")
        if self.infeasible_walk and self.acceptance != "annealing":
            raise ValueError(f"infeasible_walk applies to annealing only, not {self.acceptance}")
        if self.infeasible_operators not in WALK_OPERATORS:
            raise ValueError(
                f"infeasible_operators must be one of {', '.join(WALK_OPERATORS)}, got {self.infeasible_operators!r}"
            )
        # Below 1 so every restart ends on a pruned stretch.
        if not 0.0 < self.infeasible_share < 1.0:
            raise ValueError(f"infeasible_share must be above 0 and below 1, got {self.infeasible_share}")
        for name in ("infeasible_rate", "infeasible_penalty_min"):
            if not getattr(self, name) > 0.0:
                raise ValueError(f"{name} must be above 0, got {getattr(self, name)}")
        if not self.infeasible_penalty_min <= self.infeasible_penalty <= self.infeasible_penalty_max:
            raise ValueError(
                "infeasible_penalty must lie within infeasible_penalty_min and infeasible_penalty_max, got "
                f"{self.infeasible_penalty_min} <= {self.infeasible_penalty} <= {self.infeasible_penalty_max}"
            )

    def walk_spec(self) -> WalkSpec:
        return WalkSpec(
            self.infeasible_walk,
            self.infeasible_operators,
            self.infeasible_share,
            self.infeasible_penalty,
            self.infeasible_rate,
            self.infeasible_penalty_min,
            self.infeasible_penalty_max,
        )

    def acceptance_spec(self) -> AcceptanceSpec:
        return AcceptanceSpec(
            self.acceptance,
            self.history_length,
            self.reheat,
            self.reheat_idle_share,
            self.reheat_temperature_share,
        )


@dataclass(frozen=True)
class CpSatSettings(_Overridable):
    workers: int = max(1, os.cpu_count() or 1)
    # One worker and a deterministic-time bound instead of the wall clock, so the same seed
    # gives the same schedule; always on when the request sets `iterations`. A request's
    # `iterations` is worth this many deterministic seconds of solver effort each (the unit
    # `max_deterministic_time` counts in, roughly a second of one core), which replaces the
    # request's time budget in this mode, but never under `min_pass_budget_s` (400 iterations).
    deterministic: bool = False
    deterministic_seconds_per_iteration: float = 0.005
    # Share of rounds a later pass may leave in an earlier pass's slot, and of a
    # round's matches it may leave on an earlier pass's day.
    slot_reuse_share: float = 0.8
    max_level_two_retries: int = 6
    # Level 2 re-solves per Level 1 choice that ban the days of matches the contingency
    # planner found no fallback for, and the share of the pass's remaining time each
    # may spend (#53).
    max_coverage_repairs: int = 8
    repair_budget_share: float = 0.2
    first_solve_share: float = 0.4
    # Share of a pass's remaining time one conflict shrink may spend.
    shrink_budget_share: float = 0.25
    level_one_budget_share: float = 0.3
    # Share of the budget the last pass on a filtered problem leaves for the retry without
    # the filter (at least one pass floor); an earlier pass's share already covers it (#121).
    restore_reserve_share: float = 0.1
    # The least time a pass is worth starting with: each level's solve gets a second.
    min_pass_budget_s: float = 2.0
    # Setup time already spent must not cost an exact multiple of the floor a whole pass (#87).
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
