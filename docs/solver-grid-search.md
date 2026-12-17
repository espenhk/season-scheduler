# Grid search over solver settings

`scripts/grid_search.py` (#125) runs the benchmark harness (`terminliste/solvers/bench.py`, #97)
over a grid of solver settings and ranks the cells against the defaults. The
logic is in `terminliste/solvers/grid.py`; every run is a `bench.run_cell` call,
so the measurement is the one `bench_solvers.py` makes.

## Running it

```
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --world small --seeds 1,2,3,4,5 --iterations 4000 --out schedules/grid
python scripts/grid_search.py --world 2026 --iterations 20000 --param restarts=2,4,8 --param start_temperature=0.25,0.5,1
python scripts/grid_search.py --param 'operator_base_weights=[0.55,0.2,0.15,0.1,0,0],[0.4,0.3,0.2,0.1,0,0]' --random 3
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --spec docs/grids/local-tail.yml --out schedules/grid --summary-out docs/grids/local-summary.md
```

- **Grid.** A spec file (`docs/grids/*.yml`: `title`, `solver`, `worlds`, `seeds`, `iterations` or
  `time_budget`, `params`, `random`, and `runs`, a list of blocks that each override `worlds`, `seeds`
  and the budget, so one spec can cover several worlds; `--world`, `--seeds`, `--iterations` or
  `--time-budget` on the command line replace those blocks) and/or repeated `--param name=v1,v2` flags;
  flags win. `--spec` may repeat; the summary then has a heading per spec. Parameters are field names
  of `LocalSearchSettings` or `CpSatSettings`; a list value is written `[a,b,...]`. Every value is
  converted to its field's type (`1e-2`, `1` and `1.0` all work for a float field), and unknown names,
  non-integral counts, non-positive temperatures, shares above 1 and operator weights that do not sum
  to 1 fail before anything runs. The default settings are always run as the reference.
- **Budget.** `--iterations N` (machine-independent: local search moves, or CP-SAT's deterministic single-worker budget, at least 400) or `--time-budget S`.
- **Parallelism.** `--jobs` forked worker processes (default: cpu count), one cell each. Each cell's
  solver is held to one worker (`workers=1`, a real field of both settings objects) so cells do not
  fight over cores. If a grid sweeps `workers` itself, its values are used as given; a cell with
  `workers=1` is the same cell as the default one. Such cells run more processes than `--jobs`
  suggests, so with `--jobs` above 1 the rig prints a note that they compete for cores (wall times,
  and time-budget scores, are then not comparable); use `--jobs 1` for them. In `--iterations` mode the numbers do not depend
  on `--jobs`. `--time-budget` cells are paced by the clock, so run them with `--jobs 1` or a few.
  Where `fork` is unavailable the rig runs in one process and says so.
- **Resume.** Each finished run is appended to `<out>/cells.csv`, keyed by (world, solver, resolved
  settings, seed, budget). The `settings` column holds every settings field a cell ran with (except
  a worker count of 1), not just the overrides, so a changed default never reuses old rows and
  `1` and `1.0` are one cell. The table shows the differences from the current defaults. A rerun
  skips keys that already have an `ok` row; failed or unavailable cells run again, and the summary
  uses each key's latest row. A file whose rows carry another `PYTHONHASHSEED` than the current one
  is refused with a message. With the variable unset, every invocation gets a different random hash
  order, so resuming then prints a warning that the table mixes hash orders and cannot be reproduced
  until #143 is fixed (it does not refuse). An interrupted last row is cut off the file (and counted on stderr)
  before the run continues.
- **`--random N`** runs N cells sampled from the grid (`--sample-seed`, default 0) plus the defaults.
- **Failures.** A backend that cannot be built (OR-Tools missing for `cpsat`) is recorded as
  `unavailable`, as in `bench_solvers.py`, and the table lists the message under the cell.

## Reading the table

Cells are ranked by mean best points across seeds. Per cell it shows how many runs were
feasible, the standard deviation and min–max across seeds, the difference to the default
with its standard error, the paired difference (each seed against the default's run of the same
seed: mean, standard error, seeds ahead), and the mean wall time. The paired columns are the
more sensitive ones; the verdict still uses the unpaired rule below. The standard error of the difference is
sqrt(se_cell² + se_default²), with se = sd/√seeds. A cell is called **better** (or **worse**)
only when its mean differs from the default's by more than 2 standard errors of the
difference, and never better if it is less often feasible than the default; otherwise
**within noise**. With fewer than two seeds there is no spread and the verdict is
"too few seeds". Three to five seeds give a rough standard deviation, so treat "better"
as a lead to confirm with more seeds, not as proof.

## Repeatability

Local search depends on string hash order (#143), so `--iterations` numbers repeat only within
one `PYTHONHASHSEED`. Forked workers share the parent's, which is why `--jobs 1` and `--jobs 2`
agree; separate invocations agree only with the same `PYTHONHASHSEED`. The CSV records it in
the `hashseed` column (empty when unset), and the `settings` column holds every setting a cell ran with.
Until #143 is fixed, the commands below set `PYTHONHASHSEED=0`.

## Measurement: local search, 2026-12-17

Two grids of nine cells each (the defaults among them), `local`, `--iterations` mode, seeds 1–5 on the
small world at 4000 iterations and seeds 1–3 on the 2026 season at 20000 iterations, run with
`--jobs 2` on a shared 4-core machine (wall seconds are noisy for that reason and the defaults row,
which runs first, was slowest). Defaults at the time: `restarts=4`, `start_temperature=0.5`,
`end_temperature=0.05`, `operator_base_weights=(0.55, 0.20, 0.15, 0.10)`.

These measurements were also taken while `swap_teams` proposed nothing (#148), so every cell with a
non-zero swap weight ran with the swap idle; rerunning the commands now gives different numbers for those
cells.

This measurement predates the six-operator defaults of #99: the default weights are now six
entries (`0.48, 0.17, 0.13, 0, 0.13, 0.09` since #148, `0.44, 0.16, 0.12, 0.08, 0.12, 0.08` before) and `random_draw_share` is 0.5, so the tables
below, and `grids/local-summary.md`, rank cells against the old four-operator defaults and are
not regenerated yet (#149). The weight cells in `grids/local-tail.yml` carry `0, 0` for the two
partial moves, which keeps them identical to the four-operator mixes measured here. Weights are
always six entries; the shift or the flip weight must be above 0.

One command regenerates [the full tables](grids/local-summary.md) (with `PYTHONHASHSEED=0`; every
column but wall time repeats exactly):

```
PYTHONHASHSEED=0 python scripts/grid_search.py --spec docs/grids/local-schedule.yml --spec docs/grids/local-tail.yml --jobs 2 --out schedules/grid-local --summary-out docs/grids/local-summary.md
```

Mean best points, defaults against the best and worst cell of each table (all runs feasible):

| Grid | World | Defaults | Best cell | Worst cell |
|---|---|---|---|---|
| Restarts x start temperature | small | 86.48 | 86.66 (`start_temperature=0.25`, within noise) | 86.11 (`restarts=2`, within noise) |
| Restarts x start temperature | 2026 | 87.28 | 87.22 (within noise) | 86.38 (`restarts=2 start_temperature=1.0`, worse) |
| End temperature x operator weights | small | 86.48 | 86.55 (`end_temperature=0.02`, within noise) | 86.22 (`end_temperature=0.1`, within noise) |
| End temperature x operator weights | 2026 | 87.28 | 87.32 (`end_temperature=0.02`, within noise) | 86.98 (within noise) |

### Conclusion

**No default changes.** No cell beat the defaults on either world. Two cells on the 2026 season
were worse (`restarts=8 start_temperature=0.25` and `restarts=2 start_temperature=1.0`); everything
else is within noise, the best of it at +0.19 points on the small world and +0.04 on the season.
Feasibility was 100% in every cell. The grids are small (nine cells, three to five seeds), and the
differences they can resolve are roughly half a point to a point on the season, so they show that
the defaults are not obviously wrong, not that they are optimal. The polish phase (a quarter of the
budget, cooling from `end_temperature`) appears to dominate the final score, which fits end
temperature and the operator weights moving it so little. Untested: `polish_fraction`,
`polish_end_temperature`, other budgets, and the time-budget mode.
