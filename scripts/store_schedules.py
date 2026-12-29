#!/usr/bin/env python3
"""Attach each newly solved schedule to its season's release, `schedules-<season>` (#266).

    python3 scripts/store_schedules.py DIR ...   # each holds <season>.json files

Run by publish-pages.yml on site/ and solved/ (the seasons finished by a build that then failed) with REPO and GH_TOKEN set; standard library and `gh` only. The asset
`<season>.json` is the newest solve, which the next build falls back to; a copy named after the
time of the solve is kept beside it, so a later solve never loses an earlier one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def _release_assets(repo: str, tag: str, run=_gh) -> list[str] | None:
    """The release's asset names, or None when there is no such release."""
    try:
        release = json.loads(run("api", f"repos/{repo}/releases/tags/{tag}"))
    except subprocess.CalledProcessError as exc:
        if "HTTP 404" in (exc.stderr or ""):
            return None
        raise
    return [asset["name"] for asset in release["assets"]]


def _solved_at(path: Path) -> datetime:
    return datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["generated_at"])


def _holds(asset: Path, solved: datetime) -> bool:
    """Whether the asset is as new as `solved`; one that cannot be read is replaced."""
    try:
        return _solved_at(asset) >= solved
    except (ValueError, KeyError, TypeError):
        print(f"::warning::replacing the unreadable asset {asset.name}", flush=True)
        return False


def store(path: Path, repo: str, run=_gh) -> str:
    """Upload the schedule at `path` unless the release already holds it or a newer one."""
    season = path.stem
    tag = f"schedules-{season}"
    solved = _solved_at(path)
    assets = _release_assets(repo, tag, run)
    if assets is None:
        run(
            "release", "create", tag, "--repo", repo, "--latest=false",
            "--title", f"Published schedules {season}",
            "--notes", "Solved schedules, kept so the site can be rebuilt without solving.",
        )  # fmt: skip
        assets = []
    with tempfile.TemporaryDirectory() as tmp:
        if f"{season}.json" in assets:
            run(
                "release", "download", tag, "--repo", repo,
                "--pattern", f"{season}.json", "--dir", tmp,
            )  # fmt: skip
            if _holds(Path(tmp) / f"{season}.json", solved):
                return f"{tag}: already holds this schedule or a newer one"
        dated = f"{season}-{solved.astimezone(UTC):%Y%m%dT%H%M%SZ}.json"
        if dated not in assets:
            copy = Path(tmp) / "copy" / dated
            copy.parent.mkdir()
            copy.write_bytes(path.read_bytes())
            run("release", "upload", tag, str(copy), "--repo", repo)
    run("release", "upload", tag, str(path), "--repo", repo, "--clobber")
    return f"{tag}: stored the schedule solved {solved.isoformat()}"


def main(argv: list[str]) -> int:
    # A directory a build never got to is simply empty.
    paths = [path for folder in argv for path in sorted(Path(folder).rglob("*.json"))]
    if not paths:
        print(f"no schedules to store under {', '.join(argv)}")
    failed = False
    for path in paths:
        try:
            print(store(path, os.environ["REPO"]), flush=True)
        except subprocess.CalledProcessError as exc:
            # Annotated, as the workflow lets the deploy go on without the copy.
            print(f"::error::{path.name} was not stored in a release: {exc.stderr}", flush=True)
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
