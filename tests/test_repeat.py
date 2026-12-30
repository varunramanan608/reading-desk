#!/usr/bin/env python3
"""Repeat runs: a second run changes nothing, a long gap leaves no hole, a run that dies is repaired.

    python3 tests/test_repeat.py        (or: python3 tests/run.py repeat)

The job runs as a separate program, on the saved records (--replay) and on the saved replies
(--fixtures), with the frozen settings in tests/fixtures/. No test uses the network.

    twice           a normal run, then the same day again: nothing changes but data/status.js.
                    Without --force the second run leaves at once (exit status 3) and changes nothing at all.
    replay twice    the same for a replay of the saved records
    30 days         the first run after 30 days without one: every paper PubMed listed meanwhile is in
                    the log, under the day PubMed listed it, once
    300 days        the same after 300 days, caught up in slices of 30 days
    fails half way  PubMed lists the day's new papers and then does not send them. What came from the
                    other sources is saved, the run fails, and the next run brings the papers in, once
    killed          a replay is killed (not stopped: killed) as soon as its first day file appears;
                    the next replay finishes the work, with no paper twice and none missing

The saved world ends on 27 December 2026. A run set weeks later finds nothing newer, and the page
must then say that every search may be incomplete: that is checked too.
"""
import concurrent.futures
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402

RUN = {}
ROOTS = []


def keep(root):
    ROOTS.append(root)
    return root


def story_twice(base):
    root = keep(desk.copy_root(base))
    first = desk.run_saved(root, desk.DAY_NOW)
    after_first = desk.snapshot(root)
    soon = desk.run_saved(root, '2026-12-24T08:00:00Z')            # one hour later, not forced
    after_soon = desk.snapshot(root)
    second = desk.run_saved(root, desk.TWICE_NOW, force=True)
    return {'first': first, 'soon': soon, 'second': second, 'after_first': after_first, 'after_soon': after_soon,
            'after_second': desk.snapshot(root), 'root': root}


def story_replay_twice():
    root = keep(desk.make_root())
    first = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST)
    after_first = desk.snapshot(root)
    second = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST, now='2026-12-28T09:00:00Z')
    return {'first': first, 'second': second, 'after_first': after_first, 'after_second': desk.snapshot(root), 'root': root}


def story_gap(thin, now):
    root = keep(desk.copy_root(thin))
    before = desk.Log(root)
    done = desk.run_saved(root, now)
    return {'done': done, 'root': root, 'before': before, 'status': desk.status(root)}


def story_half_way(base):
    """The saved replies without the one in which PubMed sends the day's new papers."""
    about = desk.read_json(desk.ASKED)
    missing = set(about['half_way']['missing'])
    folder = keep(tempfile.mkdtemp(prefix='reading-desk-test-'))
    for name in os.listdir(desk.REPLIES):
        if name not in missing and name != 'index.json':
            shutil.copyfile(os.path.join(desk.REPLIES, name), os.path.join(folder, name))
    index = desk.read_json(os.path.join(desk.REPLIES, 'index.json'))
    desk.write_json(os.path.join(folder, 'index.json'), dict((key, entry) for key, entry in index.items() if entry['file'] not in missing))
    root = keep(desk.copy_root(base))
    before = desk.day_files(root)
    failed = desk.run_saved(root, desk.DAY_NOW, replies=folder)
    between = {'days': desk.day_files(root), 'status': desk.status(root)}
    repaired = desk.run_saved(root, desk.REPAIR_NOW)
    return {'failed': failed, 'repaired': repaired, 'before': before, 'between': between, 'root': root, 'status': desk.status(root)}


def story_killed():
    """Kill a replay as soon as its first day file is there. Returns how far it got, and the repair."""
    for attempt in range(3):
        root = keep(desk.make_root())
        command = desk.job_command(root, ['--replay', desk.RECORDS, '--from', desk.WINDOW_FIRST, '--to', desk.WINDOW_LAST],
                                   desk.WINDOW_LAST + 'T23:00:00Z')
        child = subprocess.Popen(command, cwd=root, env=desk.child_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        days = os.path.join(root, 'data', 'days')
        deadline = time.time() + 30
        while child.poll() is None and time.time() < deadline and not glob.glob(os.path.join(days, '*.js')):
            time.sleep(0.0005)
        if child.poll() is None:
            child.send_signal(signal.SIGKILL if hasattr(signal, 'SIGKILL') else signal.SIGTERM)
        child.wait()
        reached = sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join(days, '*.js')))
        if child.returncode != 0 and 0 < len(reached) < 27:
            left = desk.snapshot(root)
            repair = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST)
            return {'reached': reached, 'left': left, 'repair': repair, 'root': root}
    return {'reached': None}


