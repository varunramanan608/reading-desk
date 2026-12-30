"""Crossref: the journal watch and the reference lists.

Why a journal watch: PubMed does not hold some journals close to this reader's focus, and holds others
weeks late, and nothing shows as an error. Crossref lists what a journal registers on the day it is
registered. One or two requests a day, no key.

What was learned the hard way (December 2026):

- Send every ISSN a journal has. The electronic ISSN of one journal returned nothing, with a normal reply.
- Crossref lets through what PubMed filters out: tables of contents, editorial boards, and whole
  conference supplements (635 abstracts for one journal in one day). 40 or more items from one
  journal registered on one day are meeting abstracts. They never get a card.
- Titles can hold line breaks and tags. Only a fixed list of tag names is removed. "Everything between
  < and >" would also delete real text such as "p < .001".
- A paper without a reference list at Crossref has not deposited one yet. It does not cite nothing.
- One request at a time.

The address of the service is in job/settings.json ("journal_watch").
"""
import html
import json
import re
import urllib.parse

from . import pubmed
from .net import SourceError
from .pubmed import norm_doi
from .store import add_days, days_between

WORKS = 'https://api.crossref.org/works'
SELECT = 'DOI,title,author,container-title,created,published,volume,issue,page,references-count,abstract,ISSN,relation,update-to'
MOST_PAGES = 60
FRONT_MATTER = r'^(?:editorial board|table of contents|contents|in this issue|issue information|reviewer acknowledge?ments?)\b'

# Tags a title may keep, tags that are renamed to one of those, and tags that are removed (their text stays).
KEEP = ('i', 'b', 'u', 'sub', 'sup', 'em', 'strong')
RENAME = {'italic': 'i', 'bold': 'b', 'underline': 'u', 'jats:italic': 'i', 'jats:bold': 'b', 'jats:underline': 'u',
          'jats:sub': 'sub', 'jats:sup': 'sup', 'jats:i': 'i', 'jats:b': 'b'}
REMOVE = ('scp', 'sc', 'span', 'font', 'tt', 'ovl', 'small', 'big', 'br', 'p', 'div', 'title', 'alt-title', 'a',
          'named-content', 'styled-content', 'inline-formula', 'disp-formula', 'tex-math', 'ext-link', 'xref',
          'monospace', 'roman', 'sans-serif', 'strike', 'overline', 'sec', 'list', 'list-item', 'label', 'math')
REMOVE_STARTING = ('mml:', 'jats:', 'm:')
_TAG = re.compile(r'<(/?)([A-Za-z][A-Za-z0-9:-]*)(?:\s[^<>]*)?/?>')

# What a correction or a retraction notice is called in PubMed, so that one rule catches both sources.
UPDATE_TYPES = {'correction': 'Published Erratum', 'erratum': 'Published Erratum', 'corrigendum': 'Published Erratum',
                'retraction': 'Retraction Notice', 'withdrawal': 'Retraction Notice', 'removal': 'Retraction Notice',
                'expression_of_concern': 'Expression of Concern'}


# ---------------------------------------------------------------------- text

def clean_title(text):
    """A title on one line, keeping only the tags the page is allowed to show."""
    def swap(match):
        slash, name = match.group(1), match.group(2).lower()
        if name in KEEP:
            return '<%s%s>' % (slash, name)
        if name in RENAME:
            return '<%s%s>' % (slash, RENAME[name])
        if name in REMOVE or name.startswith(REMOVE_STARTING):
            return ' ' if name in ('br', 'p', 'div') else ''
        return match.group(0)           # not a tag we know: it is text, e.g. "p <0.05 and r> 0.3"
    return re.sub(r'\s+', ' ', _TAG.sub(swap, text or '')).strip()


def plain_text(text):
    """Text with the known tags taken out and entities decoded. For scoring only; it is never stored."""
    def swap(match):
        name = match.group(2).lower()
        if name in KEEP or name in RENAME or name in REMOVE or name.startswith(REMOVE_STARTING):
            return ' ' if name in ('br', 'p', 'div', 'jats:p', 'jats:title', 'jats:sec', 'title', 'sec') else ''
        return match.group(0)
    return re.sub(r'\s+', ' ', html.unescape(_TAG.sub(swap, text or ''))).strip()


def _first(value):
    if isinstance(value, list):
        return str(value[0]) if value else ''
    return str(value or '')


