"""Fix-and-optimise on top of the annealer: `--solver alns` (#101).

Phase 1 is plain local search (`LocalSearchScheduler`), which gets close. Phase 2 takes each
of its options in turn, frees a small part of the schedule, re-solves that part exactly with
CP-SAT's day model (`_build_level_two`) with everything else held fixed, and keeps the result
only if the shared scorer (`DeltaScorer`) says the schedule got cheaper. CP-SAT's objective
leaves four soft rules out, so it is never the judge.

The repair model is built from the option's own matches, not from CP-SAT's pairings: each match
keeps its round, slot and pairing, so an option the annealer reshaped with partial round or team
swaps is repaired as it stands. What a sub-solve may change is the match day within the round's
slot and, for both legs of a pairing freed together, which side hosts. Rounds are never moved
between slots; that would need a Level 1 model over the option's own pairings.

Two neighbourhoods are drawn uniformly: the matches named by the worst-scoring events of the
current `Score` (hard violations first), and both legs of random pairings of one dual club's
teams. Each grows when its sub-solve proves optimality and shrinks when it hits its limit.
"""

from __future__ import annotations

import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import accumulate

from ..contingency import plan_for
from ..model.calendar import build_calendar
from ..model.schema import Fixture
from ..rounds.kickoff import assign_kickoff_times, away_road_hours
from ..scoring.base import Score, evaluate
from ..scoring.incremental import DeltaScorer
from ..scoring.soft import _team_pairs
from .base import (
    DIVERSITY_THRESHOLD,
    Candidate,
    Note,
    ProgressUpdate,
    SearchStats,
    SolveRequest,
    SolverResult,
    SolverUnavailableError,
    divergence,
    info,
    plans_with_slots,
    resolve_slot_plans,
)
from .cpsat import _build_level_two, _complete_hint, _forced_day, _Meter, _Placed, _Problem, _scaled
from .local_search import (
    LocalSearchScheduler,
    WorkingMatch,
    _assign_missing_slots,
    _kickoffs,
    _restore,
    _round_slots,
    _settle_grounds,
    _snap,
    _with_detail,
)
from .settings import AlnsSettings, CpSatSettings, LocalSearchSettings

_ONE_DAY = timedelta(days=1)
_GROW = 1.5
_MIN_SHARE, _MAX_SHARE = 0.01, 0.25
_MIN_FREED = 4
# A neighbourhood around a match also takes the other matches of its teams this close in time.
_RELATED_DAYS = 10
# The scorer's gain a step must show to count as an improvement, above float noise.
_EPSILON = 1e-6
_RESYNC_EVERY = 16


@dataclass
class AlnsAudit:
    """What the sub-solves did, for the notes and the benchmark; `last_audit` on the scheduler."""

    sub_solves: int = 0
    # Scorer's cost dropped: the step was kept.
    improved: int = 0
    # CP-SAT's objective rose and the scorer's cost did not drop.
    model_only: int = 0
    # Changed the schedule without moving either objective (a tie or a trade the scorer prices equally).
    neutral: int = 0
    unchanged: int = 0
    # Sub-solves run from a partial hint because the current schedule is not a point of the model.
    fallbacks: int = 0
    # Sub-solves that ended FEASIBLE (at their limit) rather than OPTIMAL.
    at_limit: int = 0
    # Came back below the incumbent in CP-SAT's own objective; the bound makes this 0.
    worse: int = 0
    infeasible: int = 0
    timed_out: int = 0
    skipped_empty: int = 0
    # Options whose final score, with kickoff times, was no better than the annealed one.
    reverted_options: int = 0
    by_neighbourhood: dict[str, list[int]] = field(default_factory=dict)

    def tally(self, name: str, kept: bool) -> None:
        tried_kept = self.by_neighbourhood.setdefault(name, [0, 0])
        tried_kept[0] += 1
        tried_kept[1] += kept


