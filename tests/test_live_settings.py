#!/usr/bin/env python3
"""Today's settings: the one test that runs job/settings.json, job/reading.json and job/learned.json.

    python3 tests/test_live_settings.py        (or: python3 tests/run.py live)

Every other test of the daily job runs with the frozen settings in tests/fixtures/, so that it tests
the code. This one copies the three files from job/ as they are today, replays the saved records of
1 to 27 December 2026 through the job with them, and checks only what must hold for any sensible
settings:

    the settings make sense check/offline.py finds nothing wrong in the settings, the reading index
                           or the patterns (every one compiles). This needs no replay, so it says
                           in plain words what is wrong when the replay cannot even start
    it runs clean          exit status 0, a good status, no note, no fault in an optional part
    well-formed files      check/offline.py finds nothing wrong in the data files the replay wrote
    cards, but not a flood at least one card, and never more than half of the papers
    never a card           no paper on the never-card list has a card
    always shown           every title on the always-card list has one
    the learned line       if job/learned.json is there, the job can use it
    twice                  a second replay changes nothing but data/status.js

It does not say which papers get a card, how many a week, or in which group: those are the settings'
to decide. So changing a search word, a pattern, a point or a quota cannot break this test, and a
setting that cannot work at all (a pattern that does not compile, a quota written as text, a bar
that lets everything through) does.

If this test fails and the others pass, look in job/settings.json, not in the code.
Nothing here uses the network.
"""
import importlib.util
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402  tests/run.py: the shared helpers

desk.use_job_code()

CHECK = os.path.join(desk.ROOT, 'check', 'offline.py')
RUN = {}
ROOTS = []


def setUpModule():
    if not desk.have_fixtures() or not os.path.isfile(os.path.join(desk.ROOT, 'job', 'settings.json')):
        return
    root = desk.live_root()
    ROOTS.append(root)
    first = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST)
    RUN.update({'root': root, 'first': first, 'after_first': desk.snapshot(root)})
    if first.code == 0:
        RUN['log'] = desk.Log(root)
        RUN['second'] = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST, now='2026-12-28T09:00:00Z')
        RUN['after_second'] = desk.snapshot(root)


def tearDownModule():
    desk.remove(*ROOTS)


