"""`cli.py render`: a stored schedule drawn again, its fixtures untouched (#266)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from terminliste.model.loader import load_world
from terminliste.stored import StoredScheduleError, read_stored

REPO = Path(__file__).resolve().parents[2]


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "cli.py", *args], cwd=REPO, capture_output=True, text=True
    )


def _fixtures(data: dict) -> list:
    return [(o["label"], o["matches"]) for o in data["options"]]


def _scores(data: dict) -> list:
    keys = ("points", "hard_violations", "soft_total", "breakdown", "robustness")
    return [
        [o.get(k) for k in (*keys, "contingency_plan", "move_alternatives")]
        for o in data["options"]
    ]


@pytest.fixture(scope="module")
def solved(tmp_path_factory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("solved")
    done = _cli(
        "generate", "--season", "2027", "--iterations", "3000", "--restarts", "2",
        "--top-n", "2", "--scenarios", "20", "--with-baseline", "--out", str(out),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return out, json.loads((out / "2027.json").read_text(encoding="utf-8"))


def _render(source: Path, out: Path) -> dict:
    done = _cli("render", str(source), "--season", "2027", "--with-baseline", "--out", str(out))
    assert done.returncode == 0, done.stderr
    return json.loads((out / "2027.json").read_text(encoding="utf-8"))


def test_the_stored_json_is_versioned_and_keeps_the_solve(solved):
    _, data = solved
    assert data["format"] == 2
    assert data["solve"]["commit"]
    assert data["options"][0]["round_slots"]


def test_rendering_reproduces_the_fixtures_scores_and_solve_time(solved, tmp_path):
    out, data = solved
    again = _render(out / "2027.json", tmp_path)
    assert _fixtures(again) == _fixtures(data)
    assert _scores(again) == _scores(data)
    for key in ("generated_at", "solve", "base_seed", "requested_iterations", "elapsed_s"):
        assert again[key] == data[key], key
    page = (tmp_path / "2027.html").read_text(encoding="utf-8")
    assert "schedules solved" in page


def test_a_rendered_page_carries_what_each_move_does_to_the_score(solved, tmp_path):
    out, _ = solved
    again = _render(out / "2027.json", tmp_path)
    page = (tmp_path / "2027.html").read_text(encoding="utf-8")
    data = json.loads(re.search(r'id="report-data">(.*?)</script>', page, re.DOTALL)[1])
    solvers = [o for o in again["options"] if o["label"].startswith("Option")]
    assert solvers
    for stored, drawn in zip(solvers, data["options"], strict=False):
        planned = {(f["match"], f["to"]) for f in stored["contingency_plan"]["fallbacks"]}
        assert planned and len(drawn["alternatives"]["fallbacks"]) == len(planned)


def test_a_json_from_before_the_format_field_renders_the_same(solved, tmp_path):
    out, data = solved
    old = {k: v for k, v in data.items() if k not in ("format", "solve")}
    for option in old["options"]:
        option.pop("round_slots", None)
    source = tmp_path / "old.json"
    source.write_text(json.dumps(old), encoding="utf-8")
    again = _render(source, tmp_path / "out")
    assert _fixtures(again) == _fixtures(data)
    assert _scores(again) == _scores(data)
    assert again["generated_at"] == data["generated_at"]


@pytest.mark.parametrize(
    "spoil",
    [
        lambda d: d.update(format=99),
        lambda d: d.update(season="2026"),
        lambda d: d.update(options=[]),
        lambda d: d["options"][0]["matches"][0].update(home="nobody"),
        lambda d: d["options"][0]["matches"][0].update(venue="nowhere"),
        lambda d: d["options"][0]["matches"][0].pop("date"),
        lambda d: d.pop("generated_at"),
    ],
)
def test_a_stored_json_that_cannot_be_read_is_refused(solved, tmp_path, spoil):
    data = json.loads(json.dumps(solved[1]))
    spoil(data)
    source = tmp_path / "bad.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    world = load_world(REPO / "data")
    with pytest.raises(StoredScheduleError):
        read_stored(source, world.for_season("2027"), world.season("2027"))


def test_render_fails_on_an_unreadable_file_and_writes_nothing(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text("{", encoding="utf-8")
    done = _cli("render", str(source), "--season", "2027", "--out", str(tmp_path / "out"))
    assert done.returncode == 1
    assert "cannot read the stored schedule" in done.stderr
    assert not (tmp_path / "out").exists()
