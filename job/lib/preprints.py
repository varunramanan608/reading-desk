"""Preprints: an optional source of the daily job. Losing it costs one line on How it works.

fetch(ctx) asks three services for new preprints and returns the few worth scoring, as paper
dicts in the shape of a PubMed record with "preprint": True. The pipeline merges them with
everything else, scores them, and holds preprints to their two cards a week.

  Europe PMC            one search over every preprint server, 45 days back
  PsyArXiv              three searches; preprints first posted in the last 14 days are new
  bioRxiv and medRxiv   one category at a time, 30 rows a page, from two days before the newest
                        row already read (14 days back on a first run, 120 at most after a gap)

A preprint is kept only if its title pairs a stimulation, lesion or recording word with a focus
condition. The words are patterns in job/settings.json; none are written in this file.

Each of these services has answered a wrong request with a normal-looking reply. What went wrong
on 29 December 2026 without any error, and the check that now answers it:

  bioRxiv sends every paper it has when the category is misspelt, and api.medrxiv.org ignores
  the category altogether.
      The category named in the reply, and the category of every row, must be the one asked for.
  The "last 7 days" short form returns rows from the wrong days.
      Both dates are always written out, and every row must fall between them.
  "no posts found" and a refused date both arrive with an empty list.
      messages[0].status is read before the list. Only "no posts found" means there were none.
  Numbers arrive as text ("total": "1260"), and the cursor changes from a number to text.
      Every number goes through _number(). The cursor is counted here, never copied.
  A revised preprint is a new row with a new date.
      Only version "1" is a new paper.
  doi.org did not know new bioRxiv and medRxiv DOIs for days.
      "url" on the paper points to the server's own page.
  The old address for PsyArXiv still answers, with nothing new.
      A reply in another shape is refused, and searches that find nothing in 45 days are a failure.
  One PsyArXiv paper has several DOIs.
      PSYARXIV_DOI folds them into one.
  Europe PMC stopped listing bioRxiv for a week, and sent an HTML error page as a normal reply.
      It is asked for 45 days, never trusted alone, and a thin or empty reply is a failure.

An empty reply never means "no new preprints". A route that cannot show it is alive is reported.
If one route fails, the papers from the others are still returned and the failure is written to
ctx.status["sources"]["preprints"]. If all three fail, fetch() raises PreprintsError with one
plain reason. Fetched text is data: it is never run and never trusted as an address.

What this part remembers, in ctx.state["preprints"]: for each bioRxiv and medRxiv category the day
of the newest row it has read; for each route its last good day and its newest paper; and since
when something has been wrong. Settings it reads: "patterns", "always_card", "preprints" and
limits.extra_seconds. One more may be added by hand: preprints.biorxiv_medrxiv.again_days (2).
"""
import json
import re
import urllib.parse
from datetime import date, timedelta

try:
    from .net import SourceError
except ImportError:         # this file used on its own, without the rest of the job
    class SourceError(Exception):
        def __init__(self, source, reason, status=None):
            Exception.__init__(self, '%s: %s' % (source, reason))
            self.source, self.reason, self.status = source, reason, status

NAME = 'preprints'
LABEL = 'Preprint servers'

SERVER_NAMES = {'biorxiv': 'bioRxiv', 'medrxiv': 'medRxiv', 'psyarxiv': 'PsyArXiv'}
# Links to bioRxiv and medRxiv papers go to the server, because doi.org may not know a new DOI yet.
SERVER_PAGES = {'biorxiv': 'https://www.biorxiv.org/content/', 'medrxiv': 'https://www.medrxiv.org/content/'}

# One PsyArXiv paper can have several DOIs: with or without "osf.io/", with or without "_v2".
# Group 2 is the same for all of them.
PSYARXIV_DOI = re.compile(r'^10\.31234/(osf\.io/)?([a-z0-9]+?)(_v\d+)?$')

