#!/usr/bin/env python3
"""Failure: cut off each source in turn, send rubbish as a normal reply, crash the job, stop it for days.

    python3 tests/test_failure.py        (or: python3 tests/run.py failure)

Every test starts from the same state (the saved records of 1 to 22 December 2026, replayed) and
runs the job as a separate program on 24 December, answered from the saved replies, with one thing
broken. The settings are the frozen ones in tests/fixtures/, which the replies were saved with:

    each source down          --break pubmed=down, crossref=down, biorxiv=down, psyarxiv=down, europepmc=down, trials=down
    each single search down   --break search:focus=down ... search:leading=down
    an error page             the same names with =errorpage: a web page arrives as a normal reply (status 200)
    an empty reply            the same names with =empty: a well-formed reply with nothing in it
    a crash                   --crash: the job fails on its first line
    four days without a run   the alarm text, and then the run that catches up

What must hold every time:

    no good data is lost      every day file is byte for byte as it was, or has only new lines added
    the page says what is     data/status.js names the broken source in plain words, with the day it
    missing                   became incomplete, and keeps the time of its last good answer
    the exit status is right  1 when PubMed, the focus search or the journal watch failed; 0 when
                              only an optional source or one other search did
"""
import concurrent.futures
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402

RUN_DAY = desk.DAY_NOW[:10]
RUN = {}            # what each run left behind, by name
ROOTS = []
SEARCHES = [name for name in desk.BREAK_NAMES if name.startswith('search:')]
# The entry of data/status.js that has to speak for each thing that can be broken, and a word it must use.
SPEAKS = {'pubmed': 'search:focus', 'crossref': 'watch', 'biorxiv': 'preprints', 'psyarxiv': 'preprints',
          'europepmc': 'preprints', 'trials': 'trials'}
NAMED = {'biorxiv': 'bioRxiv', 'psyarxiv': 'PsyArXiv', 'europepmc': 'Europe PMC', 'trials': r'ClinicalTrials\.gov|[Tt]rial registry'}
MODE_WORDS = {'down': r'connection', 'errorpage': r'page', 'empty': r'no papers? at all|nothing|no trial at all|no paper'}
WHAT = {'down': 'cannot be reached', 'errorpage': 'sends a web page as a normal reply', 'empty': 'sends an empty reply'}
FAILS_THE_RUN = ('pubmed', 'crossref', 'search:focus')


def one_run(base, name, **how):
    root = desk.copy_root(base)
    ROOTS.append(root)
    if how.get('crash'):
        done = desk.job(root, ['--crash'], desk.DAY_NOW)
    else:
        done = desk.run_saved(root, how.get('now', desk.DAY_NOW), breaks=how.get('breaks', ''))
    return name, {'done': done, 'root': root, 'days': desk.day_files(root), 'status': desk.status(root), 'files': desk.snapshot(root)}


def setUpModule():
    if not desk.have_replies() or not desk.have_fixtures():
        return
    base = desk.base_root()
    ROOTS.append(base)
    RUN['base'] = {'root': base, 'days': desk.day_files(base), 'status': desk.status(base), 'files': desk.snapshot(base)}
    jobs = [('good day', {}), ('crash', {'crash': True}), ('four days', {'now': desk.FOUR_DAYS_NOW})]
    jobs += [('%s=%s' % (name, mode), {'breaks': '%s=%s' % (name, mode)}) for name in desk.BREAK_NAMES for mode in desk.BREAK_MODES]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2) * 2)) as pool:
        for name, result in pool.map(lambda item: one_run(base, item[0], **item[1]), jobs):
            RUN[name] = result


def tearDownModule():
    desk.remove(*ROOTS)


class Failure(unittest.TestCase):
    longMessage = False

    def setUp(self):
        if not desk.have_replies() or not desk.have_fixtures():
            self.skipTest('tests/fixtures (the saved records and replies) or job/ is not here')
        if 'base' not in RUN:
            self.fail('The starting state could not be made.')

    def outcome(self, name):
        run = RUN[name]
        done = run['done']
        self.assertNotIn('no saved reply', done.out, 'The run "%s" asked for something that tests/fixtures/replies does not hold, '
                         'so the saved replies no longer match the job:\n%s'
                         % (name, '\n'.join(row for row in done.out.split('\n') if 'no saved reply' in row)[:600]))
        self.assertNotIn('Traceback', done.out, 'The run "%s" printed a traceback:\n%s' % (name, done.tail(15)))
        return run, done, run['status']

    def nothing_lost(self, name):
        wrong = desk.lost_data(RUN['base']['days'], RUN[name]['days'])
        self.assertEqual(wrong, [], 'Good data was lost in the run "%s": %s.' % (name, '; '.join(wrong)))

    def plain(self, text, where):
        self.assertTrue(text and text.strip(), '%s gives no reason.' % where)
        self.assertNotRegex(text, r'Traceback|\b[A-Z][A-Za-z]+(?:Error|Exception)\b|0x[0-9a-f]{6}',
                            '%s is not in plain words: "%s"' % (where, text[:200]))
        self.assertLess(len(text), 900, '%s is %d characters long.' % (where, len(text)))


