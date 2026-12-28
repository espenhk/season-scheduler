# Baselines — real schedules, scored against our rules

A generated schedule scoring 93/100 tells you nothing on its own. It only
means something next to what the *real*, published fixture list scores under
the same rules. This directory is that comparison, kept in-tree so it can be
looked up instead of re-derived, and regenerated with one command so the
number never drifts away from the ruleset that produced it.

Name each file `<name>_<year>.*`, one season per file. `--season <id>` narrows the run;
without it every season with a baseline is covered.

```sh
python scripts/refresh_baselines.py           # re-score everything, rewrite reports/
python scripts/refresh_baselines.py --check    # fail if reports/ is stale (CI / pre-commit)
```

Both are offline and deterministic: they read `data/` and `sources/` and
nothing else.

## Layout

```
baselines/
├── sources/       # inputs — the real schedules, committed
│   ├── <id>.csv    # `<name>_<year>`: fixtures, in the format terminliste/external_schedule.py reads
│   └── <id>.yml    # provenance sidecar: where it came from, when, verified?
└── reports/       # outputs — generated, committed, never hand-edited
    ├── <id>.json   # machine-readable score, sorted for clean diffs
    └── <id>.md     # the same verdict as prose + tables
```

The CSV is what gets scored; the sidecar is what tells you whether to believe
it. `terminliste/baseline.py` refuses to score a CSV that has no sidecar —
discovery is driven by the `.yml` files, so a stray CSV dropped in here is
ignored rather than silently promoted to a committed baseline. An
unattributed fixture list claiming to be official is the one kind of data
this project most wants to keep out; the `verified: false` markers in
`data/venues.yml` are the same instinct applied to reference data.

## In the season report

`cli.py generate --with-baseline`, and every Pages build, shows the season's list
as the report's last tab (#228), scored by the same code as here, under the
sidecar's optional `label` (default "NFF published list"). It is comparison only:
no solver sees it, nothing ranks it, and a re-plan cannot take it from the report's
JSON.

## Reading a baseline's score

Two numbers matter and they are not interchangeable.

**Soft score** is the schedule's quality under our preferences, and it is
meaningful for a partial baseline as well as a complete one.

**Hard violations** are not, unless you know the coverage. A partial file
fails every rule keyed to a date it never reaches — not because the real
schedule is broken, but because the data stops early. That is why each
sidecar carries `expected_hard_violations` spelling out which failures are
artefacts, and why `tests/integration/test_baselines.py` asserts that a baseline breaks
*only* rules its sidecar owns up to. An undeclared hard violation is a test
failure, which forces a decision: either the fixture data is wrong, or the
sidecar owes the reader an explanation. Left to prose alone, that paragraph
would rot into something nobody re-reads.

## What's committed today

