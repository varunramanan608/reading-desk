/* Reading Desk: what the page remembers about its reader, on this device.

   HOW IT WORKS
   Everything the reader does is kept as a log of small entries. One entry is one change:

       {"n": "kept:10.1000/example", "t": "2026-12-30T07:41:12.345Z", "v": {...}}     set to a value
       {"n": "kept:10.1000/example", "t": "2027-01-02T09:00:00.000Z", "x": 1}        removed

   n is the name, t is when it was written (UTC), v is the value, x marks a removal.
   Nothing is erased: an edit or a removal is one more entry. For each name the newest
   entry is what the page shows. history(name) gives the older ones, so that Kept can
   bring one back.

   Cards and titles the reader has seen are not entries. They are plain sets of paper ids,
   kept under the day they were first seen, and they only ever grow.

   WHERE IT LIVES (localStorage, every key starts "rd.")
       rd.device          this device's own random name
       rd.own.<year>      {"pushed": n, "entries": [...]}   what this device wrote that year.
                          The first n entries are known to be in the private backup.
       rd.cards.<year>    {"dirty": bool, "days": {"2026-12-30": ["id", ...]}}   cards seen here
       rd.titles.<year>   the same for titles
       rd.from.<device>.<year>   a copy of another device's backup file (js/sync.js fills it)

   The private backup holds one file for each device and year, written only by that device.
   The page reads them all and joins them: the newest entry for a name wins, and the seen
   sets are added together.

   This file has no DOM in it and runs in any JavaScript engine (tests/js/store_test.js). */
