#!/usr/bin/env python3
"""Terminliste — season scheduling for related football leagues.

    python cli.py validate                       # data integrity, no solving
    python cli.py rules --season 2027            # every rule and its configured value
    python cli.py generate --season 2026          # solve and write a report
    python cli.py generate --season 2026 --from-schedule schedules/2026.json \\
        --freeze-before 2026-08-15 --outcomes results.yml   # re-plan, past rounds frozen
    python cli.py score my_schedule.csv --season 2026
                                                   # score a real/proposed schedule
    python cli.py render site/2027/2027.json --season 2027 --out out/
                                                   # draw a stored schedule again, no solving
    python cli.py explain schedules/2026.json      # score breakdown in the terminal
    python cli.py explain schedules/2026.json --scenarios 200
                                                   # ...plus robustness to cup/UEFA outcomes
    python cli.py refresh-reference-data           # diff data/*.yml against a live API
    python cli.py refresh-travel-times             # fetch real ground travel times

`--season` defaults to the newest file in data/seasons/.
`validate` and `score` need no solver and run in well under a second.
`generate` runs the local-search solver by default (`--solver cpsat` needs
OR-Tools installed). `refresh-reference-data` and `refresh-travel-times` are
the only commands that touch the network, and only to read — the first never
rewrites `data/*.yml`; the second regenerates `data/travel_times.yml` (with a
raw-response scratch cache in the gitignored `data/.refdata_cache/`). See
`terminliste/refdata/refresh.py` and `terminliste/refdata/travel_refresh.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_ROOT = PROJECT_ROOT / "data"
SCHEDULES_ROOT = PROJECT_ROOT / "schedules"
BASELINE_SOURCES = PROJECT_ROOT / "baselines" / "sources"

sys.path.insert(0, str(PROJECT_ROOT))

from terminliste.alternatives import find_move_alternatives  # noqa: E402
from terminliste.baseline import (  # noqa: E402
    BASELINE_SOLVER,
    BaselineError,
    PublishedList,
    discover_baselines,
    evaluate_baseline,
    rearranged_beside,
)
from terminliste.contingency import plan_for  # noqa: E402
from terminliste.external_schedule import (  # noqa: E402
    ExternalScheduleError,
    drop_round_rules,
    load_schedule,
)
from terminliste.frame import build_season_frame  # noqa: E402
from terminliste.model.calendar import build_calendar, calendars_by_competition  # noqa: E402
from terminliste.model.loader import DataError, load_world  # noqa: E402
from terminliste.model.schema import Match  # noqa: E402
from terminliste.model.travel import ApiTravelModel  # noqa: E402
from terminliste.refdata import refresh_competition, refresh_travel_times  # noqa: E402
from terminliste.refdata.client import FREE_TIER_TEAM_CAP  # noqa: E402
from terminliste.replan import (  # noqa: E402
    ReplanError,
    affected_teams,
    build_replan_spec,
    check_frozen,
    diff_schedules,
    settle_frame,
)
from terminliste.report.render import render_report, write_json  # noqa: E402
from terminliste.report.wording import Wording, percent  # noqa: E402
from terminliste.rounds.cup_schedule import CupSchedulingError  # noqa: E402
from terminliste.rounds.european_schedule import (  # noqa: E402
    EuropeanCascadeError,
    build_main_tournament_rounds_for_display,
    resolve_all_legs,
    teams_reaching,
)
from terminliste.rounds.known_outcomes import KnownOutcomeError  # noqa: E402
from terminliste.scenarios import evaluate_robustness  # noqa: E402
from terminliste.scoring.base import EvalContext, Score, evaluate  # noqa: E402
from terminliste.scoring.registry import build_constraints, rule_name  # noqa: E402
from terminliste.scoring.rule_list import build_rule_list, format_rule_list  # noqa: E402
from terminliste.slot_planner import (  # noqa: E402
    SlotPlan,
    SlotPlanningError,
    plan_slots,
    search_space_log10,
    slot_table_lines,
)
from terminliste.solvers import (  # noqa: E402
    Candidate,
    CpSatSettings,
    ProgressUpdate,
    SearchStats,
    SolveRequest,
    SolverResult,
    get_scheduler,
    parse_solver_names,
    parse_top_n,
    solve_many,
)
from terminliste.stored import (  # noqa: E402
    StoredScheduleError,
    read_stored,
    restore_slot_plans,
)

# TheSportsDB's league-name string per competition, as `search_all_leagues.php`
# lists them for Norway (the women's league is "Norway Toppserien", not
# "Norwegian Toppserien", which returns no teams) (#103).
# Keyed by competition id without its season suffix.
API_LEAGUE_NAMES = {
    "eliteserien": "Norwegian Eliteserien",
    "toppserien": "Norway Toppserien",
}


def cmd_validate(args: argparse.Namespace) -> int:
    """Check every data file; `--season` narrows only the summary."""
    try:
        world = load_world(DATA_ROOT)
        if args.season:
            world = world.for_season(args.season)
    except DataError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print(
        f"OK: {len(world.venues)} venues, {len(world.clubs)} clubs, {len(world.teams)} teams, "
        f"{len(world.competitions)} competitions, {len(world.seasons)} season(s)."
    )
    dual = world.dual_clubs()
    print(f"     {len(dual)} dual clubs: {', '.join(c.name for c in dual)}")
    for competition in world.competitions.values():
        if competition.format == "cup":
            print(
                f"     {competition.name}: {competition.team_count} teams entered, "
                f"{competition.rounds} rounds tracked (forced/windowed dates, pairings TBD), "
                f"movable={competition.movable}"
            )
        elif competition.format == "european":
            if competition.is_main_tournament:
                print(
                    f"     {competition.name}: main tournament, {competition.rounds} rounds "
                    f"tracked, movable={competition.movable}"
                )
            else:
                print(
                    f"     {competition.name}: {competition.team_count} teams entered, "
                    f"{competition.rounds} rounds tracked, movable={competition.movable}"
                )
        else:
            print(
                f"     {competition.name}: {competition.team_count} teams, "
                f"{competition.rounds} rounds, {competition.total_matches} matches, "
                f"movable={competition.movable}"
            )

    for season_id, season in world.seasons.items():
        # Every season, so slot planning below checks each one's capacity.
        season_world = world.for_season(season_id)
        try:
            frame, frame_warnings = build_season_frame(season_world, season)
        except (CupSchedulingError, EuropeanCascadeError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        if season.cup_competitions or season.european_competitions:
            print(
                f"     Commitments: hard from reach probability >= "
                f"{season.contingency_policy.hard_threshold:g} (contingency_policy.hard_threshold)"
            )
            for schedule in frame.cup_schedules:
                print(f"     {schedule.competition_name} resolves cleanly:")
                for placement in schedule.rounds:
                    span = (
                        f"{placement.earliest_date}"
                        if placement.spread_days == 0
                        else f"{placement.earliest_date} – {placement.latest_date}"
                    )
                    print(f"       {placement.round_name}: {span}")
            if frame.uefa_weeks:
                print("     UEFA weeks:")
            for week in frame.uefa_weeks:
                teams = ", ".join(
                    season_world.team_label(t) + ("" if t in week.hard_teams else " (if reached)")
                    for t in week.teams
                )
                print(f"       {week.date} {week.weekday[:3]} {week.label}: {teams}")
            for warning in frame_warnings:
                print(f"     ⚠ {warning}")

        leagues = [season_world.competition(c) for c in season.competitions]
        try:
            plans = plan_slots(
                season_world, season, leagues, build_calendar(season_world, season), frame
            )
        except SlotPlanningError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        print(f"     Round slots, season {season.id}:")
        for plan in plans.values():
            kinds = _slot_kind_counts(plan)
            print(
                f"       {plan.competition_id}: {len(plan.candidates)} slots ({kinds}) "
                f"for {plan.rounds} rounds"
            )
    return 0


def _slot_kind_counts(plan: SlotPlan) -> str:
    counts: dict[str, int] = {}
    for slot in plan.candidates:
        counts[slot.kind] = counts.get(slot.kind, 0) + 1
    summary = ", ".join(f"{n} {kind}" for kind, n in counts.items())
    if plan.overlapping:
        summary += f"; {plan.overlapping} overlap a weekend"
    return summary


def _print_slot_plans(world, season, competitions, plans: dict[str, SlotPlan]) -> None:
    """The slot table and search-space size for each league."""
    by_competition = calendars_by_competition(build_calendar(world, season), competitions)
    for competition in competitions:
        plan = plans[competition.id]
        calendar = by_competition[competition.id]
        print(
            f"\n{competition.name}: {plan.rounds} rounds in {len(plan.candidates)} candidate "
            f"slots ({_slot_kind_counts(plan)})"
        )
        for line in slot_table_lines(plan, world.team_label):
            print(f"  {line}")
        print(
            f"  Search space: {plan.combinations:,} ways to pick compatible slots; per-match dates "
            f"~10^{search_space_log10(plan, competition, calendar):.0f} "
            f"within the slots' own days"
        )
        for warning in plan.warnings:
            print(f"  ⚠ {warning}")


def cmd_rules(args: argparse.Namespace) -> int:
    world, season = _season_world_or_exit(args.season)
    try:
        rules = build_rule_list(world, season)
    except (CupSchedulingError, EuropeanCascadeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(format_rule_list(rules), end="")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    world, season = _season_world_or_exit(args.season)
    competitions = [world.competition(c) for c in season.competitions]
    outcomes = _load_outcomes_or_exit(args.outcomes)
    frame, frame_warnings = _build_frame_or_exit(world, season, outcomes)
    # Found before solving so a broken sidecar is reported early; scored only after it.
    baselines = _find_baselines(season.id) if args.with_baseline else []
    replan = _replan_or_exit(world, competitions, args)
    if replan is not None:
        if (Path(args.out) / f"{season.id}.json").resolve() == Path(args.from_schedule).resolve():
            print(
                f"FAIL: the result would overwrite {args.from_schedule}, the schedule being "
                "revised; pass --out with another folder.",
                file=sys.stderr,
            )
            return 1
        # What is already over constrains nothing; the unsettled frame stays
        # for the diff.
        planning_frame = settle_frame(frame, replan.freeze_before)
        if outcomes:
            # Only what the results touch may move.
            unresolved = settle_frame(_build_frame_or_exit(world, season)[0], replan.freeze_before)
            replan = replan.with_movable_teams(
                affected_teams(unresolved.commitments, planning_frame.commitments)
            )
    else:
        planning_frame = frame
    cup_schedules, commitments = planning_frame.cup_schedules, planning_frame.commitments
    constraints = build_constraints(
        world,
        season,
        competitions,
        commitments,
        reference=replan.reference_dates if replan else None,
        frozen=replan.frozen_keys if replan else frozenset(),
        earliest=replan.freeze_before if replan else None,
    )
    travel = ApiTravelModel(world)
    ctx = EvalContext(world=world, season=season, travel=travel)

    try:
        slot_plans = plan_slots(
            world,
            season,
            competitions,
            build_calendar(world, season),
            planning_frame,
            replan.round_dates() if replan else None,
        )
    except SlotPlanningError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    _print_slot_plans(world, season, competitions, slot_plans)

    try:
        solver_names = parse_solver_names(args.solver)
        keep = parse_top_n(args.top_n, solver_names)
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    # Terminal only (espenhk/espenhk-hobby-projects#34): piped output would fill a CI log with
    # carriage-return updates that mean nothing once flattened to lines.
    live = sys.stdout.isatty()
    request = SolveRequest(
        world=world,
        season=season,
        competitions=competitions,
        cup_schedules=cup_schedules,
        commitments=commitments,
        frame=planning_frame,
        slot_plans=slot_plans,
        replan=replan,
        constraints=constraints,
        ctx=ctx,
        seed=args.seed,
        time_budget_s=args.time_budget,
        iterations=args.iterations,
        relax_min_rest=args.relax_min_rest,
        progress=_print_progress if live else None,
    )

    annealing = any(n.startswith("local") or n == "alns" for n in solver_names)
    if args.deterministic and args.iterations is None and annealing:
        print(
            "FAIL: --deterministic only makes cpsat reproducible; the local and alns solvers need "
            "--iterations N for a reproducible run. Give --iterations, or drop them from --solver.",
            file=sys.stderr,
        )
        return 1

    # `--restarts` tunes local search only; `--workers` both (parallel restarts, CP-SAT threads).
    overrides = {
        "local": {
            **({"restarts": args.restarts} if args.restarts is not None else {}),
            **({"workers": args.workers} if args.workers is not None else {}),
        },
        "cpsat": {
            **({"workers": args.workers} if args.workers is not None else {}),
            **({"deterministic": True} if args.deterministic else {}),
        },
        "local+cpsat": {
            **({"restarts": args.restarts} if args.restarts is not None else {}),
            **({"workers": args.workers} if args.workers is not None else {}),
        },
        "alns": {
            **({"restarts": args.restarts} if args.restarts is not None else {}),
            **({"workers": args.workers} if args.workers is not None else {}),
        },
    }

    def make_scheduler(name: str):
        return get_scheduler(name, overrides[name])

    announced = False

    def announce(scheduler) -> None:
        nonlocal announced
        if args.iterations is not None:
            budget = (
                f"{args.iterations:,} iterations = {args.iterations * CpSatSettings().deterministic_seconds_per_iteration:g} deterministic s"
                if scheduler.name == "cpsat"
                else f"{args.iterations:,} iterations"
            )
        elif scheduler.name == "cpsat" and args.deterministic:
            budget = f"{args.time_budget:.0f} deterministic s"
        else:
            budget = f"{args.time_budget:.0f}s"
        print(f"\nSolving with {scheduler.name} (budget {budget}, seed {args.seed})...")
        if not announced:
            announced = True
            for warning in frame_warnings:
                print(f"  ⚠ {warning}")

    try:
        result = solve_many(solver_names, request, make_scheduler, announce, keep)
    except (RuntimeError, ValueError) as exc:
        if live:
            print()
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if live:
        print()  # leave the last progress line intact rather than overwriting it

    result.base_seed = args.seed
    result.requested_iterations = args.iterations

    if not result.candidates:
        print("FAIL: solver produced no candidates.", file=sys.stderr)
        for note in result.notes:
            print(f"  - {note}", file=sys.stderr)
        return 1

    if replan is not None:
        try:
            _finish_replan(world, season, competitions, frame, replan, result)
        except RuntimeError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1

    _analyse_options(
        world,
        season,
        competitions,
        planning_frame,
        constraints,
        ctx,
        result.candidates,
        args.scenarios,
        args.seed,
        frozen=replan.frozen_keys if replan else frozenset(),
        earliest=replan.freeze_before if replan else None,
    )
    published = _published_lists(baselines, world)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{season.id}.html"
    json_path = out_dir / f"{season.id}.json"

    european_competitions, resolved_legs = _european_report_data(world, season, planning_frame)
    render_report(
        world,
        season,
        result,
        html_path,
        warnings=frame_warnings,
        cup_schedules=frame.cup_schedules,
        european_competitions=european_competitions,
        resolved_legs=resolved_legs,
        json_name=json_path.name,
        commitments=commitments,
        published=published,
        scorer=_scorer(world, season, constraints),
    )
    write_json(
        result,
        json_path,
        replan.locked_keys if replan else frozenset(),
        season.id,
        published=published,
    )

    _print_summary(result)
    for entry in published:
        score = entry.candidate.score
        print(
            f"  {entry.candidate.label}: {score.points:.0f}/100 "
            f"({score.hard_violations} hard violations; comparison only, not ranked)"
        )
    if replan is not None and result.best is not None and result.best.replan is not None:
        print(f"\nRevision of {args.from_schedule}:")
        for line in result.best.replan.summary_lines(world, season.year):
            print(f"  {line}")
    print(f"\nWrote {html_path} and {json_path}")
    if args.require_feasible and not result.best.score.feasible:
        print("FAIL: the best option does not satisfy every hard rule.", file=sys.stderr)
        return 2
    return 0


def _analyse_options(
    world,
    season,
    competitions,
    frame,
    constraints,
    ctx,
    candidates,
    scenarios: int,
    seed: int,
    frozen: frozenset[str] = frozenset(),
    earliest: date | None = None,
) -> None:
    """Attach each option's move alternatives and, with `scenarios`, its robustness."""
    # After the search, on each finished option: a moved match would narrow the moves.
    started = time.perf_counter()
    for candidate in candidates:
        candidate.move_alternatives = find_move_alternatives(
            world,
            season,
            competitions,
            frame.commitments,
            constraints,
            ctx,
            candidate.matches,
            frozen=frozen,
            earliest=earliest,
        )
    if any(c.move_alternatives for c in candidates):
        print(f"\nLooked for alternative dates in {time.perf_counter() - started:.1f}s")

    if scenarios:
        for candidate in candidates:
            if candidate.contingency_plan is not None:
                candidate.robustness = evaluate_robustness(
                    world,
                    season,
                    competitions,
                    frame,
                    candidate.matches,
                    candidate.contingency_plan,
                    candidate.score,
                    ctx,
                    scenarios,
                    seed,
                )


