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
tables are in [`grids/acceptance-summary.md`](grids/acceptance-summary.md). Eight seeds per cell, 4 restarts,
one worker per cell, **paired against the current defaults** (main at 3a8f070: team swap off, `random_draw_share=0.5`,
`pattern_start` off, annealing), with the rig as merged in #150:

```
python scripts/grid_search.py --spec docs/grids/acceptance-history.yml --jobs 2 --out schedules/grid-acceptance --summary-out schedules/acceptance-iterations.md
python scripts/grid_search.py --spec docs/grids/acceptance-seconds.yml --jobs 1 --out schedules/grid-acceptance-s --summary-out schedules/acceptance-seconds.md
```

(The committed summary is the two outputs joined.) The machine had four cores shared with other
jobs: the iteration-budget rows reproduce digit for digit, the 30 s rows and every "Wall s" column do not;
verdicts near the 2-standard-error line at 30 s move with load.

**Moves per restart.** `history_length` only means something against the moves one `_anneal` run makes:
0.75 × the budget / 4 restarts, the rest going to the polish phase. That is 750 per restart on small/4000
and about 2800 on 2026/15000. At L=1000 on small the late-acceptance history never wraps and the
step-counting bound is never refreshed, so the two rules are the same rule there (accept anything no worse
than the restart's starting cost), which is why their rows are identical.

Paired difference from the default in mean best points, as the rig reports it: mean over the seeds of
(cell − default on the same seed), the standard deviation of those differences (divide by √8 for a
standard error), and seeds where the cell scored higher. Every run was feasible.

| Cell | small, 4000 it | 2026, 15000 it | 2026, 60000 it | 2026, 30 s |
|---|---|---|---|---|
| step counting, L=10 | -0.13 (sd 0.60; 2/8) | -1.13 (sd 0.55; 0/8) | -0.36 (sd 0.53; 3/8) | -0.08 (sd 0.41; 3/8) |
| late acceptance, L=10 | -0.54 (sd 0.94; 2/8) | -2.29 (sd 0.54; 0/8) | -1.37 (sd 0.49; 0/8) | -0.86 (sd 0.42; 0/8) |
| step counting, L=50 | -1.24 (sd 1.03; 1/8) | -2.96 (sd 0.59; 0/8) | -1.58 (sd 0.60; 0/8) | -1.28 (sd 0.33; 0/8) |
| late acceptance, L=50 | -1.32 (sd 1.07; 1/8) | -3.88 (sd 0.56; 0/8) | -2.75 (sd 0.61; 0/8) | -2.26 (sd 0.37; 0/8) |
| either, L=200 or 1000 | -1.2 to -1.5 (1/8) | -4.2 to -4.3 (0/8) | -3.8 to -5.5 (0/8) | not run |

## Result: no rule beats the default

- **Late acceptance and step counting are worse than the default or at best tied with it, at every
  history length and budget; none is better.** The longer the history the worse. The nearest cell is step
  counting at L=10: on the rig's unpaired rule (more than 2 standard errors of the difference) it is "within
  noise" on small/4000, at 60000 iterations and at 30 s, and "worse" at 2026/15000; its paired mean is
  negative in all four rows and it is ahead on at most 3 of 8 seeds. Late acceptance at L=10 is within noise on
  small/4000 only. The long histories start with the greedy
  schedule's cost as their threshold and so accept a lot of worsening early; the default's temperatures
  were calibrated low because this landscape rewards hill climbing with the odd escape, and a rule with
  no temperature has no way to turn that down. The gap is smaller at 60000 iterations than at 15000 for
  the short histories but not for the long ones, so a much larger budget could change the picture.
- **Against the earlier measurement.** The first tables were taken at da960b2, then again after merging
  the rig of #150, the joint start of #140 and the road travel times of #136; this write-up holds the last.
  The conclusion did not change (nothing beats the default), but one cell did move: step counting at L=10
  was "worse" at 60000 iterations and 30 s on the earlier final-defaults run and is "within noise" here, so
  it is the one cell whose verdict depends on the data, with 8 seeds. The 30 s rows are load-sensitive; the
  iteration rows are the ones that reproduce.
- **Reheating** (annealing that jumps back to a share of the start temperature after a stretch without a
  new best) did nothing useful. Six cells (`reheat_idle_share` 0.1, 0.2, 0.4 × `reheat_temperature_share`
  0.25, 0.5) at three budgets, 18 in all: 12 reproduce the default's best points to the second decimal and
  the other 6 are 0.01 to 0.11 lower, all inside the noise. Measured at d8d489c on the defaults of then (not re-run on the final ones), with the table in
  [`grids/acceptance-reheat-summary.md`](grids/acceptance-reheat-summary.md); not adopted, and removed
  from the code because it was the largest part of the new surface and showed no effect.

## Decision

Nothing is adopted; the default stays `annealing`. The seam stays because it is small (one module of
about 140 lines, two settings fields, no new dependency, a default path that is bit-identical) and
the infeasible-walk work (#127) needs the accept decision behind an interface. Late acceptance and step
counting stay as options so the numbers can be reproduced; they are measured and not recommended.

Not measured: history lengths between 1 and 10, budgets above 60000 iterations, the step-counting
variants that count only accepted or only improving moves, other worlds, reheating beyond the cells above.
