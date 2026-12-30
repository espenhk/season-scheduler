"""CP-SAT backend — a two-level model: rounds to slots, then match days (#12).

Enabled with `--solver cpsat`. Requires OR-Tools, which is an optional
dependency; the import is deferred so the default install stays light.

Level 1 places each league's rounds in the typed slots the planner offers (#6)
and orients every pairing home or away. Rounds keep their order, so the leg
boundary and the final round fall out of the slot order, and a team's
home/away sequence is the round sequence — which is what makes break
minimisation and back-to-back home weekends for dual clubs expressible without
dates. Level 2 then picks a match day per fixture inside its round's slot, and
a fallback date for each match a later cup or UEFA round may displace (#120).

Level 1 carries every condition Level 2 could not repair (a slot a team cannot
play in at all, a home venue blacked out on every day of a slot, two sides
sharing a venue both hosting on a round's only day, the hard fixed and
full-round requirements), so Level 2 is small and rarely fails; when it does,
the Level 1 choice is cut off and Level 1 re-solves.

Hard rules carry assumption literals, so an infeasible level names the rule
families and the frame entries that close the slots, rather than relaxing
anything. `min_rest_days` is only ever relaxed when the request says so.
"""

from __future__ import annotations

import copy
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import Enum
from typing import NamedTuple

from ..contingency import plan_for
from ..display import short_date
from ..frame import SeasonFrame
from ..model.calendar import SeasonCalendar, build_calendar, calendars_by_competition
from ..model.grounds import Grounds
from ..model.loader import World
from ..model.schema import WEEKDAYS, Fixture, Match
from ..model.slots import RoundSlot, max_compatible_slots, slots_compatible
from ..rounds.commitments import CommitmentSet
from ..rounds.home_ties import home_ties
from ..rounds.kickoff import assign_kickoff_times, away_road_hours
from ..scoring.base import evaluate
from ..slot_planner import CONTINGENT_FREE_TEAMS, SlotPlan, contingent_slot_cost
from .base import (
    Candidate,
    Note,
    ProgressUpdate,
    SearchStats,
    SolveRequest,
    SolverResult,
    SolverUnavailableError,
    error,
    info,
    resolve_slot_plans,
    select_diverse,
)
from .coverage import Coverage, add_fallbacks, planner_of
from .greedy import PlannedCompetition, plan_competitions
from .pattern_start import assign_placeholders
from .settings import CpSatSettings
from .warm_start import StartHints, StartOutcome, hints_for, start_fixtures

_ONE_DAY = timedelta(days=1)

# Assumption literal of the cap that keeps a pass's match days apart from the
# earlier options'; not a rule, so a failure it causes holds for that pass only.
_DIVERSITY = "option_diversity"
_MAX_LISTED = 12


def _pass_divisor(passes_left: int, affordable: int) -> int:
    """How many passes the time left is split over: all of them, or those it can pay for (#87)."""
    return min(passes_left, max(1, affordable))


class _Failure(Enum):
    """Why a pass found no schedule; only a dead end can be the filter's doing."""

    LEVEL_ONE_INFEASIBLE = "level 1 proved the other slots could not hold its rounds"
    # Level 1 ran out of slot choices once the ones Level 2 rejected were cut.
    LEVEL_TWO_INFEASIBLE = (
        "level 1 proved no slot choice was left with the other slots after level 2 rejected "
        "the earlier ones"
    )
    # A spent retry budget, not a proof: other slot choices may exist.
    LEVEL_TWO_EXHAUSTED = (
        "level 2 rejected every one of the {retries} slot choices tried with the other slots"
    )
    OTHER = "other"


class _Sides(NamedTuple):
    home_team: str
    away_team: str


@dataclass
class _League:
    plan: PlannedCompetition
    slot_plan: SlotPlan
    calendar: SeasonCalendar
    slots: list[RoundSlot]  # the slots a round can use, in date order
    pairs: list[tuple[str, str]]  # (home, away) as generated; one per pairing
    team_fixture: dict[tuple[str, int], Fixture]
    round_fixtures: dict[int, list[Fixture]]
    closed: dict[RoundSlot, list[str]]  # slots no round can use, with why
    # Over-allowance slots left in play because dropping them would leave too few (#121).
    over_allowance: int = 0
    # Over-allowance slots the filter removed from `slots`.
    dropped: list[RoundSlot] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.plan.competition.id

    @property
    def rounds(self) -> int:
        return self.plan.competition.rounds

    @property
    def teams(self) -> list[str]:
        return list(self.plan.competition.teams)

    @property
    def gap(self) -> int:
        return self.plan.competition.min_gap_days


_CONFLICT_RULES = {"cup": "cup_round_conflict", "uefa": "european_commitment_conflict"}


class _Meter:
    """How a solve spends its budget, and the one place a `CpSolver` is configured.

    Deterministic mode (`CpSatSettings.deterministic`, or any request with `iterations`)
    runs one worker and bounds each solve by `max_deterministic_time` instead of the wall
    clock; `now()` then advances only by the deterministic time the solves report, so every
    budget decision, and with it the schedule, depends on the seed alone. Model building
    costs no virtual time. The time budget is `iterations * deterministic_seconds_per_iteration`
    in that mode, and the unit of every "second" below.
    """

    def __init__(self, request: SolveRequest, settings: CpSatSettings) -> None:
        self.settings = settings
        self.deterministic = settings.deterministic or request.iterations is not None
        self.requested_iterations = request.iterations if self.deterministic else None
        self.budget_s = request.time_budget_s
        self.clamped = False
        if self.requested_iterations is not None:
            wanted = self.requested_iterations * settings.deterministic_seconds_per_iteration
            # Below one pass's floor no solve would start, so the budget never goes under it.
            self.budget_s = max(wanted, settings.min_pass_budget_s)
            self.clamped = wanted < settings.min_pass_budget_s
        self._virtual_s = 0.0
        self.branches = 0
        self.solves = 0

    @property
    def minimum_iterations(self) -> int:
        return math.ceil(
            self.settings.min_pass_budget_s / self.settings.deterministic_seconds_per_iteration
        )

    def budget_text(self) -> str:
        if not self.deterministic:
            return f"{self.budget_s:g}s time budget"
        return f"{self.budget_s:g} deterministic-second budget"

    def now(self) -> float:
        return self._virtual_s if self.deterministic else time.perf_counter()

    def deadline(self, started: float) -> float:
        """When the budget ends for a solve that began at wall time `started`."""
        return (self._virtual_s if self.deterministic else started) + self.budget_s

    def solver(self, cp_model, seconds: float, seed: int):
        solver = cp_model.CpSolver()
        solver.parameters.random_seed = seed
        if self.deterministic:
            solver.parameters.num_search_workers = 1
            solver.parameters.max_deterministic_time = seconds
        else:
            solver.parameters.num_search_workers = self.settings.workers
            solver.parameters.max_time_in_seconds = seconds
        return solver

    def solve(self, solver, model) -> int:
        status = solver.Solve(model)
        self.solves += 1
        self.branches += solver.num_branches
        if self.deterministic:
            self._virtual_s += solver.deterministic_time
        return status

    def mode_notes(self, request: SolveRequest) -> list[Note]:
        if not self.deterministic:
            return []
        notes = [
            info(
                f"cpsat deterministic mode: one worker, {self.budget_s:g} deterministic seconds "
                f"({'from --iterations' if request.iterations is not None else 'from the time budget'}); "
                "the same seed gives the same schedule on any machine"
            )
        ]
        if self.clamped:
            notes.append(
                Note(
                    f"--iterations {request.iterations} is below the least CP-SAT can search "
                    f"({self.minimum_iterations} iterations = {self.settings.min_pass_budget_s:g} "
                    "deterministic seconds); it ran with that minimum",
                    "warning",
                )
            )
        if self.settings.workers > 1 and request.iterations is not None:
            notes.append(info("cpsat deterministic mode ignores the worker count"))
        return notes


class _Problem:
    """Everything both levels read, resolved once per solve."""

    def __init__(
        self,
        request: SolveRequest,
        calendar: SeasonCalendar,
        slot_plans,
        unfiltered: frozenset[str] = frozenset(),
        team_order: dict[str, list[str]] | None = None,
        settings: CpSatSettings | None = None,
        meter: _Meter | None = None,
        fixtures: dict[str, list[Fixture]] | None = None,
    ):
        self.request = request
        self.settings = settings or CpSatSettings()
        # Shared across a restore rebuild so the deterministic clock keeps running.
        self.meter = meter or _Meter(request, self.settings)
        self.prices = _Prices(request.constraints, request.competitions)
        # Leagues that keep every slot over the contingent-clash allowance.
        self.unfiltered = unfiltered
        self.world: World = request.world
        self.season = request.season
        self.grounds = Grounds(
            request.world,
            request.season,
            request.replan.frozen_keys if request.replan else (),
        )
        self.commitments = request.commitments
        self.ties = home_ties(request.world, request.season, request.commitments)
        self.frame = request.frame or SeasonFrame.from_resolved(
            request.world, request.cup_schedules, request.commitments
        )
        self.slot_plans = slot_plans
        by_competition = calendars_by_competition(calendar, request.competitions)
        replan = request.replan
        planned = plan_competitions(
            request.world,
            request.season,
            request.competitions,
            calendar,
            slot_plans=slot_plans,
            team_order=team_order,
            fixtures=(
                {c.id: replan.fixtures(c.id) for c in request.competitions if c.format == "league"}
                if replan
                else fixtures
            ),
        )
        self.planned = planned
        planner = planner_of(request.constraints)
        self.coverage = Coverage(planner) if planner else None
        self._clear: dict[tuple[str, date], bool] = {}
        self._days: dict[tuple[str, str, str, RoundSlot], tuple[date, ...]] = {}
        self.leagues = [
            self._league(plan, slot_plans[plan.competition.id], by_competition[plan.competition.id])
            for plan in planned
        ]
        self.by_id = {lg.id: lg for lg in self.leagues}

    @property
    def filtered(self) -> list[_League]:
        return [lg for lg in self.leagues if lg.dropped]

    # -- clearance ----------------------------------------------------------

    def clear(self, team_id: str, day: date) -> bool:
        key = (team_id, day)
        if key not in self._clear:
            self._clear[key] = not self.commitments.blocked(team_id, day)
        return self._clear[key]

    def blockers(self, team_id: str, day: date) -> list[tuple[str, str]]:
        """Why `team_id` cannot play on `day`: (rule family, frame entry)."""
        found: list[tuple[str, str]] = []
        for commitment in self.commitments.hard_for(team_id):
            if commitment.clashes(day):
                found.append(
                    (
                        _CONFLICT_RULES[commitment.source],
                        f"{commitment.label} on {commitment.date} "
                        f"(needs {commitment.min_rest_days} rest days)",
                    )
                )
        return found

    def fixture_days(
        self, league: _League, home: str, away: str, slot: RoundSlot
    ) -> tuple[date, ...]:
        """Days of `slot` on which `home` can host `away`."""
        key = (league.id, home, away, slot)
        if key not in self._days:
            days = [
                d
                for d in slot.days
                if league.calendar.is_allowed(d, ground := self.grounds.of(home, d))
                # Another team's certain cup or European tie takes the ground (#277).
                and not self.ties.blocking(ground, d, (home, away))
            ]
            days = _commitment_clear(days, _Sides(home, away), self.commitments)
            self._days[key] = tuple(days)
        return self._days[key]

    def common_days(self, league: _League, slot: RoundSlot) -> tuple[date, ...]:
        """Days of `slot` on which every team of the league is clear."""
        return tuple(d for d in slot.days if all(self.clear(t, d) for t in league.teams))

    # -- leagues ------------------------------------------------------------

    def _league(
        self, plan: PlannedCompetition, slot_plan: SlotPlan, calendar: SeasonCalendar
    ) -> _League:
        competition = plan.competition
        closed: dict[RoundSlot, list[str]] = {}
        slots: list[RoundSlot] = []
        for slot in slot_plan.candidates:
            reasons = self._closure(competition.teams, slot)
            if reasons:
                closed[slot] = reasons
            else:
                slots.append(slot)

        slots, over_allowance, dropped = self._within_contingent_allowance(competition, slots)

        pairs: list[tuple[str, str]] = []
        seen: set[frozenset[str]] = set()
        team_fixture: dict[tuple[str, int], Fixture] = {}
        round_fixtures: dict[int, list[Fixture]] = defaultdict(list)
        for fixture in plan.fixtures:
            round_fixtures[fixture.round_index].append(fixture)
            team_fixture[(fixture.home_team, fixture.round_index)] = fixture
            team_fixture[(fixture.away_team, fixture.round_index)] = fixture
            pair = frozenset((fixture.home_team, fixture.away_team))
            if pair not in seen:
                seen.add(pair)
                pairs.append((fixture.home_team, fixture.away_team))
        return _League(
            plan,
            slot_plan,
            calendar,
            slots,
            pairs,
            team_fixture,
            dict(round_fixtures),
            closed,
            over_allowance,
            dropped,
        )

    def _within_contingent_allowance(self, competition, slots: list[RoundSlot]):
        """`slots` without those over the contingent-clash allowance, unless the rest cannot
        hold every round; a slot a pinned or fixed round needs stays. Returns the slots and
        how many over-allowance ones stayed because of the shortfall, and the ones dropped
        (#121)."""
        over = [s for s in slots if s.contingent_clashes > CONTINGENT_FREE_TEAMS]
        if not over or self.request.replan is not None or competition.id in self.unfiltered:
            return slots, 0, []
        needed = {
            q.date
            for q in self.season.full_round_requirements
            if q.hard and q.competition == competition.id
        }
        needed |= {
            q.date
            for q in self.season.fixed_requirements
            if q.hard and q.competition == competition.id
        }
        needed |= {f.date for f in competition.fixed_round_dates}
        # A kept slot stays open to every round; the one it is needed for is forced into it anyway.
        kept = [
            s
            for s in slots
            if s.contingent_clashes <= CONTINGENT_FREE_TEAMS or any(d in s.days for d in needed)
        ]
        if max_compatible_slots(kept, competition.min_gap_days) >= competition.rounds:
            return kept, 0, [s for s in slots if s not in kept]
        return slots, len(over), []

    def _closure(self, team_ids, slot: RoundSlot) -> list[str]:
        """Teams with no clear day in `slot`, each with the entries blocking them."""
        reasons = []
        for team_id in team_ids:
            if any(self.clear(team_id, d) for d in slot.days):
                continue
            entries = sorted(
                {
                    f"{family}: {entry}"
                    for d in slot.days
                    for family, entry in self.blockers(team_id, d)
                }
            )
            reasons.append(f"{self.world.team_label(team_id)} blocked by " + "; ".join(entries))
        return reasons

    def oriented(self, league: _League, pair: tuple[str, str], flipped: bool) -> tuple[str, str]:
        return (pair[1], pair[0]) if flipped else pair


