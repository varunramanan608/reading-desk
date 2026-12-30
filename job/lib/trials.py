"""Trials: an optional source of the daily job. Losing it costs one line on How it works.

Once a run, run(ctx) asks ClinicalTrials.gov for every active trial of brain stimulation or lesion
surgery in the focus conditions: about 600 trials in one reply. The search is in job/settings.json.
Trials matter in two places only, and run() feeds both:

1. A notice on Today (ctx.status["notices"], kind "trial") when a trial named on a question page
   ("watched" in the settings) or a surgical trial changes its status, posts results, or moves its
   expected completion to another month. The last known state of each such trial is kept in
   ctx.state["trials"]["known"] and compared with today's record. The first sight of a trial is
   recorded without a notice. Every other trial stays silent.

2. "Trials still to report" on the question pages (ctx.living["questions"][Q]["to_report"]): the
   newest trials registered since this job began that match the question's phrase, eight at most.

What can go wrong without an error, and the check that answers it:

  The reply is an error page, or a list with nothing in it.
      About 600 trials are active. No trials at all, or under a quarter of last time's number, is
      a failure: nothing is compared and nothing is forgotten.
  A trial leaves the list of active trials when it finishes or stops.
      Its absence proves nothing. A second request asks for it by number, and only the status
      written in that record is believed.
  The date of a trial's last update does not say what changed.
      Only the status, the day results were posted and the completion month are compared.
  "OCD" is also osteochondritis dissecans, a knee condition.
      The search says "OCD NOT osteochondritis", and a trial whose conditions name it is left out.
  A reply holds 1,000 trials at most.
      Following pages are fetched, and the number listed must equal the number announced.

A failure raises TrialsError with one plain reason. What was learned before the failure is kept.
Fetched text is data: titles and reasons are copied as text and never run.

Settings it reads: "trials" (address, query.cond, query.intr, fields, watched) and
limits.extra_seconds. Three more may be added by hand under "trials": surgical (a pattern that
replaces SURGICAL below), notice_changes (a list out of "status", "results", "completion"; all
three if absent) and to_report_most (8).
"""
import json
import re
from datetime import date, timedelta

try:
    from .net import SourceError
except ImportError:         # this file used on its own, without the rest of the job
    class SourceError(Exception):
        def __init__(self, source, reason, status=None):
            Exception.__init__(self, '%s: %s' % (source, reason))
            self.source, self.reason, self.status = source, reason, status

NAME = 'trials'
LABEL = 'Trial registry'

ACTIVE = ('RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION', 'ACTIVE_NOT_RECRUITING')
STOPPED = ('TERMINATED', 'SUSPENDED', 'WITHDRAWN')
NOT_LISTED = 'NOT_LISTED'       # asked for by number, and the registry did not return it

# Used when the settings name no fields.
FIELDS = ('NCTId,BriefTitle,OverallStatus,WhyStopped,Condition,InterventionName,EnrollmentCount,'
          'StudyFirstPostDate,LastUpdatePostDate,ResultsFirstPostDate,PrimaryCompletionDate')

# A surgical trial: an implant or a lesion, named in its title or its interventions.
# Low-intensity ultrasound, magnetic and electrical stimulation through the skull are not surgery.
# job/settings.json may give its own pattern as trials.surgical.
SURGICAL = (r'deep brain stimulation|\bDBS\b|capsulotomy|cingulotomy|leu[ck]otomy|tractotomy|thalamotomy|'
            r'radiosurg|gamma knife|\bMRgFUS\b|(?:MR|magnetic resonance)[- ]?guided focused ultrasound|'
            r'focused ultrasound (?:ablation|capsulotomy|cingulotomy|thalamotomy|lesion)|'
            r'high[- ]intensity focused ultrasound|laser interstitial|'
            r'epidural (?:cortical )?stimulation|responsive neurostimulation')

STATUS_WORDS = {            # for the question pages
    'NOT_YET_RECRUITING': 'not yet recruiting', 'RECRUITING': 'recruiting',
    'ENROLLING_BY_INVITATION': 'enrolling by invitation',
    'ACTIVE_NOT_RECRUITING': 'running, no longer recruiting',
}
STATUS_SAYS = {             # for a notice: "The trial ... (NCT...) has finished."
    'NOT_YET_RECRUITING': 'is listed as not yet recruiting', 'RECRUITING': 'is now recruiting',
    'ENROLLING_BY_INVITATION': 'is now enrolling by invitation',
    'ACTIVE_NOT_RECRUITING': 'has stopped recruiting and is still running',
    'COMPLETED': 'has finished', 'TERMINATED': 'was stopped early', 'SUSPENDED': 'has been suspended',
    'WITHDRAWN': 'was withdrawn before it enrolled anyone',
}
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
          'October', 'November', 'December')

