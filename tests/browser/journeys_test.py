#!/usr/bin/env python3
"""The reader's journeys, walked in a real browser with the page's own code and buttons.

    python3 tests/browser/journeys_test.py [--site DIR] [--data DIR] [--chrome PATH] [--only first,day] [--loud]

    --site DIR    the top folder of the site (default: the folder two above this file)
    --data DIR    a data folder to show in place of the site's own data/ (for example a sample)
    --only LIST   chains to walk: first, day, week, back, classic, late, offline, names
    --loud        also print what the page reported at every step

What it walks, each in a browser of its own that has no window and is cut off from the network:

    first     a browser with no record of a visit: one line of welcome over an ordinary day
    day       an ordinary day: up to five cards; a card counts as seen after a second on screen;
              Keep, the Kept screen, "I've read it" and "I'd cite this for...", the export for
              EndNote, the outline, Import, a full copy, Remove and Bring back; Search by
              PubMed ID and DOI; "Check PubMed now"; then the same day again, and the next day
    week      This week: the week's cards, the lists of titles, "everything found"; a card read
              there counts as seen
    back      a return after 49 days: up to 15 cards, how far back, never how much was missed;
              then the day after
    classic   this week's classic and its three answers; Sunday; Monday; the memory question
    late      the status line when the data is 40 hours old, and 4 days old
    offline   PubMed cannot be reached: plain words, and the page still works
    names     every question page, every shelf and a dozen guides: each author and year is a
              link that carries its PubMed ID, and each block an AI wrote says so

A card is chosen by what it is, never by where it stands. The checks on the abstract from
PubMed are made on a card that has a PubMed ID; the checks on a paper PubMed does not hold
(a new preprint, a journal PubMed takes late) on a card that has none. If Today has no card
of one kind on the day of the data, that kind is walked on a card that Search shows, so
neither set of checks is ever skipped.

tests/browser/journeys_driver.js is added to a copy of index.html and does the pressing. It
answers PubMed and Crossref inside the page with invented papers, so nothing is asked of
anyone; the page talks only to this program, on 127.0.0.1. The clock is set in the address
("?now="), three hours after the newest run in the data, so the test gives the same answer
in any year. What is expected is worked out from the data files themselves.

Exit status: 0 everything passed, 1 something failed, 2 not run (no Chrome, or no data).
Standard library only. Works on Python 3.9 and later, on a Mac or on Linux.
"""
import argparse
import datetime
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(os.path.dirname(HERE))
DRIVER = 'journeys_driver.js'

MOST_A_DAY = 5           # BUILD_PROMPT section 5: these two numbers are the test. Do not raise them.
MOST_ON_RETURN = 15
FIRST_LINE = 'Used this page before? Reconnect your backup. Been away? See the best of 2 weeks, 2 months, 6 months or a year.'
AI_MARK = re.compile(r'Written by AI on \d{1,2} [A-Z][a-z]+ 20\d\d from ')
NO_ABSTRACT = 'PubMed does not hold this paper yet, so there is no abstract to show here.'
FULL_TEXT = re.compile(r'https://(pmc\.ncbi\.nlm\.nih\.gov/articles/PMC\d+/|doi\.org/10\.|pubmed\.ncbi\.nlm\.nih\.gov/\d+/|www\.(bio|med)rxiv\.org/)')
# Words the page must never use about the reader's reading.
NEVER = re.compile(r'\b(unread|missed|overdue|streak|badge|load more|behind)\b', re.I)

RESULTS = []
LOCK = threading.Lock()


def check(what, ok, detail=''):
    with LOCK:
        RESULTS.append(bool(ok))
        line = ('PASS  ' if ok else 'FAIL  ') + what
        if not ok and detail not in ('', None):
            line += '\n        ' + str(detail)[:700]
        print(line, flush=True)
    return bool(ok)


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


# ---------------------------------------------------------------------------------------------
# Reading the data the page will show, to know what to expect
# ---------------------------------------------------------------------------------------------

def read_data(path):
    """A data file is one call, DESK.something({...}); the JSON is between the first ( and the last )."""
    with open(path, encoding='utf-8') as handle:
        text = handle.read()
    return json.loads(text[text.find('(') + 1:text.rfind(')')])


def log_lines(data):
    """Every paper line in the day and month files, with "day" added and later changes applied."""
    days = []
    for path in glob.glob(os.path.join(data, 'days', '*.js')):
        days.append(read_data(path))
    for path in glob.glob(os.path.join(data, 'months', '*.js')):
        days.extend(read_data(path).get('days', []))
    days.sort(key=lambda day: day.get('day', ''))
    lines = {}
    for day in days:
        for line in day.get('papers', []):
            if line.get('id') and line['id'] not in lines:
                lines[line['id']] = dict(line, day=day['day'])
        for change in day.get('changes', []):
            line = lines.get(change.get('id'))
            if line is None:
                continue
            line.update(change.get('set') or {})
            if change.get('merged_into'):
                line['merged_into'] = change['merged_into']
    return list(lines.values())


def local_day(moment):
    """The day on the reader's clock (this computer's time zone, which the browser shares) for a UTC moment."""
    return datetime.datetime.fromtimestamp(moment.replace(tzinfo=datetime.timezone.utc).timestamp()).date()


def stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def long_day(day):
    return '%s %d %s' % (day.strftime('%A'), day.day, day.strftime('%B'))


