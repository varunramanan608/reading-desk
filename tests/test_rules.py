#!/usr/bin/env python3
"""Six small rules of the daily job, each tested on invented papers.

    python3 tests/test_rules.py        (or: python3 tests/run.py rules)

1. One paper, one card, over time. A published version joins the card its preprint had. But when
   that card is at least "card_again_after_days" old (job/settings.json, under "preprints") and the
   published version earns a card by itself, the card moves to the published version.
2. PubMed sometimes holds one paper (one DOI) under two or three IDs, listed on the same day. It is
   logged once, the other IDs are kept as further names, and a second run adds nothing.
3. `--root DIR` works on a fresh folder: the settings, the reading index and the learned line that
   came with the code are used. A folder with settings of its own is read as a whole repository.
   Settings that are there but damaged stop the run, and the status says why.
4. A reply saved with --record holds no abstract, no piece of one, and no real email address.
5. The learned line (job/learned.json) is one more points line. A repository without that file runs
   without it; a file that cannot be used counts zero, and the job says so. A paper without an
   abstract is judged by the file's second model, the one trained on titles alone.
6. A points line can look in "title with X" (this pattern and pattern X are both in the title) and
   in "title without X" (this pattern is in the title and pattern X is not).

Every paper here is invented. None has an abstract, but for one whose abstract is invented too.
Nothing uses the network. Like every test but tests/test_live_settings.py, these run with the
frozen settings in tests/fixtures/.
"""
import json
import math
import os
import re
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402  tests/run.py: the shared helpers

desk.use_job_code()

ALWAYS_SHOWN = 'Deep brain stimulation for obsessive-compulsive disorder after a failed capsulotomy: an invented series'


def record(pmid, doi, title, day, found_by, journal='Invent J Tests', pubtypes=None, first='Tester', last='Checker'):
    """An invented paper in the shape the job reads (the shape PubMed's records have after reading)."""
    return {
        'pmid': str(pmid), 'title': title, 'journal': journal, 'journal_full': journal, 'issn': [], 'volume': '1',
        'issue': '1', 'pages': '', 'pubdate': day, 'epubdate': day,
        'authors': [{'last': first, 'fore': 'Ada', 'initials': 'A'}, {'last': last, 'fore': 'Ben', 'initials': 'B'}],
        'abstract': [], 'language': ['eng'], 'pubtypes': pubtypes or ['Journal Article'], 'keywords': [], 'mesh': [],
        'doi': doi, 'pmc': '', 'entrez': day, 'history': {'entrez': day}, 'status': 'epublish', 'references': [],
        'notices': [], 'found_by': list(found_by), 'created': day, 'source': 'pubmed',
    }


def write_records(folder, records):
    path = os.path.join(folder, 'invented-records.jsonl')
    with open(path, 'w', encoding='utf-8') as handle:
        for item in records:
            handle.write(json.dumps(item) + '\n')
    return path


class Rules(unittest.TestCase):
    longMessage = False

    def setUp(self):
        self.roots = []

    def tearDown(self):
        desk.remove(*self.roots)

    def root(self, change=None):
        root = desk.make_root(change=change)
        self.roots.append(root)
        return root

    def replayed(self, root, records, first, last):
        done = desk.replay(root, first, last, records=write_records(root, records))
        self.assertEqual(done.code, 0, 'The replay ended with status %d. The job said:\n%s' % (done.code, done.tail()))
        return desk.Log(root)


