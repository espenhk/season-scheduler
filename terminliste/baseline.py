"""Score a committed, real-world fixture list and persist the verdict.

`external_schedule.py` answers "can this arbitrary CSV be scored?"; this
handles the durable version — the leagues' actually-published schedules, kept
in the repo with their provenance, re-scored on demand so the number never
drifts from the ruleset that produced it.

A generated schedule scoring 93/100 means nothing on its own; it is only
interesting next to what the real fixture list scores under the same rules.

Two deliberate choices:

**A schedule with no sidecar is not scoreable.** Every `<name>.csv` needs a
`<name>.yml` naming where it came from, when, and whether anyone verified it.
A fixture list claiming to be official but unable to say why is exactly what
this project wants to keep out.

**A partial baseline is legitimate.** Real sources are often incomplete. What
that changes is how the hard-violation count reads: rules keyed to dates the
file never reaches fail for want of data, not for want of a good schedule.
The sidecar's `expected_hard_violations` records those, and the report prints
them beside the raw count.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import product
from pathlib import Path

import yaml

from .external_schedule import (
    ExternalScheduleError,
    MatchRef,
    drop_round_rules,
    load_schedule,
)
from .frame import build_season_frame
from .model.loader import World
from .model.schema import Match
from .model.travel import ApiTravelModel
from .report.wording import Wording
from .rounds.cup_schedule import CupSchedulingError
from .rounds.european_schedule import EuropeanCascadeError
from .scoring.base import (
    Constraint,
    ConstraintResult,
    EvalContext,
    Event,
    ScheduleIndex,
    Score,
    evaluate,
)
from .scoring.registry import build_constraints
from .solvers.base import Candidate

# Soft rules scored from rounds and match order, not from which day of its round
# a match is played.
DAY_INDEPENDENT_RULES = (
    "grass_away_round_one",
    "home_away_balance",
    "home_away_breaks",
    "rematch_gap",
    "season_start_finish",
)


# How a published list is tagged where solver options name their solver (#228).
BASELINE_SOLVER = "baseline"
DEFAULT_LABEL = "NFF published list"


class BaselineError(Exception):
    """Raised for a baseline whose sidecar is missing, malformed, or inconsistent."""


# Sidecar keys the report and the refusal-to-guess policy depend on;
# everything else is optional prose.
REQUIRED_FIELDS = ("id", "name", "season", "schedule_file", "verified", "retrieved", "sources")


@dataclass(frozen=True)
class BaselineSource:
    """One committed real-world schedule plus the provenance that vouches for it."""

    id: str
    name: str
    season_id: str
    schedule_path: Path
    sidecar_path: Path
    verified: bool
    retrieved: str
    coverage: str
    sources: list[str]
    competitions: list[str] = field(default_factory=list)
    contains: str = ""
    expected_hard_violations: list[str] = field(default_factory=list)
    notes: str = ""
    # Matches played outside their round's slot (#186).
    rearranged: frozenset[MatchRef] = frozenset()
    # What the season report calls the list (#228).
    label: str = DEFAULT_LABEL


@dataclass(frozen=True)
class BaselineEvaluation:
    """A baseline, scored."""

    source: BaselineSource
    matches: list[Match]
    warnings: list[str]
    score: Score
    # Matches whose day the source does not publish: key -> published window (#196).
    provisional: dict[str, tuple[date, date]] = field(default_factory=dict)
    # Rule id -> (violations or events, points) resting on those assumed days.
    on_assumed_days: dict[str, tuple[int, float]] = field(default_factory=dict)
    # What it was scored with, so the season report can plan its fallbacks (#228).
    constraints: list[Constraint] = field(default_factory=list)
    # Turns event details into what the markdown report prints (#267).
    wording: Callable[[str], str] = str


@dataclass
class PublishedList:
    """A published list beside the solver options in a season report: compared,
    never ranked and never an input to a solver (#228)."""

    candidate: Candidate
    evaluation: BaselineEvaluation


def assumed_day_share(
    constraint: Constraint,
    result: ConstraintResult,
    matches: list[Match],
    provisional: dict[str, tuple[date, date]],
    ctx: EvalContext,
) -> tuple[int, float]:
    """How much of one rule rests on assumed days.

    A hard violation, or an event naming no match, does if some day of a
    published window avoids it. A soft event naming matches does by the share of
    them that are provisional, split as the report splits points.
    """
    if result.kind == "soft" and result.constraint_id in DAY_INDEPENDENT_RULES:
        return 0, 0.0
    count, points = 0, 0.0
    for event in result.events:
        if result.kind == "soft" and event.match_keys:
            hits = len(provisional.keys() & set(event.match_keys))
            count += bool(hits)
            points += event.delta * hits / len(event.match_keys)
        elif _avoidable(constraint, event, matches, provisional, ctx):
            count += 1
            points += event.delta
    return count, points


def _avoidable(
    constraint: Constraint,
    event: Event,
    matches: list[Match],
    provisional: dict[str, tuple[date, date]],
    ctx: EvalContext,
) -> bool:
    """Whether moving the provisional matches the event names, or any one of
    them if it names none, within their windows makes it go away."""

    def identity(e: Event) -> object:
        return e.match_keys or e.detail

    named = [k for k in event.match_keys if k in provisional]
    groups = [named] if event.match_keys else [[k] for k in provisional]
    for keys in filter(None, groups):
        for days in product(*(_days(*provisional[k]) for k in keys)):
            moved = dict(zip(keys, days, strict=True))
            redated = [
                m.model_copy(update={"date": moved[m.key]}) if m.key in moved else m
                for m in matches
            ]
            again = constraint.evaluate(ScheduleIndex(redated), ctx)
            if identity(event) not in map(identity, again.events):
                return True
    return False


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def discover_baselines(sources_dir: Path, season_id: str | None = None) -> list[BaselineSource]:
    """Every baseline in `sources_dir`, ordered by id; only `season_id`'s if given.

    Driven by the sidecars rather than the CSVs, so a stray CSV without
    provenance is a loud error when someone scores it by name rather than
    silently joining the committed baselines on the next refresh.
    """
    sources_dir = Path(sources_dir)
    if not sources_dir.is_dir():
        raise BaselineError(f"no such baseline source directory: {sources_dir}")
    baselines = (load_baseline(path) for path in sources_dir.glob("*.yml"))
    return sorted(
        (b for b in baselines if season_id is None or b.season_id == season_id),
        key=lambda s: s.id,
    )


def load_baseline(sidecar_path: Path) -> BaselineSource:
    """Parse one `<name>.yml` sidecar and locate the CSV it describes."""
    sidecar_path = Path(sidecar_path)
    if not sidecar_path.exists():
        raise BaselineError(f"no such baseline sidecar: {sidecar_path}")

    try:
        raw = yaml.safe_load(sidecar_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise BaselineError(f"{sidecar_path}: not valid YAML — {exc}") from None
    if not isinstance(raw, dict):
        raise BaselineError(f"{sidecar_path}: expected a YAML mapping")

    missing = [f for f in REQUIRED_FIELDS if raw.get(f) in (None, "", [])]
    if missing:
        raise BaselineError(f"{sidecar_path}: missing required field(s) {missing}")

    # Checked, not coerced: `bool("no")` is `True`, so a quoted "no" would
    # come through as "trusted" — the exact failure this field exists to stop.
    raw_verified = raw["verified"]
    if not isinstance(raw_verified, bool):
        raise BaselineError(
            f"{sidecar_path}: 'verified' must be a YAML boolean (true/false), got {raw_verified!r}"
        )

    # A scalar string (a forgotten leading "- ") passes the presence check
    # above and then iterates character by character, turning one sentence
    # into dozens of one-letter bullets.
    for list_field in (
        "sources",
        "expected_hard_violations",
        "competitions",
        "rearranged_matches",
    ):
        value = raw.get(list_field)
        if value is not None and not isinstance(value, list):
            raise BaselineError(
                f"{sidecar_path}: {list_field!r} must be a list, got {type(value).__name__}"
            )

    schedule_path = sidecar_path.parent / str(raw["schedule_file"])
    if not schedule_path.exists():
        raise BaselineError(
            f"{sidecar_path}: schedule_file {raw['schedule_file']!r} does not exist "
            f"(looked in {sidecar_path.parent})"
        )

    return BaselineSource(
        id=str(raw["id"]),
        name=str(raw["name"]),
        season_id=str(raw["season"]),
        schedule_path=schedule_path,
        sidecar_path=sidecar_path,
        verified=raw_verified,
        retrieved=str(raw["retrieved"]),
        coverage=str(raw.get("coverage", "unknown")),
        sources=[str(s) for s in raw["sources"]],
        competitions=[str(c) for c in raw.get("competitions", [])],
        contains=str(raw.get("contains", "")),
        expected_hard_violations=[str(e) for e in raw.get("expected_hard_violations", [])],
        notes=str(raw.get("notes", "")),
        rearranged=frozenset(
            _match_ref(entry, sidecar_path) for entry in raw.get("rearranged_matches") or []
        ),
        label=str(raw.get("label") or DEFAULT_LABEL),
    )


def rearranged_beside(schedule_path: Path) -> frozenset[MatchRef]:
    """`rearranged_matches` of the sidecar describing `schedule_path`, so scoring
    a baseline's file directly reads it as the baseline does (#186)."""
    schedule_path = Path(schedule_path)
    sidecar = schedule_path.with_suffix(".yml")
    if not sidecar.is_file():
        return frozenset()
    try:
        raw = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return frozenset()
    if not isinstance(raw, dict) or raw.get("schedule_file") != schedule_path.name:
        return frozenset()
    return load_baseline(sidecar).rearranged


def _match_ref(entry: object, sidecar_path: Path) -> MatchRef:
    if isinstance(entry, dict):
        competition, day = entry.get("competition"), entry.get("date")
        home, away = entry.get("home_team"), entry.get("away_team")
        if competition and isinstance(day, date) and home and away:
            return str(competition), day, str(home), str(away)
    raise BaselineError(
        f"{sidecar_path}: each of 'rearranged_matches' needs competition, date "
        f"(YYYY-MM-DD), home_team and away_team, got {entry!r}"
    )


def evaluate_baseline(source: BaselineSource, world: World) -> BaselineEvaluation:
    """Score one baseline against the season's full hard + soft ruleset.

    Identical machinery to `cli.py score`, so a baseline's number is directly
    comparable to a generated schedule's — the entire point.
    """
    season = world.season(source.season_id)
    world = world.for_season(season.id)
    competitions = [world.competition(c) for c in season.competitions]
    try:
        frame, cup_warnings = build_season_frame(world, season)
    except CupSchedulingError as exc:
        raise BaselineError(f"{source.id}: cup scheduling failed — {exc}") from None
    except EuropeanCascadeError as exc:
        raise BaselineError(f"{source.id}: European scheduling failed — {exc}") from None
    constraints = build_constraints(world, season, competitions, frame.commitments)

    try:
        schedule = load_schedule(source.schedule_path, world, rearranged=source.rearranged)
    except ExternalScheduleError as exc:
        raise BaselineError(f"{source.id}: {exc}") from None
    matches = schedule.matches
    if not matches:
        raise BaselineError(f"{source.id}: {source.schedule_path} contained no matches")
    constraints = drop_round_rules(constraints, schedule.unknown_rounds)

    ctx = EvalContext(
        world=world,
        season=season,
        travel=ApiTravelModel(world),
        detail=True,
    )
    score = evaluate(matches, constraints, ctx)
    on_assumed_days = {}
    if schedule.provisional:
        on_assumed_days = {
            result.constraint_id: assumed_day_share(
                constraint, result, matches, schedule.provisional, ctx
            )
            for constraint, result in zip(constraints, score.results, strict=True)
        }
    return BaselineEvaluation(
        source=source,
        matches=matches,
        warnings=[*schedule.warnings, *cup_warnings],
        score=score,
        provisional=schedule.provisional,
        on_assumed_days=on_assumed_days,
        constraints=constraints,
        wording=Wording(world, season, frame.commitments),
    )


def write_reports(evaluation: BaselineEvaluation, world: World, reports_dir: Path) -> list[Path]:
    """Write the committed `<id>.json` and `<id>.md` for one evaluation."""
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)

    world = world.for_season(evaluation.source.season_id)

    json_path = reports_dir / f"{evaluation.source.id}.json"
    # ensure_ascii=False: this file is committed and read in diffs, and
    # \u00e5-escaped Norwegian club names would make every review a decoding
    # exercise.
    json_path.write_text(
        json.dumps(_json_payload(evaluation), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    md_path = reports_dir / f"{evaluation.source.id}.md"
    md_path.write_text(_markdown(evaluation, world), encoding="utf-8")

    return [json_path, md_path]


def _json_payload(evaluation: BaselineEvaluation) -> dict:
    """Machine-readable twin of the markdown.

    Breakdown rows sort by constraint id rather than magnitude, so a rule
    whose score moved is a one-line diff, not a reordered table.
    """
    source, score = evaluation.source, evaluation.score
    provisional = evaluation.provisional
    extra = {}
    if provisional:
        assumed, published = assumed_totals(evaluation)
        extra = {
            "provisional_matches": len(provisional),
            "provisional_hard_violations": assumed,
            "soft_total_on_published_days": round(published, 2),
        }
    return {
        "id": source.id,
        "name": source.name,
        "season": source.season_id,
        "verified": source.verified,
        "retrieved": source.retrieved,
        "coverage": source.coverage,
        "num_matches": len(evaluation.matches),
        "feasible": score.feasible,
        "hard_violations": score.hard_violations,
        "expected_hard_violations": source.expected_hard_violations,
        "soft_total": round(score.soft_total, 2),
        **extra,
        "points": round(score.points, 1),
        "coverage_warnings": evaluation.warnings,
        "breakdown": [
            {
                "constraint": r.constraint_id,
                "kind": r.kind,
                "total": round(r.total, 2),
                "count": r.count,
            }
            for r in sorted(score.results, key=lambda r: r.constraint_id)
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
                **({"moved": True} if m.moved else {}),
                **({"provisional": True} if m.key in provisional else {}),
            }
            for m in sorted(
                evaluation.matches, key=lambda m: (m.date, m.competition_id, m.home_team)
            )
        ],
    }


def _markdown(evaluation: BaselineEvaluation, world: World) -> str:
    source, score = evaluation.source, evaluation.score
    lines: list[str] = []

    lines.append(f"# {source.name}")
    lines.append("")
    lines.append(
        "Generated by `python scripts/refresh_baselines.py` — do not edit by hand. "
        "Change the schedule or its sidecar in `baselines/sources/` and re-run."
    )
    lines.append("")

    lines.append("## Provenance")
    lines.append("")
    lines.append(f"- **Season:** {source.season_id}")
    lines.append(f"- **Schedule file:** `baselines/sources/{source.schedule_path.name}`")
    lines.append(f"- **Retrieved:** {source.retrieved}")
    lines.append(f"- **Verified:** {'yes' if source.verified else 'no — treat as approximate'}")
    lines.append(f"- **Coverage:** {source.coverage}")
    if source.contains:
        lines.append(f"- **Contains:** {source.contains}")
    lines.append("")
    lines.append("**Sources:**")
    lines.append("")
    for entry in source.sources:
        lines.append(f"- {entry}")
    lines.append("")

    lines.append("## Verdict")
    lines.append("")
    lines.append(f"- **Matches scored:** {len(evaluation.matches)}")
    lines.append(f"- **Points:** {score.points:.1f} / 100")
    hard_line = f"- **Hard violations:** {score.hard_violations}"
    soft_line = f"- **Soft score:** {score.soft_total:.1f}"
    if evaluation.provisional:
        assumed, published = assumed_totals(evaluation)
        hard_line += (
            f": {score.hard_violations - assumed} on any day in the published windows, "
            f"{assumed} only on our assumed day"
        )
        soft_line += f", of which {published:.1f} from published days"
    lines.append(hard_line)
    lines.append(soft_line)
    lines.append("")

    if evaluation.provisional:
        lines.extend(_provisional_section(evaluation))

    if source.expected_hard_violations:
        lines.append(
            "Those hard violations are known and explained in the sidecar "
            "(an artefact of the baseline's coverage, a rule the real schedule does not "
            "follow, or a `data/` entry the real schedule contradicts):"
        )
        lines.append("")
        for entry in source.expected_hard_violations:
            lines.append(f"- {entry}")
        lines.append("")

    if evaluation.warnings:
        lines.append("## Coverage notes")
        lines.append("")
        for warning in evaluation.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    hard = [r for r in score.hard_results() if r.count]
    if hard:
        lines.append("## Hard rules broken")
        lines.append("")
        for result in sorted(hard, key=lambda r: -r.count):
            lines.append(f"### `{result.constraint_id}` — {result.count}")
            lines.append("")
            for event in result.events[:10]:
                lines.append(f"- {evaluation.wording(event.detail)}")
            if len(result.events) > 10:
                lines.append(f"- …and {len(result.events) - 10} more")
            lines.append("")

    lines.append("## Soft rules, worst first")
    lines.append("")
    lines.append("| Rule | Score | Events |")
    lines.append("| --- | ---: | ---: |")
    for result in sorted(score.soft_results(), key=lambda r: r.total):
        lines.append(f"| `{result.constraint_id}` | {result.total:.1f} | {result.count} |")
    lines.append("")

    lines.append("## Fixtures scored")
    lines.append("")
    lines.append("| Date | Competition | Home | Away | Venue |")
    lines.append("| --- | --- | --- | --- | --- |")
    for match in sorted(evaluation.matches, key=lambda m: (m.date, m.competition_id, m.home_team)):
        lines.append(
            f"| {match.date.isoformat()}{' (assumed)' if match.key in evaluation.provisional else ''} "
            f"| {world.competition(match.competition_id).name} "
            f"| {world.team_label(match.home_team)} "
            f"| {world.team_label(match.away_team)} "
            f"| {world.venue(match.venue).name} |"
        )
    lines.append("")

    if source.notes:
        lines.append("## Notes")
        lines.append("")
        lines.append(source.notes.rstrip())
        lines.append("")

    return "\n".join(lines)


def assumed_totals(evaluation: BaselineEvaluation) -> tuple[int, float]:
    """(hard violations resting on assumed days, soft total from published ones)."""
    score, shares = evaluation.score, evaluation.on_assumed_days
    hard = sum(shares[r.constraint_id][0] for r in score.hard_results())
    soft = sum(shares[r.constraint_id][1] for r in score.soft_results())
    return hard, score.soft_total - soft


def assumed_rows(evaluation: BaselineEvaluation) -> list[tuple[str, bool, str, str]]:
    """(rule id, counts violations, figure over all days, figure resting on assumed
    ones) for every rule with something resting on them: hard violations first,
    then soft rules, then the soft total under the id ""."""
    score, shares = evaluation.score, evaluation.on_assumed_days
    rows = []
    for result in score.hard_results():
        if result.count:
            count = shares[result.constraint_id][0]
            rows.append((result.constraint_id, True, str(result.count), str(count)))
    for result in sorted(score.soft_results(), key=lambda r: r.constraint_id):
        count, points = shares[result.constraint_id]
        if count:
            rows.append((result.constraint_id, False, f"{result.total:.1f}", f"{points:.1f}"))
    on_assumed = score.soft_total - assumed_totals(evaluation)[1]
    rows.append(("", False, f"{score.soft_total:.1f}", f"{on_assumed:.1f}"))
    return rows


def _provisional_section(evaluation: BaselineEvaluation) -> list[str]:
    rows = []
    for rule_id, violations, total, assumed in assumed_rows(evaluation):
        name = f"`{rule_id}`" if rule_id else "Soft score"
        rows.append(f"| {name}{' (violations)' if violations else ''} | {total} | {assumed} |")
    return [
        "## Provisional days",
        "",
        f"{len(evaluation.provisional)} of {len(evaluation.matches)} matches have no published "
        "day and are scored on an assumed one. A violation rests on that assumption only if "
        "another day in the published window avoids it:",
        "",
        "| Rule | All | Rests on assumed days |",
        "| --- | ---: | ---: |",
        *rows,
        "",
    ]


__all__ = [
    "BASELINE_SOLVER",
    "BaselineError",
    "BaselineEvaluation",
    "BaselineSource",
    "DAY_INDEPENDENT_RULES",
    "PublishedList",
    "assumed_day_share",
    "assumed_rows",
    "assumed_totals",
    "discover_baselines",
    "evaluate_baseline",
    "load_baseline",
    "write_reports",
]
