"""Tests of job/lib/upkeep.py: the work that is not daily.

Offline. PubMed and Crossref are played by the class World below, which answers in the form of the
saved replies in tests/fixtures/upkeep/ (their abstract text is invented). The papers the tests
invent carry PubMed IDs from 99000001 up and DOIs under 10.5555, which belong to no real paper.

Run it alone with:   python3 tests/test_upkeep.py
"""
import copy
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, 'fixtures', 'upkeep')
if os.path.join(ROOT, 'job') not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, 'job'))

from lib import upkeep                                   # noqa: E402
from lib.net import Deadline, Net, SourceError           # noqa: E402
from lib.store import Store                              # noqa: E402

CANARY = '16541076'          # retracted; in every request of the weekly check
REPLACED = '25054836'        # a classic that was retracted and replaced
CORRECTED = '19005196'       # a classic with a correction
PLAIN = '15748841'           # a classic with no notice
WORDS = ('hasretractionin', 'retracted publication', 'hasexpressionofconcernin', 'hasretractedandrepublishedin',
         'hascorrectedrepublishedin', 'haserratumin')

SETTINGS = {
    'site': {'name': 'Reading Desk'},
    'searches': [
        {'id': 'focus', 'label': 'Your focus', 'query': 'compulsi*[tw] OR OCD[tw]',
         'known_papers': ['99000901', '99000902', '99000903']},
        {'id': 'ephys', 'label': 'Electrophysiology', 'query': 'oscillat*[tw]', 'known_papers': ['99000904']}],
    'journal_watch': {
        'address': 'https://api.crossref.org/works', 'meeting_threshold': 40,
        'front_matter': r'^(?:editorial board|table of contents)\b',
        'core': [{'name': 'Journal of Steady Things', 'issns': ['1111-1111']},
                 {'name': 'Journal of Vanishing Things', 'issns': ['2222-2222', '3333-333X']}]},
    'group_order': ['focus', 'ephys', 'neuromod', 'leading'],
    'groups': {'focus': {'label': 'Your focus'}, 'ephys': {'label': 'Electrophysiology'},
               'neuromod': {'label': 'Neuromodulation'}, 'leading': {'label': 'From the leading journals'}},
    'known_retraction': CANARY,
    'limits': {'requests_a_run': 100},
}


def read(name):
    with open(os.path.join(FIXTURES, name), 'rb') as handle:
        return handle.read()


def real_classics():
    """The three classics the tests use, as the frozen reading index lists them (nothing is retyped here).
    It is tests/fixtures/reading.json, not job/reading.json, so that bringing the classics up to date
    cannot break these tests."""
    with open(os.path.join(HERE, 'fixtures', 'reading.json'), encoding='utf-8') as handle:
        listed = json.load(handle)['classics']
    found = [work for work in listed if work.get('pmid') in (REPLACED, CORRECTED, PLAIN)]
    assert len(found) == 3, 'tests/fixtures/reading.json does not list the three classics these tests use'
    return found


def reading():
    return {'classics': real_classics(), 'questions': [
        {'id': 'Q1', 'question': 'A question with a table', 'phrase': 'depress', 'pmids': [PLAIN, '99000950'], 'has_table': True},
        {'id': 'Q2', 'question': 'Another question with a table', 'phrase': 'capsulotomy', 'pmids': [REPLACED, CORRECTED], 'has_table': True},
        {'id': 'Q3', 'question': 'A question without a table', 'phrase': 'habit', 'pmids': [PLAIN, CORRECTED], 'has_table': False}]}


class World(object):
    """A pretend PubMed and Crossref. Each answer has the form of the real service's reply."""

    def __init__(self):
        self.notices = {CANARY: set(['hasretractionin', 'retracted publication']),
                        REPLACED: set(['hasretractedandrepublishedin']), CORRECTED: set(['haserratumin'])}
        self.dead_words = set()      # search words PubMed has "forgotten": dropped and named in errorlist
        self.papers = {}             # PubMed ID -> what efetch returns for an invented paper
        self.still_found = None      # known papers a search still returns (None: all of them)
        self.lists = {}              # DOI -> the DOIs it cites; None = Crossref knows the paper but has no list
        self.registered = {}         # ISSN -> [(DOI, title, day registered at Crossref)]
        self.held = {}               # ISSN -> [the day PubMed created each record]
        self.asked = []              # (source, address, params) of every request that reached this world
        self.saved = {}
        for node in ET.fromstring(read('efetch_notices.xml')):
            self.saved[node.find('MedlineCitation/PMID').text] = ET.tostring(node)

    def paper(self, pmid, title='An invented paper', year=2026, entrez='2026-06-01', journal='J Invent', last='Testa',
              pubtypes=('Journal Article',), notices=()):
        self.papers[pmid] = {'title': title, 'year': year, 'entrez': entrez, 'journal': journal, 'last': last,
                             'doi': '10.5555/cited.%s' % pmid, 'pubtypes': list(pubtypes), 'notices': list(notices)}
        return self.papers[pmid]['doi']

    # ---- PubMed
    def esearch(self, params):
        term = params['term']
        first = params.get('mindate', '').replace('/', '-')
        last = params.get('maxdate', '').replace('/', '-')
        uids = re.findall(r'(\d+)\[uid\]', term)
        dropped = sorted(word for word in self.dead_words if word in term)
        if 'hasretractionin' in term or 'haserratumin' in term:
            words = set(word for word in WORDS if word in term and word not in self.dead_words)
            ids = [pmid for pmid in uids if self.notices.get(pmid, set()) & words]
        elif '[is]' in term:
            issns = re.findall(r'"([\dXx-]+)"\[is\]', term)
            count = sum(1 for issn in issns for day in self.held.get(issn, []) if first <= day <= last)
            ids = [str(98000000 + n) for n in range(count)]
        elif '[aid]' in term or first:
            dois = set(re.findall(r'"([^"]+)"\[aid\]', term))
            ids = [pmid for pmid, paper in sorted(self.papers.items())
                   if (paper['doi'] in dois or pmid in uids) and (not first or first <= paper['entrez'] <= last)]
        else:
            ids = [pmid for pmid in uids if self.still_found is None or pmid in self.still_found]
        result = {'count': str(len(ids)), 'retmax': str(len(ids)), 'retstart': '0', 'idlist': ids,
                  'translationset': [], 'querytranslation': term}
        if dropped:
            result['errorlist'] = {'phrasesnotfound': dropped, 'fieldsnotfound': []}
        return json.dumps({'header': {'type': 'esearch', 'version': '0.3'}, 'esearchresult': result}).encode('ascii')

    def efetch(self, params):
        parts = []
        for pmid in params['id'].split(','):
            if pmid in self.saved:
                parts.append(self.saved[pmid])
            elif pmid in self.papers:
                parts.append(self.article(pmid))
        return b'<?xml version="1.0" ?>\n<PubmedArticleSet>' + b''.join(parts) + b'</PubmedArticleSet>'

    def article(self, pmid):
        paper = self.papers[pmid]
        node = ET.Element('PubmedArticle')
        citation = ET.SubElement(node, 'MedlineCitation')
        ET.SubElement(citation, 'PMID').text = pmid
        article = ET.SubElement(citation, 'Article')
        journal = ET.SubElement(article, 'Journal')
        ET.SubElement(ET.SubElement(ET.SubElement(journal, 'JournalIssue'), 'PubDate'), 'Year').text = str(paper['year'])
        ET.SubElement(journal, 'ISOAbbreviation').text = paper['journal']
        ET.SubElement(article, 'ArticleTitle').text = paper['title']
        ET.SubElement(ET.SubElement(ET.SubElement(article, 'AuthorList'), 'Author'), 'LastName').text = paper['last']
        types = ET.SubElement(article, 'PublicationTypeList')
        for kind in paper['pubtypes']:
            ET.SubElement(types, 'PublicationType').text = kind
        links = ET.SubElement(citation, 'CommentsCorrectionsList')
        for kind, source in paper['notices']:
            link = ET.SubElement(links, 'CommentsCorrections', {'RefType': kind})
            ET.SubElement(link, 'RefSource').text = source
        data = ET.SubElement(node, 'PubmedData')
        date = ET.SubElement(ET.SubElement(data, 'History'), 'PubMedPubDate', {'PubStatus': 'entrez'})
        for tag, text in zip(('Year', 'Month', 'Day'), paper['entrez'].split('-')):
            ET.SubElement(date, tag).text = text
        ids = ET.SubElement(data, 'ArticleIdList')
        ET.SubElement(ids, 'ArticleId', {'IdType': 'pubmed'}).text = pmid
        ET.SubElement(ids, 'ArticleId', {'IdType': 'doi'}).text = paper['doi']
        return ET.tostring(node)

    # ---- Crossref
    def crossref(self, url, params):
        if params.get('filter'):
            parts = params['filter'].split(',')
            issns = [part[5:] for part in parts if part.startswith('issn:')]
            first = [part.split(':', 1)[1] for part in parts if part.startswith('from-created-date:')][0]
            last = [part.split(':', 1)[1] for part in parts if part.startswith('until-created-date:')][0]
            items = []
            for issn in issns:
                for doi, title, day in self.registered.get(issn, []):
                    if first <= day <= last:
                        items.append({'DOI': doi, 'title': [title],
                                      'created': {'date-parts': [[int(part) for part in day.split('-')]]}})
            message = {'total-results': len(items), 'items': items, 'items-per-page': 1000, 'next-cursor': 'more'}
            return json.dumps({'status': 'ok', 'message-type': 'work-list', 'message': message}).encode('ascii')
        doi = urllib.parse.unquote(url.split('/works/', 1)[1])
        if doi not in self.lists:
            raise SourceError('crossref', 'Crossref does not know this paper', status=404)
        message = {'DOI': doi, 'title': ['A title']}
        if self.lists[doi] is not None:
            message['reference'] = [{'key': 'ref%d' % n, 'DOI': cited} for n, cited in enumerate(self.lists[doi])]
        return json.dumps({'status': 'ok', 'message-type': 'work', 'message': message}).encode('ascii')


