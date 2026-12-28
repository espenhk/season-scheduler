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
