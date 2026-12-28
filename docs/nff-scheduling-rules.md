# What NFF's fixture lists are built on, and how our settings compare

Researched 27 December 2026. Recommendations rest on **stated** requirements: regulations, and
statements by NFF, Norsk Toppfotball (NTF), Toppfotball Kvinner (TFK) or SINTEF, which computes the
lists. Where matches ended up is not treated as evidence that something is allowed or wanted.

Labels used below:

- **Rule**: written regulation.
- **Stated**: a principle NFF, NTF, TFK or SINTEF has described publicly.
- **Observed**: read off published lists. Context only; no value is recommended on this alone.
- **Inferred**: our own reading, not said by any source.

## Summary

1. NFF publishes no complete list of scheduling parameters. The regulations fix very little: a home
   and an away match per pair, no obligatory matches on two consecutive days, a simultaneous final
   round, and 48 hours' notice of changes.
2. `min_rest_days: 2` is directly supported around UEFA qualifiers (SINTEF: at least two free days
   before and after). For ordinary league and cup matches the written floor is lower: one free day.
3. The largest stated principles we lack are club wishes and moving matches *forward* to spring for
   clubs in Europe.
4. #131: keep the FIFA window strict, first day included. Called-up players must be released by
   Monday morning and may not play for their club during the release period.
5. Our weights, `comfortable_rest_days: 5`, the 8 h travel limit and the 4-round rematch gap have no
   NFF source. They are project choices.

## Findings

### Rest between matches

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| No club can be ordered to play obligatory league and/or cup matches two days in a row. | Rule | Eliteserien [E] and Toppserien [T] 1.6; men's [NM-M] and women's cup [NM-K] 1.12 | High |
| Clubs in European qualifying are to have at least two free days before and two after those matches. | Stated (2017) | [SINTEF] | Medium: explicit, but old and second-hand |
| A match postponed for international duty may only be refitted if the opponent then plays no more than two matches in any six-day period, and before the second-last round. | Rule, for that case only | Kampreglementet [K] § 11-4(3) | High |
| The list must accommodate Norwegian clubs' UEFA participation. | Stated, yearly | [ES24], [ES25], [ES26], [ES27], [TS26], [TS27] | High |

The regulations' two-day ban names "serie- og/eller cupkamper"; whether it covers a UEFA match next
to a domestic one is not stated.

### Moving matches for European clubs

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| Clubs in European qualifying are given the opportunity to move matches (five clubs in 2025). | Stated (NTF) | [ES25] | High |
| NFF publishes these as "E-cup-tilpasning" / "Ecup-flyttinger": summer matches brought forward to April or May when the list is made. | Stated | [ES24], [ES25], [ES26], [ES27], [TS26], [TS27] | High |
| 2027 matches involving Viking and Bodø/Glimt that are marked with a star may move if the clubs are still in the Champions League. | Stated | [ES27] | High |

Examples, with the original round's dates:

- 2025: nine matches. Brann v Strømsgodset (9-10 Aug) to 10 April; Bodø/Glimt v Viking (23-24 Aug)
  to 28 May.
- 2026: Tromsø v Lillestrøm (25-26 Jul) to 15 April; Tromsø v Brann (8-9 Aug) to 29 April;
  Bodø/Glimt v Start (15-16 Aug) to 30 April.
- 2027: five matches from rounds 16 and 18, moved to 28 April and 8 May.
- Toppserien 2026: three round 14 matches (29 Aug) to 28-29 April.

No source says a club gets the weekend *between* two legs free as a right, nor that it should have
a home match there.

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
| Ban on 17 May, Good Friday, Easter Sunday or Sankthansaften. | No rule found | | |
| Easter Sunday is not closed: NTF announced the 2024 season as starting on "1. påskedag". | Stated | [ES24] | High |
| Avoiding fellesferien. | No rule or statement found | | |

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
| Police limits or travel distance as scheduling criteria. | Nothing found | | |

### Moving a published match

