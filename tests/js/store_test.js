/* Tests for js/store.js (and the export texts of js/kept.js): the log, how two devices join,
   import and export. No browser is needed.

   Run from anywhere, with either engine:
       node tests/js/store_test.js
       osascript -l JavaScript tests/js/store_test.js        (a Mac without node)

   Prints one line for each check, then "store_test: all N checks passed" or the number that failed.
   Every paper in this file is invented: the numbers and DOIs belong to no real paper. */
'use strict';

var RD = {};
var TOP = this;      /* the global object, when osascript runs this file */
var LINES = [];
var FAILED = 0;
var COUNT = 0;

/* ---------- loading the code under test, in node or in osascript ---------- */

var ENGINE = (typeof process === 'object' && process && process.versions && process.versions.node) ? 'node' : 'osascript';
var HERE = '';

function readFile(path) {
  if (ENGINE === 'node') return require('fs').readFileSync(path, 'utf8');
  return ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(path, $.NSUTF8StringEncoding, null));
}

function fileExists(path) {
  if (ENGINE === 'node') return require('fs').existsSync(path);
  return $.NSFileManager.defaultManager.fileExistsAtPath(path);
}

function load(path) {
  var source = readFile(path);
  if (typeof source !== 'string') throw new Error('cannot read ' + path);
  if (ENGINE === 'node') {
    global.RD = RD;
    require('vm').runInThisContext(source, {filename: path});
  } else {
    /* osascript has no other way to run a second file. The text comes from this repository only. */
    var run = TOP['ev' + 'al'];
    run(source);
  }
}

if (ENGINE === 'node') {
  HERE = __dirname;
} else {
  ObjC.import('Foundation');
  ObjC.import('stdlib');
  var ARGS = ObjC.deepUnwrap($.NSProcessInfo.processInfo.arguments);
  var SELF = ARGS.filter(function (a) { return /store_test\.js$/.test(a); })[0] || 'tests/js/store_test.js';
  if (SELF.charAt(0) !== '/') SELF = ObjC.unwrap($.NSFileManager.defaultManager.currentDirectoryPath) + '/' + SELF;
  HERE = SELF.replace(/\/[^\/]*$/, '');
}
var SITE = HERE + '/../..';

function finish() {
  LINES.push(FAILED ? 'store_test: ' + FAILED + ' of ' + COUNT + ' checks FAILED' : 'store_test: all ' + COUNT + ' checks passed');
  var out = LINES.join('\n') + '\n';
  if (ENGINE === 'node') {
    process.stdout.write(out);
    process.exitCode = FAILED ? 1 : 0;
  } else {
    $.NSFileHandle.fileHandleWithStandardOutput.writeData($(out).dataUsingEncoding($.NSUTF8StringEncoding));
    if (FAILED) $.exit(1);
  }
}

function check(what, ok, detail) {
  COUNT += 1;
  if (ok) { LINES.push('ok    ' + what); return; }
  FAILED += 1;
  LINES.push('FAIL  ' + what + (detail === undefined ? '' : '  (' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) + ')'));
}

function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

/* ---------- a clock the test moves by hand, and devices made of plain objects ---------- */

var NOW = Date.UTC(2026, 11, 30, 8, 0, 0);
function clock() { return NOW; }
function minutes(n) { NOW += n * 60000; }

function device(storage) {
  var s = storage || RD.store._memory();
  var store = RD.store._make(s, clock);
  store.storage = s;
  return store;
}

/* Invented papers, in the shape of the job's paper lines. */
function paper(n, more) {
  var p = {id: '10.5555/invented.' + n, pmid: String(99000000 + n), t: 'Invented title number ' + n,
    fa: 'Firstauthor' + n, la: 'Lastauthor' + n, j: 'J Invent Stud', d: '2026-12-' + ('0' + (10 + n % 18)).slice(-2), cl: [],
    facts: ['not kept with the paper'], why: 'not kept either'};
  Object.keys(more || {}).forEach(function (k) { p[k] = more[k]; });
  return p;
}

/* What js/sync.js does between two devices, without GitHub: a "repository" is a plain object
   {"device/year": {sha, text}}. */
