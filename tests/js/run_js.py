#!/usr/bin/env python3
"""Runs the JavaScript tests in this folder with whatever JavaScript engine this computer has.

    python3 tests/js/run_js.py                       every test here (files named *_test.js)
    python3 tests/js/run_js.py attention_test.js     one test
    python3 tests/js/run_js.py --site DIR ...        test the copy of the site in DIR (default: the folder two above this file)
    python3 tests/js/run_js.py --keep FILE attention_test.js    also save the joined script, to read or to run by hand

It looks for node first (GitHub has it), then for osascript (every Mac has it). With neither
it says so and stops with status 2: the tests were NOT RUN, which is not the same as passed.

Why a runner at all: a web page gets its code from <script> tags, and outside a browser there
is no way to read a second file that works in every engine. So for a test that needs it, this
program joins three things into one script and runs that:

    1. "var RD = {};" and the data the test needs, as "var ATTENTION_DATA = {...};"
    2. the code under test (js/pick.js), unchanged
    3. the test itself

Which test needs what is the table JOINED below. A test that is not in the table is run as it is.

Exit status: 0 every test passed, 1 a test failed, 2 not run (no engine, or a file it needs is missing).
Standard library only. Works on Python 3.9 and later.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(os.path.dirname(HERE))


class NotRun(Exception):
    """The test could not be run at all. The message says what is missing."""


def find_engine():
    """Returns (name, command) for the first JavaScript engine found, or None."""
    node = os.environ.get('NODE') or shutil.which('node') or shutil.which('nodejs')
    if node:
        return ('node', [node])
    if sys.platform == 'darwin':
        osascript = shutil.which('osascript') or '/usr/bin/osascript'
        if os.path.exists(osascript):
            return ('osascript', [osascript, '-l', 'JavaScript'])
    return None


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def read_data_file(path):
    """A data file of the page is one call, DESK.something({...}); the JSON is between the first ( and the last )."""
    text = read_text(path)
    start, end = text.find('('), text.rfind(')')
    if start < 0 or end <= start:
        raise NotRun('%s is not a data file of the page (no brackets found).' % path)
    return json.loads(text[start + 1:end])


def attention_data(site):
    """What the long simulation needs: the real list of classics, and the last month the page must serve.

    The list comes from data/classics.js, the file the page itself reads. Before the site has
    that file, job/reading.json holds the same works in the same order (without the reading
    order number, so the position in the list is used).
    """
    works = []
    source = ''
    page_file = os.path.join(site, 'data', 'classics.js')
    job_file = os.path.join(site, 'job', 'reading.json')
    if os.path.exists(page_file):
        source = 'data/classics.js'
        for work in read_data_file(page_file).get('works', []):
            works.append({'pmid': str(work.get('pmid', '')), 'home': work.get('home', ''), 'order': work.get('order', 0),
                          'weekly': bool(work.get('weekly')), 'guide': bool(work.get('guide'))})
    elif os.path.exists(job_file):
        source = 'job/reading.json'
        seen_in_home = {}
        for work in json.loads(read_text(job_file)).get('classics', []):
            home = work.get('home', '')
            seen_in_home[home] = seen_in_home.get(home, 0) + 1
            works.append({'pmid': str(work.get('pmid', '')), 'home': home, 'order': seen_in_home[home],
                          'weekly': bool(work.get('weekly')), 'guide': bool(work.get('weekly'))})
    else:
        raise NotRun('The list of classics is missing: neither data/classics.js nor job/reading.json is in %s.' % site)
    works = [work for work in works if work['pmid']]
    if not works:
        raise NotRun('The list of classics in %s is empty.' % source)

    ends = '2034-12'
    settings_file = os.path.join(site, 'job', 'settings.json')
    if os.path.exists(settings_file):
        try:
            given = str(json.loads(read_text(settings_file)).get('site', {}).get('runs_until', ''))
            if len(given) == 7 and given[4] == '-' and given > ends:
                ends = given              # a later end is simulated too; an earlier one never shortens the test
        except (ValueError, AttributeError):
            pass
    return {'classics': works, 'classics_from': source, 'ends': ends}


# What is joined in front of a test: the name of the variable that holds its data, the
# function that makes the data, and the code under test (paths from the top of the site).
JOINED = {
    'attention_test.js': {'variable': 'ATTENTION_DATA', 'data': attention_data, 'code': ['js/pick.js']},
}


def joined_script(name, site):
    """The text of one script: the data, the code under test, then the test."""
    recipe = JOINED[name]
    parts = ['/* Joined by tests/js/run_js.py. Do not edit: change the parts and run it again. */',
             'var RD = {};',
             'var %s = %s;' % (recipe['variable'], json.dumps(recipe['data'](site), ensure_ascii=True))]
    for path in recipe['code']:
        full = os.path.join(site, path)
        if not os.path.exists(full):
            raise NotRun('The code to test is missing: %s' % full)
        parts.append('/* ---- %s ---- */' % path)
        parts.append(read_text(full))
    parts.append('/* ---- tests/js/%s ---- */' % name)
    parts.append(read_text(os.path.join(HERE, name)))
    return '\n'.join(parts) + '\n'


def run_test(name, engine, site, keep=None, seconds=300):
    """Runs one test. Returns (status, output): 0 passed, 1 failed, 2 not run."""
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        return 2, 'NOT RUN  There is no test called %s in %s.' % (name, HERE)
    scratch = None
    try:
        if name in JOINED:
            try:
                text = joined_script(name, site)
            except NotRun as problem:
                return 2, 'NOT RUN  %s' % problem
            if keep:
                path = os.path.abspath(keep)
            else:
                scratch = tempfile.mkdtemp(prefix='reading-desk-js-')
                path = os.path.join(scratch, name)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(text)
        try:
            done = subprocess.run(engine[1] + [path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=seconds, cwd=site)
        except subprocess.TimeoutExpired:
            return 1, 'FAIL  %s was still running after %d seconds and was stopped.' % (name, seconds)
        output = done.stdout.decode('utf-8', 'replace').rstrip()
        errors = done.stderr.decode('utf-8', 'replace').strip()
        if errors:
            output = (output + '\n' if output else '') + errors
        status = 0 if done.returncode == 0 else 1
        if name in JOINED and status == 0:
            # A joined test ends with a line that starts PASS or FAIL. No such line means it
            # stopped half way, and that is a failure, not a pass.
            lines = [line for line in done.stdout.decode('utf-8', 'replace').splitlines() if line.strip()]
            if not lines or not lines[-1].startswith('PASS'):
                status = 1
                output += '\nFAIL  %s ended without saying PASS.' % name
        return status, output
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='Run the JavaScript tests of Reading Desk.')
    parser.add_argument('tests', nargs='*', help='test files in tests/js/ (default: every *_test.js)')
    parser.add_argument('--site', default=SITE, help='the top folder of the site to test')
    parser.add_argument('--keep', help='save the joined script of the test here')
    args = parser.parse_args()

    names = [os.path.basename(name) for name in args.tests]
    names = [name if name.endswith('.js') else name + '.js' for name in names]
    if not names:
        names = sorted(name for name in os.listdir(HERE) if name.endswith('_test.js'))
    if args.keep and len(names) != 1:
        print('--keep saves one script, so name one test.')
        return 2

    engine = find_engine()
    if not engine:
        print('NOT RUN  No JavaScript engine was found, so %s not run.' % ('this test was' if len(names) == 1 else 'these tests were'))
        print('         Install Node.js (nodejs.org) and run this again, or run it on a Mac, which has osascript.')
        print('         If node is installed somewhere unusual: NODE=/path/to/node python3 tests/js/run_js.py')
        return 2

    site = os.path.abspath(args.site)
    worst = 0
    for name in names:
        print('== %s (with %s)' % (name, engine[0]))
        status, output = run_test(name, engine, site, keep=args.keep)
        if output:
            print(output)
        if status == 2:
            worst = max(worst, 2) if worst != 1 else 1
        elif status == 1:
            worst = 1
    if len(names) > 1:
        print('== %s' % {0: 'every JavaScript test passed', 1: 'a JavaScript test FAILED', 2: 'some JavaScript tests were NOT RUN'}[worst])
    return worst


if __name__ == '__main__':
    sys.exit(main())