def cmd_render(args: argparse.Namespace) -> int:
    """Draw a stored schedule again under the current rules and data; no solving (#266)."""
    world, season = _season_world_or_exit(args.season)
    competitions = [world.competition(c) for c in season.competitions]
    try:
        stored = read_stored(Path(args.stored), world, season)
    except StoredScheduleError as exc:
        print(f"FAIL: cannot read the stored schedule: {exc}", file=sys.stderr)
        return 1
    frame, frame_warnings = _build_frame_or_exit(world, season)
    baselines = _find_baselines(season.id) if args.with_baseline else []
    constraints = build_constraints(world, season, competitions, frame.commitments)
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
    try:
        slot_plans = plan_slots(
            world, season, competitions, build_calendar(world, season), frame, None
        )
    except SlotPlanningError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    result = stored.result
    locked: frozenset[str] = frozenset()
    for option in stored.options:
        score = evaluate(option.matches, constraints, replace(ctx, detail=True))
        result.candidates.append(
            Candidate(
                matches=option.matches,
                score=score,
                label=option.label,
                seed=option.seed,
                solver=option.solver,
                index=option.index,
                slot_plans=restore_slot_plans(slot_plans, option),
                contingency_plan=plan_for(option.matches, constraints),
            )
        )
        locked |= option.locked
    seed = next(s for s in (stored.robustness_seed, result.base_seed, 42) if s is not None)
    _analyse_options(
        world,
        season,
        competitions,
        frame,
        constraints,
        ctx,
        result.candidates,
        stored.robustness_scenarios or args.scenarios,
        seed,
    )
    published = _published_lists(baselines, world)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{season.id}.html"
    json_path = out_dir / f"{season.id}.json"
    european_competitions, resolved_legs = _european_report_data(world, season, frame)
    render_report(
        world,
        season,
        result,
        html_path,
        warnings=frame_warnings,
        cup_schedules=frame.cup_schedules,
        european_competitions=european_competitions,
        resolved_legs=resolved_legs,
        json_name=json_path.name,
        commitments=frame.commitments,
        published=published,
        solve_record=(stored.solved_at, stored.solve),
        scorer=_scorer(world, season, constraints),
    )
    write_json(
        result,
        json_path,
        locked,
        season.id,
        generated_at=stored.solved_at,
        published=published,
        solve=stored.solve,
    )
    for candidate in result.candidates:
        print(
            f"  {candidate.label}: {candidate.score.points:.1f}/100, "
            f"{candidate.score.hard_violations} hard violation(s)"
        )
    print(f"\nWrote {html_path} and {json_path}")
    return 0