class PretendNet(Net):
    """The job's own door to the internet, with the internet replaced by a World."""

    def __init__(self, world, breaks=None, offline=False):
        Net.__init__(self, breaks=breaks, offline=offline)
        self.world = world

    def _fetch(self, source, url, params, post, deadline):
        self.world.asked.append((source, url, dict(params)))
        if source == 'pubmed' and 'esearch' in url:
            return self.world.esearch(params)
        if source == 'pubmed' and 'efetch' in url:
            return self.world.efetch(params)
        if source == 'crossref':
            return self.world.crossref(url, params)
        raise SourceError(source, 'the pretend internet has no such place')


class Ctx(object):
    """What refresh.py hands to every part, cut down to what upkeep uses."""

    def __init__(self, root, world, now='2026-12-30T07:00:00Z'):
        self.root = root
        self.world = world
        self.settings = copy.deepcopy(SETTINGS)
        self.reading = reading()
        self.breaks, self.offline = {}, False       # how the next runs are to be broken, if at all
        self.net = PretendNet(world)
        self.store = Store(root)
        self.state, self.status, self.living, self.cited, self.logs = {}, {}, {}, {}, []
        self.at(now)

    def at(self, stamp):
        self.now = datetime.datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
        self.today = stamp[:10]

    def log(self, text):
        self.logs.append(text)

    def deadline(self, seconds):
        return Deadline(seconds)

    def run(self, stamp, ok=True, sources=None):
        """One run of the job as far as upkeep is concerned: a fresh status, upkeep, then the files."""
        self.at(stamp)
        before = self.store.read_status() or {}
        self.net = PretendNet(self.world, self.breaks, self.offline)      # a new run, a new door
        self.status = {'run': stamp, 'ok': ok, 'cause': '' if ok else 'The focus search failed.',
                       'last_ok': stamp if ok else before.get('last_ok', ''),
                       'sources': copy.deepcopy(sources if sources is not None else before.get('sources') or {}),
                       'notices': list(before.get('notices') or [])}
        upkeep.run(self)
        self.store.write_living(self.living)
        self.store.write_status(self.status)

    def issue(self, stamp=None):
        """`refresh.py issue`."""
        if stamp:
            self.at(stamp)
        self.status = self.store.read_status() or {}
        return upkeep.issue_text(self)

    def alarm(self, stamp):
        self.at(stamp)
        return upkeep.alarm_text(self)


def searches(world, word):
    """The PubMed searches asked so far that hold this word."""
    return [params['term'] for source, url, params in world.asked if 'esearch' in url and word in params.get('term', '')]


def lists_asked(world, since=0):
    """The addresses of the reference lists Crossref was asked for."""
    return [url for source, url, params in world.asked[since:] if '/works/' in url]


def line(number, group='focus', pmid=True, **more):
    """One invented paper line of the log, with a card unless card=None is passed."""
    out = {'id': '10.5555/paper.%d' % number, 'pmid': str(99000000 + number) if pmid else '',
           't': 'Invented paper %d' % number, 'fa': 'Testa', 'la': 'Prova', 'j': 'J Invent', 'd': '2026-12-20',
           'src': 'pubmed', 'by': [group], 'g': {group: 5.0}, 'card': group, 'm': 1.0, 'why': 'A test line.'}
    out.update(more)
    if out.get('card') is None:
        out.pop('card')
        out.pop('m')
    return out


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='upkeep-test-')
        self.world = World()
        self.ctx = Ctx(self.root, self.world)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def memory(self):
        return self.ctx.state['upkeep']

    def pieces_that_failed(self):
        return sorted(name for name, how in self.memory()['pieces'].items() if not how['ok'])


