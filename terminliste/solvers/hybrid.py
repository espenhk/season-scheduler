"""`local+cpsat`: anneal for a share of the budget, then let CP-SAT improve each option (#128).

Local search is good at finding a feasible, decent schedule quickly and CP-SAT at
proving moves a random walk would not find, but it needs a long time to reach a
feasible schedule on the full season. Handing CP-SAT the annealed options as
hints keeps the first and gives it the second's starting point. The options are
re-solved one by one on their own pairings and never come back worse: see
`CpSatScheduler._solve_from_starts`.
"""

from __future__ import annotations

from dataclasses import replace

from .base import (
    Note,
    SolveRequest,
    SolverResult,
    SolverUnavailableError,
    info,
    select_diverse,
    severity_of,
)
from .cpsat import CpSatScheduler
from .local_search import LocalSearchScheduler
from .settings import CpSatSettings, HybridSettings, LocalSearchSettings
from .warm_start import StartOutcome


class HybridScheduler:
    name = "local+cpsat"

    def __init__(self, settings: HybridSettings | None = None) -> None:
        self.settings = settings or HybridSettings()
        # Per annealed option, what CP-SAT did with it in the last solve.
        self.start_outcomes: list[StartOutcome] = []

    def solve(self, request: SolveRequest) -> SolverResult:
        try:
            import ortools.sat.python.cp_model  # noqa: F401
        except ImportError as exc:  # pragma: no cover - exercised by absence
            raise SolverUnavailableError(
                "the local+cpsat solver needs OR-Tools — install it with "
                "`poetry install --with cpsat` or `pip install ortools`"
            ) from exc

        if request.replan is not None:
            raise ValueError(
                "local+cpsat cannot revise a schedule (--replan): CP-SAT's re-plan has no starting "
                "schedule to improve. Use --solver local or --solver cpsat"
            )
        share = self.settings.anneal_share
        workers = self.settings.workers
        local = LocalSearchScheduler(
            LocalSearchSettings.from_overrides(
                {
                    **({"workers": workers} if workers else {}),
                    **({"restarts": self.settings.restarts} if self.settings.restarts else {}),
                }
            )
        )
        cpsat = CpSatScheduler(
            CpSatSettings.from_overrides({"workers": workers} if workers else None)
        )

        anneal = replace(
            request,
            time_budget_s=request.time_budget_s * share,
            iterations=None
            if request.iterations is None
            else max(1, round(request.iterations * share)),
            starts=[],
        )
        annealed = local.solve(anneal)
        if not annealed.candidates:
            annealed.solver = self.name
            return annealed

        refine = replace(
            request,
            starts=annealed.candidates,
            time_budget_s=request.time_budget_s * (1 - share),
            iterations=(
                None
                if request.iterations is None
                else max(1, request.iterations - anneal.iterations)
            ),
        )
        refined = cpsat.solve(refine)
        self.start_outcomes = cpsat.start_outcomes

        won = sum(o.kept == "cpsat" for o in self.start_outcomes)
        lost = sum(o.cpsat_points is not None and o.kept == "start" for o in self.start_outcomes)
        notes = [
            *(_prefixed("local", n) for n in annealed.notes),
            info(
                f"local+cpsat: annealed {len(annealed.candidates)} option(s) for "
                f"{share:.0%} of the budget, CP-SAT improved {won}, "
                f"{lost} CP-SAT result(s) scored no better than their start and were discarded, "
                f"{sum(o.hinted for o in self.start_outcomes)} of "
                f"{sum(o.total for o in self.start_outcomes)} matches were hinted, "
                f"{sum(o.fallbacks for o in self.start_outcomes)} of "
                f"{sum(o.solves for o in self.start_outcomes)} hinted solves fell back to a partial hint"
            ),
            *(_prefixed("cpsat", n) for n in refined.notes),
        ]
        stats = annealed.search_stats
        stats += refined.search_stats
        # Whatever CP-SAT returned, the annealed options stay in the running.
        pool = {id(c): c for c in [*refined.candidates, *annealed.candidates]}
        candidates = select_diverse(list(pool.values()), request.top_n)
        for position, candidate in enumerate(candidates, start=1):
            candidate.label = f"Option {position}"
        return SolverResult(
            candidates=candidates,
            solver=self.name,
            iterations=annealed.iterations + refined.iterations,
            elapsed_s=annealed.elapsed_s + refined.elapsed_s,
            notes=notes,
            search_stats=stats,
            slot_plans=refined.slot_plans or annealed.slot_plans,
        )


def _prefixed(solver: str, note: str) -> Note:
    """`note` tagged with its phase's solver, keeping its severity."""
    text = str(note)
    return Note(text if text.startswith(solver) else f"{solver}: {text}", severity_of(note))