AGAIN_DAYS = 2        # bioRxiv: read again from this many days before the newest paper already seen
QUIET_DAYS = 5        # a route whose newest paper is older than this has gone quiet
ALIVE_DAYS = 45       # PsyArXiv is asked this far back: it costs nothing and shows that it is alive
LONGEST_DAYS = 120    # no window ever starts further back than this
MOST_PAGES = 40       # pages read for one bioRxiv category in one run, at most
LEAST_SECONDS = 3     # do not start a request with less time than this left
# The longest one request may take. The three routes share one time limit (60 seconds in the settings),
# so no single request may use it all. bioRxiv pages have taken from 1 to 16 seconds.
EUROPEPMC_SECONDS = 25
PSYARXIV_SECONDS = 8
PAGE_SECONDS = 20

_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_SAFE_DOI = re.compile(r'^10\.\d{4,9}/[a-z0-9._;()/:-]+$')
_KEPT_TAGS = re.compile(r'<(/?)(i|b|u|sub|sup|em|strong)(?:\s[^<>]*)?>', re.I)
# Tags dropped from titles and abstracts. A fixed list: "remove everything between < and >"
# would also remove real text such as "p < .001 and r > .5".
_DROPPED_TAGS = re.compile(r'</?(?:p|br|div|span|font|a|h[1-6]|italic|bold|underline|sc|small|mark|'
                           r'title|sec|label|list|list-item|ul|ol|li|tt|code|strike|s)(?:\s[^<>]*)?/?>', re.I)
_HEADING = re.compile(r'<h4(?:\s[^<>]*)?>(.*?)</h4>', re.I | re.S)


class PreprintsError(SourceError):
    """Every preprint route failed. `reason` is one plain sentence, fit for the status line."""

    def __init__(self, reason):
        SourceError.__init__(self, NAME, reason)


class _Bad(Exception):
    """A reply that cannot be believed, with the reason in plain words."""


class _Down(Exception):
    """No reply at all, with the reason the network layer gave."""


# ---------------------------------------------------------------------- the one public call

def fetch(ctx):
    """Return new preprints on the focus as paper dicts. Raises PreprintsError if every route failed."""
    settings = ctx.settings
    conf = settings.get('preprints') or {}
    pairs = _title_pairs(settings)
    memory = ctx.state.setdefault(NAME, {})
    seconds = (settings.get('limits') or {}).get('extra_seconds', 60)
    limit = ctx.deadline(seconds)       # one limit for the three routes together
    # Order of asking: the cheapest first, so that the route with many pages cannot starve the others.
    routes = (('europepmc', 'Europe PMC', 'europe_pmc', _europepmc),
              ('psyarxiv', 'PsyArXiv', 'psyarxiv', _psyarxiv),
              ('biorxiv', 'bioRxiv and medRxiv', 'biorxiv_medrxiv', _biorxiv))
    found, troubles, dead = {}, [], 0
    for name, label, key, reader in routes:
        route_memory = memory.setdefault(name, {})
        route_conf = dict(conf.get(key) or {})
        route_conf.setdefault('look_back_days', conf.get('look_back_days', 14))
        try:
            papers, problems = reader(ctx, route_conf, route_memory, pairs, limit)
        except (_Bad, _Down) as error:
            papers, problems, dead = [], [str(error)], dead + 1
        except Exception as error:      # an odd reply must not stop the other routes
            papers, problems, dead = [], ['its reply could not be read (%s)' % type(error).__name__], dead + 1
        found[name] = papers
        if problems:
            troubles.append('%s: %s' % (label, '; '.join(problems[:3])))
        else:
            route_memory['last_ok'] = ctx.today
        ctx.log('  preprints, %s: %d kept%s' % (label, len(papers), '' if not problems else '; ' + problems[0]))
    # Order of trust: a server's own record first, Europe PMC's copy of it last.
    papers = _merge(found.get('biorxiv', []), found.get('psyarxiv', []), found.get('europepmc', []))
    _report(ctx, memory, troubles, dead)
    if dead == len(routes):
        raise PreprintsError('; '.join(troubles))
    return papers