class WhatIsDue(Case):
    def test_the_first_run_on_a_nearly_empty_log_does_each_piece_once(self):
        self.ctx.store.append('2026-12-29', {}, [line(1)])
        self.world.lists['10.5555/paper.1'] = []
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.pieces_that_failed(), [], 'a piece failed on the first run: %s' % self.ctx.logs)
        due = self.memory()['due']
        self.assertEqual(due['retractions'], '2027-01-06', 'the weekly check is due a week later')
        self.assertEqual(due['builds_on'], '2027-01-01', 'monthly work is due on the first of next month')
        self.assertEqual(due['missed'], '2027-01-01', 'quarterly work is due on the first day of the next quarter')
        self.assertEqual(due['yearly'], '2027-01-01', 'the yearly check waits for 1 January')
        self.assertNotIn('yearly', self.memory(), 'the yearly check must not run before 1 January')
        self.assertTrue(self.ctx.status['sources']['retractions']['ok'])
        for key in ('questions', 'builds_on_now', 'may_have_missed', 'journals_dropped'):
            self.assertIn(key, self.ctx.living)

    def test_a_second_run_on_the_same_day_changes_nothing(self):
        self.ctx.store.append('2026-12-29', {}, [line(1)])
        self.world.lists['10.5555/paper.1'] = []
        self.ctx.run('2026-12-30T07:00:00Z')
        state, living = copy.deepcopy(self.ctx.state), copy.deepcopy(self.ctx.living)
        with open(os.path.join(self.root, 'data', 'days', '2026-12-29.js')) as handle:
            day_file = handle.read()
        asked = len(self.world.asked)
        self.ctx.run('2026-12-30T15:00:00Z')
        self.assertEqual(self.ctx.state, state, 'the job\'s memory changed on a second run of the same day')
        self.assertEqual(self.ctx.living, living)
        with open(os.path.join(self.root, 'data', 'days', '2026-12-29.js')) as handle:
            self.assertEqual(handle.read(), day_file)
        self.assertEqual(len(self.world.asked), asked, 'the second run asked PubMed or Crossref again')

    def test_work_is_done_in_the_first_run_on_or_after_its_due_day(self):
        self.ctx.run('2026-12-30T07:00:00Z')
        self.ctx.run('2027-01-05T07:00:00Z')
        self.assertEqual(len(searches(self.world, 'hasretractionin')), 2, 'the weekly check ran again before it was due')
        self.ctx.run('2027-01-08T07:00:00Z')         # no run on the 6th or 7th: the 8th is the first on or after
        self.assertEqual(len(searches(self.world, 'hasretractionin')), 4)
        self.assertEqual(self.memory()['due']['retractions'], '2027-01-15')

    def test_a_year_without_runs_leaves_no_backlog(self):
        self.ctx.store.append('2026-12-29', {}, [line(1)])
        self.ctx.run('2026-12-30T07:00:00Z')
        self.ctx.issue()
        before = len(searches(self.world, 'hasretractionin'))
        self.ctx.run('2027-12-30T07:00:00Z')
        self.assertEqual(self.pieces_that_failed(), [])
        self.assertEqual(len(searches(self.world, 'hasretractionin')) - before, 2, 'one weekly check, not fifty-two')
        self.assertEqual(self.memory()['issue']['week'], '2027-12-20', 'one issue, for the latest finished week')
        self.assertEqual(self.memory()['yearly']['year'], 2027, 'the yearly check that was due on 1 January is made up once')
        text = self.ctx.issue()
        self.assertTrue(text.startswith('Reading Desk: week of 20 December 2027\n'))

    def test_one_piece_that_fails_does_not_stop_the_others(self):
        self.ctx.store.append('2026-12-29', {}, [line(1)])
        self.ctx.breaks = {'crossref': 'down'}
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.pieces_that_failed(), ['journals', 'old_references', 'references'])
        self.assertTrue(self.ctx.status['sources']['retractions']['ok'], 'the retraction check must still run')
        self.assertEqual(self.memory()['issue']['week'], '2026-12-21', 'the week\'s note must still be made')
        self.assertEqual(self.memory()['due']['journals'], '2026-12-31', 'a failed piece is tried again the next day')

    def test_a_fault_in_the_code_of_one_piece_stays_inside_it(self):
        def broken(ctx, state, limit):
            raise TypeError('a fault planted by the test')
        pieces = upkeep.PIECES
        upkeep.PIECES = tuple((n, r, s, net, broken if n == 'questions' else f) for n, r, s, net, f in pieces)
        try:
            self.ctx.run('2026-12-30T07:00:00Z')
        finally:
            upkeep.PIECES = pieces
        self.assertEqual(self.pieces_that_failed(), ['questions'])
        self.assertIn('a fault planted by the test', ' '.join(self.ctx.logs))

    def test_a_run_with_no_time_left_leaves_everything_due_and_breaks_nothing(self):
        self.ctx.store.append('2026-12-22', {}, [line(1)])
        self.ctx.settings['upkeep'] = {'seconds': 0}
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.world.asked, [])
        self.assertEqual(self.pieces_that_failed(), [])
        self.assertEqual(self.memory()['due']['retractions'], '2026-12-30')
        self.assertIn('no time left', ' '.join(self.ctx.logs))
        self.assertFalse(self.ctx.status['sources']['retractions']['ok'], 'a check that was not made must not read as made')
        text = self.ctx.issue()
        self.assertTrue(text.startswith('Reading Desk: week of 21 December 2026\n'), 'the issue does not depend on that run')
        self.assertIn('Invented paper 1', text)
        del self.ctx.settings['upkeep']
        self.ctx.run('2026-12-30T15:00:00Z')
        self.assertTrue(self.ctx.status['sources']['retractions']['ok'])
        self.assertEqual(self.ctx.issue(), '', 'the issue was given out twice')

    def test_a_replay_without_network_leaves_the_network_pieces_for_later(self):
        self.ctx.store.append('2026-12-29', {}, [line(1, qs=['Q3'])])
        self.ctx.offline = True
        self.ctx.run('2026-12-30T12:00:00Z')
        self.assertEqual(self.world.asked, [])
        self.assertEqual(self.pieces_that_failed(), [])
        self.assertEqual(self.ctx.living['questions']['Q3']['newest'], ['10.5555/paper.1'])
        self.assertEqual(self.memory()['due']['retractions'], '2026-12-30', 'the check stays due for the first real run')
        self.assertNotIn('since', self.memory())
        self.ctx.run('2027-01-01T12:00:00Z')
        self.assertEqual(self.memory()['due']['yearly'], '2028-01-01', 'a replayed year needs no yearly check')
        self.assertNotIn('yearly', self.memory())