@dataclass
class _LevelOne:
    model: object
    assumptions: dict[str, object]
    x: dict[tuple[str, int, int], object]
    orient: dict[tuple[str, frozenset], object]
    counts: tuple[int, int] = (0, 0)


@dataclass
class _LevelOneSolution:
    slot_of: dict[tuple[str, int], int]
    flipped: dict[tuple[str, frozenset], bool]


class _Prices:
    """The soft weights in force, read from the request's constraint objects so
    the objective prices what the scorer scores; a rule that is not in the
    request costs nothing (#90)."""

    def __init__(self, constraints, competitions) -> None:
        self._rules = {c.id: c for c in constraints}
        self._competition_of = {t: c for c in competitions for t in c.teams}

    def rule(self, rule_id: str):
        """The request's constraint object for `rule_id`, or None."""
        return self._rules.get(rule_id)

    def base(self, rule_id: str) -> float:
        rule = self._rules.get(rule_id)
        return rule.weight if rule is not None else 0.0

    def competition(self, rule_id: str, competition) -> float:
        rule = self._rules.get(rule_id)
        return competition.weights.get(rule_id, rule.weight) if rule is not None else 0.0

    def team(self, rule_id: str, team_id: str) -> float:
        competition = self._competition_of.get(team_id)
        return self.competition(rule_id, competition) if competition is not None else 0.0

    def teams_max(self, rule_id: str, team_ids: list[str]) -> float:
        return max((self.team(rule_id, t) for t in team_ids), default=0.0)


@dataclass
class _Placed:
    """A fixture with its orientation and slot fixed by Level 1."""

    index: int
    fixture: Fixture
    league: _League
    venue: str
    slot: RoundSlot
    days: list[date]
    # Set for a match whose orientation is left open (`--solver alns`): the pair's two
    # orientations are two items sharing this group, `orientation` 0 as played and 1 flipped;
    # the group's flip literal switches one item's days on and the other's off.
    flip_group: object | None = None
    orientation: int = 0
    # A match a re-plan keeps where it was moved to (#186).
    moved: bool = False
    # Days the match is played somewhere other than `venue` (#244).
    elsewhere: dict[date, str] = field(default_factory=dict)

    def venue_on(self, day: date) -> str:
        return self.elsewhere.get(day, self.venue)

    @property
    def key(self) -> str:
        f = self.fixture
        return f"{f.competition_id}:{f.round_index}:{f.home_team}-{f.away_team}"


class CpSatScheduler:
    name = "cpsat"

    def __init__(
        self, settings: CpSatSettings | None = None, pattern_start: bool | None = None
    ) -> None:
        self.settings = settings or CpSatSettings()
        # Level 1 starts from the first draw of `assign_placeholders` (#122).
        self.pattern_start = self.settings.pattern_start if pattern_start is None else pattern_start
        # What the last solve from `request.starts` did with each start (#128).
        self.start_outcomes: list[StartOutcome] = []

    def solve(self, request: SolveRequest) -> SolverResult:
        try:
            from ortools.sat.python import cp_model
        except ImportError as exc:  # pragma: no cover - exercised by absence
            raise SolverUnavailableError(
                "the cpsat solver needs OR-Tools — install it with "
                "`poetry install --with cpsat` or `pip install ortools`"
            ) from exc

        started = time.perf_counter()
        calendar = build_calendar(request.world, request.season)
        slot_plans = resolve_slot_plans(request, calendar)
        meter = _Meter(request, self.settings)
        # Taken before the draw so its time comes out of the passes' budget (#122).
        season_deadline = meter.deadline(started)
        if request.starts and request.replan is None:
            return self._solve_from_starts(
                cp_model, request, calendar, slot_plans, meter, started, season_deadline
            )
        draws = assign_placeholders(request, slot_plans, 1, meter) if self.pattern_start else []
        team_order = draws[0] if draws else None
        problem = _Problem(
            request,
            calendar,
            slot_plans,
            settings=self.settings,
            meter=meter,
            team_order=team_order,
        )

        notes: list[str] = list(meter.mode_notes(request))
        stats = SearchStats(samples_scenarios=False)
        candidates: list[Candidate] = []

        if request.replan is not None:
            revised = _solve_replan(cp_model, problem, started, slot_plans)
            revised.notes[:0] = notes
            revised.iterations = meter.branches
            return revised

        shortage = _slot_shortage(problem)
        if shortage:
            notes.extend(shortage)
            stats.hard_violation_counts.update(["round_slot_capacity"])
            return SolverResult(
                candidates=[],
                solver=self.name,
                elapsed_s=time.perf_counter() - started,
                notes=notes,
                search_stats=stats,
                slot_plans=slot_plans,
            )

        notes.extend(_over_allowance_notes(problem))
        dropped_notes = _dropped_slot_notes(problem)
        notes.extend(dropped_notes)
        restored = False

        previous: list[_LevelOneSolution] = []
        previous_dates: list[dict[str, date]] = []

        learned: list[tuple[_LevelOneSolution, list | None]] = []
        short_of_budget = False
        for pass_index in range(request.top_n):
            now = problem.meter.now()
            left = season_deadline - now
            affordable = int(
                left / problem.settings.min_pass_budget_s + problem.settings.pass_count_slack
            )
            if pass_index and affordable < 1:
                short_of_budget = True
                break
            # Time an earlier pass left over goes to the later ones, and a budget too
            # small for every pass is split over the passes it can pay for (#87).
            deadline = now + left / _pass_divisor(request.top_n - pass_index, affordable)
            known_conflicts = len(learned)
            retryable = bool(problem.filtered) and not restored and not candidates
            if retryable:
                if _pass_divisor(request.top_n - pass_index, affordable) == 1:
                    reserve = max(
                        problem.settings.restore_reserve_share * meter.budget_s,
                        problem.settings.min_pass_budget_s,
                    )
                    deadline = min(
                        deadline,
                        max(season_deadline - reserve, now + problem.settings.min_pass_budget_s),
                    )
                stats_mark = copy.deepcopy(stats)
                notes_mark = len(notes)
            draw_mark = (
                (copy.deepcopy(stats), len(notes))
                if team_order is not None and not candidates
                else None
            )
            outcome = _run_pass(
                cp_model,
                problem,
                previous,
                previous_dates,
                pass_index,
                deadline,
                stats,
                notes,
                learned,
            )
            if isinstance(outcome, _Failure) and outcome is not _Failure.OTHER and retryable:
                # The filtered slots led to a dead end: put them back for the leagues that
                # lost some. Learned conflicts name slot indexes of the
                # filtered problem, so they are dropped rather than carried over.
                restored = True
                names = [problem.world.competition(lg.id).name for lg in problem.filtered]
                problem = _Problem(
                    request,
                    calendar,
                    slot_plans,
                    frozenset(lg.id for lg in problem.filtered),
                    settings=self.settings,
                    meter=meter,
                    team_order=team_order,
                )
                learned.clear()
                known_conflicts = 0
                attempt_notes = notes[notes_mark:]
                notes[:] = [n for n in notes[:notes_mark] if not any(n is d for d in dropped_notes)]
                stats.__dict__.update(stats_mark.__dict__)
                notes.extend(
                    Note(
                        f"{name}: slots over the contingent allowance were restored because "
                        + outcome.value.format(
                            retries=problem.settings.max_covering_retries
                            if problem.coverage
                            else problem.settings.max_level_two_retries
                        ),
                        "warning",
                    )
                    for name in names
                )
                # The rebuilt pass reports its own model size.
                notes.extend(
                    info(_as_filtered_attempt(n))
                    for n in attempt_notes
                    if not n.startswith("cpsat level ")
                )
                now = problem.meter.now()
                left = season_deadline - now
                affordable = int(
                    left / problem.settings.min_pass_budget_s + problem.settings.pass_count_slack
                )
                deadline = now + left / _pass_divisor(request.top_n - pass_index, affordable)
                if draw_mark is not None:
                    # The retry below undoes only the restored attempt's notes and counts.
                    draw_mark = (copy.deepcopy(stats), len(notes))
                outcome = _run_pass(
                    cp_model,
                    problem,
                    previous,
                    previous_dates,
                    pass_index,
                    deadline,
                    stats,
                    notes,
                    learned,
                )
            if (
                (outcome is None or isinstance(outcome, _Failure))
                and draw_mark
                and team_order is not None
            ):
                # The draw's team order left no match-day assignment: go back to the data
                # order for the rest of the budget, as the restore above does for slots (#122).
                team_order = None
                stats.__dict__.update(draw_mark[0].__dict__)
                del notes[draw_mark[1] :]
                notes.append(
                    info(
                        "the joint starting draw's team order left no match-day assignment; "
                        "rebuilt on the data order and retried"
                    )
                )
                problem = _Problem(
                    request,
                    calendar,
                    slot_plans,
                    problem.unfiltered,
                    settings=self.settings,
                    meter=meter,
                    team_order=None,
                )
                learned.clear()
                known_conflicts = 0
                now = problem.meter.now()
                left = season_deadline - now
                affordable = int(
                    left / problem.settings.min_pass_budget_s + problem.settings.pass_count_slack
                )
                # The retry may take one minimum pass past the budget: a small budget must
                # still yield a schedule (#91).
                left = max(left, problem.settings.min_pass_budget_s)
                deadline = now + left / _pass_divisor(request.top_n - pass_index, affordable)
                outcome = _run_pass(
                    cp_model,
                    problem,
                    previous,
                    previous_dates,
                    pass_index,
                    deadline,
                    stats,
                    notes,
                    learned,
                )
            if outcome is None or isinstance(outcome, _Failure):
                _report_progress(problem, pass_index, stats)
                # With nothing found yet, a later pass resumes from the conflicts this
                # one learned instead of giving up on the rest of the budget.
                if candidates or len(learned) == known_conflicts:
                    break
                continue
            level_one, matches, plans = outcome
            matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
            matches = assign_kickoff_times(
                matches,
                request.competitions,
                request.season.fixed_requirements,
                away_hours=away_road_hours(request.world, request.ctx.travel),
            )
            score = evaluate(matches, request.constraints, _with_detail(request.ctx))
            stats.investigated += 1
            if score.feasible:
                stats.feasible += 1
            else:
                stats.hard_violation_scenarios += 1
                stats.hard_violation_counts.update(
                    r.constraint_id for r in score.hard_results() if r.count
                )
            candidate = Candidate(
                matches=matches,
                score=score,
                label=f"Candidate (CP-SAT pass {pass_index + 1})",
                seed=request.seed + pass_index,
                round_slots={
                    (c, r): plans[c].chosen[r] for c in plans for r in range(plans[c].rounds)
                },
                slot_plans=plans,
                contingency_plan=plan_for(matches, request.constraints),
            )
            candidates.append(candidate)
            previous.append(level_one)
            previous_dates.append({m.key: m.date for m in matches})
            _report_progress(problem, pass_index, stats)

        if short_of_budget:
            notes.append(
                f"{pass_index} of {request.top_n} options attempted: the "
                f"{meter.budget_text()} leaves under {problem.settings.min_pass_budget_s:g}s "
                "for each further one"
            )
        # An option breaking a hard rule is only worth returning when none keeps them all.
        usable = [c for c in candidates if c.score.feasible] or candidates
        if len(usable) < len(candidates):
            notes.append(
                info(f"{len(candidates) - len(usable)} option(s) left out for breaking a hard rule")
            )
        chosen = select_diverse(usable, request.top_n)
        for position, candidate in enumerate(chosen, start=1):
            candidate.label = f"Option {position}"
        for candidate in chosen:
            plan = candidate.contingency_plan
            if plan is not None and plan.uncovered:
                notes.append(
                    Note(
                        f"{candidate.label}: {len(plan.uncovered)} exposed match(es) have no "
                        f"fallback date "
                        f"(contingency_coverage): "
                        + ", ".join(plan.uncovered[:5])
                        + (" ..." if len(plan.uncovered) > 5 else ""),
                        "warning",
                    )
                )
        if chosen and not any(c.score.feasible for c in chosen):
            notes.append(
                error("No fully feasible schedule found — see the hard-rule rows in the breakdown.")
            )

        return SolverResult(
            candidates=chosen,
            solver=self.name,
            iterations=meter.branches,
            elapsed_s=time.perf_counter() - started,
            notes=notes,
            search_stats=stats,
            slot_plans=slot_plans,
        )

    def _solve_from_starts(
        self,
        cp_model,
        request: SolveRequest,
        calendar,
        slot_plans,
        meter: _Meter,
        started: float,
        season_deadline: float,
    ) -> SolverResult:
        """Re-solve each start schedule on its own pairings, hinted with where its matches sit.

        One pass per start, sharing the budget. The result for a start is whichever of
        CP-SAT's schedule and the start scores better under the request's constraints: the
        model prices only part of the scorer, so it can lose points while improving its own
        objective (#128).
        """
        notes: list[str] = list(meter.mode_notes(request))
        stats = SearchStats(samples_scenarios=False)
        self.start_outcomes = []
        results: list[Candidate] = []
        starts = request.starts
        for position, start in enumerate(starts):
            outcome = StartOutcome(
                label=start.label or f"start {position + 1}", start_points=start.score.points
            )
            self.start_outcomes.append(outcome)
            # Not the start's own label, which the hybrid reuses for its re-ranked options (#230).
            name = f"annealed option {position + 1}"
            kept = replace(start)
            results.append(kept)
            fixtures, reason = start_fixtures(start, request.competitions)
            if fixtures is None:
                notes.append(info(f"{name}: kept as it was, not representable as hints — {reason}"))
                continue
            # Every slot stays open: the start may sit in one the allowance filter would drop.
            problem = _Problem(
                request,
                calendar,
                slot_plans,
                frozenset(c.id for c in request.competitions),
                settings=self.settings,
                meter=meter,
                fixtures=fixtures,
            )
            hints = hints_for(problem, start)
            outcome.hinted, outcome.total = hints.hinted, hints.total
            if hints.skipped:
                notes.append(
                    info(
                        f"{name}: {len(hints.skipped)} of {hints.total} matches left unhinted, "
                        f"e.g. {hints.skipped[0]}"
                    )
                )
            now = meter.now()
            left = season_deadline - now
            affordable = int(
                left / self.settings.min_pass_budget_s + self.settings.pass_count_slack
            )
            if affordable < 1:
                notes.append(info(f"{name}: kept as it was, the budget left no time for CP-SAT"))
                continue
            deadline = now + left / _pass_divisor(len(starts) - position, affordable)
            found = _run_pass(
                cp_model, problem, [], [], position, deadline, stats, notes, [], hints
            )
            outcome.solves, outcome.fallbacks = hints.solves, hints.fallbacks
            if hints.fallbacks:
                notes.append(
                    info(
                        f"{name}: the hint could not be completed in {hints.fallbacks} of "
                        f"{hints.solves} hinted solve(s); those ran from a partial hint with no "
                        "bound, so CP-SAT may have left the start"
                    )
                )
            if found is None or isinstance(found, _Failure):
                notes.append(info(f"{name}: kept as it was, CP-SAT found no schedule"))
                continue
            _, matches, plans = found
            matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
            matches = assign_kickoff_times(
                matches,
                request.competitions,
                request.season.fixed_requirements,
                away_hours=away_road_hours(request.world, request.ctx.travel),
            )
            score = evaluate(matches, request.constraints, _with_detail(request.ctx))
            stats.investigated += 1
            if score.feasible:
                stats.feasible += 1
            else:
                stats.hard_violation_scenarios += 1
                stats.hard_violation_counts.update(
                    r.constraint_id for r in score.hard_results() if r.count
                )
            outcome.cpsat_points = score.points
            if score.sort_key < start.score.sort_key:
                outcome.kept = "cpsat"
                results[-1] = Candidate(
                    matches=matches,
                    score=score,
                    label=start.label,
                    seed=request.seed + position,
                    round_slots={
                        (c, r): plans[c].chosen[r] for c in plans for r in range(plans[c].rounds)
                    },
                    slot_plans=plans,
                    contingency_plan=plan_for(matches, request.constraints),
                )
            else:
                outcome.kept = "start"
        chosen = select_diverse(results, request.top_n)
        for position, candidate in enumerate(chosen, start=1):
            candidate.label = f"Option {position}"
        return SolverResult(
            candidates=chosen,
            solver=self.name,
            iterations=meter.branches,
            elapsed_s=time.perf_counter() - started,
            notes=notes,
            search_stats=stats,
            slot_plans=slot_plans,
        )


