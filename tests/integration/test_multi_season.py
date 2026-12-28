"""Several seasons side by side (#183), proved on the real 2026 data plus a fixture 2027."""

from __future__ import annotations

import io
import json
import shutil
import sys
import urllib.error
from pathlib import Path

import pytest
import yaml

import cli
from terminliste.baseline import discover_baselines
from terminliste.model.loader import load_world

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import publish_web  # noqa: E402

NEWCOMER = "nyklubb_m"
RELEGATED = "aalesund_m"


@pytest.fixture(scope="module")
def two_seasons(tmp_path_factory) -> Path:
    """The committed data with 2027 replaced by one league: one club in, one out,
    same competition colour and short name as 2026."""
    data = tmp_path_factory.mktemp("multi") / "data"
    shutil.copytree(PROJECT_ROOT / "data", data)
    (data / "competitions" / "toppserien_2027.yml").unlink()

    clubs = yaml.safe_load((data / "clubs.yml").read_text(encoding="utf-8"))
    viking = next(c for c in clubs["clubs"] if any(t["id"] == "viking_m" for t in c["teams"]))
    clubs["clubs"].append(
        {
            "id": "nyklubb",
            "name": "Nyklubb",
            "short_name": "NYK",
            "city": "Oslo",
            "color": "#123456",
            "teams": [{**viking["teams"][0], "id": NEWCOMER}],
        }
    )
    (data / "clubs.yml").write_text(yaml.safe_dump(clubs, allow_unicode=True), encoding="utf-8")

    path = data / "competitions" / "eliteserien_2026.yml"
    league = yaml.safe_load(path.read_text(encoding="utf-8"))
    del league["phases"], league["playoff_rounds"]
    league.update(
        id="eliteserien_2027",
        season=2027,
        start="2027-03-13",
        end="2027-12-05",
        teams=[NEWCOMER if t == RELEGATED else t for t in league["teams"]],
    )
    (data / "competitions" / "eliteserien_2027.yml").write_text(
        yaml.safe_dump(league), encoding="utf-8"
    )
    season = {
        "id": 2027,
        "year": 2027,
        "start": "2027-03-13",
        "end": "2027-12-05",
        "competitions": ["eliteserien_2027"],
    }
    (data / "seasons" / "2027.yml").write_text(yaml.safe_dump(season), encoding="utf-8")
    return data


def test_the_newest_season_is_the_default(two_seasons):
    assert load_world(two_seasons).latest_season_id() == "2027"


def test_a_season_holds_only_its_own_clubs(two_seasons):
    world = load_world(two_seasons)
    old, new = world.for_season("2026"), world.for_season("2027")

    assert "nyklubb" not in old.clubs and NEWCOMER not in old.teams
    assert "nyklubb" in new.clubs and NEWCOMER in new.teams
    assert RELEGATED not in new.teams
    assert set(new.competitions) == {"eliteserien_2027"}
    # No women's league in 2027, so nothing couples and no club is dual.
    assert new.dual_clubs() == []
    assert old.dual_clubs()
    assert new.venues == world.venues


def test_the_2026_view_is_the_committed_world(two_seasons):
    committed = load_world(PROJECT_ROOT / "data").for_season("2026")
    view = load_world(two_seasons).for_season("2026")
    assert view.clubs == committed.clubs
    assert view.teams == committed.teams
    assert view.competitions == committed.competitions


@pytest.mark.parametrize("season", [None, "2026", "2027"])
def test_validate_accepts_either_season(two_seasons, monkeypatch, capsys, season):
    monkeypatch.setattr(cli, "DATA_ROOT", two_seasons)
    assert cli.main(["validate", *(["--season", season] if season else [])]) == 0
    out = capsys.readouterr().out
    assert ("Round slots, season 2027" in out) == (season != "2026")
    assert ("Round slots, season 2026" in out) == (season != "2027")


def test_generate_defaults_to_the_newest_and_reports_only_its_clubs(
    two_seasons, monkeypatch, tmp_path
):
    monkeypatch.setattr(cli, "DATA_ROOT", two_seasons)
    argv = ["generate", "--iterations", "200", "--restarts", "1", "--workers", "1"]
    assert cli.main([*argv, "--top-n", "1", "--out", str(tmp_path)]) == 0
    page = (tmp_path / "2027.html").read_text(encoding="utf-8")
    assert "Nyklubb" in page
    assert "Aalesund" not in (tmp_path / "2027.json").read_text(encoding="utf-8")
    assert "aalesund_m" not in page and "toppserien_2026" not in page
    assert "season-scheduler/2027/" in page


