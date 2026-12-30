/* Reading Desk: classics.js
 *
 * The Classics screen, the thirteen question pages, the five shelves, the reading
 * guides, this week's classic (shown on Today) and the memory question.
 *
 * It reads three files written during the build and one the daily job keeps alive:
 *   data/classics.js        every work, its home (a question or a shelf) and its one line
 *   data/questions.js       the thirteen questions
 *   data/guides/<home>.js   the guides, loaded only when one is opened
 *   data/living.js          newest papers on each question, trials, "builds on now"
 *
 * Four fields of data/classics.js are optional and are used when they are there:
 *   notes_by   (top level) the sentence that says who wrote the one-line notes, and when
 *   free       a work's free copy in PubMed Central, "PMC1234567"
 *   no_guide   why a work has no guide, in a sentence
 *   mentions   {"Nuttin 2003": "12762871"}: papers a work's notes name, so that each name can be a link
 *
 * Routes: #classics (and #classics/read, the first-use list), #q/<id>, #shelf/<id>, #guide/<pmid>.
 * For Today it gives RD.classic.panel() and RD.classic.memoryLine().
 *
 * What the reader does is kept by RD.store under these names:
 *   classic:<pmid>     {state: "read" | "notnow" | "known" | "", when}   ("" = put back in the queue)
 *   memory:<pmid>      {step, due, ignored, shown, opened}               (due "" = no more questions)
 *   answer:<Q>         {text, when}
 *   setting:question   "Q2", the question being worked through
 *   setting:weekly     {pmid, why, since, read}, so that this week's classic stays until it is acted on
 *   setting:memory     "on" | "off"
 *   setting:firstlist  {when}, once the first-use list has been opened or skipped
 *
 * Which classic comes next is decided by RD.pick.classic, and which memory question
 * by RD.pick.memory (both in pick.js). This file calls them and stores the outcomes.
 *
 * Nothing here is ever overdue, counted or scored. Text never becomes markup: it goes
 * on the page through RD.el and RD.inline only. The look is in css/classics.css, which
 * index.html names.
 */
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD) { return; }

  var PUBMED = 'https://pubmed.ncbi.nlm.nih.gov/';
  var DOI = 'https://doi.org/';
  var PMC = 'https://pmc.ncbi.nlm.nih.gov/articles/';
  var TRIALS = 'https://clinicaltrials.gov/study/';

  // A memory question comes back after 1 week, 1 month, 4 months, 1 year and 2 years.
  var GAPS = [7, 30, 120, 365, 730];
  var GAP_WORDS = ['a week', 'a month', 'four months', 'a year', 'two years'];
  var IGNORED_LIMIT = 10;          // unopened this many days in a row, the memory line hides itself
  var DEFAULT_QUESTION = 'Q2';     // the question worked through until the reader picks another

  // The one-line notes in data/classics.js say when they were written ("notes_by").
  // This sentence is used only if that file does not.
  var NOTES_BY = 'The one-line notes on each work were written by AI on 29 December 2026 from abstracts and free full text.';

  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
    'September', 'October', 'November', 'December'];
  var NUMBERS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve',
    'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen', 'Twenty'];

  // ---------------------------------------------------------------- small helpers

  var counter = 0;
  function uid(stem) { counter += 1; return 'cl-' + stem + '-' + counter; }

  // RD.el with two comforts: children may be lists, and empty ones are skipped.
  function h(tag, attrs) {
    var args = [tag, attrs || {}];
    for (var i = 2; i < arguments.length; i++) { pushKid(args, arguments[i]); }
    return RD.el.apply(RD, args);
  }
  function pushKid(list, kid) {
    if (kid === null || kid === undefined || kid === false || kid === '') { return; }
    if (Array.isArray(kid)) { kid.forEach(function (k) { pushKid(list, k); }); return; }
    list.push(typeof kid === 'number' ? String(kid) : kid);
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  // A fault is said on the page in plain words; the detail goes to the console, for whoever repairs the page.
  function complain(err) { if (err && window.console && console.error) { console.error(err); } }

  function get(name) { return RD.store.get(name); }
  function set(name, value) { RD.store.set(name, value); }
  function today() { return RD.dates.today(); }
  function say(text) { if (RD.say) { RD.say(text); } }
  function dayOf(when) { return String(when || '').slice(0, 10); }

  // "2026-12-30" -> "30 December 2026"; "2030-12" -> "December 2030". Dates stay text.
  function longDate(day) {
    var m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(String(day || ''));
    if (!m) { return String(day || ''); }
    var out = m[1];
    if (m[2] && MONTHS[Number(m[2]) - 1]) { out = MONTHS[Number(m[2]) - 1] + ' ' + out; }
    if (m[2] && m[3]) { out = String(Number(m[3])) + ' ' + out; }
    return out;
  }
  function shortDate(when) {
    var day = dayOf(when);
    return /^\d{4}-\d{2}-\d{2}$/.test(day) ? RD.dates.show(day) : day;
  }

  // PubMed ends every title with a full stop. The page leaves it off, as the cards do.
  function titleOf(w) {
    var t = String((w && w.t) || '').trim();
    if (/[^.]\.$/.test(t) && !/\b(?:[A-Za-z]\.){2,}$/.test(t)) { t = t.slice(0, -1); }
    return t;
  }

  function isPmid(x) { return /^\d{1,9}$/.test(String(x === undefined || x === null ? '' : x)); }
  function isQuestion(home) { return /^Q\d+$/.test(String(home || '')); }

  // "Mayberg HS" -> "Mayberg". A surname alone is left as it is.
  function surname(fa) { return String(fa || '').replace(/\s+[A-Z]{1,5}$/, ''); }
  function labelOf(w) { return w.label || (surname(w.fa) + ' ' + w.year); }
  function cleanDoi(doi) {
    return String(doi || '').toLowerCase().replace(/^https?:\/\/(dx\.)?doi\.org\//, '').replace(/[\u2010-\u2015\u2212]/g, '-');
  }
  function doiUrl(doi) { return DOI + encodeURIComponent(cleanDoi(doi)); }

  // A link to PubMed. Every author and year on these screens is shown through this,
  // so that each one carries its PubMed ID.
  function pubmedLink(pmid, text) {
    var shows = String(text).indexOf(String(pmid)) >= 0;       // "PMID 123": the number is already there to read
    return h('a', {class: 'cl-cite' + (shows ? ' cl-num' : ''), href: PUBMED + pmid + '/', title: 'PubMed ID ' + pmid,
      data: {pmid: String(pmid)}}, text);
  }
  function cite(w) { return isPmid(w.pmid) ? pubmedLink(w.pmid, labelOf(w)) : null; }

  // A classic in the shape the store keeps papers in.
  function paperOf(w) {
    var doi = cleanDoi(w.doi);
    return {id: doi || ('pmid:' + w.pmid), pmid: String(w.pmid || ''), doi: doi, t: w.t || '', fa: surname(w.fa),
      la: '', j: w.j || '', d: String(w.year || ''), cl: [], free: w.free || ''};
  }

  // ---------------------------------------------------------------- written text

  var PMID_RUN = /\bPMIDs?:?\s*\d{1,9}(?:(?:\s*[,;]\s*|\s+and\s+)\d{5,9})*/;
  var NOT_A_NAME = /^(January|February|March|April|May|June|July|August|September|October|November|December) /;

  // Names that can be turned into links: "Nuttin 2003" -> its PubMed ID.
  // A name shared by two works is left out: better plain text than a guess.
  function nameIndex(works) {
    var seen = {}, map = {};
    works.forEach(function (w) {
      var name = labelOf(w);
      if (!isPmid(w.pmid) || NOT_A_NAME.test(name)) { return; }
      seen[name] = (seen[name] || 0) + 1;
      map[name] = String(w.pmid);
    });
    Object.keys(seen).forEach(function (name) { if (seen[name] > 1) { delete map[name]; } });
    return map;
  }
  function finder(map) {
    var names = Object.keys(map).sort(function (a, b) { return b.length - a.length; });
    var escaped = names.map(function (n) { return n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); });
    var source = (escaped.length ? '(' + escaped.join('|') + ')(?![A-Za-z0-9])|' : '') + '(' + PMID_RUN.source + ')';
    return {map: map, re: new RegExp(source, 'g'), named: escaped.length > 0};
  }

  // How the notes name a paper: "Mayberg 2005 (PMID 15748841)", "van den Munckhof 2013 (PMID ...)",
  // "(van Westen 2015, PMID 26317062)". The name and year are found just in front of the number.
  var LETTER = 'A-Za-z\\u00C0-\\u024F';
  var SURNAME = '[A-Z\\u00C0-\\u00DE\\u0100-\\u017F][' + LETTER + '\'\\u2019-]+';
  var PARTICLES = '(?:(?:van|von|de|den|der|da|di|del|du|la|le|ten|ter|dos|das)\\s+)*';
  var YEAR = '(?:1[89]|20)\\d\\d[a-z]?';
  var NAME_AT_END = new RegExp('(?:^|[^' + LETTER + '0-9])(' + PARTICLES + SURNAME + '(?:\\s+et al\\.?)?\\s+' + YEAR + ')$');
  var NAME_ANYWHERE = new RegExp('(^|[^' + LETTER + '0-9])(' + PARTICLES + SURNAME + '\\s+' + YEAR + ')(?![0-9])', 'g');
  var PMID_AFTER = /^(?:\s*\(PMIDs?:?\s*(\d{1,9})\)|,\s*PMIDs?:?\s*(\d{1,9})(?!\d|\s*[,;]\s*\d))/;
  // Capital words that stand in front of a year without being anyone's name.
  var NOT_A_SURNAME = /^(?:In|Since|By|Until|From|During|Before|After|Through|Between|Late|Early|Mid|And|To|Of|Around|About|Circa|Spring|Summer|Autumn|Winter|Corrected|Published|Retracted|Replaced|Updated|January|February|March|April|May|June|July|August|September|October|November|December)\s/;

  function escapeForPattern(text) { return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  // The name that a PubMed ID belongs to, when the text in front of the ID ends in one:
  // {name, length}, where length is how many characters at the end of "before" the name takes.
  //   a classic is known by its label ("Feher da Silva 2020"), or by "Everitt and Robbins 2005"
  //   when its label is "Everitt 2005"; any other paper by a surname, with its small words, and a year.
  function nameBefore(before, pmid) {
    var trimmed = before.replace(/\s+$/, '');
    var tail = before.length - trimmed.length;
    var w = D && D.byPmid[String(pmid)];
    var m;
    if (w) {
      var label = labelOf(w);
      var parts = /^(.*\S)\s+(\S+)$/.exec(label);
      var forms = [escapeForPattern(label)];
      if (parts) { forms.push(escapeForPattern(parts[1]) + '\\s+(?:and|&)\\s+' + SURNAME + '\\s+' + escapeForPattern(parts[2])); }
      m = new RegExp('(?:^|[^' + LETTER + '0-9])(' + forms.join('|') + ')$').exec(trimmed);
      if (m) { return {name: m[1], length: m[1].length + tail}; }
    }
    m = NAME_AT_END.exec(trimmed);
    if (!m || NOT_A_SURNAME.test(m[1])) { return null; }
    return {name: m[1], length: m[1].length + tail};
  }

  // Written text as page content. A paper is named in it as "Nuttin 2003 (PMID 12762871)": that
  // becomes the name alone, as a link to PubMed that carries the number (in its title, and
  // printed after it on paper). A number that stands alone, "PMID 12762871", is a link too, and
  // so is a bare name when the data says which paper it is. The rest goes through RD.inline,
  // so nothing written or fetched can turn into markup.
  function prose(text, find) {
    var frag = document.createDocumentFragment();
    text = String(text === undefined || text === null ? '' : text);
    find = find || plainFinder;
    var re = find.re, last = 0, m;
    re.lastIndex = 0;
    while ((m = re.exec(text))) {
      var name = find.named ? m[1] : null;
      var run = find.named ? m[2] : m[1];
      var end = m.index + m[0].length;
      if (name) {
        var before = m.index ? text.charAt(m.index - 1) : '';
        if (/[A-Za-z0-9\u00C0-\u024F]/.test(before)) { continue; }      // the tail of a longer word
        if (m.index > last) { frag.appendChild(RD.inline(text.slice(last, m.index))); }
        // "Lai 2026 (PMID 41923626)": the number written beside the name is the one that counts.
        var beside = PMID_AFTER.exec(text.slice(end));
        if (beside) { end += beside[0].length; }
        frag.appendChild(pubmedLink(beside ? (beside[1] || beside[2]) : find.map[name], name));
      } else {
        var pieces = run.split(/(\d+)/);                       // "PMID ", "123", ", ", "456", ""
        var start = m.index;
        var named = null, more = null;
        if (pieces.length === 3) {                             // one number: is there a name in front of it?
          var lead = text.slice(last, m.index);
          var open = /\(\s*$/.exec(lead);
          var comma = open ? null : /,\s*$/.exec(lead);
          more = open ? /^[,;]\s*(?=\S)/.exec(text.slice(end)) : null;          // "(PMID 123, PMC456)": the rest stays in its brackets
          if (open && (text.charAt(end) === ')' || more)) {
            named = nameBefore(lead.slice(0, open.index), pieces[1]);
            if (named) { start = last + open.index - named.length; end += more ? more[0].length : 1; }
          } else if (comma) {
            named = nameBefore(lead.slice(0, comma.index), pieces[1]);
            if (named) { start = last + comma.index - named.length; }
          }
        }
        if (start > last) { frag.appendChild(RD.inline(text.slice(last, start))); }
        if (named) {
          frag.appendChild(pubmedLink(pieces[1], named.name));
          if (more) { frag.appendChild(document.createTextNode(' (')); }
        } else {
          frag.appendChild(pubmedLink(pieces[1], pieces[0] + pieces[1]));
          for (var i = 2; i < pieces.length; i++) {
            if (i % 2) { frag.appendChild(pubmedLink(pieces[i], pieces[i])); } else if (pieces[i]) { frag.appendChild(document.createTextNode(pieces[i])); }
          }
        }
      }
      last = end;
      re.lastIndex = end;
    }
    if (last < text.length) { frag.appendChild(RD.inline(text.slice(last))); }
    return frag;
  }
  var plainFinder = finder({});

  // The finder for one work: the names every screen knows, plus any the work lists itself.
  function finderFor(d, w) {
    if (!w || !w.mentions) { return d.find; }
    var map = {}, name;
    for (name in d.names) { map[name] = d.names[name]; }
    for (name in w.mentions) { if (isPmid(w.mentions[name])) { map[name] = String(w.mentions[name]); } }
    return finder(map);
  }

  // The mark that stands on every block an AI wrote: who, when, and from what.
  function aiMark(o, from, extra) {
    var by = String((o && o.by) || 'AI');
    var how = '';
    var colon = by.indexOf(':');
    if (colon > 0) { how = by.slice(colon + 1).trim(); by = by.slice(0, colon).trim(); }
    var text = 'Written by ' + by + (o && o.written ? ' on ' + longDate(o.written) : '') + (from ? ' ' + from : '') + '.';
    if (how) { text += ' ' + how.charAt(0).toUpperCase() + how.slice(1) + '.'; }
    // What follows the mark may name a paper ("Miguel 2019 (PMID ...)"), so it is read like any written text.
    return h('p', {class: 'cl-by'}, text, extra ? [' ', prose(extra, (D && D.find) || plainFinder)] : null);
  }
  function guideSource(g) {
    if (g.source === 'full text') { return 'from the free full text'; }
    if (g.source === 'abstract') { return 'from the abstract only'; }
    return g.source ? 'from ' + g.source : '';
  }
  var FROM_BOTH = 'from abstracts and free full text';

  // ---------------------------------------------------------------- data

  var D = null;         // the loaded data, once it is here
  var loading = null;   // the promise while it is on its way

  function quiet(promise, instead) { return promise.then(null, function () { return instead; }); }

  // Classics and the living file. Enough for the weekly classic and the memory line.
  function ready() {
    if (D) { return Promise.resolve(D); }
    if (loading) { return loading; }
    var parts;
    try {
      parts = [RD.data.classics(), quiet(RD.data.living(), {}),
        (RD.store && RD.store.ready) ? quiet(Promise.resolve(RD.store.ready()), null) : null];
    } catch (e) {
      return Promise.reject(e);
    }
    loading = Promise.all(parts).then(function (got) {
      var c = got[0] || {};
      var works = (c.works || []).slice();
      var byPmid = {};
      works.forEach(function (w) { byPmid[String(w.pmid)] = w; });
      var names = nameIndex(works);
      D = {works: works, byPmid: byPmid, shelves: c.shelves || {}, notesBy: c.notes_by || NOTES_BY,
        living: got[1] || {}, names: names, find: finder(names), questions: null, qById: {}};
      loading = null;
      return D;
    }, function (err) { loading = null; throw err; });
    return loading;
  }

  // The same, plus the thirteen questions.
  function readyWithQuestions() {
    return ready().then(function (d) {
      if (d.questions) { return d; }
      return RD.data.questions().then(function (list) {
        // A damaged file delivers nothing. Say so, and do not show a page with its questions missing.
        if (!Array.isArray(list)) { throw new Error('data/questions.js did not deliver the questions.'); }
        d.questions = list;
        d.questions.forEach(function (q) { d.qById[q.id] = q; });
        return d;
      });
    });
  }

  function homeWorks(d, home) {
    return d.works.filter(function (w) { return w.home === home; }).sort(function (a, b) { return (a.order || 0) - (b.order || 0); });
  }
  function homeTitle(d, home) {
    if (d.qById[home]) { return d.qById[home].question; }
    return d.shelves[home] || home;
  }
  function homeHash(home) { return (isQuestion(home) ? '#q/' : '#shelf/') + home; }

  // A work that is not among the classics but is in "What your field builds on now".
  function builtOn(d, pmid) {
    var list = (d.living.builds_on_now && d.living.builds_on_now.works) || [];
    for (var i = 0; i < list.length; i++) {
      if (String(list[i].pmid) === String(pmid)) {
        var w = list[i];
        return {pmid: String(w.pmid), doi: w.doi, t: w.t, fa: w.fa, year: w.year, j: w.j, label: surname(w.fa) + ' ' + w.year,
          home: '', guide: false, line: '', cited_by: w.cited_by, fromLiving: true};
      }
    }
    return null;
  }
  function workOf(d, pmid) { return d.byPmid[String(pmid)] || builtOn(d, pmid); }
  // Every PubMed ID the weekly slot can offer: the classics, then the works the field builds on now.
  function offered(d) {
    var ids = d.works.map(function (w) { return String(w.pmid); });
    ((d.living.builds_on_now && d.living.builds_on_now.works) || []).forEach(function (w) {
      if (isPmid(w.pmid) && !d.byPmid[String(w.pmid)]) { ids.push(String(w.pmid)); }
    });
    return ids;
  }

  // What the daily job has found about a work since the build: [{text, kind}].
  function liveNotices(pmid) {
    var out = [];
    try {
      var s = RD.data.status();
      ((s && s.notices) || []).forEach(function (n) {
        if (n && String(n.pmid) === String(pmid) && n.text) { out.push({text: String(n.text), kind: String(n.kind || '')}); }
      });
    } catch (e) { /* no status yet: no notices to add */ }
    return out;
  }
  var KIND_STEMS = {retracted: /retract/i, replaced: /replac/i, corrected: /correct|errat/i, concern: /concern/i};
  // Every notice about a work, as bold lines: the one found during the build, then any the job
  // has found since. One the build's notice already tells (the same kind of notice, or the same
  // words) is not told a second time.
  function noticeLines(d, w) {
    var texts = [];
    var built = String(w.notice || '');
    if (built) { texts.push(built); }
    liveNotices(w.pmid).forEach(function (n) {
      if (texts.indexOf(n.text) >= 0) { return; }
      if (built && KIND_STEMS[n.kind] && KIND_STEMS[n.kind].test(built)) { return; }
      texts.push(n.text);
    });
    return texts.map(function (t) { return h('p', {class: 'fix'}, prose(t, d.find)); });
  }

  // ---------------------------------------------------------------- what the reader has done

  function stateOf(pmid) {
    var e = get('classic:' + pmid);
    return (e && e.state) ? e : null;
  }
  // For RD.pick.classic: {pmid: {state, when}} for every work the reader has acted on.
  function classicStates(d) {
    var out = {};
    offered(d).forEach(function (pmid) { var e = stateOf(pmid); if (e) { out[pmid] = {state: e.state, when: e.when}; } });
    return out;
  }
  // For RD.pick.memory: {pmid: {step, due, ignored}} for every question still to be asked.
  function memoryStates(d) {
    var out = {};
    d.works.forEach(function (w) {
      var e = get('memory:' + w.pmid);
      if (e && e.due && w.guide) { out[String(w.pmid)] = {step: Number(e.step) || 0, due: e.due, ignored: Number(e.ignored) || 0}; }
    });
    return out;
  }

  // Records one of the three answers to a classic.
  //   read    joins Kept, starts its memory questions; if it is this week's classic, the next comes on Monday
  //   notnow  goes to the back of its queue; the next comes at once
  //   known   never offered again; the next comes at once
  function act(w, what) {
    var day = today();
    var entry = {state: what, when: day};
    if (what === 'read') {
      var paper = paperOf(w);
      if (!RD.store.isKept(paper.id)) {
        RD.store.keep(paper, {q: isQuestion(w.home) ? w.home : '', read: true, classic: true});
        entry.kept = true;                       // so that Undo knows this answer put it in Kept
      } else {
        RD.store.keep(paper, {read: true});      // kept before: its question and its line stay as they are
      }
      var mem = get('memory:' + w.pmid);
      if (w.guide && !(mem && mem.due)) {
        set('memory:' + w.pmid, {step: 0, due: RD.dates.add(day, GAPS[0]), ignored: 0});
      }
    }
    set('classic:' + w.pmid, entry);
    var cur = get('setting:weekly');
    if (cur && String(cur.pmid) === String(w.pmid) && !cur.read) {
      if (what === 'read') {
        set('setting:weekly', {pmid: cur.pmid, why: cur.why || '', since: cur.since || day, read: day});
      } else {
        set('setting:weekly', {pmid: '', why: '', since: day});
      }
    }
  }

  // Takes an answer back: the work returns to its queue as if untouched.
  function undo(w) {
    var e = stateOf(w.pmid);
    if (!e) { return; }
    if (e.state === 'read') {
      if (e.kept) { RD.store.unkeep(paperOf(w).id); }
      var mem = get('memory:' + w.pmid);
      if (mem && mem.due) { set('memory:' + w.pmid, {step: Number(mem.step) || 0, due: '', ignored: 0}); }
    }
    set('classic:' + w.pmid, {state: '', when: today()});
    var cur = get('setting:weekly');
    if (cur && String(cur.pmid) === String(w.pmid) && cur.read) {
      set('setting:weekly', {pmid: cur.pmid, why: cur.why || '', since: cur.since || today()});
    }
  }

  function stateWords(e) {
    if (!e) { return ''; }
    if (e.state === 'read') { return 'read ' + shortDate(e.when); }
    if (e.state === 'known') { return 'known'; }
    if (e.state === 'notnow') { return 'not now'; }
    return '';
  }

  // ---------------------------------------------------------------- this week's classic

  function workingQuestion() { return get('setting:question') || DEFAULT_QUESTION; }

  // The classic to show: {work, why}, or {done: work, day} while waiting for Monday, or null.
  // It is written down when chosen, so that it stays until the reader answers it.
  function currentClassic(d) {
    var day = today();
    var cur = get('setting:weekly');
    if (cur && cur.pmid) {
      var held = workOf(d, cur.pmid);
      if (cur.read) {
        if (held && RD.dates.monday(day) <= dayOf(cur.read)) { return {done: held, day: cur.read}; }
      } else if (held) {
        var st = stateOf(cur.pmid);
        if (!st || st.state === 'notnow') { return {work: held, why: cur.why || ''}; }
      }
    }
    var visit = get('visit') || {};
    var pick = RD.pick.classic({works: d.works, state: classicStates(d), kept: RD.store.kept(), today: day,
      firstUse: visit.first || day, question: workingQuestion(), living: d.living});
    if (!pick || !pick.pmid) { return null; }
    var w = workOf(d, pick.pmid);
    var now = w && stateOf(w.pmid);
    if (!w || (now && now.state !== 'notnow')) { return null; }
    set('setting:weekly', {pmid: String(pick.pmid), why: String(pick.why || ''), since: day});
    return {work: w, why: String(pick.why || '')};
  }

  function guideWord(w) { return w.guide ? '15-minute guide' : 'About this work'; }

  // The block for Today: title, first author and year, journal, any notice in bold,
  // one line on why now, and the four actions.
  function panel() {
    var id = uid('classic');
    var box = h('section', {class: 'classic', attr: {'aria-labelledby': id}},
      h('h2', {id: id}, 'This week\u2019s classic'));
    function broken(err) {
      complain(err);
      while (box.childNodes.length > 1) { box.removeChild(box.lastChild); }
      box.appendChild(h('p', {}, 'The classics did not load. Reload the page; if this stays, How it works says what to check.'));
    }
    if (D) {
      try { fillPanel(box, D, null); } catch (e) { broken(e); }
    } else {
      ready().then(function (d) { fillPanel(box, d, null); }).then(null, broken);
    }
    return box;
  }

  // note = {text, undo} is shown once, straight after an action.
  function fillPanel(box, d, note) {
    while (box.childNodes.length > 1) { box.removeChild(box.lastChild); }
    var cur = currentClassic(d);
    if (note) {
      // The author and year in the note are a link to the work, like every other name on the page.
      var said = note.work && note.text.indexOf(labelOf(note.work)) >= 0 ? note.text.split(labelOf(note.work)) : null;
      box.appendChild(h('p', {class: 'cl-note'}, said ? [said[0], cite(note.work) || labelOf(note.work), said.slice(1).join(labelOf(note.work))] : note.text, ' ',
        note.undo ? h('button', {type: 'button', class: 'cl-link', on: {click: note.undo}}, 'Undo') : null));
    }
    if (!cur) {
      box.appendChild(h('p', {}, 'No classic is waiting. The shelves and the question pages hold the further reading.'));
      box.appendChild(h('p', {class: 'go'}, h('a', {href: '#classics'}, 'Classics')));
      return;
    }
    if (cur.done) {
      box.appendChild(h('p', {}, 'You have read ', cite(cur.done) || labelOf(cur.done), '. The next classic comes on Monday.'));
      box.appendChild(h('p', {class: 'go'}, h('a', {href: '#guide/' + cur.done.pmid}, cur.done.guide ? 'Its guide' : 'About it'),
        h('a', {href: '#classics'}, 'Classics')));
      return;
    }
    var w = cur.work;
    var before = get('setting:weekly');
    function answer(what, said) {
      return function () {
        act(w, what);
        var text = said.replace('%s', labelOf(w));
        say(text);
        fillPanel(box, d, {text: text, work: w, undo: function () {
          undo(w);
          if (before) { set('setting:weekly', before); }
          say('Undone.');
          fillPanel(box, d, null);
          focusFirst(box);
        }});
        focusFirst(box);
      };
    }
    box.appendChild(h('h3', {}, RD.inline(titleOf(w))));
    box.appendChild(h('p', {class: 'src'}, cite(w), w.j ? ', ' + w.j : null));
    noticeLines(d, w).forEach(function (p) { box.appendChild(p); });
    if (w.notice) { box.appendChild(h('p', {class: 'cl-by'}, d.notesBy)); }      // the notice is one of the notes written during the build
    // "Next in the question..." reads on from "Why now:", so its first letter goes small.
    var why = String(cur.why || w.when || '').replace(/^why now:\s*/i, '');
    if (/^[A-Z][a-z ]/.test(why)) { why = why.charAt(0).toLowerCase() + why.slice(1); }
    if (why) { box.appendChild(h('p', {class: 'cl-why'}, 'Why now: ', prose(why, d.find))); }
    box.appendChild(h('p', {class: 'go'},
      h('a', {href: '#guide/' + w.pmid}, guideWord(w)),
      h('button', {type: 'button', on: {click: answer('read', 'Marked %s as read. It is in Kept.')}}, 'I\u2019ve read it'),
      h('button', {type: 'button', on: {click: answer('notnow', '%s went to the back of its queue.')}}, 'Not now'),
      h('button', {type: 'button', on: {click: answer('known', '%s will not be offered again.')}}, 'I know it')));
    if (!get('setting:firstlist')) {
      box.appendChild(h('p', {class: 'cl-first'}, 'Read some of the classics already? ',
        h('a', {href: '#classics/read'}, 'Tick them on one screen'), ', or leave it.'));
    }
  }
  function focusFirst(box) {
    var target = box.querySelector('.go a, .go button') || box.querySelector('a, button');
    if (target && target.focus) { target.focus(); }
  }

  // ---------------------------------------------------------------- the memory question

  // Days in a row on which the line was shown and left closed (the count RD.pick.memory goes by).
  function unopened(d) {
    var days = 0;
    d.works.forEach(function (w) {
      var e = get('memory:' + w.pmid);
      if (e && e.due && Number(e.ignored) > 0) { days += Number(e.ignored); }
    });
    return days;
  }
  function memoryOff(d) { return get('setting:memory') === 'off' || unopened(d) >= IGNORED_LIMIT; }

  // The one question that is due, or null. Counts a day on which the line stayed closed.
  function dueMemory(d) {
    if (memoryOff(d)) { return null; }
    var pick = RD.pick.memory({state: memoryStates(d), today: today()});
    if (!pick || !pick.pmid) { return null; }
    var w = d.byPmid[String(pick.pmid)];
    var e = w && get('memory:' + w.pmid);
    if (!w || !e || !e.due) { return null; }
    var day = today();
    if (e.shown !== day) {
      var ignored = Number(e.ignored) || 0;
      if (e.shown && e.opened !== e.shown) { ignored += 1; }
      e = {step: Number(e.step) || 0, due: e.due, ignored: ignored, shown: day, opened: e.opened || ''};
      if (ignored >= IGNORED_LIMIT) {
        e.shown = '';
        set('memory:' + w.pmid, e);
        set('setting:memory', 'off');
        return null;
      }
      set('memory:' + w.pmid, e);
    }
    return {work: w, entry: e};
  }

  // One closed line for Today: "From memory: one question on Lopes 2014".
  // Returns null when nothing is due. While the data is still loading it returns a
  // hidden element that fills itself in, or stays hidden.
  function memoryLine() {
    var box = h('div', {class: 'memory'});
    function drop(err) {
      complain(err);
      if (box.parentNode) { box.parentNode.removeChild(box); }
    }
    if (D) {
      try { return fillMemory(box, D) ? box : null; } catch (e) { complain(e); return null; }
    }
    box.hidden = true;
    ready().then(function (d) {
      if (fillMemory(box, d)) { box.hidden = false; } else { drop(null); }
    }).then(null, drop);
    return box;
  }

  function fillMemory(box, d) {
    var due = dueMemory(d);
    if (!due) { return false; }
    var w = due.work;
    var bodyId = uid('mem');
    var body = h('div', {class: 'cl-mem-body', id: bodyId});
    body.hidden = true;
    var filled = false;
    var button = h('button', {type: 'button', class: 'cl-mem-open', attr: {'aria-expanded': 'false', 'aria-controls': bodyId},
      on: {click: function () {
        var open = body.hidden;
        body.hidden = !open;
        button.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open && !filled) { filled = true; openMemory(body, d, w, function () { filled = false; }); }
      }}}, h('span', {}, 'From memory: one question'));
    box.appendChild(h('p', {class: 'cl-mem-line'}, button, ' on ', cite(w)));
    box.appendChild(body);
    return true;
  }

  // again() is called when the question could not be fetched, so that opening the line once more tries again.
  function openMemory(body, d, w, again) {
    var day = today();
    var e = get('memory:' + w.pmid) || {};
    if (e.opened !== day || Number(e.ignored)) {
      set('memory:' + w.pmid, {step: Number(e.step) || 0, due: e.due, ignored: 0, shown: e.shown || day, opened: day});
    }
    body.appendChild(h('p', {class: 'cl-wait'}, 'Fetching the question\u2026'));
    RD.data.guides(w.home).then(function (guides) {
      var g = (guides || {})[String(w.pmid)];
      clear(body);
      if (!g || !g.memory_question) {
        // Nothing to ask: stop asking, so that this line does not stand in the way of the others.
        set('memory:' + w.pmid, {step: Number(e.step) || 0, due: '', ignored: 0});
        body.appendChild(h('p', {}, 'The question for this work is missing, so it will not be asked again.'));
        return;
      }
      var find = finderFor(d, w);
      var answerBox = h('div', {class: 'cl-mem-answer'});
      var show = h('button', {type: 'button', on: {click: function () {
        clear(answerBox);
        // The answer takes the focus: it is read out, and a second press cannot mark the question by accident.
        var answer = h('p', {class: 'cl-mem-a', tabindex: '-1'}, prose(g.memory_answer || 'No answer was written for this question.', find));
        answerBox.appendChild(answer);
        answerBox.appendChild(h('p', {class: 'act'},
          h('button', {type: 'button', on: {click: function () { settle(true); }}}, 'Got it'),
          h('button', {type: 'button', on: {click: function () { settle(false); }}}, 'Lost it')));
        answer.focus();
      }}}, 'Show the answer');
      function settle(got) {
        var now = get('memory:' + w.pmid) || e;
        var step = Number(now.step) || 0;
        var text;
        if (got && step >= GAPS.length - 1) {
          set('memory:' + w.pmid, {step: GAPS.length, due: '', ignored: 0});
          text = 'That was the last question on this work.';
        } else {
          step = got ? step + 1 : Math.max(0, step - 1);
          set('memory:' + w.pmid, {step: step, due: RD.dates.add(today(), GAPS[step]), ignored: 0});
          text = (got ? 'The next question on it comes in ' : 'No matter. It comes back in ') + GAP_WORDS[step] + '.';
        }
        clear(answerBox);
        answerBox.appendChild(h('p', {class: 'cl-note'}, text, ' ', h('a', {href: '#guide/' + w.pmid}, 'Its guide')));
        say(text);
      }
      body.appendChild(h('p', {class: 'cl-mem-q'}, prose(g.memory_question, find)));
      body.appendChild(aiMark(g, guideSource(g), 'The question and its answer.'));
      answerBox.appendChild(h('p', {class: 'act'}, show));
      body.appendChild(answerBox);
    }).then(null, function (err) {
      complain(err);
      clear(body);
      body.appendChild(h('p', {class: 'cl-note'}, 'The question could not be fetched. Check the connection, then close this line and open it again.'));
      again();
    });
  }

  // ---------------------------------------------------------------- lists of works

  // One work in a reading list: title (opens its guide), author and year (PubMed),
  // journal, its role, any notice, and its one line.
  //   opts.role  its part in the argument (core works of a question)
  //   opts.full  also its weak point and when to read it (shelves)
  //   opts.more  true for works printed without their one line (the long tail of a question)
  function workItem(d, w, opts) {
    opts = opts || {};
    var find = finderFor(d, w);
    var st = stateWords(stateOf(w.pmid));
    var line = w.line || w.why || '';
    return h('li', {class: 'cl-work' + (opts.more ? ' cl-more' : '')},
      h('div', {class: 'cl-line'},
        h('p', {class: 'cl-wt'}, h('a', {href: '#guide/' + w.pmid}, RD.inline(titleOf(w)))),
        h('p', {class: 'cl-ws'}, cite(w), w.j ? h('span', {class: 'cl-j'}, ', ' + w.j) : null,
          opts.role ? [' \u00b7 ', h('b', {}, opts.role)] : null,
          w.guide ? h('span', {class: 'cl-ng'}, ' \u00b7 reading guide') : null,
          st ? h('span', {class: 'cl-st'}, ' \u00b7 ' + st) : null)),
      noticeLines(d, w),
      line ? h('p', {class: 'cl-wl'}, prose(line, find)) : null,
      (opts.full && w.weak) ? h('p', {class: 'cl-wl'}, h('span', {class: 'cl-k'}, 'Weak point: '), prose(w.weak, find)) : null,
      (opts.full && w.when) ? h('p', {class: 'cl-wl'}, h('span', {class: 'cl-k'}, 'When: '), prose(w.when, find)) : null);
  }
  // A PubMed ID the classics file does not hold: shown as the number alone.
  function bareItem(pmid, role) {
    return h('li', {class: 'cl-work'}, h('p', {class: 'cl-ws'}, pubmedLink(pmid, 'PMID ' + pmid), role ? [' \u00b7 ', h('b', {}, role)] : null));
  }

  // ---------------------------------------------------------------- screens: shared parts

  function screen(main, cls) {
    var box = h('div', {class: 'cl ' + cls});
    main.appendChild(box);
    return box;
  }
  function failed(box) {
    return function (err) {
      complain(err);
      clear(box);
      box.appendChild(h('p', {class: 'cl-wait'}, 'This screen could not load its data. Reload the page; if it stays like this, How it works says what to check.'));
    };
  }
  function waiting(box) { box.appendChild(h('p', {class: 'cl-wait'}, 'Loading\u2026')); }
  // Puts the question or the work in the tab's title, in front of the site's name.
  function retitle(text) {
    var site = document.title.split(' \u00b7 ').pop();
    var name = RD.inline(String(text || '')).textContent.replace(/\s+/g, ' ').trim();
    if (name) { document.title = name + ' \u00b7 ' + site; }
  }
  function crumb() {
    var p = h('p', {class: 'cl-crumb'});
    for (var i = 0; i < arguments.length; i++) {
      if (!arguments[i]) { continue; }
      if (p.firstChild) { p.appendChild(document.createTextNode(' \u00b7 ')); }
      p.appendChild(typeof arguments[i] === 'string' ? document.createTextNode(arguments[i]) : arguments[i]);
    }
    return p;
  }

  // ---------------------------------------------------------------- #classics

  function renderClassics(main, args) {
    if (args && args[0] === 'read') { renderFirstList(main); return; }
    var box = screen(main, 'cl-home');
    waiting(box);
    readyWithQuestions().then(function (d) {
      clear(box);
      var left = h('div', {class: 'cl-main'});
      var right = h('div', {class: 'cl-side'});

      // On first use: the weekly list on one screen, to tick what has been read. Skipping is fine.
      if (!get('setting:firstlist')) {
        var offer = h('div', {class: 'cl-offer'},
          h('p', {}, 'First time here? Tick the classics you have already read, on one screen, so that the weekly slot skips them. Skipping is fine.'),
          h('p', {class: 'act'},
            h('a', {href: '#classics/read'}, 'Show the list'),
            h('button', {type: 'button', on: {click: function () {
              set('setting:firstlist', {when: today(), skipped: true});
              say('Skipped. The list stays at the foot of this screen.');
              left.removeChild(offer);
              var next = left.querySelector('a');
              if (next) { next.focus(); }
            }}}, 'Skip')));
        left.appendChild(offer);
      }

      // The thirteen questions
      var questions = h('ol', {class: 'cl-qs'});
      function drawQuestions() {
        var working = workingQuestion();
        clear(questions);
        d.questions.forEach(function (q) {
          questions.appendChild(h('li', {},
            h('a', {class: 'cl-qlink', href: '#q/' + q.id}, q.question),
            h('p', {class: 'cl-sides-line'}, (q.side_a && q.side_a.title) || '', h('span', {class: 'cl-or'}, ' or '), (q.side_b && q.side_b.title) || ''),
            q.id === working ? h('p', {class: 'cl-st'}, 'The question you are working through') : null));
        });
      }
      drawQuestions();
      left.appendChild(h('h2', {}, (NUMBERS[d.questions.length] || d.questions.length) + (d.questions.length === 1 ? ' open question' : ' open questions')));
      if (d.questions.length) { left.appendChild(aiMark(d.questions[0], '', 'The questions, and the two positions under each.')); }
      left.appendChild(questions);

      // The five shelves
      var shelfIds = Object.keys(d.shelves);
      left.appendChild(h('h2', {}, (NUMBERS[shelfIds.length] || shelfIds.length) + (shelfIds.length === 1 ? ' shelf' : ' shelves') + ' of groundwork'));
      left.appendChild(h('ul', {class: 'cl-shelves'}, shelfIds.map(function (id) {
        return h('li', {}, h('a', {class: 'cl-qlink', href: '#shelf/' + id}, d.shelves[id]));
      })));

      // What the field builds on now, once the job has counted it
      var now = d.living.builds_on_now;
      if (now && now.works && now.works.length) {
        left.appendChild(h('h2', {}, 'What your field builds on now'));
        left.appendChild(h('p', {class: 'cl-by'}, 'The works that the last year of papers in your focus cite most' +
          (now.made ? ', counted on ' + longDate(now.made) : '') + '. Counted by the daily job from reference lists; no AI chose them.'));
        left.appendChild(h('ol', {class: 'cl-now'}, now.works.map(function (w) {
          var known = d.byPmid[String(w.pmid)];
          var shown = known || {pmid: w.pmid, fa: w.fa, year: w.year, label: surname(w.fa) + ' ' + w.year};
          var title = RD.inline(titleOf(w));
          return h('li', {},
            h('p', {class: 'cl-wt'}, known ? h('a', {href: '#guide/' + w.pmid}, title) :
              (isPmid(w.pmid) ? title : h('a', {href: doiUrl(w.doi)}, title))),
            h('p', {class: 'cl-ws'}, isPmid(w.pmid) ? [cite(shown), ', '] : null, w.j || '',
              w.cited_by ? ' \u00b7 cited by ' + w.cited_by + ' of them' : null));
        })));
      }

      // This week's classic, and the two settings that steer it
      right.appendChild(panel());

      var selId = uid('working');
      var select = h('select', {id: selId, class: 'cl-select', on: {change: function () {
        set('setting:question', select.value);
        say('The classic after this one will come from that question.');
        drawQuestions();
      }}}, d.questions.map(function (q, i) {
        return h('option', {attr: {value: q.id}}, (i + 1) + '. ' + q.question);
      }));
      select.value = workingQuestion();
      right.appendChild(h('div', {class: 'cl-set'},
        h('label', {attr: {'for': selId}}, 'The question you are working through'),
        select,
        h('p', {class: 'cl-by'}, 'The weekly classic is one cited by a paper you kept in the last 30 days; failing that, the next in this question; every fourth week, one from the shelves. The one showing stays until you answer it.')));

      var boxId = uid('memory');
      var about = h('p', {class: 'cl-by'});
      var hidItself = unopened(d) >= IGNORED_LIMIT;
      function drawAbout() {
        about.textContent = hidItself ? 'It hid itself after ten days unopened. Tick the box to bring it back.' :
          'One closed line on Today, a week after you read a classic, then after a month, four months, a year and two years. Left closed ten days running, it hides itself.';
      }
      var tick = h('input', {type: 'checkbox', id: boxId, on: {change: function () {
        if (tick.checked) {
          // Start the count of unopened days again, so that the line can come back.
          d.works.forEach(function (w) {
            var e = get('memory:' + w.pmid);
            if (e && e.due && (Number(e.ignored) || e.shown)) { set('memory:' + w.pmid, {step: Number(e.step) || 0, due: e.due, ignored: 0}); }
          });
          set('setting:memory', 'on');
          say('The memory question is on.');
        } else {
          set('setting:memory', 'off');
          say('The memory question is off.');
        }
        hidItself = false;
        drawAbout();
      }}});
      tick.checked = !memoryOff(d);
      drawAbout();
      right.appendChild(h('div', {class: 'cl-set'},
        h('label', {class: 'cl-tick', attr: {'for': boxId}}, tick, h('span', {}, 'Ask me one question from memory about classics I have read')),
        about));

      right.appendChild(h('p', {class: 'cl-foot'}, h('a', {href: '#classics/read'}, 'Tick classics you have already read')));

      box.appendChild(left);
      box.appendChild(right);
    }).then(null, failed(box));
  }

  // The weekly list on one screen, to tick what has been read. Skipping is fine.
  function renderFirstList(main) {
    var box = screen(main, 'cl-first-list');
    waiting(box);
    readyWithQuestions().then(function (d) {
      clear(box);
      if (!get('setting:firstlist')) { set('setting:firstlist', {when: today()}); }
      var ticks = [];
      box.appendChild(crumb(h('a', {href: '#classics'}, 'Classics')));
      box.appendChild(h('h2', {class: 'cl-title'}, 'Classics you have already read'));
      box.appendChild(h('p', {}, 'These are the works meant for the weekly slot. Tick any you have read and they will not be offered there. Nothing else changes: a ticked work is not added to Kept, and no memory question is asked about it. For either, open the work and choose \u201cI\u2019ve read it\u201d.'));
      box.appendChild(h('p', {class: 'act'}, h('a', {href: '#classics'}, 'Skip this')));
      var homes = d.questions.map(function (q) { return q.id; }).concat(Object.keys(d.shelves));
      homes.forEach(function (home) {
        var list = homeWorks(d, home).filter(function (w) { return w.weekly; });
        if (!list.length) { return; }
        box.appendChild(h('h3', {class: 'cl-h'}, homeTitle(d, home)));
        box.appendChild(h('ul', {class: 'cl-ticks'}, list.map(function (w) {
          var id = uid('tick');
          var st = stateOf(w.pmid);
          var input = h('input', {type: 'checkbox', id: id});
          input.checked = !!(st && (st.state === 'read' || st.state === 'known'));
          input.disabled = !!(st && st.state === 'read');
          ticks.push({work: w, input: input});
          return h('li', {},
            h('label', {attr: {'for': id}}, input, ' ', h('span', {}, RD.inline(titleOf(w)))),
            h('p', {class: 'cl-ws'}, cite(w), w.j ? ', ' + w.j : null,
              (st && st.state === 'read') ? h('span', {class: 'cl-st'}, ' \u00b7 ' + stateWords(st)) : null));
        })));
      });
      box.appendChild(h('p', {class: 'act'},
        h('button', {type: 'button', on: {click: function () {
          var day = today();
          ticks.forEach(function (t) {
            var st = stateOf(t.work.pmid);
            if (t.input.checked && !st) { set('classic:' + t.work.pmid, {state: 'known', when: day, how: 'first list'}); }
            if (t.input.checked && st && st.state === 'notnow') { set('classic:' + t.work.pmid, {state: 'known', when: day, how: 'first list'}); }
            if (!t.input.checked && st && st.state === 'known') { set('classic:' + t.work.pmid, {state: '', when: day}); }
          });
          set('setting:firstlist', {when: day, saved: true});
          say('Saved. The weekly slot will skip the works you ticked.');
          RD.go('#classics');
        }}}, 'Save what I ticked'),
        h('a', {href: '#classics'}, 'Skip this')));
    }).then(null, failed(box));
  }

  // ---------------------------------------------------------------- #shelf/<id>

  function renderShelf(main, args) {
    var id = (args && args[0]) || '';
    var box = screen(main, 'cl-shelf');
    waiting(box);
    ready().then(function (d) {
      clear(box);
      box.appendChild(crumb(h('a', {href: '#classics'}, 'Classics'), 'Shelf'));
      if (!d.shelves[id]) {
        box.appendChild(h('p', {}, 'There is no shelf with that name.'));
        return;
      }
      box.appendChild(h('h2', {class: 'cl-title'}, d.shelves[id]));
      box.appendChild(h('p', {class: 'cl-by'}, d.notesBy));
      var list = homeWorks(d, id);
      var weekly = list.filter(function (w) { return w.weekly; });
      var rest = list.filter(function (w) { return !w.weekly; });
      if (weekly.length) {
        box.appendChild(h('h3', {class: 'cl-h'}, 'In reading order'));
        box.appendChild(h('ol', {class: 'cl-works'}, weekly.map(function (w) { return workItem(d, w, {full: true}); })));
      }
      if (rest.length) {
        box.appendChild(h('h3', {class: 'cl-h'}, 'Further reading'));
        box.appendChild(h('ol', {class: 'cl-works'}, rest.map(function (w) { return workItem(d, w, {full: true}); })));
      }
    }).then(null, failed(box));
  }

  // ---------------------------------------------------------------- #q/<id>

  // The finder for one sentence of a question page. The sentence comes with the PubMed IDs it
  // rests on, and they settle two things the general list of names cannot:
  //   a label that two classics share ("Cole 2022") means the one this sentence rests on;
  //   a name that is no classic's label ("Kumar 2018") is the sentence's one paper that is not
  //   a classic, when there is exactly one such name and one such paper. Otherwise it stays text.
  function finderForSentence(d, item) {
    var ids = (item.pmids || []).filter(isPmid).map(String);
    if (!ids.length) { return d.find; }
    var map = {}, name, changed = false, others = [];
    for (name in d.names) { map[name] = d.names[name]; }
    ids.forEach(function (pmid) {
      var w = d.byPmid[pmid];
      if (!w) { others.push(pmid); return; }
      if (map[labelOf(w)] !== pmid) { map[labelOf(w)] = pmid; changed = true; }
    });
    if (others.length === 1) {
      var unknown = {}, m;
      NAME_ANYWHERE.lastIndex = 0;
      while ((m = NAME_ANYWHERE.exec(String(item.s || '')))) {
        var after = String(item.s).slice(m.index + m[0].length);
        if (!map[m[2]] && !NOT_A_SURNAME.test(m[2]) && !PMID_AFTER.test(after)) { unknown[m[2]] = true; }
      }
      var names = Object.keys(unknown);
      if (names.length === 1) { map[names[0]] = others[0]; changed = true; }
    }
    return changed ? finder(map) : d.find;
  }

  // Sentences that flow as one paragraph, each followed by links to the papers it rests on.
  function sentences(d, list) {
    var p = h('p', {class: 'cl-case'});
    (list || []).forEach(function (item, i) {
      if (i) { p.appendChild(document.createTextNode(' ')); }
      p.appendChild(h('span', {class: 'cl-s'}, prose(item.s, finderForSentence(d, item))));
      var ids = (item.pmids || []).filter(isPmid);
      if (ids.length) {
        var refs = h('span', {class: 'cl-refs'}, ' (');
        ids.forEach(function (pmid, n) {
          if (n) { refs.appendChild(document.createTextNode(', ')); }
          var w = d.byPmid[String(pmid)];
          refs.appendChild(w ? cite(w) : pubmedLink(pmid, 'PMID\u00a0' + pmid));
        });
        refs.appendChild(document.createTextNode(')'));
        p.appendChild(refs);
      }
    });
    return p;
  }

  var TABLES = {
    blinded: {
      heading: 'Evidence: each trial\u2019s blinded result beside its open-label one',
      name: 'trial', one: 'trial', many: 'trials',
      cols: [['Trial', 'trial'], ['Target', 'target'], ['n', 'n'], ['Blinded', 'blinded'], ['Open label', 'open_label'],
        ['What counted as response', 'success'], ['Tuned before blinding', 'tuned_before_blinding']]
    },
    held_out: {
      heading: 'Evidence: the result where the signal was found beside the result in held-out patients',
      name: 'study', one: 'study', many: 'studies',
      cols: [['Study', 'study'], ['Signal', 'signal'], ['n', 'n'], ['Where it was found', 'found_in'], ['Held-out patients', 'held_out'],
        ['What counts', 'what_counts'], ['Loop closed', 'loop_closed']]
    }
  };
  var NOT_IN_TABLE_SHOWN = 12;     // trials "not in the table yet" that stand open, and go on paper
  function cellText(v) {
    if (v === true) { return 'yes'; }
    if (v === false) { return 'no'; }
    if (v === null || v === undefined || v === '') { return '\u2013'; }
    return String(v);
  }

  function evidence(d, q, live) {
    var t = q.table;
    var kind = TABLES[t.kind] || TABLES.blinded;
    var box = h('section', {class: 'cl-sec cl-evidence'});
    box.appendChild(h('h3', {class: 'cl-h'}, kind.heading));
    box.appendChild(aiMark({by: t.by || q.by, written: t.written || q.written}, FROM_BOTH,
      'A dash means the source gives nothing for that cell.'));
    var rows = t.rows || [];
    var table = h('table', {class: 'cl-table cl-' + (TABLES[t.kind] ? t.kind : 'blinded'), role: 'table'},
      h('thead', {role: 'rowgroup'}, h('tr', {role: 'row'}, kind.cols.map(function (c) {
        return h('th', {role: 'columnheader', attr: {scope: 'col'}, title: c[0] === 'n' ? 'Number of patients' : null}, c[0]);
      }))),
      h('tbody', {role: 'rowgroup'}, rows.map(function (r) {
        return h('tr', {role: 'row'}, kind.cols.map(function (c, i) {
          if (i === 0) {
            var name = r[kind.name] || ('PMID ' + r.pmid);
            return h('th', {role: 'rowheader', attr: {scope: 'row'}, data: {label: c[0]}},
              isPmid(r.pmid) ? pubmedLink(r.pmid, name) : name,
              r.design ? h('span', {class: 'cl-design'}, r.design) : null);
          }
          return h('td', {role: 'cell', class: 'cl-c-' + c[1], data: {label: c[0] === 'n' ? 'Patients' : c[0]}}, prose(cellText(r[c[1]]), d.find));
        }));
      })));
    box.appendChild(h('div', {class: 'cl-table-wrap'}, table));

    var notes = rows.filter(function (r) { return r.notes || r.note; });
    if (notes.length) {
      box.appendChild(h('ul', {class: 'cl-notes'}, notes.map(function (r) {
        return h('li', {class: isPmid(r.match_from_pmid) ? 'cl-key' : ''},
          isPmid(r.pmid) ? pubmedLink(r.pmid, r[kind.name] || ('PMID ' + r.pmid)) : (r[kind.name] || ''), ': ',
          prose(r.notes || r.note, d.find),
          isPmid(r.match_from_pmid) ? [' The numbers in this row are quoted from ', pubmedLink(r.match_from_pmid, 'PMID ' + r.match_from_pmid), '.'] : null);
      })));
    }
    if (typeof t.left_out === 'number') {
      box.appendChild(h('p', {class: 'cl-left'}, t.left_out === 0 ? 'No further ' + kind.many + ' were left out of the table.' :
        (t.left_out === 1 ? 'One further ' + kind.one + ' is not in the table.' : t.left_out + ' further ' + kind.many + ' are not in the table.')));
    }
    var words = rows.filter(function (r) { return r.match && r.match.length; });
    if (words.length) {
      box.appendChild(h('details', {class: 'cl-words'},
        h('summary', {}, 'The words each number came from'),
        h('ul', {}, words.map(function (r) {
          var li = h('li', {}, isPmid(r.pmid) ? pubmedLink(r.pmid, r[kind.name] || ('PMID ' + r.pmid)) : (r[kind.name] || ''), ': ');
          r.match.forEach(function (m, i) {
            if (i) { li.appendChild(document.createTextNode(' \u00b7 ')); }
            li.appendChild(h('span', {class: 'cl-quote'}, '\u201c' + String(m) + '\u201d'));
          });
          if (isPmid(r.match_from_pmid)) {
            li.appendChild(document.createTextNode(' Quoted from '));
            li.appendChild(pubmedLink(r.match_from_pmid, 'PMID ' + r.match_from_pmid));
            li.appendChild(document.createTextNode('.'));
          }
          return li;
        }))));
    }
    var later = (live && live.not_in_table) || [];
    if (later.length) {
      box.appendChild(h('h4', {class: 'cl-h4'}, 'Not in the table yet'));
      box.appendChild(h('p', {class: 'cl-by'}, 'Controlled trials the daily job has attached to this question since the table was made. No rule reads their numbers, so they wait here. Newest first.',
        later.length > NOT_IN_TABLE_SHOWN ? h('span', {class: 'cl-on-paper'}, ' The newest ' + NOT_IN_TABLE_SHOWN + ' are printed here; the earlier ones are on the screen.') : null));
      // The list only grows. The newest stand open; the earlier ones are one press away, and
      // stay off the printed sheet.
      box.appendChild(paperList(later.slice(0, NOT_IN_TABLE_SHOWN)));
      if (later.length > NOT_IN_TABLE_SHOWN) {
        box.appendChild(h('details', {class: 'cl-earlier'}, h('summary', {}, 'Earlier ones'), paperList(later.slice(NOT_IN_TABLE_SHOWN))));
      }
    }
    return box;
  }

  // Title rows for paper ids, in the order given. Papers already loaded appear at once. Each of
  // the others has a place kept for it while its title is looked for among the cards of the last
  // four months, then of the last two years; a paper older than that is shown as its link alone.
  function paperList(ids) {
    var list = h('ul', {class: 'cl-papers rows'});      // "rows" is the page's own look for a list of titles
    var waitingFor = {};                       // paper id -> the row that keeps its place
    var seen = {};
    try { seen = RD.store.seenTitles() || {}; } catch (e) { seen = {}; }
    function row(paper) { return RD.titleRow(paper, {grey: !!seen[paper.id]}); }
    function left() { return Object.keys(waitingFor); }
    function look(papers) {
      var byId = {};
      (papers || []).forEach(function (p) { if (p && p.id) { byId[p.id] = p; } });
      left().forEach(function (id) {
        var paper = byId[id] || RD.data.find(id);
        if (paper) { list.replaceChild(row(paper), waitingFor[id]); delete waitingFor[id]; }
      });
    }
    function giveUp() {
      left().forEach(function (id) {
        var pm = /^pmid:(\d+)$/.exec(id);
        list.replaceChild(h('li', {class: 'cl-bare'}, pm ? pubmedLink(pm[1], 'PMID ' + pm[1]) : h('a', {href: doiUrl(id)}, id),
          h('small', {}, ' an older paper: its title is in a file this screen did not load')), waitingFor[id]);
        delete waitingFor[id];
      });
    }
    ids.forEach(function (id) {
      var paper = RD.data.find(id);
      if (paper) { list.appendChild(row(paper)); return; }
      waitingFor[id] = h('li', {class: 'cl-bare'}, h('small', {}, 'Looking for an older paper\u2026'));
      list.appendChild(waitingFor[id]);
    });
    if (!left().length) { return list; }
    var day = today();
    function cardsBack(days) {
      try { return quiet(RD.data.cards(RD.dates.add(day, -days), day), []); } catch (e) { return Promise.resolve([]); }
    }
    cardsBack(120).then(function (papers) {
      look(papers);
      return left().length ? cardsBack(730).then(look) : null;
    }).then(giveUp, giveUp);
    return list;
  }

  function trialList(q, live) {
    var rows = [], at = {};
    (q.trials || []).forEach(function (t) { at[t.nct] = rows.length; rows.push({nct: t.nct, what: t.what, completion: t.completion, status: ''}); });
    ((live && live.to_report) || []).forEach(function (t) {
      if (at[t.nct] === undefined) { at[t.nct] = rows.length; rows.push({nct: t.nct, what: t.what, completion: t.completion, status: t.status || ''}); return; }
      var r = rows[at[t.nct]];
      r.status = t.status || r.status;
      r.completion = t.completion || r.completion;
    });
    if (!rows.length) { return null; }
    var month = today().slice(0, 7);
    return h('ul', {class: 'cl-trials'}, rows.map(function (t) {
      var ok = /^NCT\d{8}$/.test(String(t.nct || ''));
      var when = t.completion ? (String(t.completion).slice(0, 7) < month ? 'completion was expected ' : 'completion expected ') + longDate(t.completion) : '';
      var status = String(t.status || '').toLowerCase().replace(/_/g, ' ');
      return h('li', {}, ok ? h('a', {href: TRIALS + t.nct}, t.nct) : String(t.nct || ''), ' ', String(t.what || ''),
        h('small', {}, [status, when].filter(Boolean).map(function (s) { return ' \u00b7 ' + s; }).join('')));
    }));
  }

  // Earlier answers, newest first, one a day, without the one now showing.
  function versions(name, current) {
    var list = [];
    try { list = RD.store.history(name) || []; } catch (e) { list = []; }
    var out = [], days = {};
    list.map(function (e) {
      var v = (e && e.value !== undefined) ? e.value : e;
      return (v && typeof v === 'object') ? {text: String(v.text || ''), when: String(v.when || (e && e.when) || '')} : null;
    }).filter(Boolean).sort(function (a, b) { return a.when < b.when ? 1 : (a.when > b.when ? -1 : 0); }).forEach(function (v) {
      var day = dayOf(v.when);
      if (!v.text.trim() || days[day] || (current && v.text === current.text)) { return; }
      days[day] = true;
      out.push(v);
    });
    return out;
  }

  // Room for the reader's own dated answer. Saving keeps the earlier versions.
  function answerBlock(q) {
    var name = 'answer:' + q.id;
    var areaId = uid('answer');
    var area = h('textarea', {id: areaId, class: 'cl-area', attr: {rows: '6'}});
    var status = h('p', {class: 'cl-by'});
    var paper = h('div', {class: 'cl-paper'});     // what goes on the printed sheet
    var old = h('div', {});
    function show() {
      var cur = get(name);
      var has = !!(cur && cur.text);
      status.textContent = (has ? 'Written ' + longDate(dayOf(cur.when)) + '. ' : 'Yours alone, and dated when you save it. ') +
        'Kept with the rest of what this page remembers, never on the public site.';
      clear(paper);
      paper.appendChild(has ? h('p', {class: 'cl-ans-text'}, cur.text) :
        h('div', {class: 'cl-rule', attr: {'aria-hidden': 'true'}}, 'Date:'));
      clear(old);
      var list = versions(name, cur);
      if (list.length) {
        old.appendChild(h('details', {class: 'cl-old'}, h('summary', {}, 'Earlier versions'), list.map(function (v) {
          return h('div', {}, h('p', {class: 'cl-by'}, longDate(dayOf(v.when))), h('p', {class: 'cl-ans-text'}, v.text));
        })));
      }
    }
    function save() {
      var now = get(name);
      if (area.value === ((now && now.text) || '')) { return; }
      set(name, {text: area.value, when: today()});
      say('Saved.');
      show();
    }
    var first = get(name);
    area.value = (first && first.text) || '';
    area.addEventListener('change', save);
    show();
    return h('section', {class: 'cl-sec cl-answer'},
      h('h3', {class: 'cl-h'}, h('label', {attr: {'for': areaId}}, 'Your answer')),
      status, area,
      h('p', {class: 'act'}, h('button', {type: 'button', on: {click: save}}, 'Save')),
      paper, old);
  }

  function renderQuestion(main, args) {
    var id = (args && args[0]) || '';
    var box = screen(main, 'cl-q');
    waiting(box);
    readyWithQuestions().then(function (d) {
      clear(box);
      var q = d.qById[id];
      if (!q) {
        box.appendChild(crumb(h('a', {href: '#classics'}, 'Classics')));
        box.appendChild(h('p', {}, 'There is no question with that name.'));
        return;
      }
      var at = d.questions.indexOf(q);
      var live = (d.living.questions || {})[id] || {};
      if (box.isConnected) { retitle(q.question); }

      box.appendChild(h('p', {class: 'cl-crumb'},
        h('a', {href: '#classics'}, 'Classics'), ' \u00b7 Question ' + (at + 1) + ' of ' + d.questions.length,
        at > 0 ? [' \u00b7 ', h('a', {href: '#q/' + d.questions[at - 1].id}, 'Earlier')] : null,
        at < d.questions.length - 1 ? [' \u00b7 ', h('a', {href: '#q/' + d.questions[at + 1].id}, 'Later')] : null));
      box.appendChild(h('h2', {class: 'cl-title'}, q.question));
      // On paper the line at the top of the page is left out, so the sheet says itself how old its lists are.
      var age = RD._core && RD._core.freshness ? RD._core.freshness() : {good: ''};
      box.appendChild(h('p', {class: 'cl-by cl-on-paper'}, 'Printed on ' + longDate(today()) + '. The newest papers and the trials are as of ' +
        (age.good ? longDate(dayOf(age.good)) : 'an unknown day') + '.'));
      var tools = h('div', {class: 'cl-tools'});
      function drawTools(focus) {
        clear(tools);
        var mine = workingQuestion() === id;
        var print = h('button', {type: 'button', on: {click: function () { window.print(); }}}, 'Print: one sheet, both sides');
        tools.appendChild(h('p', {class: 'act'}, print,
          mine ? null : h('button', {type: 'button', on: {click: function () {
            set('setting:question', id);
            say('The classic after this week\u2019s will come from this question.');
            drawTools(true);
          }}}, 'Work through this question')));
        if (mine) { tools.appendChild(h('p', {class: 'cl-st'}, 'You are working through this question: the weekly classic comes from it.')); }
        if (focus) { print.focus(); }
      }
      drawTools(false);
      box.appendChild(tools);

      // The case for each side
      var written = (q.side_a && q.side_a.case && q.side_a.case.length) || (q.side_b && q.side_b.case && q.side_b.case.length);
      var sides = h('section', {class: 'cl-sec'});
      sides.appendChild(h('h3', {class: 'cl-h'}, 'The case for each side'));
      if (written) {
        sides.appendChild(aiMark(q, FROM_BOTH, 'Each side is put as its supporters would put it. No verdict is given.'));
      } else {
        sides.appendChild(h('p', {class: 'cl-by'}, 'The case for each side has not been written yet. The two positions and the reading list stand.'));
      }
      sides.appendChild(h('div', {class: 'cl-sides'}, [q.side_a, q.side_b].map(function (side) {
        side = side || {};
        return h('div', {class: 'cl-side-of'}, h('h4', {class: 'cl-h4'}, side.title || ''),
          (side.case && side.case.length) ? sentences(d, side.case) : null);
      })));
      box.appendChild(sides);

      if (q.separates && q.separates.length) {
        box.appendChild(h('section', {class: 'cl-sec'}, h('h3', {class: 'cl-h'}, 'What separates them'),
          aiMark(q, FROM_BOTH), sentences(d, q.separates)));
      }
      if (q.would_settle && q.would_settle.length) {
        box.appendChild(h('section', {class: 'cl-sec'}, h('h3', {class: 'cl-h'}, 'What would settle it'),
          aiMark(q, FROM_BOTH), sentences(d, q.would_settle)));
      }

      // Its classics in reading order: the core first, then the rest of its home, then works that live elsewhere
      var listed = {};
      var reading = h('section', {class: 'cl-sec cl-reading'});
      reading.appendChild(h('h3', {class: 'cl-h'}, 'Its classics, in reading order'));
      reading.appendChild(h('p', {class: 'cl-by'}, d.notesBy));
      var core = h('ol', {class: 'cl-works cl-core'});
      (q.core || []).forEach(function (c) {
        var w = d.byPmid[String(c.pmid)];
        listed[String(c.pmid)] = true;
        core.appendChild(w ? workItem(d, w, {role: c.role}) : bareItem(c.pmid, c.role));
      });
      if (core.firstChild) { reading.appendChild(core); }
      var rest = homeWorks(d, id).filter(function (w) { return !listed[String(w.pmid)]; });
      if (rest.length) {
        reading.appendChild(h('h4', {class: 'cl-h4'}, 'Then'));
        reading.appendChild(h('ol', {class: 'cl-works cl-rest', attr: {start: String((q.core || []).length + 1)}}, rest.map(function (w) {
          listed[String(w.pmid)] = true;
          return workItem(d, w, {more: true});
        })));
      }
      var also = (q.also || []).filter(function (pmid) { return !listed[String(pmid)]; });
      if (also.length) {
        reading.appendChild(h('h4', {class: 'cl-h4'}, 'Also bears on it, from other questions and shelves'));
        reading.appendChild(h('ul', {class: 'cl-works cl-rest'}, also.map(function (pmid) {
          var w = d.byPmid[String(pmid)];
          return w ? workItem(d, w, {more: true}) : bareItem(pmid, '');
        })));
      }
      box.appendChild(reading);

      if (q.table && q.table.rows && q.table.rows.length) { box.appendChild(evidence(d, q, live)); }

      var newest = (live.newest || []).slice(0, 8);
      var fresh = h('section', {class: 'cl-sec'});
      fresh.appendChild(h('h3', {class: 'cl-h'}, 'Newest papers on it'));
      if (newest.length) {
        fresh.appendChild(h('p', {class: 'cl-by'}, 'Attached by the daily job: each cites two of this question\u2019s works, or one of them and its key phrase. No AI.'));
        fresh.appendChild(paperList(newest));
      } else {
        fresh.appendChild(h('p', {class: 'cl-by'}, 'None has attached to this question yet. A new paper attaches when it cites two of its works, or one of them and its key phrase.'));
      }
      box.appendChild(fresh);

      var trials = trialList(q, live);
      if (trials) {
        box.appendChild(h('section', {class: 'cl-sec'}, h('h3', {class: 'cl-h'}, 'Trials still to report'), trials));
      }

      box.appendChild(answerBlock(q));
    }).then(null, failed(box));
  }

  // ---------------------------------------------------------------- #guide/<pmid>

  // The reader's library link is built at the moment of the click and is never kept.
  function fullTextLink(w) {
    var paper = paperOf(w);
    var plain = w.free ? PMC + w.free + '/' : (paper.doi ? doiUrl(paper.doi) : PUBMED + w.pmid + '/');
    var a = h('a', {href: plain}, 'Full text');
    function build() {
      try {
        var url = RD.links.fullText(paper);
        if (url) { a.href = url; window.setTimeout(function () { a.href = plain; }, 0); }
      } catch (e) { /* the plain link stays */ }
    }
    a.addEventListener('click', build);
    a.addEventListener('auxclick', build);
    return a;
  }

  // PubMed's names for what it attaches to a paper, as a person would say them.
  var NOTICE_KINDS = {CommentIn: 'Comment', ErratumIn: 'Correction', RetractionIn: 'Retracted',
    RetractedandRepublishedIn: 'Retracted and replaced', CorrectedandRepublishedIn: 'Corrected and republished',
    ExpressionOfConcernIn: 'Expression of concern', UpdateIn: 'Updated', RepublishedIn: 'Republished'};

  var GUIDE_PARTS = [
    ['route15', 'The 15-minute route'],
    ['route45', 'The 45-minute route'],
    ['claimed', 'What it claimed'],
    ['held_up', 'What has held up, and what has not'],
    ['cite_for', 'What to cite it for'],
    ['weak_point', 'Its weak point']
  ];

  // "Guides have been written for 39 of the 123 works in the weekly slot." Counted from the data, so it stays true.
  function guideCount(d) {
    var weekly = d.works.filter(function (w) { return w.weekly; });
    var written = weekly.filter(function (w) { return w.guide; }).length;
    if (!weekly.length) { return 'Guides are written for the works in the weekly slot.'; }
    return 'Guides have been written for ' + written + ' of the ' + weekly.length + ' works in the weekly slot.';
  }

  function guideActions(d, w, redraw) {
    var box = h('div', {class: 'cl-actions'});
    var st = stateOf(w.pmid);
    function choose(what, said) {
      return function () { act(w, what); say(said); redraw(); };
    }
    if (st) {
      var text = st.state === 'read' ? 'You marked this as read on ' + shortDate(st.when) + '. It is in Kept' +
          (w.guide ? ', and one question about it will come back from time to time.' : '.') :
        st.state === 'known' ? 'You know this one: it will not come up as a weekly classic.' :
        'Not now: it went to the back of its queue on ' + shortDate(st.when) + '.';
      box.appendChild(h('p', {class: 'cl-note', tabindex: '-1'}, text, ' ',
        h('button', {type: 'button', class: 'cl-link', on: {click: function () { undo(w); say('Undone. It is back in its queue.'); redraw(); }}}, 'Undo')));
    }
    box.appendChild(h('p', {class: 'act'},
      (st && st.state === 'read') ? null : h('button', {type: 'button', on: {click: choose('read', 'Marked as read. It is in Kept.')}}, 'I\u2019ve read it'),
      (st && st.state === 'notnow') ? null : h('button', {type: 'button', on: {click: choose('notnow', 'It went to the back of its queue.')}}, 'Not now'),
      (st && st.state === 'known') ? null : h('button', {type: 'button', on: {click: choose('known', 'It will not be offered again.')}}, 'I know it')));
    return box;
  }

  function renderGuide(main, args) {
    var pmid = (args && args[0]) || '';
    var box = screen(main, 'cl-guide');
    waiting(box);
    readyWithQuestions().then(function (d) {
      var w = isPmid(pmid) ? workOf(d, pmid) : null;
      if (!w) {
        clear(box);
        box.appendChild(crumb(h('a', {href: '#classics'}, 'Classics')));
        box.appendChild(h('p', {}, 'That work is not among the classics.'));
        return null;
      }
      var wanted = (w.guide && w.home) ? quiet(RD.data.guides(w.home), {}) : Promise.resolve({});
      return wanted.then(function (guides) { drawGuide(box, d, w, (guides || {})[String(w.pmid)] || null); });
    }).then(null, failed(box));
  }

  function drawGuide(box, d, w, g) {
    clear(box);
    var find = finderFor(d, w);
    if (box.isConnected) { retitle(labelOf(w)); }
    box.appendChild(crumb(h('a', {href: '#classics'}, 'Classics'),
      w.home ? h('a', {href: homeHash(w.home)}, homeTitle(d, w.home)) : 'What your field builds on now'));
    box.appendChild(h('h2', {class: 'cl-title'}, RD.inline(titleOf(w))));
    box.appendChild(h('p', {class: 'src'}, cite(w), w.j ? ', ' + w.j : null));
    noticeLines(d, w).forEach(function (p) { box.appendChild(p); });
    // What PubMed attaches to the work: corrections, retractions, comments. A correction or a
    // retraction stands in bold; a comment is a plain line. One that the bold line above has
    // already told, in the same words, is not told twice.
    var told = String(w.notice || '') + ' ' + liveNotices(w.pmid).map(function (n) { return n.text; }).join(' ');
    ((g && g.notices) || []).forEach(function (n) {
      var what = String(n.what || '');
      if (what && told.indexOf(what) >= 0) { return; }
      var kind = NOTICE_KINDS[String(n.type || '')] || String(n.type || 'Notice').replace(/([a-z])([A-Z])/g, '$1 $2');
      var grave = !/^comment/i.test(String(n.type || ''));
      var numbered = isPmid(n.pmid) && what.indexOf(String(n.pmid)) < 0;      // its number is not in the sentence already
      box.appendChild(h('p', {class: grave ? 'fix' : 'cl-comment'}, kind.charAt(0).toUpperCase() + kind.slice(1),
        what ? [': ', prose(what, find)] : null,
        n.where ? ' (' + n.where + ')' : null,
        numbered ? [' ', pubmedLink(n.pmid, 'PMID\u00a0' + n.pmid)] : null));
    });
    box.appendChild(h('p', {class: 'go'}, h('a', {href: PUBMED + w.pmid + '/'}, 'PubMed'), fullTextLink(w)));

    if (g) {
      box.appendChild(aiMark(g, guideSource(g), g.source_note || ''));
      GUIDE_PARTS.forEach(function (part) {
        if (!g[part[0]]) { return; }
        box.appendChild(h('section', {class: 'cl-sec'}, h('h3', {class: 'cl-h'}, part[1]), h('p', {class: 'cl-text'}, prose(g[part[0]], find))));
      });
    } else {
      var line = w.line || w.why || '';
      if (line) {
        box.appendChild(h('section', {class: 'cl-sec'}, h('h3', {class: 'cl-h'}, 'In short'),
          h('p', {class: 'cl-text'}, prose(line, find)),
          w.weak ? h('p', {class: 'cl-text'}, h('span', {class: 'cl-k'}, 'Weak point: '), prose(w.weak, find)) : null,
          w.when ? h('p', {class: 'cl-text'}, h('span', {class: 'cl-k'}, 'When: '), prose(w.when, find)) : null,
          h('p', {class: 'cl-by'}, d.notesBy)));
      }
      var whyNone = w.no_guide ? String(w.no_guide) :
        w.fromLiving ? 'There is no guide. This work is here because the papers in your focus cite it' + (w.cited_by ? ' (' + w.cited_by + ' of last year\u2019s)' : '') + ', counted by the daily job. Guides were written during the build, and nothing writes them now.' :
        w.guide ? 'Its guide did not load. Reload the page to try again.' :
        w.weekly ? 'There is no reading guide for this work yet. ' + guideCount(d) + ' The notes above are all this page has on it.' :
        'There is no reading guide for this work. ' + guideCount(d) + ' This one is further reading, with the notes above.';
      box.appendChild(h('p', {class: 'cl-none'}, whyNone));
    }

    var actions = h('div', {});
    function redraw() {
      clear(actions);
      actions.appendChild(guideActions(d, w, function () {
        redraw();
        // The focus goes to the sentence that says what happened, or back to the first button after Undo.
        var next = actions.querySelector('.cl-note') || actions.querySelector('button');
        if (next) { next.focus(); }
      }));
    }
    redraw();
    box.appendChild(actions);
  }

  // ---------------------------------------------------------------- what the other screens use

  RD.classic = {panel: panel, memoryLine: memoryLine};

  RD.route('classics', {title: 'Classics', render: renderClassics});
  RD.route('q', {title: 'Classics', render: renderQuestion});
  RD.route('shelf', {title: 'Classics', render: renderShelf});
  RD.route('guide', {title: 'Classics', render: renderGuide});
})();
