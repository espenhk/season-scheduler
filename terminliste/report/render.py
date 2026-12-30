"""Renders a solver result as one self-contained HTML page.

No external assets: the CSS, the script and the fixture data are inlined, so
the file opens from disk, survives being emailed, and renders the same in a
year. Fixtures are encoded once as JSON (`payload.py`) and drawn by the
page's own script, not repeated as markup per view (#42).

The page exists to answer one question — *which of these three schedules should
we use?* — so it leads with the score, then what each option is winning and
losing, then the calendar itself.
"""

from __future__ import annotations

import calendar
import json
import math
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from ..baseline import BaselineEvaluation, PublishedList, assumed_rows, assumed_totals
from ..display import short_date
from ..frame import build_playoff_weeks
from ..model.calendar import (
    SeasonCalendar,
    build_calendar,
    calendars_by_competition,
    competition_window,
)
from ..model.grounds import Grounds
from ..model.loader import World
from ..model.schema import WEEKDAYS, Competition, CupTie, Match, Season
from ..rounds.commitments import CommitmentSet
from ..rounds.cup_schedule import NEUTRAL_CUP_VENUE, CupRoundPlacement, CupSchedule
from ..rounds.european_schedule import ResolvedLegs
from ..rounds.home_ties import home_ties
from ..scoring.base import (
    INFEASIBLE_CEILING,
    INFEASIBLE_DECAY,
    MIN_SATURATION,
    SOFT_SCALE,
    ConstraintResult,
    Event,
    Score,
    points_for_soft_per_match,
)
from ..scoring.origins import SOURCE_DOC
from ..scoring.registry import (
    BADGE_LABELS,
    COVERAGE_UNITS,
    badge_label,
    describe,
    rule_name,
)
from ..scoring.rule_list import TITLE as RULES_TITLE
from ..scoring.rule_list import Entry, RuleList, build_rule_list
from ..scoring.soft import PreferredWeekday
from ..slot_planner import SlotPlan, search_space_log10
from ..solvers.base import Candidate, SearchStats, SolverResult, SolverRun, severity_of
from ..stored import FORMAT
from . import payload
from .alternatives_view import Scorer, alternatives_view, fallback_moves
from .contingency_view import (
    KIND_ORDER,
    MoveIndex,
    contingency_view,
    maybe_by_day,
    moves_wire,
    notice_view,
    replan_view,
    robustness_view,
)
from .glance import season_glance
from .names import (
    drop_later_editions,
    name_solvers,
    option_titles,
    reader_world,
    solver_short,
    solver_title,
)
from .summaries import GAP, OptionFacts, describe_options
from .wording import KIND_LABELS, Wording, closure_reason

TEMPLATE_DIR = Path(__file__).parent / "templates"

REPO_URL = "https://github.com/espenhk/season-scheduler"
PAGE_URL = "https://espenhk.github.io/season-scheduler/"

# Fallback for a competition with no declared `color` (espenhk/espenhk-hobby-projects#77). The loader
# catches this in the shipped data, but a `World` built without it — a test
# factory, say — can still lack one.
_DEFAULT_COMP_COLOR = {"fg": "var(--muted)", "bg": "var(--line)"}


