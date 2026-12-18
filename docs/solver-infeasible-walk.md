# Infeasible walk for the local search (#127)

`docs/solver-research.md` points out that both annealers it rests on walk through infeasible
schedules on purpose, while `_anneal` scores with `prune=True` and rejects every move that adds a
hard violation. This adds that walk as an option (`LocalSearchSettings.infeasible_walk`, **off by
default**). The final paired comparison against the default is not in yet (see Measurement);
what is below is the mechanism and an exploratory sweep.

## What it does

For the first `infeasible_share` (0.7) of each restart's moves:

- the operators in `infeasible_operators` (`coarse`, the default: round swap, team swap and both partial moves;
  `partial`: the two partial moves; `all`) are scored without pruning, so they may add hard violations;
- **every** move, whatever its operator, is decided on `soft cost + w x (hard violations)` on both sides, so a
  repair is priced at the same weight as the violation it clears (the operator set only chooses which moves may add violations);
- a decision that involves an infeasible state (the current one or the proposal) is made at
  `infeasible_temperature_scale` x the annealing temperature, and a decision between feasible states at the schedule's own. The
  scale is the one extra knob, and it applies only there so that a hotter walk does not also heat the ordinary search;
- `w` starts at 10 and adapts once per stretch of 50 moves (Anagnostopoulos et al.): x1.5 when every move of the stretch ended
  infeasible, /1.5 when every one ended feasible, within [1, 1000]. These are constants of `WalkSpec`, not settings.

After the share, and for the whole polish phase (which is never given a walk), moves are scored pruned as before. It needs
`acceptance="annealing"`.

- **Best state.** `_anneal` tracks the best on the scorer's cost, where a violation outweighs any soft gain (10000 against soft totals in the low thousands), so a feasible state is
  never passed over for an infeasible one and a restart that ends in infeasible territory returns its best feasible state.
- **Frozen matches** never move: the walk changes only the accept decision.
- **Determinism.** The walk's weight lives in an object each `_anneal` run builds; `--iterations` runs are identical at any worker
  count. Mode off, the default path is the same code, with `prune=True` and the scorer's costs.