class _Option:
    """One annealed option and the state phase 2 works on."""

    def __init__(
        self, candidate: Candidate, request: SolveRequest, slot_plans, position: int
    ) -> None:
        self.candidate = candidate
        self.position = position
        self.start_key = candidate.score.sort_key
        self.working = [
            WorkingMatch(
                competition_id=m.competition_id,
                home_team=m.home_team,
                away_team=m.away_team,
                leg=m.leg,
                round_index=m.round_index,
                date=m.date,
                venue=m.venue,
                slot=candidate.round_slots.get((m.competition_id, m.round_index)),
                moved=m.moved,
            )
            for m in candidate.matches
        ]
        _assign_missing_slots(self.working, slot_plans)
        pinned_keys = request.replan.pinned_keys if request.replan else set()
        self.pinned = frozenset(
            i for i, m in enumerate(self.working) if m.moved or m.key in pinned_keys
        )
        self.scorer = DeltaScorer(self.working, request.constraints, request.ctx)
        self.accepted = 0
        self.refresh(request)

    def refresh(self, request: SolveRequest) -> None:
        """The detailed score and the indexes the neighbourhoods read, of the matches as they are."""
        matches = [m.to_match() for m in self.working]
        self.score: Score = evaluate(matches, request.constraints, _with_detail(request.ctx))
        self.by_key = {m.key: i for i, m in enumerate(self.working)}
        self.by_team: dict[str, list[int]] = defaultdict(list)
        self.by_pairing: dict[tuple[str, frozenset[str]], list[int]] = defaultdict(list)
        for i, m in enumerate(self.working):
            self.by_team[m.home_team].append(i)
            self.by_team[m.away_team].append(i)
            self.by_pairing[(m.competition_id, frozenset((m.home_team, m.away_team)))].append(i)


