"""Every planned move of a generated 2027 schedule comes after its decision day (#280)."""

from __future__ import annotations

from terminliste.frame import build_season_frame
from terminliste.model.travel import ApiTravelModel
from terminliste.scoring.base import EvalContext
from terminliste.scoring.registry import build_constraints
from terminliste.solvers.base import SolveRequest
from terminliste.solvers.local_search import LocalSearchScheduler


def test_no_fallback_is_dated_on_or_before_its_decision_day(world):
    cut = world.for_season("2027")
    season = cut.season("2027")
    competitions = [cut.competition(c) for c in season.competitions]
    frame = build_season_frame(cut, season)[0]
    request = SolveRequest(
        world=cut,
        season=season,
        competitions=competitions,
        constraints=build_constraints(cut, season, competitions, frame.commitments),
        ctx=EvalContext(world=cut, season=season, travel=ApiTravelModel(cut)),
        seed=1,
        top_n=1,
        iterations=3000,
        cup_schedules=frame.cup_schedules,
        commitments=frame.commitments,
        frame=frame,
    )

    best = LocalSearchScheduler().solve(request).candidates[0]

    fallbacks = best.contingency_plan.fallbacks
    days = {m.key: m.date for m in best.matches}
    minimum = season.contingency_policy.reschedule_min_notice_days
    assert any(fb.decided for fb in fallbacks.values())
    for key, fallback in fallbacks.items():
        # Only league matches are ever moved; cup and European ties are not fixtures here.
        assert key.split(":")[0] in season.competitions
        if fallback.decided:
            assert fallback.date > fallback.decided
            if abs((fallback.date - days[key]).days) > 1:
                assert (fallback.date - fallback.decided).days >= minimum
