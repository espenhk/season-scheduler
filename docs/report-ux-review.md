# UX review of the report page (#234)

Walked 28 December 2026 as a first-time reader, at 1280 × 900 and 390 × 844, on a
single-solver page with three options (both seasons) and a four-solver 2027 page with
the published list. "Before" is main at `85ccb1e`. Screen counts are page heights
divided by the viewport's.

The page is for choosing between fixture lists, then reading the chosen one. Before,
it put the rules, a long comparison table and the whole scorecard ahead of the first
match: the calendar started 3.6 screens down on desktop and 8 on a phone.

## The six goals

A "click" counts a click or tap; choosing from a drop-down counts as one.

| Goal | Before | What got in the way | After |
|---|---|---|---|
| 1. Rough details per option, to pick one | 0 clicks, but 0.5–0.8 screens of notes and a table 1.9 screens long (4.5–5 on a phone) | No summary per option; score, feasibility and headline numbers were split between tabs, table and panel | 0 clicks: a card per option under the title |
| 2. Get to the schedule | 1 click ("Jump to calendar"), after scrolling 2.4 screens (6 on a phone) to the tabs | The jump button sat below the tabs, which sat below the comparison | 1 click: "Open this schedule" on a card |
| 3. Which matches affect which rules | Badges on matches; click to highlight; no way from a badge to the rule's value | The value was in a folded list at the top of the page, found by reading it through | Badge (1), then "Rule and value" (2). A card's detail line links each rule too |
| 4. One club, or one team | Club (1); "Team" select appeared only for two-team clubs (2) | No men/women view without choosing a club; the Team select moved the other filters | Open (1), Club (2), Men or Women (3); the switch also works with no club. A phone adds "Filters" |
| 5. One ground, to check collisions | No ground view. Typing the ground in the list's text filter (3 and typing) | Closed days were only under "How this schedule was generated", for all grounds at once | Open (1), Ground (2), pick the ground (3); 2 with a club selected |
| 6. All rules and values | 1 click, but only from the top of the page | From the calendar, scroll back thousands of pixels and lose your place | 1 click from anywhere (corner button), and closing returns you to your place |

## Findings

Severity: **high** stops a reader doing one of the six things, **medium** slows or
misleads them, **low** is polish.

