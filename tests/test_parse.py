#!/usr/bin/env python3
"""Reading what the sources send: PubMed's XML, its search replies, Crossref's records.

    python3 tests/test_parse.py        (or: python3 tests/run.py parse)

These tests call the job's own readers (job/lib/pubmed.py, job/lib/crossref.py) on the saved replies
in tests/fixtures/replies. The replies are real in everything but the abstracts, which are invented.
They hold the records that are hard to read:

    a report that PubMed sends as a book record, with no journal            PMID 43222470
    a paper whose "pubmed" date is 2016 and whose "entrez" date is 2026     43122220
    a title with a subscript, and one with a superscript                    43186734, 43148807
    an abstract with MathML                                                 43219637
    a group author whose name field carries an email address                39814019
    an ID that PubMed does not know and leaves out without a word           99999999 (invented)
    a Crossref title with line breaks and tags                              DOI 10.1515/revneuro-2026-0087

They also check that a reply is judged before it is trusted: a web page sent as a normal reply, an
empty reply of each kind, a search cut at 9,999 papers, and a search term PubMed no longer knows.
"""
import json
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402

desk.use_job_code()
HAVE = desk.have_replies()
if HAVE:
    from lib import crossref, pubmed                   # noqa: E402
    from lib.net import Net, SourceError               # noqa: E402

GROUP = 'Major Depressive Disorder Working Group of the Psychiatric Genomics Consortium'


def saved(name):
    with open(os.path.join(desk.REPLIES, name), 'rb') as handle:
        return handle.read()


class Canned(object):
    """A door to the internet that gives the same reply to every request."""

    def __init__(self, body):
        self.body, self.count = body, 0

    def get(self, source, url, params=None, post=False, deadline=60):
        self.count += 1
        return self.body


class Ctx(object):
    """As much of the job's surroundings as a reader needs."""

    def __init__(self, net):
        self.net = net
        self.settings = desk.read_json(desk.SETTINGS)        # the frozen settings the replies were saved with


@unittest.skipUnless(HAVE, 'tests/fixtures/replies or job/ is not here')
class Reading(unittest.TestCase):
    longMessage = False

    @classmethod
    def setUpClass(cls):
        cls.about = desk.read_json(desk.ASKED)['saved']
        cls.xml = saved(cls.about['hard_records']['file'])
        cls.records, cls.skipped = pubmed.parse(cls.xml)
        cls.by_pmid = dict((record['pmid'], record) for record in cls.records)

    def record(self, pmid):
        self.assertIn(pmid, self.by_pmid, 'PubMed ID %s is in the saved reply but the reader did not return it.' % pmid)
        return self.by_pmid[pmid]


