# Changes merged in December 2026

What each of the fifteen pull requests merged on 17 December 2026 introduced,
one line per PR. Numbers link to the PR; each PR description names the issue
it closes.

| PR | What it introduced |
|---|---|
| [#83](https://github.com/espenhk/season-scheduler/pull/83) | `--solver` can be repeated or comma-separated, so `generate` runs several solvers on the same input and shows their options side by side in the report and JSON. |
| [#105](https://github.com/espenhk/season-scheduler/pull/105) | Every source file now maps to a test workflow (with a test that fails if one doesn't), and the full suite runs on every push to `main`. |
| [#106](https://github.com/espenhk/season-scheduler/pull/106) | `docs/solver-research.md`, a desk-research write-up on scheduling algorithms and how they would fit this codebase; no code. |
| [#107](https://github.com/espenhk/season-scheduler/pull/107) | CP-SAT splits a small time budget over only the passes it can afford (at least 2 s each), so a 3 s budget with `top_n` 3 no longer returns nothing. |
| [#108](https://github.com/espenhk/season-scheduler/pull/108) | A `fixed_requirements` entry with `hard: false` is now scored as soft, each at its own weight, where it used to count as a hard violation. |
| [#109](https://github.com/espenhk/season-scheduler/pull/109) | An external schedule row is rejected when a team is not in that row's competition (e.g. a men's team in the women's league). |
| [#110](https://github.com/espenhk/season-scheduler/pull/110) | Corrected 2026 fixed dates against the played season: Moldejazz moved to Sat 18 July, the Tromsø midnight-sun requirement removed, confirmed dates marked. |
| [#111](https://github.com/espenhk/season-scheduler/pull/111) | External schedules without a `round` column have their dates grouped into matchdays, so a round played over two days is one round; the fetch script now writes `round` and `kickoff_time`. |
| [#112](https://github.com/espenhk/season-scheduler/pull/112) | Pre-split bare `#N` references are qualified as `espenhk/espenhk-hobby-projects#N`, the README constraint list is completed, and the stale example report is removed. |
| [#113](https://github.com/espenhk/season-scheduler/pull/113) | Estimated 2026/27 cup dates replaced with published ones, venue data corrected, and a midweek placeholder slot moved off Cup Round 3 (28 Oct to 7 Oct). |
| [#114](https://github.com/espenhk/season-scheduler/pull/114) | CP-SAT's slot plans keep the planner's minimum gap, so the report's "ways to pick compatible slots" count matches the planner and local search. |
| [#115](https://github.com/espenhk/season-scheduler/pull/115) | A CP-SAT re-plan holds an open fixture to its hard pinned date (fixed requirement, TV-fixed round or full-round date), which previously only a stay bonus encouraged. |
| [#116](https://github.com/espenhk/season-scheduler/pull/116) | CP-SAT Level 1 keeps teams that share a venue from both being at home on a round's only day, which Level 2 could previously only reject. |
| [#118](https://github.com/espenhk/season-scheduler/pull/118) | `generate --require-feasible` exits 2 when the best option is infeasible, and the Pages build uses it so a failed search fails the deploy and leaves the site untouched. |
| [#123](https://github.com/espenhk/season-scheduler/pull/123) | CP-SAT drops slots over the contingent-clash allowance from a league's choices when the rest can still hold its rounds, with a retry that restores them if that leads to a dead end. |

## Known limit

With `top_n` 1 and a time budget under 4 s, the retry from #123 that restores
filtered slots can get less than the one second a pass needs to start, so it
does not run.
