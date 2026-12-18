# CP-SAT warm start from an annealed schedule (`--solver local+cpsat`)

Measured for #128. The hybrid anneals for a share of the budget, then re-solves
each annealed option with CP-SAT, hinted with where that option's matches sit,
and keeps whichever of the two scores better under the shared scorer.

## What carries over

CP-SAT builds its own round-robin draw and a hint only fits a model whose
pairings sit in the same rounds. Local search breaks that: half its restarts
(`random_draw_share` 0.5) start from a random draw, and the partial round and
team swap moves move pairings between rounds. Passing an option's team order to
`plan_competitions` would reproduce its pairings only for a circle-draw restart
whose partial moves never fired, and local search does not record the order.

Instead the model is built on the option's own pairings (`start_fixtures`):
fixtures are read off its matches and each league's rounds are renumbered in
slot order, which is the order CP-SAT keeps. Then every match has a Level 1
slot and orientation and a Level 2 day to hint (`hints_for`), whatever draw or
move produced it. The cost: each option is its own CP-SAT problem on its own
draw, so CP-SAT's cross-pass diversity cuts do not apply (diversity comes from
the annealed options, and `select_diverse` still ends the run). Running the
annealing phase with `random_draw_share=0` and the partial moves off is not
needed, so it was not done. A match is left unhinted, and a note counts it,
when its round's slot is not among the model's or its date is not a day the
model offers; an option whose rounds cannot be read back (a round split over
slots, two rounds in one slot) is kept as it was, with a note.

Hinted share on every annealed option measured, small world and 2026 season:
**100%** (2064/2064 and 8928/8928 matches). Fixing the hinted variables
(`fix_variables_to_their_hinted_value`) gives a feasible Level 1 and Level 2 solve
for three 2026 options and three small-world ones, so the hints are a point of
the model. The hint is incomplete (515 of 1310 Level 1 variables on the small
world: auxiliary variables are left out), so the first solution in the solver log
is labelled "hint search ... [repaired]" and `repair_hint` is on for hinted solves.
Deterministic runs stay deterministic (one worker, hints added after the model is
built); `tests/solvers/test_cpsat_warm_start.py` pins it.

The starting schedule is a field on `SolveRequest` (`starts`), not a constructor
argument: it is an input of one solve, like `replan`, and the benchmark and grid
rigs reuse one scheduler object across requests. `Scheduler` is unchanged; local
search ignores the field and says so in a note.

## Measurements

`scripts/bench_hybrid.py`: the same request and the same total wall-clock budget
for `local`, `cpsat` and `local+cpsat` (the hybrid splits it), 8 seeds, 3 options
each, OR-Tools 9.15, 4 shared cores. The 2026 run was on a near-idle machine; the
small-world runs were on a heavily loaded one (load 6-10), so their wall-clock
figures are noisy. Points are the best option's `Score.points`.

| World | Budget | Anneal share | local | cpsat | local+cpsat | hybrid − local (per seed) | hybrid − cpsat (per seed) | CP-SAT result beat its start / discarded |
|---|---|---|---|---|---|---|---|---|
| small | 10 s | 0.5 | 86.9 | 96.2 | 86.4 | −0.41 (0 wins, 3 ties, 5 losses) | −9.74 (0/8 wins) | 0 / 10 (14 of 24 starts got no CP-SAT schedule in time) |
| small | 30 s | 0.5 | 86.9 | 98.0 | 91.1 | +4.13 (8/8 wins) | −6.97 (0/8) | 13 / 11 |
| small | 30 s | 0.2 | 87.1 | 98.3 | 96.3 | +9.17 (8/8) | −2.04 (0/8) | 23 / 1 |
| 2026 | 60 s | 0.5 | 88.4 | 55.9 (6/8 feasible) | 87.9 | −0.48 (0/8) | +31.97 (8/8) | 0 / 24 |

Feasibility: every local and hybrid run was feasible; CP-SAT alone was feasible in 8/8
small runs and 6/8 on 2026. Commands:
`python scripts/bench_hybrid.py --world small --seconds 30 [--anneal-share 0.2]`,
`python scripts/bench_hybrid.py --world 2026 --seconds 60` (seeds 1-8).

How often CP-SAT's "improvement" was a loss under the scorer: on 2026, in 24 of 24 starts its
schedule scored no better than its start (a lower score, or hard violations: one probe showed two matches
without a contingency fallback) and was discarded; on the small
world 11 of 24, 10 of 10 and 1 of 24 across the three rows. Without the keep-the-better rule the
hybrid on 2026 would have returned CP-SAT's lower scores.

## Verdict

The hybrid does not earn its place as it stands.

- On the 2026 season CP-SAT, from a complete hint and a third of 60 s per option, never
  beat its start. The hybrid is the annealer with half the time: 0.48 points worse than `local` on average,
  worse in all 8 seeds (−0.08 to −1.27). A single-option test at 180 s (one 2026 start, exploratory, not in the table)
  returned a feasible schedule at 71.2 points against a start of 87.9.
- On the small world the hybrid beats `local` clearly once CP-SAT has time (+4.1 to +9.2 points,
  8/8 seeds), but CP-SAT alone beats the hybrid in every seed at every share tried. There is
  nothing to warm-start there: plain CP-SAT already finds a better schedule than the annealer.
- Where the hybrid could matter is a world where CP-SAT alone is infeasible and the annealed
  schedule is good; the 2026 season is that world, and there CP-SAT cannot improve the start in the
  time the budget leaves it. #101 (fix and optimise a part of the schedule at a time) is the
  version of this idea that gives CP-SAT a small enough problem to finish; this PR is its building
  block (`SolveRequest.starts`, `hints_for`).
- Wall-clock rows are load-sensitive; the small-world 10 s row mostly shows CP-SAT starved of time.
