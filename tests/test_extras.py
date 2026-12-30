"""Offline tests for the two optional sources: job/lib/preprints.py and job/lib/trials.py.

Run alone with  python3 tests/test_extras.py  (tests/run.py finds it too). Nothing here touches
the network: a stand-in answers every request from the saved replies in tests/fixtures/extras/.

Those replies are real ones from 30 December 2026, cut down to a few records each. The abstracts
are invented text, and institutions and sponsors are blanked. Where a test needs a record that
did not exist that day (a trial that stops, a reply with the wrong category), the change is made
here, in plain sight, and says "invented".
"""
import copy
import json
import os
import re
import sys
import unittest
import urllib.parse
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, 'fixtures', 'extras')
sys.path.insert(0, os.path.join(ROOT, 'job'))

from lib import preprints, trials      # noqa: E402

try:
    from lib import net as real_net    # noqa: E402
except ImportError:                    # these two parts are tested alone
    real_net = None

ERROR_PAGE = b'<!DOCTYPE html>\n<html><head><title>Service unavailable</title></head><body>Try later.</body></html>\n'
QUERIES = ['compulsiv* OR "obsessive-compulsive" OR OCD',
           '"deep brain stimulation" OR "transcranial magnetic stimulation" OR neuromodulation',
           '"computational psychiatry"']
CATEGORIES = [['biorxiv', 'neuroscience'], ['medrxiv', 'psychiatry_and_clinical_psychology'],
              ['medrxiv', 'neurology'], ['medrxiv', 'addiction_medicine'],
              ['medrxiv', 'genetic_and_genomic_medicine']]
ACTIVE_ONLY = 'RECRUITING|NOT_YET_RECRUITING|ENROLLING_BY_INVITATION|ACTIVE_NOT_RECRUITING'
TODAY = '2026-12-24'        # the newest saved preprint is from this day, so the preprint tests run "on" it
TRIAL_DAY = '2026-12-30'    # the day the saved trials were fetched
STANFORD = '10.64898/2026.12.18.26370924'      # medRxiv, version 1, posted 21 December: on the focus
VAGUS = '10.64898/2026.12.18.26370894'         # medRxiv, version 1, posted 21 December: on the focus
REVISED = '10.64898/2026.12.11.26370265'       # medRxiv, versions 2 and 3 only: not a new paper
CORTICAL = '10.64898/2026.11.23.768634'        # bioRxiv, seen only through Europe PMC: on the focus


