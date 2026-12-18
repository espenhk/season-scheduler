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
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --spec docs/grids/local-tail.yml --spec docs/grids/local-draw.yml --out schedules/grid --summary-out docs/grids/local-summary.md
python scripts/grid_search.py --spec docs/grids/local-partial-moves.yml --jobs 2 --out schedules/grid-arms
```

- **Grid.** A spec file (`docs/grids/*.yml`: `title`, `solver`, `worlds`, `seeds`, `iterations` or
  `time_budget`, `params`, `cells`, `baseline`, `random`, and `runs`, a list of blocks that each override `worlds`, `seeds`
  and the budget, so one spec can cover several worlds; `--world`, `--seeds`, `--iterations` or
  `--time-budget` on the command line replace those blocks) and/or repeated `--param name=v1,v2` flags;
  flags win. `--spec` may repeat; the summary then has a heading per spec. Parameters are field names
  of `LocalSearchSettings` or `CpSatSettings`; a list value is written `[a,b,...]`. Every value is
  converted to its field's type (`1e-2`, `1` and `1.0` all work for a float field), and unknown names,
  non-integral counts, non-positive temperatures, shares above 1 and operator weights that do not sum
  to 1 fail before anything runs. A settings field that holds text takes the value as text, and one that holds a flag takes `true` or `false` only (`1` is an error).
  The default settings are always run as the reference.
- **Named cells and a baseline.** `cells:` maps a name to a set of overrides (`off: {random_draw_share: 0}`);
  those cells run in addition to the `params` product and are shown under their name. `baseline:` (a
  name from `cells`, or a dict of overrides) makes that cell the one the others are compared with instead of
  the defaults; the defaults still run and are marked. `docs/grids/local-partial-moves.yml` is the example: four
  arms, the partial moves and the random draw each off or on, against the `off` arm. With `--random`, named
  and baseline cells are always kept.
- **Budget.** `--iterations N` (machine-independent: local search moves, or CP-SAT's deterministic single-worker budget, at least 400) or `--time-budget S`.
- **Parallelism.** `--jobs` worker processes (default: cpu count, the interpreter's default start
  method), one cell each; each builds the world's request itself on first use. Each cell's
  solver is held to one worker (`workers=1`, a real field of both settings objects) so cells do not
  fight over cores. If a grid sweeps `workers` itself, its values are used as given; a cell with
  `workers=1` is the same cell as the default one. Such cells run more processes than `--jobs`
  suggests, so with `--jobs` above 1 the rig prints a note that they compete for cores (wall times,
  and time-budget scores, are then not comparable); use `--jobs 1` for them. In `--iterations` mode the numbers do not depend
  on `--jobs`. `--time-budget` cells are paced by the clock, so run them with `--jobs 1` or a few; their verdicts near the
  2-standard-error line move with machine load, and only iteration-budget rows reproduce digit for digit.
- **Resume.** Each finished run is appended to `<out>/cells.csv`, keyed by (world, solver, resolved
  settings, seed, budget). The `settings` column holds every settings field a cell ran with (except
  a worker count of 1), not just the overrides, so a changed default never reuses old rows and
  `1` and `1.0` are one cell. The table shows the differences from the current defaults. A rerun
  skips keys that already have an `ok` row; failed or unavailable cells run again, and the summary
  uses each key's latest row. An interrupted last row is cut off the file (and counted on stderr)
  before the run continues. A file with the old `hashseed` column, or without the `revision` column,
  still loads: `hashseed` is ignored and the file is rewritten with the current columns. A row is
  reused only when its fully resolved settings match a current cell, so rows made before a settings
  field existed never match and stay in the file unused.
- **Code revision.** Each row records the git commit of the working tree it was made at
  (`revision`; `+dirty` when `terminliste/` or `data/` had uncommitted changes, so the same label can then
  hide different code; empty outside a git checkout). The settings key cannot see a change to the
  solver that leaves the settings alone, so when a resume would reuse rows from another revision
  (rows from older files count as "unknown") the rig prints a warning naming the revisions and the number
  of rows, and reuses them anyway. After a solver change, measure into a new `--out` folder.
- **`--random N`** runs N cells sampled from the grid (`--sample-seed`, default 0) plus the defaults.
- **Failures.** A backend that cannot be built (OR-Tools missing for `cpsat`) is recorded as
  `unavailable`, as in `bench_solvers.py`, and the table lists the message under the cell.

## Reading the table

Cells are ranked by mean best points across seeds. Per cell it shows how many runs were
feasible, the standard deviation and min–max across seeds, the difference to the default
(or the spec's baseline) with its standard error, the paired difference, and the mean wall time.
The paired difference is the mean over seeds of (cell − reference on the same seed), with the
standard deviation of those differences and the number of seeds where the cell scored higher;
it is shown beside the verdict but does not feed it. The standard error of the difference is
sqrt(se_cell² + se_default²), with se = sd/√seeds. A cell is called **better** (or **worse**)
only when its mean differs from the default's by more than 2 standard errors of the
difference, and never better if it is less often feasible than the default; otherwise
**within noise**. With fewer than two seeds there is no spread and the verdict is
"too few seeds". Three to five seeds give a rough standard deviation, so treat "better"
as a lead to confirm with more seeds, not as proof.

## Repeatability

`--iterations` numbers are the same whatever the `--jobs` value, the process start method
(`fork`, `spawn`, `forkserver`) and the `PYTHONHASHSEED` of the invocation, so separate invocations
and machines can be compared and the committed summary regenerates with the plain command below
(wall time is the only column that varies). That holds for the solver as it stands: a change to
the local search moves every fixed-seed number, so regenerate the summary after one. The
`settings` column holds every setting a cell ran with. `tests/solvers/test_grid_search.py` checks
`--jobs 1` against `--jobs 2` and a spawned worker against an in-process run, and
`tests/solvers/test_hash_order.py` checks the hash seed.
Checked by running (2026, seeds 3 and 4, 40000 iterations, defaults and `random_draw_share=0.2`): the same
four records, to the last digit of every score column, under `PYTHONHASHSEED` 0, 1 and unset (twice), at
`--jobs 1` and 2, with `fork`; and under `spawn` (`--jobs` 1 and 2) and `forkserver` (`--jobs 2`).

## Measurement: local search, after #148

Three grids (`docs/grids/local-schedule.yml`, `local-tail.yml`, `local-draw.yml`; nine, twelve and eight cells,
the defaults among them), `local`, `--iterations` mode, seeds 1–5 on the small world at 4000 iterations and
seeds 1–3 on the 2026 season at 20000 iterations: 208 runs, `--jobs 2` on a shared 4-core machine (wall seconds
are noisy for that reason; cells that ran alongside other jobs were slower). The defaults are
whatever `LocalSearchSettings()` gives at the commit the summary was made at (see the `revision` column in
`cells.csv`): `restarts=4`, `start_temperature=0.5`, `end_temperature=0.05`, `random_draw_share=0.5` and
six `operator_base_weights` with the team swap at 0 since #148 (`0.48, 0.17, 0.13, 0, 0.13, 0.09`). The specs do not
spell the default weights out.

**These numbers are not comparable with the ones this document held before.** Fixed-seed results moved when local
search stopped depending on string hash order, again with the partial moves and random draw, and again with the team
swap fix (#148), after which the default weights changed; the earlier tables ranked against older defaults and were
replaced, not updated. The weight cells are: the pre-#148 mix (`0.44, 0.16, 0.12, 0.08, 0.12, 0.08`, the team swap at 0.08, which now
proposes moves), the four-operator mix of before #99 with the swap at 0 (`0.61, 0.22, 0.17, 0, 0, 0`), and a mix that
gives the two partial moves nearly twice their default share with the swap at 0 (`0.38, 0.13, 0.10, 0, 0.22, 0.17`, "partial+").
`local-tail.yml` crosses these with the end temperature, and its two named cells give the default weights at each end
temperature; `local-draw.yml` crosses `random_draw_share` with partial+, and its named cells cross it with the default weights.

One command regenerates [the full tables](grids/local-summary.md); every column but wall time repeats exactly:

```
python scripts/grid_search.py --spec docs/grids/local-schedule.yml --spec docs/grids/local-tail.yml --spec docs/grids/local-draw.yml --jobs 2 --out schedules/grid-local --summary-out docs/grids/local-summary.md
```

Mean best points, defaults against the best and worst cell of each table (all runs feasible; "pre-#148" is
`0.44, 0.16, 0.12, 0.08, 0.12, 0.08`, "partial+" the mix above):

| Grid | World | Defaults | Best cell | Worst cell |
|---|---|---|---|---|
| Restarts x start temperature | small | 86.26 | 86.37 (`start_temperature=0.25`, within noise) | 85.95 (`restarts=2`, within noise) |
| Restarts x start temperature | 2026 | 87.16 | 87.32 (`restarts=2 start_temperature=0.25`, within noise) | 86.91 (`restarts=2 start_temperature=1.0`, within noise) |
| End temperature x operator weights | small | 86.26 | 87.34 (pre-#148, `end_temperature=0.02`, +1.07 ± 0.65, within noise) | 85.70 (partial+, within noise) |
| End temperature x operator weights | 2026 | 87.16 | 87.40 (partial+, `end_temperature=0.1`, within noise) | 86.61 (pre-#148, `end_temperature=0.1`, -0.55 ± 0.54, within noise) |
| Random draw share x partial-move weights | small | 86.26 | 86.79 (default weights, `random_draw_share=0.25`, within noise) | 85.70 (partial+, within noise) |
| Random draw share x partial-move weights | 2026 | 87.16 | 87.80 (default weights, `random_draw_share=0`, +0.64 ± 0.43, within noise) | 87.07 (default weights, `random_draw_share=1`, within noise) |

### What it shows

No cell beat the defaults, and none was worse, on either world: every verdict is "within noise", and every run
was feasible. The grids are small (nine to twelve cells, three to five seeds), and a difference has to reach about two
standard errors, which is roughly a point on the season, to count, so this says the defaults are not
obviously wrong, not that they are optimal. The paired column is for information and does not feed the verdict.

Leads, not results: the cells with the live team swap at 0.08 (pre-#148) were ahead of the defaults on 4 of 5 seeds on the small
world (+1.00, 3 of 3 `end_temperature` values) and ahead on 0 of 3 seeds on the season (-0.47 at the default end temperature, paired sd 0.16), the
direction the #151 grid found at its budgets (`grids/local-swap-teams-summary.md`: the swap helps at the shortest
budget and costs at longer ones). `random_draw_share=0` with the default weights was +0.64 on the season at 20000 iterations and
+0.02 on the small world; `solver-benchmark.md`'s partial-moves arms see `both` and `moves` about level, so that is not a case
against the draw. Restart count and temperatures moved nothing the seeds could resolve.

Untested: `polish_fraction`, `polish_end_temperature`, other budgets (the table above is 4000 and 20000
iterations; the benchmark doc's partial-move rows go to 60000), and the time-budget mode. No defaults are
changed.