| # | Problem | Where | Severity | Fix |
|---|---|---|---|---|
| 1 | No overview: the options' differences have to be read out of a long table | Top of page | high | One card per option: score, band, broken hard rules by name, the headline numbers, the share of sampled cup and European outcomes it holds in, what it leads and trails on, "Open this schedule" |
| 2 | Order was title, notes, rules, solver tables, comparison, tabs, scorecard, calendar | Whole page | high | Title, notes, cards, comparison, solver runs, coverage notes, then the chosen option |
| 3 | Comparison 1.9 screens on desktop, 4.5–5 on a phone, never foldable | Comparison | high | Folds everywhere; starts folded on a phone; the cards keep the headline numbers visible |
| 4 | Its column summaries made the header tall, and were repeated below it on a phone | Comparison | low | Moved to the cards |
| 5 | Four solver tables (a screen) before the comparison | Multi-solver page | medium | Folded under "Solvers side by side: run time and search effort" |
| 6 | Rules list reachable only at the top | Everywhere | high | A dialog, opened by a button fixed in the corner (with the filters folded it opens at the highlighted rule); `#rule-<id>` in a link opens it at that rule. At rest the list is a folded section at the foot, so the browser's find and print reach it |
| 7 | A rule's badge or figure did not lead to its value | Badges, scorecard, comparison, hard-rule names | high | Rule names are links to their entry; a highlighted rule has "Rule and value" in the sticky bar |
| 8 | A rule's entry did not say where to find its matches | Rules list | medium | "Show its N matches in the schedule" highlights them |
| 9 | "Project default" was only implied by the absence of a tag | Rules list | low | Every rule shows its origin |
| 10 | No view of one ground, nor closed days beside matches | Schedule | high | "Ground" view: matches, possible fallback dates, the ground's closures and season-wide ones, collisions marked; alternate grounds listed where the match is |
| 11 | No men/women filter without a club | Filters | high | "Teams: Both / Men / Women" switch; old `team=` links still work |
| 12 | Rounds were listed by number although they are not played in that order: the first "Round 1" shown was in May, after "Round 8" in March | Rounds view and season strip | medium | Listed by date, numbers kept, with a line saying so (owner's choice) |
| 13 | View names long and wrapping to two rows on desktop ("Combined · calendar"); "Calendar" beside "Month" on a phone | Sticky bar | medium | Rounds, Month, Weeks, List, Club, Ground, with the long name as a tooltip |
| 14 | Targets 32 px in the bar, 22 px pills and 30 px selects with filters open | Phone sticky bar | high | 44 px on phones and touch screens. On touch screens up to 1024 px and narrow windows the filters fold behind a button and lie over the page; a phone names the active filters in the bar, so it is no taller than before |
| 15 | Fairness bars cut names, so a club's men's and women's teams read alike | Fairness | high | Names wrap |
| 16 | Fallback-date table overflows at about 601–640 px | Contingency moves | medium | Tables turn into cards up to 700 px |
| 17 | Dimmed fallback-day cards at 4.39:1 contrast | Calendar | medium | No dimming; the dashed edge marks them |
| 18 | "best" pushed its figure left of the others in the column | Comparison | low | "best" goes before the figure |
| 19 | A note named a fixture as `eliteserien_2027:0:lillestrom_m-sarpsborg08_m` | Top note | medium | Written as the two teams, competition and round |
| 20 | Robustness listed rules by their ids | Robustness | low | By name |
| 21 | Intro described the project before the task | Header | low | Says what to do: pick, open, look up |
| 22 | Solver names broke mid-word in phone tabs | Tabs | low | A break after "+", smaller text |
| 23 | A fallback date that may still clash with a later round was not marked (#262) | Contingency moves, move badge, ground view | medium | "may still clash in N% of outcomes", from the JSON's `residual_risk` |
| 24 | The robustness figure of a sampled run read as exact | Robustness | low | "about N% of M sampled outcomes" |

The comments on #234 are findings 3, 14, 15, 16, 17 and 18.

## Deferred

| Problem | Why not now |
|---|---|
| The month view's jump buttons take about half a phone screen | They must not scroll sideways (#227), and a different control changes how that view is used |
| The four-solver page is at about 19,000 elements; each option repeats its legend and scorecard | Within the limit, which the owner raised to 25,000. Building a tab's folded sections when opened is a change of its own |
| Events at a ground that have no date yet are not in the ground view | They are not in the season data; the view links to `docs/stadium-events-<year>.md` |
| "Contingency moves" and "soft points" are still the page's own words | Used across the CLI and README; renaming them is a wider change |

## Second review: a simpler page (#267)

Walked 29 December 2026 on the published 2027 page (four solvers and the NFF list), at
390 × 844 (dark and light) and 1280 × 900. The first review added ways to reach things;
the page was still too much at once: 13 phone screens, 24 desktop screens.

### What a first-time reader met, in order

| On screen, before | What was wrong | Now |
|---|---|---|
| Five tall cards, one per option, each with four paragraphs | A phone showed one card at a time; "leads on" was a paragraph of soft points | A short card: name, score, hard rules, three counts. "More" holds the rest, with leads and trails as lists of occurrences |
| A comparison table, open on desktop | A screen and a half of figures ahead of any match | Folded everywhere |
| Solver run table, coverage warnings | Nothing a reader chooses by | At the foot of the page |
| A second row of option tabs | The same choice asked twice | Removed: the card is the choice |
| Score gauge, badge, jump button, explanation, headline counts, movable matches, upsides, problems, four folded sections | All between the choice and the schedule | One folded "how it scores", directly under the cards; the rules breakdown folds inside it |
| A sticky bar, then a row of one button per month, a season strip of one cell per round, a row of one button per competition | Three rows of pills | Removed; one month drop-down with "Clear" |
| Leagues only, cup and European matches behind "Show", then behind a tap per round date | The schedule looked complete and was not | Everything shown, one card per team, in date order; the desktop opens on the week-by-week view |
| "Rules and settings" floating over the content | It covered a card's button, and the schedule was far below | A bar at the foot of the window: "<option> schedule" and "Rules" |

### Target structure

1. Title, one line, dates.
2. **Choose a schedule**: one short card per option. Choosing one changes what is below; nothing scrolls.
3. **How it scores** (folded): score, key counts, biggest upsides and problems, matches that can
   move between European legs, contingency moves, then **Rules breakdown** (folded).
4. **Schedule**: the bar (view, filters), the month picker, the matches.
5. At the foot: solver runs, coverage notes, how it was generated, the rules.

The one path is: pick a card, open its schedule from the foot bar.

### Other decisions

- Nothing dated after the season's year is shown (the 2028 end of the 2027-28 European season).
- A match with another date has a "Move to" button where it is and where it may go; a moved
  match leaves a "moved from here" entry with "Move back". The score adds up what each move
  was worked out to change at build time, and reads as approximate with two or more. Moves are
  kept on the device.
- Fairness lists clubs with a team in both leagues; the rules score every team as before.
- Messages name teams, rounds, dates and percentages. They are worded where they are shown
  (`terminliste/report/wording.py`), so the scoring code is unchanged.

### Deferred

| Problem | Why not now |
|---|---|
| The week-by-week view is long on a phone when that view is picked | The month picker shortens it, and the phone still opens on the month calendar |
| The comparison table still speaks of soft points | It is the folded detail for a reader who wants them |

## Third review: a page that explains a schedule (#272)

29 December 2026, on the stored 2027 and 2026 schedules at 390 × 844 (dark and light) and
1280 × 900. The page was well organised and still read as a solver's report. The test: can a
first-time reader answer four questions from the folded page and at most one expansion each?

| Question | Where the page answers it |
|---|---|
| What does the schedule look like? | "The season at a glance" (one tap, under the cards: rounds per month, double-headers, breaks), then the schedule, which opens at the first league round with earlier ties in a short block above |
| What benefits does it offer? | Each card: score, hard rules, robustness and "Better:"; the chosen card (and "More" on the others) has three counts with what they are out of |
| What tradeoffs are there? | Each card's "Worse:" and robustness line; "More" lists leads and trails with occurrences |
| What are the rules and their values? | "Rules" at the foot of the window, then Hard, Soft, Calendar or Fixed; each rule with its value and origin |

### What changed

| Finding | Now |
|---|---|
| Options named `alns`, `local`, `cpsat` | The algorithms written out; a shorter form in the bar, the jump button and tables |
| Robustness only inside "More" | On the folded card |
| Counts with no denominator | "345 of 372", "44 of 55 possible back-to-back home days" (only clubs with a team in both leagues) |
| No plain statement of the tradeoff | At most two short sentences per option, built from the figures (`report/summaries.py`) |
| The schedule opened on pre-season ties under codes like "UEFA26/27(m)" | Weeks and list open at the league, ties before it in their own block; full club names and competition tags in words |
| January and February drawn as short lists (owner, on the live page) | Every month in the month calendar is the same grid; the jump to the schedule lands on the first league month |
| No view of the season as a whole | The table above |
| Rules one long scroll, pointing at a "Calendar" nobody could find | Section buttons; each pointer is a button to the entry; no later-year competition names |

### Length (review of the first draft)

A first draft made the folded phone page 1,200 px longer and put the schedule twice as far
down. Now, at 390 px, the schedule starts no lower than before this pass (1,384 px against
1,395 on 2027): counts show on the chosen card only, the season table is folded, the
comparison follows the schedule, and a phone leaves the intro line and how the page was made
to the foot. The block before the league folds a long list of clubs and is about half a
screen. The month calendar shows rule points only when asked, with a key to its marks.


## Blocked days in the month calendar (#274)

A day is greyed, dimmed like a disabled day, only when no league can play it: windows,
holidays, breaks and out of season alike, in any combination. A day shut for one league is
drawn as usual, and its detail and spoken label say so. A day with a league match listed is not
blocked for that league, and catch-up midweeks are not blocked. A club or the Men/Women filter
narrows the leagues to those shown. A closed ground greys nothing, as away matches stay possible:
the detail lists it, and with a club picked says "No home match" when every ground the team has is
closed and the team does not play that day. The ground view's closed rows are dimmed alike.


## Schedule controls (#283)

30 December 2026, from the owner on a phone: the bar above the schedule was hard to navigate,
"More" did not say what it opened, and nothing showed or cleared an active filter.

| Before | Now |
|---|---|
| "More", opening views, a jump, legend, export and filters together | "Filters", with a count, opening only filters (Show, Teams, Club, Highlight rule) |
| An active filter showed as text in place of the badge | A chip for each under the bar ("Brann ×", "Cups hidden ×", "Rule: … ×"), then "Clear all"; one row that scrolls sideways |
| Four view tabs, two more views inside "More" | "View", a native list of all six, a few words on each |
| Legend in the bar or the panel | "What do the colours mean?" beside the month's key, at the top of the other views |
| Export in the bar or the panel | "Export this schedule" at the schedule's foot |
| "↑ Options" in the bar or the panel | The dock's jump button, once the reader is in the schedule |
| "Only matching", greyed until a rule was picked | "Hide other matches", there once a rule is picked |

The filters sit behind the button at every width. The month picker and the rule-points tick
stay where they were. At 390 px the bar is 106 px with no filter on (110 before) and 154 px
with the chip row; on a desktop it is 48 px and 79 px (89 and 114 before).