NEW_DAYS = 30             # on the first run, trials first posted in the last 30 days count as new
TO_REPORT = 8             # trials listed under one question, at most
KEEP_NOTICE_DAYS = 90     # a notice stays this long
RECHECK_DAYS = 7          # how often trials that have ended are asked about again (for results)
FORGET_DAYS = 3 * 365     # an ended trial with no results after this long is no longer followed
QUIET_DAYS = 14           # no trial updated for this long: the registry's list has stopped moving
MOST_PAGES = 5            # pages of 1,000 trials read in one request series, at most
MOST_BY_NUMBER = 100      # trials asked for by number in one request, at most
LEAST_SECONDS = 3         # do not start a request with less time than this left

_NCT = re.compile(r'^NCT\d{8}$')
_WHEN = re.compile(r'^\d{4}-\d{2}(-\d{2})?$')
_KNEE = re.compile(r'osteochondr', re.I)


class TrialsError(SourceError):
    """The trials could not be read or checked. `reason` is one plain sentence, fit for the status line."""

    def __init__(self, reason):
        SourceError.__init__(self, NAME, reason)


# ---------------------------------------------------------------------- the one public call

def run(ctx):
    """Update ctx.state["trials"], ctx.status["notices"] and "to_report" under ctx.living["questions"]."""
    memory = ctx.state.setdefault(NAME, {})
    _notices(ctx, memory, [])       # yesterday's notices stay on the page even if today's request fails
    try:
        problems = _run(ctx, memory)
    except TrialsError as error:
        problems = [error.reason]
    memory['why'] = '; '.join(problems)[:500]
    if problems:
        # The pipeline writes the status line from this error. What was learned before it is kept.
        memory['incomplete_since'] = memory.get('incomplete_since') or ctx.today
        raise TrialsError(memory['why'])
    memory['incomplete_since'] = None
    # The status says when, to the second. The job's memory keeps only the day, so that a second
    # run on the same day leaves job/state.json exactly as it was.
    memory['last_ok'] = ctx.today
    entry = ctx.status.setdefault('sources', {}).setdefault(NAME, {})
    entry.setdefault('label', LABEL)
    entry.setdefault('kind', 'extra')
    entry.setdefault('essential', False)
    entry.update({'ok': True, 'last_ok': ctx.now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'incomplete_since': None, 'why': '',
                  'newest': max(str(memory.get('newest') or '')[:10], str(entry.get('newest') or ''))})


