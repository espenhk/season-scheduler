"""The "matches between European legs" section: its rows and the data the page applies (#194)."""

from __future__ import annotations

from collections.abc import Callable

from ..alternatives import MoveAlternative, apply_moves
from ..display import short_date
from ..model.grounds import Grounds
from ..model.loader import World
from ..model.schema import Match
from ..scoring.base import Score
from ..scoring.registry import rule_name
from ..solvers.base import Candidate
from .contingency_view import MoveIndex


def _signed(value: float) -> str:
    return f"{value:+.1f}".replace("-", "−")


def _tie_row(world: World, alternative: MoveAlternative) -> dict:
    tie = alternative.tie
    return {
        "team": world.team_label(tie.team_id),
        "name": tie.name,
        "first_leg": short_date(tie.first_leg),
        "second_leg": short_date(tie.second_leg),
        "pct": round(100 * tie.probability),
    }


Scorer = Callable[[list[Match]], Score]


def fallback_moves(
    candidate: Candidate,
    index: MoveIndex,
    uids: dict[str, int],
    rule_index: dict[str, int],
    scorer: Scorer,
    grounds: Grounds,
) -> list[list]:
    """What playing each contingency date would do to the score, worked out here so
    the page only adds figures up (#267). Rows are `[uid, date, soft delta,
    rule deltas, [], venue, hard delta, kickoff, rules broken]`."""
    base = scorer(candidate.matches)
    before = {r.constraint_id: r for r in base.results}
    rows: list[list] = []
    for entry in index.by_match:
        match = entry.match
        for move in entry.moves:
            moved = apply_moves(candidate.matches, {match.key: move.to_date}, grounds)
            moved = [
                m.model_copy(update={"kickoff_time": move.kickoff_time})
                if m.key == match.key
                else m
                for m in moved
            ]
            score = scorer(moved)
            rules: list[list] = []
            broken: list[str] = []
            for result in score.results:
                was = before[result.constraint_id]
                if result.kind == "hard":
                    if result.count > was.count:
                        broken.append(rule_name(result.constraint_id))
                elif (delta := result.total - was.total) and abs(delta) > 1e-9:
                    rules.append([rule_index[result.constraint_id], round(delta, 4)])
            rows.append(
                [
                    uids[match.key],
                    move.to_date.isoformat(),
                    round(score.soft_total - base.soft_total, 4),
                    rules,
                    [],
                    move.venue if move.venue != match.venue else "",
                    score.hard_violations - base.hard_violations,
                    move.kickoff_time or "",
                    ", ".join(broken),
                ]
            )
    return rows


def alternatives_view(
    world: World,
    candidate: Candidate,
    uids: dict[str, int],
    rule_index: dict[str, int],
    fallbacks: list[list] | None = None,
) -> tuple[list[dict], dict | None]:
    """One row per match (ties sharing a match are one move), and the client data."""
    by_match: dict[str, list[MoveAlternative]] = {}
    for alternative in candidate.move_alternatives:
        by_match.setdefault(alternative.match.key, []).append(alternative)

    def label(key: str) -> str:
        match = by_match[key][0].match
        return f"{world.team_label(match.home_team)} v {world.team_label(match.away_team)}"

    rows: list[dict] = []
    moves: list[list] = []
    for key, group in by_match.items():
        first = group[0]
        match = first.match
        rows.append(
            {
                "uid": uids[key],
                "fixture": label(key),
                "competition": world.competition(match.competition_id).name,
                "round": match.round_index + 1,
                "from": short_date(match.date),
                "to": short_date(first.to_date) if first.to_date else None,
                "reason": first.reason,
                "total": _signed(first.total),
                "rules": [
                    {"name": rule_name(rule), "delta": _signed(delta)}
                    for rule, delta in sorted(first.rules.items(), key=lambda r: -abs(r[1]))
                ],
                "ties": [_tie_row(world, a) for a in group],
                "clashes": [
                    {
                        "uid": uids[other],
                        "fixture": label(other),
                        "rules": ", ".join(rule_name(r) for r in broken),
                    }
                    for other, broken in first.collides_with.items()
                ],
            }
        )
        if first.to_date:
            moves.append(
                [
                    uids[key],
                    first.to_date.isoformat(),
                    round(first.total, 4),
                    [[rule_index[rule], round(delta, 4)] for rule, delta in first.rules.items()],
                    [uids[other] for other in first.collides_with],
                    *([first.to_venue] if first.to_venue else []),
                ]
            )
    if not moves and not fallbacks:
        return rows, None
    score = candidate.score
    return rows, {
        "moves": moves,
        **({"fallbacks": fallbacks} if fallbacks else {}),
        "score": {
            "raw": round(score.soft_total, 4),
            "n": score.num_matches,
            "hard": score.hard_violations,
            "points": round(score.points, 4),
            "soft": [
                [rule_index[r.constraint_id], round(r.total, 4)] for r in score.soft_results()
            ],
        },
    }
