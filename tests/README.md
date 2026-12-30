# Test layout

`tests/` mirrors `terminliste/`'s package structure so a change to a given
source path maps to one or a few `tests/<area>/` folders — the point being
to always run what could plausibly break, not the whole suite on every edit
(issue espenhk/espenhk-hobby-projects#104). The full count varies by environment — `tests/solvers/`
collects extra cases when the optional `ortools` dependency is installed
(`poetry install --with cpsat`) — so nothing here pins
an exact number.

```
tests/
├── conftest.py       # session-scoped world/season/travel fixtures — applies to every subfolder
├── factories.py       # small hand-built worlds for constraint unit tests
├── model/              # Venue/Team/Club/Competition/Season schema, calendar, travel model
├── rounds/              # round-robin pairing, cup/European resolution, kickoff assignment
├── scoring/              # the hard/soft constraint framework and its scoring math
├── solvers/               # the local-search and CP-SAT backends, and the contract both must satisfy
├── report/                 # the Jinja2 → HTML report renderer; test_report_page.py, test_report_a11y.py (axe-core + keyboard flows), test_report_links.py (hash state, export) and test_report_size.py (page bytes, gzip and node counts) and test_report_polish.py (footer link colour, calendar figure and phone pill sizes, sticky-header clearance, head tags, print rules) and test_report_alternatives.py (moving a match between European legs) and test_report_simpler.py (the second UX review's requirements) and test_report_blocked.py (greyed days in the month calendar) and test_report_home_ties.py (the grounds home ties take, and the block before the league) and test_report_phone_width.py (no sideways scrolling on a phone, on both real seasons) and test_landing_page_browser.py (the landing page) drive it in Chromium via Playwright
├── refdata/                  # the optional reference-data and travel-time refresh/cache layer
├── scripts/                    # scripts/fetch_real_schedule.py's CSV conversion; the CI path-rules ↔ path-table sync check; the lint/format/mypy config checks
└── integration/                 # whole-pipeline tests: baselines, external schedules, generate+score
```

`tests/report/test_report_page.py`, `test_report_a11y.py`, `test_report_links.py`, `test_report_size.py`, `test_report_polish.py`, `test_report_alternatives.py`, `test_report_simpler.py`, `test_report_blocked.py`, `test_report_home_ties.py`, `test_report_phone_width.py` and `test_landing_page_browser.py` need a browser: `poetry install --with browser` and `poetry run playwright install chromium`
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
| `terminliste/rounds/commitments.py`, `terminliste/rounds/outcome_tree.py`, `terminliste/rounds/home_ties.py` | `rounds`, `scoring`, `solvers`, `report`, `integration` |
| `terminliste/scoring/**`, `terminliste/contingency.py`, `terminliste/alternatives.py`, `terminliste/scenarios.py` | `scoring`, `solvers`, `report`, `integration` |
| `terminliste/solvers/**`, `terminliste/slot_planner.py`, `terminliste/frame.py`, `terminliste/replan.py` | `solvers`, `integration` |
| `terminliste/solvers/local_search.py`, `terminliste/solvers/domains.py` | `scoring`, `solvers`, `report`, `integration` — `tests/scoring/test_incremental.py` drives the real operators |
| `terminliste/report/**` | `report` |
| `terminliste/refdata/**` | `refdata`, `scripts` |
| `terminliste/external_schedule.py`, `terminliste/baseline.py` | `scripts`, `integration` |
| `terminliste/stored.py`, `build/**` | `scripts`, `integration` (`tests/scripts/test_stored_schedules.py` covers both, `tests/integration/test_render_stored.py` the round trip) |
| `scripts/**` | `scripts`, `integration` (`refresh_baselines.py --check` is asserted by `tests/integration/test_baselines.py`) |
| `scripts/bench_scoring.py` | `scoring`, `solvers`, `report`, `integration` (`tests/scoring/test_incremental.py` builds its schedule through it) |
| `scripts/bench_solvers.py` | `scripts`, `solvers`, `integration` (its smoke test is `tests/solvers/test_bench.py`) |
| `scripts/bench_hybrid.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_cpsat_warm_start.py`) |
| `scripts/diagnose_swap_teams.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_partial_moves.py`) |
| `scripts/diagnose_infeasible_walk.py` | `solvers`, `integration` (its smoke test is in `tests/solvers/test_infeasible_walk.py`) |
| `scripts/grid_search.py`, `docs/grids/**` | `scripts`, `solvers`, `integration` (`tests/solvers/test_grid_search.py` runs the script) |
| `cli.py` | `integration` — nothing under `tests/` imports `cli.py` directly; `tests/integration/test_replan.py` runs `generate` through it as a subprocess, but most commands have no coverage beyond that |
| `data/**` | **all** |
| `baselines/**` | `integration` |
| `tests/conftest.py`, `tests/factories.py`, `conftest.py` (repo root) | **all** |
| `.github/workflows/publish-pages.yml`, `.github/workflows/solve-check.yml` | `scripts` |
| `tests/README.md` | `scripts`, `integration` (`tests/scripts/test_workflow_paths.py` checks `scripts/select_test_suites.py` against this table and the source tree) |
| `scripts/select_test_suites.py`, `.github/workflows/tests.yml` | **all** |
| `pyproject.toml`, `poetry.lock` | **all** |
| `.github/workflows/tests-reusable.yml` | **all** |

