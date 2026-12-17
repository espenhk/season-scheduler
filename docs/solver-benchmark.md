# Solver benchmark: what each backend delivers

`scripts/bench_solvers.py` (#97) runs each solver on a world at several seeds
and budgets and records, per run, the best and mean option score, whether the
best option is feasible, time to first feasible, iterations and how far apart
the options are. The logic lives in `terminliste/solvers/bench.py`
(`run_cell`, `summarize`) so a grid search can import it.

## What the columns mean

- **Points** are `Score.points`, the 0-100 quality scale; any hard violation
  caps it at 20 and decays below. *Best* is the top-ranked option, *mean option* the
  average over the `top_n` (3) options.
- **Feasible** counts runs whose best option has no hard violation.
- **First feasible** is the wall time until the search first reported a
  feasible scenario (a proposed move with no hard violation) through its
  progress callback, so it is as coarse as those updates (about 1/40 of a
  restart). CP-SAT reports no progress, shown as `–`.
- **Iterations** is the local search move count; CP-SAT does not count them (0).
- **Divergence** is the mean pairwise share of fixtures placed on different
  dates among a run's options.
- `--iterations N` fixes local search's move count, so its scores are the same
  on any machine; only the wall-clock columns then vary. CP-SAT ignores it and
  runs on `--cpsat-seconds`.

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

## Partial moves and the random draw (#99)

Four arms of `LocalSearchScheduler` (4 restarts, one worker), each built with
`LocalSearchSettings` overrides and run through `run_cell` with a scheduler
per arm, on the 2026 world (Eliteserien 16 teams and Toppserien 12 together),
`--iterations` budgets, best option's points per seed:

- `off`: `operator_base_weights=(0.55, 0.20, 0.15, 0.10, 0, 0)`, `random_draw_share=0`. What the solver did before #99 (a test pins its schedule).
- `moves`: the new default weights, `random_draw_share=0`.
- `draw`: the old weights, `random_draw_share=0.5`.
- `both`: the defaults.

| Budget | Seeds | Arm | Best pts mean | sd | min–max | Feasible |
|---|---|---|---|---|---|---|
| 15000 iter | 1–6 | off | 86.93 | 0.46 | 86.0–87.2 | 6/6 |
| 15000 iter | 1–6 | moves | 86.83 | 0.26 | 86.6–87.2 | 6/6 |
| 15000 iter | 1–6 | draw | 86.70 | 0.63 | 85.8–87.2 | 6/6 |
| 15000 iter | 1–6 | both | 86.69 | 0.42 | 86.0–87.2 | 6/6 |
| 60000 iter | 1–4 | off | 87.50 | 0.28 | 87.3–87.9 | 4/4 |
| 60000 iter | 1–4 | both | 87.61 | 0.62 | 86.7–88.1 | 4/4 |

(Shared 4-core machine; iteration budgets make the points machine-independent.)

What the numbers support: at these sample sizes no arm differs from `off` by
more than about one standard deviation, in either direction (15000 iterations:
`both` is 0.2 points lower, 60000: 0.1 higher), so there is no measured gain or
loss in score on the 2026 data. They do not show the moves are worth their
cost, and they do not show they are not: the runs are small, and the score
sits on a plateau near 87 where the difference between arms is smaller than
the difference between seeds. What the moves do change is what the search can
reach: the structural tests show a random 12-team draw offers partial round
swaps a circle-method one never does. The arms were not run on each league
alone: a single league's request fails the hard rules that tie the two leagues
together, so its points are not comparable.

Not measured: letting the two operators past `prune=True` at a finite penalty
(the open question in the issue). That changes `_anneal`'s acceptance rule,
which #126 is rewriting.
