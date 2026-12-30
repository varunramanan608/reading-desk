/* Reading Desk: every rule for choosing what to show, in one place.

   Pure functions: nothing here touches the page, the device's memory or the clock. Everything
   is passed in, and the same input always gives the same answer, so the rules can be tested in
   any JavaScript engine (define "var RD = {}" first, then load this file).

   Nothing here scores a paper. The daily job has already given every paper its numbers:
     m    the margin of a card (how far it cleared its bar)
     g    {group: points}
     by   the searches that found it
     d    the date it went online
     day  the day the job first saw it
   These functions only put papers in order by those numbers and count places.

     RD.pick.today      the cards of the day, or the list after an absence
     RD.pick.back       the best of the last N days
     RD.pick.fields     three titles for each of the six fields
     RD.pick.weekLists  the lists of one week
     RD.pick.classic    which classic comes next
     RD.pick.memory     which memory question is due
*/
(function (root) {
  'use strict';

  // Works in the page (RD exists already) and in a test (RD is a plain variable or a global).
  var home = (typeof RD === 'object' && RD) ? RD : (root.RD = root.RD || {});

  var FIELDS = ['ephys', 'neuromod', 'neurosurgery', 'molecular', 'task', 'comp'];
  var GROUPS = ['focus'].concat(FIELDS, ['leading']);
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  var CARDS_A_DAY = 5;          // an ordinary day
  var CARDS_ON_RETURN = 15;     // after an absence: about 8 focus, one from each field, one leading
  var FOCUS_ON_RETURN = 8;
  var AWAY_AFTER_DAYS = 3;      // "more than three days away"
  var DAYS_ON_TODAY = 7;        // a card can be shown for seven days, then it lives in its week's list
  var LONGEST_RETURN = 730;     // a return list never reaches further back than two years

  // ---- days as text ("YYYY-MM-DD"); a day is never read by the clock ----

  function two(n) { return n < 10 ? '0' + n : String(n); }
  function dayOf(when) {                        // "2026-12-30" from a day or from a full time stamp
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(when || ''));
    return m ? m[0] : '';
  }
  function number(day) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(day || ''));
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN;
  }
  function addDays(day, n) {
    var d = new Date(number(day) + n * 86400000);
    return d.getUTCFullYear() + '-' + two(d.getUTCMonth() + 1) + '-' + two(d.getUTCDate());
  }
  function daysBetween(later, earlier) { return Math.round((number(later) - number(earlier)) / 86400000); }
  function mondayOf(day) {
    var ms = number(day);
    return addDays(day, -((new Date(ms).getUTCDay() + 6) % 7));
  }
  function shortDay(day) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(day || ''));
    return m ? (+m[3]) + ' ' + MONTHS[+m[2] - 1] : '';
  }

  // ---- putting papers in order ----

  function found(paper) { return paper.by && paper.by.length ? paper.by.length : 0; }
  function text(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

  // Cards: the largest margin first; among equals the one more searches found, then the newest.
  function byMargin(a, b) {
    return ((Number(b.m) || 0) - (Number(a.m) || 0)) || (found(b) - found(a)) ||
      text(String(b.d || ''), String(a.d || '')) || text(String(a.id), String(b.id));
  }
  // The same order the job uses for its bars: most points, then more searches, then the newest.
  function byPoints(group) {
    return function (a, b) {
      return ((Number(b.g[group]) || 0) - (Number(a.g[group]) || 0)) || (found(b) - found(a)) ||
        text(String(b.d || ''), String(a.d || '')) || text(String(a.id), String(b.id));
    };
  }
  function newestFirst(group) {
    return function (a, b) {
      return text(String(b.d || ''), String(a.d || '')) || byPoints(group)(a, b);
    };
  }

  function idsOf(papers) { return papers.map(function (p) { return p.id; }); }
  function asSet(list) {                        // accepts {id: anything} or [ids]
    var out = {};
    if (Array.isArray(list)) { list.forEach(function (id) { out[id] = true; }); return out; }
    return list || out;
  }
  function onePerId(papers) {
    var had = {}, out = [];
    papers.forEach(function (p) {
      if (p && p.id && !had[p.id]) { had[p.id] = true; out.push(p); }
    });
    return out;
  }
  function inGroup(paper, group) { return !!(paper.g && typeof paper.g[group] === 'number'); }

  // The list after an absence: up to 8 from the focus, one from each field, one from the leading
  // journals, and any places left over go to the best of the rest. Shown largest margin first.
  function bestOf(cards, most) {
    var sorted = cards.slice().sort(byMargin), taken = {}, out = [];
    function take(group, places) {
      sorted.forEach(function (p) {
        if (places > 0 && !taken[p.id] && p.card === group) { taken[p.id] = true; out.push(p); places--; }
      });
    }
    take('focus', FOCUS_ON_RETURN);
    FIELDS.forEach(function (group) { take(group, 1); });
    take('leading', 1);
    sorted.forEach(function (p) {
      if (out.length < most && !taken[p.id]) { taken[p.id] = true; out.push(p); }
    });
    return out.sort(byMargin).slice(0, most);
  }

  function away(today, lastVisit) {
    var last = dayOf(lastVisit);
    return !!last && daysBetween(today, last) > AWAY_AFTER_DAYS;
  }

  // The last return list stays in play for a week: what the reader did not reach competes
  // again on the following days, within the usual five.
  function liveReturn(fixed, today) {
    var back = fixed && fixed.back;
    if (!back || !Array.isArray(back.ids) || !dayOf(back.day)) { return null; }
    var age = daysBetween(today, back.day);
    return age >= 0 && age <= DAYS_ON_TODAY ? {day: back.day, since: back.since || null, ids: back.ids.slice()} : null;
  }

  // RD.pick.today({cards, seen, today, fixed, lastVisit, returnPool}) -> {mode, ids, since, back}
  //   cards       papers with a card from the last seven days (older ones are ignored)
  //   seen        {id: day} for every card already seen
  //   today       "YYYY-MM-DD" by the reader's clock
  //   fixed       what this function returned earlier (the page stores it with its day): {day, ids, mode, since, back}
  //   lastVisit   the day of the last visit before today, or nothing
  //   returnPool  papers with a card since the last visit, or since the last return list
  // mode "day": up to five. mode "return": up to fifteen for the whole absence; "since" is the day it reaches back to.
  // "back" remembers the last return list, so that the page can store it and hand it in again tomorrow.
  function today(o) {
    var day = dayOf(o.today), seen = o.seen || {}, fixed = o.fixed || null;
    var cards = o.cards || [], pool = o.returnPool || [];
    var back = liveReturn(fixed, day);
    var first = addDays(day, -(DAYS_ON_TODAY - 1));

    // Papers that may be one of today's five: unseen cards of the last seven days, and unseen
    // cards left over from the last return list.
    function candidates(not) {
      var left = back ? asSet(back.ids) : {};
      var recent = cards.filter(function (p) { return p && p.card && (!p.day || p.day >= first); });
      var carried = pool.filter(function (p) { return p && p.card && left[p.id]; });
      return onePerId(recent.concat(carried)).filter(function (p) { return !seen[p.id] && !not[p.id]; }).sort(byMargin);
    }

    // The choice is fixed for the day. A list that is still short may grow (the job can run
    // again during the day), but nothing already on it moves or leaves.
    if (fixed && fixed.day === day && Array.isArray(fixed.ids)) {
      // A list made on another device can hold cards that were seen on an earlier day, or be too long.
      var ids = fixed.ids.filter(function (id) { return !(typeof seen[id] === 'string' && seen[id] < day); })
        .slice(0, fixed.mode === 'return' ? CARDS_ON_RETURN : CARDS_A_DAY);
      if (fixed.mode !== 'return' && ids.length < CARDS_A_DAY) {
        ids = ids.concat(idsOf(candidates(asSet(ids)).slice(0, CARDS_A_DAY - ids.length)));
      }
      return {mode: fixed.mode === 'return' ? 'return' : 'day', ids: ids, since: fixed.since || null, back: back};
    }

    if (away(day, o.lastVisit)) {
      // The list reaches back to the last visit: never further than two years, and never less
      // far than the seven days an ordinary day covers.
      var since = dayOf(o.lastVisit);
      var limit = addDays(day, -LONGEST_RETURN);
      if (since < limit) { since = limit; }
      if (since > first) { since = first; }
      var gap = onePerId(pool.concat(cards)).filter(function (p) {
        return p.card && !seen[p.id] && (!p.day || p.day >= since);
      });
      var chosen = idsOf(bestOf(gap, CARDS_ON_RETURN));
      return {mode: 'return', ids: chosen, since: since, back: {day: day, since: since, ids: chosen}};
    }

    return {mode: 'day', ids: idsOf(candidates({}).slice(0, CARDS_A_DAY)), since: null, back: back};
  }

  // RD.pick.back({cards, seen, today, days}) -> {ids, since}
  // The best unseen cards of the last N days, chosen like a return list.
  function backList(o) {
    var days = Math.max(1, Math.round(Number(o.days) || 14));
    var since = addDays(dayOf(o.today), -days), seen = o.seen || {};
    var pool = onePerId(o.cards || []).filter(function (p) {
      return p.card && !seen[p.id] && (!p.day || p.day >= since);
    });
    return {ids: idsOf(bestOf(pool, CARDS_ON_RETURN)), since: since};
  }

  // RD.pick.fields({papers, hadCard, today}) -> {group: [ids]}
  // For each of the six fields: of its best eight papers of the last seven days that the reader
  // has not had as a card, the newest three.
  function fields(o) {
    var first = addDays(dayOf(o.today), -(DAYS_ON_TODAY - 1)), had = asSet(o.hadCard), out = {};
    FIELDS.forEach(function (group) {
      var best = (o.papers || []).filter(function (p) {
        return p && p.id && inGroup(p, group) && !p.x && !had[p.id] && (!p.day || p.day >= first);
      }).sort(byPoints(group)).slice(0, 8);
      out[group] = idsOf(best.sort(newestFirst(group)).slice(0, 3));
    });
    return out;
  }

  // RD.pick.weekLists({papers, monday}) -> {cards: [ids], focus: [ids], ephys: [ids], ... leading: [ids]}
  // The week's cards, largest margin first; then for each group the rest of its best papers of
  // the week (ten for the focus, eight for the others), without the ones that are cards.
  function weekLists(o) {
    var from = dayOf(o.monday), to = from ? addDays(from, 6) : '';
    var week = onePerId(o.papers || []).filter(function (p) {
      return !from || !p.day || (p.day >= from && p.day <= to);
    });
    var out = {cards: idsOf(week.filter(function (p) { return p.card; }).sort(byMargin))};
    GROUPS.forEach(function (group) {
      var best = week.filter(function (p) { return inGroup(p, group) && !p.x; })
        .sort(byPoints(group)).slice(0, group === 'focus' ? 10 : 8);
      out[group] = idsOf(best.filter(function (p) { return !p.card; }));
    });
    return out;
  }

  // RD.pick.classic({works, state, kept, today, firstUse, question, living}) -> {pmid, why, from} or null
  //   works     the classics: [{pmid, home, order, weekly, ...}]
  //   state     {pmid: {state: "read" | "notnow" | "known", when}}
  //   kept      the reader's kept papers: [{paper: {cl: [classic PubMed IDs it cites]}, when}]
  //   firstUse  the day the page was first used (it sets which weeks are "every fourth week")
  //   question  the question being worked through ("Q2" until the reader picks another)
  //   living    the job's living file (for "What your field builds on now")
  // Answers "which classic would be chosen today". The page writes the answer down and keeps
  // it until the reader has dealt with it, so this is asked only when a new one is due.
  // The order of the rules:
  //   every fourth week, the next work from the shelves;
  //   otherwise a classic cited by a paper kept in the last 30 days;
  //   failing that, the next in the question being worked through, then in the questions after it;
  //   when the weekly works run out: the shelves, the further reading, and at last the works the
  //   field cites most now.
  function classic(o) {
    var works = (o.works || []).filter(function (w) { return w && w.pmid; });
    var state = o.state || {}, day = dayOf(o.today);
    var question = String(o.question || 'Q2');
    var byPmid = {};
    works.forEach(function (w) { byPmid[String(w.pmid)] = w; });

    function stateOf(w) { var s = state[String(w.pmid)]; return s && s.state ? s : null; }
    function gone(w) { var s = stateOf(w); return !!s && (s.state === 'read' || s.state === 'known'); }
    // "Not now" today: it must not come straight back while anything else is open.
    function putOffToday(w) { var s = stateOf(w); return !!s && s.state === 'notnow' && dayOf(s.when) === day; }
    function isShelf(w) { return !/^Q\d+$/i.test(String(w.home || '')); }
    function order(w) { return Number(w.order) || 0; }
    function questionNumber(id) { var m = /(\d+)/.exec(String(id)); return m ? +m[1] : 0; }

    // The rules are tried twice. The first time, a work put off today is left out, so that
    // "Not now" always brings a different work when one is open anywhere. Only if nothing
    // else is left does the second try offer it again.
    function choose(skipToday) {
      // A queue: the works in reading order; one put off with "Not now" goes to the back.
      function queue(list) {
        var open = list.filter(function (w) { return !gone(w) && !(skipToday && putOffToday(w)); });
        var ready = open.filter(function (w) { return !stateOf(w); });
        var later = open.filter(function (w) { return !!stateOf(w); }).sort(function (a, b) {
          return text(String(stateOf(a).when || ''), String(stateOf(b).when || ''));
        });
        return ready.concat(later);
      }
      function inReadingOrder(a, b) { return (order(a) - order(b)) || text(String(a.home), String(b.home)) || text(String(a.pmid), String(b.pmid)); }

      var weekly = works.filter(function (w) { return w.weekly; });
      var shelfQueue = queue(weekly.filter(isShelf).sort(inReadingOrder));

      // 1. Every fourth week, one from the shelves.
      var start = dayOf(o.firstUse) || day;
      var week = Math.floor(daysBetween(mondayOf(day), mondayOf(start)) / 7);
      if (week >= 0 && week % 4 === 3 && shelfQueue.length) {
        return {pmid: String(shelfQueue[0].pmid), why: 'Every fourth week, one from the shelves.', from: 'shelf'};
      }

      // 2. One cited by a paper kept in the last 30 days (the newest such paper first).
      var since = addDays(day, -30);
      var recent = (o.kept || []).filter(function (k) {
        var when = k && dayOf(k.when);
        return when && when >= since && when <= day && k.paper && Array.isArray(k.paper.cl);
      }).sort(function (a, b) { return text(String(b.when), String(a.when)); });
      for (var i = 0; i < recent.length; i++) {
        var cited = recent[i].paper.cl.map(function (pmid) { return byPmid[String(pmid)]; }).filter(function (w) {
          return w && !stateOf(w);
        }).sort(function (a, b) { return ((b.weekly ? 1 : 0) - (a.weekly ? 1 : 0)) || inReadingOrder(a, b); });
        if (cited.length) {
          return {pmid: String(cited[0].pmid), why: 'A paper you kept on ' + shortDay(dayOf(recent[i].when)) + ' cites it.', from: 'kept'};
        }
      }

      // 3. The next in the question being worked through; then the questions after it, in order.
      var questions = [];
      weekly.forEach(function (w) {
        if (!isShelf(w) && questions.indexOf(String(w.home)) < 0) { questions.push(String(w.home)); }
      });
      questions.sort(function (a, b) { return questionNumber(a) - questionNumber(b); });
      var at = questions.indexOf(question);
      var turn = at < 0 ? questions : questions.slice(at).concat(questions.slice(0, at));
      if (at < 0 && question) { turn = [question].concat(turn); }
      for (var q = 0; q < turn.length; q++) {
        var line = queue(weekly.filter(function (w) { return String(w.home) === turn[q]; }).sort(inReadingOrder));
        if (line.length) {
          return {pmid: String(line[0].pmid), from: 'question',
            why: turn[q] === question ? 'Next in the question you are working through.' : 'Next in question ' + questionNumber(turn[q]) + '.'};
        }
      }

      // 4. The weekly works of the questions are done: the shelves, then the further reading.
      if (shelfQueue.length) {
        return {pmid: String(shelfQueue[0].pmid), why: 'Next on the shelves.', from: 'shelf'};
      }
      var further = queue(works.filter(function (w) { return !w.weekly; }).sort(function (a, b) {
        var an = turn.indexOf(String(a.home)), bn = turn.indexOf(String(b.home));
        return ((an < 0 ? 999 : an) - (bn < 0 ? 999 : bn)) || inReadingOrder(a, b);
      }));
      if (further.length) {
        return {pmid: String(further[0].pmid), why: 'The weekly list is finished. This is further reading.', from: 'further'};
      }

      // 5. What the field builds on now: the most cited first.
      var now = queue(((o.living && o.living.builds_on_now && o.living.builds_on_now.works) || []).filter(function (w) {
        return w && w.pmid;
      }).sort(function (a, b) { return (Number(b.cited_by) || 0) - (Number(a.cited_by) || 0); }));
      if (now.length) {
        return {pmid: String(now[0].pmid), why: 'Recent papers in your focus cite it often.', from: 'now'};
      }
      return null;
    }

    return choose(true) || choose(false);
  }

  // RD.pick.memory({state, today}) -> {pmid} or null
  //   state  {pmid: {step, due, ignored}} for every question still to be asked
  // At most one: the question that has been due longest. None when ten have gone unopened in a row.
  function memory(o) {
    var state = o.state || {}, day = dayOf(o.today), ignored = 0, best = null;
    Object.keys(state).sort().forEach(function (pmid) {
      var entry = state[pmid];
      if (!entry) { return; }
      ignored += Number(entry.ignored) > 0 ? Number(entry.ignored) : 0;
      var due = dayOf(entry.due);
      if (due && due <= day && (!best || due < best.due)) { best = {pmid: pmid, due: due}; }
    });
    if (!best || ignored >= 10) { return null; }
    return {pmid: best.pmid};
  }

  home.pick = {
    today: today,
    back: backList,
    fields: fields,
    weekLists: weekLists,
    classic: classic,
    memory: memory,
    away: away                 // away(today, lastVisit) -> true after more than three days
  };
}(typeof globalThis === 'object' ? globalThis : this));
