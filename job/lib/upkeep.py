"""Upkeep: the work that is not daily.

Three doors:

    run(ctx)          called in every run, after the day's papers are filed
    issue_text(ctx)   the Sunday issue: its title, an empty line, its body in Markdown; '' when none is due
    alarm_text(ctx)   the alarm issue in the same form; '' while the page is current

What run() does. Each piece runs inside its own try and has its own time limit, so that one piece
that fails never stops the others or the run:

    every run   reference lists for the cards that still lack one: the classics and questions a card
                builds on, and for a focus card the recent works it cites; the newest papers on each
                open question; the note for the Sunday issue
    weekly      retractions, replacements, expressions of concern and corrections, for every card of
                the last two years and every classic
    monthly     reference lists that were empty are asked for again; "What your field builds on now";
                core journals that PubMed has stopped listing
    quarterly   "You may have missed"
    yearly      the yearly check, which goes out with the first Sunday issue of January

Some days have no run, because GitHub starts runs late or not at all. So nothing here waits for a
date: every piece is done in the first run on or after its due day. A piece that fails is tried
again the next day; a piece that runs out of time goes on at the next run.

What upkeep remembers between runs is in ctx.state["upkeep"] (job/state.json), and it is small:

    since             the first day upkeep ran with the network
    due               {piece: the day it is next due}
    pieces            {piece: how its last try went}
    retractions       how the weekly check went: last_ok, incomplete_since, why
    notices           {PubMed ID: letters}: the notices already recorded, so each is announced once
    announced         the notices of the last 90 days, as they stand in data/status.js
    lists             reference lists: how many were asked for today, which were empty and when,
                      and the older cards still waiting for theirs
    journals          each core journal's share in PubMed, month by month, and which have dropped out
    yearly            what the yearly check found
    issue             the last Sunday issue: its week, when it was made, the cards in it, when it was given out

Nothing in it changes when the job runs a second time on the same day and finds no new work.

One key is added to the log by this file and used only here: "cites", on focus cards. It holds the
PubMed IDs of the works the card cites that PubMed listed in the last five years. The monthly,
quarterly and yearly counts are made from it, so no reference list has to be fetched twice.

A replay of saved records has no network. Then the pieces that need it are left for the first
real run, and the others (the questions, the week's note, "You may have missed") are done.

The settings may hold a section "upkeep" to change the numbers below; none of it is needed.
Nothing here knows what the reader kept, read or wrote, and nothing here may say so: issues are public.
"""
import datetime
import importlib
import json
import os
import re
import urllib.parse

MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
          'October', 'November', 'December')
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

WHOLE_SECONDS = 240      # the most all of upkeep may take in one run
RECENT_DAYS = 36         # every run looks at the cards of the last five weeks
OLD_DAYS = 365           # once a month it looks a year back
WATCH_DAYS = 730         # cards are checked for retraction for two years
NOTICE_DAYS = 90         # a notice stays in data/status.js this long
LISTS_A_DAY = 12         # reference lists asked for in one day, at most
QUEUE = 150              # older cards lined up for their reference list at one time
ASK_AGAIN_DAYS = 30      # an empty reference list is asked for again after a month ...
GIVE_UP_DAYS = 190       # ... for six months
WORKS_A_REQUEST = 80     # cited works in one PubMed search
PMIDS_A_REQUEST = 500    # PubMed IDs in one request of the retraction check
RECENT_YEARS = 5         # "recent works" are those PubMed listed in the last five years
JOURNALS_A_DAY = 3       # core journals compared in one day
ALARM_HOURS = 72         # the alarm is raised when the page is older than this
PUBMED_PAGE = 'https://pubmed.ncbi.nlm.nih.gov/%s/'      # where a link to a paper in PubMed points

# The search words of the weekly check. PubMed drops a word it no longer knows without an error,
# so each reply is tested (see _flagged). The second request also asks for retractions, only so
# that the one known retraction comes back in it too: that paper has no correction.
SERIOUS = ('hasretractionin', '"retracted publication"[pt]', 'hasexpressionofconcernin',
           'hasretractedandrepublishedin', 'hascorrectedrepublishedin')
ERRATA = ('haserratumin', 'hasretractionin')

# What PubMed calls the link from a paper to a notice about it (RefType in its XML), and what we call it.
NOTICE_KINDS = {'retractionin': 'retracted', 'retractedandrepublishedin': 'replaced',
                'expressionofconcernin': 'concern', 'correctedandrepublishedin': 'republished',
                'erratumin': 'corrected'}
# The most serious first. "unclear": PubMed's search found a serious notice but its record does not say which.
RANK = {'retracted': 6, 'replaced': 5, 'concern': 4, 'unclear': 3, 'republished': 2, 'corrected': 1}
LETTER = {'retracted': 'r', 'replaced': 'p', 'concern': 'e', 'unclear': 'u', 'republished': 'b', 'corrected': 'c'}
STATUS_KIND = {'retracted': 'retracted', 'replaced': 'replaced', 'concern': 'concern', 'unclear': 'concern',
               'republished': 'corrected', 'corrected': 'corrected'}

# Works that are cited a great deal but are not findings: reporting guidelines, rating scales, software.
NOT_A_FINDING = (r'\b(?:guidelines?|statement|checklist|consort|prisma|strobe|stard|rating scale|scale for|'
                 r'questionnaire|inventory|interview|manual|software|toolbox|toolkit|package|pipeline|'
                 r'diagnostic and statistical)\b')

_INLINE_TAG = re.compile(r'</?(?:i|b|u|sub|sup|em|strong)>', re.I)
_SAFE_DOI = re.compile(r'^10\.\d{4,9}/[a-z0-9._;()/:+-]+$')
_ISSN = re.compile(r'^\d{4}-\d{3}[\dXx]$')
_CONTROLLED = re.compile(r'^\s*(?:randomi[sz]ed|sham[- ]controlled)\b', re.I)
_MARKDOWN = re.compile(r'([\\`*_\[\]()<>#|~!])')


class _OutOfTime(Exception):
    """A piece used up its time. It is not a fault: the piece goes on at the next run."""


class _Broken(Exception):
    """The retraction check cannot be trusted. The message says why, in plain words."""


# ---------------------------------------------------------------------- days and small helpers

def _date(day):
    return datetime.date(int(day[0:4]), int(day[5:7]), int(day[8:10]))


def _add(day, n):
    """'2026-12-30', -1 -> '2026-12-29'."""
    return (_date(day) + datetime.timedelta(days=n)).isoformat()


def _between(earlier, later):
    return (_date(later) - _date(earlier)).days


def _whole_day(text):
    """A date that may lack its day or month ('2026-11', '2026') as a full day in the middle of the span."""
    text = str(text or '')
    if re.match(r'^\d{4}-\d{2}-\d{2}$', text):
        return text
    if re.match(r'^\d{4}-\d{2}$', text):
        return text + '-15'
    if re.match(r'^\d{4}$', text):
        return text + '-07-01'
    return ''


def _long(day):
    """'2026-12-28' -> '28 December 2026'."""
    date = _date(day)
    return '%d %s %d' % (date.day, MONTHS[date.month - 1], date.year)