def _day(parts):
    """Crossref's {"date-parts": [[2026, 9, 29]]} as 2026-09-29 (or 2026-09, or 2026)."""
    try:
        numbers = [int(number) for number in (parts or {}).get('date-parts', [[]])[0] if number is not None]
    except (TypeError, ValueError, IndexError, AttributeError):
        return ''
    if not numbers or not 1500 < numbers[0] < 2200:
        return ''
    return '-'.join(['%04d' % numbers[0]] + ['%02d' % number for number in numbers[1:3]])


# ---------------------------------------------------------------------- one Crossref item as a paper

def to_paper(item, short_names=None):
    """A Crossref record in the shape every paper has inside the job. None if it has no DOI or no title."""
    if not isinstance(item, dict):
        return None
    doi = norm_doi(item.get('DOI'))
    title = clean_title(_first(item.get('title')))
    if not doi or not title:
        return None
    created = str((item.get('created') or {}).get('date-time') or '')[:10]
    if not pubmed.is_day(created):
        created = _day(item.get('created'))
        created = created if pubmed.is_day(created) else ''
    published = _day(item.get('published'))
    online = published if pubmed.is_day(published) else created
    if created and online > created:
        online = created                 # an issue dated ahead: it was online by the day it was registered
    authors = []
    for author in item.get('author') or []:
        if not isinstance(author, dict):
            continue
        if author.get('family'):
            given = str(author.get('given') or '')
            authors.append({'last': str(author['family']), 'fore': given,
                            'initials': ''.join(word[0] for word in re.split(r'[\s.-]+', given) if word)})
        elif author.get('name'):
            authors.append({'collective': re.sub(r'\S+@\S+', '', str(author['name'])).strip(' .,;')})
    journal = plain_text(_first(item.get('container-title')))
    issns = [str(issn) for issn in item.get('ISSN') or []]
    short = ''
    for issn in issns:
        short = short or (short_names or {}).get(issn, '')
    abstract = plain_text(item.get('abstract') if isinstance(item.get('abstract'), str) else '')
    abstract = re.sub(r'^abstract\s*:?\s*', '', abstract, flags=re.I)
    pubtypes = []
    for update in item.get('update-to') or []:
        kind = UPDATE_TYPES.get(str((update or {}).get('type') or '').lower())
        if kind and kind not in pubtypes:
            pubtypes.append(kind)
    notices = []
    relation = item.get('relation') if isinstance(item.get('relation'), dict) else {}
    for name, kind in (('has-preprint', 'UpdateOf'), ('is-preprint-of', 'UpdateIn')):
        for other in relation.get(name) or []:
            if isinstance(other, dict) and str(other.get('id-type', '')).lower() == 'doi' and other.get('id'):
                notices.append({'type': kind, 'source': '', 'pmid': '', 'doi': norm_doi(other['id'])})
    return {
        'pmid': '', 'title': title, 'journal': short or journal, 'journal_full': journal, 'issn': issns,
        'volume': str(item.get('volume') or ''), 'issue': str(item.get('issue') or ''), 'pages': str(item.get('page') or ''),
        'pubdate': published, 'epubdate': '', 'authors': authors,
        'abstract': [{'label': '', 'text': abstract}] if abstract else [], 'abstract_copyright': '',
        'language': [], 'pubtypes': pubtypes, 'keywords': [], 'mesh': [], 'status': '', 'doi': doi, 'pmc': '',
        'entrez': '', 'history': {}, 'references': [], 'notices': notices,
        'id': doi, 'source': 'crossref', 'found_by': [], 'created': created, 'online': online, 'preprint': False,
        'relation': relation, 'update_to': item.get('update-to') or [],
    }


def first_author(paper):
    for author in paper.get('authors') or []:
        return author.get('last') or author.get('collective') or ''
    return ''


# ---------------------------------------------------------------------- replies

def _message(body, what):
    """The "message" of a Crossref reply, after checking that it is one."""
    if pubmed.looks_like_page(body):
        raise SourceError('crossref', 'Crossref sent a web page instead of %s' % what)
    try:
        reply = json.loads(body.decode('utf-8', 'replace'))
    except ValueError:
        raise SourceError('crossref', 'Crossref sent %s in a form that cannot be read' % what)
    if not isinstance(reply, dict) or reply.get('status') != 'ok' or not isinstance(reply.get('message'), dict):
        raise SourceError('crossref', 'Crossref answered without %s' % what)
    return reply['message']


