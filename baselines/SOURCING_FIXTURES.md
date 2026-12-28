# Sourcing a full-season baseline

`baselines/sources/eliteserien_toppserien_2026.csv` holds the complete played
2026 season of both leagues (the 2027 file is transcribed from NFF's fixture
articles; see its sidecar). What actually worked is written up in the
"What worked for sourcing the 2026 list" section of `baselines/README.md`: NFF's own
calendar export as the primary source (`--schema nff`), TheSportsDB fetched
a round at a time as the cross-check. The rest of this page is the general
recipe, and the fallbacks.

Reaching the data: fotball.no and similar hosts may be refused by a
sandbox's egress proxy. TheSportsDB was reachable directly; NFF's export was
read through a page-scraping tool and saved as a markdown table, which
`--schema nff` parses.

## Recommended: TheSportsDB

`terminliste/refdata/client.py` already talks to
[TheSportsDB](https://www.thesportsdb.com) for team/venue reference data,
using a free test key. The key in that file (`3`) is retired; the script
uses `123`. Reusing it here means one less service to trust and no new
account to create. `scripts/fetch_real_schedule.py` (added alongside this
guide) fetches fixtures the same way and converts them into a baseline CSV.

### 1. Find each league's numeric id

TheSportsDB indexes leagues by an internal id, not by name. Look it up:

```bash
curl "https://www.thesportsdb.com/api/v1/json/123/search_all_leagues.php?c=Norway&s=Soccer"
```

Find the entries for "Eliteserien" and "Toppserien" in the response and note
their `idLeague` values (4358 and 5208 for 2026). (If that endpoint has moved or been paywalled since
this was written, the id is also visible in the URL of the league's page on
thesportsdb.com — open it in a browser and check "Lookup League" or the page
URL itself.)

### 2. Fetch each league's full-season fixture list

`eventsseason.php` is capped at 15 events on the free key, so fetch one
round at a time with `eventsround.php?id=<idLeague>&r=<round>&s=2026` (the
script does this itself, two seconds apart, when given `--thesportsdb-league-id`
and `--season 2026` and no input file). `2026` is the right season string for
both leagues.

### 3. Convert to a baseline CSV

```bash
python scripts/fetch_real_schedule.py \
    --competition eliteserien_2026 \
    --thesportsdb-league-id 4358 --season 2026 \
    --out baselines/sources/eliteserien_toppserien_2026.csv

python scripts/fetch_real_schedule.py \
    --competition toppserien_2026 \
    --thesportsdb-league-id 5208 --season 2026 \
    --out baselines/sources/eliteserien_toppserien_2026.csv \
    --append

# or, from NFF's calendar export saved as a markdown table:
python scripts/fetch_real_schedule.py --competition eliteserien_2026 \
    --schema nff --from-file baselines/raw/nff_eliteserien_2026.md --out ...
```

Both leagues land in the *same* file on purpose — see the module docstring
in `terminliste/baseline.py` and the "dual clubs" note in the main README:
the back-to-back-home-weekend scoring this project exists for only fires
when both leagues are scored together.

The script matches each fixture's API team names against `data/clubs.yml`,
restricted to the competition being converted (so "Brann" resolves to the
men's team for `eliteserien_2026` and the women's team for
`toppserien_2026` without ambiguity). It prints every fixture it could not
match confidently and leaves those out of the CSV rather than guessing —
review that output before trusting the file. Two failure modes to expect:

- **Unmatched entirely** — an API team name that doesn't overlap any
  candidate spelling at all. Usually means the roster changed (promotion/
  relegation) or the API uses a name variant the script's normalization
  doesn't cover; check `_team_candidates` in the script if you need to add one.
- **Fuzzy (substring) match, skipped by default** — close but not exact,
  e.g. the API's "Aalesund" against our "Aalesunds FK". Pass `--allow-fuzzy`
  to accept these instead of skipping, but read the printed pairs first —
  substring matching can also pair unrelated clubs whose names happen to
  overlap.

### 4. Update the sidecar

Edit `baselines/sources/eliteserien_toppserien_2026.yml` (or write a new
sidecar if you're keeping the partial one around):

- `coverage: complete` once both leagues run the full season
- `retrieved: <today's date>`
- `verified:` — set `true` only if you can point at a specific, re-fetchable
  source for the final numbers; TheSportsDB's own data quality varies by
  league, so a spot-check against the official site before flipping this is
  worth the ten minutes
- `sources:` — record the exact commands or URLs used, the way the existing
  entry does
- `expected_hard_violations:` — re-derive this. Run
  `python scripts/refresh_baselines.py` first and see what comes back; a
  full, real schedule should clear most or all of the current entries
  (`full_round_on_date` and the May-16 `fixed_requirement`s exist only
  because today's baseline stops in March), but don't assume it clears
  everything — a real published schedule breaking one of our rules on its
  own merits is exactly the kind of finding this baseline is for. Check
  each hard violation `refresh_baselines.py` reports against what actually
  happened in reality before deciding whether it belongs in
  `expected_hard_violations` or is a genuine finding worth a note.

### 5. Re-score and commit

```bash
python scripts/refresh_baselines.py
```

Commit `baselines/sources/` and `baselines/reports/` together.
`tests/integration/test_baselines.py` will fail the build if the committed reports drift
from what a fresh run produces, or if the baseline reports a hard violation
its sidecar hasn't declared — both are meant to catch exactly the kind of
mistake ("I regenerated the CSV but forgot to update the sidecar's
declared violations") that's easy to make here.

## Fallback: API-Football (api-sports.io)

If TheSportsDB doesn't have full fixture data for these leagues,
[API-Football](https://www.api-football.com/) is a well-documented
alternative with a free tier (100 requests/day at last check) covering a
much broader set of leagues, including lower-profile ones. It needs a free
account and an API key — more setup than TheSportsDB, which is why it's the
fallback rather than the default. `scripts/fetch_real_schedule.py` already
understands its response shape via `--schema api-football`:

```bash
curl -H "x-apisports-key: <your key>" \
    "https://v3.football.api-sports.io/fixtures?league=<id>&season=2026" \
    -o eliteserien_2026_raw.json

python scripts/fetch_real_schedule.py \
    --competition eliteserien_2026 --schema api-football \
    --from-json eliteserien_2026_raw.json \
    --out baselines/sources/eliteserien_toppserien_2026.csv
```

You'll need to look up API-Football's own league ids for Eliteserien and
Toppserien the same way — their docs have a league-search endpoint.

## Fallback: by hand

`baselines/sources/*.csv` is a plain CSV with four required columns
(`competition,date,home_team,away_team`) and optional ones: `venue`
(a `data/venues.yml` id; blank means the home team's registered ground), `round` (the league's own round number — fill it in,
since rounds inferred from dates stop being usable at the first postponed
match), `kickoff_time` (local, `HH:MM`) and `provisional` (`true` where the
source publishes no day and `date` is an assumption, with `window_start` and
`window_end`). Copying a published fixture list from the official site
into that shape directly is always available as a last resort, tedious but
guaranteed to use whatever the site actually says rather than whatever an
API's data quality happens to be that week. `cli.py validate` lists the
exact team ids `data/clubs.yml` expects.
