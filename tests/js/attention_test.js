/* Reading Desk, test 6 ("Attention"): eight years of one reader's visits, in a few seconds.

   Run it with:   python3 tests/js/run_js.py attention_test.js
   That joins the real list of classics, js/pick.js and this file into one script and runs it
   with node, or with osascript on a Mac. Run by itself, this file only says how to run it.

   What it does. It invents a stream of papers (about 18 cards a week, plus titles for the six
   fields) and a reader who comes irregularly from January 2027 to December 2034: every day
   for some weeks, then about twice a week, seven weeks away each year, and one whole year of
   Sundays only. On each visit it asks js/pick.js what to show, exactly as the page does, and
   lets the reader read some of it, keep a paper now and then, and answer the weekly classic
   and the memory question.

   What must hold on every single visit:
     - never more than 5 cards on an ordinary day, never more than 15 after an absence;
     - a card that was seen on an earlier day never comes back;
     - the choice is fixed for the day, and it is the best of what the reader has not seen;
     - the classic that was waiting before an absence is still waiting after it;
     - there is always a classic to offer until the end of 2034: the weekly works,
       then the further reading, then "What your field builds on now";
     - at most one memory question, and none once ten in a row were left closed;
     - nothing the rules return is a count of unread or missed papers.

   What is invented here, and what is real. The list of classics is the real one. The papers,
   the reader and the monthly list "What your field builds on now" are invented; the monthly
   list is thirty works of which three are new each month (NEW_EACH_MONTH below). The same
   seed gives the same run every time.

   The page itself (js/today.js, js/classics.js) remembers three things between visits: what
   was chosen today, which classic is waiting, and the reader's answers. That remembering is
   copied here, so that the rules in pick.js are asked the same questions the page asks. */
