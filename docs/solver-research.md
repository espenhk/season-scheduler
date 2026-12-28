# Solver research: what to build after local search and CP-SAT

Desk research for #82, the reading half of #2. Nothing here was built or
benchmarked. The aim is a shortlist that follow-up issues can be opened from,
and an honest look at the two backends already proposed (#101, #102).

Reading time: about fifteen minutes without the source list. Sources are at the
end, each marked with how much of it was actually read.

## Summary

1. **Deepen the annealer before adding a backend.** The best stand-alone
   algorithm in a 563-instance comparison of sports timetabling solvers was a
   simulated annealing with six move types and no external solver [1][4].
   Its authors and the comparison both credit the mix of moves. This repo's
   annealer has four moves and none of them changes which teams meet in which
   round. That is #99, and it needs a design change described below: from a
   circle-method start, both moves in #99 add nothing beyond the existing
   `swap_rounds` and `swap_teams` for the 12-team league (the circle method on
   2n teams is a perfect one-factorisation exactly when 2n-1 is prime: 11 is,
   15 is not).
2. **Build #101 as an improver on top of CP-SAT, not as a stand-alone search.**
   Matheuristics, which fix part of a schedule and re-solve the rest with an
   exact solver, took first and fourth place at ITC 2021 [1][2]. The one entry
   that added learned operator selection, as #101 proposes, was weak on its own
   and strong when started from someone else's good schedule [1][6]. It depends
   on #90 and #91 being fixed first.
3. **Add an exact joint starting assignment for the two leagues.** A small
   model that decides which club takes which line of the circle-method draw, for
   both leagues at once. This is where the decomposition literature fits this
   code base, and it targets the six dual clubs directly.

Not recommended now: the memetic backend (#102), a second exact backend on a MIP
or MaxSAT solver, and anything needing a system solver (MiniZinc, Choco).

Every recommendation is a hypothesis until the harness in #97 has measured it.
The literature's instances differ from this problem in ways listed below.

## The problem as this code base defines it

Two double round robins scheduled together: Eliteserien (16 teams, 240 matches)
and Toppserien (12 teams, 132 matches). Six clubs field a team in both. A
schedule is built in layers, and each backend searches only some of them.

| Layer | Decided by | `local` searches it with | `cpsat` searches it with |
|---|---|---|---|
| Pairings: who meets whom in which round | `rounds/round_robin.py`, circle method on a team order from `assign_placeholders` (#122); without one, a shuffle plus `align_dual_clubs` (`local`) or the data order (`cpsat`) | `swap_teams` (relabel two teams), off by default (#148), so the start decides this layer | not searched |
| Round to calendar slot | `slot_planner.py` | `swap_rounds`, within one leg | Level 1, rounds keep their order |
| Home or away | break-minimising default | `flip_orientation` on a mirrored pair | Level 1 |
| Day inside the slot | `greedy.py` | `shift_day` | Level 2 |
| Kickoff time | `rounds/kickoff.py`, after the search | not searched | not searched |

The rules live in `scoring/registry.py` as objects. Hard rules include rest
days, blackouts, venue double-booking, `club_home_clash` (a club's two teams are
never both at home on one day), leg ordering, and cup and UEFA commitments. Soft
rules are weighted and signed, and many are about dates rather than rounds:
preferred weekday, rest comfort, matches on other days, grass pitches at the cold
ends of the season. The rule that justifies the project is
`consecutive_home_days`: a dual club's two teams at home on back-to-back days.

Two properties decide how well any algorithm fits:

- **The scorer is a black box with a fast delta.** `DeltaScorer.propose(changed)`
  re-scores only what a move touched. Any search that mutates a schedule and asks
  for its cost gets every rule, including ones added later, for free.
- **A model-based solver has to re-state every rule.** `cpsat.py` does this by
  hand, and #90 documents the result: seven soft rules missing and weights that
  have drifted from the scorer. Each further model-based backend repeats that
  cost.

The `Scheduler` protocol (`solvers/base.py`) fixes the contract: honour `seed`,
`iterations` (exactly that many steps, reproducible), `time_budget_s`, `top_n`
options that differ on at least 15% of match dates (`select_diverse`), `replan`
(frozen matches never move), and report `SearchStats`.

## What the literature says

### Terms

- A **break** is two home or two away matches in a row for one team. A team's
  sequence of home and away is its **home-away pattern**.
- A schedule is **mirrored** when the second half repeats the first with venues
  swapped, and **phased** when every pair meets once in each half but in any
  order. This repo starts mirrored and becomes phased as soon as `swap_rounds`
  fires; `leg_ordering` keeps it phased.
- A **matheuristic** is a heuristic that calls an exact solver on sub-problems.

### ITC 2021

The 2021 International Timetabling Competition was on sports timetabling: a
double round robin for 16 to 20 teams, one match per team per round, nine
constraint types that may each be hard or soft [1][2]; the organisers' own
overview is [3]. Thirteen teams entered.
The final ranking of the six finalists [2]:

| Rank | Team | Method, as described in [1], [4], [5] |
|---|---|---|
| 1 | UoS (Southampton) | matheuristic on Gurobi, variable neighbourhood descent |
| 2 | Udine | simulated annealing, six move types, three stages, no MIP solver |
| 3 | Saturn (HSE) | not covered by the sources read |
| 4 | GOAL | fix-and-optimise on Gurobi |
| 5 | MODAL | plain MIP on Gurobi, CPLEX and Xpress, restarted repeatedly |
| 6 | TU/e | not covered by the sources read |

A follow-up study re-ran eight algorithms on 518 new instances plus the 45
competition ones [1]. Its measure is the relative gap to the best solution any
of them found, counted as 100% when an algorithm found nothing feasible:

| Algorithm | Method | Stand-alone gap |
|---|---|---|
| Udine | multi-neighbourhood simulated annealing | 12.83% |
| GOAL | fix-and-optimise (Gurobi) | 35.81% |
| UoS | matheuristic (Gurobi) | 35.94% |
| FBHS | decide home/away first, then opponents [10] (CPLEX) | 38.15% |
| DITUoIArta | CP-SAT plus simulated annealing (OR-Tools, Python) | 49.40% |
| DES | adaptive large neighbourhood search with a bandit (Gurobi) | 58.81% |
| Reprobate | pseudo-Boolean optimisation, off-the-shelf solvers | 73.34% |
| MODAL | plain MIP | 74.06% |

Points that matter here, all from [1] unless marked:

- No algorithm was best everywhere. Udine found feasible schedules on the most
  instances and FBHS was the most complementary to it.
- Monolithic exact models mostly failed to find any feasible schedule, even with
  commercial solvers: GOAL's own integer programme "failed to produce feasible
  solutions for most instances" [5], and Udine's CPLEX model "did not produce
  significant results" [4].
- DES, the entry closest to #101, found feasible schedules for 37 of 45
  competition instances and "most of our solutions have a notably higher
  objective than the best-known" [6]. Started from other teams' best schedules it
  then produced 17 new best-known results. Fewer than 10% of its neighbourhoods
  improved anything, and many small neighbourhoods beat few large ones [6].
- DITUoIArta, a CP-SAT plus annealing design in Python like this repo's two
  backends, had a 49.40% gap, so pairing the two techniques is no guarantee
  of a good result; weigh a further backend against deepening the annealer.
- The study's authors suggest hybrids: feed one algorithm's result to another.

### How far this transfers

Less than the tables suggest. ITC instances have no calendar: a round is an
abstract slot, so there is no day-within-slot layer, no weekday or kickoff
rule, and one league. Their hard part is the pairing layer, which this repo
barely searches. Run times were hours to days per instance [1]; the default
here is 180 seconds. And the matheuristics all ran on commercial MIP solvers,
which this project does not use.

### Simulated annealing on round robins

The move set everyone reuses comes from Anagnostopoulos et al. on the travelling
tournament problem, a benchmark that minimises travel in a double round robin
[7][8]. Five moves: swap home and away for a pair, swap two rounds, swap two
teams, and two partial versions that swap only part of a round or part of a
team's season and then repair the knock-on conflicts (an ejection chain). Their
annealer walks through infeasible schedules on purpose, raising and lowering the
penalty for violations as it goes, and reheats when stuck [7].

Udine's entry used those five plus a sixth made for phased schedules, because
the ordinary partial team swap "has quite disruptive side effects on the phase
structure" [4]. It ran three stages: hard rules only, then everything with
weighted penalties, then feasible moves only.

This repo already has three of the five moves and adapts move probabilities
as it runs (Udine tuned theirs offline). Two things differ. The two partial
moves are missing. And `_anneal` scores with `prune=True`, so a move that adds a
hard violation is always rejected: unlike both annealers above, it never steps
further into infeasible ground.

### Decomposition

Most published league schedules are built in steps rather than in one model.
The survey by Rasmussen and Trick names four [8]:

1. generate home-away patterns,
2. pick a set of patterns that can coexist,
3. build a timetable for placeholder teams,
4. assign real teams to the placeholders.

Doing the home/away steps first is **first-break-then-schedule**; fixing who
meets whom first is **first-schedule-then-break**. Nemhauser and Trick's
basketball schedule ran all four steps with integer programming and enumeration
[8][9]. Other examples in the survey: the Italian league in three integer
programming phases with constraints for clubs sharing a stadium, the Danish
league by a Benders decomposition that passes cuts between a pattern model and
a timetable model, and the German and Austrian leagues in three phases whose
last one "determines the exact date for each team since each slot covers more
than one day", which is this repo's day-within-slot layer [8].

This repo is schedule-first: the circle method fixes steps 1 to 3 in one go,
step 4 is a random shuffle patched by `align_dual_clubs` (the `swap_teams` move exists but is off by
default, #148), and
home/away is revisited afterwards. That is the `local` backend; `cpsat` builds
its pairings through `plan_competitions` without a shuffle and never calls
`align_dual_clubs`, so shortlist 3 would also be its first dual-club-aware
draw.

### Real leagues, and leagues scheduled together

Chile, Denmark and Norway report integer programming [8][12][13][14], and
Belgium reports a better schedule from splitting the problem in two [11]. The
Norwegian reference is a 2009 conference
talk by SINTEF, who were asked by the football association to help from the 2007
season; only its abstract is available, and it names integer programming and
"new patterns" [14].

Two sources address several leagues with shared clubs. Li, Davari and Goossens
schedule many amateur leagues at once so that a club's teams do not overload its
venue, with a MIP that sets when each team is at home plus a local search [15].
Burrows and Tuffley construct draws for two divisions with the same clubs so
that as many club pairs as possible meet in both divisions in the same round
[16]. [15] treats the coupling as a home-away pattern question, decided before
dates; [16] treats it as a draw question, which club pairs meet in the same
round, built from a one-factorisation. The draw angle supports shortlist 3.

## Approaches compared

Effort: S is days, M one to two weeks, L several weeks, for someone who knows
this code base.

| Approach | Maps onto this model as | Evidence | Soft rules | `top_n` diversity | New dependency | Effort | Verdict |
|---|---|---|---|---|---|---|---|
| Richer annealing moves (#99) | two more operators in `_MoveSet`, opening the pairing layer | strong [1][4][7] | all, via `DeltaScorer` | better: restarts stop sharing one pairing shape | none | M | **shortlist 1** |
| Fix-and-optimise / ALNS (#101) | free part of a finished schedule, re-solve it with CP-SAT | strong as a second stage, weak alone [1][5][6] | only what CP-SAT models (#90); scorer decides acceptance | inherits the options it improves | none beyond OR-Tools | L | **shortlist 2**, redesigned |
| Pattern-first joint start | exact team-to-placeholder assignment for both leagues | by analogy [8][15][16] | round-level ones only | several assignments by exclusion cuts | none beyond OR-Tools | S to M | **shortlist 3** |
| Parallel restarts (#100) | same search, more of it | consistent with [1] (MODAL relied on repeated runs) | all | more candidates for `select_diverse` | none | S | do it; not a new algorithm |
| Tabu search, late acceptance | another acceptance rule in `_anneal` | older work only [8]; not assessed | all | same as now | none | S | measured, not adopted: [solver-acceptance-rules.md](solver-acceptance-rules.md) (#126) |
| Memetic / genetic (#102) | population of schedules, crossover, short anneal | none among the eight in [1]; one 1995 hybrid in [8] | all | good in principle | none | L | not now |
| Monolithic MIP | all layers as 0/1 variables | poor even on commercial solvers [1][4][5] | must re-encode each (#90 again) | solution pool or cuts | none: OR-Tools bundles SCIP, HiGHS, CBC | L | no |
| MaxSAT / pseudo-Boolean | same model as clauses | poor [1] | re-encode each | hard | `python-sat` | L | no |
| MiniZinc, Choco | same model in another language | none read | re-encode each | solver-dependent | system binary or JVM | L | no |

### Dependencies and licences

Checked against PyPI metadata on 2026-12-10, except where marked.

| Package | Licence | `pip` alone is enough? |
|---|---|---|
| `ortools` (already optional here) | Apache 2.0 | yes, wheels for Linux and macOS. The installed 9.15 also answers `CreateSolver` for SCIP, HiGHS and CBC |
| `highspy` (HiGHS) | MIT | yes |
| `pyscipopt` (SCIP) | MIT wrapper; SCIP itself Apache 2.0 (from memory) | yes: platform wheels on PyPI (that they bundle SCIP is from memory) |
| `mip` (Python-MIP, CBC) | EPL 2.0 | yes |
| `pulp` | MIT | yes; CBC is an extra |
| `python-sat` | MIT; bundled solvers carry their own licences (from memory) | yes |
| `alns` | MIT | yes, but pulls in `numpy` and `matplotlib` |
| `deap` | LGPL | yes |
| `minizinc` | MPL 2.0 | no: a driver for a MiniZinc install (from memory) |
| Choco | BSD-style (from memory) | no: Java |

None of the shortlist needs a new package. The `alns` library is a thin loop
around user-written operators; the loop is the easy part, so it is not worth a
dependency.

## The two existing proposals

### #101, ALNS with learned operator selection

Its premise, that fix-and-optimise methods were among the strongest ITC entries,
holds: GOAL's fix-and-optimise came fourth, and the winner was a matheuristic of
the same family (its paper could not be opened, so the detail is from [1]).
Three things in the design do not follow from the evidence.

- **Stand-alone search.** The one ALNS entry was not a finalist and had the
  third-worst gap in [1]. Its value was as a second stage. #101 starts from the
  greedy schedule; it should start from annealed ones.
- **Learned operator selection as the headline.** DES used the proposed bandit
  (UCB) and still improved on fewer than one try in ten. Its design aimed each
  neighbourhood at a currently violated constraint, and its authors report that
  many small neighbourhoods worked better than few large ones [6]. #101's
  "worst-scoring events" operator is the part to keep; the bandit is a small
  addition for later.
- **Greedy repair as the default.** Every successful destroy-and-repair entry repaired exactly.
  `greedy._placement_cost` is, by its own docstring, a crude ranking whose
  weights are not the scorer's. A repair built on it mostly produces schedules
  the acceptance test throws away.

Two dependencies are missing from #101. The exact repair optimises CP-SAT's
objective, which #90 shows is a drifted subset of the scorer, and reproducible
`iterations` runs need the deterministic CP-SAT mode from #91.

### #102, memetic algorithm

None of the eight algorithms in [1] and none of the methods identified among
the six finalists is population-based. The survey has one evolutionary hybrid,
from 1995, for the NHL [8]. That is absence of evidence, not proof it would
fail, but there is nothing to justify a large build.

The design has a specific problem too. Its first crossover takes one league
whole from each parent and then "re-aligns dual clubs". The coupling between
the leagues is the point of this project, and that operator cuts along it, so
the alignment both parents had optimised is what gets thrown away. The other
two crossovers are a batch of round swaps and a batch of orientation flips,
which the annealer already does one at a time with delta scoring.

The diversity argument is real but cheaper to meet: restarts already feed
`select_diverse`, and #100 multiplies them. Recommendation: leave #102 open and
unscheduled, and revisit only if #97 shows restarts converging on one shape.

## Shortlist

### 1. Partial moves and a non-canonical start for `local` (refines #99)

**Why.** It is the best-supported step [1][4], adds no dependency, and every
rule keeps working through `DeltaScorer`.

**A finding that changes #99.** Both partial moves repair themselves by
following a chain, and the chain's length depends on the starting draw. Running
this repo's `circle_method_rounds` shows:

| League size | Partial round swap | Partial team swap |
|---|---|---|
| 12 teams | all 55 round pairs chain through all 12 teams: identical to `swap_rounds` | all 66 team pairs need all 10 other rounds: identical to `swap_teams` |
| 16 teams | 45 of 105 round pairs split into smaller pieces | 60 of 120 team pairs close within 2 or 4 rounds |

So #99 as written adds nothing for Toppserien beyond the existing swaps. The draw needs to vary as well.
Udine's authors list starts "not restricted to the canonical pattern" as future
work [4]. [1] also suggests a move by Januario and Urrutia, for reducing
breaks (not read).

**Sketch.** No new class; `LocalSearchScheduler` stays `name = "local"`.

- `terminliste/solvers/local_search.py`: operators 5 and 6 in `_MoveSet`, both
  built on one primitive: matches in the same league and leg exchange their
  `round_index`, `slot` and `date`. Never rewrite the teams of a match. Keeping
  each match's teams and orientation fixed is what preserves "one home, one
  away per pair" and the `_mirror_of` map without extra work.
  - Partial round swap: two rounds of a leg are two perfect matchings; together
    they form closed loops of teams. Exchange the matches of one loop.
  - Partial team swap, phased form: for teams A and B and a set of rounds in
    one leg where they face the same opponents, A's match and B's match against
    each such opponent trade rounds.
- `terminliste/scoring/incremental.py` and `terminliste/solvers/local_search.py`:
  `round_index` becomes mutable, so it joins `_Fields` and the scorer's
  `_round_matches` index (`incremental.py`) and `_Snapshot` (`local_search.py`).
  This is most of the work, and `tests/scoring/test_incremental.py` is the
  check.
- `terminliste/rounds/round_robin.py`: a second generator that builds a random
  valid draw (backtracking over rounds, seeded), used for some restarts.

**Contract.** `seed`: same RNG stream, so results change once and are then
stable. `iterations`: one chain is one move. `time_budget_s`: `_anneal` already
re-paces from measured speed, so slower moves need no change. `top_n`: restarts
stop sharing a pairing shape. Note `Candidate.assignment()` keys on a string
containing the round number, so a fixture that changed round counts as
different whatever its date, and `divergence` should key on league, leg and
pairing instead. `replan`: both moves off, like the two coarse moves.

**Open question for #97.** A partial move shifts several matches at once and
will often add a rest or clash violation that a later move would clear. With
`prune=True` those are all rejected. Whether to let these two operators through
at a finite penalty, as [4] and [7] do, is worth measuring. *Built in #127 (`docs/solver-infeasible-walk.md`), off by default; at the annealer's own temperatures the walk barely engages, and the temperature range where it does is being measured there.*

**Effort.** M.

*Built in #99; measured in `docs/solver-benchmark.md`, where it showed no
score difference at the sample sizes run.*

### 2. `alns`: fix-and-optimise on top of the annealer (reshapes #101)

**Why.** It is the combination the evidence supports: a strong search to get
close, exact re-optimisation of small parts to finish [1][6]. CP-SAT stands in
for the commercial solvers. CP-SAT already runs generic neighbourhood search of
its own (`use_lns` is among its parameters); the gain here would come from
neighbourhoods that follow the schedule's structure.

**Sketch.** `terminliste/solvers/alns.py`, class `AlnsScheduler`,
`name = "alns"`, registered in `get_scheduler` and loaded lazily like `cpsat`.

1. Run the annealer for a share of the budget and keep its `top_n` options with
   their working states. This needs `_anneal`, `_MoveSet` and `WorkingMatch`
   exposed under public names, as #102 also noted.
2. For each option in turn, repeat: pick a neighbourhood, re-solve it with
   everything else fixed, score the result with `DeltaScorer.propose(changed)`,
   keep it if the cost dropped.

Neighbourhoods, each freeing roughly 5% of matches to start:

- the matches named in the worst-scoring events of the current `Score`,
- one dual club: both teams' matches, free in orientation and day,
- a window of rounds in one league plus the other league's rounds that overlap
  it in the calendar, free in slot and day,
- one team's matches in a window.

Grow a neighbourhood type when its sub-solve finishes early and shrink it when
it hits its limit, as DES did [6]. Choose types uniformly at first.

The repair reuses `cpsat.py`: `_build_level_one` and `_build_level_two` gain an
argument naming the fixed assignments. That refactor is the bulk of the work.
The pairing layer stays fixed; freeing it would need a new model.

**Without OR-Tools.** #101 requires the backend to work without it. The honest
options are a repair that runs `_anneal` on the freed matches with everything
else pinned, which keeps every rule, or to require OR-Tools as `cpsat` does. The
first is a focused local search and must beat plain `local` in #97 to earn its
place.

**Contract.** `seed`: seeds the annealer, the neighbourhood choice and every
sub-solve. `iterations`: the annealing share is exact; the rest becomes a fixed
number of sub-solves, each single-worker with `max_deterministic_time` (#91).
`time_budget_s`: wall-clock split between the phases, sub-solves capped.
`top_n`: improves the options `select_diverse` already chose, one at a time,
then re-checks divergence. `replan`: frozen matches are never freed and only
days are freed, as `_solve_replan` does. `progress` once per sub-solve.

**Order.** After #90, #91 and #97. **Effort.** L.

### 3. Pattern-first joint start

**Why.** Which club gets which line of the draw decides, before any date is
chosen, on which rounds a dual club's two teams are both at home. Today that is
a seeded shuffle followed by a heuristic (`align_dual_clubs`); the
`swap_teams` move exists but is off by default (#148), so the start decides it. The literature treats it as an assignment problem solved
exactly [8], and the multi-league work makes it the place where leagues are
coupled [15][16]. The evidence is by analogy: none of those problems is this
one, and the current heuristics may already capture most of the gain.

**Sketch.** `terminliste/solvers/pattern_start.py`, a function rather than a
`Scheduler`:

```python
def assign_placeholders(
    request: SolveRequest,
    slot_plans: dict[str, SlotPlan],
    count: int,
) -> list[dict[str, list[str]]]:
    """Up to `count` team orders per league, best first, each differing from
    the ones before it."""
```

- Variables: one boolean per (team, placeholder) in each league, each team and
  each placeholder used once.
- Objective, using only what depends on team, round and home/away: back-to-back
  home days for a dual club (from the slot plan's dates for both leagues), a
  home slot that would force a same-day clash or has the venue blacked out on
  every day, hard and soft fixed home dates, rivalry fixtures on their date,
  grass clubs away in round one. Weights are read from the constraint objects,
  never restated (the lesson of #90). The club terms pair one variable from each
  league: 6 clubs x 16 x 12 products, a small model.
- `count` options come from re-solving with earlier answers excluded by a
  minimum distance.
- Hook: `plan_competitions` already shuffles the team order with `rng`; give it
  an explicit order instead. Restart *i* of `local` takes assignment *i*, and
  `cpsat` and `alns` can take the first.
- Without OR-Tools: a pairwise-exchange hill climb on the same objective, or
  simply the current path.

**Status (#122).** Built as sketched, with `plan_competitions(team_order=...)`
as the hook, and **off by default** for both backends. `pattern_start` (default
false) in `LocalSearchSettings` and `CpSatSettings` turns on the joint starting
draw (#122); `get_scheduler(name, {"pattern_start": True})` sets it, a
constructor keyword of the same name overrides the setting, and the grid-search
rig can sweep it once its boolean parsing (#150) is on main. A default `local` run is therefore the run it was before, and
`test_partial_moves` still pins its digest. The reason is the measurements below:
the starting draw is clearly better than the heuristic, but a finished schedule
is not measurably better, and the `cpsat` result is inconclusive. `assign_placeholders` also solves
the objective with a pairwise-exchange hill climb and hands CP-SAT its answer as
a hint and a floor, because a short solve alone ended below the hill climb's
value. Hard terms are scaled by the scoring's own `HARD_PENALTY`, and forced
clashes are charged for any two teams on one ground (or one club's two sides)
both at home in rounds pinned to one day: a single-day slot, a fixed-date or
full-round-date round, or the final round under `final_round_same_slot`.

*Combination with the random draw (#99).* `team_order` assigns teams to the
circle method's positions, whose home/away pattern the objective reads. A random
draw has other pairings and patterns, so the two are never combined:
`plan_competitions` rejects both together, random-draw restarts keep the shuffle
plus `align_dual_clubs`, and the circle-method restarts take the assignments in
order. Computing an assignment against a random restart's own draw would mean
reproducing that restart's random state ahead of time, which is more than a
small change.

*CP-SAT (#91).* The draw runs on the scheduler's meter, so deterministic mode
applies to it. Its time is capped at 3% of the budget (at least 0.2 s) and
counted against the passes' budget. If the drawn order leaves pass 0 without a
match-day assignment (it did on the bench `small` world at `--iterations 400`,
seed 1, which the data order solves), the problem is rebuilt on the data order
and retried, allowed one minimum pass past the budget so a small budget still
yields a schedule; the result carries a note.

Measured with `scripts/measure_pattern_start.py` on the head after #151, the
shared 4-core machine at load average 2.1 at the start and 3.0 at the end (other
agents' jobs), one run each, seeds 1 to N, paired per seed. The starting draw,
10 seeds, 2026 without cups, circle method (`draws`):

| Initial schedule | Shuffle | Shuffle + `align_dual_clubs` | With the draw |
|---|---|---|---|
| Back-to-back home days | 25.6 | 34.7 | 38.9 |
| Soft score (mean, sd) | 1721 (113) | 2015 (98) | 2299 (27) |

The draw costs about 2 s per call. Full solves through the benchmark harness
(#97, 2026 world with its cups), best option's 0-100 points, mean (sd), paired
difference with the over-seeds standard error:

| Command | Without the draw | With the draw | Paired difference | Seeds ahead |
|---|---|---|---|---|
| `local --seeds 8 --seconds 40` | 88.22 (0.37) | 88.29 (0.47) | +0.06, 0.3 se | 3 of 8 |
| `local --seeds 8 --iterations 15000` | 87.19 (0.48) | 87.48 (0.57) | +0.29, 1.1 se | 5 of 8 |
| `local --seeds 8 --iterations 15000 --random-draw-share 0` | 87.47 (0.41) | 87.90 (0.47) | +0.43, 1.8 se | 4 of 8 |
| `cpsat --seeds 8 --budget 40` | 51.01 (29.84) | 37.33 (31.00) | -13.68, -0.7 se | 3 of 8 |
| `cpsat --world small --seeds 12 --iterations 400` | 94.22 (3.54) | 94.96 (1.69) | +0.74, 0.7 se | 5 of 12 |

`cpsat` on 2026 at 40 s: feasible on 5 of 8 seeds without the draw and 3 of 8
with it (the draw gained seeds 3 and 4 and lost 2, 5, 6 and 7; 0 of 8 runs needed
the retry and none returned no schedule). On the small world at 400 iterations all
12 runs were feasible in both arms and 1 of 12 (seed 1) needed the retry.

Read it as follows. Before any search the draw clearly beats the heuristic, which
is what the feature does. After a search it does not clear noise for `local` at
either budget (0.3 and 1.1 se; 1.8 se when every restart can take it, which is
the closest, and still short of the 2 se the defaults here are set by), and for
`cpsat` the result is inconclusive: this run is -13.68 at -0.7 se with 3 of 8
seeds feasible against 5 of 8, a rerun at lower load (4 seeds, 40 s) gave +20.57
at 1.5 se with 3 of 4 against 2 of 4, and the earlier run on an older head had 4
of 5 against 2 of 5, so the sign flips between runs and feasibility at 40 s
depends on wall time under load. Nothing clears 2 se and feasibility is not
clearly better, so by the rule that sets the other defaults it is off for both,
and kept for whoever turns it on. Earlier runs, made before the random draw and
the other changes of #139-#151 and kept here, dated, for comparison, showed more
(`local` +0.72 at 3.0 se with 4000 iterations and 8 seeds; `cpsat` +23.6 at
1.3 se with feasibility 2 of 5 to 4 of 5); they do not describe this head.

**Contract.** `seed`: tie-breaking and the CP-SAT seed. `iterations`:
deterministic limit, single worker. `time_budget_s`: capped at a few percent.
`top_n`: structurally different starts by construction. `replan`: not used; a
re-plan reuses its fixtures.

**Effort.** S to M. `tests/integration/test_integration_coupled_leagues.py`
already measures what coupling is worth and is the natural check.

## Suggested order

1. #97 (harness) and #81 (multi-solver entry point). Nothing here should merge
   on argument alone.
2. #100 (parallel restarts): cheap, and it sets the bar new work must clear.
3. Shortlist 3, then shortlist 1 (#99 with the changes above).
4. #90 and #91, then shortlist 2 (#101 with the changes above).
5. #102 stays unscheduled.

## Sources

Marked **full** (read in full), **abstract** (abstract or landing page only), or
**not read** (cited through another source, named in brackets).

1. Van Bulck, Goossens and eight others, "Which algorithm to select in sports
   timetabling?", 2023. <https://arxiv.org/abs/2309.03229>. **full** for the
   algorithm descriptions, results and conclusion.
2. ITC 2021 competition site, problem statement and final ranking.
   <https://robinxval.ugent.be/ITC2021/>. **full**.
3. Van Bulck and Goossens, "The international timetabling competition on sports
   timetabling (ITC2021)", EJOR 308, 2023.
   <https://doi.org/10.1016/j.ejor.2022.11.046>. **not read** (via [1], [2]).
4. Rosati, Petris, Di Gaspero and Schaerf, "Multi-neighborhood simulated
   annealing for the sports timetabling competition ITC2021", Journal of
   Scheduling 25, 2022. <https://link.springer.com/article/10.1007/s10951-022-00740-y>. **full**
   for method and conclusions.
5. Fonseca and Toffolo, "A fix-and-optimize heuristic for the ITC2021 sports
   timetabling problem", Journal of Scheduling 25, 2022.
   <https://link.springer.com/article/10.1007/s10951-022-00738-6>. **abstract**.
6. Phillips, O'Sullivan and Walker, "An adaptive large neighbourhood search
   matheuristic for the ITC2021 Sports Timetabling Competition", PATAT 2021.
   <https://www.patatconference.org/patat2020/proceedings/papers/38.ITC2021_paper4.pdf>.
   **full**.
7. Anagnostopoulos, Michel, Van Hentenryck and Vergados, "A simulated annealing
   approach to the traveling tournament problem", Journal of Scheduling 9, 2006.
   <https://link.springer.com/article/10.1007/s10951-006-7187-8>. **abstract**; the moves as
   described in [4] and [8].
8. Rasmussen and Trick, "Round robin scheduling - a survey", EJOR 188, 2008.
   Preprint: <https://mat.tepper.cmu.edu/trick/survey.pdf>. **full** for
   terminology, constraints and the decomposition and annealing sections.
9. Nemhauser and Trick, "Scheduling a major college basketball conference",
   Operations Research 46, 1998. **not read** (via [8]).
10. Van Bulck and Goossens, "First-break-heuristically-schedule: Constructing
    highly-constrained sports timetables", Operations Research Letters 51, 2023.
    <https://www.sciencedirect.com/science/article/abs/pii/S0167637723000561>.
    **abstract**; results as reported in [1].
11. Goossens and Spieksma, "Scheduling the Belgian Soccer League", Interfaces
    39, 2009. <https://pubsonline.informs.org/doi/10.1287/inte.1080.0402>. **abstract**.
12. Durán and others, "Scheduling the Chilean Soccer League by Integer
    Programming", Interfaces 37, 2007.
    <https://pubsonline.informs.org/doi/10.1287/inte.1070.0318>. **abstract**.
13. Rasmussen, "Scheduling a triple round robin tournament for the best Danish
    soccer league", EJOR 185, 2008.
    <https://ideas.repec.org/a/eee/ejores/v185y2008i2p795-810.html>.
    **not read** (via [8]).
14. Flatberg, Nilssen and Stølevik, "Scheduling the topmost football leagues of
    Norway", talk at EURO 2009.
    <https://www.sintef.no/publikasjoner/publikasjon/0198cc46d112-bccb6f37-21ea-4dc6-90c5-1a776977781b/>.
    **abstract** (a talk; no paper found).
15. Li, Davari and Goossens, "Multi-league sports scheduling with different
    leagues sizes", EJOR 307, 2023.
    <https://ideas.repec.org/a/eee/ejores/v307y2023i1p313-327.html>. **abstract**.
16. Burrows and Tuffley, "Maximising common fixtures in a round robin tournament
    with two divisions", 2015. <https://arxiv.org/abs/1502.06664>. **abstract**.

The numbers in the table under shortlist 1 were computed from
`terminliste.rounds.round_robin.circle_method_rounds` for 12 and 16 teams, one
leg, by following each chain to closure. They are not from a paper.