'use strict';
(function (root) {
  var RD = root.RD = root.RD || {};

  /* Names whose history nobody needs: each device keeps only its newest entry for them. */
  var NO_HISTORY = /^(visit$|fixed$|memory:)/;
  /* What the reader would call "a change" when the page says how many are waiting. */
  var READER_MADE = /^(kept|classic|answer|setting|cite):/;
  /* Typing saves often. Edits to one name less than this far apart become one entry. */
  var BURST_MS = 30000;
  /* How long the device remembers what was seen. Cards matter for a year (the longest
     list after a break), titles for a few months (they only turn grey). */
  var CARD_DAYS = 400;
  var TITLE_DAYS = 120;
  /* A backup file must stay well under 1 MB: above that GitHub returns it empty.
     After a write larger than "safe" the device takes a new name and starts new files.
     No write is ever larger than "hard". */
  var SAFE_SIZE = 700000;
  var HARD_SIZE = 900000;
  var TITLES_IN_FILE = 120000;

  var ABOUT_FILE = 'Reading Desk: what one device remembered in one year. Each entry is one change: ' +
    'n is the name, t the time it was written, v the value, and x marks a removal. Nothing is erased; ' +
    'the newest entry for a name is the one that counts. cards and titles list what was seen, by day. ' +
    'No key is stored in this file.';
  var ABOUT_EXPORT = 'Reading Desk: everything the page remembers about its reader, from every device it ' +
    'knows. Load it with Import on the Kept screen. No key is stored in this file.';

  /* ---------- small helpers ---------- */

  function iso(ms) { return new Date(ms).toISOString(); }
  function copy(value) { return value === undefined ? undefined : JSON.parse(JSON.stringify(value)); }
  function text(value) { return value === undefined || value === null ? '' : String(value).replace(/\s+/g, ' ').trim(); }

  /* JSON in plain ASCII, so that its length is its size in bytes in every browser. */
  function ascii(value) {
    return JSON.stringify(value).replace(/[\u007f-\uffff]/g, function (c) {
      return '\\u' + ('0000' + c.charCodeAt(0).toString(16)).slice(-4);
    });
  }

  /* Two entries are the same change when name, time and content agree. */
  function keyOf(e) { return e.n + '|' + e.t + '|' + (e.x ? 'x' : JSON.stringify(e.v)); }

  /* Times are compared as text, so only the one form this page writes is accepted. */
  var WRITTEN_AT = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$/;

  function validEntry(e) {
    return !!e && typeof e === 'object' && typeof e.n === 'string' && e.n !== '' &&
      typeof e.t === 'string' && WRITTEN_AT.test(e.t) && !isNaN(Date.parse(e.t)) && (e.x ? true : e.v !== undefined && e.v !== null);
  }

  /* True if entry a should win over entry b. Equal times are settled the same way on every device. */
  function later(a, b) {
    if (a.t !== b.t) return a.t > b.t;
    return a !== b && keyOf(a) > keyOf(b);
  }

  /* Days are text, YYYY-MM-DD. This adds days without touching the reader's time zone. */
  function dayAdd(day, n) {
    var p = day.split('-');
    return iso(Date.UTC(Number(p[0]), Number(p[1]) - 1, Number(p[2])) + n * 86400000).slice(0, 10);
  }
  function isDay(day) { return typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day); }

  /* A copy of a {day: [ids]} table without the days before "from". */
  function daysSince(days, from) {
    var out = {};
    Object.keys(days || {}).forEach(function (day) {
      if (isDay(day) && day >= from && Array.isArray(days[day])) out[day] = days[day].map(String);
    });
    return out;
  }

  function countIds(days) {
    var n = 0;
    Object.keys(days).forEach(function (day) { n += days[day].length; });
    return n;
  }

  /* Adds to "into" every id of "days" it does not hold yet. Says whether anything was added. */
  function addDays(into, days) {
    var had = {}, added = false;
    Object.keys(into).forEach(function (day) { into[day].forEach(function (id) { had[id] = true; }); });
    Object.keys(days || {}).sort().forEach(function (day) {
      if (!isDay(day) || !Array.isArray(days[day])) return;
      days[day].forEach(function (id) {
        id = String(id);
        if (had[id]) return;
        had[id] = true;
        (into[day] || (into[day] = [])).push(id);
        added = true;
      });
    });
    return added;
  }

  /* ---------- reading a list of papers that some other program wrote ---------- */

  /* The first of these field names that the object has, whatever its capitals. */
  function field(o, names) {
    var lower = {};
    Object.keys(o).forEach(function (k) { lower[k.toLowerCase().replace(/[\s_-]/g, '')] = o[k]; });
    for (var i = 0; i < names.length; i++) {
      var v = lower[names[i]];
      if (v !== undefined && v !== null && v !== '') return v;
    }
    return undefined;
  }

  /* A DOI as the job writes it: lower case, no address in front, plain hyphens. */
  function cleanDoi(value) {
    var d = text(value).toLowerCase().replace(/[\u2010-\u2015\u2212]/g, '-')
      .replace(/^https?:\/\/(dx\.)?doi\.org\//, '').replace(/^doi:\s*/, '');
    return /^10\.\d{4,9}\/\S+$/.test(d) ? d : '';
  }

  function cleanPmid(value) {
    var m = /^(?:pmid:?\s*)?(\d{1,9})$/i.exec(text(value));
    return m ? m[1] : '';
  }

  /* One author as "Surname, Given names or initials", the form EndNote reads. */
  function cleanAuthor(a) {
    if (a && typeof a === 'object') {
      var last = text(field(a, ['last', 'lastname', 'family', 'surname']));
      var first = text(field(a, ['initials', 'fore', 'forename', 'given', 'first', 'firstname']));
      if (last) return first ? last + ', ' + first : last;
      return text(field(a, ['collective', 'name', 'literal']));
    }
    var s = text(a);
    if (!s || s.indexOf(',') >= 0) return s;
    var parts = s.split(' ');
    if (parts.length < 2) return s;
    var tail = parts[parts.length - 1];
    /* "Lopes AC": PubMed's form, the surname first and then the initials */
    if (/^[A-Z]{1,4}$/.test(tail)) return parts.slice(0, -1).join(' ') + ', ' + tail;
    /* "Antonio C. Lopes": given names first */
    return tail + ', ' + parts.slice(0, -1).join(' ');
  }

  function cleanAuthors(value) {
    var list = value;
    if (typeof value === 'string') {
      if (value.indexOf(';') >= 0) list = value.split(';');
      else if (/\sand\s/.test(value)) list = value.split(/\s+and\s+|,\s*/);
      else if (/^[^,]+ [A-Z]{1,4}(, [^,]+ [A-Z]{1,4})+$/.test(text(value))) list = value.split(',');
      else list = [value];
    }
    if (!Array.isArray(list)) list = list ? [list] : [];
    return list.map(cleanAuthor).filter(function (a) { return a !== ''; });
  }

  function surname(author) { return text(String(author).split(',')[0]); }

  /* Turns one record of a foreign list into a paper the page can keep. null if it has no number. */
  function foreignPaper(p) {
    if (!p || typeof p !== 'object') return null;
    var doi = cleanDoi(field(p, ['doi', 'articledoi']));
    var pmid = cleanPmid(field(p, ['pmid', 'pubmedid', 'pubmed', 'pm', 'uid']));
    if (!doi && !pmid) return null;
    var authors = cleanAuthors(field(p, ['authors', 'author', 'au', 'creators']));
    var year = /(1[5-9]\d\d|20\d\d|21\d\d)/.exec(text(field(p, ['year', 'pubyear', 'd', 'date', 'pubdate', 'published', 'issued'])));
    var paper = {
      id: doi || 'pmid:' + pmid,
      pmid: pmid,
      t: text(field(p, ['title', 't', 'articletitle'])),
      fa: authors.length ? surname(authors[0]) : text(field(p, ['fa', 'firstauthor'])),
      la: authors.length > 1 ? surname(authors[authors.length - 1]) : text(field(p, ['la', 'lastauthor'])),
      j: text(field(p, ['journal', 'j', 'journalabbrev', 'source', 'containertitle', 'journaltitle'])),
      d: year ? year[1] : '',
      cl: []
    };
    if (authors.length) paper.au = authors;
    return paper;
  }

  function foreignList(obj) {
    if (Array.isArray(obj)) return obj;
    if (!obj || typeof obj !== 'object') return null;
    var list = field(obj, ['papers', 'items', 'records', 'references', 'kept']);
    return Array.isArray(list) ? list : null;
  }

  /* ---------- a place to keep text when the browser gives none (tests, private windows) ---------- */

  function memory() {
    var m = {};
    return {
      getItem: function (k) { return Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null; },
      setItem: function (k, v) { m[k] = String(v); },
      removeItem: function (k) { delete m[k]; },
      key: function (i) { var ks = Object.keys(m); return i < ks.length ? ks[i] : null; },
      get length() { return Object.keys(m).length; }
    };
  }

  /* ---------- the store ---------- */

  function make(storage, clock) {
    var S = {};
    var device = '';
    var own = {};                              /* year -> {pushed: n, entries: [...]} */
    var from = {};                             /* "device/year" -> {sha, entries, cards, titles} */
    var seen = {cards: {}, titles: {}};        /* kind -> year -> {dirty, rev, days} */
    var newest = {};                           /* name -> the newest entry from any device */
    var seenMap = {cards: null, titles: null}; /* kind -> {id: first day seen}, built when asked */
    var raw = {};                              /* storage key -> the text last read or written */
    var listeners = [];
    var watchers = [];
    var waitingSaves = {};
    var full = false;
    var refused = {};                          /* storage keys whose last write did not fit */
    var broken = false;
    var limits = {safe: SAFE_SIZE, hard: HARD_SIZE, titles: TITLES_IN_FILE};

    function today() { return iso(clock()).slice(0, 10); }

    /* ----- reading and writing the device copy ----- */

    function read(key) {
      var value = null;
      try { value = storage.getItem(key); } catch (e) { value = null; }
      raw[key] = value;
      return value;
    }

    function write(key, value) {
      var body = ascii(value);
      try {
        storage.setItem(key, body);
        raw[key] = body;
        delete refused[key];
        full = Object.keys(refused).length > 0;      /* a small write that fits does not mean the large one was stored */
        return true;
      } catch (e) {
        refused[key] = true;
        full = true;   /* the browser's storage is full; the page keeps working from memory and says so */
        return false;
      }
    }

    function drop(key) {
      delete refused[key];
      full = Object.keys(refused).length > 0;
      try { storage.removeItem(key); } catch (e) { /* nothing to do */ }
      raw[key] = null;
    }

    /* Reads one stored object. Text that cannot be read is put aside, never thrown away. */
    function parse(key) {
      var value = read(key);
      if (value === null) return null;
      try {
        var o = JSON.parse(value);
        return o && typeof o === 'object' ? o : null;
      } catch (e) {
        broken = true;
        var aside = 'rd.broken.' + key.slice(3) + '.';
        /* once is enough: a copy at every visit would fill the browser's storage */
        var had = keysWith(aside).some(function (k) { try { return storage.getItem(k) === value; } catch (e3) { return false; } });
        try { if (!had) storage.setItem(aside + clock(), value); } catch (e2) { /* full */ }
        return null;
      }
    }

    function keysWith(prefix) {
      var out = [];
      try {
        for (var i = 0; i < storage.length; i++) {
          var k = storage.key(i);
          if (k && k.indexOf(prefix) === 0) out.push(k);
        }
      } catch (e) { /* no storage */ }
      return out;
    }

    function newName() {
      var letters = 'abcdefghjkmnpqrstuvwxyz23456789', out = '', i;
      var bytes = [];
      if (root.crypto && root.crypto.getRandomValues) {
        bytes = root.crypto.getRandomValues(new Uint8Array(8));
      } else {
        for (i = 0; i < 8; i++) bytes.push(Math.floor(Math.random() * 256));
      }
      for (i = 0; i < 8; i++) out += letters.charAt(bytes[i] % letters.length);
      return out;
    }

    function load() {
      device = text(read('rd.device'));
      if (!/^[a-z0-9]{4,20}$/.test(device)) {
        device = newName();
        try { storage.setItem('rd.device', device); raw['rd.device'] = device; } catch (e) { full = true; }
      }
      own = {};
      keysWith('rd.own.').forEach(function (key) {
        var o = parse(key);
        if (!o || !Array.isArray(o.entries)) return;
        var entries = o.entries.filter(validEntry);
        own[key.slice(7)] = {pushed: Math.max(0, Math.min(Number(o.pushed) || 0, entries.length)), entries: entries};
      });
      from = {};
      keysWith('rd.from.').forEach(function (key) {
        var rest = key.slice(8), dot = rest.lastIndexOf('.');
        var o = parse(key);
        if (dot < 1 || !o) return;
        from[rest.slice(0, dot) + '/' + rest.slice(dot + 1)] = tidyFile(o, o.sha);
      });
      seen = {cards: {}, titles: {}};
      ['cards', 'titles'].forEach(function (kind) {
        var keep = dayAdd(today(), -(kind === 'cards' ? CARD_DAYS : TITLE_DAYS));
        keysWith('rd.' + kind + '.').forEach(function (key) {
          var o = parse(key);
          if (!o) return;
          seen[kind][key.slice(kind.length + 4)] = {dirty: !!o.dirty, rev: 0, days: daysSince(o.days, keep)};
        });
      });
      rebuild();
    }

    /* What the page keeps of one backup file: its entries, and the seen sets that still matter. */
    function tidyFile(body, sha) {
      return {
        sha: text(sha),
        entries: (Array.isArray(body.entries) ? body.entries : []).filter(validEntry),
        cards: daysSince(body.cards, dayAdd(today(), -CARD_DAYS)),
        titles: daysSince(body.titles, dayAdd(today(), -TITLE_DAYS))
      };
    }

    function everyEntry(fn) {
      Object.keys(own).forEach(function (year) { own[year].entries.forEach(fn); });
      Object.keys(from).forEach(function (k) { from[k].entries.forEach(fn); });
    }

    function consider(e) {
      var cur = newest[e.n];
      if (!cur || later(e, cur)) newest[e.n] = e;
    }

    function rebuild() {
      newest = {};
      everyEntry(consider);
      seenMap = {cards: null, titles: null};
    }

    function saveOwn(year) {
      var o = own[year];
      if (o && o.entries.length) write('rd.own.' + year, {pushed: o.pushed, entries: o.entries});
      else drop('rd.own.' + year);
    }

    function saveSeen(kind, year) {
      var key = 'rd.' + kind + '.' + year, b = seen[kind][year];
      if (!b) { drop(key); return; }
      /* another tab of the same browser may have added to this set: take that in first */
      var stored = null;
      try { stored = storage.getItem(key); } catch (e) { stored = null; }
      if (stored !== null && stored !== raw[key]) {
        try {
          var other = JSON.parse(stored);
          if (addDays(b.days, other.days)) seenMap[kind] = null;
          b.dirty = b.dirty || !!other.dirty;
        } catch (e2) { /* unreadable: ours replaces it */ }
      }
      write(key, {dirty: b.dirty, days: b.days});
    }

    /* Seen marks arrive in bursts (a list of titles). Save each set once, a moment later. */
    function saveSeenSoon(kind, year) {
      var key = kind + '.' + year;
      if (typeof root.setTimeout !== 'function') { saveSeen(kind, year); return; }
      if (waitingSaves[key]) return;
      waitingSaves[key] = true;
      root.setTimeout(function () {
        if (!waitingSaves[key]) return;
        delete waitingSaves[key];
        saveSeen(kind, year);
      }, 50);
    }

    function flush() {
      Object.keys(waitingSaves).forEach(function (key) {
        var dot = key.indexOf('.');
        delete waitingSaves[key];
        saveSeen(key.slice(0, dot), key.slice(dot + 1));
      });
    }

    /* If another tab of this browser wrote this year's entries since we read them, read them again. */
    function upToDate(year) {
      var key = 'rd.own.' + year, stored = null;
      try { stored = storage.getItem(key); } catch (e) { return; }
      if (stored !== (raw[key] === undefined ? null : raw[key])) { flush(); load(); }
    }

    function tell(info) {
      watchers.concat(info.seen ? [] : listeners).forEach(function (fn) {
        try { fn(info); } catch (e) { /* one listener's fault must not stop the others */ }
      });
    }

    /* ----- writing entries ----- */

    function whereOwn(e) {
      var year = e.t.slice(0, 4), o = own[year];
      var i = o ? o.entries.lastIndexOf(e) : -1;
      return i < 0 ? null : {year: year, index: i};
    }

    function removeOwnAt(at) {
      var o = own[at.year];
      o.entries.splice(at.index, 1);
      if (at.index < o.pushed) o.pushed -= 1;
    }

    /* Writes one entry. Returns it, or null when nothing changed.
       value null means "removed". force writes even if the value is the same as now. */
    function put(name, value, force) {
      var removing = value === null;
      upToDate(iso(clock()).slice(0, 4));
      var prev = newest[name];
      if (removing) {
        if (!prev || prev.x) return null;
      } else if (!force && prev && !prev.x && JSON.stringify(prev.v) === JSON.stringify(value)) {
        return null;
      }
      var now = clock(), t = now;
      if (prev && Date.parse(prev.t) >= t) t = Date.parse(prev.t) + 1;   /* the reader's latest action always wins */
      var e = removing ? {n: name, t: iso(t), x: 1} : {n: name, t: iso(t), v: value};
      var year = e.t.slice(0, 4), touched = {};
      touched[year] = true;

      if (NO_HISTORY.test(name)) {
        /* housekeeping: this device keeps only its newest entry for the name */
        Object.keys(own).forEach(function (y) {
          var o = own[y];
          for (var i = o.entries.length - 1; i >= 0; i--) {
            if (o.entries[i].n === name) { removeOwnAt({year: y, index: i}); touched[y] = true; }
          }
        });
      } else if (prev && !prev.x && !removing && now - Date.parse(prev.t) < BURST_MS) {
        /* a burst of typing: replace our own last entry, if the backup has not been sent it yet */
        var at = whereOwn(prev);
        if (at && at.index >= Math.max(own[at.year].pushed, own[at.year].sent || 0)) {
          removeOwnAt(at);
          touched[at.year] = true;
        }
      }

      (own[year] || (own[year] = {pushed: 0, entries: []})).entries.push(e);
      newest[name] = e;
      Object.keys(touched).forEach(saveOwn);
      return e;
    }

    /* ----- kept papers: the paper's details are stored once, apart from the reader's marks ----- */

    function isKeptName(name) { return name.indexOf('kept:') === 0; }

    function paperId(paper) {
      if (!paper || typeof paper !== 'object') return '';
      var id = text(paper.id);
      if (id) return id;
      var doi = cleanDoi(paper.doi);
      if (doi) return doi;
      var pmid = cleanPmid(paper.pmid);
      return pmid ? 'pmid:' + pmid : '';
    }

    /* The details kept with a paper. Small on purpose: no abstract, no facts, no quotation. */
    function details(paper, id) {
      var s = {
        id: id,
        pmid: cleanPmid(paper.pmid),
        t: text(paper.t !== undefined ? paper.t : paper.title),
        fa: text(paper.fa),
        la: text(paper.la),
        j: text(paper.j !== undefined ? paper.j : paper.journal),
        d: text(paper.d !== undefined ? paper.d : paper.year),
        cl: Array.isArray(paper.cl) ? paper.cl.map(String) : []
      };
      /* optional, filled when known: every author, the journal's full name, volume, issue, pages */
      if (Array.isArray(paper.au) && paper.au.length) s.au = paper.au.map(text);
      ['jf', 'vol', 'iss', 'pg'].forEach(function (k) { if (text(paper[k])) s[k] = text(paper[k]); });
      /* what the links need: a free copy at PubMed Central, a preprint server */
      if (/^PMC\d+$/.test(text(paper.free))) s.free = text(paper.free);
      if (text(paper.src) && paper.src !== 'pubmed') s.src = text(paper.src);
      if (paper.pre) s.pre = true;
      return s;
    }

    function paperOf(id) {
      var e = newest['paper:' + id];
      if (e && !e.x) return details(e.v && typeof e.v === 'object' ? e.v : {}, id);      /* an imported file can hold anything */
      return {id: id, pmid: id.indexOf('pmid:') === 0 ? id.slice(5) : '', t: '', fa: '', la: '', j: '', d: '', cl: []};
    }

    /* The value as the rest of the page sees it. */
    function shown(name, e) {
      var v = copy(e.v);
      if (isKeptName(name) && (!v || typeof v !== 'object' || Array.isArray(v))) v = {};
      if (isKeptName(name)) {
        v.q = text(typeof v.q === 'object' ? '' : v.q);
        v.line = text(typeof v.line === 'object' ? '' : v.line);
        v.read = !!v.read;
        v.paper = paperOf(name.slice(5));
        if (!v.when) v.when = e.t;
      }
      return v;
    }

    function setValue(name, value) {
      if (!isKeptName(name) || typeof value !== 'object') return !!put(name, value, false);
      var id = name.slice(5), paper = value.paper, changed = false;
      delete value.paper;
      if (paper && typeof paper === 'object') changed = !!put('paper:' + id, details(paper, id), false);
      var e = put(name, value, false);
      if (e) {
        /* every backup file should be readable alone: put the paper's details in this year's file too */
        var year = e.t.slice(0, 4), cur = newest['paper:' + id];
        var here = own[year].entries.some(function (x) { return x.n === 'paper:' + id; });
        if (!here && cur && !cur.x) put('paper:' + id, copy(cur.v), true);
      }
      return changed || !!e;
    }

    function keptNames() {
      return Object.keys(newest).filter(function (name) { return isKeptName(name) && !newest[name].x; });
    }

    function keptIdFor(idOrPmid) {
      var id = text(idOrPmid);
      if (!id) return '';
      if (newest['kept:' + id]) return id;
      if (/^\d+$/.test(id)) {
        if (newest['kept:pmid:' + id]) return 'pmid:' + id;
        var names = keptNames();
        for (var i = 0; i < names.length; i++) {
          var p = newest['paper:' + names[i].slice(5)];
          if (p && !p.x && p.v.pmid === id) return names[i].slice(5);
        }
      }
      return id;
    }

    /* ----- what was seen ----- */

    function seenAll(kind) {
      if (seenMap[kind]) return seenMap[kind];
      var map = {};
      function take(days) {
        Object.keys(days).forEach(function (day) {
          days[day].forEach(function (id) { if (!map[id] || day < map[id]) map[id] = day; });
        });
      }
      Object.keys(seen[kind]).forEach(function (year) { take(seen[kind][year].days); });
      Object.keys(from).forEach(function (k) { take(from[k][kind]); });
      seenMap[kind] = map;
      return map;
    }

    function saw(kind, id, day) {
      id = text(id);
      if (!id || !isDay(day)) return;
      var map = seenAll(kind);
      if (map[id]) return;   /* seen before, here or on another device: the first day stands */
      var year = day.slice(0, 4);
      var b = seen[kind][year] || (seen[kind][year] = {dirty: false, rev: 0, days: {}});
      (b.days[day] || (b.days[day] = [])).push(id);
      b.dirty = true;
      b.rev += 1;
      map[id] = day;
      saveSeenSoon(kind, year);
      tell({names: [], remote: false, seen: true});
    }

    function allDays(kind) {
      var map = seenAll(kind), days = {};
      Object.keys(map).forEach(function (id) { (days[map[id]] || (days[map[id]] = [])).push(id); });
      return days;
    }

    /* ---------- the names in the build specification ---------- */

    S.ready = function () { return Promise.resolve(S); };

    S.get = function (name) {
      var e = newest[String(name)];
      return !e || e.x ? undefined : shown(String(name), e);
    };

    /* set(name, undefined) removes the name. That is an entry too. */
    S.set = function (name, value) {
      name = String(name);
      var changed = value === undefined || value === null ? !!put(name, null, false) : setValue(name, copy(value));
      if (changed) tell({names: [name], remote: false});
    };

    /* Older entries for a name, newest first: [{when, removed, value}]. */
    S.history = function (name) {
      name = String(name);
      var list = [], had = {};
      everyEntry(function (e) {
        if (e.n !== name || had[keyOf(e)]) return;
        had[keyOf(e)] = true;
        list.push(e);
      });
      list.sort(function (a, b) { return a === b ? 0 : later(a, b) ? -1 : 1; });
      return list.slice(1).map(function (e) {
        return {when: e.t, removed: !!e.x, value: e.x ? undefined : shown(name, e)};
      });
    };

    /* Keeps a paper. Keeping one that was removed brings back its question, mark and line. */
    S.keep = function (paper, extra) {
      var id = paperId(paper);
      if (!id) return undefined;
      var name = 'kept:' + id;
      var value = S.get(name), back = false;
      if (!value) {
        var older = S.history(name);
        for (var i = 0; i < older.length && !value; i++) if (older[i].value) value = older[i].value;
        back = !!value;
      }
      if (!value) {
        value = {q: '', read: false, line: '', when: iso(clock()), paper: paper};
        /* a first guess at the question, from the job's filing rule; the reader can change it in Kept */
        if (Array.isArray(paper.qs) && typeof paper.qs[0] === 'string') value.q = paper.qs[0];
      } else {
        /* known already: take what the caller knows now, and keep what was filled in before */
        var known = {};
        Object.keys(paper).forEach(function (k) {
          var v = paper[k];
          if (v !== undefined && v !== null && v !== '' && !(Array.isArray(v) && !v.length)) known[k] = v;
        });
        value.paper = Object.assign({}, value.paper, known);
      }
      Object.keys(extra || {}).forEach(function (k) {
        if (k === 'paper' || (back && !extra[k])) return;      /* an empty default must not wipe what the reader wrote */
        value[k] = extra[k];
      });
      S.set(name, value);
      return S.get(name);
    };

    S.unkeep = function (id) { S.set('kept:' + keptIdFor(id), undefined); };

    S.kept = function () {
      return keptNames().map(function (name) { return shown(name, newest[name]); })
        .sort(function (a, b) { return a.when < b.when ? 1 : a.when > b.when ? -1 : 0; });
    };

    S.isKept = function (id) {
      var e = newest['kept:' + keptIdFor(id)];
      return !!e && !e.x;
    };

    S.sawCard = function (id, day) { saw('cards', id, day); };
    S.sawTitle = function (id, day) { saw('titles', id, day); };
    S.seenCards = function () { return Object.assign({}, seenAll('cards')); };
    S.seenTitles = function () { return Object.assign({}, seenAll('titles')); };

    S.onChange = function (fn) { if (typeof fn === 'function') listeners.push(fn); };

    /* Everything, from every device the page knows, as one object. Never the key. */
    S.exportAll = function () {
      var list = [], had = {};
      everyEntry(function (e) {
        if (had[keyOf(e)]) return;
        had[keyOf(e)] = true;
        list.push(e);
      });
      list.sort(function (a, b) { return a === b ? 0 : later(a, b) ? 1 : -1; });
      return {app: 'reading-desk', about: ABOUT_EXPORT, v: 1, made: iso(clock()),
        entries: copy(list), cards: allDays('cards'), titles: allDays('titles')};
    };

    /* Takes in the page's own export, or a list of papers written by something else:
       {"papers": [{"pmid": "...", "doi": "...", "title": "...", "authors": ["..."], "journal": "...", "year": 2024}]}.
       Returns {added, kept, understood}: entries or papers taken in, papers new in Kept,
       whether the file was of a kind the page can read, and how many records in it could not be used. Nothing already here is changed. */
    S.importAll = function (obj) {
      var before = keptNames().length, added = 0, names = [], leftOut = 0;
      flush();
      if (obj && typeof obj === 'object' && Array.isArray(obj.entries)) {
        var had = {}, touched = {};
        everyEntry(function (e) { had[keyOf(e)] = true; });
        /* a time in a far year is refused: nobody could ever write a later entry, so it could never be changed again */
        var usable = obj.entries.filter(function (e) { return validEntry(e) && e.t < '2200'; });
        leftOut = obj.entries.length - usable.length;
        usable.forEach(function (e) {
          if (had[keyOf(e)]) return;
          if (NO_HISTORY.test(e.n) && newest[e.n] && !later(e, newest[e.n])) return;
          had[keyOf(e)] = true;
          var year = e.t.slice(0, 4);
          (own[year] || (own[year] = {pushed: 0, entries: []})).entries.push(copy(e));
          touched[year] = true;
          names.push(e.n);
          added += 1;
        });
        Object.keys(touched).forEach(saveOwn);
        ['cards', 'titles'].forEach(function (kind) {
          var days = obj[kind];
          Object.keys(days && typeof days === 'object' ? days : {}).forEach(function (day) {
            if (Array.isArray(days[day])) days[day].forEach(function (id) { saw(kind, id, day); });
          });
        });
        flush();
        rebuild();
      } else {
        var list = foreignList(obj);
        if (!list) return {added: 0, kept: 0, understood: false};
        list.forEach(function (p) {
          var paper = foreignPaper(p);
          if (!paper) leftOut += 1;
          if (!paper || S.isKept(paper.id) || (paper.pmid && S.isKept(paper.pmid))) return;
          var name = 'kept:' + paper.id;
          if (setValue(name, {paper: paper, q: '', read: false, line: '', when: iso(clock())})) {
            names.push(name);
            added += 1;
          }
        });
      }
      if (names.length) tell({names: names, remote: false});
      return {added: added, kept: keptNames().length - before, understood: true, leftOut: leftOut,
        records: (Array.isArray(obj.entries) ? obj.entries : foreignList(obj)).length};
    };

    S.deviceId = function () { return device; };
    S.hasVisit = function () { return S.get('visit') !== undefined; };

    /* ---------- for js/sync.js and js/kept.js only (names that start with _) ---------- */

    /* Every name with this beginning, removed ones too: [{name, removed, when}]. */
    S._names = function (prefix) {
      return Object.keys(newest).filter(function (name) { return name.indexOf(prefix) === 0; })
        .map(function (name) { return {name: name, removed: !!newest[name].x, when: newest[name].t}; });
    };

    S._watch = function (fn) { watchers.push(fn); };
    S._limits = limits;
    S._flush = flush;

    /* A plain sentence when what the reader does now is not being stored on this device, else ''. */
    S._unsaved = function () {
      if (full) return 'Not stored: this browser has no room left for what the page remembers. It is lost when the page closes, unless a backup is set up. Export a copy now, from Kept.';
      if (S._temporary) return 'This browser is not letting the page store anything (a private window?). What you keep or have seen is forgotten when the page closes.';
      return '';
    };

    /* How much of a year this device holds that the backup is known to hold too: [entries, cards seen]. */
    S._holds = function (year) {
      return [own[year] ? own[year].pushed : 0, seen.cards[year] ? countIds(seen.cards[year].days) : 0];
    };

    /* A plain sentence when the device copy itself is in trouble, else ''. */
    S._trouble = function () {
      if (full) return 'This browser has no room left for what the page remembers. Export a copy now, from Kept.';
      if (broken) return 'Part of what this page remembered could not be read on this device. A backup or an exported copy can bring it back.';
      return '';
    };

    function yearsHere() {
      var years = {};
      [own, seen.cards, seen.titles].forEach(function (o) { Object.keys(o).forEach(function (y) { years[y] = true; }); });
      return Object.keys(years).sort();
    }

    S._years = yearsHere;

    function isDirty(year) {
      var o = own[year];
      return !!((o && o.pushed < o.entries.length) || (seen.cards[year] && seen.cards[year].dirty) ||
        (seen.titles[year] && seen.titles[year].dirty));
    }

    /* The years whose backup file is behind this device. */
    S._dirty = function () { return yearsHere().filter(isDirty); };

    /* How many of the reader's own changes are not in the backup yet. */
    S._waiting = function () {
      var n = 0;
      Object.keys(own).forEach(function (year) {
        var o = own[year];
        for (var i = o.pushed; i < o.entries.length; i++) if (READER_MADE.test(o.entries[i].n)) n += 1;
      });
      return n;
    };

    /* The text of this device's backup file for one year, and what is in it.
       What the backup already holds always stays in. New entries are added while there is room. */
    S._body = function (year) {
      flush();
      upToDate(year);
      var o = own[year] || {pushed: 0, entries: []};
      var cards = seen.cards[year] ? seen.cards[year].days : {};
      var titles = {}, room = limits.titles;
      if (seen.titles[year]) {
        Object.keys(seen.titles[year].days).sort().reverse().forEach(function (day) {   /* newest days first */
          var size = ascii(seen.titles[year].days[day]).length + 16;
          if (room - size < 0) { room = -1; return; }
          room -= size;
          titles[day] = seen.titles[year].days[day];
        });
      }
      var head = '{\n"about": ' + ascii(ABOUT_FILE) + ',\n"app": "reading-desk",\n"v": 1,\n"device": ' +
        ascii(device) + ',\n"year": ' + ascii(year) + ',\n"entries": [\n';
      var tail = '\n],\n"cards": ' + ascii(cards) + ',\n"titles": ' + ascii(titles) + '\n}\n';
      var lines = [], size = head.length + tail.length;
      for (var i = 0; i < o.entries.length; i++) {
        var line = ascii(o.entries[i]);
        if (i >= o.pushed && size + line.length + 2 > limits.hard) break;
        lines.push(line);
        size += line.length + 2;
      }
      if (own[year]) own[year].sent = lines.length;   /* these may not be rewritten while the write is on its way */
      return {
        text: head + lines.join(',\n') + tail,
        keys: o.entries.slice(0, lines.length).map(keyOf),
        added: lines.length - o.pushed,
        all: lines.length === o.entries.length,
        revs: {cards: seen.cards[year] ? seen.cards[year].rev : 0, titles: seen.titles[year] ? seen.titles[year].rev : 0}
      };
    };

    /* The write described by plan (from _body) has reached the backup. */
    S._pushed = function (year, plan) {
      upToDate(year);
      var o = own[year];
      if (o) {
        var n = 0;
        while (n < plan.keys.length && n < o.entries.length && keyOf(o.entries[n]) === plan.keys[n]) n += 1;
        o.pushed = n;
        delete o.sent;
        saveOwn(year);
      }
      ['cards', 'titles'].forEach(function (kind) {
        var b = seen[kind][year];
        if (b && b.dirty && b.rev === plan.revs[kind]) { b.dirty = false; saveSeen(kind, year); }
      });
      tell({names: [], remote: false, seen: true});
    };

    /* The write did not happen: entries may be rewritten again. */
    S._unsent = function (year) { if (own[year]) delete own[year].sent; };

    /* What the backup holds of this device's own file for a year has just been read.
       Afterwards the first "pushed" entries are exactly those the backup has, and anything
       it had that this device lacked is here too. Nothing is ever dropped. */
    S._absorb = function (year, body) {
      flush();
      upToDate(year);
      var theirs = (Array.isArray(body.entries) ? body.entries : []).filter(validEntry);
      var o = own[year] || (own[year] = {pushed: 0, entries: []});
      var inBackup = {}, here = {};
      theirs.forEach(function (e) { inBackup[keyOf(e)] = true; });
      o.entries.forEach(function (e) { here[keyOf(e)] = true; });
      var both = o.entries.filter(function (e) { return inBackup[keyOf(e)]; });
      var onlyHere = o.entries.filter(function (e) { return !inBackup[keyOf(e)]; });
      var onlyThere = theirs.filter(function (e) {
        if (here[keyOf(e)]) return false;
        here[keyOf(e)] = true;
        return !(NO_HISTORY.test(e.n) && newest[e.n] && !later(e, newest[e.n]));
      }).map(copy);
      o.entries = both.concat(onlyThere, onlyHere);
      o.pushed = both.length + onlyThere.length;
      delete o.sent;
      saveOwn(year);
      ['cards', 'titles'].forEach(function (kind) {
        var theirDays = daysSince(body[kind], dayAdd(today(), -(kind === 'cards' ? CARD_DAYS : TITLE_DAYS)));
        var b = seen[kind][year];
        if (!b && !countIds(theirDays)) return;
        b = b || (seen[kind][year] = {dirty: false, rev: 0, days: {}});
        var mine = countIds(b.days);
        addDays(b.days, theirDays);
        /* behind only if this device holds something the file does not (titles are cut short in the file on purpose) */
        b.dirty = kind === 'cards' ? countIds(b.days) > countIds(theirDays) : b.dirty && mine > 0;
        saveSeen(kind, year);
      });
      rebuild();
      if (onlyThere.length) tell({names: onlyThere.map(function (e) { return e.n; }), remote: true});
      return onlyThere.length;
    };

    /* The backup has no file of this device for that year: nothing of it is backed up. */
    S._missing = function (year) {
      if (own[year]) { own[year].pushed = 0; delete own[year].sent; saveOwn(year); }
      ['cards', 'titles'].forEach(function (kind) {
        var b = seen[kind][year];
        if (b && countIds(b.days)) { b.dirty = true; saveSeen(kind, year); }
      });
    };

    S._sha = function (dev, year) {
      var f = from[dev + '/' + year];
      return f ? f.sha : '';
    };

    /* Another device's backup file has been read: keep a copy and join it in. */
    S._take = function (dev, year, sha, body) {
      var before = {};
      Object.keys(newest).forEach(function (name) { before[name] = keyOf(newest[name]); });
      var seenBefore = countIds(allDays('cards')) + countIds(allDays('titles'));
      var f = tidyFile(body, sha);
      from[dev + '/' + year] = f;
      write('rd.from.' + dev + '.' + year, f);
      rebuild();
      var names = Object.keys(newest).filter(function (name) { return before[name] !== keyOf(newest[name]); });
      if (names.length) tell({names: names, remote: true});
      else if (countIds(allDays('cards')) + countIds(allDays('titles')) !== seenBefore) tell({names: [], remote: true, seen: true});
      return names.length;
    };

    /* The device takes a new name. What the backup already holds under the old name becomes
       "another device's file"; what is still waiting will be written under the new name.
       Used when a file has grown large, and when this device's own file can no longer be read. */
    S._rotate = function () {
      flush();
      var old = device;
      yearsHere().forEach(function (year) {
        var o = own[year] || {pushed: 0, entries: []};
        var kept = {sha: '', entries: o.entries.slice(0, o.pushed), cards: {}, titles: {}};
        ['cards', 'titles'].forEach(function (kind) {
          var b = seen[kind][year];
          if (b && !b.dirty) {
            kept[kind] = b.days;
            delete seen[kind][year];
            drop('rd.' + kind + '.' + year);
          }
        });
        if (kept.entries.length || countIds(kept.cards) || countIds(kept.titles)) {
          from[old + '/' + year] = kept;
          write('rd.from.' + old + '.' + year, kept);
        }
        own[year] = {pushed: 0, entries: o.entries.slice(o.pushed)};
        if (!own[year].entries.length) delete own[year];
        saveOwn(year);
      });
      device = newName();
      try { storage.setItem('rd.device', device); raw['rd.device'] = device; } catch (e) { full = true; }
      rebuild();
      return device;
    };

    /* Another tab of this browser changed the device copy: read it again. */
    S._reload = function () {
      flush();
      load();
      tell({names: [], remote: false, tab: true});
    };

    load();
    return S;
  }

  /* ---------- start ---------- */

  var storage = null;
  try {
    storage = root.localStorage || null;
    if (storage) { storage.getItem('rd.device'); }
  } catch (e) {
    storage = null;   /* a private window, or storage switched off: remember for this visit only */
  }
  var temporary = !storage;

  /* RD.now is the page's clock (js/core.js; a test can move it). Without it, the device's own. */
  RD.store = make(storage || memory(), function () { return typeof RD.now === 'function' ? RD.now() : Date.now(); });
  RD.store._temporary = temporary;
  RD.store._make = make;
  RD.store._memory = memory;
  RD.store._foreignPaper = foreignPaper;

  if (!temporary && typeof root.addEventListener === 'function') {
    root.addEventListener('storage', function (ev) {
      var k = ev.key || '';
      if (/^rd\.(own|from|cards|titles)\./.test(k) || k === 'rd.device' || ev.key === null) RD.store._reload();
    });
    root.addEventListener('pagehide', function () { RD.store._flush(); });
  }
})(typeof window !== 'undefined' ? window : this);