class PreprintThenPublished(Rules):

    def pair(self, published_day):
        return [record(990000001, '10.5555/invented.preprint.1', ALWAYS_SHOWN, '2026-06-22', ['focus'],
                       journal='medRxiv', pubtypes=['Preprint']),
                record(990000002, '10.5555/invented.journal.1', ALWAYS_SHOWN + '.', published_day, ['focus', 'neuromod'])]

    def test_an_old_preprint_card_moves_to_the_published_version(self):
        """Preprint, then published: after 30 days or more the published version gets the card and the preprint is listed with it"""
        log = self.replayed(self.root(), self.pair('2026-12-08'), '2026-06-22', '2026-12-08')
        preprint, published = log.find('990000001'), log.find('990000002')
        self.assertTrue(published.get('card'), 'The published version, 169 days after its preprint, has no card. The job says: %s'
                        % published.get('why'))
        self.assertEqual(preprint.get('merged_into'), published['id'], 'The preprint is not joined to its published version.')
        self.assertIn(preprint['id'], [item.get('id') for item in published.get('also') or []],
                      'The card of the published version does not list its preprint.')
        self.assertEqual([line['id'] for line in log.cards()], [published['id']], 'One paper, one card: exactly the published '
                         'version should carry it now.')
        self.assertIn('published version is shown again', published.get('why', ''), 'The "why" does not say that this paper '
                      'was shown before as a preprint.')

    def test_a_recent_preprint_card_stays(self):
        """Preprint, then published: within 30 days the published version joins the card the preprint already has"""
        log = self.replayed(self.root(), self.pair('2026-07-10'), '2026-06-22', '2026-07-10')
        preprint, published = log.find('990000001'), log.find('990000002')
        self.assertTrue(preprint.get('card'), 'The preprint lost its card.')
        self.assertFalse(published.get('card'), 'The published version got a second card 18 days after the preprint\'s.')
        self.assertEqual(published.get('merged_into'), preprint['id'], 'The published version is not joined to its preprint.')
        self.assertEqual([line['id'] for line in log.cards()], [preprint['id']])

    def test_the_setting_switches_it_off(self):
        """Preprint, then published: with card_again_after_days set to 0 the card never moves"""
        def never(settings):
            settings['preprints']['card_again_after_days'] = 0
        log = self.replayed(self.root(never), self.pair('2026-12-08'), '2026-06-22', '2026-12-08')
        preprint, published = log.find('990000001'), log.find('990000002')
        self.assertFalse(published.get('card'), 'The published version got a card though the setting says never.')
        self.assertEqual(published.get('merged_into'), preprint['id'])
        self.assertEqual([line['id'] for line in log.cards()], [preprint['id']])


class OnePaperTwoPubMedIDs(Rules):

    def test_logged_once_and_a_second_run_adds_nothing(self):
        """Two PubMed IDs, one DOI: the paper is logged once, the other IDs are kept, and a second run changes nothing"""
        title = 'An invented letter about burnout, and two replies to it'
        records = [record(pmid, '10.5555/invented.letter.7', title, '2026-12-10', ['leading'], pubtypes=['Letter'])
                   for pmid in (990000011, 990000012, 990000013)]
        records.append(record(990000020, '10.5555/invented.other.8', 'An invented study of something else', '2026-12-10', ['task']))
        root = self.root()
        log = self.replayed(root, records, '2026-12-10', '2026-12-10')
        self.assertEqual(log.twice, [])
        self.assertEqual(len(log.lines), 2, 'Four records, two papers: the log holds %d lines.' % len(log.lines))
        line = log.find('10.5555/invented.letter.7')
        self.assertEqual(line.get('pmid'), '990000011', 'The line should carry the lowest PubMed ID as its own.')
        self.assertEqual(sorted(line.get('pmids') or []), ['990000012', '990000013'],
                         'The other two PubMed IDs are not kept as names of the same paper: %r' % line.get('pmids'))
        before = desk.snapshot(root)
        done = desk.replay(root, '2026-12-10', '2026-12-10', records=os.path.join(root, 'invented-records.jsonl'))
        self.assertEqual(done.code, 0, done.tail())
        after = desk.snapshot(root)
        different = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name) and name != 'data/status.js')
        self.assertEqual(different, [], 'The second run changed these files: %s' % different)


