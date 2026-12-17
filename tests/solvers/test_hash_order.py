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


def _generate(out: Path, hash_seed: str, *flags: str) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    subprocess.run(
        [
            sys.executable, "cli.py", "generate", "--seed", "3", "--top-n", "1",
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