# -- re-plan ------------------------------------------------------------------


def _solve_replan(cp_model, problem: _Problem, started: float, slot_plans) -> SolverResult:
    """Revise a schedule: rounds, orientation and frozen dates are fixed, so
    only Level 2 (match days) is solved, rewarding each open match for staying
    on its old date. One schedule comes out, since a revision has no use for
    options forced apart from each other."""
    request = problem.request
    spec = request.replan
    notes: list[str] = []
    stats = SearchStats(samples_scenarios=False)
    placed, problem_note = _place_replan(problem, notes)
    if problem_note:
        stats.hard_violation_counts.update(["no_day_for_fixture"])
        return SolverResult(
            solver="cpsat",
            elapsed_s=time.perf_counter() - started,
            notes=[error(problem_note)],
            search_stats=stats,
            slot_plans=slot_plans,
        )

    deadline = problem.meter.deadline(started)
    built = _build_level_two(cp_model, problem, placed, [], relax=False)
    solver = problem.meter.solver(cp_model, max(1.0, deadline - problem.meter.now()), request.seed)
    status = problem.meter.solve(solver, built.model)
    if status == cp_model.INFEASIBLE and request.relax_min_rest:
        built = _build_level_two(cp_model, problem, placed, [], relax=True)
        solver = problem.meter.solver(
            cp_model, max(1.0, deadline - problem.meter.now()), request.seed
        )
        status = problem.meter.solve(solver, built.model)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            notes.append(
                "min_rest_days RELAXED on request — some matches fall on short rest; "
                "see the min_rest_days row in the score breakdown."
            )
    stats.investigated += 1
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        culprits = (
            _culprits(solver, status, built.assumptions, cp_model)
            if status == cp_model.INFEASIBLE
            else [solver.StatusName(status)]
        )
        stats.hard_violation_scenarios += 1
        stats.hard_violation_counts.update(culprits or ["unknown"])
        notes.append(
            error(
                "No revision keeps the frozen matches and satisfies the hard rules — "
                "conflicts involve " + (", ".join(culprits) or solver.StatusName(status))
            )
        )
        return SolverResult(
            solver="cpsat",
            elapsed_s=time.perf_counter() - started,
            notes=notes,
            search_stats=stats,
            slot_plans=slot_plans,
        )

    matches = _extract(solver, built.placed, built.days, problem.grounds, spec.reference_dates)
    matches.sort(key=lambda m: (m.date, m.competition_id, m.home_team))
    matches = assign_kickoff_times(
        matches,
        request.competitions,
        request.season.fixed_requirements,
        spec.kickoffs,
        away_hours=away_road_hours(request.world, request.ctx.travel),
    )
    score = evaluate(matches, request.constraints, _with_detail(request.ctx))
    if score.feasible:
        stats.feasible += 1
    else:
        stats.hard_violation_scenarios += 1
        stats.hard_violation_counts.update(r.constraint_id for r in score.hard_results() if r.count)
        notes.append(
            error(
                "No fully feasible schedule found — see the hard-rule rows in the breakdown "
                "(the contingency rules are checked after solving, not by the model)."
            )
        )
    candidate = Candidate(
        matches=matches,
        score=score,
        label="Option 1",
        seed=request.seed,
        round_slots={
            (c, r): slot_plans[c].chosen[r] for c in slot_plans for r in range(slot_plans[c].rounds)
        },
        slot_plans=slot_plans,
        contingency_plan=plan_for(matches, request.constraints),
    )
    return SolverResult(
        candidates=[candidate],
        solver="cpsat",
        elapsed_s=time.perf_counter() - started,
        notes=notes,
        search_stats=stats,
        slot_plans=slot_plans,
    )


def _place_replan(problem: _Problem, notes: list[str] | None = None):
    """The re-plan's fixtures as Level 2 sees them: a frozen match has its one
    old day, an open one the days of its round's slot it may take from the
    freeze date on. Returns `(placed, note)`; `note` names a fixture left with
    no day. A required date the fixture cannot take is warned about in `notes`."""
    spec = problem.request.replan
    reference = {m.key: m for m in spec.reference}
    placed: list[_Placed] = []
    for lg in problem.leagues:
        for fixture in lg.plan.fixtures:
            old = reference[fixture.key]
            slot = lg.slot_plan.slot_of(fixture.round_index)
            if fixture.key in spec.pinned_keys:
                days = [old.date]
            else:
                days = [
                    d
                    for d in problem.fixture_days(lg, fixture.home_team, fixture.away_team, slot)
                    if spec.freeze_before is None or d >= spec.freeze_before
                ]
                forced = _forced_day(problem, lg, fixture, slot)
                # A required date already behind the freeze can no longer be met.
                if (
                    forced is not None
                    and forced in slot.days
                    and (spec.freeze_before is None or forced >= spec.freeze_before)
                ):
                    if forced in days:
                        days = [forced]
                    elif days and notes is not None:
                        # A usable revision beats none; the scorer reports the broken rule.
                        notes.append(
                            Note(
                                f"{fixture.home_team} v {fixture.away_team} in {lg.id} round "
                                f"{fixture.round_index + 1} cannot take its required date {forced} "
                                "(blackout or hard commitment); it is placed on another day and "
                                "the rule that fixes the date shows as violated"
                            )
                        )
            if not days:
                return [], (
                    f"no day for {fixture.home_team} v {fixture.away_team} in {lg.id} round "
                    f"{fixture.round_index + 1} that clears the blackouts and hard commitments"
                )
            elsewhere = (
                {}
                if fixture.key in spec.pinned_keys
                else problem.grounds.by_day(fixture.home_team, old.venue, days, old.date)
            )
            placed.append(
                _Placed(
                    len(placed),
                    fixture,
                    lg,
                    old.venue,
                    slot,
                    days,
                    moved=old.moved,
                    elsewhere=elsewhere,
                )
            )
    return placed, None


# -- one pass ----------------------------------------------------------------


def _as_filtered_attempt(note: str) -> str:
    # Indented lines continue the note above them.
    if note.startswith(" "):
        return note
    return f"with the over-allowance slots left out, {note}"


def _report_progress(problem: _Problem, pass_index: int, stats: SearchStats) -> None:
    """One progress call per pass and per Level 1 attempt; CP-SAT has no fixed iteration
    total, so `total_iterations` is 0 and `iterations` counts search branches so far."""
    progress = problem.request.progress
    if progress is not None:
        progress(
            ProgressUpdate(
                restart=pass_index,
                total_restarts=problem.request.top_n,
                iterations=problem.meter.branches,
                total_iterations=0,
                stats=stats.copy(),
            )
        )