class GoodDay(Failure):

    def test_a_good_day(self):
        """With nothing broken: a good run, every source fine, new papers added, nothing lost"""
        run, done, status = self.outcome('good day')
        self.assertEqual(done.code, 0, 'The run ended with status %d. The job said:\n%s' % (done.code, done.tail()))
        self.assertTrue(status.get('ok') and status.get('cause') == '', 'The status says: ok %s, cause "%s".' % (status.get('ok'), status.get('cause')))
        self.assertEqual(status.get('run'), desk.DAY_NOW, 'The status carries the time stamp %s, not that of this run.' % status.get('run'))
        bad = sorted(name for name, source in status['sources'].items() if not source['ok'] or source['incomplete_since'])
        self.assertEqual(bad, [], 'These sources are marked as failed or incomplete on a day when all of them answered: %s' % bad)
        self.nothing_lost('good day')
        self.assertIn(RUN_DAY, run['days'], 'No day file was written for %s.' % RUN_DAY)
        self.assertEqual(status.get('newest_day'), RUN_DAY)
        self.assertTrue(status.get('checked', 0) > 0 and status.get('focus_query') and status.get('bars', {}).get('card'),
                        'The status lacks what the page shows: how many papers were checked, the focus search, today\'s bars.')
        self.assertEqual(status['files']['days'], sorted(run['days']), 'The status does not list the day files that exist.')


