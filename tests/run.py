#!/usr/bin/env python3
"""Reading Desk: run every offline test.

    python3 tests/run.py             every test; under a minute; no network
    python3 tests/run.py traps       only the test files with "traps" in their name
    python3 tests/run.py -v          also show what the passing files printed

It finds every tests/test_*.py, every tests/js/*.js and the browser tests in tests/browser/
(*_test.py and run_*.py) by itself, so a new test file needs no entry here. Each file runs on its
own, with Python's warnings turned into errors, and says in plain English what failed. The last
line counts the files that passed, failed and could not be run.
A JavaScript test needs node, or osascript on a Mac; a browser test needs Chrome or Chromium and
the site's data/ folder. Without them the test is "not run", never "passed" and never "failed".

Exit status: 0 when nothing failed, 1 when something did.

The second half of this file holds the helpers that the tests of the daily job share: they make a
temporary repository, run job/refresh.py on it as a separate program, and read the data files back.
No test ever touches the network: the job is always started with --replay (saved records) or
--fixtures (saved replies).

Which settings the tests run with. The saved records and replies were made with the settings of one
day, and a saved reply answers one exact request. So every test that replays them runs with the
frozen copy of those settings, tests/fixtures/settings.json and tests/fixtures/reading.json, and
with no learned line: those tests are about the code. Changing a search word, a pattern, a point or
a quota in job/settings.json therefore cannot break them. One short test, tests/test_live_settings.py,
runs job/settings.json, job/reading.json and job/learned.json as they are today, and checks only
what must hold for any sensible settings.

Standard library only. Python 3.9 or later.
"""
import concurrent.futures
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
JOB = os.path.join(ROOT, 'job', 'refresh.py')
FIXTURES = os.path.join(TESTS, 'fixtures')
RECORDS = os.path.join(FIXTURES, 'records.jsonl')      # saved PubMed records, for --replay
REPLIES = os.path.join(FIXTURES, 'replies')            # saved replies, for --fixtures
ASKED = os.path.join(REPLIES, 'asked.json')            # notes on the saved replies: which file is which
SETTINGS = os.path.join(FIXTURES, 'settings.json')     # the frozen settings the saved records and replies were made with
READING = os.path.join(FIXTURES, 'reading.json')       # the frozen index of classics and questions that goes with them
LIVE_FILES = ('settings.json', 'reading.json', 'learned.json')     # in job/: what the site runs with today

FILE_SECONDS = 150          # one test file may take this long before it is stopped
JOB_SECONDS = 120           # one run of the job inside a test

# The saved world. The saved records hold a sample of what PubMed listed from 1 to 27 December 2026
# (and a few older papers). The saved replies answer a run of the job on 24 December 2026 that
# starts from a replay of 1 to 22 December, and the same run with each source broken in turn.
WINDOW_FIRST, WINDOW_LAST = '2026-12-01', '2026-12-27'
BASE_LAST = '2026-12-22'                    # the last day the starting state holds
BASE_NOW = '2026-12-22T07:00:00Z'           # when the starting state was "written"
DAY_NOW = '2026-12-24T07:00:00Z'            # the run the saved replies answer
WATCH_SINCE = '2026-09-22'                  # the starting state says the journal watch last worked on this day
TWICE_NOW = '2026-12-24T11:00:00Z'          # a second run on the same day
REPAIR_NOW = '2026-12-24T09:00:00Z'         # the run after one that failed half way
FOUR_DAYS_NOW = '2026-12-26T07:00:00Z'      # the first run after four days without one
GAP_30_NOW = '2027-01-21T07:00:00Z'         # the first run after 30 days without one
GAP_300_NOW = '2027-10-18T07:00:00Z'        # the first run after 300 days without one
BREAK_NAMES = ('pubmed', 'crossref', 'biorxiv', 'psyarxiv', 'europepmc', 'trials',
               'search:focus', 'search:ephys', 'search:neuromod', 'search:neurosurgery',
               'search:molecular', 'search:task', 'search:comp', 'search:leading')
BREAK_MODES = ('down', 'errorpage', 'empty')


# ====================================================================== part 1: the runner

def child_env():
    """The environment of every program the tests start."""
    env = dict(os.environ)
    env['PYTHONDONTWRITEBYTECODE'] = '1'        # leave no __pycache__ folders in the repository
    env.pop('GITHUB_REPOSITORY', None)          # so that the job reads its own status file, never the public page
    return env


