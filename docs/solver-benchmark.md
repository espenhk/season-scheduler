# Solver benchmark: what each backend delivers

`scripts/bench_solvers.py` (#97) runs each solver on a world at several seeds
and budgets and records, per run, the best and mean option score, whether the
best option is feasible, time to first feasible, iterations and how far apart
the options are. The logic lives in `terminliste/solvers/bench.py`
(`run_cell`, `summarize`) so a grid search can import it; `scripts/grid_search.py`
does, see [solver-grid-search.md](solver-grid-search.md).

## What the columns mean

- **Points** are `Score.points`, the 0-100 quality scale; any hard violation
  caps it at 20 and decays below. *Best* is the top-ranked option, *mean option* the
  average over the `top_n` (3) options.
- **Feasible** counts runs whose best option has no hard violation.
- **First feasible** is the wall time until the search first reported a
  feasible scenario (a proposed move with no hard violation) through its
  progress callback, so it is as coarse as those updates (about 1/40 of a
  restart). CP-SAT calls progress once per pass and per Level 1 attempt, so its
  figure is only as fine as those; `–` means no feasible option appeared before the run ended.
- **Iterations** is the local search move count; for CP-SAT it is the number of
  search branches the solves explored, which is not comparable across backends.
  The measurements below predate the progress calls and the branch count, so
  their CP-SAT rows show `–` and 0.
- **Divergence** is the mean pairwise share of fixtures placed on different
  dates among a run's options.
- `--iterations N` fixes the work: local search's move count, and for CP-SAT its
  deterministic mode (one worker, `N x 0.005` deterministic seconds, at least 400 iterations), so scores
  are the same on any machine and only the wall-clock columns vary. A deterministic
  CP-SAT run is much weaker than the default all-worker run for the same effort;
  pass `--cpsat-seconds S` to keep CP-SAT on a wall-clock budget with all its workers
  (what the tables below used).

## Measurements

Taken on 2026-12-17 on a shared 4-core machine (other agents were running
builds and tests at the same time, so wall-clock figures and anything paced by
time are noisy and the 2026 runs are deliberately small). Seeds are the
numbers listed; OR-Tools 9.15.

**Small world** (8 + 6 teams, the solver contract tests' world):

```
python scripts/bench_solvers.py --world small --seeds 1,2,3,4,5 --iterations 4000 --cpsat-seconds 10
```

| World | Solver | Budget | Cells ok | Feasible | Best pts (mean, min–max) | Mean option pts | First feasible, median | Iterations | Wall s | Divergence |
|---|---|---|---|---|---|---|---|---|---|---|
| small | local | 4000 iter | 5/5 | 5/5 | 86.5 (86.1–86.8) | 85.3 | 0.0 s (5/5) | 3999 | 0.8 | 0.95 |
| small | cpsat | 10 s | 5/5 | 5/5 | 97.3 (96.7–98.1) | 94.2 | – | 0 | 10.2 | 0.95 |

```
python scripts/bench_solvers.py --world small --seeds 1,2,3 --seconds 5
```

| World | Solver | Budget | Cells ok | Feasible | Best pts (mean, min–max) | Mean option pts | First feasible, median | Iterations | Wall s | Divergence |
|---|---|---|---|---|---|---|---|---|---|---|
| small | local | 5 s | 3/3 | 3/3 | 86.8 (86.3–87.2) | 85.7 | 0.0 s (3/3) | 29759 | 5.0 | 0.97 |
| small | cpsat | 5 s | 3/3 | 3/3 | 95.8 (92.2–98.0) | 94.4 | – | 0 | 5.5 | 0.96 |

**2026 season** (Eliteserien + Toppserien; few seeds and short budgets,
because the runs share the machine):

```
python scripts/bench_solvers.py --world 2026 --solver local --seeds 1,2,3 --iterations 20000
```

| World | Solver | Budget | Cells ok | Feasible | Best pts (mean, min–max) | Mean option pts | First feasible, median | Iterations | Wall s | Divergence |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026 | local | 20000 iter | 3/3 | 3/3 | 87.3 (87.2–87.4) | 86.6 | 0.1 s (3/3) | 19998 | 9.2 | 0.99 |

```
python scripts/bench_solvers.py --world 2026 --seeds 1,2 --seconds 60
```

| World | Solver | Budget | Cells ok | Feasible | Best pts (mean, min–max) | Mean option pts | First feasible, median | Iterations | Wall s | Divergence |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026 | local | 60 s | 2/2 | 2/2 | 87.4 (87.2–87.6) | 86.7 | 0.1 s (2/2) | 121502 | 60.3 | 0.99 |
| 2026 | cpsat | 60 s | 2/2 | 1/2 | 47.8 (15.6–80.0) | 34.7 | – | 0 | 59.4 | 0.87 |

## Reading them

- Two or three seeds cannot rank the solvers on the 2026 data, and 60 s is a
  third of the default 180 s budget. What the runs do show: local search
  returned a feasible best option in every 2026 run; CP-SAT at 60 s found one in
  one of two (seed 1 ended infeasible at 15.6 points), consistent with
  CP-SAT needing more than a minute on the full season.
- On the small world CP-SAT scores about ten points higher than local search at
  the same 5 s, with both always feasible.
- "First feasible" is near zero for local search everywhere, so it does not yet
  separate configurations; it matters for solvers that start from an
  infeasible schedule.
- These figures are one machine, one afternoon. Use them as a starting point
  and re-run the commands to compare a change, not as thresholds.
