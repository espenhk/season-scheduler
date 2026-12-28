"""Solver protocol and the shared result type.

Both backends — local search and CP-SAT — consume the same constraint objects
and return the same `SolverResult`, so the report, the CLI and every test are
backend-agnostic. Choosing a solver changes how the schedule is found, never
what a schedule is or how it is judged.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Protocol

from ..alternatives import MoveAlternative
from ..contingency import ContingencyPlan
from ..frame import SeasonFrame
from ..model.calendar import SeasonCalendar
from ..model.loader import World
from ..model.schema import Competition, Match, Season
from ..model.slots import RoundSlot
from ..replan import ReplanDiff, ReplanSpec
from ..rounds.commitments import CommitmentSet
from ..rounds.cup_schedule import CupSchedule
from ..scenarios import RobustnessReport
from ..scoring.base import Constraint, EvalContext, Score
from ..slot_planner import SlotPlan, plan_slots

# Two candidates must differ on at least this share of their match dates to
# count as genuinely different schedules. Three near-identical options are not
# a choice.
DIVERSITY_THRESHOLD = 0.15

# `SearchStats.feasible_rate` thresholds for the qualitative difficulty
# read-out (espenhk/espenhk-hobby-projects#34). Calibrated loosely, not measured: under 5% feasible draws
# is a search fighting for every viable date, over 50% one where a workable
# arrangement was the common case.
_DIFFICULTY_HARD = 0.05
_DIFFICULTY_EASY = 0.50


def round_for_date(slots: dict[int, RoundSlot], anchors: dict[int, date], day: date) -> int:
    """The round whose slot holds `day`, else the one whose anchor is nearest."""
    for round_index, slot in slots.items():
        if slot.contains(day):
            return round_index
    return min(anchors, key=lambda r: abs((anchors[r] - day).days))


@dataclass
class SearchStats:
    """How hard the search had to work (espenhk/espenhk-hobby-projects#34).

    A "scenario" is one candidate state evaluated against the full constraint
    set: a proposed move in local search, a solved pass in CP-SAT.
    `hard_violation_counts` tallies which rule broke, so a report can say not
    just how many dead ends there were but which wall the search kept hitting.

    Deliberately thin — every field is either a counter the search increments
    anyway or a rate derived from one, never a second evaluation pass.
    """

    investigated: int = 0
    feasible: int = 0
    hard_violation_scenarios: int = 0
    hard_violation_counts: Counter[str] = field(default_factory=Counter)
    # False for a backend whose "scenarios" are solved passes, not a sampled
    # population, so the viable share says nothing about how hard the problem is.
    samples_scenarios: bool = True

    def __iadd__(self, other: SearchStats) -> SearchStats:
        self.investigated += other.investigated
        self.feasible += other.feasible
        self.hard_violation_scenarios += other.hard_violation_scenarios
        self.hard_violation_counts.update(other.hard_violation_counts)
        self.samples_scenarios = self.samples_scenarios and other.samples_scenarios
        return self

    def copy(self) -> SearchStats:
        """An independent snapshot: the search loop mutates one `SearchStats`
        in place, so a `ProgressUpdate` callback needs its own frozen copy."""
        return SearchStats(
            investigated=self.investigated,
            feasible=self.feasible,
            hard_violation_scenarios=self.hard_violation_scenarios,
            hard_violation_counts=Counter(self.hard_violation_counts),
            samples_scenarios=self.samples_scenarios,
        )

    @property
    def feasible_rate(self) -> float:
        return self.feasible / self.investigated if self.investigated else 0.0

    @property
    def difficulty(self) -> str:
        """A one-word read on how hard the search had to work — `"unknown"`
        when nothing was tracked, as on the external-schedule path."""
        if not self.investigated or not self.samples_scenarios:
            return "unknown"
        if self.feasible_rate < _DIFFICULTY_HARD:
            return "hard"
        if self.feasible_rate < _DIFFICULTY_EASY:
            return "moderate"
        return "easy"


@dataclass
class ProgressUpdate:
    """A live snapshot of `SearchStats` mid-run, for `SolveRequest.progress`."""

    restart: int
    total_restarts: int
    iterations: int
    total_iterations: int
    stats: SearchStats


@dataclass
class Candidate:
    """One complete schedule and its score."""

    matches: list[Match]
    score: Score
    label: str = ""
    seed: int = 0
    # Which backend produced it and its 1-based place among that backend's
    # options; set when `generate` runs several solvers side by side (#81).
    solver: str = ""
    index: int = 0
    # Each round's slot, keyed by (competition_id, round_index), so the
    # day-within-slot step can read it without re-deriving it from dates.
    round_slots: dict[tuple[str, int], RoundSlot] = field(default_factory=dict)
    # Each league's slot plan with this option's own slots chosen (#119).
    slot_plans: dict[str, SlotPlan] = field(default_factory=dict)
    # Fallback dates for matches a later cup or UEFA round may displace (#9);
    # None when the season has no contingent commitments.
    contingency_plan: ContingencyPlan | None = None
    # How the plan holds up across cup and UEFA outcomes (#10); set on request.
    robustness: RobustnessReport | None = None
    # What a re-plan changed against the schedule it revised (#13).
    replan: ReplanDiff | None = None
    # Other dates for league matches between two European legs (#193).
    move_alternatives: list[MoveAlternative] = field(default_factory=list)

    def assignment(self) -> dict[str, object]:
        """Fixture -> date, the fingerprint used for diversity checks. A fixture is
        its league, leg and pairing, not its round: a partial move renumbers
        rounds without changing who meets whom (#99)."""
        return {
            f"{m.competition_id}:{m.leg}:{m.home_team}-{m.away_team}": m.date for m in self.matches
        }


class Note(str):
    """A result note that knows how loudly to speak: "info" is routine solver
    output, "warning" (the default for a plain string) qualifies the result,
    "error" says the result is not usable as asked. A `str` subclass so every
    consumer that treats notes as text keeps working (#38)."""

    severity: str = "warning"

    def __new__(cls, text: str, severity: str = "warning") -> Note:
        if severity not in ("info", "warning", "error"):
            raise ValueError(f"unknown note severity {severity!r}")
        note = super().__new__(cls, text)
        note.severity = severity
        return note


def info(text: str) -> Note:
    return Note(text, "info")


def error(text: str) -> Note:
    return Note(text, "error")


def severity_of(note: str) -> str:
    return getattr(note, "severity", "warning")


class SolverUnavailableError(RuntimeError):
    """A backend that cannot start because an optional dependency is missing (#81)."""


@dataclass
class SolverRun:
    """How one backend fared in a multi-solver run (#81).

    Time, iterations and search stats are the backend's own: they are not
    comparable across backends, so they are never summed into one read-out.
    """

    solver: str
    # "ok"; "unavailable" when a dependency is missing; "failed" when it raised while solving.
    status: str = "ok"
    elapsed_s: float = 0.0
    iterations: int = 0
    options: int = 0
    # How many options were asked for; None when the caller set no per-solver count.
    top_n: int | None = None
    message: str = ""
    search_stats: SearchStats = field(default_factory=SearchStats)


@dataclass
class SolverResult:
    candidates: list[Candidate] = field(default_factory=list)
    solver: str = ""
    iterations: int = 0
    elapsed_s: float = 0.0
    notes: list[str] = field(default_factory=list)
    search_stats: SearchStats = field(default_factory=SearchStats)
    # The planner's own plan; an option's slots are on its `Candidate` (#119).
    slot_plans: dict[str, SlotPlan] = field(default_factory=dict)
    # One entry per requested solver; empty for a single-solver run.
    runs: list[SolverRun] = field(default_factory=list)
    # A single-solver run's requested count, when not the default (multi-solver: on `runs`).
    top_n: int | None = None
    # The inputs that reproduce this run: the base `--seed` and the requested
    # `--iterations` (None when the run was paced to a time budget). Set by the caller.
    base_seed: int | None = None
    requested_iterations: int | None = None

    @property
    def best(self) -> Candidate | None:
        return self.candidates[0] if self.candidates else None


@dataclass
class SolveRequest:
    """Everything a solver needs. Bundled so backends share one signature."""

    world: World
    season: Season
    competitions: list[Competition]
    constraints: list[Constraint]
    ctx: EvalContext
    seed: int = 42
    top_n: int = 3
    time_budget_s: float = 30.0
    # Run a fixed amount of work instead of pacing to `time_budget_s`, which makes the
    # same seed give the same schedule (a time-budgeted run adapts to machine speed and
    # is not reproducible) (#11). Local search runs this many moves; CP-SAT turns on its
    # deterministic mode and spends this many times
    # `CpSatSettings.deterministic_seconds_per_iteration` deterministic seconds (#91).
    iterations: int | None = None
    # Cups sharing teams with `competitions`, already resolved to a date per
    # team — not scheduled themselves, only used to steer league placement.
    cup_schedules: list[CupSchedule] = field(default_factory=list)
    # Every cup and UEFA commitment, hard or contingent (#8). All solvers read
    # this one set.
    commitments: CommitmentSet = field(default_factory=CommitmentSet)
    # The season frame and the round slots planned from it. Left unset, the
    # solver rebuilds the frame from the cups and commitments above.
    frame: SeasonFrame | None = None
    slot_plans: dict[str, SlotPlan] | None = None
    # CP-SAT only (local search says so in a note): when Level 2 (match days) is infeasible, retry with
    # `min_rest_days` as a penalty and say so in the result's notes. Level 1's
    # minimum gap between consecutive rounds' slots is never relaxed.
    relax_min_rest: bool = False
    # Called periodically with a running `SearchStats` snapshot so the CLI can
    # print live progress. `None` means don't bother.
    progress: Callable[[ProgressUpdate], None] | None = None
    # Set to revise an existing schedule: its fixtures are reused, the frozen
    # matches never move, and the rest start where they were (#13).
    replan: ReplanSpec | None = None
    # CP-SAT only: finished schedules to improve, one pass each, hinted with where their
    # matches sit; a result never scores below its start (#128). A request field rather than a
    # constructor argument because it is an input of one solve, like `replan`, so one scheduler
    # object serves many requests (the benchmark and grid rigs reuse them).
    starts: list[Candidate] = field(default_factory=list)


def plans_with_slots(
    plans: dict[str, SlotPlan], round_slots: dict[tuple[str, int], RoundSlot]
) -> dict[str, SlotPlan]:
    """`plans` with each round's chosen slot replaced by the one in `round_slots`."""
    return {
        league: replace(
            plan,
            chosen=[round_slots.get((league, r), slot) for r, slot in enumerate(plan.chosen)],
        )
        for league, plan in plans.items()
    }


def resolve_slot_plans(request: SolveRequest, calendar: SeasonCalendar) -> dict[str, SlotPlan]:
    """The request's slot plans, planning them from its frame if not given."""
    if request.slot_plans is not None:
        return request.slot_plans
    frame = request.frame or SeasonFrame.from_resolved(
        request.world, request.cup_schedules, request.commitments, request.competitions
    )
    reference = request.replan.round_dates() if request.replan else None
    return plan_slots(
        request.world, request.season, request.competitions, calendar, frame, reference
    )


class Scheduler(Protocol):
    name: str

    def solve(self, request: SolveRequest) -> SolverResult: ...


def divergence(a: Candidate, b: Candidate) -> float:
    """Share of fixtures the two schedules place on different dates."""
    left, right = a.assignment(), b.assignment()
    keys = set(left) | set(right)
    if not keys:
        return 0.0
    differing = sum(1 for k in keys if left.get(k) != right.get(k))
    return differing / len(keys)


def select_diverse(
    candidates: list[Candidate], top_n: int, threshold: float = DIVERSITY_THRESHOLD
) -> list[Candidate]:
    """Best candidates that are also meaningfully different from each other.

    Greedy: take the best, then walk the ranking accepting anything far enough
    from everything already chosen. If too few clear the bar the remaining
    slots take the next best anyway — three options with a caveat beats one.
    """
    ranked = sorted(candidates, key=lambda c: c.score.sort_key)
    chosen: list[Candidate] = []
    for candidate in ranked:
        if all(divergence(candidate, other) >= threshold for other in chosen):
            chosen.append(candidate)
        if len(chosen) == top_n:
            return chosen

    for candidate in ranked:
        if len(chosen) == top_n:
            break
        if candidate not in chosen:
            chosen.append(candidate)
    return chosen[:top_n]