def javascript_engine():
    """The command that runs a JavaScript file here, and its name; (None, why not) if there is none."""
    node = shutil.which('node')
    if node:
        return [node], 'node'
    if sys.platform == 'darwin' and shutil.which('osascript'):
        return [shutil.which('osascript'), '-l', 'JavaScript'], 'osascript'
    return None, 'no JavaScript engine on this computer (it needs node, or osascript on a Mac)'


def find_tests(words):
    files = sorted(glob.glob(os.path.join(TESTS, 'test_*.py'))) + sorted(glob.glob(os.path.join(TESTS, 'js', '*.js')))
    # The tests of the page in a real browser. Each ends with status 2 ("not run") when this
    # computer has no Chrome or Chromium, or when the site has no data/ folder to show yet.
    files += sorted(glob.glob(os.path.join(TESTS, 'browser', '*_test.py'))) + sorted(glob.glob(os.path.join(TESTS, 'browser', 'run_*.py')))
    if words:
        files = [path for path in files if any(word in os.path.basename(path) for word in words)]
    return files


def run_file(path):
    """Run one test file. Returns {"name", "state": passed | FAILED | not run, "seconds", "last", "output"}."""
    name = os.path.relpath(path, TESTS).replace(os.sep, '/')
    through_runner = False
    if path.endswith('.js'):
        command, engine = javascript_engine()
        if command is None:
            return {'name': name, 'state': 'not run', 'seconds': 0.0, 'last': engine, 'output': ''}
        runner = os.path.join(TESTS, 'js', 'run_js.py')
        if os.path.isfile(runner):
            # tests/js/run_js.py joins the code under test in front of a test that needs it, and
            # ends with status 2 when a test could not be run at all.
            command, through_runner = [sys.executable, '-W', 'error', runner, os.path.basename(path)], True
        else:
            command = command + [path]
    else:
        command = [sys.executable, '-W', 'error', path]
        through_runner = os.path.basename(os.path.dirname(path)) == 'browser'      # these too end with 2 for "not run"
    started = time.time()
    try:
        done = subprocess.run(command, cwd=ROOT, env=child_env(), timeout=FILE_SECONDS,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = done.stdout.decode('utf-8', 'replace').rstrip()
        state = 'passed' if done.returncode == 0 else 'not run' if through_runner and done.returncode == 2 else 'FAILED'
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or b'').decode('utf-8', 'replace').rstrip()
        output += '\nIt was still running after %d seconds and was stopped. Is it waiting for the network?' % FILE_SECONDS
        state = 'FAILED'
    except OSError as error:
        output, state = 'It could not be started: %s' % error, 'FAILED'
    rows = [row for row in output.split('\n') if row.strip()]
    last = rows[-1].strip() if rows else 'it printed nothing'
    if state == 'not run':
        reasons = [row.strip() for row in rows if row.strip().startswith('NOT RUN')]
        last = reasons[0] if reasons else last
    return {'name': name, 'state': state, 'seconds': time.time() - started, 'last': last, 'output': output}