def broken(name, mode):
    def test(self):
        spec = '%s=%s' % (name, mode)
        run, done, status = self.outcome(spec)
        base = RUN['base']['status']
        self.nothing_lost(spec)

        fails = name in FAILS_THE_RUN
        self.assertEqual(done.code, 1 if fails else 0,
                         'With %s the run should end with status %d (%s). It ended with %d.'
                         % (spec, 1 if fails else 0, 'PubMed, the focus search and the journal watch are essential' if fails
                            else 'losing this source costs one line on the page, not the run', done.code))
        self.assertEqual(status.get('run'), desk.DAY_NOW, 'The status file was not written by this run (its stamp is %s).' % status.get('run'))
        self.assertEqual(bool(status.get('ok')), not fails, 'The status says ok: %s.' % status.get('ok'))
        if fails:
            self.plain(status.get('cause'), 'The cause in data/status.js')
            self.assertEqual(status.get('last_ok'), desk.BASE_NOW, 'A failed run must keep the time of the last good run (%s); the status says %s.'
                             % (desk.BASE_NOW, status.get('last_ok')))
        else:
            self.assertEqual(status.get('cause'), '', 'The run was good, yet the status gives a cause: %s' % status.get('cause'))

        speaker = name if name.startswith('search:') else SPEAKS[name]
        entry = status['sources'][speaker]
        where = 'data/status.js, under "%s"' % speaker
        self.assertFalse(entry['ok'], 'With %s, %s still says ok.' % (spec, where))
        self.plain(entry.get('why'), where)
        self.assertRegex(entry['why'], '(?i)' + MODE_WORDS[mode], '%s does not say what went wrong (%s). It says: "%s"'
                         % (where, WHAT[mode], entry['why'][:200]))
        if name in NAMED:
            self.assertRegex(entry['why'], NAMED[name], '%s does not name the source that failed. It says: "%s"' % (where, entry['why'][:200]))
        self.assertEqual(entry.get('incomplete_since'), RUN_DAY, '%s should say it is incomplete since %s; it says %s.'
                         % (where, RUN_DAY, entry.get('incomplete_since')))
        if name == 'pubmed' or name == 'crossref' or name.startswith('search:'):
            # (The preprint servers share one entry: when one of the three is down, the other two still move it on.)
            self.assertEqual(entry.get('last_ok'), base['sources'][speaker].get('last_ok'),
                             '%s must keep the time of its last good answer (%s); it says %s.'
                             % (where, base['sources'][speaker].get('last_ok'), entry.get('last_ok')))
            self.assertEqual(entry.get('newest'), base['sources'][speaker].get('newest'), '%s changed its newest paper though it got none.' % where)

        if name == 'pubmed':
            still_ok = [one for one in SEARCHES if status['sources'][one]['ok']]
            self.assertEqual(still_ok, [], 'PubMed was broken, yet these searches are marked as fine: %s' % still_ok)
            self.assertFalse(status['sources']['watch']['ok'], 'The journal watch needs PubMed to say which papers it holds; it is marked as fine.')
            check = status['sources']['retractions']
            self.assertFalse(check['ok'], 'The weekly check for retractions asks PubMed; with PubMed broken it is marked as fine.')
            self.plain(check.get('why'), 'data/status.js, under "retractions"')
            if mode == 'empty':
                self.assertRegex(check['why'], r'known to be retracted', 'An empty reply to the retraction check must be caught by the one known '
                                 'retraction that is in every request. The status says: "%s"' % check['why'][:200])
            self.assertEqual(status.get('notices'), RUN['base']['status'].get('notices'), 'A broken retraction check announced something.')
        if name.startswith('search:'):
            others = [one for one in SEARCHES if one != name and not status['sources'][one]['ok']]
            self.assertEqual(others, [], 'Only %s was broken, yet these are marked as failed too: %s' % (name, others))
            self.assertTrue(status['sources']['watch']['ok'], 'Only %s was broken, yet the journal watch is marked as failed.' % name)
            good = desk.Log(RUN['good day']['root'])
            mine = desk.Log(run['root'])
            missing = [line['pmid'] for line in good.lines if line['day'] == RUN_DAY and line.get('src') == 'pubmed'
                       and [search for search in line.get('by') or [] if 'search:' + search != name] and mine.find(line['id']) is None]
            self.assertEqual(missing, [], 'Papers that the other searches found on this day are missing: PubMed IDs %s' % missing[:8])
        if name == 'crossref':
            self.assertTrue(all(status['sources'][one]['ok'] for one in SEARCHES), 'Crossref was broken, yet a PubMed search is marked as failed.')
            if mode != 'empty':     # an empty Crossref record only means "no reference list deposited yet"
                self.assertFalse(status['sources']['references']['ok'], 'The reference lists come from Crossref; with Crossref broken they are marked as fine.')
            carded = [line for line in desk.Log(run['root']).lines if line['day'] == RUN_DAY and line.get('card')]
            self.assertTrue(carded, 'Crossref was broken; the day\'s papers from PubMed should still have their cards.')
            self.assertIn(RUN_DAY, run['days'], 'Crossref was broken; the papers PubMed sent that day should still have been saved.')
        if name in ('biorxiv', 'psyarxiv', 'europepmc', 'trials'):
            essential = [one for one, source in status['sources'].items() if source.get('essential') and not source['ok']]
            self.assertEqual(essential, [], 'An optional source was broken, yet these essential ones are marked as failed: %s' % essential)
            good, mine = RUN['good day']['days'], run['days']
            papers = lambda body: [row for row in body.decode('utf-8').split('\n') if '"src":"pubmed"' in row or '"src":"crossref"' in row]
            self.assertEqual(len(papers(mine.get(RUN_DAY, b''))), len(papers(good[RUN_DAY])),
                             'An optional source was broken and papers from PubMed or the journal watch went missing with it.')
    labels = {'pubmed': 'PubMed', 'crossref': 'Crossref', 'biorxiv': 'bioRxiv and medRxiv', 'psyarxiv': 'PsyArXiv',
              'europepmc': 'Europe PMC', 'trials': 'the trial registry'}
    test.__doc__ = 'Failure: %s %s' % (labels.get(name) or 'the search "%s"' % name[7:], WHAT[mode])
    return test


class EachSourceBroken(Failure):
    pass


for _name in desk.BREAK_NAMES:
    for _mode in desk.BREAK_MODES:
        setattr(EachSourceBroken, 'test_%s_%s' % (re.sub(r'\W', '_', _name), _mode), broken(_name, _mode))