def _run(ctx, memory):
    conf = ctx.settings.get('trials') or {}
    today = ctx.today
    limit = ctx.deadline((ctx.settings.get('limits') or {}).get('extra_seconds', 60))
    watched = set(number for number in (str(item).strip().upper() for item in conf.get('watched') or [])
                  if _NCT.match(number))
    try:
        surgical = re.compile(str(conf.get('surgical') or SURGICAL), re.I)
    except re.error as error:
        raise TrialsError('the pattern trials.surgical in job/settings.json cannot be read (%s)' % error)
    known = memory.get('known')
    if not isinstance(known, dict):
        known = memory['known'] = {}

    active = _active(ctx, conf, memory, limit)      # raises TrialsError; nothing has been changed yet
    problems = []

    # Followed trials that are not in the active list are asked for by number.
    lost = sorted(number for number in watched if number not in active and number not in known)
    lost += sorted(number for number in known if number not in active and _entry(known[number])[0] in ACTIVE)
    waiting = sorted(number for number in known
                     if number not in active and _entry(known[number])[0] not in ACTIVE)
    ask = list(lost)
    if waiting and (lost or str(memory.get('recheck') or '') <= today):
        ask += waiting              # for results; once a week is enough
    elsewhere = {}
    if ask:
        try:
            elsewhere = _by_number(ctx, conf, ask[:MOST_BY_NUMBER], limit)
            memory['recheck'] = _add_days(today, RECHECK_DAYS)
            for number in ask[:MOST_BY_NUMBER]:
                if number not in elsewhere:
                    # The registry does not return this trial. That is noted, never announced,
                    # and the trial is asked for again with the weekly ones.
                    entry = _entry(known.get(number))
                    known[number] = [NOT_LISTED, entry[1], entry[2], entry[3] or today]
        except TrialsError as error:
            problems.append('%d trials outside the active list could not be looked up (%s)' % (len(ask), error.reason))

    wanted = set(conf.get('notice_changes') or ('status', 'results', 'completion'))
    new_notices = []
    for number, trial in sorted(list(active.items()) + list(elsewhere.items()), key=lambda pair: pair[0]):
        text = '; '.join([trial['title']] + trial['interventions'])
        if not (number in watched or number in known or surgical.search(text)):
            continue                # neither watched nor surgical: silent
        before = _entry(known.get(number))
        changes = _changes(before, trial)
        if before[0] in ('', NOT_LISTED):
            changes = []            # first sight: recorded, not announced
        known[number] = [trial['status'], trial['completion'] or before[1], trial['results'],
                         today if changes or not before[0] else before[3]]
        changes = [change for change in changes if change in wanted]
        if changes:
            new_notices.append(_notice(number, trial, before, changes, today))

    # Stop following a trial that has nothing more to say. Watched trials are always followed.
    for number in sorted(known):
        status, _, results, changed = _entry(known[number])
        if number in watched or number in active:
            continue
        if results or status == 'WITHDRAWN' or changed < _add_days(today, -FORGET_DAYS):
            del known[number]

    newest = max([trial['updated'] for trial in active.values()] or [''])
    if newest[:10] < _add_days(today, -QUIET_DAYS):
        problems.append('ClinicalTrials.gov has updated no trial in this list since %s' % (newest or 'an unknown day'))
    memory['newest'] = newest
    memory['count'] = len(active)
    memory.setdefault('since', _add_days(today, -NEW_DAYS))
    _notices(ctx, memory, new_notices)
    _to_report(ctx, conf, memory, active)
    ctx.log('  trials: %d active, %d followed, %d new notices' % (len(active), len(known), len(new_notices)))
    return problems


# ---------------------------------------------------------------------- asking

def _active(ctx, conf, memory, limit):
    """Every active trial the search finds, as {number: trial}. Raises TrialsError if it cannot be believed."""
    address = str(conf.get('address') or '')
    if not address or not conf.get('query.cond') or not conf.get('query.intr'):
        raise TrialsError('the address or the search for trials is missing from job/settings.json')
    params = {'query.cond': conf['query.cond'], 'query.intr': conf['query.intr'],
              'fields': conf.get('fields') or FIELDS, 'filter.overallStatus': '|'.join(ACTIVE)}
    trials = _pages(ctx, address, params, limit)
    if not trials:
        # Hundreds of these trials are active on any day. None at all is a broken reply, not news.
        raise TrialsError('ClinicalTrials.gov answered, but listed no trial at all')
    for trial in trials:
        if trial['status'] not in ACTIVE:
            raise TrialsError('ClinicalTrials.gov ignored the request for active trials only (%s is listed as %s)'
                              % (trial['nct'], trial['status'].lower().replace('_', ' ')))
    usual = _number(memory.get('count'))
    if usual and len(trials) * 4 < usual:
        raise TrialsError('ClinicalTrials.gov listed %d active trials, where %d were listed last time'
                          % (len(trials), usual))
    active = {}
    for trial in trials:
        if _KNEE.search('; '.join([trial['title']] + trial['conditions'])):
            continue                # "OCD" the knee condition, not the disorder
        active[trial['nct']] = trial
    return active


def _by_number(ctx, conf, numbers, limit):
    """The records of trials asked for by number, whatever their status, as {number: trial}."""
    params = {'filter.ids': '|'.join(numbers), 'fields': conf.get('fields') or FIELDS}
    return dict((trial['nct'], trial) for trial in _pages(ctx, str(conf.get('address') or ''), params, limit)
                if trial['nct'] in numbers)