def _warn_no_published_list(exc: Exception) -> None:
    print(f"WARNING: the report has no published list: {exc}", file=sys.stderr)


def _find_baselines(season_id: str) -> list:
    """The season's published lists, with a note when it has none."""
    try:
        found = discover_baselines(BASELINE_SOURCES, season_id)
    except Exception as exc:
        _warn_no_published_list(exc)
        return []
    if not found:
        print(
            f"Note: no published list for season {season_id}; the report has solver options only."
        )
    return found


def _published_lists(sources, world) -> list[PublishedList]:
    """Each list scored as `cli.py score` scores it; none reaches a solver (#228).
    One that fails is left out, so it cannot lose a finished solver run."""
    published = []
    for source in sources:
        try:
            evaluation = evaluate_baseline(source, world)
            candidate = Candidate(
                matches=evaluation.matches,
                score=evaluation.score,
                label=source.label,
                solver=BASELINE_SOLVER,
                index=1,
                contingency_plan=plan_for(evaluation.matches, evaluation.constraints),
            )
        except Exception as exc:
            _warn_no_published_list(exc)
            continue
        published.append(PublishedList(candidate, evaluation))
    return published


def _load_outcomes_or_exit(path: str | None) -> dict | None:
    """Known results from a YAML file of team -> competition -> round -> result."""
    if not path:
        return None
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        print(f"FAIL: cannot read outcomes {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(data, dict):
        print(f"FAIL: {path}: expected team -> competition -> round -> result", file=sys.stderr)
        sys.exit(1)
    return data


def _replan_or_exit(world, competitions, args):
    """The `ReplanSpec` for `--from-schedule`, None for a fresh season."""
    if not args.from_schedule:
        if args.freeze_before or args.from_option:
            print("FAIL: --freeze-before and --from-option need --from-schedule.", file=sys.stderr)
            sys.exit(1)
        return None
    try:
        path = Path(args.from_schedule)
        schedule = load_schedule(path, world, args.from_option, rearranged_beside(path))
        freeze = date.fromisoformat(args.freeze_before) if args.freeze_before else None
        return build_replan_spec(competitions, schedule, freeze)
    except (BaselineError, ExternalScheduleError, ReplanError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)


def _finish_replan(world, season, competitions, frame, replan, result) -> None:
    """Check every option kept the frozen matches exactly, and attach what
    changed. `frame` is the one with the known results but not yet settled."""
    try:
        before = build_season_frame(world, season)[0].commitments
    except (CupSchedulingError, EuropeanCascadeError) as exc:
        raise RuntimeError(str(exc)) from exc
    old_constraints = build_constraints(world, season, competitions, before)
    old_plan = plan_for(list(replan.reference), old_constraints)
    for candidate in result.candidates:
        problems = check_frozen(replan, candidate.matches)
        if problems:
            raise RuntimeError(
                f"{candidate.label} changed {len(problems)} frozen match(es), e.g. {problems[0]}"
            )
        plan = candidate.contingency_plan
        counts = (
            (len(old_plan.fallbacks), len(plan.fallbacks))
            if old_plan is not None and plan is not None
            else None
        )
        candidate.replan = diff_schedules(
            replan, candidate.matches, before, frame.commitments, counts
        )


def cmd_score(args: argparse.Namespace) -> int:
    world, season = _season_world_or_exit(args.season)
    competitions = [world.competition(c) for c in season.competitions]
    frame, frame_warnings = _build_frame_or_exit(world, season)
    commitments = frame.commitments
    constraints = build_constraints(world, season, competitions, commitments)
    travel = ApiTravelModel(world)

    try:
        path = Path(args.schedule)
        schedule = load_schedule(path, world, rearranged=rearranged_beside(path))
    except (BaselineError, ExternalScheduleError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    matches = schedule.matches
    if not matches:
        print("FAIL: schedule file contained no matches.", file=sys.stderr)
        return 1

    constraints = drop_round_rules(constraints, schedule.unknown_rounds)
    warnings = [*schedule.warnings, *frame_warnings]
    ctx = EvalContext(world=world, season=season, travel=travel, detail=True)
    score = evaluate(matches, constraints, ctx)

    print(f"Scored {len(matches)} matches from {args.schedule}\n")
    if warnings:
        print("Coverage notes:")
        for warning in warnings:
            print(f"  ⚠ {warning}")
        print()

    _print_score(score)

    result = SolverResult(
        candidates=[Candidate(matches=matches, score=score, label="Imported schedule")],
        solver="external",
    )
    out_path = (
        Path(args.out) if args.out else SCHEDULES_ROOT / f"{Path(args.schedule).stem}_scored.html"
    )
    european_competitions, resolved_legs = _european_report_data(world, season, frame)
    render_report(
        world,
        season,
        result,
        out_path,
        title=f"Score report — {Path(args.schedule).name}",
        full_diagnostics=True,
        warnings=warnings,
        cup_schedules=frame.cup_schedules,
        european_competitions=european_competitions,
        resolved_legs=resolved_legs,
        scorer=_scorer(world, season, constraints),
    )
    print(f"\nWrote {out_path}")

    return 0 if score.feasible else 2


def _scorer(world, season, constraints):
    ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world), detail=False)
    return lambda matches: evaluate(matches, constraints, ctx)


