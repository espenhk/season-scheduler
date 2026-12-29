"""When the Pages build renders a stored schedule and when it solves (#266)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import stored_schedules as stored
from terminliste.model.loader import load_world
from terminliste.stored import StoredScheduleError

REPO = Path(__file__).resolve().parents[2]
SITE = "https://live.test/site/"
RELEASE = "https://dl.test/releases/download"

_spec = importlib.util.spec_from_file_location("publish_web", REPO / "scripts" / "publish_web.py")
publish_web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish_web)

FILE = stored.SettingsFile(stored.make_settings("local", iterations=100, top_n=3, run=1))


def _data(solved="2026-12-29T02:19:01+00:00", solve=None, **extra) -> dict:
    return {"generated_at": solved, **({} if solve is None else {"solve": solve}), **extra}


def _site(monkeypatch, files: dict[str, object]) -> None:
    """Serve `files` (URL without its query -> JSON value, text or bytes); all else is 404."""

    def download(url):
        body = files.get(url.split("?")[0])
        if body is None or isinstance(body, bytes):
            return body
        return (body if isinstance(body, str) else json.dumps(body)).encode()

    monkeypatch.setattr(stored, "download", download)


def _live(season: str, data: object, page: str = "") -> dict:
    return {f"{SITE}{season}/{season}.json": data, f"{SITE}{season}/index.html": page or "<p>"}


def _asset(season: str, data: object) -> dict:
    return {f"{RELEASE}/schedules-{season}/{season}.json": data}


# -- the settings files -------------------------------------------------------


def test_every_season_has_a_settings_file():
    for season in load_world(REPO / "data").seasons:
        assert stored.load_settings(season) is not None, season


def test_the_committed_files_describe_the_runs_published_when_they_were_added():
    four = stored.load_settings("2027").settings
    assert four["solvers"] == ["local", "cpsat", "local+cpsat", "alns"]
    assert (four["time_budget_minutes"], four["iterations"]) == (35.0, None)
    assert four["top_n"] == {"local": 1, "cpsat": 1, "local+cpsat": 1, "alns": 1}
    assert stored.load_settings("2027").baseline is True
    one = stored.load_settings("2026").settings
    assert (one["solvers"], one["iterations"], one["top_n"]) == (["local"], 150_000, {"local": 3})


@pytest.mark.parametrize(
    "text",
    [
        "solvers: [local]",
        "solvers: [nope]\niterations: 5",
        "solvers: [local]\niterations: 5\ntime_budget_minutes: 1",
        "solvers: [local]\niterations: 0",
        "solvers: [local]\niterations: 5\nminutes: 3",
        "solvers: [local]\niterations: 5\nbaseline: sometimes",
        "- local",
    ],
)
def test_a_bad_settings_file_is_refused(tmp_path, text):
    (tmp_path / "2027.yml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="2027.yml"):
        stored.load_settings("2027", tmp_path)


def test_comments_layout_and_the_baseline_switch_are_not_new_settings(tmp_path):
    (tmp_path / "a.yml").write_text("solvers: [local]\niterations: 5\ntop_n: 3\n")
    (tmp_path / "b.yml").write_text(
        "# why\ntop_n: local=3\niterations: 5\nsolvers: local\nbaseline: false\n"
    )
    a, b = (stored.load_settings(name, tmp_path) for name in ("a", "b"))
    assert a.settings == b.settings and a.baseline and not b.baseline


# -- solve or render ----------------------------------------------------------

NOW = {"data": "d1", "code": "c1"}


@pytest.fixture
def unrecorded(monkeypatch):
    monkeypatch.setitem(stored.UNRECORDED, "2027", NOW)


def _stored(**solve) -> stored.Stored:
    return stored.Stored(_data(solve=solve), "live")


def test_nothing_stored_is_solved():
    assert stored.solve_reason(None, FILE, NOW) == "new"


@pytest.mark.parametrize(
    ("current", "reason"),
    [(NOW, None), ({**NOW, "data": "d2"}, "changed"), ({**NOW, "code": "c2"}, "changed")],
)
def test_a_schedule_without_a_fingerprint_renders_only_while_nothing_changed(
    unrecorded, current, reason
):
    old = stored.Stored(_data(season="2027"), "live")
    assert stored.solve_reason(old, FILE, current) == reason


def test_a_schedule_without_a_fingerprint_of_an_unlisted_season_is_solved():
    assert stored.solve_reason(stored.Stored(_data(season="2030"), "live"), FILE, NOW) == "changed"


def test_a_schedule_without_a_record_adopts_the_present_one(unrecorded):
    old = stored.Stored(_data(season="2027"), "live")
    assert stored.solve_reason(old, FILE, NOW) is None
    data = _data(solver="local", requested_iterations=100)
    stored.adopt(data, FILE, NOW)
    assert data["solve"] == {
        "fingerprint": NOW,
        "file_settings": FILE.settings,
        "settings": FILE.settings,
    }


def test_adoption_does_not_claim_settings_the_run_did_not_use():
    data = _data(solver="local", requested_iterations=999)
    stored.adopt(data, FILE, NOW)
    assert data["solve"] == {"fingerprint": NOW, "file_settings": FILE.settings}


def test_adoption_never_replaces_a_recorded_fingerprint():
    data = _data(solve={"fingerprint": {"data": "old"}})
    stored.adopt(data, None, NOW)
    assert data["solve"]["fingerprint"] == {"data": "old"}


@pytest.mark.parametrize(
    ("change", "current", "reason"),
    [
        ({}, NOW, None),
        ({"run": 2}, NOW, "settings"),
        ({"iterations": 101}, NOW, "settings"),
        ({}, {**NOW, "data": "d2"}, "changed"),
        ({}, {**NOW, "code": "c2"}, "changed"),
    ],
)
def test_a_changed_file_rule_or_datum_solves_again(change, current, reason):
    record = _stored(settings=FILE.settings, file_settings=FILE.settings, fingerprint=NOW)
    new = stored.SettingsFile({**FILE.settings, **change})
    assert stored.solve_reason(record, new, current) == reason


def test_a_manual_runs_schedule_stays_until_something_changes():
    manual = stored.make_settings("alns", time_budget_minutes=5)
    record = _stored(settings=manual, file_settings=FILE.settings, fingerprint=NOW)
    assert stored.solve_reason(record, FILE, NOW) is None
    bumped = stored.SettingsFile({**FILE.settings, "run": 2})
    assert stored.solve_reason(record, bumped, NOW) == "settings"


# -- the fingerprint ----------------------------------------------------------


def _package(tmp_path: Path, **files: str) -> str:
    for name, text in files.items():
        path = (tmp_path / name.replace("__", "/")).with_suffix(".py")
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return stored.code_fingerprint(tmp_path)


def test_only_a_change_in_what_the_solving_code_does_counts(tmp_path):
    before = _package(tmp_path, scoring__hard='def f():\n    """Doc."""\n    return 1\n')
    reworded = _package(tmp_path, scoring__hard="# why\ndef f():\n    return 1  # one\n")
    text = _package(tmp_path, scoring__rule_list="X = 1\n", report__render="X = 1\n")
    assert before == reworded == text
    assert _package(tmp_path, scoring__hard="def f():\n    return 2\n") != before
    assert _package(tmp_path, contingency="Y = 1\n") != before


def test_the_data_fingerprint_is_the_same_in_every_process():
    code = (
        "from scripts.stored_schedules import data_fingerprint as f, PROJECT_ROOT as r\n"
        "from terminliste.model.loader import load_world\n"
        "print(f(load_world(r / 'data'), '2027'))"
    )
    seen = {
        subprocess.run(
            [sys.executable, "-c", code],
            cwd=REPO,
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2")
    }
    assert len(seen) == 1


@pytest.mark.parametrize(("in_season", "changes"), [(True, True), (False, False)])
def test_only_travel_times_between_the_seasons_grounds_count(tmp_path, in_season, changes):
    shutil.copytree(REPO / "data", tmp_path / "data")
    world = load_world(tmp_path / "data")
    path = tmp_path / "data" / "travel_times.yml"
    text = path.read_text(encoding="utf-8")
    season = world.for_season("2027")
    homes = {t.home_venue for t in season.teams.values()}
    rows = yaml.safe_load(text)["pairs"]
    named = str(season.seasons["2027"]) + str(season.teams)
    row = next(r for r in rows if ({r["a"], r["b"]} <= homes if in_season else r["a"] not in named))
    before = stored.data_fingerprint(world, "2027")
    old = f"{{a: {row['a']}, b: {row['b']}, hours: {row['hours']},"
    assert old in text
    path.write_text(text.replace(old, old.replace(f"{row['hours']},", "99.5,")), encoding="utf-8")
    assert (stored.data_fingerprint(world, "2027") != before) is changes


def test_the_benchmark_rigs_are_not_solving_code(tmp_path):
    before = _package(tmp_path, solvers__alns="X = 1\n")
    assert _package(tmp_path, solvers__bench="Y = 1\n", solvers__grid="Z = 1\n") == before


def test_a_seasons_own_data_changes_only_its_fingerprint():
    world = load_world(REPO / "data")
    before = {s: stored.data_fingerprint(world, s) for s in world.seasons}
    world.seasons["2027"] = world.seasons["2027"].model_copy(update={"year": 2099})
    after = {s: stored.data_fingerprint(world, s) for s in world.seasons}
    assert after["2026"] == before["2026"] and after["2027"] != before["2027"]


# -- where it is read from ----------------------------------------------------


def test_the_live_site_is_read_and_its_page_gives_an_old_schedules_commit(monkeypatch):
    page = "<div>· generated Tue 29 Dec 2026 02:19 UTC from <code>8fda550</code> ·</div>"
    _site(monkeypatch, _live("2027", _data(), page))
    found = stored.fetch_stored("2027", SITE, RELEASE)
    assert found.data["solve"] == {"commit": "8fda550"}
    assert found.source.endswith("2027/2027.json")


def test_the_release_asset_stands_in_when_the_live_site_has_none(monkeypatch):
    _site(monkeypatch, _asset("2027", _data()))
    assert stored.fetch_stored("2027", SITE, RELEASE).source.startswith(RELEASE)


@pytest.mark.parametrize(
    ("live", "asset", "wins"),
    [("02", "03", RELEASE), ("03", "02", SITE), ("02", "02", SITE)],
)
def test_the_newer_solve_wins_and_the_live_one_on_a_tie(monkeypatch, live, asset, wins):
    files = _live("2027", _data(f"2026-12-29T{live}:00:00+00:00"))
    _site(monkeypatch, files | _asset("2027", _data(f"2026-12-29T{asset}:00:00+00:00")))
    assert stored.fetch_stored("2027", SITE, RELEASE).source.startswith(wins)


def test_on_a_tie_the_copy_with_a_fingerprint_wins(monkeypatch):
    # The live site still serves the old JSON while the build that adopted it deploys.
    files = _live("2027", _data()) | _asset("2027", _data(solve={"fingerprint": NOW}))
    _site(monkeypatch, files)
    assert stored.fetch_stored("2027", SITE, RELEASE).source.startswith(RELEASE)


def test_nothing_anywhere_is_none(monkeypatch):
    _site(monkeypatch, {})
    assert stored.fetch_stored("2027", SITE, RELEASE) is None


@pytest.mark.parametrize("bad", ['{"generated_at":', {"options": []}, "[]"])
def test_an_unreadable_copy_fails_even_beside_a_good_one(monkeypatch, bad):
    _site(monkeypatch, _live("2027", _data()) | _asset("2027", bad))
    with pytest.raises(StoredScheduleError):
        stored.fetch_stored("2027", SITE, RELEASE)


def test_a_page_without_its_schedule_is_not_solved_over(monkeypatch):
    _site(monkeypatch, {f"{SITE}2027/index.html": "<p>"})
    with pytest.raises(StoredScheduleError, match="refusing"):
        stored.fetch_stored("2027", SITE, RELEASE)


def test_a_fetch_that_fails_is_not_taken_for_a_missing_schedule(monkeypatch):
    def down(*_a, **_kw):
        raise OSError("down")

    monkeypatch.setattr(stored.urllib.request, "urlopen", down)
    monkeypatch.setattr(stored.time, "sleep", lambda _s: None)
    with pytest.raises(OSError):
        stored.download("https://live.test/x")


# -- the build as a whole -----------------------------------------------------


@pytest.fixture
def build(monkeypatch, tmp_path):
    """Run publish_web with solving, rendering and the network faked out.

    Returns `(run, calls)`: `calls` lists what was solved and rendered."""
    calls: list[tuple] = []

    def solve(season, settings, record, work, args):
        calls.append(("solve", season, settings, record["reason"]))
        return work / f"{season}.json"

    def render(season, path, baseline, out, args):
        calls.append(("render", season, baseline))
        out.mkdir(parents=True)
        (out / "index.html").write_text("page")
        (out / f"{season}.json").write_text(json.dumps({"options": []}))

    monkeypatch.setattr(publish_web, "_solve", solve)
    monkeypatch.setattr(publish_web, "_render", render)
    monkeypatch.setattr(publish_web, "read_stored", lambda *a: None)
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path / "site")
    monkeypatch.setattr(publish_web, "render_landing", lambda *a: None)

    def run(*args):
        argv = ["publish_web.py", "--keep-from", SITE, "--release-from", RELEASE, *args]
        monkeypatch.setattr(publish_web.sys, "argv", argv)
        return publish_web.main()

    return run, calls


def _published(**changes) -> dict:
    """Both seasons on the live site, rendered from their settings files already."""
    files = {}
    world = load_world(REPO / "data")
    for season in ("2026", "2027"):
        settings = stored.load_settings(season).settings
        record = {
            "settings": settings,
            "file_settings": settings,
            "fingerprint": stored.fingerprint(world, season),
            **changes.get(season, {}),
        }
        files |= _live(season, _data(solve=record))
    return files


def _kinds(calls) -> dict[str, str]:
    return {season: kind for kind, season, *_ in calls}


def test_a_push_renders_every_season_and_solves_nothing(monkeypatch, build):
    run, calls = build
    _site(monkeypatch, _published())
    assert run() == 0
    assert calls == [("render", "2026", True), ("render", "2027", True)]


def _old_live(monkeypatch) -> None:
    world = load_world(REPO / "data")
    for season in ("2026", "2027"):
        monkeypatch.setitem(stored.UNRECORDED, season, stored.fingerprint(world, season))
    files = _live("2026", _data(season="2026")) | _live("2027", _data(season="2027"))
    _site(monkeypatch, files)


def test_the_first_build_over_old_json_solves_nothing(monkeypatch, build):
    run, calls = build
    _old_live(monkeypatch)
    assert run("--job-limit", "180") == 0
    assert _kinds(calls) == {"2026": "render", "2027": "render"}


def test_old_json_is_solved_after_a_change_before_the_first_build(monkeypatch, build):
    run, calls = build
    _old_live(monkeypatch)
    monkeypatch.setitem(stored.UNRECORDED, "2027", {"data": "before", "code": "before"})
    assert run() == 0
    assert [c[1:2] + c[3:] for c in calls if c[0] == "solve"] == [("2027", "changed")]


def test_a_season_finished_before_another_failed_is_kept(monkeypatch, tmp_path):
    def cli(*args):
        if args[args.index("--season") + 1] == "2027":
            raise RuntimeError("timed out")
        out = Path(args[args.index("--out") + 1])
        (out / "2026.json").write_text(json.dumps({"solve": {}, "options": [{"solver": "local"}]}))

    _site(monkeypatch, {})
    monkeypatch.setattr(publish_web, "_cli", cli)
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path / "site")
    monkeypatch.setattr(publish_web.sys, "argv", ["publish_web.py", "--keep-from", SITE])
    monkeypatch.setattr(
        publish_web.stored_schedules,
        "load_settings",
        lambda season: stored.SettingsFile(stored.make_settings("local", iterations=5)),
    )
    assert publish_web.main() == 1
    assert [p.name for p in (tmp_path / "solved").iterdir()] == ["2026.json"]


def test_a_changed_file_solves_that_season_only(monkeypatch, build):
    run, calls = build
    old = {**stored.load_settings("2026").settings, "run": 0}
    _site(monkeypatch, _published(**{"2026": {"file_settings": old}}))
    assert run() == 0
    solved = [c for c in calls if c[0] == "solve"]
    assert solved == [("solve", "2026", stored.load_settings("2026").settings, "settings")]


def test_a_rule_or_data_change_solves_with_the_seasons_settings(monkeypatch, build):
    run, calls = build
    _site(monkeypatch, _published(**{"2027": {"fingerprint": {"data": "old", "code": "old"}}}))
    assert run("--job-limit", "180") == 0
    settings = stored.load_settings("2027").settings
    assert [c for c in calls if c[0] == "solve"] == [("solve", "2027", settings, "changed")]


def test_the_automatic_2027_solve_runs_the_owners_settings(monkeypatch, tmp_path):
    """From the workflow's push environment to the solver's command line (#266, #269)."""
    spec = importlib.util.spec_from_file_location(
        "pages_build", REPO / "scripts" / "pages_build.py"
    )
    pages = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pages)
    env = {
        "GITHUB_EVENT_NAME": "workflow_run",
        "SITE_URL": SITE,
        "RELEASE_URL": RELEASE,
        "JOB_LIMIT_MINUTES": "180",
    }
    commands = []

    def cli(*args):
        commands.append(args)
        if args[0] == "render":
            source, out = Path(args[1]), Path(args[args.index("--out") + 1])
            data = source.read_text()
        else:
            out = Path(args[args.index("--out") + 1])
            names = args[args.index("--solver") + 1].split(",")
            data = json.dumps(
                {"solve": {}, "options": [{"label": n, "solver": n, "matches": []} for n in names]}
            )
        season = args[args.index("--season") + 1]
        (out / f"{season}.html").write_text("page")
        (out / f"{season}.json").write_text(data)

    changed = {"fingerprint": {"data": "old", "code": "old"}}
    files = _published(**{"2027": changed})
    for key, body in files.items():
        if key.endswith(".json"):
            body.update(options=[])
    _site(monkeypatch, files)
    monkeypatch.setattr(publish_web, "_cli", cli)
    monkeypatch.setattr(publish_web, "read_stored", lambda *a: None)
    monkeypatch.setattr(publish_web, "SITE_DIR", tmp_path / "site")
    monkeypatch.setattr(publish_web, "render_landing", lambda *a: None)
    monkeypatch.setattr(publish_web.sys, "argv", ["publish_web.py", *pages.publish_args(env)])
    assert publish_web.main() == 0

    (solve,) = [c for c in commands if c[0] == "generate"]

    def value(flag):
        return solve[solve.index(flag) + 1]

    assert value("--season") == "2027"
    assert value("--solver") == "local,cpsat,local+cpsat,alns"
    assert value("--top-n") == "local=1,cpsat=1,local+cpsat=1,alns=1"
    assert value("--time-budget") == str(35 * 60.0)
    assert "--iterations" not in solve
    (render,) = [c for c in commands if c[0] == "render" and "2027" in c]
    assert "--with-baseline" in render