class Retractions(Case):
    def cards(self):
        self.world.notices['99000002'] = set(['hasretractionin', 'retracted publication'])
        self.world.paper('99000002', pubtypes=('Journal Article', 'Retracted Publication'),
                         notices=[('RetractionIn', 'J Invent. 2026 Dec;1(2):3. doi: 10.5555/notice.2.')])
        self.world.notices['99000003'] = set(['haserratumin'])
        self.world.paper('99000003', notices=[('ErratumIn', 'J Invent. 2026 Dec;1(2):9. doi: 10.5555/notice.3.')])
        self.world.paper('99000004')
        self.ctx.store.append('2026-12-22', {}, [
            line(2, q={'k': 'Result', 's': 'An invented sentence.'}),
            line(3, flag='Corrected: see J Invent. 2026 Dec;1(2):9'),
            line(4), line(5, group='ephys')])

    def test_the_first_check_records_old_notices_without_announcing_them(self):
        self.cards()
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.status['notices'], [], 'the first check announced an old notice')
        recorded = self.memory()['notices']
        self.assertEqual(recorded[REPLACED], 'p')
        self.assertEqual(recorded[CORRECTED], 'c')
        self.assertEqual(recorded['99000002'], 'r')
        self.assertEqual(recorded['99000003'], 'c')
        retracted = self.ctx.store.find('10.5555/paper.2')
        self.assertEqual(retracted['flag'], 'Retracted', 'a retracted card must be marked, announced or not')
        self.assertNotIn('q', retracted, 'a retracted paper must lose its quoted result')
        self.assertEqual(self.ctx.store.find('10.5555/paper.3')['flag'], 'Corrected: see J Invent. 2026 Dec;1(2):9')
        self.assertNotIn('flag', self.ctx.store.find('10.5555/paper.4'))

    def test_a_new_notice_becomes_a_flag_and_an_announcement_once(self):
        self.cards()
        self.ctx.run('2026-12-30T07:00:00Z')
        self.world.notices['99000004'] = set(['hasretractionin', 'retracted publication'])
        self.world.papers['99000004']['notices'] = [('RetractionIn', 'J Invent. 2027 Jan;2(1):1. doi: 10.5555/notice.4.')]
        self.world.notices[PLAIN] = set(['hasexpressionofconcernin'])
        self.world.paper(PLAIN, notices=[('ExpressionOfConcernIn', 'Neuron. 2027 Jan;1(1):1.')])
        self.ctx.run('2027-01-06T07:00:00Z')
        notices = self.ctx.status['notices']
        self.assertEqual(sorted((n['kind'], n['pmid']) for n in notices), [('concern', PLAIN), ('retracted', '99000004')])
        for notice in notices:
            self.assertEqual(sorted(notice), ['kind', 'label', 'nct', 'pmid', 'since', 'text'])
            self.assertEqual(notice['since'], '2027-01-06')
        by_pmid = dict((n['pmid'], n) for n in notices)
        self.assertEqual(by_pmid['99000004']['text'],
                         'Testa 2026 (J Invent) has been retracted (notice: J Invent. 2027 Jan;2(1):1).')
        self.assertIn('expression of concern', by_pmid[PLAIN]['text'])
        self.assertEqual(by_pmid[PLAIN]['label'], [w['label'] for w in real_classics() if w['pmid'] == PLAIN][0])
        self.assertEqual(self.ctx.store.find('10.5555/paper.4')['flag'], 'Retracted')
        with open(os.path.join(self.root, 'data', 'days', '2027-01-06.js')) as handle:
            self.assertIn('{"id":"10.5555/paper.4","set":{"flag":"Retracted"}}', handle.read(),
                          'the new flag must be a change line in the file of the day it was found')
        self.ctx.run('2027-01-13T07:00:00Z')
        self.assertEqual(len(self.ctx.status['notices']), 2, 'a notice was announced twice')

    def test_a_paper_that_is_retracted_and_replaced_is_caught(self):
        self.world.notices.pop(REPLACED)
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertNotIn(REPLACED, self.memory()['notices'])
        self.world.notices[REPLACED] = set(['hasretractedandrepublishedin'])      # the usual search words miss this kind
        self.ctx.run('2027-01-06T07:00:00Z')
        for term in searches(self.world, 'hasretractionin')[:1]:
            self.assertIn('hasretractedandrepublishedin', term)
            self.assertIn('hascorrectedrepublishedin', term)
        notice = [n for n in self.ctx.status['notices'] if n['pmid'] == REPLACED][0]
        self.assertEqual(notice['kind'], 'replaced')
        self.assertIn('retracted and replaced', notice['text'])
        self.assertIn('JAMA Psychiatry. 2015 Dec;72(12):1258', notice['text'])
        self.assertIn('PubMed may still show the abstract of the old one', notice['text'])

    def test_an_expression_of_concern_that_turns_into_a_retraction_is_announced_again(self):
        self.cards()
        self.world.notices['99000004'] = set(['hasexpressionofconcernin'])
        self.world.papers['99000004']['notices'] = [('ExpressionOfConcernIn', 'J Invent. 2026 Nov;1(1):1.')]
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.store.find('10.5555/paper.4')['flag'], 'Expression of concern')
        self.world.notices['99000004'].add('hasretractionin')
        self.world.papers['99000004']['notices'].append(('RetractionIn', 'J Invent. 2027 Jan;2(1):1.'))
        self.ctx.run('2027-01-06T07:00:00Z')
        self.assertEqual([(n['kind'], n['pmid']) for n in self.ctx.status['notices']], [('retracted', '99000004')])
        self.assertEqual(self.ctx.store.find('10.5555/paper.4')['flag'], 'Retracted')

    def test_the_known_retraction_is_in_every_request_and_must_come_back(self):
        self.cards()
        self.ctx.run('2026-12-30T07:00:00Z')
        terms = searches(self.world, 'hasretractionin')
        self.assertEqual(len(terms), 2)
        for term in terms:
            self.assertIn('%s[uid]' % CANARY, term)
        self.assertIn('haserratumin', terms[1])
        self.world.notices.pop(CANARY)               # PubMed stops returning the known retraction
        self.world.notices['99000004'] = set(['hasretractionin'])
        self.ctx.run('2027-01-06T07:00:00Z')
        line_ = self.ctx.status['sources']['retractions']
        self.assertFalse(line_['ok'])
        self.assertIn(CANARY, line_['why'])
        self.assertEqual(line_['incomplete_since'], '2027-01-06')
        self.assertEqual(line_['last_ok'], '2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.status['notices'], [], 'a broken check announced something')
        self.assertNotIn('99000004', self.memory()['notices'], 'a broken check recorded something')
        self.assertNotIn('flag', self.ctx.store.find('10.5555/paper.4'))
        self.assertEqual(self.memory()['due']['retractions'], '2027-01-07')
        self.world.notices[CANARY] = set(['hasretractionin'])
        self.ctx.run('2027-01-07T07:00:00Z')
        self.assertTrue(self.ctx.status['sources']['retractions']['ok'])
        self.assertIsNone(self.ctx.status['sources']['retractions']['incomplete_since'])
        self.assertEqual([n['pmid'] for n in self.ctx.status['notices']], ['99000004'])

    def test_a_search_word_that_pubmed_has_dropped_breaks_the_check(self):
        self.world.dead_words.add('hasretractedandrepublishedin')
        self.ctx.run('2026-12-30T07:00:00Z')
        line_ = self.ctx.status['sources']['retractions']
        self.assertFalse(line_['ok'])
        self.assertIn('hasretractedandrepublishedin', line_['why'])
        self.assertEqual(self.memory().get('notices', {}), {})

    def test_an_empty_reply_and_an_error_page_are_not_trusted(self):
        for mode in ('empty', 'errorpage', 'down'):
            self.ctx.breaks = {'pubmed': mode}
            self.ctx.run('2026-12-30T07:00:00Z')
            self.assertFalse(self.ctx.status['sources']['retractions']['ok'], mode)
            self.assertEqual(self.ctx.status['notices'], [], mode)
            self.memory()['due']['retractions'] = '2026-12-30'

    def test_five_hundred_papers_a_request(self):
        for start in range(0, 1200, 100):
            day = '2026-%02d-15' % (1 + start // 100)
            self.ctx.store.append(day, {}, [line(1000 + start + n) for n in range(100)])
        self.ctx.run('2026-12-30T07:00:00Z')
        terms = searches(self.world, 'hasretractionin')
        self.assertEqual(len(terms), 6, '1,203 papers need three requests for each of the two searches')
        asked = set()
        for term in terms:
            uids = re.findall(r'(\d+)\[uid\]', term)
            self.assertLessEqual(len(uids), 501)
            self.assertIn(CANARY, uids)
            asked.update(uids)
        self.assertEqual(len(asked), 1204)

    def test_only_cards_of_the_last_two_years_and_the_classics_are_watched(self):
        self.ctx.store.append('2024-06-01', {}, [line(1)])
        self.ctx.store.append('2026-06-01', {}, [line(2), line(3, card=None)])
        self.ctx.run('2026-12-30T07:00:00Z')
        asked = set(re.findall(r'(\d+)\[uid\]', ' '.join(searches(self.world, 'hasretractionin'))))
        self.assertEqual(asked, set([CANARY, REPLACED, CORRECTED, PLAIN, '99000002']))

    def test_the_saved_replies_from_pubmed_are_read_as_expected(self):
        class Saved(Net):
            def _fetch(self, source, url, params, post, deadline):
                return read(self.reply)
        self.ctx.net = Saved()
        limit = Deadline(30)
        self.ctx.net.reply = 'esearch_serious.json'
        self.assertEqual(upkeep._flagged(self.ctx, limit, [REPLACED, CORRECTED, PLAIN], CANARY, upkeep.SERIOUS), set([REPLACED]))
        self.ctx.net.reply = 'esearch_errata.json'
        self.assertEqual(upkeep._flagged(self.ctx, limit, [REPLACED, CORRECTED, PLAIN], CANARY, upkeep.ERRATA), set([CORRECTED]))
        self.ctx.net.reply = 'esearch_word_dropped.json'
        with self.assertRaises(upkeep._Broken):
            upkeep._flagged(self.ctx, limit, [REPLACED, CORRECTED, PLAIN], CANARY, upkeep.ERRATA)
        self.ctx.net.reply = 'esearch_dois.json'          # a sound reply that does not hold the known retraction
        with self.assertRaises(upkeep._Broken):
            upkeep._flagged(self.ctx, limit, [REPLACED, CORRECTED, PLAIN], CANARY, upkeep.SERIOUS)
        self.ctx.net.reply = 'efetch_notices.xml'
        records = upkeep._records(self.ctx, [REPLACED, CANARY, CORRECTED])
        self.assertEqual(upkeep._kinds(records[REPLACED]), [('replaced', 'JAMA Psychiatry. 2015 Dec;72(12):1258')])
        self.assertEqual(upkeep._kinds(records[CANARY])[0][0], 'retracted')
        self.assertEqual([kind for kind, where in upkeep._kinds(records[CORRECTED])], ['corrected'])
        for record in records.values():
            for part in record['abstract']:
                self.assertIn('Invented text', part['text'], 'a saved reply holds real abstract text')


class ReferenceLists(Case):
    def test_a_focus_card_gets_its_classics_and_the_recent_works_it_cites(self):
        recent = self.world.paper('99000101', entrez='2025-03-01')
        old = self.world.paper('99000102', entrez='2015-03-01')
        own = self.world.paper('99000001')
        classic = [w['doi'] for w in real_classics() if w['pmid'] == PLAIN][0]
        self.world.papers['99000001']['doi'] = '10.5555/paper.1'
        self.world.lists['10.5555/paper.1'] = [recent, old, classic, '10.5555/not.in.pubmed', own,
                                               '10.1002/(sici)1096-9861(19960722)371:2<179::aid-cne1>3.0.co;2-#']
        self.world.lists['10.5555/paper.2'] = [recent]
        self.ctx.store.append('2026-12-29', {}, [line(1), line(2, group='ephys')])
        self.ctx.run('2026-12-30T07:00:00Z')
        focus = self.ctx.store.find('10.5555/paper.1')
        self.assertEqual(focus['cites'], ['99000101'], 'only works PubMed listed in the last five years, never the card itself')
        self.assertEqual(focus['cl'], [PLAIN])
        self.assertEqual(focus['on'][0]['pmid'], PLAIN)
        other = self.ctx.store.find('10.5555/paper.2')
        self.assertEqual(other['cl'], [], 'an empty "cl" says that the list has been read')
        self.assertNotIn('cites', other, 'recent works are counted for focus cards only')
        lookups = searches(self.world, '[aid]')
        self.assertEqual(len(lookups), 1)
        self.assertIn('99000001[uid]', lookups[0], 'the card itself must be in the search, to prove the reply')
        self.assertNotIn('sici', lookups[0], 'a DOI with odd characters must not go into a search')

    def test_a_list_the_job_read_in_this_run_is_not_asked_for_again(self):
        recent = self.world.paper('99000101', entrez='2025-03-01')
        self.world.paper('99000001')
        self.ctx.store.append('2026-12-30', {}, [line(1, cl=[], d='2026-12-30')])
        self.ctx.cited['10.5555/paper.1'] = {'dois': [recent], 'pmids': ['99000101']}
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.store.find('10.5555/paper.1')['cites'], ['99000101'])
        self.assertEqual(lists_asked(self.world), [], 'Crossref was asked for a list the job already had')

    def test_a_list_that_is_not_deposited_is_asked_for_again_monthly_for_six_months(self):
        self.world.lists['10.5555/paper.1'] = None
        self.ctx.store.append('2026-12-29', {}, [line(1, group='ephys')])
        asked = []
        for stamp in ('2026-12-30T07:00:00Z', '2026-12-31T07:00:00Z', '2027-01-20T07:00:00Z', '2027-01-30T07:00:00Z',
                      '2027-03-05T07:00:00Z', '2027-04-06T07:00:00Z', '2027-05-10T07:00:00Z', '2027-06-12T07:00:00Z',
                      '2027-07-15T07:00:00Z', '2027-08-20T07:00:00Z', '2027-09-25T07:00:00Z'):
            before = len(self.world.asked)
            self.ctx.run(stamp)
            if lists_asked(self.world, before):
                asked.append(stamp[:10])
        self.assertEqual(asked, ['2026-12-30', '2027-01-30', '2027-03-05', '2027-04-06', '2027-05-10', '2027-06-12'])
        self.assertNotIn('cl', self.ctx.store.find('10.5555/paper.1'), 'no list is not the same as "cites nothing"')

    def test_an_empty_reply_from_crossref_is_not_read_as_cites_nothing(self):
        self.world.lists['10.5555/paper.1'] = ['10.5555/cited.99000101']
        self.ctx.store.append('2026-12-29', {}, [line(1, group='ephys')])
        self.ctx.breaks = {'crossref': 'empty'}
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertNotIn('cl', self.ctx.store.find('10.5555/paper.1'))
        self.ctx.breaks = {}
        self.ctx.run('2027-01-31T07:00:00Z')
        self.assertEqual(self.ctx.store.find('10.5555/paper.1')['cl'], [], 'the list was read at the next try')

    def test_a_list_that_arrives_late_is_used(self):
        self.world.lists['10.5555/paper.1'] = None
        self.ctx.store.append('2026-12-29', {}, [line(1, group='ephys')])
        self.ctx.run('2026-12-30T07:00:00Z')
        self.world.lists['10.5555/paper.1'] = [w['doi'] for w in real_classics()]
        self.ctx.run('2027-02-02T07:00:00Z')
        card = self.ctx.store.find('10.5555/paper.1')
        self.assertEqual(sorted(card['cl']), sorted([REPLACED, CORRECTED, PLAIN]))
        self.assertEqual(len(card['on']), 2)
        self.assertEqual(sorted(card['qs']), ['Q2', 'Q3'], 'two of a question\'s papers attach the card to it')
        self.assertEqual(self.memory()['lists']['wait'], {})

    def test_a_reply_without_the_card_itself_is_not_used(self):
        self.world.paper('99000101', entrez='2025-03-01')
        self.world.lists['10.5555/paper.1'] = ['10.5555/cited.99000101']        # the card itself is unknown to this PubMed
        self.ctx.store.append('2026-12-29', {}, [line(1)])
        self.ctx.run('2026-12-30T07:00:00Z')
        card = self.ctx.store.find('10.5555/paper.1')
        self.assertNotIn('cites', card, 'an answer that cannot be trusted was stored')
        self.assertEqual(card['cl'], [])
        self.assertIn('10.5555/paper.1', self.memory()['lists']['wait'])

    def test_no_more_than_twelve_lists_a_day_and_older_cards_wait_their_turn(self):
        for n in range(30):
            self.world.lists['10.5555/paper.%d' % (200 + n)] = []
        self.ctx.store.append('2026-06-01', {}, [line(200 + n, group='ephys') for n in range(30)])
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(len(lists_asked(self.world)), 12)
        self.assertEqual(len(self.memory()['lists']['queue']), 18)
        self.assertEqual(self.memory()['due']['old_references'], '2026-12-30', 'the catching up stays due until it is done')
        self.ctx.run('2026-12-31T07:00:00Z')
        self.ctx.run('2027-01-01T07:00:00Z')
        self.ctx.run('2027-01-02T07:00:00Z')
        self.assertEqual(len(lists_asked(self.world)), 30)
        self.assertEqual(self.memory()['due']['old_references'], '2027-02-01')


class LivingLists(Case):
    def focus_cards(self, cited):
        """Six focus cards over the last months; `cited` maps a card number to the PubMed IDs it cites."""
        for number, pmids in sorted(cited.items()):
            self.ctx.store.append('2026-%02d-10' % (6 + number), {}, [line(number, cites=pmids, cl=[], d='2026-%02d-09' % (6 + number))])

    def test_what_your_field_builds_on_now(self):
        self.world.paper('99000101', title='A trial of stimulation', year=2025, last='Alfa', journal='J One')
        self.world.paper('99000102', title='The Invented Rating Scale: development and use', year=2024)
        self.world.paper('99000103', title='An old landmark', year=2012)
        self.world.paper('99000104', title='Cited once', year=2026)
        self.world.paper('99000105', title='A second trial', year=2023, last='Beta', journal='J Two')
        self.focus_cards({1: ['99000101', '99000102', '99000103'], 2: ['99000101', '99000102', '99000103', '99000105'],
                          3: ['99000101', '99000104', '99000105'], 4: ['99000102']})
        self.ctx.run('2026-12-30T07:00:00Z')
        built = self.ctx.living['builds_on_now']
        self.assertEqual(built['made'], '2026-12-30')
        self.assertEqual(built['works'], [
            {'pmid': '99000101', 'doi': '10.5555/cited.99000101', 't': 'A trial of stimulation', 'fa': 'Alfa', 'year': 2025,
             'j': 'J One', 'cited_by': 3},
            {'pmid': '99000105', 'doi': '10.5555/cited.99000105', 't': 'A second trial', 'fa': 'Beta', 'year': 2023,
             'j': 'J Two', 'cited_by': 2}], 'rating scales, works older than five years and works cited once are left out')

    def test_a_good_list_is_not_swapped_for_an_empty_one(self):
        self.ctx.living['builds_on_now'] = {'made': '2026-11-01', 'works': [{'pmid': '99000101'}]}
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.living['builds_on_now']['made'], '2026-11-01')

    def test_you_may_have_missed(self):
        self.ctx.store.append('2026-06-20', {}, [
            line(50, card=None, d='2026-06-18'),                 # never a card, six months old, cited by three
            line(51, d='2026-06-18'),                            # had a card
            line(52, card=None, d='2026-06-18')])                # cited by two only
        self.ctx.store.append('2026-12-01', {}, [line(53, card=None, d='2026-11-30')])      # too young
        self.focus_cards({1: ['99000050', '99000051', '99000052', '99000053'], 2: ['99000050', '99000051', '99000053'],
                          3: ['99000050', '99000051', '99000052', '99000053']})
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.living['may_have_missed'], {'made': '2026-12-30', 'papers': ['10.5555/paper.50']})

    def test_the_newest_papers_on_each_question(self):
        self.ctx.living['questions'] = {'Q1': {'newest': ['10.5555/old.1'], 'not_in_table': [], 'to_report': [{'nct': 'NCT00000000'}]}}
        lines = [line(n, qs=['Q1'], d='2026-12-%02d' % n) for n in range(10, 20)]
        lines[3]['facts'] = ['Randomised, sham-controlled', '32 patients']
        lines[4]['facts'] = ['nonrandomised', '12 patients']
        lines[5]['facts'] = ['Sham-controlled, crossover']
        lines[5]['pmid'] = '99000950'                                # already among the question's papers
        lines[6]['facts'] = ['Meta-analysis, 11 randomised trials']  # not a trial itself
        lines[7]['facts'] = ['Secondary analysis of a randomised trial']
        lines[8]['facts'] = ['Sham-controlled', '20 patients']
        lines.append(line(30, qs=['Q3'], facts=['randomised'], d='2026-12-21'))
        self.ctx.store.append('2026-12-22', {}, lines)
        self.ctx.run('2026-12-30T07:00:00Z')
        q1 = self.ctx.living['questions']['Q1']
        self.assertEqual(q1['newest'], ['10.5555/paper.%d' % n for n in range(19, 11, -1)], 'the newest eight, newest first')
        self.assertEqual(q1['not_in_table'], ['10.5555/paper.18', '10.5555/paper.13'],
                         'only papers whose own design is a controlled trial, and not those already in the table')
        self.assertEqual(q1['to_report'], [{'nct': 'NCT00000000'}], 'the trials adapter\'s list was touched')
        self.assertEqual(self.ctx.living['questions']['Q3'], {'newest': ['10.5555/paper.30'], 'not_in_table': []})
        self.assertEqual(self.ctx.living['questions']['Q2'], {'newest': [], 'not_in_table': []})

    def journals(self, month, steady_held=30, vanishing_held=30, supplement=0):
        """Papers of one month for the two core journals, at Crossref and in PubMed."""
        days = ['%s-%02d' % (month, 1 + n % 28) for n in range(30)]
        self.world.registered.setdefault('1111-1111', []).extend(('10.5555/a.%s.%d' % (month, n), 'A paper', day) for n, day in enumerate(days))
        self.world.registered.setdefault('3333-333X', []).extend(('10.5555/b.%s.%d' % (month, n), 'A paper', day) for n, day in enumerate(days))
        self.world.registered['1111-1111'].append(('10.5555/a.%s.front' % month, 'Editorial Board', days[0]))
        self.world.registered['1111-1111'].extend(('10.5555/a.%s.s%d' % (month, n), 'P%d A meeting abstract' % n, days[0]) for n in range(supplement))
        self.world.held.setdefault('1111-1111', []).extend(days[:steady_held])
        self.world.held.setdefault('2222-2222', []).extend(days[:vanishing_held])

    def test_a_core_journal_that_drops_out_of_pubmed_is_named(self):
        for month in ('2026-08', '2026-09', '2026-10', '2026-11', '2026-12', '2027-01'):
            self.journals(month)
        self.journals('2027-02', vanishing_held=0, supplement=400)
        self.journals('2027-03', vanishing_held=0)
        self.journals('2027-04', vanishing_held=0)
        for stamp in ('2026-12-01T07:00:00Z', '2027-01-01T07:00:00Z', '2027-02-01T07:00:00Z', '2027-03-01T07:00:00Z'):
            self.ctx.run(stamp)                     # each looks at the papers of 30 to 90 days before: all still there
            self.assertEqual(self.ctx.living['journals_dropped'], [], 'a journal was named too early, on %s' % stamp[:10])
        self.ctx.run('2027-05-02T07:00:00Z')        # February to April: PubMed holds none of one journal
        self.assertEqual(self.ctx.living['journals_dropped'], [{'journal': 'Journal of Vanishing Things', 'since': '2027-05-02'}],
                         'the journal PubMed stopped listing must be named; the one with a conference supplement must not')
        shares = self.memory()['journals']['shares']
        self.assertEqual(len(shares['Journal of Steady Things']), 5)
        self.assertEqual(len(shares['Journal of Vanishing Things']), 4, 'a low month must not pull the usual level down')
        for month in ('2027-05', '2027-06'):
            self.journals(month)
        self.ctx.run('2027-08-01T07:00:00Z')
        self.assertEqual(self.ctx.living['journals_dropped'], [], 'a journal that came back must leave the list')

    def test_the_saved_reply_from_crossref_is_read_as_expected(self):
        class Saved(Net):
            def _fetch(self, source, url, params, post, deadline):
                self.params = params
                return read('crossref_journal_list.json')
        self.ctx.net = Saved()
        watch = self.ctx.settings['journal_watch']
        count = upkeep._registered(self.ctx, Deadline(30), watch, watch['core'][1], '2026-10-01', '2026-10-10')
        self.assertEqual(count, 4, 'the four papers of the saved list')
        self.assertEqual(self.ctx.net.params['filter'], 'issn:2222-2222,issn:3333-333X,from-created-date:2026-10-01,'
                         'until-created-date:2026-10-10,type:journal-article', 'both ISSNs of a journal must be sent')

    def test_an_empty_reply_from_pubmed_does_not_name_a_journal(self):
        for month in ('2026-08', '2026-09', '2026-10', '2026-11'):
            self.journals(month)
        self.world.held = {}                           # PubMed answers "nothing" for everything
        self.ctx.run('2026-12-01T07:00:00Z')
        self.assertEqual(self.ctx.living['journals_dropped'], [])