def _report(ctx, memory, troubles, dead):
    """Remember how the run went, and write this source's line in the status.

    ok is false when a whole route gave nothing. Smaller doubts leave ok true and are told in "why",
    with the day they began in "incomplete_since". The pipeline leaves a line alone once it is written here.
    """
    if troubles:
        memory['incomplete_since'] = memory.get('incomplete_since') or ctx.today
    else:
        memory['incomplete_since'] = None
    why = '; '.join(troubles)[:500]
    memory['why'] = why
    newest = max([str(memory.get(name, {}).get('newest') or '') for name in ('europepmc', 'psyarxiv', 'biorxiv')])
    entry = ctx.status.setdefault('sources', {}).setdefault(NAME, {})
    entry.setdefault('label', LABEL)
    entry.setdefault('kind', 'extra')
    entry.setdefault('essential', False)
    entry['ok'] = not dead
    if not dead:
        # The status says when, to the second. The job's memory keeps only the day, so that a second
        # run on the same day leaves job/state.json exactly as it was.
        entry['last_ok'] = ctx.now.strftime('%Y-%m-%dT%H:%M:%SZ')
        memory['last_ok'] = ctx.today
    entry.setdefault('last_ok', '')
    entry['newest'] = max(newest, str(entry.get('newest') or ''))
    entry['incomplete_since'] = memory['incomplete_since']
    entry['why'] = why + ('' if why.endswith('.') else '.') if why else ''


def _merge(*lists):
    """One paper, once: the first list that has it wins."""
    out, have = [], set()
    for papers in lists:
        for paper in papers:
            key = _same_paper_key(paper['doi'])
            if key not in have:
                have.add(key)
                out.append(paper)
    return out


def _same_paper_key(doi):
    match = PSYARXIV_DOI.match(doi)
    return 'psyarxiv:' + match.group(2) if match else doi


# ---------------------------------------------------------------------- which titles are kept

def _title_pairs(settings):
    """Pairs of patterns (method, condition). A title is kept when both patterns of one pair match it.

    The first pair is "a stimulation, lesion or recording word with a focus condition". The other two
    are the always-card rules, so that a title the page must always show is never dropped here.
    """
    patterns = settings.get('patterns') or {}
    always = settings.get('always_card') or {}
    try:
        wanted = [('(?:%s)|(?:%s)' % (patterns['stimulation_or_lesion'], patterns['human_recording']),
                   patterns['focus_condition'])]
        for letter in ('a', 'b'):
            rule = always.get(letter)
            if isinstance(rule, dict) and rule.get('method') and rule.get('condition'):
                wanted.append((rule['method'], rule['condition']))
        return [(re.compile(method, re.I), re.compile(condition, re.I)) for method, condition in wanted]
    except (KeyError, TypeError, re.error) as error:
        raise PreprintsError('the title patterns in job/settings.json could not be read (%s: %s)'
                             % (type(error).__name__, error))


def _on_focus(title, pairs):
    plain = _KEPT_TAGS.sub('', title)
    return any(method.search(plain) and condition.search(plain) for method, condition in pairs)


# ---------------------------------------------------------------------- bioRxiv and medRxiv

