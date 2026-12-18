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

## Partial moves and the random draw (#99)

`docs/grids/local-partial-moves.yml` is a grid-search spec (`docs/solver-grid-search.md`)
with four arms of `LocalSearchSettings`, run on the same seeds through `run_cell` (4
restarts, one worker, the 2026 world with both leagues). The rig's table gives each arm's
best-option points and its per-seed difference from `off`:

- `off`: `operator_base_weights=(0.61, 0.22, 0.17, 0, 0, 0)`, `random_draw_share=0`: shift, round swap and flip only, the search as it was before #99.
- `moves`: the default weights (swap_teams at 0, the partial moves on), `random_draw_share=0`.
- `draw`: the `off` weights, `random_draw_share=0.5`.
- `both`: the defaults.

These tables were regenerated after #148 (the team swap now proposes moves) on the head of #149. Before
#148 `off` was `(0.55, 0.20, 0.15, 0.10, 0, 0)` with a swap that never proposed, which is the same search
as a swap weight of 0 with the share spread over the other three, apart from the idle draws; the idle
draws used random numbers, so the `off` rows moved a little (86.86 to 86.96 at 15000 iterations, 87.45
to 87.60 at 60000, 87.45 to 87.69 at 40 s) and every other row moved with the default weights, so
nothing here is comparable with the tables this section held before.

```
python scripts/grid_search.py --spec docs/grids/local-partial-moves.yml --jobs 2 --out schedules/grid-arms
python scripts/grid_search.py --spec docs/grids/local-partial-moves.yml --time-budget 40 --jobs 1 --out schedules/grid-arms-time
```