class AnyRoot(Rules):

    def test_a_fresh_folder_needs_nothing_prepared(self):
        """--root: a fresh, empty folder works; the settings that came with the code are used"""
        if not os.path.isfile(os.path.join(desk.ROOT, 'job', 'settings.json')):
            self.skipTest('job/settings.json is not here')
        root = tempfile.mkdtemp(prefix='reading-desk-test-')
        self.roots.append(root)
        records = [record(990000031, '10.5555/invented.fresh.1', 'An invented paper for an empty folder', '2026-12-10', ['task'])]
        log = self.replayed(root, records, '2026-12-10', '2026-12-10')
        self.assertEqual(len(log.lines), 1)
        self.assertTrue(desk.status(root).get('ok'))
        self.assertTrue(os.path.isfile(os.path.join(root, 'job', 'state.json')), 'The job\'s memory was not written into the folder.')
        self.assertFalse(os.path.exists(os.path.join(root, 'job', 'settings.json')), 'The job copied settings into the folder; it should only read them.')

    def test_damaged_settings_are_never_passed_over(self):
        """--root: settings that are there but damaged stop the run, and the status says why"""
        root = self.root()
        with open(os.path.join(root, 'job', 'settings.json'), 'w', encoding='utf-8') as handle:
            handle.write('{"searches": [')
        records = [record(990000032, '10.5555/invented.fresh.2', 'An invented paper that must not be logged', '2026-12-10', ['task'])]
        done = desk.replay(root, '2026-12-10', '2026-12-10', records=write_records(root, records))
        self.assertEqual(done.code, 1, 'With damaged settings the run should fail (status 1). It ended with %d.' % done.code)
        self.assertIn('settings', desk.status(root).get('cause', ''), 'The status does not name the settings file as the cause.')
        self.assertFalse(os.path.isdir(os.path.join(root, 'data', 'days')), 'Papers were logged although the settings could not be read.')


