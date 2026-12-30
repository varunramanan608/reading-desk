#!/usr/bin/env python3
"""The daily job of Reading Desk. One command, the same on GitHub and on any computer:

    python3 job/refresh.py

It needs Python 3.9 or later and nothing else: no packages, no key, no AI.

What a run does, in this order (each step prints one plain line):

  1. Leaves at once if the public page already shows a good run under 12 hours old.
  2. Asks PubMed for each of the eight searches, from that search's own last success minus an
     overlap, and fetches the papers the log does not have yet.
  3. Judges every reply before trusting it. A bad reply is rejected and the last good data stays.
  4. Asks Crossref what the watched journals registered (PubMed holds some of them late or never).
  5. For each day: joins papers that are one paper, scores them, sets the day's bars, decides which
     get a card, extracts the card facts, and adds one line a paper to that day's file.
  6. Looks up the reference lists of the day's cards.
  7. Upkeep and the optional sources, each in its own "try" with its own time limit.
  8. Writes data/living.js if it changed, job/state.json, and last of all data/status.js.

If the focus search fails, or more than half of the other searches, or the journal watch, the run
saves what came, writes the status with the cause in plain words, and ends with status 1.
Good data is never replaced by an empty result. An optional step can never lose a paper.

    --force             run even if the public page shows a success under 12 hours old
    --now ISO           pretend it is this moment (tests)
    --root DIR          the repository to read and write (default: the folder above job/). If DIR has no
                        job/settings.json of its own, the settings, the reading index and the learned line
                        beside this code are used; a DIR with its own settings is read as a whole repository
    --fixtures DIR      answer every request from saved replies in DIR; never touch the network
    --record DIR        save every reply into DIR while running (abstracts are replaced by invented text)
    --break SPEC        tests only: make a source fail. NAME=MODE, comma-separated. NAME: pubmed, crossref,
                        biorxiv, psyarxiv, europepmc, trials or search:<id>. MODE: down, errorpage, empty
    --backfill DAYS     fetch the last DAYS days and file papers under the day PubMed created them
    --replay FILE       no network: read parsed records (one JSON object a line) and replay one run a day
    --from DAY --to DAY the days to replay
    --crash             tests only: fail on the first line
    refresh.py issue    print the weekly issue if one is due (title, then the body); nothing if not
    refresh.py alarm    print the alarm issue if the public page is more than three days old
    refresh.py stamp    print the time stamp of the last run

Ends with status 0 after a good run, 1 after a failed one (the cause is in data/status.js),
3 when it left at once because the page was fresh.

The parts are in job/lib/. Every word, point, quota and address is in job/settings.json.
"""
import argparse
import copy
import datetime
import importlib
import json
import os
import re
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import crossref, pubmed                                    # noqa: E402
from lib.net import Deadline, Net, SourceError, parse_breaks        # noqa: E402
from lib.store import Store, add_days, days_between, unwrap, write_text   # noqa: E402

VERSION = 1
FRESH_HOURS = 12
SLICE_DAYS = 30            # a long gap is caught up in slices of this many days, saving after each
LONG_GAP = 35              # days without a run after which the catch-up is sliced
OTHER_SOURCES = [('watch', 'Journal watch', 'watch', True), ('references', 'Reference lists', 'extra', False),
                 ('preprints', 'Preprint servers', 'extra', False), ('trials', 'Trial registry', 'extra', False),
                 ('retractions', 'Retraction check', 'extra', False)]
# Reasons that keep a paper off the cards whatever any search says. The others can lapse.
FIXED_REASONS = ('protocol', 'correction', 'bibliometric', 'language', 'type', 'meeting', 'off topic')
NOTICE_WORDS = ('retract', 'concern', 'republish', 'erratum')


# ---------------------------------------------------------------------- small helpers

def stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def read_moment(text):
    """'2026-12-30T07:41:12Z' or '2026-12-30' as a moment in UTC."""
    moment = datetime.datetime.fromisoformat(text.strip().replace('Z', '+00:00'))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc)


def read_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def brief(error):
    """An error in a few plain words, for the status and the log."""
    if isinstance(error, SourceError):
        return error.reason
    text = str(error).strip().replace('\n', ' ')
    return ('%s: %s' % (type(error).__name__, text))[:200] if text else type(error).__name__


def sentence(text):
    text = text.strip()
    if not text:
        return ''
    return text[0].upper() + text[1:] + ('' if text[-1] in '.!?' else '.')


def number(value):
    """7.0 -> '7', 7.5 -> '7.5'."""
    try:
        return ('%.2f' % float(value)).rstrip('0').rstrip('.')
    except (TypeError, ValueError):
        return str(value)


def union(first, second):
    out = list(first or [])
    for item in second or []:
        if item not in out:
            out.append(item)
    return out


# ---------------------------------------------------------------------- what every part is handed

class Ctx(object):
    """Everything a part of the job needs: settings, the time, the door to the internet, the data files,
    the job's memory (state), and the status and living lists that are written at the end."""

    def __init__(self, root, now):
        self.root = root
        self.now = now
        self.today = now.strftime('%Y-%m-%d')
        self.settings = {}
        self.reading = {'classics': [], 'questions': []}
        self.net = None
        self.store = None
        self.state = {}
        self.status = {}
        self.living = {}
        self.cited = {}            # paper id -> {"dois": [...], "pmids": [...]}: reference lists seen in this run
        self.ask_references = []   # cards whose reference list has to come from Crossref
        self.catching_up = False
        self.faults = set()

    def at(self, moment):
        self.now = moment
        self.today = moment.strftime('%Y-%m-%d')

    def log(self, text):
        print(text)
        sys.stdout.flush()

    def deadline(self, seconds):
        """A stopwatch: .left() says how many seconds remain."""
        return Deadline(seconds)

    def note(self, text):
        """One line a maintainer should see. It goes into the log and into data/status.js."""
        notes = self.status.setdefault('notes', [])
        if text not in notes:
            notes.append(text)
            self.log('NOTE: ' + text)

    def remember(self):
        """Save the job's memory now, for work that must not be forgotten if the run is killed."""
        save_state(self)

    def limit(self, name, default):
        try:
            return float((self.settings.get('limits') or {}).get(name, default))
        except (TypeError, ValueError):
            return float(default)


class Tools(object):
    """The parts that choose and describe papers. score, bars and merge are needed; the rest are optional."""
    scorer = None
    bars = None
    merge = None
    facts = None
    attach = None
    upkeep = None
    preprints = None
    trials = None


def optional_part(ctx, name):
    """Load job/lib/<name>.py if it is there and sound. A missing or broken one costs a note, never the run."""
    try:
        return importlib.import_module('lib.' + name)
    except Exception as error:
        ctx.note('The optional part job/lib/%s.py could not be loaded (%s). The run went on without it.' % (name, brief(error)))
        return None


def load_tools(ctx, wanted=('facts', 'attach', 'upkeep', 'preprints', 'trials')):
    tools = Tools()
    needed = {}
    for name in ('score', 'bars', 'merge'):
        try:
            needed[name] = importlib.import_module('lib.' + name)
        except Exception as error:
            raise RuntimeError('the part job/lib/%s.py is missing or cannot be loaded (%s). Restore it from an earlier commit'
                               % (name, brief(error)))
    score, tools.bars, tools.merge = needed['score'], needed['bars'], needed['merge']
    learned = None
    learned_file = (ctx.settings.get('learned_line') or {}).get('file') or 'job/learned.json'
    if os.path.isfile(job_file(ctx.root, learned_file)):
        learned = score.check_learned(read_json(job_file(ctx.root, learned_file)))
        if learned is None:
            ctx.note('%s cannot be read as a learned line (job/lib/score.py says what it must hold), so the '
                     'learned line counts zero.' % learned_file)
    tools.scorer = score.Scorer(ctx.settings, learned)
    ctx.scorer = tools.scorer
    for name in wanted:
        setattr(tools, name, optional_part(ctx, name))
    return tools