class LiveSettings(unittest.TestCase):
    longMessage = False

    def setUp(self):
        if 'first' not in RUN:
            self.skipTest('tests/fixtures (the saved records) or job/settings.json is not here')

    def replayed(self):
        done = RUN['first']
        if done.code != 0 or 'log' not in RUN:
            cause = desk.status(RUN['root']).get('cause') or done.tail(3)
            self.fail('The replay with today\'s settings did not run (exit status %d). The job says: %s\n'
                      'The check "the settings make sense" above may say more.' % (done.code, cause))
        return RUN['log']

    def offline_check(self):
        """check/offline.py as a module, and a report for it to write into."""
        if not os.path.isfile(CHECK):
            self.skipTest('check/offline.py is not here')
        spec = importlib.util.spec_from_file_location('offline_check', CHECK)
        offline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(offline)
        return offline, offline.Report()

    def scorer(self):
        from lib import score
        return score.Scorer(desk.read_json(os.path.join(RUN['root'], 'job', 'settings.json')), None)

    def records(self):
        """The saved records of the replayed days, completed as the job completes them."""
        from lib import pubmed
        return [pubmed.complete(record) for record in desk.saved_records()
                if desk.WINDOW_FIRST <= record['entrez'] <= desk.WINDOW_LAST]

    def test_0_the_settings_make_sense(self):
        """Today's settings: job/settings.json and job/reading.json pass the offline check, and every pattern compiles"""
        offline, report = self.offline_check()
        settings = offline.check_settings(RUN['root'], report)
        reading = offline.check_reading(RUN['root'], report)
        offline.check_patterns(settings, reading, report)
        self.assertEqual(report.wrong, [], 'check/offline.py finds this wrong:\n%s' % '\n'.join(report.wrong[:8]))

    def test_it_runs_clean(self):
        """Today's settings: a replay of the saved December runs clean"""
        self.replayed()
        done, status = RUN['first'], desk.status(RUN['root'])
        self.assertNotIn('Traceback', done.out, 'The job printed a traceback:\n%s' % done.tail(15))
        self.assertTrue(status.get('ok'), 'The status says the run failed: %s' % status.get('cause'))
        self.assertEqual(status.get('notes'), [], 'The job left a note, which it does only when something is not as it should be: %s'
                         % status.get('notes'))

    def test_the_files_are_well_formed(self):
        """Today's settings: every data file the replay wrote passes the offline check, and every paper has its "why\""""
        log = self.replayed()
        offline, report = self.offline_check()
        offline.check_data(RUN['root'], report)
        self.assertEqual(report.wrong, [], 'check/offline.py finds this wrong with the files a replay writes with today\'s '
                         'settings:\n%s' % '\n'.join(report.wrong[:8]))
        self.assertEqual(log.twice, [], 'These papers are in the log twice: %s' % log.twice[:5])
        silent = [line['id'] for line in log.lines if not str(line.get('why') or '').strip()]
        self.assertEqual(silent, [], 'These papers have no sentence that says why they were or were not shown: %s' % silent[:5])

    def test_there_are_cards_but_not_a_flood(self):
        """Today's settings: some papers get a card, and never more than half of them"""
        log = self.replayed()
        cards = len(log.cards())
        self.assertGreater(cards, 0, 'With today\'s settings not one of the %d saved papers gets a card.' % len(log.lines))
        # The saved papers are the top of a real month: every paper that stood near a bar, and one in
        # eight of the rest. About a quarter of them had a card with the settings of December 2026.
        self.assertLessEqual(cards * 2, len(log.lines), 'With today\'s settings %d of the %d saved papers get a card. More than '
                             'half means that a bar has stopped holding anything back: look at "weekly_places" and at the points.'
                             % (cards, len(log.lines)))

    def test_never_card_titles_have_no_card(self):
        """Today's settings: no paper on the never-card list has a card"""
        log = self.replayed()
        marked = [line['id'] for line in log.lines if line.get('x') and line.get('card')]
        self.assertEqual(marked, [], 'These papers are marked as never a card and have one all the same: %s' % marked[:5])
        scorer = self.scorer()
        never = scorer.settings['never_card']
        listed = set(never.get('titles') or {}) | set(never.get('publication_types', {}).values())
        named = 0
        for record in self.records():
            reason = scorer.excluded(record)
            line = log.find(record['pmid'])
            if reason and line is not None:
                named += 1 if reason in listed else 0
                self.assertFalse(line.get('card'), 'PubMed ID %s is on the never-card list of job/settings.json (%s) and has a '
                                 'card. Its title: %s' % (record['pmid'], reason, record['title'][:90]))
        self.assertGreater(named, 0, 'Not one of the saved papers matches a title or a publication type on the never-card list '
                           'of job/settings.json. The saved December holds a corrigendum and study protocols: has "never_card" '
                           'been emptied?')

    def test_always_shown_titles_have_a_card(self):
        """Today's settings: every title on the always-card list has a card"""
        log = self.replayed()
        scorer = self.scorer()
        named = 0
        for record in self.records():
            if not scorer.must_card(record):
                continue
            named += 1
            line = log.find(record['pmid'])
            self.assertIsNotNone(line, 'PubMed ID %s is on the always-card list and is not in the log at all.' % record['pmid'])
            self.assertIsNotNone(log.card_of(line), 'PubMed ID %s is on the always-card list of job/settings.json and has no card. '
                                 'Its title: %s. The job says: %s' % (record['pmid'], record['title'][:90], line.get('why')))
        self.assertGreater(named, 0, 'Not one of the saved papers is on the always-card list of job/settings.json. The saved '
                           'December holds a capsulotomy series for OCD: has "always_card" been emptied?')

    def test_the_learned_line_can_be_used(self):
        """Today's settings: if job/learned.json is there, the job can use it"""
        log = self.replayed()
        path = os.path.join(RUN['root'], 'job', 'learned.json')
        if not os.path.isfile(path):
            self.skipTest('there is no job/learned.json, so the learned line counts zero')
        from lib import score
        self.assertIsNotNone(score.load_learned(path), 'job/learned.json is there, but it is not valid JSON or has not the '
                             'shape job/lib/score.py describes, so the learned line would count zero without a word.')
        weight = desk.read_json(os.path.join(RUN['root'], 'job', 'settings.json'))['learned_line'].get('weight')
        if weight:
            self.assertTrue([line for line in log.cards() if 'the learned line' in line.get('why', '')],
                            'job/learned.json is there and its weight is %s, but no card names the learned line among its points.' % weight)

    def test_a_second_replay_changes_only_the_status(self):
        """Today's settings: replaying the same days again changes nothing but data/status.js"""
        self.replayed()
        second = RUN['second']
        self.assertEqual(second.code, 0, 'The second replay ended with status %d. The job said:\n%s' % (second.code, second.tail()))
        before, after = RUN['after_first'], RUN['after_second']
        different = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name) and name != 'data/status.js')
        self.assertEqual(different, [], 'The second replay changed these files: %s' % different)


if __name__ == '__main__':
    desk.main()
