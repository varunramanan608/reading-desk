/* Reading Desk: the core of the page.

   What every screen shares: building page elements, showing titles safely, dates, the routes,
   loading the data files, asking PubMed, links, and the status line at the top.

   Plain script: no build step, no framework, nothing from another site.
   The one rule that matters most: text that was fetched (a title, an abstract, a reply from
   PubMed) is only ever put on the page as text. Nothing in this file turns a string into HTML.

   Parts, in this order:
     1  building elements          RD.el
     2  titles and abstracts       RD.inline
     3  dates                      RD.dates
     4  the data files             DESK.*, RD.data
     5  PubMed from the browser    RD.pubmed
     6  links                      RD.links
     7  routes and the page frame  RD.route, RD.go, RD.refresh, RD.say, RD.groups, RD.start
*/
(function () {
  'use strict';

  var RD = window.RD = window.RD || {};
  var DESK = window.DESK = window.DESK || {};

  // For tests only: "?now=2031-03-02T09:00:00Z" in the address makes the page believe it is that
  // moment. Without it, the reader's own clock is used. It works only on this computer: on the
  // public page a link with "?now=" could make old papers look fresh and write wrong dates into
  // what the page remembers.
  var pretendNow = (function () {
    if (location.protocol !== 'file:' && location.hostname !== 'localhost' && location.hostname !== '127.0.0.1') { return null; }
    var m = /[?&]now=([^&#]+)/.exec(location.search || '');
    var ms = m ? Date.parse(decodeURIComponent(m[1])) : NaN;
    return isNaN(ms) ? null : ms - Date.now();
  })();
  RD.now = function () { return Date.now() + (pretendNow || 0); };

  // "?theme=dark" or "?theme=light" forces one look (for tests and screenshots).
  (function () {
    var m = /[?&]theme=(dark|light)\b/.exec(location.search || '');
    if (m) { document.documentElement.setAttribute('data-theme', m[1]); }
  })();

  function has(object, key) { return Object.prototype.hasOwnProperty.call(object, key); }
  function two(n) { return n < 10 ? '0' + n : String(n); }
  function pause(ms) { return new Promise(function (done) { setTimeout(done, ms); }); }

  // ---------------------------------------------------------------------------------------
  // 1. Building elements
  // ---------------------------------------------------------------------------------------

  var URL_ATTRIBUTES = {href: 1, src: 1, action: 1, formaction: 1, poster: 1, 'xlink:href': 1};
  var SAFE_SCHEMES = {'http:': 1, 'https:': 1, 'mailto:': 1, 'blob:': 1, 'file:': 1};
  var NEVER_MADE = {script: 1, iframe: 1, object: 1, embed: 1, style: 1, link: 1, meta: 1, base: 1, frame: 1};

  // An address is let through only if the browser itself reads it as an ordinary web, mail,
  // download or local-file address. "javascript:" and its relatives come back empty.
  function safeUrl(value) {
    try {
      var parsed = new URL(String(value), document.baseURI);
      return SAFE_SCHEMES[parsed.protocol] ? String(value) : '';
    } catch (e) {
      return '';
    }
  }

  function setAttribute(node, name, value) {
    if (value === null || value === undefined || value === false) { return; }
    var low = String(name).toLowerCase();
    if (low.slice(0, 2) === 'on' || low === 'style' || low === 'srcdoc') { return; }   // no script, no inline style
    if (URL_ATTRIBUTES[low]) {
      value = safeUrl(value);
      if (!value) { return; }
    }
    try { node.setAttribute(name, value === true ? '' : String(value)); } catch (e) { /* a bad name: leave it out */ }
  }

  function addChild(node, child) {
    if (child === null || child === undefined || child === false || child === true) { return; }
    if (Array.isArray(child)) {
      child.forEach(function (one) { addChild(node, one); });
    } else if (child.nodeType) {
      node.appendChild(child);
    } else {
      node.appendChild(document.createTextNode(String(child)));
    }
  }

  // RD.el('p', {class: 'src', text: 'Brain, 23 Dec'})
  // RD.el('a', {href: '#week'}, 'This week')
  // attrs: class, id, href, type, text, title, role, on: {click: fn}, data: {k: v}, attr: {name: value}.
  // Children are nodes or strings; strings always become text.
  RD.el = function (tag, attrs) {
    var name = String(tag).toLowerCase();
    if (NEVER_MADE[name]) { throw new Error('RD.el does not make <' + name + '>'); }
    var node = document.createElement(name);
    var first = 2, key, inner;
    if (attrs === null || attrs === undefined) {
      attrs = {};
    } else if (typeof attrs !== 'object' || attrs.nodeType || Array.isArray(attrs)) {
      attrs = {};
      first = 1;                               // called without attrs: the second argument is a child
    }
    for (key in attrs) {
      if (!has(attrs, key)) { continue; }
      var value = attrs[key];
      if (key === 'class') {
        if (value) { node.className = String(value); }
      } else if (key === 'text') {
        if (value !== null && value !== undefined) { node.textContent = String(value); }
      } else if (key === 'on') {
        for (inner in value) { if (has(value, inner) && typeof value[inner] === 'function') { node.addEventListener(inner, value[inner]); } }
      } else if (key === 'data') {
        for (inner in value) {
          if (has(value, inner) && value[inner] !== null && value[inner] !== undefined) {
            try { node.dataset[inner] = String(value[inner]); } catch (e) { /* a bad name: leave it out */ }
          }
        }
      } else if (key === 'attr') {
        for (inner in value) { if (has(value, inner)) { setAttribute(node, inner, value[inner]); } }
      } else {
        setAttribute(node, key, value);
      }
    }
    for (var i = first; i < arguments.length; i++) { addChild(node, arguments[i]); }
    return node;
  };

  // ---------------------------------------------------------------------------------------
  // 2. Titles and abstracts: the allow-list renderer
  // ---------------------------------------------------------------------------------------
  // Titles carry a little markup (italic gene names, H<sub>2</sub>O). This reads the string once,
  // makes real elements for a fixed list of harmless tags, and makes plain text of everything
  // else. A tag that is not on the list, such as <script> or <img onerror=...>, is shown as the
  // characters it is written with and does nothing.

  var KEEP = {i: 'i', em: 'i', italic: 'i', b: 'b', strong: 'b', bold: 'b', sub: 'sub', sup: 'sup', u: 'u', h4: 'strong', p: '', br: ''};
  var TAG = /<(\/?)(i|em|italic|b|strong|bold|sub|sup|u|h4|p|br)\s*(\/?)>/gi;
  var ENTITY = {lt: '<', gt: '>', amp: '&', quot: '"', apos: "'", nbsp: '\u00a0'};
  var DEEPEST = 8;                              // tags inside tags: more than this is not a real title

  function decodeOnce(s) {
    return s.replace(/&(?:#x([0-9a-f]{1,6})|#(\d{1,7})|(lt|gt|amp|quot|apos|nbsp));/gi, function (all, hex, dec, name) {
      if (name) { return ENTITY[name.toLowerCase()]; }
      var code = parseInt(hex || dec, hex ? 16 : 10);
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : all;
    });
  }

  RD.inline = function (text) {
    var frag = document.createDocumentFragment();
    var s = text === null || text === undefined ? '' : String(text);
    var stack = [frag], last = 0, m, name, i;
    function put(t) {
      if (t) { stack[stack.length - 1].appendChild(document.createTextNode(decodeOnce(t))); }
    }
    TAG.lastIndex = 0;                          // the pattern is shared, so start it from the beginning
    while ((m = TAG.exec(s))) {
      put(s.slice(last, m.index));
      last = TAG.lastIndex;
      name = KEEP[m[2].toLowerCase()];
      if (!name) { put(' '); continue; }       // <p> and <br> become a space
      if (m[1]) {                               // a closing tag: close back to the nearest open one of that kind
        for (i = stack.length - 1; i > 0; i--) { if (stack[i].localName === name) { break; } }
        if (i > 0) { stack.length = i; }
        if (name === 'strong') { put(' '); }
      } else if (!m[3] && stack.length <= DEEPEST) {
        var node = document.createElement(name);
        stack[stack.length - 1].appendChild(node);
        stack.push(node);
      }
    }
    put(s.slice(last));
    return frag;
  };

  // The same text with no markup at all (for copying, and for labels read aloud).
  function plain(text) { return RD.inline(text).textContent.replace(/\s+/g, ' ').trim(); }

  // ---------------------------------------------------------------------------------------
  // 3. Dates
  // ---------------------------------------------------------------------------------------
  // A day is always the text "YYYY-MM-DD" and is compared as text. It is never handed to
  // new Date() as a string, because that reads it as midnight in London and shows the day
  // before in New York.

  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

  function dayParts(day) {
    var m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(String(day || ''));
    return m ? {y: +m[1], m: m[2] ? +m[2] : 0, d: m[3] ? +m[3] : 0} : null;
  }
  // A day as a number, for arithmetic only.
  function dayNumber(day) {
    var p = dayParts(day);
    return p ? Date.UTC(p.y, (p.m || 1) - 1, p.d || 1) : NaN;
  }
  function dayText(ms) {
    var d = new Date(ms);
    return d.getUTCFullYear() + '-' + two(d.getUTCMonth() + 1) + '-' + two(d.getUTCDate());
  }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

  RD.dates = {
    // Today by the reader's clock.
    today: function () {
      var d = new Date(RD.now());
      return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate());
    },
    // The day n days after (or, with a negative n, before) a day.
    add: function (day, n) {
      var ms = dayNumber(day);
      return isNaN(ms) ? '' : dayText(ms + Math.round(n) * 86400000);
    },
    // How many days a is after b: diff('2026-12-30', '2026-12-28') is 2.
    diff: function (a, b) {
      return Math.round((dayNumber(a) - dayNumber(b)) / 86400000);
    },
    // The Monday on or before a day.
    monday: function (day) {
      var ms = dayNumber(day);
      if (isNaN(ms)) { return ''; }
      return dayText(ms - ((new Date(ms).getUTCDay() + 6) % 7) * 86400000);
    },
    // "23 Dec"; "23 Dec 2025" when it is not this year; "Dec" or "2026" when that is all there is.
    show: function (day) {
      var p = dayParts(day);
      if (!p) { return ''; }
      if (!p.m || p.m > 12) { return String(p.y); }
      var text = (p.d ? p.d + ' ' : '') + MONTHS[p.m - 1].slice(0, 3);
      return String(p.y) === RD.dates.today().slice(0, 4) ? text : text + ' ' + p.y;
    },
    // "Tuesday 29 December"; the year is added when it is not this year.
    long: function (day) {
      var p = dayParts(day), ms = dayNumber(day);
      if (!p || !p.m || !p.d || isNaN(ms)) { return RD.dates.show(day); }
      var text = WEEKDAYS[new Date(ms).getUTCDay()] + ' ' + p.d + ' ' + MONTHS[p.m - 1];
      return String(p.y) === RD.dates.today().slice(0, 4) ? text : text + ' ' + p.y;
    },
    // "3 hours ago", from a full time stamp such as "2026-12-30T07:41:12Z".
    ago: function (iso) {
      var ms = Date.parse(iso);
      if (isNaN(ms)) { return ''; }
      var minutes = Math.floor((RD.now() - ms) / 60000);
      if (minutes < -60) { return 'at a time ahead of this device\u2019s clock'; }
      if (minutes < 1) { return 'just now'; }
      if (minutes < 60) { return plural(minutes, 'minute') + ' ago'; }
      var hours = Math.floor(minutes / 60);
      if (hours < 48) { return plural(hours, 'hour') + ' ago'; }
      return plural(Math.floor(hours / 24), 'day') + ' ago';
    }
  };

  // ---------------------------------------------------------------------------------------
  // 4. The data files
  // ---------------------------------------------------------------------------------------
  // Every data file is a small script that makes one call: DESK.day({...}), DESK.status({...}).
  // The page loads one by adding a <script> tag, which also works when the page is opened from
  // disk. The calls below only put the object away; RD.data hands it out.

  var held = {status: null, statusCalls: 0, statusAt: 0, classics: null, guides: {}, questions: null, living: null};

  // The log of papers, as far as it has been loaded.
  var log;
  function emptyLog() {
    log = {
      days: {},         // day -> {day, bars, ids: [paper ids in the file's order]}
      months: {},       // month -> true once its joined file has run
      cardFiles: {},    // month -> [paper ids] from data/cards/<month>.js
      base: {},         // paper id -> the line as first written, with "day" added
      settled: {},      // paper id -> true when that line came from a cards file (changes already applied)
      changes: {},      // paper id -> [{day, n, change}]
      byPmid: {},       // PubMed ID -> paper id
      made: {}          // paper id -> the line with every known change applied (worked out when asked)
    };
  }
  emptyLog();

  // What the page uses when data/status.js could not be loaded: the same shape, with nothing in it.
  var NO_STATUS = {run: '', ok: false, cause: '', checked: 0, newest_day: '', sources: {}, bars: {},
    files: {days: [], months: [], cards: []}, notices: [], focus_query: '', repo: '', version: 1, missing: true};

  function addLine(line, day, settled) {
    if (!line || typeof line !== 'object' || !line.id) { return false; }
    var id = String(line.id);
    if (log.base[id] && (!settled || log.settled[id])) { return false; }     // seen already
    line.day = line.day || day;
    log.base[id] = line;
    if (settled) { log.settled[id] = true; }
    if (line.pmid) { log.byPmid[String(line.pmid)] = id; }
    delete log.made[id];
    return true;
  }

  // fromMonth: the day came out of a finished month's joined file.
  function addDay(o, fromMonth) {
    if (!o || typeof o !== 'object' || !o.day || log.days[o.day]) { return; }
    if (!Array.isArray(o.papers)) { return; }       // a day without its list is damaged, not empty
    var ids = [];
    o.papers.forEach(function (line) {
      if (line && line.id) {
        addLine(line, o.day, false);
        if (log.base[line.id].day === o.day) { ids.push(String(line.id)); }
      }
    });
    (o.changes || []).forEach(function (change, n) {
      if (!change || !change.id) { return; }
      var id = String(change.id);
      (log.changes[id] = log.changes[id] || []).push({day: o.day, n: n, change: change, old: fromMonth === true});
      if (change.set && change.set.pmid) { log.byPmid[String(change.set.pmid)] = id; }
      delete log.made[id];
    });
    log.days[o.day] = {day: o.day, bars: o.bars || {}, ids: ids};
  }

  DESK.status = function (o) {
    if (!o || typeof o !== 'object' || (o.notices && !Array.isArray(o.notices))) { return; }    // damaged: say so, use none of it
    held.status = o;
    held.statusCalls++;
  };
  DESK.day = function (o) { addDay(o); };
  DESK.month = function (o) {
    if (!o || !o.month || !Array.isArray(o.days)) { return; }
    o.days.forEach(function (day) { addDay(day, true); });
    log.months[o.month] = true;
  };
  DESK.cards = function (o) {
    if (!o || !o.month) { return; }
    var ids = [];
    (o.papers || []).forEach(function (line) {
      if (line && line.id && line.day) { addLine(line, line.day, true); ids.push(String(line.id)); }
    });
    log.cardFiles[o.month] = ids;
  };
  DESK.classics = function (o) { if (o && typeof o === 'object') { held.classics = o; } };
  DESK.guides = function (home, o) { if (home && o && typeof o === 'object') { held.guides[String(home)] = o; } };
  DESK.questions = function (o) { if (Array.isArray(o)) { held.questions = o; } };
  DESK.living = function (o) { if (o && typeof o === 'object') { held.living = o; } };

  // The retraction notices in the status file, by PubMed ID. They mark a paper even when the
  // day file that holds the job's own change line has not been loaded.
  var NOTICE_FLAG = {retracted: 'Retracted', replaced: 'Retracted and replaced', concern: 'Expression of concern', corrected: 'Corrected'};
  // How grave a flag or a kind of notice is. A paper that was corrected can be retracted later:
  // the graver word is always the one that is shown.
  function gravity(words) {
    words = String(words || '');
    return /retract|replac/i.test(words) ? 3 : /concern/i.test(words) ? 2 : /correct/i.test(words) ? 1 : 0;
  }
  function noticeFor(pmid) {
    var found = null;
    (RD.data.status().notices || []).forEach(function (n) {
      if (n && pmid && String(n.pmid) === String(pmid) && NOTICE_FLAG[n.kind] && (!found || gravity(n.kind) > gravity(found.kind))) { found = n; }
    });
    return found;
  }

  // One paper with every change the page knows of applied, in day order.
  function made(id) {
    if (log.made[id]) { return log.made[id]; }
    var base = log.base[id];
    if (!base) { return null; }
    var line = Object.assign({}, base);
    var list = (log.changes[id] || []).slice().sort(function (a, b) {
      return a.day < b.day ? -1 : a.day > b.day ? 1 : a.n - b.n;
    });
    list.forEach(function (entry) {
      // A line from a cards file holds every change up to now. An older change must not undo a later one.
      if (entry.old && log.settled[id]) { return; }
      if (entry.change.set && typeof entry.change.set === 'object') { Object.assign(line, entry.change.set); }
      if (entry.change.merged_into) { line.merged_into = String(entry.change.merged_into); }
    });
    line.id = id;
    line.day = base.day;
    var notice = line.pmid ? noticeFor(line.pmid) : null;
    if (notice && gravity(notice.kind) > gravity(line.flag)) { line.flag = NOTICE_FLAG[notice.kind]; }
    if (gravity(line.flag) === 3) { line.q = null; }       // never quote a result from a paper that was withdrawn
    log.made[id] = line;
    return line;
  }

  // One paper, one card. A line that was merged into another is left out of every list,
  // unless it is the one that carries the card.
  function mergedAway(line) {
    if (!line.merged_into) { return false; }
    if (!line.card) { return true; }
    var other = made(line.merged_into);
    return !!(other && other.card);
  }

  // Only files inside data/ are ever loaded, and only with these names.
  var DATA_FILE = /^data\/(?:(?:days|months|cards|guides)\/)?[A-Za-z0-9_-]+\.js(?:\?t=\d+)?$/;
  var scriptAddress = (function () {
    var rule = {createScriptURL: function (path) {
      if (DATA_FILE.test(path)) { return path; }
      throw new TypeError('Not a data file: ' + path);
    }};
    try {
      if (window.trustedTypes && window.trustedTypes.createPolicy) { return window.trustedTypes.createPolicy('desk-data', rule); }
    } catch (e) { /* the browser will then refuse the files, and the page says so */ }
    return rule;
  })();

  // What a file left behind, found again from its name.
  function delivered(path, callsBefore) {
    var m = /^data\/(?:(days|months|cards|guides)\/)?([A-Za-z0-9_-]+)\.js/.exec(path);
    if (!m) { return undefined; }
    if (m[1] === 'days') { return log.days[m[2]]; }
    if (m[1] === 'months') { return log.months[m[2]]; }
    if (m[1] === 'cards') { return log.cardFiles[m[2]]; }
    if (m[1] === 'guides') { return held.guides[m[2]]; }
    if (m[2] === 'status') { return held.statusCalls > callsBefore ? held.status : undefined; }
    if (m[2] === 'classics') { return held.classics; }
    if (m[2] === 'questions') { return held.questions; }
    if (m[2] === 'living') { return held.living; }
    return true;                                 // a file this page does not know: it ran, that is all we can say
  }

  var loading = {};                              // path -> promise, so that each file is asked for once
  var trouble = [];                              // files that failed since the screen was drawn

  RD.data = {
    // The status object. Before the status file has loaded (or if it cannot be), an empty one of the same shape.
    status: function () { return held.status || NO_STATUS; },

    // Adds one data script. Resolves with what the file delivered once it has run; rejects if it is missing or damaged.
    load: function (path) {
      path = String(path);
      if (loading[path]) { return loading[path]; }
      var promise = new Promise(function (resolve, reject) {
        var tag = document.createElement('script');
        var callsBefore = held.statusCalls;
        var timer = null;
        function finish(ran) {
          clearTimeout(timer);
          tag.onload = tag.onerror = null;
          if (tag.parentNode) { tag.parentNode.removeChild(tag); }
          var got = ran ? delivered(path, callsBefore) : undefined;
          if (got === undefined) {
            reject(new Error(ran ? 'The file ' + path + ' is damaged.' : 'The file ' + path + ' could not be loaded.'));
          } else {
            resolve(got);
          }
        }
        try {
          tag.src = scriptAddress.createScriptURL(path);
        } catch (e) {
          reject(e);
          return;
        }
        tag.onload = function () { finish(true); };
        tag.onerror = function () { finish(false); };
        timer = setTimeout(function () { finish(false); }, 20000);
        document.head.appendChild(tag);
      });
      loading[path] = promise;
      promise.then(null, function () { delete loading[path]; });      // a failed file may be asked for again
      return promise;
    },

    // The days from..to (inclusive) that have papers: [{day, bars, papers}], oldest first,
    // changes applied, "day" added to each paper.
    days: function (from, to) {
      return fetchRange(from, to, false).then(function () {
        return Object.keys(log.days).filter(function (day) { return day >= from && day <= to; }).sort().map(function (day) {
          var entry = log.days[day];
          return {day: day, bars: entry.bars, papers: entry.ids.map(made).filter(Boolean)};
        });
      });
    },

    // The same papers as one flat list, with merged-away papers left out.
    papers: function (from, to) {
      return RD.data.days(from, to).then(function (days) {
        var out = [];
        days.forEach(function (day) {
          day.papers.forEach(function (paper) { if (!mergedAway(paper)) { out.push(paper); } });
        });
        return out;
      });
    },

    // Only the papers that have a card. A finished month comes from its small cards file.
    cards: function (from, to) {
      return fetchRange(from, to, true).then(function () {
        var out = [], had = {};
        function take(id) {
          var paper = made(id);
          if (paper && paper.card && !had[id] && paper.day >= from && paper.day <= to && !mergedAway(paper)) {
            had[id] = true;
            out.push(paper);
          }
        }
        Object.keys(log.days).sort().forEach(function (day) {
          if (day >= from && day <= to) { log.days[day].ids.forEach(take); }
        });
        Object.keys(log.cardFiles).sort().forEach(function (month) { log.cardFiles[month].forEach(take); });
        out.sort(function (a, b) { return a.day < b.day ? -1 : a.day > b.day ? 1 : 0; });
        return out;
      });
    },

    // A paper by its id (a DOI in lower case, or "pmid:N") or its PubMed ID, among what is loaded.
    find: function (key) {
      key = String(key === null || key === undefined ? '' : key).trim();
      if (!key) { return null; }
      var low = key.toLowerCase().replace(/^https?:\/\/(dx\.)?doi\.org\//, '');
      var id = log.base[key] ? key : log.base[low] ? low : (log.byPmid[low.replace(/^pmid:/, '')] || '');
      var line = id ? made(id) : null;
      for (var hops = 0; line && hops < 3 && mergedAway(line); hops++) {
        var other = made(line.merged_into);
        if (!other) { break; }
        line = other;
      }
      return line || null;
    },

    // {shelves, works, byPmid}
    classics: function () {
      return RD.data.load('data/classics.js').then(function (c) {
        c.shelves = c.shelves || {};
        c.works = c.works || [];
        if (!c.byPmid) {
          c.byPmid = {};
          c.works.forEach(function (work) { if (work && work.pmid) { c.byPmid[String(work.pmid)] = work; } });
        }
        return c;
      });
    },

    // The reading guides of one question or shelf: {pmid: guide}
    guides: function (home) {
      if (!/^[A-Za-z0-9_-]+$/.test(String(home))) { return Promise.reject(new Error('No such guide file.')); }
      return RD.data.load('data/guides/' + home + '.js');
    },

    questions: function () { return RD.data.load('data/questions.js'); },

    // What the job keeps alive. A missing file means "nothing yet", so this never fails.
    living: function () {
      return RD.data.load('data/living.js').then(null, function () { return {}; });
    }
  };

  function monthsBetween(from, to) {
    var out = [], p = dayParts(from), end = String(to).slice(0, 7);
    if (!p || !p.m || from > to) { return out; }
    var y = p.y, m = p.m;
    while (out.length < 240) {
      var month = y + '-' + two(m);
      if (month > end) { break; }
      out.push(month);
      m++;
      if (m > 12) { m = 1; y++; }
    }
    return out;
  }

  // Loads the files that hold the days from..to. The status file says where each day lives:
  // in its own day file, or (once its month is finished) in that month's joined file.
  // Day files after "to" are loaded as well, because a later day can amend an earlier paper.
  function fetchRange(from, to, cardsOnly) {
    var files = RD.data.status().files || {};
    function listed(list) { return Array.isArray(list) ? list : []; }
    var dayFiles = listed(files.days), monthFiles = listed(files.months), cardFiles = listed(files.cards);
    var want = [];
    from = String(from);
    to = String(to);
    if (!dayParts(from) || !dayParts(to) || from > to) { return Promise.resolve(); }
    var newest = String(RD.data.status().newest_day || '');
    var named = newest ? dayFiles.indexOf(newest) >= 0 || monthFiles.indexOf(newest.slice(0, 7)) >= 0 : dayFiles.length || monthFiles.length;
    if (!named && !RD.data.status().missing) {
      // A status that does not name the file of its own newest day is damaged. It does not mean that there are no papers.
      if (trouble.indexOf('data/status.js') < 0) { trouble.push('data/status.js'); }
      showTrouble();
    }
    dayFiles.forEach(function (day) {
      if (day >= from) { want.push('data/days/' + day + '.js'); }
    });
    monthsBetween(from, to).forEach(function (month) {
      if (cardsOnly && cardFiles.indexOf(month) >= 0) {
        want.push('data/cards/' + month + '.js');
      } else if (monthFiles.indexOf(month) >= 0) {
        want.push('data/months/' + month + '.js');
        // The month's file keeps each line as it was first written. A retraction or a merge found
        // after the month was joined is in its cards file, with the change already applied.
        if (cardFiles.indexOf(month) >= 0) { want.push('data/cards/' + month + '.js'); }
      }
    });
    return Promise.all(want.map(function (path) {
      return RD.data.load(path).then(null, function () {
        if (trouble.indexOf(path) < 0) { trouble.push(path); }
        showTrouble();
      });
    }));
  }

  // A plain line under the header when some papers could not be loaded.
  function showTrouble() {
    var node = document.getElementById('trouble');
    if (!node) { return; }
    if (!trouble.length) {
      node.hidden = true;
      node.textContent = '';
      return;
    }
    var days = trouble.slice().sort().map(function (path) {
      var m = /(\d{4}-\d{2}(?:-\d{2})?)\.js/.exec(path);
      return m ? RD.dates.show(m[1]) : '';
    }).filter(Boolean);
    var text = !days.length || days.length < trouble.length || days.length > 3 ? 'Some of the papers could not be loaded.'
      : 'The papers of ' + listWords(days) + ' could not be loaded.';
    node.textContent = text + ' Check the connection, then reload the page.';
    node.hidden = false;
  }

  function listWords(items) {
    if (items.length < 2) { return items.join(''); }
    return items.slice(0, -1).join(', ') + ' and ' + items[items.length - 1];
  }

  // After a new run of the job: forget the papers, so that the next screen loads them again.
  function forgetPapers() {
    emptyLog();
    Object.keys(loading).forEach(function (path) {
      if (/^data\/(days|months|cards)\//.test(path)) { delete loading[path]; }
    });
  }

  var statusOnItsWay = false;
  function loadStatus() {
    var path = 'data/status.js?t=' + Math.floor(RD.now() / 60000);    // the minute, so that a stale copy is not reused
    statusOnItsWay = true;
    return RD.data.load(path).then(function () {
      statusOnItsWay = false;
      held.statusAt = RD.now();
      log.made = {};                             // the notices may have changed
      delete loading[path];
      setGroups();
      return true;
    }, function () {
      statusOnItsWay = false;
      return false;
    });
  }

  // ---------------------------------------------------------------------------------------
  // 5. PubMed from the browser
  // ---------------------------------------------------------------------------------------
  // Plain requests with no key and no special headers, one at a time, at least half a second
  // apart. When PubMed is asked too often it answers in a way the browser shows as "no
  // connection", so every request is tried three times before the page gives up. The text of
  // a refused request is never read, shown or logged.

  var EUTILS = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/';
  var KNOWN_RETRACTION = '16541076';             // a paper known to be retracted: if a check does not find it, the check is broken
  var queue = Promise.resolve();
  var lastAsked = 0;

  function inTurn(work) {
    var run = queue.then(function () {
      return pause(Math.max(0, lastAsked + 500 - Date.now()));
    }).then(function () {
      lastAsked = Date.now();
      return work();
    });
    queue = run.then(null, function () {});
    return run;
  }

  function form(params) {
    return Object.keys(params).map(function (key) {
      return encodeURIComponent(key) + '=' + encodeURIComponent(params[key]);
    }).join('&');
  }

  function askJson(file, params, post) {
    var options = {method: post ? 'POST' : 'GET', credentials: 'omit', referrerPolicy: 'no-referrer'};
    var address = EUTILS + file;
    var stopper = window.AbortController ? new AbortController() : null;
    var timer = null;
    if (post) {
      options.body = new URLSearchParams(params);       // a plain form: the browser needs no permission round trip
    } else {
      address += '?' + form(params);
    }
    if (stopper) {
      options.signal = stopper.signal;
      timer = setTimeout(function () { stopper.abort(); }, 20000);
    }
    return fetch(address, options).then(function (reply) {
      if (!reply.ok) {
        var refused = new Error('PubMed answered ' + reply.status + '.');
        refused.final = reply.status >= 400 && reply.status < 500 && reply.status !== 429;
        throw refused;
      }
      return reply.text();
    }).then(function (text) {
      clearTimeout(timer);
      return JSON.parse(text.replace(/[\u0000-\u001f]+/g, ' '));       // PubMed's error text can hold a raw line break
    }, function (err) {
      clearTimeout(timer);
      throw err;
    });
  }

  // XML is read by the browser's own request object, which hands back a parsed document.
  // (The page's security rules forbid turning a string into a document any other way.)
  function askXml(file, params) {
    return new Promise(function (resolve, reject) {
      var xhr = new XMLHttpRequest();
      xhr.open('GET', EUTILS + file + '?' + form(params));
      xhr.responseType = 'document';
      xhr.overrideMimeType('text/xml');
      xhr.timeout = 20000;
      xhr.onload = function () {
        var doc = xhr.status === 200 ? xhr.response : null;
        if (doc && doc.documentElement && doc.documentElement.localName === 'PubmedArticleSet') {
          resolve(doc);
        } else {
          reject(new Error('PubMed did not send the papers.'));
        }
      };
      xhr.onerror = xhr.ontimeout = xhr.onabort = function () { reject(new Error('PubMed did not answer.')); };
      xhr.send();
    });
  }

  function ask(file, params, how) {
    var tries = 0;
    function once() {
      return inTurn(function () {
        return how === 'xml' ? askXml(file, params) : askJson(file, params, how === 'post');
      }).then(null, function (err) {
        tries++;
        if ((err && err.final) || tries > 2) { throw new Error('PubMed did not answer. It may be busy, or there is no connection.'); }
        return pause(2500).then(once);
      });
    }
    return once();
  }

  function cleanIds(pmids) {
    var out = [], had = {};
    (pmids || []).forEach(function (p) {
      p = String(p === null || p === undefined ? '' : p).trim();
      if (/^\d{1,9}$/.test(p) && !had[p]) { had[p] = true; out.push(p); }
    });
    return out;
  }

  function slices(list, size) {
    var out = [];
    for (var i = 0; i < list.length; i += size) { out.push(list.slice(i, i + size)); }
    return out;
  }

  function inOrder(items, work) {                // one after another, never side by side
    return items.reduce(function (chain, item) {
      return chain.then(function () { return work(item); });
    }, Promise.resolve());
  }

  // --- reading PubMed's XML ---

  function kids(node, name) {
    var out = [];
    if (!node) { return out; }
    for (var c = node.firstElementChild; c; c = c.nextElementSibling) {
      if (c.localName === name) { out.push(c); }
    }
    return out;
  }
  function kid(node, name) { return kids(node, name)[0] || null; }
  function textOf(node) { return node ? node.textContent.replace(/\s+/g, ' ').trim() : ''; }
  function escapeText(s) { return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

  // The text of an XML node as a string for RD.inline: its own characters escaped, and only
  // italic, bold, underline, subscript and superscript kept as tags. Formulas and anything
  // else are flattened to their text.
  var XML_KEEP = {i: 1, b: 1, u: 1, sub: 1, sup: 1};
  function lite(node) {
    var out = '';
    for (var c = node.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 3 || c.nodeType === 4) {
        out += escapeText(c.nodeValue);
      } else if (c.nodeType === 1) {
        var name = String(c.localName).toLowerCase();
        out += XML_KEEP[name] ? '<' + name + '>' + lite(c) + '</' + name + '>' : lite(c);
      }
    }
    return out;
  }

  function readArticles(doc) {
    var out = {};
    kids(doc.documentElement, 'PubmedArticle').forEach(function (entry) {
      var citation = kid(entry, 'MedlineCitation');
      var pmid = textOf(kid(citation, 'PMID'));
      if (!pmid) { return; }
      var article = kid(citation, 'Article');
      var abstract = kid(article, 'Abstract');
      var sections = [];
      kids(abstract, 'AbstractText').forEach(function (part) {
        var label = (part.getAttribute('Label') || '').trim();
        if (/^unlabell?ed$/i.test(label)) { label = ''; }
        var text = lite(part).replace(/\s+/g, ' ').trim();
        if (text) { sections.push({label: label, text: text}); }
      });
      var marks = [];
      kids(kid(citation, 'CommentsCorrectionsList'), 'CommentsCorrections').forEach(function (c) {
        marks.push(String(c.getAttribute('RefType') || ''));
      });
      kids(kid(article, 'PublicationTypeList'), 'PublicationType').forEach(function (t) {
        if (/^retracted publication$/i.test(textOf(t))) { marks.push('RetractedPublication'); }
      });
      out[pmid] = {sections: sections, copyright: textOf(kid(abstract, 'CopyrightInformation')), marks: marks};
    });
    return out;
  }

  // The gravest thing PubMed's record says about a paper: 'replaced', 'retracted', 'concern' or ''.
  function markKind(marks) {
    var all = (marks || []).join(' ');
    if (/RetractedandRepublishedIn|CorrectedandRepublishedIn/i.test(all)) { return 'replaced'; }
    if (/RetractionIn|RetractedPublication/i.test(all)) { return 'retracted'; }
    if (/ExpressionOfConcernIn/i.test(all)) { return 'concern'; }
    return '';
  }

  function fetchArticles(pmids) {
    var out = {};
    return inOrder(slices(pmids, 150), function (some) {
      return ask('efetch.fcgi', {db: 'pubmed', retmode: 'xml', id: some.join(',')}, 'xml').then(function (doc) {
        var got = readArticles(doc);
        Object.keys(got).forEach(function (pmid) { out[pmid] = got[pmid]; });
      });
    }).then(function () { return out; });
  }

  // --- abstracts kept on the device for 30 days (never in the repository) ---
  // They live in the browser's own small database, apart from what the page remembers about
  // the reader, so that they can never crowd it out and never travel with a backup.

  var KEEP_ABSTRACT_DAYS = 30;
  var inMemory = {};                             // pmid -> {sections, copyright}
  var shelf = null;                              // promise of the database, or of null when the browser has none

  function openShelf() {
    if (shelf) { return shelf; }
    shelf = new Promise(function (resolve) {
      var settled = false;
      function done(db) { if (!settled) { settled = true; resolve(db); } }
      setTimeout(function () { done(null); }, 3000);          // a database that never answers must not stop the page
      try {
        var request = window.indexedDB.open('reading-desk-abstracts', 1);
        request.onupgradeneeded = function () { request.result.createObjectStore('abstracts', {keyPath: 'pmid'}); };
        request.onsuccess = function () { done(request.result); };
        request.onerror = request.onblocked = function () { done(null); };
      } catch (e) {
        done(null);
      }
    });
    return shelf;
  }

  function shelfRead(pmids) {
    return openShelf().then(function (db) {
      if (!db || !pmids.length) { return; }
      return new Promise(function (resolve) {
        var oldest = RD.now() - KEEP_ABSTRACT_DAYS * 86400000;
        try {
          var tx = db.transaction('abstracts', 'readonly');
          var store = tx.objectStore('abstracts');
          pmids.forEach(function (pmid) {
            var request = store.get(pmid);
            request.onsuccess = function () {
              var row = request.result;
              // "No abstract" is believed for two days only: one may have been added since.
              if (row && row.when >= oldest && Array.isArray(row.sections) && (row.sections.length || row.when >= RD.now() - 2 * 86400000)) {
                inMemory[pmid] = {sections: row.sections, copyright: row.copyright || '', mark: row.mark || ''};
              }
            };
          });
          tx.oncomplete = tx.onerror = tx.onabort = function () { resolve(); };
        } catch (e) {
          resolve();
        }
      });
    });
  }

  function shelfWrite(found) {
    openShelf().then(function (db) {
      if (!db) { return; }
      try {
        var store = db.transaction('abstracts', 'readwrite').objectStore('abstracts');
        var oldest = RD.now() - KEEP_ABSTRACT_DAYS * 86400000;
        Object.keys(found).forEach(function (pmid) {
          store.put({pmid: pmid, when: RD.now(), sections: found[pmid].sections, copyright: found[pmid].copyright, mark: found[pmid].mark || ''});
        });
        store.openCursor().onsuccess = function (event) {          // while here, drop what is over 30 days old
          var cursor = event.target.result;
          if (!cursor) { return; }
          if (!(cursor.value.when >= oldest)) { cursor.delete(); }
          cursor.continue();
        };
      } catch (e) { /* the abstracts stay in memory for this visit */ }
    });
  }

  // --- reading PubMed's summaries (JSON) ---

  var SHORT_MONTHS = {jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12};

  // "2026 Dec 23" -> "2026-12-23"; "2026 Dec" -> "2026-12"; "2026 Nov-Dec" -> "2026-11"; "2026 Winter" -> "2026"
  function summaryDate(text) {
    var m = /^(\d{4})(?:\s+([A-Za-z]{3})[A-Za-z]*(?:\s+(\d{1,2}))?)?/.exec(String(text || '').trim());
    if (!m) { return ''; }
    var month = m[2] ? SHORT_MONTHS[m[2].toLowerCase()] : 0;
    if (!month) { return m[1]; }
    return m[1] + '-' + two(month) + (m[3] ? '-' + two(+m[3]) : '');
  }

  // "van der Vlis TAMB" -> "van der Vlis"; a group's name is kept whole.
  function surname(author) {
    if (!author || !author.name) { return ''; }
    if (/collective/i.test(author.authtype || '')) { return String(author.name); }
    return String(author.name).replace(/\s+(Jr|Sr|2nd|3rd|II|III|IV)\.?$/, '').replace(/\s+[A-Z]{1,5}$/, '');
  }

  function summaryLine(entry) {
    if (!entry || entry.error || !entry.uid) { return null; }
    var doi = '', pmc = '';
    (entry.articleids || []).forEach(function (item) {
      if (item.idtype === 'doi' && item.value) { doi = String(item.value).toLowerCase(); }
      if (item.idtype === 'pmc' && /^PMC\d+$/.test(item.value || '')) { pmc = item.value; }
    });
    var authors = entry.authors || [];
    var line = {
      id: doi || 'pmid:' + entry.uid,
      pmid: String(entry.uid),
      t: String(entry.title || ''),
      fa: surname(authors[0]),
      la: authors.length > 1 ? surname(authors[authors.length - 1]) : '',
      j: String(entry.source || ''),
      d: summaryDate(entry.epubdate) || summaryDate(entry.pubdate),
      src: 'pubmed'
    };
    if (pmc) { line.free = pmc; }
    if ((entry.pubtype || []).indexOf('Retracted Publication') >= 0) { line.flag = NOTICE_FLAG.retracted; }
    return line;
  }

  function summaries(pmids) {
    var out = [];
    return inOrder(slices(pmids, 100), function (some) {
      return ask('esummary.fcgi', {db: 'pubmed', retmode: 'json', version: '2.0', id: some.join(',')}, 'get').then(function (reply) {
        // PubMed can send an error as a normal reply. That is not the same as "no such paper".
        var result = reply && reply.result;
        if (!result || typeof result !== 'object' || !Array.isArray(result.uids)) { throw new Error('PubMed did not send the titles.'); }
        some.forEach(function (pmid) {
          var line = summaryLine(result[pmid]);
          if (line) { out.push(line); }
        });
      });
    }).then(function () { return out; });
  }

  function searchIds(term, extra) {
    var params = {db: 'pubmed', retmode: 'json', retmax: '500', term: term};
    Object.keys(extra || {}).forEach(function (key) { params[key] = extra[key]; });
    return ask('esearch.fcgi', params, 'post').then(function (reply) {
      var result = reply && reply.esearchresult;
      if (!result || !Array.isArray(result.idlist) || result.ERROR) { throw new Error('PubMed did not understand the search.'); }
      return cleanIds(result.idlist);
    });
  }

  // --- Crossref: papers PubMed does not hold ---
  // Crossref holds the abstract of some papers, as the publisher or preprint server gave it.
  // It comes as a string with JATS tags (<jats:p>, <jats:italic>, <jats:sec><jats:title>...).
  // Here it becomes the same shape as a PubMed abstract: [{label, text}], where text may hold
  // <i> <b> <u> <sub> <sup> and nothing else, for RD.inline. Tags are dropped by name from a
  // fixed list, never by "everything between < and >", so "p<0.05 and n>3" stays whole. A tag
  // that is not on the list is left as it is and RD.inline shows it as plain characters.
  var JATS_KEEP = {italic: 'i', bold: 'b', underline: 'u', sub: 'sub', sup: 'sup', i: 'i', b: 'b', u: 'u'};
  var JATS_TAG = new RegExp('<(/?)(?:jats:)?(italic|bold|underline|sub|sup|i|b|u|p|sec|title|sc|monospace|list|list-item|label|' +
    'ext-link|xref|inline-formula|disp-formula|tex-math|named-content|styled-content|break|fn|uri|email)(?:\\s[^<>]*)?(/?)>', 'gi');

  function crossrefSections(text) {
    var sections = [], label = '', inTitle = false, title = '', body = '';
    function close() {
      var words = body.replace(/\s+/g, ' ').trim();
      if (words) { sections.push({label: /^abstract$/i.test(label) ? '' : label, text: words}); }
      body = '';
    }
    var s = String(text || ''), last = 0, m;
    JATS_TAG.lastIndex = 0;
    while ((m = JATS_TAG.exec(s))) {
      var piece = s.slice(last, m.index);
      if (inTitle) { title += piece; } else { body += piece; }
      last = JATS_TAG.lastIndex;
      var name = m[2].toLowerCase();
      if (name === 'title') {
        if (!m[1]) { close(); inTitle = true; title = ''; }
        else { inTitle = false; label = plain(title).replace(/[.:]\s*$/, ''); }
      } else if (JATS_KEEP[name] && !m[3]) {
        var tag = '<' + m[1] + JATS_KEEP[name] + '>';
        if (inTitle) { title += tag; } else { body += tag; }
      } else if (!inTitle) {
        body += ' ';
      }
    }
    body += s.slice(last);
    close();
    return sections;
  }

  var crossrefAsked = {};                        // doi -> promise, so that one paper is asked about once a visit
  var crossrefTurn = Promise.resolve();          // one request to Crossref at a time

  function crossrefWork(doi) {
    var run = crossrefTurn.then(function () {
      return fetch('https://api.crossref.org/works/' + encodeURIComponent(doi), {credentials: 'omit', referrerPolicy: 'no-referrer'});
    }).then(function (reply) {
      if (reply.status === 404) { return null; }                      // Crossref does not know this DOI
      if (!reply.ok) { throw new Error('Crossref answered ' + reply.status + '.'); }
      return reply.json();
    }).then(function (reply) {
      var work = (reply && reply.message) || null;
      var sections = work && typeof work.abstract === 'string' ? crossrefSections(work.abstract) : [];
      var found = {};
      // An answer of "none" is kept too (for two days), so that the same paper is not asked about on every visit.
      found['doi:' + doi] = inMemory['doi:' + doi] = {sections: sections, copyright: ''};
      shelfWrite(found);
      return work;
    });
    crossrefTurn = run.then(null, function () {});
    return run;
  }

  // {sections: [{label, text}], copyright: ''} if Crossref holds an abstract for this DOI, null
  // if it holds none. Kept on the device for 30 days beside the PubMed abstracts. Rejected when
  // Crossref cannot be reached, so that the caller can carry on without it.
  function crossrefAbstract(doi) {
    doi = doiOf({id: doi});
    if (!doi) { return Promise.resolve(null); }
    var key = 'doi:' + doi;
    function answer() { return inMemory[key] && inMemory[key].sections.length ? inMemory[key] : null; }
    if (inMemory[key]) { return Promise.resolve(answer()); }
    if (!crossrefAsked[doi]) {
      crossrefAsked[doi] = shelfRead([key]).then(function () {
        if (inMemory[key]) { return null; }
        return crossrefWork(doi);
      }).then(function () { return answer(); }, function (err) { delete crossrefAsked[doi]; throw err; });
    }
    return crossrefAsked[doi];
  }

  // When PubMed does not have a DOI, Crossref often does (PubMed lacks about a quarter of this field).
  function crossrefLine(doi) {
    return crossrefWork(doi).then(function (work) {
      if (!work || !work.title || !work.title.length) { return null; }
      var names = (work.author || []).map(function (a) { return a.family || a.name || ''; }).filter(Boolean);
      var when = (work.published && work.published['date-parts'] && work.published['date-parts'][0]) || [];
      var preprint = work.type === 'posted-content';
      var journal = (work['container-title'] || [])[0] || (work['short-container-title'] || [])[0] ||
        (preprint ? ((work.institution || [])[0] || {}).name || work.publisher || '' : '');
      var line = {
        id: doi, pmid: '', t: String(work.title[0]).replace(/\s+/g, ' ').trim(),
        fa: names[0] || '', la: names.length > 1 ? names[names.length - 1] : '',
        j: String(journal),
        d: when[0] ? String(when[0]) + (when[1] ? '-' + two(+when[1]) + (when[2] ? '-' + two(+when[2]) : '') : '') : '',
        src: 'crossref', np: true
      };
      if (preprint) { line.pre = true; }
      return line;
    }).then(null, function () { return null; });
  }

  RD.pubmed = {
    // {pmid: {sections: [{label, text}], copyright}} for the papers PubMed has. One request for
    // those not yet on the device. A paper PubMed does not return is simply absent.
    abstracts: function (pmids) {
      var ids = cleanIds(pmids);
      function answer() {
        var out = {};
        ids.forEach(function (pmid) { if (inMemory[pmid]) { out[pmid] = inMemory[pmid]; } });
        return out;
      }
      var missing = ids.filter(function (pmid) { return !inMemory[pmid]; });
      if (!missing.length) { return Promise.resolve(answer()); }
      return shelfRead(missing).then(function () {
        missing = ids.filter(function (pmid) { return !inMemory[pmid]; });
        if (!missing.length) { return answer(); }
        return fetchArticles(missing).then(function (found) {
          var fresh = {};
          Object.keys(found).forEach(function (pmid) {
            if (missing.indexOf(pmid) < 0) { return; }             // not one of the papers asked for
            fresh[pmid] = inMemory[pmid] = {sections: found[pmid].sections, copyright: found[pmid].copyright,
              mark: markKind(found[pmid].marks)};
          });
          shelfWrite(fresh);
          return answer();
        });
      });
    },

    // The search behind "Check PubMed now": papers PubMed listed in the last so-many days,
    // newest first: [{pmid, t, j, d, fa, la, id}]. "skip" (optional) says which PubMed IDs are
    // already known, so that they are not asked for again.
    search: function (query, days, skip) {
      query = String(query || '').trim();
      if (!query) { return Promise.reject(new Error('There is no search to run.')); }
      var reach = Math.max(1, Math.min(60, Math.round(days) || 7));
      return searchIds('(' + query + ')', {datetype: 'crdt', reldate: String(reach)}).then(function (ids) {
        if (!ids.length) {
          // The search finds papers every week. None at all is a fault, not news.
          var empty = new Error('PubMed sent back an empty list.');
          empty.empty = true;
          throw empty;
        }
        if (typeof skip === 'function') { ids = ids.filter(function (pmid) { return !skip(pmid); }); }
        return summaries(ids.slice(0, 100));
      }).then(function (lines) {
        return lines.sort(function (a, b) {
          return a.d > b.d ? -1 : a.d < b.d ? 1 : Number(b.pmid) - Number(a.pmid);
        });
      });
    },

    // Which of these papers have been retracted, replaced, corrected or given an expression of
    // concern: [{pmid, kind}], kind "retracted" | "replaced" | "concern" | "corrected".
    // Every request also asks for one paper known to be retracted; a reply without it means the
    // check itself is broken, and the promise is rejected rather than answered "nothing found".
    notices: function (pmids) {
      var ids = cleanIds(pmids), found = {};
      if (!ids.length) { return Promise.resolve([]); }
      function uids(list) { return list.map(function (pmid) { return pmid + '[uid]'; }).join(' OR '); }
      return inOrder(slices(ids, 300), function (some) {
        var asked = some.indexOf(KNOWN_RETRACTION) < 0 ? some.concat([KNOWN_RETRACTION]) : some;
        var serious = '(' + uids(asked) + ') AND (hasretractionin OR "retracted publication"[pt] OR hasexpressionofconcernin' +
          ' OR hasretractedandrepublishedin OR hascorrectedrepublishedin)';
        return searchIds(serious).then(function (hits) {
          if (hits.indexOf(KNOWN_RETRACTION) < 0) { throw new Error('The retraction check is not working: PubMed did not return a paper known to be retracted.'); }
          var flagged = hits.filter(function (pmid) { return some.indexOf(pmid) >= 0; });
          if (!flagged.length) { return; }
          return fetchArticles(flagged).then(function (articles) {
            flagged.forEach(function (pmid) {
              var kind = markKind(articles[pmid] ? articles[pmid].marks : []);
              if (kind) { found[pmid] = kind; }
              else { throw new Error('The retraction check could not read what PubMed says about one paper.'); }
            });
          });
        }).then(function () {
          return searchIds('(' + uids(some) + ') AND haserratumin');
        }).then(function (hits) {
          hits.forEach(function (pmid) {
            if (some.indexOf(pmid) >= 0 && !found[pmid]) { found[pmid] = 'corrected'; }
          });
        });
      }).then(function () {
        return Object.keys(found).map(function (pmid) { return {pmid: pmid, kind: found[pmid]}; });
      });
    },

    // One paper the job never saw, by PubMed ID or DOI, as a paper line; null if nobody has it.
    summary: function (key) {
      key = String(key === null || key === undefined ? '' : key).trim().replace(/^pmid:\s*/i, '');
      if (/^\d{1,9}$/.test(key)) {
        return summaries([key]).then(function (lines) { return lines[0] || null; });
      }
      var doi = key.toLowerCase().replace(/^https?:\/\/(dx\.)?doi\.org\//, '').replace(/^doi:\s*/, '');
      if (!/^10\.\d{4,9}\/\S+$/.test(doi)) { return Promise.resolve(null); }
      return searchIds('"' + doi.replace(/"/g, '') + '"[doi]').then(function (ids) {
        if (!ids.length) { return crossrefLine(doi); }
        return summaries(ids.slice(0, 1)).then(function (lines) { return lines[0] || null; });
      });
    }
  };

  // ---------------------------------------------------------------------------------------
  // 6. Links
  // ---------------------------------------------------------------------------------------
  // Only the DOI and the PubMed ID are ever stored. Every address is put together at the moment
  // it is asked for, so that a change of library prefix needs one edit and nothing stored goes stale.

  function doiOf(paper) {
    var id = String((paper && (paper.doi || paper.id)) || '').toLowerCase();
    return /^10\.\d{4,9}\/\S+$/.test(id) ? id : '';
  }

  // The reader's library link, if one is set: a pattern such as
  //   https://proxy.example.edu/login?qurl={encoded}     or     https://libkey.io/libraries/123/{doi}
  // {doi} is the DOI; {doi_url} is https://doi.org/DOI; {encoded} (or {doi_url_encoded}) is that
  // address made safe to sit inside another; {pmid} is the PubMed ID. A pattern with no braces is
  // taken as a prefix for the encoded address.
  function libraryPattern() {
    var value;
    try { value = RD.store && RD.store.get ? RD.store.get('setting:library') : ''; } catch (e) { value = ''; }
    if (value && typeof value === 'object') { value = value.template || value.pattern || value.value || value.url || ''; }
    return typeof value === 'string' ? value.trim() : '';
  }

  RD.links = {
    // Where "Full text" goes: a free copy if PubMed lists one, else the DOI (through the library
    // link if one is set), else the PubMed page. Built when asked, never stored.
    fullText: function (paper) {
      paper = paper || {};
      if (/^PMC\d+$/.test(paper.free || '')) { return 'https://pmc.ncbi.nlm.nih.gov/articles/' + paper.free + '/'; }
      var doi = doiOf(paper);
      if (!doi) { return RD.links.pubmed(paper); }
      var own = RD.links.preprint(paper);
      if (own && /rxiv\.org\//.test(own.url)) {
        // doi.org did not know recent preprints from bioRxiv and medRxiv, so go to the server itself.
        return own.url;
      }
      var plainLink = 'https://doi.org/' + encodeURIComponent(doi);
      var pattern = libraryPattern();
      if (!pattern) { return plainLink; }
      var target = 'https://doi.org/' + doi;
      var built = /\{(doi|doi_url|encoded|doi_url_encoded|pmid)\}/.test(pattern)
        ? pattern.replace(/\{doi_url_encoded\}|\{encoded\}/g, encodeURIComponent(target))
            .replace(/\{doi_url\}/g, target).replace(/\{doi\}/g, doi).replace(/\{pmid\}/g, encodeURIComponent(paper.pmid || ''))
        : pattern + encodeURIComponent(target);
      return /^https?:\/\//i.test(built) && safeUrl(built) ? built : plainLink;
    },
    // A preprint's page on its own server: {name, url}, or null when the server is not one of
    // the four the page knows by the shape of their DOIs. (The DOI link works for the others.)
    preprint: function (paper) {
      paper = paper || {};
      var doi = doiOf(paper);
      var where = String(paper.j || '').toLowerCase().replace(/[^a-z]/g, '');
      var m;
      if (!doi || !(paper.pre || paper.src === 'biorxiv' || paper.src === 'medrxiv')) { return null; }
      if (paper.src === 'biorxiv' || paper.src === 'medrxiv' || ((where === 'biorxiv' || where === 'medrxiv') && /^10\.(1101|64898)\//.test(doi))) {
        var server = paper.src === 'biorxiv' || paper.src === 'medrxiv' ? paper.src : where;
        return {name: server === 'biorxiv' ? 'bioRxiv' : 'medRxiv', url: 'https://www.' + server + '.org/content/' + encodeURI(doi)};
      }
      if ((m = /^10\.21203\/rs\.3\.(rs-\d+)\/(v\d+)$/.exec(doi))) {
        return {name: 'Research Square', url: 'https://www.researchsquare.com/article/' + m[1] + '/' + m[2]};
      }
      if ((m = /^10\.20944\/preprints(\d{6}\.\d+)\.(v\d+)$/.exec(doi))) {
        return {name: 'Preprints.org', url: 'https://www.preprints.org/manuscript/' + m[1] + '/' + m[2]};
      }
      return null;
    },
    // The paper's page on PubMed, or '' when PubMed does not have it.
    pubmed: function (paper) {
      var pmid = String((paper && paper.pmid) || '');
      return /^\d{1,9}$/.test(pmid) ? 'https://pubmed.ncbi.nlm.nih.gov/' + pmid + '/' : '';
    },
    // NCBI's own export of one paper for EndNote (a file download), or '' without a PubMed ID.
    ris: function (paper) {
      var pmid = String((paper && paper.pmid) || '');
      return /^\d{1,9}$/.test(pmid) ? 'https://pmc.ncbi.nlm.nih.gov/api/ctxp/v1/pubmed/?format=ris&id=' + pmid + '&download=true' : '';
    }
  };

  // ---------------------------------------------------------------------------------------
  // 7. Routes and the page frame
  // ---------------------------------------------------------------------------------------

  // The eight groups, in the order the page shows them. The labels are replaced by the ones in
  // the status file once it has loaded.
  RD.groups = [
    {id: 'focus', label: 'Your focus'},
    {id: 'ephys', label: 'Electrophysiology'},
    {id: 'neuromod', label: 'Neuromodulation'},
    {id: 'neurosurgery', label: 'Clinical neurosurgery'},
    {id: 'molecular', label: 'Molecular psychiatry'},
    {id: 'task', label: 'Task-based studies'},
    {id: 'comp', label: 'Computational psychiatry'},
    {id: 'leading', label: 'From the leading journals'}
  ];

  function setGroups() {
    var status = RD.data.status();
    var named = {};
    (Array.isArray(status.groups) ? status.groups : []).forEach(function (g) {
      if (g && g.id && g.label) { named[g.id] = String(g.label); }
    });
    RD.groups.forEach(function (group) {
      var source = (status.sources || {})['search:' + group.id];
      if (named[group.id]) { group.label = named[group.id]; }
      else if (source && source.label) { group.label = String(source.label); }
    });
  }

  // A polite message for people who use a screen reader: "Kept.", "Copied."
  RD.say = function (text) {
    var node = document.getElementById('say');
    if (!node) { return; }
    node.textContent = '';
    setTimeout(function () { node.textContent = String(text || ''); }, 50);
  };

  var routes = {};
  var siteName = '';
  var drawnDay = '';
  var started = false;
  var NAV = {today: 'today', week: 'week', classics: 'classics', q: 'classics', shelf: 'classics', guide: 'classics',
    kept: 'kept', search: 'search', how: 'how'};

  // A screen registers itself: RD.route('week', {title: 'This week', render: function (main, args) {...}})
  RD.route = function (name, screen) {
    if (name && screen && typeof screen.render === 'function') { routes[String(name)] = screen; }
  };

  // RD.go('#week/2026-12-21'). Going to where the page already is draws the screen again.
  RD.go = function (hash) {
    hash = String(hash || '');
    if (hash.charAt(0) !== '#') { hash = '#' + hash; }
    if (location.hash === hash) { RD.refresh(); } else { location.hash = hash; }
  };

  RD.refresh = function () { draw(false); };

  function whereNow() {
    var parts = String(location.hash || '').replace(/^#\/?/, '').split('/').map(function (part) {
      try { return decodeURIComponent(part); } catch (e) { return part; }
    }).filter(function (part) { return part !== ''; });
    return {name: parts[0] || 'today', args: parts.slice(1)};
  }

  function failed(main, err) {
    if (window.console && console.error) { console.error(err); }
    if (!main.isConnected) { return; }
    main.appendChild(RD.el('p', {class: 'trouble', role: 'alert',
      text: 'Part of this screen could not be drawn. Reload the page. If it stays like this, How it works says what to check.'}));
  }

  function draw(moved) {
    var at = whereNow();
    var screen = routes[at.name];
    var old = document.getElementById('main');
    if (!old) { return; }
    // A fresh <main> for every draw: a screen that is still waiting for data when the reader
    // moves on then writes into an element that is no longer on the page, and harms nothing.
    var main = RD.el('main', {id: 'main', class: 'wrap', tabindex: '-1', data: {screen: at.name}});
    old.parentNode.replaceChild(main, old);
    trouble = [];
    showTrouble();
    drawnDay = RD.dates.today();
    drawDate();
    markNav(at.name);
    var title = screen ? (typeof screen.title === 'function' ? screen.title(at.args) : screen.title) : '';
    document.title = title ? title + ' \u00b7 ' + siteName : siteName;
    if (!screen) {
      main.appendChild(RD.el('p', {class: 'trouble',
        text: NAV[at.name] ? 'This screen did not load. Reload the page; if it stays like this, a file of the page is missing.'
          : 'There is no such screen.'}));
      main.appendChild(RD.el('p', {}, RD.el('a', {href: '#today'}, 'Go to Today')));
    } else {
      try {
        var result = screen.render(main, at.args);
        if (result && typeof result.then === 'function') { result.then(null, function (err) { failed(main, err); }); }
      } catch (err) {
        failed(main, err);
      }
    }
    if (moved) {
      window.scrollTo(0, 0);
      try { main.focus({preventScroll: true}); } catch (e) { main.focus(); }
    }
  }

  function markNav(name) {
    var links = document.querySelectorAll('[data-nav]');
    for (var i = 0; i < links.length; i++) {
      if (links[i].getAttribute('data-nav') === NAV[name]) { links[i].setAttribute('aria-current', 'page'); }
      else { links[i].removeAttribute('aria-current'); }
    }
  }

  // --- the status line ---

  function sentence(text) {
    text = String(text || '').replace(/\s+/g, ' ').trim();
    return text && !/[.!?]$/.test(text) ? text + '.' : text;
  }

  // How old the papers are. A failed run still writes the status file, so after a failure the
  // papers are as old as the last success of the source that has waited longest.
  function freshness() {
    var status = RD.data.status(), good = '';
    if (status.ok !== false) {
      good = status.run || '';
    } else {
      Object.keys(status.sources || {}).forEach(function (name) {
        var source = status.sources[name];
        if (source && source.essential && source.last_ok && (!good || source.last_ok < good)) { good = source.last_ok; }
      });
    }
    var ms = Date.parse(good);
    // Dated more than an hour ahead of this device's clock: one of the two is wrong, so the age is not known.
    var ahead = !isNaN(ms) && ms - RD.now() > 3600000;
    return {good: isNaN(ms) ? '' : good, ahead: ahead, hours: isNaN(ms) || ahead ? Infinity : Math.max(0, (RD.now() - ms) / 3600000)};
  }

  // Searches (and the journal watch) that have failed for two days or that the job has marked
  // incomplete: [{label, since}]
  function incomplete() {
    var status = RD.data.status(), out = [];
    Object.keys(status.sources || {}).forEach(function (name) {
      var source = status.sources[name];
      if (!source || (source.kind !== 'search' && source.kind !== 'watch')) { return; }
      var since;
      if (source.incomplete_since) {
        since = String(source.incomplete_since).slice(0, 10);
      } else if (source.ok === false) {
        var ms = Date.parse(source.last_ok || '');
        if (!isNaN(ms) && RD.now() - ms <= 48 * 3600000) { return; }
        since = String(source.last_ok || '').slice(0, 10);
      } else {
        return;
      }
      out.push({label: String(source.label || name), since: since});
    });
    return out;
  }

  function statusWords() {
    var status = RD.data.status();
    if (status.missing) { return 'The list of papers could not be loaded. Check the connection, then reload the page.'; }
    var fresh = freshness(), text;
    if (!fresh.good) {
      text = 'This page has not had a good update yet.';
    } else if (fresh.ahead) {
      text = 'The age of these papers cannot be told: the last update is dated ' + RD.dates.show(fresh.good.slice(0, 10)) +
        ', ahead of this device\u2019s clock. Check the date and time on this device.';
    } else if (fresh.hours > 72) {
      text = 'Last updated ' + RD.dates.ago(fresh.good) + '. Newer papers are missing.';
    } else {
      text = 'Updated ' + RD.dates.ago(fresh.good) + '.';
      if (status.ok !== false && typeof status.checked === 'number') {
        text += ' ' + status.checked + (status.checked === 1 ? ' new paper checked.' : ' new papers checked.');
      }
    }
    if (status.ok === false) {
      text += ' The latest run failed' + (status.cause ? ': ' + sentence(status.cause) : '.');
    }
    // Papers arrive every day. A run that says it worked and brought none for days is not to be believed.
    var newest = String(status.newest_day || '');
    if (!fresh.ahead && fresh.good && dayParts(newest) && RD.dates.diff(fresh.good, newest) > 4) {
      text += ' But no paper has arrived since ' + RD.dates.show(newest) + ', so newer ones may be missing.';
    }
    var fields = incomplete();
    if (fields.length) {
      var since = fields.map(function (f) { return f.since; }).filter(Boolean).sort()[0];
      // One, two or three fields are named. More than that would bury the line, and How it works lists them all.
      text += ' ' + (fields.length > 3 ? 'Several fields' : listWords(fields.map(function (f) { return f.label; }))) +
        ' may be incomplete' + (since ? ' since ' + RD.dates.show(since) : '') + '.';
    }
    return text;
  }

  // The words are rewritten every minute. The link is made once and kept, so that a reader
  // who has reached it with the keyboard does not lose their place.
  var statusText = null, statusLink = null;
  function drawStatus() {
    var node = document.getElementById('status');
    if (!node) { return; }
    if (!statusText || statusText.parentNode !== node) {
      node.textContent = '';
      statusText = RD.el('span');
      statusLink = RD.el('a', {href: '#today/check', on: {click: function (event) {
        event.preventDefault();
        RD.go('#today/check');
      }}}, 'Check PubMed now');
      node.appendChild(statusText);
      node.appendChild(document.createTextNode(' '));
      node.appendChild(statusLink);
    }
    var words = statusWords();
    if (statusText.textContent !== words) { statusText.textContent = words; }
    statusLink.hidden = !!RD.data.status().missing;
  }

  function drawDate() {
    var node = document.getElementById('date');
    if (node) { node.textContent = RD.dates.long(RD.dates.today()); }
  }

  // When the page comes back into view (an installed iPhone page resumes without reloading):
  // work out the age again, and ask for the status file again if our copy is over ten minutes old.
  function resume() {
    if (!started) { return; }
    drawDate();
    drawStatus();
    if (statusOnItsWay) { return; }               // already being fetched
    var day = RD.dates.today();
    var due = RD.now() - held.statusAt > 10 * 60000;
    if (!due && day === drawnDay) { return; }
    var before = RD.data.status().run;
    loadStatus().then(function () {
      drawStatus();
      if (RD.data.status().run !== before) {
        forgetPapers();
        draw(false);
      } else if (day !== drawnDay) {
        draw(false);
      }
    });
  }

  // Things that core.js, card.js and today.js share. Not for the other screens.
  RD._core = {
    freshness: freshness,
    gravity: gravity,
    markFlag: function (kind) { return NOTICE_FLAG[kind] || ''; },
    trouble: function () { return trouble.slice(); },
    plain: plain,
    crossrefAbstract: crossrefAbstract,
    listWords: listWords,
    sentence: sentence,
    // The store is written by another file. Every use goes through here, so that if that file
    // is missing or fails, one feature is lost and not the page.
    store: {
      ready: function () {
        try {
          if (RD.store && typeof RD.store.ready === 'function') {
            return Promise.resolve(RD.store.ready()).then(null, function () {});
          }
        } catch (e) { /* carry on without it */ }
        return Promise.resolve();
      },
      has: function (name) { return !!(RD.store && typeof RD.store[name] === 'function'); },
      call: function (name, args, otherwise) {
        try {
          if (RD.store && typeof RD.store[name] === 'function') {
            var value = RD.store[name].apply(RD.store, args || []);
            return value === undefined || value === null ? otherwise : value;
          }
        } catch (e) {
          if (window.console && console.error) { console.error(e); }
        }
        return otherwise;
      }
    }
  };

  RD.start = function () {
    if (started) { return; }
    started = true;
    siteName = document.title || 'Reading Desk';
    drawDate();
    loadStatus().then(function () {
      drawStatus();
      draw(false);
    });
    window.addEventListener('hashchange', function () { draw(true); });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') { resume(); }
    });
    window.addEventListener('pageshow', resume);
    // Once a minute while the page is in view: the age in the status line, a new day at
    // midnight, and another try if the status file has not loaded.
    setInterval(function () {
      if (document.visibilityState !== 'visible') { return; }
      if (RD.dates.today() !== drawnDay || RD.data.status().missing) { resume(); } else { drawStatus(); }
    }, 60000);
    var skip = document.getElementById('skip');
    if (skip) {
      skip.addEventListener('click', function (event) {
        event.preventDefault();
        var main = document.getElementById('main');
        if (main) { main.focus(); }
      });
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', RD.start);
  } else {
    setTimeout(RD.start, 0);
  }
})();