def run_all(argv):
    loud = '-v' in argv
    words = [arg for arg in argv if not arg.startswith('-')]
    files = find_tests(words)
    started = time.time()
    print('Reading Desk: the offline tests. Python %s. No network is used.' % sys.version.split()[0])
    print()
    if not files:
        print('No test files were found%s.' % (' with %s in their name' % ' or '.join(words) if words else ''))
        return 1
    workers = max(1, min(4, os.cpu_count() or 2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(run_file, files))
    for result in results:
        print('  %-8s %-24s %5.1f s   %s' % (result['state'], result['name'], result['seconds'], result['last'][:110]))
    failed = [result for result in results if result['state'] == 'FAILED']
    skipped = [result for result in results if result['state'] == 'not run']
    if failed:
        print()
        print('What failed:')
        for result in failed:
            print()
            print('--- %s' % result['name'])
            rows = result['output'].split('\n')
            if len(rows) > 120:
                rows = rows[:5] + ['   ... (%d lines left out) ...' % (len(rows) - 105)] + rows[-100:]
            print('\n'.join('    ' + row for row in rows))
    elif loud:
        for result in results:
            print()
            print('--- %s' % result['name'])
            print('\n'.join('    ' + row for row in result['output'].split('\n')))
    seconds = time.time() - started
    print()
    if seconds > 60:
        print('The tests took %d seconds. They are meant to take under a minute.' % seconds)
    print('%d test files passed, %d failed, %d could not be run here. Took %.0f seconds.'
          % (len(results) - len(failed) - len(skipped), len(failed), len(skipped), seconds))
    return 1 if failed else 0


# ====================================================================== part 2: plain words for one test file

class Plain(unittest.TestResult):
    """Collects what failed as sentences. A failed check shows its own message, not a traceback."""

    def __init__(self):
        unittest.TestResult.__init__(self)
        self.rows = []
        self.passed = 0

    @staticmethod
    def what(test):
        return test.shortDescription() or str(test).split(' ')[0].replace('test_', '').replace('_', ' ')

    def addSuccess(self, test):
        self.passed += 1

    def addFailure(self, test, err):
        unittest.TestResult.addFailure(self, test, err)
        self.rows.append((' FAILED ', self.what(test), str(err[1]) or 'the check did not hold'))

    def addError(self, test, err):
        unittest.TestResult.addError(self, test, err)
        where = traceback.extract_tb(err[2])[-1]
        text = '%s: %s (%s, line %d)' % (err[0].__name__, err[1], os.path.basename(where.filename), where.lineno)
        self.rows.append((' FAILED ', self.what(test) if hasattr(test, 'shortDescription') else str(test),
                          'the test itself stopped. ' + text))

    def addSkip(self, test, reason):
        unittest.TestResult.addSkip(self, test, reason)
        self.rows.append((' not run', self.what(test), reason))

    def addSubTest(self, test, subtest, err):
        if err is not None:
            if issubclass(err[0], test.failureException):
                self.failures.append((subtest, ''))
                self.rows.append((' FAILED ', self.what(test), str(err[1])))
            else:
                self.errors.append((subtest, ''))
                self.rows.append((' FAILED ', self.what(test), 'the test itself stopped. %s: %s' % (err[0].__name__, err[1])))


def main(module_name='__main__'):
    """Run the unittest classes of one test file and print the outcome in plain words. Ends the program."""
    name = os.path.basename(getattr(sys.modules[module_name], '__file__', module_name))
    started = time.time()
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[module_name])
    result = Plain()
    suite.run(result)
    for kind, what, why in result.rows:
        print('%s %s' % (kind, what))
        for row in str(why).split('\n'):
            print('          %s' % row)
    failed, skipped = len(result.failures) + len(result.errors), len(result.skipped)
    print('%s: %d checks passed, %d FAILED, %d not run. %.1f seconds.'
          % (name, result.passed, failed, skipped, time.time() - started))
    sys.exit(1 if failed else 0)


# ====================================================================== part 3: helpers for the tests of the job

class Done(object):
    """How one run of the job ended: its exit status and everything it printed."""

    def __init__(self, code, out):
        self.code, self.out = code, out

    def tail(self, rows=12):
        return '\n'.join(self.out.rstrip().split('\n')[-rows:])


