/* Reading Desk: the Kept screen.

   What it shows: the papers the reader kept (classics that were read are among them),
   the unread first, then the rest under the question the reader chose for each.
   What it does: mark as read, with one optional line ("I'd cite this for…"); choose the
   question; remove and bring back; export a selection for EndNote or as an outline of the
   reader's own lines; export and import everything; and the walk-through for the private backup.
   It always says which is true: "Backed up today" or "On this device only".

   Part 1 makes the export texts. It needs no page and is tested in tests/js/store_test.js.
   Part 2 is the screen. Needs js/core.js, js/card.js, js/store.js and js/sync.js.

   Nothing written by AI goes into an export: an outline holds the reader's own lines and the
   plain facts that name each paper. No abstract is stored or exported. */
'use strict';
(function (root) {
  var RD = root.RD = root.RD || {};

  /* ======================================================================================
     Part 1. The export texts
     An item is {paper: {id, pmid, t, fa, la, j, d, au, jf, vol, iss, pg, pre}, line, q, flag}.
     ====================================================================================== */

  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'];
  var ENTITIES = {lt: '<', gt: '>', amp: '&', quot: '"', apos: '\'', nbsp: ' '};

  function one(value) { return String(value === undefined || value === null ? '' : value).replace(/\s+/g, ' ').trim(); }

  /* A title as plain text: the few tags the page allows are dropped by name (never "everything
     between < and >", which would eat "p < 0.05"), and entities are undone once. */
  function plain(title) {
    var t = String(title === undefined || title === null ? '' : title)
      .replace(/<\/?(i|b|u|sub|sup|em|strong)\s*\/?>/gi, '')
      .replace(/&(?:#x([0-9a-f]{1,6})|#(\d{1,7})|(lt|gt|amp|quot|apos|nbsp));/gi, function (all, hex, dec, name) {
        if (name) return ENTITIES[name.toLowerCase()];
        var code = parseInt(hex || dec, hex ? 16 : 10);
        return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : all;
      });
    t = one(t);
    /* PubMed ends every title with a full stop; reference managers add their own */
    if (/[^.]\.$/.test(t) && !/\b(?:[A-Za-z]\.){2,}$/.test(t)) t = t.slice(0, -1);
    return t;
  }

  function doiOf(paper) {
    var id = one(paper.id).toLowerCase();
    if (/^10\.\d{4,9}\/\S+$/.test(id)) return id;
    var doi = one(paper.doi).toLowerCase();
    return /^10\.\d{4,9}\/\S+$/.test(doi) ? doi : '';
  }

  function yearOf(paper) {
    var m = /^(\d{4})/.exec(one(paper.d));
    return m ? m[1] : '';
  }

  /* "2027-01-06" -> "6 January 2027". Dates stay text; nothing here reads a clock. */
  function longDay(day) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(one(day));
    return m && MONTHS[Number(m[2]) - 1] ? Number(m[3]) + ' ' + MONTHS[Number(m[2]) - 1] + ' ' + m[1] : one(day);
  }

  /* "Q2" -> "Question 2". The wording of a question is not used: it was written by AI. */
  function groupName(q) {
    var m = /^Q(\d+)$/.exec(one(q));
    if (m) return 'Question ' + m[1];
    return one(q) ? one(q) : 'No question chosen';
  }

  /* The authors as far as they are known: every one if the list was fetched, else first and last. */
  function authorsOf(paper) {
    if (Array.isArray(paper.au) && paper.au.length) return {list: paper.au.map(one).filter(Boolean), whole: true};
    var list = [one(paper.fa), one(paper.la)].filter(Boolean);
    return {list: list, whole: list.length < 2};
  }

  /* One paper in RIS, the form EndNote reads: one value a line, "TAG  - value".
     The PubMed number goes in AN (EndNote ignores PM), the DOI in DO, the journal in T2. */
  function risRecord(item) {
    var p = item.paper || {}, out = ['TY  - JOUR'];
    function add(tag, value) {
      value = one(value);
      if (value) out.push(tag + '  - ' + value);
    }
    var authors = authorsOf(p);
    authors.list.forEach(function (a) { add('AU', a); });
    add('PY', yearOf(p));
    if (/^\d{4}-\d{2}-\d{2}$/.test(one(p.d))) add('DA', one(p.d).replace(/-/g, '/') + '/');
    add('TI', plain(p.t));
    add('T2', p.jf || p.j);
    if (one(p.jf) && one(p.j) && one(p.jf) !== one(p.j)) add('J2', p.j);
    add('VL', p.vol);
    add('IS', p.iss);
    var pages = one(p.pg).split(/[-\u2013]/), first = one(pages[0]), last = one(pages[1]);
    if (last && /^\d+$/.test(first + last) && last.length < first.length) last = first.slice(0, first.length - last.length) + last;   /* 1696-700 -> 1700 */
    add('SP', first);
    add('EP', last);
    var doi = doiOf(p), pmid = /^\d{1,9}$/.test(one(p.pmid)) ? one(p.pmid) : '';
    add('DO', doi);
    add('AN', pmid);
    if (pmid) add('DB', 'PubMed');
    add('UR', pmid ? 'https://pubmed.ncbi.nlm.nih.gov/' + pmid + '/' : doi ? 'https://doi.org/' + encodeURI(doi) : '');
    if (one(item.line)) add('N1', 'I\'d cite this for: ' + one(item.line));
    if (p.pre) add('N1', 'Preprint.');
    if (one(item.flag)) add('N1', 'Reading Desk: ' + one(item.flag));
    if (!authors.whole) add('N1', 'Reading Desk: only the first and last author were known when this was exported. Add the others before citing.');
    out.push('ER  - ', '');
    return out.join('\r\n') + '\r\n';
  }

  /* CR LF line ends, UTF-8, no abstract. */
  function ris(items) { return (items || []).map(risRecord).join(''); }

  /* "Alpha 2026", then what names the paper beyond doubt. */
  function citation(paper) {
    var who = one(paper.fa) || 'No author given';
    var parts = [who + (yearOf(paper) ? ' ' + yearOf(paper) : '') + '.'];
    if (plain(paper.t)) parts.push(plain(paper.t) + '.');
    if (one(paper.j)) parts.push(one(paper.j) + '.');
    if (/^\d{1,9}$/.test(one(paper.pmid))) parts.push('PMID ' + one(paper.pmid) + '.');
    if (doiOf(paper)) parts.push('doi:' + doiOf(paper));
    return parts.join(' ');
  }

  /* The reader's own lines as plain text, under the question each paper is filed with.
     answers: {"Q2": "the reader's own answer"}. day: "YYYY-MM-DD". */
  function outline(items, answers, day) {
    var groups = {}, order = [];
    (items || []).forEach(function (item) {
      var q = one(item.q);
      if (!groups[q]) { groups[q] = []; order.push(q); }
      groups[q].push(item);
    });
    order.sort(function (a, b) {
      var na = /^Q(\d+)$/.exec(a), nb = /^Q(\d+)$/.exec(b);
      if (na && nb) return Number(na[1]) - Number(nb[1]);
      if (na || nb) return na ? -1 : 1;
      return a === '' ? 1 : b === '' ? -1 : a < b ? -1 : a > b ? 1 : 0;
    });
    var out = ['My own lines on the papers I kept', 'Written out from Reading Desk on ' + longDay(day) + '.',
      'Every line below is the reader\u2019s own. The rest only names each paper.', ''];
    order.forEach(function (q) {
      out.push(groupName(q));
      var answer = answers && one(answers[q]);
      if (answer) out.push('My answer so far: ' + answer);
      out.push('');
      groups[q].forEach(function (item) {
        out.push('- ' + (one(item.line) ? one(item.line) : '(no line yet)'));
        out.push('  ' + citation(item.paper || {}));
      });
      out.push('');
    });
    return out.join('\n');
  }

  RD.kept = {ris: ris, outline: outline};

  /* ======================================================================================
     Part 2. The screen
     ====================================================================================== */

  var doc = root.document;
  if (!doc || typeof RD.route !== 'function' || typeof RD.el !== 'function' || typeof RD.titleRow !== 'function' || !RD.store) return;

  var el = RD.el;
  var store = RD.store;
  var sync = RD.sync || null;            /* absent only if js/sync.js did not load */
  var EUTILS = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/';
  var HALF_YEAR = 182;
  var FLAG_WORDS = {
    retracted: 'PubMed marks this paper as retracted.',
    replaced: 'PubMed marks this paper as retracted and replaced, or corrected and republished.',
    concern: 'PubMed carries an expression of concern about this paper.',
    corrected: 'PubMed lists a correction to this paper.'
  };

  var view = null;                       /* the parts of the screen now on the page */
  var picked = {};                       /* paper ids selected for export; they outlive a redraw */
  var questions = [];                    /* [{id, question, by, written}] once loaded */
  var counter = 0;

  function uid(word) { counter += 1; return 'kept-' + word + '-' + counter; }
  function say(words) { if (typeof RD.say === 'function') RD.say(words); }
  function today() { return RD.dates.today(); }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function two(n) { return n < 10 ? '0' + n : String(n); }
  function count(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

  function button(words, onClick, quiet) {
    return el('button', {type: 'button', class: quiet ? 'kept-quietbtn' : 'kept-button', on: {click: onClick}}, words);
  }

  /* The reader's own day for a full time stamp. */
  function localDay(iso) {
    var d = new Date(iso);
    return isNaN(d.getTime()) ? '' : d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate());
  }

  function typing() {
    var a = doc.activeElement;
    return !!(view && a && view.box.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && a.type !== 'checkbox');
  }

  /* ---------- what is true about the backup, in one line ---------- */

  function statusLine() {
    var s = sync ? sync.state() : {mode: 'device', last: '', waiting: 0, problem: ''};
    var words;
    if (s.mode === 'backed' && s.waiting === 0 && s.last) {
      words = localDay(s.last) === today() ? 'Backed up today.' : 'Backed up. Last checked ' + RD.dates.show(localDay(s.last)) + '.';
    } else if (s.mode === 'backed' && !s.last && !s.problem) {
      words = 'On this device only until the first backup has finished.';
    } else {
      words = 'On this device only.';
      if (s.waiting > 0) words = 'On this device only: ' + (s.waiting === 1 ? '1 change is' : s.waiting + ' changes are') + ' waiting to be backed up.';
    }
    return {words: words, problem: s.problem, state: s};
  }

  function drawStatus() {
    if (!view) return;
    var box = view.status, line = statusLine();
    var now = [line.words, line.problem, line.state.mode, line.state.waiting > 0, sync ? sync._hasKey() : false].join('|');
    if (view.statusNow === now) return;        /* the same words: leave them, so that a screen reader is not told twice */
    view.statusNow = now;
    clear(box);
    box.appendChild(el('p', {class: 'kept-status', id: 'kept-status', text: line.words}));
    if (line.problem) box.appendChild(el('p', {class: 'kept-problem', id: 'kept-problem', text: line.problem}));
    var acts = el('p', {class: 'kept-act'});
    if (sync && sync._hasKey() && (line.problem || line.state.waiting > 0)) {
      acts.appendChild(button('Try again', function () {
        say('Trying the backup again.');
        sync.now().then(function () { say(statusLine().words); });
      }));
    }
    if (line.problem || line.state.waiting > 0) acts.appendChild(button('Export a copy', exportCopy));
    if (sync && !sync._hasKey() && !sync._fromDisk) acts.appendChild(button('Set up a backup', toBackup, true));
    else if (line.state.mode === 'device' && sync && sync._hasKey()) acts.appendChild(button('Make a new key', toBackup, true));
    if (acts.firstChild) box.appendChild(acts);
  }

  /* Moves the reader to the Backup part of this screen. */
  function toBackup() {
    var target = doc.getElementById('kept-backup');
    if (!target) return;
    target.scrollIntoView();
    target.focus();
  }

  /* ---------- notices about kept papers that the page already holds ---------- */

  function flags() {
    var out = {}, grave = {};
    /* the graver notice wins: a paper that was corrected and then retracted is shown as retracted */
    function add(pmid, kind, words) {
      var how = /retract|replac/.test(kind) ? 3 : /concern/.test(kind) ? 2 : 1;
      if (out[pmid] && grave[pmid] > how) return;
      if (out[pmid] && grave[pmid] === how && out[pmid].indexOf('PubMed ') !== 0) return;     /* the newest of the job's own notices stands */
      out[pmid] = words;
      grave[pmid] = how;
    }
    try {
      var check = store.get('setting:keptcheck');      /* written by Today's weekly check of the kept papers */
      Object.keys((check && check.known) || {}).forEach(function (pmid) {
        if (FLAG_WORDS[check.known[pmid]]) add(pmid, check.known[pmid], FLAG_WORDS[check.known[pmid]]);
      });
    } catch (e) { /* no check yet */ }
    try {
      (RD.data.status().notices || []).forEach(function (n) {           /* what the daily job found */
        if (n && n.pmid && n.text && n.kind !== 'trial') add(String(n.pmid), one(n.kind), one(n.text));
      });
    } catch (e2) { /* no status */ }
    return out;
  }

  /* ---------- one paper ---------- */

  function bringBack(name) {
    var older = store.history(name);
    for (var i = 0; i < older.length; i++) {
      if (older[i].value) { store.set(name, older[i].value); return true; }
    }
    return false;
  }

  function row(entry, notices) {
    var paper = entry.paper, id = paper.id, name = 'kept:' + id;
    var full = null;
    try { full = RD.data && RD.data.find ? RD.data.find(id) : null; } catch (e) { full = null; }
    if (full && full.pmid && !paper.pmid) store.keep(full);        /* PubMed has it now: remember its number */
    var shown = full || paper;
    var li = RD.titleRow(shown, {heading: 'h4', note: entry.classic ? 'classic' : ''});
    li.classList.add('kept-row');
    var title = plain(paper.t) || 'No title';
    var tools = el('div', {class: 'kept-tools'});

    if (paper.pmid && notices[paper.pmid]) tools.appendChild(el('p', {class: 'kept-flag', text: notices[paper.pmid]}));

    /* select it for an export */
    var tick = el('input', {type: 'checkbox', id: uid('tick'), class: 'kept-tick'});
    tick.checked = !!picked[id];
    tick.addEventListener('change', function () {
      if (tick.checked) picked[id] = true; else delete picked[id];
      showPicked();
    });
    tools.appendChild(el('label', {class: 'kept-pick', attr: {'for': tick.id}}, tick, el('span', {text: 'Select'}),
      el('span', {class: 'kept-hide', text: ' for export: ' + title})));

    /* which question it belongs to: the reader decides */
    var select = el('select', {id: uid('q'), class: 'kept-select'});
    function option(value, words) {
      var o = el('option', {text: words});
      o.value = value;
      select.appendChild(o);
    }
    option('', 'No question');
    questions.forEach(function (q) {
      var words = plain(q.question);
      option(q.id, String(q.id).replace(/^Q/, '') + '. ' + (words.length > 64 ? words.slice(0, 62) + '\u2026' : words));
    });
    if (entry.q && !questions.some(function (q) { return q.id === entry.q; })) option(entry.q, groupName(entry.q));
    select.value = entry.q || '';
    select.addEventListener('change', function () {
      change({q: select.value});
      say(select.value ? 'Filed under ' + groupName(select.value) + '.' : 'Filed under no question.');
    });
    var field = el('span', {class: 'kept-field'},
      el('label', {class: 'kept-lab', attr: {'for': select.id}}, 'Question', el('span', {class: 'kept-hide', text: ' for ' + title})), select);

    function change(what) {
      var cur = store.get(name);
      if (!cur) {                 /* removed meanwhile, with the Keep button of its card */
        say('This paper is no longer kept.');
        draw();
        return;
      }
      Object.keys(what).forEach(function (k) { cur[k] = what[k]; });
      store.set(name, cur);
    }

    /* read or not, and the one optional line */
    var readButton = button('', function () {
      var cur = store.get(name);
      if (!cur) { change({}); return; }
      if (cur.read) {
        change({read: false});
        showRead();
        say('Marked as not read.');
      } else {
        change({read: true});
        say('Marked as read.');
        openLine();
      }
    });
    var lineBox = el('div', {class: 'kept-line'});

    function showRead() {
      var cur = store.get(name) || entry;
      readButton.textContent = cur.read ? 'Not read after all' : 'I\u2019ve read it';
      clear(lineBox);
      if (!cur.read) return;
      if (cur.line) {
        lineBox.appendChild(el('p', {class: 'kept-cite'}, el('span', {class: 'kept-lead', text: 'I\u2019d cite this for: '}), String(cur.line), ' ',
          button('Change', openLine, true)));
      } else {
        lineBox.appendChild(button('Say what you\u2019d cite it for', openLine, true));
      }
    }

    function openLine() {
      var cur = store.get(name) || entry;
      readButton.textContent = cur.read ? 'Not read after all' : 'I\u2019ve read it';
      clear(lineBox);
      var input = el('input', {type: 'text', id: uid('line'), class: 'kept-input', attr: {maxlength: '300', autocomplete: 'off'}});
      input.value = cur.line || '';
      function done(save) {
        if (save) {
          change({line: one(input.value)});
          say(one(input.value) ? 'Saved.' : 'Left empty.');
        }
        showRead();
        var next = lineBox.querySelector('button');
        if (next) next.focus();
      }
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') { event.preventDefault(); done(true); }
        if (event.key === 'Escape') { event.preventDefault(); done(false); }
      });
      lineBox.appendChild(el('label', {class: 'kept-lab', attr: {'for': input.id}}, 'I\u2019d cite this for\u2026',
        el('span', {class: 'kept-hide', text: ' (optional) ' + title})));
      lineBox.appendChild(el('span', {class: 'kept-linerow'}, input, button('Save', function () { done(true); }),
        button('Leave it', function () { done(false); }, true)));
      input.focus();
    }

    tools.appendChild(readButton);
    if (entry.classic && /^\d{1,9}$/.test(paper.pmid || '')) {
      tools.appendChild(el('a', {class: 'kept-link', href: '#guide/' + paper.pmid}, 'Its guide', el('span', {class: 'kept-hide', text: ': ' + title})));
    }
    tools.appendChild(button('Remove', function () {
      store.unkeep(id);
      delete picked[id];
      showPicked();
      clear(li);
      li.className = 'kept-row kept-gone';
      var back = button('Bring back', function () {
        bringBack(name);
        say('Back in Kept.');
        draw();
      }, true);
      li.appendChild(el('span', {class: 'kept-quiet', text: 'Removed: '}));
      li.appendChild(el('span', {class: 't'}, RD.inline(String(paper.t || 'No title'))));
      li.appendChild(doc.createTextNode(' '));
      li.appendChild(back);
      say('Removed. It can be brought back.');
      back.focus();
    }, true));
    tools.appendChild(field);
    tools.appendChild(lineBox);
    showRead();
    li.appendChild(tools);
    return li;
  }

  /* ---------- the list ---------- */

  function section(box, heading, entries, notices, questionText) {
    var h = el('h3', {class: 'kept-sub'}, heading);
    box.appendChild(h);
    if (questionText) box.appendChild(el('p', {class: 'kept-q', text: questionText}));
    var list = el('ul', {class: 'kept-list'});
    entries.forEach(function (entry) { list.appendChild(row(entry, notices)); });
    box.appendChild(list);
  }

  function showPicked() {
    if (!view || !view.picked) return;
    var n = store.kept().filter(function (e) { return picked[e.paper.id]; }).length;
    view.picked.textContent = n ? 'The two exports take the ' + count(n, 'paper') + ' you selected.'
      : 'Nothing is selected, so the two exports take everything in Kept.';
  }

  function tickAll(on) {
    picked = {};
    if (on) store.kept().forEach(function (e) { picked[e.paper.id] = true; });
    var ticks = view.list.querySelectorAll('input.kept-tick');
    for (var i = 0; i < ticks.length; i++) ticks[i].checked = on;
    showPicked();
    say(on ? 'Everything is selected.' : 'Nothing is selected.');
  }

  function drawList() {
    var box = view.list;
    clear(box);
    view.picked = null;
    var all = store.kept(), notices = flags();
    if (!all.length) {
      box.appendChild(el('p', {class: 'kept-empty', text: 'Nothing is kept on this device yet. Press Keep on any paper and it appears here.'}));
      if (!sync || !sync._hasKey()) {
        box.appendChild(el('p', {class: 'kept-first'}, 'Used this page before? ',
          sync && !sync._fromDisk ? button('Reconnect your backup', toBackup, true) : 'Reconnect your backup',
          ': paste a key for this device under Backup below, and everything returns. Or import a copy you exported.'));
      }
    } else {
      view.picked = el('p', {class: 'kept-quiet', id: 'kept-picked'});
      view.said = el('p', {class: 'kept-said', id: 'kept-said'});
      box.appendChild(el('div', {class: 'kept-bar'},
        el('p', {class: 'kept-act'},
          button('Select all', function () { tickAll(true); }, true),
          button('Select none', function () { tickAll(false); }, true),
          button('Export for EndNote', exportRis),
          button('My lines as an outline', exportOutline)),
        view.picked, view.said));
      if (root.navigator && root.navigator.standalone === true) {
        box.appendChild(el('p', {class: 'kept-quiet', text: 'On an iPhone home-screen page a download can get stuck, so an export is shown as text to copy. For EndNote, export from the Mac.'}));
      }
      showPicked();
    }

    var unread = all.filter(function (e) { return !e.read; });
    var read = all.filter(function (e) { return e.read; });
    if (unread.length) section(box, 'Not read yet', unread, notices, '');
    var groups = {}, extra = [];
    read.forEach(function (e) { (groups[e.q || ''] || (groups[e.q || ''] = [])).push(e); });
    var order = questions.map(function (q) { return q.id; });
    Object.keys(groups).sort().forEach(function (q) { if (q && order.indexOf(q) < 0) extra.push(q); });
    order.concat(extra).forEach(function (q) {
      if (!groups[q]) return;
      var known = questions.filter(function (x) { return x.id === q; })[0];
      var head = /^Q\d+$/.test(q) ? el('a', {href: '#q/' + q}, groupName(q)) : groupName(q);
      section(box, head, groups[q], notices, known ? plain(known.question) : '');
    });
    if (groups['']) section(box, 'Read, no question chosen', groups[''], notices, '');

    var ai = questions.filter(function (q) { return q.by === 'AI' && q.written; })[0];
    if (ai && read.some(function (e) { return e.q; })) {
      box.appendChild(el('p', {class: 'kept-quiet', text: 'The wording of the questions was written by AI on ' + longDay(ai.written) + '. The lines under each paper are yours.'}));
    }

    /* removed papers, with a way back */
    var gone = store._names('kept:').filter(function (x) { return x.removed; })
      .sort(function (a, b) { return a.when < b.when ? 1 : -1; }).slice(0, 50);
    if (gone.length) {
      var list = el('ul', {class: 'kept-list'});
      gone.forEach(function (x) {
        var older = store.history(x.name), last = null;
        for (var i = 0; i < older.length && !last; i++) if (older[i].value) last = older[i].value;
        if (!last) return;
        var li = el('li', {class: 'kept-row kept-gone'}, el('span', {class: 't'}, RD.inline(String(last.paper.t || 'No title'))), ' ',
          el('small', {text: 'removed ' + RD.dates.show(localDay(x.when))}), ' ',
          button('Bring back', function () {
            bringBack(x.name);
            say('Back in Kept.');
            draw();
          }, true));
        list.appendChild(li);
      });
      if (list.firstChild) box.appendChild(el('details', {class: 'kept-removed'}, el('summary', {text: 'Removed'}), list));
    }
  }

  /* ---------- exports ---------- */

  function chosen() {
    var all = store.kept();
    var some = all.filter(function (e) { return picked[e.paper.id]; });
    return some.length ? some : all;
  }

  function toItems(entries) {
    var notices = flags();
    return entries.map(function (e) {
      return {paper: e.paper, line: e.line || '', q: e.q || '', flag: (e.paper.pmid && notices[e.paper.pmid]) || ''};
    });
  }

  function tellExport(words) {
    if (view && view.said) view.said.textContent = words;
    say(words);
  }

  /* Gives the text to the reader as a file. An installed iPhone page can get stuck on a
     download, so there the text is shown to copy instead. */
  function deliver(name, body, type) {
    if (root.navigator && root.navigator.standalone === true) {
      var area = el('textarea', {class: 'kept-copy', attr: {readonly: true, rows: '8', 'aria-label': 'Text to copy: ' + name}});
      area.value = body;
      var old = view.box.querySelector('textarea.kept-copy');
      if (old) old.parentNode.removeChild(old);
      view.list.insertBefore(area, view.list.firstChild);
      area.focus();
      area.select();
      return;
    }
    var address = URL.createObjectURL(new Blob([body], {type: type}));
    var a = el('a', {href: address, attr: {download: name}});
    a.hidden = true;
    doc.body.appendChild(a);
    a.click();
    doc.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(address); }, 60000);
  }

  /* One question to PubMed for the full author lists (a paper line holds only the first and
     the last). A plain GET with no headers of its own; a busy PubMed looks like no connection,
     so it is tried once more. What comes back is data: it is only ever stored and shown as text. */
  function askPubmed(pmids, triesLeft) {
    var options = {credentials: 'omit', referrerPolicy: 'no-referrer'}, timer = 0;
    if (typeof AbortController === 'function') {
      var stopper = new AbortController();
      options.signal = stopper.signal;
      timer = setTimeout(function () { stopper.abort(); }, 20000);
    }
    return fetch(EUTILS + 'esummary.fcgi?db=pubmed&retmode=json&version=2.0&id=' + pmids.join(','), options).then(function (reply) {
      if (!reply.ok) throw new Error('PubMed answered ' + reply.status);
      return reply.text();
    }).then(function (body) {
      clearTimeout(timer);
      return JSON.parse(body.replace(/[\u0000-\u001f]+/g, ' ')).result || {};
    }).then(null, function (err) {
      clearTimeout(timer);
      if (triesLeft > 0) return new Promise(function (go) { setTimeout(go, 2500); }).then(function () { return askPubmed(pmids, triesLeft - 1); });
      throw err;
    });
  }

  /* "van der Vlis TAMB" -> "van der Vlis, TAMB"; a group's name is kept whole (the comma tells EndNote so). */
  function authorName(a) {
    var name = one(a && a.name);
    if (!name) return '';
    if (/collective/i.test(one(a.authtype))) return name + ',';
    return name.replace(/\s+([A-Z]{1,5})(\s+(?:Jr|Sr|2nd|3rd|II|III|IV)\.?)?$/, ', $1$2');
  }

  /* Fills in every author, the journal's full name, volume, issue and pages for the papers that
     lack them, and remembers them with the paper. Resolves whether or not PubMed answered. */
  function fillDetails(entries) {
    var need = entries.filter(function (e) { return /^\d{1,9}$/.test(e.paper.pmid || '') && !(e.paper.au && e.paper.au.length); });
    if (!need.length || typeof fetch !== 'function') return Promise.resolve();
    var slices = [], chain = Promise.resolve();
    for (var i = 0; i < need.length; i += 100) slices.push(need.slice(i, i + 100));
    slices.forEach(function (some, n) {
      chain = chain.then(function () {
        return n ? new Promise(function (go) { setTimeout(go, 600); }) : null;
      }).then(function () {
        return askPubmed(some.map(function (e) { return e.paper.pmid; }), 1);
      }).then(function (result) {
        some.forEach(function (e) {
          var got = result[e.paper.pmid];
          if (!got || got.error || !Array.isArray(got.authors)) return;
          var au = got.authors.map(authorName).filter(Boolean);
          if (!au.length) return;
          var paper = Object.assign({}, e.paper, {au: au});
          if (one(got.fulljournalname)) paper.jf = one(got.fulljournalname);
          if (one(got.volume)) paper.vol = one(got.volume);
          if (one(got.issue)) paper.iss = one(got.issue);
          if (one(got.pages)) paper.pg = one(got.pages);
          store.keep(paper);
        });
      });
    });
    return chain.then(null, function () { /* not this time: the export says which records are incomplete */ });
  }

  function exportRis() {
    if (!chosen().length) return;
    tellExport('Asking PubMed for the full author lists\u2026');
    fillDetails(chosen()).then(function () {
      var items = toItems(chosen());
      var short = items.filter(function (item) { return !authorsOf(item.paper).whole; }).length;
      deliver('reading-desk-' + today() + '.ris', ris(items), 'application/x-research-info-systems');
      tellExport('Exported ' + count(items.length, 'paper') + ' for EndNote. Open the file with EndNote.' +
        (short ? ' For ' + short + ' of them only the first and last author are known, because PubMed could not be asked or does not have them. Their notes say so.' : ''));
    });
  }

  function exportOutline() {
    var items = toItems(chosen());
    if (!items.length) return;
    var answers = {};
    items.forEach(function (item) {
      var a = item.q ? store.get('answer:' + item.q) : null;
      if (a && a.text) answers[item.q] = a.text;
    });
    deliver('reading-desk-my-lines-' + today() + '.txt', outline(items, answers, today()), 'text/plain');
    tellExport('Exported your own lines on ' + count(items.length, 'paper') + '.');
  }

  function exportCopy() {
    deliver('reading-desk-copy-' + today() + '.json', JSON.stringify(store.exportAll(), null, 1), 'application/json');
    store.set('setting:copy', {day: today()});
    say('Exported a copy of everything this page remembers. Keep it somewhere other than GitHub.');
    drawCopies();
  }

  function importFile(file, said) {
    if (!file) return;
    if (file.size > 20000000) {
      said.textContent = 'That file is too large to be a copy from this page.';
      say(said.textContent);
      return;
    }
    var reading = typeof file.text === 'function' ? file.text() : new Promise(function (done, fail) {
      var reader = new FileReader();
      reader.onload = function () { done(String(reader.result)); };
      reader.onerror = fail;
      reader.readAsText(file);
    });
    reading.then(function (body) {
      var obj = null, result, library = JSON.stringify(store.get('setting:library'));
      try { obj = JSON.parse(body); } catch (e) { obj = null; }
      result = obj === null ? {understood: false} : store.importAll(obj);
      var words;
      if (!result.understood) {
        words = 'That file is not one this page can read. It takes a copy exported from this page, or a list of papers shaped like {"papers": [{"pmid": "\u2026", "doi": "\u2026", "title": "\u2026"}]}.';
      } else if (!result.added) {
        words = result.leftOut && result.leftOut === result.records ? 'Nothing in that file could be used.'
          : 'Nothing new in that file: everything ' + (result.leftOut ? 'the page can use' : 'in it') + ' is here already.';
      } else if (obj && Array.isArray(obj.entries)) {
        words = 'Brought in ' + count(result.added, 'change') + '. ' + (result.kept ? count(result.kept, 'paper') + (result.kept === 1 ? ' is' : ' are') + ' new in Kept.' : 'No paper is new in Kept.');
      } else {
        words = 'Added ' + count(result.kept, 'paper') + ' to Kept, under \u201cNot read yet\u201d.';
      }
      if (result.leftOut) {
        words += ' ' + count(result.leftOut, 'record') + ' could not be used' + (obj && Array.isArray(obj.entries) ? '.' : ', because the page needs a PubMed ID or a DOI for each paper.');
      }
      /* an imported file can set where "Full text" goes: never let that happen unsaid */
      var link = store.get('setting:library');
      if (JSON.stringify(link) !== library) {
        if (link && typeof link === 'object') link = link.template || link.pattern || link.value || link.url;
        words += ' It also changed your library link: \u201cFull text\u201d now goes through ' + (one(link) || 'no library') +
          '. If that is not your library, change it under How it works.';
      }
      if (store._unsaved()) words += ' ' + store._unsaved();
      draw();
      var now = doc.getElementById('kept-import-said');
      if (now) now.textContent = words;
      say(words);
    }, function () {
      said.textContent = 'That file could not be opened.';
      say(said.textContent);
    });
  }

  /* ---------- copies: export everything, import, and the twice-yearly reminder ---------- */

  function drawCopies() {
    if (!view) return;
    var box = view.copies;
    clear(box);
    box.appendChild(el('h3', {class: 'kept-sub', id: 'kept-copies'}, 'Copies'));
    var has = store.kept().length > 0 || store._names('answer:').length > 0;
    var copy = store.get('setting:copy'), visit = store.get('visit');
    var since = (copy && copy.day) || (visit && visit.first) || '';
    var backed = sync && sync.state().mode === 'backed';
    if (has && since && RD.dates.diff(today(), since) >= HALF_YEAR) {
      box.appendChild(el('p', {class: 'kept-half', id: 'kept-half'},
        (backed ? 'Twice a year, save a copy somewhere other than GitHub: if the account were ever lost, the backup would go with it. '
          : 'Twice a year, save a copy somewhere other than this device. ') +
        (copy && copy.day ? 'The last one was on ' + longDay(copy.day) + '. ' : 'None has been saved yet. ') +
        'Export a copy and put it on a USB stick or another drive.'));
      box.appendChild(el('p', {class: 'kept-act'}, button('Export a copy', exportCopy),
        button('Ask me again in six months', function () {
          store.set('setting:copy', {day: today()});
          say('Noted.');
          drawCopies();
        }, true)));
    } else {
      box.appendChild(el('p', {text: 'A copy holds everything this page remembers about you: kept papers, your lines and answers, classics read, and settings. It never holds a key. Without a backup, Export and Import are how you move to another device.'}));
      box.appendChild(el('p', {class: 'kept-act'}, button('Export a copy', exportCopy)));
    }
    var file = el('input', {type: 'file', id: 'kept-file', class: 'kept-file', attr: {accept: '.json,application/json'}});
    var said = el('p', {class: 'kept-said', id: 'kept-import-said'});
    file.addEventListener('change', function () {
      importFile(file.files && file.files[0], said);
      file.value = '';
    });
    box.appendChild(el('p', {class: 'kept-importrow'},
      el('label', {class: 'kept-lab', attr: {'for': 'kept-file'}}, 'Import a copy, or a list of papers (a .json file)'), ' ', file));
    box.appendChild(said);
  }

  /* ---------- the private backup: its state and the walk-through for a key ---------- */

  function drawBackup() {
    if (!view) return;
    var box = view.backup;
    /* Leave it alone while a pasted key is waiting in the box, and when nothing in it would change. */
    var waiting = box.querySelector('#kept-key');
    if (waiting && waiting.value) return;
    var now = sync ? [sync._hasKey(), sync.state().mode, sync.state().problem !== '', sync._repo()].join('|') : 'none';
    if (view.backupNow === now) return;
    view.backupNow = now;
    clear(box);
    var heading = el('h3', {class: 'kept-sub', id: 'kept-backup', tabindex: '-1'}, 'Backup');
    box.appendChild(heading);
    if (!sync) {
      box.appendChild(el('p', {text: 'The backup part of the page did not load. Reload the page. Export and Import below still work.'}));
      return;
    }
    if (sync._fromDisk) {
      box.appendChild(el('p', {id: 'kept-disk', text: 'This page was opened from disk. A key cannot be used here, because other files on this computer could read it. Open the page at its web address to back up. Export and Import below work without a key. What you keep or write here can be read by other web pages opened from this disk, so do your keeping at the web address.'}));
      return;
    }
    if (store._temporary) {
      box.appendChild(el('p', {text: 'This browser is not letting the page store anything (a private window?). What you keep now is forgotten when the window closes, and a key cannot be held.'}));
      return;
    }
    var repo = sync._repo(), state = sync.state();
    if (sync._hasKey()) {
      box.appendChild(el('p', {text: 'This device has a key for ' + (repo || 'the notes repository') +
        '. The key stays on this device: it is never put in the backup, an export, a link or a log.'}));
      box.appendChild(el('p', {class: 'kept-act'},
        button(state.problem ? 'Try again' : 'Back up now', function () {
          say('Backing up.');
          sync.now().then(function () { say(statusLine().words); });
        }),
        button('Forget this device\u2019s key', function () {
          sync.forget();
          say('The key is gone from this device. What the page remembers stays. Delete the key on GitHub too, under Settings, Developer settings.');
          view.backupNow = '';
          drawBackup();
          drawStatus();
          toBackup();
        }, true)));
      if (state.mode !== 'device') return;
      box.appendChild(el('p', {class: 'kept-lead', text: 'To make a new key:'}));
    } else {
      box.appendChild(el('p', {text: 'Until a backup is set up, what you keep lives in this browser only. Clearing the browser loses it, and an iPhone may clear it by itself after some weeks without a visit. A private repository on GitHub keeps it safe and joins your devices.'}));
    }

    /* An ordinary text box, hidden by the style sheet. A "password" box would invite the browser
       to save the key and carry it to other devices, and the key must stay on this one. */
    var input = el('input', {type: 'text', id: 'kept-key', class: 'kept-input kept-secret',
      attr: {autocomplete: 'off', autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false'}});
    var said = el('p', {class: 'kept-problem', id: 'kept-key-said', role: 'alert'});
    var go = button('Connect', connect);
    go.id = 'kept-connect';
    function connect() {
      go.disabled = true;
      view.connecting = true;
      said.textContent = 'Checking the key with GitHub\u2026';
      sync.connect(input.value).then(function (now) {
        input.value = '';
        view.connecting = false;
        draw();
        say(now.problem ? now.problem : 'Connected. ' + statusLine().words);
        var top = doc.getElementById('kept-h');
        if (top) top.focus();
      }, function (err) {
        view.connecting = false;
        go.disabled = false;
        input.value = '';
        said.textContent = err && err.message ? err.message : 'The key could not be checked.';
        input.focus();
      });
    }
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') { event.preventDefault(); connect(); }
    });

    box.appendChild(el('ol', {class: 'kept-steps'},
      el('li', {}, el('a', {id: 'kept-form', href: sync.formLink(), attr: {target: '_blank', rel: 'noopener noreferrer'}}, 'Open GitHub\u2019s form for a new key'),
        '. It opens in a new tab, already filled in: the key\u2019s name, Contents set to \u201cRead and write\u201d, and no expiry date. GitHub may ask you to sign in first.'),
      el('li', {}, 'Two choices are left for you to make by hand. Under \u201cRepository access\u201d choose ', el('b', {text: 'Only select repositories'}),
        '. Then pick ', el('b', {text: repo || 'your notes repository'}), ' from the list, and no other.'),
      el('li', {}, 'Check that Expiration says \u201cNo expiration\u201d, press \u201cGenerate token\u201d, and copy the key that GitHub shows. It is shown once.'),
      el('li', {}, el('label', {class: 'kept-lab', attr: {'for': 'kept-key'}}, 'Paste the key here, on this device:'), ' ',
        el('span', {class: 'kept-linerow'}, input, go))));
    box.appendChild(said);
    box.appendChild(el('p', {class: 'kept-quiet', text: 'The key stays on this device: it is never put in the backup, an export, a link or a log. Never send it to yourself or type it anywhere else. Make a separate key on each device in the same way, so that a lost phone can be cut off alone.'}));

    /* where the backup goes, for a page that has moved or cannot tell */
    var repoInput = el('input', {type: 'text', id: 'kept-repo', class: 'kept-input', attr: {autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', placeholder: 'owner/reading-desk-notes'}});
    repoInput.value = repo;
    var repoSaid = el('span', {class: 'kept-quiet', role: 'status'});
    var details = el('details', {class: 'kept-where'}, el('summary', {text: repo ? 'The backup goes to ' + repo : 'Which repository holds your notes?'}),
      el('p', {}, el('label', {class: 'kept-lab', attr: {'for': 'kept-repo'}}, 'The private repository, as owner/name:'), ' ',
        el('span', {class: 'kept-linerow'}, repoInput, button('Use this one', function () {
          if (sync._setRepo(repoInput.value)) { say('Noted.'); view.backupNow = ''; drawBackup(); }
          else repoSaid.textContent = ' Write it as owner/name: your GitHub user name, a slash, then reading-desk-notes.';
        })), repoSaid));
    if (!repo) details.open = true;
    box.appendChild(details);
  }

  /* ---------- the whole screen ---------- */

  function draw() {
    if (!view || !view.box.isConnected) return;
    view.stale = false;
    drawStatus();
    drawList();
    drawBackup();
    drawCopies();
  }

  function render(main) {
    var box = el('section', {class: 'kept', attr: {'aria-labelledby': 'kept-h'}});
    view = {box: box, status: el('div', {class: 'kept-statusbox', role: 'status'}), list: el('div', {class: 'kept-papers'}),
      backup: el('section', {class: 'kept-backup'}), copies: el('section', {class: 'kept-copies'}),
      picked: null, said: null, stale: false, connecting: false};
    box.appendChild(el('h2', {class: 'kept-h', id: 'kept-h', tabindex: '-1'}, 'Kept'));
    box.appendChild(view.status);
    box.appendChild(view.list);
    box.appendChild(view.backup);
    box.appendChild(view.copies);
    /* things that arrived from another device while the reader was typing are shown when the typing ends */
    box.addEventListener('focusout', function () {
      setTimeout(function () { if (view && view.box === box && view.stale && !typing()) draw(); }, 0);
    });
    main.appendChild(box);
    draw();
    /* the wording of the questions, for the headings and the chooser */
    var mine = view;
    try {
      Promise.resolve(RD.data.questions()).then(function (list) {
        var found = (Array.isArray(list) ? list : []).filter(function (q) { return q && /^Q\d+$/.test(q.id || ''); })
          .map(function (q) { return {id: q.id, question: String(q.question || ''), by: q.by || '', written: q.written || ''}; });
        var changed = JSON.stringify(found) !== JSON.stringify(questions);
        questions = found;
        if (changed && view === mine && !typing()) draw();
      }, function () { /* the questions did not load: the chooser shows what it knows */ });
    } catch (e) { /* no data loader: carry on without the wording */ }
  }

  store.onChange(function (info) {
    if (!view || !view.box.isConnected) return;
    drawStatus();
    if (!info.remote && !info.tab) return;        /* the reader's own change here: the row already shows it */
    if (typing() || view.connecting) view.stale = true; else draw();
  });
  if (sync) {
    sync._watch(function () {
      if (!view || !view.box.isConnected) return;
      drawStatus();
      if (!typing() && !view.connecting) drawBackup();
    });
  }

  RD.route('kept', {title: 'Kept', render: render});
})(typeof window !== 'undefined' ? window : this);
