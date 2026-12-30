# Terminliste — football league season scheduler

Generates a season fixture list for a set of related football leagues,
scores it against a mix of hard rules and soft preferences, and reports the
result as a browsable HTML page. Built around Eliteserien (men) and
Toppserien (women) 2026 — six clubs field a team in both, which is the
coupling this project exists to handle well.

The latest generated season reports are published at
<https://espenhk.github.io/season-scheduler/> (a landing page with a card per season, linking `/<season>/`, in the report's style), rebuilt by CI after the tests pass on a merge to
`main` (docs-only merges skip it). A rebuild solves only when rules, solvers, data or settings
changed, and otherwise draws the published schedules again; see [Publishing](#publishing). The seeds and iteration count are in the
report's "How this schedule was generated" section and the JSON twin.

## Seasons

A season is one file, `data/seasons/<season>.yml`, plus the competition files it lists
(`data/competitions/*_<year>.yml`); adding one needs no code change. `clubs.yml` and
`venues.yml` are shared: a run sees only the clubs and teams in the season's competitions,
so a relegated club may stay on file. Competition colours and short names need only be
unique within a season. Every command takes `--season`, and without it uses the newest
(highest `year`); `validate` without it checks and summarises them all.

```sh
data/seasons/2026.yml                              # one per season
baselines/sources/<name>_<year>.csv + .yml         # real fixture lists, per season
site/index.html                                    # landing page
site/<season>/index.html, <season>.json            # one report per season
```

## Publishing

Solving takes hours, so publishing solves only when the result could differ (#266). A build reads
each season's published JSON from the live site (or the release `schedules-<season>`). After a
change to the rules, solvers or that season's data it solves the season again with its settings
file; otherwise, as for a layout change, it draws the same fixture lists again with scores worked
out anew. The page says when and why the schedule was solved. Merges that land during a long
solve wait behind it.

To solve a season again without such a change, edit its `build/<season>.yml` and merge (bump
`run` for the same settings once more), or run the Pages workflow by hand with its `season`,
`iterations` or `time_budget_minutes`, `solvers` and `top_n` inputs:

```yaml
# build/2027.yml
run: 1
solvers: [local, cpsat, local+cpsat, alns]
time_budget_minutes: 35   # per solver; or `iterations: N`, which is reproducible
top_n: 1                  # options per solver: a number, or solver=count,...
seed: 42
baseline: true            # the published fixture list as the last tab; no new solve
```

A stored schedule that cannot be read fails the build rather than being solved over. The
`solve check` workflow solves without publishing and fails unless every solver finds a schedule
with no broken hard rule; it runs on pull requests that change solvers, scoring, rounds, the
model or the data, and by hand. `python cli.py render FILE.json --season N` draws any published
JSON again locally.

### The 2027 season

`data/seasons/2027.yml` is built from the calendar frame (season limits, FIFA windows, breaks,
holidays), not from where NFF placed matches (#191). It lists the rest of the 2026-27 cups and
UEFA competitions, both 2027-28 editions, the cup results already played (`known_outcomes`) and
a blackout of Åråsen to 3 April; many dates and all the odds are projections or estimates,
marked in the data files (#192). Known events at the grounds are blacked out on their own days,
searched per ground in [docs/stadium-events-2027.md](docs/stadium-events-2027.md) (#235).
Toppserien stops from 7 June and restarts with NFF on 17 July, before the Women's World Cup ends
on 25 July. Easter Sunday is
discouraged rather than closed and 23 June is open. The midweek round slots and reserve
dates are this project's own, but for 23 June (NFF's round 13) and 1 December (its day for
postponed Eliteserien matches).

## Quickstart

```bash
poetry install                     # or: pip install pydantic pyyaml jinja2 pytest

python cli.py validate                              # data integrity, no solving (--season: one)
python cli.py rules --season 2027                    # every rule and its configured value
python cli.py generate --season 2026                 # solve, write schedules/2026.html (default: newest season)
python cli.py generate --season 2026 --from-schedule schedules/2026.json \
    --freeze-before 2026-08-15 --outcomes results.yml  # re-plan, played rounds frozen
python cli.py score my_schedule.csv --season 2026     # score a real/proposed schedule
python cli.py refresh-reference-data                  # diff data/*.yml against a live API
python cli.py refresh-travel-times                    # regenerate data/travel_times.yml from OSRM
python scripts/refresh_baselines.py                   # re-score the committed real-schedule baselines
python -m pytest tests/
```

`generate` defaults to the local-search solver (no extra dependencies).
`--solver cpsat` uses OR-Tools to optimise a subset of the scorer's rules (listed
under "Constraints implemented") — install it with
`poetry install --with cpsat` (or `pip install ortools`).
`--solver local+cpsat` anneals for half the budget (`HybridSettings.anneal_share`), then
re-solves each annealed option with CP-SAT, hinted with where its matches sit, and keeps
whichever of the two scores better under the shared scorer. It is one name, so
`--solver local,local+cpsat` still means two solvers. Measurements and a verdict:
[docs/solver-warm-start.md](docs/solver-warm-start.md).
`--solver alns` runs local search for 70% of the budget, then frees small parts of each of its
options and re-solves them exactly with CP-SAT's day model, keeping a result only if the scorer
agrees; it needs OR-Tools too (architecture notes below, measurements in `docs/solver-benchmark.md`).

`--time-budget` defaults to 180s, the measured ceiling for the 2026 data
rather than margin on top of it. A season with no European commitments needs
30-60s; with the 2026 qualifying legs in, across six seeds a feasible top
option arrived within 60s on four, 120s on a fifth and 180s on the sixth. The
scheduler runs once a season, so an occasional slower seed is an acceptable
trade for not making every run wait longer than it usually needs.

Solver tuning values live in `terminliste/solvers/settings.py`, one frozen
dataclass per backend (`LocalSearchSettings`, `CpSatSettings`, `AlnsSettings`); `from_overrides`
builds one from a dict of field names. `--restarts N` sets local search's
restarts. `--workers N` is CP-SAT's search workers, which default to this
machine's CPU count (the count was a literal 8 before, so CP-SAT runs differ on
machines with another core count), and for local search the number of restarts
run at once in separate processes (default: one per restart, up to the CPU
count; `1` runs them in this process). Each restart seeds from `--seed` and its
index alone, so an `--iterations` run gives the same schedule at any worker
count, whatever the start method or `PYTHONHASHSEED` (#143). A time-budgeted run gives each restart `budget / ceil(restarts /
workers)` seconds, so more workers means more moves per restart in the same
wall-clock time.

Repeat `--solver` (or comma-separate it) to compare backends on the same input:
`--solver local --solver cpsat` yields options from each solver,
all scored by the same rules, ranked best first, grouped by solver in the
report and tagged `solver`/`index` in the JSON (options are labelled like
`cpsat 2`, or just `cpsat` when that solver has only one; `--from-option "cpsat 1"`
finds either).

`--top-n` sets how many of each solver's best options are kept (#230): 3 when one
solver runs, 1 per solver when several do. Give a number for all of them
(`--top-n 3`) or a count per solver (`--top-n local=3,cpsat=1`, unnamed ones keep
the default). Each solver searches for at least 3 whatever is kept, so a lower
count changes what is shown, not the search. The JSON records the counts
(`solvers[].top_n`, or a top-level `top_n` for a one-solver run that asked for
other than 3). `scripts/publish_web.py --top-n` and the Pages workflow's `top_n`
input do the same. Options differ because local search restarts from different seeds
and CP-SAT re-solves with a hard cap on how many rounds may reuse an earlier
pass's slot (not a penalty); both then pass through `select_diverse`. Each
solver gets the full `--time-budget`, so total wall time is the budget times the
number of solvers. Time, iterations and search stats are reported per solver,
never summed. A solver whose dependency is missing (e.g. OR-Tools) is skipped as
"unavailable" and one that raises while solving is recorded as "failed" with its
message; the others still produce options, and the exit code is non-zero only if
no solver produced any.

`--with-baseline` adds the season's published list from `baselines/sources/` as one
more option after all the solvers', tagged `solver: baseline` (see "Baselines").

`validate`, `generate` and `score` never touch the network — everything
about them is exactly as reproducible as the YAML in `data/`.
`refresh-reference-data` and `refresh-travel-times` are the two commands that
do, and both only read from the network: `refresh-reference-data` prints a
diff against `data/*.yml` and never rewrites it; `refresh-travel-times`
regenerates the committed `data/travel_times.yml` (raw responses go to the
gitignored `data/.refdata_cache/`). See "Reference-data refresh" and "Travel
time" below.

## What's here

- **`data/`** — the source of truth: venues, clubs/teams, competitions,
  season calendar (blackouts, fixed requirements), and a small file of
  curated travel-time overrides for pairs where the road time is wrong.
  All YAML, hand-editable. `venues.yml`, `clubs.yml` and
  `travel_overrides.yml` are marked `verified: false` because the sandbox
  this was built in couldn't reach Wikipedia or the stats sites — assembled
  from web search snippets plus general knowledge, and a follow-up pass
  couldn't do better (see the header comment in `venues.yml` for exactly
  what was tried and why it stayed unverified rather than risk swapping
  honest-but-approximate numbers for confident-but-wrong ones). The season
  calendar's competition windows (`competitions/*.yml`) and the club/team
  roster were re-checked against web search on 2026-08-16 and are now on
  firmer footing — see those files' own comments. **Check the venues and
  coordinates before using this for anything real**; `cli.py validate` only
  catches referential and geometric problems (unknown ids, coordinates
  outside Norway), not factual ones. `cli.py refresh-reference-data` is a
  real (if unproven, in this sandbox) path to closing this out — see below.
- **`terminliste/model/`** — Pydantic schema + loader (`World`), the season
  calendar (blackout resolution), typed round slots, and the travel-time
  model.
- **`terminliste/rounds/`** — the circle-method round-robin generator (pure
  combinatorics, no dates: who plays whom, home or away, is decided here and
  is correct by construction); `cup_schedule.py`, the cup's own one-shot
  resolve from declared forced dates/windows to actual per-team dates; and
  `european_schedule.py`, the UEFA qualifying cascade's equivalent — see
  "European qualifying cascade" below.
- **`terminliste/scoring/`** — the constraint framework. Every rule (hard or
  soft) is an object with an `evaluate()` method; `registry.py` assembles the
  list for a season. Add a rule by writing a class and registering it — both
  solvers and the report pick it up automatically. `incremental.py` is what
  makes local search cheap (#11): a rule may declare `delta_scope`, the unit
  its total is a sum over (a team's matches, a venue-day, a dual club, one
  match, a competition, a round), and `DeltaScorer` then re-scores only the
  units a move touches. A rule without one is simply re-evaluated in full, so
  it stays correct, just slower; `tests/scoring/test_incremental.py` replays
  random moves against full evaluation and is the check that a declared scope
  is right — run it for any new rule. The fallback plan (#9) has its own
  tracker, which replans only when a move can change it.
- **`terminliste/solvers/`** — two interchangeable backends behind one
  `Scheduler` protocol:
  - `local_search.py` (default): greedy construction + simulated annealing
    over six move operators, in two phases (issue espenhk/espenhk-hobby-projects#98). Phase one explores:
    several restarts, each a fresh greedy build under its own seed, annealed
    independently — good for covering ground broadly. Phase two polishes:
    each shortlisted candidate is annealed further from its own final state,
    not rebuilt from scratch, at a low and still-cooling temperature so moves
    stay local — the "jiggle a well-scoring schedule until the last few
    trouble spots fall into place" search a real season's fixture list
    actually gets, rather than one more blind restart. `polish_fraction`
    (default 0.25) is the share of the time budget phase two gets; a
    polished candidate only replaces the original when it scores strictly
    better, so this phase can only help. Every proposed move is scored by
    delta (#11): moves are drawn only from days that already clear the
    blackouts and hard commitments (`domains.py`, which also reports up
    front any fixture with no such day), the shift operator checks rest and
    double-booking against the live index, a move that adds a hard violation
    skips the soft rules, and the share of each operator among the moves
    adapts to which ones have been improving the schedule. `cli.py generate
    --iterations N` runs exactly N moves instead of pacing to the time
    budget, so the same `--seed` and N give the same schedule in any
    process, whatever `PYTHONHASHSEED` it starts with (summed costs follow
    insertion or sorted order, never set order); a time-budgeted run adapts
    to machine speed and is not reproducible. Final totals use `math.fsum`,
    so they do not depend on how the interpreter's float `sum` rounds (#154).
    CP-SAT has the same switch: `--iterations N` (or `--deterministic`) runs
    one worker bounded by `max_deterministic_time` instead of the wall clock,
    with every solver instance seeded, and spends `N x 0.005` deterministic
    seconds (`CpSatSettings.deterministic_seconds_per_iteration`) in place of
    `--time-budget`; fewer than 400 iterations (the 2-second one-pass floor) run as 400, with a warning note. It is reproducible but weaker than the default
    all-worker portfolio. Each backend notes any request option it does not
    support (`relax_min_rest` under local search); CP-SAT reports search
    branches as its iteration count and has no difficulty read-out, since its
    scenarios are solved passes rather than a sample.
    `python scripts/bench_scoring.py` measures scores per second;
    `python scripts/bench_solvers.py` measures what each solver delivers
    (best and mean option score, feasibility, time to first feasible,
    divergence) across seeds and budgets (#97). No extra dependencies.
  - `pattern_start.py`: not a backend. `assign_placeholders` picks which team
    takes which draw position in both leagues together (CP-SAT, or a
    pairwise-exchange hill climb without OR-Tools), maximising back-to-back
    home weekends for dual clubs and the fixed-date, rivalry, grass-pitch and
    forced-clash terms that depend only on team, round and home/away, with
    weights read from the constraint objects (#122). Off by default for both
    backends (`pattern_start` in `LocalSearchSettings` and `CpSatSettings`, or
    `get_scheduler(name, {"pattern_start": True})`): it gives clearly more back-to-back
    home weekends before any search, but a finished schedule is not measurably
    better. `plan_competitions` takes any explicit order through `team_order`.
    Measurements: `docs/solver-research.md`.
  - `hybrid.py`, `warm_start.py` (`--solver local+cpsat`): anneal, then give CP-SAT each
    annealed option as a hint (`SolveRequest.starts`). CP-SAT is rebuilt on the option's own
    pairings, rounds renumbered in slot order, so every match can be hinted whatever draw or
    partial move produced it; a CP-SAT result that scores no better than its start is dropped.
  - `cpsat.py` (`--solver cpsat`): OR-Tools CP-SAT as a two-level model
    (#12). Level 1 puts each league's rounds in the planner's typed slots
    and orients every pairing home or away (breaks, home/away balance and
    dual-club home weekends are objective terms); Level 2 picks a match day
    per fixture inside its slot, and with it a fallback date for each match a
    later cup or UEFA round may displace (`coverage.py`, #120). Hard rules carry assumption literals, so an
    infeasible level names the rule families and the frame entries that close
    slots. `min_rest_days` is never relaxed unless `--relax-min-rest` is
    passed, and the result notes say so. Needs the optional
    `cpsat` dependency group.
    Its objective reads every soft weight from the request's constraint
    objects (`_Prices`), so it prices what the scorer scores; the steering
    prices that are not scorer rules (slot drift, extra slot, no-escape,
    relaxed rest, a match without a fallback) are `CpSatSettings` fields.
  - `alns.py` (`--solver alns`, #101): fix-and-optimise. Phase 1 is
    `LocalSearchScheduler` for `anneal_share` (70%) of the budget. Phase 2 takes
    each of its options in turn, frees a neighbourhood and re-solves it with
    `cpsat._build_level_two` (a day model built from the option's own matches, so
    partial round and team swaps are repaired as they stand), and keeps the result
    only if `DeltaScorer` says the schedule got cheaper: CP-SAT's objective leaves
    four rules out, so it is never the judge. Neighbourhoods: the matches of the
    worst events of the current `Score` (hard violations first), and both legs of
    random pairings of one dual club (free in day and orientation); each grows when
    its sub-solve proves optimality and shrinks when it times out. Rounds are never
    moved between slots (that needs a Level 1 model over the option's pairings), so
    the window-of-rounds and team-in-window neighbourhoods of #101 are not built.
    With `--iterations N`, `0.7 N` moves of annealing and `0.3 N x 0.005`
    deterministic seconds of single-worker sub-solves (at least 400 iterations'
    worth), so the same seed gives the same schedule. No option ever scores
    below the annealed one it started from. Needs OR-Tools.
- **`terminliste/report/`** — Jinja2 → one self-contained HTML file. A short card
  per option, titled by its solver written out, chooses one and says in words what it
  does better and worse (`summaries.py`); under the cards, the chosen season at a glance
  (`glance.py`, folded), then "how it scores" folds (score, upsides and problems,
  matches that can move, and inside it the rules breakdown), then the schedule, with one
  View control: weeks, month, list, rounds, club timeline and one ground beside its closed
  days. A sticky bar holds it and the Filters button; each filter that is on has a chip
  under the bar that removes it. The legend opens beside the month's key, the export is at
  the schedule's foot, and the dock's jump turns into "↑ Options" in the schedule. Weeks and
  list open at the first league round, earlier ties listed above; the month calendar draws every
  month as a grid and the jump to the schedule lands on the first league month. Every
  competition is shown; a month picker narrows the views, and the filters are competition,
  men or women, club and a highlighted rule. A
  match with another date can be moved there and back, its score adjusted by figures
  worked out at build time (kept on the device). Nothing dated after the season's year
  is shown, and fairness lists clubs with a team in both leagues. `wording.py` turns
  ids, ISO dates and probabilities in messages into names, dates and percentages (#267, #272;
  reviews in [docs/report-ux-review.md](docs/report-ux-review.md)).
- **`terminliste/external_schedule.py`** — loads a CSV or JSON schedule from
  anywhere (a real league's published fixtures, a hand-drafted proposal) and
  scores it against the same rules, so `cli.py score` can point out exactly
  what's wrong with a schedule the tool didn't generate.
- **`terminliste/baseline.py`** + **`baselines/`** — the durable version of
  that: the real published fixture lists, committed with their provenance,
  re-scored on demand so there is always a real-world number to read a
  generated schedule against. See "Baselines" below and
  `baselines/README.md`.
- **`scripts/fetch_real_schedule.py`** — converts a fixture-API response
  (TheSportsDB or API-Football) into a baseline-ready CSV, matching the
  API's team names against `data/clubs.yml`. See
  `baselines/SOURCING_FIXTURES.md`.
- **`terminliste/refdata/`** — an optional, explicit-opt-in fetch/cache
  layer for team and venue reference data. See "Reference-data refresh"
  below.

## Home grounds and shared venues

Each team's `home_venue` in `data/clubs.yml` is the ground it used most in
NFF's 2026 fixture lists (`baselines/raw/`); a match played elsewhere carries
its own venue in the baseline CSV and is scored there. A team new in 2027 names the
ground its club or NFF's team page gives. The table and counts below are for 2026;
in 2027 Haugesund's two teams also share a ground, and Start's women use Sparebanken
Norge Arena Kristiansand.

Five clubs' men's and women's teams name the same ground, so the model lets it
host only one of them on a day (`venue_double_booking`):

| Club | Shared ground |
| --- | --- |
| Aalesund | Color Line Stadion |
| Bodø/Glimt | Aspmyra Stadion |
| Brann | Brann Stadion |
| Molde | Aker Stadion |
| Vålerenga | Intility Arena |

Rosenborg is the sixth two-team club but shares no ground: the men play at
Lerkendal, the women mostly at Koteng Arena (7 of 11 home matches in 2026).
Lillestrøm SK (Åråsen) and LSK Kvinner (mostly Strømmen) are separate clubs
that share nothing (#134).

A shared ground is not what ties a club's two teams together:
`club_home_clash` still keeps them from both being at home on one day, and
`consecutive_home_days` still rewards back-to-back home days, whichever grounds
they use.

A season file may give a team `alternate_venues`, in order of preference (#244).
A home match is played at the team's `home_venue` unless that is blacked out for
the day and an alternate is not (`model/grounds.py`). The choice follows from the
date, so no solver searches over it, and every venue rule, travel time, the report
and the exports use the ground chosen; the report marks an alternate one. If both
are closed the match stays at `home_venue` and breaks `blackout_dates`, and an
alternate already hosting a match that day breaks `venue_double_booking`. A team
with alternates may not share its `home_venue` with another team, as another
match there is not a reason to move. A schedule file that names a ground keeps it.

In 2027 Rosenborg's women have Lerkendal, for the youth cup that takes Koteng Arena
on 28-30 May. NFF's list also puts some of their matches at Lerkendal on open days;
the solvers do that for one double weekend only (#261).

`paired_home_grounds` in a season file names a fixture whose ground depends on the
date of another. 2027 has one, the owner's choice of 28 Dec 2026: Rosenborg's women
host Molde at Lerkendal when the men host Molde the day before or after, and not
otherwise, unless Koteng Arena is closed. It is not a rule for other double
weekends and does not make this one happen. `Grounds.repair` settles the ground
once dates are fixed and again when either match moves (greedy, local search, ALNS,
move alternatives, unnamed rows of a schedule file). A re-plan's frozen matches keep
their ground whatever the other match does. CP-SAT models the ground from
the date alone and settles the pairing on the schedule it returns, which is then
scored as usual. A fallback entry and a move alternative show the ground of the
match they move, not of the other one.

### Home ties take the ground

A cup or European tie drawn at home (`CupTie.home: true`, or the home leg of a
European tie's `home_leg`) takes a ground for its day (#277): the tie's
`venue` (`first_leg_venue` for a European first leg), else the team's home ground
(`rounds/home_ties.py`). Nothing is taken by an away tie, or where the side is not
drawn yet.

- A tie the team is sure to play bars every other league match from the ground:
  `venue_double_booking` breaks, no solver offers the day, and no fallback or
  alternative date lands there. The team's own league matches are already held off
  by `cup_round_conflict` and `european_commitment_conflict`.
- A tie played only if the team advances leaves the day open. A league match there
  is exposed, like any contingent clash: it needs a fallback (off that ground) for
  `contingency_coverage`, and a fallback prefers a ground no such tie may take.

## Data model

```
Venue     id, name, city, lat/lon, capacity, surface
Team      id, gender, level (senior|second|youth), home_venue, club_id
Club      id, name, teams[]                    # 1+ teams; "dual clubs" have 2+ senior teams
Competition  id, season, gender, format (league|cup|european), movable, teams[],
             start/end (optional), preferred_weekday, weights{}
             cup_rounds[]                       # cup only: id, name, note, and either a
                                                 # forced_date or a window_start/window_end
             european_rounds[]                  # european only: id, name, note,
                                                 # first_leg/second_leg (each its own
                                                 # forced_date/window), ties[],
                                                 # drop_to_competition/_round
Season    id, year, window, competitions[], cup_competitions[], european_competitions[],
          global_blackouts[], venue_blackouts[], global_blackout_ranges[],
          venue_blackout_ranges[], discouraged_dates[], discouraged_ranges[],
          fixed_requirements[]
Fixture   an unscheduled pairing (home, away, leg, round)         # league only
Match     a Fixture placed on a date at a venue                    # league only
CupSchedule  a cup's rounds resolved to dates (see below)
Commitment  one cup round or UEFA leg date a team may have to keep clear,
             with the probability it is played and the nodes it excludes (see
             "Elimination-aware commitments" below)
```

`Competition.movable` (issue espenhk/espenhk-hobby-projects#31) is explicit rather than inferred from
`format`, even though in practice every non-`league` competition sets it
`False`: a league's fixtures are the solver's to place, a cup's or European
competition's are UEFA's or NFF's, and the solver must schedule its own
fixtures around them, never propose moving them.

A `Competition`'s `start`/`end` are optional and default to the season's own
window — the common case, when every competition in a season shares one
calendar. 2026 is the exception the fields exist for: Eliteserien and
Toppserien don't actually run the same length of season (Toppserien
finishes almost a month before Eliteserien), so `toppserien_2026.yml` sets
its own, narrower window rather than letting the solver believe it has a
month it doesn't. `Season.start`/`.end` become the outer envelope across
every competition sharing that calendar — global blackouts, discouraged
dates, venue blackouts and both range flavours below still apply
season-wide (global) or at the one named venue (venue-scoped).

`discouraged_dates` and `discouraged_ranges` are legal dates that cost
`soft_venue_preference` points; a range may be scoped by `gender` or
`competitions`, and the report names its span and reason (#184).

`global_blackout_ranges` and `venue_blackout_ranges` (issue espenhk/espenhk-hobby-projects#33) are
labelled, multi-day generalisations of `global_blackouts` and
`venue_blackouts` respectively: a `start`/`end` span — a holiday period, a
FIFA international break, a multi-day concert teardown — with a `reason`
for the overview, rather than one entry per date. `Season.blacked_out_dates`
and `Season.venue_blacked_out_dates` (both cached, since `BlackoutDates`
evaluates inside the annealer's inner loop) expand every range day by day
and fold the result into the same date→reason mappings the single-date
fields feed, so a range is honoured everywhere its single-day counterpart
already is. The two stay strictly separate the way `global_blackouts` and
`venue_blackouts` already do: a global entry reaches every consumer — the
candidate calendar (`build_calendar`), the `BlackoutDates` hard constraint,
and cup/European round resolution — while a venue-scoped one only reaches
the venue-aware ones (`build_calendar`'s per-venue blocks, `BlackoutDates`'s
venue check); cups and European qualifiers don't book venues, so
`venue_blackout_ranges` never reaches `schedule_cups` or
`resolve_european_commitments`. Both range models share an `end < start`
schema guard. The season report's "Season exclusions" section lists all
four sources together, sorted by start date.

`Team.level` is wider than today's use needs on purpose — a reserve side is a
data edit (`level: second`), not a rewrite.

A **league** (`format: league`) is generated and dated by the solver — the
round-robin generator decides who plays whom, the solver decides when. A
**cup** (`format: cup`) is schedulable too, just at a much coarser grain: each
`CupRound` is either a `forced_date` (already announced, cannot move) or a
`window_start`/`window_end` it may fall inside — a week, month or quarter,
per `granularity` — since the real Norwegian Cup often isn't more precise
than that for rounds more than a few weeks out. `terminliste/rounds/
cup_schedule.py` resolves a cup's rounds to a `CupSchedule` in one pass,
honouring round order as a hard rule — round N is fully placed before round
N+1 can start. A windowed round resolves to ONE date for every entrant, on its
`preferred_weekday` (Wednesday by default) in a week clear of blackouts and
UEFA legs, the way NFF lays the cup weeks before fitting the league around
them; `team_overrides` moves a single team (say, a club still in Europe) to
another date. When no such date exists the round settles for the least bad
one and warns rather than failing. Each resolved date becomes a `CupDay` in
the season frame (`terminliste/frame.py`): `cup_week` when midweek,
`cup_weekend` when it falls Fri-Mon, queryable per gender, competition and
team. `match_window_days` is league-only and rejected on a cup. `validate` warns
when a forced date sits in a UEFA week. Slot planning
skips any league weekend holding a hard `cup_weekend` day of the league's gender
(a contingent one keeps its slot, see "Elimination-aware commitments"). See
`data/competitions/cup_men_2027.yml` and `cup_women_2027.yml` for the
2026-27 Norwegian Cup, and `cup_men_2026.yml` / `cup_women_2026.yml` for the
spring 2026 rounds of the previous edition. Only the top-flight clubs' rounds
are tracked, and only Round 1 (men), Round 2 (women) and the "final in spring
2027, end of May" framing are NFF-confirmed; every other round is an
estimated window, flagged per round via `note` (see each file's header).

Cup pairings are drawn round by round and never modelled as fixtures, so a `CupSchedule` records only *when*
each entered team's round falls, on the base assumption that every team is
still alive through the final. Home/away is resolved per round too, since
who the opponent is doesn't change which side of the tie an entered team is
on: away for each team's first three rounds (an Eliteserien/Toppserien side
is assumed to draw and travel to a lower-division opponent), then
alternating from the fourth round on, except the final, always at neutral
ground (Ullevål stadion) — see `_venue_type` in `cup_schedule.py`. Once a draw
is made, a round's `ties` name the opponent (`possible_opponents` for the winner
of a tie still to be played), the side and, where it is not the usual one, the
ground; `draw_date` says when a draw still to come is made (#275). A tie changes
no date, but a home one takes its ground (see "Home ties take the ground"
below). A club knocked out of a cup gets no entry for the later rounds. A season lists which competitions of each
kind it holds under `competitions` (leagues) and `cup_competitions` (cups)
respectively; the two are kept separate because only the former is fed to
the round-robin/solver pipeline — a cup is resolved once, up front, and the
league solver treats the result as fixed input. `CommitmentConflict` (cup source) then keeps league fixtures at least `min_rest_days` full
rest days clear of each team's own resolved cup dates; CP-SAT additionally excludes a
conflicting date from a fixture's candidate set outright, rather than
modelling it as a constraint to satisfy after the fact, since its fixtures
each have a small, fixed candidate window around a round anchor and would
otherwise have no way to route around a conflict discovered too late.

### Round slots (Stage 2/3)

Each league's rounds are planned into typed slots before any match is dated
(`terminliste/model/slots.py`, `terminliste/slot_planner.py`, #6): a `weekend`
slot spans Fri-Mon, and `holiday` / `midweek` slots are single days declared
under `extra_round_slots` in the season file (Easter Monday, Ascension Day,
Whit Monday, plus placeholder midweeks). Blackouts, the World Cup break and
FIFA windows remove slots per league; a weekend holding a cup day of the
league's gender is dropped. A small exact DP then picks one slot per round:
a full-round requirement date must be covered, a clash (a team with a hard
cup or UEFA commitment too close to the slot's default day) costs far more than
anything else, so the plan is clear wherever a clear slot exists and
otherwise takes the least-clashing one and warns, and the rest spreads rounds
evenly over the weeks that can host one. A slot's default day is the day
fewest teams clash on, nearest the league's preferred weekday. The solvers
take their round anchors from the plan; `validate` and the report list slots
against rounds and the size of the search space, and `validate` fails when a
league has fewer usable slots than rounds. Days a neighbouring round would leave short of
`min_rest_days` for the whole league (a Monday before a midweek round) are
dropped from the slot.

A competition file can also declare (#15): `phases` (regular, optional split)
and `playoff_rounds`, whose dates are reserved in the frame and never used by
a regular round (the report's "Play-off weeks" lists them); `fixed_round_dates`
(1-based round to date, e.g. fixed by TV), which puts that round in the slot
holding the date with every match on it; and `day_quota` (most matches of one
round per weekday, e.g. Saturday 2 / Sunday 5 / Monday 1), enforced by the
greedy placer, local-search `shift_day` and `round_day_quota`. The final round
and fixed rounds are single-date and exempt from the quota. `format_source`
cites where the format was confirmed.

### Day within the slot (Stage 4)

A match's date is always one of its round's slot days (#7); the slot stays
attached to the round for the whole search. Greedy placement picks each
match's day inside its slot: the default day unless a UEFA leg, cup date,
shared venue or dual-club home clash makes another day cheaper, so a Thursday
leg pushes a team to Sunday/Monday and a Tuesday/Wednesday leg to
Saturday/Sunday through the rest rule. Local search has six moves: shift a
match to another day of its slot, swap two rounds' slots within a leg, flip
both meetings of a pair, swap two teams' labels, and two partial moves that
change who meets whom in which round: exchange the rounds of one closed loop
of two rounds' matches, or of one chain of two teams' shared opponents
(matches keep their teams and orientation, so every pair still meets once per
leg). Half the restarts start from a random round-robin draw instead of the
circle-method one, because on the circle draw a 12-team league has no partial
move to make. `operator_base_weights` (a zero switches a move off; the team swap is at 0 by default, as
it did not pay on the 2026 season, #148) and
`random_draw_share` are in `LocalSearchSettings`, as is `pattern_start` (default false:
turns on the joint starting draw, #122; `CpSatSettings` has it too). Proposals that would put a
team on a blackout, cup or UEFA date, or break rest, are dropped before the
scorer runs. CP-SAT's candidate dates per fixture are the slot's allowed days.
Solvers place matches only on their slot's days; `match_window_days` does not
widen the search. A hard fixed requirement dated outside every slot is the one
exception, and is reported as a warning.

### Moved matches

A match is **moved** when it is played outside its round's slot: postponed,
brought forward, or part of a round played out of order (a later round that is
merely pushed back, keeping its place in the order, is not) (#186). `Match.moved` says so
and `Match.round_index` stays the original round. It is never inferred from a
date: a schedule file says so (`moved` column or key, which `generate`'s JSON
writes back), or a baseline sidecar lists the match under `rearranged_matches`.
What the hard rules make of it:

- `leg_ordering` and the leg order a fallback must respect leave its date out,
  so it counts in its original round. Legs of a pair with a moved match are
  numbered by original round, when the file gives rounds.
- `reserve_date_unused` allows it on a reserve date.
- `blackout_dates` makes no exception. FIFA windows are blocked from the first
  day, since players must be released by that Monday morning (#131).

A re-plan keeps a moved match on its date and ignores that date when working
out its round's slot, unless the whole round moved. No search move touches a
moved match.

### Second-half round order

Every first meeting is played before any second meeting (`leg_ordering`), and a
second meeting reverses the first's home and away. The second half need not
repeat the first half's round order (#185). The generated draw starts mirrored;
what each backend does with it:

| `--solver` | second-half round order |
|---|---|
| `local` | free: rounds are reordered, and pairings moved between rounds, within each half |
| `cpsat` | mirrored: the model keeps the round order of the draw |
| `local+cpsat` | the annealed one: CP-SAT keeps the round order of the schedule it starts from |
| `alns` | the annealed one: its repairs never move rounds |

A round's number names its pairings, not its place in the calendar, so after a
reorder round numbers are not necessarily in date order.

### European qualifying cascade

Issues espenhk/espenhk-hobby-projects#29, espenhk/espenhk-hobby-projects#30, espenhk/espenhk-hobby-projects#32: the Champions/Europa/Conference League qualifying
rounds Norway's Eliteserien clubs enter (`format: european`, `movable:
false`) resolve differently from a domestic cup round, for three reasons a
cup doesn't have. First, not every listed team enters every round —
2026-27's Champions League runner-up (Bodø/Glimt) enters the third
qualifying round while the champion (Viking) enters straight at the
play-off round — so each round declares its own `ties` rather than
inheriting the whole competition's team list (`EuropeanRound.entrants` is
the plain team-id list derived from it). Second, a round is *two* legs, not
one date or window covering both — `first_leg`/`second_leg`, each its own
`EuropeanLeg` (the same forced-date-XOR-window shape `CupRound` uses,
factored out as `_DateSpec` so both share it). Third, and the reason for
issue espenhk/espenhk-hobby-projects#29's cascade and issue espenhk/espenhk-hobby-projects#32's conditional fixtures: a leg's opponent
is often known well ahead of the tie (`EuropeanTie.opponent`), but whether
a team is still in *this* round at all — rather than having lost the one
before and dropped into a different UEFA competition's equivalent round —
often isn't.

A tie whose draw is still to come lists who it can give (`possible_opponents`,
shown as "AGF or Ajax"). `second_leg_opponent`, `first_leg_date` and
`second_leg_date` cover the last two league-phase matchdays, which have two
opponents and are spread over a window's days (#268). Every view marks a
European entry "if they advance" when the team may not reach it; an unmarked one is
played (#278).

Modelling a round as two separate legs rather than one span covering both
is what makes a normal European week actually schedulable: a club can
legitimately play Thursday (a leg) – Sunday (a league match) – Thursday
(the next leg), and blocking only each leg's own date (plus
`min_rest_days`) leaves that Sunday free, where blocking the whole span
between the legs would rule it out by construction — the mistake an
earlier version of this feature made, and that Thu-Sun-Thu week is common
once a club is through to a second continental round.

`terminliste/rounds/european_schedule.py` doesn't guess which branch of the
cascade is real. `resolve_all_legs` first resolves every declared round's
two legs to actual dates — a `forced_date` honoured exactly, a window
resolved to its earliest non-blackout day, the same idea as
`rounds/cup_schedule.py`'s own resolution, just with no round-to-round
ordering to derive since each `EuropeanRound`'s dates come from real,
independently-sourced UEFA scheduling data rather than being inferred from
where the previous round landed. Then, starting from a team's entry round,
`resolve_team_tree` builds an outcome tree from there — the next round in the
same competition if the team wins (implicit: no pointer needed, just
listed as that round's own entrant too), and on a loss whatever
`drop_to_competition`/`drop_to_round` or `on_loss_main` names, else the run
ends. Each round's two legs become `Commitment`s; `CommitmentConflict`
(`scoring/hard.py`) checks them as point-date-plus-`min_rest_days`, not a
range.

Resolving a real result is a data edit, not a re-model: once a tie is
decided, delete the `EuropeanRound` on the branch not taken (or turn a
leg's window into a `forced_date` once UEFA confirms it) and regenerate —
issue espenhk/espenhk-hobby-projects#32's "harder case" (a conditional fixture whose date, once
triggered, is fixed and non-reschedulable, forcing other fixtures to move)
needs no new mechanism beyond `forced_date` and a normal solver re-run. See
`data/competitions/champions_league_2026.yml`, `europa_league_2026.yml` and
`conference_league_2026.yml` for the real 2026-27 entrants, dates and (where
UEFA has confirmed them) opponents and home/away — Champions League is
modelled end to end; Europa League's third-qualifying-round-to-Conference-
League-play-off hop is the one cascade wired between two competitions on
real data, demonstrating the mechanism, while every other branch that ends
in a competition's league phase (out of this project's scope, which stops
at qualifying) is intentionally left without a `drop_to_*` — see those
files' headers for exactly which hops are wired and why the rest are a
documented gap. European rounds also show up in the generated report
(`_european_views`/`_european_entries` in `report/render.py`, mirroring the
cup pair): the real opponent where UEFA has named one, "TBD" where the tie
is still conditional. A written plan for all of this lives in
`docs/european_qualifiers_plan.md`.

The women's competitions (`womens_champions_league_2026.yml`, `womens_europa_cup_2026.yml`, #14)
use the same schema with `gender: women`: Brann and Vålerenga enter UWCL qualifying
round 2 (a mini-tournament, so both legs are its two match days), Rosenborg enter the
Women's Europa Cup first qualifying round, and a loss drops into the Europa Cup. Their
UEFA weeks are scoped to the Toppserien clubs involved. Both files are `verified: false`.

### Elimination-aware commitments (#8)

Real clubs plan for elimination: a cup tie or European round only blocks the
league calendar once the club is actually in it, and a nearby slot is kept to
move a match to if it advances. The model follows that.

Per team, `rounds/outcome_tree.py` builds a DAG of the rounds it may play —
nodes `(competition, round)` with a win and a loss edge. A loss drops to
another competition's round (`drop_to_*`), goes to a main tournament's league
phase (`on_loss_main`; `on_win_main` for a win) or ends the run. Each node gets
`reached_probability`, summed over the routes into it: from
`EuropeanTie.win_probability` (default 0.5), `CupRound.advance_probability`
(0.85 for the early rounds against lower divisions in the shipped cup files)
and `Competition.advance_probability` (default 0.5) for everything else,
including main-tournament stages. A tie marked `reached: true` (or a team in
`CupRound.reached_teams`) is certain, and so is every round before it. A tie with
`entry_probability` below 1 is a place the team does not have yet, such as the cup winner's
(#192), settled on `entry_decided`: a dateless node ahead of the round leads to it, or to
`otherwise_competition` / `otherwise_round`. Results already played go in the season's `known_outcomes`, in the format of
`--outcomes`, which adds to it.

The tree yields one `Commitment(team_id, date, min_rest_days, label, source,
node_id, reached_probability, exclusive_with, hard)` per cup round or UEFA leg.
`exclusive_with` names the nodes that can never be played in the same scenario
as this one: Lillestrøm's Europa League and Conference League league phases, or
Tromsø's Europa League and Conference League play-offs. A commitment is `hard`
when its probability reaches `Season.contingency_policy.hard_threshold`. The
default 1.0 plans for elimination: only entry rounds and rounds already reached
block the calendar. Over the Eliteserien window that took the clubs' blocked
team-days from 655 (every cup round and every UEFA leg hard) to 124 — Bodø/Glimt,
Brann and Tromsø 15 each, Lillestrøm and Viking 12, the other eleven clubs 5.

Two commitments that can never both be played are never both hard: if a low
threshold would make them so, the likelier one stays hard (ties go to the
lower node id), the other becomes contingent, and `validate` and the report
warn. `validate` also prints the active threshold. The former
`solver_commitments` opt-out is gone: it existed to keep every later cup round
out of the solver because they were all hard, and with only entry rounds hard
(Round 4, women's Round 2) the spring-2026 cups bind probabilistically and no
longer need an exemption.

Everything reads the one `CommitmentSet` held by `SeasonFrame.commitments` and
`SolveRequest.commitments`: the slot planner (a cup weekend only removes a
league slot when it is hard for someone), greedy placement and round pinning,
local search's move filter, CP-SAT's candidate domains, `CommitmentConflict`
(hard, ids `cup_round_conflict` and `european_commitment_conflict`) and
the contingency rules below. CP-SAT carries a probability-weighted rest
penalty in its Level 2 objective, a precomputed linear term per candidate day.

#### Fallbacks and reserve dates

A league match within rest distance of a contingent commitment is *exposed*:
if that cup or UEFA round is reached, the match has to move. `ContingencyPlanner`
(`terminliste/contingency.py`) gives every exposed match one `Fallback`
(date, venue, kickoff, trigger nodes, kind) and the result is a
`ContingencyPlan` on each `Candidate`, written to the JSON as
`contingency_plan`. The planner is deterministic and runs inside every
evaluation, so there is no separate search move: the base plan simply scores
badly until each exposed match has a place to go. Kinds are tried in the
order of `contingency_policy.fallback_kinds`: another day of the match's own
Fri-Mon weekend, or of its Tuesday-Thursday for a midweek match (`same_slot`),
a `Season.reserve_dates` midweek (`reserve_date`), or the next Saturday or
Sunday (`next_free_slot`). A
`same_slot` fallback may go earlier within the weekend; the other kinds go
forward only, within `max_fallback_days` after the base date.

Each fallback has a **decision day** (`decided`, #280): the last leg of the round
leading to its trigger (the latest, with several triggers or rounds; where UEFA
gives two days for a second leg, the later one), as for a re-plan. A European
place not yet secured is decided on its tie's `entry_decided` (the cup final).
A fallback date on or before it is not valid, and a date less than
`reschedule_min_notice_days` (7) after it is valid only when it moves the match
one day. A trigger nothing dates sets no limit. Among valid dates, those clear of every cup or European date either team
may still reach together with the trigger come first; then a one-day move; then
the most notice, counted up to `reschedule_full_notice_days` (28); then the
order of kinds above, nearest first. When no valid date is clear, the one least
likely to be too close to such a date (teams counted as
independent), kept on the fallback as `residual_risk` (#262).
`expected_disruption` prices that share of the move as if there were no
fallback. A date a team is sure to play around in one branch or another (two
league phases, say; "sure" as `hard_threshold` has it) is not valid at all, so
`contingency_coverage` fails it; a round that is only possible never fails a
date. A fallback must be valid in the
scenario where its trigger is reached: rest against the team's other matches
and hard commitments, plus every commitment that can come along with the
trigger, one match per day, blackouts, venue booking, a dual club's home
clash and leg order (moved matches aside). Like the slot planner it keeps off
play-off reservations and hard cup weekends, and within `day_quota` (#92). Final-round matches and matches pinned by a hard
requirement get no fallback. Reserve dates are kept free of league fixtures
(`reserve_date_unused`, and the calendar never offers them), each hosts at most
`capacity` displaced matches, and a cup round counts at most half its alive
teams, since top-flight sides can meet in it.

Rules: `contingency_coverage` (hard) every exposed match has a valid fallback;
`contingency_collision` (hard) two fallbacks share a team, venue or club date
only if their triggers can never both happen (one team's Europa League and
Conference League play-offs can share; two teams' independent wins cannot);
`expected_disruption` (soft, weight 3.0 x probability x move cost) steers the
base plan away from likely moves; it charges by the kind of move, and nothing
for the days moved (`contingency_policy.move_day_cost`, 0), since a later date
gives travelling fans longer to rebook. `move_notice` (soft, up to
`contingency_policy.move_notice_weight`, 10, times the move's probability)
charges for missing notice: all of it at 7 days, none at 28 or for a one-day
move, so a match that never has to move is never worse off. Cup and European ties are never moved: NFF and UEFA date them and the season
data keeps each competition's rounds in order, so only league matches get
fallbacks, with no limit on where the order of league rounds puts them. The slot planner also penalises a round slot
that more than three teams share with a contingent commitment, since those
matches cannot all be covered. CP-SAT models the fallbacks (`solvers/coverage.py`,
#120): Level 2 picks a fallback date for every exposed match along with its match
day, under the planner's validity checks, rest and grounds of the other matches
included, and Level 1 charges a slot that would leave a match no date whatever the
others do. Level 2 first minimises the matches left without one, which takes well
under a second, then optimises with that number as a ceiling; a slot choice proven
to lose some is not optimised at all: the few rounds to blame are learned as a
conflict and Level 1 re-solves. The planner still has the last word: CP-SAT runs it
on each Level 2 result, bans the days of matches left uncovered and re-solves, and
if repairs still leave matches uncovered it cuts that Level 1 slot choice for their
rounds, within the pass (#53). A schedule can still fail coverage if the budget or
`max_covering_retries` runs out first; an option breaking a hard rule is left out
when another keeps them all. A re-plan and the hinted passes of `local+cpsat` do not
model fallbacks.

#### Moving the match between two European legs (#193)

The schedule assumes a league match between the legs of a two-legged qualifying
or play-off tie is played there. `generate` also works out, for each finished
option, where that one match could go instead (`terminliste/alternatives.py`):
both teams move, the rest of the round stays, and the match counts as moved.
Candidates are any earlier or later date in the league's window on a Fri-Mon
day, a declared holiday or midweek slot, a reserve date, or a Tuesday-Thursday
inside `Season.move_midweeks` (April and May, where NFF brings such matches
forward), never between the legs of a tie either team may play or
within rest of one. A date must pass the fallback validity check above, leg
order aside since a moved match counts in its original round, and
break no hard rule under the full scorer; the one losing least soft score wins.
A date is also held to the notice a planned fallback gets (#280): after the day
the tie is decided, the last one with several ties around the match, and at
least 7 days after it unless it moves the match one day.
The schedule itself is not changed.

Each option's `move_alternatives` in the JSON has one entry per team, tie and
match between its legs:

- `match` (key), `competition`, `round`, `home`, `away`, `from`, `venue`,
  `kickoff_time`
- `tie`: `team`, `competition`, `node`, `name`, `first_leg`, `second_leg`,
  `probability`
- `to`: the new date, or null with `reason` saying why none is valid
- `delta`: `total` and `rules`, the soft-score change of this move alone
- `collides_with`: other moves (`match`) that cannot be made together with this
  one, and the hard `rules` both would break

Entries with the same `match` are one move seen from several ties. Deltas of
several moves need not add up. `cli.py explain` lists them.

The report lists the same matches in each option, with a checkbox per match
(#194), and puts a "Move to" button on every match with another date, the
contingency fallbacks included (#267; their score changes are worked out by
re-scoring at build time). A move shows in every view and in the CSV and calendar
export, adds the stored deltas to the score and rule figures, and leaves a "moved
from here" entry with "Move back". A moved match drops the badges of its old date.
A European move that collides with another is disabled; with two or more moves the
score is marked approximate. Moves are kept on the device and in the page link.
Other badges, headline numbers, fairness, the club scorecard and the option
comparison still describe the generated schedule.

#### Scenario evaluation (#10)

`terminliste/scenarios.py` checks the base plan *together with* its moves. An
outcome is the set of outcome-tree nodes some elimination results make real
(`OutcomeTree.paths()`); trees are treated as independent, so a cup round two
top-flight sides could meet in is slightly optimistic. For each outcome the
evaluator moves every match whose fallback a played node triggers, makes the
played commitments hard and re-scores with the full rule set (minus
`reserve_date_unused`, since fallbacks may use reserve dates). Few outcomes are
enumerated and weighted by probability; more than `N` are sampled with a seeded
RNG. A deterministic worst case plays, in every tree, the run displacing the
most matches. Run it with `python cli.py generate --scenarios N` or
`python cli.py explain schedules/2026.json --scenarios N`; the report then
shows the share of feasible outcomes, expected and maximum moves and the rules
failing most often, and the JSON gains a `robustness` object per option. The
report always lists the moves grouped by trigger and marks, on the calendar,
the days a team plays only if it advances. Robustness is a report, not part of
the search objective. `scripts/publish_web.py` passes `--scenarios 200`.

#### Re-planning mid-season (#13)

A fixture list is revised as results arrive, but a match already played or
announced must not move. `generate --from-schedule FILE` revises an existing
schedule instead of starting fresh: a previous `generate`'s JSON (`--from-option
"Option 2"` picks an option, the first by default), or a CSV/JSON in the
`score` format with a `round` column added. `leg`, `kickoff_time`, `locked` and
`moved` columns are read when present. The file must be a complete season of the
season's leagues, since the fixtures it names (round, leg, who is at home) are
reused as they are.

- `--freeze-before DATE` freezes every match strictly before `DATE`; a row
  with `locked: true` is frozen wherever it falls (the output JSON writes the
  flag back, so a later revision keeps it). Frozen matches keep their date,
  venue, kickoff time and home side (a `moved` match is frozen too), and the CLI refuses to write a result in
  which one differs. A round keeps the slot its matches sit in, so a round the
  freeze date cuts through keeps its days, but its open matches may not take
  one before `DATE`.
- `--outcomes FILE` folds known results into the outcome trees
  (`rounds/known_outcomes.py`): YAML of `team -> competition -> round -> won |
  lost | reached`, e.g. `brann_m: {conference_league_2026: {q3: lost}}`.
  `lost` ends the branch (the commitments after it go), `won` and `reached`
  make the round, and the ones before it, certain, so they turn hard. It also
  works without `--from-schedule`, to plan a season knowing them.
- With `--outcomes`, only matches involving a team whose commitments the
  results changed (a round ruled out, or made certain) may move; every other
  open match stays on its date, in both solvers. Without it, every open match
  is free but `schedule_stability` discourages moving it. The result is written
  to `--out` as usual, and the command refuses an `--out` that would overwrite
  the `--from-schedule` file.
- Commitments whose rest days end before `DATE` are dropped, and a frozen match
  is never given a fallback date; a fallback is never planned for a day before
  `DATE`.
- The local solver starts from the schedule being revised and moves only open
  matches within their slot (`shift_day`, and `flip_orientation` for a pair
  with both legs open; `swap_rounds`, `swap_teams` and the two partial moves are off); CP-SAT keeps
  the rounds and orientation too and solves the match days with frozen ones
  fixed, so it returns one option. The soft `schedule_stability` rule
  (`-10` per fixture off its old date, only present in a re-plan) keeps what the
  new frame does not touch where it was.
- A result can leave a match that no day of its slot satisfies: too close to a
  cup or European date (`cup_round_conflict`, `european_commitment_conflict`),
  or with no valid fallback (`contingency_coverage`). The local and `alns`
  solvers then move that one match out of the slot. `contingency_collision` is
  outcome-dependent too but needs no move of its own: the planner leaves a match
  uncovered sooner than give it a clashing fallback. A date must lift a
  violation and break no other hard rule, and is picked like this (#220, #245):
  - The **decision day** is the day it is known whether the match has to move:
    the `--freeze-before` date when the round forcing it is already certain.
    Otherwise it is the last leg of the round leading to that one (the latest of
    them, with several), and never before `--freeze-before`, which is also the
    day when nothing earlier in the outcome tree dates it. Draw dates are not in
    the data.
  - A date at most **one day** from the published one comes first whenever it is
    valid and falls after the decision day, however short the notice.
  - Otherwise the date is at least **7 days** after the decision day, and dates
    (weekends, reserve dates, extra slots and "NFF move" midweeks) are ranked by
    soft score plus a **notice bonus**, so travelling fans can plan: nothing at
    7 days, rising evenly to 20 points at 28 days. Ties go to the date nearest
    the old one. The three numbers are `reschedule_*` in `contingency_policy`.
  - With no such date the violation stays and the run says why. A repaired match
    is moved now, not held as a fallback, comes out marked `moved`, and a later
    revision keeps it there.
- The CLI, the report ("Changes since the input schedule") and the JSON
  (`replan`) list the matches moved (from, to), the contingent rounds the results
  made certain or ruled out, and the number of fallback dates before and after.
  They are measured against the season's frame without `--outcomes`, so a
  second revision lists everything settled since the season began.

A frozen match that breaks a hard rule under the new frame (an announced match
a now-certain UEFA leg crowds) cannot be repaired; it stays and the rule shows
as violated.

### Main tournaments (Champions/Europa/Conference League)

Issue espenhk/espenhk-hobby-projects#79 lifts the "qualifying only" boundary above for the three UEFA
competitions' *main* tournaments — league phase plus knockout rounds —
modelled as their own `Competition` entries (`champions_league_main_2026.yml`
and friends), separate from the qualifying ones: `is_main_tournament: true`,
`league_phase_matchdays` (a single date per matchday, like a `CupRound`, not
two legs — the whole league phase plays across shared matchdays) and
`knockout_rounds` (`MainTournamentRound`: two legs like a qualifying round,
except the final, whose `second_leg` is omitted and whose `venue_name` names
a venue fixed years in advance and almost always outside Norway — freeform
text rather than a `Venue.id` reference, since `world.venues` only models
Norwegian grounds).

A main tournament has no static `teams` list: who plays it is wired from the
qualifying rounds by `on_win_main` / `on_loss_main` (#8). Champions League
Q3 and play-off losers go to the Europa League league phase, a Europa League
play-off win goes to the Europa League and its loss to the Conference League,
a Conference League play-off win goes to the Conference League. Every route
is a branch of the team's outcome tree (see "Elimination-aware commitments"),
so a team is only ever blocked for a league phase it is actually on the way
to, and two league phases it can never both play are marked exclusive.

**A tight August (issue espenhk/espenhk-hobby-projects#95).** Bodø/Glimt's and Viking's Champions League
qualifying calendar (`champions_league_2026.yml`: Q3 legs 4/5 and 11 August,
play-off legs 18/19 and 25/26 August) blocks a ±2-day window around each date
and leaves open gaps of one or two days across most of August, too narrow for
weekly Eliteserien play on fixed round dates. `solvers/cpsat.py` handles it by
letting rounds move between slots (Level 1) so those clubs' qualifying weeks
fall in slots where they need not play, then picking match days inside each
slot (Level 2). `min_rest_days` stays a hard rule; `--relax-min-rest` turns
it into a penalised term for Level 2 only, never the slot spacing between
rounds. Level 2 reaching a proven dead end cuts that Level 1 choice and
re-solves (at most 6 times); a Level 2 timeout is reported as a timeout, not
as infeasibility.

`resolve_main_stages` (`rounds/european_schedule.py`) resolves each main
tournament's dates once: the league phase as one stage holding every matchday,
then each knockout round. Teams reach those stages through the outcome tree.
The one genuinely new piece of resolution logic is matchday-aware date
selection: `resolve_leg_date` resolves a window to the first occurrence of the
competition's `matchday_weekdays`, in preference order (falling back to the
plain earliest day when the window doesn't contain one). Champions League plays
Tuesday/Wednesday and Europa/Conference League Thursday, qualifying and main
tournament alike (espenhk/espenhk-hobby-projects#112).

The resolved legs form the season frame's UEFA weeks (`terminliste/frame.py`):
one `uefa_week` entry per leg, listing every team that might play it and
the subset for whom it is hard. `cli.py validate` prints them. Which dates
are hard is defined once, by `Commitment.hard`, and the greedy placer, CP-SAT's
candidate domains, round pinning, the slot planner and the hard/soft rules all
read it, so the solvers agree. Both prune candidate dates that clash with a hard commitment up front (greedy through `_COMMITMENT_CONFLICT`, CP-SAT through `_commitment_clear`).

Because main tournament competitions are `movable: false` and resolved
before the domestic solver ever runs (same as qualifying), "European games
should be placed first, and specific dates shouldn't move" falls out of the
existing architecture for free rather than needing new placement-order code.

**Report display.** `report/render.py`'s `_european_views`/`_european_entries`
only know how to read a competition's `european_rounds` — a main tournament
has none, since its dates live in `league_phase_matchdays`/`knockout_rounds`
instead. Rather than teach those two functions a second shape,
`build_main_tournament_rounds_for_display` (`rounds/european_schedule.py`)
adapts a main tournament into the same `EuropeanRound`/`ResolvedLegs` shape
`resolve_all_legs` already produces for qualifying — every reachable team
becomes a synthetic `EuropeanTie` (opponent "TBD", `home_leg` unset, since
pairings this far ahead genuinely aren't known) — and `cli.py`'s
`_european_report_data` swaps in a display-only copy of the competition
(`Competition.model_copy(update={"european_rounds": ...})`, which doesn't
re-validate) carrying that adapted round list. The rendering code itself
needed no changes at all beyond one label branch (`is_main_tournament` in
the by-competition card's summary text) and folding a knockout round's
`venue_name` into its displayed `note`, since neither `_european_venue_type`
nor `_european_venue_label` distinguish a synthetic tie's ground from a
real one's — both read "unknown"/"not yet confirmed" for every main
tournament fixture, which is honest but doesn't call out a final's actual,
known venue on its own fixture rows the way the round-level note does.

## Constraints implemented

`python cli.py rules [--season N]` lists every rule with its configured values, the season's
dates to avoid and required fixtures, and the fixed values in the code; the report has the same
list in a "Rules and their values" dialog, opened from a corner button or a rule's name. Both come from
`terminliste/scoring/rule_list.py`, which reads the loaded data and the constraint registry.
`terminliste/scoring/origins.py` says which values are NFF/FIFA requirements or the owner's
choice (per [docs/nff-scheduling-rules.md](docs/nff-scheduling-rules.md)); everything else is a
project default. A new rule is listed once it has a name and description in `registry.py`; a soft
rule also needs a sentence saying what it earns or costs in `EFFECTS` (a test fails without one),
and any value other than its weight needs a branch in `rule_lines`, both in `rule_list.py`.

**Hard** (`terminliste/scoring/hard.py`) — a schedule with any of these
present is not feasible, full stop:
`min_rest_days`, `blackout_dates`, `venue_double_booking` (one match per ground
per day, a certain home cup or European tie counting as one, #277), `club_home_clash`,
`leg_ordering`, `fixed_requirement`, `one_match_per_team_per_day`,
`main_day_layout` (the main-day kickoffs above, #249),
`cup_round_conflict`, `european_commitment_conflict` (a team's league
matches stay clear of its resolved UEFA qualifying leg dates — see
"European qualifying cascade" above), `final_round_same_slot` (every league's final round
shares one date and kickoff time — `Competition.final_round_kickoff_time`,
enforced by pinning the round's fixtures to one candidate date up front in
both solver backends, see `solvers/greedy.py::resolve_round_pins`),
`full_round_on_date` (every team in a competition has a match on a named
date — `Season.full_round_requirements`; May 16 in Eliteserien),
`fixed_round_dates` (a round whose date TV has fixed is played entirely on
that date — `Competition.fixed_round_dates`), `round_day_quota` (no weekday
hosts more matches of one round than `Competition.day_quota` allows),
`reserve_date_unused` (no league fixture on a `Season.reserve_dates` day unless
it was moved there; those stay free for fallbacks), and the two fallback-plan rules, in force
when any cup or UEFA commitment is contingent — `contingency_coverage` (every
match a possible later round could displace has a valid fallback date) and
`contingency_collision` (two fallbacks share a team, venue or club date only
if their triggers can never both happen); see "Elimination-aware
commitments" above.

**Soft** (`terminliste/scoring/soft.py`) — scored, signed (reward positive,
penalty negative), and shown ranked in the report:
`preferred_weekday`, `consecutive_home_days`, `consecutive_away_days` (scaled
by travel time, capped at an 8h default), `home_away_breaks`,
`home_away_balance`, `season_start_finish` (a team should not open with two
home or two away matches, nor open and close the season on the same side;
`Season.start_finish_exemptions` excuses a team, with a reason),
`rematch_gap` (two teams should be at least `min_rematch_gap_rounds` rounds, 4 by
default, apart between meetings, counted in the order the rounds are played, not by
round number; a match moved on its own counts where the rest of its round is played; each round short is penalised, and a small reward grows with the
distance above the minimum up to one leg's length, at most `rematch_gap_reward`
per pair; dropped for a schedule whose rounds are unknown),
`rest_comfort`, `soft_venue_preference`,
`home_between_european_legs` (a home league match between the legs of a
two-legged UEFA qualifying or play-off tie, scaled by the chance the tie is
played; a round's `stage` excludes mini-tournaments and main-tournament
knockouts; our own preference, not an NFF rule),
`grass_away_round_one` (grass-pitch clubs reward playing away in round 1),
`grass_season_edge` (grass-venue home matches outside mid-April to mid-November,
shifted by latitude),
`off_day_layout` (a small bonus for a round with exactly its off-day matches,
one on each — Friday and Monday in Eliteserien, Friday and Sunday in Toppserien;
`preferred_weekday` counts up to two such matches a round as on the main day, #249),
`kickoffs_apart` (the two leagues' kickoffs on a day less than
`kickoffs_apart_minutes` apart, 120, cost `weights.kickoffs_apart` per pair of
matches, at most `kickoffs_apart_daily_cap` points a day; matches without a
kickoff time are ignored, #247),
`late_kickoff_long_travel` (penalises a late Sunday kickoff for an away team
with a long trip home by road — `long_travel_hours` in each competition's YAML,
4h in both leagues; `late_from` is tunable in code),
`rivalry_fixture_on_date` (a fixed annual pairing, home side alternating by
year — `Season.rivalry_fixtures`; Bodø/Glimt vs Tromsø IL on May 16),
`higher_risk_match_day` (a configured higher-risk fixture on a weekday it
should avoid, e.g. on police advice — `Season.higher_risk_matches`, both ways
unless it says otherwise; Lillestrøm v Rosenborg off Saturdays, #246),
`schedule_stability` (only in a re-plan, #13: a fixture off the date it had in
the schedule being revised), `expected_disruption` (the expected cost of the
fallback moves, weighted by the chance each cup or UEFA round is reached),
`move_notice` (the cost of fallbacks known less than full notice before the new date, weighted by
the same chance, #280),
and `fixed_requirement_preferred` (a `Season.fixed_requirements` entry with
`hard: false`: the named team should be at home on the named date).

Kickoff time itself isn't a search variable the way date and venue are —
`rounds/kickoff.py::assign_kickoff_times` fills in `Match.kickoff_time` once
a schedule's dates are fixed:

- the final round gets its competition's one shared time;
- a match an explicit `FixedRequirement.kickoff_time` names (Tromsø's Midnight
  Sun Match) gets that;
- a round's matches on the league's preferred weekday (Sunday in Eliteserien,
  Saturday in Toppserien) get the main-day shape of `round_layout` in the
  competition's YAML: an early, a main and a late time, 14:30, 17:00 and 19:15
  in Eliteserien and 13:00, 14:00 and 16:00 in Toppserien. One match plays at
  the main time, two at the early and main ones; with three or more exactly one
  is at the late time, one at the early and the rest at the main one. The late
  time goes to the match with the shortest road home for the away team, the
  early one to the longest (#249);
- off-day matches kick off at the time `round_layout.off_days` gives that day
  (19:00, except Toppserien's Sunday match at 12:00);
- everything else gets one of `Competition.kickoff_slots`, chosen
  deterministically per fixture, another slot than the hashed one when that
  keeps it further from the other league's kickoffs that day (#247).

The hard rule `main_day_layout` checks the shape on any schedule: at least one
match at the early time, exactly one at the late time and, from four matches,
more at the main time than at the early one (three are one of each). Outside it: matches on other days (midweek rounds, off-day and
moved matches, 16 May when it is not the main day), matches with a set kickoff,
the final round, and in a re-plan a day with an announced match. A day where any
match has no kickoff, as in a partly published list, is not judged.

Nothing searches over kickoff choice, so `late_kickoff_long_travel` and
`kickoffs_apart` are shaped only by the assignment above — same kind of known
gap as CP-SAT's `home_away_breaks` handling below, not something to be surprised
by in a generated schedule.

**What CP-SAT optimises** (`--solver cpsat`). Soft rules in its objective:
`preferred_weekday`, `consecutive_home_days`, `home_away_breaks`,
`home_away_balance`, `season_start_finish`, `rest_comfort`,
`soft_venue_preference`, `home_between_european_legs`,
`grass_away_round_one`, `grass_season_edge`, `fixed_requirement_preferred`,
`rivalry_fixture_on_date`, `higher_risk_match_day`, `off_day_layout` and the free
off-day matches of `preferred_weekday`, `expected_disruption` (steering away from days near a
commitment a team only maybe reaches; see above for the fallbacks themselves)
and, in a re-plan, `schedule_stability`. At Level 1 `grass_season_edge` is priced
on each slot's kindest day; Level 2 prices the actual day. Not modelled:
`consecutive_away_days` (its value depends on the travel time between the two
away venues, a product of both matches' opponents and days),
`late_kickoff_long_travel` and `kickoffs_apart` (kickoff times are assigned after
dates are fixed); `main_day_layout` needs no modelling, as the assignment always meets it. `rematch_gap` is not priced either: CP-SAT keeps the round order its
pairings come with and ALNS never moves a round's slot, so neither can change it (in
`local+cpsat` the order is the annealed one, which the rule reads the same way). The solver is not guaranteed optimal: it stops on a time limit,
and the Level 1 gap is often wide on a full season.

Run `python cli.py score <file> --season 2026` on any schedule to see every
rule's contribution, with named examples for anything that fired.

## Baselines

A score is only meaningful against something. `baselines/` keeps the real,
published fixture lists in-tree — each as a CSV plus a provenance sidecar
saying where it came from, when, and whether anyone has verified it — and
`scripts/refresh_baselines.py` re-scores them through the same constraint
registry the solver uses, writing a committed JSON + Markdown report per
baseline.

```bash
python scripts/refresh_baselines.py           # rewrite baselines/reports/, every season
python scripts/refresh_baselines.py --check    # non-zero exit if stale
```

Re-run it after any change that could move the number — a new constraint, a
re-weighted old one, a correction to `data/` — and commit the report diff
with the change. That diff is the artefact worth having: it says in points
what the edit did to a schedule nobody made up. `tests/integration/test_baselines.py`
fails if the committed reports are stale, so this cannot be forgotten
quietly.

Two are committed, both leagues in full: the played 2026 season and NFF's
published 2027 lists. Where the 2027 list names no day, the row is marked
`provisional` and put on the league's preferred weekday, and its report says how
much of each day-level rule rests on those assumed days. A baseline is a
comparison for our own plan, never planning input. `baselines/README.md` has the
rules for reading one; `baselines/SOURCING_FIXTURES.md` and
`scripts/fetch_real_schedule.py` cover sourcing a list.

`generate --with-baseline` shows the season's list in the report as its last tab,
"NFF published list" or "Played season" (the sidecar's `label`), scored exactly as
here, with assumed days marked in every view and export (#228). The comparison table
counts how many fixtures of each solver option fall on its published days, or inside
its windows. It is never ranked or marked best, no solver sees it, and
`--from-option` cannot pick it. A season without a list gets a note. Every Pages
build has it; `publish_web.py --no-baseline` (`BASELINE=0` for `pages_build.py`)
leaves it off.

## Reference-data refresh

`python cli.py refresh-reference-data [--season 2026] [--force]` fetches
each competition's teams from [TheSportsDB](https://www.thesportsdb.com)'s
free API (`terminliste/refdata/client.py`), caches the result for a day
(`terminliste/refdata/cache.py`), and diffs the fetched stadium name/capacity
against what's in `data/clubs.yml`/`data/venues.yml` for each matched team
(`terminliste/refdata/refresh.py`). It never writes to `data/*.yml` — a
capacity or a coordinate feeding into the scheduler is worth a human glance
before it changes, so this prints a diff and stops; folding an accepted
change in is still a hand edit, the same as any other data correction.

It fails soft, on purpose: an unreachable API (or a sandbox whose egress
policy blocks the host) falls back to the last cache, or to reporting "no data
to compare" — never a crash, and never worse than not running it at all.

First run against the real API (2026-12-17), with TheSportsDB's free test key
`123` (set once, as `API_KEY` in `client.py`; the old key `3` is permanently
disabled and answers 403):

- League names that work in `search_all_teams.php?l=...`: `Norwegian
  Eliteserien` and `Norway Toppserien` (`API_LEAGUE_NAMES` in `cli.py`).
  `Norwegian Toppserien` returns no teams; `search_all_leagues.php?c=Norway&s=Soccer`
  lists the right strings.
- **The free key caps a league listing at 10 teams** (it returned exactly 10 for
  both leagues, which have 16 and 12), so the diff covers 10 of 16 men's teams
  and 10 of 12 women's, and the command says so rather than presenting the
  diff as complete. The full lists need a paid key; `lookup_all_teams.php` on the
  free key ignores the league id and returns an unrelated English league.
- A team record has `idTeam`, `strTeam`, `strStadium` and `idVenue` but no
  capacity field; capacity comes from one `lookupvenue.php?id=...` call per
  team (`intCapacity`), and `strMap` ("lat,lon") gives coordinates for only
  some venues. The refresh uses both and diffs coordinates past 1 km. Coverage
  is partial, so `venues.yml`'s coordinates are still unverified.
- Team names don't match club names ("Aalesund", "KFUM-Kameratene Oslo",
  "Brann Women"), so teams are matched by TheSportsDB team id
  (`API_TEAM_IDS` in `refresh.py`), falling back to the name.
- Requests are paced two seconds apart and send a generic User-Agent.

TheSportsDB is one source among several: where it disagrees with
`venues.yml` (corrected from Wikipedia and NFF), the diff is a list to look
into, not a correction.

## Travel time

The `consecutive_away_days` soft rule (below) only rewards a back-to-back
away pairing if the squad can plausibly get from one venue to the other, so
it needs a real travel-time number, not a straight-line guess. There's no
self-rolled distance-over-average-speed model for roads: `python cli.py
refresh-travel-times` asks [OSRM](https://project-osrm.org)'s free public
routing API for the driving time and distance between every venue pair in a
single `table` request (`terminliste/refdata/travel_client.py`; the demo server
asks for about one request per second, and a route call per pair would need
hundreds). `terminliste/refdata/travel_refresh.py` writes the result to
**`data/travel_times.yml`**, committed and sorted, with the retrieval date and
source in its header; each pair is the mean of the two directions. The raw
response is kept for 30 days in the gitignored `data/.refdata_cache/travel.json`
so a re-run costs no request. `ApiTravelModel` (`terminliste/model/travel.py`)
reads only the committed file, so `validate`/`generate`/`score`, the tests and
the Pages build stay offline and the published report scores on road times.
Re-run the command (and review the diff) after adding or moving a venue; a test
fails if a venue pair has no road time on file.

Great-circle distance is a bad proxy for a road (Norwegian roads follow
fjords and go around mountains), but it's *exactly* what a flight covers —
so it's still used, just honestly, to estimate air time: cruise speed plus a
fixed door-to-door overhead for check-in/security/boarding.

For each venue pair the three sources rank like this:

1. An entry in `data/travel_overrides.yml` replaces both of the others.
2. Otherwise the faster of the road time and the flight estimate is used.
3. Past `UNTRAVELABLE_THRESHOLD_HOURS` (8h) the pair is unreachable.

An override is only for a pair whose road time is wrong for how the trip is made
(ferry waits, winter closures) or that can only be travelled by surface, and its
`note` says which. Road time therefore decides pairs up to about three hours
apart and the flight estimate the rest, including Bergen–Oslo and the trips to
Tromsø and Bodø. The one exception is `late_kickoff_long_travel`, which judges
the trip home by road (or override), since a late finish can leave no flight.

The two overrides are ferry routes where road beats flying: OSRM counts the
crossing but no waiting, so each gets an assumed 0.25h per crossing
(Ålesund–Molde 2.5h, Haugesund–Stavanger 2.0h). Winter closures are not
modelled.

Last run (2026-12-27): all 351 pairs routed, none missing; the venue
coordinates are moved at most 302 m onto a road. Times look plausible
(Oslo–Bergen 7.8 h, Oslo–Trondheim 7.3 h, Bodø–Tromsø 9.1 h, Tromsø–Stavanger
32.6 h).

## Testing

```bash
python -m pytest tests/ -v
```

- `test_round_robin.py` — exhaustive n=2..20 checks on the pairing generator,
  plus generic triple-round-robin (`rounds_per_pairing=3`) checks: every
  pairing meets three times with a 2-1 split, and every team's season-total
  home/away count is within 1 of even. Both leagues this project actually
  schedules are double round-robins; the generator supports any
  `rounds_per_pairing`, and these tests are what back that generality.
- `test_hard_constraints.py` / `test_soft_constraints.py` — each rule at its
  boundary, hand-built 4-team schedules, plus a check that every hard rule is
  silent on a clean schedule.
- `test_calendar.py`, `test_travel.py`, `test_loader.py` — the supporting
  model layer, including the ground-cache/air-estimate/override precedence
  in `ApiTravelModel`, referential-integrity errors, and a competition's own
  (optionally narrower) start/end window.
- `test_cup_schedule.py` — resolving a cup's forced dates/windows to real
  per-team dates: round ordering enforced and rejected when infeasible,
  teams spread within a round's window, and the blackout-fallback warning.
- `test_european_schedule.py` — resolving a team's UEFA qualifying cascade:
  entry-round detection, win-progression to the next round, following
  `drop_to_competition`/`drop_to_round`, merging same-depth branches into
  one window, and the error paths (unknown entrant, dangling cascade
  pointer).
- `test_refdata.py` — the reference-data client, cache and diff logic behind
  `cli.py refresh-reference-data`, mocked at the HTTP layer with responses
  recorded from the real API (`tests/refdata/fixtures/`).
- `test_travel_refresh.py` — the OSRM client and the `travel_times.yml` writer
  behind `cli.py refresh-travel-times`, against a recorded real response.
- `test_external_schedule.py` — CSV/JSON parsing, leg inference, coverage
  warnings, and a schedule with deliberate flaws scoring the right hard
  violations.
- `test_baselines.py` — the committed baselines load and score, every
  baseline has a report, the reports are not stale, and no baseline breaks a
  hard rule its sidecar hasn't declared.
- `test_fetch_real_schedule.py` — team-name matching (diacritics, club-type
  tokens, gender disambiguation, near-miss fuzzy matches) and both source
  JSON schemas, entirely offline via `--from-json`.
- `test_solver_contract.py` — parametrized over the backends (`cpsat` and `alns`
  skipped if OR-Tools isn't installed): diverse top-N candidates, every
  fixture placed once, feasibility achievable, and a graceful report on an
  unsolvable calendar. Determinism is tested per backend: local search in
  `test_solver_contract.py`, CP-SAT's deterministic mode (including under
  different `PYTHONHASHSEED` values) in `test_cpsat_determinism.py`.
- `test_alns.py` — `--solver alns`: determinism (also across hash seeds), the
  never-worse guarantee, that a neighbourhood changes only what it frees and
  leaves a complete schedule, orientation flips of both legs, acceptance by the
  scorer and not by CP-SAT's objective, progress and the audit note.
- `test_bench.py` (solvers) — the solver benchmark harness: one cell's record
  (scores, feasibility, divergence, time to first feasible), reproducible scores
  under `--iterations`, a pre-built scheduler or factory plugging in, a missing or
  crashing backend recorded rather than raised, summary grouping, CSV and
  Markdown output, and `scripts/bench_solvers.py` end to end on the small world.
- `test_incremental.py` — delta scoring against full evaluation after every
  move of long random sequences (the annealer's operators plus unfiltered
  edits), on the 2026 data and on a small crowded world; per-rule totals, the
  live index and the fallback plan must all match a from-scratch evaluation.
- `test_replan_frozen.py` (solvers) — a re-plan against both backends: frozen
  matches and their kickoff times come out byte-identical, a locked row stays,
  no open match lands before the freeze date, an untouched frame changes
  nothing, a new commitment moves only the match it hits, local search's
  moves leave frozen matches alone, and fallbacks skip frozen matches and past
  days. `tests/integration/test_replan.py` runs the same through the CLI on the
  2026 data with a mid-August freeze and known UEFA results.
- `test_known_outcomes.py` — `won`/`lost`/`reached` collapse the outcome trees
  and unknown rounds are rejected.
- `test_integration_coupled_leagues.py` — the actual point of this project:
  on the real 2026 data, scheduling the two leagues together produces
  strictly more back-to-back home days for dual clubs than scheduling them
  independently would.

## Next steps

Open work is tracked in this repo's
[issues](https://github.com/espenhk/season-scheduler/issues). Two of them
need a machine with real network access, which the sandbox this was built in
lacks: running `refresh-reference-data` and `refresh-travel-times` against the
real APIs (#103), and checking the `verified: false` data entries (#104).