| Rule or practice | Type | Source | Confidence |
|---|---|---|---|
| At least 48 hours' notice unless both clubs accept less. | Rule | [E], [T] 4.4; [K] § 11-2 | High |
| Postponements for illness, sudden events, weather or safety. | Rule | [K] §§ 11-3, 11-5 | High |
| A postponed match is played as soon as possible. | Rule | [K] § 11-6 | High |
| Fixed league reserve dates. | No league list found. The first published 2027 women's calendar labels some reserve days, including a cup reserve for European clubs on 7 April | [HTK27-1] | Medium |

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
| Rematch gap (planned, 4 rounds) | Direction supported ("longest distance"); no number stated | 4 is a project choice. Prefer a soft reward for more distance on top |
| `home_away_breaks` 8, runs of 3+ | Supports | Keep; weight is ours |
| `home_away_balance` 6 | Consistent with "ideally alternate" | Keep; weight is ours |
| `final_round_same_slot` (hard) | Supports | Keep. The 18:00 default is not a rule; the time follows the TV agreement |
| FIFA windows in `blackout_dates` | Supports, including day one | Keep strict (see #131) |
| Championship break | Supports, from the release date | For 2027 use the break NFF adopted, not the whole tournament (see below) |
| 17 May, Good Friday, 24 December blackouts | Silent | Keep as project choice |
| Easter Sunday blackout | Contradicted by NTF's 2024 statement | Make it discouraged, not forbidden |
| Sankthansaften blackout | Silent; NFF's 2027 calendar has a full Eliteserien round on 23 June | Remove for 2027 |
| Fellesferie as discouraged range | Silent | Project choice; describe it as ours, not NFF's |
| 16 May home: Rosenborg, Brann (hard) | Supports, 2017 | Keep |
| 16 May home: Vålerenga, Viking (hard) | Silent | Consider `hard: false` |
| 16 May full round (hard) | No stated rule; round 8 in 2027 is dated 16 May | Keep from the published calendar |
| `rivalry_fixtures`, Bodø/Glimt v Tromsø | Silent | Project choice |
| `venue_double_booking`, `club_home_clash` (hard) | Avoiding clashes is stated; an absolute ban is not | Keep. The 2027 Rosenborg v Molde "dobbeltoppgjør" is a back-to-back home weekend, which `consecutive_home_days` already rewards |
| `consecutive_home_days` 25, `consecutive_away_days` 15 | Coordination is stated; back-to-back weekends are not | Project choice |
| `grass_away_round_one` 4, `grass_season_edge` 1.5 | Weak: pitches must be playable all season. Pitch work is handled per club | Keep low; use venue blackouts for real pitch work |
| `season_start_finish` 8 | Start/finish stated (2017); double start partly inferred (2027) | Weight is ours |
| `preferred_weekday` 4 | TFK stated Saturday as Toppserien's match day in 2023 [TS23]; nothing for Eliteserien | Keep |
| `tv_time_spread` | TV wishes are stated; no pattern is | Project choice |
| `late_kickoff_long_travel` 6, 8 h travel limit | Silent | Project choice |
| `reserve_dates` | No NFF list | Keep as ours. Add April-May midweeks for matches moved forward |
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

A hard break covering the full World Cup would remove 17-18 and 24-25 July, which NFF uses for
rounds 8 and 9. **6 June - 16 July** matches the adopted calendar. The 2027 data nonetheless keeps
Toppserien closed from 7 June to the final on 25 July, by the owner's decision (#191).

UEFA men's qualifying 2027 [UEFA]: first round 6-8 and 13-15 July; second 20-22 and 27-29 July; third
3-5 and 10-12 August; play-offs 17-19 and 24-26 August. Autumn matchdays start 7 September.

## Stated principles we do not model

1. **Club wishes**, with "must" and "should" levels. Today only a few home dates and venue blackouts.
2. **Moving matches forward** to April-May for clubs in Europe. Our fallback plan looks for later
   dates; NFF decides many of these when the list is published.
3. **Distance to the reverse fixture** as something to maximise.
4. **Local clashes with OBOS-ligaen**, which is not in our data.
5. **Planned double weekends**: NFF sets up a club's men's and women's home matches against the same opponent on one weekend. We reward back-to-back home days but not the shared opponent.
6. **Postponement claims** for national-team players or illness, and the 48-hour notice.
7. **TV selection periods**: kickoffs are only final for a few rounds at a time.

## Could not confirm

- A current NFF document listing its scheduling parameters or their priority. The most concrete source
  is SINTEF's from 2017.
- Whether two free days around UEFA matches is still the working rule, or applies to the league phase.
- Whether the 16 May agreement with Rosenborg and Brann is still in force.
- Any stated minimum number of rounds between two meetings.
- Any police, travel or northern-Norway criterion. Absence here means "not found", not "does not
  exist".
- Women's cup quarter-final and semi-final dates in 2027. The master calendar PDFs came through as
  garbled text, so nothing here relies on them alone except where marked.
- 2025 and 2026 press coverage of individual European moves; examples come from the published lists.

## Sources

- [E] Turneringsbestemmelser Eliteserien 2026: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-eliteserien.pdf>
- [T] Turneringsbestemmelser Toppserien 2026: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-toppserien.pdf>
- [NM-M] Turneringsbestemmelser NM menn 2027: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-nmmenn.pdf>
- [NM-K] Turneringsbestemmelser NM kvinner 2027: <https://www.fotball.no/globalassets/regler-og-retningslinjer/turneringsbestemmelser/turneringsbestemmelser-nmk-2027.pdf>
- [K] Kampreglementet, chapter 11: <https://lovdata.no/dokument/NFFF/nfffor/2014-03-09-1/KAPITTEL_11>
- [FIFA] Regulations on the Status and Transfer of Players, January 2027, Annexe 1: <https://digitalhub.fifa.com/asset/e495d04b-ef95-4d07-ace2-ea4d7781d7de/Regulations-on-the-Status-and-Transfer-of-Players_January-2027.pdf>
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
- [HTK27-1] Women's master calendar, first version: <https://www.fotball.no/globalassets/hovedterminliste/hovedterminliste-kvinner-2027.pdf>
- [CUP] NM menn 2027 dates: <http://www.fotball.no/turneringer/cup/herrer/>
- [NM4] NM menn round 4: <https://www.fotball.no/turneringer/nm-menn/2027/nm-menn-slik-spilles-4.-runde>
- [NMK3] NM kvinner round 3: <https://www.fotball.no/turneringer/nm-kvinner/2026/nm-kvinner-slik-spilles-3.-runde>
- [UEFA] 2027 calendar: <https://www.uefa.com/news-media/news/02ac-225ba8d42cdc-cf6fed58f858-1000--2027-european-football-calendar-dates-for-all-uefa-competiti/>
- [CAL] FIFA windows 2027 (Wikipedia, citing FIFA's calendars): <https://en.wikipedia.org/wiki/FIFA_International_Match_Calendar>
- Match dates for the #131 counts: <https://football-data.co.uk/new/NOR.csv> (also SWE and DNK); Toppserien from fotball.no and `baselines/`
