"""Acceptance rules for the local search's move loop (#126).

`_anneal` asks its rule two things per move that found something to move, and
tells it one:

    temperature = rule.temperature(progress)    # where the run is: 0..1
    take = rule.accept(delta, new_cost, current_cost, temperature, rng)
    rule.settle(current_cost, new_best)                # the cost after the decision

`new_cost` is `inf` when the scorer pruned a move that adds a hard violation, so a
rule must reject it without arithmetic on it. A rule may draw from `rng` only where
the annealer does (the Metropolis test), so a default run's stream is unchanged.
After a scorer resync `rebase(correction)` shifts any cost the rule remembers.
All state lives in the rule, which a restart builds for itself, and is derived from
that restart's inputs alone.

The infeasible walk (#127) sits beside the rule and is not the general (hard, soft)
protocol: while it is active, `_anneal` decides every move on the walk's cost
(`PenaltyWalk.cost`: soft cost plus a finite weight per hard violation) in place of the
scorer's, so the rule still sees one number per state and never learns what a hard
violation is. That only works for a rule whose decision uses the deltas alone
(Metropolis), which is why the walk is limited to `annealing`; the next rule that wants
a walk has to build the protocol that carries a hard count.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Protocol

from ..scoring.base import HARD_PENALTY

KINDS = ("annealing", "late_acceptance", "step_counting")


class AcceptanceRule(Protocol):
    def temperature(self, progress: float) -> float:
        """The temperature for the move at `progress` (0..1) of the run."""
        raise NotImplementedError

    def accept(
        self,
        delta: float,
        new_cost: float,
        current_cost: float,
        temperature: float,
        rng: random.Random,
    ) -> bool:
        """Whether to keep the proposed move; `new_cost` is `inf` for a pruned move."""
        raise NotImplementedError

    def settle(self, current_cost: float, new_best: bool) -> None:
        """Told the cost after each move's decision, and whether it set a new best."""
        raise NotImplementedError

    def rebase(self, correction: float) -> None:
        """Shifts any remembered cost after the scorer's resync moved the costs by `correction`."""
        raise NotImplementedError


@dataclass(frozen=True)
class AcceptanceSpec:
    kind: str = "annealing"
    history_length: int = 200

    def build(
        self, start_temperature: float, end_temperature: float, initial_cost: float
    ) -> AcceptanceRule:
        """A fresh rule for one `_anneal` run."""
        if self.kind == "late_acceptance":
            return _LateAcceptance(
                start_temperature, end_temperature, initial_cost, self.history_length
            )
        if self.kind == "step_counting":
            return _StepCounting(
                start_temperature, end_temperature, initial_cost, self.history_length
            )
        return _Annealing(start_temperature, end_temperature)


DEFAULT_ACCEPTANCE = AcceptanceSpec()


class _Annealing:
    """Metropolis at a geometric temperature schedule."""

    def __init__(self, start: float, end: float) -> None:
        self._start = start
        self._decay = math.log(end / start)

    def temperature(self, progress: float) -> float:
        return self._start * math.exp(self._decay * progress)

    def accept(
        self,
        delta: float,
        new_cost: float,
        current_cost: float,
        temperature: float,
        rng: random.Random,
    ) -> bool:
        return delta <= 0 or rng.random() < math.exp(-delta / max(temperature, 1e-9))

    def settle(self, current_cost: float, new_best: bool) -> None:
        pass

    def rebase(self, correction: float) -> None:
        pass


class _Threshold:
    """What the two history rules share: no temperature, a decision against a remembered cost."""

    def __init__(self, start: float, end: float) -> None:
        # Kept so the loop's per-move call has one shape; the decision ignores it.
        self._schedule = _Annealing(start, end)

    def temperature(self, progress: float) -> float:
        return self._schedule.temperature(progress)


class _LateAcceptance(_Threshold):
    """Burke and Bykov: accept a move no worse than the current cost or than the cost
    `history_length` moves ago. The slot for this move is refilled with the cost after it."""

    def __init__(self, start: float, end: float, initial_cost: float, length: int) -> None:
        super().__init__(start, end)
        self._history = [initial_cost] * length
        self._slot = 0

    def accept(
        self,
        delta: float,
        new_cost: float,
        current_cost: float,
        temperature: float,
        rng: random.Random,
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
        self,
        delta: float,
        new_cost: float,
        current_cost: float,
        temperature: float,
        rng: random.Random,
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
    """The infeasible walk: for the first `share` of a restart's moves a hard violation
    costs `weight` x count instead of rejecting the move (#127). The operators in
    `operators` may add violations; every move is decided on the walk's cost."""

    enabled: bool = False
    operators: str = "coarse"
    share: float = 0.7
    # Multiplies the annealing temperature for a decision that involves an infeasible state
    # (the current one or the proposal) while the walk is active. At the annealer's own
    # temperatures a violating move's soft loss alone blocks it, so the walk needs room; a
    # move between feasible states keeps the schedule's temperature, so the hotter setting
    # does not also heat the search the walk is meant to help.
    temperature_scale: float = 1.0

    # The weight adapts once per stretch of moves (Anagnostopoulos et al.): up by `FACTOR`
    # if every move of the stretch ended infeasible, down if every one ended feasible.
    START = 10.0
    LOW = 1.0
    HIGH = 1000.0
    STRETCH = 50
    FACTOR = 1.5

    def build(self) -> PenaltyWalk | None:
        """A fresh walk for one `_anneal` run; None when off."""
        return PenaltyWalk(self) if self.enabled else None


class PenaltyWalk:
    def __init__(self, spec: WalkSpec) -> None:
        self._spec = spec
        self._operators = frozenset(WALK_OPERATORS[spec.operators])
        self.weight = spec.START
        self._seen = 0
        self._infeasible = 0

    def active(self, progress: float) -> bool:
        return progress < self._spec.share

    def may_add_violations(self, operator: int) -> bool:
        return operator in self._operators

    def temperature(self, temperature: float, hard_before: int, hard_after: int) -> float:
        return (
            temperature * self._spec.temperature_scale if hard_before or hard_after else temperature
        )

    def cost(self, cost: float, hard: int) -> float:
        """`cost` (the scorer's, with each violation at `HARD_PENALTY`) with the walk's
        weight on the violations instead; unchanged for a feasible state."""
        return cost + (self.weight - HARD_PENALTY) * hard if hard else cost

    def settle(self, hard: int) -> None:
        """Count the state a move left; at the end of a stretch, raise the weight if all of
        it was infeasible and lower it if all of it was feasible."""
        self._seen += 1
        self._infeasible += hard > 0
        if self._seen < self._spec.STRETCH:
            return
        if self._infeasible == self._seen:
            self.weight = min(self._spec.HIGH, self.weight * self._spec.FACTOR)
        elif self._infeasible == 0:
            self.weight = max(self._spec.LOW, self.weight / self._spec.FACTOR)
        self._seen = self._infeasible = 0


DEFAULT_WALK = WalkSpec()