def _biorxiv(ctx, conf, memory, pairs, limit):
    """Read each category from a little before the newest paper already seen. Returns (papers, problems)."""
    address = str(conf.get('address') or '')
    categories = [(str(pair[0]).strip().lower(), str(pair[1]).strip())
                  for pair in conf.get('categories') or [] if len(pair) == 2]
    if '{category}' not in address or '{cursor}' not in address or not categories:
        raise _Bad('its address or its categories are missing from job/settings.json')
    look_back = _whole(conf.get('look_back_days'), 14)
    again = _whole(conf.get('again_days'), AGAIN_DAYS)
    page_size = _whole(conf.get('page_size'), 30)
    today = ctx.today
    floor = _add_days(today, -min(look_back, LONGEST_DAYS))
    seen = memory.setdefault('seen', {})        # 'medrxiv/neurology' -> day of the newest row ever read
    # The category that is furthest behind goes first, so that a slow day cannot starve it for ever.
    categories.sort(key=lambda pair: seen.get('/'.join(pair), ''))
    rows, problems, reached, failed_in_a_row = [], [], True, 0
    for server, category in categories:
        key = server + '/' + category
        where = '%s %s' % (SERVER_NAMES.get(server, server), category.replace('_', ' '))
        last = seen.get(key, '')
        # After a gap, go on from where the reading got to, not from 14 days ago: that would leave a hole.
        start = max(_add_days(today, -LONGEST_DAYS), min(_add_days(last, -again), today)) if last else floor
        if last and _add_days(last, 1) < start:
            problems.append('%s: preprints posted between %s and %s were not asked for' % (where, last, start))
        got, done, why, no_reply = _biorxiv_category(ctx, address, server, category, start, today, page_size, limit)
        if done and not got and last >= start:
            # The dates asked for include a day on which this category had papers. They cannot be gone.
            done, why = False, 'listed nothing for days on which it listed papers before'
        rows.extend(got)
        if got and (done or _in_date_order(got)):
            # Rows come oldest first. If the reading stopped early, the next run starts again near here.
            seen[key] = max(last, max(row['date'] for row in got))
        if not done:
            problems.append('%s: %s' % (where, why))
        # One slow page costs one category for today. Two categories running with no reply mean the
        # site itself is not answering: asking for the rest would only use up the time.
        failed_in_a_row = failed_in_a_row + 1 if no_reply else 0
        if failed_in_a_row == 2:
            reached = False
            break
    newest = max(list(seen.values()) or [''])
    memory['newest'] = newest
    if reached and not newest and not problems:
        problems.append('answered, but listed no paper at all in %d days' % look_back)
    elif reached and newest and newest < _add_days(today, -QUIET_DAYS):
        problems.append('the newest paper listed is from %s' % newest)
    if not rows and problems:
        # Not one row from any category: the route gave nothing today.
        raise _Bad('; '.join(problems[:3]))
    papers, have = [], set()
    for row in rows:
        if row['version'] != '1' or row['type'] == 'withdrawn' or row['doi'] in have:
            continue        # a revision or a withdrawal is not a new paper
        if not _on_focus(row['title'], pairs):
            continue
        have.add(row['doi'])
        server = row['server']
        papers.append(_paper(
            source=server, doi=row['doi'], title=row['title'], authors=_authors_from_text(row['authors']),
            posted=row['date'], listed=row['date'], abstract=row['abstract'],
            journal=SERVER_NAMES.get(server, server), published=row['published'],
            url=_server_page(server, row['doi'], row['version'])))
    return papers, problems


def _biorxiv_category(ctx, address, server, category, start, end, page_size, limit):
    """Read one category between two days, oldest row first.

    Returns (rows, done, why_not_done, no_reply). The rows of every good page are returned even when
    a later page fails. no_reply is true when the site did not answer at all.
    """
    rows, cursor, total = [], 0, None
    for _ in range(MOST_PAGES):
        if limit.left() < LEAST_SECONDS:
            return rows, False, 'the time allowed ran out after %d rows' % len(rows), False
        url = (address.replace('{server}', urllib.parse.quote(server))
               .replace('{from}', start).replace('{to}', end).replace('{cursor}', str(cursor))
               .replace('{category}', urllib.parse.quote(category)))
        try:
            page, told = _check_biorxiv(_get(ctx, 'biorxiv', url, limit, PAGE_SECONDS), server, category, start, end)
        except _Down as error:
            return rows, False, str(error), True
        except _Bad as error:
            return rows, False, str(error), False
        if page is None:
            # "no posts found": nothing in these dates, or the cursor has passed the last row.
            if total is not None and cursor < total:
                return rows, False, 'the list ended after %d of %d rows' % (cursor, total), False
            return rows, True, '', False
        rows.extend(page)
        cursor += len(page)
        total = told if told is not None else total
        if total is not None and cursor >= total:
            return rows, True, '', False
        if total is None and len(page) < page_size:
            return rows, True, '', False
    return rows, False, 'more than %d pages' % MOST_PAGES, False