def _run_pass(
    cp_model,
    problem,
    previous,
    previous_dates,
    pass_index,
    deadline,
    stats,
    notes,
    learned,
    start: StartHints | None = None,
):
    """Level 1, then Level 2, re-solving Level 1 when Level 2 is proven infeasible.

    Returns `(level_one_solution, matches, slot_plans)`, or a `_Failure` when the
    pass found nothing (the reason is appended to `notes`). Retry diagnostics
    reach `stats` only when the pass ends without a schedule. Level 1 choices
    Level 2 rejected go into `learned`, unless only the diversity cap closed
    it; `learned` is shared by every pass, since a conflict stays a conflict
    whatever the diversity cuts.
    """
    request = problem.request
    repairable = _has_contingency(request)
    # A hinted pass keeps the model its start was priced on (#128); the start stands if it
    # is the better of the two.
    cover = start is None and problem.coverage is not None
    cuts: list[_LevelOneSolution] = list(previous)
    tried = learned
    # Coverage failures and those owed to this pass's diversity cap are not
    # conflicts in every pass, so they stay with this one.
    coverage_cuts: list = []
    failed_culprits: list[list[str]] = []
    # The schedule with the fewest matches lacking a fallback, kept in case no
    # Level 1 choice gets them all covered.
    best: tuple[int, _LevelOneSolution, list[Match]] | None = None
    out_of_time = False

    def give_up_on_level_two() -> None:
        culprits = sorted({c for group in failed_culprits for c in group} - {_DIVERSITY})
        if not culprits:
            notes.append(
                info(
                    f"pass {pass_index}: no slot choice left match days distinct enough "
                    "from the earlier options"
                )
            )
            return
        stats.investigated += 1
        stats.hard_violation_scenarios += 1
        stats.hard_violation_counts.update(culprits or ["unknown"])
        notes.append(
            f"pass {pass_index}: no slot choice admitted a match-day assignment — level 2 "
            "conflicts involve " + ", ".join(culprits)
        )

    retries = (
        problem.settings.max_covering_retries if cover else problem.settings.max_level_two_retries
    )
    for attempt in range(retries):
        remaining = deadline - problem.meter.now()
        if remaining <= 1.0:
            out_of_time = True
            break
        level_one = _build_level_one(cp_model, problem, cuts, tried + coverage_cuts, cover=cover)
        complete = False
        if start is not None:
            _hint_level_one(level_one, start)
            complete = _complete_hint(
                cp_model, problem, level_one.model, request.seed + pass_index + attempt
            )
            start.solves += 1
            start.fallbacks += not complete
            remaining = deadline - problem.meter.now()
        solver = problem.meter.solver(
            cp_model,
            max(1.0, remaining * problem.settings.level_one_budget_share),
            request.seed + pass_index + attempt,
        )
        if start is not None:
            solver.parameters.repair_hint = not complete
        status = problem.meter.solve(solver, level_one.model)
        _report_progress(problem, pass_index, stats)

        if attempt == 0 and pass_index == 0:
            notes.append(
                info(
                    f"cpsat level 1 (rounds -> slots, home/away): {level_one.counts[0]} variables, "
                    f"{level_one.counts[1]} constraints"
                )
            )
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if best is not None:
                # The cuts left no other slot choice; the best schedule so far stands.
                return best[1], best[2], _slot_plans(problem, best[1])
            if status != cp_model.INFEASIBLE:
                notes.extend(_level_one_report(problem, solver, status, [], cp_model, pass_index))
            elif failed_culprits:
                give_up_on_level_two()
                return _Failure.LEVEL_TWO_INFEASIBLE
            elif cuts:
                # Level 1 was feasible before the diversity cuts, so only they close it.
                notes.append(info(f"pass {pass_index}: no further distinct slot assignment exists"))
            else:
                culprits = _culprits(solver, status, level_one.assumptions, cp_model)
                stats.investigated += 1
                stats.hard_violation_scenarios += 1
                stats.hard_violation_counts.update(culprits or ["unknown"])
                notes.extend(
                    _level_one_report(problem, solver, status, culprits, cp_model, pass_index)
                )
                return _Failure.LEVEL_TWO_INFEASIBLE if tried else _Failure.LEVEL_ONE_INFEASIBLE
            return _Failure.OTHER

        solution = _read_level_one(solver, level_one, problem)
        remaining = deadline - problem.meter.now()
        placed, domain_error = _place(problem, solution)
        if domain_error:
            tried.append((solution, None))
            failed_culprits.append(["no_day_for_fixture"])
            continue

        built = _build_level_two(
            cp_model,
            problem,
            placed,
            previous_dates,
            relax=False,
            hint=start.dates if start is not None else None,
            cover=cover,
        )
        complete = False
        if start is not None:
            complete = _complete_hint(
                cp_model, problem, built.model, request.seed + pass_index + attempt
            )
            start.solves += 1
            start.fallbacks += not complete
            remaining = deadline - problem.meter.now()
        # Leave the repairs time: Level 2 otherwise optimises until the deadline.
        share = problem.settings.first_solve_share if repairable else 1.0
        seconds = max(1.0, remaining * share)
        two = problem.meter.solver(cp_model, seconds, request.seed + pass_index + attempt)
        if start is not None:
            two.parameters.repair_hint = not complete
        # A slot choice proven to leave matches without a fallback is not worth
        # optimising while another may still be tried.
        retry = attempt + 1 < retries
        two, status2, lost = _solve_covering(cp_model, problem, two, built, seconds, retry)
        if attempt == 0 and pass_index == 0:
            notes.append(
                info(
                    f"cpsat level 2 (match days): {built.counts[0]} variables, "
                    f"{built.counts[1]} constraints"
                )
            )
        if lost:
            matches = _extract(two, built.placed, built.days, problem.grounds)
            if best is None or len(lost) < best[0]:
                best = (len(lost), solution, matches)
            # A proof about the matches around them holds in every pass, so it is learned
            # as one; failing that, only these rounds are cut, in this pass.
            near = _around(problem, placed, lost)
            if _covers_all(cp_model, problem, near, deadline, request):
                coverage_cuts.append((solution, _rounds_of(lost)))
            else:
                tried.append(
                    (solution, _shrunk(cp_model, problem, near, deadline, request, cover=True))
                )
            continue

        relaxed_model = False
        if status2 == cp_model.INFEASIBLE and request.relax_min_rest:
            relaxed_model = True
            relaxed = _build_level_two(
                cp_model, problem, placed, previous_dates, relax=True, cover=cover
            )
            two = problem.meter.solver(
                cp_model,
                max(1.0, deadline - problem.meter.now()),
                request.seed + pass_index + attempt,
            )
            two, relaxed_status, _ = _solve_covering(
                cp_model, problem, two, relaxed, max(1.0, deadline - problem.meter.now())
            )
            # Failure analysis below must describe the model that was last tried.
            status2, built = relaxed_status, relaxed
            if relaxed_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                notes.append(
                    f"pass {pass_index}: min_rest_days RELAXED on request — some matches "
                    "fall on short rest; see the min_rest_days row in the score breakdown."
                )

        if status2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            matches = _extract(two, built.placed, built.days, problem.grounds)
            matches, uncovered = _repair_coverage(
                cp_model,
                problem,
                placed,
                previous_dates,
                matches,
                deadline,
                request.seed + pass_index + attempt,
                relaxed_model,
                cover,
            )
            if uncovered and attempt + 1 < retries:
                # Repairs left these matches uncovered, so Level 1 must not repeat
                # this slot choice for their rounds.
                if best is None or len(uncovered) < best[0]:
                    best = (len(uncovered), solution, matches)
                coverage_cuts.append((solution, _rounds_of(uncovered)))
                continue
            if best is not None and len(uncovered) >= best[0]:
                _, solution, matches = best
            if failed_culprits:
                notes.append(
                    info(
                        f"pass {pass_index}: {len(failed_culprits)} level 1 choice(s) rejected by "
                        "level 2 before one fit"
                    )
                )
            return solution, matches, _slot_plans(problem, solution)

        if status2 != cp_model.INFEASIBLE:
            notes.append(
                f"pass {pass_index}: level 2 timed out ({two.StatusName(status2)}) — "
                "the match-day assignment was neither found nor proven impossible"
            )
            return _Failure.OTHER

        culprits = _culprits(two, status2, built.assumptions, cp_model)
        if _DIVERSITY in culprits:
            # The solver's core need not be minimal, so ask whether the cap alone closes it.
            free = _build_level_two(cp_model, problem, placed, [], relax=request.relax_min_rest)
            two = problem.meter.solver(
                cp_model,
                max(1.0, problem.settings.shrink_budget_share * (deadline - problem.meter.now())),
                request.seed + pass_index + attempt,
            )
            status2 = problem.meter.solve(two, free.model)
            # A timeout also stays pass-local rather than be learned as a possible non-conflict.
            if status2 != cp_model.INFEASIBLE:
                failed_culprits.append([_DIVERSITY])
                coverage_cuts.append((solution, None))
                continue
            culprits = _culprits(two, status2, free.assumptions, cp_model)
        failed_culprits.append(culprits or [two.StatusName(status2)])
        tried.append((solution, _shrunk(cp_model, problem, placed, deadline, request)))

    if best is not None:
        return best[1], best[2], _slot_plans(problem, best[1])
    if failed_culprits:
        give_up_on_level_two()
        return _Failure.OTHER if out_of_time else _Failure.LEVEL_TWO_EXHAUSTED
    notes.append(f"pass {pass_index}: time budget ran out before a schedule was found")
    return _Failure.OTHER


def _solve_covering(
    cp_model, problem: _Problem, solver, built: _LevelTwo, seconds: float, skip_if_lost=False
) -> tuple[object, int, list[str]]:
    """Solve a Level 2 model, settling coverage before anything else (#120).

    Minimising the matches without a fallback alone is quick; `solver` then starts from
    that schedule and may lose no more of them. With `skip_if_lost`, a proof that some
    have to go without ends it there. Returns the solver holding the result, its status
    and, for such a proof only, the keys of those matches.
    """
    model = built.model
    if not built.lost:
        return solver, problem.meter.solve(solver, model), []
    first = model.Clone()
    first.Minimize(sum(first.GetBoolVarFromProtoIndex(v.Index()) for _, v in built.lost))
    probe = problem.meter.solver(
        cp_model,
        max(1.0, seconds * problem.settings.coverage_solve_share),
        solver.parameters.random_seed,
    )
    status = problem.meter.solve(probe, first)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return solver, problem.meter.solve(solver, model), []
    lost = [key for key, var in built.lost if probe.Value(var)]
    if lost and skip_if_lost and status == cp_model.OPTIMAL:
        return probe, status, lost
    model.Add(sum(var for _, var in built.lost) <= len(lost))
    model.ClearHints()
    values = list(probe.ResponseProto().solution)
    model.Proto().solution_hint.vars.extend(range(len(values)))
    model.Proto().solution_hint.values.extend(values)
    return solver, problem.meter.solve(solver, model), []


def _shrunk(cp_model, problem: _Problem, placed, deadline, request, cover: bool = False):
    """The rounds of a slot choice to blame, within the shrink's share of the pass."""
    share = problem.settings.shrink_budget_share * (deadline - problem.meter.now())
    return _conflicting_rounds(
        cp_model,
        problem,
        placed,
        problem.meter.now() + share,
        relax=request.relax_min_rest,
        cover=cover,
    )


def _around(problem: _Problem, placed, keys: list[str]) -> list[_Placed]:
    """The fixtures near enough to the matches `keys` to bear on their fallbacks."""
    reach = timedelta(days=problem.coverage.planner.policy.max_fallback_days)
    starts = [p.slot.start for p in placed if p.key in keys]
    return [p for p in placed if any(abs(p.slot.start - start) <= reach for start in starts)]


def _covers_all(cp_model, problem: _Problem, placed, deadline, request) -> bool:
    """Whether `placed` alone could give every exposed match a fallback; a probe that
    proves nothing counts as yes."""
    built = _build_level_two(
        cp_model, problem, placed, [], relax=request.relax_min_rest, cover=True
    )
    for _, var in built.lost:
        built.model.Add(var == 0)
    seconds = problem.settings.shrink_budget_share * (deadline - problem.meter.now())
    solver = problem.meter.solver(cp_model, max(1.0, seconds), request.seed)
    return problem.meter.solve(solver, built.model) != cp_model.INFEASIBLE


def _has_contingency(request: SolveRequest) -> bool:
    return any(getattr(c, "planner", None) for c in request.constraints)


def _uncovered(problem: _Problem, matches: list[Match]) -> list[str]:
    plan = plan_for(matches, problem.request.constraints)
    return list(plan.uncovered) if plan else []


def _rounds_of(keys: list[str]) -> list[tuple[str, int]]:
    """The `(league, round)` of match keys (`league:round:home-away`)."""
    found = {(key.split(":")[0], int(key.split(":")[1])) for key in keys}
    return sorted(found)


def _repair_coverage(
    cp_model,
    problem: _Problem,
    placed,
    previous_dates,
    matches,
    deadline,
    seed,
    relax,
    cover: bool = False,
):
    """Re-solve Level 2 with the days of matches that have no fallback banned,
    so they move to a day the planner can cover (#53).

    The planner picks fallbacks one match at a time, so it can miss one a Level 2
    that models them found, and a hinted pass does not model them at all. Returns
    the schedule with the fewest uncovered matches and those matches' keys; the
    bans may run out of days, which leaves the slot choice to blame.
    """
    uncovered = _uncovered(problem, matches)
    best = (len(uncovered), matches, uncovered)
    banned: set[tuple[str, date]] = set()
    current = matches
    for _ in range(problem.settings.max_coverage_repairs):
        remaining = deadline - problem.meter.now()
        if not uncovered or remaining <= 1.0:
            break
        by_key = {m.key: m for m in current}
        banned |= {(key, by_key[key].date) for key in uncovered}
        built = _build_level_two(
            cp_model,
            problem,
            placed,
            previous_dates,
            relax=relax,
            banned=banned,
            hint={m.key: m.date for m in current},
            cover=cover,
        )
        seconds = max(1.0, remaining * problem.settings.repair_budget_share)
        solver = problem.meter.solver(cp_model, seconds, seed)
        solver, status, _ = _solve_covering(cp_model, problem, solver, built, seconds)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        current = _extract(solver, built.placed, built.days, problem.grounds)
        uncovered = _uncovered(problem, current)
        if len(uncovered) < best[0]:
            best = (len(uncovered), current, uncovered)
    return best[1], best[2]