class SundayIssue(Case):
    def week(self):
        self.ctx.store.append('2026-12-28', {}, [
            line(1, t='A trial of <i>stimulation</i> for OCD', j='J Invent', m=2.5),
            line(2, t='A second paper', m=0.5),
            line(3, group='ephys', t='Beta bursts'),
            line(4, t='An earlier version', merged_into='10.5555/paper.1')])
        self.ctx.store.append('2026-12-30', {}, [
            line(5, group='leading', pmid=False, t='Not in PubMed yet', j='Nat Ment Health'),
            line(6, card=None, t='Never a card'),
            line(7, t='[click here](http://evil.example) <img src=x onerror=alert(1)> @someone #12 **bold**')])
        self.ctx.store.append('2026-12-27', {}, [line(8, t='From the week before')])

    def test_the_issue_of_the_week(self):
        self.week()
        self.ctx.run('2027-01-03T07:00:00Z')
        text = self.ctx.issue('2027-01-03T07:05:00Z')
        lines = text.split('\n')
        self.assertEqual(lines[0], 'Reading Desk: week of 28 December 2026')
        self.assertEqual(lines[1], '')
        self.assertEqual(text.rstrip('\n').split('\n')[-1], 'If this stops arriving, open the page.')
        self.assertIn('The cards of the week from Monday 28 December to Sunday 3 January.', lines)
        heads = [row for row in lines if row.startswith('### ')]
        self.assertEqual(heads, ['### Your focus', '### Electrophysiology', '### From the leading journals'])
        self.assertIn('- [A trial of stimulation for OCD](https://pubmed.ncbi.nlm.nih.gov/99000001/). J Invent', lines)
        self.assertIn('- [Not in PubMed yet](https://doi.org/10.5555/paper.5). Nat Ment Health', lines)
        self.assertLess(lines.index('- [A trial of stimulation for OCD](https://pubmed.ncbi.nlm.nih.gov/99000001/). J Invent'),
                        lines.index('- [A second paper](https://pubmed.ncbi.nlm.nih.gov/99000002/). J Invent'),
                        'within a group the largest margin comes first')
        for absent in ('An earlier version', 'Never a card', 'From the week before'):
            self.assertNotIn(absent, text)

    def test_a_hostile_title_does_nothing_in_an_issue(self):
        self.week()
        self.ctx.run('2027-01-03T07:00:00Z')
        text = self.ctx.issue()
        row = [r for r in text.split('\n') if 'click here' in r][0]
        self.assertTrue(row.startswith('- [\\[click here\\]\\(http: //evil.example\\) \\<img src=x onerror=alert\\(1\\)\\> '
                                       '\\(at\\)someone no. 12 \\*\\*bold\\*\\*](https://pubmed.ncbi.nlm.nih.gov/99000007/)'), row)
        self.assertNotIn('@', text, 'an @ in an issue sends somebody an email')

    def test_the_issue_is_given_out_once(self):
        self.week()
        self.ctx.run('2027-01-03T07:00:00Z')
        self.assertTrue(self.ctx.issue('2027-01-03T07:05:00Z'))
        self.assertEqual(self.ctx.issue('2027-01-03T07:06:00Z'), '')
        self.ctx.run('2027-01-03T15:00:00Z')
        self.assertEqual(self.ctx.issue(), '')
        self.ctx.run('2027-01-06T07:00:00Z')
        self.assertEqual(self.ctx.issue(), '', 'no issue is due between two Sundays')

    def test_nothing_is_due_before_the_first_run_from_sunday_on(self):
        self.week()
        self.ctx.run('2026-12-30T07:00:00Z')
        first = self.ctx.issue()
        self.assertTrue(first.startswith('Reading Desk: week of 21 December 2026\n'), 'the first run gives the last finished week')
        self.assertIn('From the week before', first)
        self.ctx.run('2027-01-02T07:00:00Z')
        self.assertEqual(self.ctx.issue(), '')
        self.ctx.run('2027-01-05T07:00:00Z')          # no run on Sunday or Monday: Tuesday is the first from Sunday on
        text = self.ctx.issue()
        self.assertTrue(text.startswith('Reading Desk: week of 28 December 2026\n'))

    def test_a_card_that_came_late_on_sunday_is_in_the_next_issue(self):
        self.week()
        self.ctx.run('2027-01-03T07:00:00Z')
        self.ctx.issue()
        self.ctx.store.append('2027-01-03', {}, [line(9, t='Late on Sunday')])
        self.ctx.store.append('2027-01-06', {}, [line(10, t='In the new week')])
        self.ctx.run('2027-01-10T07:00:00Z')
        text = self.ctx.issue()
        self.assertTrue(text.startswith('Reading Desk: week of 4 January 2027\n'))
        self.assertIn('Late on Sunday', text)
        self.assertIn('In the new week', text)
        self.assertNotIn('A second paper', text, 'a card of the last issue came again')

    def test_an_issue_asked_for_without_a_run_is_still_made(self):
        self.week()
        text = self.ctx.issue('2027-01-03T09:00:00Z')        # the job never reached upkeep this week
        self.assertTrue(text.startswith('Reading Desk: week of 28 December 2026\n'))
        self.assertEqual(self.ctx.issue('2027-01-03T10:00:00Z'), '')

    def test_an_empty_week_still_sends_the_issue(self):
        self.ctx.run('2027-01-03T07:00:00Z')
        text = self.ctx.issue()
        self.assertIn('Nothing new cleared the bar in the week from Monday 28 December to Sunday 3 January.', text)
        self.assertTrue(text.rstrip('\n').endswith('If this stops arriving, open the page.'))
        self.assertNotIn('###', text)

    def test_notices_and_incomplete_sources_are_in_the_issue(self):
        self.week()
        sources = {'search:neuromod': {'label': 'Neuromodulation', 'kind': 'search', 'essential': True, 'ok': True,
                                       'newest': '2026-12-20', 'incomplete_since': '2026-12-29', 'why': 'Its newest paper is old.'},
                   'preprints': {'label': 'Preprint servers', 'kind': 'extra', 'essential': False, 'ok': False,
                                 'newest': '', 'incomplete_since': None, 'why': 'Has not run yet.'}}
        self.ctx.run('2026-12-30T07:00:00Z', sources=sources)
        self.ctx.issue()
        self.world.notices['99000002'] = set(['hasretractionin'])
        self.world.paper('99000002', notices=[('RetractionIn', 'J Invent. 2027 Jan;2(1):1.')])
        self.ctx.run('2027-01-06T07:00:00Z')
        self.ctx.run('2027-01-10T07:00:00Z')
        text = self.ctx.issue()
        self.assertIn('### Notices', text)
        self.assertIn('- Testa 2026 \\(J Invent\\) has been retracted \\(notice: J Invent. 2027 Jan;2\\(1\\):1\\).', text)
        self.assertIn('Neuromodulation may be incomplete since 29 December 2026.', text)
        self.assertNotIn('Preprint servers', text, 'a source that never ran is not "incomplete since"')

    def test_the_yearly_check_is_in_the_first_sunday_issue_of_january(self):
        self.ctx.run('2026-12-30T07:00:00Z')
        self.ctx.issue()
        self.world.still_found = set(['99000901', '99000903'])           # one known paper of each search is gone
        self.world.paper('99000301', title='A paper no search found', entrez='2027-07-01')
        self.world.paper('99000302', title='Older than this log', entrez='2020-03-01')
        self.ctx.store.append('2027-05-10', {}, [line(60, card=None)])
        for n in (61, 62):
            self.ctx.store.append('2027-06-%02d' % (n - 50), {}, [line(n, cl=[], cites=['99000301', '99000302', '99000060'])])
        sources = {'search:focus': {'label': 'Your focus', 'kind': 'search', 'essential': True, 'ok': True,
                                    'newest': '2027-12-30', 'incomplete_since': None, 'why': ''},
                   'preprints': {'label': 'Preprint servers', 'kind': 'extra', 'essential': False, 'ok': True,
                                 'newest': '2027-08-01', 'incomplete_since': None, 'why': ''}}
        self.ctx.run('2027-01-03T07:00:00Z')          # the first January: its yearly check goes out here
        self.assertIn('The yearly check', self.ctx.issue())
        self.ctx.run('2027-12-26T07:00:00Z', sources=sources)
        self.assertNotIn('The yearly check', self.ctx.issue())
        self.ctx.run('2028-01-01T07:00:00Z', sources=sources)
        self.assertEqual(self.ctx.issue(), '', '1 January 2028 is a Saturday: no issue yet')
        self.ctx.run('2028-01-02T07:00:00Z', sources=sources)
        text = self.ctx.issue()
        self.assertTrue(text.startswith('Reading Desk: week of 27 December 2027\n'))
        self.assertIn('### The yearly check', text)
        self.assertIn('- Your focus: 1 of its 3 known papers did not come back. PubMed IDs: '
                      '[99000902](https://pubmed.ncbi.nlm.nih.gov/99000902/)', text)
        self.assertIn('- Electrophysiology: none of its 1 known papers came back.', text)
        self.assertIn('- [A paper no search found](https://pubmed.ncbi.nlm.nih.gov/99000301/), cited by 2 focus papers', text)
        self.assertNotIn('Older than this log', text)
        self.assertNotIn('Invented paper 60', text, 'a paper that is in the log was found by a search')
        self.assertIn('- Preprint servers: its newest paper is from 1 August 2027.', text)
        self.assertIn('Did you keep a paper from this page in most months last year? If not, change it or switch it off.', text)
        self.assertNotIn('has only run since', text)
        self.assertEqual(self.ctx.living['never_found']['works'],
                         [{'doi': '10.5555/cited.99000301', 'pmid': '99000301', 't': 'A paper no search found', 'cited_by': 2}])
        self.assertTrue(text.rstrip('\n').endswith('If this stops arriving, open the page.'))
        self.ctx.run('2028-01-09T07:00:00Z', sources=sources)
        self.assertNotIn('The yearly check', self.ctx.issue(), 'the yearly check goes out once')

    def test_a_young_page_says_so_beside_the_yearly_question(self):
        self.ctx.run('2026-12-30T07:00:00Z')
        self.ctx.issue()
        self.ctx.run('2027-01-01T07:00:00Z')
        self.ctx.run('2027-01-03T07:00:00Z')
        text = self.ctx.issue()
        self.assertIn('Did you keep a paper from this page in most months last year? If not, change it or switch it off.', text)
        self.assertIn('(The page has only run since 30 December 2026, so this is a question for next January too.)', text)

    def test_an_issue_never_speaks_of_what_the_reader_did(self):
        self.week()
        self.ctx.run('2026-12-30T07:00:00Z')
        self.ctx.issue()
        self.ctx.run('2027-01-01T07:00:00Z')
        self.ctx.run('2027-01-03T07:00:00Z')
        text = self.ctx.issue().lower()
        # The phrases are put together here, so that this file itself never holds them.
        for start in ('you', 'you have', 'your'):
            for end in ('kept', 'read', 'wrote', 'written', 'own', 'library', 'folder', 'notes', 'papers'):
                self.assertNotIn(start + ' ' + end, text)


