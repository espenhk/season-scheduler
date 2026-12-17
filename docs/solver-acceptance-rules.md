# Acceptance rules for the local search (#126)

`_anneal` takes its accept/reject decision from an `AcceptanceRule`
(`terminliste/solvers/acceptance.py`), chosen by `LocalSearchSettings.acceptance`:

| Setting | Meaning |
|---|---|
| `acceptance="annealing"` (default) | Metropolis at the geometric temperature schedule, as before |
| `acceptance="late_acceptance"` | accept a move no worse than the current cost or the cost `history_length` moves ago (Burke and Bykov) |
| `acceptance="step_counting"` | accept a move no worse than the current cost or a bound reset to the current cost every `history_length` moves (Bykov and Petrovic) |
| `reheat=true` (annealing only) | after `reheat_idle_share` of the planned moves without a new best, jump back to `reheat_temperature_share` of the start temperature and cool to the end temperature by the run's end; off in the polish phase |

The default run is unchanged: a test pins the schedules, move counts and scores two seeds give
against a digest taken on the commit before the seam. A rule's state lives in the rule object that each restart
(and each polish run) builds for itself, so `--iterations` runs stay identical at any worker count and hash seed.

## Measurement

`acceptance-history.yml`, `acceptance-reheat.yml` and `acceptance-seconds.yml` under `grids/`, run
through the grid rig; the full tables, with the paired per-seed differences against the default, are in
[`grids/acceptance-summary.md`](grids/acceptance-summary.md). Eight seeds per cell, 4 restarts, one worker
per cell, the first two specs with `--jobs 2` and `PYTHONHASHSEED=0`:

```
PYTHONHASHSEED=0 python scripts/grid_search.py --spec docs/grids/acceptance-history.yml --spec docs/grids/acceptance-reheat.yml --jobs 2 --out schedules/grid-acceptance --summary-out schedules/acceptance-iterations.md
PYTHONHASHSEED=0 python scripts/grid_search.py --spec docs/grids/acceptance-seconds.yml --jobs 1 --out schedules/grid-acceptance-s --summary-out schedules/acceptance-seconds.md
```

(The committed summary is the two outputs joined.) The machine had four cores shared with other
jobs: the iteration-budget scores do not depend on that, the 30 s rows and every "Wall s" column do.

Paired difference from the default in mean best points (± standard error over the seeds; every
run was feasible; "ahead" is seeds where the cell beat the default):

| Cell | small, 4000 it | 2026, 15000 it | 2026, 60000 it | 2026, 30 s |
|---|---|---|---|---|
| step counting, L=10 | -0.38 ± 0.11 (1/8) | -1.26 ± 0.19 (0/8) | -0.51 ± 0.28 (2/8) | -0.39 ± 0.26 (3/8) |
| late acceptance, L=10 | -0.92 ± 0.15 (0/8) | -2.40 ± 0.22 (0/8) | -1.40 ± 0.16 (0/8) | -1.00 ± 0.17 (0/8) |
| step counting, L=50 | -1.32 ± 0.24 | -3.26 ± 0.25 | -1.80 ± 0.20 | -1.31 ± 0.26 |
| late acceptance, L=50 | -1.58 ± 0.30 | -3.98 ± 0.22 | -2.89 ± 0.15 | -2.33 ± 0.17 |
| either, L=200 or 1000 | -1.6 | -4.2 to -4.5 | -3.7 to -5.4 | not run |
| reheat (six cells) | -0.07 to 0.00 | 0.00 | -0.11 to 0.00 | not run |

## Result: no rule beats the default

- **Late acceptance and step counting are worse at every history length and budget**, and the
  longer the history the worse: both fall towards plain hill climbing as `history_length` shrinks
  (late acceptance with L=1 scored the same as annealing at a fixed temperature of 0.001 on four small-world
  seeds, 85.97 against 86.11), and the best of them, step counting at L=10, is still behind the default
  on all four budgets, within noise only at 30 s. The long histories start with the
  greedy schedule's cost as their threshold and so accept a lot of worsening early; the default's
  temperatures were calibrated low because this landscape rewards hill climbing with the odd escape,
  and a rule with no temperature has no way to turn that down. The gap is smaller at 60000 iterations
  than at 15000 for the short histories (L=10, L=50) but not for the long ones, so a much larger
  budget could change the picture; this was not measured.
- **Reheating did nothing useful.** Of the 18 cells, 12 reproduce the default's best points to the
  second decimal; the rest are 0.01 to 0.11 lower, all inside the noise, and none is higher. The
  reheats do fire (six in one run of 2026 seed 1 at `reheat_idle_share=0.1`), but the best state of
  most restarts was found before the first one and the hotter stretch never beat it.

## Decision

Nothing is adopted; the default stays `annealing` without reheat. The seam is kept because it is
small (one module of about 150 lines, no new dependency, a default path that is bit-identical) and
the infeasible-walk work (#127) needs the accept decision behind an interface. The three
non-default behaviours stay as options so the numbers can be reproduced, and are
documented here as measured and not recommended.

Not measured: step counting and late acceptance at lengths between 1 and 10 or at budgets above 60000
iterations, reheating at other temperatures or during the polish phase, other worlds.