def _check_biorxiv(reply, server, category, start, end):
    """Believe one page only if it is what was asked for. Returns (rows, total), or (None, None) for none."""
    data = _json(reply)
    messages = data.get('messages')
    if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
        raise _Bad('the reply has no status message')
    head = messages[0]
    status = str(head.get('status', '')).strip().lower()
    if status == 'no posts found':
        return None, None
    if status != 'ok':
        raise _Bad('answered "%s"' % _short(head.get('status'), 80))
    if _category(head.get('category')) != _category(category):
        raise _Bad('ignored the category (asked for %s, the reply is for "%s")'
                   % (_category(category), _short(head.get('category'), 40)))
    interval = head.get('interval')
    if interval is not None and str(interval).strip() != '%s:%s' % (start, end):
        raise _Bad('answered for other dates (%s)' % _short(interval, 40))
    collection = data.get('collection')
    if not isinstance(collection, list) or not collection:
        raise _Bad('said "ok" but listed nothing')
    rows = []
    for item in collection:
        if not isinstance(item, dict):
            raise _Bad('a row is not a record')
        day = _day(item.get('date'))
        doi = _clean_doi(item.get('doi'))
        if not day or not doi or not str(item.get('title') or '').strip():
            raise _Bad('a row lacks its date, DOI or title')
        if _category(item.get('category')) != _category(category):
            raise _Bad('listed papers from other categories ("%s")' % _short(item.get('category'), 40))
        if item.get('server') is not None and str(item.get('server')).strip().lower() != server:
            raise _Bad('listed papers from another server ("%s")' % _short(item.get('server'), 20))
        if day < start or day > end:
            raise _Bad('listed papers outside the dates asked for (%s)' % day)
        published = _clean_doi(item.get('published'))
        rows.append({'doi': doi, 'title': _clean_title(item.get('title')), 'date': day, 'server': server,
                     'version': str(item.get('version', '')).strip(),       # "1", as text or as a number
                     'type': str(item.get('type') or '').strip().lower(),
                     'authors': str(item.get('authors') or ''), 'abstract': item.get('abstract') or '',
                     'published': published if _SAFE_DOI.match(published) else ''})   # "NA" means not yet
    return rows, _number(head.get('total'))


def _category(name):
    """'Psychiatry_and_clinical_psychology' and 'psychiatry and clinical psychology' are the same."""
    return re.sub(r'[\s_]+', ' ', str(name if name is not None else '')).strip().lower()


def _in_date_order(rows):
    days = [row['date'] for row in rows]
    return days == sorted(days)


def _server_page(server, doi, version):
    """The paper's page on bioRxiv or medRxiv, built here from the DOI. '' if that cannot be done safely."""
    if server in SERVER_PAGES and _SAFE_DOI.match(doi) and re.match(r'^\d{1,3}$', version or ''):
        return SERVER_PAGES[server] + doi + 'v' + version
    return ''


# ---------------------------------------------------------------------- PsyArXiv

def _psyarxiv(ctx, conf, memory, pairs, limit):
    """Run each saved search. Returns (papers, problems)."""
    address = str(conf.get('address') or '')
    queries = [str(query) for query in conf.get('queries') or [] if str(query).strip()]
    if '{q}' not in address or '{from}' not in address or not queries:
        raise _Bad('its address or its searches are missing from job/settings.json')
    look_back = _whole(conf.get('look_back_days'), 14)
    today = ctx.today
    last = _day(memory.get('last_ok')) or today
    wanted_from = max(_add_days(min(last, today), -look_back), _add_days(today, -LONGEST_DAYS))
    asked_from = min(wanted_from, _add_days(today, -ALIVE_DAYS))
    records, problems, answered = {}, [], 0
    for number, query in enumerate(queries, 1):
        try:
            results = _psyarxiv_search(ctx, address, query, asked_from, limit)
        except _Down as error:
            problems.append(str(error))
            break
        except _Bad as error:
            problems.append('search %d: %s' % (number, error))
            continue
        answered += 1
        for record in results:
            records.setdefault(record['key'], record)
    if not answered:
        raise _Bad('; '.join(problems[:3]))
    if not records and answered == len(queries):
        # The old address for PsyArXiv answered like this for weeks: a normal reply with nothing in it.
        raise _Bad('answered, but found nothing in %d days; its searches usually find a preprint or '
                   'more a week' % _days_between(asked_from, today))
    newest = max([record['posted'] for record in records.values()] or [''])
    memory['newest'] = max(newest, str(memory.get('newest') or ''))
    papers = []
    for record in sorted(records.values(), key=lambda record: record['posted'], reverse=True):
        if record['posted'] < wanted_from or not _on_focus(record['title'], pairs):
            continue
        papers.append(_paper(
            source='psyarxiv', doi=record['doi'], title=record['title'], authors=record['authors'],
            posted=record['posted'], listed=record['posted'], abstract=record['abstract'],
            journal=SERVER_NAMES['psyarxiv'], published=record['published'], url=record['url'],
            language=record['language']))
    return papers, problems