def load(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as handle:
        return json.load(handle)


def settings():
    """Small settings of the same shape as job/settings.json, so that a change there cannot break these tests."""
    return {
        'patterns': {
            'stimulation_or_lesion': r'deep brain stimulation|\bDBS\b|transcranial|neuromodulation|vagus nerve|capsulotomy',
            'human_recording': r'intracranial|local field potential|single[- ]neuron',
            'focus_condition': r'obsessive|\bOCD\b|compulsi|addict|craving|depressi',
        },
        'always_card': {
            'a': {'method': r'deep brain stimulation|capsulotomy', 'condition': r'obsessive|\bOCD\b|tourette'},
            'b': {'method': r'stereotactic|radiofrequency', 'condition': r'anorexi|depress'},
        },
        'limits': {'extra_seconds': 60},
        'preprints': {
            'per_week': 2, 'look_back_days': 14,
            'biorxiv_medrxiv': {
                'address': 'https://api.biorxiv.org/details/{server}/{from}/{to}/{cursor}/json?category={category}',
                'page_size': 30, 'categories': copy.deepcopy(CATEGORIES), 'look_back_days': 14},
            'psyarxiv': {
                'address': 'https://www.psyarxiv.org/api/v1/preprints?q={q}&from={from}&sort=newest&per_page=50',
                'queries': list(QUERIES), 'look_back_days': 14},
            'europe_pmc': {
                'address': 'https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=core'
                           '&pageSize=1000&cursorMark=*&query=',
                'query': 'SRC:PPR AND FIRST_PDATE:[{from} TO {to}] AND (TITLE_ABS:"deep brain stimulation")',
                'look_back_days': 45, 'papers_a_day': 0},
        },
        'trials': {
            'address': 'https://clinicaltrials.gov/api/v2/studies?format=json&countTotal=true&pageSize=1000',
            'query.cond': '(("obsessive-compulsive" OR OCD) NOT osteochondritis) OR depression',
            'query.intr': '"deep brain stimulation" OR DBS OR rTMS',
            'fields': 'NCTId,BriefTitle,OverallStatus,WhyStopped,Condition,InterventionName,EnrollmentCount,'
                      'StudyFirstPostDate,LastUpdatePostDate,ResultsFirstPostDate,PrimaryCompletionDate',
            'watched': ['NCT06423430', 'NCT06628752', 'NCT07341230', 'NCT04806516'],
        },
    }


READING = {'classics': [], 'questions': [
    {'id': 'Q1', 'phrase': r'(deep brain stimulation|\bDBS\b|neurostimulation|neuromodulation).*(depress)|'
                           r'depress.*(deep brain stimulation|\bDBS\b|neurostimulation|neuromodulation)'},
    {'id': 'Q2', 'phrase': r'(obsessive|\bOCD\b).*(stimulation|\bDBS\b|capsulotomy|cingulotomy|ablat|surgery)|'
                           r'(stimulation|\bDBS\b|capsulotomy|cingulotomy|ablat|surgery).*(obsessive|\bOCD\b)'},
    {'id': 'Q8', 'phrase': r'(stimulation|\bDBS\b|\bTMS\b|ultrasound|neuromodulation).*(addict|use disorder|alcohol|'
                           r'cocaine|opioid|smok|nicotine|craving)|(addict|use disorder|alcohol|cocaine|opioid|smok|'
                           r'nicotine|craving).*(stimulation|\bDBS\b|\bTMS\b|ultrasound|neuromodulation)'},
    {'id': 'Q12', 'phrase': r'transcranial|\bTMS\b|\brTMS\b|theta[- ]burst|focused ultrasound'},
]}


class SourceError(Exception):
    """What the job's network layer raises: a source and a plain reason."""

    def __init__(self, source, reason):
        Exception.__init__(self, '%s: %s' % (source, reason))
        self.source, self.reason = source, reason


class Clock(object):
    """A time limit. `lefts` gives what left() answers, call after call; the last value then repeats."""

    def __init__(self, lefts=(60,)):
        self.lefts = list(lefts)

    def left(self):
        return self.lefts.pop(0) if len(self.lefts) > 1 else self.lefts[0]


class Net(object):
    """Stand-in for job/lib/net.py. `answer(source, url, params)` gives bytes, a dict to send as JSON, or an error to raise."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def get(self, source, url, params=None, post=False, deadline=60):
        self.asked.append({'source': source, 'url': url, 'params': dict(params or {}), 'post': post})
        assert deadline > 0, 'a request was started with no time left'
        reply = self.answer(source, url, dict(params or {}))
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, bytes) else json.dumps(reply).encode('utf-8')

    def count(self, source):
        return len([request for request in self.asked if request['source'] == source])


class Ctx(object):
    """Stand-in for the job's Ctx: only what the two parts use."""

    def __init__(self, answer, today=TODAY, state=None, status=None, living=None, conf=None, clock=None):
        self.settings = conf or settings()
        self.reading = copy.deepcopy(READING)
        self.today = today
        self.now = datetime.strptime(today + ' 07:41:12', '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        self.net = Net(answer)
        self.state = {} if state is None else state
        self.status = {} if status is None else status
        self.living = {} if living is None else living
        self.logged = []
        self.clock = clock

    def log(self, text):
        self.logged.append(text)

    def deadline(self, seconds):
        return self.clock or Clock((seconds,))


# ---------------------------------------------------------------------- stand-in preprint servers

class Rxiv(object):
    """Answers like api.biorxiv.org, from the rows of the saved replies: it filters by date, pages by
    row number, sends "total" as text and the cursor as a number first and as text afterwards.
    It gives four rows a page where the real service gives 30, so the reader must count the rows it got."""

    FILES = {('biorxiv', 'neuroscience'): ['biorxiv_neuroscience_0.json'],
             ('medrxiv', 'psychiatry_and_clinical_psychology'): ['medrxiv_psychiatry_0.json', 'medrxiv_psychiatry_4.json'],
             ('medrxiv', 'neurology'): ['medrxiv_neurology_0.json'],
             ('medrxiv', 'genetic_and_genomic_medicine'): ['medrxiv_genetics_0.json'],
             ('medrxiv', 'addiction_medicine'): []}
    ADDRESS = re.compile(r'^https://api\.biorxiv\.org/details/(biorxiv|medrxiv)/(\d{4}-\d\d-\d\d)/(\d{4}-\d\d-\d\d)/(\d+)/json'
                         r'\?category=([a-z_]+)$')

    def __init__(self, page=4):
        self.page = page
        self.rows, self.heads = {}, {}
        for key, names in self.FILES.items():
            self.rows[key] = []
            for name in names:
                reply = load(name)
                self.heads[key] = reply['messages'][0]
                self.rows[key].extend(reply['collection'])

    def reply(self, url):
        match = self.ADDRESS.match(url)
        assert match, 'not an address the bioRxiv service understands: both dates and the category must be written out: ' + url
        server, start, end, cursor, category = match.groups()
        rows = [row for row in self.rows[(server, category)] if start <= row['date'] <= end]
        cursor = int(cursor)
        if cursor >= len(rows):
            return load('medrxiv_none.json')
        page = rows[cursor:cursor + self.page]
        head = dict(self.heads[(server, category)], interval='%s:%s' % (start, end),
                    cursor=cursor if cursor == 0 else str(cursor), count=len(page), total=str(len(rows)),
                    count_new_papers=str(len([row for row in rows if row['version'] == '1'])))
        return {'messages': [head], 'collection': copy.deepcopy(page)}


def psyarxiv_reply(url):
    """Answers like www.psyarxiv.org: the saved results of that search, first posted on or after "from"."""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert query.get('from') and query.get('sort') == ['newest'], 'the PsyArXiv address lost a part: ' + url
    reply = load('psyarxiv_search_%d.json' % (QUERIES.index(query['q'][0]) + 1))
    reply['results'] = [item for item in reply['results'] if item['firstPostedAt'][:10] >= query['from'][0]]
    reply['total'] = len(reply['results'])
    return reply


def europepmc_reply(params):
    """Answers like Europe PMC: the saved results that were first published between the two days asked for."""
    start, end = re.search(r'FIRST_PDATE:\[(\d{4}-\d\d-\d\d) TO (\d{4}-\d\d-\d\d)\]', params['query']).groups()
    reply = load('europepmc_search.json')
    reply['resultList']['result'] = [item for item in reply['resultList']['result']
                                     if start <= item['firstPublicationDate'] <= end]
    reply['hitCount'] = len(reply['resultList']['result'])
    return reply


def servers(change=None, page=4):
    """An answer function for the three preprint services. `change(source, url, params)` may return
    another reply for one request, or None to let the saved reply stand."""
    rxiv = Rxiv(page)

    def answer(source, url, params):
        other = change(source, url, params) if change else None
        if other is not None:
            return other
        if source == 'biorxiv':
            return rxiv.reply(url)
        if source == 'psyarxiv':
            return psyarxiv_reply(url)
        if source == 'europepmc':
            assert url.endswith('/searchPOST') and 'query' in params, 'the Europe PMC search must be sent as a form'
            return europepmc_reply(params)
        raise AssertionError('a request to an unexpected source: %s' % source)
    return answer


def dois(papers):
    return sorted(paper['doi'] for paper in papers)


class PreprintTests(unittest.TestCase):

    def test_first_run_keeps_version_1_titles_on_the_focus(self):
        ctx = Ctx(servers())
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), sorted([STANFORD, VAGUS, CORTICAL]),
                         'three preprints should be kept: two from medRxiv and one that only Europe PMC lists')
        self.assertNotIn(REVISED, dois(papers), 'a row with version 2 or 3 is a revision, not a new paper')
        by_doi = dict((paper['doi'], paper) for paper in papers)
        stanford = by_doi[STANFORD]
        self.assertEqual((stanford['id'], stanford['source'], stanford['preprint'], stanford['found_by']),
                         (STANFORD, 'medrxiv', True, []))
        self.assertEqual((stanford['created'], stanford['online'], stanford['epubdate']), ('2026-12-21',) * 3)
        self.assertEqual((stanford['journal'], stanford['pubtypes'], stanford['language'], stanford['pmid']),
                         ('medRxiv', ['Preprint'], ['eng'], ''))
        self.assertEqual(stanford['authors'][0], {'last': 'Pines', 'fore': 'A. R.', 'initials': 'AR'})
        self.assertTrue(stanford['abstract'][0]['text'].startswith('Invented text'))
        self.assertEqual(stanford['published'], '', '"NA" means no journal version yet')
        # Links go to the server's own page, never to doi.org.
        self.assertEqual(stanford['url'], 'https://www.medrxiv.org/content/' + STANFORD + 'v1')
        cortical = by_doi[CORTICAL]
        self.assertEqual((cortical['source'], cortical['journal'], cortical['created'], cortical['online']),
                         ('biorxiv', 'bioRxiv', '2026-11-27', '2026-11-26'))
        self.assertEqual(cortical['url'], 'https://www.biorxiv.org/content/' + CORTICAL + 'v1')
        self.assertEqual([part['label'] for part in cortical['abstract']], ['BACKGROUND', 'RESULTS'])
        self.assertEqual(cortical['authors'][0], {'last': 'Kate', 'fore': 'Sai', 'initials': 'SP'})
        for paper in papers:
            self.assertNotIn('doi.org', paper['url'])
        # What was asked: every category sent, both dates written out, pages followed by row number.
        asked = [request['url'] for request in ctx.net.asked if request['source'] == 'biorxiv']
        self.assertEqual(len(asked), 6, 'five categories, one of them with two pages')
        self.assertIn('https://api.biorxiv.org/details/medrxiv/2026-12-10/2026-12-24/4/json'
                      '?category=psychiatry_and_clinical_psychology', asked)
        self.assertEqual(ctx.net.count('psyarxiv'), 3)
        self.assertEqual(ctx.net.count('europepmc'), 1)
        posted = [request for request in ctx.net.asked if request['source'] == 'europepmc'][0]
        self.assertTrue(posted['post'])
        self.assertIn('FIRST_PDATE:[2026-11-09 TO 2026-12-24]', posted['params']['query'], 'Europe PMC is asked 45 days back')
        self.assertEqual(posted['params']['pageSize'], '1000')
        psy = [request['url'] for request in ctx.net.asked if request['source'] == 'psyarxiv'][0]
        self.assertIn('from=2026-11-09', psy, 'PsyArXiv is asked 45 days back, to show that it is alive')
        # The status line and the memory.
        line = ctx.status['sources']['preprints']
        self.assertEqual((line['ok'], line['why'], line['incomplete_since'], line['newest']), (True, '', None, '2026-12-24'))
        self.assertEqual(line['last_ok'], '2026-12-24T07:41:12Z')
        seen = ctx.state['preprints']['biorxiv']['seen']
        self.assertEqual(seen['medrxiv/psychiatry_and_clinical_psychology'], '2026-12-21')
        self.assertNotIn('medrxiv/addiction_medicine', seen, '"no posts found" in a small category is believed')
        json.dumps(ctx.state)       # the memory must be plain data

    def test_next_run_reads_again_from_two_days_before_the_newest_row(self):
        ctx = Ctx(servers())
        preprints.fetch(ctx)
        again = Ctx(servers(), today='2026-12-25', state=ctx.state)
        papers = preprints.fetch(again)
        asked = [request['url'] for request in again.net.asked if request['source'] == 'biorxiv']
        self.assertIn('https://api.biorxiv.org/details/medrxiv/2026-12-19/2026-12-25/0/json'
                      '?category=psychiatry_and_clinical_psychology', asked)
        self.assertIn('https://api.biorxiv.org/details/medrxiv/2026-12-11/2026-12-25/0/json?category=addiction_medicine',
                      asked, 'a category with no paper yet is read over the whole look-back')
        self.assertTrue(set([STANFORD, VAGUS]) <= set(dois(papers)), 'rows read again are returned again; the pipeline knows them')
        self.assertTrue(again.status['sources']['preprints']['ok'])

    def test_wrong_category_in_the_reply_is_refused(self):
        def change(source, url, params):
            if 'category=neurology' in url:
                return load('medrxiv_wrong_category.json')      # as received for a misspelt category: "all"
        ctx = Ctx(servers(change))
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), sorted([STANFORD, VAGUS, CORTICAL]), 'the other categories are not lost')
        line = ctx.status['sources']['preprints']
        self.assertIn('medRxiv neurology: ignored the category', line['why'])
        self.assertEqual(line['incomplete_since'], '2026-12-24')
        self.assertNotIn('medrxiv/neurology', ctx.state['preprints']['biorxiv']['seen'])

    def test_rows_from_other_categories_are_refused(self):
        def change(source, url, params):
            if 'category=neurology' in url:
                reply = load('medrxiv_wrong_category.json')
                reply['messages'][0]['category'] = 'neurology'      # invented: the broken "last 7 days" form does this
                reply['messages'][0].pop('interval')
                return reply
        ctx = Ctx(servers(change))
        preprints.fetch(ctx)
        self.assertIn('listed papers from other categories', ctx.status['sources']['preprints']['why'])

    def test_rows_outside_the_dates_asked_for_are_refused(self):
        def change(source, url, params):
            if 'category=neurology' in url:
                reply = load('medrxiv_neurology_0.json')
                reply['messages'][0].pop('interval')
                reply['collection'][0]['date'] = '2026-11-02'       # invented date
                return reply
        ctx = Ctx(servers(change))
        preprints.fetch(ctx)
        self.assertIn('outside the dates asked for (2026-11-02)', ctx.status['sources']['preprints']['why'])

    def test_a_reply_for_other_dates_is_refused(self):
        def change(source, url, params):
            if 'category=neurology' in url:
                return load('medrxiv_neurology_0.json')     # as saved: it answers for 16 to 30 December
        ctx = Ctx(servers(change))
        preprints.fetch(ctx)
        self.assertIn('medRxiv neurology: answered for other dates (2026-12-16:2026-12-30)',
                      ctx.status['sources']['preprints']['why'])

    def test_status_is_read_before_the_list(self):
        refused = {'messages': [{'status': 'Both dates must be in yyyy-mm-dd format'}], 'collection': []}
        hollow = load('medrxiv_neurology_0.json')
        hollow['messages'][0].pop('interval')
        hollow['collection'] = []
        for reply, expected in ((refused, 'answered "Both dates must be in yyyy-mm-dd format"'),
                                (hollow, 'said "ok" but listed nothing'),
                                ({'collection': []}, 'no status message'),
                                (ERROR_PAGE, 'not the data asked for')):
            def change(source, url, params, reply=reply):
                if 'category=neurology' in url:
                    return reply
            ctx = Ctx(servers(change))
            papers = preprints.fetch(ctx)
            self.assertEqual(len(papers), 3)
            self.assertIn(expected, ctx.status['sources']['preprints']['why'])

    def test_an_empty_reply_is_not_believed_where_papers_were_listed_before(self):
        ctx = Ctx(servers())
        preprints.fetch(ctx)

        def change(source, url, params):
            if source == 'biorxiv':
                return load('medrxiv_none.json')        # every category: "no posts found"
        again = Ctx(servers(change), today='2026-12-25', state=ctx.state)
        papers = preprints.fetch(again)
        self.assertEqual(dois(papers), [CORTICAL], 'Europe PMC still gives its paper')
        line = again.status['sources']['preprints']
        self.assertFalse(line['ok'])
        self.assertIn('listed nothing for days on which it listed papers before', line['why'])
        self.assertEqual(again.state['preprints']['biorxiv']['seen']['biorxiv/neuroscience'], '2026-12-16',
                         'nothing is forgotten, so the next good run reads these days again')

    def test_a_first_run_with_nothing_at_all_is_reported(self):
        def change(source, url, params):
            if source == 'biorxiv':
                return load('medrxiv_none.json')
        ctx = Ctx(servers(change))
        preprints.fetch(ctx)
        self.assertIn('bioRxiv and medRxiv: answered, but listed no paper at all in 14 days',
                      ctx.status['sources']['preprints']['why'])

    def test_version_may_be_text_or_a_number_and_only_1_is_new(self):
        def change(source, url, params):
            if 'category=neurology' in url and '/0/json' in url:
                reply = load('medrxiv_neurology_0.json')
                reply['messages'][0].pop('interval')
                titles = ['Invented title: deep brain stimulation for obsessive-compulsive disorder, version as a number',
                          'Invented title: deep brain stimulation for obsessive-compulsive disorder, a revision']
                for row, title, version in zip(reply['collection'], titles, (1, '2')):
                    row['title'], row['version'] = title, version
                return reply
        ctx = Ctx(servers(change))
        titles = [paper['title'] for paper in preprints.fetch(ctx)]
        self.assertIn('Invented title: deep brain stimulation for obsessive-compulsive disorder, version as a number', titles)
        self.assertEqual(len([title for title in titles if title.startswith('Invented')]), 1)

    def test_numbers_that_arrive_as_text(self):
        self.assertEqual([preprints._number(value) for value in ('1260', ' 30 ', 30, 0, '0', None, '', 'many', True, 3.5)],
                         [1260, 30, 30, 0, 0, None, None, None, None, None])
        rows, total = preprints._check_biorxiv(json.dumps(load('medrxiv_psychiatry_4.json')).encode('utf-8'), 'medrxiv',
                                               'psychiatry_and_clinical_psychology', '2026-12-16', '2026-12-30')
        self.assertEqual((len(rows), total), (3, 7), 'the saved second page says "total": "7" and "cursor": "4"')

    def test_one_site_down_does_not_lose_the_others(self):
        def change(source, url, params):
            if source == 'biorxiv':
                return SourceError('biorxiv', 'no connection to api.biorxiv.org (TimeoutError), tried 4 times')
        ctx = Ctx(servers(change))
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), [CORTICAL])
        self.assertEqual(ctx.net.count('biorxiv'), 2, 'a site that does not answer twice running is not asked five times')
        line = ctx.status['sources']['preprints']
        self.assertFalse(line['ok'])
        self.assertEqual(line['why'], 'bioRxiv and medRxiv: bioRxiv neuroscience: no connection to api.biorxiv.org '
                                      '(TimeoutError), tried 4 times; medRxiv psychiatry and clinical psychology: no connection '
                                      'to api.biorxiv.org (TimeoutError), tried 4 times.')

    def test_one_slow_page_costs_one_category_only(self):
        def change(source, url, params):
            if 'category=neuroscience' in url:
                return SourceError('biorxiv', 'no full reply within 20 seconds')
        ctx = Ctx(servers(change))
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), sorted([STANFORD, VAGUS, CORTICAL]))
        line = ctx.status['sources']['preprints']
        self.assertEqual((line['ok'], line['why']),
                         (True, 'bioRxiv and medRxiv: bioRxiv neuroscience: no full reply within 20 seconds.'))

    def test_a_page_that_fails_does_not_lose_the_pages_before_it(self):
        def change(source, url, params):
            if 'category=psychiatry' in url and '/6/json' in url:
                return SourceError('biorxiv', 'no full reply within 20 seconds')     # the second page, when a page is six rows
        ctx = Ctx(servers(change, page=6))
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), sorted([STANFORD, CORTICAL]), 'the paper on the first page is kept')
        self.assertEqual(ctx.state['preprints']['biorxiv']['seen']['medrxiv/psychiatry_and_clinical_psychology'], '2026-12-21')
        again = Ctx(servers(), today='2026-12-25', state=ctx.state)
        self.assertIn(VAGUS, dois(preprints.fetch(again)), 'the next run reads those days again and finds the other one')

    def test_all_three_down_raises_one_plain_reason(self):
        def change(source, url, params):
            return ERROR_PAGE if source == 'europepmc' else SourceError(source, 'no connection')
        ctx = Ctx(servers(change))
        with self.assertRaises(preprints.PreprintsError) as caught:
            preprints.fetch(ctx)
        reason = caught.exception.reason
        for part in ('Europe PMC: sent a page that is not the data asked for', 'PsyArXiv: no connection',
                     'bioRxiv and medRxiv: bioRxiv neuroscience: no connection'):
            self.assertIn(part, reason)
        self.assertEqual(ctx.state['preprints']['incomplete_since'], '2026-12-24')

    def test_time_running_out_keeps_what_was_read_and_starts_there_next_time(self):
        # Time for Europe PMC, PsyArXiv and three pages of bioRxiv (the clock is read twice a request);
        # then under three seconds are left.
        ctx = Ctx(servers(), clock=Clock([60] * 14 + [2]))
        papers = preprints.fetch(ctx)
        self.assertEqual(dois(papers), sorted([STANFORD, VAGUS, CORTICAL]), 'what was read before the limit is kept')
        self.assertEqual(ctx.net.count('biorxiv'), 3)
        line = ctx.status['sources']['preprints']
        self.assertIn('medRxiv neurology: the time allowed ran out', line['why'])
        self.assertTrue(line['ok'], 'a slow day is a doubt, not a failure')
        self.assertEqual(line['incomplete_since'], TODAY)
        # The next run begins with the categories that were not reached.
        again = Ctx(servers(), today='2026-12-25', state=ctx.state)
        preprints.fetch(again)
        first = [request['url'] for request in again.net.asked if request['source'] == 'biorxiv'][0]
        self.assertIn('/2026-12-11/2026-12-25/0/json?category=neurology', first)
        self.assertEqual((again.status['sources']['preprints']['why'], again.status['sources']['preprints']['incomplete_since']),
                         ('', None))

    def test_psyarxiv_dois_are_folded_into_one(self):
        key = preprints._same_paper_key
        self.assertEqual(len(set(key(doi) for doi in ('10.31234/osf.io/6ujnt_v1', '10.31234/osf.io/6ujnt', '10.31234/6ujnt_v3',
                                                      '10.31234/6ujnt'))), 1)
        self.assertNotEqual(key('10.31234/6ujnt'), key('10.31234/h42q2_v1'))
        self.assertEqual(key('10.64898/2026.12.18.26370924'), '10.64898/2026.12.18.26370924')

        def change(source, url, params):
            if source == 'psyarxiv':
                reply = psyarxiv_reply(url)
                for item in reply['results']:
                    if item['doi'].startswith('10.31234/7x3ju') or item['doi'] == '10.31234/sf8yf_v2':
                        item['title'] = 'Invented title: transcranial stimulation and craving (' + item['id'] + ')'
                return reply
            if source == 'europepmc':
                reply = load('europepmc_search.json')
                for item in reply['resultList']['result']:
                    if item['doi'].startswith('10.31234/7x3ju'):
                        item['title'] = 'Invented title: transcranial stimulation and craving (as Europe PMC has it)'
                return reply
        ctx = Ctx(servers(change))
        papers = [paper for paper in preprints.fetch(ctx) if paper['source'] == 'psyarxiv']
        self.assertEqual(dois(papers), ['10.31234/7x3ju', '10.31234/sf8yf'],
                         'one paper each, under the DOI without a version, although 7x3ju arrives three times')
        first = [paper for paper in papers if paper['doi'] == '10.31234/7x3ju'][0]
        self.assertEqual(first['title'], 'Invented title: transcranial stimulation and craving (7x3ju)',
                         "PsyArXiv's own record is preferred to Europe PMC's copy")
        self.assertEqual(first['url'], 'https://www.psyarxiv.org/preprint/7x3ju')
        self.assertEqual((first['created'], first['language'], first['journal']), ('2026-12-23', ['eng'], 'PsyArXiv'))

    def test_psyarxiv_only_returns_the_look_back(self):
        def change(source, url, params):
            if source == 'psyarxiv':
                reply = psyarxiv_reply(url)
                for item in reply['results']:       # every title on the focus (invented), whatever its date
                    item['title'] = 'Invented title: neuromodulation for compulsive behaviour (' + item['id'] + ')'
                return reply
        ctx = Ctx(servers(change))
        papers = [paper for paper in preprints.fetch(ctx) if paper['source'] == 'psyarxiv']
        self.assertTrue(papers)
        self.assertTrue(all(paper['created'] >= '2026-12-10' for paper in papers),
                        'asked 45 days back, but only the last 14 days are new papers')

    def test_psyarxiv_dead_address_and_empty_replies(self):
        cases = (({'data': [], 'results': [], 'total': 0}, 'PsyArXiv: answered, but found nothing in 45 days'),
                 ({'data': [], 'links': {'meta': {'total': 0}}}, 'not a list of preprints'),       # the old address
                 ({'total': 3, 'results': []}, 'said it found 3 preprints but listed none'),
                 (ERROR_PAGE, 'not the data asked for'))
        for reply, expected in cases:
            def change(source, url, params, reply=reply):
                if source == 'psyarxiv':
                    return reply
            ctx = Ctx(servers(change))
            papers = preprints.fetch(ctx)
            self.assertEqual(len(papers), 3, 'the other routes still deliver')
            self.assertIn(expected, ctx.status['sources']['preprints']['why'])
            self.assertFalse(ctx.status['sources']['preprints']['ok'])

    def test_psyarxiv_older_than_asked_and_unsafe_links(self):
        def old(source, url, params):
            if source == 'psyarxiv':
                reply = psyarxiv_reply(url)
                reply['results'][0]['firstPostedAt'] = '2025-01-05 10:00:00'      # invented date
                return reply
        ctx = Ctx(servers(old))
        preprints.fetch(ctx)
        self.assertIn('listed preprints older than asked for (2025-01-05)', ctx.status['sources']['preprints']['why'])

        def hostile(source, url, params):
            if source == 'psyarxiv':
                reply = psyarxiv_reply(url)
                for item, path in zip(reply['results'], ('javascript:alert(1)', '//example.invalid/x', '/preprint/../x')):
                    item['title'] = 'Invented title: deep brain stimulation for depression (' + item['id'] + ')'
                    item['firstPostedAt'] = '2026-12-23 09:00:00'
                    item['url'] = path
                return reply
        ctx = Ctx(servers(hostile))
        links = [paper['url'] for paper in preprints.fetch(ctx) if paper['source'] == 'psyarxiv']
        self.assertTrue(links)
        self.assertEqual(set(links), set(['']), 'fetched text is never used as an address')
        self.assertEqual(preprints._server_page('medrxiv', '10.64898/x"><script>', '1'), '')
        self.assertEqual(preprints._server_page('psyarxiv', '10.31234/abcde', '1'), '')

    def test_europe_pmc_empty_thin_stale_or_broken(self):
        def thin(source, url, params):
            return None
        conf = settings()
        conf['preprints']['europe_pmc']['papers_a_day'] = 5
        ctx = Ctx(servers(thin), conf=conf)
        papers = preprints.fetch(ctx)
        self.assertIn(CORTICAL, dois(papers), 'a thin reply is doubted, but its papers are kept')
        self.assertIn('Europe PMC: found 6 preprints in 46 days, where about 230 are usual', ctx.status['sources']['preprints']['why'])

        empty = {'version': '6.9', 'hitCount': 0, 'resultList': {'result': []}}
        for reply, expected in ((empty, 'Europe PMC: answered, but found nothing in 46 days'),
                                (ERROR_PAGE, 'Europe PMC: sent a page that is not the data asked for'),
                                ({'hitCount': '6'}, 'Europe PMC: the reply is not a list of results')):
            def change(source, url, params, reply=reply):
                if source == 'europepmc':
                    return reply
            ctx = Ctx(servers(change))
            papers = preprints.fetch(ctx)
            self.assertEqual(dois(papers), sorted([STANFORD, VAGUS]))
            self.assertIn(expected, ctx.status['sources']['preprints']['why'])

        # The same saved reply, read a fortnight later: its newest preprint is then too old.
        late = Ctx(servers(), today='2027-01-12')
        preprints.fetch(late)
        self.assertIn('Europe PMC: the newest preprint listed is from 2026-12-23', late.status['sources']['preprints']['why'])

    def test_titles_keep_only_harmless_markup(self):
        clean = preprints._clean_title
        self.assertEqual(clean('<i>PPP2R5D</i>  -related parkinsonism'), '<i>PPP2R5D</i> -related parkinsonism')
        self.assertEqual(clean('A <span class="x">title</span> with <I CLASS="y">p</I> < .001 and r > .5<br/>'),
                         'A title with <i>p</i> < .001 and r > .5')
        self.assertEqual(clean('<script>alert(1)</script>'), '<script>alert(1)</script>',
                         'unknown tags are left as text for the page to show as text')
        self.assertEqual(preprints._clean_doi('https://doi.org/10.1002/ABC\u20101'), '10.1002/abc-1')
        self.assertEqual(preprints._clean_doi('NA'), '')

    def test_missing_patterns_stop_with_a_plain_reason(self):
        conf = settings()
        del conf['patterns']['focus_condition']
        with self.assertRaises(preprints.PreprintsError) as caught:
            preprints.fetch(Ctx(servers(), conf=conf))
        self.assertIn('title patterns in job/settings.json', caught.exception.reason)

    @unittest.skipIf(real_net is None, 'job/lib/net.py is not here')
    def test_the_empty_replies_of_the_break_option_count_as_failures(self):
        def change(source, url, params):
            return real_net.empty_reply(source, url, params)
        first = Ctx(servers())
        preprints.fetch(first)
        with self.assertRaises(preprints.PreprintsError) as caught:
            preprints.fetch(Ctx(servers(change), today='2026-12-25', state=first.state))
        self.assertIn('listed nothing for days on which it listed papers before', caught.exception.reason)
        self.assertIn('PsyArXiv: answered, but found nothing', caught.exception.reason)
        self.assertIn('Europe PMC: answered, but found nothing', caught.exception.reason)
        with self.assertRaises(preprints.PreprintsError):
            preprints.fetch(Ctx(servers(lambda source, url, params: real_net.ERROR_PAGE)))


