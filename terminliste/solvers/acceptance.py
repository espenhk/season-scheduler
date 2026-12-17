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
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Protocol

KINDS = ("annealing", "late_acceptance", "step_counting")


class AcceptanceRule(Protocol):
    def temperature(self, progress: float, total: int) -> float:
        """The temperature for the move at `progress` (0..1) of `total` planned moves."""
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
