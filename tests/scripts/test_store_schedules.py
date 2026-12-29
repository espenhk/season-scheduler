"""scripts/store_schedules.py: a new solve is attached to its season's release (#266)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "store_schedules", REPO / "scripts" / "store_schedules.py"
)
store = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(store)


class FakeGh:
    """The release as `gh` shows it: asset name -> content, or no release."""

    def __init__(self, assets: dict[str, str] | None = None, error: str = "HTTP 404"):
        self.assets = assets
        self.error = error

    def __call__(self, *args: str) -> str:
        if args[0] == "api":
            if self.assets is None:
                raise subprocess.CalledProcessError(1, "gh", stderr=self.error)
            return json.dumps({"assets": [{"name": name} for name in self.assets]})
        verb = args[1]
        if verb == "create":
            self.assets = {}
        elif verb == "download":
            name, folder = args[args.index("--pattern") + 1], args[args.index("--dir") + 1]
            (Path(folder) / name).write_text(self.assets[name])
        elif verb == "upload":
            path = Path(args[3])
            assert path.name not in self.assets or "--clobber" in args
            self.assets[path.name] = path.read_text()
        return ""


def _schedule(tmp_path: Path, hour: int) -> Path:
    path = tmp_path / "2027.json"
    path.write_text(json.dumps({"generated_at": f"2026-12-29T{hour:02}:00:00+00:00"}))
    return path


def test_the_first_build_creates_the_release_and_stores_the_schedule(tmp_path):
    gh = FakeGh()
    store.store(_schedule(tmp_path, 2), "o/r", gh)
    assert set(gh.assets) == {"2027.json", "2027-20261229T020000Z.json"}


def test_a_newer_solve_replaces_the_asset_and_keeps_the_older_copy(tmp_path):
    gh = FakeGh()
    store.store(_schedule(tmp_path, 2), "o/r", gh)
    store.store(_schedule(tmp_path, 3), "o/r", gh)
    assert "T03" in gh.assets["2027.json"]
    assert len(gh.assets) == 3


@pytest.mark.parametrize("hour", [1, 2])
def test_the_same_or_an_older_solve_is_not_uploaded(tmp_path, hour):
    gh = FakeGh()
    store.store(_schedule(tmp_path, 2), "o/r", gh)
    before = dict(gh.assets)
    assert "already holds" in store.store(_schedule(tmp_path, hour), "o/r", gh)
    assert gh.assets == before


def test_an_error_other_than_a_missing_release_is_not_taken_for_one(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        store.store(_schedule(tmp_path, 2), "o/r", FakeGh(error="HTTP 502"))


@pytest.mark.parametrize("corrupt", ["{", "[]", "{}"])
def test_an_unreadable_asset_is_replaced(tmp_path, corrupt):
    gh = FakeGh({"2027.json": corrupt})
    assert "stored" in store.store(_schedule(tmp_path, 2), "o/r", gh)
    assert "T02" in gh.assets["2027.json"]


def test_a_build_with_nothing_to_store_is_not_an_error(tmp_path):
    assert store.main([str(tmp_path), str(tmp_path / "missing")]) == 0