# ---------------------------------------------------------------------- the status file

def blank_living():
    return {'questions': {}, 'builds_on_now': {'made': '', 'works': []}, 'may_have_missed': {'made': '', 'papers': []},
            'meetings': [], 'never_found': {'made': '', 'works': []}, 'journals_dropped': []}


def start_status(ctx, previous):
    """This run's status, begun from the last one so that what is not checked today keeps its last answer."""
    previous = previous if isinstance(previous, dict) else {}
    old_sources = previous.get('sources') if isinstance(previous.get('sources'), dict) else {}
    sources = {}
    listed = [('search:' + s['id'], s.get('label') or s['id'], 'search', True) for s in ctx.settings.get('searches') or []]
    for name, label, kind, essential in listed + OTHER_SOURCES:
        old = old_sources.get(name) if isinstance(old_sources.get(name), dict) else {}
        sources[name] = {'label': label, 'kind': kind, 'essential': essential,
                         'ok': bool(old.get('ok', False)), 'newest': old.get('newest') or '',
                         'last_ok': old.get('last_ok') or '', 'incomplete_since': old.get('incomplete_since'),
                         'why': old.get('why', '') if old else 'Has not run yet.'}
    focus = ''
    for s in ctx.settings.get('searches') or []:
        if s.get('id') == 'focus':
            focus = s.get('query') or ''
    return {'run': stamp(ctx.now), 'ok': False, 'cause': '', 'last_ok': previous.get('last_ok') or '',
            'checked': previous.get('checked', 0), 'newest_day': previous.get('newest_day', ''),
            'sources': sources, 'bars': previous.get('bars') or {},
            'files': previous.get('files') or {'days': [], 'months': [], 'cards': []},
            'notices': [n for n in previous.get('notices') or [] if isinstance(n, dict)],
            'focus_query': focus, 'repo': os.environ.get('GITHUB_REPOSITORY') or previous.get('repo') or '',
            'notes': [], 'version': VERSION}


def source_good(ctx, name, newest=None, doubts=None):
    """A source answered and its reply was accepted. `doubts` are reasons it may still be incomplete."""
    entry = ctx.status['sources'][name]
    entry['ok'] = True
    entry['last_ok'] = stamp(ctx.now)
    if newest:
        entry['newest'] = max(entry.get('newest') or '', newest)
    if doubts:
        entry['incomplete_since'] = entry.get('incomplete_since') or ctx.today
        entry['why'] = sentence('; '.join(doubts))
    else:
        entry['incomplete_since'] = None
        entry['why'] = ''
    return entry


def source_bad(ctx, name, why):
    """A source failed or its reply was rejected. Its last good data stays; the page says since when."""
    entry = ctx.status['sources'][name]
    entry['ok'] = False
    entry['incomplete_since'] = entry.get('incomplete_since') or ctx.today
    entry['why'] = sentence(why)
    return entry


def finish(ctx, tools, causes):
    """Step 8: the living lists if they changed, the job's memory, and last of all the status."""
    status = ctx.status
    status['ok'] = not causes
    status['cause'] = ' '.join(sentence(cause) for cause in causes)
    try:
        days = ctx.store.days()
        newest = days[-1] if days else ''
        status['newest_day'] = newest
        status['checked'] = len(ctx.store.lines(newest)) if newest else 0
        status['files'] = ctx.store.files()
    except Exception as error:
        status['ok'] = False
        status['cause'] = (status['cause'] + ' ' + sentence('The data files could not be read: %s' % brief(error))).strip()
    try:
        bars = ctx.store.bars(ctx.today)
        if not bars and tools is not None and tools.bars is not None:
            bars = tools.bars.set_bars(ctx.store.recent(ctx.today, bar_window(ctx)), ctx.today, ctx.settings)
        status['bars'] = bars or status.get('bars') or {}
    except Exception as error:
        ctx.log('Today\'s bars could not be worked out for the status (%s); the last ones are shown.' % brief(error))
    cutoff = add_days(ctx.today, -90)
    kept = [n for n in status.get('notices') or [] if str(n.get('since') or ctx.today) >= cutoff]
    status['notices'] = sorted(kept, key=lambda n: str(n.get('since') or ''), reverse=True)
    try:
        if ctx.store.write_living(ctx.living):
            ctx.log('Wrote data/living.js (its content changed).')
    except Exception as error:
        ctx.note('data/living.js could not be written (%s).' % brief(error))
    save_state(ctx)
    if status['ok']:
        status['last_ok'] = status['run']       # the time of the last good run; a failed run leaves it alone
    ctx.store.write_status(status)
    counts = ctx.net.counts if ctx.net else {}
    by_source = ' (%s)' % ', '.join('%s %d' % (name, counts[name]) for name in sorted(counts, key=lambda n: (-counts[n], n))) if counts else ''
    ctx.log('Wrote data/status.js. %s %d requests were made%s.' % (
        'The run was good.' if status['ok'] else 'THE RUN FAILED: ' + status['cause'], ctx.net.count if ctx.net else 0, by_source))
    return 0 if status['ok'] else 1


def save_state(ctx):
    """job/state.json is rewritten only when its content changed, so a second run on one day changes nothing."""
    path = os.path.join(ctx.root, 'job', 'state.json')
    text = json.dumps(ctx.state, indent=1, sort_keys=True, ensure_ascii=True) + '\n'
    try:
        with open(path, encoding='utf-8') as handle:
            if handle.read() == text:
                return
    except OSError:
        pass
    write_text(path, text)


def bar_window(ctx):
    try:
        return int((ctx.settings.get('bar') or {}).get('window_days') or 90)
    except (TypeError, ValueError):
        return 90


# ---------------------------------------------------------------------- step 1: is the page fresh?

def page_is_fresh(ctx, options):
    """True when the public page (or, away from GitHub, the local copy) shows a good run under 12 hours old."""
    shown = None
    repo = os.environ.get('GITHUB_REPOSITORY') or ''
    if '/' in repo and not options.fixtures and not options.breaks:
        owner, name = repo.split('/', 1)
        try:
            body = ctx.net.get('pages', 'https://%s.github.io/%s/data/status.js' % (owner.lower(), name), deadline=20)
            shown = unwrap(body.decode('utf-8', 'replace'))
        except (SourceError, ValueError):
            return False                    # the page cannot be read: that is a reason to run, not to leave
    else:
        shown = ctx.store.read_status()
    if not isinstance(shown, dict) or not shown.get('ok') or not shown.get('run'):
        return False
    try:
        hours = (ctx.now - read_moment(str(shown['run']))).total_seconds() / 3600.0
    except ValueError:
        return False
    if 0 <= hours < FRESH_HOURS:
        ctx.log('The page shows a good run from %.1f hours ago. Nothing to do (use --force to run anyway).' % hours)
        return True
    return False


# ---------------------------------------------------------------------- step 5: one day's papers

def order_key(paper):
    pmid = str(paper.get('pmid') or '')
    return (0, int(pmid), '') if pmid.isdigit() else (1, 0, str(paper.get('id') or ''))


def filing_day(ctx, paper, history):
    """The day a paper is filed under: the day of the run that first saw it. A replay or a backfill, and
    a run that is catching up on papers more than 7 days old, file it under the day it was created."""
    created = paper.get('created') or ''
    if not pubmed.is_day(created) or created > ctx.today:
        return ctx.today
    if history or (ctx.catching_up and created < add_days(ctx.today, -7)):
        return created
    return ctx.today