# ---------------------------------------------------------------------------------------------
# One browser, one journey
# ---------------------------------------------------------------------------------------------

class Listener:
    """Takes the page's reports on 127.0.0.1. Nothing else can reach it, and it serves nothing."""

    def __init__(self):
        reports = self.reports = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                reports[self.path] = self.rfile.read(length).decode('utf-8', 'replace')
                self.send_response(204)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Walker:
    def __init__(self, chrome, folder, listener, profiles, loud):
        self.chrome, self.folder, self.listener, self.profiles, self.loud = chrome, folder, listener, profiles, loud
        self.count = 0

    def walk(self, profile, journey, now, route='#today', seconds=75, **extra):
        """Opens the page for one journey and returns {"seen": {...}, "failed": "", "errors": [...]}."""
        with LOCK:
            self.count += 1
            path = '/report/%d' % self.count
        query = {'journey': journey, 'now': stamp(now), 'report': '%d%s' % (self.listener.port, path)}
        query.update(extra)
        address = 'file://' + urllib.parse.quote(os.path.join(self.folder, 'journeys.html')) + '?' + urllib.parse.urlencode(query) + route
        args = [self.chrome, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync',
                '--disable-default-apps', '--no-pings', '--metrics-recording-only',
                # Cut off from the network: no name can be looked up. Only this computer (the listener) is reachable.
                '--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1',
                '--user-data-dir=' + os.path.join(self.profiles, profile), '--window-size=500,600', address]
        if os.environ.get('GITHUB_ACTIONS') or (hasattr(os, 'geteuid') and os.geteuid() == 0):
            args.insert(1, '--no-sandbox')
        process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + seconds
        try:
            while time.time() < deadline and path not in self.listener.reports and process.poll() is None:
                time.sleep(0.1)
            time.sleep(0.4)             # let the browser write what it remembers to disk
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(5)
        what = '%s at %s' % (journey, stamp(now))
        if path not in self.listener.reports:
            check('%s: the page reported back' % what, False, 'nothing came back within %d seconds' % seconds)
            return {'seen': {}, 'failed': 'no report', 'errors': []}
        report = json.loads(self.listener.reports[path])
        if self.loud:
            with LOCK:
                print('---- %s\n%s' % (what, json.dumps(report, indent=1, ensure_ascii=False)), flush=True)
        check('%s: the journey ran to its end, with no script error' % what, not report.get('failed') and not report.get('errors'),
              (report.get('failed') or '') + ' ' + ' | '.join(report.get('errors') or []) + ' | screen: ' + str(report.get('screen', ''))[:200])
        return report


def tidy(audit):
    """True when an audit of the screen found nothing: small buttons, sideways scrolling, odd words, counts."""
    return bool(audit) and not audit['under44'] and not audit['tooWide'] and not audit['oddWords'] and not audit['counts'] and not audit['manners']


# ---------------------------------------------------------------------------------------------
# The chains. Each is one reader; the steps of a chain share one browser profile.
# ---------------------------------------------------------------------------------------------

def chain_first(walker, facts):
    seen = walker.walk('first', 'first', facts['now'])['seen']
    check('First visit: one line of welcome, word for word', seen.get('first line') == FIRST_LINE, seen.get('first line'))
    cards = seen.get('cards') or []
    check('First visit: an ordinary day under it, at most %d cards' % MOST_A_DAY,
          len(cards) <= MOST_A_DAY and (len(cards) == MOST_A_DAY or facts['recent_cards'] < MOST_A_DAY + 3) and (cards or not facts['recent_cards']),
          '%d cards shown; the data has %d from the last seven days' % (len(cards), facts['recent_cards']))
    if cards:
        positions = seen.get('positions') or []
        check('Cards are numbered "1 of %d" to "%d of %d", then "That is everything for today."' % (len(cards), len(cards), len(cards)),
              positions and positions[0].endswith('1 of %d' % len(cards)) and positions[-1].endswith('%d of %d' % (len(cards), len(cards)))
              and seen.get('done') == 'That is everything for today.', (positions, seen.get('done')))
    else:
        check('With no card to show: "Nothing new clears the bar today."', seen.get('done') == 'Nothing new clears the bar today.', seen.get('done'))
    if facts['status_ok']:
        want = 'Updated 3 hours ago. %d new paper%s checked.' % (facts['checked'], '' if facts['checked'] == 1 else 's')
        check('The status line: "%s" and the link "Check PubMed now"' % want,
              (seen.get('status') or '').startswith(want) and (seen.get('status') or '').endswith('Check PubMed now'), seen.get('status'))
    check('The heading is the reader\'s own date', seen.get('date') == long_day(facts['today']), seen.get('date'))
    classic = seen.get('classic') or ''
    check('This week\'s classic: why now, a way to its guide, and the three answers',
          all(part in classic for part in ('This week\u2019s classic', 'Why now:', 'I\u2019ve read it', 'Not now', 'I know it')), classic)
    fields = seen.get('fields') or []
    check('Six fields, at most three titles each', len(fields) == 6 and all(field['titles'] <= 3 for field in fields), fields)
    check('The foot of the page links to How it works', 'How it works' in (seen.get('foot') or ''), seen.get('foot'))
    check('First visit: every button at least 44 px, nothing too wide, no "undefined", no count of unread papers', tidy(seen.get('audit')), seen.get('audit'))