class AlnsScheduler:
    name = "alns"

    def __init__(self, settings: AlnsSettings | None = None) -> None:
        self.settings = settings or AlnsSettings()
        self.last_audit = AlnsAudit()

    def solve(self, request: SolveRequest) -> SolverResult:
        try:
            from ortools.sat.python import cp_model
        except ImportError as exc:
            raise SolverUnavailableError(
                "the alns solver needs OR-Tools — install it with "
                "`poetry install --with cpsat` or `pip install ortools`"
            ) from exc

        settings = self.settings
        started = time.perf_counter()
        self.last_audit = audit = AlnsAudit()
        deterministic = request.iterations is not None
        anneal_iterations = (
            max(1, round(request.iterations * settings.anneal_share)) if deterministic else None
        )
        anneal_request = replace(
            request,
            iterations=anneal_iterations,
            time_budget_s=request.time_budget_s * settings.anneal_share,
            relax_min_rest=False,
        )
        local = LocalSearchScheduler(
            LocalSearchSettings.from_overrides(
                {"restarts": settings.restarts, "workers": settings.workers}
            )
        )
        phase_one = local.solve(anneal_request)
        notes = [n for n in phase_one.notes]
        if request.relax_min_rest:
            notes.insert(0, _relax_note())
        result = SolverResult(
            candidates=phase_one.candidates,
            solver=self.name,
            iterations=phase_one.iterations,
            notes=notes,
            search_stats=phase_one.search_stats,
            slot_plans=phase_one.slot_plans,
        )
        if not phase_one.candidates:
            result.elapsed_s = time.perf_counter() - started
            return result

        calendar = build_calendar(request.world, request.season)
        slot_plans = resolve_slot_plans(request, calendar)
        phase_two = replace(
            request,
            iterations=(max(1, request.iterations - anneal_iterations) if deterministic else None),
            time_budget_s=max(0.0, request.time_budget_s - (time.perf_counter() - started)),
            slot_plans=slot_plans,
        )
        # The exposed-day prices steer CP-SAT's own passes; here the scorer is the only judge.
        cp_settings = CpSatSettings(workers=1, exposed_day_price=0.0, no_escape_price=0.0)
        meter = _Meter(phase_two, cp_settings)
        if deterministic and meter.clamped:
            notes.append(
                info(
                    f"alns: the {request.iterations - anneal_iterations} iterations left for "
                    f"the sub-solves are under the least CP-SAT can use "
                    f"({meter.minimum_iterations}); they ran with that minimum"
                )
            )
        problem = _Problem(phase_two, calendar, slot_plans, settings=cp_settings, meter=meter)
        options = [
            _Option(candidate, request, slot_plans, position)
            for position, candidate in enumerate(result.candidates)
        ]
        apart = _divergences(result.candidates)

        stats = result.search_stats
        _SubSolver(self, cp_model, problem, meter, phase_two, options, stats, audit).run(
            time.perf_counter() if not deterministic else 0.0
        )
        result.iterations += meter.branches

        for option in options:
            self._finish(option, request, audit)
            option.candidate.contingency_plan = plan_for(
                option.candidate.matches, request.constraints
            )
            option.candidate.slot_plans = plans_with_slots(slot_plans, option.candidate.round_slots)
        result.candidates.sort(key=lambda c: c.score.sort_key)
        for position, candidate in enumerate(result.candidates, start=1):
            candidate.label = f"Option {position}"
        notes.extend(self._notes(audit, meter, apart, result.candidates))
        result.elapsed_s = time.perf_counter() - started
        return result

    def _finish(self, option: _Option, request: SolveRequest, audit: AlnsAudit) -> None:
        """Hand the option back as a `Candidate`, kept only if it beats the annealed one under the
        full score (kickoff times included), which the search cost leaves out."""
        if not option.accepted:
            return
        matches = [m.to_match() for m in option.working]
        matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
        matches = assign_kickoff_times(
            matches,
            request.competitions,
            request.season.fixed_requirements,
            _kickoffs(request),
            away_hours=away_road_hours(request.world, request.ctx.travel),
        )
        score = evaluate(matches, request.constraints, _with_detail(request.ctx))
        if score.sort_key < option.start_key:
            option.candidate.matches = matches
            option.candidate.score = score
            option.candidate.round_slots = _round_slots(option.working)
        else:
            audit.reverted_options += 1

    @staticmethod
    def _notes(audit: AlnsAudit, meter: _Meter, apart: dict, after: list[Candidate]):
        per_type = ", ".join(
            f"{name} {kept}/{tried}"
            for name, (tried, kept) in sorted(audit.by_neighbourhood.items())
        )
        lines = [
            info(
                f"alns: {audit.sub_solves} sub-solves ({meter.budget_text()} for them): "
                f"{audit.improved} improved the score and were kept"
                + (f" ({per_type})" if per_type else "")
                + f", {audit.model_only} only raised CP-SAT's objective, {audit.neutral} changed "
                f"nothing either measures, {audit.unchanged} returned the same schedule, "
                f"{audit.infeasible} were infeasible, {audit.timed_out} found nothing in time"
                + (
                    f"; {audit.fallbacks} ran from a partial hint because the option breaks a rule "
                    "the day model enforces"
                    if audit.fallbacks
                    else ""
                )
            )
        ]
        if audit.reverted_options:
            lines.append(
                info(
                    f"alns: {audit.reverted_options} option(s) kept their annealed schedule: the "
                    "full score, with kickoff times, was not better after the sub-solves"
                )
            )
        for i, a in enumerate(after):
            for j, b in enumerate(after[i + 1 :], start=i + 1):
                if apart.get((id(a), id(b)), 0.0) >= DIVERSITY_THRESHOLD > divergence(a, b):
                    lines.append(
                        Note(
                            f"alns: options {i + 1} and {j + 1} are now closer than the "
                            f"{DIVERSITY_THRESHOLD:.0%} diversity bar",
                            "warning",
                        )
                    )
        return lines


def _relax_note() -> Note:
    return Note(
        "relax_min_rest is ignored: the alns repair never relaxes min_rest_days, so short "
        "rest is a hard violation here (only --solver cpsat relaxes it)"
    )


def _divergences(candidates: list[Candidate]) -> dict[tuple[int, int], float]:
    """Pairwise divergence of the options as they stand, keyed by the candidates' identities."""
    return {
        (id(a), id(b)): divergence(a, b)
        for i, a in enumerate(candidates)
        for b in candidates[i + 1 :]
    }


