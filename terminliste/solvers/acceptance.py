"""Acceptance rules for the local search's move loop (#126).

`_anneal` asks its rule two things per move that found something to move, and
tells it one:

    temperature = rule.temperature(progress, total)    # where the run is: 0..1, planned moves
    take = rule.accept(delta, new_cost, current_cost, temperature, rng)
    rule.settle(current_cost, new_best)                # the cost after the decision

`new_cost` is `inf` when the scorer pruned a move that adds a hard violation, so a
rule must reject it without arithmetic on it. A rule may draw from `rng` only where
the annealer does (the Metropolis test), so a default run's stream is unchanged.
After a scorer resync `rebase(correction)` shifts any cost the rule remembers.
All state lives in the rule, which a restart builds for itself, and is derived from
that restart's inputs alone.

The infeasible walk (#127) sits beside the rule rather than in it: while it applies,
`_anneal` scores a move without pruning and hands the rule costs in the walk's terms
(`PenaltyWalk.cost`: soft cost plus a finite weight per hard violation) in place of the
scorer's, so the rule still sees one number per state and never learns what a hard
violation is. That needs a rule whose decision uses the deltas alone (Metropolis), which
is why the walk is limited to `annealing`.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Protocol

from ..scoring.base import HARD_PENALTY

KINDS = ("annealing", "late_acceptance", "step_counting")


class AcceptanceRule(Protocol):
    def temperature(self, progress: float, total: int) -> float: ...

    def accept(
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
    ) -> bool: ...

    def settle(self, current_cost: float, new_best: bool) -> None: ...

    def rebase(self, correction: float) -> None: ...


@dataclass(frozen=True)
class AcceptanceSpec:
    kind: str = "annealing"
    history_length: int = 200
    reheat: bool = False
    # Moves without a new best, as a share of the planned moves, before reheating.
    reheat_idle_share: float = 0.2
    # Temperature a reheat restarts from, as a share of the start temperature.
    reheat_temperature_share: float = 0.5

    def build(
        self, start_temperature: float, end_temperature: float, initial_cost: float, *, reheat_allowed: bool = True
    ) -> AcceptanceRule:
        """A fresh rule for one `_anneal` run. `reheat_allowed` is off for the polish
        phase, which cools from the end temperature on purpose."""
        if self.kind == "late_acceptance":
            return _LateAcceptance(start_temperature, end_temperature, initial_cost, self.history_length)
        if self.kind == "step_counting":
            return _StepCounting(start_temperature, end_temperature, initial_cost, self.history_length)
        if self.reheat and reheat_allowed:
            return _Reheating(
                start_temperature,
                end_temperature,
                self.reheat_idle_share,
                self.reheat_temperature_share,
            )
        return _Annealing(start_temperature, end_temperature)


DEFAULT_ACCEPTANCE = AcceptanceSpec()


class _Annealing:
    """Metropolis at a geometric temperature schedule."""

    def __init__(self, start: float, end: float) -> None:
        self._start = start
        self._decay = math.log(end / start)

    def temperature(self, progress: float, total: int) -> float:
        return self._start * math.exp(self._decay * progress)

    def accept(
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
    ) -> bool:
        return delta <= 0 or rng.random() < math.exp(-delta / max(temperature, 1e-9))

    def settle(self, current_cost: float, new_best: bool) -> None:
        pass

    def rebase(self, correction: float) -> None:
        pass


class _Reheating(_Annealing):
    """The annealer, jumping back up to a share of the start temperature after a long
    stretch without a new best, then cooling to the end temperature by the run's end."""

    def __init__(self, start: float, end: float, idle_share: float, level_share: float) -> None:
        super().__init__(start, end)
        self._end = end
        self._idle_share = idle_share
        self._level = start * level_share
        self._idle = 0
        # Progress and temperature of the latest reheat, `None` until the first.
        self._origin: tuple[float, float] | None = None

    def temperature(self, progress: float, total: int) -> float:
        base = super().temperature(progress, total)
        if self._idle > self._idle_share * total:
            self._idle = 0
            if self._level > base:
                self._origin = (progress, self._level)
        if self._origin is None:
            return base
        origin, level = self._origin
        span = max(1e-9, 1.0 - origin)
        return max(base, level * math.exp(math.log(self._end / level) * min(1.0, (progress - origin) / span)))

    def settle(self, current_cost: float, new_best: bool) -> None:
        self._idle = 0 if new_best else self._idle + 1