def judge_paper(ctx, tools, paper, bars):
    """Score one paper and decide about its card. Returns {"paper", "line", "must", "fault"}."""
    entry = {'paper': paper, 'line': None, 'must': False, 'fault': ''}
    try:
        line = tools.merge.to_line(paper)
    except Exception as error:
        entry['fault'] = brief(error)
        line = {'id': paper['id'], 'pmid': str(paper.get('pmid') or ''), 't': str(paper.get('title') or ''),
                'j': str(paper.get('journal') or ''), 'd': str(paper.get('online') or ''), 'src': str(paper.get('source') or '')}
    line.setdefault('id', paper['id'])
    line.setdefault('by', list(paper.get('found_by') or []))
    if paper.get('other_pmids'):
        line['pmids'] = list(paper['other_pmids'])
    if not paper.get('pmid') and paper.get('source') != 'pubmed':
        line.setdefault('np', True)
    entry['line'] = line
    if entry['fault']:
        line['g'] = {}
        line['why'] = 'Not scored: a fault in the job (%s).' % entry['fault']
        return entry
    try:
        reason = 'meeting' if paper.get('meeting') else (tools.scorer.excluded(paper) or '')
        points = dict(tools.scorer.score(paper) or {})
        if paper.get('preprint') and not reason and 'focus' not in points:
            reason = 'preprint outside focus'
        entry['must'] = (not reason) and bool(tools.scorer.must_card(paper))
        line['g'] = points
        if reason:
            line['x'] = reason
        verdict = tools.bars.judge(line, bars, ctx.settings, entry['must'],
                                   explain=lambda group: tools.scorer.explain(paper, group)) or {}
    except Exception as error:
        entry['fault'] = brief(error)
        line.setdefault('g', {})
        line['why'] = 'Not scored: a fault in the job (%s).' % entry['fault']
        return entry
    if verdict.get('x') and not line.get('x'):
        line['x'] = verdict['x']            # the judge's own reason, e.g. "preprint quota"
    if not line.get('x'):
        if verdict.get('card'):
            line['card'] = verdict['card']
            line['m'] = verdict.get('m') or 0
        if verdict.get('list'):
            line['list'] = True
    line['why'] = why_text(tools, paper, line, verdict)
    if 'focus' in line['g'] and not line.get('topic'):
        try:
            topic = tools.scorer.topic(paper)
            if topic:
                line['topic'] = topic
        except Exception as error:
            ctx.faults.add('topic: ' + brief(error))
    return entry


def why_text(tools, paper, line, verdict):
    """One or two plain sentences: why the paper was or was not shown, with the numbers."""
    why = str(verdict.get('why') or '').strip()
    if line.get('x'):
        return why or 'Never shown as a card: %s.' % line['x']
    if 'Points for' in why or not line.get('g'):
        return why
    if not (verdict.get('card') or verdict.get('list')):
        # Most papers are not shown: their sentence stays short, because it is stored for every one of them.
        return why
    group = line.get('card') or max(line['g'], key=lambda name: line['g'][name])
    try:
        parts = [(name, points) for name, points in tools.scorer.explain(paper, group) or [] if points]
    except Exception:
        parts = []
    if parts:
        why = (why + ' ' if why else '') + 'Points for: %s.' % ', '.join('%s %s' % (name, number(points)) for name, points in parts[:8])
    return why


def also_entry(line, kind):
    return {'pmid': line.get('pmid') or '', 'id': line['id'], 't': line.get('t') or '', 'kind': kind}


def join_lines(ctx, changes, day, away, into, kind, batch):
    """One paper, one card: `away` is shown with `into` and gets no card of its own.

    away, into: lines. A line that was logged on an earlier day is amended with a change line;
    a line that is being written today is amended directly.
    """
    words = {'comment': 'It is a commentary on that paper.', 'preprint': 'It is the preprint of that paper.',
             'published': 'It is the published version of that preprint, which already had its card.'}
    if away['id'] in batch:
        for key in ('card', 'm', 'list'):
            away.pop(key, None)
        away['merged_into'] = into['id']
        away['why'] = 'Shown with "%s". %s' % ((into.get('t') or into['id'])[:90], words.get(kind, ''))
    else:
        changes.append((max(day, away.get('day') or day), {'id': away['id'], 'merged_into': into['id']}))
    extra = also_entry(away, kind)
    if into['id'] in batch:
        if extra['id'] not in [item.get('id') for item in into.get('also') or []]:
            into.setdefault('also', []).append(extra)
    elif into.get('card') or into.get('list'):
        if extra['id'] not in [item.get('id') for item in into.get('also') or []]:
            changes.append((max(day, into.get('day') or day), {'id': into['id'], 'set': {'also': list(into.get('also') or []) + [extra]}}))


def card_again(ctx, line, preprint, day):
    """One paper, one card: a published version normally joins the card its preprint already had.
    But when that card is old (preprints.card_again_after_days in the settings; 0 or absent: never) and
    the published version earns a card by itself, the card moves to the published version. The reader
    then sees the paper once more, as published, and the preprint is listed with it."""
    try:
        after = int((ctx.settings.get('preprints') or {}).get('card_again_after_days') or 0)
    except (TypeError, ValueError):
        after = 0
    if after <= 0 or not line.get('card') or not preprint.get('card') or not pubmed.is_day(preprint.get('day') or ''):
        return False
    return days_between(preprint['day'], day) >= after


def must_from_line(tools, line):
    """Was this logged card an always-show one? Asked again from its title, for the preprint quota."""
    try:
        return bool(tools.scorer.must_card({'title': line.get('t') or '', 'abstract': [], 'pubtypes': [], 'language': ['eng'],
                                            'found_by': list(line.get('by') or []), 'journal': line.get('j') or '',
                                            'keywords': [], 'mesh': [], 'preprint': bool(line.get('pre'))}))
    except Exception:
        return False


def preprint_cards_so_far(ctx, tools, day):
    """Preprints that had a card in the seven days before `day` or on it, not counting always-shown titles."""
    return len([line for line in ctx.store.recent(add_days(day, 1), 8)
                if line.get('card') and line.get('pre') and not must_from_line(tools, line)])


def preprint_quota(ctx, tools, day, entries):
    """Preprints get at most two cards a week. A title on the always-show list does not count towards the two.
    The judge keeps this count itself when the bars carry "preprint_cards"; this is the net under it."""
    try:
        allowed = int((ctx.settings.get('preprints') or {}).get('per_week', 2))
    except (TypeError, ValueError):
        allowed = 2
    hopeful = [e for e in entries if e['line'].get('card') and (e['line'].get('pre') or e['paper'].get('preprint')) and not e['must']]
    if not hopeful:
        return
    used = preprint_cards_so_far(ctx, tools, day)
    for entry in sorted(hopeful, key=lambda e: -float(e['line'].get('m') or 0)):
        if used < allowed:
            used += 1
            continue
        line = entry['line']
        for key in ('card', 'm'):
            line.pop(key, None)
        line['x'] = 'preprint quota'
        line['why'] = ('Cleared the bar, but %d preprints already had a card in these seven days. ' % allowed) + line.get('why', '')


def add_facts(ctx, tools, paper, line, only_flag=False):
    """Facts, one quoted sentence and a flag for a card or a listed paper. Optional: a fault costs a note."""
    if tools.facts is None:
        return
    try:
        found = tools.facts.card_facts(paper) or {}
    except Exception as error:
        ctx.faults.add('card facts: ' + brief(error))
        return
    if found.get('flag'):
        line['flag'] = found['flag']
    if only_flag:
        return
    if found.get('facts'):
        line['facts'] = list(found['facts'])
    if found.get('q'):
        line['q'] = found['q']


