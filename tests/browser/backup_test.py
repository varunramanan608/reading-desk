#!/usr/bin/env python3
"""Test 11: the private backup, tried against a stand-in for GitHub on this computer.

    python3 tests/browser/backup_test.py

Two headless Chrome browsers stand for two devices. Each opens tests/browser/backup_test.html
(the real Kept screen with the real js/store.js and js/sync.js) and does what this script tells
it, while tests/standin/github_standin.py plays GitHub. Nothing leaves this computer: the page
talks only to 127.0.0.1, and the one question it would ask PubMed is answered inside the page.

It prints one line for each check, PASS or FAIL, and ends with the count.
Exit status: 0 all passed, 1 something failed, 2 not run (no Chrome or Chromium found).
Every paper and every key in this test is invented.

Options: --chrome PATH (or set CHROME), --profiles DIR (where the two browsers keep their data;
default: a temporary folder, removed afterwards), --loud (print every request to the stand-in).
Standard library only; Python 3.9 or later.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.dont_write_bytecode = True      # leave no __pycache__ folder in the repository
sys.path.insert(0, os.path.join(SITE, 'tests', 'standin'))
import github_standin  # noqa: E402

REPO = 'tester/reading-desk-notes'
KEY_A = 'github_pat_invented_for_tests_device_A_0001'
KEY_A2 = 'github_pat_invented_for_tests_device_A_0002'
KEY_B = 'github_pat_invented_for_tests_device_B_0001'
KEY_C = 'github_pat_invented_for_tests_device_C_0001'
KEY_D = 'github_pat_invented_for_tests_device_D_0001'
KEY_UNKNOWN = 'github_pat_invented_for_tests_never_issued_1'
KEY_BLIND = 'github_pat_invented_for_tests_other_repo_001'
KEY_CLASSIC = 'ghp_inventedClassicKeyForTestsOnly0000000001'
ALL_KEYS = [KEY_A, KEY_A2, KEY_B, KEY_C, KEY_D, KEY_UNKNOWN, KEY_BLIND, KEY_CLASSIC]

RESULTS = []


def check(what, ok, detail=''):
    RESULTS.append(bool(ok))
    line = ('PASS  ' if ok else 'FAIL  ') + what
    if not ok and detail != '':
        line += '   (' + str(detail)[:600] + ')'
    print(line, flush=True)
    return bool(ok)


class Stopped(Exception):
    pass


def find_chrome(given):
    candidates = [given, os.environ.get('CHROME'),
                  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                  '/Applications/Chromium.app/Contents/MacOS/Chromium']
    for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome'):
        candidates.append(shutil.which(name))
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def chrome_args(chrome, profile):
    args = [chrome, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
            '--disable-extensions', '--disable-background-networking', '--disable-component-update',
            '--disable-sync', '--disable-default-apps', '--no-pings', '--disable-domain-reliability',
            '--user-data-dir=' + profile, '--window-size=390,844']
    if os.environ.get('GITHUB_ACTIONS') or (hasattr(os, 'geteuid') and os.geteuid() == 0):
        args.append('--no-sandbox')
    return args


class Device(object):
    """One browser. do(step, ...) asks its page to do one thing and returns what the page then holds."""

    def __init__(self, world, name, chrome, profile, site, api):
        self.world, self.name = world, name
        address = '%s/tests/browser/backup_test.html?device=%s&api=%s#kept' % (site, name, api)
        self.process = subprocess.Popen(chrome_args(chrome, profile) + [address],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def do(self, step, seconds=45, **args):
        result = self.world.wait_result(self.world.send(self.name, step, args), seconds)
        if result is None:
            raise Stopped('device %s did not answer "%s" within %d seconds' % (self.name, step, seconds))
        if not result.get('ok'):
            raise Stopped('device %s could not do "%s": %s' % (self.name, step, result.get('error')))
        return result.get('data') or {}

    def close(self):
        try:
            self.process.terminate()
            self.process.wait(10)
        except Exception:
            try:
                self.process.kill()
            except Exception:
                pass


def paper(n):
    return '10.5555/invented.%d' % n


def ids(snapshot):
    return sorted(k['id'] for k in snapshot.get('kept', []))


def entry(snapshot, n):
    for k in snapshot.get('kept', []):
        if k['id'] == paper(n):
            return k
    return {}


def file_text(world, device):
    """Everything the backup holds for one device, as text."""
    files = world.files()
    return '\n'.join(files[p].decode('utf-8', 'replace') for p in sorted(files) if p.startswith('devices/%s/' % device))


def from_disk(chrome, profiles):
    """The page opened from disk must refuse a key, and still keep papers."""
    address = 'file://' + os.path.join(SITE, 'tests', 'browser', 'backup_test.html').replace(' ', '%20') + '#kept'
    args = chrome_args(chrome, os.path.join(profiles, 'disk')) + ['--virtual-time-budget=8000', '--dump-dom', address]
    try:
        dom = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90).stdout.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        dom = ''
    found = re.search(r'DISK-TEST refused=\[(.*?)\] stored=\[(.*?)\] box=\[(.*?)\] note=\[(.*?)\] status=\[(.*?)\] kept=\[(.*?)\]', dom)
    got = found.groups() if found else ('', '', '', '', '', '')
    check('Opened from disk, the page refuses a key and says why', 'opened from disk' in got[0] and got[1] == 'false', got)
    check('Opened from disk, Kept shows no box for a key and says "On this device only"',
          got[2] == 'false' and 'opened from disk' in got[3] and got[4] == 'On this device only.', got)
    check('Opened from disk, papers can still be kept', got[5] == '1', got)


def scenario(world, A, B):
    year = time.strftime('%Y', time.gmtime())

    # ---------------------------------------------------------------- without a key
    s = A.do('show')
    check('With no key, Kept says "On this device only"', s['status'] == 'On this device only.', s['status'])
    link = s['formLink']
    check('The walk-through opens GitHub\'s form already filled in (name, Contents: write, no expiry)',
          link.startswith('https://github.com/settings/personal-access-tokens/new?') and 'name=reading-desk-' in link
          and 'contents=write' in link and 'expires_in=none' in link, link)
    check('and names the two choices to make by hand',
          'Only select repositories' in s['screen'] and REPO in s['screen'], s['screen'][:300])
    check('A browser with nothing in it offers to reconnect the backup', 'Reconnect your backup' in s['screen'])

    # ---------------------------------------------------------------- keys the page must refuse
    calls = len(world.log)
    s = A.do('connect', key=KEY_CLASSIC)
    check('A "classic" key, which reaches every repository, is refused before GitHub is asked',
          'classic' in s['keySaid'] and not s['hasKey'] and len(world.log) == calls, s['keySaid'])
    s = A.do('connect', key=KEY_UNKNOWN)
    check('A key GitHub does not know is refused in plain words and not stored',
          'did not accept this key' in s['keySaid'] and not s['hasKey'], s['keySaid'])
    s = A.do('connect', key=KEY_BLIND)
    check('A key that cannot see the notes repository is refused, with what to choose on the form',
          'cannot see ' + REPO in s['keySaid'] and 'Only select repositories' in s['keySaid'] and not s['hasKey'], s['keySaid'])
    check('None of the refused keys was kept on the device', A.do('leaks', key='github_pat_invented')['where'] == [])

    # ---------------------------------------------------------------- two devices, connected
    s = A.do('connect', key=KEY_A)
    dev_a = s['device']
    check('Device A: a good key is accepted, and Kept says "Backed up today"',
          s['hasKey'] and s['sync']['mode'] == 'backed' and s['status'] == 'Backed up today.', [s['status'], s['problem'], s['keySaid']])
    s = B.do('connect', key=KEY_B)
    dev_b = s['device']
    check('Device B: the same, with a key of its own', s['hasKey'] and s['status'] == 'Backed up today.' and dev_b != dev_a, s['status'])

    # ---------------------------------------------------------------- both offline
    world.offline = True
    A.do('keep', n=[1, 2])
    A.do('saw', cards=[paper(901)], titles=[paper(902)], day=year + '-12-30')
    B.do('keep', n=[3, 4])
    s = A.do('sync')
    check('Offline, device A keeps saving and says how many changes are waiting',
          ids(s) == [paper(1), paper(2)] and s['sync']['waiting'] == 2
          and s['status'] == 'On this device only: 2 changes are waiting to be backed up.', [s['status'], s['sync']])
    check('and says in plain words that GitHub could not be reached, and offers an export',
          'could not be reached' in s['problem'] and 'Export a copy' in s['buttons'] and 'Try again' in s['buttons'], [s['problem'], s['buttons']])
    sb = B.do('sync')
    check('Offline, device B does the same', ids(sb) == [paper(3), paper(4)] and sb['sync']['waiting'] == 2, sb['sync'])
    A.do('reload')
    s = A.do('show')
    check('Closing and opening the page while offline loses nothing',
          ids(s) == [paper(1), paper(2)] and s['sync']['waiting'] == 2 and s['cards'].get(paper(901)) == year + '-12-30', s['sync'])
    check('Nothing reached the backup while offline', 'invented.1' not in file_text(world, dev_a) and 'invented.3' not in file_text(world, dev_b))

    # ---------------------------------------------------------------- reconnected
    world.offline = False
    s = A.do('click', text='Try again', busy=True)
    check('Back online, "Try again" backs device A up', s['status'] == 'Backed up today.' and s['sync']['waiting'] == 0, [s['status'], s['problem']])
    sb = B.do('sync')
    s = A.do('sync')
    everything = [paper(1), paper(2), paper(3), paper(4)]
    check('After reconnecting, both devices hold all four papers: nothing is lost',
          ids(s) == everything and ids(sb) == everything, [ids(s), ids(sb)])
    files = sorted(world.files())
    check('Each device wrote one file of its own, one a year',
          files == sorted(['devices/%s/%s.json' % (dev_a, year), 'devices/%s/%s.json' % (dev_b, year)]), files)
    check('A card seen on device A is seen on device B, so it does not come back there',
          sb['cards'].get(paper(901)) == year + '-12-30' and sb['titles'].get(paper(902)) == year + '-12-30', [sb['cards'], sb['titles']])

    # ---------------------------------------------------------------- reading, a line, a question (through the screen)
    A.do('show')
    A.do('click', text='I\u2019ve read it', row=1)
    s = A.do('typeLine', text='na\u00efve \u03b8-burst: the only sham arm')
    check('Marking a paper as read opens one box, "I\u2019d cite this for\u2026", and the line is saved',
          'I\u2019d cite this for\u2026' in s.get('label', '') and entry(s, 1).get('read') is True
          and entry(s, 1).get('line') == 'na\u00efve \u03b8-burst: the only sham arm', [s.get('label'), entry(s, 1)])
    s = A.do('choose', row=2, q='Q2')
    check('The reader chooses the question for a paper', entry(s, 2).get('q') == 'Q2' and any('second question' in o for o in s['options']), s.get('options'))
    s = A.do('sync')
    check('The backup holds the line, accents and Greek letters intact',
          'na\\u00efve \\u03b8-burst' in file_text(world, dev_a) or 'na\u00efve \u03b8-burst' in file_text(world, dev_a))

    # ---------------------------------------------------------------- device B is cleared, key and all
    B.do('clear')
    s = B.do('show')
    check('Device B cleared, key and all: nothing is left on it',
          ids(s) == [] and not s['hasKey'] and s['device'] != dev_b and s['cards'] == {}, [ids(s), s['hasKey']])
    check('The page offers to reconnect', 'Reconnect your backup' in s['screen'] and s['status'] == 'On this device only.', s['status'])
    s = B.do('connect', key=KEY_C)
    check('With a new key on the cleared device, every paper returns', ids(s) == everything and s['status'] == 'Backed up today.', [ids(s), s['status'], s['keySaid']])
    check('and so do the reader\'s line, the question, and what was seen',
          entry(s, 1).get('line') == 'na\u00efve \u03b8-burst: the only sham arm' and entry(s, 1).get('read') is True
          and entry(s, 2).get('q') == 'Q2' and s['cards'].get(paper(901)) == year + '-12-30', [entry(s, 1), entry(s, 2)])
    check('The old device\'s file was left as it was', 'devices/%s/%s.json' % (dev_b, year) in world.files())

    # ---------------------------------------------------------------- an expired key
    world.add_key(KEY_A, 'expired')
    A.do('keep', n=[5])
    s = A.do('sync')
    refused = [c for c in world.calls(key=KEY_A) if c['status'] == 401]
    check('An expired key is reported in plain words',
          re.search('no longer accepts this device.s key', s['problem']) is not None and 'expired' in s['problem'], s['problem'])
    check('Kept then says "On this device only", counts the change that waits, and offers an export and a new key',
          s['status'] == 'On this device only: 1 change is waiting to be backed up.' and 'Export a copy' in s['buttons']
          and 'Make a new key' in s['buttons'] and s['sync']['mode'] == 'device', [s['status'], s['buttons']])
    calls = len(world.calls(key=KEY_A))
    A.do('sync')
    A.do('keep', n=[6])
    A.do('reload')
    s = A.do('show')
    A.do('wait', ms=6000)          # long enough for the page's own timers to have fired
    check('After one refusal the page stops calling GitHub with that key, even after a reload',
          len(refused) == 1 and len(world.calls(key=KEY_A)) == calls, [len(refused), len(world.calls(key=KEY_A)) - calls])
    check('It keeps saving on the device meanwhile', paper(5) in ids(s) and paper(6) in ids(s) and s['sync']['waiting'] == 2, s['sync'])
    s = A.do('connect', key=KEY_A2)
    check('A new key takes over, and the waiting changes reach the backup',
          s['status'] == 'Backed up today.' and 'invented.5' in file_text(world, dev_a) and 'invented.6' in file_text(world, dev_a), [s['status'], s['problem']])

    # ---------------------------------------------------------------- a write that collides
    world.fail_puts = [409]
    A.do('keep', n=[7])
    s = A.do('sync')
    check('A write refused as out of date (409) is read again and repeated, with nothing lost',
          s['status'] == 'Backed up today.' and 'invented.7' in file_text(world, dev_a) and 'invented.1' in file_text(world, dev_a), s['problem'])

    # ---------------------------------------------------------------- the page backs up by itself
    A.do('keep', n=[8])
    A.do('wait', ms=7000)
    check('A change is backed up by the page itself a few seconds later', 'invented.8' in file_text(world, dev_a))

    # ---------------------------------------------------------------- files over 1 MB come back empty
    big = {'app': 'reading-desk', 'v': 1, 'device': 'bigdevice1', 'year': year, 'cards': {}, 'titles': {},
           'entries': [{'n': 'answer:Q%d' % i, 't': '2026-01-01T00:00:00.000Z', 'v': {'text': 'x' * 1000}} for i in range(1200)]}
    big_bytes = json.dumps(big).encode('utf-8')
    world.put_file('devices/bigdevice1/%s.json' % year, big_bytes)
    s = A.do('sync')
    check('Another device\'s file over 1 MB, which GitHub sends back empty, is reported and not treated as empty',
          'could not be read' in s['problem'] and 'devices/bigdevice1/' in s['problem'] and len(ids(s)) == 8, [s['problem'], len(ids(s))])
    own_path = 'devices/%s/%s.json' % (dev_a, year)
    original = world.files()[own_path]
    padded = json.loads(original.decode('utf-8'))
    padded['padding'] = 'x' * 1100000
    padded_bytes = json.dumps(padded).encode('utf-8')
    world.put_file(own_path, padded_bytes)
    A.do('keep', n=[9])
    s = A.do('sync')
    check('This device\'s own file over 1 MB comes back empty: it is not overwritten',
          world.files()[own_path] == padded_bytes and world.files()['devices/bigdevice1/%s.json' % year] == big_bytes)
    check('The device carries on under a new name, so the new paper is backed up and none is lost on it',
          s['device'] != dev_a and 'invented.9' in file_text(world, s['device']) and len(ids(s)) == 9, [s['device'], dev_a, len(ids(s))])
    check('and what it held of that year is written again under the new name, since the old file cannot be trusted',
          all(('invented.%d"' % n) in file_text(world, s['device']) for n in (1, 2, 5, 6, 7, 8)), s['device'])
    dev_a2 = s['device']
    world.put_file(own_path, original)
    files = world.repos[REPO]['files']
    del files['devices/bigdevice1/%s.json' % year]
    s = A.do('sync')
    check('Once the file can be read again, the notice goes', s['problem'] == '' and s['status'] == 'Backed up today.', s['problem'])

    # ---------------------------------------------------------------- a public repository
    world.set_private(False)
    writes = world.writes
    A.do('keep', n=[10])
    s = A.do('sync')
    check('A public repository is refused: nothing is written to it',
          'can be read by anyone' in s['problem'] and world.writes == writes and 'invented.10' not in file_text(world, dev_a2), s['problem'])
    check('and Kept says the change waits on this device', s['status'] == 'On this device only: 1 change is waiting to be backed up.', s['status'])
    B.do('clear')
    B.do('show')
    s = B.do('connect', key=KEY_D)
    check('A key is not accepted for a public repository, and is not stored',
          'can be read by anyone' in s['keySaid'] and not s['hasKey'] and B.do('leaks', key=KEY_D)['where'] == [], s['keySaid'])
    world.set_private(True)
    s = A.do('click', text='Try again', busy=True)
    check('Made private again, "Try again" backs up the waiting change',
          s['status'] == 'Backed up today.' and 'invented.10' in file_text(world, dev_a2), [s['status'], s['problem']])
    s = B.do('connect', key=KEY_D)
    check('and a new device then gets all ten papers', len(ids(s)) == 10 and s['status'] == 'Backed up today.', [len(ids(s)), s['status']])

    # ---------------------------------------------------------------- a device starts new files before one grows large
    A.do('local', key='rd.test.limit', value='4000')
    A.do('reload')
    s = A.do('show')
    A.do('keep', n=list(range(50, 62)))
    s = A.do('sync')
    s = A.do('sync')
    check('A device whose file has grown starts new files under a new name, and nothing waits',
          s['device'] != dev_a2 and s['sync']['waiting'] == 0 and len(ids(s)) == 22 and s['status'] == 'Backed up today.', [s['device'], s['sync']])
    A.do('local', key='rd.test.limit', value=None)
    A.do('reload')
    A.do('show')
    s = B.do('sync')
    check('The other device still finds every paper, across all the files', len(ids(s)) == 22, len(ids(s)))

    # ---------------------------------------------------------------- where the key is, and what was sent
    text_all = '\n'.join(v.decode('utf-8', 'replace') for v in world.files().values())
    check('No key is in any backup file', not any(k in text_all for k in ALL_KEYS))
    exported = A.do('exported', key=KEY_A2)
    check('No key is in an export', not exported['holdsKey'] and not any(k in exported['text'] for k in ALL_KEYS))
    leaks = A.do('leaks', key=KEY_A2)
    check('On the device the key is under "rd.key" and nowhere else, not on the page, not in the address',
          leaks['where'] == ['rd.key'] and not leaks['inPage'] and not leaks['inAddress'], leaks)
    check('No key was ever put in an address', not any(k in c['path'] for c in world.log for k in ALL_KEYS))
    asked = ', '.join(sorted(set(world.asked_headers)))
    check('The page never sends X-GitHub-Api-Version, and never sets a Cache-Control header of its own',
          not any(c['version_header'] for c in world.log) and len(world.asked_headers) > 0
          and 'x-github-api-version' not in asked and 'cache-control' not in asked, asked)
    # Every round of the page starts by asking whether the repository is private. So each write
    # must have such an answer, "private", from the same key in the seconds before it.
    unchecked = 0
    puts = world.calls(method='PUT')
    for put in puts:
        before = [c for c in world.log if c['key'] == put['key'] and c['private'] is not None and c['at'] <= put['at']]
        if not before or before[-1]['private'] is not True or put['at'] - before[-1]['at'] > 20:
            unchecked += 1
    check('Every write came straight after a check that the repository is private (%d writes)' % len(puts),
          unchecked == 0 and len(puts) > 5, unchecked)

    # ---------------------------------------------------------------- import (an invented file of the reader's shape)
    listed = json.dumps({'papers': [
        {'pmid': '99000301', 'doi': '10.5555/Invented.301', 'title': 'Invented import one', 'authors': ['Alpha AB', 'Beta C'],
         'journal': 'J Invent Stud', 'year': 2024},
        {'PMID': 99000302, 'Title': 'Invented import two', 'Authors': 'Gamma, Dee; Delta, Eve', 'Journal': 'Invent Rev', 'Year': '2019'},
        {'title': 'Invented, with no number at all'}]})
    s = A.do('importText', text=listed)
    check('Import takes a list of papers shaped like {"papers": [...]}, forgiving about field names',
          'Added 2 papers' in s['importSaid'] and paper(301) in ids(s) and 'pmid:99000302' in ids(s), s['importSaid'])
    s = A.do('importText', text=listed)
    check('Importing it twice adds nothing', 'Nothing new' in s['importSaid'] and len(ids(s)) == 24, s['importSaid'])
    s = A.do('importText', text='{"something": "else"}')
    check('A file of another kind is refused in plain words, and changes nothing', 'not one this page can read' in s['importSaid'] and len(ids(s)) == 24, s['importSaid'])
    s = A.do('importText', text='this is not JSON')
    check('So is a file that is not JSON', 'not one this page can read' in s['importSaid'], s['importSaid'])
    exported = A.do('exported')
    B.do('clear')
    B.do('show')
    s = B.do('importText', text=exported['text'])
    check('Without any key, the page\'s own export brings everything to another device',
          len(ids(s)) == 24 and 'Brought in' in s['importSaid'] and entry(s, 1).get('line', '').startswith('na\u00efve') and s['status'] == 'On this device only.',
          [len(ids(s)), s['importSaid'], s['status']])

    # ---------------------------------------------------------------- EndNote (test 13, as far as a script can go)
    A.do('keep', n=list(range(101, 121)))
    A.do('show')
    s = A.do('click', text='Export for EndNote', ms=2500)
    check('"Export for EndNote" asks PubMed once for the full author lists and says what it exported',
          'Exported 44 papers for EndNote' in s['said'] and s['pubmedCalls'] == 1, [s['said'], s['pubmedCalls']])
    ris = A.do('ris')['ris']
    records = [r for r in ris.split('ER  - \r\n') if 'TY  - JOUR' in r]
    twenty = [r for r in records if re.search(r'DO  - 10\.5555/invented\.1(0[1-9]|1\d|20)\r\n', r)]
    good = 0
    for r in twenty:
        lines = r.split('\r\n')
        n = int(re.search(r'invented\.(\d+)', r).group(1))
        if ('AU  - Firstauthor%d, AB' % n in lines and 'AU  - van der Middle, C' in lines and 'AU  - Invented Study Group,' in lines
                and 'AU  - Lastauthor%d, D Jr' % n in lines and 'T2  - Journal of Invented Studies' in lines and 'J2  - J Invent Stud' in lines
                and 'PY  - 2026' in lines and 'DO  - 10.5555/invented.%d' % n in lines and 'AN  - %d' % (99000000 + n) in lines
                and any(x.startswith('TI  - Invented title number %d: a test of p < 0.05' % n) for x in lines)
                and not any(x.startswith('PM  - ') or x.startswith('AB  - ') for x in lines)):
            good += 1
    check('An export of 20 papers holds authors (one a line), journal, year, title, DOI (DO) and PubMed number (AN)',
          len(twenty) == 20 and good == 20, [len(twenty), good, twenty[0] if twenty else ris[:400]])
    check('The file uses CR LF line ends throughout', '\n' not in ris.replace('\r\n', '') and '\r' not in ris.replace('\r\n', ''))
    check('The reader\'s own line travels in the notes', 'N1  - I\'d cite this for: na\u00efve \u03b8-burst: the only sham arm\r\n' in ris)
    A.do('tick', rows=[1, 2])
    s = A.do('click', text='Export for EndNote', ms=800)
    check('With two papers selected, the export takes those two and no others', 'Exported 2 papers for EndNote' in s['said'], s['said'])
    s = A.do('click', text='My lines as an outline', ms=300)
    check('"My lines as an outline" exports the reader\'s own lines for the same selection',
          'Exported your own lines on 2 papers' in s['said'], s['said'])
    s = A.do('click', text='Select none')
    check('"Select none" goes back to exporting everything', 'Nothing is selected' in s['screen'], s['screen'][:400])
    A.do('pubmed', down=True)
    A.do('keep', n=[130])
    s = A.do('click', text='Export for EndNote', ms=4500)
    ris = A.do('ris')['ris']
    last = [r for r in ris.split('ER  - \r\n') if 'DO  - 10.5555/invented.130\r\n' in r]
    check('When PubMed cannot be asked, the record holds the authors that are known and says the list is incomplete',
          len(last) == 1 and 'AU  - Firstauthor130\r\nAU  - Lastauthor130\r\n' in last[0] and 'only the first and last author' in last[0]
          and 'only the first and last author' in s['said'], [s['said'], last[:1]])
    A.do('pubmed', down=False)

    # ---------------------------------------------------------------- removing and bringing back, the reminder
    s = A.do('click', text='Remove', row=3)
    gone = paper(3) not in ids(s)
    s = A.do('click', text='Bring back')
    check('A removed paper can be brought back from Kept', gone and paper(3) in ids(s), [gone, paper(3) in ids(s)])
    A.do('set', name='visit', value={'first': '2026-01-01', 'last': year + '-12-30'})
    s = A.do('show')
    check('Twice a year Kept suggests saving a copy somewhere other than GitHub',
          'Twice a year, save a copy somewhere other than GitHub' in s['screen'], s['screen'][-600:])
    s = A.do('click', text='Ask me again in six months')
    check('and stops once that is done', 'Twice a year, save a copy' not in s['screen'])


def main():
    parser = argparse.ArgumentParser(description='Test 11: the private backup, against a stand-in for GitHub.')
    parser.add_argument('--chrome', help='the Chrome or Chromium program to use')
    parser.add_argument('--profiles', help='a folder for the two browsers\' own data (default: a temporary one)')
    parser.add_argument('--loud', action='store_true', help='print every request the stand-in gets')
    args = parser.parse_args()

    chrome = find_chrome(args.chrome)
    if not chrome:
        print('NOT RUN  No Chrome or Chromium was found. Install one, or name it: CHROME=/path/to/chrome python3 tests/browser/backup_test.py')
        return 2
    made = not args.profiles
    profiles = args.profiles or tempfile.mkdtemp(prefix='reading-desk-backup-test-')
    for name in ('A', 'B', 'disk'):
        shutil.rmtree(os.path.join(profiles, name), ignore_errors=True)
        os.makedirs(os.path.join(profiles, name))

    world = github_standin.World(REPO)
    for key in (KEY_A, KEY_A2, KEY_B, KEY_C, KEY_D):
        world.add_key(key)
    world.add_key(KEY_BLIND, 'blind')
    world, site, api, stop = github_standin.start(SITE, world, loud=args.loud)
    devices = []
    started = time.time()
    try:
        from_disk(chrome, profiles)
        devices.append(Device(world, 'A', chrome, os.path.join(profiles, 'A'), site, api))
        devices.append(Device(world, 'B', chrome, os.path.join(profiles, 'B'), site, api))
        scenario(world, devices[0], devices[1])
    except Stopped as problem:
        check('The test could run to its end', False, problem)
    finally:
        for device in devices:
            device.close()
        stop()
        if made:
            shutil.rmtree(profiles, ignore_errors=True)

    failed = RESULTS.count(False)
    took = int(time.time() - started)
    if failed:
        print('backup test: %d of %d checks FAILED (%d seconds)' % (failed, len(RESULTS), took))
        return 1
    print('backup test: all %d checks passed (%d seconds)' % (len(RESULTS), took))
    return 0


if __name__ == '__main__':
    sys.exit(main())