class _Threshold:
    """What the two history rules share: no temperature, a decision against a remembered cost."""

    def __init__(self, start: float, end: float) -> None:
        # Kept so the loop's per-move call has one shape; the decision ignores it.
        self._schedule = _Annealing(start, end)

    def temperature(self, progress: float, total: int) -> float:
        return self._schedule.temperature(progress, total)


class _LateAcceptance(_Threshold):
    """Burke and Bykov: accept a move no worse than the current cost or than the cost
    `history_length` moves ago. The slot for this move is refilled with the cost after it."""

    def __init__(self, start: float, end: float, initial_cost: float, length: int) -> None:
        super().__init__(start, end)
        self._history = [initial_cost] * length
        self._slot = 0

    def accept(
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
    ) -> bool:
        return delta <= 0 or new_cost <= self._history[self._slot]

    def settle(self, current_cost: float, new_best: bool) -> None:
        self._history[self._slot] = current_cost
        self._slot = (self._slot + 1) % len(self._history)

    def rebase(self, correction: float) -> None:
        self._history = [c + correction for c in self._history]


class _StepCounting(_Threshold):
    """Bykov and Petrovic: accept a move no worse than the current cost or than a bound
    that is reset to the current cost every `history_length` moves."""

    def __init__(self, start: float, end: float, initial_cost: float, length: int) -> None:
        super().__init__(start, end)
        self._bound = initial_cost
        self._length = length
        self._count = 0

    def accept(
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
    ) -> bool:
        return delta <= 0 or new_cost <= self._bound

    def settle(self, current_cost: float, new_best: bool) -> None:
        self._count += 1
        if self._count >= self._length:
            self._count = 0
            self._bound = current_cost

    def rebase(self, correction: float) -> None:
        self._bound += correction


# Operator indexes of `_MoveSet`: shift, round swap, flip, team swap, partial round
# swap, partial team swap.
WALK_OPERATORS = {
    "all": (0, 1, 2, 3, 4, 5),
    "coarse": (1, 3, 4, 5),
    "partial": (4, 5),
}


@dataclass(frozen=True)
class WalkSpec:
    """The infeasible walk: a hard violation costs `penalty` x count instead of
    rejecting the move, with the weight moving within [`low`, `high`] (#127)."""

    enabled: bool = False
    operators: str = "coarse"
    # Share of the planned moves the walk covers, from the start; the rest is pruned.
    share: float = 0.7
    penalty: float = 10.0
    # Per move, the weight is multiplied (current state infeasible) or divided
    # (feasible) by 1 + rate.
    rate: float = 0.01
    low: float = 1.0
    high: float = 1000.0

    def build(self, *, polishing: bool = False) -> PenaltyWalk | None:
        """A fresh walk for one `_anneal` run; None when off, and in the polish phase,
        which stays pruned."""
        if not self.enabled or polishing:
            return None
        return PenaltyWalk(self)


class PenaltyWalk:
    def __init__(self, spec: WalkSpec) -> None:
        self._spec = spec
        self._operators = frozenset(WALK_OPERATORS[spec.operators])
        self.weight = min(spec.high, max(spec.low, spec.penalty))

    def applies(self, progress: float, operator: int) -> bool:
        return progress < self._spec.share and operator in self._operators

    def active(self, progress: float) -> bool:
        return progress < self._spec.share

    def cost(self, cost: float, hard: int) -> float:
        """`cost` (the scorer's, with each violation at `HARD_PENALTY`) with the walk's
        weight on the violations instead; unchanged for a feasible state."""
        return cost + (self.weight - HARD_PENALTY) * hard if hard else cost

    def settle(self, hard: int) -> None:
        """Raise the weight while the current state is infeasible, lower it while feasible."""
        factor = 1.0 + self._spec.rate
        self.weight = min(self._spec.high, self.weight * factor) if hard else max(self._spec.low, self.weight / factor)


DEFAULT_WALK = WalkSpec()