class PubMedRecords(Reading):

    def test_book_record_is_skipped_on_purpose(self):
        """A report sent as a book record is skipped on purpose (43222470)"""
        self.assertIn(b'<PubmedBookArticle>', self.xml, 'The saved reply holds no book record, so this test proves nothing.')
        self.assertEqual(self.skipped, ['43222470'], 'The reader should name the book record as skipped; it names %s.' % self.skipped)
        self.assertNotIn('43222470', self.by_pmid, 'The book record came back as if it were a paper.')

    def test_ids_asked_are_compared_with_ids_returned(self):
        """PubMed leaves out an ID it does not know; the job notices"""
        ctx = Ctx(Net(fixtures=desk.REPLIES))
        ids = self.about['hard_records']['ids']
        records, skipped, missing = pubmed.fetch_some(ctx, ids)
        self.assertEqual(missing, ['99999999'], 'One ID was not returned (99999999). The job reports %s as missing.' % missing)
        self.assertEqual(skipped, ['43222470'], 'The book record should count as skipped, not as missing; skipped is %s.' % skipped)
        self.assertEqual(len(records), len(ids) - 2, '%d records came back for %d IDs, one unknown and one a book.' % (len(records), len(ids)))
        with self.assertRaises(SourceError, msg='fetch() did not refuse a reply that lacks a paper it asked for.') as caught:
            pubmed.fetch(ctx, ids)
        self.assertIn('99999999', caught.exception.reason, 'The reason does not name the missing ID: %s' % caught.exception.reason)

    def test_entrez_date_is_the_day_pubmed_listed_it(self):
        """The day PubMed listed a paper is the date marked "entrez", not the one marked "pubmed" (43122220)"""
        record = self.record('43122220')
        self.assertEqual(record['entrez'], '2026-12-02', 'The reader gives %s as the entrez date.' % record['entrez'])
        self.assertTrue(record['history'].get('pubmed', '').startswith('2016'),
                        'The saved record no longer has a "pubmed" date in 2016 (%s), so this test proves nothing.' % record['history'].get('pubmed'))
        done = pubmed.complete(dict(record))
        self.assertEqual(done['created'], '2026-12-02', 'The job takes %s as the day the paper was listed; it must be 2026-12-02.' % done['created'])

    def test_title_keeps_its_subscript(self):
        """A subscript in a title is kept: 5-HT<sub>7</sub> (43186734)"""
        self.assertIn(b'5-HT<sub>7</sub>', self.xml, 'The saved reply no longer has the subscript, so this test proves nothing.')
        title = self.record('43186734')['title']
        self.assertIn('5-HT<sub>7</sub>', title, 'PubMed sends the title with <sub>7</sub>. The reader returns "%s": the subscript is '
                      'gone, so the page will show 5-HT7. Titles are to keep the tags i, b, u, sub, sup, em and strong.' % title)

    def test_title_keeps_its_superscript(self):
        """A superscript in a title is kept: <sup>13</sup>C (43148807)"""
        self.assertIn(b'<sup>13</sup>C', self.xml, 'The saved reply no longer has the superscript, so this test proves nothing.')
        title = self.record('43148807')['title']
        self.assertIn('<sup>13</sup>C', title, 'PubMed sends the title with <sup>13</sup>. The reader returns "%s".' % title)

    def test_other_tags_in_a_title_are_dropped_by_name(self):
        """Tags the page does not allow are dropped from a title; text such as "p < .001" stays"""
        from lib import merge
        shown = merge.display_title('Effect of <i>in vivo</i> <span class="x">DBS</span> with p < .001 and <script>alert(1)</script>n > 3')
        self.assertEqual(shown, 'Effect of <i>in vivo</i> DBS with p < .001 and alert(1)n > 3')

    def test_email_address_in_a_group_name_is_dropped(self):
        """A group author's name loses the email address that PubMed's field carries (39814019)"""
        self.assertIn(b'Electronic address: working.group@example.org', self.xml,
                      'The saved reply no longer has an address in the group\'s name, so this test proves nothing.')
        authors = self.record('39814019')['authors']
        self.assertEqual(authors[0].get('collective'), GROUP, 'The first author comes back as "%s".' % authors[0].get('collective'))
        self.assertNotIn('@', json.dumps(authors), 'An email address is still in the authors: %s' % json.dumps(authors)[:200])

    def test_mathml_in_an_abstract_is_read_as_text(self):
        """MathML inside an abstract is read as its text, with no tag left (43219637)"""
        self.assertIn(b'<mml:math', self.xml, 'The saved reply no longer has MathML, so this test proves nothing.')
        text = ' '.join(section['text'] for section in self.record('43219637')['abstract'])
        self.assertRegex(text, r'n\s*=\s*40', 'The numbers inside the MathML are lost: %s' % text[:200])
        self.assertNotRegex(text, r'<|mml:', 'Markup is left in the abstract: %s' % text[:200])

    def test_sections_and_their_labels(self):
        """An abstract in sections keeps every section and its label (43154659)"""
        labels = [section['label'] for section in self.record('43154659')['abstract']]
        self.assertEqual(labels, ['BACKGROUND', 'OBJECTIVE', 'METHODS', 'FINDINGS', 'CONCLUSIONS', 'CLINICAL IMPLICATIONS'])

    def test_links_to_other_records(self):
        """The links PubMed gives are read: published version of a preprint, correction of a paper"""
        notices = [(notice['type'], notice['pmid']) for notice in self.record('43154659')['notices']]
        self.assertIn(('UpdateOf', '42326824'), notices, 'The link from the published paper to its preprint is missing: %s' % notices)
        erratum = self.record('43118762')
        self.assertIn('ErratumFor', [notice['type'] for notice in erratum['notices']], 'The corrigendum does not say what it corrects.')
        self.assertEqual(erratum['abstract'], [], 'A record without an abstract should have none; it has %s.' % erratum['abstract'])
        self.assertIn('Published Erratum', erratum['pubtypes'])

    def test_doi_is_made_plain(self):
        """A DOI is stored in lower case, without its doi.org prefix, with plain hyphens"""
        self.assertEqual(pubmed.norm_doi('https://doi.org/10.1002/ABC\u20101'), '10.1002/abc-1')
        self.assertEqual(pubmed.complete({'pmid': '1', 'doi': '', 'entrez': '2026-12-01'})['id'], 'pmid:1')
        self.assertEqual(self.record('43103436')['doi'], '10.1016/s1474-4422(26)00391-1')


