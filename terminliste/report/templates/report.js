// Client-side renderer for the season report. Inlined into the page by
// render.py; the fixture data it draws is the JSON in #report-data, whose shape
// is documented in payload.py.
//
// Layout of this file:
//   1. helpers          2. fixture model (hydration)   3. fixture representations
//   4. views            5. option controller (incl. the rule lens)
//   6. rule tooltips    7. scorecard links and fixture lists
//
// Only the visible option's active view is ever in the DOM (#42). Data strings
// reach the page via textContent / setAttribute only, never innerHTML.
(function () {
  'use strict';

  var DATA = JSON.parse(document.getElementById('report-data').textContent);

  // ---------------------------------------------------------------- helpers

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function append(parent) {
    for (var i = 1; i < arguments.length; i++) {
      if (arguments[i]) parent.appendChild(arguments[i]);
    }
    return parent;
  }

  // ------------------------------------------------------- roving focus (#41)
  //
  // A round holds a dozen cards and badges, a season hundreds. Each list of them is one
  // `[data-rove-group]` and one tab stop: Tab enters at the last item used, the arrow keys
  // walk the rest, and Tab leaves for whatever follows.

  function roveGroup(node) {
    node.setAttribute('data-rove-group', '');
    return node;
  }

  // The group's own items that are on screen (a closed round or chip hides its items).
  function roveItems(group) {
    return Array.prototype.filter.call(group.querySelectorAll('[data-rove]'), function (item) {
      return item.closest('[data-rove-group]') === group && !item.disabled && item.getClientRects().length > 0;
    });
  }

  // Exactly one on-screen item per group keeps tabindex 0: the one that already had it, else the first.
  function refreshRove(scope) {
    scope.querySelectorAll('[data-rove-group]').forEach(function (group) {
      var items = roveItems(group);
      var stop = items.filter(function (item) { return item.tabIndex === 0; })[0] || items[0];
      items.forEach(function (item) { item.tabIndex = item === stop ? 0 : -1; });
    });
  }

  // For changes that hide or show items after the draw (a folded round, an opened chip).
  var roveFrame = 0;
  function scheduleRove() {
    if (roveFrame) return;
    roveFrame = requestAnimationFrame(function () {
      roveFrame = 0;
      refreshRove(document);
    });
  }

  document.addEventListener('focusin', function (e) {
    var item = e.target;
    var group = item.matches && item.matches('[data-rove]') ? item.closest('[data-rove-group]') : null;
    if (group) roveItems(group).forEach(function (other) { other.tabIndex = other === item ? 0 : -1; });
  });
  document.addEventListener('keydown', function (e) {
    var item = e.target;
    if (!item.matches || !item.matches('[data-rove]') || e.altKey || e.ctrlKey || e.metaKey) return;
    var group = item.closest('[data-rove-group]');
    if (!group) return;
    var items = roveItems(group);
    var at = items.indexOf(item);
    var to = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    if (items[to]) items[to].focus();
  });
  // Toggled sections change which items show.
  document.addEventListener('toggle', scheduleRove, true);

  var WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function dayIndex(iso) {
    return new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10))).getUTCDay();
  }

  function weekday(iso) {
    return WEEKDAYS[dayIndex(iso)];
  }

  // One date format throughout: "Sat 4 Apr", with the year only where a date stands alone (#41).
  function shortDate(iso) {
    return weekday(iso) + ' ' + (+iso.slice(8, 10)) + ' ' + MONTHS[+iso.slice(5, 7) - 1];
  }
  function longDate(iso) {
    return shortDate(iso) + ' ' + iso.slice(0, 4);
  }

  // The same date in full with no zero before the day, as the month view names it.
  var WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  var MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function longDateUnpadded(iso) {
    return WEEKDAY_NAMES[dayIndex(iso)] + ' ' + (+iso.slice(8, 10)) + ' ' + MONTH_NAMES[+iso.slice(5, 7) - 1] + ' ' + iso.slice(0, 4);
  }

  // ---------------------------------------------------------- fixture model
  //
  // Every wire entry (league match, cup round, European leg) is turned into one
  // shape, so each representation below handles all three without branching on
  // kind:
  //   uid, kind, date, time, comp, clubs[], teams[], venue,
  //   home / away: {team, name, full, cls, shape}  (away is null for cup/European)
  //   versus: text after "v" when there is no away side, round: round name
  //   flags[]: scoring badges, one per rule {rule, delta, items[{delta, detail, n, group}]};
  //   rules: their rule ids; delta: their net; tint: 'good' | 'cost' | ''

  var SHAPE_BY_VENUE_TYPE = { home: 'square', away: 'diamond', neutral: 'circle' };

  function side(teamId, shape) {
    var team = DATA.teams[teamId];
    return { team: teamId, name: team.label, full: team.label, club: team.club, cls: DATA.clubs[team.club], shape: shape };
  }

  // The club's teams, in the order the wire lists them.
  function teamsOf(club) {
    return Object.keys(DATA.teams).filter(function (teamId) { return DATA.teams[teamId].club === club; });
  }

  // Dual clubs (a men's and a women's senior team) are the ones the timeline is for.
  function isDual(club) {
    return DATA.dualClubs.indexOf(club) !== -1;
  }

  // Whether a fixture is one of `club`'s (any club's when '') in the `gender` side ('' for both).
  function ofTeams(fx, club, gender) {
    if (club && fx.clubs.indexOf(club) === -1) return false;
    return !gender || fx.teams.some(function (id) {
      var team = DATA.teams[id];
      return (!club || team.club === club) && team.gender === gender;
    });
  }

  function genderTeam(club, gender) {
    return teamsOf(club).filter(function (id) { return DATA.teams[id].gender === gender; })[0] || '';
  }

  var GENDER_LABEL = { men: 'Men’s teams', women: 'Women’s teams' };

  // Net points a fixture needs to tint its card edge (set in render.py).
  var TINT_GOOD = DATA.tint.good;
  var TINT_COST = DATA.tint.cost;

  // The wire's flags (see payload.py) grouped into one badge per rule, in
  // rule-table order.
  function decodeFlags(wireFlags, notes, groups) {
    var byRule = {};
    var flags = [];
    (wireFlags || []).forEach(function (w) {
      var rule = DATA.rules[w[0]];
      var flag = byRule[rule.id];
      if (!flag) {
        flag = byRule[rule.id] = { rule: rule, delta: 0, items: [] };
        flags.push(flag);
      }
      flag.delta += w[1];
      flag.items.push({ delta: w[1], detail: notes[w[2] || 0], n: w[3] || 1, group: groups[w[4] || 0] });
    });
    return flags;
  }

  function withFlags(fx, wireFlags, notes, groups) {
    fx.flags = decodeFlags(wireFlags, notes, groups);
    fx.rules = fx.flags.map(function (flag) { return flag.rule.id; });
    fx.delta = fx.flags.reduce(function (sum, flag) { return sum + flag.delta; }, 0);
    fx.broken = fx.flags.some(function (flag) { return flag.rule.hard; });
    fx.tint = fx.delta >= TINT_GOOD ? 'good' : fx.delta <= TINT_COST ? 'cost' : '';
    return fx;
  }

  // A team's alternate ground is named as one (#244).
  function groundLabel(teamId, venueId) {
    var alternate = (DATA.teams[teamId].alt || []).indexOf(venueId) !== -1;
    return DATA.venues[venueId] + (alternate ? ' (alternate ground)' : '');
  }

  function leagueFixture(uid, m, notes, groups) {
    var home = side(m.h, 'square');
    var away = side(m.a, 'diamond');
    return withFlags({
      uid: uid, key: m.c + '-' + m.d + '-' + m.h + '-' + m.a, venueId: m.v || '',
      kind: 'league', date: m.d, time: m.t || '', comp: m.c, roundNo: m.r,
      clubs: [home.club, away.club], teams: [m.h, m.a], home: home, away: away, versus: '', round: '',
      window: m.p || null, moved: !!m.mv,
      venue: groundLabel(m.h, m.v || DATA.teams[m.h].venue)
    }, m.f, notes, groups);
  }

  function sharedFixture(uid, e) {
    var european = e.k === 'eu';
    // A tie whose venue is not decided yet gets a dimmed square.
    var shape = SHAPE_BY_VENUE_TYPE[e.vt] || 'square-dim';
    var home = side(e.t, shape);
    return withFlags({
      uid: uid, key: e.c + '-' + e.d + '-' + e.t, venueId: e.g || '',
      kind: european ? 'european' : 'cup', date: e.d, time: '', comp: e.c,
      clubs: [home.club], teams: [e.t], home: home, away: null, versus: e.o || 'TBD', round: e.n,
      venue: e.vl, moves: [], noFallback: null, certain: e.s, foes: e.f || []
    }, null, null, null);
  }

  // Where a match goes if a later round is reached (`g`, or `x` when nothing is planned), see payload.py.
  function withMoves(fx, m, triggers) {
    function decode(list) {
      return list.map(function (t) {
        return { team: triggers[t[0]][0], round: triggers[t[0]][1], forcing: t[1] };
      });
    }
    fx.moves = (m.g || []).map(function (g) {
      return {
        fx: fx, to: g.d, kind: g.k, p: g.p, triggers: decode(g.t),
        risk: g.r || '',
        time: g.h === undefined ? fx.time : g.h, venueId: g.v || fx.venueId, venue: g.v ? groundLabel(fx.teams[0], g.v) : fx.venue
      };
    });
    fx.noFallback = m.x ? { p: m.x.p, triggers: decode(m.x.t) } : null;
    return fx;
  }

  var sharedFixtures = null;

  // The option's fixtures indexed by uid: shared cup/European entries first,
  // then its own league matches, matching the ids the views refer to.
  function hydrate(optionData) {
    if (!sharedFixtures) {
      sharedFixtures = DATA.shared.map(function (e, uid) { return sharedFixture(uid, e); });
    }
    var offset = sharedFixtures.length;
    var all = sharedFixtures.concat(optionData.matches.map(function (m, i) {
      return withMoves(leagueFixture(offset + i, m, optionData.notes, optionData.groups), m, optionData.moveTriggers);
    }));
    // A key doubles as the fixture's DOM id, so a repeat (a team twice on a date in a competition) is numbered.
    var seen = {};
    all.forEach(function (fx) {
      var n = seen[fx.key] = (seen[fx.key] || 0) + 1;
      if (n > 1) fx.key += '-' + n;
    });
    return all;
  }

  // ------------------------------------------------- fixture representations
  //
  // One function per way a fixture is drawn. A new per-fixture element (a
  // badge, a data attribute) is added to the fixture model above and then to
  // these three, nowhere else.
  //
  // Every representation carries data-uid, data-clubs and data-rules /
  // data-delta: the space-separated ids of the rules badged on the fixture and
  // their net points ("" and "0" when none), for filters and summaries (#29).

  var SHAPE_CLASS = {
    square: 'swatch', 'square-dim': 'swatch swatch-dim', diamond: 'swatch-diamond', circle: 'swatch-neutral'
  };

  // -- text for assistive technology (#41)
  //
  // Swatches, abbreviations and edge colours say nothing to a screen reader, so every fixture
  // also carries one visually hidden sentence naming date, teams, home or away, ground and net points.

  var VENUE_WORDS = { square: 'at home', diamond: 'away', circle: 'on neutral ground', 'square-dim': 'venue not decided' };

  // "SK Brann at home to Viking FK"; a cup or European entry has its opponent as text.
  function matchupText(fx) {
    if (fx.away) return fx.home.full + ' at home to ' + fx.away.full;
    var where = VENUE_WORDS[fx.home.shape];
    return fx.home.full + (where ? ' ' + where : '') + ' against ' + fx.versus;
  }

  function fixtureSentence(fx) {
    var comp = DATA.competitions[fx.comp].name;
    var when = WEEKDAY_NAMES[dayIndex(fx.date)] + ' ' + (+fx.date.slice(8, 10)) + ' ' + MONTH_NAMES[+fx.date.slice(5, 7) - 1] +
      (fx.time ? ' ' + fx.time : '');
    var parts = [when, matchupText(fx)];
    if (fx.venue) parts.push(fx.venue);
    if (assumed(fx)) parts.push(assumedWords(fx));
    if (certaintyWords(fx)) parts.push(certaintyWords(fx));
    if (fx.movedFrom) parts.push('moved from ' + longDateUnpadded(fx.movedFrom).slice(0, -5) + ', a change of ' + signed(fx.moveDelta) + ' points');
    var text = parts.join(', ') + '. ' + comp + (fx.kind === 'league' ? ' round ' + fx.roundNo : ', ' + fx.round) + '.';
    if (fx.broken) text += ' Breaks a hard rule.';
    else if (fx.flags.length) text += ' Net ' + signed(fx.delta) + ' points.';
    return text;
  }

  // A fixture's one control: the visual line is hidden from speech and the sentence stands in for it.
  // It is a stop in its container's roving tab order, see below.
  function fixtureControl(className, visual, sentence) {
    visual.setAttribute('aria-hidden', 'true');
    var button = el('button', className);
    button.type = 'button';
    button.tabIndex = -1;
    button.setAttribute('data-rove', '');
    button.setAttribute('aria-expanded', 'false');
    return append(button, visual, el('span', 'sr-only', sentence));
  }

  function marker(who) {
    var node = el('span', SHAPE_CLASS[who.shape] + ' ' + who.cls);
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  function named(who, className) {
    var node = el('span', className, who.name);
    node.title = who.full;
    return node;
  }

  // Marks a fixture drawn on the date a ticked box moved it to (#194).
  function movedTag(fx) {
    if (!fx.movedFrom) return null;
    var node = el('span', 'moved-tag', 'moved from ' + shortDate(fx.movedFrom) + ' · ' + signed(fx.moveDelta) + ' pts');
    node.title = 'Originally ' + longDate(fx.movedFrom) + '; soft points the move changes';
    return node;
  }

  // A published list's match with no published day, drawn on an assumed one (#228); a ticked move replaces it.
  function assumed(fx) { return !!fx.window && !fx.movedFrom; }

  function assumedWords(fx) {
    return 'day assumed: none published, the window is ' + shortDate(fx.window[0]) + ' to ' + shortDate(fx.window[1]);
  }

  function assumedTag(fx) {
    if (!assumed(fx)) return null;
    var node = el('span', 'prov-tag', 'day assumed');
    node.title = assumedWords(fx);
    return node;
  }

  // Only a European tie the team may not reach is marked; one without the mark is played (#278).
  function certaintyWords(fx) {
    return fx.certain === undefined || fx.certain ? '' : 'if they advance';
  }

  function certaintyTag(fx) {
    return certaintyWords(fx) ? el('span', 'cert-tag', certaintyWords(fx)) : null;
  }

  function competitionTag(fx) {
    var comp = DATA.competitions[fx.comp];
    var tag = el('span', 'comp-tag ' + comp.cls, comp.short);
    tag.title = comp.name;
    return tag;
  }

  function versusText(fx) {
    return 'v ' + fx.versus;
  }

  // With a club chosen a fixture is read from that club's side: "H vs KFU", "A at RBK" (#39).
  // `opp` is the opposing side (null for a cup or European entry, whose opponent is text),
  // `where` is H / A / N, or '' while a tie's venue is undecided.
  var WHERE_BY_SHAPE = { square: 'H', diamond: 'A', circle: 'N' };
  var WHERE_NAME = { H: 'Home', A: 'Away', N: 'Neutral ground' };

  function perspective(fx, club) {
    if (!club) return null;
    var own = fx.home.club === club ? fx.home : fx.away && fx.away.club === club ? fx.away : null;
    if (!own) return null;
    var opp = own === fx.home ? fx.away : fx.home;
    var where = fx.away ? (own === fx.home ? 'H' : 'A') : WHERE_BY_SHAPE[own.shape] || '';
    return { where: where, word: where === 'A' ? 'at' : 'vs', opp: fx.away ? opp : null, oppText: fx.versus };
  }

  function wherePill(where) {
    var pill = el('abbr', 'ha-pill' + (where === 'H' ? ' home' : ''), where);
    pill.title = WHERE_NAME[where];
    return pill;
  }

  // The opponent in full: a chosen club leaves room for names rather than abbreviations.
  function opponentNodes(view) {
    return view.opp
      ? [marker(view.opp), named({ name: view.opp.full, full: view.opp.full }, '')]
      : [el('span', '', view.oppText)];
  }

  function tag(node, fx) {
    node.id = 'fx-' + fx.key;
    node.setAttribute('data-uid', fx.uid);
    node.setAttribute('data-clubs', fx.clubs.join(' '));
    node.setAttribute('data-rules', fx.rules.join(' '));
    node.setAttribute('data-delta', String(Math.round(fx.delta * 100) / 100));
    return node;
  }

  // The card edge, by what the fixture's rules net out to.
  function edgeClass(fx) {
    return fx.broken ? ' edge-broken' : fx.tint ? ' edge-' + fx.tint : '';
  }

  // -- scoring badges
  //
  // One badge per rule. Its tooltip (the rule-description tooltip's style and
  // positioning) is built on first use, so a page full of badges stays light.

  var flagOf = new WeakMap();
  var HOVER_NONE = window.matchMedia('(hover: none)').matches;
  // The width below which the page is laid out for a phone (matches the stylesheet's phone rules).
  var PHONE = window.matchMedia('(max-width: 600px)');
  var flagTip = null;
  var flagTipOwner = null;

  function signed(delta) {
    var text = (Math.round(delta * 10) / 10).toFixed(1);
    return delta > 0 ? '+' + text : text.replace('-', '\u2212');
  }

  function flagPoints(flag) {
    return flag.rule.hard ? 'broken rule' : flag.delta === 0 ? 'reward forgone' : signed(flag.delta) + ' pts';
  }

  // -- fallback moves
  //
  // The expected-disruption rule's badge says where the match goes rather than naming the rule: the
  // fallback day and its chance, or the number of alternatives. A match with no fallback says so.

  // Chances arrive as whole percents, so the page and the table print the same figure.
  function percent(p) { return p ? p + '%' : '<1%'; }

  function isMoveFlag(flag, fx) {
    return flag.rule.id === 'expected_disruption' && (fx.moves.length > 0 || !!fx.noFallback);
  }

  function moveLabel(fx) {
    if (!fx.moves.length) return 'no fallback';
    if (fx.moves.length > 1) return fx.moves.length + ' alternatives';
    return shortDate(fx.moves[0].to) + ' · ' + percent(fx.moves[0].p);
  }

  function movesWhy(move) {
    return triggerSentences(move.triggers).map(function (t) { return lowerFirst(t.sentence); }).join(' or ');
  }

  function moveSpeech(fx) {
    if (!fx.moves.length) return 'no fallback date if a later round is reached';
    return 'may move to ' + fx.moves.map(function (move) { return longDateUnpadded(move.to).slice(0, -5); }).join(' or ');
  }

  var moveOf = new WeakMap();

  function flagBadge(flag, fx) {
    var isMove = isMoveFlag(flag, fx);
    var polarity = isMove ? (fx.moves.length ? 'move' : 'cost flag-nofallback') : flag.rule.hard ? 'broken' : flag.delta > 0 ? 'good' : 'cost';
    var badge = el('button', 'info-wrap flag flag-' + polarity, isMove ? moveLabel(fx) : flag.rule.label);
    badge.type = 'button';
    badge.setAttribute('data-rule', flag.rule.id);
    badge.tabIndex = -1;
    badge.setAttribute('data-rove', '');
    // Starts with the visible label; the rest says what the colour and sign only show. Also
    // keeps the tooltip child out of the accessible name.
    badge.setAttribute('aria-label', (isMove ? moveLabel(fx) + ', ' + moveSpeech(fx) : flag.rule.label) + ', ' + flag.rule.name + ', ' + flagPoints(flag));
    if (isMove) moveOf.set(badge, fx);
    flagOf.set(badge, flag);
    return badge;
  }

  // One tooltip shared by every badge, hosted on <body>: a badge inside a
  // dimmed fixture would otherwise fade its own tooltip along with the card.
  function showFlagTip(badge) {
    var flag = flagOf.get(badge);
    if (!flagTip) {
      flagTip = el('span', 'tooltip');
      flagTip.id = 'flag-tooltip';
      flagTip.setAttribute('role', 'tooltip');
      document.body.appendChild(flagTip);
    }
    hideFlagTip();
    flagTip.textContent = '';
    var move = moveOf.get(badge);
    flagTip.className = move ? 'tooltip tt-move' : 'tooltip';
    if (move) {
      fillMoveTip(flagTip, move, flag);
    } else {
      append(flagTip, el('b', 'tt-head', flag.rule.name + ' · ' + flagPoints(flag)));
      flag.items.forEach(function (item) {
        var text = item.detail;
        if (item.n > 1) text += ' (this fixture’s share of ' + signed(item.delta * item.n) + ', split over ' + item.n + ' fixtures)';
        if (text) flagTip.appendChild(el('span', 'tt-detail', text));
      });
    }
    append(flagTip, el('span', 'tt-hint', (HOVER_NONE ? 'Tap again' : 'Click') + ' to highlight ' + (move ? 'this match and where it may move' : 'this rule') + ' in the calendar'));
    badge.setAttribute('aria-describedby', flagTip.id);
    flagTipOwner = badge;
    flagTip.classList.add('show');
    placeTooltip(badge, flagTip);
  }

  function hideFlagTip() {
    if (!flagTip) return;
    flagTip.classList.remove('show');
    if (flagTipOwner) flagTipOwner.removeAttribute('aria-describedby');
    flagTipOwner = null;
  }

  // One side of a move: weekday and date, kickoff, ground.
  function tipSide(label, iso, time, venue) {
    var side = el('span', 'tt-side');
    append(side, el('span', 'tt-k', label), el('b', '', shortDate(iso)), el('span', '', time || 'kickoff not set'), el('span', 'tt-venue', venue || ''));
    return side;
  }

  function either(names) {
    return names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' or ' + names[names.length - 1];
  }

  // One sentence per round, naming every team that can set the move off by reaching it (#267).
  function triggerSentences(triggers) {
    var rounds = [];
    var byKey = {};
    triggers.forEach(function (t) {
      var key = t.round + '|' + t.forcing;
      if (!byKey[key]) rounds.push(byKey[key] = { round: t.round, forcing: t.forcing, teams: [] });
      if (byKey[key].teams.indexOf(t.team) === -1) byKey[key].teams.push(t.team);
    });
    return rounds.map(function (r) {
      var text = r.round
        ? 'If ' + either(r.teams) + (r.teams.length > 1 ? ' reach ' : ' reaches ') + r.round
        : 'If ' + either(r.teams) + ' is played';
      return { sentence: text, forcing: r.forcing };
    });
  }

  function triggerList(triggers, tail) {
    var list = el('ul', 'tt-triggers');
    triggerSentences(triggers).forEach(function (t) {
      var item = el('li', '', t.sentence);
      if (t.forcing) item.appendChild(el('span', 'tt-sub', tail + shortDate(t.forcing)));
      list.appendChild(item);
    });
    return list;
  }

  function chanceLine(p, text) {
    var bar = el('span', 'tt-bar');
    var fill = el('i');
    fill.style.width = Math.max(2, p) + '%';
    bar.appendChild(fill);
    return append(el('span', 'tt-chance'), bar, el('span', '', text));
  }

  function shiftWords(from, to) {
    var days = daysBetween(from, to);
    return (days > 0 ? '+' : '−') + Math.abs(days) + (Math.abs(days) === 1 ? ' day' : ' days');
  }

  // The structured tooltip of a move badge: the match, from and to, what sets it off and how likely that is.
  function fillMoveTip(tip, fx, flag) {
    var teams = fx.home.full + ' – ' + fx.away.full;
    if (!fx.moves.length) {
      append(tip, el('b', 'tt-head', 'No fallback · ' + teams));
      append(tip, el('span', 'tt-detail', 'No allowed date was found if the match has to move.'));
      var none = fx.noFallback;
      if (none) append(tip, triggerList(none.triggers, 'plays '), chanceLine(none.p, percent(none.p) + ' chance · ' + flagPoints(flag) + ' expected'));
      return;
    }
    append(tip, el('b', 'tt-head', 'May move · ' + teams));
    fx.moves.forEach(function (move) {
      var pair = append(el('span', 'tt-move-pair'), tipSide('Now', fx.date, fx.time, fx.venue), el('span', 'tt-arrow', '→'), tipSide('If moved', move.to, move.time, move.venue));
      pair.setAttribute('role', 'group');
      var kind = DATA.moveKinds[move.kind] + ' · ' + shiftWords(fx.date, move.to);
      append(tip, pair, el('span', 'tt-kind', kind), triggerList(move.triggers, 'plays '));
      var text = percent(move.p) + ' chance';
      if (fx.moves.length === 1) text += ' · ' + flagPoints(flag) + ' expected';
      append(tip, chanceLine(move.p, text));
      if (move.risk) tip.appendChild(el('span', 'tt-detail', '⚠ That date may still clash in ' + move.risk + ' of outcomes.'));
    });
    if (fx.moves.length > 1) append(tip, el('span', 'tt-detail', flagPoints(flag) + ' expected in all'));
  }

  function flagBox(fx) {
    if (!fx.flags.length) return null;
    var box = el('span', 'flags');
    fx.flags.forEach(function (flag) { box.appendChild(flagBadge(flag, fx)); });
    return box;
  }

  // The "Combined · list" score column: the fixture's visible net points.
  function scoreCell(fx) {
    var cell = el('td', 'fx-score ' + netClass(fx.delta), fx.movedFrom ? '–' : netText(fx.delta));
    cell.title = 'Net points from this fixture’s rule badges';
    return cell;
  }

  // The pill used in "By competition" and "Combined · calendar"; the day heading above it gives the date.
  // A click opens its detail line (full names and venue), see toggleDetail.
  function fixtureCard(fx, showCompetition, club) {
    var card = tag(el('span', 'fx has-detail' + edgeClass(fx)), fx);
    card.setAttribute('data-competition', fx.comp);
    var view = perspective(fx, club);
    var visual = append(el('span', 'fx-visual'), fx.time ? el('span', 'd', fx.time) : null, showCompetition ? competitionTag(fx) : null);
    if (view) {
      if (view.where) visual.appendChild(wherePill(view.where));
      append(visual, el('span', 'vs', view.word));
      opponentNodes(view).forEach(function (node) { visual.appendChild(node); });
    } else {
      append(visual, marker(fx.home), named(fx.home, 'h'));
      if (fx.away) {
        append(visual, el('span', 'vs', 'v'), marker(fx.away), named(fx.away, ''));
      } else {
        append(visual, el('span', 'vs', versusText(fx)));
      }
    }
    append(visual, movedTag(fx), assumedTag(fx), certaintyTag(fx));
    return append(card, fixtureControl('fx-main', visual, fixtureSentence(fx)), flagBox(fx), moveButtons(fx));
  }

  // The detail line a card opens: both teams in full, and where they play.
  function detailLine(fx) {
    var teams = fx.away ? fx.home.full + ' v ' + fx.away.full : fx.home.full + ' ' + versusText(fx);
    // The control's sentence already says all of this, so speech skips the visible copy.
    var where = (fx.venue ? ' · ' + fx.venue : '') + (assumed(fx) ? ' · ' + assumedWords(fx) : '');
    var line = append(el('span', 'fx-detail'), el('b', '', teams), document.createTextNode(where));
    line.setAttribute('aria-hidden', 'true');
    return line;
  }

  // The open card's rules by name, each linked to its value, and the ground's dates.
  function detailRules(fx, opt) {
    var box = el('span', 'detail-rules');
    fx.flags.forEach(function (flag) {
      var link = el('a', 'rule-link', flag.rule.name + ' (' + flagPoints(flag) + ')');
      link.href = '#rule-' + flag.rule.id;
      box.appendChild(link);
    });
    var ground = groundOf(fx);
    if (ground) {
      var button = el('button', 'lens-link ground-link', 'All dates at ' + DATA.venues[ground]);
      button.type = 'button';
      button.addEventListener('click', function () {
        opt.state.view = 'ground';
        opt.setGround(ground);
        opt.showCalendar();
      });
      box.appendChild(button);
    }
    return box;
  }

  function toggleDetail(card) {
    var open = card.querySelector('.fx-detail');
    var control = card.querySelector('[aria-expanded]');
    if (control) control.setAttribute('aria-expanded', String(!open));
    var opt = optionOf(card);
    // The card whose detail is open is what a copied link points at.
    opt.setTarget(open ? '' : card.id);
    if (open) {
      open.remove();
      var rules = card.querySelector('.detail-rules');
      if (rules) rules.remove();
      return;
    }
    var fx = opt.fx[+card.getAttribute('data-uid')];
    var line = detailLine(fx);
    var flags = card.querySelector(':scope > .flags');
    card.insertBefore(line, flags);
    card.insertBefore(detailRules(fx, opt), flags);
  }

  // Round text: a league's round number, or a cup or European round's name.
  function roundText(fx) {
    return fx.kind === 'league' ? 'R' + fx.roundNo : fx.round;
  }

  // What the list's text filter matches against, lower-cased.
  function searchText(fx) {
    var comp = DATA.competitions[fx.comp];
    var parts = [fx.home.full, fx.away ? fx.away.full : fx.versus, comp.name, comp.short, fx.venue, roundText(fx), longDate(fx.date)];
    fx.flags.forEach(function (flag) { parts.push(flag.rule.name); });
    return parts.join(' ').toLowerCase();
  }

  // A row of "Combined · list": time, round, competition, team / opponent, venue,
  // rules, score. Every row has this shape, so a single-team cup row reads like a
  // league row with its opponent still to be drawn.
  function fixtureRow(fx, club) {
    var row = tag(el('tr', 'fx-row' + edgeClass(fx)), fx);
    row.setAttribute('data-competition', fx.comp);
    row.setAttribute('data-search', searchText(fx));
    // The text-node space after a marker is part of the cell's inline layout.
    var space = function () { return document.createTextNode(' '); };
    var team = el('td', 'fx-team');
    var visual = el('span');
    visual.setAttribute('aria-hidden', 'true');
    var view = perspective(fx, club);
    if (view) {
      if (view.where) append(visual, wherePill(view.where), space());
      append(visual, el('span', 'vs', view.word), space());
      opponentNodes(view).forEach(function (node) { visual.appendChild(node); });
    } else {
      append(visual, marker(fx.home), space(), named(fx.home, ''), space());
      if (fx.away) {
        append(visual, el('span', 'vs', 'v'), space(), marker(fx.away), space(), named(fx.away, ''));
      } else {
        append(visual, el('span', 'vs', versusText(fx)));
      }
    }
    var moved = movedTag(fx);
    if (moved) append(visual, space(), moved);
    var guess = assumedTag(fx);
    if (guess) append(visual, space(), guess);
    var sure = certaintyTag(fx);
    if (sure) append(visual, space(), sure);
    append(team, visual, el('span', 'sr-only', matchupText(fx) + (moved ? ', moved from ' + longDate(fx.movedFrom) : '') +
      (guess ? ', ' + assumedWords(fx) : '') + (sure ? ', ' + certaintyWords(fx) : '')));
    return append(
      row,
      el('td', 'fx-time', fx.time || '–'),
      el('td', 'fx-round', roundText(fx)),
      append(el('td'), competitionTag(fx)),
      team,
      el('td', 'fx-venue', fx.venue),
      append(el('td'), flagBox(fx), moveButtons(fx)),
      scoreCell(fx)
    );
  }

  // A line of the month calendar's day detail.
  function dayRow(fx, club) {
    var row = tag(el('div', 'day-row' + edgeClass(fx)), fx);
    var main = el('span', 'day-main');
    main.setAttribute('aria-hidden', 'true');
    var view = perspective(fx, club);
    main.appendChild(competitionTag(fx));
    if (view) {
      if (view.where) main.appendChild(wherePill(view.where));
      append(main, el('span', 'vs', view.word));
      opponentNodes(view).forEach(function (node) { main.appendChild(node); });
    } else {
      append(main, marker(fx.home), el('span', '', fx.home.name));
      if (fx.away) {
        append(main, el('span', 'vs', 'v'), marker(fx.away), el('span', '', fx.away.name));
      } else {
        append(main, el('span', 'vs', versusText(fx)));
      }
    }
    if (fx.time) main.appendChild(el('span', 'd', fx.time));
    append(main, movedTag(fx), assumedTag(fx), certaintyTag(fx));
    return append(row, main, el('span', 'sr-only', fixtureSentence(fx)), flagBox(fx), moveButtons(fx));
  }

  // -- ghosts
  //
  // A fallback date is drawn where the match would be played: a dashed, dimmed card on that day,
  // naming the match, where it comes from and what sets the move off. It is not a fixture: it has
  // no data-uid, so no count, total, filter or summary sees it. A click on it finds the real match.

  function lowerFirst(text) { return text.charAt(0).toLowerCase() + text.slice(1); }

  function possibleWhy(move) {
    return move.europe ? 'between European legs, optional' : movesWhy(move);
  }

  function ghostSentence(move) {
    var fx = move.fx;
    var teams = fx.home.full + ' v ' + fx.away.full;
    var from = longDateUnpadded(move.gone ? move.from : fx.date).slice(0, -5) + (!move.gone && assumed(fx) ? ' (an assumed day)' : '');
    if (move.gone) return teams + ' was moved from here to ' + longDateUnpadded(fx.date).slice(0, -5) + '.';
    return 'Possible move: ' + teams + ' may move here from ' + from + (move.europe ? ', ' : ', ' + percent(move.p) + ' chance, ') +
      possibleWhy(move) + '.';
  }

  // Not a fixture: it has no data-uid, so no count, total, filter or summary sees it.
  function ghostCard(move, club, showCompetition) {
    var fx = move.fx;
    var card = el('span', move.gone ? 'fx-ghost fx-gone' : 'fx-ghost');
    card.setAttribute('data-ghost-of', fx.uid);
    card.setAttribute('data-rules', fx.rules.join(' '));
    var visual = el('span', 'fx-visual');
    var view = perspective(fx, club);
    append(visual, el('span', 'ghost-mark', '↷'), !move.gone && move.time ? el('span', 'd', move.time) : null, showCompetition ? competitionTag(fx) : null);
    if (view) {
      if (view.where) visual.appendChild(wherePill(view.where));
      append(visual, el('span', 'vs', view.word));
      opponentNodes(view).forEach(function (node) { visual.appendChild(node); });
    } else {
      append(visual, marker(fx.home), named(fx.home, 'h'), el('span', 'vs', 'v'), marker(fx.away), named(fx.away, ''));
    }
    var body = append(el('span', 'ghost-body'), visual);
    if (move.gone) {
      body.appendChild(el('span', 'ghost-when', 'moved from here to ' + shortDate(fx.date)));
    } else {
      body.appendChild(el('span', 'ghost-when', 'may move here from ' + shortDate(fx.date) + (assumed(fx) ? ' (assumed)' : '') +
        (move.europe ? '' : ' · ' + percent(move.p))));
      body.appendChild(el('span', 'ghost-why', possibleWhy(move)));
    }
    body.setAttribute('aria-hidden', 'true');
    var button = el('button', 'ghost-main');
    button.type = 'button';
    button.tabIndex = -1;
    button.setAttribute('data-rove', '');
    append(button, body, el('span', 'sr-only', ghostSentence(move)));
    return append(card, button, moveButtons(fx, move.gone ? null : move.to));
  }

  // -- moving a match (#267): each of a match's other dates has one button, a moved match "Move back"
  function moveButtons(fx, only) {
    var dests = fx.dests || [];
    if (!fx.movedFrom && !dests.length) return null;
    var box = el('span', 'move-btns');
    function button(text, to, blocked) {
      var node = el('button', 'move-btn', text);
      node.type = 'button';
      node.setAttribute('data-uid-move', fx.uid);
      node.setAttribute('data-to', to);
      node.setAttribute('aria-label', text + ': ' + fx.home.full + ' v ' + (fx.away ? fx.away.full : fx.versus));
      if (blocked) {
        node.disabled = true;
        node.title = 'Cannot be combined with another moved match';
      }
      box.appendChild(node);
    }
    if (fx.movedFrom) {
      button('Move back', '', false);
    } else {
      dests.forEach(function (dest) {
        if (!only || dest.to === only) button('Move to ' + shortDate(dest.to), dest.to, dest.blocked);
      });
    }
    return box.firstChild ? box : null;
  }

  // Ghosts read in kickoff order, untimed last.
  function byKickoff(a, b) {
    var ta = a.time || '99:99';
    var tb = b.time || '99:99';
    return ta < tb ? -1 : ta > tb ? 1 : a.fx.uid - b.fx.uid;
  }

  // The moves of the fixtures among `ids` that the filters leave showing.
  function movesOf(ctx, ids) {
    var out = [];
    ids.forEach(function (uid) {
      if (ctx.filters(ctx.fx[uid])) out = out.concat(ghostsOf(ctx.fx[uid]).filter(ctx.inMonth));
    });
    return out;
  }

  // Where a fixture shows besides its own day: the dates it may move to, or the one it left.
  function ghostsOf(fx) {
    if (fx.movedFrom) return [{ fx: fx, to: fx.movedFrom, from: fx.movedFrom, gone: true, time: '' }];
    var out = fx.moves.slice();
    (fx.dests || []).forEach(function (dest) {
      if (!out.some(function (m) { return m.to === dest.to; })) out.push({ fx: fx, to: dest.to, europe: true, time: fx.time });
    });
    return out;
  }

  // ------------------------------------------------------------ indicators
  //
  // Totals over the fixtures a view shows: the net of their visible badges (the
  // sum of data-delta, hidden rewards excluded). "Midweek" means no Fri-Sun game.

  function netClass(n) { return n > 0 ? 'good' : n < 0 ? 'cost' : ''; }

  // Signed points, one decimal only when fractional; zero is "0".
  function netText(n) {
    var mag = Math.round(Math.abs(n) * 10) / 10;
    if (mag === 0) return '0';
    return (n > 0 ? '+' : '−') + (Number.isInteger(mag) ? String(mag) : mag.toFixed(1));
  }

  // `badged`: some shown game carries a badge, so the net means something.
  // `costs`: shown games with a visible badge that takes points off (a hard
  // break is not a cost); `top` is the cost badge on the most of them.
  function totals(fx, uids) {
    var sum = { games: uids.length, net: 0, badged: false, costs: 0, top: null, broken: 0, midweek: uids.length > 0 };
    var costRules = {};
    var costOrder = [];
    uids.forEach(function (uid) {
      var f = fx[uid];
      sum.net += f.delta;
      if (f.flags.length) sum.badged = true;
      if (f.broken) sum.broken++;
      var day = dayIndex(f.date);
      if (day === 0 || day > 4) sum.midweek = false;
      var seen = {};
      var costly = false;
      f.flags.forEach(function (flag) {
        if (flag.rule.hard || flag.delta >= 0) return;
        costly = true;
        if (seen[flag.rule.id]) return;
        seen[flag.rule.id] = true;
        if (!costRules[flag.rule.id]) {
          costRules[flag.rule.id] = { rule: flag.rule, n: 0 };
          costOrder.push(flag.rule.id);
        }
        costRules[flag.rule.id].n++;
      });
      if (costly) sum.costs++;
    });
    costOrder.forEach(function (id) {
      if (!sum.top || costRules[id].n > sum.top.n) sum.top = costRules[id];
    });
    sum.net = Math.round(sum.net * 100) / 100;
    return sum;
  }

  // The parts of a round or week total, as text plus an optional class for the
  // net, each omitted when it would read zero (the net only when a visible badge
  // is on the games). Shared by the visible label and the accessible name.
  function summaryParts(sum) {
    var parts = [];
    if (sum.badged) parts.push({ text: netText(sum.net) + ' pts', net: true, cls: netClass(sum.net) });
    parts.push({ text: plural(sum.games, 'game', 'games') });
    if (sum.costs) parts.push({ text: sum.costs + ' with costs' });
    if (sum.top && sum.top.n >= 2) parts.push({ text: sum.top.n + ' × ' + sum.top.rule.name });
    if (sum.broken) parts.push({ text: plural(sum.broken, 'hard break', 'hard breaks') });
    return parts;
  }

  // Visible label; the parts come from summaryParts.
  function summaryNode(sum, midweekTag) {
    var node = el('div', 'rsum');
    node.title = 'Net points from the rule badges on the games shown (hidden rewards are not counted)';
    summaryParts(sum).forEach(function (part, i) {
      if (i) node.appendChild(document.createTextNode(' · '));
      node.appendChild(part.net ? el('span', 'rnet' + (part.cls ? ' ' + part.cls : ''), part.text) : document.createTextNode(part.text));
    });
    if (midweekTag && sum.midweek) {
      var tagNode = el('span', 'rtag', 'midweek');
      tagNode.title = 'Midweek: every game falls Monday to Thursday';
      node.appendChild(tagNode);
    }
    return node;
  }

  // A day's game count, with its net on a second line when a visible badge sits on
  // one of its games. Each line is its own element so the two never run together.
  function dayFigure(sum) {
    var figure = el('span', 'cal-net');
    figure.setAttribute('aria-hidden', 'true');
    figure.appendChild(el('span', 'cal-count', String(sum.games)));
    if (sum.badged) figure.appendChild(el('span', 'cal-value ' + netClass(sum.net), netText(sum.net)));
    return figure;
  }

  // ------------------------------------------------------------------ views
  //
  // A view is `function (ctx) -> Node`, drawn into its pane's .pane-body when
  // the pane is activated. `ctx.visible(ids)` is the single place the filters
  // (club, and the lens's "only show matching") apply; they live in `ctx.show`.
  // `ctx.filtering` is true while either hides anything, so rounds and days left
  // empty collapse.

  function noMatches() {
    return el('div', 'desc', 'No fixtures match the filters selected.');
  }

  // The season's lists by date; the month calendar draws every month as a grid instead.
  var SEASON_VIEWS = ['combined-calendar', 'combined-list'];

  // Competitions by fixture kind: league matches, cup rounds, European ties, all shown to start with (#267).
  var ALL_KINDS = ['league', 'cup', 'european'];
  var DEFAULT_KINDS = ALL_KINDS;
  var KIND_LABEL = { league: 'Leagues', cup: 'Cups', european: 'Europe' };

  function sameKinds(a, b) {
    return a.join() === b.join();
  }

  // The visible fixtures of a view as the items it draws, in reading order: by date,
  // then kickoff (untimed last), then the wire's order.
  function drawItems(ctx, ids) {
    var items = ctx.visible(ids).map(function (uid) { return ctx.fx[uid]; });
    items.sort(function (a, b) {
      if (a.date !== b.date) return a.date < b.date ? -1 : 1;
      var ta = a.time || '99:99';
      var tb = b.time || '99:99';
      if (ta !== tb) return ta < tb ? -1 : 1;
      return a.uid - b.uid;
    });
    return items;
  }

  function offDayNote(off) {
    return 'Not the preferred weekday of ' + off.map(function (id) {
      return DATA.competitions[id].name + ' (' + WEEKDAY_NAMES[DATA.preferred[id]] + ')';
    }).join(' and ');
  }

  // The competitions playing on `iso` whose preferred weekday it is not.
  function offDayCompetitions(iso, items) {
    var index = dayIndex(iso);
    var off = [];
    items.forEach(function (fx) {
      var preferred = DATA.preferred[fx.comp];
      if (fx.kind === 'league' && preferred !== undefined && preferred !== index && off.indexOf(fx.comp) === -1) off.push(fx.comp);
    });
    return off;
  }

  // The weekday, boxed when a league playing that day prefers another (#39).
  function weekdayNode(iso, items) {
    var off = offDayCompetitions(iso, items);
    var node = el('span', off.length ? 'wd off' : 'wd', weekday(iso));
    if (off.length) node.title = offDayNote(off);
    return node;
  }

  // The box says it to the eye; this says it to everyone else, after the heading's own words (#41).
  function offDaySpeech(iso, items) {
    var off = offDayCompetitions(iso, items);
    return off.length ? el('span', 'sr-only', ' (' + offDayNote(off).toLowerCase() + ')') : null;
  }

  // "Sun 15 Mar — 14:00 ×4 · 18:00 ×1 · cup/UEFA ×2"
  // `level` keeps the heading order unbroken under whichever heading the view sits below (#41).
  function dayHeading(date, items, level) {
    var timed = {};
    var untimed = {};
    items.forEach(function (fx) {
      if (fx.time) {
        timed[fx.time] = (timed[fx.time] || 0) + 1;
      } else {
        var label = fx.kind === 'league' ? 'no kickoff' : 'cup/UEFA';
        untimed[label] = (untimed[label] || 0) + 1;
      }
    });
    var parts = Object.keys(timed).sort().map(function (time) { return time + ' ×' + timed[time]; });
    Object.keys(untimed).forEach(function (label) { parts.push(label + ' ×' + untimed[label]); });
    var rest = ' ' + (+date.slice(8, 10)) + ' ' + MONTHS[+date.slice(5, 7) - 1] + (parts.length ? ' — ' + parts.join(' · ') : '');
    return append(el('h' + level, 'day-head'), weekdayNode(date, items), document.createTextNode(rest), offDaySpeech(date, items));
  }

  function itemsByDay(items) {
    var days = [];
    items.forEach(function (item) {
      var last = days[days.length - 1];
      if (last && last.date === item.date) last.items.push(item);
      else days.push({ date: item.date, items: [item] });
    });
    return days;
  }

  // Appends a card or row from `rowOf` for each fixture.
  function appendItems(box, items, rowOf) {
    items.forEach(function (fx) { box.appendChild(rowOf(fx)); });
    return box;
  }

  // The drawn fixtures of `ids`, under a heading per date. Fallback dates are drawn as ghosts on
  // their day, which gets a heading of its own when nothing else is played then. A round shows the
  // ghosts of its own fixtures (where its matches may go, even outside its other dates); a week
  // passes `moves`, those whose date falls in it.
  function fixturesOf(ctx, ids, showCompetition, level, moves) {
    var box = roveGroup(el('div', 'fixtures'));
    var days = itemsByDay(drawItems(ctx, ids));
    var ghosts = {};
    (moves || movesOf(ctx, ids)).slice().sort(byKickoff).forEach(function (move) { (ghosts[move.to] = ghosts[move.to] || []).push(move); });
    Object.keys(ghosts).forEach(function (date) {
      if (!days.some(function (day) { return day.date === date; })) days.push({ date: date, items: [] });
    });
    days.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; });
    days.forEach(function (day) {
      box.appendChild(dayHeading(day.date, day.items, level));
      appendItems(box, day.items, function (fx) { return fixtureCard(fx, showCompetition, ctx.club); });
      (ghosts[day.date] || []).forEach(function (move) { box.appendChild(ghostCard(move, ctx.club, showCompetition)); });
    });
    return box;
  }

  // Opens the collapsed sections a drawn node sits in, so it can be seen and scrolled to.
  function openAround(node) {
    var round = node.closest('.round.collapsible');
    if (round && !round.classList.contains('is-open')) round.setOpen(true);
    var section = node.closest('details');
    while (section && section.closest('.pane-body, .preseason')) {
      section.open = true;
      section = section.parentElement.closest('details');
    }
  }

  // `sum` is the round's or week's `totals`; its edge takes the net's colour.
  function roundLabel(title, text, note, sum) {
    var label = append(el('div', 'rlabel'), el('b', '', title), document.createTextNode(text));
    if (note) label.title = note;
    if (sum.games) {
      var edge = sum.badged ? netClass(sum.net) : '';
      if (edge) label.classList.add('rl-' + edge);
      label.appendChild(summaryNode(sum, true));
    }
    return label;
  }

  // A round (or week) block. On a phone it folds under its heading, which keeps the
  // round summary in view; a club's own rounds start open since each holds one game.
  function roundBlock(ctx, key, label, fixtures, foldable) {
    var block = append(el('div', 'round'), label, fixtures);
    block.id = 'rd-' + key.toLowerCase().replace(/[^a-z0-9_]+/g, '-');
    if (!PHONE.matches || !foldable) return block;
    var state = ctx.opt.state;
    var open = state.rounds[key] !== undefined ? state.rounds[key] : state.allRounds !== null ? state.allRounds : !!ctx.club;
    var title = label.querySelector('b');
    var toggle = el('button', 'round-toggle', title.textContent);
    toggle.type = 'button';
    title.textContent = '';
    title.appendChild(toggle);
    block.classList.add('collapsible');
    block.setOpen = function (value) {
      state.rounds[key] = value;
      block.classList.toggle('is-open', value);
      toggle.setAttribute('aria-expanded', String(value));
      scheduleRove();
    };
    block.setOpen(open);
    toggle.addEventListener('click', function () { block.setOpen(!block.classList.contains('is-open')); });
    return block;
  }

  // "Expand all rounds" / "Collapse all rounds", on phones only, where league rounds fold.
  function roundTools(ctx, root) {
    if (!PHONE.matches) return;
    var state = ctx.opt.state;
    var expanded = state.allRounds === true;
    var button = el('button', 'bar-btn expand-all', expanded ? 'Collapse all rounds' : 'Expand all rounds');
    button.type = 'button';
    button.addEventListener('click', function () {
      state.allRounds = !expanded;
      state.rounds = {};
      ctx.opt.render();
    });
    root.appendChild(append(el('div', 'round-tools'), button));
  }

  var KIND_GROUPS = [['league', 'Leagues'], ['cup', 'Cups'], ['european', 'Europe']];

  function competitionSection(ctx, view, rounds) {
    var state = ctx.opt.state;
    var section = el('details', 'comp');
    section.open = !state.closed[view.id];
    section.addEventListener('toggle', function () {
      state.closed[view.id] = !section.open;
    });
    var head = el('summary', 'comp-head');
    append(head, el('h4', 'comp-name', view.name), el('span', 'meta', view.meta));
    section.appendChild(head);
    if (view.kind === 'league') section.appendChild(el('p', 'round-order', 'Listed by date; a round’s number comes from the draw, not the calendar.'));
    rounds.forEach(function (round) {
      section.appendChild(roundBlock(
        ctx,
        view.id + '|' + round.title,
        roundLabel(round.title, round.text, round.note, totals(ctx.fx, ctx.visible(round.ids))),
        fixturesOf(ctx, round.ids, false, 5),
        view.kind === 'league'
      ));
    });
    return section;
  }

  // Leagues, then cups, then Europe: each competition a section whose heading sticks under the bar.
  function byCompetitionView(ctx) {
    var root = document.createDocumentFragment();
    var shown = [];
    ctx.opt.calendar().byCompetition.concat(DATA.sharedByCompetition).forEach(function (view) {
      // Under a filter a round (or a whole competition) with nothing left collapses rather than leaving a bare heading.
      var rounds = view.rounds.filter(function (round) {
        return !ctx.filtering || !round.ids.length || ctx.visible(round.ids).length;
      });
      if (ctx.filtering && view.rounds.length && !rounds.length) return;
      shown.push({ view: view, section: competitionSection(ctx, view, rounds) });
    });
    if (!shown.length) return root;
    roundTools(ctx, root);
    KIND_GROUPS.forEach(function (group) {
      var sections = shown.filter(function (entry) { return entry.view.kind === group[0]; });
      if (!sections.length) return;
      root.appendChild(el('h3', 'group-head', group[1]));
      sections.forEach(function (entry) { root.appendChild(entry.section); });
    });
    return root;
  }

  // The ghosts a week shows are the moves landing on its seven days, wherever the fixture sits.
  function weekMoves(ctx, start) {
    var out = [];
    for (var i = 0; i < 7; i++) out = out.concat(ctx.ghostsOn(shiftIso(start, i)));
    return out;
  }

  function shiftIso(iso, n) {
    return new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10) + n)).toISOString().slice(0, 10);
  }

  function combinedCalendarView(ctx) {
    var root = document.createDocumentFragment();
    ctx.opt.calendar().weeks.forEach(function (week) {
      var shown = ctx.visible(week.ids);
      var moves = weekMoves(ctx, week.start);
      if (!shown.length && !moves.length) return;
      root.appendChild(roundBlock(
        ctx, 'week|' + week.label, roundLabel(week.label, week.dates, null, totals(ctx.fx, shown)), fixturesOf(ctx, week.ids, true, 3, moves),
        false
      ));
    });
    return root;
  }

  var LIST_COLUMNS = ['Time', 'Round', 'Competition', 'Team / Opponent', 'Venue', 'Rules', 'Score'];

  function dateRow(date, items) {
    var th = append(el('th'), weekdayNode(date, items), document.createTextNode(shortDate(date).slice(weekday(date).length)), offDaySpeech(date, items));
    th.colSpan = LIST_COLUMNS.length;
    return append(el('tr', 'date-row'), th);
  }

  // A moved match's old place in the list.
  function goneRow(move) {
    var fx = move.fx;
    var row = el('tr', 'fx-row fx-gone');
    row.setAttribute('data-search', searchText(fx));
    row.setAttribute('data-ghost-of', fx.uid);
    var cell = el('td', 'gone-cell');
    cell.colSpan = LIST_COLUMNS.length;
    append(cell, el('span', 'gone-text', fx.home.full + ' v ' + fx.away.full + ': moved from here to ' + shortDate(fx.date)), moveButtons(fx));
    return append(row, cell);
  }

  // Hides the rows the text filter does not match; a date row shows only with a row under it.
  function applyListFilter(table, state) {
    var q = state.query.trim().toLowerCase();
    var dateRowNode = null;
    var dateShown = false;
    Array.prototype.forEach.call(table.tBodies[0].rows, function (row) {
      if (row.classList.contains('date-row')) {
        if (dateRowNode) dateRowNode.hidden = !dateShown;
        dateRowNode = row;
        dateShown = false;
        return;
      }
      row.hidden = !!q && row.getAttribute('data-search').indexOf(q) === -1;
      if (!row.hidden) dateShown = true;
    });
    if (dateRowNode) dateRowNode.hidden = !dateShown;
    scheduleRove();
  }

  // "Combined · list": a sticky header over one table, a date row above each day and a row per fixture.
  function combinedListView(ctx) {
    var state = ctx.opt.state;
    var items = drawItems(ctx, ctx.opt.data.list);
    var gone = [];
    ctx.fx.forEach(function (fx) {
      if (fx.movedFrom && ctx.filters(fx)) gone = gone.concat(ghostsOf(fx).filter(ctx.inMonth));
    });
    if (!items.length && !gone.length) return noMatches();
    var body = roveGroup(el('tbody'));
    var head = el('tr');
    LIST_COLUMNS.forEach(function (name) { head.appendChild(el('th', name === 'Score' ? 'fx-score' : '', name)); });
    var table = append(el('table', 'fx-table'), append(el('thead'), head), body);
    var refresh = function () { applyListFilter(table, state); };
    var filter = el('input', 'list-filter');
    filter.type = 'search';
    filter.placeholder = 'Filter by team, competition, round, venue or rule';
    filter.setAttribute('aria-label', 'Filter the list');
    filter.value = state.query;
    filter.addEventListener('input', function () {
      state.query = filter.value;
      refresh();
      syncHash();
    });
    var days = itemsByDay(items);
    gone.forEach(function (move) {
      if (!days.some(function (day) { return day.date === move.to; })) days.push({ date: move.to, items: [] });
    });
    days.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; });
    days.forEach(function (day) {
      body.appendChild(dateRow(day.date, day.items));
      day.items.forEach(function (fx) { body.appendChild(fixtureRow(fx, ctx.club)); });
      gone.forEach(function (move) { if (move.to === day.date) body.appendChild(goneRow(move)); });
    });
    refresh();
    var root = el('div');
    append(root, append(el('div', 'list-tools'), filter), table);
    return root;
  }

  // A calendar day's spoken description. The rule points are a part of their own, so they
  // are only named while they are shown (#272).
  function dayName(label, net, found) {
    return append(el('span', 'sr-only day-desc', label), net ? el('span', 'said-net', net) : null,
      document.createTextNode((found || '') + '. '));
  }

  // The month calendar. One button per date, every month a week grid. The day detail
  // opens as a block directly under the week row that holds the day.
  function monthCalendarView(ctx) {
    var data = ctx.opt.calendar();
    var state = ctx.opt.state;
    var days = {};
    data.days.forEach(function (day) { days[day.date] = day; });
    var maybes = DATA.maybe || {};
    var leagueDays = {};
    var teamDays = {};
    ctx.fx.forEach(function (fx) {
      if (fx.kind !== 'league') return;
      leagueDays[fx.date + '|' + fx.comp] = true;
      fx.teams.forEach(function (id) { teamDays[fx.date + '|' + id] = true; });
    });
    if (!data.months.length) return el('div', 'desc', 'Nothing scheduled yet.');
    var root = el('div');
    var cells = {};
    var months = data.months.filter(function (month) {
      return (!state.month || month.key === state.month) && month.weeks.some(function (week) {
        return week.some(function (iso) { return iso && (days[iso] || ctx.ghostsOn(iso).length); });
      });
    });

    // The visible games of a day, counted per competition (in the day's own competition order).
    function countsOf(day) {
      var counts = {};
      ctx.visible(day.ids).forEach(function (uid) {
        var comp = ctx.fx[uid].comp;
        counts[comp] = (counts[comp] || 0) + 1;
      });
      // Competitions under one tag share a colour, so a day counts them together.
      var tagged = [];
      day.comps.forEach(function (comp) {
        if (!counts[comp]) return;
        var tag = DATA.competitions[comp].short;
        var same = tagged.filter(function (c) { return DATA.competitions[c.comp].short === tag; })[0];
        if (!same) return tagged.push({ comp: comp, n: counts[comp] });
        same.n += counts[comp];
        same.merged = true;
      });
      return tagged;
    }

    // The leagues a day is judged by: the season's, narrowed by the Men/Women filter, and with
    // a club picked, to those one of its teams plays in, each with that team (#274).
    function leaguesShown() {
      var shown = [];
      DATA.leagues.forEach(function (league) {
        if (ctx.gender && ctx.gender !== league.gender) return;
        var team = ctx.club ? teamsOf(ctx.club).filter(function (id) { return league.teams.indexOf(id) !== -1; })[0] : '';
        if (team !== undefined) shown.push({ league: league, team: team });
      });
      return shown;
    }

    // Those of them that cannot play on `iso`, and why. A closure of the whole league yields to
    // a league match listed that day; a closed home ground only to the club's own match.
    function blocksOn(iso) {
      var found = [];
      leaguesShown().forEach(function (entry) {
        var league = entry.league, team = entry.team;
        var why;
        if (iso < league.from || iso > league.to) {
          why = 'outside the ' + league.name + ' season';
        } else {
          why = DATA.closures.all.filter(function (c) {
            return c[0] <= iso && iso <= c[1] && (!c[4] || c[4] === league.gender) && (!c[5].length || c[5].indexOf(league.comp) !== -1);
          }).map(function (c) { return c[2]; }).join('; ');
        }
        if (why) {
          if (!leagueDays[iso + '|' + league.comp]) {
            var who = ctx.club ? DATA.clubNames[ctx.club] + '’s ' + league.name + ' team' : league.name;
            found.push({ league: league.name, who: who, why: why });
          }
          return;
        }
        if (!team || teamDays[iso + '|' + team]) return;
        var grounds = [DATA.teams[team].venue].concat(DATA.teams[team].alt || []);
        if (!grounds.every(function (ground) { return groundClosures(iso, ground).length || tiesAt(iso, ground).length; })) return;
        var reasons = [];
        var taken = false;
        grounds.forEach(function (ground) {
          groundClosures(iso, ground).forEach(function (c) { if (reasons.indexOf(c[2]) === -1) reasons.push(c[2]); });
          tiesAt(iso, ground).forEach(function (tie) { taken = true; reasons.push(tie[2]); });
        });
        found.push({ league: league.name, ground: true, state: taken ? 'taken' : 'closed', why: reasons.join('; ') });
      });
      return found;
    }

    function groundClosures(iso, ground) {
      return (DATA.closures.venues[ground] || []).filter(function (c) { return c[0] <= iso && iso <= c[1]; });
    }

    // Cup and European ties sure to be played at `ground` that day.
    function tiesAt(iso, ground) {
      return (DATA.taken[ground] || []).filter(function (tie) { return tie[0] === iso && tie[3]; });
    }

    // "Blocked for Eliteserien and Toppserien: Constitution Day", one per reason. A closed ground
    // only rules out a home match, and names the league when the club's other team is unaffected.
    function blockLines(blocks) {
      var lines = [];
      blocks.forEach(function (block) {
        var same = lines.filter(function (line) { return line.why === block.why && line.ground === block.ground; })[0];
        if (!same) lines.push(same = { why: block.why, ground: block.ground, state: block.state, who: [], leagues: [] });
        same.who.push(block.who);
        same.leagues.push(block.league);
      });
      var teams = leaguesShown().length;
      return lines.map(function (line) {
        if (!line.ground) return 'Blocked for ' + line.who.join(' and ') + ': ' + line.why;
        var which = line.leagues.length < teams ? ' (' + line.leagues.join(' and ') + ')' : '';
        return 'No home match for ' + DATA.clubNames[ctx.club] + which + ': ground ' + line.state + ' (' + line.why + ')';
      });
    }

    // What is shut on the day: the leagues first, then single grounds, which grey nothing.
    function closedList(iso) {
      var grounds = Object.keys(DATA.closures.venues).concat(Object.keys(DATA.taken).filter(function (id) { return !DATA.closures.venues[id]; }));
      if (ctx.club) {
        var own = [];
        teamsOf(ctx.club).forEach(function (id) { own = own.concat(DATA.teams[id].venue, DATA.teams[id].alt || []); });
        grounds = grounds.filter(function (ground) { return own.indexOf(ground) !== -1; });
      }
      var lines = blockLines(blocksOn(iso)).map(function (text) { return ['day-block', text]; });
      grounds.forEach(function (ground) {
        groundClosures(iso, ground).forEach(function (c) { lines.push(['day-shut', DATA.venues[ground] + ' closed: ' + c[2]]); });
        tiesAt(iso, ground).forEach(function (tie) { lines.push(['day-shut', DATA.venues[ground] + ' taken: ' + tie[2]]); });
      });
      if (!lines.length) return null;
      var list = el('ul', 'day-closed');
      lines.forEach(function (line) { list.appendChild(el('li', line[0], line[1])); });
      return list;
    }

    // A date button: the day number, a dot and count per competition, and the day's figure.
    // The label names the counts.
    function dayButton(iso) {
      var day = days[iso];
      var comps = day ? countsOf(day) : [];
      var shownToday = day ? ctx.visible(day.ids) : [];
      var sum = shownToday.length ? totals(ctx.fx, shownToday) : null;
      var button = el('button', 'cal-day');
      button.type = 'button';
      button.setAttribute('data-date', iso);
      button.setAttribute('aria-expanded', 'false');
      // One tab stop for the whole calendar; the arrow keys walk the days (#41).
      button.tabIndex = -1;
      var ghosts = ctx.ghostsOn(iso).filter(function (move) { return !move.gone; });
      var left = ctx.ghostsOn(iso).length - ghosts.length;
      var guesses = shownToday.filter(function (uid) { return assumed(ctx.fx[uid]); }).length;
      var blocks = blocksOn(iso);
      // Greyed only when none of the leagues shown can play: a closed home ground still leaves away matches.
      var shut = blocks.filter(function (block) { return !block.ground; }).length;
      if (shut && shut === leaguesShown().length) button.setAttribute('data-shut', '');
      var label = longDateUnpadded(iso) + (blocks.length ? ' (' + blockLines(blocks).join('. ') + ')' : '') + (maybes[iso] ? ' (a team may play, if it advances)' : '') +
        (guesses ? ' (' + plural(guesses, 'game', 'games') + ' on an assumed day)' : '') +
        (ghosts.length ? ' (' + plural(ghosts.length, 'game', 'games') + ' may move here)' : '') +
        (left ? ' (' + plural(left, 'game', 'games') + ' moved from here)' : '') +
        (comps.length ? ': ' + comps.map(function (c) {
          var meta = DATA.competitions[c.comp];
          return (c.merged ? meta.short : meta.name) + ' ' + c.n;
        }).join(', ') : '') +
        (sum ? '; ' + plural(sum.games, 'game', 'games') : '');
      // Said only while the rule points are shown.
      var net = sum && sum.badged ? '; net ' + netText(sum.net) + ' pts' : '';
      button.setAttribute('data-label', label);
      button.setAttribute('data-net', net);
      // A day with codes or figures drawn is named by its content, the label first, so the
      // name always holds the visible text (WCAG 2.5.3); a bare day number is inside the label.
      var decorated = comps.length || sum || maybes[iso] || ghosts.length || left;
      if (decorated) button.appendChild(dayName(label, net));
      else button.setAttribute('aria-label', label);
      button.appendChild(el('span', 'cal-daynum', String(+iso.slice(8))));
      var box = el('span', 'cal-comps');
      comps.forEach(function (c) {
        var meta = DATA.competitions[c.comp];
        var item = el('span', 'cal-comp ' + meta.cls);
        var dot = el('span', 'cal-dot ' + meta.cls);
        dot.setAttribute('aria-hidden', 'true');
        dot.title = meta.name;
        item.appendChild(dot);
        item.appendChild(el('span', 'cal-lbl', meta.short));
        if (c.n > 1) item.appendChild(el('span', 'cal-n', String(c.n)));
        box.appendChild(item);
      });
      button.appendChild(box);
      if (maybes[iso]) {
        var maybeMark = el('span', 'cal-maybe', '?');
        maybeMark.setAttribute('aria-hidden', 'true');
        maybeMark.title = 'A team plays here only if it advances';
        button.appendChild(maybeMark);
      }
      if (guesses) {
        var guessMark = el('span', 'cal-prov', '≈');
        guessMark.setAttribute('aria-hidden', 'true');
        guessMark.title = plural(guesses, 'game', 'games') + ' on an assumed day: none published';
        button.appendChild(guessMark);
      }
      if (ghosts.length || left) {
        var moveMark = el('span', 'cal-move', '↷');
        moveMark.setAttribute('aria-hidden', 'true');
        moveMark.title = ghosts.length
          ? plural(ghosts.length, 'game', 'games') + ' may move here'
          : plural(left, 'game', 'games') + ' moved from here';
        button.appendChild(moveMark);
      }
      if (sum) button.appendChild(dayFigure(sum));
      cells[iso] = button;
      return button;
    }

    var details = el('div', 'day-details');
    details.id = 'cal-day-detail';
    details.setAttribute('role', 'region');
    // The detail is rebuilt under another week on every pick, so a separate, lasting region does the announcing.
    var live = el('div', 'sr-only');
    live.setAttribute('role', 'status');

    months.forEach(function (month) {
      var wrap = el('div', 'month');
      wrap.setAttribute('data-month-key', month.key);
      var grid = el('div', 'month-grid');
      var head = el('div', 'month-grid-row month-grid-head');
      WEEKDAYS.slice(1).concat(WEEKDAYS[0]).forEach(function (name) { head.appendChild(el('span', '', name)); });
      grid.appendChild(head);
      month.weeks.forEach(function (week) {
        var row = el('div', 'month-grid-row');
        week.forEach(function (iso) {
          // A neighbouring month's day: empty space, so the date is not listed twice.
          if (!iso) {
            var pad = el('span', 'cal-day cal-pad');
            pad.setAttribute('aria-hidden', 'true');
            row.appendChild(pad);
            return;
          }
          row.appendChild(dayButton(iso));
        });
        grid.appendChild(row);
      });
      append(wrap, el('h3', '', month.label), grid);
      root.appendChild(wrap);
    });
    // What the grid's marks mean, under the heading of the first month and of the league's
    // first, where the jump to the schedule lands (#272).
    function monthKey() {
      var key = el('p', 'month-key');
      var seen = {};
      ctx.fx.forEach(function (fx) {
        if (fx.kind !== 'league' || seen[fx.comp]) return;
        seen[fx.comp] = true;
        var dot = el('span', 'key-dot ' + DATA.competitions[fx.comp].cls);
        dot.setAttribute('aria-hidden', 'true');
        append(key, append(el('span'), dot, document.createTextNode(' ' + DATA.competitions[fx.comp].name)));
      });
      append(key, el('span', '', 'other colours: cup, Europe'), el('span', '', '? only if a team advances'),
        el('span', '', '↷ possible move'), el('span', '', 'greyed: no league matches possible'));
      return key;
    }
    var drawn = root.querySelectorAll('.month');
    var first = root.querySelector('.month[data-month-key="' + ctx.opt.leagueStart().slice(0, 7) + '"]');
    [drawn[0], first].forEach(function (month) {
      if (!month || month.querySelector('.month-key')) return;
      var key = monthKey();
      month.querySelector('h3').insertAdjacentElement('afterend', key);
      key.insertAdjacentElement('afterend', el('div', 'legend-slot'));
    });
    if (!months.length) root.appendChild(noMatches());

    // The teams that play on `iso` only if they advance, one line per round; null when none.
    function maybeList(iso) {
      if (!maybes[iso]) return null;
      var list = el('ul', 'day-maybe');
      maybes[iso].forEach(function (round) {
        list.appendChild(el('li', '', round[0] + ' — ' + round[1].map(function (t) { return t[0] + ' (' + t[1] + ')'; }).join(', ')));
      });
      return list;
    }

    // Previous and next match day: the nearest dates with a visible game.
    function matchDayFrom(iso, step) {
      var found = null;
      data.days.forEach(function (day) {
        if (day.date === iso || !cells[day.date]) return;
        var inRange = step < 0 ? day.date < iso : day.date > iso;
        if (inRange && ctx.visible(day.ids).length && (found === null || (step < 0 ? day.date > found : day.date < found))) {
          found = day.date;
        }
      });
      return found;
    }

    // The date `n` days from `iso`, as an ISO string.
    function shiftDate(iso, n) {
      var d = new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10) + n));
      return d.toISOString().slice(0, 10);
    }

    // Redraws the detail for `iso` (or closes it when `iso` is ''), under the row
    // holding that date. Returns the block, or null when none is open.
    function placeDetails(iso) {
      details.remove();
      details.textContent = '';
      root.querySelectorAll('button[data-date]').forEach(function (button) {
        var open = button.dataset.date === iso;
        button.classList.toggle('selected', open);
        button.setAttribute('aria-expanded', String(open));
        if (open) button.setAttribute('aria-controls', details.id);
        else button.removeAttribute('aria-controls');
      });
      var anchor = iso && cells[iso];
      if (!anchor) return null;
      details.setAttribute('aria-label', 'Games on ' + longDateUnpadded(iso));
      var day = days[iso];
      var ids = day ? ctx.visible(day.ids) : [];
      var ghosts = ctx.ghostsOn(iso);
      var head = append(el('div', 'rlabel'), el('b', '', day ? day.label : longDateUnpadded(iso)));
      var body = append(el('div', 'day-detail'), head);
      append(body, closedList(iso));
      if (ids.length) {
        var box = appendItems(roveGroup(el('div', 'fixtures')), drawItems(ctx, day.ids), function (fx) { return dayRow(fx, ctx.club); });
        ghosts.forEach(function (move) { box.appendChild(ghostCard(move, ctx.club)); });
        append(body, summaryNode(totals(ctx.fx, ids), false), box);
      } else {
        append(body, el('div', 'day-detail-empty', 'No games on this day.'));
        if (ghosts.length) {
          var ghostBox = roveGroup(el('div', 'fixtures'));
          ghosts.forEach(function (move) { ghostBox.appendChild(ghostCard(move, ctx.club)); });
          body.appendChild(ghostBox);
        }
      }
      append(body, maybeList(iso));
      append(details, body, dayStep(iso));
      anchor.closest('.month-grid-row').insertAdjacentElement('afterend', details);
      return details;
    }

    // "‹ Previous match day" and "Next match day ›" in the open detail.
    function dayStep(iso) {
      var box = el('div', 'day-step');
      [[-1, '‹ Previous match day'], [1, 'Next match day ›']].forEach(function (pair) {
        var target = matchDayFrom(iso, pair[0]);
        var button = el('button', '', pair[1]);
        button.type = 'button';
        button.disabled = target === null;
        button.setAttribute('data-step', String(pair[0]));
        if (target !== null) button.addEventListener('click', function () { openDay(target, true); });
        box.appendChild(button);
      });
      return box;
    }

    // Says what a pick opened, since the detail sits below the week and focus stays on the day.
    function announce(iso) {
      if (!iso) {
        live.textContent = 'Day details closed.';
        return;
      }
      var day = days[iso];
      var ids = day ? ctx.visible(day.ids) : [];
      var moving = ctx.ghostsOn(iso).length;
      var shut = blockLines(blocksOn(iso));
      live.textContent = longDateUnpadded(iso) + ': ' + (shut.length ? shut.join('. ') + '. ' : '') + (ids.length
        ? plural(ids.length, 'game', 'games') + ' shown just below. Tab moves into the list.'
        : 'no games.') + (moving ? ' ' + plural(moving, 'game', 'games') + ' may move here.' : '');
    }

    function openDay(iso, moveFocus) {
      state.date = iso;
      syncHash();
      var shown = placeDetails(iso);
      if (!shown) return;
      announce(iso);
      ctx.opt.markLens(shown);
      if (moveFocus) cells[iso].focus({ preventScroll: true });
      shown.scrollIntoView({ block: 'nearest', behavior: scrollBehavior() });
    }

    root.addEventListener('click', function (event) {
      var button = event.target.closest('button[data-date]');
      if (!button) return;
      var iso = button.dataset.date;
      if (state.date === iso) {
        state.date = '';
        syncHash();
        placeDetails('');
        announce('');
        return;
      }
      openDay(iso, false);
    });

    // Arrow keys walk the date buttons: left and right by a day, up and down by a
    // week, skipping empty days and crossing months.
    root.addEventListener('keydown', function (event) {
      var steps = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
      var step = steps[event.key];
      if (!event.target.matches || !event.target.matches('button[data-date]')) return;
      if (event.key === 'Home' || event.key === 'End') {
        var dates = Object.keys(cells).sort();
        event.preventDefault();
        cells[dates[event.key === 'Home' ? 0 : dates.length - 1]].focus();
        return;
      }
      if (!step) return;
      var start = event.target.dataset.date;
      var target = null;
      // Enough steps to reach across the whole calendar, far past its last date.
      for (var k = 1; k <= 1000 && !target; k++) {
        var candidate = shiftDate(start, k * step);
        if (cells[candidate]) target = candidate;
      }
      if (!target) return;
      event.preventDefault();
      cells[target].focus();
    });

    // The tab stop is the picked day, else the first one.
    root.addEventListener('focusin', function (event) {
      if (!event.target.matches || !event.target.matches('button[data-date]')) return;
      Object.keys(cells).forEach(function (key) { cells[key].tabIndex = cells[key] === event.target ? 0 : -1; });
    });
    var dated = Object.keys(cells).sort();
    var stop = cells[state.date] || cells[dated[0]];
    if (stop) stop.tabIndex = 0;
    root.appendChild(live);
    placeDetails(cells[state.date] ? state.date : '');
    return root;
  }

  // ------------------------------------------------------ club timeline
  //
  // A club's teams side by side, one row per date. Rest gaps and the pairing
  // tags are worked out from each team's own fixtures, hidden or not, so a
  // filter narrows what is drawn without changing what the gaps mean.

  var DAY_MS = 86400000;

  function daysBetween(from, to) {
    var start = Date.UTC(+from.slice(0, 4), +from.slice(5, 7) - 1, +from.slice(8, 10));
    var end = Date.UTC(+to.slice(0, 4), +to.slice(5, 7) - 1, +to.slice(8, 10));
    return Math.round((end - start) / DAY_MS);
  }

  function byDateThenUid(a, b) {
    return a.date < b.date ? -1 : a.date > b.date ? 1 : a.uid - b.uid;
  }

  // Where a team plays a fixture: 'home', 'away', 'neutral', or 'unknown' for a
  // tie whose venue is not decided yet. Only home and away count towards tags.
  var VENUE_OF_SHAPE = { square: 'home', diamond: 'away', circle: 'neutral', 'square-dim': 'unknown' };
  var VENUE_MARK = {
    home: ['H', 'Home'], away: ['A', 'Away'], neutral: ['N', 'Neutral venue'], unknown: ['?', 'Venue not decided']
  };

  function venueFor(fx, teamId) {
    if (fx.away) return fx.home.team === teamId ? 'home' : 'away';
    return VENUE_OF_SHAPE[fx.home.shape] || 'unknown';
  }

  function opponentText(fx, teamId) {
    if (!fx.away) return fx.round + ' · ' + fx.versus;
    return fx.home.team === teamId ? fx.away.name : fx.home.name;
  }

  function timelineCard(fx, teamId, gap) {
    var mark = VENUE_MARK[venueFor(fx, teamId)];
    var card = tag(el('div', 'tl-fx has-detail' + edgeClass(fx)), fx);
    var venue = el('span', 'tl-ha', mark[0]);
    venue.title = mark[1];
    var gapText = gap === null ? 'first match' : plural(gap, 'day', 'days') + ' since last match';
    var visual = append(
      el('span', 'tl-visual'),
      append(el('span', 'tl-top'), competitionTag(fx), venue),
      el('span', 'tl-opp', opponentText(fx, teamId)),
      el('span', 'tl-gap', (fx.time ? fx.time + ' · ' : '') + gapText),
      movedTag(fx), assumedTag(fx), certaintyTag(fx)
    );
    return append(card, fixtureControl('tl-main', visual, fixtureSentence(fx) + ' ' + gapText + '.'), flagBox(fx), moveButtons(fx));
  }

  // Tags for each date over the club's teams: two of them playing that day
  // (flagged when both are at home), and the back-to-back pairs with the day
  // before or after, both at home or both away.
  function timelineNotes(own, teams) {
    var notes = {};
    function note(date, text, bad) {
      var list = notes[date] || (notes[date] = []);
      if (!list.some(function (n) { return n.text === text; })) list.push({ text: text, bad: bad });
    }
    var byDate = {};
    own.forEach(function (fx) { (byDate[fx.date] || (byDate[fx.date] = [])).push(fx); });
    var dates = Object.keys(byDate).sort();
    dates.forEach(function (date) {
      var playing = [];
      var atHome = [];
      teams.forEach(function (t) {
        var mine = byDate[date].filter(function (fx) { return fx.teams.indexOf(t) !== -1; });
        if (!mine.length) return;
        playing.push(t);
        if (mine.some(function (fx) { return venueFor(fx, t) === 'home'; })) atHome.push(t);
      });
      if (playing.length < 2) return;
      if (atHome.length === playing.length) note(date, 'both home the same day', true);
      else note(date, 'same day', false);
    });
    dates.forEach(function (date, i) {
      var next = dates[i + 1];
      if (!next || daysBetween(date, next) !== 1) return;
      byDate[date].forEach(function (a) {
        byDate[next].forEach(function (b) {
          teams.forEach(function (t) {
            teams.forEach(function (u) {
              if (u === t || a.teams.indexOf(t) === -1 || b.teams.indexOf(u) === -1) return;
              var va = venueFor(a, t);
              var vb = venueFor(b, u);
              var kind = va === 'home' && vb === 'home' ? 'home pair' : va === 'away' && vb === 'away' ? 'away pair' : '';
              if (!kind) return;
              note(date, kind, false);
              note(next, kind, false);
            });
          });
        });
      });
    });
    return notes;
  }

  function clubTimelineView(ctx) {
    var club = ctx.club;
    if (!club) return dualClubChooser(ctx.opt);
    var teams = teamsOf(club);
    // A picked side gets its own lane; the pairs and gaps still read both teams.
    var lanes = ctx.gender ? [genderTeam(club, ctx.gender)].filter(Boolean) : teams;
    var own = ctx.fx.filter(function (fx) { return fx.clubs.indexOf(club) !== -1; });
    var gap = {};
    teams.forEach(function (teamId) {
      var mine = own.filter(function (fx) { return fx.teams.indexOf(teamId) !== -1; }).sort(byDateThenUid);
      mine.forEach(function (fx, i) { gap[fx.uid + ':' + teamId] = i ? daysBetween(mine[i - 1].date, fx.date) : null; });
    });
    var notes = timelineNotes(own, teams);
    var byDate = {};
    own.forEach(function (fx) { (byDate[fx.date] || (byDate[fx.date] = [])).push(fx); });

    var root = el('div');
    var legend = 'One row per date. Each card is one team’s match that day, with the days since that team last played. ' +
      'Tags mark two of the club’s teams on the same day, or on back-to-back days.';
    if (ctx.gender) legend += ' With one team picked, the tags and gaps still count both teams.';
    root.appendChild(el('p', 'desc tl-legend', legend));
    var grid = roveGroup(el('div', 'tl-grid'));
    grid.style.setProperty('--lanes', String(lanes.length));
    var head = el('div', 'tl-head');
    head.appendChild(el('span', 'tl-date-h', 'Date'));
    lanes.forEach(function (teamId) { head.appendChild(el('span', 'tl-lane', DATA.teams[teamId].label)); });
    grid.appendChild(head);

    var others = {};
    own.forEach(function (fx) {
      if (!ctx.filters(fx)) return;
      ghostsOf(fx).filter(ctx.inMonth).forEach(function (move) { (others[move.to] = others[move.to] || []).push(move); });
    });
    var rows = 0;
    var dates = Object.keys(byDate);
    Object.keys(others).forEach(function (date) { if (dates.indexOf(date) === -1) dates.push(date); });
    dates.sort().forEach(function (date) {
      var shown = {};
      ctx.visible((byDate[date] || []).map(function (fx) { return fx.uid; })).forEach(function (uid) { shown[uid] = true; });
      if (!Object.keys(shown).length && !others[date]) return;
      rows++;
      var dayNotes = notes[date] || [];
      var row = el('div', 'tl-row' + (dayNotes.some(function (n) { return n.bad; }) ? ' tl-clash' : ''));
      var dateCell = append(el('div', 'tl-date'), el('b', '', shortDate(date)));
      dayNotes.forEach(function (n) { dateCell.appendChild(el('span', 'tl-tag' + (n.bad ? ' tl-tag-bad' : ''), n.text)); });
      row.appendChild(dateCell);
      lanes.forEach(function (teamId) {
        var cell = el('div', 'tl-cell');
        (byDate[date] || []).filter(function (fx) { return fx.teams.indexOf(teamId) !== -1 && shown[fx.uid]; })
          .forEach(function (fx) { cell.appendChild(timelineCard(fx, teamId, gap[fx.uid + ':' + teamId])); });
        // A possible or left date sits in the lane of the home team, or the club's one there.
        (others[date] || []).filter(function (move) {
          return move.fx.teams.indexOf(teamId) !== -1;
        }).forEach(function (move) { cell.appendChild(ghostCard(move, club, false)); });
        row.appendChild(cell);
      });
      grid.appendChild(row);
    });
    if (!rows) return noMatches();
    root.appendChild(grid);
    return root;
  }

  // Shown when no club is picked: the six dual clubs as ways in.
  function dualClubChooser(opt) {
    var box = el('div', 'tl-choose');
    box.appendChild(el('p', 'desc', 'Pick a club in Filters to see its two teams on one timeline, or start from a dual club:'));
    var list = el('div', 'tl-choices');
    DATA.dualClubs.forEach(function (club) {
      var button = el('button', 'tl-club-btn', DATA.clubNames[club]);
      button.type = 'button';
      button.addEventListener('click', function () { opt.setClub(club); });
      list.appendChild(button);
    });
    box.appendChild(list);
    return box;
  }

  var VIEWS = {
    'by-competition': byCompetitionView,
    'month-calendar': monthCalendarView,
    'combined-calendar': combinedCalendarView,
    'combined-list': combinedListView,
    'club-timeline': clubTimelineView,
    'ground': groundView
  };

  // ------------------------------------------------------------- one ground
  //
  // Every match at one ground by date, beside the days the season closes it, so a
  // reader can check for collisions (#234). The page's filters do not apply.

  // The ground a fixture is played at; '' when none is known (an away or undecided tie).
  function groundOf(fx) {
    if (fx.venueId) return fx.venueId;
    if (fx.home.shape === 'square') return DATA.teams[fx.teams[0]].venue;
    if (fx.home.shape !== 'circle') return '';
    return Object.keys(DATA.venues).filter(function (id) { return DATA.venues[id] === fx.venue; })[0] || '';
  }

  function dateSpan(from, to) {
    return from === to ? shortDate(from) : shortDate(from) + ' – ' + shortDate(to);
  }

  // The season's closures of `ground`, its own and those of every ground, as rows.
  function closuresOf(ground) {
    function row(all) {
      return function (c) { return { date: c[0], end: c[1], reason: c[2], verified: c[3], all: all, gender: c[4] || '', comps: c[5] || [] }; };
    }
    return (DATA.closures.venues[ground] || []).map(row(false)).concat(DATA.closures.all.map(row(true)));
  }

  // Whether a closure shuts out this league match: cup and European dates are not ours to close.
  function closes(c, fx) {
    return fx.kind === 'league' && (!c.gender || DATA.teams[fx.teams[0]].gender === c.gender) &&
      (!c.comps.length || c.comps.indexOf(fx.comp) !== -1);
  }

  function closureWords(c) {
    if (!c.all) return 'Closed: ';
    var who = c.gender ? (c.gender === 'women' ? 'women’s ' : 'men’s ') : '';
    // One that shuts out a single competition names it.
    var names = c.comps.map(function (id) { return (DATA.competitions[id] || { name: id }).name; });
    return 'No ' + (names.length ? names.join(' or ') + ' matches' : who + 'league matches') + ' anywhere: ';
  }

  function groundPicker(ctx, ground) {
    var box = el('label', 'ground-pick', 'Ground ');
    var select = el('select', 'ground-select');
    var none = el('option', '', 'Choose a ground…');
    none.value = '';
    select.appendChild(none);
    Object.keys(DATA.venues).filter(function (id) {
      return DATA.closures.venues[id] || ctx.fx.some(function (fx) { return groundOf(fx) === id; });
    }).sort(function (a, b) { return DATA.venues[a].localeCompare(DATA.venues[b], 'nb'); }).forEach(function (id) {
      var option = el('option', '', DATA.venues[id]);
      option.value = id;
      select.appendChild(option);
    });
    select.value = ground;
    select.addEventListener('change', function () { ctx.opt.setGround(select.value); });
    return append(box, select);
  }

  function groundRow(kind, date, label, body) {
    var row = el('li', 'ground-row ground-' + kind);
    append(row, el('span', 'ground-date', label), body);
    row.setAttribute('data-date', date);
    return row;
  }

  function groundMatch(fx) {
    var body = el('span');
    var teams = fx.away ? fx.home.full + ' v ' + fx.away.full : fx.home.full + ' ' + versusText(fx);
    append(body, competitionTag(fx), document.createTextNode(' ' + (fx.time ? fx.time + ' · ' : '') + teams));
    var note = [fx.kind === 'league' ? 'Round ' + fx.roundNo : fx.round];
    if (fx.kind === 'league' && (DATA.teams[fx.teams[0]].alt || []).indexOf(groundOf(fx)) !== -1) {
      note.push('home team’s alternate ground');
    }
    if (assumed(fx)) note.push(assumedWords(fx));
    body.appendChild(el('span', 'ground-note', note.join(' · ')));
    append(body, movedTag(fx), certaintyTag(fx), flagBox(fx), moveButtons(fx));
    return body;
  }

  function groundView(ctx) {
    var state = ctx.opt.state;
    var club = state.club;
    var ground = state.ground || (club ? DATA.teams[genderTeam(club, state.gender) || teamsOf(club)[0]].venue : '');
    var root = el('div');
    root.appendChild(groundPicker(ctx, ground));
    if (!ground) {
      root.appendChild(el('p', 'desc', 'Pick a ground, or a club in the filters to open its home ground.'));
      return root;
    }
    var closures = closuresOf(ground);
    var matches = ctx.fx.filter(function (fx) { return groundOf(fx) === ground && ctx.inMonth({ to: fx.date }); });
    var ghosts = [];
    ctx.fx.forEach(function (fx) {
      ghostsOf(fx).filter(ctx.inMonth).forEach(function (move) {
        if ((move.venueId || groundOf(fx)) === ground) ghosts.push(move);
      });
    });
    // A league match collides with another on the day, a closure, or a tie sure to be played here.
    var taken = {};
    matches.forEach(function (fx) { if (fx.kind === 'league') taken[fx.date] = (taken[fx.date] || 0) + 1; });
    function closedFor(fx) {
      return closures.filter(function (c) { return c.date <= fx.date && fx.date <= c.end && closes(c, fx); })[0];
    }
    var items = closures.filter(function (c) {
      return !state.month || (c.date.slice(0, 7) <= state.month && state.month <= c.end.slice(0, 7));
    }).map(function (c) { return { date: c.date, order: 0, closure: c }; })
      .concat(matches.map(function (fx) { return { date: fx.date, order: 1, time: fx.time, fx: fx }; }))
      .concat(ghosts.map(function (move) { return { date: move.to, order: 2, move: move }; }));
    items.sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : a.order - b.order || ((a.time || '') < (b.time || '') ? -1 : 1);
    });
    var clashes = 0;
    var list = roveGroup(el('ol', 'ground-rows'));
    items.forEach(function (item) {
      var row;
      if (item.closure) {
        var c = item.closure;
        var body = el('span');
        append(body, el('span', 'ground-word', closureWords(c)),
          document.createTextNode(c.reason || 'no reason recorded'));
        if (!c.verified) body.appendChild(el('span', 'ground-note', 'Dates not verified.'));
        row = groundRow('closed', c.date, dateSpan(c.date, c.end), body);
      } else if (item.fx) {
        var fx = item.fx;
        row = tag(groundRow('match', fx.date, shortDate(fx.date), groundMatch(fx)), fx);
        row.removeAttribute('id');
        var closed = closedFor(fx);
        var ties = (DATA.taken[ground] || []).filter(function (tie) { return tie[0] === fx.date; });
        var tied = fx.kind === 'league' && ties.some(function (tie) { return tie[3]; });
        if (closed || tied || (fx.kind === 'league' && taken[fx.date] > 1)) {
          clashes++;
          row.classList.add('ground-clash');
          row.lastChild.appendChild(el('span', 'ground-note ground-word', closed ? 'Collision: the ground is closed this day.' :
            tied ? 'Collision: a cup or European tie has the ground this day.' : 'Collision: two matches this day.'));
        }
        ties.forEach(function (tie) {
          if (fx.kind === 'league' || tie[1] !== fx.teams[0]) return;
          row.lastChild.appendChild(el('span', 'ground-note', tie[3] ? 'Takes the ground: no league match here this day.' :
            'Takes the ground only if they advance; a league match here this day would then move.'));
        });
      } else {
        var move = item.move;
        var said = move.gone
          ? matchupText(move.fx) + ': moved from here to ' + shortDate(move.fx.date)
          : 'May be needed: ' + matchupText(move.fx) + ', moving from ' + shortDate(move.fx.date) +
            (move.europe ? ' (between European legs)' : ' (' + percent(move.p) + ' chance)') +
            (move.risk ? '; may still clash in ' + move.risk + ' of outcomes' : '');
        row = groundRow('maybe', move.to, shortDate(move.to), append(el('span'), el('span', '', said), moveButtons(move.fx, move.gone ? null : move.to)));
      }
      list.appendChild(row);
    });
    var closedCount = closures.filter(function (c) { return !c.all; }).length;
    root.appendChild(el('p', 'ground-summary', DATA.venues[ground] + ': ' + plural(matches.length, 'match', 'matches') + ', ' +
      plural(closedCount, 'closed day or period', 'closed days or periods') + ' of its own, ' + plural(clashes, 'collision', 'collisions') + '.'));
    root.appendChild(list);
    return root;
  }

  // ------------------------------------------------------ option controller
  //
  // One controller per option panel, each with its own state:
  //   view, club, date (month calendar's selected day), and the rule lens:
  //   rule (a rule id, '' for none) and only (hide instead of dim).
  // `render()` is the single place a view is activated: it draws the active
  // view into its pane and empties the others. The panel carries the lens as
  // data-lens-rule / data-lens-only, and each fixture element is marked
  // .lens-hit or .lens-dim by `markLens`.

  var REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function ruleName(rule) { return rule.name; }

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  // A rule total as a whole number, one decimal when it is small.
  function points(total) {
    var text = Math.abs(total) < 10 ? (Math.round(total * 10) / 10).toFixed(1) : String(Math.round(total));
    return total > 0 ? '+' + text : text.replace('-', '−');
  }

  function initialState(panel) {
    return {
      view: PHONE.matches ? 'month-calendar' : panel.querySelector('.view-select').options[0].value,
      club: '', gender: '', ground: '', date: '', rule: '', only: false, month: '',
      kinds: DEFAULT_KINDS.slice(), query: '', closed: {}, rounds: {}, allRounds: null
    };
  }

  function Option(index, panel) {
    this.data = DATA.options[index];
    this.panel = panel;
    this.fx = null;
    this.stats = null;
    // The uids of the ticked moves (#194): the option's own, whatever the filters do.
    this.ticked = {};
    this.state = initialState(panel);
    this.target = null;
    this.clubSelect = panel.querySelector('.club-select');
    this.viewSelect = panel.querySelector('.view-select');
    // Held here: redrawing a view can take it out of the page.
    this.legend = panel.querySelector('.legend-wrap');
    this.lensSelect = panel.querySelector('.lens-select');
    this.lensOnly = panel.querySelector('.lens-only-box');
    this.monthSelect = panel.querySelector('.month-select');
    this.lensCaption = panel.querySelector('.lens-caption');
    this.headlines = panel.querySelector('.headlines');
    this.scopeBanner = panel.querySelector('.scope-banner');
    this.scopeText = panel.querySelector('.scope-text');
    this.scopeCard = panel.querySelector('.scope-card');
    this.scopeCount = panel.querySelector('.scope-count');
    this.lensCount = panel.querySelector('.lens-count');
    var self = this;
    // Each competition button toggles its kind.
    panel.querySelectorAll('.kind-btn[data-kind]').forEach(function (button) {
      button.addEventListener('click', function () {
        var kind = button.dataset.kind;
        var kinds = self.state.kinds;
        self.setKinds(kinds.indexOf(kind) !== -1 ? kinds.filter(function (k) { return k !== kind; }) : kinds.concat(kind));
      });
    });
    panel.querySelectorAll('.kind-hint-btn').forEach(function (button) {
      button.addEventListener('click', function () {
        var missing = button.parentNode.getAttribute('data-missing').split(' ');
        self.setKinds(self.state.kinds.concat(missing));
      });
    });
    this.viewSelect.addEventListener('change', function () {
      self.state.view = self.viewSelect.value;
      pushNext = true;
      self.render();
    });
    this.clubSelect.addEventListener('change', function () { self.setClub(self.clubSelect.value); });
    panel.querySelectorAll('.gender-btn').forEach(function (button) {
      button.addEventListener('click', function () { self.setGender(button.dataset.gender); });
    });
    panel.querySelector('.scope-clear').addEventListener('click', function () { self.setClub(''); });
    this.monthSelect.addEventListener('change', function () { self.setMonth(self.monthSelect.value); });
    panel.querySelector('.month-clear').addEventListener('click', function () {
      self.setMonth('');
      self.monthSelect.focus();
    });
    this.lensSelect.addEventListener('change', function () { self.setLens(self.lensSelect.value); });
    this.lensOnly.addEventListener('change', function () { self.setLens(self.state.rule, self.lensOnly.checked); });
    // A chip removes its own filter; the last one removes them all.
    panel.querySelectorAll('.bar-chips .chip').forEach(function (chip) {
      chip.addEventListener('click', function () {
        var at = self.shownChips().indexOf(chip);
        self.removeFilter(chip);
        self.focusChip(chip.classList.contains('filters-clear') ? -1 : at);
      });
    });
  }

  Option.prototype.removeFilter = function (chip) {
    var state = this.state;
    if (chip.classList.contains('club-clear')) this.setClub('');
    else if (chip.classList.contains('gender-clear')) this.setGender('');
    else if (chip.classList.contains('lens-clear')) this.setLens('');
    else if (chip.classList.contains('kind-clear')) this.setKinds(state.kinds.concat(chip.dataset.kind));
    else {
      state.gender = '';
      state.kinds = DEFAULT_KINDS.slice();
      state.rule = '';
      state.only = false;
      this.setClub('');
    }
  };

  // The chips of the filters that are on, without "Clear all".
  Option.prototype.shownChips = function () {
    return Array.prototype.filter.call(this.panel.querySelectorAll('.bar-chips .chip:not(.filters-clear)'), function (chip) { return !chip.hidden; });
  };

  // After a removal the focus goes to the chip now in its place, or the Filters button when none is left.
  Option.prototype.focusChip = function (at) {
    var chips = this.shownChips();
    var next = at < 0 ? null : chips[Math.min(at, chips.length - 1)];
    (next || this.panel.querySelector('.filters-toggle')).focus({ preventScroll: true });
    if (next) next.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  };

  Option.prototype.setGround = function (ground) {
    this.state.ground = ground;
    this.render();
    var select = this.panel.querySelector('.ground-select');
    if (select) select.focus({ preventScroll: true });
  };

  // Scrolls to the top of the chosen option's schedule, its bar stuck to the screen's edge.
  // In the month calendar that is the month of the first league round, the earlier
  // months above it (#272).
  Option.prototype.showSchedule = function () {
    var to = this.panel.querySelector('.schedule-start');
    var state = this.state;
    if (state.view === 'month-calendar' && !state.month) {
      var month = this.panel.querySelector('.month[data-month-key="' + this.leagueStart().slice(0, 7) + '"]');
      if (month && month.previousElementSibling) to = month;
    }
    to.scrollIntoView({ block: 'start', behavior: scrollBehavior() });
  };

  // The one place the club filter changes. A dual club opens on the timeline;
  // clearing the club leaves the timeline, which has nothing to draw without one.
  Option.prototype.setClub = function (club) {
    var state = this.state;
    state.club = club || '';
    if (state.club && state.gender && !genderTeam(state.club, state.gender)) state.gender = '';
    // The ground view follows the club picked.
    state.ground = '';
    // Picking a club opens its rounds, whatever was folded before.
    if (state.club) {
      state.rounds = {};
      state.allRounds = null;
    }
    this.clubSelect.value = state.club;
    // A dual club opens on the timeline, unless the reader is already on another view.
    if (state.club && isDual(state.club) && state.view === 'by-competition') state.view = 'club-timeline';
    else if (!state.club && state.view === 'club-timeline') state.view = 'by-competition';
    this.render();
  };

  Option.prototype.setKinds = function (kinds) {
    this.state.kinds = ALL_KINDS.filter(function (kind) { return kinds.indexOf(kind) !== -1; });
    this.render();
  };

  // The line above each view naming the competitions that are hidden, with a button to show them.
  Option.prototype.renderHints = function () {
    var kinds = this.state.kinds;
    var missing = ALL_KINDS.filter(function (kind) { return kinds.indexOf(kind) === -1; });
    var names = missing.map(function (kind) { return KIND_LABEL[kind]; });
    var list = names.length > 1 ? names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] : names[0];
    var plural = missing.length > 1 || missing[0] !== 'european';
    var text = list + (plural ? ' are hidden' : ' is hidden');
    var button = plural ? 'Show them' : 'Show it';
    this.panel.querySelectorAll('.kind-hint').forEach(function (hint) {
      hint.hidden = !missing.length;
      hint.querySelector('.kind-hint-text').textContent = text;
      hint.querySelector('.kind-hint-btn').textContent = button;
      hint.setAttribute('data-missing', missing.join(' '));
    });
  };

  Option.prototype.renderKinds = function () {
    var kinds = this.state.kinds;
    this.panel.querySelectorAll('.kind-btn[data-kind]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(kinds.indexOf(button.dataset.kind) !== -1));
    });
  };

  Option.prototype.setGender = function (gender) {
    this.state.gender = gender || '';
    this.render();
  };

  // Option tabs share the filters, view, rule lens and selected day, so the same
  // slice of the season can be flipped between options.
  Option.prototype.adopt = function (shared) {
    this.state.club = shared.club;
    this.state.gender = shared.gender;
    this.state.ground = shared.ground;
    this.state.view = shared.view;
    this.state.rule = shared.rule;
    this.state.only = shared.only;
    this.state.date = shared.date;
    this.state.kinds = shared.kinds.slice();
    this.state.month = shared.month;
    this.state.query = shared.query;
    this.state.closed = Object.assign({}, shared.closed);
    this.state.rounds = Object.assign({}, shared.rounds);
    this.state.allRounds = shared.allRounds;
    this.clubSelect.value = shared.club;
  };

  // Every month a fixture of this option can sit in, its possible dates included.
  Option.prototype.months = function () {
    var seen = {};
    var start = SEASON_VIEWS.indexOf(this.state.view) === -1 ? '' : this.leagueStart();
    this.fx.forEach(function (fx) {
      if (fx.kind !== 'league' && fx.date < start) return;
      seen[fx.date.slice(0, 7)] = true;
      ghostsOf(fx).forEach(function (move) { seen[move.to.slice(0, 7)] = true; });
    });
    return Object.keys(seen).sort();
  };

  Option.prototype.setMonth = function (month) {
    this.state.month = month || '';
    this.render();
  };

  Option.prototype.renderMonth = function () {
    var select = this.monthSelect;
    var month = this.state.month;
    var months = this.months();
    if (month && months.indexOf(month) === -1) months.push(month);
    while (select.options.length > 1) select.remove(1);
    months.forEach(function (key) {
      var option = el('option', '', MONTH_NAMES[+key.slice(5) - 1] + ' ' + key.slice(0, 4));
      option.value = key;
      select.appendChild(option);
    });
    select.value = month;
    this.panel.querySelector('.month-clear').disabled = !month;
  };

  Option.prototype.context = function () {
    var opt = this;
    var club = this.state.club;
    var gender = this.state.gender;
    var rule = this.state.rule;
    var only = this.state.only;
    var kinds = this.state.kinds;
    var month = this.state.month;
    var fx = this.fx;
    function matches(f) { return !rule || f.rules.indexOf(rule) !== -1; }
    function filters(f) {
      return kinds.indexOf(f.kind) !== -1 && ofTeams(f, club, gender) && (!only || matches(f));
    }
    function inMonth(move) { return !month || move.to.slice(0, 7) === month; }
    // The season views open at the first league round; what comes before it is listed above them.
    var start = SEASON_VIEWS.indexOf(this.state.view) === -1 ? '' : this.leagueStart();
    function show(f) { return filters(f) && !(f.kind !== 'league' && f.date < start) && (!month || f.date.slice(0, 7) === month); }
    return {
      opt: this,
      fx: fx,
      club: club,
      gender: gender,
      rule: rule,
      filtering: !!club || !!gender || only || !!month || kinds.length !== ALL_KINDS.length,
      filters: filters,
      inMonth: inMonth,
      matches: matches,
      show: show,
      visible: function (ids) { return ids.filter(function (uid) { return show(fx[uid]); }); },
      // The fallback moves arriving on `iso` from fixtures the filters leave showing.
      ghostsOn: function (iso) {
        return (opt.movesByDate()[iso] || []).filter(function (move) { return filters(move.fx) && inMonth(move); }).sort(byKickoff);
      }
    };
  };

  // The day of the option's first league match as generated, or ''.
  Option.prototype.leagueStart = function () {
    return this.data.matches.reduce(function (first, m) { return !first || m.d < first ? m.d : first; }, '');
  };

  // Whether a cup or European tie is played only if the team gets that far (#268).
  function conditionWords(fx) {
    if (fx.certain !== undefined) return certaintyWords(fx);
    var maybe = (DATA.maybe || {})[fx.date] || [];
    return maybe.some(function (round) { return round[1].some(function (t) { return t[0] === fx.home.full; }); }) ? 'if they advance' : '';
  }

  // "Tue 19 Jan", with home or away, the opponent and the condition where known.
  function legWords(fx, unconditioned, unnamed) {
    var words = [shortDate(fx.date)];
    if (fx.home.shape === 'square') words.push('home');
    else if (fx.home.shape === 'diamond') words.push('away');
    if (!unnamed && fx.versus && fx.versus.indexOf('TBD') !== 0) words.push(versusText(fx));
    var condition = !unconditioned && conditionWords(fx);
    if (condition) words.push('(' + condition + ')');
    return words.join(' ');
  }

  // A round with more clubs than this folds their names.
  var PRESEASON_NAMES = 4;

  // The away entries that are the other side of a home cup tie, by the home entry's uid,
  // so a tie between two tracked clubs is listed once (#277).
  function otherSides(list) {
    var found = {};
    list.forEach(function (home) {
      if (home.kind !== 'cup' || home.home.shape !== 'square' || !home.foes.length) return;
      var aways = list.filter(function (away) {
        return away.kind === 'cup' && away.comp === home.comp && away.round === home.round && away.date === home.date &&
          away.home.shape === 'diamond' && home.foes.indexOf(away.teams[0]) !== -1 && away.foes.indexOf(home.teams[0]) !== -1;
      });
      if (aways.length) found[home.uid] = aways;
    });
    return found;
  }

  // The cup and European ties before the first league round, a block of their own above
  // the season views: by competition and round, one line per tie (#272). A round of
  // several lines folds to its name and count, and the rounds reached only by advancing
  // fold together.
  Option.prototype.renderPreseason = function () {
    var box = this.panel.querySelector('.preseason');
    var state = this.state;
    var start = this.leagueStart();
    box.textContent = '';
    var ctx = this.context();
    var shown = SEASON_VIEWS.indexOf(state.view) === -1 || state.month || !start ? [] : this.fx.filter(function (fx) {
      return fx.kind !== 'league' && fx.date < start && ctx.filters(fx);
    });
    box.hidden = !shown.length;
    if (!shown.length) return;
    shown.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : a.uid - b.uid; });
    var sides = otherSides(shown);
    var listed = [];
    Object.keys(sides).forEach(function (uid) { listed = listed.concat(sides[uid]); });
    var rounds = [];
    shown.forEach(function (fx) {
      if (listed.indexOf(fx) !== -1) return;
      var name = fx.round.replace(/ \((first|second) leg\)$/, '');
      var round = rounds.filter(function (r) { return r.comp === fx.comp && r.name === name; })[0];
      if (!round) rounds.push(round = { comp: fx.comp, name: name, first: fx, teams: [] });
      var team = round.teams.filter(function (t) { return t.id === fx.teams[0]; })[0];
      if (!team) round.teams.push(team = { id: fx.teams[0], legs: [] });
      team.legs.push(fx);
    });
    var list = el('ul');
    function maybe(round) { return round.teams.every(function (team) { return team.legs.every(conditionWords); }); }
    var later = rounds.filter(maybe);
    var laterList = el('ul');
    rounds.forEach(function (round) {
      // Teams that share their dates and opponents share their words.
      var lines = [];
      round.teams.forEach(function (team) {
        // A condition all the legs share is said once, after them.
        var condition = conditionWords(team.legs[0]);
        var shared = team.legs.every(function (fx) { return conditionWords(fx) === condition; });
        // Legs against one opponent name it once, after both.
        var once = team.legs.length > 1 && team.legs.every(function (fx) { return fx.versus === team.legs[0].versus; }) &&
          team.legs[0].versus.indexOf('TBD') !== 0;
        var said = team.legs.map(function (fx) { return legWords(fx, shared, once); }).join(', ') +
          (once ? ' ' + versusText(team.legs[0]) : '') +
          (shared && condition ? ' (' + condition + ')' : '');
        var draw = /^TBD \((draw .*)\)$/.exec(team.legs[0].versus);
        if (draw) said += ', ' + draw[1];
        var line = lines.filter(function (l) { return l.said === said; })[0];
        if (!line) lines.push(line = { said: said, teams: [] });
        line.teams.push(team);
      });
      var fold = round.teams.length > 1 && lines.length > 1;
      // A European round's name says what it is; a cup round needs its cup.
      // With more than one tie in a round, each has a line of its own.
      var head = el(fold ? 'summary' : 'span');
      append(head, round.first.kind === 'cup' ? competitionTag(round.first) : null, el('b', '', ' ' + round.name));
      var item = el('li');
      var body = fold ? append(el('details'), head) : append(item, head);
      if (fold) {
        // Over several days a round is not that many ties on its first one: say so, and count clubs.
        var spread = round.teams.some(function (team) { return team.legs.some(function (fx) { return fx.date !== round.first.date; }); });
        var count = spread ? round.teams.reduce(function (n, team) { return n + 1 + (sides[team.legs[0].uid] || []).length; }, 0) + ' clubs' :
          round.teams.length + ' ties';
        head.appendChild(document.createTextNode(', ' + (spread ? 'from ' : '') + shortDate(round.first.date) + ': ' + count +
          (maybe(round) ? ' (if they advance)' : '')));
        item.appendChild(body);
      }
      lines.forEach(function (line) {
        var names = el('span');
        line.teams.forEach(function (team, i) {
          var who = team.legs[0].home;
          var node = append(el('span', 'pre-team'), marker(who), document.createTextNode(' ' + who.full));
          // Each tie keeps its own element, so a link or a count finds it.
          team.legs.forEach(function (fx) { node = tag(append(el('span'), node), fx); });
          (sides[team.legs[0].uid] || []).forEach(function (fx) { node = tag(append(el('span'), node), fx); });
          append(names, node, document.createTextNode(i < line.teams.length - 1 ? ', ' : ''));
        });
        if (line.teams.length > PRESEASON_NAMES) {
          append(body, append(el('details'), el('summary', '', line.teams.length + ' clubs: ' + line.said), names));
        } else if (fold || lines.length > 1) {
          append(body, append(el('div'), names, document.createTextNode(': ' + line.said)));
        } else {
          append(body, document.createTextNode(' · '), names, document.createTextNode(': ' + line.said));
        }
      });
      (later.length > 1 && later.indexOf(round) !== -1 ? laterList : list).appendChild(item);
    });
    if (later.length > 1) {
      var words = 'If they advance, from ' + shortDate(later[0].first.date) + ': ' + later.length + ' more rounds';
      list.appendChild(append(el('li'), append(el('details'), el('summary', '', words), laterList)));
    }
    append(box, el('h3', '', 'Before the league starts'),
      el('p', '', 'No opponent, or “v TBD”: not drawn yet.'),
      list);
  };

  // Headline numbers restated for the selected club, in place of the
  // season-wide ones.
  Option.prototype.renderHeadlines = function () {
    var club = this.state.club;
    var rows = (club && this.data.clubHeadlines[club]) || this.data.headlines;
    this.headlines.textContent = '';
    var box = this.headlines;
    rows.forEach(function (row) {
      append(box, append(el('div', 'headline'), el('div', 'v', row.value), el('div', 'l', row.label)));
    });
  };

  // --------------------------------------------- moved matches (#194, #267)
  //
  // Moving a match puts it on one of its precomputed other dates and adds the
  // stored deltas to the score. Nothing is solved here: the server worked out each
  // move and which European pairs collide. Fixtures are changed in place, so every
  // view, count and export reads the new date. Moves are kept on this device.

  // uid -> [{to, delta, rules: [[rule index, delta]], clashes: [uid], venue, hard, time, broken}]:
  // the European dates first, then the contingency ones not among them.
  function movesIn(data) {
    var index = {};
    var alt = data.alternatives || {};
    function add(uid, move) {
      var list = index[uid] || (index[uid] = []);
      if (!list.some(function (m) { return m.to === move.to; })) list.push(move);
    }
    (alt.moves || []).forEach(function (row) {
      add(row[0], { to: row[1], delta: row[2], rules: row[3], clashes: row[4], venue: row[5] || '', hard: 0 });
    });
    (alt.fallbacks || []).forEach(function (row) {
      add(row[0], { to: row[1], delta: row[2], rules: row[3], clashes: row[4], venue: row[5], hard: row[6], time: row[7], broken: row[8] });
    });
    return index;
  }

  Option.prototype.alternatives = function () {
    return this.altIndex || (this.altIndex = movesIn(this.data));
  };

  function chosen(moves, ticked, uid) {
    return (moves[uid] || []).filter(function (m) { return m.to === ticked[uid]; })[0];
  }

  // The European moves collide in pairs; a ticked pair of them is refused.
  function collides(moves, ticked, uid, move) {
    return (move.clashes || []).some(function (other) {
      return ticked[other] !== undefined && moves[other] && ticked[other] === moves[other][0].to;
    });
  }

  Option.prototype.tickedUids = function () {
    return Object.keys(this.ticked).map(Number).sort(function (a, b) { return a - b; });
  };

  // Moves `uid` to `to` (its first other date when not given) unless it has none or collides.
  Option.prototype.tick = function (uid, to) {
    var moves = this.alternatives();
    var move = (moves[uid] || []).filter(function (m) { return !to || m.to === to; })[0];
    if (move && !collides(moves, this.ticked, uid, move)) this.ticked[uid] = move.to;
  };

  Option.prototype.ruleDeltas = function () {
    var moves = this.alternatives();
    var ticked = this.ticked;
    var sums = {};
    this.tickedUids().forEach(function (uid) {
      chosen(moves, ticked, uid).rules.forEach(function (r) { sums[r[0]] = (sums[r[0]] || 0) + r[1]; });
    });
    return sums;
  };

  function storageKey(data) {
    return ['terminliste-moves', DATA.export.season, DATA.options.indexOf(data) + 1, DATA.export.solved].join(':');
  }

  // uid -> the fixture's key on its generated date. A build may add cup or European
  // entries before the league matches, so a uid alone does not name a match for long.
  function matchKeys(data) {
    var keys = {};
    data.matches.forEach(function (m, i) { keys[DATA.shared.length + i] = m.c + '-' + m.d + '-' + m.h + '-' + m.a; });
    return keys;
  }

  // The device may refuse storage (a sandbox, a full quota); moves then last as long as the page.
  function storedMoves(data) {
    var out = {};
    try {
      var moves = movesIn(data);
      var keys = matchKeys(data);
      var uids = {};
      Object.keys(keys).forEach(function (uid) { uids[keys[uid]] = uid; });
      (JSON.parse(window.localStorage.getItem(storageKey(data))) || []).forEach(function (pair) {
        var uid = uids[pair[0]];
        if ((moves[uid] || []).some(function (m) { return m.to === pair[1]; })) out[uid] = pair[1];
      });
    } catch (e) { /* nothing stored */ }
    return out;
  }

  Option.prototype.store = function () {
    var ticked = this.ticked;
    try {
      var keys = matchKeys(this.data);
      var pairs = this.tickedUids().map(function (uid) { return [keys[uid], ticked[uid]]; });
      if (pairs.length) window.localStorage.setItem(storageKey(this.data), JSON.stringify(pairs));
      else window.localStorage.removeItem(storageKey(this.data));
    } catch (e) { /* not kept */ }
  };

  // What a fixture carries that depends on the day it is played.
  var ON_DATE = ['date', 'time', 'venue', 'venueId', 'moves', 'noFallback', 'flags', 'rules', 'delta', 'broken', 'tint'];

  // Brings the fixtures in line with the moves and drops what was worked out from the old dates.
  Option.prototype.applyMoves = function () {
    var moves = this.alternatives();
    var ticked = this.ticked;
    var changed = false;
    this.fx.forEach(function (fx) {
      if (fx.kind !== 'league') return;
      fx.dests = (moves[fx.uid] || []).map(function (move) {
        return Object.assign({ blocked: collides(moves, ticked, fx.uid, move) }, move);
      });
      var to = ticked[fx.uid];
      if (to === undefined ? !fx.movedFrom : fx.movedFrom && fx.date === to) return;
      changed = true;
      if (fx.movedFrom) {
        ON_DATE.forEach(function (name) { fx[name] = fx.original[name]; });
        fx.movedFrom = fx.original = null;
      }
      if (to === undefined) return;
      var move = chosen(moves, ticked, fx.uid);
      // Badges, net and planned fallbacks all describe the old date, so a moved match shows none.
      fx.original = {};
      ON_DATE.forEach(function (name) { fx.original[name] = fx[name]; });
      fx.movedFrom = fx.date;
      fx.moveDelta = move.delta;
      fx.date = to;
      if (move.time !== undefined) fx.time = move.time;
      if (move.venue) {
        fx.venueId = move.venue;
        fx.venue = groundLabel(fx.teams[0], fx.venueId);
      }
      fx.moves = [];
      fx.noFallback = null;
      fx.flags = [];
      fx.rules = [];
      fx.delta = 0;
      fx.broken = false;
      fx.tint = '';
    });
    if (!changed) {
      this.moveDates = null;
      return;
    }
    this.days = this.moveDates = this.moved = this.stats = null;
    this.buildLensOptions();
    this.refreshRuleLists();
  };

  // Every flag item of a rule across the option, as {fx, flag, item}.
  Option.prototype.allRuleItems = function (ruleId) {
    var out = [];
    this.fx.forEach(function (fx) {
      fx.flags.forEach(function (flag) {
        if (flag.rule.id !== ruleId) return;
        flag.items.forEach(function (item) { out.push({ fx: fx, flag: flag, item: item }); });
      });
    });
    return out;
  };

  // The fixture lists under the rules were built from the old badges: open ones are
  // rebuilt, closed ones emptied so they build again when opened. The club card redraws itself.
  Option.prototype.refreshRuleLists = function () {
    var opt = this;
    var moved = this.tickedUids().length > 0;
    var outside = function (selector) {
      return Array.prototype.filter.call(opt.panel.querySelectorAll(selector), function (node) { return !node.closest('.scope-card'); });
    };
    outside('details.fx-list').forEach(function (list) {
      var seen = {};
      opt.allRuleItems(list.dataset.rule).forEach(function (entry) { seen[entry.fx.uid] = true; });
      setText(list.querySelector('summary'), moved ? plural(Object.keys(seen).length, 'fixture', 'fixtures') + ', by team' : null);
    });
    outside('.rule-fixtures').forEach(function (mount) {
      if (!mount.firstChild) return;
      mount.textContent = '';
      var details = mount.closest('details[data-rule]');
      if (details.open) opt.fillRuleList(mount, details.dataset.rule);
    });
  };

  function isoWeek(iso) {
    var day = new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)));
    var monday = shiftIso(iso, -((day.getUTCDay() + 6) % 7));
    var year = +shiftIso(monday, 3).slice(0, 4);
    var first = Date.UTC(year, 0, 4);
    var week1 = first - ((new Date(first).getUTCDay() + 6) % 7) * 86400000;
    return { start: monday, label: 'Week ' + (Math.round((Date.parse(monday) - week1) / 604800000) + 1) + ', ' + year };
  }

  function dateRange(fixtures) {
    var dates = fixtures.map(function (fx) { return fx.date; }).sort();
    if (!dates.length) return '';
    var first = shortDate(dates[0]);
    var last = shortDate(dates[dates.length - 1]);
    return first === last ? first : first + ' – ' + last;
  }

  // The wire's rounds, weeks and days with the ticked moves applied.
  Option.prototype.calendar = function () {
    var data = this.data;
    var uids = this.tickedUids();
    if (!uids.length) return data;
    if (this.moved) return this.moved;
    var fx = this.fx;
    var at = function (uid) { return fx[uid]; };
    var has = function (ids) { return uids.some(function (uid) { return ids.indexOf(uid) !== -1; }); };
    var keep = function (ids) { return ids.filter(function (uid) { return uids.indexOf(uid) === -1; }); };

    var byCompetition = data.byCompetition.map(function (view) {
      return Object.assign({}, view, {
        rounds: view.rounds.map(function (round) {
          if (!has(round.ids)) return round;
          // The heading's dates follow the match; its leg stays.
          return Object.assign({}, round, { text: round.text.replace(/^.*?(?= · )/, dateRange(round.ids.map(at))) });
        })
      });
    });

    var weeks = data.weeks.map(function (week) {
      return Object.assign({}, week, { ids: keep(week.ids), touched: has(week.ids) });
    });
    var days = data.days.map(function (day) {
      return Object.assign({}, day, { ids: keep(day.ids), touched: has(day.ids) });
    });
    uids.forEach(function (uid) {
      var date = fx[uid].date;
      var found = isoWeek(date);
      var week = weeks.filter(function (w) { return w.start === found.start; })[0];
      if (!week) weeks.push(week = { start: found.start, label: found.label, ids: [] });
      week.ids.push(uid);
      week.touched = true;
      var day = days.filter(function (d) { return d.date === date; })[0];
      if (!day) days.push(day = { date: date, label: longDateUnpadded(date), ids: [], comps: [] });
      day.ids.push(uid);
      day.touched = true;
    });
    weeks.sort(function (a, b) { return a.start < b.start ? -1 : 1; });
    weeks.forEach(function (week) { if (week.touched) week.dates = dateRange(week.ids.map(at)); });
    var left = uids.map(function (uid) { return fx[uid].movedFrom; });
    days = days.filter(function (day) { return day.ids.length || left.indexOf(day.date) !== -1; });
    days.sort(function (a, b) { return a.date < b.date ? -1 : 1; });
    var name = function (comp) { return DATA.competitions[comp].name; };
    days.forEach(function (day) {
      if (!day.touched) return;
      day.comps = day.ids.map(function (uid) { return fx[uid].comp; })
        .filter(function (comp, i, all) { return all.indexOf(comp) === i; })
        .sort(function (a, b) { return name(a) < name(b) ? -1 : 1; });
    });
    this.moved = Object.assign({}, data, { byCompetition: byCompetition, weeks: weeks, days: days });
    return this.moved;
  };

  // The 0-100 score at `raw` soft points with `hard` broken hard rules, on the same curve the server uses.
  function pointsAt(score, raw, hard) {
    if (hard > 0) return DATA.curve.ceiling * Math.exp(-DATA.curve.decay * hard);
    var x = raw / score.n / DATA.curve.scale;
    var sigmoid = x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x));
    return DATA.curve.ceiling + (100 - DATA.curve.ceiling) * Math.max(sigmoid, DATA.curve.floor);
  }

  // An option's score with `ticked` moves: the deltas added up, or null with none.
  function movedScore(data, ticked) {
    var uids = Object.keys(ticked);
    if (!uids.length || !data.alternatives) return null;
    var moves = movesIn(data);
    var score = data.alternatives.score;
    var delta = 0;
    var hard = score.hard;
    var broken = [];
    uids.forEach(function (uid) {
      var move = chosen(moves, ticked, uid);
      delta += move.delta;
      hard += move.hard;
      if (move.broken && broken.indexOf(move.broken) === -1) broken.push(move.broken);
    });
    return { points: pointsAt(score, score.raw + delta, hard), delta: delta, count: uids.length, broken: broken.join(', ') };
  }

  function setText(node, text) {
    if (node.originalText === undefined) node.originalText = node.textContent;
    node.textContent = text === null ? node.originalText : text;
  }

  function plainSigned(value) {
    var text = value.toFixed(1);
    return text.charAt(0) === '-' ? text : '+' + text;
  }

  function ruleChange(delta) {
    return (Math.round(delta * 10) ? signed(delta) : '±0') + ' rule points';
  }

  // The option's score wherever it is shown; null puts the generated one back. With two or
  // more moves the figure is a sum of single moves, so it is marked approximate (#267).
  function paintScore(data, moved) {
    var index = DATA.options.indexOf(data);
    var tab = document.querySelectorAll('.tab')[index];
    var panel = panels[index];
    // An option not opened yet has only its card.
    var holders = [tab.querySelector('.card-score'), panel.querySelector('.scoreline'), panel.querySelector('.bar-summary')];
    var numbers = [tab.querySelector('.score'), panel.querySelector('.total'), panel.querySelector('.bar-score')];
    var text = moved ? (moved.count > 1 ? '≈' : '') + moved.points.toFixed(1) : null;
    // To the same decimal as the adjusted figure, so the two compare.
    // Most single moves shift the 0-100 score by under 0.1, so the rule points are said too.
    var before = moved ? 'before moves: ' + data.alternatives.score.points.toFixed(1) + ' · ' + ruleChange(moved.delta) : '';
    numbers.forEach(function (node, i) {
      if (!node) return;
      // The number is the one bare text node among the labels around it.
      var number = Array.prototype.filter.call(node.childNodes, function (child) { return child.nodeType === 3 && /\d/.test(child.textContent); })[0];
      setText(number, text);
      var note = holders[i].querySelector('.before-moves');
      note.hidden = !moved;
      note.textContent = moved ? (moved.count > 1 ? 'approximate · ' : '') + before : '';
    });
    var tag = tab.querySelector('.tab-tag');
    if (tag && !tag.classList.contains('tab-comparison')) tag.hidden = !!moved;
  }

  Option.prototype.showPoints = function (moved) {
    paintScore(this.data, moved);
    var gauge = this.panel.querySelector('.gauge');
    if (!this.data.alternatives) return;
    var shown = moved ? moved.points : this.data.alternatives.score.points;
    var band = shown >= DATA.curve.strong ? 'strong' : shown >= DATA.curve.fair ? 'fair' : 'weak';
    gauge.className = 'gauge gauge-' + band;
    gauge.querySelector('.gauge-fill').style.width = shown.toFixed(1) + '%';
    gauge.querySelector('.gauge-label').textContent = band;
  };

  // Rule shares, bars and raw figures in the season-wide scorecard.
  Option.prototype.showRuleFigures = function (totals) {
    var gross = 0;
    var helped = 0;
    var hurt = 0;
    Object.keys(totals).forEach(function (index) {
      gross += Math.abs(totals[index]);
      if (totals[index] > 0) helped += totals[index];
      else hurt += totals[index];
    });
    var byId = {};
    Object.keys(totals).forEach(function (index) { byId[DATA.rules[index].id] = totals[index]; });
    var moved = this.tickedUids().length > 0;
    this.panel.querySelectorAll('.season-part [data-score]').forEach(function (node) {
      var total = byId[node.getAttribute('data-score')];
      if (total === undefined) return;
      if (!node.original) node.original = node.cloneNode(true);
      var source = moved ? contributionNode(total, gross ? 100 * Math.abs(total) / gross : 0, 0) : node.original.cloneNode(true);
      node.className = source.className;
      node.textContent = '';
      while (source.firstChild) node.appendChild(source.firstChild);
    });
    this.panel.querySelectorAll('.season-part [data-raw]').forEach(function (node) {
      var total = byId[node.getAttribute('data-raw')];
      if (total !== undefined) setText(node, moved ? plainSigned(total) : null);
    });
    var sum = this.panel.querySelector('[data-soft-sum]');
    if (!sum) return;
    var figures = sum.querySelectorAll('b');
    [helped, hurt, helped + hurt].forEach(function (value, i) {
      setText(figures[i], moved ? plainSigned(value).replace('-', '−') : null);
    });
    setText(this.panel.querySelector('[data-gross]'), moved ? gross.toFixed(1) : null);
    var share = gross ? 100 * helped / (helped - hurt) : 0;
    var gain = this.panel.querySelector('.split-gain');
    var cost = this.panel.querySelector('.split-cost');
    if (!gain.original) gain.original = [gain.style.width, cost.style.width];
    gain.style.width = moved ? share.toFixed(1) + '%' : gain.original[0];
    cost.style.width = moved ? (100 - share).toFixed(1) + '%' : gain.original[1];
  };

  Option.prototype.renderMoves = function () {
    var ticked = this.ticked;
    var moves = this.alternatives();
    var uids = this.tickedUids();
    var moved = movedScore(this.data, ticked);
    this.showPoints(moved);
    var score = this.data.alternatives && this.data.alternatives.score;
    var bars = this.panel.querySelectorAll('.moved-bar');
    var said = !moved ? '' : 'Includes ' + plural(uids.length, 'moved match', 'moved matches') + '; ' +
      score.points.toFixed(1) + ' as generated, ' + ruleChange(moved.delta) + '.' + (moved.count > 1 ? ' Together they may break rules that neither breaks alone.' : '') +
      (moved.broken ? ' Breaks a hard rule: ' + moved.broken + '.' : '');
    bars.forEach(function (bar) {
      bar.hidden = !moved;
      var note = bar.querySelector('.moved-note');
      // Written only on a change, so a redraw for a filter is not announced again.
      if (note.textContent !== said) note.textContent = said;
    });
    this.renderMoveTable(uids, moved);

    var self = this;
    // The contingency table's buttons, matched to fixtures by their key.
    this.panel.querySelectorAll('.contingency-table .move-btn').forEach(function (button) {
      var fx = self.fx.filter(function (f) { return f.key === button.getAttribute('data-key'); })[0];
      var to = button.getAttribute('data-to');
      var dest = fx && (fx.dests || []).filter(function (d) { return d.to === to; })[0];
      button.hidden = !dest;
      if (!dest) return;
      var there = ticked[fx.uid] === to;
      button.textContent = there ? 'Move back' : 'Move to ' + shortDate(to);
      button.disabled = !there && dest.blocked;
      button.setAttribute('data-uid-move', fx.uid);
      button.setAttribute('data-back', there ? '1' : '');
      button.setAttribute('aria-label', button.textContent + ': ' + fx.home.full + ' v ' + fx.away.full);
    });

    var section = this.panel.querySelector('.moves');
    if (!section) return;
    section.querySelector('.moves-js').hidden = false;
    section.querySelectorAll('.move-row').forEach(function (row) {
      var uid = +row.getAttribute('data-move');
      var box = row.querySelector('.move-box');
      if (!box) return;
      var move = moves[uid][0];
      var on = ticked[uid] === move.to;
      var blocked = !on && collides(moves, ticked, uid, move);
      box.hidden = false;
      box.checked = on;
      box.disabled = blocked;
      row.classList.toggle('clashing', blocked || (on && move.clashes.length > 0));
    });
  };

  // The status line and the rule-by-rule table under the European moves.
  Option.prototype.renderMoveTable = function (uids, moved) {
    var section = this.panel.querySelector('.moves');
    var score = this.data.alternatives && this.data.alternatives.score;
    if (!score) return;
    var changes = this.ruleDeltas();
    var totals = {};
    score.soft.forEach(function (r) { totals[r[0]] = r[1] + (changes[r[0]] || 0); });
    this.showRuleFigures(totals);
    if (!section) return;

    var status = section.querySelector('.moves-status');
    var text = '';
    if (moved) {
      text = plural(uids.length, 'match', 'matches') + ' moved: score ' + moved.points.toFixed(1) + ' out of 100 (' +
        score.points.toFixed(1) + ' as generated), soft points ' + plainSigned(moved.delta).replace('-', '−') + '.';
      this.wasMoved = true;
    } else if (this.wasMoved) {
      text = 'No match moved: score ' + score.points.toFixed(1) + ' out of 100, as generated.';
    }
    if (status.textContent !== text) status.textContent = text;

    var table = section.querySelector('.moves-rules-table');
    var body = table.tBodies[0];
    body.textContent = '';
    score.soft.forEach(function (r) {
      if (!changes[r[0]]) return;
      append(body, append(
        el('tr'),
        el('td', '', ruleName(DATA.rules[r[0]])),
        labelled(el('td', 'num', plainSigned(r[1]).replace('-', '−')), 'As generated'),
        labelled(el('td', 'num', plainSigned(totals[r[0]]).replace('-', '−')), 'With moves')
      ));
    });
    table.hidden = !body.firstChild;
    section.querySelector('.moves-caveat').hidden = !uids.length;
  };

  // Moving a match keeps its button's place on screen: the control the reader used is redrawn.
  function moveMatch(opt, uid, to) {
    if (to) opt.tick(uid, to);
    else delete opt.ticked[uid];
    opt.store();
    opt.render();
  }

  document.addEventListener('click', function (e) {
    if (!e.target.closest) return;
    var reset = e.target.closest('.moves-reset');
    if (reset) {
      var mine = optionOf(reset);
      mine.ticked = {};
      mine.store();
      mine.render();
      mine.monthSelect.focus({ preventScroll: true });
      return;
    }
    var button = e.target.closest('.move-btn[data-uid-move]');
    if (!button) return;
    var opt = optionOf(button);
    var uid = +button.getAttribute('data-uid-move');
    var back = button.getAttribute('data-back') === '1' || !button.getAttribute('data-to');
    var at = button.getBoundingClientRect().top;
    var table = button.closest('.contingency-table');
    moveMatch(opt, uid, back ? '' : button.getAttribute('data-to'));
    // A button in the schedule was redrawn elsewhere: go to the match, where "Move back" now is.
    if (table) window.scrollBy(0, button.getBoundingClientRect().top - at);
    else if (!document.body.contains(button)) opt.reveal(uid);
  });

  document.addEventListener('change', function (e) {
    var box = e.target;
    if (!box.classList || !box.classList.contains('move-box')) return;
    var opt = optionOf(box);
    moveMatch(opt, +box.value, box.checked ? opt.alternatives()[+box.value][0].to : '');
  });

  // ------------------------------------------------------- club scorecard
  //
  // With a club selected, the upsides, problems and breakdown are rebuilt from
  // the club's share of each rule: the points of the badges on its fixtures
  // (items naming one of its teams or the club itself) plus the season-level
  // events attributed to it (`clubUnpinned`, which no fixture carries). Rules
  // scored per competition (preferred weekday) belong to no club and show none.
  // The score, hard-rule list and fairness stay season-wide.

  function groupNamesOf(club) {
    var names = {};
    names[DATA.clubNames[club]] = true;
    teamsOf(club).forEach(function (teamId) { names[DATA.teams[teamId].label] = true; });
    return names;
  }

  // The club's flag items by rule id: {fx, flag, item}.
  Option.prototype.clubItems = function (club) {
    var cache = this.clubCache || (this.clubCache = {});
    if (cache[club]) return cache[club];
    var names = groupNamesOf(club);
    var byRule = {};
    this.fx.forEach(function (fx) {
      if (fx.clubs.indexOf(club) === -1) return;
      // The club's figures stay as generated, so a moved match still counts (#194).
      (fx.original ? fx.original.flags : fx.flags).forEach(function (flag) {
        if (flag.rule.inv) return;
        flag.items.forEach(function (item) {
          if (!names[item.group]) return;
          (byRule[flag.rule.id] || (byRule[flag.rule.id] = [])).push({ fx: fx, flag: flag, item: item });
        });
      });
    });
    cache[club] = byRule;
    return byRule;
  };

  // The club's figure for every rule, in breakdown order. `fixtures` counts the
  // fixtures carrying its items, `loose` the events attributed to it that no
  // fixture carries, and `count` the events (an event shared by n fixtures counts once).
  Option.prototype.clubScores = function (club) {
    var items = this.clubItems(club);
    var loose = {};
    (this.data.clubUnpinned[club] || []).forEach(function (row) { loose[row[0]] = row; });
    var ranks = this.data.clubRanks[club] || [];
    var rows = this.data.order.map(function (index) {
      var rule = DATA.rules[index];
      var total = 0;
      var count = 0;
      var fixtures = {};
      (items[rule.id] || []).forEach(function (entry) {
        total += entry.item.delta;
        count += 1 / entry.item.n;
        fixtures[entry.fx.uid] = true;
      });
      var extra = loose[index];
      if (extra) {
        total += extra[1];
        count += extra[2];
      }
      total = Math.round(total * 100) / 100;
      return {
        rule: rule,
        ranks: ranks.filter(function (row) { return row.id === rule.id; }),
        total: total,
        share: null,
        count: Math.round(count),
        fixtures: Object.keys(fixtures).length,
        loose: extra ? extra[2] : 0
      };
    });
    // A club's share is of its own movement: the sum of its soft totals' magnitudes.
    var gross = rows.reduce(function (sum, row) { return row.rule.hard ? sum : sum + Math.abs(row.total); }, 0);
    rows.forEach(function (row) {
      if (!row.rule.hard) row.share = gross ? 100 * Math.abs(row.total) / gross : 0;
    });
    return rows;
  };

  function ordinal(n) {
    if (n % 100 >= 11 && n % 100 <= 13) return n + 'th';
    return n + (['th', 'st', 'nd', 'rd'][n % 10] || 'th');
  }

  // "Men 3rd of 16 teams (5 events); Women 1st of 12 teams (9 events)".
  function rankText(ranks) {
    var parts = [];
    ranks.forEach(function (row) {
      var unit = row.by === 'club' ? 'dual clubs' : 'teams';
      row.found.forEach(function (f) {
        parts.push(f[0] + ' ' + ordinal(f[2]) + ' of ' + row.of + ' ' + unit + ' (' + plural(f[1], 'event', 'events') + ')');
      });
    });
    return parts.join('; ');
  }

  function ruleActions(score) {
    var box = el('div', 'rule-actions');
    if (!score.fixtures) {
      box.appendChild(el('span', 'desc', 'Not tied to one fixture, so nothing to show in the calendar.'));
      return box;
    }
    var button = el('button', 'lens-link', 'Show in calendar');
    button.type = 'button';
    button.setAttribute('data-rule', score.rule.id);
    return append(box, button);
  }

  // The rule's name with its description on hover. The description is also printed beside the name,
  // so the tooltip is hidden from speech; inside a <summary> the icon is a picture, not a button.
  function ruleNameRow(rule, inSummary) {
    var row = el('span', 'name-row');
    row.appendChild(el('span', 'name', ruleName(rule)));
    var wrap = el('span', 'info-wrap');
    var icon = el(inSummary ? 'span' : 'button', 'info-icon', 'i');
    var tooltip = el('span', 'tooltip', rule.desc);
    tooltip.setAttribute('aria-hidden', 'true');
    if (inSummary) {
      icon.setAttribute('aria-hidden', 'true');
    } else {
      icon.type = 'button';
      icon.setAttribute('aria-label', ruleName(rule) + ' description');
    }
    return append(row, append(wrap, icon, tooltip));
  }

  // A fixtures list mounted under a rule, filled by `toggle` when opened.
  function ruleFixturesList(score) {
    var list = el('details', 'fx-list');
    list.setAttribute('data-rule', score.rule.id);
    list.appendChild(el('summary', '', plural(score.fixtures, 'fixture', 'fixtures') + ', by team'));
    list.appendChild(el('div', 'rule-fixtures'));
    return list;
  }

  // A rule's share of the season's movement as a bar with its signed share as
  // text, drawn the same way the server draws it; hard rules are counted instead.
  function contributionNode(total, share, count) {
    if (share === null) return el('span', 'delta', plural(count, 'violation', 'violations'));
    var polarity = total > 0 ? 'gain' : total < 0 ? 'cost' : 'neutral';
    var track = el('span', 'share-track');
    track.setAttribute('aria-hidden', 'true');
    var fill = el('span', 'share-fill');
    fill.style.width = (Math.round(share * 10) / 10) + '%';
    append(track, fill);
    var sign = total > 0 ? '+' : total < 0 ? '\u2212' : '';
    var text = Math.round(share) === 0 && total !== 0 ? sign + '<1%' : (Math.round(share) === 0 ? '' : sign) + Math.round(share) + '%';
    return append(el('span', 'contrib ' + polarity), track, el('span', 'share-text', text));
  }

  function scopeItem(score, kind) {
    var item = el('details', 'item ' + kind);
    if (score.fixtures) item.setAttribute('data-rule', score.rule.id);
    var summary = el('summary', 'top');
    var names = append(el('span', 'name-block'), ruleNameRow(score.rule, true), el('span', 'rule-desc', score.rule.desc));
    append(summary, names, contributionNode(score.total, score.share, score.count));
    var body = append(el('div', 'item-body'));
    if (score.share !== null) body.appendChild(el('div', 'desc', 'Raw score change ' + signed(score.total) + '.'));
    body.appendChild(ruleActions(score));
    if (score.fixtures) body.appendChild(el('div', 'rule-fixtures'));
    if (score.loose) body.appendChild(el('div', 'desc', 'Includes ' + plural(score.loose, 'event', 'events') + ' not tied to one fixture.'));
    if (score.ranks.length) body.appendChild(el('div', 'desc', 'Rank by events, 1st = most: ' + rankText(score.ranks) + '.'));
    return append(item, summary, body);
  }

  function scopeColumn(title, scores, kind, empty) {
    var col = append(el('div', 'col'), el('h3', '', title));
    if (!scores.length) col.appendChild(el('div', 'desc', empty));
    scores.forEach(function (score) { col.appendChild(scopeItem(score, kind)); });
    return col;
  }

  function contributionCell(score) {
    var cell = el('td', 'num');
    cell.setAttribute('data-label', 'Contribution');
    if (score.share === null) {
      cell.textContent = score.total ? signed(score.total) : '—';
      return cell;
    }
    append(cell, contributionNode(score.total, score.share, score.count), el('div', 'raw', signed(score.total)));
    return cell;
  }

  // The cell's column name, which a phone shows beside its value.
  function labelled(cell, name) {
    cell.setAttribute('data-label', name);
    return cell;
  }

  Option.prototype.scopeBreakdown = function (scores, club) {
    var details = el('details', 'scope-breakdown');
    details.appendChild(el('summary', '', 'Full score breakdown — ' + DATA.clubNames[club] + '’s share'));
    var head = el('tr');
    ['Rule', 'Type', 'Contribution', 'Events', 'Rank', 'Fixtures'].forEach(function (name, i) {
      var cls = i === 2 || i === 3 ? 'num' : i === 1 ? 'col-type' : i >= 4 ? 'col-extra' : '';
      head.appendChild(el('th', cls, name));
    });
    var satisfied = scores.filter(function (score) { return score.rule.hard && !score.count; });
    if (satisfied.length) {
      var collapsed = el('details', 'hard-ok');
      collapsed.appendChild(el('summary', '', satisfied.length + ' hard rule' + (satisfied.length === 1 ? '' : 's') + ' satisfied ✓'));
      collapsed.appendChild(el('p', 'desc', satisfied.map(function (score) { return ruleName(score.rule); }).join(', ')));
      details.appendChild(collapsed);
    }
    var body = el('tbody');
    scores.forEach(function (score) {
      var rule = score.rule;
      if (rule.hard && !score.count) return;
      var row = el('tr');
      if (rule.hard && score.count) row.className = 'violated';
      var last = el('td', 'col-extra');
      last.setAttribute('data-label', 'Fixtures');
      if (rule.inv) last.appendChild(el('span', 'desc', 'Scored per competition, not per team.'));
      else if (score.fixtures) append(last, ruleActions(score), ruleFixturesList(score));
      else last.appendChild(document.createTextNode('—'));
      append(
        row,
        append(el('td'), ruleNameRow(rule), el('div', 'rule-desc phone-desc', rule.desc)),
        labelled(append(el('td', 'col-type'), el('span', 'kind ' + (rule.hard ? 'hard' : 'soft'), rule.hard ? 'hard' : 'soft')), 'Type'),
        contributionCell(score),
        labelled(el('td', 'num', String(score.count)), 'Events'),
        labelled(el('td', 'col-extra', score.ranks.length ? rankText(score.ranks) : '—'), 'Rank'),
        last
      );
      body.appendChild(row);
    });
    var table = append(el('table', 'breakdown'), append(el('thead'), head), body);
    details.appendChild(append(el('div', 'cal-wrap'), table));
    return details;
  };

  // Draws the club's scorecard, or hides it again for the season-wide one. What
  // the filters leave is counted in the banner while a club is picked, and under
  // the bar when a rule filter alone is on.
  Option.prototype.renderGender = function () {
    var club = this.state.club;
    var gender = this.state.gender;
    this.panel.querySelectorAll('.gender-btn').forEach(function (button) {
      var side = button.dataset.gender;
      button.setAttribute('aria-pressed', String(side === gender));
      button.disabled = !!side && !!club && !genderTeam(club, side);
    });
  };

  Option.prototype.renderScope = function () {
    var club = this.state.club;
    var gender = this.state.gender;
    var ctx = this.context();
    this.panel.querySelectorAll('.season-part').forEach(function (node) { node.hidden = !!club; });
    this.scopeBanner.hidden = !club;
    this.scopeCard.textContent = '';
    if (club) {
      var matches = (this.data.clubHeadlines[club] || [])[0];
      this.scopeText.textContent = '';
      append(
        this.scopeText,
        el('b', '', DATA.clubNames[club] + ' — ' + (matches ? plural(+matches.value, 'match', 'matches') : 'no matches')),
        document.createTextNode('. Upsides, problems and the breakdown below count only this club’s share of each rule, as a share of this club’s own movement. ' +
          'Preferred weekday is scored per competition and left out. The score, the hard-rule list and fairness stay season-wide.')
      );
      if (gender) {
        this.scopeText.appendChild(document.createTextNode(' With the ' + gender + '’s team picked, the fixtures and timeline narrow to that team; the scorecard figures stay the club’s.'));
      }
      var scores = this.clubScores(club);
      var limit = this.data.limit;
      var ups = scores.filter(function (s) { return s.total > 0; })
        .sort(function (a, b) { return b.total - a.total; }).slice(0, limit);
      var downs = scores.filter(function (s) { return s.total < 0; })
        .sort(function (a, b) { return (a.rule.hard ? 0 : 1) - (b.rule.hard ? 0 : 1) || a.total - b.total; })
        .slice(0, limit);
      var cols = el('div', 'cols');
      cols.appendChild(scopeColumn(this.data.full ? 'Every upside' : 'Biggest upsides', ups, 'up', 'Nothing scored positively for this club.'));
      cols.appendChild(scopeColumn(
        this.data.full ? 'Every problem (including the hard rules above)' : 'Biggest problems',
        downs, 'down', 'Nothing scored negatively for this club.'
      ));
      append(this.scopeCard, cols, this.scopeBreakdown(scores, club));
    }
    var filtering = ctx.filtering;
    var shown = this.fx.filter(ctx.show).length;
    var count = filtering ? shown + ' of ' + this.fx.length + ' fixtures shown' : '';
    this.scopeCount.textContent = club ? count : '';
    this.scopeCount.hidden = !club || !filtering;
    this.lensCount.textContent = count;
    this.lensCount.hidden = !filtering;
  };

  // ------------------------------------------------------------- rule lens
  //
  // The lens picks one rule. Its fixtures are the ones badged with it, so for
  // an inverse rule (preferred_weekday, `inv` in the rule table) that is the
  // off-day fixtures the badges show, not the on-day ones that earned the
  // rule's total; every count and caption below says so.

  // Per rule with fixtures in this option: {rule, fixtures, onDay, total}.
  Option.prototype.ruleStats = function () {
    if (this.stats) return this.stats;
    var stats = {};
    function entry(rule) {
      return stats[rule.id] || (stats[rule.id] = { rule: rule, fixtures: 0, onDay: 0, total: 0 });
    }
    this.fx.forEach(function (f) { f.flags.forEach(function (flag) { entry(flag.rule).fixtures++; }); });
    this.data.matches.forEach(function (m) {
      (m.q || []).forEach(function (quiet) { entry(DATA.rules[quiet[0]]).onDay++; });
    });
    var moved = this.ruleDeltas();
    this.data.totals.forEach(function (t) { entry(DATA.rules[t[0]]).total = t[1] + (moved[t[0]] || 0); });
    this.stats = stats;
    return stats;
  };

  function statsWording(s) {
    if (s.rule.inv) {
      // preferred_weekday: the badge is the exception, the total is earned by the rest.
      return plural(s.fixtures, 'fixture', 'fixtures') + ' off the preferred day (rule total ' +
        points(s.total) + ' from ' + plural(s.onDay, 'on-day fixture', 'on-day fixtures') + ')';
    }
    return plural(s.fixtures, 'fixture', 'fixtures') + (s.rule.hard ? ' breaking it' : ', ' + points(s.total) + ' pts');
  }

  Option.prototype.buildLensOptions = function () {
    var stats = this.ruleStats();
    var list = Object.keys(stats).map(function (id) { return stats[id]; }).filter(function (s) { return s.fixtures; });
    list.sort(function (a, b) {
      return (b.rule.hard ? 1 : 0) - (a.rule.hard ? 1 : 0) || Math.abs(b.total) - Math.abs(a.total) ||
        (ruleName(a.rule) < ruleName(b.rule) ? -1 : 1);
    });
    var select = this.lensSelect;
    while (select.options.length > 1) select.remove(1);
    list.forEach(function (s) {
      var text = ruleName(s.rule) + ' (';
      if (s.rule.inv) text += s.fixtures + ' off-day';
      else text += (s.rule.hard ? 'broken' : points(s.total)) + ', ' + s.fixtures;
      var option = el('option', '', text + ')');
      option.value = s.rule.id;
      select.appendChild(option);
    });
  };

  Option.prototype.setLens = function (rule, only) {
    var state = this.state;
    var redraw = state.only;
    state.rule = rule || '';
    state.only = state.rule ? (only === undefined ? state.only : only) : false;
    // Hiding changes the layout, so a view is redrawn; dimming only re-marks
    // it, which keeps a focused badge in place.
    if (redraw || state.only) {
      this.render();
    } else {
      this.markLens(this.activeBody());
      this.renderLensUi();
      syncHash();
    }
  };

  // Brings the lens rule's first match shown into view, or the calendar's top without one.
  Option.prototype.showRuleMatches = function () {
    var ctx = this.context();
    var hits = this.fx.filter(function (f) { return ctx.show(f) && ctx.matches(f); }).sort(byDateThenUid);
    if (hits.length) this.reveal(hits[0].uid);
    else this.showCalendar();
  };

  Option.prototype.activeBody = function () {
    return this.panel.querySelector('.view-pane:not([hidden]) .pane-body');
  };

  Option.prototype.movesByDate = function () {
    if (!this.moveDates) {
      var byDate = this.moveDates = {};
      this.fx.forEach(function (fx) {
        ghostsOf(fx).forEach(function (move) { (byDate[move.to] = byDate[move.to] || []).push(move); });
      });
    }
    return this.moveDates;
  };

  Option.prototype.dayIndex = function () {
    if (!this.days) {
      this.days = {};
      var days = this.days;
      this.calendar().days.forEach(function (day) { days[day.date] = day; });
    }
    return this.days;
  };

  // Marks what the lens shows among the fixtures drawn under `root`.
  Option.prototype.markLens = function (root) {
    var rule = this.state.rule;
    if (!root) return;
    root.querySelectorAll('[data-uid], [data-ghost-of]').forEach(function (node) {
      var hit = (' ' + node.getAttribute('data-rules') + ' ').indexOf(' ' + rule + ' ') !== -1;
      node.classList.toggle('lens-hit', !!rule && hit);
      node.classList.toggle('lens-dim', !!rule && !hit);
    });
    root.querySelectorAll('.flag[data-rule]').forEach(function (badge) {
      badge.classList.toggle('lens-rule', !!rule && badge.getAttribute('data-rule') === rule);
    });
    var ctx = this.context();
    var days = this.dayIndex();
    var name = rule ? ruleName(DATA.rules.filter(function (r) { return r.id === rule; })[0]) : '';
    root.querySelectorAll('.cal-day[data-date]').forEach(function (button) {
      var day = days[button.dataset.date];
      var n = rule && day ? ctx.visible(day.ids).filter(function (uid) { return ctx.matches(ctx.fx[uid]); }).length : 0;
      button.classList.toggle('lens-hit', n > 0);
      button.classList.toggle('lens-dim', !!rule && !n);
      var chip = button.querySelector('.cal-hits');
      if (chip) chip.remove();
      if (n) {
        var count = el('span', 'cal-hits', String(n));
        count.setAttribute('aria-hidden', 'true');
        button.appendChild(count);
      }
      var found = n ? ': ' + plural(n, 'fixture', 'fixtures') + ' with ' + name : '';
      var desc = button.querySelector('.day-desc');
      if (desc) button.replaceChild(dayName(button.dataset.label, button.dataset.net, found), desc);
      else button.setAttribute('aria-label', button.dataset.label + found);
    });
  };

  // Active filters as removable chips, so a closed panel never hides the state of the schedule (#283).
  Option.prototype.renderChips = function (stats) {
    var state = this.state;
    var panel = this.panel;
    function chip(selector, text) {
      var node = panel.querySelector(selector);
      node.hidden = !text;
      node.querySelector('.chip-text').textContent = text;
      node.setAttribute('aria-label', 'Remove filter: ' + text);
    }
    chip('.club-clear', state.club ? this.clubSelect.options[this.clubSelect.selectedIndex].text : '');
    chip('.gender-clear', state.gender ? { men: 'Men', women: 'Women' }[state.gender] : '');
    chip('.lens-clear', stats ? 'Rule: ' + ruleName(stats.rule) + (state.only ? ' (others hidden)' : '') : '');
    panel.querySelectorAll('.kind-clear').forEach(function (node) {
      node.hidden = state.kinds.indexOf(node.dataset.kind) !== -1;
    });
    var count = this.shownChips().length;
    panel.querySelector('.filters-toggle').textContent = count ? 'Filters \u00b7 ' + count : 'Filters';
    panel.querySelector('.bar-chips').hidden = !count;
  };

  Option.prototype.renderLensUi = function () {
    var state = this.state;
    var stats = state.rule && this.ruleStats()[state.rule];
    this.renderChips(stats);
    this.lensSelect.value = state.rule;
    this.lensOnly.checked = state.only;
    this.lensOnly.parentNode.hidden = !state.rule;
    this.panel.setAttribute('data-lens-rule', state.rule);
    this.panel.setAttribute('data-lens-only', String(state.only));
    this.lensCaption.hidden = !stats;
    if (!stats) return;
    var text = this.panel.querySelector('.lens-text');
    text.textContent = '';
    var rule = stats.rule;
    append(text, el('b', '', ruleName(rule) + ': '), document.createTextNode(statsWording(stats) + '. ' + rule.desc));
    if (state.club) {
      var club = state.club;
      var inClub = this.fx.filter(function (f) { return f.clubs.indexOf(club) !== -1 && f.rules.indexOf(rule.id) !== -1; }).length;
      var name = this.clubSelect.options[this.clubSelect.selectedIndex].text;
      append(text, document.createTextNode(' ' + name + ': ' + plural(inClub, 'such fixture', 'such fixtures') + '.'));
    }
    var link = el('a', 'rule-link value-link', 'Rule and value');
    link.href = '#rule-' + rule.id;
    append(text, document.createTextNode(' Badge: “' + rule.label + '”.'), link);
  };

  // Brings fixture `uid` into view in the current view and flashes it. A filter
  // that would hide it is lifted first; the month calendar opens its day.
  Option.prototype.reveal = function (uid) {
    var fx = this.fx[uid];
    var state = this.state;
    var redraw = false;
    // A team filter can hide a target in a club's list, so it is lifted.
    if (state.gender && !ofTeams(fx, state.club, state.gender)) {
      state.gender = '';
      redraw = true;
    }
    if (state.only && fx.rules.indexOf(state.rule) === -1) {
      state.only = false;
      redraw = true;
    }
    // So is a competition the reader has switched off, and a list filter that hides it.
    if (state.kinds.indexOf(fx.kind) === -1) {
      state.kinds = ALL_KINDS.filter(function (kind) { return kind === fx.kind || state.kinds.indexOf(kind) !== -1; });
      redraw = true;
    }
    if (state.query && searchText(fx).indexOf(state.query.trim().toLowerCase()) === -1) {
      state.query = '';
      redraw = true;
    }
    if (state.month && fx.date.slice(0, 7) !== state.month) {
      state.month = '';
      redraw = true;
    }
    if (state.view === 'month-calendar' && state.date !== fx.date) {
      state.date = fx.date;
      redraw = true;
    }
    if (redraw) this.render();
    var node = this.activeBody().querySelector('[data-uid="' + uid + '"]') ||
      this.panel.querySelector('.preseason [data-uid="' + uid + '"]');
    if (!node) return;
    openAround(node);
    flashNode(node);
    this.flashMoves(uid);
    // Focus lands on the card's own control, so its group's tab stop moves with it (#41).
    var control = node.querySelector('[data-rove]');
    if (!control) node.tabIndex = -1;
    (control || node).focus({ preventScroll: true });
    node.scrollIntoView({ block: 'center', behavior: restoring ? 'auto' : scrollBehavior() });
  };

  function flashNode(node) {
    node.classList.remove('flash');
    void node.offsetWidth;
    node.classList.add('flash');
    setTimeout(function () { node.classList.remove('flash'); }, 2400);
  }

  // Flashes what a fixture's possible moves touch where drawn: its ghosts and, in the month
  // calendar, the days it would leave and join.
  Option.prototype.flashMoves = function (uid) {
    var body = this.activeBody();
    var fx = this.fx[uid];
    if (!body || !fx || !fx.moves.length) return;
    body.querySelectorAll('[data-ghost-of="' + uid + '"]').forEach(flashNode);
    fx.moves.map(function (move) { return move.to; }).concat(fx.date).forEach(function (iso) {
      var cell = body.querySelector('.cal-day[data-date="' + iso + '"]');
      if (cell) flashNode(cell);
    });
  };

  // A click on a move badge: the match and everywhere it may go light up together.
  Option.prototype.flashMatch = function (uid) {
    var body = this.activeBody();
    if (!body) return;
    var node = body.querySelector('[data-uid="' + uid + '"]');
    if (node) flashNode(node);
    this.flashMoves(uid);
  };

  // Scrolls so the drawn view starts just under the sticky bar (the root's
  // scroll-padding keeps it clear).
  Option.prototype.showCalendar = function () {
    this.panel.querySelector('.view-pane:not([hidden])').scrollIntoView({ block: 'start', behavior: scrollBehavior() });
  };

  Option.prototype.showScore = function () {
    var top = document.querySelector('.overview').getBoundingClientRect().top + window.pageYOffset - 8;
    window.scrollTo({ top: Math.max(0, top), behavior: scrollBehavior() });
  };

  Option.prototype.render = function () {
    if (!this.fx) {
      this.fx = hydrate(this.data);
      this.buildLensOptions();
    }
    var state = this.state;
    this.applyMoves();
    // A lens carried over from another option may name a rule this one never scores.
    if (state.rule && !(this.ruleStats()[state.rule] || {}).fixtures) {
      state.rule = '';
      state.only = false;
    }
    var ctx = this.context();
    hideFlagTip();
    this.panel.setAttribute('data-current-view', state.view);
    this.viewSelect.value = state.view;
    this.panel.querySelectorAll('.view-pane').forEach(function (pane) {
      var active = pane.dataset.view === state.view;
      pane.hidden = !active;
      var body = pane.querySelector('.pane-body');
      body.textContent = '';
      if (active) {
        var drawn = VIEWS[state.view](ctx);
        body.appendChild(drawn.childNodes.length ? drawn : noMatches());
      }
    });
    this.placeLegend();
    this.renderMonth();
    this.renderPreseason();
    this.panel.querySelector('.points-box').checked = document.body.classList.contains('show-points');
    this.renderHeadlines();
    this.renderKinds();
    this.renderHints();
    this.renderGender();
    this.renderScope();
    this.renderLensUi();
    this.markLens(this.activeBody());
    this.renderExport();
    this.renderMoves();
    refreshRove(this.panel);
    syncHash();
  };

  // The one legend goes beside the month view's first key, a stand-in button beside any
  // other; the other views have it at their top (#283).
  Option.prototype.placeLegend = function () {
    var legend = this.legend;
    var pane = this.panel.querySelector('.view-pane:not([hidden])');
    var slots = pane.querySelectorAll('.pane-body .legend-slot');
    (slots[0] || pane.querySelector('.legend-slot')).appendChild(legend);
    Array.prototype.slice.call(slots, 1).forEach(function (slot) {
      var button = legend.querySelector('.legend-toggle').cloneNode(true);
      button.className = 'bar-btn legend-stand-in';
      button.setAttribute('aria-expanded', 'false');
      slot.appendChild(append(el('div', 'pop-wrap legend-wrap'), button));
    });
  };

  // Frees the panel's view while another option is shown.
  Option.prototype.release = function () {
    this.panel.querySelectorAll('.pane-body').forEach(function (body) { body.textContent = ''; });
  };

  var panels = document.querySelectorAll('.panel');
  var options = [];
  var current = 0;

  // Only the first option's panel is in the DOM at load; the others arrive as
  // inert <template> content and are instantiated when their tab is first opened.
  function option(index) {
    if (!options[index]) {
      var template = panels[index].querySelector(':scope > template');
      if (template) {
        panels[index].appendChild(template.content);
        template.remove();
      }
      options[index] = new Option(index, panels[index]);
      options[index].ticked = storedMoves(options[index].data);
    }
    return options[index];
  }

  // The visible panel's bar height, published as --bar-h for the scroll offsets in CSS.
  var bar = null;
  var barWatch = window.ResizeObserver ? new ResizeObserver(syncBar) : null;
  function syncBar() {
    if (bar) document.documentElement.style.setProperty('--bar-h', bar.offsetHeight + 'px');
  }
  function watchBar(panel) {
    if (barWatch && bar) barWatch.unobserve(bar);
    bar = panel.querySelector('.controls');
    if (barWatch && bar) barWatch.observe(bar);
    syncBar();
  }
  window.addEventListener('resize', syncBar);

  var tabs = document.querySelectorAll('.tab');

  // The jump button leads into the schedule, and once the reader is there, back up to the options (#283).
  var dockJump = document.querySelector('.dock-schedule');
  var inSchedule = false;
  function labelDock() {
    var panel = panels[current];
    inSchedule = panel.querySelector('.schedule-start').getBoundingClientRect().top < window.innerHeight / 2;
    var text = inSchedule ? '↑ Options' : (tabs.length > 1 ? panel.getAttribute('data-short') + ' schedule' : 'Schedule') + ' ↓';
    if (dockJump.textContent === text) return;
    dockJump.textContent = text;
    if (inSchedule) dockJump.setAttribute('aria-label', 'Back to options');
    else dockJump.removeAttribute('aria-label');
  }
  window.addEventListener('scroll', labelDock, { passive: true });
  window.addEventListener('resize', labelDock);

  function showOption(index) {
    tabs.forEach(function (other, i) { other.setAttribute('aria-pressed', String(i === index)); });
    var previous = option(current);
    previous.release();
    panels[current].hidden = true;
    current = index;
    panels[current].hidden = false;
    var next = option(current);
    next.adopt(previous.state);
    next.render();
    labelDock();
    watchBar(panels[current]);
    document.querySelectorAll('.slot-block').forEach(function (block) {
      block.hidden = block.dataset.slotOptions.split(' ').indexOf(String(index + 1)) < 0;
    });
  }

  tabs.forEach(function (tab, index) {
    tab.addEventListener('click', function () {
      pushNext = true;
      showOption(index);
    });
  });

  // A name in the comparison or solver tables picks that option and goes back to the cards.
  document.addEventListener('click', function (e) {
    var open = e.target.closest ? e.target.closest('.cmp-open') : null;
    if (!open) return;
    var index = +open.getAttribute('data-option');
    tabs[index].click();
    option(index).showScore();
  });

  dockJump.addEventListener('click', function () {
    var opt = option(current);
    if (inSchedule) {
      opt.showScore();
      var card = document.querySelector('.card .tab[aria-pressed="true"]');
      if (card) card.focus({ preventScroll: true });
    } else {
      opt.showSchedule();
      opt.viewSelect.focus({ preventScroll: true });
    }
  });

  // --------------------------------------------- rules and settings dialog
  //
  // Opened by the corner button, or at one rule's entry by a link naming it, over
  // whatever the reader is looking at; closing it puts them back there (#234).

  var rulesDialog = document.getElementById('rules');
  var rulesPage = document.querySelector('.rules-page');
  var rulesBody = rulesPage.querySelector('.rules-body');

  // Back to the page, where the browser's find and print reach it.
  function shelveRules() {
    rulesBody.querySelectorAll('.rule-entry-actions').forEach(function (box) { box.hidden = true; });
    rulesPage.appendChild(rulesBody);
  }

  function ruleEntryActions() {
    var opt = option(current);
    var stats = opt.ruleStats();
    rulesBody.querySelectorAll('.rule-entry[data-entry]').forEach(function (entry) {
      var id = entry.getAttribute('data-entry');
      var box = entry.querySelector('.rule-entry-actions');
      box.textContent = '';
      var count = stats[id] ? stats[id].fixtures : 0;
      box.hidden = !count;
      if (!count) return;
      var button = el('button', 'lens-link', 'Show its ' + plural(count, 'match', 'matches') + ' in the schedule');
      button.type = 'button';
      button.addEventListener('click', function () {
        rulesDialog.close();
        opt.setLens(id);
        opt.viewSelect.focus({ preventScroll: true });
        opt.showRuleMatches();
      });
      box.appendChild(button);
    });
  }

  function openRules(ruleId) {
    hideFlagTip();
    rulesDialog.appendChild(rulesBody);
    ruleEntryActions();
    if (!rulesDialog.open) rulesDialog.showModal();
    var entry = ruleId ? rulesDialog.querySelector('[id="rule-' + ruleId + '"]') : null;
    if (entry) {
      entry.scrollIntoView({ block: 'start' });
      entry.focus({ preventScroll: true });
    } else {
      rulesDialog.scrollTop = 0;
      rulesDialog.querySelector('#rules-title').focus();
    }
  }

  // The way from a highlighted rule to its value, wherever the reader has scrolled to.
  document.querySelector('.rules-open').addEventListener('click', function () {
    openRules(option(current).state.rule);
  });
  rulesDialog.addEventListener('close', shelveRules);
  window.addEventListener('beforeprint', function () {
    if (!rulesDialog.open) return;
    rulesDialog.close();
    shelveRules();
    rulesPage.open = true;
  });
  rulesDialog.addEventListener('click', function (e) {
    // The backdrop is the dialog element itself; its content covers the rest.
    if (e.target === rulesDialog || e.target.closest('.rules-close')) rulesDialog.close();
    var jump = e.target.closest ? e.target.closest('[data-jump]') : null;
    if (!jump) return;
    var to = rulesDialog.querySelector('[id="' + jump.getAttribute('data-jump') + '"]');
    to.scrollIntoView({ block: 'start' });
    to.focus({ preventScroll: true });
  });
  document.addEventListener('click', function (e) {
    var link = e.target.closest ? e.target.closest('a.rule-link') : null;
    if (!link) return;
    e.preventDefault();
    openRules(link.getAttribute('href').slice('#rule-'.length));
  });
  // ------------------------------------------------------------ export (#42)
  //
  // The selected option as a file, built here so the page stays self-contained. A club or team
  // filter narrows both files. The CSV is the shape `external_schedule.py` reads back (league
  // fixtures only: it has no cup or European rounds); the calendar holds whatever competitions
  // are shown, with a kickoff time where the league has one and the whole day where it does not.

  var CSV_HEADER = ['competition', 'date', 'home_team', 'away_team', 'venue'];
  var MATCH_MINUTES = 120;

  function exportFixtures(opt, kinds) {
    var state = opt.state;
    return opt.fx.filter(function (fx) {
      return kinds.indexOf(fx.kind) !== -1 && ofTeams(fx, state.club, state.gender);
    }).sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : (a.time < b.time ? -1 : a.time > b.time ? 1 : a.uid - b.uid);
    });
  }

  function csvField(value) {
    return /[",\r\n]/.test(value) ? '"' + value.replace(/"/g, '""') + '"' : value;
  }

  // A venue is written only where it differs from the home team's own ground, as the loader defaults it.
  // A published list also carries what re-scoring it needs: round, kickoff, moved, and which days are assumed.
  function csvText(fixtures, published) {
    var header = published
      ? CSV_HEADER.concat('round', 'kickoff_time', 'moved', 'provisional', 'window_start', 'window_end')
      : CSV_HEADER;
    var rows = [header].concat(fixtures.map(function (fx) {
      // A team with alternates gets its own ground written too: left blank, a closed day would read as another.
      var home = DATA.teams[fx.teams[0]];
      var row = [fx.comp, fx.date, fx.teams[0], fx.teams[1], fx.venueId || (fx.kind === 'league' && home.alt ? home.venue : '')];
      if (!published) return row;
      return row.concat(String(fx.roundNo), fx.time, fx.moved ? 'true' : '',
        assumed(fx) ? ['true', fx.window[0], fx.window[1]] : ['', '', '']);
    }));
    return rows.map(function (row) { return row.map(csvField).join(','); }).join('\r\n') + '\r\n';
  }

  // Kickoffs are Oslo wall-clock times; the calendar carries them in UTC so no zone definition is needed.
  function lastSundayUtc(year, month) {
    var last = new Date(Date.UTC(year, month + 1, 0));
    return Date.UTC(year, month, last.getUTCDate() - last.getUTCDay(), 1);
  }

  function osloToUtc(iso, time) {
    var wall = Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10), +time.slice(0, 2), +time.slice(3, 5));
    var summer = wall - 2 * 3600000;
    var year = +iso.slice(0, 4);
    return summer >= lastSundayUtc(year, 2) && summer < lastSundayUtc(year, 9) ? summer : wall - 3600000;
  }

  function icsStamp(ms) {
    return new Date(ms).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
  }

  function icsDate(ms) { return icsStamp(ms).slice(0, 8); }

  function icsText(value) {
    return value.replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
  }

  // Content lines are cut at 75 octets, never inside a character; the next line starts with a space.
  function foldLine(line) {
    var encoder = new TextEncoder();
    var lines = [];
    var current = '';
    var octets = 0;
    Array.from(line).forEach(function (char) {
      var size = encoder.encode(char).length;
      if (octets + size > 75) {
        lines.push(current);
        current = ' ';
        octets = 1;
      }
      current += char;
      octets += size;
    });
    lines.push(current);
    return lines.join('\r\n');
  }

  function icsEvent(fx, uidPrefix, stamp) {
    var comp = DATA.competitions[fx.comp].name;
    var summary = fx.away ? fx.home.full + ' v ' + fx.away.full : fx.home.full + ' ' + versusText(fx);
    var lines = ['BEGIN:VEVENT', 'UID:' + uidPrefix + fx.key + '@terminliste', 'DTSTAMP:' + stamp];
    if (fx.time) {
      var start = osloToUtc(fx.date, fx.time);
      lines.push('DTSTART:' + icsStamp(start), 'DTEND:' + icsStamp(start + MATCH_MINUTES * 60000));
    } else {
      var day = Date.UTC(+fx.date.slice(0, 4), +fx.date.slice(5, 7) - 1, +fx.date.slice(8, 10));
      lines.push('DTSTART;VALUE=DATE:' + icsDate(day), 'DTEND;VALUE=DATE:' + icsDate(day + 86400000));
    }
    lines.push('SUMMARY:' + icsText(summary + (assumed(fx) ? ' (day assumed)' : '')));
    lines.push('DESCRIPTION:' + icsText(comp + ', ' + (fx.kind === 'league' ? 'round ' + fx.roundNo : fx.round) +
      (assumed(fx) ? ', ' + assumedWords(fx) : '')));
    var ground = DATA.venues[fx.venueId] || fx.venue;
    if (ground) lines.push('LOCATION:' + icsText(ground));
    lines.push('END:VEVENT');
    return lines;
  }

  function icsCalendar(fixtures, name, uidPrefix) {
    var stamp = icsStamp(Date.now());
    var lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//terminliste//season report//EN', 'CALSCALE:GREGORIAN', 'X-WR-CALNAME:' + icsText(name)];
    fixtures.forEach(function (fx) { lines = lines.concat(icsEvent(fx, uidPrefix, stamp)); });
    lines.push('END:VCALENDAR');
    return lines.map(foldLine).join('\r\n') + '\r\n';
  }

  function download(name, type, text) {
    var url = URL.createObjectURL(new Blob([text], { type: type + ';charset=utf-8' }));
    var link = el('a');
    link.href = url;
    link.download = name;
    // Kept from the outside-click handler, which would close the export panel and drop focus.
    link.addEventListener('click', function (e) { e.stopPropagation(); });
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  // What the export is of, for the file names and the panel: "Option 2, SK Brann".
  Option.prototype.exportScope = function () {
    var state = this.state;
    var label = this.panel.querySelector('.bar-opt').textContent;
    var club = state.club ? DATA.clubNames[state.club] : '';
    var team = state.gender ? (state.club ? DATA.teams[genderTeam(state.club, state.gender)].label : GENDER_LABEL[state.gender]) : '';
    return { label: label, club: club, team: team, text: [label, team || club].filter(Boolean).join(', ') };
  };

  Option.prototype.exportFileName = function (extension) {
    var state = this.state;
    var which = this.data.published ? 'published-list' : 'option-' + (DATA.options.indexOf(this.data) + 1);
    var side = state.gender && state.club ? genderTeam(state.club, state.gender) : state.gender;
    var slug = [DATA.export.season, which, state.club, side]
      .filter(Boolean).join('-');
    return slug + '.' + extension;
  };

  Option.prototype.renderExport = function () {
    var csv = exportFixtures(this, ['league']).length;
    var calendar = exportFixtures(this, this.state.kinds).length;
    var panel = this.panel;
    panel.querySelector('.export-scope').textContent =
      this.exportScope().text + ': ' + plural(csv, 'league fixture', 'league fixtures') + ' in the CSV, ' +
      plural(calendar, 'fixture', 'fixtures') + ' in the calendar' +
      (this.tickedUids().length ? ', with the ticked moves applied' : '') + '.';
    panel.querySelector('.export-csv').disabled = !csv;
    panel.querySelector('.export-ics').disabled = !calendar;
    panel.querySelector('.export-note').textContent = '';
  };

  Option.prototype.exportFile = function (kind) {
    var scope = this.exportScope();
    var name;
    if (kind === 'csv') {
      name = this.exportFileName('csv');
      download(name, 'text/csv', csvText(exportFixtures(this, ['league']), this.data.published));
    } else {
      name = this.exportFileName('ics');
      var title = DATA.export.season + ' ' + scope.text;
      var uidPrefix = 'option' + (DATA.options.indexOf(this.data) + 1) + '-';
      download(name, 'text/calendar', icsCalendar(exportFixtures(this, this.state.kinds), title, uidPrefix));
    }
    this.panel.querySelector('.export-note').textContent = 'Downloaded ' + name + '.';
  };

  document.addEventListener('click', function (e) {
    var button = e.target.closest ? e.target.closest('.export-csv, .export-ics') : null;
    if (button) optionOf(button).exportFile(button.classList.contains('export-csv') ? 'csv' : 'ics');
  });

  // ------------------------------------------------------- link state (#42)
  //
  // The URL hash holds what a reader would otherwise have to describe: the option, view, club,
  // team, rule lens, competitions shown, list filter, picked day, and the round or fixture last
  // opened, e.g. #option=2&view=combined-list&club=brann&rule=rest_comfort. It is written as the
  // page changes and read on load and on hashchange. Changing the option or the view adds a
  // history entry, so Back steps through those; every other change rewrites the current one.
  // A value that names nothing in this report is dropped and the hash rewritten without it.

  var booted = false;
  var restoring = false;
  var pushNext = false;
  var HASH_TEXT_MAX = 80;

  function unescapeHash(text) {
    try { return decodeURIComponent(text); } catch (e) { return ''; }
  }

  // The hash as {key: value}; null for one that is not ours (#main, an author's own anchor).
  function parseHash(hash) {
    var text = hash.replace(/^#/, '');
    var found = {};
    if (!text) return found;
    if (text.indexOf('=') === -1) {
      if (!/^(fx|rd)-/.test(text)) return null;
      found.target = unescapeHash(text);
      return found;
    }
    text.split('&').forEach(function (pair) {
      var at = pair.indexOf('=');
      if (at > 0) found[unescapeHash(pair.slice(0, at))] = unescapeHash(pair.slice(at + 1));
    });
    return found;
  }

  function sameKinds(a, b) { return a.join() === b.join(); }

  // What a state changes in a link; the target is dropped once anything else moves.
  function stateSignature(state) {
    return [state.view, state.club, state.gender, state.ground, state.rule, state.only, state.kinds.join(), state.month, state.query].join('|');
  }

  function hashOf(opt) {
    var state = opt.state;
    var pairs = [['option', current + 1], ['view', state.view]];
    if (state.club) pairs.push(['club', state.club]);
    if (state.gender) pairs.push(['gender', state.gender]);
    if (state.ground && state.view === 'ground') pairs.push(['ground', state.ground]);
    if (state.rule) pairs.push(['rule', state.rule]);
    if (state.rule && state.only) pairs.push(['only', '1']);
    if (!sameKinds(state.kinds, DEFAULT_KINDS)) pairs.push(['show', state.kinds.join(',')]);
    if (state.month) pairs.push(['month', state.month]);
    if (state.query.trim()) pairs.push(['q', state.query.trim().slice(0, HASH_TEXT_MAX)]);
    if (state.date && state.view === 'month-calendar') pairs.push(['date', state.date]);
    var moved = opt.tickedUids().map(function (uid) {
      var first = opt.alternatives()[uid][0].to;
      return opt.fx[uid].key + (opt.ticked[uid] === first ? '' : '~' + opt.ticked[uid]);
    });
    if (moved.length) pairs.push(['moved', moved.join(',')]);
    if (opt.target && opt.target.sig === stateSignature(state)) pairs.push(['target', opt.target.id]);
    return '#' + pairs.map(function (pair) {
      return pair[0] + '=' + encodeURIComponent(pair[1]).replace(/%2C/g, ',');
    }).join('&');
  }

  function syncHash() {
    if (!booted || restoring) return;
    var hash = hashOf(option(current));
    var push = pushNext;
    pushNext = false;
    if (hash === location.hash) return;
    // A page opened from a file or a sandbox may refuse to touch its history; the links are then just not kept.
    try { history[push ? 'pushState' : 'replaceState'](null, '', hash); } catch (e) { /* no link state */ }
  }

  Option.prototype.setTarget = function (id) {
    this.target = id ? { id: id, sig: stateSignature(this.state) } : null;
    syncHash();
  };

  // Starts again from the page's defaults and applies whatever `found` holds that is valid here.
  Option.prototype.restore = function (found, first) {
    var panel = this.panel;
    var previous = this.state;
    var state = this.state = initialState(panel);
    // Folds and open sections are the reader's, not the link's, so Back and Forward keep them.
    state.rounds = previous.rounds;
    state.allRounds = previous.allRounds;
    state.closed = previous.closed;
    this.target = null;
    // A link to a fixture alone (the contingency table's) leaves the ticks as they are.
    // On arrival a link with no moves leaves the device's own.
    if (found.moved !== undefined || (!found.target && !first)) {
      var keys = (found.moved || '').split(',').map(function (part) { return part.split('~'); });
      this.ticked = {};
      this.fx.forEach(function (fx) {
        var key = keys.filter(function (pair) { return pair[0] === fx.key; })[0];
        if (key) this.tick(fx.uid, key[1]);
      }, this);
      this.store();
      // The fixtures take the new dates now, so a linked day can be found.
      this.applyMoves();
      if (this.tickedUids().length) {
        panel.querySelectorAll('.summary-block, .moves').forEach(function (section) { section.open = true; });
      }
    }
    if (found.club && DATA.clubs[found.club] !== undefined) state.club = found.club;
    var gender = found.gender;
    // Links made before the men/women switch name one of the club's teams.
    if (!gender && state.club && DATA.teams[found.team] && DATA.teams[found.team].club === state.club) gender = DATA.teams[found.team].gender;
    if (GENDER_LABEL[gender] && (!state.club || genderTeam(state.club, gender))) state.gender = gender;
    if (DATA.venues[found.ground]) state.ground = found.ground;
    if (found.rule && DATA.rules.some(function (rule) { return rule.id === found.rule; })) {
      state.rule = found.rule;
      state.only = found.only === '1';
    }
    var kinds = (found.show || '').split(',').filter(function (kind) { return ALL_KINDS.indexOf(kind) !== -1; });
    if (kinds.length) state.kinds = ALL_KINDS.filter(function (kind) { return kinds.indexOf(kind) !== -1; });
    var views = Array.prototype.map.call(this.viewSelect.options, function (item) { return item.value; });
    // The timeline draws one club, so without one it is not a view to land on.
    if (views.indexOf(found.view) !== -1 && (found.view !== 'club-timeline' || state.club)) state.view = found.view;
    if (/^\d{4}-\d{2}-\d{2}$/.test(found.date || '') && this.calendar().days.some(function (day) { return day.date === found.date; })) {
      state.date = found.date;
    }
    if (/^\d{4}-\d{2}$/.test(found.month || '') && this.months().indexOf(found.month) !== -1) state.month = found.month;
    state.query = (found.q || '').slice(0, HASH_TEXT_MAX);
    this.clubSelect.value = state.club;
  };

  // Brings the linked fixture or round into view: a fixture by `reveal`, a round by opening it
  // (a phone folds them) and scrolling to it. A round of the other round view switches to it.
  Option.prototype.applyTarget = function (id) {
    if (!id) return;
    var state = this.state;
    var fx = this.fx.filter(function (f) { return 'fx-' + f.key === id; })[0];
    if (fx) {
      // A club filter written into the link that hides its own target gives way, as the other filters do.
      if (state.club && fx.clubs.indexOf(state.club) === -1) this.setClub('');
      this.reveal(fx.uid);
      this.setTarget(id);
      return;
    }
    if (id.indexOf('rd-') !== 0) return;
    var wantsWeeks = id.indexOf('rd-week-') === 0;
    var roundView = wantsWeeks ? 'combined-calendar' : 'by-competition';
    if (state.view !== roundView && (state.view === 'by-competition' || state.view === 'combined-calendar')) {
      state.view = roundView;
      this.render();
    }
    var block = this.activeBody().querySelector('[id="' + id + '"]');
    if (!block) return;
    openAround(block);
    this.setTarget(id);
    block.tabIndex = -1;
    block.focus({ preventScroll: true });
    block.scrollIntoView({ block: 'start', behavior: 'auto' });
  };

  function applyHash(e) {
    if (/^#rule-/.test(location.hash)) {
      openRules(unescapeHash(location.hash.slice(6)));
      return;
    }
    var found = parseHash(location.hash);
    if (!found) return;
    restoring = true;
    var opt;
    try {
      var wanted = parseInt(found.option, 10);
      var index = wanted >= 1 && wanted <= panels.length ? wanted - 1 : 0;
      if (index !== current) showOption(index);
      opt = option(current);
      opt.restore(found, !e);
      opt.render();
      opt.applyTarget(found.target);
    } finally {
      restoring = false;
    }
    // The redraw can remove the focused control; the view control is the nearest place to carry on from (#41).
    if (e && e.type === 'hashchange' && (!document.body.contains(document.activeElement) || document.activeElement === document.body ||
        document.activeElement.classList.contains('view-select'))) {
      var select = panels[current].querySelector('.view-select');
      if (select) select.focus({ preventScroll: true });
    }
    // An empty hash is the page as it opens; leave it be rather than write the defaults in.
    if (location.hash) syncHash();
  }

  // The comparison sits after the schedule; this opens it from under the cards.
  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('.compare-open')) return;
    var compare = document.querySelector('details.compare');
    compare.open = true;
    compare.scrollIntoView({ block: 'start', behavior: scrollBehavior() });
    compare.querySelector('summary').focus({ preventScroll: true });
  });

  // Rule points on calendar days are off until asked for, for every option alike (#272).
  document.addEventListener('change', function (e) {
    if (!e.target.classList || !e.target.classList.contains('points-box')) return;
    document.body.classList.toggle('show-points', e.target.checked);
  });

  window.addEventListener('hashchange', applyHash);

  if (panels.length) {
    // Each card shows its score with the moves kept on this device.
    DATA.options.forEach(function (data) {
      var moved = movedScore(data, storedMoves(data));
      if (moved) paintScore(data, moved);
    });
    option(0).render();
    labelDock();
    watchBar(panels[0]);
    booted = true;
    if (location.hash) applyHash();
    // Rounds fold only on a phone, so crossing the breakpoint redraws the open view.
    var redrawOnResize = function () { if (options[current]) options[current].render(); };
    if (PHONE.addEventListener) PHONE.addEventListener('change', redrawOnResize);
    else PHONE.addListener(redrawOnResize);
  }

  // ---------------------------------------------------------- rule tooltips
  //
  // An icon's tooltip shows on hover/focus via CSS alone; a fixture badge's
  // shared tooltip (above) is shown by the handlers below. This adds
  // tap-to-toggle for touch devices (no hover state), positions the
  // (position:fixed) tooltip against its anchor so an ancestor's overflow can't
  // clip it, and keeps it inside the viewport and attached while the page
  // scrolls.
  function positionTooltip(wrap) {
    var icon = wrap.querySelector('.info-icon');
    var tooltip = wrap.querySelector('.tooltip');
    if (icon && tooltip) placeTooltip(icon, tooltip);
  }
  function placeTooltip(icon, tooltip) {
    var iconRect = icon.getBoundingClientRect();
    tooltip.style.left = iconRect.left + 'px';
    tooltip.style.top = (iconRect.bottom + 6) + 'px';
    var rect = tooltip.getBoundingClientRect();
    var rightOverflow = rect.right - (window.innerWidth - 8);
    var leftOverflow = 8 - rect.left;
    if (rightOverflow > 0) {
      tooltip.style.left = (iconRect.left - rightOverflow) + 'px';
    } else if (leftOverflow > 0) {
      tooltip.style.left = leftOverflow + 'px';
    }
  }
  function closeTooltips() {
    document.querySelectorAll('.info-wrap.open').forEach(function (w) { w.classList.remove('open'); });
    hideFlagTip();
  }
  function repositionVisibleTooltips() {
    document.querySelectorAll('.info-wrap:not(.flag):hover, .info-wrap:not(.flag):focus-within, .info-wrap:not(.flag).open').forEach(positionTooltip);
    if (flagTipOwner) placeTooltip(flagTipOwner, flagTip);
  }
  // Delegated, since panels other than the first are added to the page later.
  function tooltipOwner(event) {
    return event.target.closest ? event.target.closest('.info-wrap') : null;
  }
  ['mouseover', 'focusin'].forEach(function (type) {
    document.addEventListener(type, function (e) {
      var wrap = tooltipOwner(e);
      if (!wrap) return;
      if (flagOf.has(wrap)) showFlagTip(wrap);
      else positionTooltip(wrap);
    });
  });
  ['mouseout', 'focusout'].forEach(function (type) {
    document.addEventListener(type, function (e) {
      var wrap = tooltipOwner(e);
      if (wrap && flagOf.has(wrap) && !wrap.classList.contains('open') && !wrap.contains(e.relatedTarget)) hideFlagTip();
    });
  });
  document.addEventListener('click', function (e) {
    var icon = e.target.closest ? e.target.closest('.info-icon, .flag') : null;
    if (!icon) {
      closeTooltips();
      return;
    }
    // Some icons sit inside a <summary>; without this the click would also
    // toggle the enclosing <details>.
    e.preventDefault();
    var wrap = icon.closest('.info-wrap');
    if (!wrap) return;
    // A fixture's badge picks its rule for the lens. Its tooltip is already up
    // on hover or focus; a touch has neither, so the first tap shows the
    // tooltip and the second picks the rule. Where click is a plain MouseEvent
    // (no pointerType), a click with a press (detail > 0) on a no-hover device
    // is a touch; Enter has detail 0.
    var isBadge = flagOf.has(wrap);
    var touch = e.pointerType ? e.pointerType !== 'mouse' : e.detail > 0 && HOVER_NONE;
    if (isBadge && (!touch || wrap.classList.contains('open'))) {
      closeTooltips();
      var opt = optionOf(wrap);
      var moved = moveOf.get(wrap);
      opt.setLens(wrap.getAttribute('data-rule'));
      if (moved) opt.flashMatch(moved.uid);
      if (!touch && wrap.isConnected) showFlagTip(wrap);
      return;
    }
    // A mouse has hover and the keyboard has :focus-visible; only a touch needs the toggle. Opening
    // it on a mouse click would leave it stuck once the pointer moved away (#39).
    if (!touch) {
      closeTooltips();
      return;
    }
    var wasOpen = wrap.classList.contains('open');
    closeTooltips();
    if (!wasOpen) {
      wrap.classList.add('open');
      if (isBadge) showFlagTip(wrap);
      else positionTooltip(wrap);
    }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeTooltips();
  });
  // Delegated: a click on a card opens or closes its detail line. A badge keeps its own click.
  document.addEventListener('click', function (e) {
    var card = e.target.closest ? e.target.closest('.fx, .tl-fx') : null;
    if (card && !e.target.closest('.flag, .fx-detail, .detail-rules, .move-btns')) toggleDetail(card);
  });
  // A ghost leads back to the match it stands for.
  document.addEventListener('click', function (e) {
    var ghost = e.target.closest && !e.target.closest('.move-btns') ? e.target.closest('.fx-ghost, .fx-row.fx-gone') : null;
    if (ghost) optionOf(ghost).reveal(+ghost.getAttribute('data-ghost-of'));
  });
  // The contingency table's links open the match in the calendar, even when the hash already says so.
  document.addEventListener('click', function (e) {
    var link = e.target.closest ? e.target.closest('a.cont-link') : null;
    if (!link) return;
    e.preventDefault();
    var hash = link.getAttribute('href');
    if (location.hash === hash) applyHash();
    else location.hash = hash;
  });
  // The page prints what is on screen: the drawn view's collapsed sections are opened for the print and shut again after (#39).
  var openedForPrint = [];
  window.addEventListener('beforeprint', function () {
    document.querySelectorAll('.panel:not([hidden]) .pane-body details:not([open])').forEach(function (node) {
      node.open = true;
      openedForPrint.push(node);
    });
  });
  window.addEventListener('afterprint', function () {
    openedForPrint.forEach(function (node) { node.open = false; });
    openedForPrint = [];
  });
  // Capture phase so this also fires for scrolling inside .cal-wrap, whose
  // 'scroll' event doesn't bubble.
  window.addEventListener('scroll', repositionVisibleTooltips, true);
  window.addEventListener('resize', repositionVisibleTooltips);

  // ------------------------------------- scorecard links and fixture lists
  //
  // The upsides, problems and breakdown rows name rules; a rule with fixtures
  // gets a "Show in calendar" button and, once its <details> is opened, the
  // list of those fixtures, built here from the fixture flags rather than
  // shipped a second time.

  function optionOf(node) {
    return option(Array.prototype.indexOf.call(panels, node.closest('.panel')));
  }

  function occurrenceRow(fx, flag, item) {
    var button = el('button', 'occ-row');
    button.type = 'button';
    button.tabIndex = -1;
    button.setAttribute('data-rove', '');
    button.setAttribute('data-fx', fx.uid);
    button.setAttribute('data-rule', flag.rule.id);
    var gain = flag.rule.hard ? 'broken' : item.delta > 0 ? 'good' : item.delta < 0 ? 'cost' : 'none';
    var detail = item.detail + (item.n > 1 ? ' (1 of ' + item.n + ' fixtures sharing this)' : '');
    append(
      button,
      el('span', 'occ-date', shortDate(fx.movedFrom || fx.date)),
      el('span', 'occ-fx', fx.home.name + (fx.away ? ' v ' + fx.away.name : ' ' + versusText(fx))),
      el('span', 'occ-delta ' + gain, flag.rule.hard ? 'broken' : item.delta === 0 ? '' : signed(item.delta)),
      el('span', 'occ-detail', detail)
    );
    return append(el('li'), button);
  }

  // Lists a rule's fixtures grouped by team (or dual club), biggest group first,
  // each group headed by its count. With a club selected, only its share.
  Option.prototype.fillRuleList = function (mount, ruleId) {
    // A season-wide row's list stays season-wide, even while a club hides it.
    var club = mount.closest('.season-part') ? '' : this.state.club;
    var stats = this.ruleStats()[ruleId];
    var entries = club ? this.clubItems(club)[ruleId] || [] : this.allRuleItems(ruleId);
    var groups = {};
    entries.forEach(function (entry) {
      (groups[entry.item.group] || (groups[entry.item.group] = [])).push(entry);
    });
    var names = Object.keys(groups).sort(function (a, b) {
      return groups[b].length - groups[a].length || (a < b ? -1 : 1);
    });
    var total = entries.length;
    var box = roveGroup(el('div', 'occ-groups'));
    var wording = statsWording(stats);
    if (club) {
      var fixtures = {};
      entries.forEach(function (entry) { fixtures[entry.fx.uid] = true; });
      wording = DATA.clubNames[club] + ': ' + plural(Object.keys(fixtures).length, 'fixture', 'fixtures') + ' with this rule';
    }
    var summary = el('p', 'occ-summary', wording + '. Select a row to find it in the calendar.');
    names.forEach(function (name) {
      var rows = groups[name].sort(function (a, b) { return a.fx.date < b.fx.date ? -1 : a.fx.date > b.fx.date ? 1 : a.fx.uid - b.fx.uid; });
      var list = el('ul');
      rows.forEach(function (r) { list.appendChild(occurrenceRow(r.fx, r.flag, r.item)); });
      if (!name) {
        box.appendChild(list);
        return;
      }
      var group = el('details', 'occ-group');
      group.open = total <= 30;
      append(group, append(el('summary'), document.createTextNode(name + ' '), el('span', 'occ-count', '\u00d7' + rows.length)), list);
      box.appendChild(group);
    });
    append(mount, summary, box);
    refreshRove(mount);
  };

  // One rule's per-team counts as bars, scaled to the largest count.
  function fairnessRow(row) {
    var rule = DATA.rules[row[0]];
    var entries = row[2];
    var max = entries.length ? entries[0][1] : 0;
    var min = entries.length ? entries[entries.length - 1][1] : 0;
    var head = append(el('div', 'head'), el('span', 'fname', rule.name));
    if (row[1]) head.appendChild(el('span', 'flag', '\u26a0 uneven \u2014 ' + min + '\u2013' + max + ' across entries'));
    var bars = el('div', 'fairness-bars');
    entries.forEach(function (entry) {
      var label = el('span', 'flabel', entry[0]);
      label.title = entry[0];
      var fill = el('span', 'ffill');
      fill.style.width = (max ? Math.round(1000 * entry[1] / max) / 10 : 0) + '%';
      append(bars, append(el('div', 'fairness-bar'), label, append(el('span', 'ftrack'), fill), el('span', 'fcount', String(entry[1]))));
    });
    return append(el('div', 'fairness-row' + (row[1] ? ' flagged' : '')), head, el('div', 'desc', rule.desc), bars);
  }

  // The fairness section is drawn the first time it is opened (#42).
  function fillFairness(details) {
    var mount = details.querySelector('.fairness-rows');
    if (!mount || mount.firstChild) return;
    optionOf(details).data.fairness.forEach(function (row) { mount.appendChild(fairnessRow(row)); });
  }

  // `toggle` does not bubble, hence the capture phase.
  document.addEventListener('toggle', function (e) {
    var details = e.target;
    if (details.open && details.classList && details.classList.contains('fairness')) fillFairness(details);
    if (!details.open || !details.dataset || !details.dataset.rule) return;
    var mount = details.querySelector('.rule-fixtures');
    if (mount && !mount.firstChild) optionOf(details).fillRuleList(mount, details.dataset.rule);
  }, true);

  document.addEventListener('click', function (e) {
    var link = e.target.closest ? e.target.closest('.lens-link[data-rule], .occ-row, .jump-cal') : null;
    if (!link) return;
    var opt = optionOf(link);
    if (link.classList.contains('jump-cal')) {
      opt.showCalendar();
    } else if (link.classList.contains('occ-row')) {
      // The list's own rule becomes the lens, so the target is not left dimmed.
      opt.setLens(link.getAttribute('data-rule'));
      opt.reveal(+link.getAttribute('data-fx'));
    } else {
      opt.setLens(link.getAttribute('data-rule'));
      opt.showCalendar();
    }
  });

  // ------------------------------------------------- disclosures
  //
  // The legend, the export and the filter panel. Each button owns one region
  // through aria-expanded/aria-controls.
  function setPop(wrap, open) {
    var button = wrap.querySelector('.legend-toggle, .export-toggle');
    var region = wrap.querySelector('.legend-panel, .export-panel');
    region.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    // The export opens at the foot of the page, under the dock without this.
    if (open && region.classList.contains('export-panel')) region.scrollIntoView({ block: 'nearest' });
  }
  document.addEventListener('click', function (e) {
    var target = e.target;
    var toggle = target.closest ? target.closest('.legend-toggle, .export-toggle, .filters-toggle') : null;
    var standIn = target.closest ? target.closest('.legend-stand-in') : null;
    if (standIn) {
      // The legend and the stand-in trade places, so it opens under the button pressed.
      var here = standIn.parentNode.parentNode;
      var legend = optionOf(standIn).legend;
      legend.parentNode.appendChild(standIn.parentNode);
      here.appendChild(legend);
      toggle = legend.querySelector('.legend-toggle');
      toggle.focus({ preventScroll: true });
      target = toggle;
    }
    document.querySelectorAll('.pop-wrap').forEach(function (wrap) {
      if (!wrap.querySelector('.legend-stand-in') && !wrap.contains(target)) setPop(wrap, false);
    });
    var open = document.querySelector('.controls.filters-open');
    if (open && !open.contains(target)) setFilters(open, false);
    if (!toggle) return;
    var expand = toggle.getAttribute('aria-expanded') !== 'true';
    if (toggle.classList.contains('filters-toggle')) setFilters(toggle.closest('.controls'), expand);
    else setPop(toggle.parentNode, expand);
  });
  // The filter panel closes on a real scroll, on a click outside the bar, or on
  // Escape, so it does not stay over the calendar.
  var FILTER_SCROLL_SLACK = 24;
  var FILTER_ROOM = 300;
  var filtersOpenAt = 0;
  // A filter change redraws the page, which may move it; that is not the reader scrolling away.
  var filtersSettleUntil = 0;
  // Nor is a jump's own smooth scroll, so a panel opened while one runs stays open (#285).
  var gliding = false;
  var glideStill = 0;
  function scrollBehavior() {
    if (REDUCED_MOTION) return 'auto';
    glideStill = 0;
    if (!gliding) {
      gliding = true;
      var last = window.pageYOffset;
      requestAnimationFrame(function watch() {
        glideStill = window.pageYOffset === last ? glideStill + 1 : 0;
        last = window.pageYOffset;
        if (glideStill < 10) requestAnimationFrame(watch);
        else gliding = false;
      });
    }
    return 'smooth';
  }
  function setFilters(bar, open, refocus) {
    var toggle = bar.querySelector('.filters-toggle');
    var fields = bar.querySelector('.bar-fields');
    var hadFocus = fields.contains(document.activeElement);
    // A bar near the foot of the screen comes up, so the panel below it can be seen.
    var box = bar.getBoundingClientRect();
    if (open && box.top > 0 && window.innerHeight - box.bottom < FILTER_ROOM) window.scrollBy({ top: box.top, behavior: 'instant' });
    bar.classList.toggle('filters-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    if (open) {
      filtersOpenAt = window.pageYOffset;
      filtersSettleUntil = 0;
    } else if (hadFocus || refocus) toggle.focus({ preventScroll: true });
  }
  document.addEventListener('change', function (e) {
    var bar = e.target.closest ? e.target.closest('.controls.filters-open') : null;
    if (!bar || !bar.querySelector('.bar-fields').contains(e.target)) return;
    // A club is often followed by men or women, and a rule by "Hide other matches".
    if (e.target.classList.contains('lens-only-box')) setFilters(bar, false);
    else filtersSettleUntil = Date.now() + 300;
  });
  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('.filters-open .kind-btn')) filtersSettleUntil = Date.now() + 300;
  });
  window.addEventListener('scroll', function () {
    var bar = document.querySelector('.controls.filters-open');
    if (!bar) return;
    if (gliding || Date.now() < filtersSettleUntil) filtersOpenAt = window.pageYOffset;
    // Focusing a select can nudge the page a little; only a real scroll closes.
    else if (Math.abs(window.pageYOffset - filtersOpenAt) > FILTER_SCROLL_SLACK) setFilters(bar, false);
  }, { passive: true });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    var bar = document.querySelector('.controls.filters-open');
    if (bar) setFilters(bar, false, true);
    document.querySelectorAll('.pop-wrap').forEach(function (wrap) {
      var button = wrap.querySelector('.legend-toggle, .export-toggle');
      if (!button || button.getAttribute('aria-expanded') !== 'true') return;
      setPop(wrap, false);
      button.focus();
    });
  });
})();