def cited_in_record(paper):
    """The reference list PubMed itself holds for a paper (about half have one): (DOIs, PubMed IDs)."""
    dois, pmids = [], []
    for reference in paper.get('references') or []:
        if not isinstance(reference, dict):
            continue
        if reference.get('doi'):
            dois.append(pubmed.norm_doi(reference['doi']))
        if str(reference.get('pubmed') or '').isdigit():
            pmids.append(str(reference['pubmed']))
    return dois, pmids


def add_links(ctx, tools, line, dois, pmids, abstract=None):
    """"Builds on", the classics it cites and the questions it bears on, from a reference list. Returns what was set."""
    ctx.cited[line['id']] = {'dois': list(dois), 'pmids': list(pmids)}
    if tools.attach is None:
        return {}
    subject = dict(line)
    if abstract:
        subject['abstract'] = abstract      # a question's phrase may be in the abstract; it is not stored
    try:
        found = tools.attach.attach(subject, list(dois), list(pmids), ctx.reading) or {}
    except Exception as error:
        ctx.faults.add('attach: ' + brief(error))
        return {}
    # "cl" is written even when it is empty: it says that this paper's reference list has been read.
    links = dict((key, found[key]) for key in ('on', 'qs') if found.get(key))
    links['cl'] = list(found.get('cl') or [])
    return links


def describe(ctx, tools, paper, line, day):
    """Everything a card or a listed paper carries beyond its score."""
    add_facts(ctx, tools, paper, line)
    dois, pmids = cited_in_record(paper)
    if dois or pmids:
        line.update(add_links(ctx, tools, line, dois, pmids, paper.get('abstract')))
    elif line.get('card') and paper.get('doi'):
        ctx.ask_references.append({'id': line['id'], 'doi': paper['doi'], 'm': line.get('m') or 0, 'day': day,
                                   'abstract': paper.get('abstract')})


def upgrade(ctx, tools, entry, old, day, changes):
    """A paper the log already holds came again: with a PubMed ID it lacked, or found by one more search.
    The old line stays as it is; what is new is written as one change."""
    paper, new = entry['paper'], entry['line']
    delta = {}
    if paper.get('pmid') and not old.get('pmid'):
        delta['pmid'] = str(paper['pmid'])
        if old.get('np'):
            delta['np'] = False
    # PubMed sometimes holds one paper (one DOI) under two IDs. The second is kept as another
    # name of the same line, so that it is not taken for a new paper at every run.
    names = [str(paper['pmid'])] if paper.get('pmid') else []
    names = [pmid for pmid in union(names, paper.get('other_pmids')) if pmid != str(delta.get('pmid') or old.get('pmid') or '')]
    if [pmid for pmid in names if pmid not in (old.get('pmids') or [])]:
        delta['pmids'] = union(old.get('pmids'), names)
    by = union(old.get('by'), new.get('by'))
    if by != list(old.get('by') or []):
        delta['by'] = by
    points = dict(old.get('g') or {})
    points.update(new.get('g') or {})
    if points != (old.get('g') or {}):
        delta['g'] = points
    if new.get('free') and not old.get('free'):
        delta['free'] = new['free']
    settled = old.get('card') or old.get('merged_into') or old.get('x') in FIXED_REASONS or entry['fault']
    if not settled:
        if old.get('x') and not new.get('x'):
            delta['x'] = None
        if new.get('card'):
            delta.update({'card': new['card'], 'm': new.get('m', 0), 'why': new.get('why', '')})
        if new.get('list') and not old.get('list'):
            delta['list'] = True
            delta.setdefault('why', new.get('why', ''))
        if new.get('topic') and not old.get('topic'):
            delta['topic'] = new['topic']
    shown = (old.get('card') or old.get('list') or delta.get('card') or delta.get('list'))
    if shown and not old.get('facts') and not old.get('q') and ('pmid' in delta or 'card' in delta or 'list' in delta):
        extra = dict(old)
        extra.update((key, value) for key, value in delta.items() if value is not None)
        before = dict(extra)
        describe(ctx, tools, paper, extra, day)
        for key in ('facts', 'q', 'flag', 'on', 'cl', 'qs'):
            if extra.get(key) and extra.get(key) != before.get(key):
                delta[key] = extra[key]
    if delta:
        changes.append((max(day, old.get('day') or day), {'id': old['id'], 'set': delta}))