# ---------------------------------------------------------------------- a stand-in trial registry

class Registry(object):
    """Answers like ClinicalTrials.gov, from the trials in the saved replies.

    Invented trials get numbers below NCT00000102, which the real registry never gave out.
    """

    def __init__(self):
        self.studies = {}
        for name in ('trials_by_number.json', 'trials_active.json'):
            for study in load(name)['studies']:
                self.studies[study['protocolSection']['identificationModule']['nctId']] = study
        self.page = 1000

    def change(self, number, status=None, completion=None, results=None, why=None, updated=None):
        """An invented change to one trial's record."""
        module = self.studies[number]['protocolSection']['statusModule']
        if status:
            module['overallStatus'] = status
        if completion:
            module['primaryCompletionDateStruct'] = {'date': completion}
        if results:
            module['resultsFirstPostDateStruct'] = {'date': results}
        if why:
            module['whyStopped'] = why
        if updated:
            module['lastUpdatePostDateStruct'] = {'date': updated}

    def add(self, number, title, conditions, interventions, first):
        """An invented trial."""
        self.studies[number] = {'protocolSection': {
            'identificationModule': {'nctId': number, 'briefTitle': title},
            'statusModule': {'overallStatus': 'RECRUITING', 'primaryCompletionDateStruct': {'date': '2029-06'},
                             'studyFirstPostDateStruct': {'date': first}, 'lastUpdatePostDateStruct': {'date': first}},
            'conditionsModule': {'conditions': conditions},
            'designModule': {'enrollmentInfo': {'count': 12}},
            'armsInterventionsModule': {'interventions': [{'name': name} for name in interventions]}}}

    def answer(self, source, url, params):
        assert source == 'trials' and url.startswith('https://clinicaltrials.gov/api/v2/studies?'), url
        if 'filter.ids' in params:
            wanted = params['filter.ids'].split('|')
            found = [study for number, study in sorted(self.studies.items()) if number in wanted]
        else:
            assert params.get('filter.overallStatus') == ACTIVE_ONLY, 'only active trials should be asked for'
            assert 'NOT osteochondritis' in params.get('query.cond', '') and params.get('query.intr'), 'the search was not sent'
            found = [study for number, study in sorted(self.studies.items())
                     if study['protocolSection']['statusModule']['overallStatus'] in ACTIVE_ONLY.split('|')]
        start = int(params.get('pageToken') or 0)
        reply = {'studies': copy.deepcopy(found[start:start + self.page])}
        if start == 0:
            reply['totalCount'] = len(found)
        if start + self.page < len(found):
            reply['nextPageToken'] = str(start + self.page)
        return reply