def cmd_explain(args: argparse.Namespace) -> int:
    path = Path(args.schedule_json)
    if not path.exists():
        print(f"FAIL: no such file: {path}", file=sys.stderr)
        return 1
    payload = json.loads(path.read_text(encoding="utf-8"))

    options = payload.get("options", [])
    if args.option is not None:
        options = [o for o in options if o.get("label") == args.option]
    if not options:
        print("FAIL: no matching option in that file.", file=sys.stderr)
        return 1

    # The season's data is only needed to name things and to sample outcomes.
    wording = str
    scenarios = None
    if args.scenarios or any(o.get("move_alternatives") for o in options):
        world, season = _season_world_or_exit(args.season or _schedule_season(payload, options))
        wording = Wording(world, season)
    if args.scenarios:
        competitions = [world.competition(c) for c in season.competitions]
        frame, _ = _build_frame_or_exit(world, season)
        ctx = EvalContext(world=world, season=season, travel=ApiTravelModel(world))
        scenarios = (world, season, competitions, frame, ctx)

    for option in options:
        published = " — published list, comparison only" if option.get("published") else ""
        print(f"=== {option['label']} (seed {option.get('seed', '?')}){published} ===")
        print(f"  points:          {option.get('points', '?')} / 100")
        print(f"  hard violations: {option['hard_violations']}")
        print(f"  soft total:      {option['soft_total']}")
        for row in sorted(
            option["breakdown"], key=lambda r: (r["kind"] != "hard", -abs(r["total"]))
        ):
            if not row["count"]:
                continue
            print(
                f"    {row['constraint']:<28} {row['total']:>9.1f}  (kind={row['kind']}, n={row['count']})"
            )
        _print_alternatives(option.get("move_alternatives") or [], wording)
        if scenarios is not None:
            print(f"  robustness over {args.scenarios} outcomes (seed {args.seed}):")
            for line in _robustness_from_json(
                option, *scenarios, count=args.scenarios, seed=args.seed
            ).summary_lines():
                print(f"    {line}")
        print()
    return 0