def file_day(ctx, tools, day, papers, change_day=None):
    """Step 5 for the papers that belong to one day. Returns (lines written, cards among them)."""
    if not papers:
        return 0, 0
    store = ctx.store
    change_day = change_day or day
    known, unknown, seen = [], [], {}
    for paper in sorted(papers, key=order_key):
        if not paper.get('id'):
            paper['id'] = tools.merge.paper_id(paper)
        if paper['id'] in seen:
            # PubMed sometimes holds one paper (one DOI) under two or three IDs, for example a letter
            # and the replies to it. It is logged once; the other IDs are kept as further names.
            first = seen[paper['id']]
            if paper.get('pmid') and first.get('pmid') and str(paper['pmid']) != str(first['pmid']):
                first['other_pmids'] = union(first.get('other_pmids'), [str(paper['pmid'])])
            first['found_by'] = union(first.get('found_by'), paper.get('found_by'))
            continue
        seen[paper['id']] = paper
        old = store.find(paper['id']) or (store.find(paper['pmid']) if paper.get('pmid') else None)
        if old is not None:
            paper['found_by'] = union(old.get('by'), paper.get('found_by'))
            known.append((paper, old))
        else:
            unknown.append(paper)
    pairs = list(tools.merge.link_up(unknown, store)) if unknown else []
    bars = store.bars(day)                  # a second run on one day reuses that day's bars
    if bars:
        if 'preprint_cards' in bars:
            bars['preprint_cards'] = preprint_cards_so_far(ctx, tools, day)
    else:
        bars = tools.bars.set_bars(store.recent(day, bar_window(ctx)), day, ctx.settings)
    bars_as_set = copy.deepcopy(bars)       # the judge counts preprint cards inside its copy
    judge_counts = 'preprint_cards' in bars

    entries, batch, changes = [], {}, []
    for paper, verdict in pairs:
        kind = verdict[0] if verdict else 'new'
        target = verdict[1] if verdict and len(verdict) > 1 else None
        # A commentary, or a preprint that arrives after its published version, is shown with the other
        # paper and gets no card. It is judged against a copy of the bars, so that it cannot use up one
        # of the week's places for preprints.
        joins = kind in ('comment_on', 'preprint_of') and target and (target in seen or store.find(target) is not None)
        entry = judge_paper(ctx, tools, paper, copy.deepcopy(bars) if joins else bars)
        entry['kind'], entry['target'] = kind, target
        if entry['line']['id'] in batch:
            continue
        entries.append(entry)
        batch[entry['line']['id']] = entry['line']
    again = []
    for paper, old in known:
        entry = judge_paper(ctx, tools, paper, bars)
        entry['old'] = old
        again.append(entry)
    faults = [entry['fault'] for entry in entries + again if entry['fault']]
    if len(faults) > max(3, len(entries + again) // 10):
        raise RuntimeError('scoring failed on %d of %d papers of %s (%s)' % (len(faults), len(entries + again), day, faults[0]))
    if faults:
        ctx.note('%d papers of %s could not be scored (%s). They are logged without a score.' % (len(faults), day, faults[0]))

    # One paper, one card.
    for entry in entries:
        kind, target, line = entry['kind'], entry['target'], entry['line']
        if kind == 'new' or not target or target == line['id']:
            continue
        other = batch.get(target) or store.find(target)
        if other is None:
            continue                                    # nothing to join it to: it stands alone
        if kind == 'comment_on':
            join_lines(ctx, changes, change_day, line, other, 'comment', batch)
        elif kind == 'preprint_of':
            join_lines(ctx, changes, change_day, line, other, 'preprint', batch)
        elif kind == 'published_of':
            moves = card_again(ctx, line, other, day)
            if other['id'] not in batch and other.get('card') and not moves:
                join_lines(ctx, changes, change_day, line, other, 'published', batch)
            else:
                join_lines(ctx, changes, change_day, other, line, 'preprint', batch)
                if moves:
                    line['why'] = ('%s Its preprint had a card on %s. That is %d days ago, so the published version is shown again.'
                                   % (line.get('why', ''), other.get('day'), days_between(other['day'], day))).strip()
        elif kind == 'same':
            join_lines(ctx, changes, change_day, line, other, 'preprint' if line.get('pre') else 'published', batch)

    if not judge_counts:
        preprint_quota(ctx, tools, day, entries + again)

    for entry in entries:
        paper, line = entry['paper'], entry['line']
        if line.get('card') or line.get('list'):
            describe(ctx, tools, paper, line, day)
        elif any(word in str(notice.get('type') or '').lower() for notice in paper.get('notices') or [] for word in NOTICE_WORDS):
            add_facts(ctx, tools, paper, line, only_flag=True)
    for entry in again:
        upgrade(ctx, tools, entry, entry['old'], change_day, changes)

    # The changes come first. They all amend papers logged earlier, and a run killed after them works them
    # out again and finds them done. In the other order a killed run would lose them: the next run takes
    # the new papers for known ones and never joins them to the older card.
    for when, change in changes:
        store.change(when, change)
    written = store.append(day, bars_as_set, [entry['line'] for entry in entries])
    cards = len([entry for entry in entries if entry['line'].get('card')])
    return written, cards


def file_by_day(ctx, tools, papers, history=False):
    """Sort papers into the days they are filed under and file each day, oldest first."""
    by_day = {}
    for paper in papers:
        by_day.setdefault(filing_day(ctx, paper, history), []).append(paper)
    written = cards = 0
    for day in sorted(by_day):
        w, c = file_day(ctx, tools, day, by_day[day], change_day=day if history else ctx.today)
        written, cards = written + w, cards + c
    return written, cards, sorted(by_day)


# ---------------------------------------------------------------------- steps 2 and 3: PubMed

def spans_from(first, today, overlap):
    """One span when the gap is short; slices of 30 days when the job has been away for more than 35."""
    if days_between(first, today) <= LONG_GAP + overlap:
        return [(first, today)]
    spans, start = [], first
    while start <= today:
        end = min(add_days(start, SLICE_DAYS - 1), today)
        spans.append((start, end))
        start = add_days(end, 1)
    return spans


def step_pubmed(ctx, tools, options, causes):
    settings = ctx.settings
    listed = [s for s in settings.get('searches') or [] if s.get('id')]
    searches = [s for s in listed if str(s.get('query') or '').strip()]
    for s in listed:
        if s not in searches:
            source_bad(ctx, 'search:' + s['id'], 'Its query is missing from job/settings.json')
    if 'focus' not in [s['id'] for s in searches]:
        causes.append('The settings hold no search for your focus')
    overlap = int(settings.get('overlap_days', 14))
    memory = ctx.state.setdefault('pubmed', {}).setdefault('searches', {})
    today = ctx.today
    starts = {}
    for s in searches:
        m = memory.setdefault(s['id'], {})
        if options.backfill:
            starts[s['id']] = add_days(today, -options.backfill)
            continue
        # Where this search got to. If the job's memory is lost (or was written by a clock that ran
        # ahead), the log itself says how far this search reached.
        through = m.get('through') or ''
        if not pubmed.is_day(through) or through > today:
            through = ctx.store.reached(today, lambda line, sid=s['id']: sid in (line.get('by') or []))
        start = add_days(through, -overlap)
        since = m.get('incomplete_since')
        if since and since < through:
            # It has been incomplete: look back to the day that began, but never more than one slice.
            start = min(start, max(add_days(since, -overlap), add_days(today, -(LONG_GAP + overlap))))
        starts[s['id']] = start
    if not searches:
        causes.append('The settings name no searches')
        return
    spans = spans_from(min(starts.values()), today, overlap)
    if len(spans) > 1:
        ctx.log('The job has been away since %s. Catching up in %d slices, saving after each.' % (min(starts.values()), len(spans)))

    dead = {}                       # search id -> why it failed; a failed search is not asked again in this run
    fetch_failed = ''
    totals = dict((s['id'], [0, 0]) for s in searches)     # papers listed, days covered
    # Papers PubMed listed and then did not send: {PubMed ID: {"by": [searches], "since": day}}. They are
    # asked for at every run until they come, for 90 days. Their search may have moved past them long ago.
    owed = ctx.state['pubmed'].setdefault('owed', {})
    for pmid in [pmid for pmid in owed if ctx.store.find(pmid) or owed[pmid]['since'] < add_days(today, -90)]:
        del owed[pmid]
    for a, b in spans:
        clock = ctx.deadline(ctx.limit('pubmed_seconds', 240))
        found, asked = {}, []
        for s in searches:
            sid = s['id']
            if sid in dead or starts[sid] > b:
                continue
            low = max(a, starts[sid])
            try:
                with ctx.net.step('search:' + sid, clock):
                    reply = pubmed.search(ctx, s['query'], low, b, phrases_must_exist=True)
                usual = pubmed.usual_a_day(s, memory[sid])
                if not reply['ids'] and usual and usual * (days_between(low, b) + 1) >= 5:
                    # An empty reply never means "no new papers", when this search usually brings some.
                    raise SourceError('pubmed', 'PubMed returned no papers at all for %s to %s' % (low, b))
            except SourceError as error:
                dead[sid] = error.reason
                ctx.log('Search "%s" FAILED: %s. Its last good data is kept.' % (s.get('label') or sid, error.reason))
                continue
            asked.append(sid)
            totals[sid][0] += reply['count']
            totals[sid][1] += days_between(low, b) + 1
            new = 0
            for pmid in reply['ids']:
                line = ctx.store.find(pmid)
                if line is None:
                    new += 1
                elif sid in (line.get('by') or []) or line.get('card') or line.get('x') in FIXED_REASONS or line.get('merged_into'):
                    continue                # nothing new to learn about it
                found.setdefault(pmid, []).append(sid)
            ctx.log('Search "%s": %d papers listed for %s to %s, %d not seen before.' % (s.get('label') or sid, reply['count'], low, b, new))
        for pmid in owed:
            if (a, b) == spans[-1] and asked:
                found.setdefault(pmid, list(owed[pmid]['by']))
        records = []
        if found:
            try:
                with ctx.net.step('fetch', clock):
                    records, skipped, missing = pubmed.fetch_some(ctx, sorted(found, key=int))
                ctx.log('PubMed sent %d papers (%d reports skipped on purpose, %d not returned and asked again next time).'
                        % (len(records), len(skipped), len(missing)))
                early = [r for r in records if r['pmid'] not in owed and pubmed.is_day(r.get('entrez')) and r['entrez'] < add_days(a, -2)]
                if len(early) > max(2, len(records) // 2):
                    # The dates were ignored: these are old papers, and they must not be shown as today's.
                    raise SourceError('pubmed', '%d of the %d papers PubMed sent are from before the days asked for' % (len(early), len(records)))
                for pmid in missing:
                    owed.setdefault(pmid, {'by': found[pmid], 'since': today})
                for pmid in [r['pmid'] for r in records] + skipped:
                    owed.pop(pmid, None)
            except SourceError as error:
                fetch_failed = error.reason
                ctx.log('PubMed FAILED while sending the papers: %s.' % error.reason)
                break
        order = [s['id'] for s in searches]
        papers = [pubmed.complete(record, [sid for sid in order if sid in found.get(record['pmid'], [])]) for record in records]
        written, cards, days = file_by_day(ctx, tools, papers, history=bool(options.backfill))
        if papers:
            ctx.log('Logged %d new papers, %d with a card, under %s.' % (
                written, cards, days[0] if len(days) == 1 else '%d days from %s to %s' % (len(days), days[0], days[-1])))
        for paper in papers:
            for sid in found.get(paper['pmid'], []):
                if paper.get('created'):
                    memory[sid]['newest'] = max(memory[sid].get('newest') or '', paper['created'])
        for sid in asked:
            memory[sid]['through'] = b
        save_state(ctx)

    # Judge each search that answered: is it whole?
    clock = ctx.deadline(ctx.limit('pubmed_seconds', 240))
    for s in searches:
        sid, name = s['id'], 'search:' + s['id']
        m = memory[sid]
        if sid in dead or fetch_failed:
            why = dead.get(sid) or 'PubMed did not send the papers this search found (%s)' % fetch_failed
            source_bad(ctx, name, why)
            m['incomplete_since'] = m.get('incomplete_since') or today
            continue
        came_back = None
        if s.get('known_papers'):
            try:
                with ctx.net.step(name, clock):
                    came_back = pubmed.known_found(ctx, s['query'], [str(p) for p in s['known_papers']])
            except SourceError as error:
                ctx.log('Search "%s": the check of its known papers could not be made (%s).' % (s.get('label') or sid, error.reason))
        a_day = (totals[sid][0] / float(totals[sid][1])) if totals[sid][1] else None
        doubts = pubmed.doubts(s, m, today, came_back, a_day)
        if a_day is not None:
            counts = m.setdefault('counts', {})
            counts.setdefault(today, round(a_day, 2))      # one figure a day: a second run today changes nothing
            for old in sorted(counts)[:-90]:
                del counts[old]
        if doubts:
            m['incomplete_since'] = m.get('incomplete_since') or today
            ctx.log('Search "%s" may be INCOMPLETE: %s.' % (s.get('label') or sid, '; '.join(doubts)))
        else:
            m.pop('incomplete_since', None)
        entry = source_good(ctx, name, m.get('newest'), doubts)
        entry['incomplete_since'] = m.get('incomplete_since')

    others = [s['id'] for s in searches if s['id'] != 'focus']
    lost = [sid for sid in others if sid in dead]
    labels = dict((s['id'], s.get('label') or s['id']) for s in searches)
    if fetch_failed:
        causes.append('PubMed did not send the papers: %s' % fetch_failed)
    if 'focus' in dead:
        causes.append('The search for your focus failed: %s' % dead['focus'])
    if len(lost) * 2 > len(others):
        causes.append('%d of the %d other searches failed (%s: %s)' % (len(lost), len(others), labels[lost[0]], dead[lost[0]]))


# ---------------------------------------------------------------------- step 4: the journal watch

def keep_meetings(ctx, meetings):
    have = {}
    for meeting in ctx.living.get('meetings') or []:
        if isinstance(meeting, dict):
            have[(meeting.get('journal'), meeting.get('day'))] = meeting
    for meeting in meetings:
        have[(meeting['journal'], meeting['day'])] = meeting
    ctx.living['meetings'] = sorted(have.values(), key=lambda m: (str(m.get('day')), str(m.get('journal'))), reverse=True)[:24]


def wanted_by_a_group(ctx, tools, paper):
    """A paper no search found is worth asking about only if it belongs to at least one group."""
    try:
        return bool(tools.scorer.score(paper)) or bool(tools.scorer.must_card(paper))
    except Exception as error:
        ctx.faults.add('score: ' + brief(error))
        return True


def step_watch(ctx, tools, options, causes):
    clock = ctx.deadline(ctx.limit('watch_seconds', 120) * (1 + (options.backfill or 0) // 60))
    since = add_days(ctx.today, -options.backfill) if options.backfill else None
    try:
        with ctx.net.step('watch', clock):
            papers, meetings = crossref.watch(ctx, wanted=lambda paper: wanted_by_a_group(ctx, tools, paper), since=since)
    except SourceError as error:
        where = 'PubMed could not say which of the papers it already holds' if error.source == 'pubmed' else 'Crossref'
        why = '%s: %s' % (where, error.reason) if error.source == 'pubmed' else error.reason
        source_bad(ctx, 'watch', why)
        causes.append('The journal watch failed: %s' % why)
        ctx.log('Journal watch FAILED: %s. Its last good data is kept.' % why)
        return
    keep_meetings(ctx, meetings)
    written, cards, days = file_by_day(ctx, tools, papers, history=bool(options.backfill))
    crossref.done(ctx)
    memory = ctx.state.get('crossref') or {}
    newest = memory.get('newest') or ''
    doubts = []
    if newest and days_between(newest, ctx.today) > 5:
        doubts.append('the newest paper it listed is from %s, more than five days ago' % newest)
    source_good(ctx, 'watch', newest, doubts)
    ctx.log('Journal watch: %d papers that PubMed does not hold were logged, %d with a card; %d conference supplements on file.'
            % (written, cards, len(meetings)))
    recheck_not_in_pubmed(ctx, tools, clock)


def recheck_not_in_pubmed(ctx, tools, clock):
    """Papers logged as "not in PubMed yet" are asked about again: up to 50 a run, cards and lists first."""
    waiting = [line for line in ctx.store.recent(add_days(ctx.today, 1), 180)
               if line.get('np') and not line.get('pmid') and not line.get('x') and not line['id'].startswith('pmid:')]
    waiting.sort(key=lambda line: (0 if line.get('card') else 1 if line.get('list') else 2, line.get('day') or ''))
    waiting = waiting[:pubmed.ASK_DOIS]
    if not waiting:
        return
    records = {}
    try:
        with ctx.net.step('watch', clock):
            held = pubmed.which_dois(ctx, [line['id'] for line in waiting], records, known=crossref.known_paper(ctx))
    except SourceError as error:
        ctx.log('Could not ask PubMed again about %d papers it lacked (%s). They are asked again next time.' % (len(waiting), error.reason))
        return
    changes = []
    for line in waiting:
        if line['id'] in held and line['id'] in records:
            paper = pubmed.complete(records[line['id']], list(line.get('by') or []))
            paper['id'] = line['id']
            entry = judge_paper(ctx, tools, paper, ctx.store.bars(ctx.today) or ctx.store.bars(line['day']))
            upgrade(ctx, tools, entry, line, ctx.today, changes)
    for when, change in changes:
        ctx.store.change(when, change)
    if changes:
        ctx.log('%d papers that were "not in PubMed yet" are in PubMed now.' % len(changes))


# ---------------------------------------------------------------------- step 6: reference lists

def step_references(ctx, tools, options):
    """Ask Crossref what the day's cards cite: one request each, at most 40 a run. A missing list is
    asked for again monthly for six months. Nothing here can lose a paper."""
    memory = ctx.state.setdefault('crossref', {}).setdefault('references', {})
    waiting = memory.setdefault('waiting', {})
    recent = add_days(ctx.today, -7)
    todo = sorted([item for item in ctx.ask_references if item['day'] >= recent], key=lambda item: -float(item['m'] or 0))
    for paper_id in sorted(waiting):
        if waiting[paper_id].get('next', '') <= ctx.today and paper_id not in [item['id'] for item in todo]:
            todo.append({'id': paper_id, 'doi': waiting[paper_id].get('doi') or paper_id, 'again': True})
    most = int(ctx.limit('references_a_run', 40))
    budget = int(ctx.limit('requests_a_run', 100))
    clock = ctx.deadline(ctx.limit('references_seconds', 120))
    asked = got = empty = 0
    failed = ''
    for item in todo:
        line = ctx.store.find(item['id'])
        if line is None or 'cl' in line:
            waiting.pop(item['id'], None)       # gone, or its list has been read meanwhile
            continue
        if failed or asked >= most or ctx.net.count >= budget or clock.left() <= 0:
            waiting.setdefault(item['id'], {'doi': item['doi'], 'since': ctx.today, 'asked': 0})['next'] = add_days(ctx.today, 1)
            continue
        try:
            with ctx.net.step('references', clock):
                asked += 1
                dois = crossref.references(ctx, item['doi'])
        except SourceError as error:
            failed = error.reason
            waiting.setdefault(item['id'], {'doi': item['doi'], 'since': ctx.today, 'asked': 0})['next'] = add_days(ctx.today, 1)
            continue
        if dois is None:
            empty += 1
            entry = waiting.setdefault(item['id'], {'doi': item['doi'], 'since': ctx.today, 'asked': 0})
            entry['asked'] = int(entry.get('asked') or 0) + 1
            entry['next'] = add_days(ctx.today, 30)
            if entry['asked'] > 6:                   # the first time and six monthly tries: give up
                del waiting[item['id']]
            continue
        got += 1
        waiting.pop(item['id'], None)
        found = add_links(ctx, tools, line, dois, [], item.get('abstract'))
        if found:
            ctx.store.change(ctx.today, {'id': line['id'], 'set': found})
    for paper_id in sorted(waiting, key=lambda key: waiting[key].get('since', ''))[:-200]:
        del waiting[paper_id]                        # never let the list grow without end
    if failed:
        source_bad(ctx, 'references', 'Crossref: %s' % failed)
        ctx.log('Reference lists FAILED: %s. The cards are kept; their lists are asked for again next time.' % failed)
    elif asked:
        source_good(ctx, 'references', ctx.today if got else None)
        ctx.log('Reference lists: asked Crossref for %d, got %d, %d not deposited yet (asked again in a month).' % (asked, got, empty))
    else:
        ctx.log('Reference lists: nothing to ask Crossref today.')


# ---------------------------------------------------------------------- step 7: upkeep and the optional sources

def run_optional(ctx, tools, source, module, function, seconds, label):
    """Run one optional part in its own "try" with its own time limit. Returns what it returned, or None."""
    if module is None or not hasattr(module, function):
        if module is None and ctx.status['sources'][source].get('ok'):
            source_bad(ctx, source, 'This part of the job could not be loaded')
        return None
    if ctx.net.count >= ctx.limit('requests_a_run', 100) * 3:
        ctx.note('%s was skipped: this run had already made %d requests.' % (label, ctx.net.count))
        return None
    before = json.dumps(ctx.status['sources'].get(source), sort_keys=True)
    try:
        with ctx.net.step(source, ctx.deadline(seconds)):
            result = getattr(module, function)(ctx)
    except Exception as error:
        if json.dumps(ctx.status['sources'].get(source), sort_keys=True) == before or ctx.status['sources'][source].get('ok'):
            source_bad(ctx, source, '%s failed: %s' % (label, brief(error)))     # it did not say so itself
        ctx.log('%s FAILED: %s. Nothing else is affected.' % (label, brief(error)))
        if isinstance(error, (AttributeError, KeyError, IndexError, NameError, TypeError, ImportError)):
            traceback.print_exc()           # this looks like a fault in the code, so show where
        return None
    if json.dumps(ctx.status['sources'].get(source), sort_keys=True) == before and source != 'retractions':
        source_good(ctx, source)
    ctx.log('%s: done.' % label)
    return result


def step_extras(ctx, tools, options):
    seconds = ctx.limit('extra_seconds', 60)
    found = run_optional(ctx, tools, 'preprints', tools.preprints, 'fetch' if hasattr(tools.preprints, 'fetch') else 'run',
                         seconds, 'Preprint servers')
    if isinstance(found, list) and found:
        try:
            papers = [paper for paper in found if isinstance(paper, dict) and (paper.get('id') or paper.get('doi') or paper.get('title'))]
            written, cards, days = file_by_day(ctx, tools, papers)
            ctx.log('Preprints: %d logged, %d with a card.' % (written, cards))
        except Exception as error:
            source_bad(ctx, 'preprints', 'The preprints could not be filed: %s' % brief(error))
            traceback.print_exc()
    run_optional(ctx, tools, 'trials', tools.trials, 'run' if hasattr(tools.trials, 'run') else 'fetch', seconds, 'Trial registry')
    run_optional(ctx, tools, 'retractions', tools.upkeep, 'run', seconds * 4, 'Upkeep')


# ---------------------------------------------------------------------- a normal run, a backfill, a replay

def normal_run(ctx, options):
    causes, tools = [], None
    try:
        tools = load_tools(ctx)
        last_good = (ctx.state.get('refresh') or {}).get('last_good')
        ctx.catching_up = (not last_good) or days_between(last_good, ctx.today) > 7
        step_pubmed(ctx, tools, options, causes)
        step_watch(ctx, tools, options, causes)
        step_references(ctx, tools, options)
        step_extras(ctx, tools, options)
        joined = ctx.store.join_months(ctx.today)
        if joined:
            ctx.log('Joined finished months into one file each: %s.' % ', '.join(joined))
        if not causes:
            ctx.state.setdefault('refresh', {})['last_good'] = ctx.today
    except Exception as error:
        causes.append('The job itself broke: %s' % brief(error))
        traceback.print_exc()
    for fault in sorted(ctx.faults):
        ctx.note('A fault in an optional part: %s.' % fault)
    return finish(ctx, tools, causes)


def records_by_day(path, first, last):
    """Where in the file the records of each day start, so that two years fit in memory one day at a time."""
    places = {}
    pattern = re.compile(br'"(created|entrez)":\s*"(\d{4}-\d{2}-\d{2})"')
    with open(path, 'rb') as handle:
        while True:
            place = handle.tell()
            row = handle.readline()
            if not row:
                break
            if not row.strip():
                continue
            days = dict((name, day.decode('ascii')) for name, day in pattern.findall(row))
            day = days.get(b'created') or days.get(b'entrez') or ''
            if first <= day <= last:
                places.setdefault(day, []).append(place)
    return places


def replay_run(ctx, options):
    """--replay: no network. The records whose created day is D are day D's catch, for each day in order."""
    causes, tools = [], None
    real_now = ctx.now
    first, last = options.first, options.last
    try:
        tools = load_tools(ctx, wanted=('facts', 'attach', 'upkeep'))
        places = records_by_day(options.replay, first, last)
        memory = ctx.state.setdefault('pubmed', {}).setdefault('searches', {})
        order = [s['id'] for s in ctx.settings.get('searches') or []]
        ctx.log('Replaying %s to %s from a file of saved records: %d days have papers.' % (first, last, len(places)))
        day = first
        quiet = []
        with open(options.replay, 'rb') as handle:
            while day <= last:
                ctx.at(read_moment(day + 'T12:00:00Z'))
                papers = []
                for place in places.get(day, []):
                    handle.seek(place)
                    record = json.loads(handle.readline().decode('utf-8'))
                    if record.get('source', 'pubmed') == 'pubmed':
                        pubmed.complete(record)
                        record['found_by'] = [sid for sid in order if sid in record['found_by']] + [
                            sid for sid in record['found_by'] if sid not in order]
                    line = ctx.store.find(record['pmid']) if record.get('pmid') else ctx.store.find(record.get('id') or '')
                    if line is not None and not [sid for sid in record.get('found_by') or [] if sid not in (line.get('by') or [])]:
                        continue                    # already logged, and nothing new about it
                    papers.append(record)
                    for sid in record.get('found_by') or []:
                        if sid in order and record.get('created'):
                            m = memory.setdefault(sid, {})
                            m['newest'] = max(m.get('newest') or '', record['created'])
                written, cards = file_day(ctx, tools, day, papers)
                if written and tools.upkeep is not None and hasattr(tools.upkeep, 'run'):
                    # A replayed day that brought papers is a run, so upkeep does its work that needs
                    # no network (the questions, the week's note). Its lines about the network it
                    # cannot use are counted, not printed. A day that brought nothing new is not a
                    # run: replaying the same days again must change nothing.
                    speak, ctx.log = ctx.log, quiet.append
                    try:
                        with ctx.net.step('retractions', ctx.deadline(ctx.limit('extra_seconds', 60))):
                            tools.upkeep.run(ctx)
                    except Exception as error:
                        ctx.faults.add('upkeep on a replayed day: ' + brief(error))
                    finally:
                        ctx.log = speak
                joined = ctx.store.join_months(day)
                ctx.log('%s: %d papers in the file, %d logged, %d with a card.%s' % (
                    day, len(places.get(day, [])), written, cards, ' Joined %s.' % ', '.join(joined) if joined else ''))
                day = add_days(day, 1)
        if quiet:
            ctx.log('Upkeep ran on each replayed day. %d of its lines are not shown: in a replay it cannot use the network.' % len(quiet))
        for sid in order:
            m = memory.setdefault(sid, {})
            m['through'] = max(m.get('through') or '', last)
            m.pop('incomplete_since', None)
            entry = source_good(ctx, 'search:' + sid, m.get('newest'))
            entry['last_ok'] = stamp(real_now)
            entry['why'] = 'Filled from a saved file of PubMed records, not fetched by this run.'
        refresh = ctx.state.setdefault('refresh', {})
        refresh['last_good'] = max(refresh.get('last_good') or '', last)
    except Exception as error:
        causes.append('The replay stopped at %s: %s' % (ctx.today, brief(error)))
        traceback.print_exc()
    for fault in sorted(ctx.faults):
        ctx.note('A fault in an optional part: %s.' % fault)
    code = finish(ctx, tools, causes)
    ctx.at(real_now)
    return code


# ---------------------------------------------------------------------- the command line

def job_file(root, name):
    """Where the job reads one of its own files: job/settings.json, job/reading.json, job/learned.json.

    Normally that is the file in the repository it works on. When --root points at a folder that has
    no job/settings.json (a fresh folder for a trial run or a replay), the three files that came with
    this code are used, so that `--root DIR` needs nothing prepared. A folder with settings of its own
    is read as a whole repository: what it lacks is lacking (no job/learned.json there means no learned
    line), and settings that are there but damaged are never passed over.
    """
    if os.path.exists(os.path.join(root, 'job', 'settings.json')):
        return os.path.join(root, name)
    return os.path.join(os.path.dirname(HERE), name)


def only_run(root):
    """Hold the data folder for this run, so that two runs on one computer cannot write over each other.
    Returns the open lock (keep it until the end), or None if another run holds it. The lock is the
    system's own: it leaves no file behind and ends with the program, however that ends."""
    try:
        import fcntl
    except ImportError:
        return True                     # Windows has no such lock
    folder = os.path.join(root, 'data')
    os.makedirs(folder, exist_ok=True)
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(handle)
        return None
    except OSError:
        pass                            # a disk that knows no locks: go on as before
    return handle


def make_ctx(options, offline=False):
    root = os.path.abspath(options.root or os.path.dirname(HERE))
    now = read_moment(options.now) if options.now else datetime.datetime.now(datetime.timezone.utc)
    ctx = Ctx(root, now.replace(microsecond=0))
    ctx.store = Store(root)
    ctx.net = Net(fixtures=options.fixtures, record=options.record, breaks=options.breaks,
                  offline=offline, log=ctx.log)
    settings = read_json(job_file(root, 'job/settings.json'))
    ctx.settings = settings if isinstance(settings, dict) else {}
    ctx.settings_fault = '' if isinstance(settings, dict) else (
        'The settings file job/settings.json is missing or is not valid JSON. Restore it from an earlier commit')
    reading = read_json(job_file(root, 'job/reading.json'))
    if isinstance(reading, dict):
        ctx.reading = reading
    state = read_json(os.path.join(root, 'job', 'state.json'))
    ctx.state = state if isinstance(state, dict) else {}
    ctx.state_fault = os.path.isfile(os.path.join(root, 'job', 'state.json')) and not isinstance(state, dict)
    living = ctx.store.read_living()
    ctx.living_fault = living is None and os.path.isfile(os.path.join(root, 'data', 'living.js'))
    ctx.living = blank_living()
    if living:
        ctx.living.update(living)
    return ctx


def say(ctx, which):
    """`refresh.py issue` and `refresh.py alarm`: print what upkeep has to say, or nothing."""
    ctx.status = ctx.store.read_status() or {}
    before = json.dumps(ctx.state, sort_keys=True)
    try:
        upkeep = importlib.import_module('lib.upkeep')
        text = getattr(upkeep, 'issue_text' if which == 'issue' else 'alarm_text')(ctx) or ''
    except Exception:
        traceback.print_exc()
        return 1
    if text.strip():
        print(text.rstrip('\n'))
    if json.dumps(ctx.state, sort_keys=True) != before:
        save_state(ctx)         # upkeep notes here that this week's issue is written
    return 0


def main(argv):
    if '--crash' in argv:
        raise RuntimeError('--crash: this run was told to fail on its first line')
    parser = argparse.ArgumentParser(description='The daily job of Reading Desk.', usage='python3 job/refresh.py [options] [issue|alarm|stamp]')
    parser.add_argument('command', nargs='?', choices=['issue', 'alarm', 'stamp'])
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--now')
    parser.add_argument('--root')
    parser.add_argument('--fixtures')
    parser.add_argument('--record')
    parser.add_argument('--break', dest='breaks', default='')
    parser.add_argument('--backfill', type=int, default=0)
    parser.add_argument('--replay')
    parser.add_argument('--from', dest='first')
    parser.add_argument('--to', dest='last')
    parser.add_argument('--crash', action='store_true')
    options = parser.parse_args(argv)
    try:
        options.breaks = parse_breaks(options.breaks)
    except ValueError as error:
        parser.error(str(error))
    if options.replay and not (options.first and options.last and pubmed.is_day(options.first) and pubmed.is_day(options.last)):
        parser.error('--replay needs --from DAY and --to DAY, written as 2026-12-01')

    if options.command == 'stamp':
        shown = Store(os.path.abspath(options.root or os.path.dirname(HERE))).read_status() or {}
        if shown.get('run'):
            print(shown['run'])
            return 0
        return 1
    if options.command in ('issue', 'alarm'):
        return say(make_ctx(options, offline=True), options.command)

    lock = only_run(os.path.abspath(options.root or os.path.dirname(HERE)))
    if lock is None:
        print('Another run of the job is working on this folder. This one leaves without touching anything.')
        return 1
    ctx = make_ctx(options, offline=bool(options.replay))
    ctx.log('Reading Desk, the daily job. It is %s (UTC). Python %s.' % (stamp(ctx.now), sys.version.split()[0]))
    if ctx.settings_fault:
        # Without its settings the job can do nothing, but the page must still learn why.
        status = ctx.store.read_status() or {'version': VERSION}
        status.update({'run': stamp(ctx.now), 'ok': False, 'cause': sentence(ctx.settings_fault)})
        ctx.store.write_status(status)
        ctx.log('THE RUN FAILED: ' + status['cause'])
        return 1
    if not (options.force or options.replay or options.backfill) and page_is_fresh(ctx, options):
        return 3
    ctx.status = start_status(ctx, ctx.store.read_status())
    if ctx.state_fault:
        ctx.note('job/state.json could not be read. The job went on from what the data files themselves show.')
    if ctx.living_fault:
        ctx.note('data/living.js could not be read, so its lists begin again empty. Restore the file from an earlier commit.')
    if options.replay:
        return replay_run(ctx, options)
    return normal_run(ctx, options)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
