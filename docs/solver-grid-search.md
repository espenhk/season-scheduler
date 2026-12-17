# Grid search over solver settings

`scripts/grid_search.py` (#125) runs the benchmark harness (`terminliste/solvers/bench.py`, #97)
over a grid of solver settings and ranks the cells against the defaults. The
logic is in `terminliste/solvers/grid.py`; every run is a `bench.run_cell` call,
so the measurement is the one `bench_solvers.py` makes.

## Running it

```
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --world small --seeds 1,2,3,4,5 --iterations 4000 --out schedules/grid
python scripts/grid_search.py --world 2026 --iterations 20000 --param restarts=2,4,8 --param start_temperature=0.25,0.5,1
python scripts/grid_search.py --param 'operator_base_weights=[0.55,0.2,0.15,0.1],[0.4,0.3,0.2,0.1]' --random 3
```

- **Grid.** A spec file (`docs/grids/*.yml`: `solver`, `worlds`, `seeds`, `iterations` or
  `time_budget`, `params`, `random`) and/or repeated `--param name=v1,v2` flags; flags win.
  Parameters are field names of `LocalSearchSettings` or `CpSatSettings`; a list value
  is written `[a,b,...]`. Unknown names and invalid values (such as operator weights
  that do not sum to 1) fail before anything runs. The default settings are always run
  as the reference, and a value equal to the default merges into that cell.
- **Budget.** `--iterations N` (local search only; machine-independent) or `--time-budget S`.
- **Parallelism.** `--jobs` forked worker processes (default: cpu count), one cell each, and each
  cell's solver is held to one worker (`workers=1` where the settings object has that field, as
  CP-SAT's does) so cells do not fight over cores. In `--iterations` mode the numbers do not
  depend on `--jobs`. `--time-budget` cells are paced by the clock, so run them with `--jobs 1`
  or a few. Where `fork` is unavailable the rig runs in one process and says so.
- **Resume.** Each finished run is appended to `<out>/cells.csv`, keyed by (world, solver, settings,
  seed, budget). A rerun skips keys that already have an `ok` row; failed or unavailable cells run
  again, and the summary uses each key's latest row. `<out>/summary.md` is rewritten every time.
- **`--random N`** runs N cells sampled from the grid (`--sample-seed`, default 0) plus the defaults.

## Reading the table

Cells are ranked by mean best points across seeds. Per cell it shows how many runs were
feasible, the standard deviation and min–max across seeds, the difference to the default
with its standard error, and the mean wall time. The standard error of the difference is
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
the `hashseed` column (empty when unset), and the `settings` column holds each cell's overrides.
Until #143 is fixed, the commands below set `PYTHONHASHSEED=0`.

## Measurement: local search, 2026-12-17

Two grids of nine cells (the defaults among them), `local`, `--iterations` mode, seeds 1–5 on the
small world at 4000 iterations and seeds 1–3 on the 2026 season at 20000 iterations, run with
`--jobs 2` on a shared 4-core machine (wall seconds are noisy for that reason). Defaults at the
time: `restarts=4`, `start_temperature=0.5`, `end_temperature=0.05`,
`operator_base_weights=(0.55, 0.20, 0.15, 0.10)`.

```
export PYTHONHASHSEED=0
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --world small --seeds 1,2,3,4,5 --iterations 4000 --jobs 2 --out schedules/grid-schedule-small
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --world 2026 --seeds 1,2,3 --iterations 20000 --jobs 2 --out schedules/grid-schedule-2026
python scripts/grid_search.py --spec docs/grids/local-tail.yml --world small --seeds 1,2,3,4,5 --iterations 4000 --jobs 2 --out schedules/grid-tail-small
python scripts/grid_search.py --spec docs/grids/local-tail.yml --world 2026 --seeds 1,2,3 --iterations 20000 --jobs 2 --out schedules/grid-tail-2026
```

Everything but the wall-time column reproduces from those commands. The tables follow.

### Restarts x start temperature (`docs/grids/local-schedule.yml`)

### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | start_temperature=0.25 | 5/5 | 5/5 | 86.66 | 0.41 | 86.3–87.2 | +0.19 ± 0.24 | within noise | 1.7 |
| 2 | defaults **(default)** | 5/5 | 5/5 | 86.48 | 0.34 | 86.1–86.8 | – | – | 1.7 |
| 3 | restarts=8 | 5/5 | 5/5 | 86.45 | 0.42 | 86.0–87.1 | -0.03 ± 0.24 | within noise | 2.4 |
| 4 | restarts=2 start_temperature=1.0 | 5/5 | 5/5 | 86.42 | 1.39 | 84.0–87.4 | -0.06 ± 0.64 | within noise | 1.8 |
| 5 | restarts=8 start_temperature=0.25 | 5/5 | 5/5 | 86.41 | 0.49 | 85.9–87.2 | -0.06 ± 0.27 | within noise | 1.9 |
| 6 | start_temperature=1.0 | 5/5 | 5/5 | 86.40 | 0.73 | 85.4–87.1 | -0.08 ± 0.36 | within noise | 1.0 |
| 7 | restarts=8 start_temperature=1.0 | 5/5 | 5/5 | 86.23 | 0.54 | 85.7–87.1 | -0.25 ± 0.29 | within noise | 2.4 |
| 8 | restarts=2 start_temperature=0.25 | 5/5 | 5/5 | 86.18 | 1.36 | 83.8–87.2 | -0.29 ± 0.63 | within noise | 1.5 |
| 9 | restarts=2 | 5/5 | 5/5 | 86.11 | 1.19 | 84.1–87.2 | -0.37 ± 0.55 | within noise | 1.6 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 3/3 | 3/3 | 87.28 | 0.10 | 87.2–87.4 | – | – | 24.1 |
| 2 | restarts=2 start_temperature=0.25 | 3/3 | 3/3 | 87.22 | 0.68 | 86.5–87.8 | -0.07 ± 0.40 | within noise | 24.5 |
| 3 | start_temperature=0.25 | 3/3 | 3/3 | 87.17 | 0.33 | 86.8–87.4 | -0.11 ± 0.20 | within noise | 24.8 |
| 4 | restarts=8 start_temperature=1.0 | 3/3 | 3/3 | 87.16 | 0.35 | 86.9–87.5 | -0.12 ± 0.21 | within noise | 16.5 |
| 5 | start_temperature=1.0 | 3/3 | 3/3 | 87.11 | 0.36 | 86.7–87.4 | -0.18 ± 0.21 | within noise | 15.1 |
| 6 | restarts=2 | 3/3 | 3/3 | 86.99 | 0.33 | 86.6–87.2 | -0.29 ± 0.20 | within noise | 28.6 |
| 7 | restarts=8 | 3/3 | 3/3 | 86.93 | 0.53 | 86.4–87.5 | -0.35 ± 0.31 | within noise | 14.4 |
| 8 | restarts=8 start_temperature=0.25 | 3/3 | 3/3 | 86.76 | 0.32 | 86.4–87.0 | -0.52 ± 0.19 | worse | 21.3 |
| 9 | restarts=2 start_temperature=1.0 | 3/3 | 3/3 | 86.38 | 0.45 | 86.0–86.8 | -0.90 ± 0.26 | worse | 29.4 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

### End temperature x operator base weights (`docs/grids/local-tail.yml`)

### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.02 | 5/5 | 5/5 | 86.55 | 0.46 | 86.0–87.2 | +0.08 ± 0.25 | within noise | 1.6 |
| 2 | defaults **(default)** | 5/5 | 5/5 | 86.48 | 0.34 | 86.1–86.8 | – | – | 1.6 |
| 3 | operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.47 | 0.37 | 86.0–86.9 | -0.01 ± 0.22 | within noise | 1.8 |
| 4 | end_temperature=0.02 operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.47 | 0.23 | 86.3–86.8 | -0.01 ± 0.18 | within noise | 1.7 |
| 5 | end_temperature=0.1 operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.41 | 0.31 | 86.1–86.9 | -0.06 ± 0.21 | within noise | 2.1 |
| 6 | end_temperature=0.1 operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.88 | 85.0–87.1 | -0.11 ± 0.42 | within noise | 2.4 |
| 7 | end_temperature=0.02 operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.87 | 85.0–87.1 | -0.12 ± 0.42 | within noise | 1.8 |
| 8 | operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.87 | 85.0–87.1 | -0.12 ± 0.42 | within noise | 2.2 |
| 9 | end_temperature=0.1 | 5/5 | 5/5 | 86.22 | 0.44 | 85.7–86.8 | -0.25 ± 0.25 | within noise | 2.6 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.02 | 3/3 | 3/3 | 87.32 | 0.15 | 87.2–87.5 | +0.04 ± 0.11 | within noise | 15.5 |
| 2 | defaults **(default)** | 3/3 | 3/3 | 87.28 | 0.10 | 87.2–87.4 | – | – | 22.2 |
| 3 | operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.25 | 0.35 | 86.9–87.5 | -0.03 ± 0.21 | within noise | 22.4 |
| 4 | end_temperature=0.1 operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.20 | 0.43 | 86.7–87.5 | -0.08 ± 0.25 | within noise | 20.9 |
| 5 | end_temperature=0.1 | 3/3 | 3/3 | 87.20 | 0.14 | 87.1–87.4 | -0.08 ± 0.10 | within noise | 19.8 |
| 6 | end_temperature=0.02 operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.19 | 0.30 | 87.0–87.5 | -0.09 ± 0.19 | within noise | 17.3 |
| 7 | operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 87.03 | 0.87 | 86.2–87.9 | -0.26 ± 0.51 | within noise | 13.7 |
| 8 | end_temperature=0.1 operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 87.01 | 0.92 | 86.1–87.9 | -0.28 ± 0.53 | within noise | 14.8 |
| 9 | end_temperature=0.02 operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 86.98 | 0.93 | 86.1–87.9 | -0.30 ± 0.54 | within noise | 19.3 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

### Conclusion

**No default changes.** No cell beat the defaults on either world. On the small world every cell is
within one standard error or two of the default (mean best points 86.1–86.7 against 86.5). On the
2026 season two cells came out worse than the default (`restarts=8 start_temperature=0.25` and
`restarts=2 start_temperature=1.0`) and the rest are within noise, the best of them at +0.04 points.
Feasibility was 100% in every cell. The grid is small (nine values per axis pair, three to five
seeds) and the differences it could resolve are roughly half a point to a point on the season, so it shows that
these defaults are not obviously wrong, not that they are optimal. The polish phase (a quarter of the
budget, cooling from `end_temperature`) appears to dominate the final score, which fits end
temperature and the operator weights moving it so little. Untested: `polish_fraction`,
`polish_end_temperature`, other budgets, and the time-budget mode.