class JudgingReplies(Reading):

    def test_a_search_reply_is_read(self):
        """A saved search reply gives a count and that many IDs"""
        reply = pubmed.search(Ctx(Canned(saved(self.about['focus_search']))), 'anything')
        self.assertTrue(reply['count'] > 0 and reply['count'] == len(reply['ids']) and all(pmid.isdigit() for pmid in reply['ids']),
                        'The saved reply of the focus search was read as %d papers and %d IDs.' % (reply['count'], len(reply['ids'])))

    def test_a_web_page_is_not_data(self):
        """A web page sent as a normal reply is refused by every reader"""
        page = saved(self.about['error_page'])
        for what, call in (('the search', lambda: pubmed.search(Ctx(Canned(page)), 'anything')),
                           ('the reader of papers', lambda: pubmed.parse(page)),
                           ('the fetch', lambda: pubmed.fetch_some(Ctx(Canned(page)), ['1', '2', '3'])),
                           ('the journal watch', lambda: crossref.registered_since(Ctx(Canned(page)), '2026-12-01')),
                           ('the reference list', lambda: crossref.references(Ctx(Canned(page)), '10.5555/none'))):
            with self.assertRaises(SourceError, msg='%s took a web page for data.' % what) as caught:
                call()
            self.assertIn('web page', caught.exception.reason, '%s refused the page but does not say that it was a web page: %s'
                          % (what, caught.exception.reason))

    def test_an_empty_search_reply_is_well_formed_and_empty(self):
        """An empty search reply reads as no papers (the run decides whether that can be true)"""
        reply = pubmed.search(Ctx(Canned(saved(self.about['empty']['esearch']))), 'anything')
        self.assertEqual((reply['count'], reply['ids']), (0, []))

    def test_an_empty_set_of_papers_is_not_what_was_asked_for(self):
        """An empty reply to "send these papers" is refused"""
        empty = saved(self.about['empty']['efetch'])
        self.assertEqual(pubmed.parse(empty), ([], []))
        with self.assertRaises(SourceError, msg='Three papers were asked for and none came; the job accepted that.'):
            pubmed.fetch_some(Ctx(Canned(empty)), ['43186734', '43219637', '39814019'])

    def test_an_empty_reference_list_means_not_deposited_yet(self):
        """A Crossref record without a reference list means "not deposited yet", never "cites nothing\""""
        self.assertIsNone(crossref.references(Ctx(Canned(saved(self.about['empty']['crossref-work']))), '10.5555/none'))

    def test_an_empty_list_from_crossref_is_empty(self):
        """An empty list from Crossref reads as no items (the journal watch decides whether that can be true)"""
        self.assertEqual(crossref.registered_since(Ctx(Canned(saved(self.about['empty']['crossref-list']))), '2026-12-01'), [])

    def test_a_search_cut_at_9999_is_refused(self):
        """A search that found more papers than one reply can hold is refused"""
        body = json.dumps({'esearchresult': {'count': '12000', 'retmax': '9999', 'idlist': [str(40000000 + n) for n in range(9999)]}}).encode('ascii')
        with self.assertRaises(SourceError, msg='A reply cut at 9,999 papers was accepted as complete.'):
            pubmed.search(Ctx(Canned(body)), 'anything')

    def test_a_dropped_search_term_is_noticed(self):
        """A search term that PubMed no longer knows is noticed"""
        body = json.dumps({'esearchresult': {'count': '2', 'idlist': ['1', '2'],
                                             'warninglist': {'phrasesignored': [], 'quotedphrasesnotfound': ['"deep brane stimulation"'], 'outputmessages': []}}}).encode('ascii')
        reply = pubmed.search(Ctx(Canned(body)), 'anything')
        self.assertIn('quotedphrasesnotfound', reply['warnings'], 'The warning is not passed on: %s' % reply['warnings'])
        with self.assertRaises(SourceError, msg='PubMed dropped part of a search and the job trusted the reply.'):
            pubmed.search(Ctx(Canned(body)), 'anything', phrases_must_exist=True)

    def test_a_raw_line_break_in_an_error_text(self):
        """PubMed's error text can hold a raw line break; the reply is still read"""
        body = b'{"esearchresult": {"count": "0", "idlist": [], "ERROR": "first line\nsecond line"}}'
        self.assertEqual(pubmed.search(Ctx(Canned(body)), 'anything')['count'], 0)