def _pages(ctx, address, params, limit):
    """One request, and its following pages if the list is long. Returns the checked trials."""
    trials, broken, announced, token = [], 0, None, None
    for _ in range(MOST_PAGES):
        if limit.left() < LEAST_SECONDS:
            raise TrialsError('the time allowed for trials ran out')
        asked = dict(params)
        if token:
            asked['pageToken'] = token
        try:
            reply = ctx.net.get('trials', address, params=asked, deadline=max(1.0, min(45, limit.left())))
        except Exception as error:
            raise TrialsError(_line(getattr(error, 'reason', None) or error)[:200])
        try:
            data = json.loads(reply.decode('utf-8'))
        except (AttributeError, UnicodeDecodeError, ValueError):
            raise TrialsError('ClinicalTrials.gov sent a page that is not the data asked for (an error page?)')
        studies = data.get('studies') if isinstance(data, dict) else None
        if not isinstance(studies, list):
            raise TrialsError('the reply from ClinicalTrials.gov holds no list of trials')
        if announced is None:
            announced = _number(data.get('totalCount'))     # sent with the first page only
        for study in studies:
            trial = _trial(study)
            if trial is None:
                broken += 1
            else:
                trials.append(trial)
        token = data.get('nextPageToken')
        if not token or not studies:
            break
    else:
        raise TrialsError('ClinicalTrials.gov sent more than %d pages of trials' % MOST_PAGES)
    if broken * 10 > len(trials) + broken:
        raise TrialsError('%d of %d trial records lack their number or status' % (broken, len(trials) + broken))
    if announced is not None and len(trials) + broken != announced:
        raise TrialsError('ClinicalTrials.gov listed %d of the %d trials it found' % (len(trials) + broken, announced))
    return trials


def _trial(study):
    """The few facts used here, from one record. None if it has no number or no status."""
    section = study.get('protocolSection') if isinstance(study, dict) else None
    if not isinstance(section, dict):
        return None
    ident = _dict(section.get('identificationModule'))
    status = _dict(section.get('statusModule'))
    number = str(ident.get('nctId') or '').strip().upper()
    state = str(status.get('overallStatus') or '').strip().upper()
    if not _NCT.match(number) or not re.match(r'^[A-Z_]{3,40}$', state):
        return None

    def when(name):
        text = str(_dict(status.get(name)).get('date') or '').strip()
        return text if _WHEN.match(text) else ''

    interventions = _dict(section.get('armsInterventionsModule')).get('interventions')
    conditions = _dict(section.get('conditionsModule')).get('conditions')
    return {
        'nct': number, 'title': _line(ident.get('briefTitle')), 'status': state,
        'why': _line(status.get('whyStopped')),
        'completion': when('primaryCompletionDateStruct')[:7],      # the month is enough: "2027-04"
        'first': when('studyFirstPostDateStruct'), 'updated': when('lastUpdatePostDateStruct'),
        'results': when('resultsFirstPostDateStruct'),
        'conditions': [_line(item) for item in conditions if _line(item)] if isinstance(conditions, list) else [],
        'interventions': ([_line(_dict(item).get('name')) for item in interventions if _line(_dict(item).get('name'))]
                          if isinstance(interventions, list) else []),
        'count': _number(_dict(_dict(section.get('designModule')).get('enrollmentInfo')).get('count')),
    }


# ---------------------------------------------------------------------- comparing

def _entry(value):
    """A remembered trial: [status, completion month, day results were posted, day of the last change]."""
    if isinstance(value, list) and len(value) == 4 and all(isinstance(item, str) for item in value):
        return value
    return ['', '', '', '']


def _changes(before, trial):
    """What is worth saying: 'status', 'results', 'completion'. A date of last update alone is not."""
    changes = []
    if trial['status'] != before[0]:
        changes.append('status')
    if trial['results'] and not before[2]:
        changes.append('results')
    if (trial['completion'] and before[1] and trial['completion'] != before[1]
            and trial['status'] in ACTIVE):
        changes.append('completion')        # once a trial has ended, its real end date is not news
    return changes


