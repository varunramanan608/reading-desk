/* Reading Desk: the private backup of what the page remembers (js/store.js).

   WHAT IT DOES
   If the reader has pasted a key, the page copies what it remembers into a private GitHub
   repository, through GitHub's "contents" address, and reads what other devices put there:

       devices/<device>/<year>.json      one file for each device and year

   Each device writes only its own files. The page reads everyone's and joins them
   (the newest entry for a name wins; the sets of seen papers are added together).

   THE RULES, which protect years of notes
   1. Before any write, the repository must answer "private": true.
   2. A read that fails, or comes back empty, is never taken for an empty history. A file
      larger than 1 MB comes back as a normal reply with nothing in it: such a file is left alone.
   3. Nothing that could not be read is ever written over. A write holds everything that
      was just read from the same file.
   4. After one refusal of the key (status 401) the page stops calling GitHub with it and
      says so. It keeps saving on the device and counts the changes that are waiting.
   5. The key lives in this device's localStorage only ("rd.key"). It is never put in the
      backup, an export, a link or a log, and it is refused when the page is opened from disk,
      because other files on the computer could read it there.
   6. No "X-GitHub-Api-Version" header: without it GitHub moves the page to the next
      supported version by itself. No "Cache-Control" header either: the browser would block
      the call. Reads use cache: 'no-store', because GitHub lets replies be reused for a minute.

   Tests: tests/browser/backup_test.py runs all of this against a stand-in for GitHub. */