def setUpModule():
    if not desk.have_fixtures():
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        waiting = {'replay twice': pool.submit(story_replay_twice), 'killed': pool.submit(story_killed)}
        if desk.have_replies():
            base, thin = keep(desk.base_root()), keep(desk.base_root(usual=False))
            RUN['base days'] = desk.day_files(base)
            waiting['twice'] = pool.submit(story_twice, base)
            waiting['half way'] = pool.submit(story_half_way, base)
            waiting['30 days'] = pool.submit(story_gap, thin, desk.GAP_30_NOW)
            waiting['300 days'] = pool.submit(story_gap, thin, desk.GAP_300_NOW)
        for name, future in waiting.items():
            try:
                RUN[name] = future.result()
            except Exception as error:
                RUN[name] = {'error': '%s: %s' % (type(error).__name__, error)}


def tearDownModule():
    desk.remove(*ROOTS)


def changed(before, after, but=()):
    """The files that differ between two snapshots. For the job's memory, also which parts of it differ."""
    names = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name) and name not in but)
    out = []
    for name in names:
        if name == 'job/state.json' and name in before and name in after:
            out.append('%s (%s)' % (name, ', '.join(parts_that_differ(json.loads(before[name]), json.loads(after[name]))[:6])))
        else:
            out.append(name)
    return out


def parts_that_differ(one, two, path=''):
    if isinstance(one, dict) and isinstance(two, dict):
        found = []
        for key in sorted(set(one) | set(two)):
            found.extend(parts_that_differ(one.get(key), two.get(key), path + '/' + key if path else key))
        return found
    return [] if one == two else [path]


class Repeat(unittest.TestCase):
    longMessage = False

    def story(self, name, replies=True):
        if not desk.have_fixtures() or (replies and not desk.have_replies()):
            self.skipTest('tests/fixtures (the saved records and replies) or job/ is not here')
        story = RUN.get(name) or {'error': 'it was never started'}
        if story.get('error'):
            self.fail('The story "%s" could not be played: %s' % (name, story['error']))
        return story

    def answered(self, done, name):
        self.assertNotIn('no saved reply', done.out, 'The run "%s" asked for something that tests/fixtures/replies does not hold, '
                         'so the saved replies no longer match the job:\n%s'
                         % (name, '\n'.join(row for row in done.out.split('\n') if 'no saved reply' in row)[:600]))

    def good(self, done, name):
        self.assertEqual(done.code, 0, 'The run "%s" ended with status %d. The job said:\n%s' % (name, done.code, done.tail()))
        self.answered(done, name)


class Twice(Repeat):

    def test_a_second_run_on_the_same_day_changes_only_the_status(self):
        """Twice: running the job again on the same day changes nothing but data/status.js"""
        story = self.story('twice')
        self.good(story['first'], 'first run')
        self.good(story['second'], 'second run')
        different = changed(story['after_first'], story['after_second'], but=('data/status.js',))
        self.assertEqual(different, [], 'The second run changed these files: %s' % different)
        self.assertNotEqual(story['after_first']['data/status.js'], story['after_second']['data/status.js'],
                            'The second run did not write its own status.')
        self.assertEqual(desk.status(story['root']).get('run'), desk.TWICE_NOW)

    def test_a_fresh_page_is_left_alone(self):
        """Twice: within 12 hours of a good run the job leaves at once (exit status 3) and touches nothing"""
        story = self.story('twice')
        self.assertEqual(story['soon'].code, 3, 'One hour after a good run, an unforced run should end with status 3. It ended with %d:\n%s'
                         % (story['soon'].code, story['soon'].tail(5)))
        different = changed(story['after_first'], story['after_soon'])
        self.assertEqual(different, [], 'The run that should have left at once changed these files: %s' % different)

    def test_a_second_replay_changes_only_the_status(self):
        """Twice: replaying the same days again changes nothing but data/status.js"""
        story = self.story('replay twice', replies=False)
        self.good(story['first'], 'first replay')
        self.good(story['second'], 'second replay')
        different = changed(story['after_first'], story['after_second'], but=('data/status.js',))
        self.assertEqual(different, [], 'The second replay changed these files: %s' % different)