# -- level 1 ------------------------------------------------------------------


def _build_level_one(cp_model, problem: _Problem, cuts, tried, cover: bool = False) -> _LevelOne:
    model = cp_model.CpModel()
    season = problem.season
    settings, prices = problem.settings, problem.prices
    assumptions: dict[str, object] = {}

    def assume(name: str):
        if name not in assumptions:
            assumptions[name] = model.NewBoolVar(f"assume_{name}")
        return assumptions[name]

    x: dict[tuple[str, int, int], object] = {}
    pos: dict[tuple[str, int], object] = {}
    orient: dict[tuple[str, frozenset], object] = {}
    domain: dict[tuple[str, int], range] = {}

    for lg in problem.leagues:
        count, rounds = len(lg.slots), lg.rounds
        for r in range(rounds):
            # Rounds keep their order, so round r sits at least r slots in and
            # leaves one slot for each later round.
            domain[(lg.id, r)] = range(r, count - (rounds - 1 - r))
            for s in domain[(lg.id, r)]:
                x[(lg.id, r, s)] = model.NewBoolVar(f"x_{lg.id}_{r}_{s}")
            model.AddExactlyOne([x[(lg.id, r, s)] for s in domain[(lg.id, r)]])
            pos[(lg.id, r)] = model.NewIntVar(
                domain[(lg.id, r)].start, domain[(lg.id, r)].stop - 1, f"pos_{lg.id}_{r}"
            )
            model.Add(pos[(lg.id, r)] == sum(s * x[(lg.id, r, s)] for s in domain[(lg.id, r)]))
        for r in range(rounds - 1):
            model.Add(pos[(lg.id, r + 1)] >= pos[(lg.id, r)] + 1)
        for s in range(count):
            at_slot = [x[(lg.id, r, s)] for r in range(rounds) if (lg.id, r, s) in x]
            if len(at_slot) > 1:
                model.AddAtMostOne(at_slot)
        for pair in lg.pairs:
            orient[(lg.id, frozenset(pair))] = model.NewBoolVar(f"keep_{lg.id}_{pair[0]}_{pair[1]}")

    def home(lg: _League, team: str, r: int):
        """The literal for `team` hosting in round `r`: the pairing's
        orientation variable, or its negation for the other side."""
        fixture = lg.team_fixture[(team, r)]
        keep = orient[(lg.id, frozenset((fixture.home_team, fixture.away_team)))]
        return keep if fixture.home_team == team else keep.Not()

    # -- spacing: consecutive rounds must be compatible slots -----------------
    spacing = assume("round_slot_spacing")
    for lg in problem.leagues:
        for r in range(lg.rounds - 1):
            for s in domain[(lg.id, r)]:
                for t in domain[(lg.id, r + 1)]:
                    if t > s and not slots_compatible(lg.slots[s], lg.slots[t], lg.gap):
                        model.AddBoolOr(
                            [x[(lg.id, r, s)].Not(), x[(lg.id, r + 1, t)].Not()]
                        ).OnlyEnforceIf(spacing)

    # -- orientation / slot pruning from what Level 2 could not repair ---------
    final_lit = assume("final_round_same_slot")
    venue_lit = assume("venue_double_booking")
    hard_full_rounds = [q for q in season.full_round_requirements if q.hard]
    for lg in problem.leagues:
        pin_ids = {q.date: q.id for q in hard_full_rounds if q.competition == lg.id}
        pinned = list(pin_ids)
        fixed = _fixed_round_dates(lg)
        venue_of = {t: problem.world.team(t).home_venue for t in lg.teams}
        sharing = [
            (a, b)
            for i, a in enumerate(lg.teams)
            for b in lg.teams[i + 1 :]
            if venue_of[a] == venue_of[b]
        ]
        for r in range(lg.rounds):
            for s in domain[(lg.id, r)]:
                slot = lg.slots[s]
                var = x[(lg.id, r, s)]
                if r in fixed:
                    day_pin = fixed[r] if fixed[r] in slot.days else None
                else:
                    day_pin = next((d for d in pinned if slot.contains(d) and d in slot.days), None)
                if r == lg.rounds - 1 and not _final_days(problem, lg, slot, day_pin):
                    model.AddBoolOr([var.Not()]).OnlyEnforceIf(final_lit)
                    continue
                # A round played on one day has room for one host per venue.
                if r == lg.rounds - 1 or day_pin is not None or len(slot.days) == 1:
                    for a, b in sharing:
                        model.AddBoolOr(
                            [var.Not(), home(lg, a, r).Not(), home(lg, b, r).Not()]
                        ).OnlyEnforceIf(venue_lit)
                for fixture in lg.round_fixtures[r]:
                    keep = orient[(lg.id, frozenset((fixture.home_team, fixture.away_team)))]
                    for kept in (True, False):
                        h, a = (
                            (fixture.home_team, fixture.away_team)
                            if kept
                            else (fixture.away_team, fixture.home_team)
                        )
                        days = problem.fixture_days(lg, h, a, slot)
                        if day_pin is not None:
                            days = tuple(d for d in days if d == day_pin)
                        if days:
                            continue
                        model.AddBoolOr([var.Not(), keep.Not() if kept else keep]).OnlyEnforceIf(
                            _blocker_literals(problem, assume, lg, h, a, slot, pin_ids.get(day_pin))
                        )

    # -- hard full-round requirements -----------------------------------------
    for requirement in hard_full_rounds:
        lg = problem.by_id.get(requirement.competition)
        if lg is None:
            continue
        literal = assume(f"full_round_requirement:{requirement.id}")
        holding = [
            x[(lg.id, r, s)]
            for s, slot in enumerate(lg.slots)
            if slot.contains(requirement.date) and requirement.date in slot.days
            for r in range(lg.rounds)
            if (lg.id, r, s) in x
        ]
        model.AddBoolOr(holding or [literal.Not()]).OnlyEnforceIf(literal)

    # -- TV-fixed round dates: the round sits in the slot holding its date (#15) --
    for lg in problem.leagues:
        for r, day in _fixed_round_dates(lg).items():
            literal = assume(f"fixed_round_date:{lg.id}:{r + 1}")
            holding = [
                x[(lg.id, r, s)]
                for s, slot in enumerate(lg.slots)
                if day in slot.days and (lg.id, r, s) in x
            ]
            model.AddBoolOr(holding or [literal.Not()]).OnlyEnforceIf(literal)

    # -- hard fixed requirements: the team hosts in the round at its slot ------
    home_at_cache: dict[tuple[str, str, int], object] = {}
    exact_done: set[tuple[str, str, int]] = set()

    def home_at(lg: _League, team: str, s: int, *, exact: bool = False):
        """A Boolean that, when true, says `team` hosts in whichever round sits
        in slot `s`. With `exact` it is also true whenever that holds."""
        key = (lg.id, team, s)
        if key not in home_at_cache:
            var = model.NewBoolVar(f"home_{team}_{s}")
            rounds_here = [r for r in range(lg.rounds) if (lg.id, r, s) in x]
            model.Add(var <= sum(x[(lg.id, r, s)] for r in rounds_here))
            for r in rounds_here:
                model.AddBoolOr([x[(lg.id, r, s)].Not(), var.Not(), home(lg, team, r)])
            home_at_cache[key] = var
        var = home_at_cache[key]
        if exact and key not in exact_done:
            exact_done.add(key)
            for r in range(lg.rounds):
                if (lg.id, r, s) in x:
                    model.AddBoolOr([x[(lg.id, r, s)].Not(), home(lg, team, r).Not(), var])
        return var

    for requirement in season.fixed_requirements:
        if not requirement.hard:
            continue
        lg = problem.by_id.get(requirement.competition)
        if lg is None or requirement.home_team not in lg.teams:
            continue
        literal = assume(f"fixed_requirement:{requirement.id}")
        hosting = []
        for s, slot in enumerate(lg.slots):
            if not (slot.contains(requirement.date) and requirement.date in slot.days):
                continue
            var = home_at(lg, requirement.home_team, s)
            hosting.append(var)
            for r in range(lg.rounds):
                if (lg.id, r, s) not in x:
                    continue
                fixture = lg.team_fixture[(requirement.home_team, r)]
                opponent = (
                    fixture.away_team
                    if fixture.home_team == requirement.home_team
                    else fixture.home_team
                )
                if requirement.date not in problem.fixture_days(
                    lg, requirement.home_team, opponent, slot
                ):
                    model.AddBoolOr([x[(lg.id, r, s)].Not(), var.Not()]).OnlyEnforceIf(literal)
        model.AddBoolOr(hosting or [literal.Not()]).OnlyEnforceIf(literal)

    # -- a club's two teams cannot both host when only one day is available ----
    club_lit = assume("club_home_clash")
    for club in problem.world.dual_clubs():
        senior = [t.id for t in club.teams if t.level == "senior"]
        for i, team_a in enumerate(senior):
            for team_b in senior[i + 1 :]:
                lg_a, lg_b = _league_of(problem, team_a), _league_of(problem, team_b)
                if lg_a is None or lg_b is None:
                    continue
                for sa, slot_a in enumerate(lg_a.slots):
                    for sb, slot_b in enumerate(lg_b.slots):
                        if len(set(slot_a.days) | set(slot_b.days)) != 1:
                            continue
                        model.AddBoolOr(
                            [
                                home_at(lg_a, team_a, sa, exact=True).Not(),
                                home_at(lg_b, team_b, sb, exact=True).Not(),
                            ]
                        ).OnlyEnforceIf(club_lit)

    # -- nor can two leagues' teams that share a venue ---------------------------
    for i, lg_a in enumerate(problem.leagues):
        for lg_b in problem.leagues[i + 1 :]:
            sharing = [
                (a, b)
                for a in lg_a.teams
                for b in lg_b.teams
                if problem.world.team(a).home_venue == problem.world.team(b).home_venue
            ]
            for sa, slot_a in enumerate(lg_a.slots):
                for sb, slot_b in enumerate(lg_b.slots):
                    if len(set(slot_a.days) | set(slot_b.days)) != 1:
                        continue
                    for team_a, team_b in sharing:
                        model.AddBoolOr(
                            [
                                home_at(lg_a, team_a, sa, exact=True).Not(),
                                home_at(lg_b, team_b, sb, exact=True).Not(),
                            ]
                        ).OnlyEnforceIf(venue_lit)

    # -- objective ---------------------------------------------------------------
    terms: list[tuple[int, object]] = []

    for lg in problem.leagues:
        competition = lg.plan.competition
        chosen_index = {slot: i for i, slot in enumerate(lg.slots)}
        for r in range(lg.rounds):
            planned_slot = chosen_index.get(lg.slot_plan.chosen[r])
            if planned_slot is not None:
                for s in domain[(lg.id, r)]:
                    model.AddHint(x[(lg.id, r, s)], 1 if s == planned_slot else 0)
            for s in domain[(lg.id, r)]:
                if lg.slots[s].kind != "weekend":
                    terms.append((-_scaled(settings.extra_slot_price), x[(lg.id, r, s)]))
                crowded = contingent_slot_cost(lg.slots[s])
                stuck = sum(
                    _no_escape(
                        problem.commitments, (fx.home_team, fx.away_team), list(lg.slots[s].days)
                    )
                    for fx in lg.round_fixtures[r]
                )
                if crowded or stuck:
                    terms.append(
                        (-_scaled(crowded + settings.no_escape_price * stuck), x[(lg.id, r, s)])
                    )
            if planned_slot is not None:
                drift = model.NewIntVar(0, len(lg.slots), f"drift_{lg.id}_{r}")
                model.Add(drift >= pos[(lg.id, r)] - planned_slot)
                model.Add(drift >= planned_slot - pos[(lg.id, r)])
                terms.append((-_scaled(settings.slot_drift_price), drift))

        # Runs of three or more home or away matches.
        break_weight = prices.competition("home_away_breaks", competition)
        for team in lg.teams if break_weight else ():
            for r in range(lg.rounds - 2):
                window = [home(lg, team, r + k) for k in range(3)]
                broken = model.NewBoolVar(f"break_{team}_{r}")
                model.Add(sum(window) <= 2 + broken)
                model.Add(sum(window) >= 1 - broken)
                terms.append((-_scaled(break_weight), broken))

        # Two home or two away to open, or the same side first and last (#189).
        start_finish = prices.rule("season_start_finish")
        for team in lg.teams if start_finish else ():
            weight = prices.team("season_start_finish", team)
            if not weight or team in start_finish.exempt or lg.rounds < 2:
                continue
            for other in dict.fromkeys((1, lg.rounds - 1)):
                pair = home(lg, team, 0), home(lg, team, other)
                same = model.NewBoolVar(f"startfinish_{team}_{other}")
                model.Add(sum(pair) <= 1 + same)
                model.Add(sum(pair) >= 1 - same)
                terms.append((-_scaled(weight), same))

        # Home/away drift within each half of the season.
        balance_weight = prices.competition("home_away_balance", competition)
        midpoint = lg.rounds // 2
        for team in lg.teams if balance_weight else ():
            for first, last in ((0, midpoint), (midpoint, lg.rounds)):
                size = last - first
                if size == 0:
                    continue
                hosted = sum(home(lg, team, r) for r in range(first, last))
                excess = model.NewIntVar(0, size, f"drift_{team}_{first}")
                model.Add(excess >= 2 * hosted - size - 2)
                model.Add(excess >= size - 2 * hosted - 2)
                terms.append((-_scaled(balance_weight), excess))

    # Back-to-back home weekends for a club's two teams; dual-club coupling
    # lives here, not in `align_dual_clubs`, which this path does not use.
    for club in problem.world.dual_clubs():
        senior = [t.id for t in club.teams if t.level == "senior"]
        for i, team_a in enumerate(senior):
            for team_b in senior[i + 1 :]:
                lg_a, lg_b = _league_of(problem, team_a), _league_of(problem, team_b)
                if lg_a is None or lg_b is None:
                    continue
                weight = prices.teams_max("consecutive_home_days", [team_a, team_b])
                for sa, slot_a in enumerate(lg_a.slots if weight else ()):
                    for sb, slot_b in enumerate(lg_b.slots):
                        if not _can_be_adjacent(slot_a, slot_b):
                            continue
                        both = model.NewBoolVar(f"weekend_{team_a}_{team_b}_{sa}_{sb}")
                        model.AddImplication(both, home_at(lg_a, team_a, sa))
                        model.AddImplication(both, home_at(lg_b, team_b, sb))
                        terms.append((_scaled(weight), both))

    # Rules that depend on which side hosts a round or which slot it sits in (#90).
    def host_on_date(
        lg: _League, home_team: str, away_team: str | None, day: date, weight: float, label: str
    ):
        """Reward `home_team` hosting `away_team` (anyone when None) on `day`."""
        hits = []
        for r in range(lg.rounds):
            fixture = lg.team_fixture[(home_team, r)]
            opponent = fixture.away_team if fixture.home_team == home_team else fixture.home_team
            if away_team not in (None, opponent):
                continue
            for s in domain[(lg.id, r)]:
                slot = lg.slots[s]
                if day not in slot.days or day not in problem.fixture_days(
                    lg, home_team, opponent, slot
                ):
                    continue
                hit = model.NewBoolVar(f"{label}_{r}_{s}")
                model.AddImplication(hit, x[(lg.id, r, s)])
                model.AddImplication(hit, home(lg, home_team, r))
                hits.append(hit)
        model.AddAtMostOne(hits)
        terms.extend((_scaled(weight), hit) for hit in hits)

    preferred = prices.rule("fixed_requirement_preferred")
    for requirement in preferred.requirements if preferred else ():
        lg = problem.by_id.get(requirement.competition)
        if lg is not None and requirement.home_team in lg.teams:
            host_on_date(
                lg,
                requirement.home_team,
                None,
                requirement.date,
                requirement.weight,
                f"pref_{requirement.id}",
            )

    rivalry = prices.rule("rivalry_fixture_on_date")
    for fixture in rivalry.fixtures if rivalry else ():
        lg = problem.by_id.get(fixture.competition)
        home_team, away_team = rivalry.sides(fixture)
        if lg is not None and home_team in lg.teams and away_team in lg.teams:
            host_on_date(
                lg, home_team, away_team, fixture.date, fixture.weight, f"rival_{fixture.id}"
            )

    between = prices.rule("home_between_european_legs")
    for tie in between.ties if between else ():
        lg = _league_of(problem, tie.team_id)
        for s, slot in enumerate(lg.slots if lg else ()):
            # Optimistic for a slot straddling a leg; Level 2 prices the day.
            if any(tie.between(d) for d in slot.days):
                terms.append((_scaled(between.reward(tie)), home_at(lg, tie.team_id, s)))

    edge = prices.rule("grass_season_edge")
    for lg in problem.leagues:
        for team in lg.teams:
            venue = problem.world.home_venue_of(team)
            if venue.surface != "grass":
                continue
            away_weight = prices.team("grass_away_round_one", team)
            if away_weight:
                terms.append((_scaled(away_weight), home(lg, team, 0).Not()))
            edge_weight = prices.team("grass_season_edge", team)
            for s, slot in enumerate(lg.slots if edge_weight else ()):
                # The slot's kindest day: an optimistic price, Level 2 prices the day.
                outside = min(edge.days_outside_window(d, venue.lat) for d in slot.days)
                if outside:
                    terms.append(
                        (-_scaled(edge_weight * outside / 7), home_at(lg, team, s, exact=True))
                    )

    if cover:
        terms.extend(_uncoverable(model, problem, x, orient))

    # -- diversity ---------------------------------------------------------------
    total_rounds = sum(lg.rounds for lg in problem.leagues)
    for earlier in cuts:
        same = [x[(c, r, s)] for (c, r), s in earlier.slot_of.items() if (c, r, s) in x]
        model.Add(sum(same) <= int(total_rounds * problem.settings.slot_reuse_share))
    for failed, rounds in tried:
        if rounds is None:
            same = [x[(c, r, s)] for (c, r), s in failed.slot_of.items() if (c, r, s) in x]
        else:
            # Only the rounds Level 2 could not fit together, with their home/away
            # choices, so the next Level 1 solution can't repeat the same conflict.
            same = [
                x[(c, r, failed.slot_of[(c, r)])]
                for c, r in rounds
                if (c, r, failed.slot_of[(c, r)]) in x
            ]
            pairs = {
                (lg.id, frozenset((fx.home_team, fx.away_team)))
                for lg in problem.leagues
                for c, r in rounds
                if c == lg.id
                for fx in lg.round_fixtures[r]
            }
            same += [orient[key].Not() if failed.flipped[key] else orient[key] for key in pairs]
        model.Add(sum(same) <= len(same) - 1)

    model.Maximize(sum(coefficient * var for coefficient, var in terms))
    for literal in assumptions.values():
        model.AddAssumption(literal)

    proto = model.Proto()
    return _LevelOne(
        model, assumptions, x, orient, counts=(len(proto.variables), len(proto.constraints))
    )