def _psyarxiv_search(ctx, address, query, asked_from, limit):
    """One search, every page of it. Returns the checked records."""
    site = urllib.parse.urlsplit(address)
    out = []
    for page in range(1, 6):
        if limit.left() < LEAST_SECONDS:
            raise _Bad('the time allowed ran out')
        url = address.replace('{q}', urllib.parse.quote_plus(query)).replace('{from}', asked_from)
        if page > 1:
            url += '&page=%d' % page
        data = _json(_get(ctx, 'psyarxiv', url, limit, PSYARXIV_SECONDS))
        results, total = data.get('results'), _number(data.get('total'))
        if not isinstance(results, list) or total is None:
            raise _Bad('the reply is not a list of preprints (has the address changed?)')
        if total > 0 and not results and page == 1:
            raise _Bad('said it found %d preprints but listed none' % total)
        for item in results:
            if not isinstance(item, dict):
                raise _Bad('a result is not a record')
            status = str(item.get('state') or 'published').strip().lower()
            doi = _clean_doi(item.get('doi'))
            posted = _day(item.get('firstPostedAt'))
            title = _clean_title(item.get('title'))
            if not doi or not posted or not title:
                raise _Bad('a result lacks its DOI, date or title')
            if posted < asked_from:
                raise _Bad('listed preprints older than asked for (%s)' % posted)
            if status != 'published':
                continue        # withdrawn or not yet public
            match = PSYARXIV_DOI.match(doi)
            if match:
                doi = '10.31234/' + (match.group(1) or '') + match.group(2)     # the DOI without its version
            path = str(item.get('url') or '')
            language = str(item.get('language') or 'en').strip().lower()
            published = _clean_doi(item.get('publicationDoi'))
            out.append({
                'key': _same_paper_key(doi), 'doi': doi, 'title': title, 'posted': posted,
                'abstract': item.get('abstract') or '',
                'authors': _authors_from_records(item.get('authors'), 'familyName', 'givenName', 'name'),
                'language': 'eng' if language in ('en', 'eng', 'english') else language,
                'published': published if _SAFE_DOI.match(published) else '',
                # The page on PsyArXiv, only if the path is a plain one: fetched text is never trusted as an address.
                'url': ('%s://%s%s' % (site.scheme, site.netloc, path)
                        if re.match(r'^/preprint/[a-z0-9_]+$', path) else '')})
        per_page = _number(data.get('perPage')) or len(results) or 50
        if not results or page * per_page >= total:
            break
    return out


# ---------------------------------------------------------------------- Europe PMC

