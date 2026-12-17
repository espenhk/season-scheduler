# Acceptance rules for the local search (#126)

`_anneal` takes its accept/reject decision from an `AcceptanceRule`
(`terminliste/solvers/acceptance.py`), chosen by `LocalSearchSettings.acceptance`:

| Setting | Meaning |
|---|---|
| `acceptance="annealing"` (default) | Metropolis at the geometric temperature schedule, as before |
| `acceptance="late_acceptance"` | accept a move no worse than the current cost or the cost `history_length` moves ago (Burke and Bykov) |
| `acceptance="step_counting"` | accept a move no worse than the current cost or a bound reset to the current cost every `history_length` moves (Bykov and Petrovic); this counts every proposed move, the "SCHC-all" variant |

The history rules have no temperature, so under them `start_temperature`, `end_temperature` and
`polish_end_temperature` have no effect: the polish phase uses the same rule, not a low-temperature
Metropolis.

The default run is unchanged: a test pins the schedules, move counts and scores two seeds give
against a digest taken on main at f387c99, without the seam, with the operator weights and random-draw
share pinned. A rule's state lives in the rule object that each restart (and each polish run) builds
for itself, so `--iterations` runs stay identical at any worker count and hash seed.

## Measurement

`grids/acceptance-history.yml` and `grids/acceptance-seconds.yml`, run through the grid rig; the full
tables, with the paired per-seed differences against the default, are in
[`grids/acceptance-summary.md`](grids/acceptance-summary.md). Eight seeds per cell, 4 restarts, one worker
per cell, **paired against the default at da960b2** (six-entry operator weights, `random_draw_share=0.5`):

```
PYTHONHASHSEED=0 python scripts/grid_search.py --spec docs/grids/acceptance-history.yml --jobs 2 --out schedules/grid-acceptance --summary-out schedules/acceptance-iterations.md
PYTHONHASHSEED=0 python scripts/grid_search.py --spec docs/grids/acceptance-seconds.yml --jobs 1 --out schedules/grid-acceptance-s --summary-out schedules/acceptance-seconds.md
```

(The committed summary is the two outputs joined.) The machine had four cores shared with other
jobs: the iteration-budget scores do not depend on that, the 30 s rows and every "Wall s" column do.

**Moves per restart.** `history_length` only means something against the moves one `_anneal` run makes:
0.75 × the budget / 4 restarts, the rest going to the polish phase. That is 750 per restart on small/4000
and about 2800 on 2026/15000. At L=1000 on small the late-acceptance history never wraps and the
step-counting bound is never refreshed, so the two rules are the same rule there (accept anything no worse
than the restart's starting cost), which is why their rows are identical.

Paired difference from the default in mean best points (± standard error over the seeds; every
run was feasible; in brackets, seeds where the cell beat the default):

| Cell | small, 4000 it | 2026, 15000 it | 2026, 60000 it | 2026, 30 s |
|---|---|---|---|---|
| step counting, L=10 | -0.38 ± 0.11 (1/8) | -1.26 ± 0.19 (0/8) | -0.51 ± 0.28 (2/8) | -0.39 ± 0.26 (3/8) |
| late acceptance, L=10 | -0.92 ± 0.15 (0/8) | -2.40 ± 0.22 (0/8) | -1.40 ± 0.16 (0/8) | -1.00 ± 0.17 (0/8) |
| step counting, L=50 | -1.32 ± 0.24 | -3.26 ± 0.25 | -1.80 ± 0.20 | -1.31 ± 0.26 |
| late acceptance, L=50 | -1.58 ± 0.30 | -3.98 ± 0.22 | -2.89 ± 0.15 | -2.33 ± 0.17 |
| either, L=200 or 1000 | -1.6 | -4.2 to -4.5 | -3.7 to -5.4 | not run |

## Result: no rule beats the default

- **Late acceptance and step counting are worse at every history length and budget**, and the longer
  the history the worse. Read on the paired difference, even the best cell (step counting, L=10) is behind
  on all four budgets; on the unpaired rule (2 standard errors of the difference) it is "within noise" on
  small/4000 and at 30 s and "worse" at 2026/15000 and 60000. The long histories start with the greedy
  schedule's cost as their threshold and so accept a lot of worsening early; the default's temperatures
  were calibrated low because this landscape rewards hill climbing with the odd escape, and a rule with
  no temperature has no way to turn that down. The gap is smaller at 60000 iterations than at 15000 for
  the short histories but not for the long ones, so a much larger budget could change the picture.
- **Which conclusions could move when the defaults change.** #151 changes the default operator weights
  and #140 the restarts' start. The L ≥ 50 gaps (1 to 5 points, 0 of 8 seeds ahead) are far outside that.
  Step counting at L=10 at 60000 iterations and 30 s (-0.51 ± 0.28, 2/8 ahead; -0.39 ± 0.26, 3/8 ahead)
  is close, and could move.
- **Reheating** (annealing that jumps back to a share of the start temperature after a stretch without a
  new best) did nothing useful. Six cells (`reheat_idle_share` 0.1, 0.2, 0.4 × `reheat_temperature_share`
  0.25, 0.5) at three budgets, 18 in all: 12 reproduce the default's best points to the second decimal and
  the other 6 are 0.01 to 0.11 lower, all inside the noise. Measured at d8d489c, with the table in
  [`grids/acceptance-reheat-summary.md`](grids/acceptance-reheat-summary.md); not adopted, and removed
  from the code because it was the largest part of the new surface and showed no effect.

## Decision

Nothing is adopted; the default stays `annealing`. The seam stays because it is small (one module of
about 140 lines, two settings fields, no new dependency, a default path that is bit-identical) and
the infeasible-walk work (#127) needs the accept decision behind an interface. Late acceptance and step
counting stay as options so the numbers can be reproduced; they are measured and not recommended.

Not measured: history lengths between 1 and 10, budgets above 60000 iterations, the step-counting
variants that count only accepted or only improving moves, other worlds, reheating beyond the cells above.