def chain_day(walker, facts):
    extra = {'carded': facts['carded'], 'uncarded': facts['uncarded'], 'word': facts['word']}
    seen = walker.walk('day', 'day', facts['now'], seconds=120, **extra)['seen']
    cards = seen.get('cards') or []
    check('An ordinary day: no welcome line, at most %d cards' % MOST_A_DAY, seen.get('first line') is None and len(cards) <= MOST_A_DAY, (seen.get('first line'), len(cards)))
    if len(cards) >= 3:
        after = seen.get('seen after a glance at the last card and 1.5 s on the first') or []
        check('A card is not seen at once, and not after a glance of a third of a second', seen.get('seen at once') == [] and cards[-1] not in after, (seen.get('seen at once'), after))
        check('A card whose last line stayed on screen for over a second is seen', cards[0] in after, after)
    read = seen.get('seen after reading all but the last two') or []

    if cards:
        check('Keep: the button then reads "Kept"', seen.get('keep button') == 'Kept, pressed true', seen.get('keep button'))
    # A card with a PubMed ID: from Today if it has one, else the card Search shows for a paper that had a card.
    kinds = seen.get('kinds') or []
    with_id = [kind for kind in kinds if kind.get('pubmed')]
    if with_id or facts['carded']:
        where = 'on Today' if with_id else 'in Search (Today has no card with a PubMed ID in this data)'
        opened = seen.get('open card') or ''
        check('An open card that has a PubMed ID, %s: the abstract from PubMed with its copyright line, why it was chosen, links, "Copy for an assistant"' % where,
              all(part in opened for part in ('Invented abstract text', 'Abstract from PubMed. Copyright line', 'Why it was', 'Copy for an assistant')), opened)
        copied = seen.get('copied') or ''
        check('"Copy for an assistant": the title, the abstract and six set questions',
              copied.startswith('Title: ') and 'Abstract:' in copied and 'Invented abstract text' in copied and '\n6. ' in copied and '\n7. ' not in copied, copied[:300])
        check('"Full text" goes to a free copy, the DOI or PubMed', FULL_TEXT.match(seen.get('full text') or ''), seen.get('full text'))
        check('The open card: buttons at least 44 px, nothing too wide', tidy(seen.get('audit open card')), seen.get('audit open card'))
    else:
        check('This data has no card with a PubMed ID anywhere, so the abstract from PubMed could not be walked', False, 'no carded paper with a PubMed ID in the data')
    # A preprint says so on its card, with or without a PubMed ID, unless a graver flag stands there.
    quiet = [kind for kind in kinds if kind.get('preprint') and not kind.get('flag')]
    if any(kind.get('preprint') for kind in kinds):
        check('A preprint card shows a flag ("Preprint", or a graver one)', not quiet, quiet)
    # A card without a PubMed ID that Today shows (today's data may have none: Search then shows one, below).
    without_id = [kind for kind in kinds if not kind.get('pubmed')]
    if without_id:
        card_without_pubmed(seen, 'no PubMed ID', 'Today, a paper PubMed does not hold', crossref_has_abstract=False)
    if cards:
        screen = seen.get('kept screen') or ''
        check('Kept lists what was kept under "Not read yet" and offers both exports', all(part in screen for part in ('Not read yet', 'Export for EndNote', 'My lines as an outline')), screen[:300])
        check('Kept says which is true: here, opened from disk, "On this device only."', seen.get('kept status') == 'On this device only.', seen.get('kept status'))
        check('Marking a paper as read opens one optional box: "I\u2019d cite this for\u2026"', (seen.get('line label') or '').startswith('I\u2019d cite this for\u2026 (optional)'), seen.get('line label'))
        entries = seen.get('kept entries') or []
        check('The line is saved with the paper, Greek letters and all', any(e.get('read') is True and e.get('line') == 'the only sham-controlled series; \u03b7\u00b2 given' for e in entries), entries)
        files = dict((d.get('name', '')[-4:], d.get('text') or '') for d in seen.get('downloads') or [])
        ris = files.get('.ris', '')
        check('The export for EndNote: one record a paper, authors, year, journal, DOI in DO, PubMed ID in AN, the reader\'s line, no abstract',
              ris.count('TY  - JOUR\r\n') == len(entries) and ris.count('ER  - \r\n') == len(entries) and 'AU  - ' in ris and 'PY  - ' in ris and 'T2  - ' in ris
              and 'DO  - 10.' in ris and 'N1  - I\'d cite this for: the only sham-controlled series' in ris and 'AB  - ' not in ris and '\nPM  - ' not in ris, ris[:400])
        outline = files.get('.txt', '')
        check('The outline: the reader\'s own lines, each paper named beneath', 'the only sham-controlled series' in outline and 'My own lines' in outline, outline[:300])
        copy = files.get('json', '')
        check('A full copy can be exported, and holds no key', '"app": "reading-desk"' in copy and not re.search(r'github_pat_|ghp_', copy), copy[:120])
    imported = seen.get('after import') or []
    check('Import takes a list of papers written by something else, and files them as not read',
          any(row.startswith('10.5555/invented.101 | An invented imported paper | Alpha | false') for row in imported)
          and any(row.startswith('10.5555/invented.102 | ') for row in imported) and 'Added 2 papers to Kept' in (seen.get('import said') or ''),
          (imported, seen.get('import said')))
    counts = seen.get('remove and bring back') or [0, 0, 0]
    check('Remove takes a paper out of Kept; Bring back returns it', counts[1] == counts[0] - 1 and counts[2] == counts[0], counts)
    check('Kept: buttons at least 44 px, nothing too wide', tidy(seen.get('audit kept')), seen.get('audit kept'))

    found = seen.get('search, card')
    if facts['carded']:
        check('Search by PubMed ID, a paper that had a card: says so, shows the card, and does not ask PubMed',
              found and found['text'].startswith('This paper had a card') and len(found['cards']) == 1 and found['calls'] == [], found)
    found = seen.get('search, no card')
    if facts['uncarded']:
        check('Search by PubMed ID, a paper without a card: "Why didn\u2019t I see this?", in plain words, with its points',
              found and found['text'].startswith('Why didn\u2019t I see this?') and len(found['cards']) == 1, found)
    found = seen.get('search, never seen') or {}
    # With years of data the page opens only the newest year unasked, and then says "not among the papers the job
    # saw in 2026"; with a short log it can say outright "not in the job's log". Both are the plain truth.
    text = found.get('text', '')
    check('Search for a paper the job never saw: says so, asks PubMed once, shows it "Not ranked yet"',
          ('is not in the job\u2019s log' in text or 'is not among the papers the job saw' in text) and 'You can still keep it.' in text and 'Not ranked yet' in text
          and found.get('calls') == ['esummary.fcgi'], found)
    check('Such a paper can be kept all the same, and its title shows a real subscript', seen.get('kept from search') is True and seen.get('subscript in its title') == '2',
          (seen.get('kept from search'), seen.get('subscript in its title')))
    found = seen.get('search, nobody knows') or {}
    check('Search for a DOI nobody knows: PubMed, then Crossref, then a plain answer', 'Neither PubMed nor Crossref knows this DOI' in found.get('text', '') and 'crossref' in (found.get('calls') or []), found)
    found = seen.get('search, only Crossref') or {}
    check('Search for a preprint that only Crossref knows: says so, and shows it as a card that can be kept',
          'PubMed does not list it, but Crossref does. You can still keep it.' in found.get('text', '') and len(found.get('cards') or []) == 1
          and (found.get('calls') or []).count('crossref') == 1, found)
    card_without_pubmed(seen, 'only Crossref', 'Search, a preprint only Crossref knows', crossref_has_abstract=True, preprint=True)
    if seen.get('a title opens as a card and closes') is not None:
        check('In Search a title opens as a card in place, and closes again', seen.get('a title opens as a card and closes') == [True, True], seen.get('a title opens as a card and closes'))
    check('Search: buttons at least 44 px, nothing too wide', tidy(seen.get('audit search')), seen.get('audit search'))

    check('Back on Today the same cards are there, in the same order', seen.get('cards after coming back') == cards, seen.get('cards after coming back'))
    rows = seen.get('check: rows') or []
    check('"Check PubMed now": the titles the job has not seen, newest first, each marked "not ranked yet"',
          len(rows) == 2 and all(row.endswith('not ranked yet') for row in rows) and 'Invented paper 2' in rows[0] and 'Not ranked yet' in (seen.get('check: text') or ''), seen.get('check: text'))
    asked = [call for call in seen.get('check: calls') or [] if '[uid]' not in call]      # the weekly check of the kept papers may run beside it
    check('It asks PubMed twice: one search, one request for the titles', [call.split(' ')[0] for call in asked] == ['esearch.fcgi', 'esummary.fcgi'], seen.get('check: calls'))
    kept_checks = [call for call in seen.get('check: calls') or [] if '[uid]' in call]
    check('The weekly look at the kept papers is not started twice when Today is drawn twice', len(kept_checks) <= 2, kept_checks)
    check('Such a title opens as a card like any other', (seen.get('check: opened') or '').startswith('Not ranked yet Invented paper 2'), seen.get('check: opened'))
    check('After "Check PubMed now": buttons at least 44 px, nothing too wide, no count', tidy(seen.get('audit check')), seen.get('audit check'))

    # The same day, later.
    later = facts['now'] + datetime.timedelta(minutes=20)
    if local_day(later) != facts['today']:
        later = facts['now'] - datetime.timedelta(minutes=20)
    again = walker.walk('day', 'look', later)['seen']
    check('Later the same day: the same cards in the same order, seen or not (the choice is fixed for the day)', again.get('cards') == cards, (again.get('cards'), cards))
    check('Cards read earlier are remembered as seen', set(read) <= set(again.get('seen before') or []), (read, again.get('seen before')))

    # The next day.
    tomorrow = walker.walk('day', 'look', facts['now'] + datetime.timedelta(days=1))['seen']
    fresh = tomorrow.get('cards') or []
    check('The next day: at most %d cards, and none that was seen' % MOST_A_DAY, len(fresh) <= MOST_A_DAY and not set(fresh) & set(again.get('seen before') or []), (fresh, again.get('seen before')))
    check('The next day there is no welcome line', tomorrow.get('first line') is None, tomorrow.get('first line'))
    check('The next day: nothing too wide, no count of unread papers', tidy(tomorrow.get('audit')), tomorrow.get('audit'))