(function () {
  'use strict';

  // ------------------------------------------------------------------------------------
  // Printing, in node and in osascript
  // ------------------------------------------------------------------------------------

  var IS_NODE = typeof process === 'object' && process && process.versions && process.versions.node;
  var LINES = [];
  function say(line) { LINES.push(line === undefined ? '' : String(line)); }
  function finish(failed) {
    var text = LINES.join('\n') + '\n';
    if (IS_NODE) {
      process.stdout.write(text);
      process.exitCode = failed ? 1 : 0;
    } else if (typeof ObjC !== 'undefined') {
      ObjC.import('Foundation');
      ObjC.import('stdlib');
      $.NSFileHandle.fileHandleWithStandardOutput.writeData($(text).dataUsingEncoding($.NSUTF8StringEncoding));
      if (failed) { $.exit(1); }
    } else if (typeof print === 'function') {
      print(text);
    }
  }

  if (typeof RD !== 'object' || !RD || !RD.pick || typeof ATTENTION_DATA !== 'object' || !ATTENTION_DATA) {
    say('NOT RUN  This test needs js/pick.js and the list of classics joined in front of it.');
    say('         Run it with:  python3 tests/js/run_js.py attention_test.js');
    say('FAIL');
    finish(true);
    return;
  }

  var pick = RD.pick;
  var DATA = ATTENTION_DATA;

  // ------------------------------------------------------------------------------------
  // Settings of the simulation
  // ------------------------------------------------------------------------------------

  var START = '2027-01-01';
  var END = lastDayOfMonth(DATA.ends || '2034-12');     // the page is built to run until December 2034
  var SEED = 20261230;
  var SUNDAY_YEAR = 2030;            // the year in which the reader comes on Sundays only
  var MOST_A_DAY = 5;                // BUILD_PROMPT, test 6. These two numbers are the test: do not raise them.
  var MOST_ON_RETURN = 15;
  var AWAY_MORE_THAN = 3;            // "after more than three days away"
  var NEW_EACH_MONTH = 3;            // invented: how many of the thirty "builds on now" works are new each month
  var GAPS = [7, 30, 120, 365, 730]; // the memory question: after a week, a month, four months, a year, two years
  var FIELDS = ['ephys', 'neuromod', 'neurosurgery', 'molecular', 'task', 'comp'];
  var GROUPS = ['focus'].concat(FIELDS, ['leading']);

  // ------------------------------------------------------------------------------------
  // Days as text, worked out here and not borrowed from the code under test
  // ------------------------------------------------------------------------------------

  function two(n) { return n < 10 ? '0' + n : String(n); }
  function num(day) { return Math.round(Date.UTC(+day.slice(0, 4), +day.slice(5, 7) - 1, +day.slice(8, 10)) / 86400000); }
  function dayText(n) {
    var d = new Date(n * 86400000);
    return d.getUTCFullYear() + '-' + two(d.getUTCMonth() + 1) + '-' + two(d.getUTCDate());
  }
  function add(day, n) { return dayText(num(day) + n); }
  function diff(later, earlier) { return num(later) - num(earlier); }
  function weekday(day) { return new Date(num(day) * 86400000).getUTCDay(); }      // 0 is Sunday
  function monday(day) { return add(day, -((weekday(day) + 6) % 7)); }
  function lastDayOfMonth(month) {
    var y = +month.slice(0, 4), m = +month.slice(5, 7);
    return dayText(Math.round(Date.UTC(m === 12 ? y + 1 : y, m === 12 ? 0 : m, 1) / 86400000) - 1);
  }
  var MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function monthWords(day) { return day ? MONTH_NAMES[+day.slice(5, 7) - 1] + ' ' + day.slice(0, 4) : 'never'; }
  function dayWords(day) { return day ? (+day.slice(8, 10)) + ' ' + MONTH_NAMES[+day.slice(5, 7) - 1] + ' ' + day.slice(0, 4) : 'never'; }
  function thousands(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }

  // The same chance every run: a small generator with a fixed seed.
  function makeRandom(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function copy(value) { return JSON.parse(JSON.stringify(value)); }     // what the page gets back from its memory

  // ------------------------------------------------------------------------------------
  // The checks
  // ------------------------------------------------------------------------------------
  // Each check has a name. It is counted every time it is put to the test, and the first
  // three failures are kept with their details. A check that was never put to the test fails
  // too: something that did not happen has not been shown to work.

  var checks = {}, order = [];
  function expect(name) {
    if (!checks[name]) { checks[name] = {times: 0, failed: 0, examples: []}; order.push(name); }
    return checks[name];
  }
  function check(name, ok, detail) {
    var c = expect(name);
    c.times++;
    if (!ok) {
      c.failed++;
      if (c.examples.length < 3) { c.examples.push(typeof detail === 'function' ? detail() : String(detail === undefined ? '' : detail)); }
    }
    return !!ok;
  }

  var C = {
    day5: 'never more than 5 cards on an ordinary day',
    ret15: 'never more than 15 cards after an absence',
    back15: 'never more than 15 in "the best of the last N days"',
    seen: 'a card seen on an earlier day never comes back',
    fixed: 'the choice is fixed for the day (a short list may grow, nothing moves or leaves)',
    real: 'every card listed is a real card, listed once',
    best: 'an ordinary day shows the best of the last seven days that the reader has not seen, best first',
    left: 'what the reader did not reach of a long list competes again on the following days',
    when: 'the long list comes after more than three days away, and only then',
    since: 'the long list covers the whole absence (at most two years) and says truly how far back it goes',
    spread: 'the long list has a place for each field and for the leading journals',
    first: 'the first visit ever is an ordinary day',
    fields: 'six fields, at most three titles each, none that was a card for the reader, none that is shut out',
    fieldsBest: 'the titles of a field are the newest among its best eight of the week',
    week: 'the week\'s lists: the cards, then at most ten more for the focus and eight for each other group',
    classicAlways: 'there is always a classic to offer, until the end of 2034',
    classicGone: 'a classic that was read, or marked "I know it", is never offered again',
    classicWhy: 'every classic offered comes with one line on why now',
    classicKept: 'a classic cited by a paper kept in the last 30 days comes first',
    classicQuestion: 'otherwise it is the next in the question being worked through, in reading order',
    classicShelf: 'about one classic in four comes from the shelves, while the shelves last',
    classicOrder: 'the weekly works come first, then the further reading, then "What your field builds on now"',
    classicLater: '"Not now" sends a classic to the back: the next one offered is another',
    classicWaits: 'the classic that was waiting before an absence is still waiting after it',
    memoryOne: 'at most one memory question at a time, and only one that is due',
    memoryAsked: 'a question that is due is asked',
    memoryHides: 'left closed ten days running, the memory question hides itself',
    counts: 'nothing the rules return is a count of unread or missed papers'
  };
  Object.keys(C).forEach(function (key) { expect(C[key]); });

  // A count would reach the page as a number, or as words such as "12 unread".
  // The rules hand back ids, days and a sentence of words: a number anywhere is a fault,
  // unless its name is in NOT_A_COUNT (empty today; add a name only for a number that says
  // nothing about how much there is to read).
  var NOT_A_COUNT = {};
  var COUNT_NAME = /unread|missed|overdue|behind|remaining|streak|badge|backlog|count|total|howmany|left|more/i;
  var COUNT_WORDS = /unread|missed|overdue|behind|streak|backlog|catch(?:ing)?[ -]up|\b\d+\s+(?:more|new|other|papers?|cards?|titles?|left|waiting|to go|to read)\b/i;
  function noCounts(where, value) {
    var bad = '';
    (function walk(v, path) {
      if (bad || v === null || v === undefined || typeof v === 'boolean') { return; }
      if (typeof v === 'number') { bad = path + ' is a number (' + v + ')'; return; }
      if (typeof v === 'string') { if (COUNT_WORDS.test(v)) { bad = path + ' says "' + v + '"'; } return; }
      if (Array.isArray(v)) { v.forEach(function (x, i) { walk(x, path + '[' + i + ']'); }); return; }
      if (typeof v === 'object') {
        Object.keys(v).forEach(function (k) {
          if (NOT_A_COUNT[k]) { return; }
          if (COUNT_NAME.test(k)) { bad = bad || path + ' has a part called "' + k + '"'; }
          walk(v[k], path + '.' + k);
        });
        return;
      }
      bad = path + ' is a ' + typeof v;
    })(value, where);
    check(C.counts, !bad, bad);
  }

  function unique(list) {
    var had = {};
    return list.every(function (x) { if (had[x]) { return false; } had[x] = true; return true; });
  }

  // ------------------------------------------------------------------------------------
  // The classics (real) and "What your field builds on now" (invented)
  // ------------------------------------------------------------------------------------

  var classics = DATA.classics.map(function (w) {
    return {pmid: String(w.pmid), home: String(w.home || ''), order: Number(w.order) || 0, weekly: !!w.weekly, guide: !!w.guide};
  });
  var classicByPmid = {};
  classics.forEach(function (w) { classicByPmid[w.pmid] = w; });
  var classicPmids = classics.map(function (w) { return w.pmid; });
  var weeklyCount = classics.filter(function (w) { return w.weekly; }).length;
  function isShelf(w) { return !/^Q\d+$/i.test(w.home); }
  var questionIds = [];
  classics.forEach(function (w) { if (!isShelf(w) && w.weekly && questionIds.indexOf(w.home) < 0) { questionIds.push(w.home); } });

  // The job writes this list once a month. Month k holds the invented works k*3 .. k*3+29:
  // each month the three oldest leave and three new ones arrive. Their numbers belong to no real paper.
  function livingFor(day) {
    var k = (+day.slice(0, 4) - 2026) * 12 + (+day.slice(5, 7) - 1), works = [];
    for (var j = k * NEW_EACH_MONTH; j < k * NEW_EACH_MONTH + 30; j++) {
      works.push({pmid: String(990000000 + j), doi: '10.5555/now.' + j, t: 'Invented recent work ' + j, fa: 'Invented', year: 2026 + Math.floor(j / 36),
        j: 'J Invent Stud', cited_by: 4 + ((j * 7919) % 23)});
    }
    return {builds_on_now: {made: day.slice(0, 8) + '01', works: works}};
  }

  // ------------------------------------------------------------------------------------
  // The invented stream of papers
  // ------------------------------------------------------------------------------------

  function makeStream(first, last, rand) {
    var byDay = {}, byId = {}, n = 0, made = 0, weeks = 0, ran = {}, day, i;
    for (day = first; day <= last; day = add(day, 1)) { ran[day] = rand() > 0.08; }     // some days GitHub runs nothing
    function file(paper, wanted) {
      var d = wanted;
      while (!ran[d] && d < last) { d = add(d, 1); }                                  // filed by the next run
      paper.day = d;
      paper.d = add(d, -Math.floor(rand() * 4));                                      // online up to three days earlier
      (byDay[d] = byDay[d] || []).push(paper);
      byId[paper.id] = paper;
    }
    function paper(group) {
      n++;
      var by = [group], g = {};
      if (rand() < 0.3) { var other = GROUPS[Math.floor(rand() * GROUPS.length)]; if (other !== group) { by.push(other); } }
      by.forEach(function (b) { g[b] = Math.round(rand() * 80) / 10; });
      return {id: '10.5555/sim.' + n, pmid: String(900000000 + n), t: 'Invented paper ' + n, fa: 'Invented', la: 'Author',
        j: 'J Invent Stud', src: 'pubmed', by: by, g: g};
    }
    function card(group, mon) {
      var p = paper(group);
      var m = (group === 'focus' ? 1 : 0) + rand() * 2.5;
      p.card = group;
      p.m = rand() < 0.3 ? Math.round(m * 2) / 2 : Math.round(m * 100) / 100;        // some equal margins, as in real life
      p.list = true;
      if (group === 'focus' && rand() < 0.35) {
        p.cl = [classicPmids[Math.floor(rand() * classicPmids.length)]];
        if (rand() < 0.4) { p.cl.push(classicPmids[Math.floor(rand() * classicPmids.length)]); }
      }
      file(p, add(mon, Math.min(6, Math.floor(rand() * 7.6))));
      made++;
    }
    for (var mon = monday(first); mon <= last; mon = add(mon, 7)) {
      weeks++;
      var focus = 8 + Math.floor(rand() * 5);                                         // 8 to 12: ten places a week
      for (i = 0; i < focus; i++) { card('focus', mon); }
      FIELDS.forEach(function (field) {                                               // one place a week each
        var k = rand() < 0.15 ? 0 : (rand() < 0.15 ? 2 : 1);
        for (var c = 0; c < k; c++) { card(field, mon); }
        var others = 6 + Math.floor(rand() * 7);                                      // titles that are not cards
        for (var o = 0; o < others; o++) {
          var p = paper(field);
          if (rand() < 0.05) { p.x = 'protocol'; }                                    // shut out: never shown
          file(p, add(mon, Math.floor(rand() * 7)));
        }
      });
      var leading = 1 + Math.floor(rand() * 3);                                       // 1 to 3 (the quota is 4, with overlap)
      for (i = 0; i < leading; i++) { card('leading', mon); }
    }
    function between(from, to, cardsOnly) {
      var out = [];
      for (var d = from; d <= to; d = add(d, 1)) {
        (byDay[d] || []).forEach(function (p) { if (!cardsOnly || p.card) { out.push(p); } });
      }
      return out;
    }
    return {
      byId: byId, made: made, weeks: weeks,
      cards: function (from, to) { return between(from, to, true); },
      papers: function (from, to) { return between(from, to, false); }
    };
  }

  // ------------------------------------------------------------------------------------
  // The reader's habits
  // ------------------------------------------------------------------------------------

  // What kind of reader she is on a given day.
  function habit(day) {
    var year = +day.slice(0, 4);
    if (year === SUNDAY_YEAR) { return 'sundays'; }
    var n = diff(day, year + '-01-01');
    var gone = 120 + ((year * 37) % 150);                 // the seven weeks away start on a different date each year
    if (n >= gone && n < gone + 49) { return 'away'; }
    if (n < 75) { return 'daily'; }                       // January to mid-March: nearly every day
    return 'twice';                                       // otherwise: about twice a week
  }
  // How many times she opens the page on a day: 0, 1 or 2.
  function looksOn(day, rand) {
    var h = habit(day), w = weekday(day);
    if (h === 'away') { return 0; }
    if (h === 'sundays') { return w === 0 && rand() < 0.96 ? 1 : 0; }
    if (h === 'daily') { return rand() < 0.93 ? (rand() < 0.15 ? 2 : 1) : 0; }
    if (w === 2 || w === 5) { return rand() < 0.85 ? 1 : 0; }                         // Tuesdays and Fridays
    return rand() < 0.04 ? 1 : 0;
  }
  // The chance that she answers the waiting classic with "I've read it" on one visit.
  var READS = {daily: 0.3, twice: 0.55, sundays: 0.8};

  // ------------------------------------------------------------------------------------
  // One reader: her device's memory, and the page's side of each visit
  // ------------------------------------------------------------------------------------

  function newReader(name) {
    return {
      name: name,
      seen: {},              // card id -> the day it was seen
      visit: null,           // {last, first}
      fixed: null,           // what was chosen on the last visit day
      kept: [],              // newest first: {paper: {id, cl}, when}
      classic: {},           // pmid -> {state, when}
      weekly: null,          // the classic that is waiting: {pmid, why, since, read}
      memory: {},            // pmid -> {step, due, ignored, shown, opened}
      memoryOff: false,
      question: 'Q2',
      living: null,
      stats: {visits: 0, visitDays: 0, ordinary: 0, returns: 0, backs: 0, largestDay: 0, largestReturn: 0, largestBack: 0,
        cardsSeen: 0, longestAway: 0, classicsRead: 0, classicsKnown: 0, classicsLater: 0, fromNow: 0, asked: 0, noClassic: 0,
        firstNoClassic: '', weeklyDone: '', classicsDone: '', memoryShown: 0, memoryAnswered: 0, memoryHid: 0, shelfPicks: 0, shelfTimePicks: 0}
    };
  }

  // ---- Today: the same steps as js/today.js ----

  function drawToday(S, stream, today) {
    var visit = S.visit;
    var lastVisit = visit && visit.last < today ? visit.last : null;
    var fixed = S.fixed ? copy(S.fixed) : null;
    var fixedToday = !!(fixed && fixed.day === today);
    var awayByDays = !!lastVisit && diff(today, lastVisit) > AWAY_MORE_THAN;
    var isAway = !fixedToday && (typeof pick.away === 'function' ? !!pick.away(today, lastVisit) : awayByDays);
    var carried = fixed && fixed.back && fixed.back.day && diff(today, fixed.back.day) <= 7 ? fixed.back.since : null;
    var poolFrom = isAway ? lastVisit : (carried || (fixedToday && fixed.mode === 'return' ? fixed.since : null));
    var limit = add(today, -730);
    if (poolFrom && poolFrom < limit) { poolFrom = limit; }
    var cards = stream.cards(add(today, -6), today);
    var pool = poolFrom ? stream.cards(poolFrom, today) : [];
    var seenBefore = copy(S.seen);
    var choice = pick.today({cards: cards, seen: copy(S.seen), today: today, fixed: fixed, lastVisit: lastVisit, returnPool: pool});

    var okShape = !!choice && (choice.mode === 'day' || choice.mode === 'return') && Array.isArray(choice.ids);
    if (!check(C.real, okShape, function () { return today + ': the answer was ' + JSON.stringify(choice); })) { return null; }
    var ids = choice.ids.map(String);
    noCounts('RD.pick.today(...)', choice);
    check(C.real, unique(ids) && ids.every(function (id) { return stream.byId[id] && stream.byId[id].card; }),
      function () { return today + ': ' + JSON.stringify(ids); });

    function unseen(p) { return !seenBefore[p.id]; }
    function margin(id) { return Number(stream.byId[id].m) || 0; }
    var live = fixed && fixed.back && Array.isArray(fixed.back.ids) && fixed.back.day ? fixed.back : null;
    var liveAge = live ? diff(today, live.day) : 99;

    if (fixedToday) {
      // A second look on the same day: the same list, in the same order. A short ordinary list may have grown.
      var same = choice.mode === fixed.mode && ids.length >= fixed.ids.length &&
        fixed.ids.every(function (id, i) { return ids[i] === id; }) && (fixed.mode !== 'return' || ids.length === fixed.ids.length);
      check(C.fixed, same, function () { return today + ': first ' + JSON.stringify(fixed.ids) + ', then ' + JSON.stringify(ids); });
      ids.slice(fixed.ids.length).forEach(function (id) {
        check(C.seen, !seenBefore[id], today + ': ' + id + ' was added to the day\'s list although it was seen on ' + seenBefore[id]);
      });
    } else {
      check(C.seen, ids.every(function (id) { return !seenBefore[id]; }), function () {
        var again = ids.filter(function (id) { return seenBefore[id]; })[0];
        return today + ': ' + again + ' was seen on ' + seenBefore[again] + ' and is listed again';
      });
      check(C.when, (choice.mode === 'return') === awayByDays, function () {
        return today + ': last visit ' + lastVisit + ', and the list was of the kind "' + choice.mode + '"';
      });
      if (!visit) { check(C.first, choice.mode === 'day' && ids.length <= MOST_A_DAY, today + ': ' + choice.mode + ', ' + ids.length + ' cards'); }
    }

    if (choice.mode === 'day') {
      S.stats.ordinary++;
      S.stats.largestDay = Math.max(S.stats.largestDay, ids.length);
      check(C.day5, ids.length <= MOST_A_DAY, today + ': ' + ids.length + ' cards');
      if (!fixedToday) {
        // What must be considered: unseen cards of the last seven days, and what was left of a long list made in the last six days.
        var must = cards.filter(unseen), mustIds = {}, mayIds = {};
        must.forEach(function (p) { mustIds[p.id] = true; });
        if (live) {
          live.ids.forEach(function (id) {
            if (seenBefore[id] || !stream.byId[id]) { return; }
            mayIds[id] = true;
            if (liveAge >= 1 && liveAge <= 6 && !mustIds[id]) { mustIds[id] = true; must.push(stream.byId[id]); }
          });
        }
        var chosen = {};
        ids.forEach(function (id) { chosen[id] = true; });
        var allowed = ids.every(function (id) { return mustIds[id] || mayIds[id]; });
        var enough = ids.length === Math.min(MOST_A_DAY, must.length) || (ids.length <= MOST_A_DAY && ids.length > must.length);
        var worstChosen = ids.length ? Math.min.apply(null, ids.map(margin)) : Infinity;
        var bestLeftOut = Math.max.apply(null, [-Infinity].concat(must.filter(function (p) { return !chosen[p.id]; }).map(function (p) { return Number(p.m) || 0; })));
        var inOrder = ids.every(function (id, i) { return i === 0 || margin(ids[i - 1]) >= margin(id); });
        check(C.best, allowed && enough && bestLeftOut <= worstChosen && inOrder, function () {
          return today + ': chose ' + JSON.stringify(ids.map(function (id) { return id + ' (' + margin(id) + ')'; })) + ' from ' + must.length +
            ' unseen; the best one left out had ' + bestLeftOut;
        });
        if (live && liveAge >= 1 && liveAge <= 6) {
          var leftOver = live.ids.filter(function (id) { return !seenBefore[id] && stream.byId[id]; });
          if (leftOver.length) {
            // They compete: if the day's list has room, none of them is left out; if it is full, none left out beats one that got in.
            var out = leftOver.filter(function (id) { return !chosen[id]; });
            check(C.left, out.every(function (id) { return ids.length >= MOST_A_DAY && margin(id) <= worstChosen; }), function () {
              return today + ': the long list of ' + live.day + ' left ' + JSON.stringify(leftOver) + '; today shows ' + JSON.stringify(ids);
            });
          }
        }
      }
    } else {
      S.stats.returns += fixedToday ? 0 : 1;
      S.stats.largestReturn = Math.max(S.stats.largestReturn, ids.length);
      check(C.ret15, ids.length <= MOST_ON_RETURN, today + ': ' + ids.length + ' cards');
      if (!fixedToday) {
        // The list covers the whole absence, at most two years. It may reach further back than
        // the last visit (an ordinary day covers seven days), but it must say truly how far.
        var mustReach = lastVisit < limit ? limit : lastVisit;
        var since = String(choice.since || '');
        var sinceOk = /^\d{4}-\d{2}-\d{2}$/.test(since) && since <= mustReach && since >= limit;
        check(C.since, sinceOk && ids.every(function (id) { return stream.byId[id].day >= since; }), function () {
          return today + ': last visit ' + lastVisit + ', the list says it goes back to ' + choice.since;
        });
        if (sinceOk) {
          var gap = stream.cards(since, today).filter(unseen);
          var groupsThere = {}, groupsShown = {};
          gap.forEach(function (p) { groupsThere[p.card] = true; });
          ids.forEach(function (id) { groupsShown[stream.byId[id].card] = true; });
          check(C.spread, ids.length === Math.min(MOST_ON_RETURN, gap.length) &&
            FIELDS.concat(['leading']).every(function (group) { return !groupsThere[group] || groupsShown[group]; }), function () {
            return today + ': ' + gap.length + ' unseen cards since ' + since + '; shown ' + ids.length + ' from ' + Object.keys(groupsShown).join(', ');
          });
        }
      }
    }

    // The page writes the choice and the visit down, as text.
    S.fixed = copy({day: today, ids: choice.ids, mode: choice.mode, since: choice.since === undefined ? null : choice.since, back: choice.back || null});
    S.visit = {last: today, first: (visit && visit.first) || today};
    return {ids: ids, mode: choice.mode, away: isAway, papers: stream.papers(add(today, -6), today)};
  }

  // ---- the six fields ----

  function drawFields(S, shown, today) {
    var hadCard = {};
    Object.keys(S.seen).forEach(function (id) { hadCard[id] = true; });
    shown.ids.forEach(function (id) { hadCard[id] = true; });
    var papers = shown.papers, byId = {};
    papers.forEach(function (p) { byId[p.id] = p; });
    var got = pick.fields({papers: papers, hadCard: copy(hadCard), today: today});
    noCounts('RD.pick.fields(...)', got);
    var ok = !!got && typeof got === 'object', fine = true, bestOk = true, why = '';
    FIELDS.forEach(function (field) {
      var list = ok && Array.isArray(got[field]) ? got[field].map(String) : null;
      if (!list) { fine = false; why = why || field + ' is missing'; return; }
      var open = papers.filter(function (p) { return typeof p.g[field] === 'number' && !p.x && !hadCard[p.id]; });
      list.forEach(function (id) {
        var p = byId[id];
        if (!p || typeof p.g[field] !== 'number' || p.x || hadCard[id]) { fine = false; why = why || field + ': ' + id + ' does not belong'; }
      });
      if (list.length > 3 || !unique(list)) { fine = false; why = why || field + ': ' + JSON.stringify(list); }
      if (!fine) { return; }
      // The newest among the best eight. Equal points make "the eighth" a matter of taste, so:
      // every title shown has at least the points of the eighth best, and no paper that is
      // surely among the eight and newer than the oldest title shown was left out.
      var points = open.map(function (p) { return p.g[field]; }).sort(function (a, b) { return b - a; });
      var eighth = points.length >= 8 ? points[7] : -Infinity;
      var oldest = list.length ? list.map(function (id) { return byId[id].d; }).sort()[0] : '';
      var shownSet = {};
      list.forEach(function (id) { shownSet[id] = true; });
      if (list.length !== Math.min(3, open.length) || !list.every(function (id) { return byId[id].g[field] >= eighth; }) ||
          open.some(function (p) { return p.g[field] > eighth && !shownSet[p.id] && p.d > oldest; })) {
        bestOk = false;
        why = why || field + ': ' + JSON.stringify(list) + ' of ' + open.length + ' open papers';
      }
    });
    check(C.fields, ok && fine, function () { return today + ': ' + why; });
    if (ok && fine) { check(C.fieldsBest, bestOk, function () { return today + ': ' + why; }); }
  }

  // ---- "the best of the last N days" ----

  function drawBack(S, stream, today, days) {
    var seenBefore = copy(S.seen);
    var got = pick.back({cards: stream.cards(add(today, -days), today), seen: copy(S.seen), today: today, days: days});
    noCounts('RD.pick.back(...)', got);
    if (!check(C.back15, !!got && Array.isArray(got.ids) && got.ids.length <= MOST_ON_RETURN,
      function () { return today + ', ' + days + ' days: ' + JSON.stringify(got && got.ids && got.ids.length); })) { return []; }
    var ids = got.ids.map(String);
    S.stats.backs++;
    S.stats.largestBack = Math.max(S.stats.largestBack, ids.length);
    check(C.real, unique(ids) && ids.every(function (id) { return stream.byId[id] && stream.byId[id].card; }), today + ': ' + JSON.stringify(ids));
    check(C.seen, ids.every(function (id) { return !seenBefore[id]; }), function () {
      return today + ': "the best of the last ' + days + ' days" lists a card that was seen before';
    });
    check(C.since, got.since === add(today, -days) && ids.every(function (id) { return stream.byId[id].day >= got.since; }),
      function () { return today + ', ' + days + ' days: it says it goes back to ' + got.since; });
    return ids;
  }

  // ---- the lists of the week ----

  function drawWeek(stream, today) {
    var mon = monday(today), papers = stream.papers(mon, add(mon, 6)), byId = {};
    papers.forEach(function (p) { byId[p.id] = p; });
    var got = pick.weekLists({papers: papers, monday: mon});
    noCounts('RD.pick.weekLists(...)', got);
    var ok = !!got && Array.isArray(got.cards) && got.cards.every(function (id) { return byId[id] && byId[id].card; }) && unique(got.cards.map(String)) &&
      got.cards.length === papers.filter(function (p) { return p.card; }).length;
    GROUPS.forEach(function (group) {
      var list = ok && Array.isArray(got[group]) ? got[group] : null;
      if (!list || list.length > (group === 'focus' ? 10 : 8) ||
          !list.every(function (id) { return byId[id] && typeof byId[id].g[group] === 'number' && !byId[id].x && !byId[id].card; })) { ok = false; }
    });
    check(C.week, ok, function () { return 'week of ' + mon + ': ' + JSON.stringify(got).slice(0, 300); });
  }

  // ---- this week's classic: the same steps as js/classics.js ----

  function classicStates(S) {
    var out = {};
    Object.keys(S.classic).forEach(function (pmid) { var e = S.classic[pmid]; if (e && e.state) { out[pmid] = {state: e.state, when: e.when}; } });
    return out;
  }
  function nowWorks(S) { return (S.living && S.living.builds_on_now && S.living.builds_on_now.works) || []; }
  function workKnown(S, pmid) {
    return !!classicByPmid[pmid] || nowWorks(S).some(function (w) { return String(w.pmid) === pmid; });
  }
  function stateOf(S, pmid) { var e = S.classic[pmid]; return e && e.state ? e.state : ''; }
  function isOpen(S, w) { var s = stateOf(S, w.pmid); return s !== 'read' && s !== 'known'; }

  // Asks the rules for the next classic, and checks the answer against BUILD_PROMPT section 7.
  // mustHave: true for the reader whose classics must never run out.
  function askClassic(S, today, mustHave, justPutOff) {
    var state = classicStates(S);
    var got = pick.classic({works: copy(classics), state: copy(state), kept: copy(S.kept), today: today,
      firstUse: (S.visit && S.visit.first) || today, question: S.question, living: copy(S.living)});
    S.stats.asked++;
    noCounts('RD.pick.classic(...)', got);

    var openClassics = classics.filter(function (w) { return isOpen(S, w); });
    var openNow = nowWorks(S).filter(function (w) { return !classicByPmid[String(w.pmid)] && isOpen(S, {pmid: String(w.pmid)}); });
    if (!got || !got.pmid) {
      if (!S.stats.firstNoClassic) { S.stats.firstNoClassic = today; }
      S.stats.noClassic++;
      if (mustHave) { check(C.classicAlways, false, today + ': no classic was offered (' + openClassics.length + ' classics and ' + openNow.length + ' recent works were still open)'); }
      // Even for the keenest reader, "nothing" is right only when nothing is left.
      check(C.classicOrder, openClassics.length === 0 && openNow.length === 0,
        today + ': nothing was offered although ' + openClassics.length + ' classics and ' + openNow.length + ' recent works were open');
      return null;
    }
    if (mustHave) { check(C.classicAlways, true); }
    var pmid = String(got.pmid), w = classicByPmid[pmid];
    check(C.classicGone, stateOf(S, pmid) !== 'read' && stateOf(S, pmid) !== 'known' && workKnown(S, pmid),
      today + ': ' + pmid + ' was offered; its state is "' + stateOf(S, pmid) + '"');
    check(C.classicWhy, typeof got.why === 'string' && got.why.trim().length > 3, today + ': ' + JSON.stringify(got));

    // Classics cited by a paper kept in the last 30 days.
    var from = add(today, -30), citedOpen = {}, citedFresh = 0;
    S.kept.forEach(function (k) {
      if (k.when >= from && k.when <= today && k.paper && Array.isArray(k.paper.cl)) {
        k.paper.cl.forEach(function (c) {
          c = String(c);
          if (classicByPmid[c] && isOpen(S, classicByPmid[c])) { citedOpen[c] = true; if (!stateOf(S, c)) { citedFresh++; } }
        });
      }
    });
    // For the order of the three stages, a work put off today does not count as open:
    // "Not now" must bring another work, even one from the next stage.
    function putOffToday(x) { var e = S.classic[x.pmid]; return !!e && e.state === 'notnow' && e.when === today; }
    var stillOpen = openClassics.filter(function (x) { return !putOffToday(x); });
    var weeklyOpen = openClassics.filter(function (x) { return x.weekly; });
    var weeklyStillOpen = stillOpen.filter(function (x) { return x.weekly; });
    var shelfOpen = weeklyOpen.filter(isShelf);
    if (shelfOpen.length && weeklyOpen.length > shelfOpen.length) {      // both a shelf and a question still have weekly works
      S.stats.shelfTimePicks++;
      if (w && isShelf(w)) { S.stats.shelfPicks++; }
    }
    if (citedFresh) {
      // A shelf work may take the fourth week; otherwise it must be one of the cited ones.
      check(C.classicKept, citedOpen[pmid] || (w && isShelf(w)), today + ': ' + pmid + ' was offered, but a kept paper cites ' + Object.keys(citedOpen).join(', '));
    } else if (w && w.weekly && !isShelf(w)) {
      var inQuestion = weeklyOpen.filter(function (x) { return x.home === S.question && !stateOf(S, x.pmid); });
      if (inQuestion.length) {
        var firstOrder = Math.min.apply(null, inQuestion.map(function (x) { return x.order; }));
        check(C.classicQuestion, w.home === S.question && w.order === firstOrder,
          today + ': working through ' + S.question + ', offered ' + pmid + ' (' + w.home + ', number ' + w.order + '); the next there is number ' + firstOrder);
      }
    }
    // The three stages, in order. (A work a kept paper cites may come early: that is the rule above.)
    if (w && !w.weekly && !citedOpen[pmid]) {
      check(C.classicOrder, weeklyStillOpen.length === 0, today + ': further reading (' + pmid + ') was offered while ' + weeklyStillOpen.length + ' weekly works were open');
    } else if (!w) {
      check(C.classicOrder, stillOpen.length === 0, function () {
        return today + ': a recent work (' + pmid + ') was offered while ' + stillOpen.length + ' classics were open: ' +
          stillOpen.slice(0, 3).map(function (x) { return x.pmid + ' (' + x.home + (x.weekly ? ', weekly' : ', further reading') + ', "' + stateOf(S, x.pmid) + '")'; }).join(', ');
      });
    } else {
      check(C.classicOrder, true);
    }
    if (justPutOff) {
      var others = openClassics.length + openNow.length - 1;
      check(C.classicLater, pmid !== justPutOff || others <= 0,
        today + ': "Not now" on ' + justPutOff + ', and it was offered again at once (' + others + ' others were open)');
    }
    if (!S.stats.weeklyDone && weeklyOpen.length === 0) { S.stats.weeklyDone = today; }
    if (!S.stats.classicsDone && openClassics.length === 0) { S.stats.classicsDone = today; }
    return {pmid: pmid, why: String(got.why || '')};
  }

  // The classic to show today: the one that is waiting, or a new one.
  // Returns {pmid}, {done: pmid} while waiting for Monday, or null.
  function currentClassic(S, today, mustHave, justPutOff) {
    var cur = S.weekly;
    if (cur && cur.pmid && workKnown(S, cur.pmid)) {
      if (cur.read) {
        if (monday(today) <= cur.read) { return {done: cur.pmid}; }
      } else {
        var st = stateOf(S, cur.pmid);
        if (!st || st === 'notnow') { return {pmid: cur.pmid, waited: true}; }
      }
    }
    var got = askClassic(S, today, mustHave, justPutOff);
    if (!got) { return null; }
    S.weekly = {pmid: got.pmid, why: got.why, since: today};
    return {pmid: got.pmid};
  }

  function answerClassic(S, pmid, what, today) {
    S.classic[pmid] = {state: what, when: today};
    if (what === 'read') {
      S.kept.unshift({paper: {id: 'pmid:' + pmid, pmid: pmid}, when: today});          // a classic that was read joins Kept
      var w = classicByPmid[pmid];
      if (w && w.guide && !(S.memory[pmid] && S.memory[pmid].due)) { S.memory[pmid] = {step: 0, due: add(today, GAPS[0]), ignored: 0}; }
      S.weekly = {pmid: pmid, why: S.weekly ? S.weekly.why : '', since: S.weekly ? S.weekly.since : today, read: today};
      S.stats.classicsRead++;
      if (!w) { S.stats.fromNow++; }
    } else {
      S.weekly = {pmid: '', why: '', since: today};
      if (what === 'known') { S.stats.classicsKnown++; } else { S.stats.classicsLater++; }
    }
  }

  // One visit to the classic. chance: how likely "I've read it" is on this visit.
  function visitClassic(S, today, rand, chance, mustHave, waitingBefore) {
    var cur = currentClassic(S, today, mustHave, '');
    if (waitingBefore !== undefined && waitingBefore !== null) {
      // She was away for more than three days. What was waiting when she left must be what she finds.
      check(C.classicWaits, !!cur && cur.pmid === waitingBefore, today + ': ' + waitingBefore + ' was waiting before the absence; now ' + JSON.stringify(cur));
    }
    for (var turns = 0; cur && cur.pmid && turns < 4; turns++) {
      var r = rand();
      if (r < chance) { answerClassic(S, cur.pmid, 'read', today); return; }            // the next one comes on Monday
      if (r < chance + 0.04) {
        var putOff = cur.pmid;
        answerClassic(S, putOff, 'notnow', today);
        cur = currentClassic(S, today, mustHave, putOff);                               // the next one comes at once
      } else if (r < chance + 0.07) {
        answerClassic(S, cur.pmid, 'known', today);
        cur = currentClassic(S, today, mustHave, '');
      } else {
        return;                                                                         // she leaves it for another day
      }
    }
  }

  // ---- the memory question: the same steps as js/classics.js ----

  function visitMemory(S, today, rand, opens) {
    var states = {}, ignored = 0, dueNow = [];
    Object.keys(S.memory).forEach(function (pmid) {
      var e = S.memory[pmid];
      if (e && e.due && classicByPmid[pmid] && classicByPmid[pmid].guide) {
        states[pmid] = {step: Number(e.step) || 0, due: e.due, ignored: Number(e.ignored) || 0};
        ignored += Number(e.ignored) > 0 ? Number(e.ignored) : 0;
        if (e.due <= today) { dueNow.push(e.due + ' ' + pmid); }
      }
    });
    dueNow.sort();
    var got = pick.memory({state: copy(states), today: today});
    noCounts('RD.pick.memory(...)', got);
    var one = got === null || got === undefined || (typeof got === 'object' && !Array.isArray(got) && typeof got.pmid === 'string');
    var due = !got || (states[got.pmid] && states[got.pmid].due <= today);
    check(C.memoryOne, one && due, function () { return today + ': ' + JSON.stringify(got); });
    if (ignored >= 10) {
      check(C.memoryHides, !got, today + ': ' + ignored + ' days left closed, and a question was still asked');
    } else if (dueNow.length) {
      check(C.memoryAsked, !!got && got.pmid && states[got.pmid] && states[got.pmid].due === dueNow[0].slice(0, 10), function () {
        return today + ': due ' + JSON.stringify(dueNow.slice(0, 3)) + ', asked ' + JSON.stringify(got);
      });
    }
    if (S.memoryOff || ignored >= 10 || !got || !got.pmid || !one || !due) { return; }

    var pmid = got.pmid, e = S.memory[pmid];
    if (e.shown !== today) {                               // a new day: count yesterday's closed line
      var count = Number(e.ignored) || 0;
      if (e.shown && e.opened !== e.shown) { count += 1; }
      e = S.memory[pmid] = {step: Number(e.step) || 0, due: e.due, ignored: count, shown: today, opened: e.opened || ''};
      if (count >= 10) { e.shown = ''; S.memoryOff = true; S.stats.memoryHid++; return; }
    }
    S.stats.memoryShown++;
    if (rand() >= opens) { return; }                       // she leaves the line closed
    var step = Number(e.step) || 0, right = rand() < 0.8;
    if (right && step >= GAPS.length - 1) {
      S.memory[pmid] = {step: GAPS.length, due: '', ignored: 0};
    } else {
      step = right ? step + 1 : Math.max(0, step - 1);
      S.memory[pmid] = {step: step, due: add(today, GAPS[step]), ignored: 0};
    }
    S.stats.memoryAnswered++;
  }
  function memoryBackOn(S) {                               // the tick box on the Classics screen
    Object.keys(S.memory).forEach(function (pmid) {
      var e = S.memory[pmid];
      if (e && e.due && (Number(e.ignored) || e.shown)) { S.memory[pmid] = {step: Number(e.step) || 0, due: e.due, ignored: 0}; }
    });
    S.memoryOff = false;
  }

  // ------------------------------------------------------------------------------------
  // The main run: the irregular reader
  // ------------------------------------------------------------------------------------

  function irregularReader() {
    var rand = makeRandom(SEED);
    var stream = makeStream(add(START, -35), END, rand);
    var S = newReader('irregular');
    var otherQuestion = questionIds.filter(function (q) { return q !== 'Q2'; })[3] || questionIds[0] || 'Q2';
    var ignoreFrom = '2032-03-01', ignoreTo = '2033-01-10';          // a spell in which she never opens the memory line

    for (var day = START; day <= END; day = add(day, 1)) {
      if (!S.living || day.slice(8) === '01') { S.living = livingFor(day); }           // the job's monthly list
      if (day >= '2029-01-01') { S.question = otherQuestion; }                         // she moves on to another question
      if (day === ignoreTo && S.memoryOff) { memoryBackOn(S); }
      var looks = looksOn(day, rand);
      for (var look = 0; look < looks; look++) {
        var h = habit(day);
        var lastVisit = S.visit ? S.visit.last : null;
        var awayDays = lastVisit ? diff(day, lastVisit) : 0;
        var waiting = null;
        if (look === 0 && awayDays > AWAY_MORE_THAN && S.weekly && S.weekly.pmid && !S.weekly.read && workKnown(S, S.weekly.pmid)) {
          waiting = S.weekly.pmid;
        }
        S.stats.visits++;
        if (look === 0) { S.stats.visitDays++; S.stats.longestAway = Math.max(S.stats.longestAway, awayDays); }

        var shown = drawToday(S, stream, day);
        if (!shown) { continue; }
        drawFields(S, shown, day);

        // She reads down the list: all of it, or she stops somewhere.
        var all = rand() < (shown.mode === 'return' ? 0.35 : 0.65);
        var reach = all ? shown.ids.length : Math.floor(rand() * (shown.ids.length + 1));
        shown.ids.slice(0, reach).forEach(function (id) {
          if (!S.seen[id]) { S.seen[id] = day; S.stats.cardsSeen++; }
          if (rand() < 0.08) { S.kept.unshift({paper: {id: id, cl: (stream.byId[id].cl || []).slice()}, when: day}); }
        });

        // Now and then she asks for "the best of the last N days", mostly after the long absence.
        if (rand() < (awayDays > 40 ? 0.6 : 0.02)) {
          var span = [14, 60, 180, 365][Math.floor(rand() * 4)];
          var more = drawBack(S, stream, day, span);
          more.slice(0, Math.floor(rand() * (more.length + 1))).forEach(function (id) {
            if (!S.seen[id]) { S.seen[id] = day; S.stats.cardsSeen++; }
          });
        }
        if (rand() < 0.1) { drawWeek(stream, day); }

        visitClassic(S, day, rand, READS[h] || 0.5, true, waiting);
        visitMemory(S, day, rand, day >= ignoreFrom && day < ignoreTo ? 0 : 0.75);
      }
    }
    return {S: S, stream: stream};
  }

  // ------------------------------------------------------------------------------------
  // A second reader, for information: the keenest the page allows
  // ------------------------------------------------------------------------------------
  // She reads one classic every single week for eight years and never misses one. Her run
  // exercises all three stages for certain. Whether the supply lasts her to the end is
  // reported but is not part of the verdict: it depends on how fast the invented monthly list
  // turns over, which nobody knows yet.

  function keenestReader() {
    var rand = makeRandom(SEED + 1);
    var S = newReader('keenest');
    S.visit = {last: START, first: START};
    for (var day = monday(add(START, 6)); day <= END; day = add(day, 7)) {
      if (!S.living || S.living.builds_on_now.made.slice(0, 7) !== day.slice(0, 7)) { S.living = livingFor(day); }
      S.visit.last = day;
      visitClassic(S, day, rand, 0.93, false, undefined);
    }
    return S;
  }

  // ------------------------------------------------------------------------------------
  // Run, and report
  // ------------------------------------------------------------------------------------

  var main = null, keen = null, crash = '';
  try {
    main = irregularReader();
    keen = keenestReader();
  } catch (err) {
    crash = String(err && err.stack ? err.stack : err);
  }

  // "Every fourth week, one from the shelves": counted over the time in which both the shelves
  // and the questions still had weekly works, so that the rule had a choice to make.
  var notes = [];
  if (main) {
    var asks = main.S.stats.shelfTimePicks, fromShelves = main.S.stats.shelfPicks;
    if (!classics.some(function (w) { return w.weekly && isShelf(w); })) {
      delete checks[C.classicShelf];
      order.splice(order.indexOf(C.classicShelf), 1);
      notes.push('note  The list has no weekly works on the shelves, so "one in four from the shelves" was not tested.');
    } else if (asks >= 40) {
      check(C.classicShelf, fromShelves / asks >= 0.15 && fromShelves / asks <= 0.4,
        fromShelves + ' of the ' + asks + ' classics offered while both the shelves and the questions had weekly works came from the shelves');
    }
  }

  say('Attention: one reader\'s visits from ' + dayWords(START) + ' to ' + dayWords(END));
  say('The classics are the real list (' + classics.length + ' works, ' + weeklyCount + ' of them weekly, from ' + (DATA.classics_from || 'the site') + '). The papers and the reader are invented.');
  say('');
  if (main) {
    var st = main.S.stats, used = st.classicsRead + st.classicsKnown;
    var rows = [
      ['visits simulated', thousands(st.visits) + '  (on ' + thousands(st.visitDays) + ' days; longest absence ' + st.longestAway + ' days)'],
      ['cards made', thousands(main.stream.made) + '  (' + (Math.round(main.stream.made / main.stream.weeks * 10) / 10) + ' a week)'],
      ['cards the reader saw', thousands(st.cardsSeen)],
      ['ordinary days', thousands(st.ordinary) + '  largest list ' + st.largestDay + '  (limit ' + MOST_A_DAY + ')'],
      ['returns after more than 3 days', thousands(st.returns) + '  largest list ' + st.largestReturn + '  (limit ' + MOST_ON_RETURN + ')'],
      ['"best of the last N days" asked', thousands(st.backs) + '  largest list ' + st.largestBack + '  (limit ' + MOST_ON_RETURN + ')'],
      ['classics used', used + '  (' + st.classicsRead + ' read, ' + st.classicsKnown + ' "I know it"; ' + st.classicsLater + ' times "Not now")'],
      ['  weekly works finished', monthWords(st.weeklyDone)],
      ['  further reading finished', monthWords(st.classicsDone)],
      ['  from "builds on now"', String(st.fromNow)],
      ['  days with no classic to offer', String(st.noClassic)],
      ['memory questions', thousands(st.memoryShown) + ' shown, ' + thousands(st.memoryAnswered) + ' answered; hid itself ' + st.memoryHid + (st.memoryHid === 1 ? ' time' : ' times')]
    ];
    rows.forEach(function (row) { say('  ' + (row[0] + '                                   ').slice(0, 34) + row[1]); });
    say('');
  }
  if (keen) {
    var ks = keen.stats;
    say('For information, not part of the verdict: the keenest reader the page allows (a classic every week, none missed)');
    say('  uses ' + (ks.classicsRead + ks.classicsKnown) + ' works: the weekly works last until ' + monthWords(ks.weeklyDone) + ', the further reading until ' +
      monthWords(ks.classicsDone) + ', then ' + ks.fromNow + ' from "What your field builds on now".');
    say(ks.noClassic ? '  For her the page has no classic to offer in ' + ks.noClassic + ' weeks, the first in ' + monthWords(ks.firstNoClassic) +
        ' (with ' + NEW_EACH_MONTH + ' new works a month in the invented monthly list).'
      : '  For her too there is a classic in every week (with ' + NEW_EACH_MONTH + ' new works a month in the invented monthly list).');
    say('');
  }

  var failedChecks = 0;
  order.forEach(function (name) {
    var c = checks[name];
    if (c.failed || !c.times) {
      failedChecks++;
      say('FAIL  ' + name + (c.times ? '  (' + thousands(c.failed) + ' of ' + thousands(c.times) + ' times)' : '  (it was never put to the test)'));
      c.examples.forEach(function (example) { say('        ' + example); });
    } else {
      say('ok    ' + name + '  (' + thousands(c.times) + ' times)');
    }
  });
  notes.forEach(function (note) { say(note); });
  if (crash) {
    failedChecks++;
    say('FAIL  the simulation stopped: ' + crash);
  }
  say('');
  say(failedChecks ? 'FAIL  ' + failedChecks + ' of ' + order.length + ' checks failed' : 'PASS  all ' + order.length + ' checks held on every visit');
  finish(failedChecks > 0);
})();
