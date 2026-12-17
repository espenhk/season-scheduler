"""Solver tuning values live in one frozen settings object per backend (#98)."""

from __future__ import annotations

import os
from dataclasses import FrozenInstanceError

import pytest
from test_search_speedups import _request

from terminliste.solvers import LocalSearchScheduler, get_scheduler
from terminliste.solvers.settings import CpSatSettings, LocalSearchSettings


def _signature(result):
    return [
        sorted((m.competition_id, m.home_team, m.away_team, m.leg, str(m.date)) for m in c.matches)
        for c in result.candidates
    ]


def test_local_search_defaults_are_the_values_it_shipped_with():
    assert LocalSearchSettings() == LocalSearchSettings(
        restarts=4, start_temperature=0.5, end_temperature=0.05,
        polish_fraction=0.25, polish_end_temperature=0.01,
    )


def test_cpsat_defaults_are_the_values_it_shipped_with_bar_the_worker_count():
    s = CpSatSettings()
    assert s.workers == os.cpu_count()
    assert (s.slot_reuse_share, s.max_level_two_retries, s.max_coverage_repairs) == (0.8, 6, 8)
    assert (s.repair_budget_share, s.first_solve_share, s.shrink_budget_share) == (0.2, 0.4, 0.25)
    assert (s.level_one_budget_share, s.restore_reserve_share) == (0.3, 0.1)
    assert (s.min_pass_budget_s, s.pass_count_slack) == (2.0, 0.05)


def test_a_default_settings_run_gives_the_schedule_the_explicit_old_defaults_gave():
    request = _request(iterations=400, time_budget_s=5.0)
    default = LocalSearchScheduler().solve(request)
    spelled_out = LocalSearchScheduler(
        restarts=4, start_temperature=0.5, end_temperature=0.05,
        polish_fraction=0.25, polish_end_temperature=0.01,
    ).solve(request)
    via_settings = get_scheduler("local").solve(request)

    assert _signature(default) == _signature(spelled_out) == _signature(via_settings)
    assert default.iterations == spelled_out.iterations


def test_settings_are_frozen():
    with pytest.raises(FrozenInstanceError):
        LocalSearchSettings().restarts = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        CpSatSettings().workers = 9  # type: ignore[misc]


@pytest.mark.parametrize("cls", [LocalSearchSettings, CpSatSettings])
def test_from_overrides_applies_known_fields_and_rejects_unknown_ones(cls):
    assert cls.from_overrides(None) == cls()
    assert cls.from_overrides({}) == cls()
    assert cls.from_overrides({"restarts" if cls is LocalSearchSettings else "workers": 2})
    with pytest.raises(ValueError, match="unknown .*Settings field.*restartz"):
        cls.from_overrides({"restartz": 2})


def test_overrides_reach_the_schedulers():
    local = get_scheduler("local", {"restarts": 2, "start_temperature": 0.9})
    assert (local.restarts, local.start_temperature) == (2, 0.9)
    assert local.settings.restarts == 2
    assert LocalSearchScheduler(restarts=3).settings.restarts == 3
    assert LocalSearchScheduler(LocalSearchSettings(restarts=5), restarts=3).restarts == 3
    pytest.importorskip("ortools")
    assert get_scheduler("cpsat", {"workers": 3}).settings.workers == 3


def test_get_scheduler_rejects_a_field_of_the_other_backend():
    with pytest.raises(ValueError, match="slot_reuse_share"):
        get_scheduler("local", {"slot_reuse_share": 0.5})


def test_cpsat_has_no_hard_coded_worker_count_or_reuse_literal():
    from pathlib import Path

    from terminliste.solvers import settings

    source = (Path(__file__).parents[2] / "terminliste/solvers/cpsat.py").read_text()
    assert "num_search_workers = 8" not in source
    assert "0.8" not in source
    assert settings.CpSatSettings().workers >= 1


def test_cli_flags_take_positive_integers_only(capsys):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[2]))
    import cli

    parser = cli.build_parser()
    args = parser.parse_args(["generate", "--restarts", "2", "--workers", "3"])
    assert (args.restarts, args.workers) == (2, 3)
    assert parser.parse_args(["generate"]).restarts is None
    with pytest.raises(SystemExit):
        parser.parse_args(["generate", "--workers", "0"])


def _sequential_signature(request, **settings):
    return _signature(LocalSearchScheduler(**settings).solve(request))


def test_iteration_runs_give_the_same_schedule_whatever_the_worker_count():
    request = _request(iterations=800, time_budget_s=5.0)
    one = LocalSearchScheduler(workers=1).solve(request)
    two = LocalSearchScheduler(workers=2).solve(request)
    four = LocalSearchScheduler(workers=4).solve(request)

    assert _signature(one) == _signature(two) == _signature(four)
    assert [c.score.sort_key for c in one.candidates] == [c.score.sort_key for c in four.candidates]
    assert [c.seed for c in one.candidates] == [c.seed for c in four.candidates]
    assert one.iterations == two.iterations == four.iterations
    assert one.search_stats.investigated == four.search_stats.investigated
    assert one.notes == four.notes


