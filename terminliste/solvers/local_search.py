"""Simulated annealing over the constraint scorer — the default backend.

Takes the greedy schedule and improves it by repeatedly making a small change,
rescoring, and keeping the change if it helped (or, early on, sometimes even if
it did not — that is what lets it climb out of a local optimum).

Rounds sit in fixed slots chosen up front (`slot_planner.py`), so no move can
take a match out of its round's slot (#7); only a finished re-plan may, for a
match left without a fallback (#220). Six move operators span different
scales:

* `shift_day` moves one match to another day of its round's slot — fine.
* `swap_rounds` exchanges two rounds' slots within a leg, refusing a swap that
  lands any team on a blackout, cup or European date — medium. Each leg is
  reordered on its own, so the second need not repeat the first (#185).
* `flip_orientation` swaps home and away across both meetings of a pair,
  changing who travels without touching the calendar.
* `swap_teams` exchanges two teams' entire seasons — the coarsest move: a
  team stuck with a bad calendar can be relocated wholesale. It is a relabelling,
  so the tournament stays valid. Off by default (#148): each proposal rewrites a
  team pair's whole season and the move did not pay for that.
* `swap_round_loop` and `swap_team_chain` (#99) are the partial forms of the two
  coarse moves: they exchange the rounds of only the matches in one closed loop
  of two rounds, or of one chain of a team pair's opponents, so the pairing
  structure itself changes. Matches keep their teams and orientation and only
  trade rounds, which is what keeps every pair meeting once per leg.

A re-plan (#13) starts from the schedule being revised instead of a greedy
one. Its frozen matches are pinned, no move reaches a day before the freeze
date, and the four coarse and partial moves are off: they reshuffle rounds and
teams, which a revision must not.

Hard violations are folded into the cost as a large finite penalty rather than
rejected outright, so the search can cross infeasible ground to reach
something better; if the answer is still infeasible the report says which
rules are broken rather than failing silently.

Search runs in two phases (espenhk/espenhk-hobby-projects#98). The restarts each rebuild from a fresh greedy
schedule, covering ground broadly. `_polish_candidates` then anneals each
shortlisted candidate further from its own final state at a low temperature,
nudging dates locally — how a published fixture list actually gets adjusted,
rather than one more blind draw.
"""

from __future__ import annotations

import contextlib
import multiprocessing
import os
import queue
import random
import threading
import time
from bisect import bisect_left
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import asdict, dataclass, field, replace
from datetime import date

from ..alternatives import apply_moves, repair_stuck
from ..contingency import plan_for
from ..model.calendar import SeasonCalendar, build_calendar, calendars_by_competition
from ..model.grounds import Grounds
from ..model.schema import WEEKDAYS, Match
from ..model.slots import RoundSlot
from ..rounds.home_ties import home_ties
from ..rounds.kickoff import assign_kickoff_times, away_road_hours
from ..scoring.base import (
    HARD_PENALTY,
    Constraint,
    EvalContext,
    ScheduleIndex,
    evaluate,
)
from ..scoring.incremental import DeltaScorer, LiveIndex
from ..slot_planner import SlotPlan
from .acceptance import DEFAULT_ACCEPTANCE, DEFAULT_WALK, AcceptanceSpec, WalkSpec
from .base import (
    Candidate,
    ProgressUpdate,
    SearchStats,
    SolveRequest,
    SolverResult,
    error,
    info,
    plans_with_slots,
    resolve_slot_plans,
    select_diverse,
)
from .domains import DayDomains
from .greedy import build_initial_schedule
from .pattern_start import assign_placeholders
from .settings import LocalSearchSettings


@dataclass(slots=True)
class WorkingMatch:
    """Mutable stand-in for `Match` during the search.

    Duck-types what `ScheduleIndex` and the constraints read. Mutating in place
    and undoing on rejection avoids copying the whole schedule tens of
    thousands of times, which would otherwise dominate the runtime.
    """

    competition_id: str
    home_team: str
    away_team: str
    leg: int
    round_index: int
    date: date
    venue: str
    # Never mutated by a move — kickoff is assigned once dates are final, not
    # searched. Here only so constraints like `FinalRoundSameSlot` can read it.
    kickoff_time: str | None = None
    # The slot this match's round sits in. Round swaps rewrite it, so it
    # follows the round rather than its index.
    slot: RoundSlot | None = None
    # Never mutated by a move, like `kickoff_time`.
    moved: bool = False

    @property
    def key(self) -> str:
        return f"{self.competition_id}:{self.round_index}:{self.home_team}-{self.away_team}"

    def to_match(self) -> Match:
        return Match(
            competition_id=self.competition_id,
            home_team=self.home_team,
            away_team=self.away_team,
            leg=self.leg,
            round_index=self.round_index,
            date=self.date,
            venue=self.venue,
            moved=self.moved,
        )


# A snapshot of one match's mutable state, for undo.
_Snapshot = tuple[int, str, str, date, str, RoundSlot | None, int]