`tests/scripts/test_workflow_paths.py` also checks that every external action in `.github/workflows/` is pinned to a commit SHA and that Dependabot and the `main` CodeQL scan are configured. It also checks that `publish-pages.yml` runs only via `workflow_run` of `tests` (plus manual dispatch), gates on a successful push run on `main`, builds the tested SHA, keeps `pages: write` / `id-token: write` on the `deploy` job and `contents: write` on the `build` job, calls repo scripts with no flags or inline logic, that `solve-check.yml` deploys nothing and runs on the paths that change what is solved, and the decisions in `scripts/pages_gate.py` (docs-only skip, older-than-live skip, manual deploy only for tested `main`). The real `workflow_run` and deploy path cannot run from a PR.

`tests/scripts/test_lint_config.py` checks that `ruff` and `mypy` are exact pins in the `dev` group, that both `ruff-action` steps in `pr-checks.yml` read the version from `pyproject.toml` (no explicit `version`) and that a step asserts the installed ruff equals the pin, that the lint job runs `ruff format --check`, that the `mypy` job exists and is not in `tests-ok`'s needs, that mypy is scoped to `model` and `scoring` with the pydantic plugin and a per-module, per-error-code baseline, and that `.git-blame-ignore-revs` holds full SHAs. Whether mypy passes and whether the action really parses the pin is shown only by the CI jobs.

A changed `tests/<area>/**` file runs that area, plus whatever else its rule lists.
A path no rule claims runs **all**; prose (`README.md`, `CLAUDE.md`, `docs/**` outside `docs/grids/`) and the
lint and CodeQL workflows and `.github/dependabot.yml` run nothing.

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

`.github/workflows/tests.yml` is the one test workflow. On a pull request to `main` its `changes` job
maps the changed paths to suites with `scripts/select_test_suites.py` (the rules are the table above),
the `test` job runs each selected suite once through `tests-reusable.yml`
(OR-Tools is installed only for `solvers` and `integration`; the `browser` group and Chromium only for `report`; tests run in parallel with `pytest-xdist`), and the
`tests-ok` job reports a single result. A push to `main` runs the whole suite, with OR-Tools. Every run uses Python 3.13, the one supported version.
Keep the rules in the script in sync with the table: `tests/scripts/test_workflow_paths.py` fails
when a source or test file matches no rule, or when the table and the rules list different paths.

`tests-ok` always runs, passes when nothing was selected or the PR is a draft, and fails when any
suite failed or was cancelled, so it is the check to require on `main`. Draft PRs skip the suites.

## A note on `import factories`

Every test file that needs a small hand-built world does `import factories
as f` — a bare, non-package import. This still resolves correctly from a
subfolder without needing `tests/__init__.py` or a `from tests.factories
import ...` rewrite: pytest inserts the "basedir" of every `conftest.py` it
loads onto `sys.path`, and `tests/conftest.py`'s basedir is `tests/`
itself — so `tests/` ends up on `sys.path` regardless of which subfolder a
test file lives in.
