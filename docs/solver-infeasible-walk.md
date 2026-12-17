# Infeasible walk for the local search (#127)

`docs/solver-research.md` points out that both annealers it rests on walk through infeasible
schedules on purpose, while `_anneal` scores with `prune=True` and rejects every move that adds a
hard violation. This adds that walk as an option (`LocalSearchSettings.infeasible_walk`, **off by
default**) and measures it. **Result: no gain on any budget; the default stays pruned.**

## What it does

For the first `infeasible_share` (0.7) of each restart's moves, a move from one of the operators in
`infeasible_operators` is scored without pruning and the Metropolis test sees
`cost = soft cost + w x (hard violations)` instead of the scorer's cost (a violation is 10000 there).
`w` starts at `infeasible_penalty` (10), is multiplied by `1 + infeasible_rate` (0.01) after every move
while the current state is infeasible and divided by it while feasible, within
`infeasible_penalty_min` / `infeasible_penalty_max` (1 / 1000). After the walk's share, and for the
whole polish phase, the restart is pruned as before. Operators: `all`, `coarse` (the default: round
swap, team swap, both partial moves) or `partial` (the two partial moves). It needs `acceptance="annealing"`.

- **Best state.** `_anneal` still tracks the best state on the scorer's cost, in which a violation
  outweighs any soft gain (10000 against soft totals in the low thousands), so a feasible state is never passed over for an
  infeasible one and a restart that ends in infeasible territory returns its best feasible state
  (test: a hot, near-free-violation walk with no pruned stretch ends infeasible and returns a feasible state no worse than it started with).
  Nothing is returned from the current state.
- **Frozen matches** never move: the walk changes only the accept decision, not which matches an
  operator may touch (test: a re-plan with the walk on over all operators).
- **Determinism.** The walk's weight lives in an object each `_anneal` run builds; `--iterations`
  runs are identical at any worker count (test). Mode off, the default path is the same code with
  `prune=True` and unchanged costs, and the default-digest test of #126 still passes.
- **`DeltaScorer`** gains `proposed_hard` (the hard-violation count of the last proposal, with or
  without pruning) and `hard_count` (the accepted state's).

### The seam

#126's `AcceptanceRule` takes one cost per state and cannot weigh violations itself. The walk is
a small object next to the rule instead of a change to the protocol: it decides whether a move is scored
pruned, and gives the rule the walk's cost in place of the scorer's, so the rule is unchanged. That
works because the walk is limited to annealing, whose decision uses only the delta; the
history rules remember costs, and a weight that changes would change every remembered cost by a different amount. The
loop keeps the best on the scorer's cost rather than the walk's.

## Cost of unpruned scoring

`scripts/bench_scoring.py` (2026, 3000 moves of the annealer's own sequence, a loaded 4-core machine, so only the ratio counts):
delta scoring 2775 scores/s pruned and 2639 unpruned (0.95x); whole loop 2437 and 2325 proposals/s. The pruned path skips
the soft rules only for the moves that break a hard rule, which are a minority, so removing pruning costs about 5%.
In the grid runs, moves per second with the walk on are within noise of the default (1998-2051 against 2047 on 2026 at 30 s, 2042-2244 against 2162 at
15000 iterations; the 60000-iteration wall times follow machine load, the default ran first and slowest, so they say nothing).

## Measurement

Grids `docs/grids/infeasible-walk*.yml`, full tables with paired per-seed differences in
[`grids/infeasible-walk-summary.md`](grids/infeasible-walk-summary.md); eight seeds per cell, 4 restarts, one worker per cell,
`PYTHONHASHSEED=0`, iteration grids with `--jobs 2`, the seconds grid with `--jobs 1`:

```
python scripts/grid_search.py --spec docs/grids/infeasible-walk.yml --spec docs/grids/infeasible-walk-long.yml --jobs 2 --out schedules/grid-walk
python scripts/grid_search.py --spec docs/grids/infeasible-walk-seconds.yml --jobs 1 --out schedules/grid-walk-s
```

Paired difference from the default in mean best points (± standard error; seeds ahead in brackets). Every run in
every cell was feasible, and the median time to a first feasible report (the scorer's
first feasible proposal; the greedy start is already feasible on the season) is the same as the default's.

| Cell | small, 4000 it | 2026, 15000 it | 2026, 60000 it | 2026, 30 s |
|---|---|---|---|---|
| coarse, w0=10 (the setting's defaults) | +0.07 ± 0.05 (3/8) | -0.06 ± 0.17 (3/8) | -0.08 ± 0.18 (4/8) | +0.02 ± 0.19 (4/8) |
| coarse, w0=30 | +0.12 ± 0.08 (3/8) | +0.03 ± 0.13 (3/8) | -0.12 ± 0.21 (3/8) | -0.04 ± 0.22 (4/8) |
| partial, w0=10 | +0.07 ± 0.05 (3/8) | -0.18 ± 0.09 (0/8) | -0.04 ± 0.12 (3/8) | +0.02 ± 0.16 (4/8) |
| partial, w0=30 | +0.12 ± 0.08 (3/8) | -0.11 ± 0.07 (0/8) | +0.03 ± 0.13 (4/8) | +0.14 ± 0.15 (6/8) |
| all, w0=10 | +0.04 ± 0.14 (1/8) | -0.11 ± 0.16 (2/8) | not run | not run |
| all, w0=30 | +0.17 ± 0.12 (3/8) | -0.12 ± 0.08 (1/8) | not run | not run |

(w0=3 cells, in the summary, are no different.)

## Result

Nothing beats the default; every cell is within noise, and the one cell that leads at the seconds budget
(`partial`, w0=30, +0.14 ± 0.15, 6 of 8 seeds ahead) is the same cell that sits at +0.03 at 60000 iterations and -0.11 at 15000, so it is
a lead to confirm with more seeds, not a result. The default stays off.

Why it does so little, from the move statistics of a small-world run: a move that adds a hard violation
usually also loses soft score. In one 600-move run from a feasible state, 36 proposals were violating and the first ten printed had a cost rise
of 10050 to 10160, that is 50 to 160 points of soft loss on top of the violation's own 10000, which
at the end temperatures of 0.05 to 0.5 is rejected whatever the violation costs. The moves the research doc expected to pay (a coarse
move that adds one rest violation a later shift clears) are not the kind that occur here: the walk would need a
penalty well below one soft point, and then the state wanders into infeasibility instead of through it.

Not measured: temperatures raised for the walk's stretch, a `swap_teams` that works (#151), walk shares other than 0.7,
rates other than 0.01, and budgets above 60000 iterations.