'use strict';
(function (root) {
  var RD = root.RD = root.RD || {};
  var store = RD.store;

  var GITHUB = 'https://api.github.com';
  var FOLDER = 'devices';
  var FILE_NAME = /^(\d{4})\.json$/;
  var DEVICE_NAME = /^[a-z0-9]{4,20}$/;
  var REPO_NAME = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
  var WAIT_AFTER_CHANGE = 4000;       /* milliseconds of quiet before a change is sent */
  var BETWEEN_WRITES = 1100;          /* GitHub asks for at least a second between writes */
  var PAUSE_WHEN_REFUSED = 15 * 60000;

  var local = null;
  try { local = root.localStorage || null; } catch (e) { local = null; }
  function getItem(k) { try { return local ? local.getItem(k) : null; } catch (e) { return null; } }
  function setItem(k, v) { try { if (local) local.setItem(k, v); } catch (e) { /* full: the store says so */ } }
  function removeItem(k) { try { if (local) local.removeItem(k); } catch (e) { /* nothing to do */ } }

  var fromDisk = !!(root.location && root.location.protocol === 'file:');
  function onTestHost() {
    var h = root.location ? root.location.hostname : '';
    return h === 'localhost' || h === '127.0.0.1';
  }

  /* GitHub, or the stand-in when a test on this computer names one. */
  function api() {
    var test = getItem('rd.test.api');
    return test && onTestHost() ? test.replace(/\/+$/, '') : GITHUB;
  }

  /* What this page knows about the backup. "files" holds, for each year, the version (sha)
     of this device's own file as the page last read or wrote it. */
  /* "holds" says how much of each year this device held when "files" was noted (store._holds).
     If the device holds less now (its storage was damaged, or was full), the file is read again
     before anything is written over it. */
  var mem = {last: '', stop: '', problem: '', device: '', files: {}, holds: {}};
  function noted(year, sha) { mem.files[year] = sha; mem.holds[year] = store._holds(year); }
  function stillHeld(year) {
    var then = mem.holds[year], now = store._holds(year);
    return Array.isArray(then) && now[0] >= then[0] && now[1] >= then[1];
  }
  var watchers = [];
  var running = null;
  var again = false;
  var pauseUntil = 0;
  var lastWrite = 0;
  var timer = 0;

  function loadState() {
    try {
      var o = JSON.parse(getItem('rd.sync') || 'null');
      if (!o || typeof o !== 'object') return;
      mem = {last: String(o.last || ''), stop: String(o.stop || ''), problem: String(o.problem || ''),
        device: String(o.device || ''), files: o.files && typeof o.files === 'object' ? o.files : {},
        holds: o.holds && typeof o.holds === 'object' ? o.holds : {}};
    } catch (e) { /* start afresh */ }
  }
  function saveState() { setItem('rd.sync', JSON.stringify(mem)); }
  function tell() {
    watchers.forEach(function (fn) { try { fn(); } catch (e) { /* a listener's fault */ } });
  }

  function theKey() { return fromDisk ? '' : (getItem('rd.key') || ''); }

  /* The private repository, "owner/name". The public one's name with "-notes" added,
     unless the reader typed another under Backup. */
  function repo() {
    var typed = getItem('rd.repo');
    if (typed && REPO_NAME.test(typed)) return typed;
    var pub = '';
    try { pub = (RD.data && RD.data.status && RD.data.status().repo) || ''; } catch (e) { pub = ''; }
    if (!pub && root.location) {
      var host = /^([A-Za-z0-9-]+)\.github\.io$/.exec(root.location.hostname);
      var folder = root.location.pathname.split('/')[1];
      if (host && folder) pub = host[1] + '/' + folder;
    }
    return REPO_NAME.test(pub) ? pub + '-notes' : '';
  }

  /* ---------- plain words for everything that can go wrong ---------- */

  function sentence(code) {
    var parts = String(code).split(':'), kind = parts[0], detail = parts.slice(1).join(':');
    var name = repo() || 'the notes repository';
    switch (kind) {
      case 'key': return 'GitHub no longer accepts this device\u2019s key. It may have expired or been deleted. ' +
        'Everything is still saved on this device. To carry on backing up, make a new key.';
      case 'public': return 'The repository ' + name + ' can be read by anyone, so nothing was written to it. ' +
        'Make it private on GitHub, then press \u201cTry again\u201d.';
      case 'hidden': return 'This device\u2019s key cannot see ' + name + '. Make a new key and choose that repository on GitHub\u2019s form.';
      case 'readonly': return 'This device\u2019s key may read the backup but not write to it. ' +
        'Make a new key and leave Contents set to \u201cRead and write\u201d.';
      case 'norepo': return 'The page does not know which repository holds your notes. Type its name under Backup.';
      case 'offline': return 'GitHub could not be reached just now. The page will try again by itself.';
      case 'down': return 'GitHub had a fault of its own just now. The page will try again by itself.';
      case 'slow': return 'GitHub asked this page to slow down. It will try again in a quarter of an hour.';
      case 'refused': return 'GitHub refused the request. The page will try again in a quarter of an hour.';
      case 'conflict': return 'The backup kept changing while this device was writing to it. The page will try again.';
      case 'unread': return 'One backup file could not be read (' + detail + '). It was left exactly as it is, and nothing was written over it.';
      default: return 'GitHub answered in a way this page does not understand' + (detail ? ' (status ' + detail + ')' : '') +
        '. Nothing was overwritten.';
    }
  }

  function problem(kind, detail) {
    var e = new Error(kind);
    e.kind = kind;
    e.detail = detail === undefined ? '' : String(detail);
    return e;
  }

  /* ---------- talking to GitHub ---------- */

  /* btoa() fails on accents and Greek letters, so text goes through UTF-8 bytes both ways. */
  function toBase64(s) {
    var bytes = new TextEncoder().encode(s), out = '';
    for (var i = 0; i < bytes.length; i += 0x8000) out += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(out);
  }
  function fromBase64(packed) {
    var bin = atob(packed), bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }

  /* One request. Gives {status, json}. Throws a problem for: no connection, a refused key,
     "slow down", and a fault at GitHub. The key goes in one header and nowhere else. */
  async function ask(key, method, path, body) {
    var options = {method: method, cache: 'no-store',
      headers: {Authorization: 'Bearer ' + key, Accept: 'application/vnd.github+json'}};
    if (body) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    var deadline = 0, reply = null, bodyText = '';
    if (typeof AbortController === 'function') {
      var stopper = new AbortController();
      options.signal = stopper.signal;
      deadline = setTimeout(function () { stopper.abort(); }, 30000);
    }
    try {
      reply = await fetch(api() + path, options);
      bodyText = await reply.text();
    } catch (e) {
      throw problem('offline');
    } finally {
      clearTimeout(deadline);
    }
    if (reply.status === 401) throw problem('key');
    if (reply.status === 429 || (reply.status === 403 && reply.headers.get('x-ratelimit-remaining') === '0')) throw problem('slow');
    if (reply.status >= 500) throw problem('down');
    var json = null;
    try { json = JSON.parse(bodyText); } catch (e) { json = null; }
    return {status: reply.status, json: json};
  }

  /* Reads one backup file. Gives {sha, text, json}; 'gone' if it is not there;
     null if it is there but cannot be used (sent back empty because it is too large, or not
     the page's own). null never means "empty". */
  async function readFile(key, base, dev, year) {
    var r = await ask(key, 'GET', base + '/contents/' + FOLDER + '/' + dev + '/' + year + '.json');
    if (r.status === 404) return 'gone';
    if (r.status !== 200 || !r.json) throw problem(r.status === 403 ? 'refused' : 'odd', r.status);
    var j = r.json;
    if (j.encoding !== 'base64' || typeof j.content !== 'string') return null;
    var packed = j.content.replace(/\s+/g, '');
    if (packed === '') return j.size === 0 ? {sha: j.sha, text: '', json: {entries: []}} : null;
    var fileText = '', json = null;
    try {
      fileText = fromBase64(packed);
      json = JSON.parse(fileText);
    } catch (e) {
      return null;
    }
    if (!json || typeof json !== 'object' || !Array.isArray(json.entries)) return null;
    return {sha: String(j.sha || ''), text: fileText, json: json};
  }

  /* One whole round: check the repository, read what changed, write what is waiting.
     Gives {unread: [paths], again: bool}. Throws a problem when it has to stop. */
  async function round(key) {
    var where = repo();
    if (!where) throw problem('norepo');
    var base = '/repos/' + where;
    var me = store.deviceId();
    if (mem.device !== me) { mem.device = me; mem.files = {}; mem.holds = {}; }
    var unread = [], blocked = [], rotate = false;
    var inBackup = {};     /* years of this device that the backup holds */
    var fileText = {};     /* year -> the text of this device's file as just read */
    var r, i, k;

    /* 1. The repository must be there, and private. */
    r = await ask(key, 'GET', base);
    if (r.status === 404) throw problem('hidden');
    if (r.status === 403) throw problem('refused');
    if (r.status !== 200 || !r.json) throw problem('odd', r.status);
    if (r.json.private !== true) throw problem('public');

    /* 2. Which devices have files? "Not found" here means "no backup yet". That is safe to
          believe, because the same key has just read the repository itself. */
    var devices = [];
    r = await ask(key, 'GET', base + '/contents/' + FOLDER);
    if (r.status === 200 && Array.isArray(r.json)) {
      devices = r.json.filter(function (d) { return d && d.type === 'dir' && DEVICE_NAME.test(d.name); })
        .map(function (d) { return d.name; });
    } else if (r.status !== 404) {
      throw problem(r.status === 403 ? 'refused' : 'odd', r.status);
    }

    /* 3. Read every file that changed since this page last read it. */
    for (i = 0; i < devices.length; i++) {
      var dev = devices[i];
      r = await ask(key, 'GET', base + '/contents/' + FOLDER + '/' + dev);
      if (r.status === 404) continue;
      if (r.status !== 200 || !Array.isArray(r.json)) throw problem(r.status === 403 ? 'refused' : 'odd', r.status);
      for (k = 0; k < r.json.length; k++) {
        var listed = r.json[k];
        var m = listed && listed.type === 'file' ? FILE_NAME.exec(listed.name) : null;
        if (!m) continue;
        var year = m[1];
        if (dev === me) inBackup[year] = true;
        var known = dev === me ? (stillHeld(year) ? mem.files[year] : '') : store._sha(dev, year);
        if (known && known === listed.sha) continue;
        var file = await readFile(key, base, dev, year);
        if (file === 'gone') continue;
        if (!file) {
          unread.push(FOLDER + '/' + dev + '/' + listed.name);
          if (dev === me) blocked.push(year);
          continue;
        }
        if (dev === me) {
          store._absorb(year, file.json);
          noted(year, file.sha);
          fileText[year] = file.text;
        } else {
          store._take(dev, year, file.sha, file.json);
        }
      }
    }

    /* What this device believes is backed up but the backup does not hold must be written again. */
    store._years().forEach(function (year) {
      if (!inBackup[year]) { delete mem.files[year]; store._missing(year); }
    });

    /* This device's own file can no longer be read. Leave it exactly as it is, and carry on
       under a new device name, so that nothing is written over it. What this device holds of
       that year is written again under the new name: a file that cannot be read cannot be trusted
       to hold it. */
    if (blocked.length) {
      blocked.forEach(function (year) { store._missing(year); });
      store._rotate();
      me = store.deviceId();
      mem.device = me;
      mem.files = {};
      fileText = {};
    }

    /* 4. Write this device's own files that are behind. */
    var years = store._dirty();
    for (i = 0; i < years.length; i++) {
      var y = years[i], tries = 0;
      for (;;) {
        var plan = store._body(y);
        if (fileText[y] !== undefined && fileText[y] === plan.text) { store._pushed(y, plan); break; }   /* already there, word for word */
        if (!plan.all && plan.added === 0) { store._unsent(y); rotate = true; break; }                    /* the file is full */
        var put = {message: 'Reading Desk: backup from one device', content: toBase64(plan.text)};
        if (mem.files[y]) put.sha = mem.files[y];
        var w = null;
        try {
          var since = Date.now() - lastWrite;
          if (since >= 0 && since < BETWEEN_WRITES) await new Promise(function (go) { setTimeout(go, BETWEEN_WRITES - since); });
          lastWrite = Date.now();
          w = await ask(key, 'PUT', base + '/contents/' + FOLDER + '/' + me + '/' + y + '.json', put);
        } catch (e) {
          store._unsent(y);
          throw e;
        }
        if (w.status === 200 || w.status === 201) {
          store._pushed(y, plan);
          noted(y, w.json && w.json.content && w.json.content.sha ? String(w.json.content.sha) : '');
          if (!plan.all || plan.text.length > store._limits.safe) rotate = true;
          break;
        }
        store._unsent(y);
        if (w.status === 403 || w.status === 404) throw problem('readonly');
        if (w.status !== 409 && w.status !== 422) throw problem('odd', w.status);
        /* The file is not as this page last saw it. Read it again, take in what it holds, try once more. */
        tries += 1;
        if (tries > 3) throw problem('conflict');
        var now = await readFile(key, base, me, y);
        if (now === 'gone') { delete mem.files[y]; delete fileText[y]; continue; }
        if (!now) throw problem('unread', FOLDER + '/' + me + '/' + y + '.json');
        store._absorb(y, now.json);
        noted(y, now.sha);
        fileText[y] = now.text;
      }
    }

    /* A file has grown large: later changes go into new files under a new device name. */
    if (rotate) {
      store._rotate();
      mem.device = store.deviceId();
      mem.files = {};
    }
    return {unread: unread, again: rotate && store._dirty().length > 0};
  }

  function settle(e) {
    var kind = e && e.kind ? e.kind : 'odd';
    if (kind === 'key' || kind === 'public' || kind === 'hidden' || kind === 'readonly' || kind === 'norepo') {
      mem.stop = kind;
      return;
    }
    mem.problem = kind + (e && e.detail ? ':' + e.detail : '');
    if (kind === 'slow' || kind === 'refused') pauseUntil = Date.now() + PAUSE_WHEN_REFUSED;
  }

  /* Runs a round unless one is running. "asked" is true when the reader pressed a button:
     that tries again after everything except a refused key. */
  function start(asked) {
    var key = theKey();
    if (!key) return Promise.resolve(RD.sync.state());
    if (mem.stop === 'key') return Promise.resolve(RD.sync.state());   /* one refusal is enough: never call again with this key */
    if (!asked && (mem.stop || Date.now() < pauseUntil)) return Promise.resolve(RD.sync.state());
    if (running) { again = true; return running; }
    running = (async function () {
      var result = null, failure = null, rounds = 0;
      try {
        do { result = await round(key); rounds += 1; } while (result.again && rounds < 3);
      } catch (e) {
        failure = e;
      }
      running = null;
      if (theKey() !== key) {          /* the key was changed or forgotten meanwhile: this outcome is about the old one */
        again = false;
        return start(true);
      }
      if (failure) {
        settle(failure);
      } else {
        mem.last = new Date().toISOString();
        mem.stop = '';
        mem.problem = result.unread.length ? 'unread:' + result.unread[0] : '';
        pauseUntil = 0;
      }
      saveState();
      tell();
      if (again) { again = false; return start(false); }
      return RD.sync.state();
    })();
    return running;
  }

  /* ---------- the names in the build specification ---------- */

  RD.sync = {};

  /* mode "backed": a working key is on this device. "device": everything is on this device only.
     last: when the backup was last read and written in full. waiting: the reader's changes not in it yet.
     problem: a plain sentence, or ''. */
  RD.sync.state = function () {
    var key = theKey(), words = '';
    if (key && mem.stop) words = sentence(mem.stop);
    else if (key && mem.problem) words = sentence(mem.problem);
    var trouble = store._trouble();
    if (trouble) words = words ? words + ' ' + trouble : trouble;
    return {mode: key && !mem.stop ? 'backed' : 'device', last: key ? mem.last : '',
      waiting: key ? store._waiting() : 0, problem: words};
  };

  /* Takes a pasted key. Checks it against the private repository before storing it.
     Resolves with state() once the first round is over; rejects with a plain sentence. */
  RD.sync.connect = async function (pasted) {
    var key = String(pasted === undefined || pasted === null ? '' : pasted).trim();
    if (fromDisk) {
      throw new Error('A key cannot be used while the page is opened from disk, because other files on this computer ' +
        'could read it. Open the page at its web address. Export and Import work here without a key.');
    }
    if (!local || store._temporary) throw new Error('This browser is not letting the page store anything, so it cannot hold a key. Is this a private window?');
    if (!key) throw new Error('Paste the key first.');
    if (/\s/.test(key) || key.length < 20) throw new Error('That does not look like a GitHub key. Copy the whole key and paste it again.');
    if (/^ghp_/.test(key)) {
      throw new Error('This is a \u201cclassic\u201d key, which can change every repository in the account. ' +
        'Make a fine-grained one with the link above: it can reach the notes repository and nothing else.');
    }
    var where = repo();
    if (!where) throw new Error(sentence('norepo'));
    var r = null;
    try {
      r = await ask(key, 'GET', '/repos/' + where);
    } catch (e) {
      if (e && e.kind === 'key') throw new Error('GitHub did not accept this key. Check that you copied all of it and that it has not expired.');
      throw new Error(sentence(e && e.kind ? e.kind : 'odd'));
    }
    if (r.status === 404) throw new Error('This key cannot see ' + where + '. On GitHub\u2019s form choose \u201cOnly select repositories\u201d and pick it.');
    if (r.status !== 200 || !r.json) throw new Error(sentence('odd:' + r.status));
    if (r.json.private !== true) {
      throw new Error('The repository ' + where + ' can be read by anyone, so the key was not stored and nothing was written. ' +
        'Your notes belong in a private repository.');
    }
    setItem('rd.key', key);
    mem = {last: '', stop: '', problem: '', device: store.deviceId(), files: {}, holds: {}};
    pauseUntil = 0;
    saveState();
    tell();
    return start(true);
  };

  /* Reads and writes the backup now. Resolves with state(). */
  RD.sync.now = function () { return start(true); };

  /* Takes the key off this device. What the page remembers stays. */
  RD.sync.forget = function () {
    removeItem('rd.key');
    mem = {last: '', stop: '', problem: '', device: '', files: {}, holds: {}};
    saveState();
    tell();
  };

  /* GitHub's form for a new key, already filled in: its name, "Contents: read and write",
     no expiry. Each device gets its own name, because GitHub wants them to differ.
     The reader still has to choose "Only select repositories" and pick the repository. */
  RD.sync.formLink = function () {
    return 'https://github.com/settings/personal-access-tokens/new' +
      '?name=' + encodeURIComponent('reading-desk-' + store.deviceId().slice(0, 4)) +
      '&description=' + encodeURIComponent('Backup of Reading Desk notes, for one device') +
      '&contents=write&expires_in=none';
  };

  /* ---------- for js/kept.js only ---------- */

  RD.sync._watch = function (fn) { watchers.push(fn); };
  RD.sync._repo = repo;
  RD.sync._hasKey = function () { return theKey() !== ''; };
  RD.sync._fromDisk = fromDisk;
  RD.sync._busy = function () { return !!running; };
  RD.sync._setRepo = function (name) {
    name = String(name || '').trim();
    if (name === '') { removeItem('rd.repo'); return true; }
    if (!REPO_NAME.test(name)) return false;
    setItem('rd.repo', name);
    return true;
  };

  /* ---------- when the page backs up by itself ---------- */

  loadState();

  if (onTestHost()) {
    /* tests only: a small size limit, to see a device start new files */
    var limit = Number(getItem('rd.test.limit'));
    if (limit > 0) { store._limits.safe = limit; store._limits.hard = limit * 2; }
  }

  function soon(ms) {
    clearTimeout(timer);
    timer = setTimeout(function () { start(false); }, ms);
  }

  if (typeof fetch === 'function' && typeof root.addEventListener === 'function' && root.document) {
    /* a few seconds after the reader changes something */
    store._watch(function (info) {
      if (info.remote || !theKey()) return;
      tell();
      if (store._dirty().length) soon(WAIT_AFTER_CHANGE);
    });
    /* when the connection comes back */
    root.addEventListener('online', function () { soon(1000); });
    /* when the page is put away (send what is waiting) and when it comes back (fetch what is new) */
    root.document.addEventListener('visibilitychange', function () {
      if (root.document.visibilityState === 'hidden') {
        if (theKey() && store._dirty().length) start(false);
      } else if (!mem.last || Date.now() - Date.parse(mem.last) > 120000) {
        soon(500);
      }
    });
    /* another tab of this browser added or removed the key */
    root.addEventListener('storage', function (ev) {
      if (ev.key === 'rd.key' || ev.key === 'rd.sync') { loadState(); tell(); }
    });
    /* while something is waiting or went wrong, try again every five minutes */
    setInterval(function () {
      if (theKey() && (store._dirty().length || mem.problem)) start(false);
    }, 5 * 60000);
    /* on opening the page: fetch what other devices wrote and send what is waiting. A stop that
       the reader may have put right on GitHub since (a public repository, say) is tried once more;
       a refused key never is. */
    if (theKey()) {
      clearTimeout(timer);
      timer = setTimeout(function () { start(mem.stop !== 'key'); }, 1500);
    }
  }
})(typeof window !== 'undefined' ? window : this);