- **`DeltaScorer`** gains `proposed_hard` (the hard-violation count of the last proposal, pruned or not) and `hard_count` (the accepted state's).
- **Not the general protocol.** The walk sits beside an annealing-only rule: the rule is handed the walk's cost in place of the scorer's and never
  learns what a hard violation is. History rules remember costs, which a moving weight would invalidate, so the combination is refused. The
  next rule that wants a walk has to build the (hard, soft) protocol, with the rule owning `prune`.

## Cost of unpruned scoring

`python scripts/bench_scoring.py` (2026, 3000 moves of the annealer's own sequence, loaded 4-core machine, so only the ratio counts): delta scoring
2775 scores/s pruned and 2639 unpruned (0.95x); the whole loop 2437 and 2325 proposals/s. Pruning saves the soft rules only for the moves that break a hard
rule, a small minority, so unpruned scoring costs about 5% per move.

## Does it engage? Exploratory sweep

At the annealer's own temperatures (0.5 down to 0.05) a violating move's soft loss alone is usually far above the temperature: with the walk on at x1 (below), the 656 unpruned violating proposals of the two solves
had a soft change of +47.7 at the 10th percentile and +118.3 at the median (printed by the command below), so the walk barely engages whatever `w` is, which the first version of this PR did not test for.
`scripts/diagnose_infeasible_walk.py` counts, per operator, the proposals that raise the hard count, the ones accepted, and the accepted ones that
*lost* soft score (a worsening step through infeasible space, as against a violation taken for a soft gain), plus accepted repairs.

```
python scripts/diagnose_infeasible_walk.py --world 2026 --seeds 1,2 --iterations 15000 --scale 0,1,10,30,100,300 --operators coarse
```

Measured on main 13c5073 plus this PR (60541b3), 2026 season, seeds 1 and 2, 15000 iterations, `coarse`, summed over the walk operators and both seeds
(`x` is `infeasible_temperature_scale`; 4 restarts; "Violating proposals" includes ones pruned for the non-walk operators; "Taken" counts accepted proposals that raised the hard count):

| Setting | Violating proposals | Taken | Taken at a soft loss | Repairs taken | Best points (seed 1, seed 2) |
|---|---|---|---|---|---|
| walk off | – | – | – | – | 87.45, 85.61 |
| x1 | 1500 | 5 | 0 | 6 | 87.45, 85.68 |
| x10 | 1386 | 7 | 2 | 9 | 87.45, 86.11 |
| x30 | 1311 | 12 | 5 | 14 | 86.04, 85.53 |
| x100 | 1575 | 74 | 38 | 87 | 85.28, 85.65 |
| x300 | 1786 | 151 | 100 | 177 | 85.28, 84.20 |

At the default temperature (x1) the walk takes 5 violations over the two solves, none as a worsening step; at x10 and x30 it takes 7 and 12, of which 2 and 5 lose soft score.
Worsening steps become common from about x100 (38 of 74; 100 of 151 at x300). So the walk only starts doing what it was built to do at x100 and above.

## Measurement

Eight seeds per cell, 4 restarts, one worker per cell, the defaults (walk off) as baseline; `coarse` and `partial` operators at x1, x10, x30 and x100 on the short grids,
`coarse` only at 60000 iterations and 30 s. Measured on main 13c5073 plus this PR (60541b3); the committed tables are
[`grids/infeasible-walk-summary.md`](grids/infeasible-walk-summary.md). The iteration grids ran with `--jobs 2`, the 30 s grid with `--jobs 1`, on a shared 4-core machine
that was busy (load average 3 to 7 during the runs, other agents' jobs included), so the 30 s row and all wall times are load-sensitive; the iteration rows reproduce.

```
python scripts/grid_search.py --spec docs/grids/infeasible-walk.yml --spec docs/grids/infeasible-walk-long.yml --jobs 2 --out schedules/grid-walk
python scripts/grid_search.py --spec docs/grids/infeasible-walk-seconds.yml --jobs 1 --out schedules/grid-walk-s
```

Paired per-seed difference from the default in mean best points (mean; seeds ahead of 8; every run in every cell was feasible):

| Cell | small, 4000 it | 2026, 15000 it | 2026, 60000 it | 2026, 30 s |
|---|---|---|---|---|
| coarse x1 | +0.02 (1/8) | +0.21 (4/8) | +0.08 (6/8) | +0.32 (7/8) |
| coarse x10 | +0.07 (2/8) | -0.12 (2/8) | -0.22 (3/8) | +0.09 (4/8) |
| coarse x30 | -0.29 (2/8) | -0.86 (0/8), worse | -0.44 (4/8) | -0.11 (3/8) |
| coarse x100 | -0.70 (1/8) | -1.51 (1/8), worse | -1.46 (0/8), worse | -1.44 (0/8), worse |
| partial x1 | +0.02 (1/8) | +0.11 (3/8) | not run | not run |
| partial x10 | +0.07 (2/8) | -0.07 (1/8) | not run | not run |
| partial x30 | -0.41 (1/8) | -0.30 (1/8) | not run | not run |
| partial x100 | -0.89 (1/8) | -1.24 (0/8), worse | not run | not run |

"Worse" is the rig's verdict (the unpaired difference exceeds 2 standard errors); no cell is "better". Moves per second from the `--jobs 1` 30 s run (iterations / wall
seconds, mean over the eight seeds) are 1861 to 1972 across the five cells, within load noise of each other, and the median time to the first feasible report is 0.063 to 0.066 s in all five.

## Conclusion

**The default stays off.** No cell reaches 2 standard errors better, and where the walk does what it is meant to (x100: about half of the 74 violations taken are worsening steps through infeasible space)
it loses about 1.5 points on the season at every budget and 0.7 to 0.9 on the small world. The nominal leader is `coarse` x1 (+0.21, +0.08, +0.32 on the season, 7 of 8 seeds ahead at 30 s,
a paired difference of about 1.8 standard errors there, 0.32 against 0.51/sqrt(8)), and at x1 the walk took 5 violations over the two 15000-move solves of the sweep, so those differences are the search following a different trajectory
once a few decisions change, not the walk's mechanism at work: a weak lead for a repeat on more seeds, nothing more. Unpruned scoring costs about 5% per move
(`scripts/bench_scoring.py`), which the end-to-end moves per second do not show.

A likely reason it does not pay here: a violating move typically costs tens of soft points (median +118.3 at x1, from the sweep command above), so it takes a temperature of about x100 for the walk to take worsening steps, and a hot decision at an infeasible state drags the search away from the good solutions
the pruned search would have kept. Not measured: other walk shares, a walk applied only to a stretch before the pruned phase with its own cooling, the penalty weight's constants.