class LearnedLine(Rules):
    """The always-shown title gets a card on any day, so its "why" lists every line that gave it points."""
    MODEL = {'intercept': 0.0, 'weights': {'title:invented': 1.0, 'a word that is not there': 5.0}, 'mean': 0.5, 'sd': 0.25}

    def one_paper(self, learned=None, abstract=''):
        root = self.root()
        if learned is not None:
            with open(os.path.join(root, 'job', 'learned.json'), 'w', encoding='utf-8') as handle:
                handle.write(learned)
        paper = record(990000041, '10.5555/invented.learned.1', ALWAYS_SHOWN, '2026-12-10', ['focus'])
        if abstract:
            paper['abstract'] = [{'label': '', 'text': abstract}]
        log = self.replayed(root, [paper], '2026-12-10', '2026-12-10')
        return log.find('990000041'), desk.status(root), desk.read_json(os.path.join(root, 'job', 'settings.json'))

    def points_named(self, line):
        """The points the "why" gives for the learned line, or None."""
        found = re.search(r'the learned line (-?[\d.]+\d)', line.get('why', ''))
        return float(found.group(1)) if found else None

    @staticmethod
    def line_value(settings, weight_sum):
        """What the line is worth for a paper whose names have this sum of weights: mean 0.5, sd 0.25."""
        chance = 1.0 / (1.0 + math.exp(-weight_sum))
        return round(settings['learned_line']['weight'] * (chance - 0.5) / 0.25, 2)

    def test_a_repository_without_the_file_runs_without_the_line(self):
        """Learned line: a repository with settings of its own and no job/learned.json runs without the line"""
        line, status, settings = self.one_paper()
        self.assertTrue(line.get('card'), 'The always-shown paper has no card: %s' % line.get('why'))
        self.assertNotIn('learned line', line.get('why', ''), 'This repository has no job/learned.json, yet the learned line gave '
                         'points. Was the file beside the code used instead? The job says: %s' % line.get('why'))
        self.assertEqual(status.get('notes'), [], 'A repository without job/learned.json is in order, yet the job left a note: %s'
                         % status.get('notes'))

    def test_the_line_adds_its_points(self):
        """Learned line: with job/learned.json the line adds (p - mean) / sd times its weight, and the "why" names it"""
        plain, status, settings = self.one_paper()
        line, status, settings = self.one_paper(json.dumps(self.MODEL))
        wanted = self.line_value(settings, 1.0)              # the intercept 0 plus the one weight this title has
        self.assertEqual(self.points_named(line), wanted,
                         'The "why" should name the learned line with %s points. It says: %s' % (wanted, line.get('why')))
        self.assertAlmostEqual(line['g']['focus'] - plain['g']['focus'], wanted, places=2,
                               msg='The learned line should add %s points; the paper has %s with it and %s without.'
                               % (wanted, line['g']['focus'], plain['g']['focus']))
        self.assertEqual(status.get('notes'), [])

    def test_a_paper_without_an_abstract_is_judged_by_the_title_model(self):
        """Learned line: a paper without an abstract is judged by the model trained on titles alone, one with an abstract is not"""
        both = dict(self.MODEL, title_only={'intercept': 0.0, 'weights': {'invented': 2.0}, 'mean': 0.5, 'sd': 0.25})
        line, status, settings = self.one_paper(json.dumps(both))
        self.assertEqual(self.points_named(line), self.line_value(settings, 2.0),
                         'This paper has no abstract, so the model under "title_only" should judge it (%s points). '
                         'The job says: %s' % (self.line_value(settings, 2.0), line.get('why')))
        text = 'An invented abstract for a test, long enough to count as one. ' * 4
        line, status, settings = self.one_paper(json.dumps(both), abstract=text)
        self.assertEqual(self.points_named(line), self.line_value(settings, 1.0),
                         'This paper has an abstract, so the main model should judge it (%s points). The job says: %s'
                         % (self.line_value(settings, 1.0), line.get('why')))

    def test_a_file_that_cannot_be_used_counts_zero_and_is_named(self):
        """Learned line: a job/learned.json that is damaged or misshapen counts zero, and the status says so"""
        plain, status, settings = self.one_paper()
        for what, text in (('cut short', '{"intercept": 0.0, "weights": {'), ('without its weights', '{"intercept": 0.0, "mean": 0.5, "sd": 0.25}'),
                           ('with a spread of zero', json.dumps(dict(self.MODEL, sd=0)))):
            line, status, settings = self.one_paper(text)
            self.assertEqual(line['g'], plain['g'], 'A learned.json %s changed the points: %s' % (what, line['g']))
            self.assertTrue(line.get('card'), 'A learned.json %s cost the paper its card.' % what)
            self.assertTrue([note for note in status.get('notes') or [] if 'learned' in note],
                            'A learned.json %s counted zero without a word: the status has no note about it.' % what)


class PointsLines(unittest.TestCase):
    """Where a points line can look. The settings are the frozen ones with invented lines added."""
    longMessage = False

    def scorer(self, *lines):
        from lib import score
        settings = desk.read_json(desk.SETTINGS)
        settings['groups']['focus']['lines'] = [list(line) for line in lines]
        settings['lines_for_every_group'] = []
        return score.Scorer(settings, None)

    def points(self, scorer, title):
        paper = {'title': title, 'abstract': [], 'pubtypes': ['Journal Article'], 'language': ['eng'], 'found_by': ['focus'],
                 'journal': 'Invent J Tests', 'issn': [], 'keywords': [], 'mesh': [], 'created': '2026-12-10'}
        return dict(scorer.explain(paper, 'focus'))

    def test_title_with_another_pattern(self):
        """Points lines: "title with X" counts only when both patterns are in the title, and is named in plain words"""
        scorer = self.scorer(['stimulation_or_lesion', 'title with focus_condition', 2.0])
        name = 'stimulation or lesion surgery in the title together with a focus condition'
        self.assertEqual(scorer.line_name('stimulation_or_lesion', 'title with focus_condition'), name)
        both = self.points(scorer, 'Deep brain stimulation for obsessive-compulsive disorder: an invented series')
        self.assertEqual(both.get(name), 2.0, 'Both patterns are in the title, so the line should give 2 points. It gave: %s' % both)
        for title in ('Deep brain stimulation for essential tremor: an invented series',
                      'Sertraline for obsessive-compulsive disorder: an invented trial'):
            self.assertNotIn(name, self.points(scorer, title), 'Only one of the two patterns is in "%s", yet the line counted.' % title)

    def test_title_without_another_pattern(self):
        """Points lines: "title without X" counts only when the pattern is in the title and X is not"""
        scorer = self.scorer(['stimulation_or_lesion', 'title without focus_condition', -1.0])
        name = 'stimulation or lesion surgery in the title without a focus condition'
        alone = self.points(scorer, 'Deep brain stimulation for essential tremor: an invented series')
        self.assertEqual(alone.get(name), -1.0, 'The line should count here. It gave: %s' % alone)
        self.assertNotIn(name, self.points(scorer, 'Deep brain stimulation for obsessive-compulsive disorder: an invented series'))

    def test_a_place_that_cannot_work_is_named(self):
        """Points lines: an unknown place, or "title with" a pattern that does not exist, stops the job in plain words"""
        for place in ('title with no_such_pattern', 'title without no_such_pattern', 'in the title', 'title with'):
            with self.assertRaises(ValueError, msg='The place "%s" was accepted.' % place) as caught:
                self.scorer(['stimulation_or_lesion', place, 1.0])
            self.assertIn('unknown place "%s"' % place, str(caught.exception))