def test_explain_scores_a_schedule_in_its_own_season(two_seasons, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "DATA_ROOT", two_seasons)
    argv = ["generate", "--season", "2026", "--iterations", "200", "--restarts", "1"]
    assert cli.main([*argv, "--workers", "1", "--top-n", "1", "--out", str(tmp_path)]) == 0
    path = tmp_path / "2026.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["season"] == "2026"

    # A file that records no season is placed by the leagues it plays.
    for recorded in (True, False):
        if not recorded:
            del payload["season"]
            path.write_text(json.dumps(payload), encoding="utf-8")
        capsys.readouterr()
        assert cli.main(["explain", str(path), "--scenarios", "2"]) == 0
        assert "robustness over 2 outcomes" in capsys.readouterr().out


def test_baselines_can_be_narrowed_to_a_season():
    sources = PROJECT_ROOT / "baselines" / "sources"
    one_each = [*discover_baselines(sources, "2026"), *discover_baselines(sources, "2027")]
    assert one_each == discover_baselines(sources)
    assert [b.season_id for b in one_each] == ["2026", "2027"]
    assert discover_baselines(sources, "2028") == []


def _publish(monkeypatch, data, site, argv, live):
    """Run publish_web with a fake solver and a fake live site; returns the seasons built."""
    built = []

    def fake_run(cmd, **kw):
        season = cmd[cmd.index("--season") + 1]
        built.append(season)
        out = Path(cmd[cmd.index("--out") + 1])
        (out / f"{season}.html").write_text(f"built {season}")
        (out / f"{season}.json").write_text(f"built {season}")

    def fake_urlopen(url, timeout=None):
        path = url.split("?")[0].removeprefix("https://live.test/")
        answer = live.get(path, 404)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "no", {}, None)
        return io.BytesIO(answer)

    monkeypatch.setattr(publish_web, "SITE_DIR", site)
    monkeypatch.setattr(publish_web, "load_world", lambda _root: load_world(data))
    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)
    monkeypatch.setattr(publish_web.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(publish_web.time, "sleep", lambda _s: None)
    monkeypatch.setattr(sys, "argv", ["publish_web.py", *argv])
    assert publish_web.main() == 0
    return built


KEEP = ["--keep-from", "https://live.test"]
LIVE_2026 = {"2026/index.html": b"live 2026", "2026/2026.json": b"live json"}


def test_publish_builds_the_newest_and_keeps_the_rest(two_seasons, monkeypatch, tmp_path):
    assert _publish(monkeypatch, two_seasons, tmp_path, KEEP, LIVE_2026) == ["2027"]
    assert (tmp_path / "2027" / "index.html").read_text() == "built 2027"
    assert (tmp_path / "2026" / "index.html").read_text() == "live 2026"
    assert (tmp_path / "2026" / "2026.json").read_text() == "live json"
    landing = (tmp_path / "index.html").read_text()
    assert landing.index('href="2027/"') < landing.index('href="2026/"')


def test_publish_rebuilds_a_season_the_live_site_lacks(two_seasons, monkeypatch, tmp_path):
    assert _publish(monkeypatch, two_seasons, tmp_path, KEEP, {}) == ["2027", "2026"]
    assert (tmp_path / "2026" / "index.html").read_text() == "built 2026"


def test_publish_can_rebuild_an_older_season(two_seasons, monkeypatch, tmp_path):
    live = {"2027/index.html": b"live 2027", "2027/2027.json": b"live json"}
    built = _publish(monkeypatch, two_seasons, tmp_path, ["--season", "2026", *KEEP], live)
    assert built == ["2026"]
    assert (tmp_path / "2027" / "index.html").read_text() == "live 2027"


def test_publish_without_a_live_site_builds_one_season(two_seasons, monkeypatch, tmp_path):
    assert _publish(monkeypatch, two_seasons, tmp_path, [], {}) == ["2027"]
    assert not (tmp_path / "2026").exists()


def test_publish_fails_rather_than_replace_a_season_it_cannot_fetch(
    two_seasons, monkeypatch, tmp_path
):
    with pytest.raises(urllib.error.HTTPError):
        _publish(monkeypatch, two_seasons, tmp_path, KEEP, {"2026/index.html": 503})
    assert list(tmp_path.iterdir()) == []


def test_publish_rejects_an_unknown_season(two_seasons, monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        _publish(monkeypatch, two_seasons, tmp_path, ["--season", "2030"], {})