def _europepmc(ctx, conf, memory, pairs, limit):
    """One search over every preprint server. Returns (papers, problems)."""
    address, query = str(conf.get('address') or ''), str(conf.get('query') or '')
    if not address or '{from}' not in query or '{to}' not in query:
        raise _Bad('its address or its search is missing from job/settings.json')
    look_back = _whole(conf.get('look_back_days'), 45)
    usual_a_day = _whole(conf.get('papers_a_day'), 0)
    today = ctx.today
    last = _day(memory.get('last_ok')) or today
    start = max(_add_days(min(last, today), -look_back), _add_days(today, -LONGEST_DAYS))
    base, _, extra = address.partition('?')
    params = dict(urllib.parse.parse_qsl(extra))
    params.pop('query', None)
    params['query'] = query.replace('{from}', start).replace('{to}', today)
    # The search is about 6,000 characters long, so it is sent as a form to the address made for that.
    post_to = base + 'POST' if base.endswith('/search') else base
    results, hits = [], None
    for _ in range(4):
        if limit.left() < LEAST_SECONDS:
            raise _Bad('the time allowed ran out')
        data = _json(_get(ctx, 'europepmc', post_to, limit, EUROPEPMC_SECONDS, params=params, post=True))
        page = (data.get('resultList') or {}).get('result') if isinstance(data.get('resultList'), dict) else None
        hits = _number(data.get('hitCount'))
        if hits is None or not isinstance(page, list):
            raise _Bad('the reply is not a list of results')
        results.extend(page)
        mark = data.get('nextCursorMark')
        if not page or len(results) >= hits or not mark or mark == params.get('cursorMark'):
            break
        params['cursorMark'] = str(mark)
    days = _days_between(start, today) + 1
    if not hits or not results:
        # This search finds preprints every day. Nothing at all means the service is not working.
        raise _Bad('answered, but found nothing in %d days' % days)
    problems = []
    if len(results) < hits:
        problems.append('listed %d of the %d preprints it found' % (len(results), hits))
    if usual_a_day and hits * 4 < usual_a_day * days:
        problems.append('found %d preprints in %d days, where about %d are usual' % (hits, days, usual_a_day * days))
    papers, have, newest, newest_by_server, strays = [], set(), '', {}, 0
    for item in results:
        if not isinstance(item, dict):
            raise _Bad('a result is not a record')
        posted = _day(item.get('firstPublicationDate'))
        if (str(item.get('source') or '').strip().upper() != 'PPR' or not posted
                or posted < _add_days(start, -1) or posted > _add_days(today, 1)):
            # Not a preprint, or not from the days asked for. One stray record is left out;
            # many of them mean that the search itself was not understood.
            strays += 1
            if strays * 10 > len(results):
                raise _Bad('listed records that are not preprints from the days asked for')
            continue
        server_name = str((item.get('bookOrReportDetails') or {}).get('publisher') or '').strip()
        server = server_name.lower()
        newest = max(newest, posted)
        newest_by_server[server_name or 'unnamed'] = max(newest_by_server.get(server_name or 'unnamed', ''), posted)
        doi = _clean_doi(item.get('doi'))
        title = _clean_title(item.get('title'))
        version = _number(item.get('versionNumber'))
        if not doi or not title or (version is not None and version != 1):
            continue        # nothing to link to, or a revision
        match = PSYARXIV_DOI.match(doi)
        if match:
            doi = '10.31234/' + (match.group(1) or '') + match.group(2)
        key = _same_paper_key(doi)
        if key in have or not _on_focus(title, pairs):
            continue
        have.add(key)
        papers.append(_paper(
            source=server if server in SERVER_NAMES else 'europepmc', doi=doi, title=title,
            authors=_authors_from_records((item.get('authorList') or {}).get('author'),
                                          'lastName', 'firstName', 'collectiveName', 'initials'),
            posted=posted, listed=_day(item.get('firstIndexDate')) or posted,
            abstract=item.get('abstractText') or '', journal=server_name or 'Preprint',
            url=_server_page(server, doi, '1')))
    memory['newest'] = newest
    memory['newest_by_server'] = dict(sorted(newest_by_server.items())[:12])
    if newest < _add_days(today, -QUIET_DAYS):
        problems.append('the newest preprint listed is from %s' % (newest or 'no date at all'))
    return papers, problems


# ---------------------------------------------------------------------- small tools

def _get(ctx, source, url, limit, seconds, params=None, post=False):
    """Ask the network layer. Any failure there becomes _Down with its plain reason."""
    try:
        return ctx.net.get(source, url, params=params, post=post, deadline=max(1.0, min(seconds, limit.left())))
    except Exception as error:
        raise _Down(_short(getattr(error, 'reason', None) or error, 200))


def _json(reply):
    try:
        data = json.loads(reply.decode('utf-8'))
    except (AttributeError, UnicodeDecodeError, ValueError):
        raise _Bad('sent a page that is not the data asked for (an error page?)')
    if not isinstance(data, dict):
        raise _Bad('sent data in a shape that was not expected')
    return data


def _paper(source, doi, title, authors, posted, listed, abstract, journal, published='', url='', language='eng'):
    """A preprint in the shape of a PubMed record. The abstract stays in memory: it is never written out."""
    return {
        'id': doi, 'doi': doi, 'pmid': '', 'pmc': '',
        'source': source, 'found_by': [], 'preprint': True,
        'title': title, 'journal': journal, 'journal_full': journal, 'issn': [],
        'volume': '', 'issue': '', 'pages': '',
        'pubdate': posted, 'epubdate': posted, 'created': listed, 'online': posted,
        'entrez': '', 'history': {}, 'status': '',
        'authors': authors, 'abstract': _sections(abstract),
        'language': [language], 'pubtypes': ['Preprint'], 'keywords': [], 'mesh': [],
        'references': [], 'notices': [],
        'published': published,     # DOI of the journal version, once the server knows it
        'url': url,                 # the server's own page; '' means "link to the DOI"
    }


