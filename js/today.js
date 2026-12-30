/* Reading Desk: Today.

   #today              the day's cards (up to five), this week's classic, three titles in each field
   #today/check        the same, and asks PubMed for papers the daily job has not seen yet
   #today/back/<days>  the best of the last so-many days

   The rules for what is chosen are all in pick.js. This file fetches, asks pick.js, draws, and
   remembers: which cards have been on screen (card.js tells when), which titles, and the day's
   choice (fixed for the day). Needs core.js, pick.js and card.js. The store and the classics panel are written
   by other files; if one is missing, that part is left out and the rest still works.
*/
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD || !RD.route || !RD.pick || !RD.card) { return; }
  var el = RD.el;
  var S = RD._core.store;

  var FIELDS = ['ephys', 'neuromod', 'neurosurgery', 'molecular', 'task', 'comp'];
  var SPANS = [{days: 14, words: '2 weeks'}, {days: 61, words: '2 months'}, {days: 183, words: '6 months'}, {days: 365, words: 'a year'}];
  var LONGEST = 730;            // no list reaches further back than two years
  var TOP_UP_AFTER_HOURS = 36;  // older than this, the page asks PubMed by itself
  var MOST_FROM_PUBMED = 40;

  var watcher = null;           // tells when a card's last line has been on screen for a second
  var fromPubMed = null;        // the last answer to "Check PubMed now": {at, papers} or {at, failed: true}
  var checkingKept = false;     // true while the weekly check of the kept papers is asking PubMed

  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function groupLabel(id) {
    var label = id;
    RD.groups.forEach(function (group) { if (group.id === id) { label = group.label; } });
    return label;
  }
  function spanWords(days) {
    var words = '';
    SPANS.forEach(function (span) { if (span.days === days) { words = span.words; } });
    return words || days + ' days';
  }

  // ---- the cards ----

  function drawCards(list, papers, today, seen) {
    papers.forEach(function (paper, i) {
      var card = RD.card(paper, {position: (i + 1) + ' of ' + papers.length});
      list.appendChild(card);
      if (!seen[paper.id]) {
        watcher.add(card.querySelector('.act'), function () { S.call('sawCard', [paper.id, today]); });
      }
    });
    // The day's abstracts in one request, kept on the device, so that the cards open without a signal.
    var pmids = papers.map(function (paper) { return paper.pmid; }).filter(Boolean);
    if (pmids.length) { RD.pubmed.abstracts(pmids).then(null, function () {}); }
    // A card that PubMed does not hold: Crossref is asked whether it has the abstract (one
    // short request a paper, one after another, kept on the device like the others).
    papers.forEach(function (paper) {
      if (!paper.pmid && RD._core.crossrefAbstract) { RD._core.crossrefAbstract(paper.id).then(null, function () {}); }
    });
  }

  function backLinks() {
    var out = [];
    SPANS.forEach(function (span, i) {
      if (i) { out.push(i === SPANS.length - 1 ? ' or ' : ', '); }
      out.push(el('a', {href: '#today/back/' + span.days}, span.words));
    });
    return out;
  }

  // ---- the notice: only when true ----
  // A classic or a kept paper has been retracted, replaced or corrected, or a watched trial has
  // reported or stopped. It stays until the reader presses "Noted".

  var KIND_WORDS = {retracted: 'has been retracted', replaced: 'has been retracted and replaced',
    corrected: 'has a published correction', concern: 'has an expression of concern'};

  function noticeKey(n) { return [n.kind, n.pmid || n.nct || '', n.since || ''].join(':'); }

  function notedKeys() {
    var noted = S.call('get', ['setting:noticed'], null);
    return noted && Array.isArray(noted.keys) ? noted.keys : [];
  }

  function keptByPmid() {
    var out = {};
    (S.call('kept', [], []) || []).forEach(function (entry) {
      var paper = entry && entry.paper;
      if (paper && /^\d+$/.test(String(paper.pmid || ''))) { out[String(paper.pmid)] = paper; }
    });
    return out;
  }

  function drawNotices(box, today) {
    var kept = keptByPmid();
    var mine = S.call('get', ['setting:keptcheck'], null) || {};
    RD.data.classics().then(function (c) { return c.byPmid || {}; }, function () { return {}; }).then(function (classics) {
      if (!box.isConnected) { return; }
      clear(box);
      var noted = notedKeys(), shown = 0, told = {};
      function show(n, words, link) {
        var key = noticeKey(n);
        if (noted.indexOf(key) >= 0 || shown >= 3) { return; }
        shown++;
        // "words" is a sentence, or a list of pieces when the sentence starts with a name that is a link
        var line = el('p', {class: 'notice'}, el('span', {class: 'fix'}, words), ' ', link, ' ');
        line.appendChild(el('button', {type: 'button', class: 'quiet', on: {click: function () {
          S.call('set', ['setting:noticed', {keys: notedKeys().concat([key]).slice(-200)}]);
          if (line.parentNode) { line.parentNode.removeChild(line); }
          RD.say('Noted.');
        }}}, 'Noted'));
        box.appendChild(line);
      }
      // What the daily job found.
      (RD.data.status().notices || []).forEach(function (n) {
        if (!n || !n.text) { return; }
        var pmid = String(n.pmid || '');
        if (n.kind === 'trial') {
          show(n, RD._core.sentence(n.text), /^NCT\d{8}$/.test(n.nct || '')
            ? el('a', {href: 'https://clinicaltrials.gov/study/' + n.nct, rel: 'noopener noreferrer'}, 'The trial\u2019s record') : null);
        } else if (classics[pmid]) {
          told[pmid] = true;
          show(n, RD._core.sentence(n.text), el('a', {href: '#guide/' + pmid}, 'About this classic'));
        } else if (kept[pmid]) {
          told[pmid] = true;
          show(n, RD._core.sentence(n.text) + ' You kept this paper.', el('a', {href: RD.links.pubmed({pmid: pmid}), rel: 'noopener noreferrer'}, 'On PubMed'));
        }
      });
      // What the page's own weekly check of the kept papers found.
      (Array.isArray(mine.found) ? mine.found : []).forEach(function (n) {
        var paper = n && kept[String(n.pmid)];
        if (!paper || told[String(n.pmid)] || !KIND_WORDS[n.kind]) { return; }
        // The author and year are a link that carries the paper's PubMed ID.
        var name = paper.fa ? el('a', {href: RD.links.pubmed(paper), rel: 'noopener noreferrer', title: 'PubMed ID ' + paper.pmid},
          (paper.fa + ' ' + String(paper.d || '').slice(0, 4)).trim()) : 'A paper';
        show(n, [name, ', which you kept, ' + KIND_WORDS[n.kind] + '.'],
          paper.fa ? null : el('a', {href: RD.links.pubmed(paper), rel: 'noopener noreferrer'}, 'On PubMed'));
      });
    });
  }

  // Once a week the page asks PubMed about the kept papers itself, because the daily job never
  // learns which papers are kept. The first check writes down what it finds without announcing it.
  function checkKept(box, today) {
    var pmids = Object.keys(keptByPmid());      // every one: a limit here would leave the newest papers unchecked for ever
    var record = S.call('get', ['setting:keptcheck'], null) || {};
    if (!pmids.length || !S.has('set')) { return; }
    if (record.day && RD.dates.diff(today, record.day) < 7 && RD.dates.diff(today, record.day) >= 0) { return; }
    if (checkingKept) { return; }                // Today was drawn again before the last check came back: one is enough
    checkingKept = true;
    RD.pubmed.notices(pmids).then(function (list) {
      checkingKept = false;
      var known = record.known && typeof record.known === 'object' ? record.known : {};
      var found = Array.isArray(record.found) ? record.found.slice() : [];
      var first = !record.day, fresh = false;
      list.forEach(function (n) {
        if (known[n.pmid] === n.kind) { return; }
        known[n.pmid] = n.kind;
        if (!first) { found.push({pmid: n.pmid, kind: n.kind, since: today}); fresh = true; }
      });
      S.call('set', ['setting:keptcheck', {day: today, known: known, found: found.slice(-20)}]);
      if (fresh && box.isConnected) { drawNotices(box, today); }
    }, function () { checkingKept = false; /* not this time: nothing is changed, and the next visit tries again */ });
  }

  // ---- this week's classic and the memory question (drawn by classics.js) ----

  function drawClassic(side) {
    var panel = null;
    try {
      if (RD.classic && typeof RD.classic.panel === 'function') { panel = RD.classic.panel(); }
    } catch (e) {
      if (window.console && console.error) { console.error(e); }
    }
    if (panel && panel.nodeType) {
      side.appendChild(panel);
    } else {
      side.appendChild(el('section', {class: 'classic'}, el('h2', {text: 'This week\u2019s classic'}),
        el('p', {class: 'note', text: 'The classic is not available: part of the page did not load. Reload the page.'})));
    }
  }

  function drawMemory(side) {
    var line = null;
    try {
      if (RD.classic && typeof RD.classic.memoryLine === 'function') { line = RD.classic.memoryLine(); }
    } catch (e) {
      if (window.console && console.error) { console.error(e); }
    }
    if (line && line.nodeType) { side.appendChild(line); }
  }

  // ---- the six fields ----

  function drawFields(box, papers, hadCard, today) {
    var seenTitles = S.call('seenTitles', [], {});
    var byId = {};
    papers.forEach(function (paper) { byId[paper.id] = paper; });
    var picked = RD.pick.fields({papers: papers, hadCard: hadCard, today: today});
    var monday = RD.dates.monday(today);
    clear(box);
    box.appendChild(el('h2', {id: 'fields-h', text: 'New in your six fields'}));
    FIELDS.forEach(function (group) {
      var rows = el('ul');
      (picked[group] || []).forEach(function (id) {
        var paper = byId[id];
        if (!paper) { return; }
        var before = seenTitles[id];
        var row = RD.titleRow(paper, {grey: typeof before === 'string' && before < today});
        rows.appendChild(row);
        if (!before) { watcher.add(row, function () { S.call('sawTitle', [id, today]); }); }
      });
      box.appendChild(el('div', {class: 'field'},
        el('div', {class: 'top'}, el('h3', {text: groupLabel(group)}),
          el('a', {href: '#week/' + monday + '/' + group, attr: {'aria-label': 'All this week in ' + groupLabel(group)}}, 'All this week')),
        rows.firstChild ? rows : el('p', {class: 'note', text: 'Nothing new this week.'})));
    });
  }

  // ---- straight from PubMed ----
  // "Check PubMed now" and the automatic top-up after 36 hours are the same code: run the
  // focus search from the browser and list what the daily job has not seen, newest first.

  function drawFromPubMed(list, today, newest, asked) {
    var status = RD.data.status();
    var fresh = RD._core.freshness();
    var stale = fresh.hours > TOP_UP_AFTER_HOURS;
    if (!asked && !stale) { return; }
    var heading = el('h2', {tabindex: '-1', text: 'Straight from PubMed'});
    var body = el('div');
    list.appendChild(el('section', {class: 'fresh'}, heading, body));
    if (!status.focus_query) {
      body.appendChild(el('p', {class: 'note', text: 'The search to run is missing from the status file, so PubMed cannot be asked from here.'}));
      return;
    }

    function show(answer) {
      if (!body.isConnected) { return; }
      clear(body);
      if (answer.empty) {
        body.appendChild(el('p', {class: 'note', text: 'PubMed sent back an empty list. That is almost certainly a fault there, not a sign that nothing is new. Try again later.'}));
        if (asked) { RD.say('PubMed sent back an empty list. Try again later.'); }
        return;
      }
      if (answer.failed) {
        body.appendChild(el('p', {class: 'note', text: 'PubMed could not be reached. It may be busy, or there is no connection. Try again in a minute.'}));
        if (asked) { RD.say('PubMed could not be reached.'); }
        return;
      }
      var papers = answer.papers.filter(function (paper) { return !RD.data.find(paper.pmid) && !RD.data.find(paper.id); });
      if (!papers.length) {
        body.appendChild(el('p', {class: 'note', text: 'PubMed has nothing for your focus that this page has not seen.'}));
        if (asked) { RD.say('PubMed has nothing newer.'); }
        return;
      }
      body.appendChild(el('p', {class: 'note', text: (stale ? 'The daily job has not run for a while, so these come straight from PubMed. ' : '') +
        'Not ranked yet: the daily job has not looked at them. Newest first.'}));
      var rows = el('ul', {class: 'rows'});
      papers.slice(0, MOST_FROM_PUBMED).forEach(function (paper) {
        rows.appendChild(RD.titleRow(paper, {note: 'not ranked yet'}));
      });
      body.appendChild(rows);
      if (papers.length > MOST_FROM_PUBMED) {
        body.appendChild(el('p', {class: 'note', text: 'Only the newest are listed here.'}));
      }
      if (asked) { RD.say('PubMed has newer papers. They are listed under the cards, not ranked yet.'); }
    }

    if (fromPubMed && RD.now() - fromPubMed.at < (asked ? 60000 : 30 * 60000) && !(asked && fromPubMed.failed)) {
      show(fromPubMed);
    } else {
      body.appendChild(el('p', {class: 'note', text: 'Asking PubMed\u2026'}));
      var days = Math.min(30, Math.max(3, Math.ceil((isFinite(fresh.hours) ? fresh.hours : 168) / 24) + 2));
      // Load the job's own list for those days first, so that papers it has seen are left out.
      RD.data.days(RD.dates.add(today, -(days + 1)), newest).then(function () {
        return RD.pubmed.search(status.focus_query, days, function (pmid) { return !!RD.data.find(pmid); });
      }).then(function (papers) {
        fromPubMed = {at: RD.now(), papers: papers};
      }, function (err) {
        fromPubMed = {at: RD.now(), failed: true, empty: !!(err && err.empty), papers: []};
      }).then(function () { show(fromPubMed); });
    }
    if (asked) {
      setTimeout(function () {
        if (heading.isConnected) { heading.focus(); }
      }, 0);
    }
  }

  // ---- the screens ----

  function drawDay(main, today, asked) {
    var status = RD.data.status();
    var top = el('div', {class: 'top-lines'});
    var notices = el('div', {class: 'notices'});
    var list = el('section', {class: 'today', attr: {'aria-label': 'Today\u2019s papers'}}, el('p', {class: 'wait', text: 'Loading\u2026'}));
    var side = el('div', {class: 'side'});
    var fields = el('section', {class: 'fields', attr: {'aria-labelledby': 'fields-h'}});
    main.appendChild(top);
    main.appendChild(notices);
    main.appendChild(list);
    main.appendChild(side);

    return S.ready().then(function () {
      if (!main.isConnected) { return; }
      drawClassic(side);
      side.appendChild(fields);
      if (status.missing) {
        clear(list);
        list.appendChild(el('p', {class: 'trouble', text: 'Today\u2019s papers could not be loaded. Check the connection, then reload the page.'}));
        return;
      }

      var visit = S.call('get', ['visit'], null);
      var known = S.has('hasVisit') ? !!S.call('hasVisit', [], false) : !!visit;
      var lastVisit = visit && typeof visit.last === 'string' && visit.last < today ? visit.last : null;
      // If the job itself stood still (the reader came, but the papers stopped at an earlier day), the gap is
      // counted from the last day that had papers, so that the catch-up is offered like a return from an absence.
      var stoodStill = false;
      if (lastVisit && visit && typeof visit.through === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(visit.through) &&
          visit.through < lastVisit && typeof status.newest_day === 'string' && status.newest_day > visit.through) {
        lastVisit = visit.through;
        stoodStill = true;
      }
      var fixed = S.call('get', ['fixed'], null);
      var seen = S.call('seenCards', [], {});
      var newest = status.newest_day && status.newest_day > today ? status.newest_day : today;

      // If this browser has no record of a visit: an ordinary day under one line.
      if (!known || (visit && visit.first === today)) {
        top.appendChild(el('p', {class: 'firstline'}, 'Used this page before? ', el('a', {href: '#kept'}, 'Reconnect your backup'),
          '. Been away? See the best of ', backLinks(), '.'));
      }
      if (!S.has('get')) {
        top.appendChild(el('p', {class: 'trouble', text: 'This page cannot remember what you have seen: part of it did not load. Reload the page.'}));
      }
      var unsaved = S.call('_unsaved', [], '');
      if (unsaved) { top.appendChild(el('p', {class: 'trouble', text: unsaved})); }
      drawNotices(notices, today);
      checkKept(notices, today);

      // After more than three days away the list covers the whole absence. What is left of the
      // last such list stays in play for a week.
      var fixedToday = fixed && fixed.day === today;
      var isAway = !fixedToday && RD.pick.away(today, lastVisit);
      var carried = fixed && fixed.back && fixed.back.day && RD.dates.diff(today, fixed.back.day) <= 7 ? fixed.back.since : null;
      var poolFrom = isAway ? lastVisit : (carried || (fixedToday && fixed.mode === 'return' ? fixed.since : null));
      var limit = RD.dates.add(today, -LONGEST);
      if (poolFrom && poolFrom < limit) { poolFrom = limit; }

      return Promise.all([
        RD.data.papers(RD.dates.add(today, -6), newest),
        poolFrom ? RD.data.cards(poolFrom, newest) : Promise.resolve([])
      ]).then(function (loaded) {
        if (!main.isConnected) { return; }
        var papers = loaded[0], pool = loaded[1];
        var cards = papers.filter(function (paper) { return paper.card; });
        var choice = RD.pick.today({cards: cards, seen: seen, today: today, fixed: fixed, lastVisit: lastVisit, returnPool: pool});
        var byId = {};
        pool.concat(cards).forEach(function (paper) { byId[paper.id] = paper; });
        var chosen = choice.ids.map(function (id) { return byId[id] || RD.data.find(id); }).filter(Boolean);
        var failed = RD._core.trouble().length > 0;

        // Remember the choice for the day, and the visit. One exception: a list for a whole
        // absence that was made while a file failed to load. It could be short for the wrong
        // reason and cannot grow later, so the next draw makes it again. (An ordinary day's
        // list is safe to remember: while it is short it can still grow.)
        if (!failed || choice.mode !== 'return' || fixedToday) {
          var record = {day: today, ids: choice.ids, mode: choice.mode, since: choice.since, back: choice.back || null};
          if (JSON.stringify(record) !== JSON.stringify(fixed)) { S.call('set', ['fixed', record]); }
          var through = typeof status.newest_day === 'string' ? status.newest_day : ((visit && visit.through) || '');
          if (!visit || visit.last !== today || visit.through !== through) {
            S.call('set', ['visit', {last: today, first: (visit && visit.first) || today, through: through}]);
          }
        }

        clear(list);
        list.appendChild(el('h2', {class: 'sr', text: 'Today\u2019s papers'}));
        if (choice.mode === 'return' && choice.since) {
          // Say how far back the list goes; never how much was missed.
          list.appendChild(el('p', {class: 'since', text: choice.since <= RD.dates.add(today, 1 - LONGEST)
            ? 'The best of the last two years.'
            : choice.since >= RD.dates.add(today, -6) ? 'The best of the last seven days.'
              : (stoodStill ? 'The page had stopped updating. The best since ' + RD.dates.long(choice.since) + ', when it last had new papers.'
                 : 'The best since your last visit, on ' + RD.dates.long(choice.since) + '.')}));
        }
        drawCards(list, chosen, today, seen);
        list.appendChild(el('p', {class: 'done', text: chosen.length ? 'That is everything for today.'
          : failed ? 'Today\u2019s papers could not be loaded.' : 'Nothing new clears the bar today.'}));

        var hadCard = {};
        Object.keys(seen).forEach(function (id) { hadCard[id] = true; });
        choice.ids.forEach(function (id) { hadCard[id] = true; });
        drawFields(fields, papers, hadCard, today);
        drawMemory(side);
        drawFromPubMed(list, today, newest, asked);
      });
    });
  }

  function drawBack(main, today, wanted) {
    var days = Math.min(LONGEST, Math.max(4, parseInt(wanted, 10) || 14));
    var status = RD.data.status();
    var newest = status.newest_day && status.newest_day > today ? status.newest_day : today;
    var list = el('section', {class: 'today', attr: {'aria-label': 'The best of the last ' + spanWords(days)}}, el('p', {class: 'wait', text: 'Loading\u2026'}));
    main.classList.add('alone');
    main.appendChild(list);
    return S.ready().then(function () {
      return RD.data.cards(RD.dates.add(today, -days), newest);
    }).then(function (cards) {
      if (!main.isConnected) { return; }
      var seen = S.call('seenCards', [], {});
      var choice = RD.pick.back({cards: cards, seen: seen, today: today, days: days});
      var byId = {};
      cards.forEach(function (paper) { byId[paper.id] = paper; });
      var chosen = choice.ids.map(function (id) { return byId[id]; }).filter(Boolean);
      var failed = RD._core.trouble().length > 0;
      clear(list);
      list.appendChild(el('h2', {class: 'plain', text: 'The best of the last ' + spanWords(days)}));
      list.appendChild(el('p', {class: 'since'}, 'Back to ' + RD.dates.long(choice.since) + '. Other spans: ', backLinks(), '. ',
        el('a', {href: '#today'}, 'Back to today')));
      drawCards(list, chosen, today, seen);
      list.appendChild(el('p', {class: 'done', text: chosen.length ? 'That is the best of the last ' + spanWords(days) + '.'
        : failed ? 'The papers could not be loaded.' : 'Nothing in the last ' + spanWords(days) + ' that you have not seen.'}));
    });
  }

  RD.route('today', {
    title: 'Today',
    render: function (main, args) {
      if (watcher) { watcher.stop(); }
      watcher = RD.cardWatcher();
      var today = RD.dates.today();
      if (args[0] === 'back') { return drawBack(main, today, args[1]); }
      return drawDay(main, today, args[0] === 'check');
    }
  });
})();
