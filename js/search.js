/* Reading Desk: the Search screen.
 *
 * Routes:  #search            the empty box
 *          #search/<query>    the answer to that query
 *
 * One box over every paper the job has ever seen: its log, in data/days and data/months.
 *   - Words are matched against the title, the first and last author and the journal.
 *     Every word must be there; a word also matches the start of a longer word.
 *   - A PubMed ID or a DOI gets "Why didn't I see this?": the paper's own line from the log, in words.
 *   - A paper the job never saw is looked up at PubMed (core.js also tries Crossref for a DOI),
 *     shown as a card, and can still be kept.
 *
 * It looks first in the newest day files, then in this year's months.
 * Older years are opened only when the reader asks ("Search 2025 too").
 *
 * This file scores nothing. Points, bars and reasons are read from the job's files.
 * Needs js/core.js and js/card.js. js/store.js is optional.
 */
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD || !RD.route) { return; }
  var el = RD.el;

  var MOST = 100;      // rows for one query; past this the reader is asked to add a word
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
    'September', 'October', 'November', 'December'];
  var running = 0;     // goes up with every search, so that an older one stops quietly

  // Why a paper could not be a card: the job's short reason (the "x" of its line), in words.
  var NEVER = {
    'protocol': 'it is a study protocol',
    'correction': 'it is a correction or a retraction notice, not a paper',
    'bibliometric': 'it is a bibliometric study',
    'language': 'it is not in English',
    'type': 'its publication type is one that never gets a card',
    'meeting': 'it is a meeting abstract. The ones on your focus are listed under “Meeting abstracts” on This week',
    'preprint outside focus': 'it is a preprint outside your focus, and preprints are shown in the focus only',
    'preprint quota': 'it is a preprint, and that week’s places for preprints were taken'
  };

  // Where a paper came from when no search found it.
  var SOURCES = {
    'pubmed': 'PubMed', 'crossref': 'the journal watch (Crossref)', 'biorxiv': 'bioRxiv',
    'medrxiv': 'medRxiv', 'psyarxiv': 'PsyArXiv', 'europepmc': 'Europe PMC'
  };

  // An item that was joined to another paper's card: what it is to that paper.
  var JOINED = {
    'comment': 'a commentary on it', 'preprint': 'its preprint', 'published': 'its published version'
  };

  /* ---------- small helpers ---------- */

  function isDay(text) {
    return typeof text === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(text);
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function status() {
    return (RD.data && RD.data.status && RD.data.status()) || {};
  }

  // A date from the log may be a day, a month or only a year.
  function showDate(text) {
    if (isDay(text)) { return RD.dates.show(text); }
    if (/^\d{4}-\d{2}$/.test(text || '')) { return MONTHS[Number(text.slice(5)) - 1] + ' ' + text.slice(0, 4); }
    return String(text || '');
  }

  // 5.25 stays 5.25, 4.0 becomes 4.
  function num(value) {
    return String(Math.round(Number(value) * 100) / 100);
  }

  function points(value) {
    return num(value) + (Number(value) === 1 ? ' point' : ' points');
  }

  // {group id: label}
  function groupLabels() {
    var out = {};
    (RD.groups || []).forEach(function (group) { out[group.id] = group.label; });
    var sources = status().sources || {};
    Object.keys(sources).forEach(function (name) {
      if (name.indexOf('search:') === 0 && !out[name.slice(7)]) { out[name.slice(7)] = sources[name].label; }
    });
    return out;
  }

  // The cards this device has shown: {paper id: day}. Empty without the store.
  function seenCards() {
    try {
      if (RD.store && RD.store.seenCards) { return RD.store.seenCards() || {}; }
    } catch (e) { /* no store: nothing is known */ }
    return null;
  }

  // Put the keyboard and the screen reader at the start of a new answer.
  function focusOn(node) {
    try { node.focus(); } catch (e) { /* not worth failing for */ }
  }

  function line(text) {
    return el('p', {text: text});
  }

  /* ---------- reading the query ---------- */

  // Lower case, accents folded, markup and punctuation out: "5-HT<sub>7</sub>" becomes " 5 ht7 ".
  function plain(text) {
    var s = String(text || '').replace(/<\/?(?:i|b|u|sub|sup|em|strong)>/gi, '');
    s = s.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>');
    if (s.normalize) { s = s.normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
    return ' ' + s.toLowerCase().replace(/[^a-z0-9\u00df-\uffff]+/g, ' ').trim() + ' ';
  }

  function wordsOf(text) {
    return plain(text).trim().split(' ').filter(function (word) { return word.length > 0; });
  }

  // DOIs are kept the way the job keeps them: lower case, plain hyphens, no trailing punctuation.
  function cleanDoi(doi) {
    var s = doi.toLowerCase().replace(/[\u2010-\u2015\u2212]/g, '-').replace(/[.,;:"'\u2019\u201d>\]]+$/, '');
    if (s.indexOf('(') === -1) { s = s.replace(/\)+$/, ''); }
    return s;
  }

  // What was asked for: a PubMed ID, a DOI, or words.
  function readQuery(text) {
    var s = String(text || '').trim();
    var m = /^pmid:?\s*(\d{1,9})$/i.exec(s) || /^(\d{5,9})$/.exec(s) ||
      /pubmed\.ncbi\.nlm\.nih\.gov\/(\d{1,9})/i.exec(s);
    if (m) { return {pmid: m[1]}; }
    var t = s;
    if (/%2f/i.test(t)) {
      try { t = decodeURIComponent(t); } catch (e) { t = s; }
    }
    m = /(?:^|[^0-9.])(10\.\d{4,9}\/\S+)/.exec(t);
    if (m) { return {doi: cleanDoi(m[1])}; }
    return {words: wordsOf(s)};
  }

  // The query as it sits in the address: "#search/<query>". A DOI holds a slash, so join the parts again.
  function fromHash(args) {
    var raw = (args || []).join('/');
    try { return decodeURIComponent(raw).trim(); } catch (e) { return raw.trim(); }
  }

  /* ---------- the log, in pieces ---------- */

  // Newest first: the day files in one piece, then each joined month.
  function pieces() {
    var files = status().files || {};
    var out = [];
    var days = (files.days || []).filter(isDay).sort();
    if (days.length) {
      out.push({from: days[0], to: days[days.length - 1], year: '', name: 'the newest days'});
    }
    (files.months || []).filter(function (month) {
      return /^\d{4}-\d{2}$/.test(month);
    }).sort().reverse().forEach(function (month) {
      var year = Number(month.slice(0, 4));
      var next = Number(month.slice(5)) + 1;
      if (next > 12) { next = 1; year += 1; }
      var firstOfNext = year + '-' + (next < 10 ? '0' : '') + next + '-01';
      out.push({from: month + '-01', to: RD.dates.add(firstOfNext, -1), year: month.slice(0, 4),
        name: MONTHS[Number(month.slice(5)) - 1] + ' ' + month.slice(0, 4)});
    });
    return out;
  }

  // The plan for one search: what to open at once, and the older years to offer one at a time.
  function plan() {
    var year = RD.dates.today().slice(0, 4);
    var now = [];
    var byYear = {};
    pieces().forEach(function (piece) {
      if (!piece.year || piece.year >= year) { now.push(piece); return; }
      if (!byYear[piece.year]) { byYear[piece.year] = []; }
      byYear[piece.year].push(piece);
    });
    var older = Object.keys(byYear).sort().reverse().map(function (y) {
      return {year: y, pieces: byYear[y]};
    });
    return {year: year, since: year, now: now, older: older, failed: []};
  }

  // "2026", or "2025 to 2026" once older years have been opened.
  function scope(todo) {
    return todo.since === todo.year ? todo.year : todo.since + ' to ' + todo.year;
  }

  // "in 2026", or "from 2025 to 2026".
  function inScope(todo) {
    return (todo.since === todo.year ? 'in ' : 'from ') + scope(todo);
  }

  // The first day in the log, for "the log starts on ...".
  function logStart() {
    var all = pieces();
    var first = '';
    all.forEach(function (piece) { if (!first || piece.from < first) { first = piece.from; } });
    return first;
  }

  // Open the pieces one after another and hand each one's papers to the function "each".
  // Stops when "each" says true, when a newer search has started, or when the pieces run out.
  function walk(list, token, progress, failed, each) {
    var i = 0;
    function step() {
      if (token !== running || i >= list.length) { return Promise.resolve(false); }
      var piece = list[i];
      i += 1;
      progress.textContent = 'Looking through ' + piece.name + '.';
      var before = RD._core ? RD._core.trouble().length : 0;
      return RD.data.papers(piece.from, piece.to).then(function (papers) {
        if (token !== running) { return false; }
        // core.js gives what it has and notes a file that would not open. This piece was then not searched in full.
        if (RD._core && RD._core.trouble().length > before) { failed.push(piece.name); }
        return each(papers || []) ? true : step();
      }, function () {
        failed.push(piece.name);     // say so afterwards; a file that will not open is not "no match"
        return step();
      });
    }
    return step().then(function (stopped) {
      progress.textContent = '';
      return stopped;
    });
  }

  function failedNote(failed) {
    if (!failed.length) { return null; }
    return el('p', {class: 'lists-warn',
      text: 'Not searched, because the file would not open: ' + failed.join(', ') + '. Try again later.'});
  }

  // The button that opens one more year. "go" is called with that year's pieces.
  function olderButton(todo, go) {
    if (!todo.older.length) { return null; }
    var next = todo.older[0];
    var button = el('button', {type: 'button', class: 'lists-button', text: 'Search ' + next.year + ' too'});
    button.addEventListener('click', function () {
      button.disabled = true;
      todo.older.shift();
      todo.since = next.year;
      go(next.pieces);
    });
    return el('p', {class: 'lists-act'}, button);
  }

  /* ---------- words ---------- */

  function matches(paper, words) {
    var hay = plain([paper.t, paper.fa, paper.la, paper.j].join(' '));
    for (var i = 0; i < words.length; i += 1) {
      if (hay.indexOf(' ' + words[i]) === -1) { return false; }
    }
    return true;
  }

  // Newest first: by the day the job first saw the paper, then by the day it went online.
  function newestFirst(a, b) {
    var da = String(a.day || '');
    var db = String(b.day || '');
    if (da !== db) { return da < db ? 1 : -1; }
    var oa = String(a.d || '');
    var ob = String(b.d || '');
    if (oa !== ob) { return oa < ob ? 1 : -1; }
    return a.id < b.id ? -1 : 1;
  }

  function searchWords(out, words, query, token) {
    var todo = plan();
    var head = el('h3', {class: 'lists-sub', text: 'Papers matching “' + query + '”', attr: {tabindex: '-1'}});
    var list = el('ul', {class: 'rows lists-titles'});
    var progress = el('p', {class: 'lists-quiet'});
    var note = el('p', {class: 'lists-quiet', role: 'status'});
    var foot = el('div', {});
    [head, list, progress, note, foot].forEach(function (node) { out.appendChild(node); });
    focusOn(head);

    var shown = 0;
    var have = {};

    function take(papers) {
      var hits = papers.filter(function (paper) {
        return paper && paper.id && !have[paper.id] && matches(paper, words);
      });
      hits.sort(newestFirst);
      hits.forEach(function (paper) {
        if (shown >= MOST) { return; }
        have[paper.id] = true;
        shown += 1;
        list.appendChild(RD.titleRow(paper, {grey: false}));
      });
      return shown >= MOST;
    }

    function done(full) {
      if (token !== running) { return; }
      clear(foot);
      if (full) {
        note.textContent = 'These are the ' + MOST + ' newest matches. Add a word to narrow the search.';
      } else if (todo.failed.length) {
        note.textContent = shown ? 'There may be more matches: part of the log could not be searched.'
          : 'No match in the part of the log that could be searched.';
      } else if (!shown) {
        note.textContent = todo.older.length ?
          'Nothing the job saw ' + inScope(todo) + ' matches “' + query + '”.' :
          'Nothing the job has ever seen matches “' + query + '”.';
      } else {
        note.textContent = todo.older.length ? 'That is every match from ' + scope(todo) + '.' : 'That is every match.';
      }
      var warn = failedNote(todo.failed);
      if (warn) { foot.appendChild(warn); }
      var button = full ? null : olderButton(todo, function (list2) {
        note.textContent = '';
        walk(list2, token, progress, todo.failed, take).then(done);
      });
      if (button) { foot.appendChild(button); }
    }

    walk(todo.now, token, progress, todo.failed, take).then(done);
  }

  /* ---------- one paper: "Why didn't I see this?" ---------- */

  function sameId(paper, ref) {
    if (ref.doi) { return paper.id === ref.doi; }
    return paper.pmid === ref.pmid || paper.id === 'pmid:' + ref.pmid;
  }

  // Is this the paper asked for, or a paper whose card took it in (its preprint, a commentary)?
  function hitIn(paper, ref) {
    if (!paper) { return null; }
    if (sameId(paper, ref)) { return {paper: paper, joined: null}; }
    var joined = null;
    (paper.also || []).forEach(function (item) {
      if (item && ((ref.doi && item.id === ref.doi) || (ref.pmid && item.pmid === ref.pmid))) { joined = item; }
    });
    return joined ? {paper: paper, joined: joined} : null;
  }

  function findLoaded(ref) {
    var paper = null;
    try { paper = RD.data.find(ref.doi || ref.pmid); } catch (e) { paper = null; }
    if (!paper || !paper.id) { return null; }
    // core.js follows a merge: asked for a preprint, it may hand back the published paper.
    return hitIn(paper, ref) || {paper: paper, joined: {kind: ''}};
  }

  function findAmong(papers, ref) {
    for (var i = 0; i < papers.length; i += 1) {
      var hit = hitIn(papers[i], ref);
      if (hit) { return hit; }
    }
    return null;
  }

  // Does (points, searches) clear a bar? Equal points: the paper more searches found comes first.
  function clears(pts, found, bar) {
    return pts > bar[0] || (pts === bar[0] && found >= bar[1]);
  }

  // One group: the paper's points beside that day's bars, in a sentence or two.
  // For a paper that could not be a card whatever its points (paper.x), the bars are only named.
  function groupLine(paper, id, label, bars) {
    var pts = Number(paper.g[id]);
    var found = (paper.by || []).length;
    var card = bars && bars.card && bars.card[id];
    var list = bars && bars.list && bars.list[id];
    var text = label + ': ' + points(pts) + '.';
    if (!card || card.length < 2) { return {text: text, cleared: null}; }
    text += ' The bar for a card stood at ' + num(card[0]);
    if (list && list.length >= 2) { text += ', the second bar at ' + num(list[0]); }
    text += '. ';
    if (clears(pts, found, card)) {
      return {text: text + (paper.x ? 'Above the bar for a card, which did not count here.' : 'It cleared the bar for a card.'), cleared: true};
    }
    if (pts === card[0]) {
      text += 'Level with the bar for a card on points, but among equals the paper that more searches ' +
        'found comes first: ' + found + ' found this one, and the bar asked for ' + card[1] + '.';
    } else if (list && list.length >= 2 && clears(pts, found, list)) {
      text += 'Above the second bar, below the bar for a card.';
    } else {
      text += list ? 'Below both.' : 'Below the bar.';
    }
    return {text: text, cleared: false};
  }

  function whyBlock(hit, bars) {
    var paper = hit.paper;
    var labels = groupLabels();
    var block = el('section', {class: 'search-why'});
    var head = el('h3', {class: 'lists-sub', attr: {tabindex: '-1'},
      text: paper.card ? 'This paper had a card' : 'Why didn’t I see this?'});
    block.appendChild(head);

    if (hit.late) {
      block.appendChild(line('The job has this paper under its DOI. PubMed’s number for it is newer than the job’s line.'));
    }
    if (hit.joined) {
      block.appendChild(line('What you asked for has no card of its own. It was joined to the card of the paper below' +
        (JOINED[hit.joined.kind] ? ', as ' + JOINED[hit.joined.kind] : '') + '. One paper, one card.'));
    }

    // 1. Shown or not.
    var week = isDay(paper.day) ? el('a', {href: '#week/' + RD.dates.monday(paper.day), text: 'the list for its week'}) : null;
    if (paper.card) {
      var first = 'It got a card' + (isDay(paper.day) ? ' on ' + RD.dates.show(paper.day) : '') +
        ', in the group “' + (labels[paper.card] || paper.card) + '”.';
      if (typeof paper.m === 'number') {
        first += ' Its margin was ' + num(paper.m) + ': how far it cleared the bar. Today shows the largest margins first.';
      }
      block.appendChild(line(first));
      var seen = seenCards();
      var where = el('p', {});
      if (seen && isDay(seen[paper.id])) {
        where.appendChild(document.createTextNode('This device showed the card on ' + RD.dates.show(seen[paper.id]) + '. '));
      } else {
        where.appendChild(document.createTextNode((seen ? 'This device has not shown the card. ' : '') +
          'Today shows up to five cards a day, and a card leaves Today after seven days. '));
      }
      if (week) {
        where.appendChild(document.createTextNode('It stays in '));
        where.appendChild(week);
        where.appendChild(document.createTextNode('.'));
      }
      block.appendChild(where);
    } else if (paper.x) {
      block.appendChild(line('It could not be a card: ' + (NEVER[paper.x] || 'the job’s reason is “' + paper.x + '”') + '.'));
    } else if (paper.list) {
      var listed = el('p', {}, 'It did not get a card, but it cleared the second bar of one of its groups, the one the job ' +
        'keeps for the best of the rest.');
      if (week) {
        listed.appendChild(document.createTextNode(' Its title may be in '));
        listed.appendChild(week);
        listed.appendChild(document.createTextNode('.'));
      }
      block.appendChild(listed);
    } else {
      block.appendChild(line('It did not clear the bar in any group.'));
    }

    // 2. The job's own note, as it stands in the log.
    if (paper.why) {
      block.appendChild(el('p', {}, el('span', {class: 'lists-label', text: 'The job’s note: '}), String(paper.why)));
    }

    // 3. Points beside the bars of the day it arrived, group by group.
    var ids = Object.keys(paper.g || {});
    var shortOfCard = false;
    if (ids.length) {
      block.appendChild(el('p', {class: 'lists-label',
        text: 'Points and bars' + (isDay(paper.day) ? ' on ' + RD.dates.show(paper.day) : '')}));
      var list = el('ul', {class: 'search-groups'});
      ids.forEach(function (id) {
        var made = groupLine(paper, id, labels[id] || id, bars);
        if (id === paper.card && made.cleared === false) { shortOfCard = true; }
        list.appendChild(el('li', {text: made.text}));
      });
      block.appendChild(list);
    }
    if (shortOfCard) {
      block.appendChild(el('p', {}, 'It had a card all the same: titles of its kind are always shown. ',
        el('a', {href: '#how', text: 'How it works'}), ' says which.'));
    }

    // 4. Where it came from, and when.
    var by = (paper.by || []).map(function (id) { return labels[id] || id; });
    var from = by.length ? 'Found by ' + (by.length === 1 ? 'this search: ' : 'these searches: ') + by.join(', ') + '.' :
      'No search found it. It came from ' + (SOURCES[paper.src] || 'another source') + '.';
    if (paper.d) { from += ' It went online ' + (isDay(paper.d) ? 'on ' : 'in ') + showDate(paper.d) + '.'; }
    if (isDay(paper.day)) { from += ' The job first saw it on ' + RD.dates.show(paper.day) + '.'; }
    if (paper.np && !hit.late) { from += ' It is not in PubMed yet.'; }
    if (paper.pre) { from += ' It is a preprint.'; }
    block.appendChild(line(from));

    return {block: block, head: head};
  }

  function showWhy(out, hit, token) {
    var paper = hit.paper;
    function draw(bars) {
      if (token !== running) { return; }
      clear(out);
      var made = whyBlock(hit, bars);
      out.appendChild(made.block);
      out.appendChild(RD.card(paper, {position: '', open: false}));
      focusOn(made.head);
    }
    if (!isDay(paper.day)) { draw(null); return; }
    Promise.resolve().then(function () {
      return RD.data.days(paper.day, paper.day);
    }).then(function (days) {
      var bars = null;
      (days || []).forEach(function (day) { if (day && day.day === paper.day) { bars = day.bars; } });
      draw(bars);
    }, function () { draw(null); });
  }

  // A paper that is not in the log: say so, ask PubMed for its title, and show it so it can be kept.
  function showUnseen(out, ref, token, todo, lookFurther) {
    clear(out);
    var name = ref.pmid ? 'PubMed ID ' + ref.pmid : 'DOI ' + ref.doi;
    var head = el('h3', {class: 'lists-sub', attr: {tabindex: '-1'},
      text: todo.older.length ? 'Not in the job’s log for ' + scope(todo) : 'The job has not seen this paper'});
    out.appendChild(head);
    if (todo.failed.length) {
      head.textContent = 'Not found, but part of the log could not be searched';
      out.appendChild(line(name + ' is not in the part of the job\u2019s log that would open. It may be in the rest.'));
    } else if (todo.older.length) {
      // Earlier years have not been opened, so "never seen" would be saying too much.
      out.appendChild(line(name + ' is not among the papers the job saw ' + inScope(todo) +
        '. Earlier years are opened only when you ask.'));
    } else {
      var start = logStart();
      out.appendChild(line(name + ' is not in the job’s log. The usual reasons: none of the searches matches ' +
        'its words, or it is older than the log' + (start ? ', which starts on ' + RD.dates.show(start) : '') + '.'));
    }
    var warn = failedNote(todo.failed);
    if (warn) { out.appendChild(warn); }
    var button = olderButton(todo, lookFurther);
    if (button) { out.appendChild(button); }

    // core.js asks PubMed, and for a DOI that PubMed does not have, Crossref.
    var note = el('p', {class: 'lists-quiet', role: 'status',
      text: ref.pmid ? 'Asking PubMed for its title.' : 'Asking PubMed, then Crossref, for its title.'});
    var answer = el('div', {});
    out.appendChild(note);
    out.appendChild(answer);
    focusOn(head);

    // Ask once, even if the answer is drawn again after an older year is searched.
    if (!todo.summary) {
      todo.summary = Promise.resolve().then(function () { return RD.pubmed.summary(ref.pmid || ref.doi); });
    }
    todo.summary.then(function (found) {
      if (token !== running || !note.parentNode) { return; }
      if (!found || !found.t) {
        note.textContent = ref.pmid ? 'PubMed does not know this number.' :
          'Neither PubMed nor Crossref knows this DOI, so there is no title to keep it under. Check it for a slip of the keys.';
        return;
      }
      // PubMed may know it by a number the job's line does not have yet. Look once more by its DOI.
      if (ref.pmid && /^10\./.test(found.id || '')) {
        var again = findLoaded({doi: found.id});
        if (again) {
          again.late = true;
          showWhy(out, again, token);
          return;
        }
      }
      note.textContent = found.src === 'crossref' ?
        'PubMed does not list it, but Crossref does. You can still keep it.' : 'PubMed has it. You can still keep it.';
      answer.appendChild(RD.card(found, {position: '', open: false}));
    }, function () {
      if (token !== running || !note.parentNode) { return; }
      note.textContent = 'PubMed could not be reached, so its title is not shown. Without a title it cannot be kept yet.';
      answer.appendChild(el('p', {class: 'lists-act'},
        el('button', {type: 'button', class: 'lists-button', text: 'Try again', on: {click: function () { RD.refresh(); }}})));
    });
  }

  function searchId(out, ref, token) {
    var todo = plan();
    var progress = el('p', {class: 'lists-quiet'});
    var hit = findLoaded(ref);

    function look(papers) {
      hit = findAmong(papers, ref);
      return !!hit;
    }
    function settle() {
      if (token !== running) { return; }
      if (hit) { showWhy(out, hit, token); } else { showUnseen(out, ref, token, todo, further); }
    }
    function further(list) {
      clear(out);
      out.appendChild(progress);
      walk(list, token, progress, todo.failed, look).then(settle);
    }

    if (hit) { settle(); return; }
    further(todo.now);
  }

  /* ---------- the screen ---------- */

  function render(main, args) {
    running += 1;
    var token = running;
    var query = fromHash(args);

    var box = el('div', {class: 'lists search'});
    main.appendChild(box);
    box.appendChild(el('h2', {class: 'lists-h', text: 'Search'}));

    var input = el('input', {id: 'search-box', type: 'search', class: 'search-input',
      attr: {autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', enterkeyhint: 'search',
        'aria-describedby': 'search-hint'}});
    input.value = query;
    var form = el('form', {class: 'search-form', role: 'search'},
      el('label', {class: 'lists-label', text: 'Every paper the job has seen', attr: {'for': 'search-box'}}),
      el('div', {class: 'search-row'}, input,
        el('button', {type: 'submit', class: 'lists-button', text: 'Search'})),
      el('p', {class: 'lists-quiet', id: 'search-hint',
        text: 'Words from a title, an author’s surname or a journal. Or a PubMed ID or a DOI, ' +
          'to ask why a paper was or was not shown, and to keep it.'}));
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var asked = input.value.trim();
      if (!asked) { return; }
      var hash = '#search/' + encodeURIComponent(asked);
      if (window.location.hash === hash) { RD.refresh(); } else { RD.go(hash); }
    });
    box.appendChild(form);

    var out = el('div', {class: 'search-out'});
    box.appendChild(out);

    if (!query) {
      // core.js puts the keyboard on the new screen when the reader arrives. Move it into the box after that.
      setTimeout(function () { if (token === running) { focusOn(input); } }, 0);
      return;
    }
    var asked = readQuery(query);
    Promise.resolve().then(function () {
      if (asked.pmid || asked.doi) {
        searchId(out, asked, token);
      } else if (asked.words.length) {
        searchWords(out, asked.words, query, token);
      } else {
        out.appendChild(el('p', {class: 'lists-quiet', role: 'status', text: 'Type a word, a PubMed ID or a DOI.'}));
      }
    }).then(null, function (problem) {
      if (window.console && window.console.error) { window.console.error(problem); }
      clear(out);
      out.appendChild(el('p', {class: 'lists-warn', role: 'status', text: 'The search could not be run. Reload the page and try again.'}));
    });
  }

  RD.route('search', {title: 'Search', render: render});
})();
