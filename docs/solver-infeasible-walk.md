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

At the annealer's own temperatures (0.5 down to 0.05) a violating move's soft loss alone is usually far above the temperature (a median near +110 points in the
reviewer's counts), so the walk barely engages whatever `w` is; the first version of this PR measured that and called it a null, which was not a test of the idea.
`scripts/diagnose_infeasible_walk.py` counts, per operator, the proposals that raise the hard count, the ones accepted, and the accepted ones that
*lost* soft score (a worsening step through infeasible space, as against a violation taken for a soft gain), plus accepted repairs and their soft loss.

```
PYTHONHASHSEED=0 python scripts/diagnose_infeasible_walk.py --world 2026 --seeds 1,2 --iterations 15000 --scale 0,1,10,30,100,300 --operators coarse
```

2026 season, seeds 1 and 2, 15000 iterations, `coarse`, summed over the walk operators and both seeds (`x` is `infeasible_temperature_scale`;
default 4 restarts; the walk-off row is the same two seeds without the walk):

| Setting | Violating proposals | Taken | Taken at a soft loss | Repairs taken | Best points (seed 1, seed 2) |
|---|---|---|---|---|---|
| walk off | – | – | – | – | 87.51, 86.18 |
| x1 | 1530 | 5 | 0 | 6 | 87.51, 85.59 |
| x10 | 1397 | 8 | 2 | 10 | 87.51, 85.74 |
| x30 | 1336 | 15 | 5 | 19 | 86.34, 85.33 |
| x100 | 1524 | 66 | 35 | 79 | 84.37, 84.09 |
| x300 | 1911 | 158 | 97 | 181 | 84.90, 83.71 |

(Violating proposals include the ones pruned for the non-walk operators; "taken" counts accepted proposals that raised the hard count.) So at the
default temperatures (x1) the walk takes 5 violations over the two solves, none of them as a worsening step; at x10 and x30 it takes 8 and 15, of which
2 and 5 lose soft score. Worsening steps become common from about x100 (35 of 66 taken; 97 of 158 at x300), and there the two seeds end about 3 and 2 points lower
(-3.14 and -2.09) than without the walk; x30 already costs seed 1 -1.17 and seed 2 -0.85, and x1 and x10 cost seed 2 -0.59 and -0.44. Two seeds on one world is an exploration, not a verdict. The PR's claim is only that, in this
sweep, no temperature made the walk both engage and pay.

## Measurement

The paired comparison (eight seeds, 2026 at 15000 and 60000 iterations and 30 s, and the small world, against the default, over the temperature range above) is
taken once on the final defaults with the reconciled grid rig, after the PRs ahead of this one have merged; the tables will be added here then. The earlier tables were
taken with a weight that was close to inert and a pricing that differed by operator, and were dropped.
