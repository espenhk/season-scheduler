# Test layout

`tests/` mirrors `terminliste/`'s package structure so a change to a given
source path maps to one or a few `tests/<area>/` folders — the point being
to always run what could plausibly break, not the whole suite on every edit
(issue espenhk/espenhk-hobby-projects#104). The full count varies by environment — `tests/solvers/`
collects extra cases when the optional `ortools` dependency is installed
(`poetry install --with football-scheduler-cpsat`) — so nothing here pins
an exact number.

```
tests/
├── conftest.py       # session-scoped world/season/travel fixtures — applies to every subfolder
├── factories.py       # small hand-built worlds for constraint unit tests
├── model/              # Venue/Team/Club/Competition/Season schema, calendar, travel model
├── rounds/              # round-robin pairing, cup/European resolution, kickoff assignment
├── scoring/              # the hard/soft constraint framework and its scoring math
├── solvers/               # the local-search and CP-SAT backends, and the contract both must satisfy
├── report/                 # the Jinja2 → HTML report renderer; test_report_page.py, test_report_a11y.py (axe-core + keyboard flows), test_report_links.py (hash state, export) and test_report_size.py (page bytes, gzip and node counts) drive it in Chromium via Playwright
├── refdata/                  # the optional reference-data and travel-time refresh/cache layer
├── scripts/                    # scripts/fetch_real_schedule.py's CSV conversion; the CI workflow ↔ path-table sync check
└── integration/                 # whole-pipeline tests: baselines, external schedules, generate+score
```

`tests/report/test_report_page.py`, `test_report_a11y.py`, `test_report_links.py` and `test_report_size.py` need a browser: `poetry run playwright install chromium`
once (CI does this for the `report` suite). It skips itself when Playwright or a Chromium is
unavailable; set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to point it at an existing binary.

Run one area in isolation, e.g. `poetry run python -m pytest tests/scoring/`.
Every folder passes standalone — none of them depend on another folder's
tests having run first.

## Which folders to run for a given change

| changed path | run |
|---|---|
| `terminliste/model/**`, `terminliste/__init__.py`, `terminliste/display.py`, `terminliste/rounds/__init__.py` | **all** |
| `terminliste/rounds/cup_schedule.py` | **all** |
| `terminliste/rounds/european_schedule.py` | **all** |
| `terminliste/rounds/round_robin.py`, `terminliste/rounds/kickoff.py`, `terminliste/rounds/known_outcomes.py` | `rounds`, `solvers`, `integration` |
| `terminliste/rounds/commitments.py`, `terminliste/rounds/outcome_tree.py` | `rounds`, `scoring`, `solvers`, `report`, `integration` |
| `terminliste/scoring/**`, `terminliste/contingency.py`, `terminliste/scenarios.py` | `scoring`, `solvers`, `report`, `integration` |
| `terminliste/solvers/**`, `terminliste/slot_planner.py`, `terminliste/frame.py`, `terminliste/replan.py` | `solvers`, `integration` |
| `terminliste/solvers/local_search.py`, `terminliste/solvers/domains.py` | `scoring`, `solvers`, `report`, `integration` — `tests/scoring/test_incremental.py` drives the real operators |
| `terminliste/report/**` | `report` |
| `terminliste/refdata/**` | `refdata`, `scripts` |
| `terminliste/external_schedule.py`, `terminliste/baseline.py` | `integration` |
| `scripts/**` | `scripts`, `integration` (`refresh_baselines.py --check` is asserted by `tests/integration/test_baselines.py`) |
| `scripts/bench_scoring.py` | `scoring`, `solvers`, `report`, `integration` (`tests/scoring/test_incremental.py` builds its schedule through it) |
| `scripts/bench_solvers.py` | `scripts`, `solvers`, `integration` (its smoke test is `tests/solvers/test_bench.py`) |
| `scripts/bench_partial_moves.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_partial_moves.py`) |
| `scripts/diagnose_swap_teams.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_partial_moves.py`) |
| `scripts/diagnose_infeasible_walk.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_infeasible_walk.py`) |
| `scripts/grid_search.py`, `docs/grids/**` | `scripts`, `solvers`, `integration` (`tests/solvers/test_grid_search.py` runs the script) |
| `cli.py` | `integration` — nothing under `tests/` imports `cli.py` directly; `tests/integration/test_replan.py` runs `generate` through it as a subprocess, but most commands have no coverage beyond that |
| `data/**` | **all** |
| `baselines/**` | `integration` |
| `tests/conftest.py`, `tests/factories.py`, `conftest.py` (repo root) | **all** |
| `tests/README.md`, `.github/workflows/fs-tests-*.yml` | `scripts`, `integration` (`tests/scripts/test_workflow_paths.py` checks the callers against this table and the source tree) |
| `pyproject.toml`, `poetry.lock` | **all** |
| `.github/workflows/football-scheduler-tests-reusable.yml` | **all** |

A changed `tests/<area>/**` file runs that area, plus whatever else its caller
workflow lists.

`model/schema.py`, `model/loader.py`, `data/**`, and `tests/conftest.py`/
`tests/factories.py` are genuinely global — nearly every module and every
test folder sits downstream of them, so changes there should just run
everything. `rounds/cup_schedule.py` and `rounds/european_schedule.py` are
near-global too: they're pulled in by scoring, solvers, and rendering, plus
`tests/model/test_loader.py`, so anything narrower than "run all" for those
would be dishonest about what they touch.

If `scoring/**` or `rounds/round_robin.py`/`kickoff.py` turn out too noisy
in practice (they're the two largest non-"all" buckets), two follow-ups are
cheap:
- drop `report` from the `scoring/**` row — `test_render.py` only imports
  `scoring.soft` to build violation objects for display, so the coupling is
  thin;
- split `tests/rounds/` into `rounds/` (round_robin + kickoff) and
  `rounds/competitions/` (cup + european), since the latter two are in the
  "run all" tier anyway.

## CI

Each row of the table above has a caller workflow, `.github/workflows/fs-tests-<area>.yml`
(`all`, `rounds`, `scoring`, `solvers`, `report`, `refdata`, `integration`), that runs the
listed folders through `football-scheduler-tests-reusable.yml` when a PR touches the
matching paths. Keep the `paths:` in those files in sync with the table —
`tests/scripts/test_workflow_paths.py` fails when a source or test file matches no caller, or
when the table and the callers list different paths. `fs-tests-all.yml` also runs the whole
suite, with OR-Tools, on every push to `main`. Callers whose
suites include `solvers` or `integration` pass `with-cpsat: true`, which installs OR-Tools
so the CP-SAT tests run; the others skip that install. They are
deliberately not required status checks: a path-filtered workflow that doesn't match
reports nothing, which would block unrelated PRs.

## A note on `import factories`

Every test file that needs a small hand-built world does `import factories
as f` — a bare, non-package import. This still resolves correctly from a
subfolder without needing `tests/__init__.py` or a `from tests.factories
import ...` rewrite: pytest inserts the "basedir" of every `conftest.py` it
loads onto `sys.path`, and `tests/conftest.py`'s basedir is `tests/`
itself — so `tests/` ends up on `sys.path` regardless of which subfolder a
test file lives in.