def _uncoverable(model, problem: _Problem, x, orient) -> list[tuple[int, object]]:
    """Terms charging each pairing for a slot where every day it could take leaves it
    exposed with nowhere to move, whatever the other matches do (#120)."""
    terms: list[tuple[int, object]] = []
    price = _scaled(problem.settings.uncovered_price)
    for lg in problem.leagues:
        for (league, r, s), var in x.items():
            if league != lg.id:
                continue
            slot = lg.slots[s]
            final = r == lg.rounds - 1
            for fixture in lg.round_fixtures[r]:
                keep = orient[(lg.id, frozenset((fixture.home_team, fixture.away_team)))]
                for kept in (True, False):
                    oriented = fixture if kept else _flipped(fixture)
                    days = problem.fixture_days(lg, oriented.home_team, oriented.away_team, slot)
                    forced = _forced_day(problem, lg, oriented, slot)
                    if forced is not None:
                        days = tuple(d for d in days if d == forced)
                    if final:
                        common = set(problem.common_days(lg, slot))
                        days = tuple(d for d in days if d in common)
                    if not days or not all(_lost(problem, lg, oriented, d) for d in days):
                        continue
                    hit = model.NewBoolVar(f"uncovered_{lg.id}_{r}_{s}_{oriented.home_team}")
                    model.AddBoolOr([var.Not(), keep.Not() if kept else keep, hit])
                    terms.append((-price, hit))
    return terms


def _lost(problem: _Problem, lg: _League, fixture: Fixture, day: date) -> bool:
    """Whether `fixture` on `day` is exposed with no day it could ever move to."""
    final = fixture.round_index == lg.rounds - 1
    venue = problem.grounds.of(fixture.home_team, day)
    found = problem.coverage.options(
        lambda: Match(
            competition_id=lg.id,
            home_team=fixture.home_team,
            away_team=fixture.away_team,
            leg=fixture.leg,
            round_index=fixture.round_index,
            date=day,
            venue=venue,
        ),
        (lg.id, fixture.home_team, fixture.away_team, final, day, venue),
    )
    return found is not None and not found[2]


def _final_days(problem: _Problem, lg: _League, slot: RoundSlot, pinned_day) -> tuple[date, ...]:
    days = problem.common_days(lg, slot)
    return tuple(d for d in days if pinned_day is None or d == pinned_day)


def _blocker_literals(problem, assume, lg, home, away, slot, pin_id):
    """The assumption literals that, together, empty `slot` for `home` v `away`."""
    families = {"blackout_dates"}
    for d in slot.days:
        for team in (home, away):
            families.update(family for family, _ in problem.blockers(team, d))
    names = sorted(families)
    if pin_id is not None:
        names.append(f"full_round_requirement:{pin_id}")
    return [assume(n) for n in names]


def _league_of(problem: _Problem, team_id: str) -> _League | None:
    return next((lg for lg in problem.leagues if team_id in lg.teams), None)


def _can_be_adjacent(first: RoundSlot, second: RoundSlot) -> bool:
    """Whether some day of each lands on consecutive calendar days."""
    return any(abs((a - b).days) == 1 for a in first.days for b in second.days)


def _conflicting_rounds(
    cp_model, problem: _Problem, placed, deadline, relax: bool = False, cover: bool = False
):
    """A small set of `(league, round)` whose placed fixtures Level 2 still
    cannot fit, found by dropping rounds one at a time.

    With `cover`, "cannot fit" also means "cannot give every exposed match a fallback".
    Runs without the per-pass diversity cap and with the Level 2 model the pass
    used (`relax`), so infeasibility is monotone in the rounds kept and the set
    is a conflict in every pass. If the time runs out, the set so far is
    returned: it is infeasible, just not minimal.
    """
    keep = sorted({(p.fixture.competition_id, p.fixture.round_index) for p in placed})
    for key in list(keep):
        if deadline - problem.meter.now() <= 0:
            break
        trial = [k for k in keep if k != key]
        subset = [p for p in placed if (p.fixture.competition_id, p.fixture.round_index) in trial]
        if not subset:
            continue
        built = _build_level_two(cp_model, problem, subset, [], relax=relax, cover=cover)
        for _, var in built.lost:
            built.model.Add(var == 0)
        solver = problem.meter.solver(
            cp_model, min(0.5, max(0.05, deadline - problem.meter.now())), problem.request.seed
        )
        if problem.meter.solve(solver, built.model) == cp_model.INFEASIBLE:
            keep = trial
    return keep


def _hint_level_one(level_one: _LevelOne, start: StartHints) -> None:
    """Hint the slot of each round the start holds and every pairing's orientation as generated
    (the model is built on the start's own pairings). Replaces the builder's hint at the planner's slots."""
    level_one.model.ClearHints()
    for (league, round_index, slot), var in level_one.x.items():
        if (league, round_index) in start.slot_of:
            level_one.model.AddHint(var, 1 if start.slot_of[(league, round_index)] == slot else 0)
    for var in level_one.orient.values():
        level_one.model.AddHint(var, 1)