class LocalSearchScheduler:
    """Multi-restart simulated annealing."""

    name = "local"

    # Temperatures are deliberately low. Soft deltas are small — 4 points for
    # moving off the preferred weekday, 25 for losing a back-to-back home
    # pairing — so a textbook starting temperature accepts nearly every bad
    # move and spends the budget demolishing the greedy schedule. Over three
    # seeds, 0.5 scored ~2990 against ~2880 at 1.0, and 20 or above never beat
    # the starting point: this landscape rewards hill-climbing with the
    # occasional escape.
    #
    # `polish_fraction` diverts that share of the budget from the restarts to
    # the polish phase (espenhk/espenhk-hobby-projects#98), which cools from `end_temperature` down to
    # `polish_end_temperature` — near hill-climbing, to fix the last trouble
    # spots rather than explore again.
    def __init__(
        self,
        settings: LocalSearchSettings | None = None,
        pattern_start: bool | None = None,
        **overrides: float,
    ) -> None:
        settings = settings or LocalSearchSettings()
        if overrides:
            settings = LocalSearchSettings.from_overrides({**asdict(settings), **overrides})
        self.settings = settings
        # Restart i starts from the i-th draw of `assign_placeholders` (#122); the keyword wins over the setting.
        self.pattern_start = settings.pattern_start if pattern_start is None else pattern_start
        self.restarts = settings.restarts
        self.start_temperature = settings.start_temperature
        self.end_temperature = settings.end_temperature
        self.polish_fraction = settings.polish_fraction
        self.polish_end_temperature = settings.polish_end_temperature
        self.operator_base_weights = settings.operator_base_weights
        self.random_draw_share = settings.random_draw_share

    def _worker_count(self) -> int:
        workers = self.settings.workers
        if workers is None:
            workers = min(self.restarts, os.cpu_count() or 1)
        return max(1, min(workers, self.restarts))

    def solve(self, request: SolveRequest) -> SolverResult:
        started = time.perf_counter()
        calendar = build_calendar(request.world, request.season)
        by_competition = calendars_by_competition(calendar, request.competitions)
        slot_plans = resolve_slot_plans(request, calendar)
        request = replace(request, slot_plans=slot_plans)
        explore_budget_s = request.time_budget_s * (1 - self.polish_fraction)
        polish_budget_s = request.time_budget_s * self.polish_fraction
        iterations_per_restart = polish_iterations_total = None
        if request.iterations is not None:
            polish_iterations_total = round(request.iterations * self.polish_fraction)
            explore_iterations = request.iterations - polish_iterations_total
            iterations_per_restart = max(1, explore_iterations // max(1, self.restarts))
        replan = request.replan
        candidates: list[Candidate] = []
        # Parallel to `candidates`: each restart's final annealed state and
        # pinned set, so the polish phase can resume exactly where the restart
        # left off. The `Match` objects can't serve — they have been sorted and
        # lost the pinned-index bookkeeping.
        restart_states: list[tuple[list[WorkingMatch], set[str]]] = []
        total_iterations = 0
        notes: list[str] = []
        if request.relax_min_rest:
            notes.append(
                "relax_min_rest is ignored: local search never relaxes min_rest_days, "
                "so short rest is a hard violation here (only --solver cpsat relaxes it)"
            )
        if request.starts:
            notes.append(
                "starts is ignored: local search always begins from its own greedy schedules (only --solver cpsat takes starting schedules)"
            )
        overall_stats = SearchStats()
        reported_empty_domains = False

        workers = self._worker_count()
        # Restarts run `workers` at a time, so each may use that much more of the budget.
        waves = -(-self.restarts // workers)
        budget_per_restart = explore_budget_s / waves
        # Random-draw restarts have their own pairings, which the joint assignment (computed on
        # the circle method's positions) does not describe, so they keep the shuffle and
        # `align_dual_clubs`; the circle-method restarts take its draws in order (#122).
        random_flags = [
            _random_draw_restart(r, self.random_draw_share) for r in range(self.restarts)
        ]
        circle_restarts = [r for r, flagged in enumerate(random_flags) if not flagged]
        draws = (
            assign_placeholders(request, slot_plans, len(circle_restarts))
            if self.pattern_start and replan is None and circle_restarts
            else []
        )
        team_orders = dict(zip(circle_restarts, draws, strict=False))
        jobs = [
            _RestartJob(
                restart=restart,
                restarts=self.restarts,
                seed=request.seed + restart * 7919,
                budget_s=budget_per_restart,
                iterations=iterations_per_restart,
                start_temperature=self.start_temperature,
                end_temperature=self.end_temperature,
                base_weights=self.operator_base_weights,
                random_draw=random_flags[restart],
                team_order=team_orders.get(restart),
                acceptance=self.settings.acceptance_spec(),
                walk=self.settings.walk_spec(),
            )
            for restart in range(self.restarts)
        ]
        for outcome in _run_restarts(request, calendar, by_competition, jobs, workers):
            if outcome.error is not None:
                notes.append(outcome.error)
                continue
            for warning in outcome.warnings:
                if warning not in notes:
                    notes.append(warning)
            if not reported_empty_domains:
                reported_empty_domains = True
                if outcome.stuck_note:
                    notes.append(info(outcome.stuck_note))
            total_iterations += outcome.iterations
            overall_stats += outcome.stats
            candidates.append(outcome.candidate)
            restart_states.append((outcome.working, outcome.pinned))

        if replan is not None:
            # Every restart starts from the same schedule, so several often end on one.
            candidates = _distinct(candidates)
        chosen = select_diverse(candidates, request.top_n)

        if polish_budget_s > 0 and chosen:
            polish_iterations, polish_stats = _polish_candidates(
                chosen,
                candidates,
                restart_states,
                request,
                by_competition,
                budget_s=polish_budget_s,
                restarts=self.restarts,
                start_temperature=self.end_temperature,
                end_temperature=self.polish_end_temperature,
                notes=notes,
                iterations=polish_iterations_total,
                base_weights=self.operator_base_weights,
                acceptance=self.settings.acceptance_spec(),
            )
            total_iterations += polish_iterations
            overall_stats += polish_stats

        if replan is not None:
            _move_stuck(chosen, request, notes)

        # Polishing and re-plan moves can lift a later pick above an earlier one.
        chosen.sort(key=lambda c: c.score.sort_key)
        for position, candidate in enumerate(chosen, start=1):
            candidate.label = f"Option {position}"
            # After polishing, which replaces a candidate's matches.
            candidate.contingency_plan = plan_for(candidate.matches, request.constraints)
            candidate.slot_plans = plans_with_slots(slot_plans, candidate.round_slots)

        if not any(c.score.feasible for c in chosen):
            notes.append(
                error(
                    "No fully feasible schedule found — see the hard-rule rows in the breakdown "
                    "for what is still broken."
                )
            )

        return SolverResult(
            candidates=chosen,
            solver=self.name,
            iterations=total_iterations,
            elapsed_s=time.perf_counter() - started,
            notes=notes,
            search_stats=overall_stats,
            slot_plans=slot_plans,
        )


@dataclass
class _RestartJob:
    restart: int
    restarts: int
    seed: int
    budget_s: float
    iterations: int | None
    start_temperature: float
    end_temperature: float
    base_weights: tuple[float, ...]
    team_order: dict[str, list[str]] | None = None
    random_draw: bool = False
    acceptance: AcceptanceSpec = DEFAULT_ACCEPTANCE
    walk: WalkSpec = DEFAULT_WALK


def _random_draw_restart(restart: int, share: float) -> bool:
    """Whether restart `restart` starts from a random draw: `share` of the
    restarts, spread evenly."""
    return int((restart + 1) * share + 1e-9) > int(restart * share + 1e-9)


@dataclass
class _RestartOutcome:
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    stuck_note: str | None = None
    candidate: Candidate | None = None
    working: list[WorkingMatch] = field(default_factory=list)
    pinned: set[str] = field(default_factory=set)
    iterations: int = 0
    stats: SearchStats = field(default_factory=SearchStats)


def _run_restart(
    request: SolveRequest,
    calendar: SeasonCalendar,
    by_competition: dict[str, SeasonCalendar],
    job: _RestartJob,
) -> _RestartOutcome:
    """One restart from a fresh greedy schedule. Everything it draws comes from
    `job.seed`, so the result does not depend on when or where it runs."""
    replan = request.replan
    slot_plans = request.slot_plans
    try:
        if replan is not None:
            pinned, pin_warnings = set(replan.pinned_keys), []
            grounds = Grounds(request.world, request.season)
            # An open match whose ground has since closed moves to an open one (#244).
            initial = [
                m.model_copy(update={"venue": grounds.at(m.home_team, m.date, m.venue)})
                if m.key not in pinned and grounds.closed(m.venue, m.date)
                else m
                for m in replan.reference
            ]
        else:
            initial, pinned, pin_warnings = build_initial_schedule(
                request.world,
                request.season,
                request.competitions,
                job.seed,
                calendar,
                cup_schedules=request.cup_schedules,
                commitments=request.commitments,
                slot_plans=slot_plans,
                random_draw=job.random_draw,
                team_order=job.team_order,
            )
    except ValueError as exc:
        return _RestartOutcome(error=f"restart {job.restart}: {exc}")

    working = [
        WorkingMatch(
            competition_id=m.competition_id,
            home_team=m.home_team,
            away_team=m.away_team,
            leg=m.leg,
            round_index=m.round_index,
            date=m.date,
            venue=m.venue,
            slot=slot_plans[m.competition_id].slot_of(m.round_index),
            moved=m.moved,
        )
        for m in initial
    ]

    domains = DayDomains(
        by_competition,
        request.commitments,
        replan.freeze_before if replan else None,
        Grounds(request.world, request.season),
        home_ties(request.world, request.season, request.commitments),
    )
    stuck = domains.empty_fixtures([m for m in working if m.key not in pinned])
    # About the draw before any search: one the search cannot place breaks a hard rule.
    stuck_note = (
        f"In the first starting draw, {len(stuck)} fixture(s) had no open day in their round, "
        f"e.g. {stuck[0].key}; the search moves such fixtures, and one it could not place "
        "shows as a broken hard rule on its option"
        if stuck
        else None
    )

    pinned_at = [i for i, m in enumerate(working) if m.key in pinned]
    best, iterations, stats = _anneal(
        working,
        pinned,
        request,
        by_competition,
        seed=job.seed,
        budget_s=job.budget_s,
        start_temperature=job.start_temperature,
        end_temperature=job.end_temperature,
        restart_index=job.restart,
        total_restarts=job.restarts,
        iterations=job.iterations,
        base_weights=job.base_weights,
        acceptance=job.acceptance,
        walk=job.walk,
    )

    matches = [m.to_match() for m in best]
    matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
    matches = assign_kickoff_times(
        matches,
        request.competitions,
        request.season.fixed_requirements,
        _kickoffs(request),
        away_hours=away_road_hours(request.world, request.ctx.travel),
    )
    score = evaluate(matches, request.constraints, _with_detail(request.ctx))
    candidate = Candidate(
        matches=matches,
        score=score,
        label=f"Candidate (seed {job.seed})",
        seed=job.seed,
        round_slots=_round_slots(best),
    )
    return _RestartOutcome(
        warnings=list(pin_warnings),
        stuck_note=stuck_note,
        candidate=candidate,
        working=best,
        # A team swap renames a pinned match's key; the polish phase re-reads the keys.
        pinned={best[i].key for i in pinned_at},
        iterations=iterations,
        stats=stats,
    )


# Set in each pool worker so its restart can report progress to the parent.
_progress_queue: multiprocessing.Queue | None = None


def _init_worker(progress_queue: multiprocessing.Queue | None) -> None:
    global _progress_queue
    _progress_queue = progress_queue


def _run_restart_in_worker(
    request: SolveRequest,
    calendar: SeasonCalendar,
    by_competition: dict[str, SeasonCalendar],
    job: _RestartJob,
) -> _RestartOutcome:
    if _progress_queue is not None:
        request = replace(request, progress=_progress_queue.put)
    return _run_restart(request, calendar, by_competition, job)


def _run_restarts(
    request: SolveRequest,
    calendar: SeasonCalendar,
    by_competition: dict[str, SeasonCalendar],
    jobs: list[_RestartJob],
    workers: int,
) -> list[_RestartOutcome]:
    """The outcomes in restart order, whichever order the restarts finish in."""
    if workers == 1:
        return [_run_restart(request, calendar, by_competition, job) for job in jobs]

    progress = request.progress
    # Without a callback nothing reads the updates, so the workers send none.
    updates = multiprocessing.Queue() if progress is not None else None
    # A callback can't be pickled; workers send updates through the queue instead.
    shipped = replace(request, progress=None)
    outcomes: list[_RestartOutcome | None] = [None] * len(jobs)

    def forward() -> None:
        if updates is None:
            return
        while True:
            try:
                update = updates.get_nowait()
            except queue.Empty:
                return
            progress(update)

    pool = ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(updates,))
    try:
        pending = {
            pool.submit(_run_restart_in_worker, shipped, calendar, by_competition, job): index
            for index, job in enumerate(jobs)
        }
        while pending:
            done, _ = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
            forward()
            for future in done:
                outcomes[pending.pop(future)] = future.result()
    finally:
        _shut_down(pool, updates, forward)
    return [o for o in outcomes if o is not None]


def _shut_down(
    pool: ProcessPoolExecutor,
    updates: multiprocessing.Queue | None,
    forward: Callable[[], None],
) -> None:
    """Shut the pool down while still reading the progress queue.

    A worker cannot exit until its queued updates are written, and a write to a full pipe
    blocks until the parent reads, so a plain `shutdown()` can wait forever (#219).
    """
    closer = threading.Thread(target=pool.shutdown, kwargs={"cancel_futures": True})
    closer.start()
    try:
        while closer.is_alive():
            forward()
            closer.join(0.05)
        forward()
    finally:
        # Only left alive if the callback raised: discard the rest so the workers can exit.
        while closer.is_alive():
            with contextlib.suppress(queue.Empty):
                while updates is not None:
                    updates.get_nowait()
            closer.join(0.05)


def _kickoffs(request: SolveRequest) -> dict[str, str | None] | None:
    return request.replan.kickoffs if request.replan else None


def _distinct(candidates: list[Candidate]) -> list[Candidate]:
    seen: set[tuple] = set()
    kept = []
    for candidate in candidates:
        fingerprint = tuple(sorted((m.key, m.date) for m in candidate.matches))
        if fingerprint not in seen:
            seen.add(fingerprint)
            kept.append(candidate)
    return kept


def _round_slots(matches: list[WorkingMatch]) -> dict[tuple[str, int], RoundSlot]:
    """Where each round ended up: round-swap moves reorder rounds across slots."""
    return {(m.competition_id, m.round_index): m.slot for m in matches if m.slot is not None}


def _assign_missing_slots(matches: list[WorkingMatch], slot_plans: dict[str, SlotPlan]) -> None:
    """Fallback slots for states built outside `solve` (tests); `solve` sets
    them exactly, so production never reaches this."""
    dates_by_round: dict[tuple[str, int], list[date]] = {}
    for match in matches:
        if match.slot is None:
            dates_by_round.setdefault((match.competition_id, match.round_index), []).append(
                match.date
            )
    slots: dict[tuple[str, int], RoundSlot] = {}
    for (competition_id, round_index), dates in dates_by_round.items():
        earliest = min(dates)
        chosen = slot_plans[competition_id].chosen
        slots[(competition_id, round_index)] = next(
            (slot for slot in chosen if slot.contains(earliest)),
            min(chosen, key=lambda slot: abs((slot.default_day - earliest).days)),
        )
    for match in matches:
        if match.slot is None:
            match.slot = slots[(match.competition_id, match.round_index)]


def _polish_candidates(
    chosen: list[Candidate],
    candidates: list[Candidate],
    restart_states: list[tuple[list[WorkingMatch], set[str]]],
    request: SolveRequest,
    calendars: dict[str, SeasonCalendar],
    budget_s: float,
    restarts: int,
    start_temperature: float,
    end_temperature: float,
    notes: list[str],
    iterations: int | None = None,
    base_weights: Sequence[float] | None = None,
    acceptance: AcceptanceSpec = DEFAULT_ACCEPTANCE,
) -> tuple[int, SearchStats]:
    """Anneal each shortlisted candidate further from its own final state, at a
    low temperature so moves stay local (espenhk/espenhk-hobby-projects#98).

    A polished candidate replaces the original only when it scores strictly
    better, so this phase can never leave a schedule worse than phase one
    found it.
    """
    per_candidate_budget = budget_s / len(chosen)
    per_candidate_iterations = None if iterations is None else max(1, iterations // len(chosen))
    total_iterations = 0
    stats = SearchStats()
    improved = 0

    for position, candidate in enumerate(chosen):
        source_index = next(i for i, c in enumerate(candidates) if c is candidate)
        working_state, pinned = restart_states[source_index]
        working_copy = [replace(m) for m in working_state]

        polished, iterations, restart_stats = _anneal(
            working_copy,
            pinned,
            request,
            calendars,
            seed=candidate.seed + 1_000_003 + position,
            budget_s=per_candidate_budget,
            start_temperature=start_temperature,
            end_temperature=end_temperature,
            restart_index=restarts + position,
            total_restarts=restarts + len(chosen),
            iterations=per_candidate_iterations,
            base_weights=base_weights,
            acceptance=acceptance,
        )
        total_iterations += iterations
        stats += restart_stats

        matches = [m.to_match() for m in polished]
        matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
        matches = assign_kickoff_times(
            matches,
            request.competitions,
            request.season.fixed_requirements,
            _kickoffs(request),
            away_hours=away_road_hours(request.world, request.ctx.travel),
        )
        score = evaluate(matches, request.constraints, _with_detail(request.ctx))
        if score.sort_key < candidate.score.sort_key:
            candidate.matches = matches
            candidate.score = score
            candidate.round_slots = _round_slots(polished)
            improved += 1

    if improved:
        notes.append(
            info(f"polish phase refined {improved} of {len(chosen)} shortlisted candidate(s)")
        )
    return total_iterations, stats


def _move_stuck(chosen: list[Candidate], request: SolveRequest, notes: list[str]) -> None:
    """A revision may have a match that no day of its slot clears of a cup or
    European date, or leaves a fallback for, which no annealing move can repair:
    move it out of the slot (#220, #245)."""
    replan = request.replan
    frame = request.frame
    trees = (frame.cup_trees, frame.uefa_trees) if frame else ()
    moved = 0
    for candidate in chosen:
        moves, stuck = repair_stuck(
            request.world,
            request.season,
            request.competitions,
            request.commitments,
            request.constraints,
            request.ctx,
            candidate.matches,
            replan.pinned_keys,
            replan.freeze_before,
            trees,
            replan.reference_dates,
            frozen=replan.frozen_keys,
        )
        for key, reason in stuck.items():
            line = f"{key} still breaks a hard rule and was not moved out of its slot: {reason}"
            if error(line) not in notes:
                notes.append(error(line))
        if not moves:
            continue
        grounds = Grounds(request.world, request.season, replan.frozen_keys)
        matches = apply_moves(candidate.matches, moves, grounds)
        matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
        candidate.matches = assign_kickoff_times(
            matches,
            request.competitions,
            request.season.fixed_requirements,
            _kickoffs(request),
            away_hours=away_road_hours(request.world, request.ctx.travel),
        )
        candidate.score = evaluate(
            candidate.matches, request.constraints, _with_detail(request.ctx)
        )
        moved += 1
    if moved:
        notes.append(
            info(
                f"{moved} option(s) moved a match out of its round's slot, as the search "
                "found no day in the slot that satisfied the cup, European and fallback rules"
            )
        )


def _with_detail(ctx: EvalContext) -> EvalContext:
    return EvalContext(
        world=ctx.world,
        season=ctx.season,
        travel=ctx.travel,
        detail=True,
        away_pairing_max_hours=ctx.away_pairing_max_hours,
    )


@dataclass(slots=True)
class _CostResult:
    cost: float
    # Ids of hard constraints this scenario broke — empty means viable.
    hard_ids: tuple[str, ...]


def _cost(
    matches: list[WorkingMatch], constraints: list[Constraint], ctx: EvalContext
) -> _CostResult:
    index = ScheduleIndex(matches)  # type: ignore[arg-type]
    cost = 0.0
    hard_ids: list[str] = []
    for constraint in constraints:
        result = constraint.evaluate(index, ctx)
        if result.kind == "hard":
            cost += result.count * HARD_PENALTY
            if result.count:
                hard_ids.append(constraint.id)
        else:
            cost -= result.total
    return _CostResult(cost, tuple(hard_ids))


# Moves between full resyncs of the scorer. A rule with a wrong `delta_scope`
# would drift silently; the property test is what catches that, this bounds how
# long any residual float drift can live (#11).
_RESYNC_EVERY = 4096
# Moves between re-targeting a time-budgeted run's iteration count from its
# measured pace.
_PACE_EVERY = 512
_FIRST_PACE = 128
_PROVISIONAL_ITERATIONS = 2_000
_REWEIGHT_EVERY = 500
_MAX_IDLE_DRAWS = 200_000


def _anneal(
    matches: list[WorkingMatch],
    pinned: set[str],
    request: SolveRequest,
    calendars: dict[str, SeasonCalendar],
    seed: int,
    budget_s: float,
    start_temperature: float,
    end_temperature: float,
    restart_index: int = 0,
    total_restarts: int = 1,
    iterations: int | None = None,
    base_weights: Sequence[float] | None = None,
    acceptance: AcceptanceSpec = DEFAULT_ACCEPTANCE,
    walk: WalkSpec = DEFAULT_WALK,
) -> tuple[list[WorkingMatch], int, SearchStats]:
    """Anneal `matches` in place and return the best state seen.

    With `iterations`, runs exactly that many moves, so the seed fixes the
    result. Without, the move count follows the measured pace so the run fills
    `budget_s`. Cooling follows move progress either way.

    With the infeasible walk on (#127), for the first share of the moves the operators it
    covers are scored without pruning and every decision is priced by the walk (a violation
    costs its adaptive weight). The state returned is the best by the scorer's cost, in which
    a violation outweighs any soft gain, so a feasible state seen is never passed over for an
    infeasible one, and an ending in infeasible territory falls back to it.
    """
    if any(m.slot is None for m in matches):
        plans = request.slot_plans or resolve_slot_plans(
            request, build_calendar(request.world, request.season)
        )
        _assign_missing_slots(matches, plans)

    scorer = DeltaScorer(matches, request.constraints, request.ctx)
    moves = _MoveSet(
        matches, pinned, request, calendars, live=scorer.live, base_weights=base_weights
    )
    rng = random.Random(seed)

    current_cost = scorer.cost
    best_cost = current_cost
    best_snapshot = _capture_all(matches)
    # The state being searched is the best so far and `best_snapshot` is stale:
    # the copy is deferred until a move leaves it, since improving runs would
    # otherwise copy the whole schedule on every step.
    best_is_current = False

    paced = iterations is None
    total_iterations = _PROVISIONAL_ITERATIONS if paced else max(1, iterations)
    next_pace = _FIRST_PACE
    rule = acceptance.build(start_temperature, end_temperature, current_cost)
    penalty_walk = walk.build()
    current_hard = scorer.hard_count if penalty_walk is not None else 0
    stats = SearchStats()
    # Throttled by iteration count: a clock poll every iteration would be the
    # one genuinely costly thing in this loop. ~40 updates per restart is
    # plenty for a human watching a terminal.
    report_every = max(1, total_iterations // 40)
    started = time.perf_counter()

    tried = [0] * _OPERATORS
    improved = [0] * _OPERATORS
    done = 0
    idle_draws = 0
    while done < total_iterations:
        if paced and done >= next_pace:
            next_pace = done + _PACE_EVERY
            elapsed = time.perf_counter() - started
            if elapsed >= budget_s:
                break
            total_iterations = done + max(1, round((budget_s - elapsed) * done / elapsed))
            report_every = max(1, total_iterations // 40)

        anneal_progress = done / max(1, total_iterations - 1)
        temperature = rule.temperature(anneal_progress)

        undo = moves.apply(rng)
        if undo is None:
            # A schedule with nothing movable would otherwise spin here. Only a
            # run of idle draws counts: a fifth or so of draws on a real season
            # find nothing to move, which must not cut a long run short.
            idle_draws += 1
            if idle_draws > _MAX_IDLE_DRAWS:
                break
            continue
        idle_draws = 0
        done += 1
        operator = moves.last_operator
        tried[operator] += 1

        walking = penalty_walk is not None and penalty_walk.active(anneal_progress)
        # The operator set only decides which moves may add a violation; while the walk is
        # active every decision, repairs included, is priced by it.
        may_add_violations = walking and penalty_walk.may_add_violations(operator)
        new_cost, hard_ids = scorer.propose(
            [entry[0] for entry in undo], prune=not may_add_violations
        )
        stats.investigated += 1
        if hard_ids:
            stats.hard_violation_scenarios += 1
            stats.hard_violation_counts.update(hard_ids)
        else:
            stats.feasible += 1

        if walking:
            decided_new = penalty_walk.cost(new_cost, scorer.proposed_hard)
            decided_current = penalty_walk.cost(current_cost, current_hard)
            temperature = penalty_walk.temperature(temperature, current_hard, scorer.proposed_hard)
        else:
            decided_new, decided_current = new_cost, current_cost
        delta = decided_new - decided_current
        new_best = False

        if rule.accept(delta, decided_new, decided_current, temperature, rng):
            if best_is_current and new_cost >= best_cost:
                # Leaving the best state: its snapshot is the matches as they
                # were before this move.
                best_snapshot = _capture_all(matches)
                for entry in undo:
                    best_snapshot[entry[0]] = entry
                best_is_current = False
            scorer.accept()
            current_cost = new_cost
            if penalty_walk is not None:
                current_hard = scorer.hard_count
            if delta < 0:
                improved[operator] += 1
            if new_cost < best_cost:
                best_cost = new_cost
                best_is_current = True
                new_best = True
        else:
            _restore(matches, undo)
            scorer.reject()
        rule.settle(current_cost, new_best)
        if walking:
            penalty_walk.settle(current_hard)

        if done % _REWEIGHT_EVERY == 0:
            moves.reweight(improved)
            improved = [0] * _OPERATORS
        if done % _RESYNC_EVERY == 0:
            scorer.resync()
            correction = scorer.cost - current_cost
            current_cost += correction
            best_cost += correction
            rule.rebase(correction)
            if penalty_walk is not None:
                current_hard = scorer.hard_count

        if request.progress is not None and done % report_every == 0:
            request.progress(
                ProgressUpdate(
                    restart=restart_index,
                    total_restarts=total_restarts,
                    iterations=done,
                    total_iterations=total_iterations,
                    stats=stats.copy(),
                )
            )

    if not best_is_current:
        _restore(matches, best_snapshot)
    return matches, done, stats


def _capture_all(matches: list[WorkingMatch]) -> list[_Snapshot]:
    return [_snap(i, m) for i, m in enumerate(matches)]


def _snap(index: int, match: WorkingMatch) -> _Snapshot:
    return (
        index,
        match.home_team,
        match.away_team,
        match.date,
        match.venue,
        match.slot,
        match.round_index,
    )


def _restore(matches: list[WorkingMatch], snapshot: list[_Snapshot]) -> None:
    for index, home, away, day, venue, slot, round_index in snapshot:
        match = matches[index]
        match.home_team = home
        match.away_team = away
        match.date = day
        match.venue = venue
        match.slot = slot
        match.round_index = round_index


def _settle_grounds(
    grounds: Grounds, matches: list[WorkingMatch], snapshot: list[_Snapshot]
) -> None:
    """Move a paired match to its ground after a move touched it or the other
    fixture (#261), adding it to `snapshot` so scoring and undo see it."""
    changed = {entry[0] for entry in snapshot}
    # Cheap enough for every move: most touch no home match of a paired team.
    if not any(matches[i].home_team in grounds.paired_homes for i in changed):
        return
    for i, venue in grounds.repair(matches, changed).items():
        if i not in changed:
            snapshot.append(_snap(i, matches[i]))
        matches[i].venue = venue


_OPERATORS = 6
_MIN_WEIGHT = 0.03
# Pseudo-improvements spread over the base mix, so a window with few real ones
# leaves the weights near it.
_WEIGHT_PRIOR = 2.0


def _date_of(match: WorkingMatch) -> date:
    return match.date


class _MoveSet:
    """The six move operators, plus the indexes they need to run cheaply.

    Every operator proposes only dates inside the match's round slot and
    drops a proposal that would put a team on a blackout, cup or European
    date (`DayDomains`), so the scorer only sees moves that can be viable (#7).
    With the scorer's `live` index, the shift operator also checks rest and
    double-booking against it instead of scanning the whole schedule (#11);
    `reweight` shifts the operator mix towards whichever has been improving
    the schedule.
    """

    def __init__(
        self,
        matches: list[WorkingMatch],
        pinned: set[str],
        request: SolveRequest,
        calendars: dict[str, SeasonCalendar],
        live: LiveIndex | None = None,
        base_weights: Sequence[float] | None = None,
    ) -> None:
        self._live = live
        self._base_weights = base_weights or LocalSearchSettings().operator_base_weights
        replan = request.replan
        self._grounds = Grounds(request.world, request.season, replan.frozen_keys if replan else ())
        self._ties = home_ties(request.world, request.season, request.commitments)
        self._domains = DayDomains(
            calendars,
            request.commitments,
            replan.freeze_before if replan else None,
            self._grounds,
            self._ties,
        )
        # The coarse and partial moves reshuffle rounds and teams, which a
        # revision must not (#13); a zero base weight switches one off (#99).
        coarse = replan is None
        self._enabled = tuple(
            on and weight > 0
            for on, weight in zip(
                (True, coarse, True, coarse, coarse, coarse), self._base_weights, strict=True
            )
        )
        self._last_enabled = max(i for i, on in enumerate(self._enabled) if on)
        # A revision's switched-off operators leave the others' mix, and its
        # reweighting, as if they were not there.
        dropped = sum(w for w, on in zip(self._base_weights, self._enabled, strict=True) if not on)
        self._prior = (
            list(self._base_weights) if dropped == 0 else self._normalised(self._base_weights)
        )
        self._weights = list(self._prior)
        self._cuts = self._cumulative(self._weights)
        self.last_operator = 0
        self._matches = matches
        self._pinned = pinned
        self._world = request.world
        self._calendars = calendars
        self._competitions = {c.id: c for c in request.competitions}
        self._club_of = {team_id: team.club_id for team_id, team in request.world.teams.items()}
        self._max_gap = max((c.min_rest_days + 1 for c in request.competitions), default=1)

        # Pinned matches are tracked by list position, not by key: a key
        # contains the home team, and the orientation moves rewrite that.
        # A moved match stays where it was put, in a fresh search too (#186).
        self._pinned_indexes = {i for i, m in enumerate(matches) if m.moved or m.key in pinned}
        self._movable = [i for i in range(len(matches)) if i not in self._pinned_indexes]
        # A pinned round's date is team-agnostic, so a team swap may relabel its
        # matches; a hard requirement names its home team and must not (#148),
        # and a moved match is one particular pairing.
        hard = {
            (r.competition, r.home_team, r.date)
            for r in request.season.fixed_requirements
            if r.hard
        }
        self._requirement_indexes = {
            i
            for i in self._pinned_indexes
            if matches[i].moved
            or (matches[i].competition_id, matches[i].home_team, matches[i].date) in hard
        }

        self._indexes_by_round: dict[tuple[str, int], list[int]] = {}
        # Each match's round as `_indexes_by_round` has it, and the matches a partial
        # move last renumbered, whose round the index re-reads before the next move
        # because the undo is a module function that cannot update it.
        self._round_of = [m.round_index for m in matches]
        self._renumbered: list[int] = []
        for i, match in enumerate(matches):
            self._indexes_by_round.setdefault((match.competition_id, match.round_index), []).append(
                i
            )

        self._rounds_by_leg: dict[tuple[str, int], list[int]] = {}
        for (competition_id, round_index), indexes in self._indexes_by_round.items():
            leg = matches[indexes[0]].leg
            self._rounds_by_leg.setdefault((competition_id, leg), []).append(round_index)

        self._indexes_by_competition: dict[str, list[int]] = {}
        for i, match in enumerate(matches):
            self._indexes_by_competition.setdefault(match.competition_id, []).append(i)

        # Mirror map: A-v-B <-> B-v-A, in whatever rounds they sit. Precomputed
        # because a linear scan of 240 matches would dominate the orientation move's cost.
        self._mirror_of: dict[int, int] = {}
        seen: dict[tuple[str, str, str], int] = {}
        for i, match in enumerate(matches):
            pair = tuple(sorted((match.home_team, match.away_team)))
            lookup = (match.competition_id, pair[0], pair[1])
            partner = seen.pop(lookup, None)
            if partner is None:
                seen[lookup] = i
            else:
                self._mirror_of[i] = partner
                self._mirror_of[partner] = i

    @staticmethod
    def _cumulative(weights: list[float]) -> list[float]:
        cuts, running = [], 0.0
        for weight in weights[:-1]:
            running += weight
            cuts.append(running)
        return cuts

    def apply(self, rng: random.Random) -> list[_Snapshot] | None:
        self._reindex_rounds()
        roll = rng.random()
        operator = next((i for i, cut in enumerate(self._cuts) if roll < cut), self._last_enabled)
        self.last_operator = operator
        snapshot = self._operate(operator, rng)
        if snapshot:
            _settle_grounds(self._grounds, self._matches, snapshot)
        return snapshot

    def _operate(self, operator: int, rng: random.Random) -> list[_Snapshot] | None:
        if operator == 0:
            return self._shift_day(rng)
        if operator == 1:
            return self._swap_rounds(rng)
        if operator == 2:
            return self._flip_orientation(rng)
        if operator == 3:
            return self._swap_teams(rng)
        if operator == 4:
            return self._swap_round_loop(rng)
        return self._swap_team_chain(rng)

    def reweight(self, improved: list[int]) -> None:
        """Move the operator mix towards the operators that produced the recent
        improvements, keeping every one above a floor so none starves."""
        total = sum(improved)
        shares = [
            (improved[i] + _WEIGHT_PRIOR * self._prior[i]) / (total + _WEIGHT_PRIOR)
            for i in range(_OPERATORS)
        ]
        blended = [
            max(0.5 * w + 0.5 * share, _MIN_WEIGHT)
            for w, share in zip(self._weights, shares, strict=True)
        ]
        self._weights = self._normalised(blended)
        self._cuts = self._cumulative(self._weights)

    def _normalised(self, weights: Sequence[float]) -> list[float]:
        """`weights` scaled to sum to one, a disabled operator's share gone."""
        live = [w if on else 0.0 for w, on in zip(weights, self._enabled, strict=True)]
        norm = sum(live)
        return [w / norm for w in live]

    # -- date admissibility ---------------------------------------------------

    def _date_ok(self, home: str, away: str, venue: str, competition_id: str, day: date) -> bool:
        """Whether `day` clears the blackouts and the hard commitments of both
        teams."""
        return self._domains.allows(home, away, venue, competition_id, day)

    def _quota_allows(self, index: int, day: date) -> bool:
        """Whether `day`'s weekday still has room in the match's round."""
        match = self._matches[index]
        limit = self._competitions[match.competition_id].day_quota.get(WEEKDAYS[day.weekday()])
        if limit is None:
            return True
        taken = sum(
            1
            for i in self._indexes_by_round[(match.competition_id, match.round_index)]
            if i != index and self._matches[i].date.weekday() == day.weekday()
        )
        return taken < limit

    def _round_within_quota(self, competition_id: str, round_index: int) -> bool:
        quota = self._competitions[competition_id].day_quota
        if not quota:
            return True
        counts: dict[int, int] = {}
        for i in self._indexes_by_round[(competition_id, round_index)]:
            weekday = self._matches[i].date.weekday()
            counts[weekday] = counts.get(weekday, 0) + 1
        return all(n <= quota.get(WEEKDAYS[w], n) for w, n in counts.items())

    def _neighbours_ok(self, index: int, day: date) -> bool:
        """Whether `day` leaves both teams their rest and double-books neither
        the venue nor the club's home day, given every other match as placed."""
        live = self._live
        if live is None:
            return self._neighbours_ok_scan(index, day)
        match = self._matches[index]
        venue = self._grounds.at(match.home_team, day, match.venue)
        club = self._club_of[match.home_team]
        for other in live.by_date.get(day, ()):
            if other is not match and (
                other.venue == venue or self._club_of[other.home_team] == club
            ):
                return False
        own_gap = self._gap_of(match)
        max_gap = self._max_gap
        for team in (match.home_team, match.away_team):
            dated = live.by_team.get(team, ())
            at = bisect_left(dated, day, key=_date_of)
            for other in dated[at:]:
                delta = (other.date - day).days
                if delta >= max_gap:
                    break
                if other is not match and delta < max(own_gap, self._gap_of(other)):
                    return False
            for other in reversed(dated[:at]):
                delta = (day - other.date).days
                if delta >= max_gap:
                    break
                if other is not match and delta < max(own_gap, self._gap_of(other)):
                    return False
        return True

    def _neighbours_ok_scan(self, index: int, day: date) -> bool:
        """`_neighbours_ok` by scanning every match: for a move set without a
        live index, and what the indexed check is tested against."""
        match = self._matches[index]
        home, away = match.home_team, match.away_team
        venue = self._grounds.at(home, day, match.venue)
        club = self._club_of[home]
        own_gap = self._gap_of(match)
        for i, other in enumerate(self._matches):
            if i == index:
                continue
            # Matches far enough apart for both rests cannot conflict; a nearer
            # one conflicts if it shares a team, or a venue/club on the same day.
            delta = abs((other.date - day).days)
            if delta >= own_gap and delta >= self._gap_of(other):
                continue
            if delta == 0 and (other.venue == venue or self._club_of[other.home_team] == club):
                return False
            if (home in (other.home_team, other.away_team)) or (
                away in (other.home_team, other.away_team)
            ):
                return False
        return True

    def _gap_of(self, match: WorkingMatch) -> int:
        return self._competitions[match.competition_id].min_rest_days + 1

    # -- fine: move one match to another day of its slot --------------------

    def _shift_day(self, rng: random.Random) -> list[_Snapshot] | None:
        if not self._movable:
            return None
        index = rng.choice(self._movable)
        match = self._matches[index]
        if match.slot is None or match.competition_id not in self._competitions:
            return None

        options = [
            day
            for day in self._domains.days(match.slot, match.home_team, match.away_team, match.venue)
            if day != match.date
            and self._quota_allows(index, day)
            and self._neighbours_ok(index, day)
        ]
        if not options:
            return None

        snapshot = [_snap(index, match)]
        match.date = rng.choice(options)
        match.venue = self._grounds.at(match.home_team, match.date, match.venue)
        return snapshot

    # -- medium: exchange two rounds' slots within a leg ---------------------

    def _swap_rounds(self, rng: random.Random) -> list[_Snapshot] | None:
        keys = [k for k, rounds in self._rounds_by_leg.items() if len(rounds) >= 2]
        if not keys:
            return None
        competition_id, leg = rng.choice(keys)
        rounds = self._rounds_by_leg[(competition_id, leg)]
        round_a, round_b = rng.sample(rounds, 2)

        indexes_a = self._indexes_by_round[(competition_id, round_a)]
        indexes_b = self._indexes_by_round[(competition_id, round_b)]
        slot_a = self._matches[indexes_a[0]].slot
        slot_b = self._matches[indexes_b[0]].slot
        if slot_a is None or slot_b is None or slot_a == slot_b:
            return None

        snapshot: list[_Snapshot] = []
        for indexes, source, target in ((indexes_a, slot_a, slot_b), (indexes_b, slot_b, slot_a)):
            for index in indexes:
                match = self._matches[index]
                if index in self._pinned_indexes:
                    # A pinned match anchors its round; moving the round would
                    # break the requirement it satisfies.
                    return self._abort(snapshot)
                snapshot.append(_snap(index, match))
                match.date = _carry_over(match.date, source, target)
                match.venue = self._grounds.at(match.home_team, match.date, match.venue)
                match.slot = target
                if not self._date_ok(
                    match.home_team, match.away_team, match.venue, competition_id, match.date
                ):
                    return self._abort(snapshot)

        if not (
            self._round_within_quota(competition_id, round_a)
            and self._round_within_quota(competition_id, round_b)
        ):
            return self._abort(snapshot)
        return snapshot

    def _abort(self, snapshot: list[_Snapshot]) -> None:
        _restore(self._matches, snapshot)
        self._reindex_rounds()
        return None

    # -- partial: renumber the matches of a loop or chain -------------------

    def _reindex_rounds(self) -> None:
        for index in self._renumbered:
            now = self._matches[index].round_index
            was = self._round_of[index]
            if now != was:
                competition_id = self._matches[index].competition_id
                self._indexes_by_round[(competition_id, was)].remove(index)
                self._indexes_by_round[(competition_id, now)].append(index)
                self._round_of[index] = now
        self._renumbered = []

    def _renumber(self, snapshot: list[_Snapshot], moves: list[tuple[int, int]]) -> bool:
        """Give each (match index, round) its new round, with that round's slot and
        the day in it at the same offset. False when a pinned match is in the way
        or a blackout or weekday quota refuses; the caller then aborts."""
        matches = self._matches
        slot_of = {
            round_index: matches[
                self._indexes_by_round[(matches[index].competition_id, round_index)][0]
            ].slot
            for index, round_index in moves
        }
        touched = {(matches[i].competition_id, self._round_of[i]) for i, _ in moves}
        touched.update((matches[i].competition_id, r) for i, r in moves)
        self._renumbered = [i for i, _ in moves]
        for index, round_index in moves:
            match = matches[index]
            source, target = match.slot, slot_of[round_index]
            if index in self._pinned_indexes or source is None or target is None:
                return False
            snapshot.append(_snap(index, match))
            match.round_index = round_index
            match.slot = target
            match.date = _carry_over(match.date, source, target)
            match.venue = self._grounds.at(match.home_team, match.date, match.venue)
        renumbered = self._renumbered
        self._reindex_rounds()
        self._renumbered = renumbered
        if not all(self._round_within_quota(c, r) for c, r in touched):
            return False
        return all(
            self._date_ok(m.home_team, m.away_team, m.venue, m.competition_id, m.date)
            for m in (matches[i] for i, _ in moves)
        )

    def _swap_round_loop(self, rng: random.Random) -> list[_Snapshot] | None:
        """Two rounds of a leg are two perfect matchings, which together form
        closed loops of teams; the matches of one loop trade rounds."""
        keys = [k for k, rounds in self._rounds_by_leg.items() if len(rounds) >= 2]
        if not keys:
            return None
        competition_id, leg = rng.choice(keys)
        round_a, round_b = rng.sample(self._rounds_by_leg[(competition_id, leg)], 2)
        in_a = self._indexes_by_round[(competition_id, round_a)]
        in_b = self._indexes_by_round[(competition_id, round_b)]

        by_team: dict[str, list[int]] = {}
        for index in (*in_a, *in_b):
            match = self._matches[index]
            by_team.setdefault(match.home_team, []).append(index)
            by_team.setdefault(match.away_team, []).append(index)
        loop = self._loop_through(rng.choice((*in_a, *in_b)), by_team)
        if len(loop) == len(in_a) + len(in_b):
            return None  # the whole of both rounds is `swap_rounds`
        moves = [(i, round_b if self._round_of[i] == round_a else round_a) for i in loop]
        snapshot: list[_Snapshot] = []
        if not self._renumber(snapshot, moves):
            return self._abort(snapshot)
        return snapshot

    def _loop_through(self, start: int, by_team: dict[str, list[int]]) -> list[int]:
        """The matches reachable from `start` by sharing a team."""
        seen = {start}
        queue = [start]
        while queue:
            match = self._matches[queue.pop()]
            for team in (match.home_team, match.away_team):
                for other in by_team[team]:
                    if other not in seen:
                        seen.add(other)
                        queue.append(other)
        return sorted(seen)

    # -- who travels: flip a mirrored pair, both legs together --------------

    def _flip_orientation(self, rng: random.Random) -> list[_Snapshot] | None:
        if not self._movable:
            return None
        index = rng.choice(self._movable)
        match = self._matches[index]

        # Flipping only one leg would leave a pair meeting twice at the same
        # ground, so find the mirror and flip both.
        mirror_index = self._find_mirror(index)
        if mirror_index is None:
            return None
        if mirror_index in self._pinned_indexes:
            return None
        mirror = self._matches[mirror_index]

        snapshot = [
            _snap(index, match),
            _snap(mirror_index, mirror),
        ]
        for target in (match, mirror):
            target.home_team, target.away_team = target.away_team, target.home_team
            target.venue = self._grounds.of(target.home_team, target.date)
            teams = (target.home_team, target.away_team)
            if not self._calendars[target.competition_id].is_allowed(
                target.date, target.venue
            ) or self._ties.blocking(target.venue, target.date, teams):
                return self._abort(snapshot)
        return snapshot

    def _find_mirror(self, index: int) -> int | None:
        return self._mirror_of.get(index)

    # -- coarse: exchange two teams' entire seasons -------------------------

    def _swap_teams(self, rng: random.Random) -> list[_Snapshot] | None:
        competition_id = rng.choice(list(self._indexes_by_competition))
        competition = self._competitions.get(competition_id)
        if competition is None or len(competition.teams) < 2:
            return None
        team_a, team_b = rng.sample(list(competition.teams), 2)

        snapshot: list[_Snapshot] = []
        for index in self._indexes_by_competition[competition_id]:
            match = self._matches[index]
            if team_a not in (match.home_team, match.away_team) and team_b not in (
                match.home_team,
                match.away_team,
            ):
                continue
            if index in self._requirement_indexes:
                return self._abort(snapshot)
            snapshot.append(_snap(index, match))
            match.home_team = _swap(match.home_team, team_a, team_b)
            match.away_team = _swap(match.away_team, team_a, team_b)
            match.venue = self._grounds.of(match.home_team, match.date)
            if not self._date_ok(
                match.home_team, match.away_team, match.venue, competition_id, match.date
            ):
                return self._abort(snapshot)

        return snapshot or None

    def _swap_team_chain(self, rng: random.Random) -> list[_Snapshot] | None:
        """Teams A and B in one leg: A's match against an opponent and B's match
        against the same opponent trade rounds. Following that from one opponent
        to the next closes a chain of rounds, over which A and B have swapped
        opponents."""
        keys = [k for k, rounds in self._rounds_by_leg.items() if len(rounds) >= 3]
        if not keys:
            return None
        competition_id, leg = rng.choice(keys)
        competition = self._competitions.get(competition_id)
        if competition is None:
            return None
        team_a, team_b = rng.sample(list(competition.teams), 2)

        match_of: dict[str, dict[int, int]] = {team_a: {}, team_b: {}}  # round -> match
        for round_index in self._rounds_by_leg[(competition_id, leg)]:
            for index in self._indexes_by_round[(competition_id, round_index)]:
                match = self._matches[index]
                for team in (team_a, team_b):
                    if team in (match.home_team, match.away_team):
                        match_of[team][round_index] = index
        if match_of[team_a].keys() != match_of[team_b].keys():
            return None  # a bye round: no chain closes

        def opponent(team: str, round_index: int) -> str:
            match = self._matches[match_of[team][round_index]]
            return match.away_team if match.home_team == team else match.home_team

        round_of_b = {opponent(team_b, r): r for r in match_of[team_b]}
        if team_a not in round_of_b:
            return None
        meeting = round_of_b[team_a]
        start = rng.choice([r for r in match_of[team_a] if r != meeting])
        moves: list[tuple[int, int]] = []
        current = start
        while True:
            target = round_of_b[opponent(team_a, current)]
            moves.append((match_of[team_a][current], target))
            moves.append((match_of[team_b][target], current))
            current = target
            if current == start:
                break
        snapshot: list[_Snapshot] = []
        if not self._renumber(snapshot, moves):
            return self._abort(snapshot)
        return snapshot


def _carry_over(day: date, source: RoundSlot, target: RoundSlot) -> date:
    """`day`'s counterpart in `target`: the slot day nearest the same offset
    from the slot's default day."""
    wanted = target.default_day + (day - source.default_day)
    return min(target.days, key=lambda d: (abs((d - wanted).days), d))


def _swap(team: str, a: str, b: str) -> str:
    if team == a:
        return b
    if team == b:
        return a
    return team
