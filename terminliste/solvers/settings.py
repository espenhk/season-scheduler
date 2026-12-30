"""Tuning values of each solver backend, in one frozen object per backend (#98).

The values are the ones the solvers shipped with; the grid-search rig (#125)
sweeps them by field name through `from_overrides`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields, replace
from typing import Any, Self

from .acceptance import KINDS, WALK_OPERATORS, AcceptanceSpec, WalkSpec


def _require_bool(name: str, value: object) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false, got {value!r}")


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
    # zero switches an operator off (#99). The team swap is off by default: it does not pay
    # for its slow proposals on the 2026 season (#148, docs/solver-benchmark.md).
    operator_base_weights: tuple[float, float, float, float, float, float] = (
        0.48,
        0.17,
        0.13,
        0.0,
        0.13,
        0.09,
    )
    # Share of restarts that start from a random round-robin draw instead of the
    # circle-method one, spread evenly across the restarts (#99).
    random_draw_share: float = 0.5
    # Start from the joint team-to-draw-position assignment of `assign_placeholders` (#122).
    pattern_start: bool = False
    # How a move is accepted (#126): "annealing" (Metropolis), "late_acceptance" or
    # "step_counting"; the last two use `history_length` moves of memory and no temperature.
    acceptance: str = "annealing"
    history_length: int = 200
    # The infeasible walk (#127), off by default: for the first `infeasible_share` of each
    # restart's moves a hard violation costs a finite, adaptive weight instead of rejecting
    # the move, and a decision involving an infeasible state is made at `infeasible_temperature_scale`
    # times the annealing temperature. `infeasible_operators` ("all", "coarse": round swap, team swap and the partial
    # moves, or "partial") are the ones that may add violations. The rest of the restart, and
    # the polish phase, is pruned as before. Annealing only.
    infeasible_walk: bool = False
    infeasible_operators: str = "coarse"
    infeasible_share: float = 0.7
    infeasible_temperature_scale: float = 1.0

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
        _require_bool("pattern_start", self.pattern_start)
        if self.acceptance not in KINDS:
            raise ValueError(
                f"acceptance must be one of {', '.join(KINDS)}, got {self.acceptance!r}"
            )
        if (
            isinstance(self.history_length, bool)
            or not isinstance(self.history_length, int)
            or self.history_length < 1
        ):
            raise ValueError(
                f"history_length must be a whole number of at least 1, got {self.history_length!r}"
            )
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
            raise ValueError(
                f"infeasible_share must be above 0 and below 1, got {self.infeasible_share}"
            )
        if not self.infeasible_temperature_scale > 0.0:
            raise ValueError(
                f"infeasible_temperature_scale must be above 0, got {self.infeasible_temperature_scale}"
            )

    def walk_spec(self) -> WalkSpec:
        return WalkSpec(
            self.infeasible_walk,
            self.infeasible_operators,
            self.infeasible_share,
            self.infeasible_temperature_scale,
        )

    def acceptance_spec(self) -> AcceptanceSpec:
        return AcceptanceSpec(self.acceptance, self.history_length)


@dataclass(frozen=True)
class CpSatSettings(_Overridable):
    workers: int = max(1, os.cpu_count() or 1)
    # One worker and a deterministic-time bound instead of the wall clock, so the same seed
    # gives the same schedule; always on when the request sets `iterations`. A request's
    # `iterations` is worth this many deterministic seconds of solver effort each (the unit
    # `max_deterministic_time` counts in, roughly a second of one core), which replaces the
    # request's time budget in this mode, but never under `min_pass_budget_s` (400 iterations).
    deterministic: bool = False
    # Start from the joint team-to-draw-position assignment of `assign_placeholders` (#122).
    pattern_start: bool = False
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
    # What a match left without a fallback date costs either level (#120): above any rest
    # relaxation, so coverage is given up only when nothing else can give.
    uncovered_price: float = 1000.0
    # Share of a Level 2 solve's time that minimising the uncovered matches alone may take.
    coverage_solve_share: float = 0.5
    # Level 1 choices a pass may try when fallbacks are modelled: a slot choice that loses
    # one is proven so in under a second, so it is worth more tries than a slow dead end.
    max_covering_retries: int = 12

    def __post_init__(self) -> None:
        _require_bool("pattern_start", self.pattern_start)


@dataclass(frozen=True)
class HybridSettings(_Overridable):
    """`local+cpsat`: anneal first, then give CP-SAT each annealed option to improve (#128)."""

    # Share of the request's budget (seconds or iterations) the annealing phase takes;
    # CP-SAT gets the rest.
    anneal_share: float = 0.5
    # Parallel restarts and CP-SAT threads; `None` leaves each backend's own default.
    workers: int | None = None
    # Local search's restarts in the annealing phase; `None` leaves its default.
    restarts: int | None = None

    def __post_init__(self) -> None:
        if self.restarts is not None and self.restarts < 1:
            raise ValueError(f"restarts must be at least 1, got {self.restarts}")
        if not 0.0 < self.anneal_share < 1.0:
            raise ValueError(
                f"anneal_share must be strictly between 0 and 1, got {self.anneal_share}"
            )


_ALNS_NEIGHBOURHOODS = ("worst", "club")


@dataclass(frozen=True)
class AlnsSettings(_Overridable):
    # Share of the budget the annealer gets; the rest goes to the exact sub-solves.
    anneal_share: float = 0.7
    # Share of an option's matches a neighbourhood frees to start with; each neighbourhood type
    # then grows when its sub-solves finish early and shrinks when they hit their limit.
    neighbourhood_share: float = 0.05
    # The most one sub-solve may spend: deterministic seconds when the request sets
    # `iterations`, wall seconds otherwise.
    sub_solve_s: float = 1.0
    # Hard stop on sub-solves per run, so a budget the sub-solves finish well inside of
    # does not turn into thousands of model builds.
    max_sub_solves: int = 400
    # Which neighbourhood types are drawn from, uniformly (#101).
    neighbourhoods: tuple[str, ...] = _ALNS_NEIGHBOURHOODS
    # The annealer's restarts, and how many run at once (`None` as in `LocalSearchSettings`).
    restarts: int = 4
    workers: int | None = None

    def __post_init__(self) -> None:
        if not 0.0 < self.anneal_share < 1.0:
            raise ValueError(f"anneal_share must be within 0..1 exclusive, got {self.anneal_share}")
        if not 0.0 < self.neighbourhood_share <= 0.5:
            raise ValueError(
                f"neighbourhood_share must be within 0..0.5, got {self.neighbourhood_share}"
            )
        if self.sub_solve_s <= 0:
            raise ValueError(f"sub_solve_s must be positive, got {self.sub_solve_s}")
        if self.restarts < 1:
            raise ValueError(f"restarts must be at least 1, got {self.restarts}")
        if self.max_sub_solves < 1:
            raise ValueError(f"max_sub_solves must be at least 1, got {self.max_sub_solves}")
        names = tuple(self.neighbourhoods)
        unknown = sorted(set(names) - set(_ALNS_NEIGHBOURHOODS))
        if unknown or not names:
            raise ValueError(
                f"neighbourhoods must be a non-empty subset of {', '.join(_ALNS_NEIGHBOURHOODS)}, got {names}"
            )
        object.__setattr__(self, "neighbourhoods", names)
