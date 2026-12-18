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
**100%** of the matches (2064/2064 and 8928/8928 in the 8-seed second-count runs below).

**The hint is completed before the real solve.** Hinting the slots and orientations alone left
515 of 1310 Level 1 variables hinted on the small world (728 of 2048 on 2026); CP-SAT then
returned a Level 1 solution far below the start in its own objective and the pass ended
nowhere near the start (a 2026 pass returned 5.7 points against a start of 87.8). Now
`_complete_hint` solves each hinted model once with `fix_variables_to_their_hinted_value`
(a fraction of a second), hints every variable at the value found, and adds
`objective >= the hint's objective`, at Level 1 and Level 2. The first solution is the start in
the model's own terms and a pass can only move to one at least as good. If the hint is not a
point of the model the model is left as it was and `repair_hint` is used instead.
Deterministic runs stay deterministic (one worker, every solve through the meter).
`tests/solvers/test_cpsat_warm_start.py` pins the completed hint (hinted Level 1 returns an
objective at least the hint-fixed one), a hinted solve with next to no time returning the start
match for match, and reproducibility for a fixed seed and `--iterations`.

The starting schedule is a field on `SolveRequest` (`starts`), not a constructor
argument: it is an input of one solve, like `replan`, and the benchmark and grid
rigs reuse one scheduler object across requests. `Scheduler` is unchanged; local
search ignores the field and says so in a note.

## Measurements

Measured at 4278002 on a branch that contains main 3a8f070 (the iteration rows were first taken at
be0c9f4 and reproduce digit for digit at 4278002; the seconds rows were taken at be0c9f4's parent
code path, before only fallback counting was added). All with `scripts/bench_hybrid.py` (the same request and total budget for `local`, `cpsat` and
`local+cpsat`, the hybrid splitting it at `anneal_share` 0.5; 8 seeds; 3 options each; OR-Tools
9.15; 4 shared cores). "SE" is the standard error of the per-seed differences; a difference counts
only beyond 2 SE, the rule the grid rig uses. Points are the best option's `Score.points`.
The iteration rows reproduce digit for digit; the seconds rows move with machine load.

**An iteration is not a unit of equal compute.** One local-search move and 0.005 deterministic
seconds of single-worker CP-SAT are different amounts of work: per cell, `local` took about 1-2 s,
`cpsat` 50-100 s and the hybrid 30-55 s on the small row (0.9 / 53.6 / 31.0 s on a moderately
loaded machine, 2.1 / 103.2 / 53.1 s at load 10), and on the 2026 row 10-15 s, 400-460 s and 100-160 s.
So the iteration rows show what each solver reaches from the same nominal budget, and the
**seconds rows below are the equal-compute comparison**. Conclusions are worded accordingly.

**Iteration budget (deterministic).** `python scripts/bench_hybrid.py --world small --seeds 1,2,3,4,5,6,7,8 --iterations 4000`
and `... --world 2026 --iterations 12000` (the 2026 seeds were run in three processes, 1-3, 4-5, 6-8;
the numbers do not depend on that). Budget unit: local search moves, and 0.005 deterministic
seconds of single-worker CP-SAT each, so 4000 = 20 and 12000 = 60 deterministic seconds.

| World | local | cpsat | local+cpsat | hybrid − local | hybrid − cpsat |
|---|---|---|---|---|---|
| small, 4000 | 86.1 | 98.2 | 95.4 | **+9.37 ± 0.59 (8/8)** | **−2.82 ± 0.62 (0/8)** |
| 2026, 12000 | 86.7 | 67.5 (7/8 feasible) | 85.8 | **−0.84 ± 0.26 (1/8)** | +18.35 ± 8.13 (7/8) |

Hint completion: `bench_hybrid.py` reports how many hinted solves fell back to a partial hint
because the hint could not be completed (an info note per start says so). Small row: 2 of 44
hinted solves; 2026 seeds 1-3 (rerun for this count only): 2 of 18. Those solves ran without the
objective bound; the never-worse comparison still applies.

