"""`generate --require-feasible` fails the run when no option is feasible, and
the Pages build asks for it so an infeasible report is never deployed (#95)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import cli  # noqa: E402
import publish_web  # noqa: E402

FAST = ["generate", "--top-n", "1", "--scenarios", "0", "--iterations", "1"]


def _run(monkeypatch, out: Path, *flags: str, feasible: bool) -> int:
    real = cli.get_scheduler("local")

    class Stub:
        name = real.name

        def solve(self, request):
            result = real.solve(request)
            if not feasible:
                for candidate in result.candidates:
                    candidate.score.hard_violations = 1
            return result

    monkeypatch.setattr(cli, "get_scheduler", lambda _name: Stub())
    monkeypatch.setattr(sys, "argv", ["cli.py", *FAST, "--out", str(out), *flags])
    return cli.main()


def test_infeasible_fails_when_required_but_still_writes_report(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, "--require-feasible", feasible=False) == 2
    assert "no option satisfies every hard rule" in capsys.readouterr().err
    assert (tmp_path / "2026.html").exists() and (tmp_path / "2026.json").exists()


def test_infeasible_still_exits_zero_by_default(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, feasible=False) == 0


def test_feasible_passes_when_required(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, "--require-feasible", feasible=True) == 0


def test_publish_web_requires_feasible(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path)
    monkeypatch.setattr(publish_web.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    (tmp_path / "2026.html").write_text("x")
    monkeypatch.setattr(sys, "argv", ["publish_web.py"])
    assert publish_web.main() == 0
    cmd, kw = calls[0]
    assert "--require-feasible" in cmd
    assert kw["check"] is True