def card_without_pubmed(seen, name, where, crossref_has_abstract, preprint=None):
    """The open card of a paper that has no PubMed ID. It must say so in plain words and still be of use."""
    closed = seen.get(name + ': closed part') or {}
    opened = seen.get(name + ': open card') or ''
    links = seen.get(name + ': links') or []
    copied = seen.get(name + ': copied') or ''
    calls = seen.get(name + ': calls') or []
    doi = closed.get('id') or ''
    check('%s: the open card says "%s"' % (where, NO_ABSTRACT), NO_ABSTRACT in opened, opened[:300])
    check('%s: it never waits for PubMed, and never asks PubMed for an abstract' % where,
          'Fetching the abstract' not in opened and 'could not be fetched' not in opened and not any('efetch' in call for call in calls), (opened[:200], calls))
    if closed.get('known'):         # a paper the job has judged
        check('%s: it still says why it was chosen' % where, 'Why it was' in opened, opened[:400])
    check('%s: the closed card says "Not in PubMed yet"' % where, 'Not in PubMed yet' in (closed.get('source') or ''), closed.get('source'))
    if doi.startswith('10.'):
        wanted = 'https://doi.org/' + urllib.parse.quote(doi, safe="-_.!~*'()")
        check('%s: a link to its DOI' % where, any(link.get('href') == wanted for link in links), (wanted, links))
    if closed.get('preprint') if preprint is None else preprint:
        check('%s: a preprint shows its "Preprint" flag' % where, bool(closed.get('flag')), closed)
        known_server = re.match(r'10\.(1101|64898|21203|20944)/', doi)
        if known_server:
            check('%s: a link to the preprint on its own server' % where,
                  any(link.get('words', '').startswith('On ') and re.match(r'https://www\.(biorxiv|medrxiv)\.org/content/10\.|https://www\.researchsquare\.com/article/rs-\d+/v\d+$|https://www\.preprints\.org/manuscript/\d{6}\.\d+/v\d+$', link.get('href') or '') for link in links), links)
    check('%s: "Copy for an assistant" gives the title and the six set questions' % where,
          'Copy for an assistant' in opened and copied.startswith('Title: ') and 'Abstract:' in copied and '\n6. ' in copied and '\n7. ' not in copied, copied[:300])
    if crossref_has_abstract:
        check('%s: Crossref has its abstract, so the card shows it under that sentence, and says where it is from' % where,
              'Invented Crossref abstract text' in opened and 'Abstract from Crossref' in opened and opened.index(NO_ABSTRACT) < opened.index('Invented Crossref abstract text'), opened[:400])
        check('%s: the abstract from Crossref is put on the page as text: a real subscript, "p<0.05" whole, and its <img> tag does nothing' % where,
              seen.get(name + ': subscript') == '2' and 'p<0.05' in opened and '<img' in opened and seen.get(name + ': harm') == {'ran': None, 'made': 0},
              (seen.get(name + ': subscript'), seen.get(name + ': harm'), opened[:300]))
        check('%s: the copy for an assistant then holds that abstract' % where, 'Invented Crossref abstract text' in copied and 'Paste the abstract in by hand' not in copied, copied[:400])
    else:
        check('%s: with no abstract to give, the copy says to paste it in by hand' % where, 'Paste the abstract in by hand' in copied and 'Invented' not in copied, copied[:400])
    check('%s: "Full text" goes to a free copy or the DOI' % where, FULL_TEXT.match(seen.get(name + ': full text') or ''), seen.get(name + ': full text'))
    check('%s: buttons at least 44 px, nothing too wide, no "undefined"' % where, tidy(seen.get(name + ': audit')), seen.get(name + ': audit'))


