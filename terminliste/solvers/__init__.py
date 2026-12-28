from .base import (
    Candidate,
    ProgressUpdate,
    Scheduler,
    SearchStats,
    SolveRequest,
    SolverResult,
    SolverRun,
    SolverUnavailableError,
    divergence,
    select_diverse,
)
from .greedy import build_initial_schedule, plan_competitions
from .local_search import LocalSearchScheduler
from .multi import parse_solver_names, parse_top_n, solve_many
from .settings import AlnsSettings, CpSatSettings, HybridSettings, LocalSearchSettings

__all__ = [
    "AlnsSettings",
    "Candidate",
    "CpSatSettings",
    "HybridSettings",
    "LocalSearchScheduler",
    "LocalSearchSettings",
    "ProgressUpdate",
    "Scheduler",
    "SearchStats",
    "SolveRequest",
    "SolverResult",
    "SolverRun",
    "SolverUnavailableError",
    "build_initial_schedule",
    "divergence",
    "parse_solver_names",
    "parse_top_n",
    "plan_competitions",
    "select_diverse",
    "solve_many",
]


def get_scheduler(name: str, overrides: dict | None = None):
    """Resolve a solver by name, with `overrides` applied to its settings.

    CP-SAT and ALNS are imported lazily so the default install stays free of OR-Tools and
    a missing dependency produces a readable message rather than an ImportError
    at startup.
    """
    if name == "local":
        return LocalSearchScheduler(LocalSearchSettings.from_overrides(overrides))
    if name == "cpsat":
        from .cpsat import CpSatScheduler

        return CpSatScheduler(CpSatSettings.from_overrides(overrides))
    if name == "alns":
        from .alns import AlnsScheduler

        return AlnsScheduler(AlnsSettings.from_overrides(overrides))
    if name == "local+cpsat":
        from .hybrid import HybridScheduler

        return HybridScheduler(HybridSettings.from_overrides(overrides))
    raise ValueError(
        f"unknown solver {name!r} — expected 'local', 'cpsat', 'local+cpsat' or 'alns'"
    )