def read_json(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def write_json(path, value):
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(value, handle, indent=1, ensure_ascii=True)
        handle.write('\n')


def have_fixtures():
    return os.path.isfile(RECORDS) and os.path.isfile(SETTINGS) and os.path.isfile(READING) and os.path.isfile(JOB)


def have_replies():
    return os.path.isfile(ASKED) and os.path.isfile(os.path.join(REPLIES, 'index.json')) and os.path.isfile(JOB)


def make_root(usual=True, change=None):
    """A temporary repository root for one test: job/settings.json and job/reading.json, and nothing else.

    The two files are the frozen copies in tests/fixtures/, never the ones in job/: see the top of
    this file. There is no job/learned.json in the root, so the learned line counts zero, as the job
    promises for a repository without that file. (The line was trained on real abstracts; the saved
    records carry invented ones.)

    usual=False   leave out each search's usual weekly count. The saved world holds no papers after
                  27 December 2026, so a run set far in the future cannot be judged by its volume.
    change        a function that is handed the settings and alters them, for a test of one setting
    """
    root = tempfile.mkdtemp(prefix='reading-desk-test-')
    os.makedirs(os.path.join(root, 'job'))
    settings = read_json(SETTINGS)
    if not usual:
        for search in settings.get('searches') or []:
            search.pop('usual_per_week', None)
    if change is not None:
        change(settings)
    write_json(os.path.join(root, 'job', 'settings.json'), settings)
    shutil.copyfile(READING, os.path.join(root, 'job', 'reading.json'))
    return root


def live_root():
    """A temporary repository root with the files the site runs with today, copied byte for byte from
    job/: settings.json, reading.json and, if it is there, learned.json. Only tests/test_live_settings.py
    uses it. A test on this root must hold for any sensible settings, or the next change of a quota
    breaks it."""
    root = tempfile.mkdtemp(prefix='reading-desk-test-')
    os.makedirs(os.path.join(root, 'job'))
    for name in LIVE_FILES:
        if os.path.isfile(os.path.join(ROOT, 'job', name)):
            shutil.copyfile(os.path.join(ROOT, 'job', name), os.path.join(root, 'job', name))
    return root


def base_root(usual=True):
    """The state every run on saved replies starts from: the saved records of 1 to 22 December 2026,
    replayed. The journal watch is told that it last worked on 22 September, as if Crossref had been
    out of reach since: the first run then has to catch up on three months of what the journals
    registered, and that is where the papers PubMed does not hold come from."""
    root = make_root(usual=usual)
    done = replay(root, WINDOW_FIRST, BASE_LAST, now=BASE_NOW)
    if done.code != 0:
        remove(root)
        raise AssertionError('The starting state could not be made: the replay of the saved records failed.\n' + done.tail())
    path = os.path.join(root, 'job', 'state.json')
    state = read_json(path)
    state.setdefault('crossref', {})['through'] = WATCH_SINCE
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(json.dumps(state, indent=1, sort_keys=True, ensure_ascii=True) + '\n')
    return root


def copy_root(root):
    """A second temporary root with the same content, so that several runs can start from one state."""
    other = tempfile.mkdtemp(prefix='reading-desk-test-')
    os.rmdir(other)
    shutil.copytree(root, other)
    return other


def remove(*roots):
    for root in roots:
        if root and os.path.basename(root).startswith('reading-desk-test-'):
            shutil.rmtree(root, ignore_errors=True)


def job_command(root, args, now=None):
    args = [str(arg) for arg in args]
    offline = ('--replay' in args or '--fixtures' in args or '--crash' in args
               or (args and args[0] in ('stamp', 'issue', 'alarm')))
    if not offline:
        raise ValueError('a test may start the job only with --replay, --fixtures or --crash: it must never use the network')
    return [sys.executable, '-W', 'error', JOB] + args + ['--root', root] + (['--now', now] if now else [])


def job(root, args, now=None):
    """Run job/refresh.py as a separate program. Returns Done(code, out)."""
    try:
        done = subprocess.run(job_command(root, args, now), cwd=root, env=child_env(), timeout=JOB_SECONDS,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired as error:
        return Done(-1, (error.stdout or b'').decode('utf-8', 'replace') + '\n(stopped after %d seconds)' % JOB_SECONDS)
    return Done(done.returncode, done.stdout.decode('utf-8', 'replace'))


def replay(root, first, last, now=None, records=None):
    """Replay the saved records of these days, one run a day, with no network."""
    return job(root, ['--replay', records or RECORDS, '--from', first, '--to', last], now or last + 'T23:00:00Z')


def run_saved(root, now, breaks='', force=False, replies=None):
    """A normal run that is answered from the saved replies."""
    args = ['--fixtures', replies or REPLIES]
    if breaks:
        args += ['--break', breaks]
    if force:
        args.append('--force')
    return job(root, args, now)


def read_call(path):
    """The JSON inside DESK.something( ... ); or None if the file is not there."""
    try:
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
    except OSError:
        return None
    return json.loads(text[text.index('(') + 1:text.rindex(')')])


def status(root):
    return read_call(os.path.join(root, 'data', 'status.js')) or {}


def living(root):
    return read_call(os.path.join(root, 'data', 'living.js')) or {}


def snapshot(root):
    """Every file under the root as bytes: {"data/days/2026-12-01.js": b"..."}."""
    files = {}
    for folder, names, found in os.walk(root):
        names[:] = [name for name in names if name != '__pycache__']
        for name in found:
            path = os.path.join(folder, name)
            with open(path, 'rb') as handle:
                files[os.path.relpath(path, root).replace(os.sep, '/')] = handle.read()
    return files


def day_files(root):
    """The day files as bytes: {"2026-12-01": b"..."}."""
    return dict((name[len('data/days/'):-3], body) for name, body in snapshot(root).items()
                if name.startswith('data/days/') and name.endswith('.js'))


def lost_data(before, after):
    """What a run did to the day files that it must never do. `before` and `after` come from day_files().

    Returns a list of plain sentences; empty when every old file is byte for byte the same or only
    has new lines added. A paper line that was there before must still be there, unchanged.
    """
    wrong = []
    for day in sorted(before):
        if day not in after:
            wrong.append('the file of %s is gone' % day)
            continue
        if after[day] == before[day]:
            continue
        old = set(row.rstrip(',') for row in before[day].decode('utf-8').split('\n')[1:] if row.startswith('{'))
        new = set(row.rstrip(',') for row in after[day].decode('utf-8').split('\n')[1:] if row.startswith('{'))
        gone = old - new
        if gone:
            wrong.append('the file of %s lost or changed %d of its lines' % (day, len(gone)))
        if after[day].split(b'\n')[0] != before[day].split(b'\n')[0]:
            wrong.append('the bars of %s were changed after they had been set' % day)
    return wrong


class Log(object):
    """Everything the data files say about the papers, read the way the page reads them:
    day files and month files, then the changes applied in day order."""

    def __init__(self, root):
        self.root = root
        self.days = {}              # day -> {"bars": ..., "papers": [...], "changes": [...]}
        folder = os.path.join(root, 'data')
        for path in sorted(glob.glob(os.path.join(folder, 'months', '*.js'))):
            for day in (read_call(path) or {}).get('days', []):
                self._take(day)
        for path in sorted(glob.glob(os.path.join(folder, 'days', '*.js'))):
            day = read_call(path)
            day.setdefault('day', os.path.basename(path)[:-3])
            self._take(day)
        self.lines, self.by_id, self.by_pmid, self.twice = [], {}, {}, []
        for day in sorted(self.days):
            for line in self.days[day]['papers']:
                line = dict(line, day=day)
                if line['id'] in self.by_id:
                    self.twice.append(line['id'])
                    continue
                self.lines.append(line)
                self.by_id[line['id']] = line
        self.changes = []
        for day in sorted(self.days):
            for change in self.days[day]['changes']:
                self.changes.append(dict(change, day=day))
                line = self.by_id.get(change.get('id'))
                if line is None:
                    continue
                for key, value in (change.get('set') or {}).items():
                    if value is None:
                        line.pop(key, None)
                    else:
                        line[key] = value
                if change.get('merged_into'):
                    line['merged_into'] = change['merged_into']
        for line in self.lines:
            for pmid in [line.get('pmid')] + list(line.get('pmids') or []):
                if pmid:
                    self.by_pmid.setdefault(str(pmid), line)

    def _take(self, day):
        entry = self.days.setdefault(day['day'], {'bars': {}, 'papers': [], 'changes': []})
        entry['bars'] = entry['bars'] or day.get('bars') or {}
        entry['papers'].extend(day.get('papers') or [])
        entry['changes'].extend(day.get('changes') or [])

    def find(self, pmid_or_id):
        key = str(pmid_or_id)
        return self.by_pmid.get(key) or self.by_id.get(key) or self.by_id.get(key.lower())

    def card_of(self, line):
        """The line whose card shows this paper: itself, or the paper it was joined to. None if no card."""
        seen = set()
        while line is not None and line.get('merged_into') and line['id'] not in seen:
            seen.add(line['id'])
            line = self.by_id.get(line['merged_into'])
        return line if line is not None and line.get('card') else None

    def cards(self):
        return [line for line in self.lines if line.get('card') and not line.get('merged_into')]

    def text(self):
        """Every data file as one text, for "this must appear nowhere" checks."""
        parts = []
        for name, body in sorted(snapshot(self.root).items()):
            if name.startswith('data/'):
                parts.append(body.decode('utf-8', 'replace'))
        return '\n'.join(parts)


def days_apart(early, late):
    """Whole days from one day to a later one, both written as 2026-12-08."""
    return (datetime.date.fromisoformat(late) - datetime.date.fromisoformat(early)).days


def saved_records(path=None):
    """The saved records of tests/fixtures/records.jsonl as a list of dicts."""
    records = []
    with open(path or RECORDS, encoding='utf-8') as handle:
        for row in handle:
            if row.strip():
                records.append(json.loads(row))
    return records


def normal(text):
    """Text made plain before a number is matched to its source. Some journals print the decimal
    point as a middle dot (5\u00b75) and the minus as its own sign; thin and non-breaking spaces look like
    spaces and are not. Here the middle dot becomes ".", every minus sign and long hyphen becomes "-",
    and every odd space becomes one ordinary space."""
    text = unicodedata.normalize('NFC', text or '')
    text = text.replace('\u00b7', '.').replace('\u2212', '-')
    text = re.sub('[\u2010-\u2015]', '-', text)
    text = re.sub('[\u00a0\u2002-\u200a\u202f\u205f]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


NUMBER = re.compile(r'(?<![\d.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\d]|[.,]\d)')


def numbers(text):
    """The numbers written in a text, as a set of strings: "8,464" is 8464, "5\u00b75" is 5.5."""
    return set(number.replace(',', '') for number in NUMBER.findall(normal(str(text))))


def use_job_code():
    """Let a test import the job's own modules (from lib import pubmed), leaving no __pycache__ behind."""
    sys.dont_write_bytecode = True
    folder = os.path.join(ROOT, 'job')
    if folder not in sys.path:
        sys.path.insert(0, folder)


if __name__ == '__main__':
    sys.exit(run_all(sys.argv[1:]))