def _print_alternatives(alternatives: list[dict], wording=str) -> None:
    if not alternatives:
        return
    print("  matches between European legs, and where each could move:")
    for item in alternatives:
        tie = item["tie"]
        print(
            f"    {wording(item['from'])} {wording(item['home'])} v {wording(item['away'])} — "
            f"{wording(tie['team'])}, {tie['name']} "
            f"{wording(tie['first_leg'])} / {wording(tie['second_leg'])} "
            f"({percent(tie['probability'])} chance the tie is played)"
        )
        if item["to"] is None:
            print(f"      no valid date: {wording(item['reason'])}")
            continue
        rules = ", ".join(
            f"{rule_name(name)} {d:+.1f}" for name, d in item["delta"]["rules"].items()
        )
        print(
            f"      move to {wording(item['to'])}: soft {item['delta']['total']:+.1f}"
            + (f" ({rules})" if rules else "")
        )
        for clash in item["collides_with"]:
            broken = ", ".join(rule_name(rule) for rule in clash["rules"])
            print(f"      not together with {wording(clash['match'])}: {broken}")


def _schedule_season(payload: dict, options: list[dict]) -> str | None:
    """The season a `generate` JSON was made for: as recorded, else the one whose
    leagues it plays (#183). None when no season on file fits."""
    if payload.get("season"):
        return str(payload["season"])
    played = {m["competition"] for o in options for m in o["matches"]}
    seasons = _load_world_or_exit().seasons.values()
    return next((s.id for s in seasons if played <= set(s.competitions)), None)