class CrossrefRecords(Reading):

    def test_title_with_line_breaks_and_tags(self):
        """A Crossref title with line breaks and tags comes out on one line (PMID 42695707)"""
        doi = self.about['title_with_tags']
        ctx = Ctx(Net(fixtures=desk.REPLIES))
        body = ctx.net.get('crossref', ctx.settings['journal_watch']['address'].rstrip('/') + '/' + doi)
        item = json.loads(body.decode('utf-8'))['message']
        raw = item['title'][0]
        self.assertTrue('\n' in raw and '<i>' in raw, 'The saved title no longer has line breaks and tags, so this test proves nothing.')
        paper = crossref.to_paper(item)
        self.assertEqual(paper['title'], 'Periodic EEG: clinical settings, <i>in vitro</i> models, and potential mechanisms',
                         'The title comes out as "%s".' % paper['title'])
        self.assertEqual(paper['id'], doi)

    def test_only_known_tags_are_removed(self):
        """Only known tags are removed from a title: "p <0.05 and r> 0.3" is text"""
        self.assertEqual(crossref.clean_title('Response at p <0.05 and r> 0.3 in <scp>OCD</scp> after <jats:italic>in vivo</jats:italic> DBS'),
                         'Response at p <0.05 and r> 0.3 in OCD after <i>in vivo</i> DBS')

    def test_the_journal_watch_list(self):
        """The saved list of the journal watch reads into papers, and holds no abstract"""
        items = json.loads(saved(self.about['journal_watch_list']).decode('utf-8'))['message']['items']
        papers = [crossref.to_paper(item) for item in items]
        self.assertTrue(len(papers) > 1000 and all(paper and paper['id'] and paper['title'] and paper['created'] for paper in papers),
                        'Some of the %d saved items do not read into a paper with a DOI, a title and a day.' % len(items))
        ids = set(paper['id'] for paper in papers)
        for doi in self.about['not_in_pubmed']:
            self.assertIn(doi, ids, 'The paper %s is not in the saved list.' % doi)
        abstracts = set(item['abstract'] for item in items if item.get('abstract'))
        self.assertEqual(len(abstracts), 1, 'The saved list holds %d different abstracts; every one should be the same invented sentence.' % len(abstracts))
        self.assertIn('Invented text', abstracts.pop())


class WhatIsSaved(unittest.TestCase):
    """The saved files themselves: nothing in them that may not be public."""
    longMessage = False

    def setUp(self):
        if not desk.have_fixtures():
            self.skipTest('tests/fixtures/records.jsonl is not here')

    def texts(self):
        folder = desk.FIXTURES
        for path, names, files in os.walk(folder):
            for name in sorted(files):
                with open(os.path.join(path, name), 'rb') as handle:
                    yield os.path.relpath(os.path.join(path, name), desk.TESTS), handle.read().decode('utf-8', 'replace')

    def test_no_real_email_address(self):
        """No saved file holds an email address, except invented ones at example.org"""
        address = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')
        for name, text in self.texts():
            found = [one for one in address.findall(text) if not re.search(r'example\.(?:org|com|net)$', one)]
            self.assertEqual(found, [], '%s holds %d email addresses.' % (name, len(found)))

    def test_no_copyright_line_of_an_abstract(self):
        """No saved record carries the copyright line of an abstract"""
        for record in desk.saved_records():
            self.assertEqual(record.get('abstract_copyright', ''), '', 'PubMed ID %s still carries a copyright line.' % record['pmid'])
        for name, text in self.texts():
            self.assertNotIn('<CopyrightInformation>', text, '%s holds the copyright line of an abstract.' % name)

    def test_every_record_has_the_shape_the_job_reads(self):
        """Every saved record has the fields of a parsed PubMed record"""
        need = ('pmid', 'title', 'journal', 'issn', 'pubdate', 'epubdate', 'authors', 'abstract', 'language', 'pubtypes',
                'doi', 'entrez', 'history', 'references', 'notices', 'found_by')
        days = set()
        for record in desk.saved_records():
            missing = [key for key in need if key not in record]
            self.assertEqual(missing, [], 'PubMed ID %s lacks %s.' % (record.get('pmid'), missing))
            self.assertRegex(record['entrez'], r'^\d{4}-\d{2}-\d{2}$')
            if desk.WINDOW_FIRST <= record['entrez'] <= desk.WINDOW_LAST:
                days.add(record['entrez'])
        self.assertEqual(len(days), 27, 'The saved records should cover each of the 27 days of the window; they cover %d.' % len(days))


if __name__ == '__main__':
    desk.main()