`eliteserien_toppserien_2026` — the complete played 2026 season of both
leagues: 240 Eliteserien matches (30 rounds) and 132 Toppserien matches
(22 rounds), `coverage: complete`, `verified: true`. Dates are the dates
actually played; each match keeps its original NFF round number, so
postponed and rearranged matches sit outside their round's date window
(Eliteserien's round 12, for one, was played on 24–25 October, after round 24).

The sidecar's `rearranged_matches` lists the matches played outside their
round's slot; `leg_ordering` judges those by their original round and
`reserve_date_unused` lets them use a reserve date. It still breaks hard rules
(`expected_hard_violations` in the sidecar says which and why): rules the played
calendar breaks, and `data/` entries it contradicts. Those are findings, not
noise.

`eliteserien_toppserien_2027` — NFF's published 2027 lists of 22 December 2026,
both leagues in full, a comparison for our own plan and never planning input.
NFF names a day for only 138 of the 372 matches. The other 234 sit on the
league's preferred weekday in their round's window, marked `provisional`, with
no kickoff time; the sidecar says which hard violations are artefacts of that and
which are deliberate differences between our rules and NFF's plan.

### What worked for sourcing the 2026 list

- **Primary source: NFF's own calendar export**, the "Last ned til Excel"
  link on each league's fotball.no page:
  `https://www.fotball.no/footballapi/Calendar/DownloadTournamentExcelCalendar?tournamentId=<id>`
  with tournament ids 206092 (Eliteserien 2026) and 206119 (Toppserien 2026).
  It lists every match with round, ISO date, local kickoff, teams and venue.
  fotball.no's HTML "alle kamper" tables load client-side and only show a
  handful of rows, so scrape the export instead. The copies used here are in
  `raw/` (parsed with `--schema nff`). Find next season's ids from the
  `fiksId` in the league's `fotball.no/fotballdata/turnering/hjem/?fiksId=`
  URL.
- **Cross-check: TheSportsDB** with the free test key `123` (key `3` is
  retired and answers 403). Season string `2026`; Eliteserien is league
  `4358` (not 4328) and Toppserien `5208`. `eventsseason.php` is capped at
  15 events on the free key, but `eventsround.php?id=<league>&r=<n>&s=2026`
  returns a whole round, so fetch round by round (the script does this).
  Its round, date and UTC kickoff (converted to Oslo time) agreed with NFF
  for all 240 Eliteserien matches. For Toppserien it agrees on 116 of 118
  finished matches (LSK v Rosenborg 15 Aug and Molde v LSK 22 Aug are 15:00
  there, 14:00 at NFF). Of the 14 it lists as not started, 5 agree and 9
  differ on time, 4 also on date. NFF's values are kept.
- Team names: every source spelling is resolved to a team id by
  `scripts/fetch_real_schedule.py`, which prints the full list on each run;
  spellings it can only match fuzzily are skipped unless `--allow-fuzzy`, and
  the unmatchable ones (`HamKam`, `Røa Fotball Elite`, `KFUM-Kameratene Oslo`)
  and the two reviewed NFF spellings (`KFUM` -> `kfum_oslo_m`, `Aalesund` ->
  `aalesund_m`) are explicit entries in its `_CLUB_ALIASES`, so a refresh from
  NFF needs no `--allow-fuzzy`.

## Provisional days

A CSV row with `provisional` set to `true` has a `date` the source does not
publish, and gives the published window as `window_start` and `window_end`
(both included). It is scored like any other row, and the report adds a
"Provisional days" table. A hard violation, or an event naming no match, rests on
the assumption only if another day in the window avoids it. Soft points earned or
lost by provisional rows are counted as resting on it, except for rules that only
look at rounds and match order (`DAY_INDEPENDENT_RULES` in
`terminliste/baseline.py`).

## Refreshing, or adding a season

1. **Get the fixtures.** Export or scrape the published list into
   `sources/<id>.csv` with the columns `competition,date,home_team,away_team`
   (plus optional `venue`, `round`, `kickoff_time`, and `provisional` with `window_start` and `window_end`). Give `round` whenever
   the source has it: without it rounds are inferred from the dates, and a
   league where that is ambiguous (a postponed match, an incomplete round) is
   scored without the round-keyed rules. Ids must match `data/` — `cli.py validate` lists
   them, and `external_schedule.py` rejects anything unknown by name rather
   than guessing. Put both leagues in one file: the dual-club rules that
   motivate this project only fire when Eliteserien and Toppserien are scored
   together. `SOURCING_FIXTURES.md` in this directory walks through a
   recommended API (TheSportsDB, already used elsewhere in this project),
   a fallback API, and `scripts/fetch_real_schedule.py`, which converts
   either one's JSON into this CSV format and does the team-name matching
   for you.
2. **Write the sidecar.** List postponed or moved matches under
   `rearranged_matches` (`competition`, `date` as played, `home_team`,
   `away_team`); nothing is inferred from the dates, and an entry naming no CSV
   row is an error. `cli.py score` on the CSV reads the sidecar beside it. Copy an existing `<id>.yml`. `id`, `name`,
   `season`, `schedule_file`, `verified`, `retrieved` and `sources` are
   required; `coverage`, `contains`, `expected_hard_violations` and `notes`
   and `label` (the season report's tab name) are optional but are what make the
   report readable a year later. Set
   `verified: true` only if you pulled it from a source you can cite and
   re-fetch.
3. **Re-score.** `python scripts/refresh_baselines.py`, then commit
   `sources/` and `reports/` together.
4. **Check the new hard violations.** If the run reports a rule the sidecar
   does not mention, `tests/integration/test_baselines.py` will fail. Work out which side
   is wrong before silencing it — that failure is the baseline earning its
   keep.

For a new season, also add the season and competition YAML under `data/`
first; a baseline is scored against `data/seasons/<season>.yml`, so the
season has to exist before its fixture list can mean anything.

## When to re-run this

Any change that could move a baseline's number: a new constraint, a
re-weighted old one, a correction to `data/`. Commit the report diff
alongside the change — that diff is the useful artefact, because it says in
points what the edit did to a schedule nobody made up.
