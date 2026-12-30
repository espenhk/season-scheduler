"""`contingency_coverage` as part of CP-SAT's models (#120).

A match too close to a commitment a team only maybe reaches needs a date it can move to.
Level 2 chooses that date together with the match days, under the planner's own validity
checks; Level 1 charges a slot that leaves a match no date whatever the other matches do.
Both price a match left without one rather than forbid it, so a model is never infeasible
over coverage, and `plan_for` still judges the schedule.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from ..contingency import ContingencyPlanner, Fallback
from ..model.schema import WEEKDAYS, Match


class Coverage:
    """The planner's answers that do not depend on the other matches, remembered."""

    def __init__(self, planner: ContingencyPlanner) -> None:
        self.planner = planner
        self._options: dict[tuple, tuple] = {}

    def options(
        self, match_of, key: tuple
    ) -> tuple[Match, tuple[str, ...], list[tuple[date, str]]] | None:
        """`(match, triggers, static fallbacks)` of the exposed match `match_of()` builds,
        None when it is not exposed. `key` must fix everything exposure and static validity
        read, the ground included: a tie drawn there exposes a match (#277)."""
        if key not in self._options:
            match = match_of()
            triggers = self.planner.triggers_of(match)
            self._options[key] = (
                (match, triggers, self.planner.static_fallbacks(match)) if triggers else None
            )
        return self._options[key]


def planner_of(constraints) -> ContingencyPlanner | None:
    return next((p for p in (getattr(c, "planner", None) for c in constraints) if p), None)


def add_fallbacks(model, coverage: Coverage, placed, days) -> list[tuple[str, object]]:
    """Choose a fallback date for every exposed match along with its day. Returns, per
    exposed match, its key and a variable that is true when it is left without one.

    `placed` and `days` are Level 2's items and day variables, one orientation per match.
    """
    planner = coverage.planner
    team_on_date: dict[tuple[str, date], list] = defaultdict(list)
    home_on_date: dict[tuple[str, date], list] = defaultdict(list)
    venue_on_date: dict[tuple[str, date], list] = defaultdict(list)
    legs: dict[tuple[str, int], list] = defaultdict(list)
    rounds: dict[tuple[str, int], list] = defaultdict(list)
    for item in placed:
        fixture = item.fixture
        for day, var in days[item.index].items():
            entry = (item.index, var)
            team_on_date[(fixture.home_team, day)].append(entry)
            team_on_date[(fixture.away_team, day)].append(entry)
            home_on_date[(fixture.home_team, day)].append(entry)
            venue_on_date[(item.venue_on(day), day)].append(entry)
            rounds[(fixture.competition_id, fixture.round_index)].append((item.index, day, var))
            if not item.moved:
                legs[(fixture.competition_id, fixture.leg)].append((day, var))

    lost_of: list[tuple[str, object]] = []
    # (item, triggers, fallback day) -> (variable, match, fallback)
    chosen: dict[tuple[int, tuple[str, ...], date], tuple] = {}
    free: dict[tuple[int, date], object] = {}

    def free_day(item, match: Match, day: date):
        """A variable that, when true, keeps every other match clear of `day` for `item`."""
        if (item.index, day) in free:
            return free[(item.index, day)]
        var = free[(item.index, day)] = model.NewBoolVar(f"free_{item.index}_{day}")
        blockers: list = []
        for team_id in (match.home_team, match.away_team):
            rest = planner.min_rest(team_id)
            for offset in range(-rest, rest + 1):
                blockers += team_on_date.get((team_id, day + timedelta(days=offset)), [])
        ground = planner.grounds.at(match.home_team, day, match.venue)
        blockers += venue_on_date.get((ground, day), [])
        for sibling in planner.siblings(match.home_team):
            blockers += home_on_date.get((sibling, day), [])
        others = {v.Index(): v for owner, v in blockers if owner != item.index}
        if not match.moved:
            for leg, late in ((match.leg - 1, True), (match.leg + 1, False)):
                for other, v in legs.get((match.competition_id, leg), []):
                    if (other >= day) if late else (other <= day):
                        others[v.Index()] = v
        if others:
            model.AddBoolAnd([v.Not() for v in others.values()]).OnlyEnforceIf(var)

        competition = item.league.plan.competition
        weekday = WEEKDAYS[day.weekday()]
        if (
            weekday in competition.day_quota
            and match.round_index not in competition.day_quota_exempt_rounds
        ):
            same = [
                v
                for owner, other, v in rounds[(competition.id, match.round_index)]
                if owner != item.index and other.weekday() == day.weekday()
            ]
            if same:
                model.Add(sum(same) <= competition.day_quota[weekday] - 1).OnlyEnforceIf(var)
        return var

    for item in placed:
        fixture = item.fixture
        final = fixture.round_index == item.league.rounds - 1
        lost = None
        for day, day_var in days[item.index].items():
            found = coverage.options(
                lambda item=item, day=day: _match(item, day),
                (
                    fixture.competition_id,
                    fixture.home_team,
                    fixture.away_team,
                    final,
                    day,
                    item.venue_on(day),
                ),
            )
            if found is None:
                continue
            match, triggers, options = found
            if lost is None:
                lost = model.NewBoolVar(f"uncovered_{item.index}")
                lost_of.append((item.key, lost))
            picks = []
            for target, kind in options:
                key = (item.index, triggers, target)
                if key not in chosen:
                    var = model.NewBoolVar(f"fb_{item.index}_{len(chosen)}")
                    model.AddImplication(var, free_day(item, match, target))
                    ground = planner.grounds.at(match.home_team, target, match.venue)
                    fallback = Fallback(target, ground, None, triggers, kind)
                    chosen[key] = (var, match, fallback)
                picks.append(chosen[key][0])
            model.AddBoolOr([*picks, lost]).OnlyEnforceIf(day_var)

    _exclude_clashes(model, planner, chosen)
    _cap_reserve_dates(model, planner, chosen)
    return lost_of