def chain_week(walker, facts):
    if not facts['card_day']:
        check('The data has no card, so This week cannot be walked', True)
        return
    day = datetime.date.fromisoformat(facts['card_day'])
    monday = day - datetime.timedelta(days=day.weekday())
    seen = walker.walk('week', 'week', facts['now'], route='#week/' + monday.isoformat())['seen']
    cards = seen.get('cards') or []
    check('This week: the week\'s cards first, then a list for the focus, each field and the leading journals',
          len(cards) >= 1 and len(seen.get('lists') or []) == 8, (len(cards), seen.get('lists')))
    after = seen.get('seen after the first card stayed on screen') or []
    check('A card read on This week counts as seen, so Today will not show it again', seen.get('seen at once') == [] and cards[:1] and cards[0] in after, after)
    if seen.get('a title opens as a card and closes') is not None:
        check('On This week a title opens as a card in place, and closes again', seen.get('a title opens as a card and closes') == [True, True], seen.get('a title opens as a card and closes'))
    check('Each list ends in a link to everything found that week', ': everything found, ' in (seen.get('everything heading') or '') and (seen.get('everything rows') or 0) >= 1,
          (seen.get('everything heading'), seen.get('everything rows')))
    check('This week: buttons at least 44 px, nothing too wide, no count of unread papers', tidy(seen.get('audit')), seen.get('audit'))