class Gap(Repeat):

    def no_hole(self, name, now, slices):
        story = self.story(name)
        done = story['done']
        self.good(done, name)
        log = desk.Log(story['root'])
        self.assertEqual(log.twice, [], 'These papers are in the log twice: %s' % log.twice[:5])
        # 1. Every paper PubMed listed since the last run is there, under the day PubMed listed it.
        wrong_day, missing = [], []
        for record in desk.saved_records():
            if record['entrez'] <= desk.BASE_LAST or record['entrez'] > now[:10] or not record['found_by']:
                continue
            line = log.find(record['pmid'])
            if line is None:
                missing.append(record['pmid'])
            elif line['day'] != record['entrez']:
                wrong_day.append('%s (listed %s, filed %s)' % (record['pmid'], record['entrez'], line['day']))
        self.assertEqual(missing, [], 'After the gap these papers are missing from the log: PubMed IDs %s' % missing[:8])
        self.assertEqual(wrong_day, [], 'A run that is catching up files a paper under the day PubMed listed it. Not so for: %s' % wrong_day[:5])
        # 2. Nothing that was there before is gone or changed (finished months are joined into one file, so compare the lines).
        for old in story['before'].lines:
            new = log.by_id.get(old['id'])
            self.assertIsNotNone(new, 'The paper %s was in the log before the run and is gone.' % old['id'])
            for key in ('t', 'day', 'card', 'g', 'x', 'pmid'):
                self.assertEqual(new.get(key), old.get(key), 'The paper %s had %s = %r before the run and has %r now.'
                                 % (old['id'], key, old.get(key), new.get(key)))
        # 3. The page says that it is behind: the saved world has nothing newer than 27 December.
        status = story['status']
        self.assertTrue(status.get('ok'), 'The status says the run failed: %s' % status.get('cause'))
        focus = status['sources']['search:focus']
        self.assertTrue(focus['ok'] and focus['incomplete_since'] == now[:10] and '2026-12-2' in focus['why'],
                        'PubMed listed nothing after 27 December 2026 and the run is weeks later. The focus search should be marked '
                        'as possibly incomplete since %s, naming its newest paper. It says: %s' % (now[:10], focus))
        # 4. December is a finished month by now: one file, and its cards beside it.
        self.assertTrue(os.path.isfile(os.path.join(story['root'], 'data', 'months', '2026-12.js'))
                        and os.path.isfile(os.path.join(story['root'], 'data', 'cards', '2026-12.js'))
                        and not glob.glob(os.path.join(story['root'], 'data', 'days', '2026-12-*.js')),
                        'December 2026 should have been joined into data/months/2026-12.js and data/cards/2026-12.js, and its day files deleted.')
        self.assertEqual(status['files']['days'], sorted(desk.day_files(story['root'])), 'The status lists day files that do not exist, or misses some.')
        self.assertIn('2026-12', status['files']['months'])
        if slices:
            self.assertRegex(done.out, r'Catching up in \d+ slices', 'After 300 days the job should catch up in slices and say so.')
        return story, log

    def test_after_30_days(self):
        """Gap: the first run after 30 days leaves no hole"""
        self.no_hole('30 days', desk.GAP_30_NOW, slices=False)

    def test_after_300_days(self):
        """Gap: the first run after 300 days leaves no hole, and catches up in slices"""
        self.no_hole('300 days', desk.GAP_300_NOW, slices=True)

    def test_a_month_file_holds_what_the_day_files_held(self):
        """Gap: joining a finished month into one file loses no line and no change"""
        story = self.story('30 days')
        month = desk.read_call(os.path.join(story['root'], 'data', 'months', '2026-12.js'))
        self.assertEqual(month.get('month'), '2026-12')
        days = dict((day['day'], day) for day in month['days'])
        for day, body in sorted(RUN['base days'].items()):
            old = json.loads(body.decode('utf-8')[len('DESK.day('):].rstrip().rstrip(';').rstrip(')'))
            self.assertIn(day, days, 'The month file has no entry for %s.' % day)
            self.assertEqual(days[day]['bars'], old['bars'], 'The bars of %s changed when the month was joined.' % day)
            have = [json.dumps(line, sort_keys=True) for line in days[day]['papers']]
            for line in old['papers']:
                self.assertIn(json.dumps(line, sort_keys=True), have, 'A paper line of %s is not in the month file as it was: %s' % (day, line.get('id')))
        cards = desk.read_call(os.path.join(story['root'], 'data', 'cards', '2026-12.js'))
        log = desk.Log(story['root'])
        wanted = sorted(line['id'] for line in log.lines if line.get('card') and line['day'].startswith('2026-12'))
        self.assertEqual(sorted(line['id'] for line in cards['papers']), wanted, 'data/cards/2026-12.js does not hold exactly the cards of December.')