def registered_since(ctx, start):
    """Every journal article the watched journals registered since `start` (a day). Follows the cursor to the end."""
    conf = ctx.settings.get('journal_watch') or {}
    issns = []
    for journal in conf.get('journals') or []:
        for issn in journal.get('issns') or []:
            if issn not in issns:
                issns.append(issn)
    if not issns:
        raise SourceError('crossref', 'the settings name no journals to watch')
    wanted = ','.join(['issn:%s' % issn for issn in issns] + ['from-created-date:%s' % start, 'type:journal-article'])
    rows = int(conf.get('rows') or 1000)
    cursor, items, total = '*', [], None
    for page in range(MOST_PAGES):
        body = ctx.net.get('crossref', conf.get('address') or WORKS,
                           {'filter': wanted, 'select': conf.get('select') or SELECT, 'rows': str(rows), 'cursor': cursor},
                           deadline=90)
        message = _message(body, 'a list of papers')
        if not isinstance(message.get('items'), list):
            raise SourceError('crossref', 'Crossref answered without a list of papers')
        items.extend(message['items'])
        total = message.get('total-results') if isinstance(message.get('total-results'), int) else total
        cursor = message.get('next-cursor')
        if len(message['items']) < rows or not cursor or (total is not None and len(items) >= total):
            break
    else:
        raise SourceError('crossref', 'Crossref\'s list did not end after %d pages' % MOST_PAGES)
    if total is not None and len(items) < total:
        raise SourceError('crossref', 'Crossref sent %d of the %d papers it listed' % (len(items), total))
    return items


# ---------------------------------------------------------------------- the journal watch

_last = {'newest': ''}       # the newest registration day seen by the last watch() of this run


def on_focus(settings, title):
    """True when a meeting abstract belongs on the Meeting abstracts list: its title matches the
    always-show rule, or pairs a stimulation word with a psychiatric one."""
    def has(pattern):
        try:
            return bool(pattern and re.search(pattern, title, re.I))
        except re.error:
            return False
    always = settings.get('always_card') or {}
    for name in ('a', 'b'):
        pair = always.get(name) if isinstance(always.get(name), dict) else {}
        if has(pair.get('method')) and has(pair.get('condition')):
            return True
    patterns = settings.get('patterns') or {}
    return has(patterns.get('stimulation_or_lesion')) and has(patterns.get('any_psychiatric'))