def test_default_workers_match_the_single_process_result():
    request = _request(iterations=400, time_budget_s=5.0)
    assert _signature(LocalSearchScheduler().solve(request)) == _sequential_signature(
        request, workers=1
    )


def test_default_worker_count_is_one_per_restart_capped_at_the_cpu_count(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 3)
    assert LocalSearchScheduler(restarts=8)._worker_count() == 3
    assert LocalSearchScheduler(restarts=2)._worker_count() == 2
    assert LocalSearchScheduler(restarts=4, workers=16)._worker_count() == 4
    assert LocalSearchScheduler(restarts=4, workers=1)._worker_count() == 1


def test_progress_from_worker_processes_reaches_the_callback():
    seen = []
    request = _request(iterations=2_000, time_budget_s=5.0, progress=seen.append)
    LocalSearchScheduler(workers=2, restarts=2).solve(request)
    assert {u.restart for u in seen} >= {0, 1}


def test_operator_base_weights_are_a_setting_that_reaches_the_move_picker():
    from test_search_speedups import _moves_and_scorer

    assert LocalSearchSettings().operator_base_weights == (0.44, 0.16, 0.12, 0.08, 0.12, 0.08)
    assert LocalSearchScheduler().operator_base_weights == (0.44, 0.16, 0.12, 0.08, 0.12, 0.08)
    scheduler = get_scheduler("local", {"operator_base_weights": (0.25, 0.25, 0.2, 0.1, 0.1, 0.1)})
    assert scheduler.operator_base_weights == (0.25, 0.25, 0.2, 0.1, 0.1, 0.1)

    request = _request(iterations=400, time_budget_s=5.0)
    default = _signature(LocalSearchScheduler().solve(request))
    other = _signature(scheduler.solve(request))
    assert default != other
    assert _moves_and_scorer()[1]._weights == [0.44, 0.16, 0.12, 0.08, 0.12, 0.08]


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--restarts", "2", "--workers", "3"], {"local": {"restarts": 2, "workers": 3}, "cpsat": {"workers": 3}}),
        ([], {"local": {}, "cpsat": {}}),
    ],
)
def test_generate_sends_each_flag_to_the_solvers_it_tunes(monkeypatch, tmp_path, argv, expected):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[2]))
    import cli

    seen: dict[str, dict] = {}

    class _NoOptions:
        name = "stub"

        def solve(self, request):
            from terminliste.solvers.base import SolverResult

            return SolverResult(solver="stub")

    def recorder(name, overrides=None):
        seen[name] = overrides
        return _NoOptions()

    monkeypatch.setattr(cli, "get_scheduler", recorder)
    cli.main(["generate", "--solver", "local,cpsat", "--iterations", "10", "--out", str(tmp_path), *argv])

    assert seen == expected


@pytest.mark.parametrize(
    "weights", [(1, 1, 1, 1, 1, 1), (0.44, 0.16, 0.12, 0.08, 0.12, 0.2), (0.5, 0.5, 0.0), (1.5, -0.5, 0, 0, 0, 0)]
)
def test_operator_base_weights_that_are_not_a_distribution_over_six_operators_are_rejected(weights):
    with pytest.raises(ValueError, match="operator_base_weights"):
        LocalSearchSettings.from_overrides({"operator_base_weights": weights})


def test_operator_base_weights_given_as_a_list_become_a_hashable_tuple():
    settings = LocalSearchSettings.from_overrides({"operator_base_weights": [0.2, 0.2, 0.2, 0.1, 0.1, 0.2]})
    assert settings.operator_base_weights == (0.2, 0.2, 0.2, 0.1, 0.1, 0.2)
    hash(settings)


def test_without_the_fork_start_method_restarts_run_in_one_process_and_say_so(monkeypatch):
    from terminliste.solvers import local_search as ls

    request = _request(iterations=400, time_budget_s=5.0)
    expected = _signature(LocalSearchScheduler(workers=1).solve(request))
    monkeypatch.setattr(ls, "_CAN_FORK", False)
    monkeypatch.setattr(
        ls, "ProcessPoolExecutor", lambda *a, **k: pytest.fail("no pool without fork")
    )
    result = LocalSearchScheduler(workers=4).solve(request)

    assert _signature(result) == expected
    assert any("fork" in note for note in result.notes)


def test_weights_that_leave_a_replan_no_operator_are_rejected():
    with pytest.raises(ValueError, match="shift or the flip"):
        LocalSearchSettings.from_overrides({"operator_base_weights": (0, 0.4, 0, 0.2, 0.2, 0.2)})
    LocalSearchSettings.from_overrides({"operator_base_weights": (0, 0.4, 0.1, 0.2, 0.2, 0.1)})