class Alarm(Case):
    def test_no_alarm_while_the_page_is_current_or_before_the_first_run(self):
        self.assertEqual(self.ctx.alarm('2026-12-30T07:00:00Z'), '')
        self.ctx.run('2026-12-30T07:00:00Z')
        self.assertEqual(self.ctx.alarm('2026-12-30T07:10:00Z'), '')
        self.assertEqual(self.ctx.alarm('2027-01-02T06:59:00Z'), '', 'just under three days is not an alarm')

    def test_the_alarm_after_three_days_of_failed_runs(self):
        self.ctx.run('2026-12-26T07:41:00Z')
        failing = {'search:focus': {'label': 'Your focus', 'kind': 'search', 'essential': True, 'ok': False,
                                    'last_ok': '2026-12-26T07:41:00Z', 'incomplete_since': '2026-12-27',
                                    'why': 'PubMed sent a web page instead of search results.'}}
        self.ctx.run('2026-12-30T07:00:00Z', ok=False, sources=failing)
        text = self.ctx.alarm('2026-12-30T07:10:00Z')
        rows = text.split('\n')
        self.assertEqual(rows[0], 'Reading Desk has not updated since 26 December 2026')
        self.assertEqual(rows[1], '')
        self.assertIn('The page last had a good run on Saturday 26 December, 3 days ago. Newer papers are missing from it.', rows)
        self.assertIn('**The cause the last run gave:** The focus search failed.', rows)
        self.assertIn('- Your focus: PubMed sent a web page instead of search results.', rows)
        self.assertIn('README.md in the repository says what to do when something breaks.', rows)

    def test_the_alarm_carries_the_repair_prompt_when_there_is_one(self):
        with open(os.path.join(self.root, 'REPAIR.md'), 'w', encoding='utf-8') as handle:
            handle.write('# Repair\n\nYou are asked to repair a small tool.\n')
        self.ctx.run('2026-12-26T07:41:00Z')
        self.ctx.run('2026-12-30T07:00:00Z', ok=False)
        text = self.ctx.alarm('2026-12-30T07:10:00Z')
        self.assertIn('\n---\n\n# Repair\n\nYou are asked to repair a small tool.\n', text)
        self.assertLess(text.index('The cause the last run gave'), text.index('# Repair'), 'the cause comes before the prompt')

    def test_the_alarm_when_no_run_has_written_anything_for_days(self):
        self.ctx.run('2026-12-26T07:41:00Z')
        text = self.ctx.alarm('2026-12-31T08:00:00Z')
        self.assertTrue(text.startswith('Reading Desk has not updated since 26 December 2026\n'))
        self.assertIn('No run has written its status since then.', text)


if __name__ == '__main__':
    unittest.main()
