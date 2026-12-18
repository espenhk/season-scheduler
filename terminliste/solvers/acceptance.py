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
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Protocol

KINDS = ("annealing", "late_acceptance", "step_counting")


class AcceptanceRule(Protocol):
    def temperature(self, progress: float) -> float:
        """The temperature for the move at `progress` (0..1) of the run."""
        raise NotImplementedError

    def accept(
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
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

    def build(self, start_temperature: float, end_temperature: float, initial_cost: float) -> AcceptanceRule:
        """A fresh rule for one `_anneal` run."""
        if self.kind == "late_acceptance":
            return _LateAcceptance(start_temperature, end_temperature, initial_cost, self.history_length)
        if self.kind == "step_counting":
            return _StepCounting(start_temperature, end_temperature, initial_cost, self.history_length)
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
        self, delta: float, new_cost: float, current_cost: float, temperature: float, rng: random.Random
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