Feasibility: every `local` and hybrid run was feasible; CP-SAT alone was feasible in 8/8 small
and 7/8 2026 runs. On the small world 21 of 24 CP-SAT results beat their start and 3 starts got
no schedule in the time (none discarded); hinted share 100%. On 2026 (seeds 4-8, 15 starts) CP-SAT
beat its start for 12 and was discarded for 3.

What CP-SAT adds on 2026: the hybrid's annealing half alone is `local` at 6000 moves
(85.33 mean); the hybrid is **+0.49 ± 0.17** above it (the six seeds with a gain, two ties),
so the hand-off works, but the gain is smaller than what the other half of the budget gives the
annealer (86.7 at 12000), which is why the hybrid trails `local` by 0.84 ± 0.26. Command:
`python scripts/grid_search.py --solver local --world 2026 --seeds 1,2,3,4,5,6,7,8 --iterations 6000 --jobs 1`
(the defaults cell), compared per seed with the hybrid column above.

**Anneal share** (`python scripts/grid_search.py --solver local+cpsat --world small --seeds 1,2,3,4,5,6,7,8 --iterations 4000 --param anneal_share=0.2,0.35,0.5,0.65 --jobs 1`):

| anneal_share | 0.2 | 0.35 | 0.5 (default) | 0.65 |
|---|---|---|---|---|
| best points | 96.58 | 96.22 | 95.43 | 95.28 |
| unpaired Δ vs default | +1.16 ± 0.64 | +0.79 ± 0.62 | – | −0.15 ± 0.76 |

No share is beyond 2 SE of the default, so the default stays 0.5. The earlier wall-clock hint
that 0.2 was better is within noise here. The sweep was not run on 2026 (a cell costs several
minutes per seed under load).

**Seconds budget** (load average 3-6 on 4 cores, other agents running; `--seconds 30` small, `--seconds 60` 2026):

| World, budget | local | cpsat | local+cpsat | hybrid − local | hybrid − cpsat | CP-SAT beat its start / discarded |
|---|---|---|---|---|---|---|
| small, 30 s | 86.9 | 98.2 | 95.0 | +8.02 ± 0.45 (8/8) | −3.20 ± 0.41 (0/8) | 24 / 0 |
| 2026, 60 s | 88.6 | 72.1 | 88.5 | −0.15 ± 0.16 (3/8), within noise | +16.36 ± 2.05 (8/8) | 7 / 17 |

Commands: `python scripts/bench_hybrid.py --world small --seeds 1,2,3,4,5,6,7,8 --seconds 30` and
`... --world 2026 --seconds 60`. All runs feasible. The 2026 wall-clock row agrees with the
iteration row in direction but not at 2 SE: the hybrid is level with `local` there, not below it.

## Verdict

- **The hand-off works now.** With a completed hint and an objective bound, CP-SAT starts from the
  annealed schedule and improves it more often than not (small 21 of 21 produced, 2026 12 of 15).
- **The hybrid still does not earn its place**: at equal wall clock nowhere does it beat the better of its two parts beyond 2 SE. On the small world it beats `local` by 9 points but plain
  CP-SAT beats the hybrid by 2.8 ± 0.6 (0 of 8 seeds) at the same nominal iteration budget (and by 3.20 ± 0.41 at equal 30 s of wall clock): where CP-SAT can solve the
  problem from scratch, the annealing half is a head start CP-SAT does not need. On the 2026 season, where
  CP-SAT from scratch is weak (67.5, one infeasible run), the hybrid is far above it but 0.84 ± 0.26
  below `local` at the same nominal iteration budget (not equal compute) and level with it (−0.15 ± 0.16) at equal 60 s of wall clock: CP-SAT's 60 deterministic seconds over three options add +0.49 ± 0.17 to the annealed half,
  while giving the annealer that half of the budget back is worth more. No setting tried reverses this;
  the share sweep on the small world is within noise and was not run on 2026.
- Not tried, so not ruled out: a larger CP-SAT share on 2026 than the 60 deterministic seconds
  measured, and neighbourhood-sized re-solves, which is #101. `SolveRequest.starts`, `hints_for` and
  `_complete_hint` are the building block for it.