def chain_back(walker, facts):
    seen = walker.walk('back', 'back', facts['now'], away='49')['seen']
    cards = seen.get('cards') or []
    check('Back after 49 days: more than an ordinary day when there is more, never over %d' % MOST_ON_RETURN,
          len(cards) <= MOST_ON_RETURN and (len(cards) > MOST_A_DAY or facts['cards_49'] <= MOST_A_DAY),
          '%d cards shown; the data has %d from those 49 days' % (len(cards), facts['cards_49']))
    since = facts['today'] - datetime.timedelta(days=49)
    if cards:
        check('It says how far back the list goes: "The best since your last visit, on %s."' % long_day(since),
              (seen.get('since') or '').startswith('The best since your last visit, on %s' % long_day(since)), seen.get('since'))
    text = seen.get('today text') or ''
    check('It never says how much was missed', not NEVER.search(text) and not re.search(r'\b\d+ (papers|cards|new)\b', text), text[:300])
    focus = [where for where in seen.get('where') or [] if where.startswith('Your focus')]
    if len(cards) == MOST_ON_RETURN:
        check('Of fifteen, about eight are from the focus; the rest come one from each field and from the leading journals', 8 <= len(focus) <= 11, seen.get('where'))
    check('The long list: buttons at least 44 px, nothing too wide, no count', tidy(seen.get('audit')), seen.get('audit'))
    check('"The best of the last 2 months" says how far back it goes and holds at most %d' % MOST_ON_RETURN,
          seen.get('span heading') == 'The best of the last 2 months' and (seen.get('span since') or '').startswith('Back to ') and (seen.get('span cards') or 0) <= MOST_ON_RETURN,
          (seen.get('span heading'), seen.get('span since'), seen.get('span cards')))
    after = walker.walk('back', 'look', facts['now'] + datetime.timedelta(days=1))['seen']
    left = after.get('cards') or []
    check('The day after: back to at most %d cards, none of them seen, with no line about an absence' % MOST_A_DAY,
          len(left) <= MOST_A_DAY and not set(left) & set(seen.get('seen') or []) and after.get('since') is None, (left, after.get('since')))
    unreached = set(cards) - set(seen.get('seen') or [])
    if len(unreached) >= MOST_A_DAY:
        check('What was not reached competes again within the usual five', bool(set(left) & unreached), (left, sorted(unreached)))


def chain_classic(walker, facts):
    seen = walker.walk('classic', 'classic', facts['now'])['seen']
    first = seen.get('first')
    check('"Not now" sends the classic to the back of its queue and shows another at once, with Undo',
          'went to the back of its queue.' in (seen.get('after Not now') or '') and 'Undo' in (seen.get('after Not now') or '') and seen.get('title after Not now') not in (None, first),
          seen.get('after Not now'))
    check('Undo brings it back', seen.get('title after Undo') == first, (seen.get('title after Undo'), first))
    check('"I know it": gone for good, and another at once', 'will not be offered again.' in (seen.get('after I know it') or '')
          and seen.get('title after I know it') not in (None, first) and (seen.get('known state') or {}).get('state') == 'known', seen.get('after I know it'))
    check('"I\u2019ve read it": "The next classic comes on Monday."', 'The next classic comes on Monday.' in (seen.get('after I have read it') or ''), seen.get('after I have read it'))
    check('A classic that was read joins Kept, as read', any(k.get('pmid') == seen.get('read pmid') and k.get('read') and k.get('classic') for k in seen.get('kept') or []), seen.get('kept'))
    check('A classic\'s title is shown without PubMed\'s full stop at its end', bool(first) and not first.endswith('.'), first)
    check('The classic panel: buttons at least 44 px, nothing too wide', tidy(seen.get('audit')), seen.get('audit'))
    memory = seen.get('memory')
    if memory:
        due = (facts['today'] + datetime.timedelta(days=7)).isoformat()
        check('One question to remember it by is set for a week later', memory.get('due') == due, (memory, due))

    monday = facts['today'] + datetime.timedelta(days=7 - facts['today'].weekday())
    if facts['today'].weekday() != 6:
        days = (monday - facts['today']).days - 1
        sunday = walker.walk('classic', 'later', facts['now'] + datetime.timedelta(days=days))['seen']
        check('On the Sunday it still says the next classic comes on Monday', 'The next classic comes on Monday.' in (sunday.get('panel') or ''), sunday.get('panel'))
    days = (monday - facts['today']).days
    on_monday = walker.walk('classic', 'later', facts['now'] + datetime.timedelta(days=days))['seen']
    check('On Monday the next classic is there, with why now', 'Why now:' in (on_monday.get('panel') or '') and 'Not now' in (on_monday.get('panel') or ''), on_monday.get('panel'))
    if memory:
        week = walker.walk('classic', 'later', facts['now'] + datetime.timedelta(days=8), open='1')['seen']
        check('Eight days after reading: one closed line, "From memory: one question on ..."', (week.get('memory line') or '').startswith('From memory: one question on '), week.get('memory line'))
        check('The question carries its mark: written by AI, with the date and the source', AI_MARK.search(week.get('question') or ''), week.get('question'))
        check('"Got it": the next question on it comes in a month', (week.get('after Got it') or '').startswith('The next question on it comes in a month.'), week.get('after Got it'))
        check('The memory question: buttons at least 44 px, nothing too wide', tidy(week.get('audit')), week.get('audit'))