def watch(ctx, wanted=None, since=None):
    """What the watched journals registered that PubMed does not hold. Returns (papers, meetings).

    papers    new papers in the job's shape, source "crossref", with no PubMed ID. Meeting abstracts on
              the reader's focus are among them, marked paper["meeting"] = True: they are logged, never carded.
    meetings  [{"journal", "day", "items", "on_focus": [{"id", "t", "fa"}]}] for data/living.js
    wanted    optional test, paper -> bool. Papers that fail it are not asked about and not returned
              (the job passes "belongs to at least one group", so that PubMed is asked about few DOIs).
    since     optional first day; default: the last success minus the overlap in the settings.

    The caller calls done(ctx) once the papers are safely written.
    Raises SourceError when Crossref or PubMed cannot be trusted; nothing is remembered then.
    """
    conf = ctx.settings.get('journal_watch') or {}
    memory = ctx.state.setdefault('crossref', {})
    # Where the watch got to. If the job's memory is lost (or was written by a clock that ran ahead), the log
    # itself says how far the watch reached: the newest day before today that holds a paper from Crossref.
    # (Not simply the newest day: PubMed's papers of today are already in the log when the watch starts.)
    through = memory.get('through') or ''
    if not pubmed.is_day(through) or through > ctx.today:
        through = ctx.store.reached(ctx.today, lambda line: line.get('src') == 'crossref')
    start = since or add_days(through, -int(ctx.settings.get('overlap_days', 14)))
    items = registered_since(ctx, start)
    if not items and len(conf.get('journals') or []) >= 5 and days_between(start, ctx.today) >= 7:
        # An empty reply never means "no new papers": a list of journals this long is never silent for a week.
        raise SourceError('crossref', 'Crossref listed nothing at all for the watched journals since %s' % start)
    short_names = {}
    for journal in conf.get('journals') or []:
        for issn in journal.get('issns') or []:
            if journal.get('short'):
                short_names[issn] = journal['short']
    try:
        front = re.compile(conf.get('front_matter') or FRONT_MATTER, re.I)
    except re.error:
        front = re.compile(FRONT_MATTER, re.I)
    papers, seen, counts, newest, odd, strays = [], set(), {}, '', 0, 0
    for item in items:
        try:
            paper = to_paper(item, short_names)
        except Exception:               # one odd record must not cost the others, today and every day after
            odd += 1
            continue
        if paper is not None and paper['created'] and paper['created'] < add_days(start, -2):
            strays += 1                 # registered before the days asked for: never a new paper
            continue
        if paper is None or paper['id'] in seen:
            continue
        seen.add(paper['id'])
        newest = max(newest, paper['created'])
        key = (paper['journal_full'], paper['created'])
        counts[key] = counts.get(key, 0) + 1          # front matter counts too: this is "items registered that day"
        if not front.search(plain_text(paper['title'])):
            papers.append(paper)
    if odd + strays > max(2, len(items) // 10):
        raise SourceError('crossref', 'Crossref sent %d papers from before the days asked for and %d that cannot be read, out of %d'
                          % (strays, odd, len(items)))
    if odd:
        ctx.log('Crossref sent %d records that cannot be read. They were left out.' % odd)
    _last['newest'] = newest

    threshold = int(conf.get('meeting_threshold') or 40)
    meetings, ordinary, from_meetings = {}, [], []
    for paper in papers:
        key = (paper['journal_full'], paper['created'])
        if counts[key] < threshold:
            ordinary.append(paper)
            continue
        meeting = meetings.setdefault(key, {'journal': key[0], 'day': key[1], 'items': counts[key], 'on_focus': []})
        if on_focus(ctx.settings, plain_text(paper['title'])):
            meeting['on_focus'].append({'id': paper['id'], 't': paper['title'], 'fa': first_author(paper)})
            paper['meeting'] = True
            if ctx.store.find(paper['id']) is None:
                from_meetings.append(paper)
    for meeting in meetings.values():
        meeting['on_focus'].sort(key=lambda entry: (entry['t'].lower(), entry['id']))

    fresh = [paper for paper in ordinary if ctx.store.find(paper['id']) is None]
    if wanted is not None:
        fresh = [paper for paper in fresh if wanted(paper)]
    held = memory.setdefault('in_pubmed', {})
    ask = [paper['id'] for paper in fresh if paper['id'] not in held]
    if ask:
        for doi in pubmed.which_dois(ctx, ask, known=known_paper(ctx)):
            held[doi] = ctx.today                     # they arrive by a search, or are outside the searches on purpose
    cutoff = add_days(ctx.today, -90)
    for doi in [doi for doi, day in held.items() if str(day) < cutoff]:
        del held[doi]                                 # forgotten after three months; by then the watch no longer lists it
    new = [paper for paper in fresh if paper['id'] not in held]
    listed = sorted(meetings.values(), key=lambda meeting: (meeting['day'], meeting['journal']), reverse=True)
    return sorted(new + from_meetings, key=lambda paper: paper['id']), listed


def known_paper(ctx):
    """(doi, PubMed ID) of a paper the log took from PubMed three to thirty days ago, or None.
    It rides along when PubMed is asked about DOIs, as proof that the answer can be trusted."""
    for line in reversed(ctx.store.recent(add_days(ctx.today, -2), 30)):
        if line.get('src') == 'pubmed' and str(line.get('pmid') or '').isdigit() and re.match(r'^10\.\d{4,9}/[a-z0-9._/-]+$', line.get('id') or ''):
            return (line['id'], str(line['pmid']))
    return None


def done(ctx):
    """Remember that the watch reached today, so that the next run starts from here minus the overlap."""
    memory = ctx.state.setdefault('crossref', {})
    memory['through'] = ctx.today
    if _last['newest']:
        memory['newest'] = max(memory.get('newest') or '', _last['newest'])


# ---------------------------------------------------------------------- reference lists

def references(ctx, doi):
    """The DOIs a paper cites, from Crossref. None means "no list deposited yet", never "cites nothing"."""
    doi = norm_doi(doi)
    if not doi:
        return None
    # Two parts of the job may ask about one paper in one run. The second answer comes from memory.
    asked = getattr(ctx.net, 'reference_lists', None)
    if asked is None:
        asked = {}
        try:
            ctx.net.reference_lists = asked
        except AttributeError:
            pass
    if doi in asked:
        return None if asked[doi] is None else list(asked[doi])
    base = (ctx.settings.get('journal_watch') or {}).get('address') or WORKS
    try:
        body = ctx.net.get('crossref', base.rstrip('/') + '/' + urllib.parse.quote(doi, safe='/'), deadline=30)
    except SourceError as error:
        if error.status == 404:
            asked[doi] = None
            return None                               # Crossref does not know this DOI; some are registered elsewhere
        raise
    listed = _message(body, 'a paper').get('reference')
    if not listed or not isinstance(listed, list):
        asked[doi] = None
        return None
    cited = []
    for entry in listed:
        if isinstance(entry, dict) and entry.get('DOI'):
            other = norm_doi(entry['DOI'])
            if other and other not in cited:
                cited.append(other)
    asked[doi] = list(cited)
    return cited