class HalfWay(Repeat):

    def test_a_run_that_fails_half_way_saves_what_came(self):
        """Half way: PubMed lists the new papers but does not send them: the run fails, and nothing is lost"""
        story = self.story('half way')
        failed, status = story['failed'], story['between']['status']
        self.assertEqual(failed.code, 1, 'The run should fail (status 1); it ended with %d:\n%s' % (failed.code, failed.tail()))
        self.assertFalse(status.get('ok'))
        self.assertRegex(status.get('cause', ''), r'PubMed did not send the papers', 'The cause does not say what happened: "%s"' % status.get('cause'))
        wrong = desk.lost_data(story['before'], story['between']['days'])
        self.assertEqual(wrong, [], 'Good data was lost: %s' % '; '.join(wrong))
        self.assertTrue(status['sources']['watch']['ok'], 'The journal watch answered, yet it is marked as failed.')
        saved = story['between']['days'].get(desk.DAY_NOW[:10], b'').decode('utf-8')
        self.assertIn('"src":"crossref"', saved, 'What the journal watch found was not saved when PubMed failed.')
        self.assertEqual(status['sources']['search:focus'].get('incomplete_since'), desk.DAY_NOW[:10])

    def test_the_next_run_repairs_it(self):
        """Half way: the next run brings in the papers that were not sent, once, and clears the marks"""
        story = self.story('half way')
        self.good(story['repaired'], 'repair run')
        log = desk.Log(story['root'])
        self.assertEqual(log.twice, [], 'These papers are in the log twice: %s' % log.twice[:5])
        missing = [record['pmid'] for record in desk.saved_records()
                   if desk.BASE_LAST < record['entrez'] <= desk.DAY_NOW[:10] and record['found_by'] and log.find(record['pmid']) is None]
        self.assertEqual(missing, [], 'After the repair these papers are still missing: PubMed IDs %s' % missing[:8])
        status = story['status']
        marked = sorted(name for name, source in status['sources'].items() if name.startswith('search:') and (not source['ok'] or source['incomplete_since']))
        self.assertEqual(marked, [], 'After a good run these searches are still marked as failed or incomplete: %s' % marked)
        wrong = desk.lost_data(story['between']['days'], desk.day_files(story['root']))
        self.assertEqual(wrong, [], 'The repair run changed lines that were already saved: %s' % '; '.join(wrong))


class Killed(Repeat):

    def test_a_killed_replay_is_repaired_by_the_next_one(self):
        """Killed: a replay killed after its first day file is finished by the next one: no paper twice, none missing"""
        story = self.story('killed', replies=False)
        if story.get('reached') is None:
            self.skipTest('the replay could not be killed half way in three tries (it finished too fast, or never started)')
        self.good(story['repair'], 'the replay after the kill')
        whole = self.story('replay twice', replies=False)
        clean, mended = desk.Log(whole['root']), desk.Log(story['root'])
        self.assertEqual(mended.twice, [], 'After the repair these papers are in the log twice: %s' % mended.twice[:5])
        for day in sorted(clean.days):
            want = sorted(line['id'] for line in clean.days[day]['papers'])
            have = sorted(line['id'] for line in mended.days.get(day, {'papers': []})['papers'])
            self.assertEqual(have, want, 'The replay was killed with %d of 27 days written. After the repair, %s holds %d papers where '
                             'an unbroken replay holds %d.' % (len(story['reached']), day, len(have), len(want)))
        differ = []
        for line in clean.lines:
            other = mended.by_id[line['id']]
            for key in ('card', 'm', 'list', 'x', 'merged_into', 'g', 'also', 'flag'):
                if line.get(key) != other.get(key):
                    differ.append('%s: %s is %r, and %r in an unbroken replay' % (line['id'], key, other.get(key), line.get(key)))
        self.assertEqual(differ, [], 'After the repair %d verdicts differ from an unbroken replay, for example: %s' % (len(differ), '; '.join(differ[:3])))
        leftovers = [name for name in desk.snapshot(story['root']) if name.endswith('.tmp')]
        self.assertEqual(leftovers, [], 'Half-written files are left behind: %s' % leftovers)

    def test_what_a_killed_run_leaves_is_readable(self):
        """Killed: every data file a killed run leaves behind is whole (written in one piece, or not at all)"""
        story = self.story('killed', replies=False)
        if story.get('reached') is None:
            self.skipTest('the replay could not be killed half way in three tries')
        for name, body in sorted(story['left'].items()):
            if name.startswith('data/') and name.endswith('.js'):
                text = body.decode('utf-8')
                try:
                    json.loads(text[text.index('(') + 1:text.rindex(')')])
                except ValueError:
                    self.fail('%s was left half-written by the killed run.' % name)


if __name__ == '__main__':
    desk.main()
