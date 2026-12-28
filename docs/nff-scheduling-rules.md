# What NFF's fixture lists are built on, and how our settings compare

Researched 27 December 2026, extended 28 December 2026 (#229). Recommendations rest on **stated** requirements: regulations, and
statements by NFF, Norsk Toppfotball (NTF), Toppfotball Kvinner (TFK) or SINTEF, which computes the
lists. Where matches ended up is not treated as evidence that something is allowed or wanted.

Labels used below:

- **Rule**: written regulation.
- **Stated**: a principle NFF, NTF, TFK or SINTEF has described publicly.
- **Observed**: read off published lists. Context only; no value is recommended on this alone.
- **Inferred**: our own reading, not said by any source.

## Summary

1. NFF publishes no complete list of scheduling parameters. NTF does publish an order of priority for
   the calendar: the men's national team, then clubs in UEFA competitions, then the two top men's
   divisions, then the cup [NTFS]. The regulations fix very little: a home and an away match per pair,
   no obligatory matches on two consecutive days, a simultaneous final round, and 48 hours' notice of
   changes.
2. `min_rest_days: 2` is directly supported around UEFA qualifiers (SINTEF: at least two free days
   before and after). For ordinary league and cup matches the written floor is lower: one free day.
3. The largest stated principles we lack are club wishes and moving matches *forward* to spring for
   clubs in Europe.
4. #131: keep the FIFA window strict, first day included. Called-up players must be released by
   Monday morning and may not play for their club during the release period.
5. Our weights, `comfortable_rest_days: 5`, the 8 h travel limit and the 4-round rematch gap have no
   NFF source. They are project choices.

6. Days and kickoffs are set three or four times a season. For 2027 rounds 1-9 (Eliteserien) and 1-5
   (Toppserien) have them; the next selection is on 22 April
   ([below](#how-days-and-kickoff-times-are-fixed-after-publication)).
7. The owner's answers to what the sources left open are in [Decided by the owner](#decided-by-the-owner).

## Findings

### Who sets the list, and in what order of priority

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| NFF's executive board (Forbundsstyret) announces the season's fixture list by 1 March, with time, place and ground. | Rule | [K] § 11-1(1) | High |
| The matches are set up and administered by NFF. | Rule | [E], [T] 4.1 | High |
| The 2027 lists were made by NFF in dialogue with NTF, TFK, TV 2, Amedia and Fotball Media, with SINTEF. The head of NFF's competitions department speaks for them. | Stated | [ES27], [TS27] | High |
| NTF and NFF agree on a group of six, three from each, that draws up and adopts the list with match dates for the two top men's divisions. | Stated (NTF, about 2022) | [NTFS] | Medium: undated page, not confirmed by NFF |
| Priority when the master calendar is drawn up: (1) men's national team, (2) adaptations for UEFA club competitions, (3) Eliteserien and OBOS-ligaen, (4) the cup. | Stated (NTF, about 2022) | [NTFS] | Medium: the same page |
| League matches go to weekends as far as possible, the cup normally to midweek. | Stated (NTF, about 2022) | [NTFS] | Medium |
| As few Eliteserien matches as possible at the same time as Toppserien. | Stated aim (NTF, about 2022) | [NTFS] | Medium |
| The process: clubs send wishes and constraints, the media companies theirs, SINTEF computes drafts over a couple of weeks; some wishes are marked "M" (must). | Stated (2017) | [SINTEF] | Medium: old |
| What weighed most for 2027: coordination between competitions, adaptation for clubs in Europe, club wishes and constraints, the rights holder's wishes. | Stated, unranked | [TS27] | High |

### Rest between matches

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| No club can be ordered to play obligatory league and/or cup matches two days in a row. | Rule | Eliteserien [E] and Toppserien [T] 1.6; men's [NM-M] and women's cup [NM-K] 1.12 | High |
| Clubs in European qualifying are to have at least two free days before and two after those matches. | Stated (2017) | [SINTEF] | Medium: explicit, but old and second-hand |
| A match postponed for international duty may only be refitted if the opponent then plays no more than two matches in any six-day period, and before the second-last round. | Rule, for that case only | Kampreglementet [K] § 11-4(3) | High |
| The list must accommodate Norwegian clubs' UEFA participation. | Stated, yearly | [ES24], [ES25], [ES26], [ES27], [TS26], [TS27] | High |

Does the two-day rule reach the league phase and the knockout rounds? No source says so. NFF's moves
fit it: in February 2026 it moved Sarpsborg 08 v Bodø/Glimt from Sunday 15 to Saturday 14 March [GL26],
when a Sunday match could have been two days before a Champions League match [NRK26], which leaves one
free day. In May it marked two round 21 matches as movable to the Saturday if the clubs reached the
Europa League [ES26-13]. That NFF was applying two free days is **inferred**.

The regulations' two-day ban names "serie- og/eller cupkamper"; whether it covers a UEFA match next
to a domestic one is not stated.

### Moving matches for European clubs

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Clubs in European qualifying are given the opportunity to move matches (five clubs in 2025). | Stated (NTF) | [ES25] | High |
| NFF publishes these as "E-cup-tilpasning" / "Ecup-flyttinger": summer matches brought forward to April or May when the list is made. | Stated | [ES24], [ES25], [ES26], [ES27], [TS26], [TS27] | High |
| Neither the match regulations nor the leagues' regulations give a club in Europe a right to a postponement. NFF may change the published list with 48 hours' notice; for the February 2026 cup match it said the clubs had to agree. | Rule read as a whole; the agreement is stated | [K] ch. 11, [E], [T], [NRK26] | High |
| Clubs in Europe could move up to two home matches in the qualifying period. NTF wanted three, and a home match set between the two play-off legs when the list is made. | Stated (NTF), as of 2022; the rest a proposal | [NTFS] | Medium: whether it was adopted is not known |
| NFF's 2027 master calendars name days for such moves ("E-cuptilpasning"): men 28 April, 9 May and 19 May; women 12 May, 26 May, 4 August, 18 August and 15 September. | Stated | [HTM27], [HTK27] | High |
| 2027 matches involving Viking and Bodø/Glimt that are marked with a star may move if the clubs are still in the Champions League. | Stated | [ES27] | High |

Examples, with the original round's dates:

- 2025: nine matches. Brann v Strømsgodset (9-10 Aug) to 10 April; Bodø/Glimt v Viking (23-24 Aug)
  to 28 May.
- 2026: Tromsø v Lillestrøm (25-26 Jul) to 15 April; Tromsø v Brann (8-9 Aug) to 29 April;
  Bodø/Glimt v Start (15-16 Aug) to 30 April.
- 2027: five matches from rounds 16 and 18, moved to 28 April and 8 May.
- Toppserien 2026: three round 14 matches (29 Aug) to 28-29 April.

No source says a club gets the weekend *between* two legs free as a right. A home match there is
something NTF has proposed, for the play-off round only.

### Home and away sequences, first and last rounds

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Home and away should ideally alternate. That is impossible for everyone, so each team gets a double home and a double away. | Stated (2017) | [SINTEF] | Medium |
| A team that starts at home finishes away. | Stated (2017) | [SINTEF] | Medium |
| Three home or three away matches in a row are to be minimised. This was a stated criterion for where to move round 12 in 2026. | Stated | [R12] | High |
| Two home or two away matches to open the season need a reason. In 2027 Lillestrøm open with two away because Åråsen is being re-laid, which forced one team to open with two at home. | Stated; that this is normally avoided is **inferred** | [ES27] | Medium |
| All final-round matches are played at the same day and time. | Rule | [E], [T] 4.3; [K] § 11-1(1) | High |
| Teams flying to the final round must arrive the day before. | Rule | [E], [T] 12.1 | High |

### Second half versus first half

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Everyone meets twice, once home and once away. | Rule | [E], [T] 4.1 | High |
| The longest possible distance to the reverse fixture is desirable (a criterion for the round 12 move). | Stated | [R12] | High |
| A mirrored second half, or any minimum number of rounds between meetings. | No rule found | | |

**Observed**, by original round number: neither league's 2026 or 2027 list is mirrored, and all first
meetings fall in the first half. The shortest distance between meetings was 4 rounds in Eliteserien
and 3 in Toppserien. Matches moved forward for Europe can break the halves by date.

### International windows, championships and holidays

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Men's window: nine days from Monday morning to Tuesday night. September-October is 16 days from 2026. | Rule | [FIFA] Annexe 1, art. 1(4) | High |
| Men: release and travel "no later than Monday morning". Women: Monday morning for type I windows, Tuesday morning for type II. | Rule | [FIFA] art. 1(7), women's section (6) | High |
| A called-up player may not play for the club during the release period, unless the association agrees otherwise. | Rule | [FIFA] art. 5 | High |
| World Cup finals: release by the Monday of the week before the week the tournament starts. | Rule | [FIFA] art. 1(7) | High |
| A club with two regular players on national-team duty can claim a postponement, within limits. | Rule | [K] § 11-4 | High |
| Rosenborg and Brann play at home on 16 May by agreement. | Stated (2017) | [SINTEF] | Medium: may have changed |
| Four clubs always get a home match on 16 May: Viking, Rosenborg, Brann and Vålerenga. | Press report (2023), read only as a search excerpt: the article is paywalled | [RB23] | Low |
| Bodø/Glimt and Tromsø meet on 16 May when in the same division, taking turns at home. | Stated by Bodø/Glimt as a tradition | [GL16], [GL22] | High as a tradition; no NFF rule found |
| Ban on 17 May, Good Friday, Easter Sunday or Sankthansaften. | No rule found | | |
| Easter Sunday is not closed: NTF announced the 2024 season as starting on "1. påskedag". | Stated | [ES24] | High |
| Avoiding fellesferien. | No rule or statement found | | |
| Fellesferien 2027 is 12-30 July, weeks 28-30. A joint recommendation, not law. | Stated by NHO Byggenæringen and Fellesforbundet | [BNL27] | High |
| Clubs plan the players' holiday from the master calendar's last round before the summer break. In 2026 NFF moved two matches back to the Friday for that reason. | Stated | [R11] | High |
| Under-21 finals: release is not compulsory under FIFA's rules, but a club with two regulars away can claim a postponement, for the first match of the tournament period only. | Rule | [FIFA] art. 1(2) and (6); [K] § 11-4 | High |

### Season edges and pitches

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| NFF's board adopts the master calendar (hovedterminliste) first; fixtures are fitted into it. | Stated; the order is **inferred** | [HT27] | High |
| The pitch, grass or artificial, must be available for the whole national season. | Rule | [E] 5.7; [T] section 5 | High |
| Eliteserien pitches must have heating or an equivalent system, so there is no frost during matches. We found no such clause for Toppserien. | Rule | [E] 5.5 | High |
| Clubs' pitch replacement work limits the list. | Stated | [ES24], [ES25], [ES27] | High |

### Clubs, stadiums, TV, police and travel

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Club wishes and constraints are a main input: 102 for 2025; 46 of 51 met in 2017, some marked "M" (must). | Stated | [ES25], [SINTEF] | High |
| Competitions are coordinated to avoid clashes. For 2027 that includes local clashes between Eliteserien and OBOS-ligaen. | Stated | [ES24]-[ES27], [TS26], [TS27] | High |
| An arena should be the home of at most two clubs in NFF-run divisions. | Rule ("bør") | [E], [T] 3.4 | High |
| Rosenborg v Molde is set up as a "dobbeltoppgjør" at Lerkendal for the women's and men's teams: Toppserien round 15 (11-12 September 2027) and Eliteserien round 22 (10-13 September). NFF does not say the two matches share a day; the round windows allow consecutive days. | Stated | [TS27], [ES27] | High |
| Kickoffs are set by NFF, NTF and the rights holder, in 3-4 selection periods. | Rule | [E] 4.3 | High |
| The media deal then in force added "Derbylørdag" and "Supersøndag". | Stated (2017) | [SINTEF] | Low for today |
| Police wishes can move a match after publication: Lillestrøm v Rosenborg went from Saturday 8 to Sunday 9 August 2026, swapped with Start v Fredrikstad, because earlier meetings had led to disorder. NFF, NTF and TV 2 gave weight to the police's advice. | Stated (one case) | [POL26] | High for the case |
| Police limits as a criterion when the list is made. | Nothing found | | |
| Travel distance, flights, winter or darkness in the north as scheduling criteria. NTF lists distance and climate only among criteria for reviewing the league format. | Nothing found | [NTFS] | |

### Moving a published match

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| At least 48 hours' notice unless both clubs accept less. | Rule | [E], [T] 4.4; [K] § 11-2 | High |
| Postponements for illness, sudden events, weather or safety. | Rule | [K] §§ 11-3, 11-5 | High |
| A postponed match is played as soon as possible. | Rule | [K] § 11-6 | High |
| Fixed league reserve dates. | The men's 2027 calendar has one, 1 December ("Utsatte kamper"). The women's labels a cup reserve for European clubs on 7 April | [HTM27], [HTK27] | High |

## How days and kickoff times are fixed after publication

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| NFF, the league body (NTF or TFK) and the rights holder set kickoffs together, under the TV agreement. Final dates and times come in 3-4 selection periods a season. | Rule | [E], [T] 4.3 | High |
| 2027: Eliteserien rounds 1-9 and Toppserien rounds 1-5 have days and kickoffs, as do the matches moved for Europe. The next Eliteserien selection is on 22 April. Which rounds it covers is not said, and no date is given for the ones after. | Stated | [ES27], [NTF27], [TS27] | High |
| 2027: TV 2 has Eliteserien and Toppserien; Amedia has OBOS-ligaen from this year. | Stated | [MED26], [ES27] | High |
| 2025's plan: rounds 1-9 with the list, 10-15 early in May, 16-23 early in July, 24-30 early in September. | Stated | [ES25] | High |
| 2026 in practice: rounds 10-11 on 28 April, 13-22 on 26 May; Toppserien 8, 10 and 11 on 9 April, 19-22 on 14 September. | Stated | [ES26-10], [ES26-13], [TS26-8], [TS26-19] | High |
| Only 48 hours' notice is guaranteed. The 2026 selections came about four to seven weeks before the first round they covered. | Rule; the weeks are **observed** | [E], [T] 4.4 | High |
| A longer notice period, or a cap on how often a club is moved, in the 2023-2028 agreement. | Nothing found. The 2017-2022 agreement had both: at least eight weeks, and limits on Monday matches | [NSA] | |
| Matches can move again for UEFA progress. The 2027 list stars six in rounds 1, 3 and 4. | Stated | [ES27] | High |
| Undated rounds are windows: most Eliteserien rounds Friday to Monday, Toppserien Saturday and Sunday. | Stated | [NTF27], [TS27] | High |
| Toppserien's main round is Saturday at 14:00, with some big matches on Friday at 18:00. | Stated (2026) | [TSTV] | High for 2026 |
| Standard Eliteserien slots in the current agreement. | No list published | | |

**Observed** in the dated 2027 rounds. Eliteserien, rounds 1-9 without the 16 May round: 42 of 64
matches on Sunday (most at 17:00, others at 14:30 and 19:15), 16 on Saturday (14:00, 16:00, 18:00), 5
on Friday and 1 on Monday (19:00). Toppserien, rounds 1-5: 20 of 30 on Saturday (14:00 or 16:00), 10 on
Sunday (14:30 or 17:00).

**What to assume for a round without days.** Any day in the round's window is possible. If one day
must be named, use Sunday for Eliteserien and Saturday for Toppserien, and mark it provisional: NFF's
own match system does this, with 17:00 and 14:00 [FIKS-E], [FIKS-T]. Exceptions there: Toppserien rounds 6, 7 and
17 stand on the Sunday, and two round 11 matches (KFUM v Kristiansund, Strømsgodset v Fredrikstad)
on Monday 14 June at 10:00, inside the men's FIFA window, which looks like a placeholder (**inferred**). A plan
should therefore not depend on a match falling on one day of its window, and rest around UEFA and cup
dates should be checked for the whole window.

The system and the articles also disagree on a few matches. The baseline follows the articles:

- Lillestrøm v Kristiansund: 14 April in the system, 28 April in [ES27] and at the club [LSK27].
- Rosenborg v Haugesund (women, round 1): Lerkendal in the system, Koteng Arena at the club [RBKW27].
- Rosenborg v Molde (women, round 15): Koteng Arena in the system, Lerkendal in [TS27].

## Our settings against the evidence

"Silent" means no stated requirement was found, so the value stays a project choice.

| Our setting | Stated evidence | Recommendation |
|---|---|---|
| `min_rest_days: 2`, UEFA | Supports, for qualifiers | Keep 2 |
| `min_rest_days: 2`, league and cup | Rule requires only 1 free day | Keep 2 as a deliberate stricter choice. If it must be relaxed, the regulatory floor is 1. With 2, the six-day limit in § 11-4 is always met |
| `one_match_per_team_per_day` | Supports | Keep |
| `comfortable_rest_days: 5`, `rest_comfort` 3 | Silent | Keep as project choice |
| `match_window_days: 3`, Fri-Mon slots | Supports: NTF labels most 2027 rounds "fredag-mandag" [NTF27] | Keep |
| `rounds_per_pairing: 2` | Supports | Keep |
| `leg_ordering` (hard) | Silent | Keep halves as a project choice; judge by original round, so European moves are not violations |
| Mirrored second half | Silent, and no source asks for it | Safe to drop |
| `rematch_gap` 8, minimum 4 rounds, reward 1 | Direction supported ("longest distance"); no number stated | The minimum of 4 and the weights are ours |
| `home_away_breaks` 8, runs of 3+ | Supports | Keep; weight is ours |
| `home_away_balance` 6 | Consistent with "ideally alternate" | Keep; weight is ours |
| `final_round_same_slot` (hard) | Supports | Keep. The 18:00 default is not a rule; the time follows the TV agreement |
| FIFA windows in `blackout_dates` | Supports, including day one | Keep strict (see #131) |
| Championship break | Supports, from the release date | For 2027 Toppserien restarts with NFF, on 17 July, by the owner's decision (see below) |
| 17 May, Good Friday, 24 December blackouts | Silent | Keep as project choice |
| Easter Sunday blackout | Contradicted by NTF's 2024 statement | Make it discouraged, not forbidden |
| Sankthansaften blackout | Silent; NFF's 2027 calendar has a full Eliteserien round on 23 June | Remove for 2027 |
| Fellesferie as discouraged range | Dates supported (12-30 July 2027); avoiding them is not | Project choice; describe it as ours, not NFF's |
| 16 May home: Rosenborg, Brann (hard) | Supports, 2017 | Keep hard, by the owner's decision |
| 16 May home: Vålerenga, Viking (hard) | Weak: one press report from 2023 | Keep hard, by the owner's decision |
| 16 May full round (hard) | No stated rule; round 8 in 2027 is dated 16 May | Keep from the published calendar |
| `rivalry_fixtures`, Bodø/Glimt v Tromsø | Supports as a tradition the clubs name; no NFF rule | Keep |
| `home_between_european_legs` 10 | NTF proposed it for the play-off round; no source for the earlier rounds | Direction supported; the weight and the wider scope are ours |
| `venue_double_booking`, `club_home_clash` (hard) | Avoiding clashes is stated; an absolute ban is not | Keep. The 2027 Rosenborg v Molde "dobbeltoppgjør" is a back-to-back home weekend, which `consecutive_home_days` already rewards |
| `consecutive_home_days` 25, `consecutive_away_days` 15 | Coordination is stated; back-to-back weekends are not | Project choice |
| `grass_away_round_one` 4, `grass_season_edge` 1.5 | Weak: pitches must be playable all season. Pitch work is handled per club | Keep low; use venue blackouts for real pitch work |
| `season_start_finish` 8 | Start/finish stated (2017); double start partly inferred (2027) | Weight is ours |
| `preferred_weekday` 4 | TFK stated Saturday as Toppserien's match day in 2023 [TS23]; nothing for Eliteserien | Keep |
| `main_day_layout` (hard), `off_day_layout` 4 | TV wishes are stated; no pattern is | The owner's choice of 28 December 2026 (#249), the 14:30 early match and Toppserien's afternoon kickoffs following NFF's usual times; the bonus size is ours |
| `kickoffs_apart` 1, 120 minutes | NTF's stated aim (2022) | The owner's small preference (#247); the numbers are ours |
| `late_kickoff_long_travel` 6, 8 h travel limit | Silent | Project choice |
| `reserve_dates` | NFF has one for the men, 1 December | Keep the rest as ours. NFF's days for matches moved forward are listed above |
| `soft_venue_preference` 5, `expected_disruption` 3 | Silent on values | Project choice |

## Issue #131: a league match on the Monday that opens a FIFA window

**Recommendation: keep the rule strict. Do not exempt the window's first day.**

What the rules require:

1. The window starts on Monday morning, and players must be released and start travelling "no later
   than Monday morning" [FIFA, Annexe 1, art. 1(7)]. A Monday evening match falls after that.
2. A called-up player is not entitled to play for the club in the release period "unless otherwise
   agreed by the relevant association" [FIFA, art. 5]. A club would by default be without its
   internationals.
3. NFF's own rules let a club with two regulars away claim a postponement [K, § 11-4], so such a
   match is exposed to being moved.
4. NFF names "sportslig integritet" as a basic premise of the list [ES27]. Weakening only the clubs
   with internationals works against that (**inferred**).

Limits of the argument: FIFA regulates player release, not league fixtures, so a Monday match is not
forbidden as such. Associations and clubs may agree other arrangements (art. 1(8)).

The case that raised the issue was not planned. Kristiansund v Vålerenga was set for Saturday
7 November 2026 and postponed under § 11-5 after 12 Vålerenga players fell ill. NFF was glad it could
be played already on Monday, avoiding a tighter programme later [KBK]. It belongs with the rearranged
matches (#132, #133): report it as a known exception when scoring the real season, and never generate
it.

Women's type II windows open on a **Tuesday**, so the Monday before is outside the window. Our 2026
data already starts those on the right day.

Supporting context only (**observed**, match dates from football-data.co.uk):

| League | Period | FIFA windows straight after a round | Matches on the opening Monday |
|---|---|---|---|
| Eliteserien | 2023-2026 | 15 | 1 (the case above) |
| Allsvenskan | 2023-2026 | 15 | 0 |
| Danish Superliga | 2023/24 to autumn 2026 | 12 | 0 |
| Toppserien, women's windows | 2024-2026 | not counted | 0 |

The Premier League, La Liga and Serie A (2024/25 and 2025/26), Portugal (2025/26) and Finland (2025)
also had none, though all play on ordinary Mondays. Some provisional Norwegian round labels do touch an opening
Monday: round 26 in 2026 ("6.-9. nov"), round 2 in 2027 on fotball.no ("19.-22. mars") and round 11 in
2027 on eliteserien.no ("03/06-07/06"). These are generic round spans, not matches set for that day.

## Structural breaks in 2027

Read from the master calendars, UEFA and FIFA calendars and the round dates in the published lists.

### Eliteserien

| Dates | What | Source |
|---|---|---|
| 13 March - 4 December | Season, rounds 1-30. The October master calendar said 14 March - 5 December | [ES27], [HT27] |
| 7 or 8 March | Cup round 4. NFF gives both dates | [NM4], [CUP] |
| 22-30 March | FIFA window; no round between 19-22 March and 2-5 April | [CAL], [ES27] |
| 21 April | Cup quarter-finals | [CUP] |
| 12 May | Cup semi-finals | [CUP] |
| 16 May | Full round (round 8) | [ES27] |
| 29 May | Cup final. The finalists' round 10 matches are set for 2 June | [HT27], [NTF27] |
| 7-15 June | FIFA window; round 11 is 4-6 June, round 12 is 18-20 June | [CAL], [ES27] |
| 23 June | Midweek round (round 13) | [ES27] |
| 29 June - 15 July | Summer break, between rounds 14 and 15 | [ES27] |
| 17-26 August | UEFA play-offs. No league round on 20-23 August | [UEFA], [ES27] |
| 20 September - 5 October | FIFA window (16 days); round 23 ends 19 September, round 24 starts 8 October | [CAL], [ES27] |
| 16 June - 3 July | Under-21 EURO, with Norway in it (group matches 17, 20 and 23 June). Rounds 12, 13 and 14 fall inside | [U21], [ES27] |
| 22-31 October | Round 26 is spread over two weekends | [ES27], [NTF27] |
| 8-16 November | FIFA window; round 27 is 5-8 November, round 28 is 19-22 November | [CAL], [ES27] |

### Toppserien

| Dates | What | Source |
|---|---|---|
| 3 April - 6/7 November | Season, rounds 1-22. NFF's text says the last round is 6 November, its table 6-7 November | [TS27] |
| 21 March | Cup round 3; delayed round 2 matches on 25 February and 7 March | [NMK3] |
| 13-24 April | FIFA window (type II); no round between 10-11 April and 1-2 May | [CAL], [TS27] |
| 28 April | Probably a later cup round ("NMK 5" in the master calendar). Low confidence, garbled PDF text | [HTK27] |
| 22 May | Cup final; no round that weekend | [HT27], [TS27] |
| 7-15 June | FIFA window (type I) | [CAL] |
| 14 June | Release for the World Cup | [HTK27]; matches [FIFA] art. 1 |
| 6 June - 16 July | World Cup break, between rounds 7 (5 June) and 8 (17-18 July) | [TS27] |
| 24 June - 25 July | World Cup in Brazil. The league restarts *before* it ends | [CAL], [TS27] |
| 14 August | Women's Champions League second qualifying round final; no round 9-20 August | [UEFA], [TS27] |
| 4-12 October | FIFA window (type I); no round between 2-3 and 16-17 October | [CAL], [TS27] |
| 23 November - 4 December | FIFA window (type II), after the season | [CAL] |

Toppserien plays through the men's September-October window (rounds 17 and 18).

Norway play Germany last in the group, on 7 July. The round of 16 is on 10-13 July, the quarter-finals
on 16 and 17 July and the second semi-final on 21 July [WWC], [WWC2]. A player is released the morning after her
team's last match and is due back within 24 hours, or 48 if the tournament was in another
confederation, as here [FIFA, women's section (6) and (8)]. So:

| Norway (or another player's country) goes out in | Back with the club about | Misses of NFF's rounds |
|---|---|---|
| Group stage (7 July for Norway) | 10 July | None |
| Round of 16 (10-13 July) | 13-16 July | None, but little rest before round 8 |
| Quarter-final (16-17 July) | 19-20 July | Round 8 (17-18 July) |
| Semi-final, then the final or third-place match | 27-28 July at the latest | Rounds 8 and 9 (24-25 July) |

FIFA's rules bind the clubs to release players. They do not stop a league from playing.

A hard break covering the full World Cup would remove 17-18 and 24-25 July, which NFF uses for
rounds 8 and 9. **6 June - 16 July** matches the adopted calendar. The 2027 data closes Toppserien
from 7 June to 16 July, so it restarts with NFF on 17 July, by the owner's decision (28 December
2026). That replaces the earlier decision of a break to the final (#191).

There is no senior men's final tournament in 2027. EURO 2028 qualifying is played inside the FIFA
windows, and the Nations League finals are in June [EQ28]. NFF's master calendars mark the men's
windows on the dates in our data, and the start of each women's window [HTM27], [HTK27].

UEFA men's qualifying 2027 [UEFA]: first round 6-8 and 13-15 July; second 20-22 and 27-29 July; third
3-5 and 10-12 August; play-offs 17-19 and 24-26 August. Autumn matchdays start 7 September.

### Home grounds in 2027

NFF's match lists name a ground for nearly every 2027 match, and each match page names the surface
[FIKS-E], [FIKS-T]. They confirm the home ground of all 28 teams in `data/clubs.yml` but one, and every
surface but these:

- **Haugesund Sparebank Arena is natural grass.** Our data said artificial; corrected (#229).
- **Koteng Arena**: surface not checked.
- **HamKam**: 12 of 15 home matches stand at Børstad Kunstgress, two at Briskeby, one without a ground.
  The club asked Hamar municipality in September 2026 for a new pitch at Briskeby in spring 2027
  [HAM26], but sells 2027 season tickets for Briskeby [HAMS27]. We found no decision on the pitch.
  By the owner's decision our data keeps Briskeby.

Rosenborg's women have 9 matches at Koteng Arena and 2 at Lerkendal. Six Haugesund and four
Strømsgodset home matches, among others, have no ground yet. Bodø/Glimt take over their new
stadium on 15 December 2027, after the season [GLA]. Capacities and coordinates were not checked: no
primary source was found for them, and no rule scores capacity.

### European places from the 2027 cup

The men's cup winner enters the Europa League in the third qualifying round. That is UEFA's 2027/28
access list, where Norway is ranked 14th [ACC], and the cup regulations bind the winner to enter [NM-M,
1.11]. Who wins is known on 29 May 2027; the odds in `data/competitions/europa_league_2027.yml` stay a
third party's estimate.

## Stated principles we do not model

1. **Club wishes**, with "must" and "should" levels. Today only a few home dates and venue blackouts.
2. **Moving matches forward** to April-May for clubs in Europe. Our fallback plan looks for later
   dates; NFF decides many of these when the list is published.
3. **Local clashes with OBOS-ligaen**, which is not in our data.
4. **Planned double weekends**: NFF sets up a club's men's and women's home matches against the same opponent on one weekend. We reward back-to-back home days but not the shared opponent.
5. **Postponement claims** for national-team players or illness, and the 48-hour notice.
6. **TV selection periods**: kickoffs are only final for a few rounds at a time.
7. **Eliteserien and Toppserien at different times**, NTF's aim [NTFS]. To be a small preference (#247).
8. **Police advice** on single fixtures [POL26]. The soft rule `higher_risk_match_day` (#246).
9. **The under-21 EURO**, for clubs with two regulars in the squad.

## Status of the open points (#229)

| Point | Status |
|---|---|
| A current document with parameters and priorities | **Settled in part.** NTF publishes an order of priority [NTFS]. No NFF document and no weights found; SINTEF 2017 is still the most detailed account |
| Who sets the list | **Settled**: NFF [K § 11-1], with NTF or TFK and the rights holders |
| Two free days around UEFA matches | **Still open**: nothing newer than 2017, and nothing that names the league phase. NFF's 2026 moves fit it |
| Postponement for clubs in Europe | **Settled**: no right in the regulations |
| 16 May agreement | **Owner's decision**: all four clubs stay hard requirements; no source after 2017 names the agreement |
| Minimum rounds between two meetings | **Still open**: only "the longest distance" [R12]; no number found |
| First and last rounds, consecutive home and away | **Settled in part**: SINTEF 2017 and [R12]; no newer rule found |
| Police | **Settled in part**: one match moved on police advice; no criterion for making the list found. **Owner's decision** for our plan (#246) |
| Travel and the north | **Still open**: nothing found |
| Selection periods, notice, 2027 rounds with days | **Settled**; the dates after 22 April are not published |
| Fellesferie 2027 | **Settled**: 12-30 July [BNL27] |
| Åråsen in spring 2027 | **Owner's decision**: closed to 3 April. New pitch and a first home match on 4 April [ES27], [LSK27]; no closing or reopening date found |
| Moldejazz 2027 | **Dates settled**: 19-24 July [MJ27]. No stated home-match wish found; the festival sponsored a Molde home match two weeks before it in 2025 [MFK25] |
| European place for the cup winner | **Settled** [ACC]; the odds are not |
| Cup dates in 2028 | **Still open**: rounds 1-3 are in autumn 2027 [HTM27]; round 4 on is not published |
| Toppserien and the World Cup | **Owner's decision**: restart with NFF, on 17 July; facts above |
| International windows and championships | **Settled** |
| Club and venue data | **Settled** for grounds and surfaces (HamKam's by the owner's decision); still open for capacities and coordinates |
| Days for matches brought forward for Europe | **Settled**, no decision needed: see below |

Searched on 28 December 2026 without result: NFF, NTF, TFK, SINTEF, club and news sites for each
"still open" row above. "Not found" does not mean "does not exist".

A match moved from between two European legs may be given a day from Friday to Monday, a reserve
date, one of its league's extra round slots, or a midweek day in the April and May `move_midweeks`
(`terminliste/alternatives.py`); rest, closed dates and the other rules still apply to each match.
Every day NFF names for such moves [HTM27], [HTK27] is already among these.

## Decided by the owner

Question numbers are those the questions were asked under.

| # | Question | Answer (28 December 2026) |
|---|---|---|
| 1 | Toppserien: when should it restart after the World Cup? | With NFF, from 17 July 2027. Replaces the break to the final (#191) |
| 2 | 16 May: which clubs must be at home? | Rosenborg, Brann, Vålerenga and Viking, all hard |
| 3 | HamKam's 2027 home ground? | Briskeby |
| 4 | Åråsen: how long is it closed? | To 3 April 2027, the day before Lillestrøm's stated first home match |
| 5 | Moldejazz: keep the wish for Molde at home on 24 July? | Yes, as a preference: decided earlier, unchanged |
| 6 | Under-21 EURO, 16 June - 3 July: should Eliteserien avoid it? | No, Eliteserien plays through |
| 7 | European qualifying: where should we reward a home match between two legs? | In every round: decided earlier, unchanged |
| 9 | Should Eliteserien and Toppserien kickoffs be kept apart, as NTF wants? | Yes, as a small preference (#247) |
| 10 | Lillestrøm v Rosenborg: avoid a Saturday, as the police asked in 2026? | Yes: a general soft rule for higher-risk matches on configured days, with this pairing avoiding Saturday, whichever club is at home. Implemented (#246) |

## Open questions for the owner

None.

## Sources

- [E] Turneringsbestemmelser Eliteserien 2026: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-eliteserien.pdf>
- [T] Turneringsbestemmelser Toppserien 2026: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-toppserien.pdf>
- [NM-M] Turneringsbestemmelser NM menn 2027: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-nmmenn.pdf>
- [NM-K] Turneringsbestemmelser NM kvinner 2027: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-nmk-2027.pdf>
- [K] Kampreglementet, chapter 11: <https://lovdata.no/dokument/NFFF/nfffor/2014-03-09-1/KAPITTEL_11>
- [FIFA] Regulations on the Status and Transfer of Players, January 2027, Annexe 1: <https://digitalhub.fifa.com/asset/e495d04b-ef95-4d07-ace2-ea4d7781d7de/Regulations-on-the-Status-and-Transfer-of-Players_January-2027.pdf>
- [NTFS] NTF, "Prioriterte områder og tiltak - Ligautvikling" (undated; speaks of 2022 as now and of the start of 2023 as ahead): <https://toppfotball.no/strategi/prioriterte-omrader-og-tiltak/prioriterte-omrader-og-tiltak--ligautvikling>
- [SINTEF] "Tallknusing gir serieoppsettet", 16 February 2017: <https://www.sintef.no/siste-nytt/2017/tallknusing-gir-tippeliga-oppsettet/>
- [ES24] <https://www.eliteserien.no/nyheter/her-er-spilleplanen-for-eliteserien-2024>
- [ES25] <http://www.fotball.no/turneringer/eliteserien/2024/slik-spilles-eliteserien-2025/>
- [ES26] <https://www.eliteserien.no/nyheter/her-er-spilleplanen-for-2026>
- [ES27] <http://www.fotball.no/turneringer/eliteserien/2026/slik-spilles-eliteserien-2027/>
- [NTF27] <https://www.eliteserien.no/nyheter/slik-spilles-2027-sesongen>
- [TS23] <http://www.fotball.no/turneringer/toppserien/2023/spilleplan-toppserien-20232/>
- [TS26] <http://www.fotball.no/turneringer/toppserien/2025/slik-spilles-toppserien-2026/>
- [TS27] <http://www.fotball.no/turneringer/toppserien/2026/slik-spilles-toppserien-2027/>
- [R12] Round 12 moved, 7 May 2026: <http://www.fotball.no/turneringer/eliteserien/2026/runde-12-i-eliteserien-flyttes-til-25.-oktober>
- [KBK] Kristiansund v Vålerenga postponed, 6 November 2026: <http://www.fotball.no/turneringer/eliteserien/2026/kristiansund---valerenga-utsatt/>
- [HT27] Master calendars 2027, NFF article: <http://www.fotball.no/tema/nff-nyheter/2026/se-hovedterminlistene-for-2027/>
- [HTK27] Women's master calendar, December update: <https://www.fotball.no/globalassets/hovedterminliste/htk-2027-oppdatert-desember.pdf>
- [CUP] NM menn 2027 dates: <http://www.fotball.no/turneringer/cup/herrer/>
- [NM4] NM menn round 4: <https://www.fotball.no/turneringer/nm-menn/2027/nm-menn-slik-spilles-4.-runde>
- [NMK3] NM kvinner round 3: <https://www.fotball.no/turneringer/nm-kvinner/2026/nm-kvinner-slik-spilles-3.-runde>
- [UEFA] 2027 calendar: <https://www.uefa.com/news-media/news/02ac-225ba8d42cdc-cf6fed58f858-1000--2027-european-football-calendar-dates-for-all-uefa-competiti/>
- [CAL] FIFA windows 2027 (Wikipedia, citing FIFA's calendars): <https://en.wikipedia.org/wiki/FIFA_International_Match_Calendar>
- Match dates for the #131 counts: <https://football-data.co.uk/new/NOR.csv> (also SWE and DNK); Toppserien from fotball.no and `baselines/`

Added for #229, all read 28 December 2026 (publisher first):

- [HTM27] NFF, men's master calendar 2027 (read as an image): <https://www.fotball.no/globalassets/hovedterminliste/hovedterminliste-menn-2027.pdf>
- [FIKS-E] NFF, Eliteserien 2027 match list with grounds: <https://www.fotball.no/fotballdata/turnering/hjem/?fiksId=213161&underside=kamper>
- [FIKS-T] NFF, Toppserien 2027 match list with grounds: <https://www.fotball.no/fotballdata/turnering/hjem/?fiksId=213138&underside=kamper>
- [ES26-10] NFF, TV selection for rounds 10-11, 28 April 2026: <http://www.fotball.no/turneringer/eliteserien/2026/berammede-kamper-i-eliteserien-obos-ligaen-og-toppserien/>
- [ES26-13] NFF, rounds 13-22, 26 May 2026: <http://www.fotball.no/turneringer/eliteserien/2026/eliteserien-slik-spilles-runde-13-til-22/>
- [TS26-8] NFF, Toppserien rounds 8, 10 and 11, 9 April 2026: <http://www.fotball.no/turneringer/toppserien/2026/tv-kamper-toppserien/>
- [TS26-19] NFF, Toppserien rounds 19-22, 14 September 2026: <http://www.fotball.no/turneringer/toppserien/2026/slik-spilles-toppserien-runde-19-til-22/>
- [TSTV] TFK, "Slik sendes kampene": <https://toppserien.no/supportere/se-pa-tv>
- [MED26] NFF, new media agreement, 20 April 2026: <http://www.fotball.no/tema/nff-nyheter/2026/enighet-om-ny-medieavtale/>
- [NSA] Norsk Supporterallianse, the 2017-2022 media agreement: <https://www.fotballsupporter.no/medieavtalen/>
- [POL26] NFF, Lillestrøm v Rosenborg moved, 5 June 2026: <http://www.fotball.no/turneringer/eliteserien/2026/endringer-i-kampoppsettet-for-runde-17-i-eliteserien/>
- [R11] NFF, matches in round 11 moved, 30 April 2026: <http://www.fotball.no/turneringer/eliteserien/2026/flytting-kamper-i-eliteserien-runde-11/>
- [GL26] NFF, two Bodø/Glimt matches moved, 26 February 2026: <http://www.fotball.no/turneringer/eliteserien/2026/to-bodoglimt-kamper-flyttes/>
- [NRK26] NRK, 25 February 2026: <https://www.nrk.no/sport/glimt-kan-risikere-a-flytte-flere-kamper-1.17784373>
- [RB23] Romsdals Budstikke, 15 May 2023 (paywalled; the four clubs come from a search excerpt): <https://www.rbnett.no/sport/moldefk/n/JQqemJ/storklubber-prioriteres-professor-reagerer>
- [GL16] Bodø/Glimt, 2026 list: <https://www.glimt.no/nyheter/slik-spilles-eliteserien-2026--16.mai-pa-hjemmebane>
- [GL22] Bodø/Glimt, history of the 16 May match (2022): <https://www.glimt.no/nyheter/nordnorske-giganter-barker-sammen>
- [GLA] Bodø/Glimt, new stadium: <https://www.glimt.no/nyheter/statusrapport-pa-glimts-nye-arena>
- [LSK27] Lillestrøm SK, 2027 list: <https://www.lsk.no/nyheter/terminlista-for-eliteserien-2027-er-klar>
- [RBKW27] Rosenborg, Toppserien 2027: <https://www.rbk.no/nyheter/slik-blir-toppserien-2027>
- [MJ27] Moldejazz: <https://www.moldejazz.no/en>
- [MFK25] Molde FK, match day against KFUM, 2025: <https://www.moldefk.no/nyheter/bla-himmel-som-ny-kampdagshymne/dette-skjer-pa-kampdag-molde-fk-kfum>
- [HAM26] Hamar municipality, consultation replies on the 2027-2030 plan (HamKam's, 8 September 2026): <https://www.hamar.kommune.no/getfile.php/13176797-1789450165/Hamar%20kommune/Kategorier/Politikk%20og%20administrasjon/H%C3%B8ringsinnspill%20H%C3%98P%202027-2030.pdf>
- [HAMS27] HamKam, 2027 season tickets: <https://www.hamkam.no/nyheter/sesongkort-2026-copy>
- [BNL27] NHO Byggenæringen, "Bygningsferien 2027", 29 October 2026: <https://www.nhobyggenaringen.no/artikler/2026/bygningsferien-2026/>
- [U21] UEFA, under-21 EURO 2027 schedule: <https://www.uefa.com/under21/news/02ab-222b97bbc59d-20d4f9dac2ed-1000--2027-under-21-euro-final-tournament-schedule/>
- [EQ28] UEFA, EURO 2028 qualifying: <https://www.uefa.com/euro2028/news/02ab-222391e639b1-eada623fd7a9-1000--uefa-euro-2028-qualifying-group-stage-draw-all-you-need-to/>
- [WWC] FIFA, Women's World Cup 2027 schedule (read as a search excerpt): <https://www.fifa.com/en/tournaments/womens/womensworldcup/brazil-2027/articles/match-schedule-results-fixtures-teams-stadiums>
- [WWC2] Olympics.com, the same schedule by round (read as a search excerpt): <https://www.olympics.com/en/news/fifa-womens-world-cup-2027-schedule-dates-teams-groups>
- [ACC] UEFA access list 2027/28, circular 54/2026, copy: <https://kassiesa.net/uefa/files/2027-28-uefa-access-list.pdf>