class _SubSolver:
    """Phase 2: the loop over options and neighbourhoods."""

    def __init__(
        self,
        scheduler: AlnsScheduler,
        cp_model,
        problem: _Problem,
        meter: _Meter,
        request: SolveRequest,
        options: list[_Option],
        stats: SearchStats,
        audit: AlnsAudit,
    ) -> None:
        self.settings = scheduler.settings
        self.cp_model = cp_model
        self.problem = problem
        self.meter = meter
        self.request = request
        self.options = options
        self.stats = stats
        self.audit = audit
        self.rng = random.Random(request.seed * 1_000_003 + 101)
        self.size = {
            name: self.settings.neighbourhood_share for name in self.settings.neighbourhoods
        }
        replan = request.replan
        self.earliest = replan.freeze_before if replan else None
        self.total = len(options[0].working)

    def run(self, wall_started: float) -> None:
        meter, settings = self.meter, self.settings
        deadline = meter.deadline(wall_started)
        step = 0
        while step < settings.max_sub_solves and deadline - meter.now() >= 0.05:
            option = self.options[step % len(self.options)]
            name = settings.neighbourhoods[self.rng.randrange(len(settings.neighbourhoods))]
            self._step(option, name, step, min(settings.sub_solve_s, deadline - meter.now()))
            step += 1
            if self.request.progress is not None:
                self.request.progress(
                    ProgressUpdate(
                        restart=option.position,
                        total_restarts=len(self.options),
                        iterations=step,
                        total_iterations=settings.max_sub_solves,
                        stats=self.stats.copy(),
                    )
                )

    # -- one neighbourhood ------------------------------------------------------

    def _step(self, option: _Option, name: str, step: int, seconds: float) -> None:
        audit = self.audit
        count = max(_MIN_FREED, round(self.size[name] * self.total))
        freed = self._worst(option, count) if name == "worst" else self._club(option, count)
        if not freed:
            audit.skipped_empty += 1
            return
        audit.sub_solves += 1
        cp_model = self.cp_model
        placed, owner, flips = self._place(option, freed)
        hint = {m.key: m.date for m in option.working}
        built = _build_level_two(
            cp_model,
            self.problem,
            placed,
            [],
            relax=False,
            hint=hint,
            extra=self._orientation_terms(option, flips),
        )
        # The incumbent is a feasible point of this model: hint all of it and bound the objective
        # by its value, so the sub-solve returns the incumbent or something better in CP-SAT's terms.
        incumbent = self._incumbent(built, step)
        solver = self.meter.solver(cp_model, seconds, self.request.seed + 31 * step)
        status = self.meter.solve(solver, built.model)
        if status == cp_model.INFEASIBLE:
            audit.infeasible += 1
            self._count(name, option, kept=False, hard=())
            return
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            audit.timed_out += 1
            self._shrink(name)
            return
        if status == cp_model.FEASIBLE:
            audit.at_limit += 1
        if incumbent is not None and solver.ObjectiveValue() < incumbent - 0.5:
            audit.worse += 1
        (self._grow if status == cp_model.OPTIMAL else self._shrink)(name)

        working = option.working
        snapshot = [_snap(i, working[i]) for i in sorted(freed)]
        changed: list[int] = []
        for item in built.placed:
            i, orientation = owner[item.index]
            chosen = next(
                (d for d, var in built.days[item.index].items() if solver.Value(var)), None
            )
            if chosen is None or i not in freed:
                continue
            match = working[i]
            if orientation and match.home_team != item.fixture.home_team:
                match.home_team, match.away_team = item.fixture.home_team, item.fixture.away_team
                match.venue = item.venue_on(chosen)
            if chosen != match.date:
                match.venue = item.venue_on(chosen)
            match.date = chosen
        for entry in snapshot:
            match = working[entry[0]]
            if (match.home_team, match.date) != (entry[1], entry[3]):
                changed.append(entry[0])
        moves = [entry for entry in snapshot if entry[0] in changed]
        _settle_grounds(self.problem.grounds, working, moves)
        for entry in moves[len(changed) :]:
            snapshot.append(entry)
            changed.append(entry[0])
        if not changed:
            audit.unchanged += 1
            self._count(name, option, kept=False, hard=())
            return

        scorer = option.scorer
        before_cost = scorer.cost
        cost, hard_ids = scorer.propose(changed)
        better = cost < before_cost - _EPSILON
        # CP-SAT's own view of the step; without an incumbent (the old schedule breaks the model) no gain is claimed.
        model_gain = solver.ObjectiveValue() - incumbent if incumbent is not None else 0.0
        if better:
            scorer.accept()
            option.accepted += 1
            audit.improved += 1
            option.refresh(self.request)
            if option.accepted % _RESYNC_EVERY == 0:
                scorer.resync()
        else:
            _restore(working, snapshot)
            scorer.reject()
            if model_gain > 0.5:
                audit.model_only += 1
            else:
                audit.neutral += 1
        self._count(name, option, kept=better, hard=hard_ids)

    def _count(self, name: str, option: _Option, kept: bool, hard: tuple[str, ...]) -> None:
        self.audit.tally(name, kept)
        self.stats.investigated += 1
        if hard:
            self.stats.hard_violation_scenarios += 1
            self.stats.hard_violation_counts.update(hard)
        else:
            self.stats.feasible += 1

    def _grow(self, name: str) -> None:
        self.size[name] = min(_MAX_SHARE, self.size[name] * _GROW)

    def _shrink(self, name: str) -> None:
        self.size[name] = max(_MIN_SHARE, self.size[name] / _GROW)

    def _incumbent(self, built, step: int) -> float | None:
        """Make the hint (the current schedule) a whole solution of the model and bound the
        objective by its value, with cpsat's `_complete_hint`; returns that value, or None when
        the current schedule is not a point of the model (an option that breaks a hard rule), in
        which case the sub-solve runs from the partial hint and is counted as a fallback."""
        if not _complete_hint(
            self.cp_model, self.problem, built.model, self.request.seed + 31 * step
        ):
            self.audit.fallbacks += 1
            return None
        proto = built.model.Proto()
        # The bound's upper end is the incumbent's objective in the model's minimising sense.
        return float(-proto.constraints[len(proto.constraints) - 1].linear.domain[1])

    # -- neighbourhoods ----------------------------------------------------------

    def _worst(self, option: _Option, count: int) -> set[int]:
        """The matches of the worst events of the current score: every hard violation, then
        soft events drawn in proportion to what they cost, padded with the teams' neighbours."""
        pinned = option.pinned
        hard: list[list[int]] = []
        soft: list[tuple[float, list[int]]] = []
        for result in option.score.results:
            for event in result.events:
                indexes = [
                    option.by_key[k]
                    for k in event.match_keys
                    if k in option.by_key and option.by_key[k] not in pinned
                ]
                if not indexes:
                    continue
                if result.kind == "hard":
                    hard.append(indexes)
                elif event.delta < 0:
                    soft.append((-event.delta, indexes))
        freed: dict[int, None] = {}
        for indexes in hard:
            if len(freed) >= 3 * count:
                break
            freed.update(dict.fromkeys(indexes))
        while soft and len(freed) < count:
            pick = self.rng.random() * sum(weight for weight, _ in soft)
            position = next(
                (n for n, running in enumerate(accumulate(w for w, _ in soft)) if running >= pick),
                len(soft) - 1,
            )
            freed.update(dict.fromkeys(soft.pop(position)[1]))
        if not freed:
            return set()
        return self._pad(option, set(freed), count)

    def _pad(self, option: _Option, freed: set[int], count: int) -> set[int]:
        """`freed` plus the matches of its teams a few days either side, at random, up to `count`."""
        if len(freed) >= count:
            return freed
        near: dict[int, None] = {}
        for i in sorted(freed):
            match = option.working[i]
            for team in (match.home_team, match.away_team):
                for j in option.by_team[team]:
                    other = option.working[j]
                    if (
                        j not in freed
                        and j not in option.pinned
                        and abs((other.date - match.date).days) <= _RELATED_DAYS
                    ):
                        near[j] = None
        pool = list(near)
        self.rng.shuffle(pool)
        return freed | set(pool[: count - len(freed)])

    def _club(self, option: _Option, count: int) -> set[int]:
        """Both legs of random pairings of one dual club's teams."""
        world = self.problem.world
        teams_in_play = set(option.by_team)
        clubs = [[t.id for t in club.teams if t.id in teams_in_play] for club in world.dual_clubs()]
        clubs = [teams for teams in clubs if len(teams) > 1]
        if not clubs:
            return set()
        teams = set(clubs[self.rng.randrange(len(clubs))])
        groups = sorted(
            {
                key: None
                for i in sorted(i for t in teams for i in option.by_team[t])
                for key in [_pairing_of(option.working[i])]
            },
            key=lambda key: (key[0], sorted(key[1])),
        )
        chosen = self.rng.sample(groups, min(len(groups), max(1, count // 2)))
        freed = {i for key in chosen for i in option.by_pairing[key] if i not in option.pinned}
        return freed

    # -- the model's inputs --------------------------------------------------------

    def _place(self, option: _Option, freed: set[int]):
        """`_Placed` items for every match: the freed ones with their day domains (and both
        orientations where both legs of a pairing are free), the rest on their one day.
        Returns the items, which match and orientation each stands for, and the flip groups."""
        problem = self.problem
        placed: list[_Placed] = []
        owner: dict[int, tuple[int, int]] = {}
        flexible = self._flexible(option, freed)
        for i, match in enumerate(option.working):
            lg = problem.by_id[match.competition_id]
            fixture = _fixture(match, match.home_team, match.away_team)
            if i not in freed:
                owner[len(placed)] = (i, 0)
                placed.append(
                    _Placed(len(placed), fixture, lg, match.venue, match.slot, [match.date])
                )
                continue
            days = self._days(lg, fixture, match.slot)
            if not days:
                owner[len(placed)] = (i, 0)
                placed.append(
                    _Placed(len(placed), fixture, lg, match.venue, match.slot, [match.date])
                )
                continue
            group = flexible.get(i)
            owner[len(placed)] = (i, 0)
            placed.append(
                _Placed(
                    len(placed),
                    fixture,
                    lg,
                    match.venue,
                    match.slot,
                    days,
                    flip_group=group,
                    orientation=0,
                    elsewhere=problem.grounds.by_day(
                        fixture.home_team, match.venue, days, match.date
                    ),
                )
            )
            if group is not None:
                flipped = _fixture(match, match.away_team, match.home_team)
                owner[len(placed)] = (i, 1)
                venue = problem.world.team(flipped.home_team).home_venue
                flipped_days = self._days(lg, flipped, match.slot)
                placed.append(
                    _Placed(
                        len(placed),
                        flipped,
                        lg,
                        venue,
                        match.slot,
                        flipped_days,
                        flip_group=group,
                        orientation=1,
                        elsewhere=problem.grounds.by_day(flipped.home_team, venue, flipped_days),
                    )
                )
        return placed, owner, flexible

    def _flexible(self, option: _Option, freed: set[int]) -> dict[int, object]:
        """Freed matches whose orientation may flip: both legs of a pairing free, neither the
        final round (which shares one date) nor pinned, and a day for either side to host."""
        if self.request.replan is not None:
            return {}
        problem = self.problem
        flexible: dict[int, object] = {}
        for key, indexes in option.by_pairing.items():
            if len(indexes) != 2 or not all(i in freed for i in indexes):
                continue
            a, b = (option.working[i] for i in indexes)
            if a.home_team != b.away_team:
                continue
            lg = problem.by_id[a.competition_id]
            if any(m.round_index == lg.rounds - 1 for m in (a, b)):
                continue
            if all(self._days(lg, _fixture(m, m.away_team, m.home_team), m.slot) for m in (a, b)):
                flexible.update(dict.fromkeys(indexes, key))
        return flexible

    def _orientation_terms(self, option: _Option, flexible: dict[int, object]):
        """The rules the day model has no terms for: back-to-back away days of a club's teams
        (the scorer's `consecutive_away_days`), and, where orientation is free, runs of three home
        or away matches, the season's start and finish, the half-season balance and the grass
        club's away opener. The last four are priced as in CP-SAT's Level 1, over the matches of the teams a flip touches."""
        problem, prices = self.problem, self.problem.prices

        def terms(model, flips, placed, days):
            found: list[tuple[int, object]] = self._away_pairs(model, placed, days)

            def hosting(i: int, team: str):
                """1 / 0 when `team` hosts match `i` as played, else the flip literal's value."""
                match = option.working[i]
                home = match.home_team == team
                group = flexible.get(i)
                if group is None:
                    return int(home)
                return flips[group].Not() if home else flips[group]

            touched = sorted(
                {
                    t
                    for i in flexible
                    for t in (option.working[i].home_team, option.working[i].away_team)
                }
            )
            for team in touched:
                order = sorted(option.by_team[team], key=lambda i: (option.working[i].date, i))
                host = [hosting(i, team) for i in order]
                is_open = [i in flexible for i in order]
                breaks = prices.team("home_away_breaks", team)
                for k in range(len(order) - 2 if breaks else 0):
                    if not any(is_open[k : k + 3]):
                        continue
                    broken = model.NewBoolVar(f"alns_break_{team}_{k}")
                    model.Add(sum(host[k : k + 3]) <= 2 + broken)
                    model.Add(sum(host[k : k + 3]) >= 1 - broken)
                    found.append((-_scaled(breaks), broken))
                start_finish = prices.rule("season_start_finish")
                edge = prices.team("season_start_finish", team)
                if edge and team not in start_finish.exempt and len(order) >= 2:
                    for k in dict.fromkeys((1, len(order) - 1)):
                        if not (is_open[0] or is_open[k]):
                            continue
                        same = model.NewBoolVar(f"alns_startfinish_{team}_{k}")
                        model.Add(host[0] + host[k] <= 1 + same)
                        model.Add(host[0] + host[k] >= 1 - same)
                        found.append((-_scaled(edge), same))
                balance = prices.team("home_away_balance", team)
                midpoint = len(order) // 2
                for first, last in ((0, midpoint), (midpoint, len(order))):
                    size = last - first
                    if not balance or size == 0 or not any(is_open[first:last]):
                        continue
                    hosted = sum(host[first:last])
                    excess = model.NewIntVar(0, size, f"alns_balance_{team}_{first}")
                    model.Add(excess >= 2 * hosted - size - 2)
                    model.Add(excess >= size - 2 * hosted - 2)
                    found.append((-_scaled(balance), excess))
            for i, group in sorted(flexible.items(), key=lambda kv: kv[0]):
                match = option.working[i]
                if match.round_index != 0:
                    continue
                for flipped, away in ((False, match.away_team), (True, match.home_team)):
                    weight = prices.team("grass_away_round_one", away)
                    if weight and problem.world.home_venue_of(away).surface == "grass":
                        found.append(
                            (_scaled(weight), flips[group] if flipped else flips[group].Not())
                        )
            return found

        return terms

    def _away_pairs(self, model, placed: list[_Placed], days) -> list[tuple[int, object]]:
        """Reward a club's two teams playing away on back-to-back days, scaled by how far apart
        the venues are, as `ConsecutiveAwayDays` does. Pairs of matches that are both fixed are
        constants and left out."""
        problem, ctx = self.problem, self.request.ctx
        prices = problem.prices
        away_on: dict[tuple[str, date], list[_Placed]] = defaultdict(list)
        for item in placed:
            for d in days[item.index]:
                away_on[(item.fixture.away_team, d)].append(item)
        found: list[tuple[int, object]] = []
        for club in problem.world.dual_clubs():
            for first, second in _team_pairs(club):
                weight = prices.teams_max("consecutive_away_days", [first, second])
                if not weight:
                    continue
                for (team, day), earlier_items in sorted(away_on.items(), key=lambda kv: kv[0]):
                    if team != first and team != second:
                        continue
                    other = second if team == first else first
                    for later in (day + _ONE_DAY,):
                        for a in earlier_items:
                            for b in away_on.get((other, later), ()):
                                if len(days[a.index]) == 1 and len(days[b.index]) == 1:
                                    continue
                                hours = ctx.travel.hours(a.venue_on(day), b.venue_on(later))
                                if not math.isfinite(hours) or hours > ctx.away_pairing_max_hours:
                                    continue
                                both = model.NewBoolVar(f"alns_away_{a.index}_{b.index}_{day}")
                                model.AddImplication(both, days[a.index][day])
                                model.AddImplication(both, days[b.index][later])
                                factor = 1.0 - hours / ctx.away_pairing_max_hours
                                found.append((_scaled(weight * factor), both))
        return found

    def _days(self, lg, fixture: Fixture, slot) -> list[date]:
        """The days `fixture` may take in `slot`, as the day model allows them."""
        problem = self.problem
        days = list(problem.fixture_days(lg, fixture.home_team, fixture.away_team, slot))
        forced = _forced_day(problem, lg, fixture, slot)
        if forced is not None:
            days = [d for d in days if d == forced]
        if fixture.round_index == lg.rounds - 1:
            common = set(problem.common_days(lg, slot))
            days = [d for d in days if d in common]
        if self.earliest is not None:
            days = [d for d in days if d >= self.earliest]
        return days


def _fixture(match: WorkingMatch, home: str, away: str) -> Fixture:
    return Fixture(
        competition_id=match.competition_id,
        home_team=home,
        away_team=away,
        leg=match.leg,
        round_index=match.round_index,
    )


def _pairing_of(match: WorkingMatch) -> tuple[str, frozenset[str]]:
    return (match.competition_id, frozenset((match.home_team, match.away_team)))