def _complete_hint(cp_model, problem: _Problem, model, seed: int) -> bool:
    """Make `model`'s partial hint a whole solution and forbid anything its own pricing rates worse.

    Solves the model once with the hinted variables held (a fraction of a second), hints every
    variable at the value found, and bounds the objective by that solution's. The first solution
    of the real solve is then the hint, and it can only move to one at least as good in the
    model's own terms. False, leaving the model as it was, when the hint is not a point of the
    model (#128).
    """
    probe = problem.meter.solver(cp_model, problem.settings.min_pass_budget_s, seed)
    probe.parameters.num_search_workers = 1
    probe.parameters.fix_variables_to_their_hinted_value = True
    if problem.meter.solve(probe, model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return False
    values = list(probe.ResponseProto().solution)
    proto = model.Proto()
    objective = proto.objective
    held = sum(c * values[v] for v, c in zip(objective.vars, objective.coeffs, strict=True))
    model.ClearHints()
    proto.solution_hint.vars.extend(range(len(values)))
    proto.solution_hint.values.extend(values)
    bound = proto.constraints.add()
    bound.linear.vars.extend(objective.vars)
    bound.linear.coeffs.extend(objective.coeffs)
    bound.linear.domain.extend([-(2**62), held])
    return True


def _read_level_one(solver, level_one: _LevelOne, problem: _Problem) -> _LevelOneSolution:
    slot_of = {(c, r): s for (c, r, s), var in level_one.x.items() if solver.Value(var)}
    flipped = {key: not solver.Value(var) for key, var in level_one.orient.items()}
    return _LevelOneSolution(slot_of, flipped)


def _slot_plans(problem: _Problem, solution: _LevelOneSolution) -> dict[str, SlotPlan]:
    plans: dict[str, SlotPlan] = {}
    for lg in problem.leagues:
        chosen = [lg.slots[solution.slot_of[(lg.id, r)]] for r in range(lg.rounds)]
        # The planner's warnings are about its own slots; the ones chosen here get theirs below.
        plan = replace(lg.slot_plan, chosen=chosen, warnings=[])
        for round_index, slot in plan.clashing_rounds.items():
            teams = ", ".join(problem.world.team_label(t) for t in slot)
            plan.warnings.append(
                f"{problem.world.competition(lg.id).name}: round {round_index + 1} on "
                f"{short_date(chosen[round_index].default_day, problem.season.year)} clashes with "
                f"a hard cup or UEFA commitment for {teams}"
            )
        plans[lg.id] = plan
    return plans


# -- placing Level 1's result for Level 2 ---------------------------------------


def _place(problem: _Problem, solution: _LevelOneSolution):
    """Orient each fixture, attach its slot and the days Level 2 may choose.

    Returns `(placed, error)`; `error` names a fixture left with no day.
    """
    placed: list[_Placed] = []
    for lg in problem.leagues:
        for fixture in lg.plan.fixtures:
            oriented = _oriented(fixture, solution, lg)
            slot = lg.slots[solution.slot_of[(lg.id, fixture.round_index)]]
            days = list(problem.fixture_days(lg, oriented.home_team, oriented.away_team, slot))
            forced = _forced_day(problem, lg, oriented, slot)
            if forced is not None:
                days = [d for d in days if d == forced]
            if fixture.round_index == lg.rounds - 1:
                common = set(problem.common_days(lg, slot))
                days = [d for d in days if d in common]
            if not days:
                return [], (
                    f"no day for {oriented.home_team} v {oriented.away_team} in {lg.id} "
                    f"round {fixture.round_index + 1}"
                )
            venue = problem.world.team(oriented.home_team).home_venue
            placed.append(
                _Placed(
                    len(placed),
                    oriented,
                    lg,
                    venue,
                    slot,
                    days,
                    elsewhere=problem.grounds.by_day(oriented.home_team, venue, days),
                )
            )
    return placed, None


def _forced_day(problem: _Problem, lg: _League, fixture: Fixture, slot: RoundSlot) -> date | None:
    """The one day the hard pinned-date rules leave `fixture`, as oriented, in
    `slot`: a fixed requirement its home side hosts, else the round's TV-fixed
    date, else a full round's date."""
    season = problem.season

    def held(day: date) -> bool:
        return slot.contains(day) and day in slot.days

    for requirement in season.fixed_requirements:
        if (
            requirement.hard
            and requirement.competition == lg.id
            and requirement.home_team == fixture.home_team
            and held(requirement.date)
        ):
            return requirement.date
    return _fixed_round_dates(lg).get(fixture.round_index) or next(
        (
            q.date
            for q in season.full_round_requirements
            if q.hard and q.competition == lg.id and held(q.date)
        ),
        None,
    )


def _oriented(fixture: Fixture, solution: _LevelOneSolution, lg: _League) -> Fixture:
    if solution.flipped[(lg.id, frozenset((fixture.home_team, fixture.away_team)))]:
        return _flipped(fixture)
    return fixture


def _flipped(fixture: Fixture) -> Fixture:
    return fixture.model_copy(
        update={"home_team": fixture.away_team, "away_team": fixture.home_team}
    )


# -- level 2 --------------------------------------------------------------------


@dataclass
class _LevelTwo:
    model: object
    placed: list[_Placed]
    days: dict[int, dict[date, object]]
    assumptions: dict[str, object]
    counts: tuple[int, int] = (0, 0)
    # The objective's (coefficient, variable) terms, for a caller that bounds it.
    terms: list[tuple[int, object]] = field(default_factory=list)
    # (match key, variable) per exposed match: true when it is left without a fallback.
    lost: list[tuple[str, object]] = field(default_factory=list)


def _build_level_two(
    cp_model,
    problem: _Problem,
    placed: list[_Placed],
    previous_dates,
    relax: bool,
    banned: set[tuple[str, date]] | None = None,
    hint: dict[str, date] | None = None,
    extra=None,
    cover: bool = False,
):
    """`extra(model, flips, placed, days)` returns more objective terms, given each flip group's
    literal and each item's day variables."""
    model = cp_model.CpModel()
    world = problem.world
    season = problem.season
    settings, prices = problem.settings, problem.prices
    assumptions: dict[str, object] = {}

    def assume(name: str):
        if name not in assumptions:
            assumptions[name] = model.NewBoolVar(f"assume_{name}")
        return assumptions[name]

    days: dict[int, dict[date, object]] = {}
    flips: dict[object, object] = {}
    for item in placed:
        days[item.index] = {d: model.NewBoolVar(f"d_{item.index}_{d}") for d in item.days}
        if item.flip_group is None:
            model.AddExactlyOne(days[item.index].values())
        else:
            if item.flip_group not in flips:
                flips[item.flip_group] = model.NewBoolVar(f"flip_{len(flips)}")
                if hint is not None:
                    model.AddHint(flips[item.flip_group], 0)
            flipped = flips[item.flip_group]
            on = flipped if item.orientation else flipped.Not()
            model.Add(sum(days[item.index].values()) == 1).OnlyEnforceIf(on)
            model.Add(sum(days[item.index].values()) == 0).OnlyEnforceIf(on.Not())
        # A match whose hinted day the model does not offer is left to the solver (#128).
        hinted = hint is not None and hint.get(item.key) in days[item.index]
        for d, var in days[item.index].items():
            if banned and (item.key, d) in banned:
                model.Add(var == 0)
            if hinted:
                model.AddHint(var, 1 if hint.get(item.key) == d else 0)

    # The final round of a league shares one date.
    for lg in problem.leagues:
        last = [p for p in placed if p.league is lg and p.fixture.round_index == lg.rounds - 1]
        if len(last) < 2:
            continue
        shared = {d: model.NewBoolVar(f"final_{lg.id}_{d}") for d in sorted(last[0].slot.days)}
        model.AddExactlyOne(shared.values())
        for item in last:
            for d, var in days[item.index].items():
                model.Add(var == shared[d]) if d in shared else model.Add(var == 0)
            for d, flag in shared.items():
                if d not in days[item.index]:
                    model.Add(flag == 0)

    team_on_date: dict[tuple[str, date], list[object]] = defaultdict(list)
    home_on_date: dict[tuple[str, date], list[object]] = defaultdict(list)
    venue_on_date: dict[tuple[str, date], list[object]] = defaultdict(list)
    owner: dict[int, int] = {}
    for item in placed:
        for d, var in days[item.index].items():
            team_on_date[(item.fixture.home_team, d)].append(var)
            team_on_date[(item.fixture.away_team, d)].append(var)
            home_on_date[(item.fixture.home_team, d)].append(var)
            venue_on_date[(item.venue_on(d), d)].append(var)
            owner[id(var)] = item.index

    venue_lit = assume("venue_double_booking")
    for vars_ in venue_on_date.values():
        if len({owner[id(v)] for v in vars_}) > 1:
            model.Add(sum(vars_) <= 1).OnlyEnforceIf(venue_lit)

    rest_lit = assume("min_rest_days")
    minimum_by_team: dict[str, int] = {}
    for plan in problem.planned:
        for team_id in plan.competition.teams:
            minimum_by_team[team_id] = max(
                minimum_by_team.get(team_id, 0), plan.competition.min_gap_days
            )
    dates_by_team: dict[str, list[date]] = defaultdict(list)
    for team_id, day in team_on_date:
        dates_by_team[team_id].append(day)

    relax_terms: list[tuple[int, object]] = []
    for team_id, team_days in dates_by_team.items():
        minimum = minimum_by_team.get(team_id, 1)
        for start in sorted(set(team_days)):
            window = [
                v
                for offset in range(minimum)
                for v in team_on_date.get((team_id, start + timedelta(days=offset)), [])
            ]
            if len({owner[id(v)] for v in window}) <= 1:
                continue
            if relax:
                ok = model.NewBoolVar(f"restok_{team_id}_{start}")
                model.Add(sum(window) <= 1).OnlyEnforceIf(ok)
                relax_terms.append((_scaled(settings.min_rest_relax_price), ok))
            else:
                model.Add(sum(window) <= 1).OnlyEnforceIf(rest_lit)

    club_lit = assume("club_home_clash")
    for club in world.dual_clubs():
        team_ids = [t.id for t in club.teams]
        club_days: set[date] = set()
        for team_id in team_ids:
            club_days |= {d for (t, d) in home_on_date if t == team_id}
        for d in sorted(club_days):
            vars_ = [v for t in team_ids for v in home_on_date.get((t, d), [])]
            if len({owner[id(v)] for v in vars_}) > 1:
                model.Add(sum(vars_) <= 1).OnlyEnforceIf(club_lit)

    # At most N matches of one round per weekday (#15).
    quota_vars: dict[tuple[str, int, str], list[object]] = defaultdict(list)
    for item in placed:
        competition = item.league.plan.competition
        if item.fixture.round_index in competition.day_quota_exempt_rounds:
            continue
        for d, var in days[item.index].items():
            weekday = WEEKDAYS[d.weekday()]
            if weekday in competition.day_quota:
                quota_vars[(competition.id, item.fixture.round_index, weekday)].append(var)
    for (competition_id, _, weekday), vars_ in quota_vars.items():
        model.Add(
            sum(vars_) <= problem.by_id[competition_id].plan.competition.day_quota[weekday]
        ).OnlyEnforceIf(assume("round_day_quota"))

    # -- objective --------------------------------------------------------------
    terms: list[tuple[int, object]] = []
    competitions = {p.competition.id: p.competition for p in problem.planned}
    for item in placed:
        competition = competitions[item.fixture.competition_id]
        wanted = WEEKDAYS.index(competition.preferred_weekday)
        weekday_weight = prices.competition("preferred_weekday", competition)
        venue_weight = prices.competition("soft_venue_preference", competition)
        discouraged = season.discouraged_dates_for(competition)
        for d, var in days[item.index].items():
            if d.weekday() == wanted:
                terms.append((_scaled(weekday_weight), var))
            if d in discouraged:
                terms.append((-_scaled(venue_weight), var))

    risk = prices.rule("higher_risk_match_day")
    for item in placed if risk else ():
        competition = competitions[item.fixture.competition_id]
        weight = prices.competition("higher_risk_match_day", competition)
        for d, var in days[item.index].items():
            if risk.avoided(item.fixture.home_team, item.fixture.away_team, d):
                terms.append((-_scaled(weight), var))

    _price_off_days(cp_model, problem, model, placed, days, terms)

    # Same price scale as the scorer's `expected_disruption`, so a day near a
    # commitment the team only maybe reaches is steered away from (#8).
    contingent_weight = prices.base("expected_disruption")
    for item in placed:
        teams = (item.fixture.home_team, item.fixture.away_team)
        if _no_escape(problem.commitments, teams, list(days[item.index])):
            for d, var in days[item.index].items():
                if _exposed(problem.commitments, teams, d):
                    terms.append((-_scaled(settings.no_escape_price), var))
        for team_id in teams:
            for commitment in problem.commitments.contingent_for(team_id):
                for d, var in days[item.index].items():
                    shortfall = commitment.min_rest_days - (abs((d - commitment.date).days) - 1)
                    if shortfall > 0:
                        # The flat part keeps exposed days rare: the more days
                        # an exposed match has, the likelier it has a fallback (#9).
                        penalty = contingent_weight * (
                            shortfall * commitment.reached_probability + settings.exposed_day_price
                        )
                        terms.append((-_scaled(penalty), var))

    between = prices.rule("home_between_european_legs")
    for tie in between.ties if between else ():
        for (team_id, d), vars_ in home_on_date.items():
            if team_id == tie.team_id and tie.between(d):
                reward = _scaled(between.reward(tie))
                terms.extend((reward, v) for v in vars_)

    for club in world.dual_clubs():
        seniors = [t.id for t in club.teams if t.level == "senior"]
        weight = prices.teams_max("consecutive_home_days", seniors)
        for i, team_a in enumerate(seniors if weight else ()):
            for team_b in seniors[i + 1 :]:
                for (team_id, d), vars_a in list(home_on_date.items()):
                    if team_id != team_a:
                        continue
                    for other_day in (d + _ONE_DAY, d - _ONE_DAY):
                        vars_b = home_on_date.get((team_b, other_day))
                        if not vars_b:
                            continue
                        pair = model.NewBoolVar(f"chd_{team_a}_{team_b}_{d}_{other_day}")
                        model.Add(sum(vars_a) >= 1).OnlyEnforceIf(pair)
                        model.Add(sum(vars_b) >= 1).OnlyEnforceIf(pair)
                        terms.append((_scaled(weight), pair))

    # Rest comfort is graduated, not a threshold: a window of L days with at
    # most one match is the analogue of L-1 rest days, and summing a bonus over
    # every length from minimum+1 to comfortable gives the scorer's penalty up
    # to a constant.
    for team_id, team_days in dates_by_team.items():
        comfortable = _comfort_for(problem.planned, team_id)
        minimum = minimum_by_team.get(team_id, 1)
        if comfortable <= minimum:
            continue
        weight = prices.team("rest_comfort", team_id)
        for length in range(minimum + 1, comfortable + 1):
            for start in sorted(set(team_days)):
                window = [
                    v
                    for offset in range(length)
                    for v in team_on_date.get((team_id, start + timedelta(days=offset)), [])
                ]
                if len({owner[id(v)] for v in window}) <= 1:
                    continue
                clear = model.NewBoolVar(f"comfort_{team_id}_{start}_{length}")
                model.Add(sum(window) <= 1).OnlyEnforceIf(clear)
                terms.append((_scaled(weight), clear))

    replan = problem.request.replan
    if replan is not None:
        for item in placed:
            old = replan.reference_dates.get(item.key)
            if item.key not in replan.pinned_keys and old in days[item.index]:
                terms.append((_scaled(prices.base("schedule_stability")), days[item.index][old]))

    edge = prices.rule("grass_season_edge")
    for item in placed:
        weight = prices.team("grass_season_edge", item.fixture.home_team)
        if not weight:
            continue
        for d, var in days[item.index].items():
            venue = world.venue(item.venue_on(d))
            if venue.surface != "grass":
                continue
            outside = edge.days_outside_window(d, venue.lat)
            if outside:
                terms.append((-_scaled(weight * outside / 7), var))

    preferred = prices.rule("fixed_requirement_preferred")
    for requirement in preferred.requirements if preferred else ():
        for item in placed:
            if (item.fixture.home_team, item.fixture.competition_id) == (
                requirement.home_team,
                requirement.competition,
            ):
                if requirement.date in days[item.index]:
                    terms.append((_scaled(requirement.weight), days[item.index][requirement.date]))

    rivalry = prices.rule("rivalry_fixture_on_date")
    for fixture in rivalry.fixtures if rivalry else ():
        sides = rivalry.sides(fixture)
        for item in placed:
            if (item.fixture.competition_id, item.fixture.home_team, item.fixture.away_team) == (
                fixture.competition,
                *sides,
            ):
                if fixture.date in days[item.index]:
                    terms.append((_scaled(fixture.weight), days[item.index][fixture.date]))

    for earlier in previous_dates:
        same = [
            days[item.index][earlier[item.key]]
            for item in placed
            if item.key in earlier and earlier[item.key] in days[item.index]
        ]
        if same:
            model.Add(
                sum(same) <= int(len(same) * problem.settings.slot_reuse_share)
            ).OnlyEnforceIf(assume(_DIVERSITY))

    lost: list[tuple[str, object]] = []
    if cover:
        lost = add_fallbacks(model, problem.coverage, placed, days)
        price = _scaled(settings.uncovered_price)
        terms.extend((-price, var) for _, var in lost)

    if extra is not None:
        terms.extend(extra(model, flips, placed, days))
    model.Maximize(sum(coefficient * var for coefficient, var in terms + relax_terms))
    for literal in assumptions.values():
        model.AddAssumption(literal)

    proto = model.Proto()
    return _LevelTwo(
        model,
        placed,
        days,
        assumptions,
        counts=(len(proto.variables), len(proto.constraints)),
        terms=terms + relax_terms,
        lost=lost,
    )


def _price_off_days(cp_model, problem: _Problem, model, placed, days, terms) -> None:
    """A round's free off-day matches under `preferred_weekday`, and the
    `off_day_layout` bonus (#249)."""
    competitions = {p.competition.id: p.competition for p in problem.planned}
    rounds: dict[tuple[str, int], list] = defaultdict(list)
    for item in placed:
        competition = competitions[item.fixture.competition_id]
        if (
            competition.round_layout is not None
            and competition.round_layout.off_days
            and not item.moved
            and item.fixture.round_index != competition.rounds - 1
        ):
            rounds[(competition.id, item.fixture.round_index)].append(item)

    for (competition_id, round_index), items in rounds.items():
        competition = competitions[competition_id]
        layout = competition.round_layout
        allowed = layout.off_day_matches
        preferred = WEEKDAYS.index(competition.preferred_weekday)
        off_days = [WEEKDAYS.index(d) for d in layout.off_days]
        main = [v for i in items for d, v in days[i.index].items() if d.weekday() == preferred]
        off = {
            w: [v for i in items for d, v in days[i.index].items() if d.weekday() == w]
            for w in off_days
        }
        every_off = [v for vars_ in off.values() for v in vars_]
        if not main or not every_off or not allowed:
            continue
        name = f"{competition_id}_{round_index}"
        # ALNS places both orientations of a flippable pair; one of them plays.
        playing = len({i.index if i.flip_group is None else i.flip_group for i in items})

        weight = problem.prices.competition("preferred_weekday", competition)
        if weight:
            has_main = model.NewBoolVar(f"main_{name}")
            model.Add(sum(main) >= 1).OnlyEnforceIf(has_main)
            free = model.NewIntVar(0, allowed, f"free_{name}")
            model.Add(free <= sum(every_off))
            model.Add(free <= allowed * has_main)
            terms.append((_scaled(weight), free))

        bonus = problem.prices.competition("off_day_layout", competition)
        spread = min(len(off_days), allowed)
        if bonus and sum(1 for vars_ in off.values() if vars_) >= spread:
            earned = model.NewBoolVar(f"offday_{name}")
            model.Add(sum(every_off) == allowed).OnlyEnforceIf(earned)
            model.Add(sum(every_off) + sum(main) == playing).OnlyEnforceIf(earned)
            model.Add(sum(main) >= 1).OnlyEnforceIf(earned)
            used = []
            for weekday, vars_ in off.items():
                on = model.NewBoolVar(f"offday_{name}_{weekday}")
                model.Add(sum(vars_) >= 1).OnlyEnforceIf(on)
                used.append(on)
            model.Add(sum(used) >= spread).OnlyEnforceIf(earned)
            terms.append((_scaled(bonus), earned))


def _extract(
    solver,
    placed: list[_Placed],
    days,
    grounds: Grounds | None = None,
    published: dict[str, date] | None = None,
) -> list[Match]:
    """The solved schedule. The model takes each ground from the day alone; a
    paired ground is settled here, in a revision (`published` set) only where one
    of its two matches left its published day (#261)."""
    matches: list[Match] = []
    for item in placed:
        chosen = next((d for d, var in days[item.index].items() if solver.Value(var)), None)
        if chosen is None:
            continue
        f = item.fixture
        matches.append(
            Match(
                competition_id=f.competition_id,
                home_team=f.home_team,
                away_team=f.away_team,
                leg=f.leg,
                round_index=f.round_index,
                date=chosen,
                venue=item.venue_on(chosen),
                moved=item.moved,
            )
        )
    if grounds is None:
        return matches
    if published is None:
        return grounds.settle(matches)
    changed = {i for i, m in enumerate(matches) if published.get(m.key) != m.date}
    return grounds.settle(matches, changed)


# -- infeasibility reports -------------------------------------------------------


def _slot_shortage(problem: _Problem) -> list[str]:
    """Notes when a league has fewer usable slots than rounds, naming what closes them."""
    notes: list[str] = []
    for lg in problem.leagues:
        usable = max_compatible_slots(lg.slots, lg.gap)
        if usable >= lg.rounds:
            continue
        notes.append(
            f"{problem.world.competition(lg.id).name}: {usable} usable round slots for "
            f"{lg.rounds} rounds — {len(lg.closed)} of {len(lg.slot_plan.candidates)} "
            f"candidate slots are closed by the frame"
        )
        notes.extend(_closed_slot_lines(problem, lg))
    return notes


def _over_allowance_notes(problem: _Problem) -> list[Note]:
    return [
        info(
            f"{problem.world.competition(lg.id).name}: {lg.over_allowance} slots hold more than "
            f"{CONTINGENT_FREE_TEAMS} teams with a contingent commitment but the others cannot "
            f"fit {lg.rounds} rounds, so they stay open at a cost"
        )
        for lg in problem.leagues
        if lg.over_allowance
    ]


def _dropped_slot_notes(problem: _Problem) -> list[Note]:
    return [
        info(
            f"{problem.world.competition(lg.id).name}: {len(lg.dropped)} slot(s) left out for "
            f"holding more than {CONTINGENT_FREE_TEAMS} teams with a contingent commitment: "
            + "; ".join(_dropped_slot_lines(lg))
        )
        for lg in problem.filtered
    ]


def _dropped_slot_lines(lg: _League) -> list[str]:
    lines = [f"{_span(s)} ({s.contingent_clashes} clashes)" for s in lg.dropped[:_MAX_LISTED]]
    if len(lg.dropped) > _MAX_LISTED:
        lines.append(f"...and {len(lg.dropped) - _MAX_LISTED} more")
    return lines


def _closed_slot_lines(problem: _Problem, lg: _League) -> list[str]:
    lines = []
    for slot, reasons in list(lg.closed.items())[:_MAX_LISTED]:
        lines.append(f"  {lg.id} slot {_span(slot)} closed: " + " | ".join(reasons[:3]))
    if len(lg.closed) > _MAX_LISTED:
        lines.append(f"  ...and {len(lg.closed) - _MAX_LISTED} more closed slots in {lg.id}")
    return lines


def _span(slot: RoundSlot) -> str:
    if slot.start == slot.end:
        return f"{slot.start:%a %d %b}"
    return f"{slot.start:%a %d %b}-{slot.end:%a %d %b}"


def _level_one_report(problem, solver, status, culprits, cp_model, pass_index) -> list[str]:
    if status != cp_model.INFEASIBLE:
        return [f"pass {pass_index}: level 1 returned {solver.StatusName(status)}"]
    lines = [
        f"pass {pass_index}: infeasible at level 1 (rounds -> slots) — the conflict involves "
        + (", ".join(sorted(culprits)) if culprits else "rules the solver could not isolate")
    ]
    for name in sorted(culprits):
        lines.extend(_describe_culprit(problem, name))
    closed = [lg for lg in problem.leagues if lg.closed]
    if closed:
        lines.append("  slots the frame closed to a league (no clear day for some team):")
        for lg in closed:
            lines.extend(_closed_slot_lines(problem, lg))
    for lg in problem.filtered:
        lines.append(
            f"  slots left out of {lg.id} for holding too many contingent clashes: "
            + "; ".join(_dropped_slot_lines(lg))
        )
    return lines


def _describe_culprit(problem: _Problem, name: str) -> list[str]:
    family, _, ident = name.partition(":")
    if family == "fixed_requirement":
        req = next((r for r in problem.season.fixed_requirements if r.id == ident), None)
        if req:
            return [
                f"  {name}: {problem.world.team_label(req.home_team)} home on {req.date} "
                f"({req.reason or req.id})"
            ]
    if family == "full_round_requirement":
        req = next((r for r in problem.season.full_round_requirements if r.id == ident), None)
        if req:
            return [f"  {name}: every {req.competition} team plays on {req.date}"]
    if family == "fixed_round_date":
        competition_id, _, round_number = ident.rpartition(":")
        lg = problem.by_id.get(competition_id)
        if lg is not None:
            day = _fixed_round_dates(lg).get(int(round_number) - 1)
            return [f"  {name}: {competition_id} round {round_number} is fixed to {day}"]
    return []


def _fixed_round_dates(lg: _League) -> dict[int, date]:
    """Round index -> the date a TV pick fixes that round to (#15)."""
    return {f.round - 1: f.date for f in lg.plan.competition.fixed_round_dates}


def _culprits(solver, status, assumptions, cp_model) -> list[str]:
    """The rules the solver names as responsible for an INFEASIBLE result."""
    if status != cp_model.INFEASIBLE:
        return []
    try:
        core = set(solver.SufficientAssumptionsForInfeasibility())
        return [name for name, literal in assumptions.items() if literal.Index() in core]
    except Exception:  # pragma: no cover - depends on solver build
        return []


# -- shared helpers ---------------------------------------------------------------


def _with_detail(ctx):
    from ..scoring.base import EvalContext

    return EvalContext(
        world=ctx.world,
        season=ctx.season,
        travel=ctx.travel,
        detail=True,
        away_pairing_max_hours=ctx.away_pairing_max_hours,
    )


def _commitment_clear(window: list[date], fixture, commitments: CommitmentSet) -> list[date]:
    """Drop candidate dates within rest of either side's hard commitment;
    contingent ones stay in the domain and are scored instead."""
    return [
        day
        for day in window
        if not commitments.blocked(fixture.home_team, day)
        and not commitments.blocked(fixture.away_team, day)
    ]


def _exposed(commitments: CommitmentSet, teams, day: date) -> bool:
    return any(c.clashes(day) for t in teams for c in commitments.contingent_for(t))


def _no_escape(commitments: CommitmentSet, teams, days: list[date]) -> bool:
    """Whether every day of the slot is near a commitment a team only maybe
    reaches: a match there has no same-slot fallback (#9)."""
    return all(_exposed(commitments, teams, d) for d in days)


def _scaled(weight: float) -> int:
    """CP-SAT wants integer coefficients; scale to keep one decimal place."""
    return int(round(weight * 10))


def _comfort_for(planned, team_id: str) -> int:
    for plan in planned:
        if team_id in plan.competition.teams:
            return plan.competition.comfortable_gap_days
    return 0


__all__ = ["CpSatScheduler"]
