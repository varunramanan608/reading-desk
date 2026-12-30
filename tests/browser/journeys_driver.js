/* Reading Desk: the reader's journeys, walked inside the real page.

   tests/browser/journeys_test.py makes a copy of index.html with this one file added after the
   page's own scripts, and opens it in a browser without a window. The address says which
   journey to walk ("?journey=day") and what time it is ("&now=..."). This file then does what a
   reader would do, by pressing the page's own buttons and links, writes down what the page
   showed, and sends that to the test (which listens on this computer only).

   Nothing leaves this computer. PubMed and Crossref are answered here, inside the page, with
   invented papers; a download is caught and its text kept; the clipboard is caught the same way.
   Everything invented has a number from 99000000 up or a DOI that starts 10.5555/.

   Cards are chosen by what they are, never by where they stand: a card with a PubMed ID for
   the checks on the abstract from PubMed, a card without one for the checks on a paper that
   PubMed does not hold. Either kind may be missing from Today on a given day; the test then
   uses a card that Search shows (a paper that had a card; an invented preprint that only
   Crossref knows), so both kinds are always walked.

   This is test code for a current Chrome or Chromium, so it uses "async" and "await".
   The page's own code does not. */
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var journey = params.get('journey') || '';
  var RD = window.RD;

  // ---------------------------------------------------------------------------------------
  // Stand-ins: PubMed, Crossref, downloads, the clipboard
  // ---------------------------------------------------------------------------------------

  var T = {calls: [], down: params.get('pubmed') === 'down', downloads: [], copied: '', errors: []};
  window.addEventListener('error', function (e) { T.errors.push(String(e.message || e)); });
  window.addEventListener('unhandledrejection', function (e) { T.errors.push('a promise was rejected: ' + String((e.reason && e.reason.message) || e.reason)); });
  var realError = console.error;
  console.error = function () {
    T.errors.push('console.error: ' + Array.prototype.map.call(arguments, function (a) { return a && a.message ? a.message : String(a); }).join(' '));
    realError.apply(console, arguments);
  };

  var KNOWN_RETRACTION = '16541076';       // the paper the page's own retraction check must always get back
  var ONLY_CROSSREF = '10.5555/invented.preprint';    // a preprint PubMed does not hold and Crossref does

  // What PubMed's summary of an invented paper looks like. The title carries a real subscript.
  function summary(pmid) {
    var n = Number(pmid) % 1000;
    return {uid: pmid, title: 'Invented paper ' + n + ' on H<sub>2</sub>O in the capsule.', source: 'J Invent Stud',
      fulljournalname: 'Journal of Invented Studies', volume: '12', issue: '3', pages: '100-9', epubdate: '', pubdate: '2020 Jan 2',
      articleids: [{idtype: 'doi', value: '10.5555/invented.' + pmid}],
      authors: [{name: 'Firstauthor' + n + ' AB', authtype: 'Author'}, {name: 'van der Middle C', authtype: 'Author'},
        {name: 'Lastauthor' + n + ' D', authtype: 'Author'}]};
  }
  function answer(object) {
    return Promise.resolve(new Response(JSON.stringify(object), {status: 200, headers: {'Content-Type': 'application/json'}}));
  }
  function idsIn(address) {
    return (/[?&]id=([0-9,]+)/.exec(decodeURIComponent(address)) || ['', ''])[1].split(',').filter(Boolean);
  }

  var realFetch = window.fetch;
  window.fetch = function (address, options) {
    address = String(address);
    var body = options && options.body ? decodeURIComponent(String(options.body).replace(/\+/g, ' ')) : '';
    if (address.indexOf('eutils.ncbi.nlm.nih.gov') >= 0) {
      T.calls.push(address.replace(/^.*eutils\//, '').split('?')[0] + (body ? ' ' + body.slice(0, 80) : ''));
      if (T.down) { return Promise.reject(new TypeError('Failed to fetch')); }
      if (address.indexOf('esearch') >= 0) {
        if (/hasretractionin/.test(body)) { return answer({esearchresult: {idlist: [KNOWN_RETRACTION]}}); }
        if (/haserratumin/.test(body)) { return answer({esearchresult: {idlist: []}}); }
        if (/\[doi\]/.test(body)) { return answer({esearchresult: {idlist: []}}); }          // PubMed knows no DOI asked for here
        return answer({esearchresult: {idlist: ['99000002', '99000001']}});                   // "Check PubMed now": two papers the job has not seen
      }
      if (address.indexOf('esummary') >= 0) {
        var result = {uids: idsIn(address)};
        result.uids.forEach(function (pmid) { result[pmid] = summary(pmid); });
        return answer({result: result});
      }
      return answer({});
    }
    if (address.indexOf('api.crossref.org') >= 0) {
      T.calls.push('crossref');
      if (T.down) { return Promise.reject(new TypeError('Failed to fetch')); }
      // Crossref knows one invented preprint, and holds an abstract for it the way it holds
      // them: a string with JATS tags. One tag in it is an attack, and must come out as text.
      if (decodeURIComponent(address.split('/works/')[1] || '') === ONLY_CROSSREF) {
        return answer({status: 'ok', message: {DOI: ONLY_CROSSREF, type: 'posted-content',
          title: ['Invented preprint on H<sub>2</sub>O that only Crossref knows'],
          author: [{family: 'Inventor', given: 'A'}, {family: 'Lastinventor', given: 'B'}],
          institution: [{name: 'Invented Preprint Server'}], published: {'date-parts': [[2026, 12, 1]]},
          abstract: '<jats:title>Abstract</jats:title><jats:sec><jats:title>Results</jats:title><jats:p>Invented Crossref abstract text, ' +
            'made for a test, with H<jats:sub>2</jats:sub>O, p&lt;0.05 and <img src=x onerror="window.CROSSREF_RAN=1"> in it.</jats:p></jats:sec>'}});
      }
      return Promise.resolve(new Response('{}', {status: 404}));
    }
    return realFetch.call(window, address, options);
  };

  // The abstracts come through XMLHttpRequest as a parsed document. This one is built here.
  function PretendRequest() { this.status = 0; this.response = null; }
  PretendRequest.prototype.open = function (method, address) { this.address = String(address); };
  PretendRequest.prototype.overrideMimeType = function () {};
  PretendRequest.prototype.send = function () {
    var self = this;
    T.calls.push(self.address.replace(/^.*eutils\//, '').split('?')[0]);
    setTimeout(function () {
      if (T.down) { if (self.onerror) { self.onerror(); } return; }
      var doc = document.implementation.createDocument(null, 'PubmedArticleSet', null);
      function add(parent, name, text) {
        var node = doc.createElement(name);
        if (text) { node.textContent = text; }
        parent.appendChild(node);
        return node;
      }
      idsIn(self.address).forEach(function (pmid) {
        var citation = add(add(doc.documentElement, 'PubmedArticle'), 'MedlineCitation');
        add(citation, 'PMID', pmid);
        var abstract = add(add(citation, 'Article'), 'Abstract');
        add(abstract, 'AbstractText', 'Invented abstract text for paper ' + pmid + ', made for a test.').setAttribute('Label', 'RESULTS');
        add(abstract, 'CopyrightInformation', 'Copyright line invented for a test.');
        if (pmid === KNOWN_RETRACTION) { add(add(citation, 'CommentsCorrectionsList'), 'CommentsCorrections').setAttribute('RefType', 'RetractionIn'); }
      });
      self.status = 200;
      self.response = doc;
      if (self.onload) { self.onload(); }
    }, 5);
  };
  window.XMLHttpRequest = PretendRequest;

  // A download: keep its name and its text, save nothing.
  URL.createObjectURL = function (blob) {
    var entry = {name: '', type: blob.type, text: ''};
    T.downloads.push(entry);
    blob.text().then(function (text) { entry.text = text; });
    return 'blob:caught-by-the-test';
  };
  var realClick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (this.hasAttribute('download')) { T.downloads[T.downloads.length - 1].name = this.getAttribute('download'); return undefined; }
    return realClick.call(this);
  };
  try {
    navigator.clipboard.writeText = function (text) { T.copied = String(text); return Promise.resolve(); };
  } catch (e) { /* no clipboard here: the page then shows the text to copy by hand */ }

  // ---------------------------------------------------------------------------------------
  // What a reader can do, and how the page is read
  // ---------------------------------------------------------------------------------------

  var seen = {};                                  // what the page showed, by name
  function note(name, value) { seen[name] = value === undefined ? null : value; }
  function sleep(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  async function until(what, test, ms) {
    var end = Date.now() + (ms || 10000);
    while (Date.now() < end) {
      try { var value = test(); if (value) { return value; } } catch (e) { /* not yet */ }
      await sleep(50);
    }
    throw new Error('waited too long for ' + what);
  }
  function one(selector, root) { return (root || document).querySelector(selector); }
  function all(selector, root) { return Array.prototype.slice.call((root || document).querySelectorAll(selector)); }
  function words(node) { return node ? (node.innerText || node.textContent || '').replace(/\s+/g, ' ').trim() : null; }
  function shown(node) { return !!(node.offsetWidth || node.offsetHeight || node.getClientRects().length); }
  function main() { return document.getElementById('main'); }
  function find(text, root) {
    var list = all('button, a, summary', root || document).filter(shown);
    var exact = list.filter(function (node) { return words(node) === text; });
    var starts = list.filter(function (node) { return (words(node) || '').indexOf(text) === 0; });
    if (!exact.length && !starts.length) { throw new Error('there is nothing to press called "' + text + '"'); }
    return exact[0] || starts[0];
  }
  function press(text, root) { find(text, root).click(); }
  function type(input, value) {
    input.focus();
    input.value = value;
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  }
  async function go(hash, what, test) {
    location.hash = hash;
    await sleep(150);
    return until(what, test);
  }
  function cardIds(root) { return all('article.card', root || main()).map(function (card) { return card.getAttribute('data-id'); }); }
  // The paper a card shows, as the page's own data holds it.
  function paperOf(card) { return RD.data.find(card.getAttribute('data-id')) || {}; }
  function hasPubMedId(card) { return /^\d+$/.test(String(paperOf(card).pmid || '')); }
  function linksOf(root) { return all('.more .go a', root).map(function (a) { return {words: words(a), href: a.getAttribute('href')}; }); }

  // Opens a card that has a PubMed ID and writes down what it shows.
  async function readCardWithId(card) {
    press('Abstract', card);
    await until('the abstract', function () { return one('.more .abstract p:not(.note)', card); });
    note('open card', words(one('.more', card)));
    T.copied = '';
    press('Copy for an assistant', card);
    await sleep(150);
    note('copied', T.copied || words(one('textarea.copybox', card)));
    note('full text', find('Full text', card).getAttribute('href'));
    note('audit open card', audit());
  }

  // Opens a card for a paper PubMed does not hold and writes down what it shows, under "name".
  async function readCardWithoutId(card, name, waitFor) {
    var before = T.calls.length;
    var paper = paperOf(card);
    press('Abstract', card);
    await until('the open card', function () { return one('.more .copy button', card) && (!waitFor || one(waitFor, card)); });
    await sleep(400);                              // time for Crossref's answer, whatever it is
    note(name + ': closed part', {id: card.getAttribute('data-id'), flag: words(one('.flag', card)), source: words(one('.src', card)),
      preprint: !!paper.pre, known: !!paper.id});
    note(name + ': open card', words(one('.more', card)));
    note(name + ': links', linksOf(card));
    note(name + ': subscript', words(one('.more .abstract sub', card)));
    note(name + ': harm', {ran: window.CROSSREF_RAN || null, made: all('.more img, .more script, .more iframe', card).length});
    T.copied = '';
    press('Copy for an assistant', card);
    await sleep(150);
    note(name + ': copied', T.copied || words(one('textarea.copybox', card)));
    note(name + ': full text', find('Full text', card).getAttribute('href'));
    note(name + ': calls', T.calls.slice(before));
    note(name + ': audit', audit());
  }
  function seenCards() { return Object.keys(RD.store.seenCards()); }
  async function todayDrawn() {
    await until('Today to be drawn', function () { return one('.today .done'); });
    await sleep(200);
  }

  // Things that must hold on any screen at any width: the test asks for this after most steps.
  function audit() {
    var small = [];
    all('button, select, input:not([type=checkbox]):not([type=radio]), summary, nav a, .act a, .go a').filter(shown).forEach(function (node) {
      var height = node.getBoundingClientRect().height;
      if (height < 43.5) { small.push(words(node).slice(0, 40) + ' (' + Math.round(height) + ' px)'); }
    });
    var text = words(document.body);
    return {width: window.innerWidth, under44: small, tooWide: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
      oddWords: text.match(/undefined|NaN|\[object /g) || [],
      counts: text.match(/[^.]*\b\d+\s+(unread|missed|more to read|papers? (waiting|left|behind))\b[^.]*/gi) || [],
      manners: text.match(/\b(load more|streak|overdue|unread)\b/gi) || []};
  }

  // ---------------------------------------------------------------------------------------
  // The journeys
  // ---------------------------------------------------------------------------------------

  function visitedBefore(daysAgo) {
    var today = RD.dates.today();
    RD.store.set('visit', {last: RD.dates.add(today, -daysAgo), first: RD.dates.add(today, -200)});
  }

  var JOURNEYS = {

    // A browser that has never opened the page.
    first: {run: async function () {
      await todayDrawn();
      note('date', words(one('#date')));
      note('status', words(one('#status')));
      note('first line', words(one('.firstline')));
      note('cards', cardIds());
      note('positions', all('.today .where').map(words));
      note('done', words(one('.today .done')));
      note('classic', words(one('section.classic')));
      note('fields', all('.field').map(function (field) { return {name: words(one('h3', field)), titles: all('li.row', field).length}; }));
      note('foot', words(one('footer')));
      note('nav', all('header nav a').map(words));
      note('audit', audit());
    }},

    // An ordinary day, then Keep, Kept, Search and "Check PubMed now", all in one sitting.
    day: {before: function () { visitedBefore(1); }, run: async function () {
      await todayDrawn();
      note('first line', words(one('.firstline')));
      var ids = cardIds();
      note('cards', ids);
      note('seen at once', seenCards());
      var lastLines = all('.today article.card .act');
      if (lastLines.length >= 3) {
        lastLines[lastLines.length - 1].scrollIntoView({block: 'center'});       // a glance at the last card
        await sleep(350);
        lastLines[0].scrollIntoView({block: 'center'});                          // then the first one stays on screen
        await sleep(1500);
        note('seen after a glance at the last card and 1.5 s on the first', seenCards());
      }
      for (var i = 0; i < lastLines.length - 2; i++) {                           // read down the page, but not the last two cards
        lastLines[i].scrollIntoView({block: 'center'});
        await sleep(1250);
      }
      note('seen after reading all but the last two', seenCards());
      var row = one('.field li.row');
      if (row) { row.scrollIntoView({block: 'center'}); await sleep(1300); }
      note('titles seen', Object.keys(RD.store.seenTitles()).length);

      // Keep two papers. Then open one card of each kind: one that has a PubMed ID, one that has none.
      var cards = all('.today article.card');
      note('kinds', cards.map(function (card) {
        var paper = paperOf(card);
        return {id: card.getAttribute('data-id'), pubmed: hasPubMedId(card), preprint: !!paper.pre, flag: words(one('.flag', card)), source: words(one('.src', card))};
      }));
      if (cards.length) {
        press('Keep', cards[0]);
        if (cards[1]) { press('Keep', cards[1]); }
        note('keep button', words(all('button', cards[0])[1]) + ', pressed ' + all('button', cards[0])[1].getAttribute('aria-pressed'));
      }
      var withId = cards.filter(hasPubMedId)[0];
      var withoutId = cards.filter(function (card) { return !hasPubMedId(card); })[0];
      if (withId) { await readCardWithId(withId); }
      if (withoutId) { await readCardWithoutId(withoutId, 'no PubMed ID'); }

      // Kept.
      await go('#kept', 'the Kept screen', function () { return one('.kept-list') || one('.kept-empty'); });
      note('kept screen', words(main()));
      note('kept status', words(one('#kept-status')));
      note('audit kept', audit());
      var kept = all('.kept-row')[0];
      if (kept) {
        press('I\u2019ve read it', kept);
        await until('the box for a line', function () { return one('.kept-input', kept); });
        note('line label', words(one('.kept-line label', kept)));
        type(one('.kept-input', kept), 'the only sham-controlled series; \u03b7\u00b2 given');
        press('Save', kept);
        await sleep(200);
        note('kept entries', RD.store.kept().map(function (e) { return {id: e.paper.id, read: e.read, line: e.line}; }));
        press('Export for EndNote');
        await until('the EndNote file', function () { return T.downloads.length >= 1 && T.downloads[0].text; });
        press('My lines as an outline');
        await until('the outline', function () { return T.downloads.length >= 2 && T.downloads[1].text; });
        note('export said', words(one('#kept-said')));
      }
      // Import a file of another shape. Both papers are invented.
      var file = new File([JSON.stringify({papers: [
        {pmid: '99000101', doi: '10.5555/Invented.101', title: 'An invented imported paper', authors: ['Alpha, A', 'Omega, Z'], journal: 'J Invent Stud', year: 2024},
        {doi: '10.5555/invented.102', title: 'A second invented imported paper', authors: ['Beta B'], journal: 'Ann Invent', year: 2023}]})],
        'invented-list.json', {type: 'application/json'});
      var chooser = one('input[type=file]');
      var carrier = new DataTransfer();
      carrier.items.add(file);
      chooser.files = carrier.files;
      chooser.dispatchEvent(new Event('change', {bubbles: true}));
      await until('the import', function () { return RD.store.isKept('10.5555/invented.102'); });
      await sleep(200);
      note('after import', RD.store.kept().map(function (e) { return [e.paper.id, e.paper.t, e.paper.fa, e.read].join(' | '); }));
      note('import said', words(one('#kept-said')) + ' ' + all('[role=status]').map(words).join(' '));
      press('Export a copy');
      await until('the copy', function () { return T.downloads.length && /\.json$/.test(T.downloads[T.downloads.length - 1].name) && T.downloads[T.downloads.length - 1].text; });
      note('downloads', T.downloads);
      var before = RD.store.kept().length;
      press('Remove', all('.kept-row')[0]);
      await sleep(100);
      var afterRemove = RD.store.kept().length;
      press('Bring back');
      await sleep(200);
      note('remove and bring back', [before, afterRemove, RD.store.kept().length]);

      // Search: a paper that had a card, one that had none, one the job never saw, one nobody knows.
      var asks = [['card', params.get('carded')], ['no card', params.get('uncarded')], ['never seen', '99000777'], ['nobody knows', '10.5555/nobody.knows'],
        ['only Crossref', ONLY_CROSSREF]];
      for (var a = 0; a < asks.length; a++) {
        if (!asks[a][1]) { continue; }
        var callsBefore = T.calls.length;
        await go('#search/' + encodeURIComponent(asks[a][1]), 'the answer of Search', function () {
          var out = one('.search-out');
          return out && (one('article.card', out) || /knows this/.test(words(out)));
        });
        await sleep(300);
        note('search, ' + asks[a][0], {text: words(one('.search-out')), cards: cardIds(one('.search-out')), calls: T.calls.slice(callsBefore)});
        if (asks[a][0] === 'never seen') {
          press('Keep', one('.search-out article.card'));
          note('kept from search', RD.store.isKept('10.5555/invented.99000777'));
          note('subscript in its title', words(one('.search-out article.card .title sub')));
        }
        // Today had no card with a PubMed ID: the checks on the abstract from PubMed are made on this one.
        if (asks[a][0] === 'card' && !withId && one('.search-out article.card')) { await readCardWithId(one('.search-out article.card')); }
        // A preprint that only Crossref knows: the card of a paper without a PubMed ID, with an abstract from Crossref.
        if (asks[a][0] === 'only Crossref' && one('.search-out article.card')) {
          await readCardWithoutId(one('.search-out article.card'), 'only Crossref', '.more .abstract p:not(.note)');
        }
      }
      note('audit search', audit());
      await go('#search/' + encodeURIComponent(params.get('word') || 'stimulation'), 'titles from Search', function () {
        return one('.search-out li.row') || /Nothing the job/.test(words(one('.search-out')));
      });
      var title = one('.search-out li.row button');
      if (title) {
        title.click();
        await sleep(150);
        var opened = !!one('.search-out li.row article.card');
        press('Close', one('.search-out li.row article.card'));
        note('a title opens as a card and closes', [opened, !one('.search-out li.row article.card')]);
      }

      // "Check PubMed now".
      await go('#today', 'Today again', function () { return one('.today .done'); });
      note('cards after coming back', cardIds(one('.today')));
      T.calls = [];
      press('Check PubMed now');
      await until('PubMed\u2019s answer', function () { return one('.fresh') && !/Asking PubMed/.test(words(one('.fresh'))); }, 15000);
      note('check: text', words(one('.fresh')));
      note('check: rows', all('.fresh li.row').map(words));
      note('check: calls', T.calls);
      var fresh = one('.fresh li.row button');
      if (fresh) { fresh.click(); await sleep(200); note('check: opened', words(one('.fresh article.card'))); }
      note('audit check', audit());
    }},

    // Today, and nothing else: for the same day later, the next day, and the day after a long list.
    look: {run: async function () {
      await todayDrawn();
      note('date', words(one('#date')));
      note('status', words(one('#status')));
      note('first line', words(one('.firstline')));
      note('since', words(one('.today .since')));
      note('cards', cardIds());
      note('positions', all('.today .where').map(words));
      note('seen before', seenCards());
      note('done', words(one('.today .done')));
      await sleep(Number(params.get('wait') || 0));
      note('straight from PubMed', words(one('.fresh')));
      note('audit', audit());
    }},

    // This week: the week's cards, the lists of titles, and a card read there counts as seen.
    week: {before: function () { visitedBefore(1); }, run: async function () {
      await until('the week', function () { return one('.week .week-cols'); });
      await sleep(300);
      note('heading', words(one('.week h2')));
      var cards = cardIds(one('.week-cards'));
      note('cards', cards);
      note('lists', all('.week-group').map(function (group) { return words(one('h4', group)); }));
      note('seen at once', seenCards());
      var lastLine = one('.week-cards article.card .act');
      if (lastLine) {
        lastLine.scrollIntoView({block: 'center'});
        await sleep(1400);
        note('seen after the first card stayed on screen', seenCards());
      }
      var title = one('.week-side li.row button');
      if (title) {
        title.click();
        await sleep(150);
        var opened = !!one('.week-side li.row article.card');
        press('Close', one('.week-side li.row article.card'));
        note('a title opens as a card and closes', [opened, !one('.week-side li.row article.card')]);
      }
      note('audit', audit());
      press('Everything found', one('.week-group'));
      await until('everything found', function () { return one('.lists-column'); });
      note('everything heading', words(one('.week h2')));
      note('everything rows', all('.lists-column li.row').length);
    }},

    // Back after a long absence.
    back: {before: function () { visitedBefore(Number(params.get('away') || 49)); }, run: async function () {
      await todayDrawn();
      note('since', words(one('.today .since')));
      note('cards', cardIds());
      note('where', all('.today .where').map(words));
      note('done', words(one('.today .done')));
      note('today text', words(one('.today')).slice(0, 400));
      note('audit', audit());
      var lastLines = all('.today article.card .act');
      for (var i = 0; i < 4 && i < lastLines.length; i++) { lastLines[i].scrollIntoView({block: 'center'}); await sleep(1250); }
      note('seen', seenCards());
      await go('#today/back/61', 'the best of two months', function () { return one('.today h2.plain') && one('.today .done'); });
      note('span heading', words(one('.today h2.plain')));
      note('span since', words(one('.today .since')));
      note('span cards', cardIds().length);
    }},

    // This week's classic and its three answers.
    classic: {before: function () { visitedBefore(1); }, run: async function () {
      var box = await until('the classic', function () { return one('section.classic h3') && one('section.classic'); });
      note('panel', words(box));
      var firstPmid = (RD.store.get('setting:weekly') || {}).pmid;
      note('first', words(one('h3', box)));
      press('Not now', box);
      await sleep(200);
      note('after Not now', words(box));
      note('title after Not now', words(one('h3', box)));
      press('Undo', box);
      await sleep(200);
      note('title after Undo', words(one('h3', box)));
      press('I know it', box);
      await sleep(200);
      note('after I know it', words(box));
      note('title after I know it', words(one('h3', box)));
      var weekly = RD.store.get('setting:weekly') || {};
      note('known state', RD.store.get('classic:' + firstPmid));
      press('I\u2019ve read it', box);
      await sleep(200);
      note('after I have read it', words(box));
      note('read state', RD.store.get('classic:' + weekly.pmid));
      note('memory', RD.store.get('memory:' + weekly.pmid) || null);
      note('kept', RD.store.kept().map(function (e) { return {pmid: e.paper.pmid, read: e.read, classic: !!e.classic}; }));
      note('read pmid', weekly.pmid);
      note('audit', audit());
    }},

    // The classic panel and the memory line on a later day.
    later: {run: async function () {
      var box = await until('the classic panel', function () { return one('section.classic p') && one('section.classic'); });
      await todayDrawn();
      await sleep(300);
      note('date', words(one('#date')));
      note('panel', words(box));
      var line = one('.memory');
      note('memory line', words(line));
      if (line && params.get('open')) {
        press('From memory: one question', line);
        await until('the question', function () { return one('.cl-mem-q', line) || /will not be asked|could not be fetched/.test(words(line)); });
        note('question', words(one('.cl-mem-body', line)));
        if (one('.cl-mem-q', line)) {
          press('Show the answer', line);
          await sleep(150);
          note('answer', words(one('.cl-mem-answer', line)));
          press('Got it', line);
          await sleep(150);
          note('after Got it', words(one('.cl-mem-answer', line)));
        }
      }
      note('audit', audit());
    }},

    // PubMed cannot be reached (nor Crossref): the page says so in plain words and keeps working.
    offline: {before: function () { visitedBefore(1); }, run: async function () {
      await todayDrawn();
      var cards = all('.today article.card');
      note('cards', cards.length);
      var withId = cards.filter(hasPubMedId)[0];
      var withoutId = cards.filter(function (card) { return !hasPubMedId(card); })[0];
      note('kinds', {pubmed: !!withId, without: !!withoutId});
      if (withId) {
        press('Abstract', withId);
        await until('word about the abstract', function () { return /could not be fetched/.test(words(one('.more .abstract', withId))); }, 25000);
        note('abstract', words(one('.more .abstract', withId)));
      }
      if (withoutId) { await readCardWithoutId(withoutId, 'no PubMed ID'); }
      press('Check PubMed now');
      await until('word about PubMed', function () { return one('.fresh') && !/Asking PubMed/.test(words(one('.fresh'))); }, 25000);
      note('check', words(one('.fresh')));
      note('audit', audit());
    }},

    // Every author and year the page prints is a link that carries its PubMed ID; every block an
    // AI wrote says so. Walked over every question page, every shelf, the guides and Classics.
    names: {before: function () { visitedBefore(1); }, run: async function () {
      var classics = await RD.data.classics();
      var questions = await RD.data.questions();
      var labels = classics.works.map(function (w) { return w.label; }).filter(Boolean);
      var plainLabel = new RegExp('(^|[^A-Za-z\\u00C0-\\u024F0-9])(' + labels.map(function (l) {
        return l.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      }).sort(function (a, b) { return b.length - a.length; }).join('|') + ')(?![A-Za-z0-9])');
      // "Surname 2015 (PMID 123)" left as plain words: the page did not make the name a link.
      var plainNamed = /[A-Z\u00C0-\u017F][^\s()]+,? (?:1[89]|20)\d\d[a-z]?,? \(?PMID:? ?\d+/;
      function look(route) {
        var bare = [], doubled = [], walker = document.createTreeWalker(main(), NodeFilter.SHOW_TEXT);
        var node;
        while ((node = walker.nextNode())) {
          var parent = node.parentElement;
          if (!parent || !shown(parent) || parent.closest('a, button, select, textarea, h2.cl-title, .cl-wt, .rowtitle, .title')) { continue; }
          var text = node.nodeValue;
          var m = plainLabel.exec(text) || plainNamed.exec(text);
          if (m) { bare.push(text.slice(Math.max(0, m.index - 30), m.index + m[0].length + 20).trim()); }
        }
        all('a.cl-cite', main()).forEach(function (a) {
          var after = a.nextSibling && a.nextSibling.nodeType === 3 ? a.nextSibling.nodeValue : '';
          if (/^\s*\(PMID/.test(after)) { doubled.push(words(a) + after.slice(0, 20)); }
          if (!/pubmed\.ncbi\.nlm\.nih\.gov\/\d+\/$/.test(a.getAttribute('href') || '') || !/\d/.test(a.getAttribute('title') || '')) { bare.push('a link without its PubMed ID: ' + words(a)); }
        });
        var text = words(main());
        return {route: route, bare: bare.slice(0, 5), doubled: doubled.slice(0, 5), links: all('a.cl-cite', main()).length,
          marks: (text.match(/Written by AI on \d{1,2} [A-Z][a-z]+ 20\d\d/g) || []).length,
          // "null" is also an English word ("a null trial"), so it is looked for only where it is all a cell or a line holds.
          odd: (text.match(/undefined|NaN|\[object |CommentIn|ErratumIn|RetractedandRepublishedIn/g) || []).concat(
            all('td, th, li, p, small, span', main()).filter(function (node) { return /^(null|none|undefined)[.]?$/i.test(words(node) || ''); }).map(words)),
          tooWide: Math.max(0, document.documentElement.scrollWidth - window.innerWidth), text: text.length};
      }
      var routes = ['classics'];
      questions.forEach(function (q) { routes.push('q/' + q.id); });
      Object.keys(classics.shelves).forEach(function (id) { routes.push('shelf/' + id); });
      var guided = classics.works.filter(function (w) { return w.guide; });
      var plainWork = classics.works.filter(function (w) { return !w.guide; })[0];
      for (var g = 0; g < guided.length; g += Math.max(1, Math.floor(guided.length / 12))) { routes.push('guide/' + guided[g].pmid); }
      classics.works.filter(function (w) { return w.guide && w.notice; }).slice(0, 3).forEach(function (w) { routes.push('guide/' + w.pmid); });
      if (plainWork) { routes.push('guide/' + plainWork.pmid); }
      var found = [];
      for (var r = 0; r < routes.length; r++) {
        await go('#' + routes[r], 'the screen ' + routes[r], function () { return one('.cl') && !one('.cl .cl-wait'); });
        await sleep(120);
        found.push(look(routes[r]));
      }
      note('screens', found);
      // Two of them once more, to read the marks word for word.
      var q = questions.filter(function (one) { return one.table; })[0] || questions[0];
      await go('#q/' + q.id, 'a question page', function () { return one('.cl-q .cl-answer'); });
      note('question marks', all('.cl-q .cl-by').map(words));
      note('question has a table', !!q.table);
      if (guided.length) {
        await go('#guide/' + guided[0].pmid, 'a guide', function () { return one('.cl-guide .cl-sec'); });
        note('guide marks', all('.cl-guide .cl-by').map(words));
      }
    }}
  };

  // ---------------------------------------------------------------------------------------
  // Start, and report
  // ---------------------------------------------------------------------------------------

  var chosen = JOURNEYS[journey];
  if (!chosen || !RD || !RD.store) { return; }
  var report = {journey: journey, seen: seen, failed: ''};
  try {
    if (chosen.before) { chosen.before(); }       // before the page starts: what this browser already remembers
  } catch (e) {
    report.failed = 'before the page started: ' + String((e && e.stack) || e);
  }
  function send() {
    report.errors = T.errors;
    report.hash = location.hash;
    var listener = params.get('report');           // "port/path" of the test's listener on this computer
    var text = JSON.stringify(report);
    var pre = document.createElement('pre');      // also on the page, for anyone who opens it by hand
    pre.id = 'journey-report';
    pre.textContent = text;
    document.body.appendChild(pre);
    if (listener) { realFetch('http://127.0.0.1:' + listener, {method: 'POST', body: text}).then(null, function () {}); }
  }
  window.addEventListener('load', function () {
    setTimeout(function () {
      chosen.run().then(send, function (e) {
        report.failed = String((e && e.stack) || e);
        report.screen = words(main()).slice(0, 600);
        send();
      });
    }, 50);
  });
})();