def _weekday(day):
    """'2026-12-28' -> 'Monday 28 December'."""
    date = _date(day)
    return '%s %d %s' % (WEEKDAYS[date.weekday()], date.day, MONTHS[date.month - 1])


def _stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def _moment(stamp):
    """The time a stamp such as 2026-12-30T07:41:12Z stands for, or None if it is not one."""
    try:
        return datetime.datetime.strptime(str(stamp)[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _median(numbers):
    ordered = sorted(numbers)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2.0


def _plain(text):
    """Text on one line without the few inline tags a title may carry. Everything else stays as it is."""
    return re.sub(r'\s+', ' ', _INLINE_TAG.sub('', str(text or ''))).strip()


def _reason(error):
    """An error as one plain line."""
    text = getattr(error, 'reason', None) or str(error) or error.__class__.__name__
    return re.sub(r'\s+', ' ', str(text)).strip()[:200]


def _module(name):
    """Another part of the job (job/lib/<name>.py), however this file itself was loaded."""
    if __package__:
        return importlib.import_module('.' + name, __package__)
    return importlib.import_module(name)


def _setting(ctx, name, default):
    return (ctx.settings.get('upkeep') or {}).get(name, default)


def _memory(ctx):
    state = ctx.state.setdefault('upkeep', {})
    state.setdefault('due', {})
    state.setdefault('pieces', {})
    return state


def _lines(ctx, days):
    """The paper lines of the last `days` days, today included, oldest day first."""
    return list(ctx.store.recent(_add(ctx.today, 1), days) or [])


def _room(ctx, wanted):
    """True while this run may make `wanted` more requests and stay under the limit in the settings."""
    most = (ctx.settings.get('limits') or {}).get('requests_a_run') or 100
    return getattr(ctx.net, 'count', 0) + wanted <= most


def _time(limit):
    """Stop a piece in good order when its time is nearly used up."""
    if limit.left() < 3:
        raise _OutOfTime()


class _NoStep(object):
    def __enter__(self):
        return None

    def __exit__(self, kind, error, trace):
        return False


def _step(ctx, limit):
    """Give the net this piece's time limit, if this net takes one. The name of the step stays
    what the job called it, so that a test which breaks that step still breaks it."""
    step = getattr(ctx.net, 'step', None)
    return step(getattr(ctx.net, 'doing', '') or 'retractions', limit) if step else _NoStep()


def _last_status(ctx):
    """The status file as the last run left it."""
    try:
        return ctx.store.read_status() or {}
    except Exception:
        return {}


def _doi(line):
    key = str(line.get('id') or '')
    return key if key.startswith('10.') else ''


def _in_focus(line):
    return 'focus' in (line.get('g') or {})


def _label(line):
    """'Lopes 2026': the first author's surname and the year the paper went online."""
    name = _plain(line.get('fa'))
    year = str(line.get('d') or '')[:4]
    return (name + ' ' + year).strip() or 'PubMed ID %s' % (line.get('pmid') or '')


def _records(ctx, pmids):
    """PubMed's records for these papers, by PubMed ID. A paper PubMed no longer sends is simply absent."""
    if not pmids:
        return {}
    pubmed = _module('pubmed')
    if hasattr(pubmed, 'fetch_some'):            # does not fail for one withdrawn record among many
        records = pubmed.fetch_some(ctx, list(pmids))[0]
    else:
        records = pubmed.fetch(ctx, list(pmids))[0]
    return dict((str(record.get('pmid')), record) for record in records)


def _first_author(record):
    for author in record.get('authors') or []:
        return author.get('last') or author.get('collective') or ''
    return ''


def _year(record):
    for key in ('pubdate', 'epubdate', 'entrez'):
        if re.match(r'^\d{4}', str(record.get(key) or '')):
            return int(record[key][:4])
    return 0


# ---------------------------------------------------------------------- what is due

def _first_due(rhythm, today):
    """Everything is due at the first run, except the yearly check: that waits for 1 January."""
    if rhythm == 'yearly' and today[5:] != '01-01':
        return '%04d-01-01' % (int(today[:4]) + 1)
    return today


def _next_due(rhythm, today):
    year, month = int(today[:4]), int(today[5:7])
    if rhythm == 'weekly':
        return _add(today, 7)
    if rhythm == 'monthly':
        return '%04d-%02d-01' % ((year + 1, 1) if month == 12 else (year, month + 1))
    if rhythm == 'quarterly':
        start = 3 * ((month - 1) // 3) + 4        # the first month of the next quarter
        return '%04d-%02d-01' % ((year + 1, 1) if start > 12 else (year, start))
    return '%04d-01-01' % (year + 1)


def run(ctx):
    """Do what is due. Never raises: a piece that fails is logged and tried again tomorrow."""
    state = _memory(ctx)
    offline = bool(getattr(ctx.net, 'offline', False))      # a replay of saved records has no network
    if not offline:
        state.setdefault('since', ctx.today)
    whole = ctx.deadline(_setting(ctx, 'seconds', WHOLE_SECONDS))
    for name, rhythm, seconds, needs_net, piece in PIECES:
        if rhythm != 'run':
            due = state['due'].setdefault(name, _first_due(rhythm, ctx.today))
            if due > _next_due(rhythm, ctx.today):
                # Noted by a run whose clock was ahead. Waiting for it could switch a check off for years.
                due = state['due'][name] = _first_due(rhythm, ctx.today)
            if ctx.today < due:
                continue
        if offline and needs_net:
            if rhythm == 'yearly':
                state['due'][name] = _next_due(rhythm, ctx.today)    # a past year needs no yearly check
            continue                                                 # the rest stays due for the first real run
        if whole.left() < 5:
            ctx.log('Upkeep: no time left for "%s" in this run. It waits for the next one.' % name)
            continue
        limit = ctx.deadline(min(seconds, whole.left()))
        try:
            with _step(ctx, limit):
                finished = piece(ctx, state, limit)
            state['pieces'][name] = {'day': ctx.today, 'ok': True}
        except _OutOfTime:
            finished = False
            state['pieces'][name] = {'day': ctx.today, 'ok': True, 'why': 'ran out of time; it goes on at the next run'}
        except Exception as error:         # one piece that fails must not stop the others or the run
            finished = None
            state['pieces'][name] = {'day': ctx.today, 'ok': False, 'why': _reason(error)}
            ctx.log('Upkeep: "%s" did not work this time: %s' % (name, _reason(error)))
        if rhythm != 'run':
            if finished:
                state['due'][name] = _next_due(rhythm, ctx.today)
            elif finished is None:
                state['due'][name] = _add(ctx.today, 1)      # tried again tomorrow, not at every run
    try:
        _write_status(ctx, state)
    except Exception as error:
        ctx.log('Upkeep: the notices could not be written into the status: %s' % _reason(error))


# ---------------------------------------------------------------------- reference lists

def _lists_memory(ctx, state):
    memo = state.setdefault('lists', {})
    if memo.get('day') != ctx.today:
        memo['day'] = ctx.today
        memo['asked'] = 0
    wait = memo.setdefault('wait', {})
    for key in list(wait):                       # a card older than a year is not looked at again
        if _between(wait[key][0], ctx.today) > OLD_DAYS + 30:
            del wait[key]
    memo.setdefault('queue', [])
    return memo


def _seen_this_run(ctx, line):
    """The reference list the job has already read for this card in this run, if it has: (DOIs, PubMed IDs)."""
    seen = (getattr(ctx, 'cited', None) or {}).get(line['id'])
    if isinstance(seen, dict) and (seen.get('dois') or seen.get('pmids')):
        return [str(doi) for doi in seen.get('dois') or []], [str(pmid) for pmid in seen.get('pmids') or []]
    return None


def _asked_elsewhere(ctx):
    """Cards whose empty list the daily step is already asking Crossref for again. They are left to it."""
    try:
        return set(ctx.state['crossref']['references']['waiting'])
    except (KeyError, TypeError):
        return set()


def _wants_cites(line):
    """Recent works are counted for focus cards that PubMed holds (the card's own record proves the reply)."""
    return _in_focus(line) and str(line.get('pmid') or '').isdigit() and 'cites' not in line


def _needs_list(ctx, line, wait, elsewhere):
    """Should this card's reference list be looked at now?"""
    if not line.get('card') or line.get('merged_into'):
        return False
    if 'cl' in line and not _wants_cites(line):
        return False                             # its list has been read, and nothing more is wanted from it
    if _seen_this_run(ctx, line) is None:
        if not _doi(line) or line['id'] in elsewhere:
            return False                         # nobody to ask, or somebody is asking already
    asked = wait.get(line['id'])
    if asked:
        if _between(asked[0], ctx.today) > GIVE_UP_DAYS:      # asked for six months: no list will come
            return False
        if _between(asked[1], ctx.today) < ASK_AGAIN_DAYS:
            return False
    return True


def _newest_first_cards(lines):
    return sorted(lines, key=lambda line: (line.get('day') or '', line['id']), reverse=True)


def _ask(ctx, memo, limit, line, odd):
    """Read one card's reference list and file what it gives. False means: enough for today.

    The list is the one the job read in this run, if there is one; otherwise Crossref is asked.
    A paper that still fails two days after it first failed is left for a month, so that it cannot
    hold up the others.
    """
    key = line['id']
    seen = _seen_this_run(ctx, line)
    if not _room(ctx, 6) or (seen is None and memo['asked'] >= _setting(ctx, 'lists_a_day', LISTS_A_DAY)):
        return False
    _time(limit)
    first = (memo['wait'].get(key) or [line.get('day') or ctx.today])[0]
    values, waiting = {}, False
    try:
        if seen is not None:
            dois, pmids = seen
        else:
            dois, pmids = _module('crossref').references(ctx, _doi(line)), []
            memo['asked'] += 1
            if dois is None:
                memo['wait'][key] = [first, ctx.today]     # not deposited yet. It does not mean "cites nothing".
                return True
        dois = sorted(set(str(doi).strip().lower() for doi in dois if doi))
        if 'cl' not in line:
            try:
                found = _module('attach').attach(line, dois, pmids, ctx.reading)
                values.update(dict((name, found[name]) for name in ('on', 'qs') if found.get(name)))
                values['cl'] = list(found.get('cl') or [])     # written even when empty: it says the list was read
            except Exception as error:
                ctx.log('Upkeep: could not tie %s to the classics: %s' % (key, _reason(error)))
                waiting = True
        if _wants_cites(line):
            recent = _recent_works(ctx, limit, line, dois, pmids)
            if recent is None:
                waiting = True
                odd.append(key)
            else:
                values['cites'] = recent
                del odd[:]
    except _OutOfTime:
        raise
    except Exception:
        stuck = memo.get('stuck') or ['', '']
        if stuck[0] != key:
            memo['stuck'] = [key, ctx.today]
        elif _between(stuck[1], ctx.today) >= 2:
            memo['wait'][key] = [first, ctx.today]
            memo['stuck'] = ['', '']
        raise
    if values:
        ctx.store.change(ctx.today, {'id': key, 'set': values})
    if waiting:
        memo['wait'][key] = [first, ctx.today]
    else:
        memo['wait'].pop(key, None)
    if len(odd) >= 2:
        raise ValueError('PubMed twice left out the very paper it was asked about, so its answers are not used')
    return True


def _recent_works(ctx, limit, line, dois, pmids):
    """PubMed IDs of the cited works that PubMed listed in the last five years.

    One search for up to 80 works. The card itself is in every search: if it does not come back,
    the reply cannot be trusted and None is returned. An empty reply never means "none".
    """
    own = str(line['pmid'])
    terms = ['"%s"[aid]' % doi for doi in dois if _SAFE_DOI.match(doi)]
    terms += ['%s[uid]' % pmid for pmid in pmids if pmid.isdigit() and pmid != own]
    terms = terms[:4 * WORKS_A_REQUEST]
    since = _add(ctx.today, -365 * RECENT_YEARS)
    found = set()
    for start in range(0, len(terms), WORKS_A_REQUEST):
        _time(limit)
        term = ' OR '.join(['%s[uid]' % own] + terms[start:start + WORKS_A_REQUEST])
        ids = [str(pmid) for pmid in _module('pubmed').search(ctx, term, since, ctx.today)['ids']]
        if own not in ids:
            return None
        found.update(ids)
    found.discard(own)
    return sorted(found, key=int)


def _references(ctx, state, limit):
    """Every run: the reference lists of the cards of the last five weeks that still need a look."""
    memo = _lists_memory(ctx, state)
    elsewhere, odd = _asked_elsewhere(ctx), []
    todo = [line for line in _lines(ctx, RECENT_DAYS) if _needs_list(ctx, line, memo['wait'], elsewhere)]
    for line in _newest_first_cards(todo):
        if not _ask(ctx, memo, limit, line, odd):
            break
    return True


def _old_references(ctx, state, limit):
    """Once a month: ask again for the lists that were empty, and catch up on cards up to a year old.

    The cards wait in a short queue, newest first, and a few are done each day. The piece stays due
    until a look at the whole year finds no card left to ask about.
    """
    memo = _lists_memory(ctx, state)
    elsewhere, odd = _asked_elsewhere(ctx), []
    if not memo['queue']:
        todo = [line for line in _lines(ctx, OLD_DAYS) if _needs_list(ctx, line, memo['wait'], elsewhere)]
        memo['queue'] = [line['id'] for line in _newest_first_cards(todo)[:QUEUE]]
        if not memo['queue']:
            return True
    while memo['queue']:
        line = ctx.store.find(memo['queue'][0])
        if line is not None and _needs_list(ctx, line, memo['wait'], elsewhere):
            if not _ask(ctx, memo, limit, line, odd):
                return False
        memo['queue'].pop(0)
    return False


# ---------------------------------------------------------------------- the open questions

def _questions(ctx, state, limit):
    """Keep the question pages alive: the newest eight papers on each, and new controlled trials
    that are not in its evidence table yet. A card's questions ("qs") come from its reference list."""
    living = ctx.living.setdefault('questions', {})
    lines = _lines(ctx, RECENT_DAYS)
    gone = set(line['id'] for line in lines if line.get('merged_into'))
    hits = [line for line in lines if line.get('card') and line.get('qs') and line['id'] not in gone]
    for question in ctx.reading.get('questions') or []:
        name = question.get('id')
        if not name:
            continue
        entry = living.setdefault(name, {})
        for key in ('newest', 'not_in_table'):       # "to_report" belongs to the trials adapter
            entry.setdefault(key, [])
        on_it = [line for line in hits if name in line['qs']]
        entry['newest'] = _newest_first(ctx, entry['newest'], on_it, gone, 8)
        if question.get('has_table'):
            in_table = set(str(pmid) for pmid in question.get('pmids') or [])
            trials = [line for line in on_it if _is_controlled(line) and str(line.get('pmid') or '') not in in_table]
            entry['not_in_table'] = _newest_first(ctx, entry['not_in_table'], trials, gone, 30)
    return True


def _is_controlled(line):
    """The card's facts name its design as randomised or sham-controlled. A fact that only mentions
    such trials ("Meta-analysis, 11 randomised trials", "nonrandomised") does not count."""
    return any(_CONTROLLED.search(str(fact)) for fact in line.get('facts') or [])


def _newest_first(ctx, listed, lines, gone, most):
    """`listed` (paper ids) with the new `lines` worked in, newest first, cut to `most`."""
    kept = [key for key in listed if key not in gone]
    known = dict((line['id'], line) for line in lines)
    if kept == listed and all(key in kept for key in known):
        return listed                                  # nothing new: leave the list exactly as it is
    for key in kept:
        if key not in known:
            known[key] = ctx.store.find(key) or {'id': key}
    ordered = sorted(known.values(), reverse=True,
                     key=lambda line: (str(line.get('d') or ''), str(line.get('day') or ''), line['id']))
    return [line['id'] for line in ordered][:most]


# ---------------------------------------------------------------------- retractions and corrections

def _watched(ctx):
    """Every paper the weekly check covers: {PubMed ID: {"label", "journal", "line"}}."""
    watched = {}
    for work in ctx.reading.get('classics') or []:
        pmid = str(work.get('pmid') or '')
        if pmid.isdigit():
            watched[pmid] = {'label': work.get('label') or 'PubMed ID %s' % pmid, 'journal': '', 'line': None}
    for line in _lines(ctx, WATCH_DAYS):
        pmid = str(line.get('pmid') or '')
        if line.get('card') and pmid.isdigit():
            entry = watched.setdefault(pmid, {'label': _label(line), 'journal': _plain(line.get('j'))})
            entry['line'] = line
        # A published version that joined the card of its preprint has no card of its own. If it is
        # retracted, the card that stands for it must say so (most preprints have no PubMed ID themselves).
        for other in (line.get('also') or []) if line.get('card') else []:
            if isinstance(other, dict) and other.get('kind') == 'published' and str(other.get('pmid') or '').isdigit():
                watched.setdefault(str(other['pmid']), {'label': _label(line), 'journal': '', 'line': line})
    # The page also names these papers, so they are watched for as long as it does.
    for work in (ctx.living.get('builds_on_now') or {}).get('works') or []:
        pmid = str(work.get('pmid') or '')
        if pmid.isdigit():
            label = ('%s %s' % (_plain(work.get('fa')), work.get('year') or '')).strip() or 'PubMed ID %s' % pmid
            watched.setdefault(pmid, {'label': label, 'journal': _plain(work.get('j')), 'line': None})
    for key in (ctx.living.get('may_have_missed') or {}).get('papers') or []:
        line = ctx.store.find(key) if isinstance(key, str) else None
        pmid = str((line or {}).get('pmid') or '')
        if pmid.isdigit():
            watched.setdefault(pmid, {'label': _label(line), 'journal': _plain(line.get('j')), 'line': line})
    return watched


def _flagged(ctx, limit, pmids, canary, words):
    """One request: which of these papers carry one of these notices. Raises _Broken if the reply
    cannot be trusted. The known retraction is in every request and must come back in every reply."""
    _time(limit)
    term = '(%s) AND (%s)' % (' OR '.join('%s[uid]' % pmid for pmid in list(pmids) + [canary]), ' OR '.join(words))
    reply = _module('pubmed').search(ctx, term)
    dropped = []
    for name in ('phrasesnotfound', 'quotedphrasesnotfound', 'fieldsnotfound'):
        dropped.extend(str(item) for item in (reply.get('warnings') or {}).get(name) or [])
    if dropped:
        raise _Broken('PubMed no longer knows a word of the retraction search (%s), so the check proves nothing'
                      % ', '.join(dropped)[:100])
    if canary not in reply['ids']:
        raise _Broken('PubMed\'s reply left out a paper that is known to be retracted (PubMed ID %s), '
                      'so the check proves nothing' % canary)
    return set(reply['ids']) - set([canary])


def _kinds(record):
    """The notices PubMed's record links to a paper: [(kind, where the notice is)], the most serious first."""
    found = {}
    if record:
        if any(str(kind).lower() == 'retracted publication' for kind in record.get('pubtypes') or []):
            found['retracted'] = ''
        for notice in record.get('notices') or []:
            kind = NOTICE_KINDS.get(str(notice.get('type') or '').lower())
            if kind and not found.get(kind):
                found[kind] = _where(notice.get('source'))
    return sorted(found.items(), key=lambda pair: -RANK[pair[0]])


def _where(source):
    """'JAMA Psychiatry. 2015 Dec;72(12):1258. doi: 10.1001/...' -> 'JAMA Psychiatry. 2015 Dec;72(12):1258'."""
    text = re.split(r'\s+doi:\s', _plain(source), maxsplit=1)[0]
    return text.strip(' .')[:90]


def _flag_rank(flag):
    """How serious the flag a card already carries is, on the scale of RANK."""
    text = str(flag or '').lower()
    for word, kind in (('replaced', 'replaced'), ('retract', 'retracted'), ('concern', 'concern'),
                       ('republished', 'republished'), ('corrected', 'corrected')):
        if word in text:
            return RANK[kind]
    return 0


def _flag_text(kind, where):
    see = ': see %s' % where if where else ''
    return {'retracted': 'Retracted', 'replaced': 'Retracted and replaced', 'concern': 'Expression of concern',
            'unclear': 'Retraction or concern: see PubMed', 'republished': 'Corrected and republished' + see,
            'corrected': 'Corrected' + see}[kind]


def _notice(ctx, kind, pmid, entry, where):
    """One entry for "notices" in data/status.js."""
    name = entry['label'] + (' (%s)' % entry['journal'] if entry.get('journal') else '')
    notice = ' (notice: %s)' % where if where else ''
    text = {
        'retracted': '%s has been retracted%s.' % (name, notice),
        'replaced': '%s was retracted and replaced by a corrected version%s. PubMed may still show the '
                    'abstract of the old one.' % (name, notice),
        'concern': 'An expression of concern has been published about %s%s.' % (name, notice),
        'unclear': 'PubMed now links a retraction, a replacement or an expression of concern to %s. '
                   'Open it on PubMed to see which.' % name,
        'republished': '%s was corrected and published again%s.' % (name, notice),
        'corrected': 'A correction to %s has been published%s.' % (name, notice),
    }[kind]
    return {'kind': STATUS_KIND[kind], 'pmid': pmid, 'nct': '', 'label': entry['label'], 'text': text, 'since': ctx.today}


def _retractions(ctx, state, limit):
    """The weekly check. If it cannot be trusted it says so in the status and announces nothing."""
    memo = state.setdefault('retractions', {})
    try:
        new = _check_notices(ctx, state, memo, limit)
    except Exception as error:
        memo['ok'] = False
        memo['why'] = ('The check ran out of time. It is made again at the next run.' if isinstance(error, _OutOfTime)
                       else _reason(error))
        if not memo.get('incomplete_since'):
            memo['incomplete_since'] = ctx.today
        raise
    memo.update({'ok': True, 'why': '', 'incomplete_since': None, 'first_done': True,
                 'day': ctx.today, 'last_ok': _stamp(ctx.now)})
    if new:
        ctx.log('Upkeep: %d new notice(s) of retraction or correction.' % new)
    return True


def _check_notices(ctx, state, memo, limit):
    canary = str(ctx.settings.get('known_retraction') or '').strip()
    if not canary.isdigit():
        raise _Broken('the settings name no known retraction ("known_retraction") to test the check with')
    watched = _watched(ctx)
    pmids = sorted((pmid for pmid in watched if pmid != canary), key=int)
    serious, corrected = set(), set()
    for start in range(0, max(len(pmids), 1), PMIDS_A_REQUEST):
        chunk = pmids[start:start + PMIDS_A_REQUEST]
        serious |= _flagged(ctx, limit, chunk, canary, SERIOUS)
        corrected |= _flagged(ctx, limit, chunk, canary, ERRATA)
    if canary in watched:
        serious.add(canary)            # the replies have just shown that it is still marked as retracted
    serious &= set(watched)
    corrected = (corrected & set(watched)) - serious

    # Which notice is it? PubMed's own record says. A paper with a serious notice is read every week,
    # because an expression of concern can turn into a retraction; a corrected one is read once.
    recorded = state.setdefault('notices', {})
    def unmarked(pmid):            # a run was killed after it noted the correction and before it marked the card
        line = watched[pmid].get('line')
        return bool(line) and not _flag_rank(line.get('flag'))
    look = sorted(serious | set(pmid for pmid in corrected if LETTER['corrected'] not in recorded.get(pmid, '') or unmarked(pmid)),
                  key=int)
    _time(limit)
    records = _records(ctx, look)
    first = not memo.get('first_done')      # the first check records old notices without announcing them
    fresh, flags = [], []
    for pmid in look:
        kinds = _kinds(records.get(pmid))
        named = set(kind for kind, where in kinds)
        if pmid in serious and not named & set(['retracted', 'replaced', 'concern', 'republished']):
            kinds.append(('unclear', ''))
        if pmid in corrected and 'corrected' not in named:
            kinds.append(('corrected', ''))
        kinds.sort(key=lambda pair: -RANK[pair[0]])
        line = watched[pmid].get('line')
        said = _flag_rank(line.get('flag')) if line else 0     # what the card already says is not news
        for kind, where in kinds:
            if LETTER[kind] in recorded.get(pmid, ''):
                continue
            recorded[pmid] = recorded.get(pmid, '') + LETTER[kind]
            if not first and RANK[kind] > said:
                fresh.append(_notice(ctx, kind, pmid, watched[pmid], where))
        flags.append((line, kinds))
    for pmid in list(recorded):
        if pmid not in watched:
            del recorded[pmid]                # no longer watched: nothing to remember
    state.setdefault('announced', []).extend(fresh)
    # The notices are saved before the cards are marked. In the other order, a run killed in between would
    # leave marked cards that no later run takes for news, and the reader would never be told.
    if hasattr(ctx, 'remember'):
        ctx.remember()
    for line, kinds in flags:
        _raise_flag(ctx, line, kinds)
    # A withdrawn work is not one that the field builds on, however often it is cited.
    listed = ctx.living.get('builds_on_now') or {}
    if listed.get('works'):
        gone = [pmid for pmid in look if any(kind in ('retracted', 'replaced') for kind, where in _kinds(records.get(pmid)))]
        kept = [work for work in listed['works'] if str(work.get('pmid')) not in gone]
        if len(kept) < len(listed['works']):
            ctx.living['builds_on_now'] = dict(listed, works=kept)
    memo['papers'] = len(pmids)
    return len(fresh)


def _raise_flag(ctx, line, kinds):
    """Put the most serious notice on the card, unless the card already says as much or more."""
    if not line or not kinds:
        return
    kind, where = kinds[0]
    if RANK[kind] <= _flag_rank(line.get('flag')):
        return
    values = {'flag': _flag_text(kind, where)}
    if kind in ('retracted', 'replaced') and line.get('q'):
        values['q'] = None                    # never quote a result from a paper that was withdrawn
    ctx.store.change(ctx.today, {'id': line['id'], 'set': values})


def _write_status(ctx, state):
    """Every run: the line for the retraction check, and the notices of the last 90 days."""
    memo = state.get('retractions') or {}
    entry = ctx.status.setdefault('sources', {}).setdefault('retractions', {})
    entry.setdefault('label', 'Retraction check')
    entry.update({'kind': 'extra', 'essential': False, 'ok': bool(memo.get('ok')),
                  'newest': memo.get('day') or '', 'last_ok': memo.get('last_ok') or '',
                  'incomplete_since': memo.get('incomplete_since') or None,
                  'why': memo.get('why') or ('' if memo.get('ok') else 'Has not run yet.')})
    oldest = _add(ctx.today, -NOTICE_DAYS)
    state['announced'] = [notice for notice in state.get('announced') or [] if str(notice.get('since') or '') >= oldest]
    current = ctx.status.get('notices')
    if current is None:                        # nobody carried the earlier notices over: take them from the last status
        current = _last_status(ctx).get('notices') or []
    merged, seen = [], set()
    for notice in list(current) + state['announced']:
        if not isinstance(notice, dict) or str(notice.get('since') or '') < oldest:
            continue
        key = (notice.get('kind'), notice.get('pmid') or '', notice.get('nct') or '', notice.get('text'))
        if key not in seen:
            seen.add(key)
            merged.append(notice)
    merged.sort(key=lambda notice: str(notice.get('since') or ''), reverse=True)     # newest first
    ctx.status['notices'] = merged


# ---------------------------------------------------------------------- core journals

def _journals(ctx, state, limit):
    """Once a month, a few journals a day: has PubMed stopped listing a core journal?

    For each journal, what Crossref registered 30 to 90 days ago is set beside what PubMed listed
    in the same days. A journal whose share fell under half its own usual level is named in
    living["journals_dropped"]. A journal that PubMed has stopped holding shows no error anywhere else.
    """
    watch = ctx.settings.get('journal_watch') or {}
    core = [journal for journal in watch.get('core') or [] if journal.get('name')]
    memo = state.setdefault('journals', {})
    if memo.get('month') != ctx.today[:7]:
        memo['month'] = ctx.today[:7]
        memo['done'] = []
    if memo.get('day') != ctx.today:
        memo['day'] = ctx.today
        memo['today'] = 0
    shares = memo.setdefault('shares', {})
    dropped = memo.setdefault('dropped', {})
    start, end = _add(ctx.today, -90), _add(ctx.today, -30)
    for journal in [j for j in core if j['name'] not in memo['done']]:
        if memo['today'] >= JOURNALS_A_DAY or not _room(ctx, 4):
            return False
        name = journal['name']
        registered = _registered(ctx, limit, watch, journal, start, end)
        held = _held(ctx, limit, journal, start, end)
        memo['done'].append(name)
        memo['today'] += 1
        if registered is None or held is None or registered < 10:
            continue                              # too little to judge this month
        share = round(held / float(registered), 2)
        earlier = shares.get(name) or []
        usual = _median(earlier) if len(earlier) >= 3 else None
        if (held == 0 and registered >= 20) or (usual and share < usual / 2.0):
            dropped.setdefault(name, ctx.today)
        else:
            dropped.pop(name, None)
            shares[name] = (earlier + [share])[-12:]      # a low month is left out, so "usual" stays usual
    names = set(journal['name'] for journal in core)
    for name in list(dropped):
        if name not in names:
            del dropped[name]
    ctx.living['journals_dropped'] = [{'journal': name, 'since': dropped[name]}
                                      for name in sorted(dropped, key=lambda n: (dropped[n], n))]
    return all(journal['name'] in memo['done'] for journal in core)


def _registered(ctx, limit, watch, journal, start, end):
    """How many papers Crossref registered for a journal between two days, without front matter and
    without conference supplements (very many items registered on one day)."""
    issns = [issn for issn in journal.get('issns') or [] if _ISSN.match(str(issn))]
    if not issns:
        return None
    params = {'filter': ','.join(['issn:%s' % issn for issn in issns]
                                 + ['from-created-date:%s' % start, 'until-created-date:%s' % end, 'type:journal-article']),
              'select': 'DOI,title,created', 'rows': '1000', 'cursor': '*'}
    front = re.compile(watch['front_matter'], re.I) if watch.get('front_matter') else None
    address = watch.get('address') or getattr(_module('crossref'), 'WORKS', '')     # the settings hold the address
    if not address:
        raise ValueError('the settings give no address for Crossref ("journal_watch", "address")')
    a_day, seen = {}, set()
    for page in range(6):
        _time(limit)
        body = ctx.net.get('crossref', address, params, deadline=min(90, limit.left()))
        try:
            reply = json.loads(body.decode('utf-8', 'replace'))
        except ValueError:
            raise ValueError('Crossref sent a list of papers that cannot be read')
        message = reply.get('message') if isinstance(reply, dict) and reply.get('status') == 'ok' else None
        items = message.get('items') if isinstance(message, dict) else None
        if not isinstance(items, list):
            raise ValueError('Crossref answered without a list of papers')
        for item in items:
            doi = str(item.get('DOI') or '').lower()
            if not doi or doi in seen:
                continue
            seen.add(doi)
            title = item.get('title')
            title = _plain(' '.join(str(part) for part in title) if isinstance(title, list) else title)
            if front is not None and front.search(title):
                continue
            parts = ((item.get('created') or {}).get('date-parts') or [[]])[0]
            day = '-'.join('%02d' % int(part) for part in parts[:3]) if len(parts) >= 3 else ''
            a_day[day] = a_day.get(day, 0) + 1
        cursor = message.get('next-cursor')
        if len(items) < 1000 or not cursor:
            break
        params['cursor'] = cursor
    if not a_day:
        return 0
    usual = max(1, _median(list(a_day.values())))
    threshold = watch.get('meeting_threshold') or 40
    return sum(count for count in a_day.values() if not (count >= threshold and count > 5 * usual))


def _held(ctx, limit, journal, start, end):
    """How many records PubMed created for a journal between two days.

    An empty reply is never taken as "none" on its own word: PubMed must have listed the journal in
    the 60 days before. If it did not, the answer is None: nothing can be said this month.
    """
    issns = [issn for issn in journal.get('issns') or [] if _ISSN.match(str(issn))]
    term = ' OR '.join('"%s"[is]' % issn for issn in issns)
    _time(limit)
    count = _module('pubmed').search(ctx, term, start, end)['count']
    if count == 0:
        _time(limit)
        if _module('pubmed').search(ctx, term, _add(start, -60), _add(start, -1))['count'] == 0:
            return None
    return count


# ---------------------------------------------------------------------- what the focus cites

def _cited_counts(ctx, days):
    """{PubMed ID: how many focus cards of the last `days` days cite it}, from the cards' "cites"."""
    counts = {}
    for line in _lines(ctx, days):
        if line.get('card') and _in_focus(line) and not line.get('merged_into'):
            for pmid in set(str(p) for p in line.get('cites') or []):
                counts[pmid] = counts.get(pmid, 0) + 1
    return counts


def _most_cited(counts, least):
    return [pmid for pmid in sorted(counts, key=lambda p: (-counts[p], -int(p) if p.isdigit() else 0))
            if counts[pmid] >= least]


def _builds_on(ctx, state, limit):
    """Once a month: "What your field builds on now", the 30 works of the last five years that the
    focus cards of the last year cite most."""
    counts = _cited_counts(ctx, OLD_DAYS)
    ranked = _most_cited(counts, 2)[:90]
    _time(limit)
    records = _records(ctx, ranked)
    skip = re.compile(_setting(ctx, 'not_a_finding', NOT_A_FINDING), re.I)
    oldest_year = int(ctx.today[:4]) - RECENT_YEARS
    works = []
    for pmid in ranked:
        record = records.get(pmid)
        if not record or _year(record) < oldest_year or skip.search(_plain(record.get('title'))):
            continue
        if any(kind in ('retracted', 'replaced') for kind, where in _kinds(record)):
            continue                    # still cited, but withdrawn: never offered as something to build on
        works.append({'pmid': pmid, 'doi': str(record.get('doi') or '').lower(), 't': record.get('title') or '',
                      'fa': _first_author(record), 'year': _year(record), 'j': record.get('journal') or '',
                      'cited_by': counts[pmid]})
        if len(works) == 30:
            break
    if works or not (ctx.living.get('builds_on_now') or {}).get('works'):     # never swap a good list for an empty one
        ctx.living['builds_on_now'] = {'made': ctx.today, 'works': works}
    return True


def _missed(ctx, state, limit):
    """Once a quarter: "You may have missed", up to five papers 3 to 15 months old that never had a
    card and are now cited by three or more focus cards."""
    counts = _cited_counts(ctx, 460)
    by_pmid = {}
    for line in _lines(ctx, 460):
        if str(line.get('pmid') or '').isdigit():
            by_pmid[str(line['pmid'])] = line
    found = []
    for pmid in _most_cited(counts, 3):
        line = by_pmid.get(pmid)
        if line is None or line.get('card') or line.get('merged_into') or line.get('x') == 'correction':
            continue
        day = _whole_day(line.get('d')) or line.get('day') or ''
        if day and 90 <= _between(day, ctx.today) <= 460:
            found.append(line['id'])
    ctx.living['may_have_missed'] = {'made': ctx.today, 'papers': found[:5]}
    if found:
        state['due']['retractions'] = ctx.today        # nobody has watched these papers so far: check them at the next run
    return True


# ---------------------------------------------------------------------- the yearly check

def _yearly(ctx, state, limit):
    """Once a year, from 1 January: the looking for the yearly check. It goes out with the next Sunday issue."""
    report = {'year': int(ctx.today[:4]), 'made': ctx.today, 'lost': [], 'unchecked': [], 'quiet': [], 'sent': ''}

    # 1. Known papers that no longer come back: one request for each search.
    for search in ctx.settings.get('searches') or []:
        known = [str(pmid) for pmid in search.get('known_papers') or [] if str(pmid).isdigit()]
        label = search.get('label') or search.get('id') or 'A search'
        if not known or not search.get('query'):
            continue
        _time(limit)
        try:
            term = '(%s) AND (%s)' % (search['query'], ' OR '.join('%s[uid]' % pmid for pmid in known))
            back = set(_module('pubmed').search(ctx, term)['ids'])
        except Exception:
            report['unchecked'].append(label)
            continue
        gone = [pmid for pmid in known if pmid not in back]
        if gone:
            report['lost'].append({'search': label, 'gone': gone, 'of': len(known)})

    # 2. Works the focus cites that no search ever found. Only works PubMed listed after this log
    #    began can count: the searches never had a chance at older ones.
    counts = _cited_counts(ctx, OLD_DAYS)
    classics = set(str(work.get('pmid')) for work in ctx.reading.get('classics') or [])
    unknown = [pmid for pmid in _most_cited(counts, 2) if pmid not in classics and ctx.store.find(pmid) is None][:60]
    _time(limit)
    records = _records(ctx, unknown)
    days = ctx.store.days()
    began = min(days) if days else ctx.today
    works = []
    for pmid in unknown:
        record = records.get(pmid)
        if record and str(record.get('entrez') or '') >= began:
            works.append({'doi': str(record.get('doi') or '').lower(), 'pmid': pmid, 't': record.get('title') or '',
                          'cited_by': counts[pmid]})
    ctx.living['never_found'] = {'made': ctx.today, 'works': works[:20]}

    # 3. Sources gone quiet: nothing new for a month.
    for name, source in sorted((ctx.status.get('sources') or _last_status(ctx).get('sources') or {}).items()):
        newest = _whole_day((source or {}).get('newest'))
        if name != 'retractions' and newest and _between(newest, ctx.today) > 30:
            report['quiet'].append({'label': source.get('label') or name, 'newest': newest})
    state['yearly'] = report
    return True


# ---------------------------------------------------------------------- the Sunday issue

def _week_note(ctx, state):
    """Make the note for this week's issue, unless it is made already. Returns the note.

    The issue is due in the first run on or after a Sunday. It covers the week that ended on that
    Sunday, Monday to Sunday, and any card of the Sunday before that came too late for the last issue.
    """
    sunday = _add(ctx.today, -((_date(ctx.today).weekday() + 1) % 7))
    monday = _add(sunday, -6)
    last = state.get('issue') or {}
    now = _stamp(ctx.now)
    if last.get('week') == monday and str(last.get('made') or '') <= now:
        return last
    listed = set(last.get('ids') or [])
    late_day = _add(monday, -1) if last.get('week') == _add(monday, -7) else ''
    ids = []
    for line in _lines(ctx, _between(monday, ctx.today) + 2):
        day = line.get('day') or ''
        if not line.get('card') or line.get('merged_into'):
            continue
        if monday <= day <= sunday or (day == late_day and line['id'] not in listed):
            ids.append(line['id'])
    note = {'week': monday, 'made': now, 'ids': ids, 'yearly': False, 'given': ''}
    yearly = state.get('yearly') or {}
    if yearly.get('made') and not yearly.get('sent'):
        yearly['sent'] = monday
        note['yearly'] = True
    state['issue'] = note
    return note


def _issue(ctx, state, limit):
    _week_note(ctx, state)
    return True


def _markdown(text):
    """Fetched text made harmless for an issue: plain, on one line, with nothing GitHub would act on.

    A title is data. In an issue it must not become a link, a heading, a picture, or a mention that
    sends somebody an email.
    """
    text = _plain(text).replace('&', '&amp;')
    text = text.replace('@', '(at)').replace('://', ': //')
    text = re.sub(r'(?i)\bwww\.', 'www .', text)
    text = re.sub(r'#(?=\d)', 'no. ', text)
    return _MARKDOWN.sub(r'\\\1', text)


def _link(line):
    """PubMed when the paper is there, otherwise its DOI (a preprint server's own page for its preprints)."""
    pmid = str(line.get('pmid') or '')
    if pmid.isdigit():
        return PUBMED_PAGE % pmid
    doi = _doi(line)
    if not doi:
        return ''
    quoted = urllib.parse.quote(doi, safe='/')
    if line.get('src') in ('biorxiv', 'medrxiv'):
        return 'https://www.%s.org/content/%s' % (line['src'], quoted)
    return 'https://doi.org/%s' % quoted


def _short_day(day, year):
    date = _date(day)
    return '%d %s' % (date.day, MONTHS[date.month - 1]) + ('' if str(date.year) == str(year) else ' %d' % date.year)


def issue_text(ctx):
    """The Sunday issue, or '' when none is due.

    First line: the title. Then an empty line and the body in Markdown. The text is given out once:
    the note of the week is marked "given" here, and `refresh.py issue` saves that mark, so the next
    call returns ''. Issues are public: nothing in it says what the reader kept, read or wrote.
    """
    state = _memory(ctx)
    note = _week_note(ctx, state)
    if note.get('given'):
        return ''
    note['given'] = _stamp(ctx.now)
    monday, sunday = note['week'], _add(note['week'], 6)
    site = (ctx.settings.get('site') or {}).get('name') or 'Reading Desk'
    status = _last_status(ctx) or ctx.status or {}
    out = ['%s: week of %s' % (site, _long(monday)), '']

    cards = {}
    for key in note.get('ids') or []:
        line = ctx.store.find(key)
        if line is not None and line.get('card') and not line.get('merged_into'):
            cards.setdefault(line['card'], []).append(line)
    if cards:
        out += ['The cards of the week from %s to %s.' % (_weekday(monday), _weekday(sunday)), '']
    else:
        out += ['Nothing new cleared the bar in the week from %s to %s.' % (_weekday(monday), _weekday(sunday)), '']
    groups = ctx.settings.get('groups') or {}
    order = list(ctx.settings.get('group_order') or [])
    for group in order + sorted(name for name in cards if name not in order):
        if group not in cards:
            continue
        out += ['### %s' % _markdown((groups.get(group) or {}).get('label') or group), '']
        for line in sorted(cards[group], key=lambda l: (-(l.get('m') or 0), str(l.get('t') or ''))):
            title = _markdown(_plain(line.get('t')).rstrip('.')) or 'Untitled'
            link = _link(line)
            journal = _markdown(line.get('j'))
            stop = ' ' if title.endswith(('?', '\\!')) else '. '
            out.append('- %s%s' % ('[%s](%s)' % (title, link) if link else title, stop + journal if journal else ''))
        out.append('')

    notices = [n for n in status.get('notices') or [] if isinstance(n, dict) and monday <= str(n.get('since') or '') <= ctx.today]
    if notices:
        out += ['### Notices', '']
        out += ['- %s' % _markdown(notice.get('text')) for notice in notices if notice.get('text')]
        out.append('')
    for name, source in sorted((status.get('sources') or {}).items()):
        since = _whole_day(source.get('incomplete_since')) if isinstance(source, dict) else ''
        if since:                 # a source that worked and now fails or falls short; one that never ran has no date
            out += ['%s may be incomplete since %s.' % (_markdown(source.get('label') or name), _short_day(since, ctx.today[:4])), '']
    if note.get('yearly'):
        out += _yearly_lines(ctx, state)
    out.append('If this stops arriving, open the page.')
    return '\n'.join(out) + '\n'


def _yearly_lines(ctx, state):
    """The yearly check, for the first Sunday issue of January."""
    report = state.get('yearly') or {}
    out = ['### The yearly check', '', 'Once a year the job looks at itself. This is what it found.', '']

    out.append('**Known papers that no longer come back.** Each search has a few papers it must always find.')
    out.append('')
    for item in report.get('lost') or []:
        gone = ', '.join('[%s](%s)' % (pmid, PUBMED_PAGE % pmid) for pmid in item.get('gone') or [])
        if len(item.get('gone') or []) == item.get('of'):
            out.append('- %s: none of its %d known papers came back. The search itself may be broken. PubMed IDs: %s'
                       % (_markdown(item.get('search')), item.get('of') or 0, gone))
        else:
            out.append('- %s: %d of its %d known papers did not come back. PubMed IDs: %s'
                       % (_markdown(item.get('search')), len(item.get('gone') or []), item.get('of') or 0, gone))
    for label in report.get('unchecked') or []:
        out.append('- %s: could not be checked this time.' % _markdown(label))
    if not report.get('lost') and not report.get('unchecked'):
        out.append('- Every search still finds its known papers.')
    out.append('')

    out.append('**Papers the focus cites that no search found.** Their titles hold the words to add to a search.')
    out.append('')
    works = (ctx.living.get('never_found') or {}).get('works') or []
    for work in works:
        link = PUBMED_PAGE % work['pmid'] if str(work.get('pmid') or '').isdigit() else ''
        title = _markdown(work.get('t')) or 'Untitled'
        out.append('- %s, cited by %d focus papers' % ('[%s](%s)' % (title, link) if link else title, work.get('cited_by') or 0))
    if not works:
        out.append('- None found this year.')
    out.append('')

    out.append('**Sources gone quiet.**')
    out.append('')
    for item in report.get('quiet') or []:
        out.append('- %s: its newest paper is from %s.' % (_markdown(item.get('label')), _long(item['newest'])))
    if not report.get('quiet'):
        out.append('- Every source has brought something in the last month.')
    out.append('')

    out.append('**One question.** Did you keep a paper from this page in most months last year? '
               'If not, change it or switch it off.')
    since = state.get('since') or ''
    if since and _between(since, report.get('made') or ctx.today) < 300:
        out.append('(The page has only run since %s, so this is a question for next January too.)' % _long(since))
    out.append('')
    return out


# ---------------------------------------------------------------------- the alarm

def _last_good(status):
    """When the page last had a good run, as far as the status file can tell. None if it cannot."""
    if status.get('ok') and _moment(status.get('run')):
        return _moment(status['run'])
    if _moment(status.get('last_ok')):
        return _moment(status['last_ok'])
    times = [_moment(source.get('last_ok')) for source in (status.get('sources') or {}).values()
             if isinstance(source, dict) and source.get('essential')]
    if times and all(times):
        return min(times)                   # the last time every essential source had answered
    day = _whole_day(status.get('newest_day'))
    return _moment(day + 'T00:00:00') if day else None


def alarm_text(ctx):
    """The alarm issue, or '' while the page is current.

    The alarm is due when the last good run is more than three days old. The body gives the cause
    the last run wrote into data/status.js, and then the repair prompt (REPAIR.md), if that file exists.
    """
    status = _last_status(ctx)
    if not status:
        return ''
    good = _last_good(status)
    if good is None or (ctx.now - good).total_seconds() <= 3600 * ALARM_HOURS:
        return ''
    site = (ctx.settings.get('site') or {}).get('name') or 'Reading Desk'
    day = good.strftime('%Y-%m-%d')
    days = int((ctx.now - good).total_seconds() // 86400)
    out = ['%s has not updated since %s' % (site, _long(day)), '']
    out += ['The page last had a good run on %s, %d days ago. Newer papers are missing from it.' % (_weekday(day), days), '']
    if not status.get('ok') and status.get('cause'):
        out += ['**The cause the last run gave:** %s' % _markdown(status['cause']), '']
    elif not status.get('ok'):
        out += ['The last run failed and did not say why.', '']
    else:
        out += ['No run has written its status since then. The job may be crashing as it starts, or GitHub '
                'may have stopped running it. Open the Actions tab of the repository and read the newest run.', '']
    for name, source in sorted((status.get('sources') or {}).items()):
        if not isinstance(source, dict) or not source.get('essential') or source.get('ok', True):
            continue
        if source.get('incomplete_since') or source.get('last_ok'):       # one that never ran has nothing to say
            out.append('- %s: %s' % (_markdown(source.get('label') or name), _markdown(source.get('why') or 'no reason given')))
    if out[-1] != '':
        out.append('')
    try:
        with open(os.path.join(ctx.root, 'REPAIR.md'), encoding='utf-8') as handle:
            repair = handle.read().strip()
    except (OSError, ValueError):
        repair = ''
    if repair:
        out += ['To repair it, give the text below to any AI assistant, with the output of the check '
                '(Actions, then Check, then Run workflow).', '', '---', '', repair[:50000], '']
    else:
        out += ['README.md in the repository says what to do when something breaks.', '']
    return '\n'.join(out)


# The pieces, in the order they run: what matters most comes first, in case time runs short.
# name, how often, seconds allowed, whether it needs the network, the function that does it.
PIECES = (
    ('retractions', 'weekly', 90, True, _retractions),
    ('references', 'run', 45, True, _references),
    ('questions', 'run', 10, False, _questions),
    ('yearly', 'yearly', 60, True, _yearly),
    ('issue', 'run', 10, False, _issue),
    ('old_references', 'monthly', 45, True, _old_references),
    ('journals', 'monthly', 60, True, _journals),
    ('builds_on', 'monthly', 30, True, _builds_on),
    ('missed', 'quarterly', 15, False, _missed),
)
