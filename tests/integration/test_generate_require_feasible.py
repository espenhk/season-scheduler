"""`generate --require-feasible` fails the run when the best option is infeasible, and
the Pages build asks for it so an infeasible report is never deployed (#95)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import publish_web  # noqa: E402

import cli  # noqa: E402

FAST = ["generate", "--season", "2026", "--top-n", "1", "--scenarios", "0", "--iterations", "1"]


def _run(monkeypatch, out: Path, *flags: str, feasible: bool) -> int:
    real = cli.get_scheduler("local")

    class Stub:
        name = real.name

        def solve(self, request):
            result = real.solve(request)
            # One iteration says nothing about feasibility, so the stub decides it.
            for candidate in result.candidates:
                candidate.score.hard_violations = 0 if feasible else 1
            return result

    monkeypatch.setattr(cli, "get_scheduler", lambda _name, _overrides=None: Stub())
    monkeypatch.setattr(sys, "argv", ["cli.py", *FAST, "--out", str(out), *flags])
    return cli.main()


def test_infeasible_fails_when_required_but_still_writes_report(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, "--require-feasible", feasible=False) == 2
    assert "best option does not satisfy every hard rule" in capsys.readouterr().err
    assert (tmp_path / "2026.html").exists() and (tmp_path / "2026.json").exists()


def test_infeasible_still_exits_zero_by_default(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, feasible=False) == 0


def test_feasible_passes_when_required(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, "--require-feasible", feasible=True) == 0


def test_infeasible_best_fails_even_if_a_later_option_is_feasible(monkeypatch, tmp_path, capsys):
    real = cli.get_scheduler("local")

    class Stub:
        name = real.name

        def solve(self, request):
            result = real.solve(request)
            result.candidates[0].score.hard_violations = 1
            return result

    monkeypatch.setattr(cli, "get_scheduler", lambda _name, _overrides=None: Stub())
    argv = [
        "cli.py",
        "generate",
        "--season",
        "2026",
        "--top-n",
        "2",
        "--scenarios",
        "0",
        "--iterations",
        "1",
    ]
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(tmp_path), "--require-feasible"])
    assert cli.main() == 2
    assert "best option" in capsys.readouterr().err


def _out_dir(cmd):
    return Path(cmd[cmd.index("--out") + 1])


@pytest.fixture(autouse=True)
def _only_2026(monkeypatch):
    """These runs name no season; pin what "the newest" resolves to."""
    stub = SimpleNamespace(seasons={"2026": None}, latest_season_id=lambda: "2026")
    monkeypatch.setattr(publish_web, "load_world", lambda _root: stub)


def test_publish_web_requires_feasible(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        (_out_dir(cmd) / "2026.html").write_text("new html")
        (_out_dir(cmd) / "2026.json").write_text("new json")

    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["publish_web.py"])
    assert publish_web.main() == 0
    cmd, kw = calls[0]
    assert "--require-feasible" in cmd
    assert "--with-baseline" in cmd  # always shown (#228)
    assert kw["check"] is True
    assert (tmp_path / "2026" / "index.html").read_text() == "new html"
    assert (tmp_path / "2026" / "2026.json").read_text() == "new json"
    assert 'href="2026/"' in (tmp_path / "index.html").read_text()


def test_publish_web_passes_every_solver_through(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        (_out_dir(cmd) / "2026.html").write_text("html")
        (_out_dir(cmd) / "2026.json").write_text("json")

    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)
    argv = ["publish_web.py", "--solver", "local,cpsat", "--solver", "alns"]
    monkeypatch.setattr(sys, "argv", argv)
    assert publish_web.main() == 0
    cmd = calls[0]
    passed = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--solver"]
    assert passed == ["local", "cpsat", "alns"]


def test_publish_web_can_leave_the_published_list_off(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        (_out_dir(cmd) / "2026.html").write_text("html")
        (_out_dir(cmd) / "2026.json").write_text("json")

    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["publish_web.py", "--no-baseline"])
    assert publish_web.main() == 0
    assert "--with-baseline" not in calls[0]


def test_publish_web_iterations_replace_the_time_budget(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        (_out_dir(cmd) / "2026.html").write_text("html")
        (_out_dir(cmd) / "2026.json").write_text("json")

    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["publish_web.py", "--iterations", "1234"])
    assert publish_web.main() == 0
    cmd = calls[0]
    assert cmd[cmd.index("--iterations") + 1] == "1234"
    assert "--time-budget" not in cmd

    calls.clear()
    monkeypatch.setattr(sys, "argv", ["publish_web.py"])
    assert publish_web.main() == 0
    assert "--time-budget" in calls[0] and "--iterations" not in calls[0]


def test_publish_web_rejects_non_positive_iterations(monkeypatch, tmp_path):
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["publish_web.py", "--iterations", "0"])
    with pytest.raises(SystemExit):
        publish_web.main()


def test_publish_web_rejects_an_unknown_solver(monkeypatch, tmp_path):
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["publish_web.py", "--solver", "nope"])
    with pytest.raises(SystemExit) as exc:
        publish_web.main()
    assert exc.value.code == 2
    assert list(tmp_path.iterdir()) == []


def test_publish_web_failed_run_leaves_site_untouched(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("old html")
    (tmp_path / "2026.html").write_text("old season html")
    (tmp_path / "2026.json").write_text("old json")

    def failing_run(cmd, **kw):
        (_out_dir(cmd) / "2026.html").write_text("infeasible html")
        (_out_dir(cmd) / "2026.json").write_text("infeasible json")
        raise subprocess.CalledProcessError(2, cmd)

    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", failing_run)
    monkeypatch.setattr(sys, "argv", ["publish_web.py"])
    with pytest.raises(subprocess.CalledProcessError):
        publish_web.main()
    assert (tmp_path / "index.html").read_text() == "old html"
    assert (tmp_path / "2026.html").read_text() == "old season html"
    assert (tmp_path / "2026.json").read_text() == "old json"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026.html", "2026.json", "index.html"]
