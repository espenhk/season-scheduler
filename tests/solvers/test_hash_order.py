"""The local search gives the same schedule whatever `PYTHONHASHSEED` a process
starts with (#143).

Run as separate processes because the hash seed is fixed at interpreter start.
The 2026 season is used because the small test world never moves far enough for
a last-bit difference in a summed cost to flip an accept decision.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HASH_SEEDS = ("1", "2")


# Runs cli.py with the spawn start method, whose workers get a hash seed of their own.
_SPAWN_CLI = (
    "import multiprocessing, runpy, sys\n"
    "if __name__ == '__main__':\n"
    "    multiprocessing.set_start_method('spawn')\n"
    "    sys.argv = ['cli.py', *sys.argv[1:]]\n"
    "    sys.path.insert(0, '.')\n"
    "    runpy.run_path('cli.py', run_name='__main__')\n"
)


def _generate(out: Path, hash_seed: str, *flags: str, spawn: bool = False) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    launcher = ["-c", _SPAWN_CLI] if spawn else ["cli.py"]
    subprocess.run(
        [
            sys.executable, *launcher, "generate", "--seed", "3", "--top-n", "1",
            "--scenarios", "0", "--out", str(out), *flags,
        ],
        cwd=ROOT, env=env, check=True, capture_output=True,
    )
    data = json.loads((out / "2026.json").read_text())
    data.pop("elapsed_s", None)
    return data


def test_fixed_iterations_give_the_same_schedule_under_different_hash_seeds(tmp_path):
    runs = [
        _generate(tmp_path / seed, seed, "--iterations", "12000") for seed in HASH_SEEDS
    ]
    assert runs[0] == runs[1]


def test_spawned_workers_match_a_single_process_under_another_hash_seed(tmp_path):
    single = _generate(tmp_path / "single", "1", "--iterations", "12000", "--workers", "1")
    spawned = _generate(
        tmp_path / "spawned", "2", "--iterations", "12000", "--workers", "4", spawn=True
    )
    assert single == spawned
