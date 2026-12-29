# CLAUDE.md

`season-scheduler` (package name `terminliste`) generates a season fixture
list for a set of related football leagues, scores it against hard rules and
soft preferences, and reports the result as a browsable HTML page. Built
around the Norwegian Eliteserien (men, 16 clubs) and Toppserien (women, 12
clubs) for 2026 — six clubs field a team in both, and scheduling the two
leagues together so those pairs get back-to-back home weekends (rather than
clashing, or scheduled independently) is the reason this project exists
rather than a generic single-league scheduler.

How this repo fits with the other espenhk repos (Pages, portfolio, skills): [ARCHITECTURE.md](https://github.com/espenhk/espenhk.github.io/blob/main/ARCHITECTURE.md).

This project was split out of `espenhk/espenhk-hobby-projects` (issue #130
there), with its git history kept. `(#N)` references in code comments and
commits from before the split point at espenhk-hobby-projects issues and PRs,
not this repo's. Refer to old-repo issues from new code as
`espenhk/espenhk-hobby-projects#N`.

---

## Structure

```sh
season-scheduler/
├── data/                   # source of truth: venues, clubs/teams, competitions,
│                            # season calendar, curated travel-time overrides — all YAML
├── build/                  # per season, how its published schedules are solved (#266)
├── baselines/              # real published fixture lists (sources/*_<year>.*) + their
│                            # committed score reports (reports/) — see baselines/README.md
├── cli.py                  # validate / rules / generate / score / explain
├── terminliste/
│   ├── model/               # Pydantic schema + loader (World), calendar, travel model
│   ├── rounds/               # circle-method round-robin pairing generator
│   ├── scoring/               # constraint framework: hard.py, soft.py, registry.py
│   ├── solvers/                # local-search (default), CP-SAT (--solver cpsat), local+cpsat and fix-and-optimise (--solver alns) backends
│   ├── report/                  # Jinja2 -> self-contained HTML season report
│   ├── stored.py                 # read a published schedule JSON back to draw it again
│   ├── external_schedule.py      # score a real/proposed CSV or JSON schedule
│   └── baseline.py                # score the committed baselines, write their reports
├── scripts/
│   ├── pages_build.py        # Pages entry point: environment variables -> publish_web.py flags
│   ├── publish_web.py       # build site/<season>/ reports + landing page for Pages
│   ├── stored_schedules.py  # where published schedules are stored, and when to solve again
│   ├── store_schedules.py   # attach new solves to the schedules-<season> release
│   ├── solve_check.py       # solve and check, publishing nothing
│   ├── refresh_baselines.py  # re-score baselines/sources/ -> baselines/reports/
│   └── fetch_real_schedule.py # convert a real fixture-API JSON into a baseline CSV
├── schedules/                # generated HTML + JSON output (gitignored)
├── site/                     # Pages build output (gitignored, built in CI only)
└── tests/                    # mirrors terminliste/'s structure — model/, rounds/,
                               # scoring/, solvers/, report/, refdata/, scripts/,
                               # integration/ — see tests/README.md for which
                               # folders to run for a given change
```

## Seasons

One file per season in `data/seasons/`, listing its competitions; `clubs.yml` and
`venues.yml` are shared. `World.for_season` cuts the data to one season's competitions,
teams and clubs, and every command that solves, scores or reports goes through it. With no
`--season`, commands use the newest; `validate` and `refresh_baselines.py` cover all (#183).

## State

Complete and functional first version. `validate`, `generate` (local solver),
and `score` all run fully offline with no external dependencies beyond
`pydantic`/`pyyaml`/`jinja2`. `--solver cpsat` needs the optional
`cpsat` Poetry group (OR-Tools).
`scripts/refresh_baselines.py` re-scores the real fixture lists committed
under `baselines/` and rewrites their reports; run it (and commit the diff)
after any change that could move a schedule's score, and note that its
`--check` mode is asserted by the test suite. Two are committed: the played 2026
season, and NFF's published 2027 lists, where matches without a published day sit on
an assumed one marked `provisional`. They are comparisons only, never input to `data/`
or a solver; the season report can show them beside the solver options. `baselines/SOURCING_FIXTURES.md` covers sourcing a list.
Club/venue data in `data/` is marked `verified: false` — assembled from web
search rather than a fetchable source, so check it before relying on it for
anything real. See `README.md` for the full architecture writeup, the
constraint list, and suggested next steps.

## Published report

`.github/workflows/publish-pages.yml` runs `scripts/pages_build.py` (which calls
`scripts/publish_web.py`) and deploys `site/` with GitHub Pages (source: GitHub Actions) to
<https://espenhk.github.io/season-scheduler/>: `site/index.html` links one report per season at
`site/<season>/`. Nothing generated is ever committed.

**A build renders, and solves only what changed (#266).** It reads each season's published JSON
and either draws it again with its own code and data (`cli.py render`: same fixture lists;
scores, broken rules, fallbacks, robustness and move alternatives worked out anew) or, when
something that decides the result has changed, solves it again with the season's settings. A
report, script or docs change only renders. The page says when the schedule was solved, at
which commit and why, apart from when the page was built.

- **Solves again when:** nothing is stored; `build/<season>.yml` differs from the file settings
  recorded in the JSON (`baseline` excepted; bump `run` to solve again); or the fingerprint in
  the JSON differs from the checkout's. The fingerprint (`scripts/stored_schedules.py`) is the
  season's loaded data (its competitions, clubs, teams, season file, travel overrides, and the
  grounds it names with their travel times) and the syntax trees of
  `terminliste/{solvers,scoring,rounds,model}` and `{alternatives,contingency,frame,slot_planner}.py`,
  less `scoring/{origins,rule_list}.py` and `solvers/{bench,grid}.py`. Comments, docstrings and layout are not changes; a text
  in those files or in the data, such as a note, is. Dependency and `cli.py` changes are not
  seen: bump `run`. A module the solve newly depends on must be added to `SOLVING_CODE`.
- **Settings:** `solvers`, `iterations` or `time_budget_minutes`, `top_n`, `seed`, `run` and
  `baseline`. A stored JSON without settings takes the file's as applied. One without a
  fingerprint (published before it was recorded) is taken to have `UNRECORDED`'s, so it renders
  only while code and data still match what it was solved with.
  A solve fails unless every solver returned an option and the best one is feasible; then
  nothing deploys, and each later build retries until the file, code or data is fixed.
- **Stored:** the live site, and the release `schedules-<season>` (`<season>.json`, plus a dated
  copy of every solve), which the build job writes (`scripts/store_schedules.py`) before it frees
  the build queue, also for a season solved before the build failed. The newer solve of the two is used, so a solve that has not deployed yet, or
  was overwritten by an older build, is not lost or repeated.
- **Format:** `terminliste/stored.py` reads it; a JSON without `format` is format 1. A stored
  schedule that cannot be read, a fetch failure other than 404, or a live page without its JSON
  or asset fails the whole build. It is never solved over unasked.
- **By hand:** the manual run solves `season` (empty: newest) with its inputs `iterations` (0
  paces to `time_budget_minutes`, not reproducible), `solvers` (comma-separated, each given the
  full amount) and `top_n`, and builds the other seasons as a push would. Its schedule stays
  until something above changes. It is also how to replace a schedule that cannot be read. It
  deploys only on `main` when `tests` succeeded on that exact commit, and only then writes the
  release.

**Queueing:** 2027's settings take about 2.5 hours. Push builds queue behind a running solve:
merges that land meanwhile wait, only the newest pending one is kept, and nothing cancels the
solve. So the site lags `main` by hours after a rules or data merge.

The deploy waits for the tests: the workflow is triggered by `workflow_run` when
`tests` completes, and its `gate` job proceeds only for a successful *push* run on
`main` of this repo (a failed or cancelled run leaves every job skipped, not red). It
builds `workflow_run.head_sha`, the commit that was tested. `scripts/pages_gate.py`
then skips a commit only when everything between the live deployment and it touches
just `**.md` or `docs/**` (the `tests` run still happens; `workflow_run` has no
`paths-ignore`, so the filter is the script's). It builds when nothing is live yet or the
diff is too large to list, and refuses to deploy a commit older than the live one (a re-run
of an old `tests` run). Queues (`pages-build-<event>`, `pages-deploy`) are on
jobs, not the workflow, so a run whose gate skips everything never displaces a pending run; none
cancels a running job. Push and manual builds queue apart, so a long manual run neither holds
up pushes nor is dropped by one; a newer pending run replaces an older one of the same event.
The gate checks commit age before the build, so a manual run deploys its own commit even if a
push went live meanwhile, until the next push. Only the `deploy` job has `pages: write` / `id-token: write`.

Each page's last tab is the season's published list from `baselines/sources/`, comparison
only (#228): it is read from there on every build, never from the stored JSON, unless the
season's file says `baseline: false` or `BASELINE=0`. It is kept out of `SolverResult`, so
nothing that picks a best option or feeds a solver sees it.

The workflow file is always main's, while the build runs the tested commit's scripts, so the
YAML passes only environment variables (the inputs, `SITE_URL`, `RELEASE_URL`,
`JOB_LIMIT_MINUTES`) and the scripts, from that commit, hold every flag and default; add a
variable, never a flag, to the YAML (#209). The build job times out after 180 minutes, the only
upper bound on a fixed iteration count, for pushes too since any may solve; time-paced solves
whose solvers times minutes reach it (`JOB_LIMIT_MINUTES`) fail before solving.

`.github/workflows/solve-check.yml` (`scripts/solve_check.py`) solves without publishing and
fails when a solver returns no schedule or one with a broken hard rule: on pull requests touching
`terminliste/{solvers,scoring,rounds,model}` or `data/` (local, 150000 iterations, every
season), and by hand with any solvers and budget. It is not a required check.

## Running

```bash
poetry install --with test   # add cpsat for OR-Tools, browser for the report browser tests
poetry run python cli.py validate
poetry run python cli.py rules              # every rule and its configured value (--season N)
poetry run python cli.py render FILE.json --season N   # draw a published JSON again, no solving
poetry run python -m pytest tests/
poetry run python scripts/refresh_baselines.py --check
poetry install --with dev        # pinned ruff + mypy
poetry run ruff check . && poetry run ruff format --check .
poetry run mypy                  # terminliste/model and terminliste/scoring only
git config blame.ignoreRevsFile .git-blame-ignore-revs   # hide the format-only commit in blame
```

The `dev` group pins ruff exactly; CI's `ruff-action` reads that pin from `pyproject.toml`, so do not set an explicit `version` there. mypy (pydantic plugin, non-strict) has its existing errors baselined per module and error code under `[[tool.mypy.overrides]]`; fix errors and delete the matching entries rather than adding `# type: ignore`. The `mypy` job in `pr-checks.yml` is deliberately outside `tests-ok`.

CI (`.github/workflows/tests.yml`) runs only the test folders a PR touches, each once — the
path -> suites mapping is `scripts/select_test_suites.py`, mirrored in `tests/README.md`. The
`tests-ok` job is the single check to require on `main`; a push to `main` runs everything. Python 3.13 is the one supported version.
Actions are pinned to commit SHAs (Dependabot bumps them weekly, with `pip`); CodeQL also scans `main` on push and weekly.

---

## Code comments

Comments should be brief and explain *why*, not restate *what* the code
already makes clear through legible naming and structure. A single line is
usually enough to orient a reader; multiline comments are the exception, not
the rule — reserve those for something genuinely intricate that a line
can't carry. Comments should describe the code as it stands now, not the
history of how it got there — don't reference a previous implementation, a
past bug, or a since-changed approach. If it's not needed to understand or
improve the current code, leave it out.

If a *why* traces back to a GitHub issue, note the issue number in
parentheses at the end of the relevant sentence, e.g. `(#42)`, rather than
narrating the issue inline ("issue #42 needed..."). This keeps the comment
itself terse while still giving a reader a thread to pull if they want the
full history.

---

## Git & PR conventions

When a pull request's changes fix one or more GitHub issues, the PR
description must list each one on its own line as `closes #<number>` (or
`fixes #<number>`), e.g.:

```
closes #18
closes #19
closes #21
```

This is what lets GitHub auto-close those issues when the PR merges — do
this whether the PR was opened by a person or by an agent, and whether it
fixes one issue or several.

All PRs are merged using squash-merge to keep the main branch history clean
and linear.

A merged PR's branch is deleted (GitHub's "Automatically delete head branches"
setting), so start new work on a new branch from `main` rather than reusing one.
