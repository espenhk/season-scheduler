"""The local search gives the same schedule whatever `PYTHONHASHSEED` a process
starts with (#143).

Run as separate processes because the hash seed is fixed at interpreter start.
Equal end-of-run JSON alone is luck of the trajectory: a last-bit difference in a
summed cost flips an accept decision only sometimes. So the single-process runs
also digest every cost the scorer returns, which catches the first such
difference.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HASH_SEEDS = ("1", "2")


# Runs cli.py in-process, writing a digest of every cost the scorer produced to
# $COST_DIGEST.
_COST_TRACE_CLI = (
    "import hashlib, os, runpy, sys\n"
    "sys.argv = ['cli.py', *sys.argv[1:]]\n"
    "sys.path.insert(0, '.')\n"
    "from terminliste.scoring import incremental\n"
    "costs = []\n"
    "propose, resync = incremental.DeltaScorer.propose, incremental.DeltaScorer.resync\n"
    "def traced_propose(self, *args, **kwargs):\n"
    "    result = propose(self, *args, **kwargs)\n"
    "    costs.append(repr(result[0]))\n"
    "    return result\n"
    "def traced_resync(self):\n"
    "    resync(self)\n"
    "    costs.append(repr(self.cost))\n"
    "incremental.DeltaScorer.propose = traced_propose\n"
    "incremental.DeltaScorer.resync = traced_resync\n"
    "try:\n"
    "    runpy.run_path('cli.py', run_name='__main__')\n"
    "finally:\n"
    "    digest = hashlib.sha1('\\n'.join(costs).encode()).hexdigest()\n"
    "    open(os.environ['COST_DIGEST'], 'w').write(digest)\n"
)

# Runs cli.py with the spawn start method: with no PYTHONHASHSEED in the
# environment, each spawned worker draws a hash seed of its own.
_SPAWN_CLI = (
    "import multiprocessing, runpy, sys\n"
    "if __name__ == '__main__':\n"
    "    multiprocessing.set_start_method('spawn')\n"
    "    sys.argv = ['cli.py', *sys.argv[1:]]\n"
    "    sys.path.insert(0, '.')\n"
    "    runpy.run_path('cli.py', run_name='__main__')\n"
)


def _generate(out: Path, hash_seed: str | None, launcher: list[str], *flags: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONHASHSEED"}
    if hash_seed is not None:
        env["PYTHONHASHSEED"] = hash_seed
    env["COST_DIGEST"] = str(out / "costs.sha1")
    out.mkdir(parents=True)
    subprocess.run(
        [
            sys.executable,
            *launcher,
            "generate",
            "--season",
            "2026",
            "--seed",
            "3",
            "--top-n",
            "1",
            "--scenarios",
            "0",
            "--out",
            str(out),
            *flags,
        ],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
    )
    data = json.loads((out / "2026.json").read_text())
    data.pop("elapsed_s", None)
    data.pop("generated_at", None)
    if (out / "costs.sha1").exists():
        data["cost_digest"] = (out / "costs.sha1").read_text()
    return data


def test_fixed_iterations_give_the_same_schedule_and_costs_under_different_hash_seeds(tmp_path):
    runs = [
        _generate(
            tmp_path / seed, seed, ["-c", _COST_TRACE_CLI], "--iterations", "2000", "--workers", "1"
        )
        for seed in HASH_SEEDS
    ]
    assert runs[0]["cost_digest"] and runs[0] == runs[1]


def test_spawned_workers_with_their_own_hash_seeds_match_a_single_process(tmp_path):
    single = _generate(
        tmp_path / "single", "1", ["cli.py"], "--iterations", "12000", "--workers", "1"
    )
    spawned = _generate(
        tmp_path / "spawned", None, ["-c", _SPAWN_CLI], "--iterations", "12000", "--workers", "4"
    )
    assert single == spawned