def _robustness_from_json(option, world, season, competitions, frame, ctx, *, count, seed):
    """Re-plan and re-score a schedule read back from `generate`'s JSON."""
    matches = [
        Match(
            competition_id=m["competition"],
            home_team=m["home"],
            away_team=m["away"],
            leg=m["leg"],
            round_index=m["round"] - 1,
            date=m["date"],
            venue=m["venue"],
            kickoff_time=m.get("kickoff_time"),
            moved=m.get("moved", False),
        )
        for m in option["matches"]
    ]
    constraints = build_constraints(world, season, competitions, frame.commitments)
    plan = plan_for(matches, constraints)
    if plan is None:
        raise SystemExit("FAIL: this season has no contingent commitments to evaluate.")
    base = evaluate(matches, constraints, ctx)
    return evaluate_robustness(
        world, season, competitions, frame, matches, plan, base, ctx, count, seed
    )


def cmd_refresh_reference_data(args: argparse.Namespace) -> int:
    world, season = _season_world_or_exit(args.season)

    any_diffs = False
    for competition_id in season.competitions:
        league_name = API_LEAGUE_NAMES.get(competition_id.rsplit("_", 1)[0])
        if league_name is None:
            print(f"skipping {competition_id!r}: no API league name mapped for it")
            continue

        report = refresh_competition(world, competition_id, league_name, force=args.force)
        print(f"\n=== {competition_id} ({league_name}) — source: {report.source} ===")
        if report.error:
            print(f"  note: {report.error}")
        if report.source == "unavailable":
            print("  no data to compare — using whatever is already in data/*.yml")
            continue

        print(
            f"  API returned {report.api_team_count} team(s); the league has {report.local_team_count}"
        )
        if report.possibly_truncated:
            cap_note = (
                f" — TheSportsDB's free key caps a league listing at {FREE_TIER_TEAM_CAP} teams"
                " (a paid key is needed for the full list)"
                if report.api_team_count == FREE_TIER_TEAM_CAP
                else ""
            )
            print(
                f"  ⚠ INCOMPLETE: the API listed {report.api_team_count} of "
                f"{report.local_team_count} teams{cap_note}; the rest are not compared."
            )
        if not report.diffs and not report.unmatched_api_teams and not report.unmatched_local_teams:
            print("  no differences found")
        for diff in report.diffs:
            any_diffs = True
            print(
                f"  {diff.team_id}: {diff.field} — file has {diff.current!r}, API has {diff.fetched!r}"
            )
        if report.unmatched_api_teams:
            any_diffs = True
            print(
                f"  API teams not matched to a local team: {', '.join(report.unmatched_api_teams)}"
            )
        if report.unmatched_local_teams:
            any_diffs = True
            label = (
                "not in the API listing"
                if report.possibly_truncated
                else "not matched to an API team"
            )
            print(f"  local teams {label}: {', '.join(report.unmatched_local_teams)}")

    print(
        "\nThis only reports differences — nothing in data/*.yml has been changed. "
        "Fold in anything you trust by hand."
    )
    return 1 if any_diffs else 0


def cmd_refresh_travel_times(args: argparse.Namespace) -> int:
    world = _load_world_or_exit()
    report = refresh_travel_times(world, force=args.force)

    source = "1 OSRM request" if report.requests_made else "scratch cache (no request)"
    print(
        f"{report.written} of {report.pairs_total} venue pairs written via {source}, "
        f"{len(report.failed)} failed"
    )
    if report.output_path is not None:
        print(
            f"  wrote {report.output_path}; largest coordinate-to-road snap {report.max_snap_m:.0f} m"
        )
    for error in report.failed:
        print(f"  ⚠ {error}")
    if report.failed:
        print(
            "\nPairs without a road time fall back to the air-travel estimate at run "
            "time. Re-run to retry."
        )
        return 1
    return 0


def _print_progress(update: ProgressUpdate) -> None:
    """Live "how's it going" line (espenhk/espenhk-hobby-projects#34), overwritten in place."""
    stats = update.stats
    if not stats.samples_scenarios:
        sys.stdout.write(
            f"\r  pass {update.restart + 1}/{update.total_restarts}: "
            f"{update.iterations:,} branches explored, {stats.feasible} feasible so far   "
        )
        sys.stdout.flush()
        return
    pct = 100 * update.iterations / max(1, update.total_iterations)
    feasible_pct = 100 * stats.feasible_rate if stats.investigated else 0.0
    sys.stdout.write(
        f"\r  restart {update.restart + 1}/{update.total_restarts}: "
        f"{update.iterations:,}/{update.total_iterations:,} ({pct:.0f}%) scenarios tried — "
        f"{feasible_pct:.0f}% viable so far   "
    )
    sys.stdout.flush()


def _print_search_stats(stats: SearchStats) -> None:
    if not stats.investigated:
        return
    if not stats.samples_scenarios:
        # Solved passes are not a sample of the search space, so no viable share or difficulty.
        print(
            f"  search: {stats.investigated:,} pass(es) solved, {stats.feasible:,} feasible, "
            f"{stats.hard_violation_scenarios:,} hit a hard-rule violation"
        )
        _print_dead_ends(stats)
        return
    print(
        f"  search: {stats.investigated:,} scenarios investigated, "
        f"{stats.feasible:,} viable ({100 * stats.feasible_rate:.0f}%), "
        f"{stats.hard_violation_scenarios:,} hit a hard-rule violation — difficulty: {stats.difficulty}"
    )
    _print_dead_ends(stats)


def _print_dead_ends(stats: SearchStats) -> None:
    if stats.hard_violation_counts:
        top = stats.hard_violation_counts.most_common(3)
        breakdown = ", ".join(f"{name} ({count:,})" for name, count in top)
        print(f"    most common dead end: {breakdown}")