class Crash(Failure):

    def test_a_crash_on_the_first_line(self):
        """Failure: the job crashes on its first line: nothing is touched, and the exit status says so"""
        run = RUN['crash']
        done = run['done']
        self.assertNotIn(done.code, (0, 3), 'A crashed run ended with status %d, as if it had been fine.' % done.code)
        changed = sorted(name for name in set(run['files']) | set(RUN['base']['files'])
                         if run['files'].get(name) != RUN['base']['files'].get(name))
        self.assertEqual(changed, [], 'A run that crashed on its first line changed these files: %s' % changed[:6])
        shown = desk.job(run['root'], ['stamp'])
        self.assertEqual((shown.code, shown.out.strip()), (0, desk.BASE_NOW),
                         'After the crash, "refresh.py stamp" should still print the stamp of the last good run (%s); it printed "%s".'
                         % (desk.BASE_NOW, shown.out.strip()))

    def test_after_a_crash_the_alarm_names_the_day(self):
        """Failure: when the job only crashes, the alarm text says since when the page is old"""
        run = RUN['crash']
        quiet = desk.job(run['root'], ['alarm'], '2026-12-24T08:00:00Z')
        self.assertEqual((quiet.code, quiet.out.strip()), (0, ''), 'Two days after the last good run the alarm should stay silent. It printed:\n%s' % quiet.out[:300])
        alarm = desk.job(run['root'], ['alarm'], '2026-12-26T08:00:00Z')
        self.assertEqual(alarm.code, 0, 'The alarm command itself failed:\n%s' % alarm.tail())
        first = alarm.out.split('\n')[0]
        self.assertRegex(first, r'has not updated since 22 December 2026', 'The first line of the alarm (its title) is "%s".' % first)
        self.assertRegex(alarm.out, r'4 days ago', 'The alarm does not say how old the page is:\n%s' % alarm.out[:400])
        self.plain(alarm.out[:800], 'The alarm text')


class FourDays(Failure):

    def test_the_run_after_four_days_catches_up(self):
        """Failure: after four days without a run, the next run loses nothing and leaves no hole"""
        run, done, status = self.outcome('four days')
        self.assertEqual(done.code, 0, 'The run ended with status %d. The job said:\n%s' % (done.code, done.tail()))
        self.nothing_lost('four days')
        log = desk.Log(run['root'])
        last = desk.FOUR_DAYS_NOW[:10]
        missing = [record['pmid'] for record in desk.saved_records()
                   if desk.BASE_LAST < record['entrez'] <= last and record['found_by'] and log.find(record['pmid']) is None]
        self.assertEqual(missing, [], 'Papers that PubMed listed during the four days are missing from the log: PubMed IDs %s' % missing[:8])
        self.assertEqual(log.twice, [], 'These papers are in the log twice: %s' % log.twice[:5])
        self.assertTrue(status.get('ok'), 'The status says the run failed: %s' % status.get('cause'))
        bad = sorted(name for name in SEARCHES + ['watch'] if not status['sources'][name]['ok'] or status['sources'][name]['incomplete_since'])
        self.assertEqual(bad, [], 'After catching up, these are still marked as failed or incomplete: %s' % bad)
        quiet = desk.job(run['root'], ['alarm'], '2026-12-26T09:00:00Z')
        self.assertEqual(quiet.out.strip(), '', 'After a good run the alarm should be silent again. It printed:\n%s' % quiet.out[:300])

    def test_the_alarm_after_four_days(self):
        """Failure: four days without a run: the alarm text is due, with its title on the first line"""
        base = RUN['base']['root']
        before = desk.snapshot(base)
        early = desk.job(base, ['alarm'], '2026-12-25T06:00:00Z')
        self.assertEqual(early.out.strip(), '', 'Under three days after the last run the alarm should stay silent. It printed:\n%s' % early.out[:300])
        alarm = desk.job(base, ['alarm'], '2026-12-26T07:00:00Z')
        self.assertEqual(alarm.code, 0, 'The alarm command failed:\n%s' % alarm.tail())
        site = desk.read_json(desk.SETTINGS).get('site', {}).get('name') or 'Reading Desk'
        self.assertEqual(alarm.out.split('\n')[0], '%s has not updated since 22 December 2026' % site,
                         'The title of the alarm is "%s".' % alarm.out.split('\n')[0])
        self.assertIn('Newer papers are missing', alarm.out, 'The alarm does not say that newer papers are missing.')
        self.assertEqual(desk.snapshot(base), before, 'Printing the alarm changed a file.')


if __name__ == '__main__':
    desk.main()