def chain_late(walker, facts):
    if not facts['status_ok']:
        check('The newest run in this data failed, so the page\'s age cannot be tested with it', True)
        return
    seen = walker.walk('late-40', 'look', facts['run'] + datetime.timedelta(hours=40, minutes=1), wait='5000')['seen']
    check('Data 40 hours old: "Updated 40 hours ago."', (seen.get('status') or '').startswith('Updated 40 hours ago.'), seen.get('status'))
    check('After 36 hours the page tops itself up from PubMed, and marks those titles "not ranked yet"',
          'Straight from PubMed' in (seen.get('straight from PubMed') or '') and 'not ranked yet' in (seen.get('straight from PubMed') or ''), seen.get('straight from PubMed'))
    check('The top-up does not tell the reader that anyone is behind', not NEVER.search(seen.get('straight from PubMed') or ''), seen.get('straight from PubMed'))
    seen = walker.walk('late-100', 'look', facts['run'] + datetime.timedelta(hours=100), wait='1000')['seen']
    check('Data 4 days old: "Last updated 4 days ago. Newer papers are missing."', (seen.get('status') or '').startswith('Last updated 4 days ago. Newer papers are missing.'), seen.get('status'))


def chain_offline(walker, facts):
    seen = walker.walk('offline', 'offline', facts['now'], pubmed='down', seconds=90)['seen']
    kinds = seen.get('kinds') or {}
    if kinds.get('pubmed'):
        check('PubMed cannot be reached: an open card that has a PubMed ID says so and offers "Try again"',
              'The abstract could not be fetched.' in (seen.get('abstract') or '') and 'Try again' in (seen.get('abstract') or ''), seen.get('abstract'))
    if kinds.get('without'):
        opened = seen.get('no PubMed ID: open card') or ''
        copied = seen.get('no PubMed ID: copied') or ''
        check('Nothing can be reached: a card without a PubMed ID still opens, says there is no abstract, why it was chosen, and offers its links',
              NO_ABSTRACT in opened and 'Why it was' in opened and 'could not be fetched' not in opened and bool(seen.get('no PubMed ID: links')), opened[:300])
        check('Nothing can be reached: its "Copy for an assistant" still gives the title and six questions', copied.startswith('Title: ') and '\n6. ' in copied, copied[:200])
    if not kinds.get('pubmed') and not kinds.get('without') and seen.get('cards'):
        check('Without PubMed: a card of some kind could be opened', False, kinds)
    check('"Check PubMed now" then says, in plain words, that PubMed could not be reached', 'PubMed could not be reached.' in (seen.get('check') or ''), seen.get('check'))
    check('Without PubMed: nothing too wide, no "undefined"', tidy(seen.get('audit')), seen.get('audit'))


def chain_names(walker, facts):
    seen = walker.walk('names', 'names', facts['now'], route='#classics', seconds=150)['seen']
    screens = seen.get('screens') or []
    questions = [screen for screen in screens if screen['route'].startswith('q/')]
    shelves = [screen for screen in screens if screen['route'].startswith('shelf/')]
    guides = [screen for screen in screens if screen['route'].startswith('guide/')]
    check('Walked: Classics, %d question pages, %d shelves and %d reading guides' % (facts['questions'], facts['shelves'], len(guides)),
          len(questions) == facts['questions'] and len(shelves) == facts['shelves'] and all(screen['text'] > 200 for screen in screens),
          [(screen['route'], screen['text']) for screen in screens if screen['text'] <= 200] or (len(questions), len(shelves)))
    bare = [(screen['route'], screen['bare']) for screen in screens if screen['bare']]
    check('Every author and year these screens print is a link to PubMed that carries its PubMed ID (%d such links)' % sum(screen['links'] for screen in screens),
          not bare and sum(screen['links'] for screen in screens) > 0, bare[:6])
    doubled = [(screen['route'], screen['doubled']) for screen in screens if screen['doubled']]
    check('A name that is a link is not followed by its number a second time', not doubled, doubled[:6])
    odd = [(screen['route'], screen['odd']) for screen in screens if screen['odd']]
    check('No cell or line that reads "null", no "undefined", no name of a field in PubMed\'s own files ("CommentIn") on these screens', not odd, odd[:6])
    wide = [(screen['route'], screen['tooWide']) for screen in screens if screen['tooWide']]
    check('None of these screens is wider than the window (500 px here)', not wide, wide)
    unmarked = [screen['route'] for screen in questions if not screen['marks']]
    check('Every question page says "Written by AI on ..." over what an AI wrote', not unmarked, unmarked)
    marks = ' | '.join(seen.get('question marks') or [])
    check('A question page marks the case for each side, and the reading notes, as written by AI, with the date and the source',
          AI_MARK.search(marks) and 'were written by AI on' in marks, marks[:500])
    if seen.get('question has a table'):
        check('Its evidence table carries the same mark', marks.count('Written by AI on') >= 2 and 'A dash means' in marks, marks[:600])
    if facts['guides']:
        marks = ' | '.join(seen.get('guide marks') or [])
        check('A reading guide says who wrote it, when, and whether from the abstract or the full text',
              re.search(r'Written by AI on \d{1,2} [A-Z][a-z]+ 20\d\d from the (free full text|abstract only)\.', marks), marks[:300])


CHAINS = [('first', chain_first), ('day', chain_day), ('week', chain_week), ('back', chain_back), ('classic', chain_classic), ('late', chain_late), ('offline', chain_offline),
          ('names', chain_names)]