class SavedReplies(unittest.TestCase):
    longMessage = False

    def test_xml_is_saved_without_abstracts_or_addresses(self):
        """--record: PubMed's XML is saved with every abstract replaced and every email address made up"""
        from lib import net
        body = (b'<?xml version="1.0"?><PubmedArticleSet><PubmedArticle><Abstract>'
                b'<AbstractText Label="RESULTS" NlmCategory="RESULTS">An invented <i>result</i> with p &lt; 0.05.</AbstractText>'
                b'<AbstractText>A second invented part.</AbstractText><AbstractText/></Abstract>'
                b'<OtherAbstract><AbstractText>Un autre texte.</AbstractText></OtherAbstract>'
                b'<Affiliation>Dept of Tests. Electronic address: someone.real@example.org.</Affiliation>'
                b'<CollectiveName>Working Group. Electronic address: group_office@example.org</CollectiveName>'
                b'</PubmedArticle></PubmedArticleSet>')
        saved = net.without_abstracts(body)
        self.assertEqual(saved.count(net.REMOVED.encode('ascii')), 3, 'Not every abstract part was replaced: %r' % saved)
        for piece in (b'invented', b'autre', b'someone.real', b'group_office'):
            self.assertNotIn(piece, saved, 'The saved reply still holds %r.' % piece)
        self.assertIn(b'<AbstractText Label="RESULTS" NlmCategory="RESULTS">', saved, 'The section labels must stay: tests read them.')
        self.assertEqual(saved.count(net.NO_ADDRESS), 2)

    def test_json_is_saved_without_abstracts_or_addresses(self):
        """--record: JSON replies are saved without abstracts, excerpts of them, long descriptions or email addresses"""
        from lib import net
        reply = {'results': [{'title': 'An invented title', 'abstract': 'An invented abstract.', 'snippet': 'An invented excerpt',
                              'abstractText': 'Another invented abstract.', 'briefSummary': 'x' * 400,
                              'authors': [{'name': 'A Tester', 'affiliation': 'Dept of Tests, a.tester@example.org.'}]}]}
        saved = json.loads(net.without_abstracts(json.dumps(reply).encode('utf-8')).decode('utf-8'))['results'][0]
        self.assertEqual([saved[key] for key in ('abstract', 'snippet', 'abstractText', 'briefSummary')], [net.REMOVED] * 4)
        self.assertEqual(saved['title'], 'An invented title')
        self.assertNotIn('a.tester', json.dumps(saved))
        untouched = b'{"count": 3, "ids": ["1", "2", "3"]}'
        self.assertEqual(net.without_abstracts(untouched), untouched, 'A reply with nothing to replace must be saved byte for byte.')


if __name__ == '__main__':
    desk.main()