def _notice(number, trial, before, changes, today):
    said = []
    if 'status' in changes:
        said.append(STATUS_SAYS.get(trial['status'])
                    or 'is now listed as %s' % trial['status'].lower().replace('_', ' '))
    if 'results' in changes:
        said.append('has posted results')
    if 'completion' in changes:
        said.append('now expects completion in %s (it was %s)' % (_month(trial['completion']), _month(before[1])))
    title = trial['title'] or 'without a title'
    text = 'The trial \u201c%s\u201d (%s) %s.' % (title, number, ' and '.join(said))
    if 'status' in changes and trial['status'] in STOPPED:
        # The registry's own reason, word for word. A very long one is left for the reader to look up.
        if trial['why'] and len(trial['why']) <= 300:
            text += ' Reason given: \u201c%s\u201d' % trial['why'].rstrip('.,; ') + '.'
        elif trial['why']:
            text += ' The registry gives a reason.'
    return {'kind': 'trial', 'pmid': '', 'nct': number, 'label': _short(title, 70), 'text': text, 'since': today}


def _notices(ctx, memory, new):
    """Add today's notices to the status, newest first, and keep each for 90 days.

    This module's notices are also kept in its own memory, so that they survive a status file that
    was lost. Notices of other kinds are left exactly as they are.
    """
    cutoff = _add_days(ctx.today, -KEEP_NOTICE_DAYS)
    listed = ctx.status.setdefault('notices', [])
    shown = [notice for notice in listed if isinstance(notice, dict) and notice.get('kind') == 'trial']
    kept, have = [], set()
    for notice in list(new) + shown + list(memory.get('notices') or []):
        if not isinstance(notice, dict) or str(notice.get('since') or '') < cutoff:
            continue
        key = (notice.get('nct'), notice.get('text'), notice.get('since'))
        if key not in have:
            have.add(key)
            kept.append(dict(notice))
    kept.sort(key=lambda notice: str(notice.get('since') or ''), reverse=True)
    memory['notices'] = kept[:200]
    merged = [notice for notice in listed if not (isinstance(notice, dict) and notice.get('kind') == 'trial')]
    merged += [dict(notice) for notice in memory['notices']]
    # Newest first. Sorting keeps the order of notices from the same day.
    merged.sort(key=lambda notice: str(notice.get('since') or '') if isinstance(notice, dict) else '', reverse=True)
    listed[:] = merged


# ---------------------------------------------------------------------- the question pages

def _to_report(ctx, conf, memory, active):
    """Under each question: the newest newly registered trials that match its phrase."""
    since = str(memory.get('since') or ctx.today)
    most = _number(conf.get('to_report_most')) or TO_REPORT
    new = [trial for trial in active.values() if trial['first'] >= since and not trial['results']]
    new.sort(key=lambda trial: (trial['first'], trial['nct']), reverse=True)
    questions = ctx.living.setdefault('questions', {})
    for question in (ctx.reading or {}).get('questions') or []:
        name = str(question.get('id') or '') if isinstance(question, dict) else ''
        if not name:
            continue
        try:
            phrase = re.compile(str(question.get('phrase') or '(?!)'), re.I)
        except re.error:
            ctx.log('  trials: the phrase of question %s cannot be read as a pattern; skipped' % name)
            continue
        rows = []
        for trial in new:
            if phrase.search('; '.join([trial['title']] + trial['conditions'] + trial['interventions'])):
                what = _short(trial['title'], 120)
                if trial['count']:
                    what += ', n=%d' % trial['count']
                rows.append({'nct': trial['nct'], 'what': what,
                             'status': STATUS_WORDS.get(trial['status'], trial['status'].lower().replace('_', ' ')),
                             'completion': trial['completion']})
                if len(rows) >= most:
                    break
        entry = questions.get(name)
        if not isinstance(entry, dict):
            entry = questions[name] = {}
        entry['to_report'] = rows


# ---------------------------------------------------------------------- small tools

def _dict(value):
    return value if isinstance(value, dict) else {}


def _line(value):
    """Fetched text as one line of plain text."""
    return re.sub(r'\s+', ' ', str(value if value is not None else '')).strip()


def _short(text, length):
    text = _line(text)
    return text if len(text) <= length else text[:length - 1].rstrip(' ,;:') + '\u2026'


def _number(value):
    """A count that may arrive as 30 or "30". None if it is not a whole number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value if value is not None else '').strip()
    return int(text) if re.match(r'^\d{1,9}$', text) else None


def _month(text):
    """'2027-04' -> 'April 2027'."""
    match = re.match(r'^(\d{4})-(\d{2})', text or '')
    if not match or not 1 <= int(match.group(2)) <= 12:
        return text or 'an unknown month'
    return '%s %s' % (MONTHS[int(match.group(2)) - 1], match.group(1))


def _add_days(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()