def _exclude_clashes(model, planner: ContingencyPlanner, chosen) -> None:
    """No two chosen fallbacks that could both be needed share a team too closely, a
    ground or a club's home day."""
    buckets: dict[object, list] = defaultdict(list)
    for key, (_, match, _) in chosen.items():
        day = key[2]
        for team_id in (match.home_team, match.away_team):
            buckets[team_id].append(key)
        buckets[day].append(key)
    seen: set[tuple] = set()
    for keys in buckets.values():
        for i, a in enumerate(keys):
            var_a, match_a, fb_a = chosen[a]
            for b in keys[i + 1 :]:
                if a[0] == b[0] or (a, b) in seen:
                    continue
                seen.add((a, b))
                var_b, match_b, fb_b = chosen[b]
                if planner.clashes((match_a, fb_a), (match_b, fb_b)):
                    model.AddBoolOr([var_a.Not(), var_b.Not()])


def _cap_reserve_dates(model, planner: ContingencyPlanner, chosen) -> None:
    on_day: dict[date, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for var, _, fallback in chosen.values():
        if fallback.kind == "reserve_date":
            group = fallback.trigger_node_ids[0].split("/", 1)[1]
            on_day[fallback.date][group].append(var)
    for day, groups in on_day.items():
        capacity, caps = planner.reserve_limits(day)
        load = []
        for group, vars_ in groups.items():
            if group not in caps:
                load += vars_
                continue
            total = model.NewIntVar(0, len(vars_), f"reserve_{day}_{len(load)}")
            model.Add(total == sum(vars_))
            counted = model.NewIntVar(0, caps[group], f"reserve_capped_{day}_{len(load)}")
            model.AddMinEquality(counted, [total, caps[group]])
            load.append(counted)
        model.Add(sum(load) <= capacity)


def _match(item, day: date) -> Match:
    fixture = item.fixture
    return Match(
        competition_id=fixture.competition_id,
        home_team=fixture.home_team,
        away_team=fixture.away_team,
        leg=fixture.leg,
        round_index=fixture.round_index,
        date=day,
        venue=item.venue_on(day),
        moved=item.moved,
    )