def _sections(abstract):
    """An abstract as [{label, text}]. Europe PMC marks section headings with <h4>."""
    text = str(abstract or '')
    parts = _HEADING.split(text)
    sections = []
    if len(parts) > 1:
        lead = _clean_text(parts[0])
        if lead:
            sections.append({'label': '', 'text': lead})
        for label, body in zip(parts[1::2], parts[2::2]):
            body = _clean_text(body)
            if body:
                sections.append({'label': _clean_text(label).strip(' :.').upper(), 'text': body})
    else:
        text = _clean_text(text)
        if text:
            sections.append({'label': '', 'text': text})
    return sections


def _clean_text(text):
    return re.sub(r'\s+', ' ', _DROPPED_TAGS.sub(' ', str(text or ''))).strip()


def _clean_title(text):
    """One line, with only the seven harmless inline tags left in, and those without attributes."""
    text = _KEPT_TAGS.sub(lambda match: '<%s%s>' % (match.group(1), match.group(2).lower()), _clean_text(text))
    return text.strip()


def _clean_doi(doi):
    """Lower case, no doi.org in front, odd hyphens turned into plain ones. '' for "NA" or nothing."""
    doi = str(doi if doi is not None else '').strip().lower()
    doi = re.sub(r'^(https?://)?(dx\.)?doi\.org/', '', doi)
    doi = re.sub(r'^doi:\s*', '', doi)
    doi = re.sub('[\u2010-\u2015\u2212]', '-', doi)
    return doi if doi.startswith('10.') and '/' in doi and not re.search(r'\s', doi) else ''


def _authors_from_text(text):
    """'Koerber, K.; Saeckler, M. A.; Some Group,  ' -> the author list of a PubMed record."""
    authors = []
    for part in str(text or '').split(';'):
        last, _, rest = part.partition(',')
        last = re.sub(r'\s+', ' ', last).strip()
        initials = re.sub(r'[^A-Za-z\u00c0-\u024f-]', '', rest)
        if last and initials:
            authors.append({'last': last, 'fore': re.sub(r'\s+', ' ', rest).strip(), 'initials': initials.replace('-', '')})
        elif last:
            authors.append({'collective': last})
    return authors


def _authors_from_records(records, last_key, fore_key, group_key, initials_key=None):
    authors = []
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        last = re.sub(r'\s+', ' ', str(record.get(last_key) or '')).strip()
        fore = re.sub(r'\s+', ' ', str(record.get(fore_key) or '')).strip()
        group = re.sub(r'\s+', ' ', str(record.get(group_key) or '')).strip()
        if last:
            initials = str(record.get(initials_key) or '') if initials_key else ''
            initials = initials or ''.join(word[0] for word in re.split(r'[\s-]+', fore) if word)
            authors.append({'last': last, 'fore': fore, 'initials': initials.upper()})
        elif group:
            authors.append({'collective': group})
    return authors


def _number(value):
    """A count that may arrive as 30, "30" or " 30 ". None if it is not a whole number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value if value is not None else '').strip()
    return int(text) if re.match(r'^\d{1,9}$', text) else None


def _whole(value, default):
    number = _number(value)
    return number if number is not None else default


def _day(value):
    """'2026-12-16 23:25:45' or '2026-12-16T23:25:45Z' -> '2026-12-16'. '' if it is not a real day."""
    text = str(value if value is not None else '').strip()[:10]
    if not _DAY.match(text):
        return ''
    try:
        date.fromisoformat(text)
    except ValueError:
        return ''
    return text


def _add_days(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _days_between(first, last):
    return (date.fromisoformat(last) - date.fromisoformat(first)).days


def _short(value, length):
    text = re.sub(r'\s+', ' ', str(value if value is not None else '')).strip()
    return text if len(text) <= length else text[:length - 1].rstrip() + '\u2026'