def test_a_manual_run_solves_its_season_with_exactly_its_inputs(monkeypatch, build):
    run, calls = build
    # The chosen season is solved even though what is stored for it cannot be read.
    _site(monkeypatch, _published() | _live("2027", "broken"))
    assert run("--solve", "--season", "2027", "--solver", "local,alns", "--iterations", "7") == 0
    asked = stored.make_settings(["local", "alns"], iterations=7, seed=42)
    assert calls[0] == ("solve", "2027", asked, "manual")
    assert _kinds(calls[1:])["2026"] == "render"


def test_an_unreadable_stored_schedule_publishes_nothing(monkeypatch, build, capsys, tmp_path):
    run, calls = build
    _site(monkeypatch, _published() | _live("2027", "broken"))
    assert run() == 1
    assert not calls
    assert "nothing is published" in capsys.readouterr().err
    assert not list((tmp_path / "site").glob("*/index.html"))


def test_a_file_solve_that_cannot_fit_the_job_fails_first(monkeypatch, build, capsys):
    run, calls = build
    _site(monkeypatch, _published(**{"2027": {"file_settings": {"run": 0}}}))
    assert run("--job-limit", "30") == 1
    assert not calls
    assert "does not fit in the job's 30 minute limit" in capsys.readouterr().err


def test_a_solve_missing_a_solver_fails(monkeypatch, tmp_path):
    def cli(*args):
        out = Path(args[args.index("--out") + 1])
        data = {"solve": {}, "options": [{"solver": "local"}]}
        (out / "2027.json").write_text(json.dumps(data))

    monkeypatch.setattr(publish_web, "_cli", cli)
    args = publish_web.argparse.Namespace(scenarios=1)
    settings = stored.make_settings("local,alns", iterations=5)
    with pytest.raises(RuntimeError, match="no schedule from alns"):
        publish_web._solve("2027", settings, {}, tmp_path / "w", args)


def test_a_render_that_changes_a_fixture_fails(monkeypatch, tmp_path):
    match = dict.fromkeys(stored.FIXTURE_FIELDS, "x")
    source = tmp_path / "in.json"
    source.write_text(json.dumps({"options": [{"label": "a", "matches": [match]}]}))

    def cli(*args):
        out = Path(args[args.index("--out") + 1])
        changed = {"options": [{"label": "a", "matches": [{**match, "date": "y"}]}]}
        (out / "2027.json").write_text(json.dumps(changed))

    monkeypatch.setattr(publish_web, "_cli", cli)
    args = publish_web.argparse.Namespace(scenarios=1)
    with pytest.raises(RuntimeError, match="changed the stored fixture lists"):
        publish_web._render("2027", source, True, tmp_path / "out", args)