The first command runs the 15000 and 60000 iteration rows; the second the 40 s row (`--time-budget`
replaces the spec's iteration blocks; `--jobs 1`, because wall-clock runs compete for cores).
Seconds-budget verdicts near the 2-standard-error line move with machine load; the iteration-budget rows
are the ones that reproduce digit for digit.

Points are `Score.points` of the best option. The difference columns pair each
arm with `off` on the same seed; "ahead" counts seeds where the arm scored
higher. Every run was feasible. Taken on a shared 4-core machine with other
jobs running, so the 40 s rows (the arms get different move counts per second,
and the rig runs the arms one after the other, not alternating) are noisier
than the iteration rows and will not reproduce digit for digit; the iteration rows
repeat exactly. The verdict column is the rig's unpaired rule
(2 standard errors of the difference); the paired columns are for information.

| Budget | Arm | Best pts mean | sd | Diff vs off, mean | Diff sd | Seeds ahead | Rig verdict |
|---|---|---|---|---|---|---|---|
| 15000 iter | off | 86.96 | 0.39 | – | – | – | – |
| 15000 iter | moves | 87.18 | 0.48 | +0.21 | 0.55 | 5/8 | within noise |
| 15000 iter | draw | 86.91 | 0.47 | -0.05 | 0.14 | 1/8 | within noise |
| 15000 iter | both | 86.92 | 0.40 | -0.04 | 0.50 | 4/8 | within noise |
| 60000 iter | off | 87.60 | 0.29 | – | – | – | – |
| 60000 iter | moves | 87.91 | 0.32 | +0.31 | 0.28 | 7/8 | better |
| 60000 iter | draw | 87.54 | 0.39 | -0.06 | 0.14 | 0/8 | within noise |
| 60000 iter | both | 88.05 | 0.15 | +0.45 | 0.26 | 8/8 | better |
| 40 s | off | 87.69 | 0.33 | – | – | – | – |
| 40 s | moves | 87.91 | 0.33 | +0.22 | 0.46 | 4/8 | within noise |
| 40 s | draw | 87.70 | 0.38 | +0.01 | 0.17 | 2/8 | within noise |
| 40 s | both | 88.03 | 0.32 | +0.33 | 0.60 | 4/8 | better |

**Per budget.** At 15000 iterations no arm differs from `off`. At 60000 iterations `moves` and `both`
are both better than `off` by the rig's rule (+0.31 on 7 of 8 seeds, +0.45 on 8 of 8); `draw` alone
is flat. At 40 s `both` is +0.33 ± 0.16, which sits at the rule's 2-standard-error line
(4 of 8 seeds ahead, so it rests on a few large seeds); a rerun under different machine load
gave +0.21 ± 0.18 on 6 of 8 seeds, within noise, in the same direction. `moves` alone is +0.22 within noise. The earlier tables had `moves`
at +0.14 at 60000 iterations and `both` at +0.51 and +0.70 at 60000 and 40 s; with the team
swap now out of the mix, `moves` alone gets more of the gain. `both` against `moves` (the random
draw's share of it) is +0.14 at 60000 iterations and +0.12 at 40 s and -0.26 at 15000 iterations, which
these 8 seeds cannot separate from zero: the rig does not test that pair.

**Defaults.** No default is changed here. What the rows support: the partial moves on, resting on the 60000-iteration rows (both
`moves` and `both` better), with the 40 s row consistent in direction but not a second
"better", and no cost at 15000 iterations (a default `generate` run is far above that budget). They say
less about `random_draw_share=0.5` than the earlier tables did: `draw` alone is flat everywhere, and
`both` against `moves` is not resolved.

The operator-count table that this section held (draws, proposals and accepts per operator) was
measured with the removed script, on code where the team swap proposed nothing, and the rig prints no
counts, so it is gone.

What these runs do not show: any other weights or share, each league alone (a
single league's request fails the rules that tie the two leagues together, so
its points are not comparable), or letting the two operators past `prune=True`
at a finite penalty, which is `_anneal`'s acceptance rule and #126's to rework.

## The team swap (#148)

`swap_teams` proposed nothing on the 2026 season, or on the small world: of every draw, 84% were
refused because one of the two teams had a *pinned* match, and the rest because the swapped match
landed on a blocked day. Every team plays in a pinned round (each league's final round is pinned to
one date, `FinalRoundSameSlot`), so the pinned test refused every pair. The guard dates from the
operator's first commit; the history before the repo split is squashed, so there is no commit at
which it fired alongside the pins.

Draws of the operator, counted by why each returned no proposal, from
`PYTHONHASHSEED=0 python scripts/diagnose_swap_teams.py --world 2026 --seeds 1,2 --iterations 3000 --restarts 3`
(the team-swap-on mix `0.44, 0.16, 0.12, 0.08, 0.12, 0.08`, adaptive reweighting on, one worker; each
seed runs once with `random_draw_share=0` (every restart on the circle draw) and once with 0.5 (restart 1 of 3 on the random draw, so 5 of 6 restarts start from the circle draw); only the operator's own draws
are counted). Before #148 the first row's rule refused all of them:

| 2026 season, 1449 draws | Count | Share |
|---|---|---|
| pair touches a pinned match (the old rule: refused) | 1449 | 100% |
| of which proposed now | 597 | 41.2% |
| of which refused now: a hard fixed requirement names a team in the pair | 587 | 40.5% |
| of which refused now: the relabelled match lands on a blackout, cup or European date | 265 | 18.3% |

The counts depend on the mix and the restart split (a reviewer's probe with another split gave the same shares); the 2026 rows were taken on this branch; the old rule's refusals are by construction (its test is the
first thing the operator checks, and every team plays in a pinned round). The small world
(`--world small`): all 1305 draws touch a pinned match and all 1305 are proposed now.

A round pin fixes a date for the whole round, whoever plays in it, and a team swap leaves every date
where it is, so it may relabel those matches. A hard `FixedRequirement` names its home team on its
date, so a pair that includes that team is still refused. A team swap renames the key of a pinned
match, and the polish phase re-reads each restart's pinned keys, so `_run_restart` now hands it the
keys as they are after the restart.

**Does it earn a weight?** In the run above the swap was drawn 1449 times, proposed 597 and had 126
accepted (21%). That does not make it pay. The
`docs/grids/local-swap-teams.yml` grid compares the old default (`0.44, 0.16, 0.12, 0.08, 0.12, 0.08`)
with the swap at 0 and its share spread over the others (`0.48, 0.17, 0.13, 0, 0.13, 0.09`), 8 seeds on
the 2026 season (full table in [`grids/local-swap-teams-summary.md`](grids/local-swap-teams-summary.md)).
Paired per seed (the table's paired column), swap on minus swap off,
best-option points; the 20 s row was rerun on the head of #149 (the iteration rows repeated exactly):

| Budget | Mean diff | sd | se | Seeds ahead |
|---|---|---|---|---|
| 6000 iterations | +0.23 | 0.52 | 0.18 | 5/8 |
| 20000 iterations | -0.27 | 0.35 | 0.12 | 2/8 |
| 20 s | -0.35 | 0.47 | 0.17 | 1/8 |

At equal moves the two are level (6000) or the swap slightly behind (20000); under a clock the swap is
behind because each proposal rewrites a team pair's whole season, so the run makes fewer moves (in the first
run of the 20 s row, about 19300 against 25500 moves in 20 s, with a mean of -0.56; the 20 s row depends on the machine's load (a rerun at `--jobs 2` under heavy load gave -0.42, worse by the rule, against the committed -0.35, within noise: same direction, so a seconds-budget verdict near the 2-standard-error line is not a stable one): an earlier run of the
same grid on a busier machine had 13200 against 20200 moves and swap off ahead on 6 of 8 seeds, +0.45).
The reviewer of #151 also tried a swap weight of 0.04: swap on minus off was +0.43 (7/8 seeds) at 6000
iterations, -0.04 at 20000 and -0.17 at 20 s, so a small share helps only at the shortest budget.
The default is now the swap at 0. The
operator stays in `_MoveSet` and runs when a weight is set above 0, and the layer it searches (which
club sits on which draw line) is then searched by the starting draw alone: the circle or random
draw, the joint draw and `align_dual_clubs`.

Measured here: one world and one set of other weights, seeds 1-8. Not measured: other swap weights
(only 0.08 against 0), the swap on a league without a pinned final round, or a cheaper swap that
checks fewer matches before it proposes.

## Fix-and-optimise: `--solver alns` (#101)

Result: **null.** At equal total budget `alns` is level with `local` on the small world and
0.4-0.5 points behind it on the 2026 season (one seed in eight ahead). Day and orientation repair
of small neighbourhoods does not make up for the 30% of the budget taken from the annealer.

Measured through `scripts/bench_solvers.py`'s `run` (a driver that also read each `alns` run's audit),
`--solver local,cpsat,alns --top-n 3`, seeds 1-8, OR-Tools 9.15, on a shared 4-core machine
with other jobs running (wall-clock rows, and so every `seconds` row, are load-sensitive). A budget is
the same for the three solvers: `iterations N` is N moves for `local`, 0.7 N moves plus 0.3 N x 0.005
deterministic seconds of sub-solves for `alns`, and N x 0.005 deterministic seconds for `cpsat`; `seconds S`
is S wall seconds for each. Best-option points, mean over seeds; the difference is `alns` minus `local`
paired per seed.

| World | Budget | local | cpsat | alns | alns - local (se) | seeds ahead |
|---|---|---|---|---|---|---|
| small | 8000 iterations | 86.46 | 98.68 | 86.58 | +0.12 (0.19) | 3/8 (1 tie) |
| small | 10 s | 87.10 | 96.22 | 87.16 | +0.07 (0.14) | 4/8 (1 tie) |
| 2026 | 20000 iterations | 87.25 | 65.40 (7/8 feasible) | 86.79 | -0.46 (0.14) | 1/8 |
| 2026 | 90 s | 88.59 | 74.35 | 88.20 | -0.39 (0.16) | 1/8 |

Every `local` and `alns` run was feasible. The deterministic `cpsat` cells are far weaker than the
default all-worker `cpsat` (see above) on the 2026 season.

**What the sub-solves did** (summed over the 8 seeds; "improved" = the scorer's cost dropped and the
step was kept; "model only" = CP-SAT's objective rose but the scorer's did not drop, so the step was
undone; "neutral" = changed the schedule without moving either; "same" = returned the schedule it
started from):

| World | Budget | sub-solves | improved | model only | neutral | same | infeasible |
|---|---|---|---|---|---|---|---|
| small | 8000 iterations | 3200 | 19 (0.6%) | 0 | 365 | 2683 | 133 |
| small | 10 s | 743 | 7 (0.9%) | 0 | 88 | 610 | 38 |
| 2026 | 20000 iterations | 415 | 60 (14%) | 180 (43%) | 106 | 69 | 0 |
| 2026 | 90 s | 329 | 14 (4.3%) | 142 (43%) | 108 | 65 | 0 |

- On the small world fewer than one sub-solve in a hundred improves anything, in line with the
  fewer-than-one-in-ten the research doc's source reports; most return the schedule they started from,
  so the annealed day assignment is already optimal inside the neighbourhoods. The infeasible ones are
  all on annealed options that already break a hard rule the day model cannot fix by moving days.
- On the 2026 season 43% of sub-solves raise CP-SAT's objective and do not lower the scorer's cost.
  With the extra terms below the small world has none, so the remainder is a gap between CP-SAT's
  rest-comfort and exposed-day pricing and the scorer's, not an unmodelled rule: this is the evidence
  for #90's "drifted subset" that acceptance by the scorer guards against.
- Accepting by the scorer is what keeps this harmless: with CP-SAT's objective alone, the first
  version (no home/away terms for flips, no `consecutive_away_days`) had 125 of 400 small-world
  sub-solves "improve" while the scorer got worse.
- The gain per kept step is small, and the 30% of the budget the annealer gives up costs more than the
  repair returns. Not measured: other `anneal_share` values, a longer budget where the annealer has
  stalled, neighbourhoods that free slots (the window-of-rounds and team-in-window ones of #101,
  which need a Level 1 model over the option's own pairings), the learned neighbourhood choice, and
  the grid rig over `AlnsSettings`.