def texts(ctx):
    return [notice['text'] for notice in ctx.status.get('notices', []) if notice.get('kind') == 'trial']


class TrialTests(unittest.TestCase):

    def first_run(self, registry=None):
        registry = registry or Registry()
        ctx = Ctx(registry.answer, today=TRIAL_DAY)
        trials.run(ctx)
        return registry, ctx

    def test_first_run_records_without_announcing(self):
        registry, ctx = self.first_run()
        self.assertEqual(ctx.status.get('notices'), [], 'the first sight of a trial is never a notice')
        known = ctx.state['trials']['known']
        self.assertEqual(sorted(known), ['NCT04806516', 'NCT05371041', 'NCT05659082', 'NCT06423430', 'NCT06628752',
                                         'NCT07108257', 'NCT07341230'],
                         'the four watched trials and the three surgical ones are followed; the others are not')
        self.assertEqual(known['NCT06423430'], ['RECRUITING', '2027-04', '', '2026-12-30'])
        self.assertEqual(known['NCT05371041'][2], '2026-09-25', 'results posted before the first run are old news')
        self.assertEqual(len(ctx.net.asked), 1, 'one request on an ordinary day')
        self.assertEqual((ctx.state['trials']['count'], ctx.state['trials']['since'], ctx.state['trials']['newest']),
                         (12, '2026-11-30', '2026-12-28'))
        line = ctx.status['sources']['trials']
        self.assertEqual((line['ok'], line['why'], line['newest'], line['last_ok']), (True, '', '2026-12-28', '2026-12-30T07:41:12Z'))
        json.dumps(ctx.state)

    def test_newly_registered_trials_join_the_questions_they_match(self):
        registry, ctx = self.first_run()
        report = dict((name, [row['nct'] for row in entry['to_report']]) for name, entry in ctx.living['questions'].items())
        self.assertEqual(report, {'Q1': [], 'Q2': ['NCT08014175'], 'Q8': ['NCT07995676', 'NCT07975058'],
                                  'Q12': ['NCT08014175', 'NCT07975058']})
        self.assertEqual(ctx.living['questions']['Q2']['to_report'][0],
                         {'nct': 'NCT08014175', 'status': 'recruiting', 'completion': '2027-06',
                          'what': 'Accelerated Continuous Theta-Burst Stimulation Over the Pre-SMA in Treatment-Resistant '
                                  'Obsessive-Compulsive Disorder, n=20'})

    def test_to_report_is_capped_newest_first_and_leaves_other_lists_alone(self):
        registry = Registry()
        for index in range(10):
            registry.add('NCT000000%02d' % (index + 1), 'Invented trial %d: theta-burst stimulation' % index, ['Depression'],
                         ['Theta-burst stimulation'], '2026-12-%02d' % (10 + index))
        living = {'questions': {'Q12': {'newest': ['10.1/kept'], 'to_report': [{'nct': 'NCT00000099'}]}}}
        ctx = Ctx(registry.answer, today=TRIAL_DAY, living=living)
        trials.run(ctx)
        rows = ctx.living['questions']['Q12']['to_report']
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]['nct'], 'NCT08014175', 'the trial posted on 28 December comes first')
        self.assertEqual([row['nct'] for row in rows[1:4]], ['NCT00000010', 'NCT00000009', 'NCT00000008'])
        self.assertEqual(ctx.living['questions']['Q12']['newest'], ['10.1/kept'])

    def test_changes_to_watched_and_surgical_trials_become_notices(self):
        registry, first = self.first_run()
        registry.change('NCT06423430', completion='2028-01', updated='2026-12-30')                   # watched: the date moves
        registry.change('NCT04806516', results='2026-12-30')                                        # watched: results posted
        registry.change('NCT05659082', status='RECRUITING')                                         # surgical: status changes
        registry.change('NCT07108257', status='TERMINATED', why='Invented reason: recruitment was too slow.')   # surgical: stops
        registry.change('NCT07217223', status='COMPLETED')                                          # neither: stays silent
        old = {'kind': 'retracted', 'pmid': '16541076', 'label': 'An older notice', 'text': 'Kept as it is.', 'since': '2026-12-31'}
        ctx = Ctx(registry.answer, today='2026-12-31', state=first.state, status={'notices': [dict(old)]})
        trials.run(ctx)
        self.assertEqual(sorted(texts(ctx)), sorted([
            'The trial \u201cTreatment ResistAnt Depression Subcallosal CingulatE Network DBS (TRANSCEND)\u201d (NCT06423430) '
            'now expects completion in January 2028 (it was April 2027).',
            'The trial \u201cPhase II Adaptive Deep Brain Stimulation for Obsessive-Compulsive Disorder\u201d (NCT04806516) '
            'has posted results.',
            'The trial \u201cVentral Capsulotomy for Intractable OCD\u201d (NCT05659082) is now recruiting.',
            'The trial \u201cMagnetic Resonance-Guided Focused Ultrasound Bilateral Capsulotomy for the Treatment of '
            'Refractory Bipolar Depression\u201d (NCT07108257) was stopped early. Reason given: '
            '\u201cInvented reason: recruitment was too slow\u201d.']))
        self.assertNotIn('NCT07217223', json.dumps(ctx.status['notices']), 'a trial that is neither watched nor surgical stays silent')
        notice = [n for n in ctx.status['notices'] if n.get('nct') == 'NCT05659082'][0]
        self.assertEqual(notice, {'kind': 'trial', 'pmid': '', 'nct': 'NCT05659082', 'since': '2026-12-31',
                                  'label': 'Ventral Capsulotomy for Intractable OCD', 'text': notice['text']})
        self.assertIn(old, ctx.status['notices'], "another part's notice is left alone")
        # The trial that left the active list was asked for by number: its absence alone proves nothing.
        self.assertEqual(len(ctx.net.asked), 2)
        self.assertEqual(ctx.net.asked[1]['params'].get('filter.ids'), 'NCT07108257')
        self.assertEqual(ctx.state['trials']['known']['NCT07108257'][0], 'TERMINATED')
        self.assertEqual(ctx.state['trials']['known']['NCT06423430'], ['RECRUITING', '2028-01', '', '2026-12-31'])

        # The same day again, and the next day: nothing new to say, and nothing said twice.
        again = Ctx(registry.answer, today='2026-12-31', state=ctx.state, status=ctx.status)
        trials.run(again)
        self.assertEqual(len(texts(again)), 4)
        next_day = Ctx(registry.answer, today='2027-01-01', state=ctx.state, status={'notices': []})
        trials.run(next_day)
        self.assertEqual(len(texts(next_day)), 4, 'the notices come back from the memory if the status file lost them')
        self.assertEqual(len(next_day.net.asked), 1, 'an ended trial is asked about once a week, not every day')

        # A week later the ended trial is asked about again; when its results are posted that is news, once.
        registry.change('NCT07108257', results='2027-01-06')
        registry.change('NCT08014175', updated='2027-01-06')
        week = Ctx(registry.answer, today='2027-01-07', state=ctx.state, status=next_day.status)
        trials.run(week)
        self.assertEqual(len(week.net.asked), 2)
        self.assertEqual(texts(week)[0], 'The trial \u201cMagnetic Resonance-Guided Focused Ultrasound Bilateral Capsulotomy for the '
                                         'Treatment of Refractory Bipolar Depression\u201d (NCT07108257) has posted results.')
        self.assertNotIn('NCT07108257', week.state['trials']['known'], 'a trial that has reported is no longer followed')

        # After 90 days the notices of 31 December are gone; the one of 7 January stays.
        registry.change('NCT08014175', updated='2027-04-03')
        later = Ctx(registry.answer, today='2027-04-04', state=ctx.state, status=week.status)
        trials.run(later)
        self.assertEqual([notice['since'] for notice in later.status['notices'] if notice['kind'] == 'trial'], ['2027-01-07'])

    def test_only_the_chosen_kinds_of_change_are_announced(self):
        registry, first = self.first_run()
        registry.change('NCT06423430', completion='2028-01')
        registry.change('NCT05659082', status='RECRUITING')
        conf = settings()
        conf['trials']['notice_changes'] = ['status', 'results']
        ctx = Ctx(registry.answer, today='2026-12-31', state=first.state, conf=conf)
        trials.run(ctx)
        self.assertEqual([notice['nct'] for notice in ctx.status['notices']], ['NCT05659082'])
        self.assertEqual(ctx.state['trials']['known']['NCT06423430'][1], '2028-01', 'the new date is remembered all the same')

    def test_a_watched_trial_outside_the_active_list_is_looked_up_by_number(self):
        conf = settings()
        conf['trials']['watched'] += ['NCT06963476', 'NCT00000000']       # one has finished; one the registry does not know
        registry = Registry()
        ctx = Ctx(registry.answer, today=TRIAL_DAY, conf=conf)
        trials.run(ctx)
        self.assertEqual(ctx.net.asked[1]['params']['filter.ids'], 'NCT00000000|NCT06963476')
        known = ctx.state['trials']['known']
        self.assertEqual(known['NCT06963476'][:3], ['COMPLETED', '2025-11', '2026-12-21'])
        self.assertEqual(known['NCT00000000'][0], 'NOT_LISTED')
        self.assertEqual(texts(ctx), [], 'still the first sight: no notice')
        next_day = Ctx(registry.answer, today='2026-12-31', state=ctx.state, conf=conf)
        trials.run(next_day)
        self.assertEqual(len(next_day.net.asked), 1, 'a number the registry does not know is not asked for every day')

    def test_replies_that_cannot_be_believed(self):
        registry, first = self.first_run()
        before = json.dumps(first.state, sort_keys=True)
        hollow = {'studies': [], 'totalCount': 0}
        stray = registry.answer('trials', 'https://clinicaltrials.gov/api/v2/studies?x', {'filter.ids': 'NCT06963476'})
        mixed = registry.answer('trials', 'https://clinicaltrials.gov/api/v2/studies?x', {'filter.overallStatus': ACTIVE_ONLY,
                                'query.cond': 'x NOT osteochondritis', 'query.intr': 'y'})
        mixed['studies'] += stray['studies']
        mixed['totalCount'] += 1
        short = copy.deepcopy(mixed)
        short['studies'] = short['studies'][:5]
        cases = ((hollow, 'ClinicalTrials.gov answered, but listed no trial at all'),
                 (ERROR_PAGE, 'sent a page that is not the data asked for'),
                 ({'error': 'x'}, 'holds no list of trials'),
                 (mixed, 'ignored the request for active trials only (NCT06963476 is listed as completed)'),
                 (short, 'listed 5 of the 13 trials it found'),
                 (SourceError('trials', 'clinicaltrials.gov refused the request (403)'), 'clinicaltrials.gov refused the request (403)'))
        for reply, expected in cases:
            ctx = Ctx(lambda source, url, params, reply=reply: reply, today='2026-12-31',
                      state=json.loads(before), status={'notices': []})
            with self.assertRaises(trials.TrialsError) as caught:
                trials.run(ctx)
            self.assertIn(expected, caught.exception.reason)
            state = ctx.state['trials']
            self.assertEqual(state['known'], first.state['trials']['known'], 'a bad reply changes nothing that is remembered')
            self.assertEqual((state['incomplete_since'], ctx.status['notices']), ('2026-12-31', []))
        # A reply with far fewer trials than last time is a cut reply, not a wave of endings.
        state = json.loads(before)
        state['trials']['count'] = 624
        with self.assertRaises(trials.TrialsError) as caught:
            trials.run(Ctx(registry.answer, today='2026-12-31', state=state))
        self.assertIn('listed 12 active trials, where 624 were listed last time', caught.exception.reason)

    def test_the_knee_condition_is_left_out(self):
        registry = Registry()
        registry.add('NCT00000011', 'Invented trial: surgery or stimulation for OCD of the knee',
                     ['Osteochondritis Dissecans'], ['Deep brain stimulation'], '2026-12-29')
        ctx = Ctx(registry.answer, today=TRIAL_DAY)
        trials.run(ctx)
        self.assertNotIn('NCT00000011', json.dumps([ctx.living, ctx.state]),
                         'osteochondritis dissecans is not obsessive-compulsive disorder')

    def test_long_lists_are_read_page_by_page(self):
        registry = Registry()
        registry.page = 5
        ctx = Ctx(registry.answer, today=TRIAL_DAY)
        trials.run(ctx)
        self.assertEqual(ctx.state['trials']['count'], 12)
        self.assertEqual([request['params'].get('pageToken') for request in ctx.net.asked], [None, '5', '10'])

    def test_a_failed_look_up_keeps_what_the_list_showed(self):
        registry, first = self.first_run()
        registry.change('NCT06423430', completion='2028-01')
        registry.change('NCT07108257', status='COMPLETED')

        def answer(source, url, params):
            if 'filter.ids' in params:
                return SourceError('trials', 'no full reply within 45 seconds')
            return registry.answer(source, url, params)
        ctx = Ctx(answer, today='2026-12-31', state=first.state)
        with self.assertRaises(trials.TrialsError) as caught:
            trials.run(ctx)
        self.assertIn('1 trials outside the active list could not be looked up (no full reply within 45 seconds)',
                      caught.exception.reason)
        self.assertEqual([notice['nct'] for notice in ctx.status['notices']], ['NCT06423430'])
        self.assertEqual(ctx.state['trials']['known']['NCT07108257'][0], 'RECRUITING',
                         'the trial that left the list keeps its last known status until its record is read')

    def test_a_registry_that_has_stopped_moving_is_reported(self):
        registry, first = self.first_run()
        ctx = Ctx(registry.answer, today='2027-02-01', state=first.state)
        with self.assertRaises(trials.TrialsError) as caught:
            trials.run(ctx)
        self.assertIn('ClinicalTrials.gov has updated no trial in this list since 2026-12-28', caught.exception.reason)

    def test_small_pieces(self):
        self.assertEqual([trials._month(text) for text in ('2027-04', '2030-10-18', '', '2027-13')],
                         ['April 2027', 'October 2030', 'an unknown month', '2027-13'])
        pattern = re.compile(trials.SURGICAL, re.I)
        for text in ('Deep Brain Stimulation for OCD', 'Gamma Knife capsulotomy', 'MR-guided focused ultrasound capsulotomy',
                     'LINAC radiosurgical anterior capsulotomy', 'Laser Interstitial Thermal Therapy', 'bilateral anterior cingulotomy'):
            self.assertTrue(pattern.search(text), text)
        for text in ('Low-intensity focused ultrasound for gambling disorder', 'Accelerated theta-burst stimulation',
                     'Transcutaneous auricular vagus nerve stimulation', 'Temporal interference stimulation'):
            self.assertFalse(pattern.search(text), text)
        self.assertIsNone(trials._trial({'protocolSection': {'identificationModule': {'nctId': 'NCT1'}}}))

    @unittest.skipIf(real_net is None, 'job/lib/net.py is not here')
    def test_the_empty_reply_of_the_break_option_counts_as_a_failure(self):
        for reply in (real_net.empty_reply('trials', 'https://clinicaltrials.gov/api/v2/studies', {}), real_net.ERROR_PAGE):
            with self.assertRaises(trials.TrialsError):
                trials.run(Ctx(lambda source, url, params, reply=reply: reply))