def _tint(hex_color: str, factor: float = 0.85) -> str:
    """Lighten a hex colour toward white, so one declared `Competition.color`
    serves as both the dot/text foreground and a matching tag background."""
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (0, 2, 4))
    r, g, b = (round(c + (255 - c) * factor) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def render_report(
    world: World,
    season: Season,
    result: SolverResult,
    output_path: Path,
    title: str | None = None,
    full_diagnostics: bool = False,
    warnings: list[str] | None = None,
    cup_schedules: list[CupSchedule] | None = None,
    european_competitions: list[Competition] | None = None,
    resolved_legs: ResolvedLegs | None = None,
    json_name: str | None = None,
    generated_at: datetime | None = None,
    commitments: CommitmentSet | None = None,
    published: Sequence[PublishedList] = (),
    scorer: Scorer | None = None,
    solve_record: tuple[datetime, dict] | None = None,
) -> Path:
    """Render a solver result (or a single scored schedule) as one HTML page.

    `full_diagnostics=True` is for scoring one externally supplied schedule
    rather than choosing between candidates: every negative-scoring rule is
    shown, and a dedicated section names broken hard rules. `warnings`
    surfaces non-fatal issues found loading that schedule.

    `cup_schedules`, and `european_competitions` + `resolved_legs` (pass both
    or neither), arrive already resolved — the caller resolves once rather
    than this doing it per render.

    `json_name` is the machine-readable twin written next to the page, linked
    from the header when given. `generated_at` defaults to now (UTC).

    `commitments` word the contingency table's triggers and mark the days a
    team plays only if it advances.

    `published` lists are drawn as options after the solver's, marked as
    comparisons and left out of every "best" (#228).

    `scorer` scores a fixture list under the rules in force; with it the page can
    say what playing a contingency date would do to the score (#267).

    `solve_record` is when a stored schedule was solved and its `solve` record, shown apart from
    the time of this build (#266).
    """
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["short_date"] = short_date
    env.filters["standalone_date"] = _standalone_date
    env.filters["breakable"] = _breakable
    env.filters["rule_name"] = rule_name
    template = env.get_template("season.html.j2")

    # What the page calls things; scoring and the JSON keep the data's own names (#272).
    world = reader_world(world)
    cup_schedules = [
        replace(
            schedule,
            competition_short_name=world.competitions[schedule.competition_id].short_name,
        )
        if schedule.competition_id in world.competitions
        else schedule
        for schedule in cup_schedules or []
    ]
    european_competitions = [world.competitions.get(c.id, c) for c in european_competitions or []]

    # Every team's marker is filled from its club's colour, dual club or not;
    # dual clubs separately drive the back-to-back-home-day pairing below.
    club_colors = {club.id: club.color for club in world.clubs.values()}
    dual_club_ids = {c.id for c in world.dual_clubs()}
    competition_colors = _competition_colors(world)
    resolved_legs = resolved_legs or {}

    # Cup and European entries are the same in every option, so they are built
    # (and later encoded) once; league matches follow them in the `uid` space.
    shared_entries = _cup_entries(world, cup_schedules, competition_colors, commitments)
    shared_entries += _european_entries(
        world, european_competitions, resolved_legs, competition_colors, commitments
    )
    # The season's own year: not the played rounds before it, nor anything after (#267).
    shared_entries = [e for e in shared_entries if e["date"].year == season.year]
    for uid, entry in enumerate(shared_entries):
        entry["uid"] = uid
    shared_views = _cup_views(cup_schedules, shared_entries) + _european_views(
        european_competitions, resolved_legs, shared_entries
    )
    # A round's heading must not name a date outside it either.
    outside = (str(season.year - 1), str(season.year + 1))
    for view in shared_views:
        view["rounds"] = [r for r in view["rounds"] if r["fixtures"]]
        for round_ in view["rounds"]:
            if any(year in round_["text"] for year in outside):
                days = sorted({f["date"] for f in round_["fixtures"]})
                dates = " – ".join(_standalone_date(d) for d in dict.fromkeys((days[0], days[-1])))
                _, sep, rest = round_["text"].partition(" · ")
                round_["text"] = dates + sep + rest
    shared_views = [view for view in shared_views if view["rounds"]]
    for view in shared_views:
        for round_ in view["rounds"]:
            if _names_a_later_year(round_.get("note") or "", season.year):
                round_["note"] = ""
    calendar_legend = _calendar_legend(world, competition_colors)
    teams = payload.team_table(world)
    # Events are worded once, on copies: what is scored and written as JSON stays by id.
    wording = Wording(world, season, commitments or ())
    candidates = [
        replace(c, score=wording.score(c.score))
        for c in [*result.candidates, *(p.candidate for p in published)]
    ]
    evaluations = [p.evaluation for p in published]
    rule_ids = _rule_ids(candidates)
    rule_index = {rule_id: i for i, rule_id in enumerate(rule_ids)}
    hard_ids = {r.constraint_id for c in candidates for r in c.score.hard_results()}

    options = [
        _build_option(
            world,
            candidate,
            dual_club_ids,
            shared_entries,
            competition_colors,
            teams,
            rule_index,
            full_diagnostics,
            commitments or CommitmentSet(),
            evaluation,
            None if evaluation else scorer,
            Grounds(world, season),
            wording,
            season.year,
        )
        for candidate, evaluation in zip(
            candidates, [None] * len(result.candidates) + evaluations, strict=True
        )
    ]

    solved = options[: len(result.candidates)]
    for option, (points_text, tag) in zip(solved, _score_marks(solved), strict=True):
        option["points_text"] = points_text
        option["tag"] = tag
    decimals = 1 if any("." in o["points_text"] for o in solved) else 0
    for option in options[len(solved) :]:
        option["points_text"] = f"{option['points']:.{decimals}f}"
        option["tag"] = "comparison"
    for option, candidate in zip(options, candidates, strict=True):
        option["tag_short"] = _TAG_SHORT.get(option["tag"])
        option["glance"] = season_glance(world, season, candidate)
    comparison = _comparison_view(world, candidates, options, rule_ids, evaluations)

    shown_season = _within_year(season)
    header = _header_view(
        season, full_diagnostics, generated_at or datetime.now(UTC), json_name, solve_record
    )
    competitions = payload.competition_table(
        shared_entries + [e for option in options for e in option["league_entries"]],
        extra=calendar_legend,
    )
    report_data = {
        **payload.shared_tables(
            world,
            club_colors,
            competitions,
            payload.rule_table(rule_ids, hard_ids, _leagues(world), frozenset(_INVERSE_RULES)),
            dual_club_ids,
            Grounds(world, season),
        ),
        # When the schedules were solved, else this build: what a device's moves belong to.
        "export": {
            "season": season.id,
            "solved": solve_record[0].isoformat() if solve_record else header["generated"],
        },
        "tint": {"good": TINT_GOOD, "cost": TINT_COST},
        "curve": {
            "ceiling": INFEASIBLE_CEILING,
            "scale": SOFT_SCALE,
            "decay": INFEASIBLE_DECAY,
            "floor": MIN_SATURATION,
            "strong": SCORE_STRONG,
            "fair": SCORE_FAIR,
        },
        "preferred": _preferred_days(world, competitions),
        "moveKinds": [KIND_LABELS[kind] for kind in KIND_ORDER],
        "closures": _closures(world, shown_season),
        "taken": _tie_grounds(world, season, commitments or CommitmentSet()),
        # The month calendar greys a day outside a league's window or closed to it (#274).
        "leagues": _league_windows(world, shown_season),
        # Dates a team plays only if it advances: one line per team and round.
        "maybe": maybe_by_day(world, season, commitments or CommitmentSet()),
        "shared": [payload.shared_entry_wire(entry) for entry in shared_entries],
        "sharedByCompetition": payload.by_competition_wire(shared_views),
        "options": [option["client"] for option in options],
    }

    rules = build_rule_list(world, shown_season)
    html = template.render(
        title=title or _default_title(world, season),
        header=header,
        season=season,
        result=result,
        banner_notes=[
            {"text": name_solvers(wording(str(n))), "severity": severity_of(n)}
            for n in result.notes
            if severity_of(n) != "info" and not _names_a_later_year(wording(str(n)), season.year)
        ],
        info_notes=[
            text
            for n in result.notes
            if severity_of(n) == "info"
            and not _names_a_later_year(text := name_solvers(wording(str(n))), season.year)
        ],
        data_caveat=_data_caveat(world),
        run_facts=_run_facts(result),
        options=options,
        comparison=comparison,
        overview=_overview(options, comparison, _descriptions(candidates[: len(solved)])),
        events_doc_url=_events_doc_url(season),
        solver_groups=_solver_groups(result, solved, _leagues(world)),
        search_stats=_search_stats_view(result.search_stats, _leagues(world)),
        all_clubs=sorted(world.clubs.values(), key=lambda c: c.name),
        warnings=[
            text
            for w in warnings or []
            if not _names_a_later_year(text := name_solvers(wording(str(w))), season.year)
        ],
        rules_title=RULES_TITLE,
        rules=rules,
        rule_sections=_rule_sections(rules),
        rules_doc_url=f"{REPO_URL}/blob/main/{SOURCE_DOC}",
        season_exclusions=_season_exclusions(world, shown_season),
        slot_views=_slot_views(world, season, result),
        flag_legend=_flag_legend(options, hard_ids, _leagues(world)),
        description=_description(world, season, result, published),
        club_key=_club_key(world),
        band_strong=SCORE_STRONG,
        band_fair=SCORE_FAIR,
        tint_good=TINT_GOOD,
        tint_cost=-TINT_COST,
        # The only values rendered unescaped: CSS, script-safe JSON (json_for_script) and the
        # bundled client script, none of which can be HTML-escaped without breaking them.
        palette_css=Markup(payload.palette_css(club_colors, competitions)),
        report_data_json=Markup(payload.json_for_script(report_data)),
        client_js=Markup((TEMPLATE_DIR / "report.js").read_text(encoding="utf-8")),
        playoff_views=_playoff_views(world, season),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        drop_later_editions(_drop_indentation(html), season.year), encoding="utf-8"
    )
    return output_path


_VERBATIM_BLOCK = re.compile(r"(<(script|style)\b.*?</\2\b[^>]*>)", re.DOTALL | re.IGNORECASE)
_INDENT = re.compile(r"\n[ \t]+")


def _drop_indentation(html: str) -> str:
    """The page without its template indentation, about 3% of the page (#42).

    Each newline stays, so rendered whitespace is unchanged; script and style bodies are left as written.
    """
    pieces = _VERBATIM_BLOCK.split(html)
    # split() yields text, block, tag name, text, ...; keep blocks, drop the tag-name groups.
    return "".join(
        piece if i % 3 == 1 else _INDENT.sub("\n", piece)
        for i, piece in enumerate(pieces)
        if i % 3 != 2
    )


def _league_names(world: World, season: Season) -> str:
    names = [world.competition(c).name for c in season.competitions]
    return " & ".join([", ".join(names[:-1]), names[-1]] if len(names) > 2 else names)


def _default_title(world: World, season: Season) -> str:
    return f"{_league_names(world, season)} {season.year} — proposed fixture list"


def _description(
    world: World, season: Season, result: SolverResult, published: Sequence[PublishedList]
) -> str:
    """The page's meta description (#39)."""
    options = len(result.candidates)
    return (
        f"{_league_names(world, season)} {season.year}: "
        f"{options} scored fixture list{'' if options == 1 else 's'}"
        f"{' beside the published one' if published else ''}, "
        "with the rules each one satisfies or bends, and calendar and per-club views."
    )


def _git_short_commit() -> str | None:
    """The checked-out commit, or `None` outside a git checkout (a tarball, a
    container without git)."""
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def _stamp(when: datetime) -> str:
    stamp = f"{_standalone_date(when.date())} {when:%H:%M}"
    if when.tzinfo is not None:
        stamp += f" {when.tzname()}"
    return stamp


def _settings_text(settings: dict) -> str:
    """The solve's settings in a few words."""
    text = ", ".join(map(solver_short, settings["solvers"]))
    if settings.get("iterations"):
        return f"{text}; {settings['iterations']:,} iterations each"
    return f"{text}; {settings['time_budget_minutes']:g} min each"


# Why a stored schedule was solved, as the build recorded it (#266).
_SOLVE_REASONS = {
    "changed": "solved again because the rules or data changed",
    "settings": "solved again because the solve settings changed",
    "manual": "solved by a manual run",
}


def _header_view(
    season: Season,
    full_diagnostics: bool,
    generated_at: datetime,
    json_name: str | None,
    solved: tuple[datetime, dict] | None = None,
) -> dict:
    return {
        "scoring_only": full_diagnostics,
        "solved": solved
        and {
            "at": _stamp(solved[0]),
            "commit": solved[1].get("commit"),
            "settings": solved[1].get("settings") and _settings_text(solved[1]["settings"]),
            "reason": _SOLVE_REASONS.get(solved[1].get("reason")),
        },
        "generated": _stamp(generated_at),
        # The day alone, for the header line a phone shows.
        "solved_day": f"{(solved[0] if solved else generated_at):%-d %b %Y}",
        "commit": _git_short_commit(),
        "repo_url": REPO_URL,
        "page_url": f"{PAGE_URL}{season.id}/",
        "json_name": json_name,
    }


def _data_caveat(world: World) -> str | None:
    kinds = world.unverified_data
    if not kinds:
        return None
    listed = " and ".join([", ".join(kinds[:-1]), kinds[-1]] if len(kinds) > 2 else kinds)
    return (
        f"{listed.capitalize()} data is marked verified: false (assembled from web search) — "
        "check data/ before relying on this for anything real."
    )


def _run_facts(result: SolverResult) -> dict:
    seeds = sorted({c.seed for c in result.candidates})
    return {
        # A multi-solver result names its solvers as "a + b".
        "solver": "; ".join(map(solver_title, result.solver.split(" + "))),
        "base_seed": result.base_seed,
        "requested_iterations": result.requested_iterations,
        "seeds": seeds if seeds != [0] else [],
        # Iterations mean different things to each backend; a multi-solver run
        # shows them per solver instead (#81).
        "iterations": result.iterations,
        "elapsed": f"{result.elapsed_s:.1f}s" + (" combined" if result.runs else ""),
    }


def _rule_effects(candidate: Candidate) -> list[str]:
    """The rules that moved this option most, compactly: hard violations first,
    then the three biggest soft movers."""
    results = _ordered_results(candidate.score)
    hard = [
        f"{rule_name(r.constraint_id)} ×{r.count}" for r in results if r.kind == "hard" and r.count
    ]
    soft = [r for r in results if r.kind != "hard" and round(r.total, 1)][:3]
    return hard + [f"{rule_name(r.constraint_id)} {_signed(r.total)}" for r in soft]


def _leagues(world: World) -> list[Competition]:
    """The leagues whose values the rule descriptions state."""
    return [c for c in world.competitions.values() if c.format == "league"]


def _solver_groups(
    result: SolverResult, options: list[dict], leagues: list[Competition]
) -> list[dict]:
    """Options grouped by solver, with each run's own time and search stats, or
    [] for a one-solver run (#81). `index` is the option's tab in `options`."""
    groups = []
    for run in result.runs:
        rows = sorted(
            (
                {
                    "label": option["short"],
                    "index": i,
                    "solver_index": candidate.index,
                    "points": option["points_text"],
                    "hard": candidate.score.hard_violations,
                    "soft": round(candidate.score.soft_total, 1),
                    "effects": _rule_effects(candidate),
                }
                for i, (candidate, option) in enumerate(
                    zip(result.candidates, options, strict=True)
                )
                if candidate.solver == run.solver
            ),
            key=lambda row: row["solver_index"],
        )
        ok = run.status == "ok"
        groups.append(
            {
                "solver": solver_title(run.solver),
                "status": run.status,
                "message": run.message and name_solvers(run.message),
                # Only the whole run is timed, so it is shown once per solver.
                "elapsed": f"{run.elapsed_s:.1f}s" if ok else "",
                "iterations": run.iterations,
                "stats": _search_stats_view(run.search_stats, leagues) if ok else None,
                "rows": rows,
            }
        )
    return groups


def _build_option(
    world: World,
    candidate: Candidate,
    dual_club_ids: set[str],
    shared_entries: list[dict],
    competition_colors: dict[str, dict],
    teams: dict[str, dict],
    rule_index: dict[str, int],
    full_diagnostics: bool = False,
    commitments: CommitmentSet | None = None,
    evaluation: BaselineEvaluation | None = None,
    scorer: Scorer | None = None,
    grounds: Grounds | None = None,
    wording: Wording | None = None,
    year: int | None = None,
) -> dict:
    score = candidate.score
    limit = 200 if full_diagnostics else 4
    entries = _match_entries(world, candidate, dual_club_ids, competition_colors)
    if evaluation:
        moved = {m.key for m in candidate.matches if m.moved}
        for entry in entries:
            entry["window"] = evaluation.provisional.get(entry["key"])
            entry["moved"] = entry["key"] in moved
    commitments = commitments or CommitmentSet()
    move_index = MoveIndex(world, candidate.contingency_plan, candidate.matches, commitments)
    move_triggers, move_wire = moves_wire(move_index)
    for uid, entry in enumerate(entries, start=len(shared_entries)):
        entry["uid"] = uid
        entry["moves"] = move_wire.get(entry["key"])
    combined_entries = entries + shared_entries
    # Rules with at least one fixture to show, and how many.
    pinned = _pinned_fixture_counts(entries)
    headlines = _headlines(world, candidate)
    club_headlines = _club_headlines(world, candidate, dual_club_ids)
    fairness = _fairness_rows(world, candidate)
    uids = {e["key"]: e["uid"] for e in entries}
    fallbacks = (
        fallback_moves(candidate, move_index, uids, rule_index, scorer, grounds)
        if scorer and grounds
        else []
    )
    moves, move_data = alternatives_view(world, candidate, uids, rule_index, fallbacks)
    if wording:
        moves = [{**m, "reason": wording(m["reason"])} if m["reason"] else m for m in moves]
    # Every date a move can reach needs its week and month to exist (#194).
    move_days = [a.to_date for a in candidate.move_alternatives if a.to_date]
    month_calendar, month_calendar_details = _month_calendar_view(combined_entries, move_days)
    shown_competitions = {entry["competition_id"] for entry in combined_entries}
    gross = _gross_movement(score)
    title, short = option_titles(candidate.solver, candidate.label)
    return {
        "label": title,
        "short": short,
        "published": _published_view(world, evaluation, wording or str, year)
        if evaluation
        else None,
        "moves": moves,
        "calendar_legend": [
            {**row, "cls": payload.competition_class(row["id"])}
            for row in _calendar_legend(world, competition_colors, shown_competitions)
        ],
        "seed": candidate.seed,
        "full": full_diagnostics,
        "feasible": score.feasible,
        "hard_violations": score.hard_violations,
        "hard_broken": [
            {"id": r.constraint_id, "name": rule_name(r.constraint_id), "count": r.count}
            for r in score.hard_results()
            if r.count
        ],
        "soft_total": score.soft_total,
        "points": score.points,
        "band": _score_band(score.points),
        "scoring": _scoring_view(score, gross),
        "headlines": headlines,
        "hard_violation_detail": (
            [
                _result_row(r, world, pinned, full=True, gross=gross)
                for r in score.hard_results()
                if r.count
            ]
            if full_diagnostics
            else []
        ),
        "problems": [
            _result_row(r, world, pinned, full=full_diagnostics, gross=gross)
            for r in score.biggest_problems(limit=limit)
        ],
        "upsides": [
            _result_row(r, world, pinned, full=full_diagnostics, gross=gross)
            for r in score.biggest_upsides(limit=limit)
        ],
        "breakdown": [
            _result_row(r, world, pinned, full=True, gross=gross) for r in _ordered_results(score)
        ],
        "soft": _soft_summary(score, gross, world, pinned),
        "fairness": _both_leagues(world, fairness),
        "notice": notice_view(candidate.contingency_plan, candidate.matches),
        "contingency": contingency_view(
            world,
            candidate.contingency_plan,
            candidate.matches,
            commitments,
            move_index,
            evaluation.provisional if evaluation else {},
        ),
        "robustness": robustness_view(candidate.robustness),
        "replan": replan_view(world, candidate.replan),
        "league_entries": entries,
        "client": payload.option_wire(
            entries=entries,
            teams=teams,
            rule_index=rule_index,
            headlines=[{"value": h["value"], "label": h["label"]} for h in headlines],
            club_headlines=club_headlines,
            league_views=_competition_views(world, entries),
            combined_calendar=_combined_calendar_view(
                combined_entries,
                [d.to_date for e in move_index.by_match for d in e.moves] + move_days,
            ),
            combined_list=_combined_list_view(combined_entries),
            month_calendar=month_calendar,
            month_calendar_details=month_calendar_details,
            rule_totals={r.constraint_id: r.total for r in score.results},
            gross=gross,
            score_order=[rule_index[r.constraint_id] for r in _ordered_results(score)],
            club_unpinned=_club_unpinned(world, candidate, rule_index),
            club_ranks=_club_ranks(fairness),
            move_triggers=move_triggers,
            alternatives=move_data,
            fairness=_both_leagues(world, fairness),
            limit=limit,
            full=full_diagnostics,
            published=evaluation is not None,
        ),
    }


def _readable_date(iso: str) -> str:
    try:
        return _standalone_date(date.fromisoformat(iso))
    except ValueError:
        return iso


def _published_view(
    world: World,
    evaluation: BaselineEvaluation,
    wording: Callable[[str], str] = str,
    year: int | None = None,
) -> dict:
    """The explanation at the top of a published list's panel."""
    source, score = evaluation.source, evaluation.score
    broken = sorted((r for r in score.hard_results() if r.count), key=lambda r: -r.count)
    split = None
    if evaluation.provisional:
        assumed, published_soft = assumed_totals(evaluation)
        split = {
            "matches": len(evaluation.provisional),
            "hard_any_day": score.hard_violations - assumed,
            "hard_assumed": assumed,
            "soft_published": published_soft,
            "soft_assumed": score.soft_total - published_soft,
            "weekday_assumed": evaluation.on_assumed_days.get("preferred_weekday", (0, 0))[1] > 0,
            "rows": [
                [
                    (rule_name(rule_id) if rule_id else "Soft score")
                    + (" (violations)" if violations else ""),
                    total,
                    share,
                ]
                for rule_id, violations, total, share in assumed_rows(evaluation)
            ],
        }
    return {
        "name": source.name,
        "contains": source.contains,
        "sources": source.sources,
        "retrieved": _readable_date(source.retrieved),
        "verified": source.verified,
        "coverage": source.coverage,
        "matches": len(evaluation.matches),
        "hard": score.hard_violations,
        "ceiling": INFEASIBLE_CEILING,
        "broken": [(rule_name(r.constraint_id), r.count) for r in broken],
        "fallbacks_broken": any(r.constraint_id == "contingency_coverage" for r in broken),
        "weekday_rule": rule_name("preferred_weekday"),
        "soft": score.soft_total,
        "split": split,
        # A file path says nothing to a reader, and some are named by a later year.
        "expected": [
            _FILE_REFERENCE.sub("", wording(str(entry)))
            for entry in source.expected_hard_violations
        ],
        "warnings": [
            text
            for entry in evaluation.warnings
            for text in [wording(str(entry))]
            if not (year and _names_a_later_year(text, year))
        ],
    }


_FILE_REFERENCE = re.compile(r"\s*\(data/[\w./-]+\)")


# -- comparing the options (#35) ------------------------------------------------

_COMPARE_LIST_LIMIT = 100


# The tag as a phone shows it.
_TAG_SHORT = {"top score": "top", "tied top score": "tied", "comparison": "list"}


def _score_marks(options: list[dict]) -> list[tuple[str, str | None]]:
    """Each option's score as its tab shows it, and the tag marking the top score.

    Scores that round to the same whole number get a decimal, so 74 and 74
    read as 74.2 and 73.9 rather than looking identical.
    """
    if len(options) < 2:
        return [(f"{option['points']:.0f}", None) for option in options]
    whole = [round(option["points"]) for option in options]
    decimals = 1 if len(set(whole)) < len(whole) else 0
    tenths = [round(option["points"], 1) for option in options]
    top = max(tenths)
    tied = tenths.count(top) > 1
    tag = "tied top score" if tied else "top score"
    return [
        (f"{option['points']:.{decimals}f}", tag if value == top else None)
        for option, value in zip(options, tenths, strict=True)
    ]


def _best(numbers: list[float | None], higher_is_better: bool) -> list[bool]:
    """Which options hold the best value on a row. A row where every option is
    level has none, so nothing is marked."""
    present = [value for value in numbers if value is not None]
    if len(set(present)) < 2:
        return [False] * len(numbers)
    top = max(present) if higher_is_better else min(present)
    return [value is not None and value == top for value in numbers]


def _signed(value: float) -> str:
    return f"{value:+.1f}".replace("-", "−")


def _fixture_identity(match: Match) -> tuple:
    """A league fixture as the same fixture in every option: its competition,
    leg and team pair, whichever side is at home and whatever date it lands on."""
    return (match.competition_id, match.leg, tuple(sorted((match.home_team, match.away_team))))


def _day_label(day: date) -> str:
    return short_date(day)


def _standalone_date(day: date) -> str:
    """A date away from the fixture views, where nothing implies the year: "Sat 22 Aug 2026"."""
    return f"{short_date(day)} {day.year}"


def _fixture_diff(world: World, baseline: list[Match], other: list[Match]) -> dict:
    """How one option's league fixtures differ from the baseline option's.

    A fixture counts once, under the first of date, home side and kickoff time
    that changed. Fixtures absent from the baseline are counted as unmatched.
    """
    base = {_fixture_identity(match): match for match in baseline}
    counts = {"date": 0, "side": 0, "kickoff": 0, "unmatched": 0}
    items: list[dict] = []
    for match in sorted(other, key=lambda m: (m.date, m.competition_id, m.home_team)):
        was = base.get(_fixture_identity(match))
        if was is None:
            kind, detail = "unmatched", "not in the baseline option"
        elif was.date != match.date:
            kind, detail = "date", f"moved from {_day_label(was.date)}"
        elif was.home_team != match.home_team:
            kind, detail = "side", f"{world.team_label(match.home_team)} now at home"
        elif was.kickoff_time != match.kickoff_time:
            kind, detail = (
                "kickoff",
                f"kickoff {was.kickoff_time or 'unset'} → {match.kickoff_time or 'unset'}",
            )
        else:
            continue
        counts[kind] += 1
        competition = world.competition(match.competition_id)
        fixture = f"{competition.short_name}: {world.team_label(match.home_team)} v {world.team_label(match.away_team)}"
        items.append({"date": _day_label(match.date), "fixture": fixture, "detail": detail})
    parts = [
        f"{counts[kind]} {text}"
        for kind, text in (
            ("date", "on another date (side or kickoff may differ too)"),
            ("side", "with home and away swapped"),
            ("kickoff", "with only the kickoff time changed"),
            ("unmatched", "not in the baseline"),
        )
        if counts[kind]
    ]
    return {
        "count": len(items),
        "total": len(other),
        "breakdown": (", ".join(parts) + ".").capitalize()
        if parts
        else "No fixture differs from the baseline.",
        "fixtures": items[:_COMPARE_LIST_LIMIT],
        "more": max(0, len(items) - _COMPARE_LIST_LIMIT),
    }


# A lead or trail is named from this many soft points; a fixed figure, so a weak
# option cannot widen what counts as level for the others.
_SUMMARY_GAP = GAP
# Per option and per side (leads, trails), so the summary stays a line or two.
_SUMMARY_NAMES = 3


def _gap_text(gap: float) -> str:
    digits = 0 if abs(gap) >= 10 else 1
    return f"{gap:+.{digits}f} pts".replace("-", "−")


def _events(count: int) -> str:
    return "1 event" if count == 1 else f"{count} events"


def _gaps(numbers: list[float | None]) -> list[float | None]:
    """Each option's gap to the best of the others: its lead over the next best
    when positive, its deficit to the best when negative."""
    gaps: list[float | None] = []
    for i, value in enumerate(numbers):
        others = [n for j, n in enumerate(numbers) if j != i and n is not None]
        gaps.append(round(value - max(others), 1) if value is not None and others else None)
    return gaps


# What a rule's events are, for the lists that give them as numbers.
_COUNTED = {
    "consecutive_away_days": "Paired away days",
    "consecutive_home_days": "Back-to-back home days",
    "expected_disruption": "Matches that may have to move",
    "move_notice": "Planned moves with less than full notice",
    "fixed_requirement_preferred": "Preferred home dates missed",
    "grass_away_round_one": "Grass-pitch teams starting away",
    "grass_season_edge": "Matches on grass early or late in the year",
    "home_away_balance": "Uneven home and away halves",
    "home_away_breaks": "Long runs of home or away matches",
    "home_between_european_legs": "Home matches between European legs",
    "kickoffs_apart": "Days with kickoffs close together",
    "late_kickoff_long_travel": "Late kickoffs after a long trip",
    "off_day_layout": "Rounds with the planned other-day matches",
    "preferred_weekday": "Matches on their planned days",
    "rematch_gap": "Pairs meeting again too soon",
    "rest_comfort": "Short rests between matches",
    "season_start_finish": "Lopsided season starts and finishes",
    "soft_venue_preference": "Matches on discouraged dates",
}


def _difference(diff: int, other: str) -> str:
    return f"{abs(diff)} {'more' if diff > 0 else 'fewer'} than {other}"


def _lead_text(
    name: str, numbers: list[float | None], counts: list[int], i: int, lead: bool
) -> str:
    """ "Back-to-back home days: 44 (2 more than the next best)": how often the rule
    applies here against the option that scores best on it among the others."""
    other = "the next best" if lead else "the best"
    if counts[i] == 0 and lead:
        return f"{name}: none"
    _, rival = max((n, j) for j, n in enumerate(numbers) if j != i and n is not None)
    reference = counts[rival]
    if reference == counts[i]:
        severity = "less" if lead else "more"
        return f"{name}: as often as {other} ({counts[i]}), but {severity} severe"
    return f"{name}: {counts[i]} ({_difference(counts[i] - reference, other)})"


def _option_summaries(
    soft: list[tuple[str, list[float | None], list[int]]], hard_counts: list[int]
) -> list[dict]:
    """One summary per option: the rules it leads on and trails on, in occurrences;
    one with no gap that large names where it trails most.

    `soft` is (rule name, soft points per option, occurrences per option);
    `hard_counts` the hard-rule violations per option. Which rules are named is
    decided on points, which weigh them; hard-rule gaps are always named.
    """
    count = len(hard_counts)
    soft_gaps = [(name, _gaps(numbers), numbers, events) for name, numbers, events in soft]
    hard = _gaps([-c for c in hard_counts])  # fewer violations is a lead
    summaries = []
    for i in range(count):
        leads: list[tuple[tuple[int, float], str]] = []
        trails: list[tuple[tuple[int, float], str]] = []
        if hard[i]:
            text = f"Hard rules broken: {hard_counts[i]} ({int(abs(hard[i]))} "
            if hard[i] > 0:
                leads.append(((0, 0.0), text + "fewer than the next best)"))
            else:
                trails.append(((0, 0.0), text + "more than the best)"))
        for name, gaps, numbers, events in soft_gaps:
            gap = gaps[i]
            if not gap or abs(gap) < _SUMMARY_GAP:
                continue
            entry = _lead_text(name, numbers, events, i, gap > 0)
            if gap > 0:
                leads.append(((1, -gap), entry))
            else:
                trails.append(((1, gap), entry))
        summary = {
            "leads": [text for _, text in sorted(leads)][:_SUMMARY_NAMES],
            "trails": [text for _, text in sorted(trails)][:_SUMMARY_NAMES],
            "note": "",
        }
        if not leads and not trails:
            behind = sorted(
                (gaps[i], name, numbers, events)
                for name, gaps, numbers, events in soft_gaps
                if (gaps[i] or 0) < 0
            )
            summary["note"] = "No large differences from the others."
            summary["trails"] = [
                _lead_text(name, numbers, events, i, False)
                for _, name, numbers, events in behind[:2]
            ]
            if not behind:
                summary["note"] = "Behind on no rule."
        summaries.append(summary)
    return summaries


def _published_rows(
    candidates: list[Candidate], evaluations: list[BaselineEvaluation], solved: int
) -> list[dict]:
    """How many of each solver option's league fixtures sit where a published
    list has them: on its day, or, where it publishes none, inside its window."""
    sections = []
    for evaluation in evaluations:
        days: dict[tuple, set[date]] = defaultdict(set)
        windows: dict[tuple, list[tuple[date, date]]] = defaultdict(list)
        for match in evaluation.matches:
            fixture = (match.competition_id, match.home_team, match.away_team)
            window = evaluation.provisional.get(match.key)
            if window:
                windows[fixture].append(window)
            else:
                days[fixture].add(match.date)

        def on_day(match: Match, days=days) -> bool:
            return match.date in days.get(
                (match.competition_id, match.home_team, match.away_team), ()
            )

        def in_window(match: Match, windows=windows) -> bool:
            fixture = (match.competition_id, match.home_team, match.away_team)
            return any(start <= match.date <= end for start, end in windows.get(fixture, ()))

        label = evaluation.source.label
        published_days = len(evaluation.matches) - len(evaluation.provisional)
        measures = [(f"Same date as in {label}", on_day, published_days)]
        if evaluation.provisional:
            measures.append(
                ("In its round window (no day published)", in_window, len(evaluation.provisional))
            )
        rows = []
        for text, test, out_of in measures:
            cells = [
                {"text": f"{sum(map(test, c.matches))} of {out_of}", "sub": "", "best": False}
                for c in candidates[:solved]
            ]
            cells += [{"text": "—", "sub": "", "best": False}] * (len(candidates) - solved)
            rows.append({"label": text, "cells": cells, "best": [False] * len(candidates)})
        sections.append({"title": f"Fixtures in common with {label}", "rows": rows})
    return sections


def _comparison_view(
    world: World,
    candidates: list[Candidate],
    options: list[dict],
    rule_ids: list[str],
    evaluations: Sequence[BaselineEvaluation] = (),
) -> dict | None:
    """The side-by-side table of the options, or None with one option.

    A soft rule row shows the soft points that rule adds to each option, so its
    best value is the one that adds most (or costs least). Hard-rule violations
    are the exception: fewer is better. Rules that add nothing in any option
    are listed once, not as rows.

    The last `len(evaluations)` candidates are published lists: shown in every
    row, but never marked best or counted in the summaries (#228).
    """
    if len(candidates) < 2:
        return None
    count = len(candidates)
    solved = count - len(evaluations)
    results = [{r.constraint_id: r for r in c.score.results} for c in candidates]
    kinds: dict[str, str] = {}
    for per_option in results:
        for rule_id, result in per_option.items():
            kinds.setdefault(rule_id, result.kind)

    def contribution(i: int, rule_id: str) -> float | None:
        result = results[i].get(rule_id)
        return None if result is None else round(result.total, 1)

    def row(label, numbers, texts, subs=None, higher_is_better=True) -> dict:
        best = _best(numbers[:solved], higher_is_better) + [False] * (count - solved)
        cells = [
            {"text": texts[i], "sub": subs[i] if subs else "", "best": best[i]}
            for i in range(count)
        ]
        return {"label": label, "cells": cells, "best": best}

    score_row = row(
        "Score out of 100",
        [round(option["points"], 1) for option in options],
        [option["points_text"] for option in options],
    )

    diffs = [_fixture_diff(world, candidates[0].matches, c.matches) for c in candidates[1:solved]]
    fixture_row = {
        "label": f"Fixtures that differ from {options[0]['short']}",
        "cells": [{"text": "baseline", "sub": "", "best": False}]
        + [
            {"text": f"{diff['count']} of {diff['total']}", "sub": "", "best": False}
            for diff in diffs
        ]
        + [{"text": "—", "sub": "", "best": False}] * (count - solved),
        "best": [False] * count,
    }

    headline_rules: list[str] = []
    headline_labels: dict[str, str] = {}
    for option in options:
        for headline in option["headlines"]:
            if headline["rule"] not in headline_rules:
                headline_rules.append(headline["rule"])
                text = headline["label"]
                headline_labels[headline["rule"]] = text[:1].upper() + text[1:]
    headline_rows = []
    for rule_id in headline_rules:
        shown = [
            {h["rule"]: h["value"] for h in option["headlines"]}.get(rule_id, "—")
            for option in options
        ]
        headline_rows.append(
            row(headline_labels[rule_id], [contribution(i, rule_id) for i in range(count)], shown)
            | {"rule": rule_id}
        )

    on_assumed = [
        f"{assumed_totals(e)[0]} on assumed days" if e.provisional else "" for e in evaluations
    ]
    hard_row = row(
        "Hard-rule violations",
        [option["hard_violations"] for option in options],
        [str(option["hard_violations"]) for option in options],
        subs=[""] * solved + on_assumed,
        higher_is_better=False,
    )

    soft_rows = []
    quiet: list[str] = []
    for rule_id in (rule for rule in kinds if kinds[rule] == "soft"):
        numbers = [contribution(i, rule_id) for i in range(count)]
        if all(n in (None, 0.0) for n in numbers):
            quiet.append(rule_name(rule_id))
            continue
        events = [results[i][rule_id].count if rule_id in results[i] else 0 for i in range(count)]
        soft_rows.append(
            (
                max(abs(n) for n in numbers if n is not None),
                row(
                    rule_name(rule_id),
                    numbers,
                    [_signed(n) if n is not None else "—" for n in numbers],
                    subs=[_events(n) if n else "" for n in events],
                )
                | {"rule": rule_id},
                numbers,
                events,
            )
        )
    soft_rows.sort(key=lambda entry: (-entry[0], entry[1]["label"]))
    quiet.sort()

    soft_totals = [option["soft_total"] for option in options]
    soft_row = row("Soft points", soft_totals, [f"{total:.0f}" for total in soft_totals])
    overall = [score_row, soft_row] + ([fixture_row] if diffs else [])
    sections = [{"title": "Overall", "rows": overall}]
    sections += _published_rows(candidates, evaluations, solved)
    if headline_rows:
        sections.append({"title": "Headline numbers", "rows": headline_rows})
    sections.append({"title": "Hard rules", "rows": [hard_row]})
    sections.append(
        {"title": "Soft points by rule, largest movement first", "rows": [e[1] for e in soft_rows]}
    )

    summaries = (
        _option_summaries(
            [
                (
                    _COUNTED.get(entry[1]["rule"], entry[1]["label"]),
                    entry[2][:solved],
                    entry[3][:solved],
                )
                for entry in soft_rows
            ],
            [option["hard_violations"] for option in options[:solved]],
        )
        if solved > 1
        else [{"leads": [], "trails": [], "note": "The only solver option."}]
    )
    summaries += [{"leads": [], "trails": [], "note": ""}] * (count - solved)
    columns = []
    for i, option in enumerate(options):
        tag = option["tag"]
        columns.append(
            {
                "index": i,
                "label": option["short"],
                "seed": candidates[i].seed or None,
                "tag": tag,
                "tag_short": _TAG_SHORT.get(tag),
                "published": i >= solved,
                "summary": summaries[i],
            }
        )
    return {
        "columns": columns,
        "sections": sections,
        "quiet": quiet,
        "baseline": options[0]["short"],
        "published": count - solved,
        "diffs": [
            {"label": option["short"], **diff}
            for option, diff in zip(options[1:solved], diffs, strict=True)
        ],
    }


# -- the overview cards a reader chooses from (#234) ------------------------------


def _holds_up(option: dict) -> dict | None:
    """The share of cup and European outcomes the option stays feasible in."""
    robustness = option["robustness"]
    if not robustness:
        return None
    sampled = robustness["mode"] == "sampled"
    pct, count = robustness["feasible_pct"], robustness["report"].outcomes
    if robustness["report"].feasible_share == 1:
        share = f"all {count} {'sampled' if sampled else 'possible'}"
    else:
        part = "over 99%" if pct == 100 else f"{'about ' if sampled else ''}{pct}%"
        share = f"{part} of {count}"
    return {
        "share": share,
        "outcomes": robustness["report"].outcomes,
        "mode": robustness["mode"],
    }


def _descriptions(candidates: list[Candidate]) -> list[list[str]]:
    """The plain-words summary of each solver option (#272)."""
    return describe_options(
        [
            OptionFacts(
                hard=candidate.score.hard_violations,
                rules={
                    r.constraint_id: (r.total, r.count, rule_name(r.constraint_id))
                    for r in candidate.score.soft_results()
                },
            )
            for candidate in candidates
        ]
    )


def _overview(
    options: list[dict], comparison: dict | None, descriptions: list[list[str]]
) -> list[dict]:
    """One card per option."""
    labels: dict[str, str] = {}
    for option in options:
        for headline in option["headlines"]:
            labels.setdefault(headline["rule"], headline["label"])
    empty = {"leads": [], "trails": [], "note": ""}
    columns = comparison["columns"] if comparison else [None] * len(options)
    return [
        {
            "label": option["label"],
            "sentences": descriptions[i] if i < len(descriptions) else [],
            "seed": column["seed"] if column else option["seed"],
            "tag": option["tag"],
            "published": bool(option["published"]),
            "points_text": option["points_text"],
            "points": option["points"],
            "band": option["band"],
            "hard_violations": option["hard_violations"],
            "hard_broken": option["hard_broken"],
            "numbers": [
                {
                    "label": label,
                    "value": {h["rule"]: h["value"] for h in option["headlines"]}.get(rule_id, "—"),
                    "of": {h["rule"]: h.get("of") for h in option["headlines"]}.get(rule_id),
                    "possible": {h["rule"]: h.get("possible") for h in option["headlines"]}.get(
                        rule_id
                    ),
                }
                for rule_id, label in labels.items()
            ],
            "holds": _holds_up(option),
            "notice": option["notice"],
            "assumed_weekday": bool(
                option["published"] and (option["published"]["split"] or {}).get("weekday_assumed")
            ),
            "summary": column["summary"] if column else empty,
        }
        for i, (option, column) in enumerate(zip(options, columns, strict=True))
    ]


# A rule entry's line that sends the reader to the calendar -> the entry it means.
_CALENDAR_POINTERS = {
    "Closed dates are listed under Calendar": "Closed dates (no matches)",
    "Discouraged dates are listed under Calendar": "Discouraged dates and periods",
    "The dates are listed under Calendar": "Required home matches",
    "The pairings and weights are listed under Calendar": "Rivalry fixtures",
    "The reserve dates are listed under Calendar": "Reserve dates (kept free for moved matches)",
}
# The round rules' dates are listed with the other full and fixed rounds.
_ROUND_DATE_RULES = {"fixed_round_dates", "full_round_on_date"}


def _rule_sections(rules: RuleList) -> list[dict]:
    """The rule list as the dialog draws it: each section and calendar entry with an
    anchor, and each pointer to the calendar a button that goes there (#272)."""
    anchors = {
        entry.title: f"rules-cal-{n}"
        for section in rules.sections
        if section.title == "Calendar"
        for n, entry in enumerate(section.entries)
    }

    def line(rule_id: str, text: str) -> Markup:
        for pointer, title in _CALENDAR_POINTERS.items():
            if pointer not in text:
                continue
            if rule_id in _ROUND_DATE_RULES:
                title = "Full, fixed and play-off dates"
            if title in anchors:
                return Markup(
                    '• <button type="button" class="jump-link" data-jump="{}">{} ↓</button>'
                ).format(anchors[title], text)
        return Markup("• {}").format(text)

    def body(entry: Entry) -> Markup:
        lines = [line(entry.rule_id, text) for text in entry.lines]
        return Markup("\n").join([Markup.escape(entry.text), *lines] if entry.text else lines)

    return [
        {
            "id": f"rules-{section.title.split()[0].lower()}",
            "title": section.title,
            "short": section.title.split()[0],
            "count": sum(1 for e in section.entries if e.rule_id),
            "intro": section.intro,
            "entries": [
                {
                    "title": entry.title,
                    "tag": entry.tag,
                    "rule_id": entry.rule_id,
                    "anchor": anchors.get(entry.title, "") if section.title == "Calendar" else "",
                    "body": body(entry),
                }
                for entry in section.entries
            ],
        }
        for section in rules.sections
    ]


def _names_a_later_year(text: str, year: int) -> bool:
    """Whether `text` dates something after `year`: "Thu 25 Feb 2027" or "2027-02-25", not
    "2026/27", "2027-28" or a file name."""
    later = year + 1
    return bool(re.search(rf"(?<![\w/.-]){later}(?![\w/]|-(?!\d\d-))", text))


def _within_year(season: Season) -> Season:
    """The season as its page shows it: no closed, reserved or preferred day after its own
    calendar year (#267). Scoring and solving read the whole season."""
    last = date(season.year, 12, 31)
    fields = {name: getattr(season, name) for name in Season.model_fields}
    for name, entries in fields.items():
        if not isinstance(entries, list):
            continue
        shown = []
        for entry in entries:
            first = getattr(entry, "start", None) or getattr(entry, "date", None)
            if first is not None and first > last:
                continue
            if first is not None and getattr(entry, "end", last) > last:
                entry = entry.model_copy(update={"end": last})
            shown.append(entry)
        fields[name] = shown
    return Season(**fields)


def _league_windows(world: World, season: Season) -> list[dict]:
    """Each league's first and last possible match day, in the season's order."""
    windows = []
    for competition in (world.competition(c) for c in season.competitions):
        start, end = competition_window(season, competition)
        windows.append(
            {
                "comp": competition.id,
                "name": competition.name,
                "gender": competition.gender,
                "teams": competition.teams,
                "from": start.isoformat(),
                "to": end.isoformat(),
            }
        )
    return windows


def _closures(world: World, season: Season) -> dict:
    """The days the season closes, as [first, last, reason, verified]: `venues` per
    ground (its other events among them) and `all` for every ground, whose rows end
    with the gender and competitions they are limited to ("" and [] for neither)."""
    venues: dict[str, list[list]] = defaultdict(list)
    for one in season.venue_blackouts:
        day = one.date.isoformat()
        venues[one.venue].append([day, day, one.reason, one.verified])
    for span in season.venue_blackout_ranges:
        venues[span.venue].append(
            [span.start.isoformat(), span.end.isoformat(), span.reason, span.verified]
        )
    everywhere = [
        [day := one.date.isoformat(), day, closure_reason(one.reason), one.verified, "", []]
        for one in season.global_blackouts
    ]
    everywhere += [
        [
            span.start.isoformat(),
            span.end.isoformat(),
            closure_reason(span.reason),
            span.verified,
            span.gender or "",
            span.competitions,
        ]
        for span in season.global_blackout_ranges
    ]
    return {
        "venues": {v: sorted(rows) for v, rows in sorted(venues.items()) if v in world.venues},
        "all": sorted(everywhere),
    }


def _tie_grounds(world: World, season: Season, commitments: CommitmentSet) -> dict:
    """The grounds home cup and European ties take, as [date, team, words, certain]
    per ground (#277), none after the season's own year (#267)."""
    grounds: dict[str, list[list]] = defaultdict(list)
    for tie in home_ties(world, season, commitments).ties:
        if tie.date.year > season.year:
            continue
        row = [tie.date.isoformat(), tie.team_id, tie.words(world), tie.certain]
        grounds[tie.venue].append(row)
    return dict(sorted(grounds.items()))


def _events_doc_url(season: Season) -> str | None:
    """The season's notes on events at the grounds, those without a date included."""
    name = f"docs/stadium-events-{season.year}.md"
    root = Path(__file__).resolve().parents[2]
    return f"{REPO_URL}/blob/main/{name}" if (root / name).exists() else None


def _breakable(label: str) -> Markup:
    """A solver label a narrow tab may break after its "+" (local+cpsat)."""
    return Markup("+<wbr>").join(label.split("+"))


def _playoff_views(world: World, season: Season) -> list[dict]:
    """The frame's play-off reservations, one entry per play-off round, for
    the "Play-off weeks" overview (#15)."""
    leagues = [world.competition(c) for c in season.competitions]
    grouped: dict[tuple[str, str], list] = {}
    for week in build_playoff_weeks(leagues):
        grouped.setdefault((week.competition_id, week.play_off_id), []).append(week)
    views = []
    for (competition_id, _), weeks in grouped.items():
        first = weeks[0]
        views.append(
            {
                "competition": world.competition(competition_id).name,
                "label": first.label,
                "reserves_league": first.reserves_league,
                "dates": [{"date": w.date, "iso_week": w.iso_week[1]} for w in weeks],
            }
        )
    return sorted(views, key=lambda v: v["dates"][0]["date"])


def _slot_views(world: World, season: Season, result: SolverResult) -> list[dict]:
    """The "Round slots" overview (#6): one block per distinct slot choice, naming
    the options that use it, so it can follow the selected option (#119)."""
    # A run with no options still has the planner's plan to show.
    owners = [
        (number, _slot_owner(candidate), candidate.slot_plans)
        for number, candidate in enumerate(result.candidates, start=1)
    ] or [(None, "the planner", result.slot_plans)]
    blocks: dict[tuple, dict] = {}
    for number, label, plans in owners:
        if not plans:
            continue
        key = tuple((league, tuple(plan.chosen)) for league, plan in plans.items())
        block = blocks.setdefault(key, {"options": [], "labels": [], "plans": plans})
        block["labels"].append(label)
        if number is not None:
            block["options"].append(number)
    if not blocks:
        return []

    competitions = [world.competition(c) for c in next(iter(blocks.values()))["plans"]]
    calendars = calendars_by_competition(build_calendar(world, season), competitions)
    for block in blocks.values():
        block["leagues"] = [
            _league_slots(world, world.competition(league), plan, calendars[league])
            for league, plan in block.pop("plans").items()
        ]
    return list(blocks.values())


def _slot_owner(candidate: Candidate) -> str:
    """The option's name, with its solver where the label does not already say it."""
    if candidate.solver and not candidate.label.startswith(candidate.solver):
        return f"{candidate.label} ({solver_short(candidate.solver)})"
    return option_titles(candidate.solver, candidate.label)[1]


def _league_slots(
    world: World, competition: Competition, plan: SlotPlan, calendar: SeasonCalendar
) -> dict:
    """One league's chosen slots and how far the slot choice narrowed the search."""
    return {
        "name": competition.name,
        "rounds": plan.rounds,
        "candidates": len(plan.candidates),
        "overlapping": plan.overlapping,
        "combinations": plan.combinations,
        "dates_log10": search_space_log10(plan, competition, calendar),
        "rows": [
            {
                "round": round_index,
                "kind": slot.kind,
                "start": slot.start,
                "end": slot.end,
                "default_day": slot.default_day,
                "clashes": [world.team_label(t) for t in slot.clashing_teams],
            }
            for round_index, slot in enumerate(plan.chosen, start=1)
        ],
    }


def _season_exclusions(world: World, season: Season) -> list[dict]:
    """Every date this season blacks out — global and venue-scoped, single
    dates and ranges alike — sorted by start date for the "Season exclusions"
    overview (espenhk/espenhk-hobby-projects#33). Merged here rather than in the template, which would
    render four separately-sorted blocks and put every range after every
    single date.
    """
    entries: list[dict] = []
    for blackout in season.global_blackouts:
        entries.append(
            {
                "start": blackout.date,
                "end": blackout.date,
                "reason": blackout.reason,
                "venue_label": None,
            }
        )
    for blackout_range in season.global_blackout_ranges:
        entries.append(
            {
                "start": blackout_range.start,
                "end": blackout_range.end,
                "reason": blackout_range.reason,
                "venue_label": None,
            }
        )
    for blackout in season.venue_blackouts:
        entries.append(
            {
                "start": blackout.date,
                "end": blackout.date,
                "reason": blackout.reason,
                "venue_label": world.venues[blackout.venue].name
                if blackout.venue in world.venues
                else blackout.venue,
            }
        )
    for blackout_range in season.venue_blackout_ranges:
        entries.append(
            {
                "start": blackout_range.start,
                "end": blackout_range.end,
                "reason": blackout_range.reason,
                "venue_label": world.venues[blackout_range.venue].name
                if blackout_range.venue in world.venues
                else blackout_range.venue,
            }
        )
    entries.sort(key=lambda e: (e["start"], e["end"]))
    return entries


_DIFFICULTY_COPY = {
    "easy": "Easy — most scenarios tried were already viable.",
    "moderate": "Took real search — a large share of scenarios hit a hard rule.",
    "hard": "A hard search — the vast majority of scenarios tried broke a hard rule.",
    "unknown": "",
}


def _search_stats_view(stats: SearchStats, leagues: Iterable[Competition] = ()) -> dict | None:
    """How hard the search had to work (espenhk/espenhk-hobby-projects#34), shaped for the template. `None`
    when nothing was tracked, as on the imported-schedule path, which builds a
    `SolverResult` without running a search."""
    if not stats.investigated:
        return None
    breakdown = [
        {
            "id": constraint_id,
            "name": rule_name(constraint_id),
            "description": describe(constraint_id, leagues),
            "count": count,
            "pct": 100.0 * count / stats.hard_violation_scenarios
            if stats.hard_violation_scenarios
            else 0.0,
        }
        for constraint_id, count in stats.hard_violation_counts.most_common()
    ]
    return {
        "investigated": stats.investigated,
        "feasible": stats.feasible,
        "feasible_pct": 100.0 * stats.feasible_rate,
        "hard_violation_scenarios": stats.hard_violation_scenarios,
        "hard_violation_pct": 100.0 * stats.hard_violation_scenarios / stats.investigated,
        "difficulty": stats.difficulty,
        "difficulty_label": _DIFFICULTY_COPY.get(stats.difficulty, ""),
        # A backend that solves passes rather than sampling scenarios has no difficulty read-out.
        "sampled": stats.samples_scenarios,
        "unit": "scenario" if stats.samples_scenarios else "solved pass",
        "breakdown": breakdown,
    }


def _ordered_results(score: Score) -> list[ConstraintResult]:
    """Hard rules first, then soft ordered by how much they moved the score."""
    hard = sorted(score.hard_results(), key=lambda r: (r.count == 0, r.constraint_id))
    soft = sorted(score.soft_results(), key=lambda r: -abs(r.total))
    return hard + soft


def _pinned_fixture_counts(entries: list[dict]) -> dict[str, int]:
    """How many fixtures each rule is drawn on; a rule absent here has nothing
    to show in the calendar."""
    counts: dict[str, int] = defaultdict(int)
    for entry in entries:
        for rule_id in {f["rule_id"] for f in entry["flags"] if not f["quiet"]}:
            counts[rule_id] += 1
    return counts


def _gross_movement(score: Score) -> float:
    """Total soft movement, the denominator of every rule's share (#34)."""
    return math.fsum(abs(r.total) for r in score.soft_results())


def _scoring_view(score: Score, gross: float) -> dict:
    """The numbers behind the 0-100 score, so the page can show its working."""
    return {
        "feasible": score.feasible,
        "hard_violations": score.hard_violations,
        "raw_soft": score.soft_total,
        "num_matches": score.num_matches,
        "soft_per_match": score.soft_per_match,
        "soft_scale": SOFT_SCALE,
        "saturation": score.soft_saturation,
        "ceiling": INFEASIBLE_CEILING,
        "points": score.points,
        "gross": gross,
        # Worked examples for the explanation, from the same curve as `points`.
        "example_zero": points_for_soft_per_match(0.0),
        "example_per_match": 5.5,
        "example_points": points_for_soft_per_match(5.5),
    }


def _coverage(result: ConstraintResult) -> dict | None:
    """How many of a rule's opportunities it used, when the rule reports them (#34)."""
    if result.achieved is None or not result.opportunities:
        return None
    return {
        "achieved": result.achieved,
        "opportunities": result.opportunities,
        "unit": COVERAGE_UNITS.get(result.constraint_id, "opportunities"),
        "pct": 100.0 * result.achieved / result.opportunities,
    }


def _soft_summary(score: Score, gross: float, world: World, pinned: dict[str, int]) -> dict:
    """Every soft rule grouped by effect, and how the gains and costs net out."""
    soft = score.soft_results()
    rows = [_result_row(r, world, pinned, full=True, gross=gross) for r in soft]
    helped = math.fsum(r.total for r in soft if r.total > 0)
    hurt = math.fsum(r.total for r in soft if r.total < 0)
    moved = helped - hurt
    return {
        "count": len(soft),
        "helping": sorted((row for row in rows if row["total"] > 0), key=lambda row: -row["total"]),
        "hurting": sorted((row for row in rows if row["total"] < 0), key=lambda row: row["total"]),
        "neutral": [row["name"] for row in rows if row["total"] == 0],
        "helped": helped,
        "hurt": hurt,
        "net": score.soft_total,
        "gain_pct": 100.0 * helped / moved if moved else 0.0,
    }


def _result_row(
    result: ConstraintResult,
    world: World,
    pinned: dict[str, int],
    full: bool = False,
    gross: float = 0.0,
) -> dict:
    # A rule's fixtures are listed by the page from the fixture flags, so only
    # the events that point at no fixture are spelled out here.
    if pinned.get(result.constraint_id):
        result = replace(result, events=[e for e in result.events if not e.match_keys])
    # Soft rules are weighed as a share of the season's total movement, so rules
    # sit on one scale; hard rules are counted, not weighed.
    share = 100.0 * abs(result.total) / gross if result.kind == "soft" and gross else None
    return {
        "id": result.constraint_id,
        "name": rule_name(result.constraint_id),
        "kind": result.kind,
        "total": result.total,
        "share": share,
        "count": result.count,
        "description": describe(result.constraint_id, _leagues(world)),
        # A handful of concrete examples: enough to judge whether the number
        # means anything, not so many that the page becomes a log file.
        "examples": [e.detail for e in result.events[: (8 if full else 3)] if e.detail],
        "more": max(0, len([e for e in result.events if e.detail]) - (8 if full else 3)),
        # Per-team/per-club occurrence counts, shown instead of the raw
        # example list when a "biggest upsides"/"problems" entry is expanded
        # (espenhk/espenhk-hobby-projects#61).
        "occurrences": _entity_counts(world, result),
        "pinned": pinned.get(result.constraint_id, 0),
        "coverage": _coverage(result),
    }


def _classify_events(world: World, events: list[Event]) -> tuple[list[Event], list[Event]]:
    """Split a rule's team-scoped events into club-coupling ones (two teams of
    the same club, as the back-to-back-day rules produce) and ordinary
    single-team ones."""
    club_events: list[Event] = []
    team_events: list[Event] = []
    for event in events:
        if not event.team_ids:
            continue
        clubs = {world.team(t).club_id for t in event.team_ids}
        if len(event.team_ids) > 1 and len(clubs) == 1:
            club_events.append(event)
        else:
            team_events.append(event)
    return club_events, team_events


def _count_by_club(world: World, club_events: list[Event]) -> dict[str, int]:
    """Tally already-classified club-coupling events by club id, so the
    attribution rule — `team_ids[0]` names the club — lives in one place."""
    counts: dict[str, int] = defaultdict(int)
    for event in club_events:
        counts[world.team(event.team_ids[0]).club_id] += 1
    return counts


def _entity_counts(world: World, result: ConstraintResult) -> list[dict]:
    """How many of this rule's events touch each team (or each dual club, for
    the club-coupling rules), most frequent first. `[]` for a rule whose
    events carry no `team_ids`, e.g. `preferred_weekday`.

    Picks whichever event shape is larger, matching `_fairness_row_for`, so
    the two report sections can't disagree about which bucket a mixed-shape
    rule's occurrences come from.
    """
    club_events, team_events = _classify_events(world, result.events)
    if not club_events and not team_events:
        return []
    counts: dict[str, int] = defaultdict(int)
    if len(club_events) >= len(team_events):
        for club_id, n in _count_by_club(world, club_events).items():
            counts[world.club(club_id).name] = n
    else:
        for event in team_events:
            for team_id in event.team_ids:
                counts[world.team_label(team_id)] += 1
    return [
        {"label": label, "count": n}
        for label, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _competition_colors(world: World) -> dict[str, dict]:
    """One (text, background) colour pair per competition id (espenhk/espenhk-hobby-projects#77), the
    background a light tint of the same hue so a competition's calendar dot
    and its combined-view tag read as one colour. A competition with no
    `color` is omitted; callers fall back to `_DEFAULT_COMP_COLOR`."""
    return {
        competition.id: {"fg": competition.color, "bg": _tint(competition.color)}
        for competition in world.competitions.values()
        if competition.color
    }


def _calendar_legend(
    world: World, competition_colors: dict[str, dict], only: set[str] | None = None
) -> list[dict]:
    """Competition name -> dot colour, for the month calendar's colour key
    (espenhk/espenhk-hobby-projects#77). A dot's `title` only surfaces on desktop hover, no help on the
    phone this view targets, so the legend is how a reader learns what a
    colour means. `only` keeps the competitions that have a date in view."""
    rows = sorted(
        (
            {
                "id": competition.id,
                "name": competition.name,
                "short": competition.short_name,
                "color": competition_colors[competition.id]["fg"],
                "bg": competition_colors[competition.id]["bg"],
            }
            for competition in world.competitions.values()
            if competition.id in competition_colors and (only is None or competition.id in only)
        ),
        key=lambda row: row["name"],
    )
    # Competitions with one tag (a cup's editions) share a colour and a row.
    return list({row["short"]: row for row in reversed(rows)}.values())[::-1]


def possible_pairs(world: World, matches: list[Match], side: str) -> int:
    """The most back-to-back days a schedule could give on `side` ("home_team" or
    "away_team"): for each club with a men's and a women's team playing in these matches,
    as many as the one with fewer such matches has (#272)."""
    played = Counter(getattr(match, side) for match in matches)
    in_league = {team for match in matches for team in (match.home_team, match.away_team)}
    possible = 0
    for club in world.clubs.values():
        teams = [t for t in club.teams if t.level == "senior" and t.id in in_league]
        for men in (t for t in teams if t.gender == "men"):
            for women in (t for t in teams if t.gender == "women"):
                possible += min(played[men.id], played[women.id])
    return possible


def _headlines(world: World, candidate: Candidate) -> list[dict]:
    """The three numbers a reader checks first."""
    score = candidate.score
    matches = candidate.matches
    headlines: list[dict] = []
    # Each headline names its rule: the comparison table reads it to rank the headline.

    weekday = score.result("preferred_weekday")
    if weekday is not None and matches:
        headlines.append(
            {
                "value": f"{100.0 * weekday.count / len(matches):.0f}%",
                "label": "on their planned days",
                "rule": "preferred_weekday",
            }
        )

    if headlines:
        headlines[0]["of"] = f"({weekday.count} of {len(matches)})"

    home_pairs = score.result("consecutive_home_days")
    if home_pairs is not None:
        headlines.append(
            {
                "value": str(home_pairs.count),
                "possible": possible_pairs(world, matches, "home_team"),
                "label": "back-to-back home days",
                "rule": "consecutive_home_days",
            }
        )

    away_pairs = score.result("consecutive_away_days")
    if away_pairs is not None:
        headlines.append(
            {
                "value": str(away_pairs.count),
                "possible": possible_pairs(world, matches, "away_team"),
                "label": "paired away days within travel range",
                "rule": "consecutive_away_days",
            }
        )

    return headlines


def _club_event_counts(world: World, result: ConstraintResult | None) -> dict[str, int]:
    if result is None:
        return {}
    club_events, _ = _classify_events(world, result.events)
    return _count_by_club(world, club_events)


def _club_headlines(
    world: World, candidate: Candidate, dual_club_ids: set[str]
) -> dict[str, list[dict]]:
    """The same three headline numbers as `_headlines`, narrowed to one club's
    matches — what the calendar's club filter shows once a club is selected
    (espenhk/espenhk-hobby-projects#61). Keyed by club id and consumed as JSON, never rendered server-side,
    since the selection happens client-side.
    """
    score = candidate.score
    club_matches: dict[str, list[Match]] = defaultdict(list)
    for match in candidate.matches:
        home_club = world.team(match.home_team).club_id
        away_club = world.team(match.away_team).club_id
        club_matches[home_club].append(match)
        if away_club != home_club:
            club_matches[away_club].append(match)

    home_pairs = _club_event_counts(world, score.result("consecutive_home_days"))
    away_pairs = _club_event_counts(world, score.result("consecutive_away_days"))

    headlines: dict[str, list[dict]] = {}
    for club_id, matches in club_matches.items():
        on_day = sum(
            1
            for m in matches
            if m.date.weekday()
            == WEEKDAYS.index(world.competition(m.competition_id).preferred_weekday)
        )
        rows = [
            {"value": str(len(matches)), "label": "matches"},
            {
                "value": f"{100.0 * on_day / len(matches):.0f}%" if matches else "—",
                "label": "on their planned days",
            },
        ]
        if club_id in dual_club_ids:
            rows.append(
                {"value": str(home_pairs.get(club_id, 0)), "label": "back-to-back home days"}
            )
            rows.append(
                {
                    "value": str(away_pairs.get(club_id, 0)),
                    "label": "paired away days within travel range",
                }
            )
        headlines[club_id] = rows
    return headlines


def _club_unpinned(
    world: World, candidate: Candidate, rule_index: dict[str, int]
) -> dict[str, list[list]]:
    """Per club, the events that point at no fixture, as `[rule, total, count]`.

    A club's scorecard figures are otherwise summed from the fixture flags on
    the page; these are the season-level events no fixture carries. Attributed
    as `_event_groups` attributes pinned events, so the two halves agree.
    """
    totals: dict[str, dict[int, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))
    for result in candidate.score.results:
        if result.constraint_id in _INVERSE_RULES:
            continue
        rule = rule_index[result.constraint_id]
        club_events, team_events = _classify_events(world, result.events)
        by_club = len(club_events) >= len(team_events)
        for event in club_events if by_club else team_events:
            if event.match_keys:
                continue
            clubs = {world.team(team_id).club_id for team_id in event.team_ids}
            for club_id in clubs:
                entry = totals[club_id][rule]
                entry[0] += event.delta
                entry[1] += 1
    return {
        club_id: [
            [rule, round(total, 2), count] for rule, (total, count) in sorted(by_rule.items())
        ]
        for club_id, by_rule in totals.items()
    }


def _match_entries(
    world: World,
    candidate: Candidate,
    dual_club_ids: set[str],
    competition_colors: dict[str, dict] | None = None,
) -> list[dict]:
    """One flat, chronologically sorted list of every match this option plays,
    with everything the per-competition and combined views need.

    Built once per option so the views agree by construction, with no second
    pass that could disagree with the score.
    """
    matches = candidate.matches
    competition_colors = competition_colors or {}
    flags = _match_flags(world, candidate)

    entries: list[dict] = []
    for match in sorted(matches, key=lambda m: (m.date, m.competition_id, m.home_team)):
        competition = world.competition(match.competition_id)
        comp_color = competition_colors.get(match.competition_id, _DEFAULT_COMP_COLOR)
        entries.append(
            {
                "key": match.key,
                "date": match.date,
                "kickoff_time": match.kickoff_time,
                "home_team": match.home_team,
                "away_team": match.away_team,
                "venue_id": match.venue,
                "home": world.team_label(match.home_team),
                "flags": flags.get(match.key, []),
                "leg": match.leg,
                "round_index": match.round_index,
                "competition_id": match.competition_id,
                "competition_name": competition.name,
                "competition_short": competition.short_name,
                "comp_fg": comp_color["fg"],
                "comp_bg": comp_color["bg"],
            }
        )
    return entries


# Net points a fixture needs for its card edge to turn green / amber.
TINT_GOOD = 5.0
TINT_COST = -3.0

# Score bands for the gauge beside the total (#39): at or above STRONG is strong,
# at or above FAIR is fair, below is weak.
SCORE_STRONG = 80
SCORE_FAIR = 60


def _score_band(points: float) -> str:
    return "strong" if points >= SCORE_STRONG else "fair" if points >= SCORE_FAIR else "weak"


def _club_key(world: World) -> list[dict]:
    """Every club's short name beside its full name, for the legend's abbreviation key (#39)."""
    return [
        {"short": club.short_name, "name": club.name, "cls": payload.club_class(club.id)}
        for club in sorted(world.clubs.values(), key=lambda c: c.name)
    ]


def _preferred_days(world: World, competition_ids) -> dict[str, int]:
    """Each league's preferred weekday as the browser numbers days (0 = Sunday)."""
    return {
        competition.id: (WEEKDAYS.index(competition.preferred_weekday) + 1) % 7
        for competition in world.competitions.values()
        if competition.id in competition_ids
    }


# Rules whose reward is the common case: their fixtures stay quiet and the
# report badges the exceptions instead (#29).
_INVERSE_RULES = {"preferred_weekday"}


def _rule_ids(candidates: list[Candidate]) -> list[str]:
    """Every rule scored in any candidate, registry order first."""
    seen = {r.constraint_id for c in candidates for r in c.score.results}
    known = [rule_id for rule_id in BADGE_LABELS if rule_id in seen]
    return known + sorted(seen - set(known))


def _match_flags(world: World, candidate: Candidate) -> dict[str, list[dict]]:
    """Each match's scoring flags, from the score's events.

    An event pinned to several matches is split equally between them, so a
    rule's flags add up to its total less its unpinned events. Rules in
    `_INVERSE_RULES` mark their rewarded matches `quiet` and flag the others,
    at no points, instead.
    """
    by_key = {m.key: m for m in candidate.matches}
    flags: dict[str, list[dict]] = defaultdict(list)
    for result in candidate.score.results:
        inverse = result.constraint_id in _INVERSE_RULES
        group_of = _event_groups(world, result)
        for event in result.events:
            for key in event.match_keys:
                flags[key].append(
                    {
                        "rule_id": result.constraint_id,
                        "delta": event.delta / len(event.match_keys),
                        "detail": "" if inverse else event.detail,
                        "shared_by": 1 if inverse else len(event.match_keys),
                        "quiet": inverse,
                        "group": "" if inverse else group_of(event, by_key[key]),
                    }
                )

    for rule_id in _INVERSE_RULES:
        result = candidate.score.result(rule_id)
        if result is None or not result.events:
            continue
        # What an on-day match of each competition earned, so an off-day
        # fixture can say what it misses.
        reward: dict[str, float] = {}
        for event in result.events:
            for key in event.match_keys:
                reward[by_key[key].competition_id] = event.delta / len(event.match_keys)
        for match in candidate.matches:
            competition = world.competition(match.competition_id)
            preferred = getattr(competition, "preferred_weekday", None)
            if preferred is None or match.date.weekday() == WEEKDAYS.index(preferred):
                continue
            missed = reward.get(
                match.competition_id, competition.weights.get(rule_id, PreferredWeekday.weight)
            )
            flags[match.key].append(
                {
                    "rule_id": rule_id,
                    "delta": 0.0,
                    "detail": (
                        f"{match.date.strftime('%A')}; {competition.name} prefers "
                        f"{preferred.capitalize()}" + (f" (misses +{missed:g})" if missed else "")
                    ),
                    "shared_by": 1,
                    "quiet": False,
                    "group": competition.name,
                }
            )
    return flags


def _event_groups(world: World, result: ConstraintResult):
    """`group(event, match)` -> the team (or dual club) the event is about, as
    the page's lists of a rule's fixtures head them; "" when it has none. Uses
    `_entity_counts`'s choice of team or club, applied to the pinned events."""
    club_events, team_events = _classify_events(world, result.events)
    by_club = len(club_events) >= len(team_events)
    in_bucket = {id(e) for e in (club_events if by_club else team_events)}

    def group(event: Event, match: Match) -> str:
        if id(event) not in in_bucket:
            return ""
        if by_club:
            return world.club(world.team(event.team_ids[0]).club_id).name
        playing = [t for t in event.team_ids if t in (match.home_team, match.away_team)]
        return world.team_label((playing or event.team_ids)[0])

    return group


def _flag_legend(options: list[dict], hard_ids: set[str], leagues: list[Competition]) -> list[dict]:
    """The badges that appear in at least one option, once each per polarity."""
    shown: dict[str, set[str]] = defaultdict(set)
    for option in options:
        for entry in option["league_entries"]:
            for flag in entry["flags"]:
                if flag["quiet"]:
                    continue
                if flag["rule_id"] in hard_ids:
                    shown[flag["rule_id"]].add("broken")
                else:
                    shown[flag["rule_id"]].add("good" if flag["delta"] > 0 else "cost")
    order = {rule_id: i for i, rule_id in enumerate(BADGE_LABELS)}
    return [
        {
            "id": rule_id,
            "label": badge_label(rule_id),
            "description": describe(rule_id, leagues),
            "polarities": sorted(polarities),
        }
        for rule_id, polarities in sorted(shown.items(), key=lambda kv: order.get(kv[0], 99))
    ]


def _competition_views(world: World, entries: list[dict]) -> list[dict]:
    by_competition: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        by_competition[entry["competition_id"]].append(entry)

    views: list[dict] = []
    for competition_id, comp_entries in sorted(by_competition.items()):
        competition = world.competition(competition_id)
        rounds: dict[int, list[dict]] = defaultdict(list)
        # Within a round: by date, then kickoff, then home team, as a reader scans it.
        for entry in sorted(comp_entries, key=_reading_order):
            rounds[entry["round_index"]].append(entry)

        views.append(
            {
                "id": competition_id,
                "kind": "league",
                "name": competition.name,
                "meta": (
                    f"{len(comp_entries)} matches over {len(rounds)} rounds · "
                    f"prefers {competition.preferred_weekday}"
                ),
                "rounds": [
                    {
                        "title": f"Round {round_index + 1}",
                        "text": f"{_round_date_label(round_entries)} · leg {round_entries[0]['leg']}",
                        "matches": round_entries,
                    }
                    # In playing order: a round's number is its pairing's, not its date.
                    for round_index, round_entries in sorted(
                        rounds.items(), key=lambda kv: (min(e["date"] for e in kv[1]), kv[0])
                    )
                ],
            }
        )
    return views


def _reading_order(entry: dict) -> tuple:
    """Date, then kickoff (an untimed entry after the timed ones), then home team."""
    return (
        entry["date"],
        entry.get("kickoff_time") or "99:99",
        entry.get("home", entry.get("team", "")),
    )


def _combined_calendar_view(
    entries: list[dict], extra_days: list[date] | None = None
) -> list[dict]:
    """Every league's matches, plus every cup's per-team round dates, merged
    into one calendar, grouped by ISO week.

    Round numbers don't line up across competitions running different round
    counts, so week-of-year is the only grouping that interleaves them (espenhk/espenhk-hobby-projects#24).
    The sort key falls back to a cup entry's team name where a league entry
    has `home`, so both shapes interleave by date without a KeyError.

    `extra_days` are fallback dates: their weeks exist even with nothing else
    in them, so a ghost fixture has a week to stand in.
    """
    weeks: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for day in extra_days or ():
        iso_year, iso_week, _ = day.isocalendar()
        weeks.setdefault((iso_year, iso_week), [])
    for entry in entries:
        iso_year, iso_week, _ = entry["date"].isocalendar()
        weeks[(iso_year, iso_week)].append(entry)

    views: list[dict] = []
    for (iso_year, iso_week), week_entries in sorted(weeks.items()):
        week_entries = sorted(
            week_entries,
            key=lambda e: (e["date"], e["competition_name"], e.get("home", e.get("team", ""))),
        )
        views.append(
            {
                "label": f"Week {iso_week}, {iso_year}",
                "dates": _round_date_label(week_entries),
                "start": date.fromisocalendar(iso_year, iso_week, 1),
                "matches": week_entries,
            }
        )
    return views


def _combined_list_view(entries: list[dict]) -> list[dict]:
    """The same merged league + cup entries as `_combined_calendar_view`, as
    one flat chronological list rather than grouped by week."""
    return sorted(
        entries,
        key=lambda e: (
            e["date"],
            e.get("kickoff_time") or "99:99",
            e["competition_id"],
            e.get("home", e.get("team", "")),
        ),
    )


def _month_calendar_view(
    entries: list[dict], extra_days: list[date] | None = None
) -> tuple[list[dict], list[dict]]:
    """A month-grid calendar (espenhk/espenhk-hobby-projects#77): one cell per day, with at most one dot per
    competition that has something on it.

    Returns `(months, day_details)` — the grid itself, one entry per month
    spanned, each a list of Monday-first weeks; and every date with an entry,
    for the page to show when a day is tapped. The details are keyed by date
    rather than inlined, so a day appearing as both an in-month cell and the
    next month's padding isn't encoded twice.
    """
    if not entries:
        return [], []

    by_day: dict[date, list[dict]] = defaultdict(list)
    for entry in entries:
        by_day[entry["date"]].append(entry)

    months: list[dict] = []
    spanned = [*by_day, *(extra_days or ())]
    cursor = date(min(spanned).year, min(spanned).month, 1)
    last = date(max(spanned).year, max(spanned).month, 1)
    while cursor <= last:
        months.append(_month_grid(cursor))
        cursor = (
            date(cursor.year + 1, 1, 1)
            if cursor.month == 12
            else date(cursor.year, cursor.month + 1, 1)
        )

    day_details = [
        {
            "date_iso": day.isoformat(),
            "label": f"{day:%A} {day.day} {day:%B %Y}",
            "competition_ids": _day_competitions(day_entries),
            # Earliest kickoff first; an entry without one — every cup and
            # European entry — sorts after the timed ones, not before them.
            "matches": sorted(
                day_entries,
                key=lambda e: (
                    e.get("kickoff_time") or "99:99",
                    e["competition_name"],
                    e.get("home", e.get("team", "")),
                ),
            ),
        }
        for day, day_entries in sorted(by_day.items())
    ]
    return months, day_details


def _month_grid(month_start: date) -> dict:
    """One calendar month's Monday-first weeks as ISO dates, with `None` for
    the days of neighbouring months: every week is a full row, but a date
    appears only once in the grid (as its own month's cell)."""
    weeks = [
        [day.isoformat() if day.month == month_start.month else None for day in week]
        for week in calendar.Calendar(firstweekday=0).monthdatescalendar(
            month_start.year, month_start.month
        )
    ]
    return {
        "label": month_start.strftime("%B %Y"),
        "key": month_start.strftime("%Y-%m"),
        "weeks": weeks,
    }


def _day_competitions(day_entries: list[dict]) -> list[str]:
    """One competition id per competition present on the day (espenhk/espenhk-hobby-projects#77), however
    many of its matches fall on it, ordered by competition name."""
    names = {entry["competition_id"]: entry["competition_name"] for entry in day_entries}
    return sorted(names, key=lambda cid: names[cid])


def _round_fixtures(entries: list[dict], competition_id: str, round_index: int) -> list[dict]:
    """The entries of one cup or European round, sorted the way a calendar
    reads — by date, then team."""
    return sorted(
        (
            entry
            for entry in entries
            if entry["competition_id"] == competition_id and entry["round_index"] == round_index
        ),
        key=lambda entry: (entry["date"], entry["team"]),
    )


def _cup_views(cup_schedules: list[CupSchedule], cup_entries: list[dict]) -> list[dict]:
    """Cup rounds, in the same shape `_competition_views` uses for leagues.

    Pairings are drawn round by round, so there is no home-vs-away fixture
    list: each entered team has its own date, side of the tie and, once drawn,
    opponent.
    """
    views: list[dict] = []
    for schedule in sorted(cup_schedules, key=lambda s: s.competition_id):
        team_count = len(schedule.rounds[0].dates) if schedule.rounds else 0
        views.append(
            {
                "id": schedule.competition_id,
                "kind": "cup",
                "name": schedule.competition_name,
                "meta": (
                    f"{team_count} teams entered · dates are per team, not fixtures · until a draw "
                    "is made, home/away is assumed per NM rules (away for the first three rounds, "
                    "then alternating; final always neutral)"
                ),
                "rounds": [
                    _cup_round(placement, _round_fixtures(cup_entries, schedule.competition_id, i))
                    for i, placement in enumerate(schedule.rounds)
                ],
            }
        )
    return views


def _cup_round(placement: CupRoundPlacement, fixtures: list[dict]) -> dict:
    if placement.spread_days == 0:
        dates = _standalone_date(placement.earliest_date)
    else:
        dates = f"{short_date(placement.earliest_date)} – {_standalone_date(placement.latest_date)}"
    drawn = any(f["opponent"] != "TBD" for f in fixtures)
    venue_summary = _cup_venue_summary(placement.venue_type, drawn)
    return {
        "note": placement.note,
        "title": placement.round_name,
        "text": f"{dates} · {venue_summary}",
        "fixtures": fixtures,
    }


def _cup_entries(
    world: World,
    cup_schedules: list[CupSchedule],
    competition_colors: dict[str, dict],
    commitments: CommitmentSet | None = None,
) -> list[dict]:
    """Cup rounds at one row per entered team per round, so the combined views
    can merge them with league entries.

    A round a team has no commitment to, in a cup where it has others, is one it
    is out of and gets no row (#275).
    """
    chances = {
        (c.team_id, c.competition_id, c.date): c.reached_probability for c in commitments or ()
    }
    entered = {(team, competition) for team, competition, _ in chances}
    entries: list[dict] = []
    for schedule in cup_schedules:
        comp_color = competition_colors.get(schedule.competition_id, _DEFAULT_COMP_COLOR)
        competition = world.competitions.get(schedule.competition_id)
        rounds = {r.id: r for r in competition.cup_rounds} if competition else {}
        for round_index, placement in enumerate(schedule.rounds):
            round_ = rounds.get(placement.round_id)
            ties = {t.team: t for t in round_.ties} if round_ else {}
            for team_id, team_date in placement.dates.items():
                chance = chances.get((team_id, schedule.competition_id, team_date))
                if chance is None and (team_id, schedule.competition_id) in entered:
                    continue
                tie = ties.get(team_id)
                venue_type = placement.venue_type
                if tie and tie.home is not None:
                    venue_type = "home" if tie.home else "away"
                label = _cup_venue_label(world, team_id, venue_type)
                if tie and tie.venue:
                    label = world.venue(tie.venue).name
                elif tie and tie.ground:
                    label = tie.ground
                entries.append(
                    {
                        "date": team_date,
                        "competition_id": schedule.competition_id,
                        "competition_name": schedule.competition_name,
                        "competition_short": schedule.competition_short_name,
                        "comp_fg": comp_color["fg"],
                        "comp_bg": comp_color["bg"],
                        "round_index": round_index,
                        "round_name": placement.round_name,
                        "team_id": team_id,
                        "team": world.team_short_label(team_id),
                        "venue_type": venue_type,
                        "venue_label": label,
                        "venue_id": tie.venue if tie else None,
                        "opponent": tie.opponent_label() if tie else "TBD",
                        "opponent_teams": _tracked_opponents(world, competition, tie),
                        "draw_date": round_.draw_date if round_ else None,
                        "certain": None if chance is None else chance >= 1.0,
                    }
                )
    return entries


def _name_key(name: str, aa: str) -> str:
    """A club's name as its id spells it: "Bodø/Glimt" is `bodo_glimt`."""
    folded = name.lower().replace("ø", "o").replace("æ", "ae").replace("å", aa)
    return "".join(c for c in folded if c.isalnum())


def _tracked_opponents(
    world: World, competition: Competition | None, tie: CupTie | None
) -> list[str]:
    """The teams of `competition` that `tie` names as opponents, so the page can list a
    tie between two of them once (#277)."""
    if competition is None or tie is None:
        return []
    names = tie.possible_opponents or [tie.opponent]
    keys = {_name_key(name, aa) for name in names for aa in ("a", "aa")}
    return [
        team_id
        for team_id in competition.teams
        if (team := world.teams.get(team_id)) and _name_key(team.club_id, "a") in keys
    ]


def _cup_venue_label(world: World, team_id: str, venue_type: str) -> str:
    if venue_type == "home":
        return world.home_venue_of(team_id).name
    if venue_type == "neutral":
        return f"{NEUTRAL_CUP_VENUE} (neutral)"
    return "Away (opponent's ground)"


def _cup_venue_summary(venue_type: str, drawn: bool = False) -> str:
    if drawn:
        return "Ties drawn"
    if venue_type == "home":
        return "Home leg · opponent drawn later"
    if venue_type == "neutral":
        return f"Final · neutral ground ({NEUTRAL_CUP_VENUE})"
    return "Away leg · opponent drawn later"


def _european_views(
    european_competitions: list[Competition],
    resolved_legs: ResolvedLegs,
    european_entries: list[dict],
) -> list[dict]:
    """European qualifying rounds, in the shape `_cup_views` uses for cups.

    The difference: UEFA draws pairings well ahead, so an opponent is often
    known and shown directly, "TBD" only where the tie still hangs on another
    result. Home/away likewise comes straight from `EuropeanTie.home_leg`
    rather than being inferred as a cup's `venue_type` is.
    """
    views: list[dict] = []
    for competition in sorted(european_competitions, key=lambda c: c.id):
        count = len(competition.european_rounds)
        if competition.is_main_tournament:
            meta = (
                f'{count} matchday(s)/round(s) tracked · every reachable team shown with opponent "TBD" '
                "— pairings aren't drawn this far ahead"
            )
        else:
            meta = (
                f"{count} qualifying round(s) tracked · opponent and home/away shown where UEFA has "
                'confirmed them, "TBD" where the tie is still conditional on another result'
            )
        rounds = []
        for i, round_ in enumerate(competition.european_rounds):
            dates = _european_round_date_label(resolved_legs[(competition.id, round_.id)])
            rounds.append(
                {
                    "note": round_.note,
                    "title": round_.name,
                    "text": dates,
                    "fixtures": _round_fixtures(european_entries, competition.id, i),
                }
            )
        views.append(
            {
                "id": competition.id,
                "kind": "european",
                "name": competition.name,
                "meta": meta,
                "rounds": rounds,
            }
        )
    return views


def _round_legs(first_date: date, second_date: date) -> list[tuple[str | None, date]]:
    """The real matches a resolved round's two leg dates represent: two
    labelled entries for a genuine tie, or one unlabelled entry when both
    legs share a date, which means a single match rather than a tie.

    A qualifying round's legs never share a UEFA date, so this only collapses
    a main tournament's adapted single-date rounds — otherwise a league-phase
    matchday would emit "first leg" and "second leg" rows for one match.
    """
    if first_date == second_date:
        return [(None, first_date)]
    return [("first", first_date), ("second", second_date)]


def _european_entries(
    world: World,
    european_competitions: list[Competition],
    resolved_legs: ResolvedLegs,
    competition_colors: dict[str, dict],
    commitments: CommitmentSet | None = None,
) -> list[dict]:
    """European rounds at one row per entered team per leg, so the combined
    views can merge them with league and cup entries. Tagged `is_european` so
    the page picks the opponent-aware card.
    """
    chances = {
        (c.team_id, c.competition_id, c.date): c.reached_probability for c in commitments or ()
    }
    entries: list[dict] = []
    for competition in european_competitions:
        comp_color = competition_colors.get(competition.id, _DEFAULT_COMP_COLOR)
        for round_index, round_ in enumerate(competition.european_rounds):
            for tie in round_.ties:
                dates = tie.leg_dates(resolved_legs[(competition.id, round_.id)])
                for leg_label, leg_date in _round_legs(*dates):
                    venue_type = _european_venue_type(tie.home_leg, leg_label)
                    round_name = f"{round_.name} ({leg_label} leg)" if leg_label else round_.name
                    chance = chances.get((tie.team, competition.id, leg_date))
                    at_venue = tie.first_leg_venue if venue_type == "home" else None
                    if leg_label == "second":
                        at_venue = None
                    label = _european_venue_label(world, tie.team, venue_type)
                    if at_venue:
                        label = world.venue(at_venue).name
                    entries.append(
                        {
                            "is_european": True,
                            "date": leg_date,
                            "competition_id": competition.id,
                            "competition_name": competition.name,
                            "competition_short": competition.short_name,
                            "comp_fg": comp_color["fg"],
                            "comp_bg": comp_color["bg"],
                            "round_index": round_index,
                            "round_name": round_name,
                            "team_id": tie.team,
                            "team": world.team_short_label(tie.team),
                            "opponent": tie.opponent_label(leg_label),
                            "venue_type": venue_type,
                            "venue_label": label,
                            "venue_id": at_venue,
                            "draw_date": round_.draw_date,
                            "certain": None if chance is None else chance >= 1.0,
                        }
                    )
    return entries


def _european_venue_type(home_leg: str | None, leg_label: str | None) -> str:
    """`"home"`/`"away"` read straight from `EuropeanTie.home_leg`, or
    `"unknown"` when that isn't settled — distinct from a cup round's
    `"neutral"`, which means a final at a fixed neutral ground."""
    if home_leg is None:
        return "unknown"
    return "home" if home_leg == leg_label else "away"


def _european_venue_label(world: World, team_id: str, venue_type: str) -> str:
    if venue_type == "home":
        return world.home_venue_of(team_id).name
    if venue_type == "away":
        return "Away (opponent's ground)"
    return "Home/away not yet confirmed"


def _european_round_date_label(leg_dates: tuple[date, date]) -> str:
    first_date, second_date = leg_dates
    if first_date == second_date:
        return _standalone_date(first_date)
    return f"{short_date(first_date)} – {_standalone_date(second_date)}"


def _fairness_rows(world: World, candidate: Candidate) -> list[dict]:
    """Per-team/per-club view of every soft rule that can play favourites, so
    a schedule showering one team in rewards another never sees is visible
    before it's accepted (espenhk/espenhk-hobby-projects#23).

    Discovered from `candidate.score.soft_results()` rather than a maintained
    id list: a rule earns a row the moment its events carry `team_ids`, so a
    new one in `soft.py` shows up here with no change. Reuses the already
    weighted events on `candidate.score` rather than re-deriving counts, so
    this can never disagree with the score itself.
    """
    score = candidate.score
    participant_teams = sorted({t for m in candidate.matches for t in (m.home_team, m.away_team)})
    dual_club_ids = [c.id for c in world.dual_clubs()]

    rows = [
        _fairness_row_for(world, result, dual_club_ids, participant_teams)
        for result in score.soft_results()
    ]
    return [row for row in rows if row is not None]


def _fairness_row_for(
    world: World,
    result: ConstraintResult,
    dual_club_ids: list[str],
    participant_teams: list[str],
) -> dict | None:
    """One rule's events, shaped into a fairness row.

    An event naming two teams of the *same* club — only the back-to-back-day
    pairings do — is attributed to that club once, since it describes what the
    two teams did together. Everything else is attributed to each named team
    individually.

    `None` for a rule whose events carry no `team_ids` (e.g.
    `preferred_weekday`, scored per competition) or whose entity universe has
    fewer than two members to compare.
    """
    club_events, team_events = _classify_events(world, result.events)

    if not club_events and not team_events:
        return None

    # Every soft rule's events are consistently one shape today, but picking
    # whichever bucket has events keeps this correct if that changes.
    if len(club_events) >= len(team_events):
        if len(dual_club_ids) < 2:
            return None
        raw_counts = _count_by_club(world, club_events)
        entries = [(world.club(cid).name, raw_counts.get(cid, 0), cid) for cid in dual_club_ids]
        return _fairness_row(result.constraint_id, entries, by="club")
    else:
        if len(participant_teams) < 2:
            return None
        counts = {team_id: 0 for team_id in participant_teams}
        for event in team_events:
            for team_id in event.team_ids:
                if team_id in counts:
                    counts[team_id] += 1
        entries = [(world.team_label(tid), n, world.team(tid).club_id) for tid, n in counts.items()]

    return _fairness_row(result.constraint_id, entries, by="team")


def _both_leagues(world: World, rows: list[dict]) -> list[dict]:
    """The fairness rows as drawn: only clubs with a team in both leagues (#267). A relegated
    side still in a cup is not in a league, so this is narrower than `dual_clubs`."""
    in_league = {team for league in _leagues(world) for team in league.teams}
    dual = {
        club.id
        for club in world.dual_clubs()
        if {t.gender for t in club.teams if t.id in in_league} >= {"men", "women"}
    }
    shown = []
    for row in rows:
        entries = [(e["label"], e["count"], e["club"]) for e in row["entries"] if e["club"] in dual]
        if len(entries) > 1:
            shown.append(_fairness_row(row["id"], entries, row["by"]))
    return shown


def _fairness_row(constraint_id: str, entries: list[tuple[str, int, str]], by: str) -> dict:
    """`by` says what each entry is: a "team" or a "club" (dual clubs)."""
    entries = sorted(entries, key=lambda e: -e[1])
    values = [n for _, n, _ in entries]
    lo, hi = min(values), max(values)
    mean = sum(values) / len(values)
    return {
        "id": constraint_id,
        "name": rule_name(constraint_id),
        "by": by,
        "description": describe(constraint_id),
        "entries": [{"label": label, "count": n, "club": club} for label, n, club in entries],
        "min": lo,
        "max": hi,
        # Flagged when best-to-worst spread is at least as wide as the average
        # count, and at least 2, so one stray event on an otherwise-flat rule
        # doesn't trip it (espenhk/espenhk-hobby-projects#23).
        "flagged": hi > 0 and (hi - lo) >= max(2, round(mean)),
    }


def _club_ranks(fairness_rows: list[dict]) -> dict[str, list[dict]]:
    """Each club's place in every fairness row, read off the row's own entries:
    rank 1 is the most events, ties share a rank. A club with two teams is
    listed once per team, and a club-coupling row once per club."""
    ranks: dict[str, list[dict]] = defaultdict(list)
    for row in fairness_rows:
        entries = row["entries"]
        by_club: dict[str, list] = defaultdict(list)
        for entry in entries:
            rank = 1 + sum(1 for other in entries if other["count"] > entry["count"])
            by_club[entry["club"]].append([entry["label"], entry["count"], rank])
        for club_id, found in by_club.items():
            ranks[club_id].append(
                {"id": row["id"], "by": row["by"], "of": len(entries), "found": found}
            )
    return dict(ranks)


def _round_date_label(entries: list[dict]) -> str:
    days = sorted({e["date"] for e in entries})
    if not days:
        return ""
    if len(days) == 1:
        return short_date(days[0])
    return f"{short_date(days[0])} – {short_date(days[-1])}"


def _stats_json(stats: SearchStats) -> dict:
    return {
        "investigated": stats.investigated,
        "feasible": stats.feasible,
        "hard_violation_scenarios": stats.hard_violation_scenarios,
        "feasible_rate": round(stats.feasible_rate, 4),
        "difficulty": stats.difficulty,
        "samples_scenarios": stats.samples_scenarios,
        "hard_violation_counts": dict(stats.hard_violation_counts.most_common()),
    }


def _run_json(run: SolverRun) -> dict:
    """One backend's own figures; a multi-solver run has no combined stats (#81)."""
    return {
        "solver": run.solver,
        "status": run.status,
        "options": run.options,
        **({"top_n": run.top_n} if run.top_n is not None else {}),
        **({"message": run.message} if run.message else {}),
        **(
            {
                "elapsed_s": round(run.elapsed_s, 2),
                "iterations": run.iterations,
                "search_stats": _stats_json(run.search_stats),
            }
            if run.status == "ok"
            else {}
        ),
    }


def write_json(
    result: SolverResult,
    output_path: Path,
    locked: frozenset[str] = frozenset(),
    season_id: str | None = None,
    generated_at: datetime | None = None,
    published: Sequence[PublishedList] = (),
    solve: dict | None = None,
) -> Path:
    """Machine-readable twin of the HTML, for diffing and test snapshots.

    `locked` are the keys of a re-plan's locked matches, written back as
    `locked: true` so the next re-plan keeps them frozen (#13). `published`
    lists follow the solver's options, tagged `solver: baseline` (#228).

    `terminliste.stored` reads this back to draw the schedule again (#266). `solve` records
    the commit and settings of the solve; without it, this checkout's commit."""
    stats = result.search_stats
    payload = {
        "format": FORMAT,
        "solve": solve if solve is not None else {"commit": _git_short_commit()},
        **({"season": season_id} if season_id else {}),
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(timespec="seconds"),
        "solver": result.solver,
        "base_seed": result.base_seed,
        "requested_iterations": result.requested_iterations,
        **({"top_n": result.top_n} if result.top_n is not None else {}),
        **({} if result.runs else {"iterations": result.iterations}),
        "elapsed_s": round(result.elapsed_s, 2),
        "notes": [{"text": str(n), "severity": severity_of(n)} for n in result.notes],
        **(
            {"solvers": [_run_json(run) for run in result.runs]}
            if result.runs
            else {"search_stats": _stats_json(stats)}
        ),
        "options": [
            *(_option_json(c, locked) for c in result.candidates),
            *(_published_json(p, locked) for p in published),
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path


def _option_json(candidate: Candidate, locked: frozenset[str]) -> dict:
    return {
        "label": candidate.label,
        **({"solver": candidate.solver, "index": candidate.index} if candidate.solver else {}),
        "seed": candidate.seed,
        "hard_violations": candidate.score.hard_violations,
        "soft_total": round(candidate.score.soft_total, 2),
        "points": round(candidate.score.points, 1),
        "breakdown": [
            {
                "constraint": r.constraint_id,
                "kind": r.kind,
                "total": round(r.total, 2),
                "count": r.count,
            }
            for r in candidate.score.results
        ],
        "matches": [
            {
                "date": m.date.isoformat(),
                "competition": m.competition_id,
                "round": m.round_index + 1,
                "leg": m.leg,
                "home": m.home_team,
                "away": m.away_team,
                "venue": m.venue,
                "kickoff_time": m.kickoff_time,
                **({"locked": True} if m.key in locked else {}),
                **({"moved": True} if m.moved else {}),
            }
            for m in candidate.matches
        ],
        **(
            {"contingency_plan": candidate.contingency_plan.to_dict(candidate.matches)}
            if candidate.contingency_plan is not None
            else {}
        ),
        **(
            {"robustness": candidate.robustness.to_dict()}
            if candidate.robustness is not None
            else {}
        ),
        **({"replan": candidate.replan.to_dict()} if candidate.replan is not None else {}),
        **(
            {
                "round_slots": {
                    league: [
                        [
                            slot.kind,
                            slot.start.isoformat(),
                            slot.end.isoformat(),
                            [day.isoformat() for day in slot.days],
                        ]
                        for slot in plan.chosen
                    ]
                    for league, plan in candidate.slot_plans.items()
                }
            }
            if candidate.slot_plans
            else {}
        ),
        "move_alternatives": [a.to_dict() for a in candidate.move_alternatives],
    }


def _published_json(published: PublishedList, locked: frozenset[str]) -> dict:
    """A published list's option: as a solver's, plus its provenance, the
    published/assumed split and the window of each match on an assumed day."""
    evaluation = published.evaluation
    option = _option_json(published.candidate, locked)
    provenance: dict = {
        "id": evaluation.source.id,
        "sources": evaluation.source.sources,
        "retrieved": evaluation.source.retrieved,
        "verified": evaluation.source.verified,
    }
    if evaluation.provisional:
        assumed, published_soft = assumed_totals(evaluation)
        provenance |= {
            "provisional_matches": len(evaluation.provisional),
            "provisional_hard_violations": assumed,
            "soft_total_on_published_days": round(published_soft, 2),
        }
        for row, match in zip(option["matches"], published.candidate.matches, strict=True):
            if window := evaluation.provisional.get(match.key):
                row["provisional"] = True
                row["window_start"], row["window_end"] = (day.isoformat() for day in window)
    return {**option, "published": provenance}
