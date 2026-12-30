"""Other dates for a league match between two European qualifying legs (#193)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import factories as f
import pytest

import cli
from terminliste.alternatives import apply_moves, find_move_alternatives, repair_stuck
from terminliste.external_schedule import load_schedule
from terminliste.model.schema import (
    ContingencyPolicy,
    DatedNote,
    ExtraRoundSlot,
    MidweekWindow,
    VenueBlackout,
)
from terminliste.report.render import write_json
from terminliste.rounds.outcome_tree import OutcomeNode, OutcomeTree
from terminliste.scoring.base import EvalContext, evaluate
from terminliste.scoring.registry import build_constraints
from terminliste.solvers import Candidate, SolverResult

FIRST_LEG = date(2026, 8, 6)
SECOND_LEG = date(2026, 8, 13)
SUN = date(2026, 8, 9)


class _Travel:
    def hours(self, a, b):
        return 1.0


def _tie(team, *, probability=1.0, competition="uecl"):
    node = f"{team}/{competition}/q3"
    return [
        f.commitment(
            team,
            leg,
            hard=probability >= 1.0,
            probability=probability,
            competition_id=competition,
            node_id=node,
            tie_legs=(FIRST_LEG, SECOND_LEG),
        )
        for leg in (FIRST_LEG, SECOND_LEG)
    ]


def _setup(commitments, matches, **season_args):
    teams = [f.team(f"t{i}", f"c{i}", f"v{i}") for i in range(1, 5)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams, start=1)]
    league = f.competition("league", [t.id for t in teams], min_rest_days=2)
    world = f.world(clubs, [f.venue(f"v{i}") for i in range(1, 5)], [league])
    season = f.season(
        competitions=["league"],
        **{"start": date(2026, 7, 1), "end": date(2026, 9, 30), **season_args},
    )
    commitments = f.commitment_set(*commitments)
    constraints = build_constraints(world, season, [league], commitments)
    ctx = EvalContext(world=world, season=season, travel=_Travel())

    def find(**kwargs):
        return find_move_alternatives(
            world, season, [league], commitments, constraints, ctx, matches, **kwargs
        )

    return world, find, lambda m: evaluate(m, constraints, ctx)


def _match(home="t1", away="t2", day=SUN, venue="v1", round_index=0):
    return f.match("league", home, away, day, venue, round_index=round_index)


def _only_open(*days):
    """Blackouts leaving `days` and the matches' own date as the season's only dates."""
    start = date(2026, 7, 1)
    every = (start + timedelta(days=i) for i in range(92))
    return {"global_blackouts": [DatedNote(date=d, reason="x") for d in every if d not in days]}


def test_an_alternative_is_found_breaks_no_hard_rule_and_is_clear_of_the_tie():
    matches = [_match()]
    _, find, score = _setup(_tie("t1"), matches)

    [found] = find()

    assert found.tie.team_id == "t1" and found.match.key == matches[0].key
    assert not FIRST_LEG - timedelta(days=2) <= found.to_date <= SECOND_LEG + timedelta(days=2)
    moved = apply_moves(matches, {found.match.key: found.to_date})
    assert score(moved).hard_violations == 0
    assert moved[0].moved and moved[0].round_index == 0
    # The schedule searched is left as it was.
    assert matches[0].date == SUN and not matches[0].moved


def test_the_stored_delta_is_exactly_what_rescoring_the_move_gives():
    # A Saturday, so leaving the preferred Sunday costs points.
    matches = [_match(), _match("t3", "t4", date(2026, 8, 29), "v3", 1)]
    _, find, score = _setup(_tie("t1"), matches, **_only_open(SUN, date(2026, 8, 22)))

    [found] = find()

    before = score(matches)
    after = score(apply_moves(matches, {found.match.key: found.to_date}))
    assert found.total == after.soft_total - before.soft_total != 0
    changed = {
        a.constraint_id: a.total - b.total
        for b, a in zip(before.results, after.results, strict=True)
        if a.total != b.total
    }
    assert found.rules == changed and "preferred_weekday" in changed


def test_the_best_date_costs_the_least():
    sunday, saturday = date(2026, 8, 23), date(2026, 8, 22)
    matches = [_match()]
    _, find, _ = _setup(_tie("t1"), matches, **_only_open(saturday, sunday))

    assert find()[0].to_date == sunday


def test_an_earlier_midweek_is_a_candidate_only_inside_a_move_window():
    wednesday = date(2026, 7, 8)
    closed = _only_open(wednesday)
    _, find, _ = _setup(_tie("t1"), [_match()], **closed)
    assert find()[0].to_date is None

    window = [MidweekWindow(start=date(2026, 7, 1), end=date(2026, 7, 15))]
    _, find, _ = _setup(_tie("t1"), [_match()], move_midweeks=window, **closed)
    assert find()[0].to_date == wednesday


def test_no_valid_date_is_reported_with_the_reason():
    _, find, _ = _setup(_tie("t1"), [_match()], **_only_open(SUN))

    [found] = find()

    assert found.to_date is None and found.total == 0 and found.rules == {}
    assert "blackout date" in found.reason
    assert found.to_dict()["delta"] is None


def test_alternatives_needing_the_same_venue_and_date_collide():
    day = date(2026, 8, 22)
    matches = [_match(), _match("t3", "t4", SUN, "v1")]
    # Sharing the ground on the original Sunday is this schedule's own violation.
    matches[1] = matches[1].model_copy(update={"date": date(2026, 8, 8)})
    _, find, _ = _setup(_tie("t1") + _tie("t3"), matches, **_only_open(day))

    first, second = find()

    assert first.to_date == second.to_date == day
    assert first.collides_with == {second.match.key: ("venue_double_booking",)}
    assert second.collides_with == {first.match.key: ("venue_double_booking",)}


def test_alternatives_leaving_a_team_without_rest_collide():
    saturday, sunday = date(2026, 8, 22), date(2026, 8, 23)
    matches = [_match(), _match("t3", "t1", date(2026, 8, 12), "v3", 1)]
    # Each ground has one open date, a day apart.
    blocked = [VenueBlackout(venue="v1", date=sunday, reason="x")]
    blocked.append(VenueBlackout(venue="v3", date=saturday, reason="x"))
    _, find, _ = _setup(
        _tie("t1"), matches, venue_blackouts=blocked, **_only_open(saturday, sunday)
    )

    a, b = find()

    assert {a.to_date, b.to_date} == {saturday, sunday}
    assert a.collides_with == {b.match.key: ("min_rest_days",)}


def test_two_ties_over_one_match_share_its_move():
    ties = _tie("t1", probability=0.5) + _tie("t2", probability=0.5, competition="uel")
    _, find, _ = _setup(ties, [_match()])

    first, second = find()

    assert {first.tie.team_id, second.tie.team_id} == {"t1", "t2"}
    assert first.to_date == second.to_date and first.collides_with == {}


def test_a_frozen_match_gets_no_alternative():
    matches = [_match()]
    _, find, _ = _setup(_tie("t1"), matches)

    assert find(frozen=frozenset({matches[0].key}))[0].to_date is None


def test_a_holiday_slot_is_a_candidate():
    holiday = date(2026, 7, 16)
    _, find, _ = _setup(
        _tie("t1"),
        [_match()],
        extra_round_slots=[ExtraRoundSlot(date=holiday)],
        **_only_open(holiday),
    )

    assert find()[0].to_date == holiday


def test_the_json_carries_the_alternatives_and_older_files_still_load(tmp_path, capsys):
    matches = [_match()]
    world, find, score = _setup(_tie("t1"), matches)
    candidate = Candidate(matches=matches, score=score(matches), label="Option 1")
    candidate.move_alternatives = find()
    path = write_json(SolverResult(candidates=[candidate], solver="x"), tmp_path / "s.json")

    payload = json.loads(path.read_text(encoding="utf-8"))
    [stored] = payload["options"][0]["move_alternatives"]
    reread = load_schedule(path, world).matches
    moved = apply_moves(reread, {stored["match"]: date.fromisoformat(stored["to"])})
    assert stored["delta"]["total"] == score(moved).soft_total - score(reread).soft_total
    assert cli.main(["explain", str(path)]) == 0
    to = date.fromisoformat(stored["to"])
    assert f"move to {to:%a} {to.day} {to:%b}" in capsys.readouterr().out

    del payload["options"][0]["move_alternatives"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_schedule(path, world).matches == reread
    assert cli.main(["explain", str(path)]) == 0


def _second_leg_match():
    """A leg-2 match between the legs, its leg-1 meeting on 1 August."""
    first = f.match("league", "t2", "t1", date(2026, 8, 1), "v2")
    return [first, f.match("league", "t1", "t2", SUN, "v1", leg=2, round_index=1)]


def test_a_second_meeting_may_move_to_before_the_first_leg_ends():
    wednesday = date(2026, 7, 8)
    window = [MidweekWindow(start=wednesday, end=wednesday)]
    matches = _second_leg_match()
    opened = _only_open(wednesday, date(2026, 8, 1), SUN)
    _, find, score = _setup(_tie("t1"), matches, move_midweeks=window, **opened)

    [found] = find()

    assert found.to_date == wednesday
    assert score(apply_moves(matches, {found.match.key: wednesday})).hard_violations == 0


def test_the_cheapest_date_wins_across_the_leg_boundary():
    early_sunday, late_thursday = date(2026, 7, 26), date(2026, 8, 20)
    opened = _only_open(early_sunday, late_thursday, date(2026, 8, 1), SUN)
    _, find, _ = _setup(_tie("t1"), _second_leg_match(), **opened)

    assert find()[0].to_date == early_sunday


def _repair(
    open_days,
    *,
    commitment_day=SUN,
    known=None,
    earliest=None,
    certain=False,
    published=None,
    stuck=None,
):
    """Where a re-plan moves a match on `SUN` that has no spare date, with only
    `open_days` to choose from and its trigger settled on `known`. A `certain`
    round makes the match itself break a rule, not just lack a fallback."""
    teams = [f.team(f"t{i}", f"c{i}", f"v{i}") for i in range(1, 3)]
    clubs = [f.club(f"c{i}", [t]) for i, t in enumerate(teams, start=1)]
    league = f.competition("league", [t.id for t in teams], min_rest_days=2)
    world = f.world(clubs, [f.venue("v1"), f.venue("v2")], [league])
    # Reserve dates only, and none on file: nothing exposed can be covered.
    season = f.season(
        competitions=["league"],
        start=date(2026, 7, 1),
        end=date(2026, 9, 30),
        contingency_policy=ContingencyPolicy(fallback_kinds=["reserve_date"]),
        **_only_open(*open_days),
    )
    maybe = f.commitment(
        "t1",
        commitment_day,
        hard=certain,
        probability=1.0 if certain else 0.5,
        competition_id="uecl",
        node_id="t1/q3",
        source="uefa",
    )
    commitments = f.commitment_set(maybe)
    trees = ()
    if known:
        tree = OutcomeTree("t1")
        for node_id, day, on_win in (("t1/q2", known, "t1/q3"), ("t1/q3", commitment_day, None)):
            node = OutcomeNode(
                node_id,
                "t1",
                "uecl",
                node_id,
                "uefa",
                2,
                ((node_id, day),),
                on_win=on_win,
                known_reached=certain and on_win is None,
            )
            tree.add(node, root=node_id == "t1/q2")
        trees = ({"t1": tree.finalize()},)
    constraints = build_constraints(world, season, [league], commitments)
    ctx = EvalContext(world=world, season=season, travel=_Travel())
    match = _match()
    moves, left = repair_stuck(
        world,
        season,
        [league],
        commitments,
        constraints,
        ctx,
        [match],
        frozenset(),
        earliest,
        trees,
        {match.key: published} if published else None,
    )
    if stuck is not None:
        stuck.update(left)
    return moves.get(match.key)


def test_a_one_day_move_comes_before_any_notice():
    monday, later = date(2026, 8, 10), date(2026, 9, 6)

    # A Friday tie leaves the Monday clear, a day after the outcome and the old date.
    assert _repair([monday, later], commitment_day=date(2026, 8, 7), known=SUN) == monday
    assert _repair([monday, later], commitment_day=date(2026, 8, 7), known=monday) == later


def test_a_moved_match_is_a_week_past_the_day_its_trigger_is_known():
    six, seven = date(2026, 8, 22), date(2026, 8, 23)
    known = seven - timedelta(days=7)

    assert _repair([six, seven], known=known) == seven
    assert _repair([six], known=known) is None
    # A result already in is known on the day of the re-plan.
    week = [SUN + timedelta(days=6), SUN + timedelta(days=7)]
    assert _repair(week, known=date(2026, 7, 1), earliest=SUN) == week[1]
    assert _repair([week[0]], known=date(2026, 7, 1), earliest=SUN) is None


def test_more_notice_wins_between_dates_that_score_the_same():
    sooner, later = date(2026, 8, 23), date(2026, 8, 30)

    assert _repair([sooner, later]) == sooner
    assert _repair([sooner, later], known=date(2026, 8, 9)) == later
    # Both past full notice, so the date nearer the old one.
    assert _repair([sooner, later], known=date(2026, 7, 20)) == sooner


def test_a_certain_round_is_decided_on_the_day_of_the_replan():
    week = [SUN + timedelta(days=6), SUN + timedelta(days=7)]
    later = date(2026, 8, 30)

    # The tree alone would date the round to 30 August.
    assert _repair(week, known=later, earliest=SUN) is None
    assert _repair(week, known=later, earliest=SUN, certain=True) == week[1]


def test_a_one_day_move_is_measured_from_the_published_date():
    monday, later = date(2026, 8, 10), date(2026, 9, 6)
    friday = date(2026, 8, 7)

    # The search left the match on Sunday; fans know Friday, three days from Monday.
    assert _repair([monday, later], commitment_day=friday, known=SUN, published=friday) == later


def test_a_match_with_no_valid_date_stays_and_says_why():
    stuck = {}
    moved = _repair([SUN + timedelta(days=5)], certain=True, earliest=SUN, stuck=stuck)

    assert moved is None
    assert "too little notice (1 dates)" in stuck[_match().key]


@pytest.mark.parametrize(
    ("known", "offered"),
    [
        (date(2026, 7, 1), True),
        # Exactly a week's notice, then one day short of it.
        (date(2026, 8, 15), True),
        (date(2026, 8, 16), False),
        # After the only date: never offered before the tie is decided.
        (date(2026, 8, 23), False),
    ],
)
def test_an_optional_date_needs_notice_after_the_tie_is_decided(known, offered):
    day = date(2026, 8, 22)
    ties = [replace(c, known_on=known) for c in _tie("t1", probability=0.5)]
    _, find, _ = _setup(ties, _second_leg_match(), **_only_open(day, SUN))

    [found] = find()

    assert found.to_date == (day if offered else None)
    if not offered:
        assert "too soon after the tie is decided" in found.reason