class RepositoryTests(unittest.TestCase):

    def test_saved_replies_hold_no_abstract(self):
        """Abstracts are not republished: in the saved replies their place is taken by invented text."""
        def walk(node, name):
            if isinstance(node, dict):
                for key, value in node.items():
                    if isinstance(value, str) and ('abstract' in key.lower() or key == 'snippet'):
                        self.assertTrue('Invented' in value[:60], '%s holds text under "%s" that is not marked as invented' % (name, key))
                    walk(value, name)
            elif isinstance(node, list):
                for item in node:
                    walk(item, name)
        names = sorted(name for name in os.listdir(FIXTURES) if name.endswith('.json'))
        self.assertTrue(len(names) >= 12)
        for name in names:
            walk(load(name), name)

    def test_the_settings_file_still_has_what_these_parts_read(self):
        path = os.path.join(ROOT, 'job', 'settings.json')
        if not os.path.exists(path):
            self.skipTest('job/settings.json is not here')
        with open(path, encoding='utf-8') as handle:
            real = json.load(handle)
        for name in ('stimulation_or_lesion', 'human_recording', 'focus_condition'):
            self.assertIn(name, real['patterns'], 'preprints.py needs the pattern "%s"' % name)
        self.assertTrue(preprints._title_pairs(real))
        rx = real['preprints']['biorxiv_medrxiv']
        for part in ('{server}', '{from}', '{to}', '{cursor}', '{category}'):
            self.assertIn(part, rx['address'])
        self.assertTrue(rx['address'].startswith('https://api.biorxiv.org/'), 'api.medrxiv.org ignores the category')
        self.assertTrue(all(len(pair) == 2 for pair in rx['categories']))
        self.assertIn('{q}', real['preprints']['psyarxiv']['address'])
        self.assertIn('psyarxiv.org', real['preprints']['psyarxiv']['address'], 'the old OSF address answers with nothing new')
        self.assertIn('FIRST_PDATE:[{from} TO {to}]', real['preprints']['europe_pmc']['query'])
        self.assertTrue(real['preprints']['europe_pmc']['look_back_days'] >= 45)
        self.assertIn('NOT osteochondritis', real['trials']['query.cond'], '"OCD" alone also finds a knee condition')
        self.assertTrue(all(re.match(r'^NCT\d{8}$', number) for number in real['trials']['watched']))


if __name__ == '__main__':
    unittest.main()