def _print_summary(result: SolverResult) -> None:
    if result.runs:
        print(f"\n{len(result.candidates)} option(s), best first; {result.elapsed_s:.1f}s combined")
    else:
        print(
            f"\n{len(result.candidates)} option(s), {result.iterations} iterations, "
            f"{result.elapsed_s:.1f}s elapsed"
        )
        _print_search_stats(result.search_stats)
    for note in result.notes:
        print(f"  note: {note}")
    # Each backend's own figures: scenarios and iterations are not comparable across them.
    for run in result.runs:
        if run.status != "ok":
            print(f"  {run.solver}: {run.status} — {run.message}")
            continue
        iterations = f"{run.iterations:,} iterations, " if run.iterations else ""
        print(f"  {run.solver}: {run.options} option(s), {iterations}{run.elapsed_s:.1f}s")
        _print_search_stats(run.search_stats)
    for candidate in result.candidates:
        badge = (
            "feasible"
            if candidate.score.feasible
            else f"{candidate.score.hard_violations} HARD VIOLATIONS"
        )
        print(f"  {candidate.label}: {candidate.score.points:.0f}/100 ({badge})")
        if candidate.robustness is not None:
            for line in candidate.robustness.summary_lines():
                print(f"    {line}")


def _print_score(score: Score) -> None:
    if score.feasible:
        print("Feasible — no hard rules broken.\n")
    else:
        print(f"NOT FEASIBLE — {score.hard_violations} hard rule violation(s):\n")
        for result in score.hard_results():
            if not result.count:
                continue
            print(f"  ✗ {result.constraint_id} ({result.count})")
            for event in result.events[:5]:
                print(f"      {event.detail}")
            if len(result.events) > 5:
                print(f"      ...and {len(result.events) - 5} more")
        print()

    print(f"Score: {score.points:.0f} / 100\n")
    print(f"Soft score: {score.soft_total:.1f}\n")
    print("Soft rules, worst first:")
    for result in sorted(score.soft_results(), key=lambda r: r.total):
        marker = "✗" if result.total < 0 else ("·" if result.total == 0 else "✓")
        print(f"  {marker} {result.constraint_id:<28} {result.total:>9.1f}  (n={result.count})")


def _load_world_or_exit():
    try:
        return load_world(DATA_ROOT)
    except DataError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)


def _season_world_or_exit(season_id: str | None):
    """The named season (the newest when none) and the world cut down to it."""
    world = _load_world_or_exit()
    try:
        season_id = season_id or world.latest_season_id()
        return world.for_season(season_id), world.season(season_id)
    except DataError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)


def _build_frame_or_exit(world, season, outcomes=None):
    """Resolve the season frame (UEFA weeks, then the cups around them), or
    exit with a clear reason why not."""
    try:
        return build_season_frame(world, season, outcomes)
    except (CupSchedulingError, EuropeanCascadeError, KnownOutcomeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)


def _european_report_data(world, season, frame):
    """The season's European competitions with their rounds resolved to real
    leg dates — what `render_report` needs, as opposed to
    the frame's flattened commitment list, which is shaped
    for conflict-checking.

    A main tournament (espenhk/espenhk-hobby-projects#79) has no `european_rounds`, which is all the report
    knows how to display, so `build_main_tournament_rounds_for_display` adapts its
    matchdays and knockout rounds into that shape onto a display-only copy of
    the competition.
    """
    european_competitions = [world.competition(c) for c in season.european_competitions]
    blackouts = set(season.blacked_out_dates)
    resolved_legs, _ = resolve_all_legs(european_competitions, blackouts)

    display_competitions = []
    for competition in european_competitions:
        if competition.is_main_tournament:
            rounds, main_resolved_legs = build_main_tournament_rounds_for_display(
                competition, teams_reaching(frame.uefa_trees.values(), competition.id), blackouts
            )
            competition = competition.model_copy(update={"european_rounds": rounds})
            resolved_legs.update(main_resolved_legs)
        display_competitions.append(competition)

    return display_competitions, resolved_legs


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