function backUp(store, repo) {
  var dev = store.deviceId();
  store._years().forEach(function (year) {
    var path = dev + '/' + year;
    if (repo[path]) store._absorb(year, JSON.parse(repo[path].text)); else store._missing(year);
  });
  store._dirty().forEach(function (year) {
    var plan = store._body(year);
    repo[dev + '/' + year] = {sha: 'sha' + (++backUp.n), text: plan.text};
    store._pushed(year, plan);
  });
}
backUp.n = 0;

function bringIn(store, repo) {
  Object.keys(repo).forEach(function (path) {
    var dev = path.split('/')[0], year = path.split('/')[1];
    if (dev === store.deviceId()) return;
    if (store._sha(dev, year) === repo[path].sha) return;
    store._take(dev, year, repo[path].sha, JSON.parse(repo[path].text));
  });
}

function sync(store, repo) { bringIn(store, repo); backUp(store, repo); }

function keptIds(store) { return store.kept().map(function (k) { return k.paper.id; }).sort(); }

/* ---------- the checks ---------- */

function tests() {
  var a, b, c, repo, h, out, r, e;

  /* 1. the log */
  a = device();
  check('a name that was never set is undefined', a.get('answer:Q2') === undefined);
  a.set('answer:Q2', {text: 'first thoughts', when: '2026-12-30'});
  minutes(5);
  a.set('answer:Q2', {text: 'second thoughts', when: '2026-12-30'});
  check('the newest entry for a name wins', a.get('answer:Q2').text === 'second thoughts');
  h = a.history('answer:Q2');
  check('history gives the older entry', h.length === 1 && h[0].value.text === 'first thoughts' && h[0].removed === false, h);
  minutes(5);
  a.set('answer:Q2', undefined);
  check('a removed name reads as undefined', a.get('answer:Q2') === undefined);
  h = a.history('answer:Q2');
  check('nothing is erased: both older entries are still there', h.length === 2 && h[0].value.text === 'second thoughts', h);
  minutes(1);
  a.set('answer:Q2', h[0].value);
  check('an old entry can be brought back', a.get('answer:Q2').text === 'second thoughts');
  check('bringing back is itself an entry', a.history('answer:Q2').length === 3);
  var n0 = a.history('answer:Q2').length;
  a.set('answer:Q2', a.get('answer:Q2'));
  check('setting the same value again writes nothing', a.history('answer:Q2').length === n0);

  /* 2. kept papers */
  a = device();
  var told = [];
  a.onChange(function (info) { told.push(info); });
  r = a.keep(paper(1, {qs: ['Q4', 'Q2']}));
  check('keep returns the entry', r && r.paper.id === '10.5555/invented.1' && r.read === false && r.line === '', r);
  check('the first question comes from the job\'s filing rule', r.q === 'Q4');
  check('only the small details are kept with a paper', same(Object.keys(r.paper).sort(), ['cl', 'd', 'fa', 'id', 'j', 'la', 'pmid', 't']), Object.keys(r.paper));
  check('isKept by id and by PubMed number', a.isKept('10.5555/invented.1') && a.isKept('99000001') && !a.isKept('10.5555/other'));
  check('listeners hear of the change once', told.length === 1 && told[0].names[0] === 'kept:10.5555/invented.1' && told[0].remote === false, told);
  minutes(2);
  a.keep(paper(2), {q: 'Q2'});
  minutes(2);
  a.keep(paper(3));
  check('kept() lists the newest first', same(a.kept().map(function (k) { return k.paper.pmid; }), ['99000003', '99000002', '99000001']));
  minutes(2);
  e = a.get('kept:10.5555/invented.2');
  e.read = true;
  e.line = 'the sham arm';
  a.set('kept:10.5555/invented.2', e);
  check('marks and the reader\'s line are stored', a.get('kept:10.5555/invented.2').read === true && a.get('kept:10.5555/invented.2').line === 'the sham arm');
  check('the time it was kept does not move when it is edited', a.get('kept:10.5555/invented.2').when === e.when);
  minutes(2);
  a.unkeep('99000002');
  check('unkeep works with a PubMed number', !a.isKept('10.5555/invented.2') && a.kept().length === 2);
  h = a.history('kept:10.5555/invented.2');
  check('a removed paper can be brought back with its line', h.length >= 1 && h[0].value.line === 'the sham arm' && h[0].value.paper.t === 'Invented title number 2', h);
  check('removed names can be listed', a._names('kept:').filter(function (x) { return x.removed; }).length === 1);
  a.set('kept:10.5555/invented.2', h[0].value);
  check('and is kept again', a.isKept('10.5555/invented.2') && a.kept().length === 3);
  minutes(2);
  a.unkeep('10.5555/invented.2');
  minutes(2);
  r = a.keep(paper(2), {q: ''});
  check('keeping a removed paper again brings back its line, mark and question', r.line === 'the sham arm' && r.read === true && r.q === 'Q2', r);
  check('a paper with no number cannot be kept', a.keep({t: 'No number'}) === undefined);
  r = a.keep({pmid: '99000042', t: 'Only a PubMed number', fa: 'Solo', j: 'J Invent Stud', d: '2025'});
  check('a paper without a DOI is kept under pmid:N', r.paper.id === 'pmid:99000042' && a.isKept('99000042') && a.isKept('pmid:99000042'));

  /* 3. typing saves often: one entry for a burst, but a removal is never folded in */
  a = device();
  a.set('answer:Q1', {text: 'a'});
  NOW += 5000; a.set('answer:Q1', {text: 'ab'});
  NOW += 5000; a.set('answer:Q1', {text: 'abc'});
  check('a burst of edits is one entry', a.history('answer:Q1').length === 0 && a.get('answer:Q1').text === 'abc', a.history('answer:Q1'));
  NOW += 31000; a.set('answer:Q1', {text: 'abcd'});
  check('an edit after a pause is a new entry', a.history('answer:Q1').length === 1);
  NOW += 1000; a.set('answer:Q1', undefined);
  NOW += 1000; a.set('answer:Q1', {text: 'again'});
  check('a removal and what follows it are entries of their own', a.history('answer:Q1').length === 3, a.history('answer:Q1'));

  /* 4. housekeeping names keep no history on a device */
  a = device();
  a.set('visit', {first: '2026-12-01', last: '2026-12-29'});
  minutes(60 * 24);
  a.set('visit', {first: '2026-12-01', last: '2026-12-30'});
  minutes(60 * 24);
  a.set('fixed', {day: '2026-12-31', ids: ['x'], mode: 'day', since: null});
  a.set('visit', {first: '2026-12-01', last: '2026-12-31'});
  check('visit keeps only its newest entry', a.history('visit').length === 0 && a.get('visit').last === '2026-12-31');
  check('hasVisit', a.hasVisit() === true && device().hasVisit() === false);
  NOW = Date.UTC(2026, 11, 30, 8, 0, 0);

  /* 5. what was seen */
  a = device();
  a.sawCard('10.5555/invented.1', '2026-12-29');
  a.sawCard('10.5555/invented.1', '2026-12-30');
  a.sawTitle('10.5555/invented.7', '2026-12-30');
  a.sawCard('', '2026-12-30');
  a.sawCard('10.5555/bad-day', 'yesterday');
  a._flush();      /* where the engine has timers, seen marks are saved a moment later */
  check('a card is seen from its first day', same(a.seenCards(), {'10.5555/invented.1': '2026-12-29'}), a.seenCards());
  check('titles are a separate set', same(a.seenTitles(), {'10.5555/invented.7': '2026-12-30'}));
  check('the device copy holds seen ids under their day', same(JSON.parse(a.storage.getItem('rd.cards.2026')).days, {'2026-12-29': ['10.5555/invented.1']}));

  /* 6. two devices, both offline, then joined */
  NOW = Date.UTC(2026, 11, 30, 8, 0, 0);
  repo = {};
  a = device(); b = device();
  check('each device has its own name', a.deviceId() !== b.deviceId() && /^[a-z0-9]{8}$/.test(a.deviceId()));
  a.keep(paper(1)); minutes(1); a.keep(paper(2)); a.sawCard('10.5555/invented.1', '2026-12-30');
  minutes(1);
  b.keep(paper(3)); minutes(1); b.keep(paper(4)); b.sawCard('10.5555/invented.9', '2026-12-30');
  check('a device with no key counts what waits only once asked', a._waiting() === 2 && b._waiting() === 2, [a._waiting(), b._waiting()]);
  sync(a, repo); sync(b, repo); sync(a, repo);
  check('after joining, both devices hold all four papers', same(keptIds(a), keptIds(b)) && keptIds(a).length === 4, [keptIds(a), keptIds(b)]);
  check('a card seen on one device is seen on the other', b.seenCards()['10.5555/invented.1'] === '2026-12-30' && a.seenCards()['10.5555/invented.9'] === '2026-12-30');
  check('nothing waits after a backup', a._waiting() === 0 && b._waiting() === 0 && a._dirty().length === 0 && b._dirty().length === 0, [a._dirty(), b._dirty()]);
  check('each device wrote only its own file', same(Object.keys(repo).sort(), [a.deviceId() + '/2026', b.deviceId() + '/2026'].sort()), Object.keys(repo));
  check('a backup file is plain ASCII and says what it is', /^[\x00-\x7f]*$/.test(repo[a.deviceId() + '/2026'].text) && JSON.parse(repo[a.deviceId() + '/2026'].text).app === 'reading-desk');
  var written = backUp.n;
  sync(a, repo); sync(b, repo);
  check('joining again writes nothing', backUp.n === written, backUp.n - written);

  /* the same paper edited on both: the newest edit wins everywhere, the other is history */
  minutes(10);
  e = a.get('kept:10.5555/invented.3'); e.line = 'line written on device A'; a.set('kept:10.5555/invented.3', e);
  minutes(10);
  e = b.get('kept:10.5555/invented.3'); e.line = 'line written on device B, later'; e.read = true; b.set('kept:10.5555/invented.3', e);
  sync(a, repo); sync(b, repo); sync(a, repo);
  check('the newest edit wins on both devices', a.get('kept:10.5555/invented.3').line === 'line written on device B, later' && b.get('kept:10.5555/invented.3').line === 'line written on device B, later');
  h = b.history('kept:10.5555/invented.3');
  check('the losing edit is still in the history, on the other device too', h.some(function (x) { return x.value && x.value.line === 'line written on device A'; }), h);

  /* removed on one device, edited later on the other: the later edit wins, so it is back */
  minutes(10); a.unkeep('10.5555/invented.4');
  minutes(10); e = b.get('kept:10.5555/invented.4'); e.q = 'Q7'; b.set('kept:10.5555/invented.4', e);
  sync(a, repo); sync(b, repo); sync(a, repo);
  check('a later edit beats an earlier removal', a.isKept('10.5555/invented.4') && a.get('kept:10.5555/invented.4').q === 'Q7');
  minutes(10); b.unkeep('10.5555/invented.4');
  sync(b, repo); sync(a, repo);
  check('a later removal beats an earlier edit', !a.isKept('10.5555/invented.4') && !b.isKept('10.5555/invented.4'));
  check('the paper\'s details travel with the removal\'s history', a.history('kept:10.5555/invented.4')[0].value.paper.t === 'Invented title number 4');

  /* listeners are told what arrived from the other device */
  told = [];
  a.onChange(function (info) { told.push(info); });
  minutes(10); b.keep(paper(5));
  sync(b, repo); sync(a, repo);
  check('listeners are told what came from another device', told.length === 1 && told[0].remote === true && told[0].names.indexOf('kept:10.5555/invented.5') >= 0, told);

  /* a clock that is wrong on one device must not lock the other out */
  var real = NOW;
  NOW = Date.UTC(2031, 0, 1);
  e = b.get('kept:10.5555/invented.1'); e.line = 'written with the clock five years ahead'; b.set('kept:10.5555/invented.1', e);
  sync(b, repo);
  NOW = real; minutes(10);
  sync(a, repo);
  e = a.get('kept:10.5555/invented.1'); e.line = 'written today'; a.set('kept:10.5555/invented.1', e);
  sync(a, repo); sync(b, repo);
  check('the reader\'s latest action wins even after a wrong clock', b.get('kept:10.5555/invented.1').line === 'written today', b.get('kept:10.5555/invented.1'));

  /* 7. a wiped device comes back from the backup alone */
  c = device();
  sync(c, repo);
  check('a new device gets everything from the backup', same(keptIds(c), keptIds(a)) && same(c.seenCards(), a.seenCards()), [keptIds(c), keptIds(a)]);
  check('and the history with it', c.history('kept:10.5555/invented.3').length === a.history('kept:10.5555/invented.3').length);
  check('and wrote nothing, having nothing of its own', Object.keys(repo).every(function (p) { return p.indexOf(c.deviceId()) !== 0; }));

  /* 8. this device's own file holds something the device lost: it is taken back, nothing dropped */
  var path = a.deviceId() + '/2026';
  var remote = JSON.parse(repo[path].text);
  remote.entries.push({n: 'answer:Q9', t: iso(NOW - 5000), v: {text: 'only in the backup'}});
  repo[path] = {sha: 'edited', text: JSON.stringify(remote)};
  var inFile = remote.entries.length;
  minutes(1); a.keep(paper(6));      /* two new entries here: the paper's details and the reader's mark */
  backUp(a, repo);
  check('an entry found only in the backup is taken back', a.get('answer:Q9') && a.get('answer:Q9').text === 'only in the backup');
  check('and the new local entries were added to the file, not swapped for it', JSON.parse(repo[path].text).entries.length === inFile + 2 && a._waiting() === 0, [JSON.parse(repo[path].text).entries.length, inFile]);

  /* the backup has no file for this device (a new repository): everything is written again */
  var empty = {};
  backUp(a, empty);
  check('a backup with nothing of ours gets all of it', JSON.parse(empty[path].text).entries.length === JSON.parse(repo[path].text).entries.length);

  /* 9. an entry rewritten while its write is on the way is not counted as backed up */
  a = device(); repo = {};
  a.set('answer:Q3', {text: 'one'});
  var plan = a._body('2026');
  NOW += 2000; a.set('answer:Q3', {text: 'one two'});
  NOW += 2000; a.set('answer:Q5', {text: 'new while writing'});
  a._pushed('2026', plan);
  check('entries written during a backup still wait', a._waiting() === 2 && same(a._dirty(), ['2026']), a._waiting());
  check('an entry on its way to the backup is not rewritten in place', a.history('answer:Q3').length === 1);
  NOW = Date.UTC(2026, 11, 30, 9, 0, 0);

  /* 10. files stay small: a large year is cut, and the device starts new files under a new name */
  a = device(); repo = {};
  a._limits.hard = 6000; a._limits.safe = 4000;
  for (var i = 1; i <= 30; i++) { minutes(1); a.keep(paper(100 + i)); }
  plan = a._body('2026');
  check('no write is larger than the limit', plan.text.length <= 6000 && plan.all === false && plan.added > 0, plan.text.length);
  repo[a.deviceId() + '/2026'] = {sha: 's1', text: plan.text};
  a._pushed('2026', plan);
  var oldName = a.deviceId(), waiting = a._waiting();
  a._rotate();
  check('the device takes a new name', a.deviceId() !== oldName);
  check('nothing is lost by it', a.kept().length === 30 && a._waiting() === waiting && waiting > 0, [a.kept().length, a._waiting(), waiting]);
  a._limits.hard = 900000;
  backUp(a, repo);
  check('the rest goes into a file under the new name', Object.keys(repo).length === 2 && a._waiting() === 0, Object.keys(repo));
  c = device(); sync(c, repo);
  check('and a new device still finds all thirty', c.kept().length === 30, c.kept().length);

  /* 11. export and import */
  NOW = Date.UTC(2027, 0, 5, 9, 0, 0);
  a = device();
  a.keep(paper(1)); minutes(1); a.keep(paper(2)); minutes(1);
  e = a.get('kept:10.5555/invented.1'); e.read = true; e.line = 'θ-burst, naïve patients: p < 0.05 & more'; a.set('kept:10.5555/invented.1', e);
  a.set('classic:99000777', {state: 'read', when: '2027-01-05'});
  a.set('setting:library', {template: 'https://example.org/login?qurl={encoded}'});
  a.sawCard('10.5555/invented.1', '2027-01-05');
  out = JSON.parse(JSON.stringify(a.exportAll()));
  check('an export says what it is and holds no key', out.app === 'reading-desk' && out.entries.length > 0 && JSON.stringify(out).indexOf('rd.key') < 0 && out.key === undefined);
  c = device();
  r = c.importAll(out);
  check('import of the page\'s own export brings everything', r.understood && r.kept === 2 && same(keptIds(c), keptIds(a)) && c.get('classic:99000777').state === 'read' && c.get('setting:library').template.indexOf('qurl') > 0, r);
  check('accents and Greek letters survive', c.get('kept:10.5555/invented.1').line === 'θ-burst, naïve patients: p < 0.05 & more');
  check('seen cards come with it', c.seenCards()['10.5555/invented.1'] === '2027-01-05');
  check('history comes with it', c.history('kept:10.5555/invented.1').length === a.history('kept:10.5555/invented.1').length);
  r = c.importAll(out);
  check('importing the same file twice adds nothing', r.added === 0 && r.kept === 0, r);
  check('imported entries wait for the backup of the device that took them', c._waiting() > 0);
  check('the device copy is plain ASCII', /^[\x00-\x7f]*$/.test(c.storage.getItem('rd.own.2027')));

  /* an old export must not undo newer work */
  minutes(60);
  e = c.get('kept:10.5555/invented.2'); e.line = 'newer than the export'; c.set('kept:10.5555/invented.2', e);
  c.importAll(out);
  check('an old export does not undo newer work', c.get('kept:10.5555/invented.2').line === 'newer than the export');

  /* a list of papers written by something else */
  c = device();
  r = c.importAll({papers: [
    {pmid: '99000201', doi: '10.5555/Invented.201', title: 'Invented imported paper one', authors: ['Alpha AB', 'Beta C', 'Gamma DE'], journal: 'J Invent Stud', year: 2024},
    {PMID: 99000202, Title: 'Number only, capital field names', Authors: 'Delta, Erin; Epsilon, Frank', Journal: 'Invent Rev', Year: '2019'},
    {DOI: 'https://doi.org/10.5555/INVENTED.203', title: 'Address in front of the DOI', author: [{family: 'Zeta', given: 'Gail'}, {last: 'Eta', initials: 'H'}], 'container-title': 'Ann Invent', date: '2021-03-04'},
    {title: 'No number at all', authors: ['Nobody N']},
    {pmid: '99000201', title: 'The first one again'},
    'not a paper'
  ]});
  check('a foreign list is read, forgiving about field names', r.understood && r.added === 3 && r.kept === 3, r);
  e = c.get('kept:10.5555/invented.201');
  check('DOI in lower case is the name; authors and year are read', e && e.paper.pmid === '99000201' && e.paper.fa === 'Alpha' && e.paper.la === 'Gamma' && e.paper.d === '2024' && same(e.paper.au, ['Alpha, AB', 'Beta, C', 'Gamma, DE']), e);
  e = c.get('kept:pmid:99000202');
  check('a record with only a PubMed number', e && e.paper.fa === 'Delta' && e.paper.la === 'Epsilon' && e.paper.j === 'Invent Rev' && e.paper.d === '2019', e);
  e = c.get('kept:10.5555/invented.203');
  check('a DOI with its address, authors as objects', e && e.paper.fa === 'Zeta' && e.paper.la === 'Eta' && e.paper.j === 'Ann Invent' && e.paper.d === '2021' && same(e.paper.au, ['Zeta, Gail', 'Eta, H']), e);
  check('imported papers start unread, with no question', e.read === false && e.q === '' && e.line === '');
  r = c.importAll({papers: [{pmid: '99000201'}, {doi: '10.5555/invented.203'}]});
  check('papers already kept are not added twice', r.added === 0 && c.kept().length === 3, r);
  r = c.importAll([{pmid: '99000205', title: 'A bare list'}]);
  check('a bare list is accepted too', r.added === 1);
  r = c.importAll({something: 'else'});
  check('a file of another kind is refused, and changes nothing', r.understood === false && r.added === 0 && c.kept().length === 4, r);
  r = c.importAll(null);
  check('nothing at all is refused too', r.understood === false);

  /* 12. the device copy: reload, a second tab, damage */
  NOW = Date.UTC(2027, 0, 6, 9, 0, 0);
  a = device();
  a.keep(paper(1)); minutes(1); a.keep(paper(2)); a.sawTitle('10.5555/invented.8', '2027-01-06');
  a._flush();
  b = device(a.storage);
  check('a reload finds everything again', same(keptIds(b), keptIds(a)) && b.deviceId() === a.deviceId() && b.seenTitles()['10.5555/invented.8'] === '2027-01-06');
  minutes(1); a.keep(paper(3));
  minutes(1); b.keep(paper(4));
  c = device(a.storage);
  check('two tabs of one browser do not lose each other\'s papers', c.kept().length === 4, keptIds(c));
  a.storage.setItem('rd.own.2027', '{"pushed": 0, "entries": [{"n": "kept:1');
  c = device(a.storage);
  check('damaged text is put aside, not thrown away', c._trouble() !== '' && Object.keys(c.exportAll().entries).length === 0 &&
    (function () { for (var i = 0; i < a.storage.length; i++) if (a.storage.key(i).indexOf('rd.broken.own.2027') === 0) return true; return false; })());

  /* 13. old seen marks are forgotten on the device (they no longer matter), new ones stay */
  NOW = Date.UTC(2028, 5, 1, 9, 0, 0);
  a = device();
  a.sawCard('10.5555/invented.50', '2027-01-10');    /* over 400 days ago */
  a.sawCard('10.5555/invented.51', '2027-12-01');
  a.sawTitle('10.5555/invented.52', '2028-01-15');   /* over 120 days ago */
  a.sawTitle('10.5555/invented.53', '2028-05-20');
  a._flush();
  b = device(a.storage);
  check('cards are remembered for a year, titles for a few months', same(Object.keys(b.seenCards()), ['10.5555/invented.51']) && same(Object.keys(b.seenTitles()), ['10.5555/invented.53']), [b.seenCards(), b.seenTitles()]);

  /* 14. the export texts of the Kept screen, when js/kept.js is there */
  if (RD.kept && RD.kept.ris) keptTexts(); else LINES.push('note  js/kept.js is not here: its export texts were not checked');
}