def main():
    parser = argparse.ArgumentParser(description='Walk the reader\'s journeys through Reading Desk in a real browser.')
    parser.add_argument('--site', default=SITE, help='the top folder of the site')
    parser.add_argument('--data', help='a data folder to show in place of the site\'s own data/')
    parser.add_argument('--chrome', help='the Chrome or Chromium program to use')
    parser.add_argument('--only', help='chains to walk, separated by commas: ' + ', '.join(name for name, _ in CHAINS))
    parser.add_argument('--loud', action='store_true', help='print what the page reported at every step')
    args = parser.parse_args()

    site = os.path.abspath(args.site)
    data = os.path.abspath(args.data) if args.data else os.path.join(site, 'data')
    only = set(part.strip() for part in args.only.split(',')) if args.only else None
    chrome = find_chrome(args.chrome)
    if not chrome:
        print('NOT RUN  No Chrome or Chromium was found, so the journeys were not walked.')
        print('         Install one, or name it:  CHROME=/path/to/chrome python3 tests/browser/journeys_test.py')
        return 2
    if not os.path.exists(os.path.join(site, 'index.html')):
        print('NOT RUN  There is no index.html in %s.' % site)
        return 2
    if not os.path.exists(os.path.join(data, 'status.js')):
        print('NOT RUN  There is no data to show: %s has no status.js. Name a data folder with --data.' % data)
        return 2

    started = time.time()
    status = read_data(os.path.join(data, 'status.js'))
    run = datetime.datetime.strptime(status['run'], '%Y-%m-%dT%H:%M:%SZ')
    now = run + datetime.timedelta(hours=3)
    today = local_day(now)
    lines = [line for line in log_lines(data) if not line.get('merged_into')]
    carded = sorted((line for line in lines if line.get('card') and line.get('pmid')), key=lambda line: line['day'])
    uncarded = sorted((line for line in lines if not line.get('card') and not line.get('x') and line.get('pmid')), key=lambda line: line['day'])
    week_ago = (today - datetime.timedelta(days=6)).isoformat()
    long_ago = (today - datetime.timedelta(days=49)).isoformat()
    word = ''
    if carded:
        plain = re.sub(r'<[^>]{1,12}>', ' ', carded[-1].get('t', ''))
        long_words = [w for w in re.findall(r'[A-Za-z]{7,}', plain)]
        word = long_words[0].lower() if long_words else ''
    facts = {
        'run': run, 'now': now, 'today': today,
        'status_ok': status.get('ok') is True, 'checked': status.get('checked', 0),
        'recent_cards': sum(1 for line in lines if line.get('card') and line['day'] >= week_ago),
        'cards_49': sum(1 for line in lines if line.get('card') and line['day'] >= long_ago),
        'carded': carded[-1]['pmid'] if carded else '', 'uncarded': uncarded[-1]['pmid'] if uncarded else '', 'word': word,
        'card_day': carded[-1]['day'] if carded else '',
    }
    classics = read_data(os.path.join(data, 'classics.js')) if os.path.exists(os.path.join(data, 'classics.js')) else {}
    facts['shelves'] = len(classics.get('shelves') or {})
    facts['guides'] = sum(1 for work in classics.get('works') or [] if work.get('guide'))
    facts['questions'] = len(read_data(os.path.join(data, 'questions.js'))) if os.path.exists(os.path.join(data, 'questions.js')) else 0

    # The page under test: the real index.html, with the driver added after the page's own scripts.
    folder = tempfile.mkdtemp(prefix='reading-desk-journeys-')
    profiles = tempfile.mkdtemp(prefix='reading-desk-chrome-')
    listener = Listener()
    try:
        for name in ('js', 'css'):
            shutil.copytree(os.path.join(site, name), os.path.join(folder, name))
        try:
            os.symlink(data, os.path.join(folder, 'data'))
        except OSError:
            shutil.copytree(data, os.path.join(folder, 'data'))
        shutil.copy(os.path.join(HERE, DRIVER), os.path.join(folder, DRIVER))
        with open(os.path.join(site, 'index.html'), encoding='utf-8') as handle:
            page = handle.read()
        if '</body>' not in page:
            print('FAIL  index.html has no </body>, so the driver could not be added.')
            return 1
        with open(os.path.join(folder, 'journeys.html'), 'w', encoding='utf-8') as handle:
            handle.write(page.replace('</body>', '<script src="%s"></script>\n</body>' % DRIVER))

        print('Reading Desk: the reader\'s journeys, in %s' % os.path.basename(chrome))
        print('data: %s; the clock is set to %s (three hours after its newest run)' % (data, stamp(now)))
        print()
        walker = Walker(chrome, folder, listener, profiles, args.loud)
        threads = []
        for name, chain in CHAINS:
            if only and name not in only:
                continue

            def work(name=name, chain=chain):
                try:
                    chain(walker, facts)
                except Exception as problem:       # a fault in the test itself must show as a failure, not vanish in a thread
                    check('the chain "%s" ran to its end' % name, False, '%s: %s' % (type(problem).__name__, problem))

            thread = threading.Thread(target=work)
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()
    finally:
        listener.close()
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(profiles, ignore_errors=True)

    failed = RESULTS.count(False)
    print()
    print('Not walked here: a real phone, Safari and Firefox, the private backup (tests/browser/backup_test.py does that),')
    print('and PubMed itself: every answer from PubMed in this test is invented inside the page.')
    print()
    print('%s  %d checks passed, %d failed, in %d seconds' % ('FAIL' if failed else 'PASS', len(RESULTS) - failed, failed, time.time() - started))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.exit(main())