SEASON_HELP = "season id from data/seasons/ (default the newest)"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_validate = sub.add_parser("validate", help="check data files for referential integrity")
    p_validate.add_argument("--season", help="summarise one season only (default: all)")
    p_validate.set_defaults(func=cmd_validate)

    p_rules = sub.add_parser("rules", help="list every rule and its configured value")
    p_rules.add_argument("--season", help=SEASON_HELP)
    p_rules.set_defaults(func=cmd_rules)

    p_generate = sub.add_parser("generate", help="solve a season and write an HTML + JSON report")
    p_generate.add_argument("--season", help=SEASON_HELP)
    p_generate.add_argument(
        "--solver",
        action="append",
        metavar="{local,cpsat,local+cpsat,alns}",
        help=(
            "solver to run; repeat or comma-separate to compare several "
            "(e.g. --solver local --solver cpsat); local+cpsat anneals, then lets CP-SAT improve each option. Default: local"
        ),
    )
    p_generate.add_argument("--seed", type=int, default=42)
    p_generate.add_argument(
        "--top-n",
        metavar="N|SOLVER=N,...",
        help=(
            "options to keep per solver, for all of them or e.g. local=3,cpsat=1 "
            "(default: 3 for one solver, 1 each for several)"
        ),
    )
    p_generate.add_argument(
        "--time-budget",
        type=float,
        default=180.0,
        help=(
            "seconds (default 180 — the 2026 season's European qualifying "
            "commitments need real search headroom over a Europe-free season "
            "to reliably reach a feasible schedule; see README's "
            "'Quickstart')"
        ),
    )
    p_generate.add_argument(
        "--iterations",
        type=int,
        default=None,
        metavar="N",
        help=(
            "run a fixed amount of work instead of pacing to --time-budget, so the same --seed "
            "and N give the same schedule (a time-budgeted run adapts to machine speed and is "
            "not reproducible): N moves for local search; for cpsat, deterministic mode with "
            "N x 0.005 deterministic seconds of single-worker search (at least 400); for alns, "
            "70%% of N moves of annealing and the rest as deterministic seconds of sub-solves"
        ),
    )
    p_generate.add_argument(
        "--restarts",
        type=_positive_int,
        default=None,
        metavar="N",
        help="local, local+cpsat and alns only: independent annealing restarts (default 4)",
    )
    p_generate.add_argument(
        "--workers",
        type=_positive_int,
        default=None,
        metavar="N",
        help=(
            "parallelism: cpsat search threads (ignored in deterministic mode), or "
            "local-search restarts run at once (default: CPU count for cpsat; one per "
            "restart, up to the CPU count, for local)"
        ),
    )
    p_generate.add_argument(
        "--deterministic",
        action="store_true",
        help=(
            "cpsat only: one worker and a deterministic-time bound instead of the wall clock, "
            "so the same --seed gives the same schedule (implied by --iterations); "
            "--time-budget then counts deterministic seconds"
        ),
    )
    p_generate.add_argument(
        "--scenarios",
        type=int,
        default=0,
        metavar="N",
        help="also re-score each option over N cup/UEFA outcomes (robustness; not part of the objective)",
    )
    p_generate.add_argument(
        "--relax-min-rest",
        action="store_true",
        help=(
            "cpsat only: if match-day rest (min_rest_days) makes the season infeasible, "
            "retry with it as a penalty; slot spacing between rounds is never relaxed"
        ),
    )
    p_generate.add_argument(
        "--from-schedule",
        metavar="FILE",
        help=(
            "re-plan this schedule (a previous generate's JSON, or a CSV with a round column) "
            "instead of starting fresh; rows marked locked stay as they are"
        ),
    )
    p_generate.add_argument(
        "--freeze-before",
        metavar="DATE",
        help=(
            "with --from-schedule: matches strictly before DATE (YYYY-MM-DD) stay exactly as "
            "they are, and so do their rounds' slots; later matches may move"
        ),
    )
    p_generate.add_argument(
        "--from-option",
        metavar="LABEL",
        help="with --from-schedule: which option of a generate JSON to revise, by label: 'Option 2', or 'cpsat 2' from a multi-solver run (default the first)",
    )
    p_generate.add_argument(
        "--outcomes",
        metavar="FILE",
        help=(
            "YAML of known cup/UEFA results, team -> competition -> round -> won|lost|reached; "
            "a lost round drops the commitments after it, a won or reached one makes it certain"
        ),
    )
    p_generate.add_argument(
        "--with-baseline",
        action="store_true",
        help=(
            "show the season's published fixture list (baselines/sources/) as a last, unranked "
            "option beside the solvers'; comparison only, no solver sees it"
        ),
    )
    p_generate.add_argument("--out", default=str(SCHEDULES_ROOT))
    p_generate.add_argument(
        "--require-feasible",
        action="store_true",
        help="exit 2 (after writing the report) when the best option breaks a hard rule",
    )
    p_generate.set_defaults(func=cmd_generate)

    p_render = sub.add_parser(
        "render", help="draw a stored schedule JSON again without solving (#266)"
    )
    p_render.add_argument("stored", help="a JSON written by generate or render")
    p_render.add_argument("--season", help=SEASON_HELP)
    p_render.add_argument("--out", default=str(SCHEDULES_ROOT), help="output folder")
    p_render.add_argument("--with-baseline", action="store_true", help="as for generate")
    p_render.add_argument(
        "--scenarios",
        type=int,
        default=200,
        help="cup/UEFA outcomes, when the stored file records none (default 200)",
    )
    p_render.set_defaults(func=cmd_render)

    p_score = sub.add_parser(
        "score", help="score a real or proposed schedule (CSV/JSON) against the rules"
    )
    p_score.add_argument("schedule", help="path to a .csv or .json schedule file")
    p_score.add_argument("--season", help=SEASON_HELP)
    p_score.add_argument("--out", default=None, help="HTML report path")
    p_score.set_defaults(func=cmd_score)

    p_explain = sub.add_parser("explain", help="print a generated schedule's score breakdown")
    p_explain.add_argument("schedule_json")
    p_explain.add_argument(
        "--option",
        default=None,
        help="only this option's label: 'Option 1', or 'cpsat 1' from a multi-solver run",
    )
    p_explain.add_argument(
        "--scenarios",
        type=int,
        default=0,
        metavar="N",
        help="re-score the schedule over N sampled cup/UEFA outcomes (all of them when fewer exist)",
    )
    p_explain.add_argument(
        "--season",
        help="season the schedule was generated for (with --scenarios; default: the file's own)",
    )
    p_explain.add_argument(
        "--seed", type=int, default=42, help="outcome sampling seed (with --scenarios)"
    )
    p_explain.set_defaults(func=cmd_explain)

    p_refresh = sub.add_parser(
        "refresh-reference-data",
        help="diff data/*.yml's team/venue data against a live API (read-only, needs network)",
    )
    p_refresh.add_argument("--season", help=SEASON_HELP)
    p_refresh.add_argument(
        "--force", action="store_true", help="ignore the cache and re-fetch from the API"
    )
    p_refresh.set_defaults(func=cmd_refresh_reference_data)

    p_refresh_travel = sub.add_parser(
        "refresh-travel-times",
        help=(
            "fetch road travel times between all venues via OSRM (one request) and "
            "write data/travel_times.yml (needs network)"
        ),
    )
    p_refresh_travel.add_argument(
        "--force", action="store_true", help="ignore the scratch cache and re-fetch"
    )
    p_refresh_travel.set_defaults(func=cmd_refresh_travel_times)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