function iso(ms) { return new Date(ms).toISOString(); }

function keptTexts() {
  var items = [
    {kind: 'kept', line: 'the only sham-controlled lesion trial', q: 'Q2',
      paper: {id: '10.5555/invented.301', pmid: '99000301', t: 'Invented trial of 5-HT<sub>7</sub> &amp; <i>in vivo</i> lesions: p &lt; 0.05',
        fa: 'Alpha', la: 'Gamma', j: 'J Invent Stud', d: '2026-12-23', cl: [], au: ['Alpha, AB', 'Beta, C', 'Gamma, DE'], jf: 'Journal of Invented Studies', vol: '12', iss: '3', pg: '101-9'}},
    {kind: 'kept', line: '', q: '',
      paper: {id: '10.5555/invented.302', pmid: '', t: 'Not in PubMed yet', fa: 'Delta', la: 'Epsilon', j: 'Invent Rev', d: '2027', cl: []}},
    {kind: 'classic', line: 'naïve θ-burst', q: 'Q2',
      paper: {id: 'pmid:99000303', pmid: '99000303', t: 'An invented classic', fa: 'Zeta', la: '', j: 'Ann Invent', d: '1999', cl: []}}
  ];
  var ris = RD.kept.ris(items);
  var lines = ris.split('\r\n');
  check('RIS: every line ends CR LF, and no bare line feed is left', ris.indexOf('\n') >= 0 && ris.replace(/\r\n/g, '').indexOf('\n') < 0 && ris.replace(/\r\n/g, '').indexOf('\r') < 0);
  check('RIS: one record for each paper', lines.filter(function (l) { return l === 'TY  - JOUR'; }).length === 3 && lines.filter(function (l) { return l === 'ER  - '; }).length === 3);
  check('RIS: every line is a tag, two spaces, a hyphen, a space, one value', lines.every(function (l) { return l === '' || /^[A-Z][A-Z0-9]  - /.test(l); }), lines.filter(function (l) { return l !== '' && !/^[A-Z][A-Z0-9]  - /.test(l); }));
  check('RIS: the PubMed number is in AN, never in PM', lines.indexOf('AN  - 99000301') > 0 && lines.indexOf('AN  - 99000303') > 0 && !lines.some(function (l) { return /^PM  - /.test(l); }));
  check('RIS: the DOI is in DO', lines.indexOf('DO  - 10.5555/invented.301') > 0 && lines.indexOf('DO  - 10.5555/invented.302') > 0);
  check('RIS: authors one a line, surname first', lines.indexOf('AU  - Alpha, AB') > 0 && lines.indexOf('AU  - Beta, C') === lines.indexOf('AU  - Alpha, AB') + 1 && lines.indexOf('AU  - Gamma, DE') === lines.indexOf('AU  - Alpha, AB') + 2);
  check('RIS: journal, year, volume, issue and pages', lines.indexOf('T2  - Journal of Invented Studies') > 0 && lines.indexOf('J2  - J Invent Stud') > 0 && lines.indexOf('PY  - 2026') > 0 && lines.indexOf('DA  - 2026/12/23/') > 0 && lines.indexOf('VL  - 12') > 0 && lines.indexOf('IS  - 3') > 0 && lines.indexOf('SP  - 101') > 0 && lines.indexOf('EP  - 109') > 0, lines);
  check('RIS: the title is plain text, markup and entities undone once', lines.indexOf('TI  - Invented trial of 5-HT7 & in vivo lesions: p < 0.05') > 0, lines.filter(function (l) { return /^TI/.test(l); }));
  check('RIS: the reader\'s own line goes in the notes, accents kept', lines.indexOf('N1  - I\'d cite this for: the only sham-controlled lesion trial') > 0 && lines.indexOf('N1  - I\'d cite this for: naïve θ-burst') > 0);
  check('RIS: when only the first and last author are known, the record says so', lines.indexOf('AU  - Delta') > 0 && lines.some(function (l) { return /^N1  - .*first and last author/.test(l); }), lines.filter(function (l) { return /^N1/.test(l); }));
  var third = ris.split('ER  - ')[2];
  check('RIS: a single known author needs no warning', third.indexOf('AN  - 99000303') > 0 && third.indexOf('first and last') < 0, third);
  check('RIS: no abstract is written', !lines.some(function (l) { return /^(AB|N2)  - /.test(l); }));

  var outline = RD.kept.outline(items, {Q2: 'my own answer to question two'}, '2027-01-06');
  check('outline: the reader\'s lines, under their question', outline.indexOf('Question 2') >= 0 && outline.indexOf('the only sham-controlled lesion trial') > outline.indexOf('Question 2') && outline.indexOf('naïve θ-burst') > 0, outline);
  check('outline: the reader\'s own answer is in it', outline.indexOf('my own answer to question two') > 0);
  check('outline: each paper is named with its PubMed number or DOI', outline.indexOf('PMID 99000301') > 0 && outline.indexOf('doi:10.5555/invented.302') > 0, outline);
  check('outline: a paper without a line is listed as such, not left out', outline.indexOf('Not in PubMed yet') > 0);
}

load(SITE + '/js/store.js');
if (fileExists(SITE + '/js/kept.js')) load(SITE + '/js/kept.js');
try {
  tests();
} catch (err) {
  FAILED += 1;
  LINES.push('FAIL  the test stopped: ' + (err && err.stack ? err.stack : err));
}
finish();
