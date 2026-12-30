#!/usr/bin/env python3
"""Reading Desk: the live half of the health check.

    python3 check/live.py
    python3 check/live.py --repo OWNER/NAME      (on a computer that is not GitHub's)

It sends one small request to each source the site relies on and says, for each one,
in plain English, one of four things:

    fine            it answers, and the answer has the parts the job reads
    MOVED           the address is gone, or now points somewhere else
    CHANGED SHAPE   it answers, but not with what the job expects (or it now wants a key)
    SILENT          no answer, or "try again later"

For the public page and GitHub's schedule there is a fifth: STALE, when they answer well but what
they say is too old (the page not refreshed for three days, no scheduled run for two). And before
the site has ever run on GitHub, a page that is not there reads "not published yet", with the
steps to publish it. That is not counted as a fault.

The sources: PubMed (the search, with one known retracted paper; each of the job's own searches,
counted for the last seven days; and the record of one paper), Crossref (one paper's record, and
the journal watch), bioRxiv, PsyArXiv, Europe PMC, ClinicalTrials.gov, the public page, and
GitHub's own answers about this repository and its schedule.

Exit status: 0 when everything the site cannot do without is fine, 1 otherwise.
The site works without bioRxiv, PsyArXiv, Europe PMC, ClinicalTrials.gov and Crossref's single
records; trouble there is listed but does not change the exit status.

It takes about a minute, makes about 20 requests, sends no name, no address and no key, and
changes no file. Requests go through the job's own job/lib/net.py when this copy has it, so the
check travels the same road as the job; otherwise through urllib, with the same rule for
certificates (if this computer's list fails, /etc/ssl/cert.pem is tried; checking is never off).
What comes back is treated as data: it is counted and measured, never run and never printed whole.

Standard library only. Runs on Python 3.9 and later.
"""
import datetime
import importlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = 'reading-desk/1.0'
CERTIFICATES = '/etc/ssl/cert.pem'
EUTILS = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
GITHUB = 'https://api.github.com'
SECONDS = 40                       # the longest one request may take, start to end
SCHEMES = ('https',)               # nothing is ever sent over plain http
PAUSE = 2                          # seconds before a second try; the third waits twice as long
STALE_HOURS = 72                   # the page is called stale after three days, like the alarm
QUIET_HOURS = 48                   # GitHub is often a day late; two days without a scheduled run is not normal

# Used only if job/settings.json does not give them.
KNOWN_RETRACTION = '16541076'
BIORXIV = 'https://api.biorxiv.org/details/{server}/{from}/{to}/{cursor}/json?category={category}'
PSYARXIV = 'https://www.psyarxiv.org/api/v1/preprints?q={q}&from={from}&sort=newest&per_page=50'
EUROPE_PMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
TRIALS = 'https://clinicaltrials.gov/api/v2/studies'
CROSSREF = 'https://api.crossref.org/works'


class Trouble(Exception):
    """A request did not give a usable answer. kind is 'moved', 'changed shape' or 'silent'."""

    def __init__(self, kind, words, status=None):
        Exception.__init__(self, words)
        self.kind = kind
        self.words = words
        self.status = status             # the HTTP status, when the site did answer


class Shape(Exception):
    """The answer came, but it does not have the parts the job reads."""


class Stale(Exception):
    """The answer came and reads well, but what it says is too old."""


def clean(text, most=120):
    """Fetched text made safe to print: one line, plain characters, short."""
    text = re.sub(r'[^\x20-\x7e]+', ' ', str(text))
    return text[:most] + ('...' if len(text) > most else '')


# ---------------------------------------------------------------- how a request is made

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not follow a redirect: the caller wants to see where it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Road(object):
    """Makes the requests. Uses the job's own job/lib/net.py when this copy has it."""

    def __init__(self, root):
        self.net = None
        self.by = 'urllib (this copy has no job/lib/net.py)'
        self.count = 0
        self._context = None
        self._last = {}
        if os.path.exists(os.path.join(root, 'job', 'lib', 'net.py')):
            try:
                sys.path.insert(0, os.path.join(root, 'job'))
                job_net = importlib.import_module('lib.net')      # the job's own door to the internet
                self.net = job_net.Net()
                self.by = "the job's own road (job/lib/net.py)"
            except Exception as error:               # a broken net.py is itself worth knowing
                self.net = None
                self.by = 'urllib, because job/lib/net.py could not be used (%s)' % clean(error, 80)

    # -- plain urllib, with the same certificate rule as the job

    def _open(self, request, follow):
        if self._context is None:
            self._context = ssl.create_default_context()
        handlers = [urllib.request.HTTPSHandler(context=self._context)]      # certificates are always checked
        if not follow:
            handlers.append(_NoRedirect())
        return urllib.request.build_opener(*handlers).open(request, timeout=20)

    def plain(self, url, data=None, headers=None, follow=True):
        """One request by urllib. Returns (status, final address, body, headers). Raises Trouble."""
        site = urllib.parse.urlsplit(url).hostname or 'the site'
        if urllib.parse.urlsplit(url).scheme not in SCHEMES:
            raise Trouble('changed shape', 'only https addresses are fetched, and this one is not: %s' % clean(url))
        wait = self._last.get(site, 0) + 1.0 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        last = 'no answer'
        for attempt in (1, 2, 3):
            self._last[site] = time.monotonic()
            self.count += 1
            started = time.monotonic()
            send = dict({'User-Agent': USER_AGENT, 'Accept': '*/*'}, **(headers or {}))
            try:
                with self._open(urllib.request.Request(url, data=data, headers=send), follow) as reply:
                    chunks = []
                    while True:
                        if time.monotonic() - started > SECONDS:
                            raise Trouble('silent', '%s was still sending its answer after %d seconds' % (site, SECONDS))
                        chunk = reply.read(1 << 16)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    return reply.status, reply.geturl(), b''.join(chunks), reply.headers
            except urllib.error.HTTPError as error:
                code, reply_headers = error.code, error.headers
                error.close()
                if code in (429, 500, 502, 503, 504) and attempt < 3:
                    last = '%s answered "try again later" (%d)' % (site, code)
                    time.sleep(2 * PAUSE * attempt)
                    continue
                return code, url, b'', reply_headers
            except urllib.error.URLError as error:
                cause = getattr(error, 'reason', error)
                if isinstance(cause, ssl.SSLCertVerificationError):
                    if os.path.exists(CERTIFICATES) and attempt == 1:
                        # This computer's own list of certificates failed. Try the system's list.
                        # Checking stays on.
                        self._context = ssl.create_default_context(cafile=CERTIFICATES)
                        continue
                    raise Trouble('silent', 'the certificate of %s could not be checked, so nothing was sent' % site)
                last = 'no connection to %s (%s)' % (site, type(cause).__name__)
            except Trouble:
                raise
            except Exception as error:               # timeouts, connections cut half way
                last = 'the connection to %s broke (%s)' % (site, type(error).__name__)
            if attempt < 3:
                time.sleep(PAUSE * attempt)
        raise Trouble('silent', last + ', tried three times')

    # -- the call the checks use

    def get(self, source, url, params=None, post=False, headers=None):
        """The body of the answer as bytes. Raises Trouble with a verdict and plain words."""
        params = dict(params or {})
        if self.net is not None and not headers:
            try:
                self.count += 1
                return self.net.get(source, url, params, post=post, deadline=SECONDS)
            except Exception as error:               # the job's SourceError: a plain reason and a status
                status = getattr(error, 'status', None)
                reason = clean(getattr(error, 'reason', error), 200)
                if status is None:
                    raise Trouble('silent', reason)
                raise self.refused(status, reason)
        full, data = url, None
        if params:
            encoded = urllib.parse.urlencode(sorted(params.items()))
            if post:
                data = encoded.encode('ascii')
            else:
                full = url + ('&' if '?' in url else '?') + encoded
        status, _final, body, reply_headers = self.plain(full, data, headers)
        if status != 200:
            site = urllib.parse.urlsplit(url).hostname or 'the site'
            if status == 403 and reply_headers is not None and reply_headers.get('x-ratelimit-remaining') == '0':
                raise Trouble('silent', '%s has had its hourly share of questions from this computer; ask again '
                                        'in an hour' % site)
            raise self.refused(status, '%s refused the request (%d)' % (site, status))
        return body

    @staticmethod
    def refused(status, reason):
        if status in (301, 302, 303, 307, 308, 404, 410):
            return Trouble('moved', '%s: nothing lives at this address any more' % reason, status)
        if status in (401, 403):
            return Trouble('changed shape', '%s: it now wants a key or a sign-in. README.md says how to add a key' % reason, status)
        if status in (429,) or status >= 500:
            return Trouble('silent', reason, status)
        return Trouble('changed shape', '%s: it no longer understands the question the job asks' % reason, status)

    def points_to(self, url, params=None, post=False):
        """If the address answers "go elsewhere", return where. Otherwise ''. Never raises."""
        full, data = url, None
        if params:
            encoded = urllib.parse.urlencode(sorted(dict(params).items()))
            if post:
                data = encoded.encode('ascii')
            else:
                full = url + ('&' if '?' in url else '?') + encoded
        try:
            status, _final, _body, headers = self.plain(full, data, None, follow=False)
        except Trouble:
            return ''
        if status in (301, 302, 303, 307, 308) and headers is not None:
            return clean((headers.get('Location') or 'another address').split('?')[0], 200)
        return ''


# ---------------------------------------------------------------- reading an answer

def as_json(body):
    try:
        return json.loads(body.decode('utf-8', 'replace'), strict=False)
    except ValueError:
        raise Shape('the answer is not JSON. It begins: %s' % clean(body[:60].decode('utf-8', 'replace'), 60))


def need(block, key, kind, where):
    """block[key], which must be of the given kind; else Shape."""
    if not isinstance(block, dict) or key not in block:
        raise Shape('the answer has no "%s"%s' % (key, where))
    value = block[key]
    if kind is int:
        try:
            return int(value)
        except (TypeError, ValueError):
            raise Shape('"%s"%s is not a number' % (key, where))
    if not isinstance(value, kind):
        raise Shape('"%s"%s is not the kind of thing it used to be' % (key, where))
    return value


def with_query(address, changes):
    """The same address with some of its query parameters replaced or added."""
    parts = urllib.parse.urlsplit(address)
    pairs = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k not in changes]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, '', '')), dict(pairs, **changes)


def day(moment, back=0):
    return (moment - datetime.timedelta(days=back)).strftime('%Y-%m-%d')


def hours_since(stamp, now):
    """Whole hours from an ISO time stamp such as 2026-12-30T07:41:12Z until now; None if unreadable."""
    match = re.match(r'^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)', str(stamp))
    if not match:
        return None
    try:
        then = datetime.datetime(*[int(part) for part in match.groups()], tzinfo=datetime.timezone.utc)
    except ValueError:
        return None
    return int((now - then).total_seconds() // 3600)


def ago(hours):
    if hours < 2:
        return 'under two hours ago'
    if hours < 48:
        return '%d hours ago' % hours
    return '%d days ago' % (hours // 24)


# ---------------------------------------------------------------- the checks

class Checks(object):

    def __init__(self, root, road, settings, reading, repo, now):
        self.root, self.road, self.settings, self.reading = root, road, settings, reading
        self.repo, self.now = repo, now
        self.rows = []       # (verdict, name, words, essential, where the address lives)

    def look(self, name, essential, where, source, url, params, post, judge, headers=None, not_yet=''):
        """One request and its verdict. judge(body) returns plain words when all is well, or raises Shape.

        not_yet: words for the answer "not found" when that is no fault, because the site was never
        published. The row then reads "not published yet".
        """
        try:
            words = judge(self.road.get(source, url, params, post, headers))
            self.rows.append(('fine', name, words, essential, where))
            return True
        except Trouble as trouble:
            kind, words = trouble.kind, trouble.words
            if trouble.status == 404 and not_yet:
                self.rows.append(('not published', name, not_yet, False, ''))
                return False
        except Stale as stale:
            self.rows.append(('stale', name, str(stale), essential, where))
            return False
        except Shape as shape:
            kind, words = 'changed shape', str(shape)
        except Exception as error:                   # a judge tripped over something it did not expect
            kind, words = 'changed shape', 'the answer could not be read (%s)' % clean(error, 100)
        elsewhere = self.road.points_to(url, params, post)
        if elsewhere:
            kind, words = 'moved', 'the address now points to %s' % elsewhere
        self.rows.append((kind, name, words, essential, where))
        return False

    def skip(self, name, why):
        self.rows.append(('not asked', name, why, False, ''))

    # -- PubMed

    def pubmed(self):
        canary = str(self.settings.get('known_retraction') or KNOWN_RETRACTION)
        where = 'job/lib/pubmed.py, the line that starts EUTILS =, and the same line in js/core.js for the page'

        def found_canary(body):
            result = need(as_json(body), 'esearchresult', dict, '')
            ids = need(result, 'idlist', list, ' in "esearchresult"')
            if canary not in ids:
                raise Shape('the search no longer finds the known retracted paper (PubMed ID %s) among retracted '
                            'papers, so the weekly retraction check would find nothing and say nothing' % canary)
            return 'the search answers and finds the known retracted paper, so the retraction check works'

        term = ('(%s[uid]) AND (hasretractionin OR "retracted publication"[pt] OR hasexpressionofconcernin '
                'OR hasretractedandrepublishedin OR hascorrectedrepublishedin)' % canary)
        self.look('PubMed, retraction search', True, where, 'pubmed', EUTILS + 'esearch.fcgi',
                  {'db': 'pubmed', 'term': term, 'retmode': 'json', 'retmax': '20'}, True, found_canary)
        # Once PubMed has gone silent, do not keep knocking: the other PubMed requests are left out.
        down = self.rows[-1][0] == 'silent'

        def one_record(body):
            try:
                root = ET.fromstring(body)
            except ET.ParseError:
                raise Shape('the answer is not XML. It begins: %s' % clean(body[:60].decode('utf-8', 'replace'), 60))
            article = root.find('PubmedArticle')
            if article is None:
                raise Shape('the answer holds no "PubmedArticle"')
            missing = [path for path in ('MedlineCitation/PMID', 'MedlineCitation/Article/ArticleTitle',
                                         'MedlineCitation/Article/Journal', 'PubmedData/ArticleIdList/ArticleId',
                                         'PubmedData/History/PubMedPubDate')
                       if article.find(path) is None]
            if missing:
                raise Shape('the record has lost the part%s %s' % ('' if len(missing) == 1 else 's', ', '.join(missing)))
            if ''.join(article.find('MedlineCitation/PMID').itertext()).strip() != canary:
                raise Shape('PubMed sent a different paper from the one asked for')
            entrez = [d for d in article.findall('PubmedData/History/PubMedPubDate') if d.get('PubStatus') == 'entrez']
            if not entrez:
                raise Shape('the record no longer says when PubMed first listed it (the date marked "entrez")')
            notices = article.findall('MedlineCitation/CommentsCorrectionsList/CommentsCorrections')
            if not any(n.get('RefType') == 'RetractionIn' for n in notices):
                raise Shape('the record of the known retracted paper no longer carries its retraction notice')
            return 'one record comes back with its title, journal, dates, IDs and retraction notice'

        if down:
            self.skip('PubMed, one paper', 'PubMed did not answer the request before this one')
        else:
            self.look('PubMed, one paper', True, where, 'pubmed', EUTILS + 'efetch.fcgi',
                      {'db': 'pubmed', 'id': canary, 'retmode': 'xml'}, True, one_record)
            down = self.rows[-1][0] == 'silent'

        for search in self.settings.get('searches') or []:
            if not isinstance(search, dict) or not search.get('query'):
                continue
            label = 'PubMed, search "%s"' % (search.get('label') or search.get('id'))
            if down:
                self.skip(label, 'PubMed did not answer the request before this one')
                continue
            usual = search.get('usual_per_week') if isinstance(search.get('usual_per_week'), dict) else {}

            def week_count(body, usual=usual, ident=search.get('id')):
                result = need(as_json(body), 'esearchresult', dict, '')
                if result.get('ERROR'):
                    raise Shape('PubMed could not read the search "%s": %s' % (ident, clean(result['ERROR'], 160)))
                count = need(result, 'count', int, ' in "esearchresult"')
                unknown = []
                for kind in ('phrasesnotfound', 'quotedphrasesnotfound', 'fieldsnotfound'):
                    for group in (result.get('warninglist'), result.get('errorlist')):
                        if isinstance(group, dict):
                            unknown.extend(str(item) for item in group.get(kind) or [])
                if unknown:
                    raise Shape('PubMed does not know %s in the search "%s": %s. A word it does not know is '
                                'dropped without an error, so check the spelling in job/settings.json'
                                % ('this word' if len(unknown) == 1 else 'these words', ident,
                                   '; '.join(clean(item, 60) for item in unknown[:6])))
                median = usual.get('median')
                words = '%d papers in the last 7 days' % count
                if isinstance(median, (int, float)) and median > 0:
                    words += ' (a usual week: about %d)' % median
                    if count < median / 4.0 or count > median * 4.0:
                        raise Shape('%s. That is far from usual. If its words in job/settings.json were just '
                                    'changed, that is why, and "usual_per_week" there needs the new figure. '
                                    'If not, PubMed now reads the search differently' % words)
                elif count == 0:
                    raise Shape('no paper in the last 7 days. No search of this site is that quiet')
                return words

            params = {'db': 'pubmed', 'term': '(' + search['query'] + ')', 'retmode': 'json', 'retmax': '0',
                      'datetype': 'crdt', 'mindate': day(self.now, 7).replace('-', '/'),
                      'maxdate': day(self.now).replace('-', '/')}
            self.look(label, True, 'its words are in job/settings.json, under "searches"', 'pubmed',
                      EUTILS + 'esearch.fcgi', params, True, week_count)
            down = self.rows[-1][0] == 'silent'

    # -- Crossref

    def crossref(self):
        watch = self.settings.get('journal_watch') if isinstance(self.settings.get('journal_watch'), dict) else {}
        address = watch.get('address') or CROSSREF
        issns = []
        for journal in watch.get('journals') or []:
            if isinstance(journal, dict):
                issns.extend(str(issn) for issn in journal.get('issns') or [])
        if issns:
            filters = ','.join('issn:%s' % issn for issn in issns)
            filters += ',from-created-date:%s,type:journal-article' % day(self.now, 30)
            params = {'filter': filters, 'rows': '1', 'cursor': '*',
                      'select': watch.get('select') or 'DOI,title,container-title,created,ISSN'}

            def watch_list(body):
                reply = as_json(body)
                message = need(reply, 'message', dict, '')
                total = need(message, 'total-results', int, ' in "message"')
                items = need(message, 'items', list, ' in "message"')
                if 'next-cursor' not in message:
                    raise Shape('the answer has no "next-cursor", which the job follows to the end of a long list')
                if total == 0:
                    raise Shape('it lists nothing registered by the %d watched journals in the last 30 days. '
                                'That has never been true: the ISSNs in job/settings.json may be out of date'
                                % len(watch.get('journals') or []))
                for item in items:
                    for key in ('DOI', 'title', 'created'):
                        if key not in item:
                            raise Shape('an item in the list has no "%s"' % key)
                return '%d items registered by the watched journals in the last 30 days' % total

            self.look('Crossref, journal watch', True, 'job/settings.json, "journal_watch" > "address"', 'crossref',
                      address, params, False, watch_list)
        else:
            self.skip('Crossref, journal watch', 'job/settings.json names no journal to watch')

        doi = ''
        for work in (self.reading.get('classics') or []) if isinstance(self.reading, dict) else []:
            if isinstance(work, dict) and work.get('doi'):
                doi = str(work['doi']).lower()
                break
        if not doi:
            self.skip('Crossref, one paper', 'job/reading.json names no paper with a DOI to ask about')
            return

        def one_work(body):
            reply = as_json(body)
            message = need(reply, 'message', dict, '')
            if str(message.get('DOI', '')).lower() != doi:
                raise Shape('Crossref sent a different paper from the one asked for')
            need(message, 'title', list, ' in "message"')
            references = message.get('reference')
            if references is None:
                return 'one record comes back (this paper has no reference list there)'
            if not isinstance(references, list) or (references and not isinstance(references[0], dict)):
                raise Shape('the reference list is not the list of entries it used to be')
            return 'one record comes back, with a reference list of %d entries' % len(references)

        single = address.split('?')[0].rstrip('/') + '/' + urllib.parse.quote(doi, safe='/')
        self.look('Crossref, one paper', False, 'job/lib/crossref.py builds it from "journal_watch" > "address"',
                  'crossref', single, None, False, one_work)

    # -- the optional sources

    def biorxiv(self):
        conf = self.settings.get('preprints', {}).get('biorxiv_medrxiv', {}) if isinstance(self.settings.get('preprints'), dict) else {}
        template = conf.get('address') or BIORXIV
        server, category = 'biorxiv', 'neuroscience'
        for pair in conf.get('categories') or []:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                server, category = str(pair[0]), str(pair[1])
                break
        address = (template.replace('{server}', server).replace('{from}', day(self.now, 3))
                   .replace('{to}', day(self.now)).replace('{cursor}', '0')
                   .replace('{category}', urllib.parse.quote(category)))
        url, params = with_query(address, {})

        def preprints(body):
            reply = as_json(body)
            messages = need(reply, 'messages', list, '')
            if not messages or not isinstance(messages[0], dict) or 'status' not in messages[0]:
                raise Shape('the answer no longer begins with a "status" message, which the job reads first')
            status = str(messages[0]['status'])
            papers = need(reply, 'collection', list, '')
            if status != 'ok':
                if 'no posts' in status.lower():
                    raise Shape('it says "%s" for %s, %s, in the last 3 days. The category name may have changed'
                                % (clean(status, 40), server, category))
                raise Shape('its status message is "%s", not "ok"' % clean(status, 60))
            for paper in papers:
                for key in ('doi', 'title', 'date', 'version', 'category'):
                    if key not in paper:
                        raise Shape('a preprint in the answer has no "%s"' % key)
            strays = [p for p in papers if str(p.get('category', '')).lower() != category.lower()]
            if strays:
                raise Shape('asked for the category "%s", it also sent %d preprints from other categories: it no '
                            'longer filters by category' % (category, len(strays)))
            return '%d preprints on this page for %s, %s, last 3 days' % (len(papers), server, category)

        self.look('bioRxiv and medRxiv', False, 'job/settings.json, "preprints" > "biorxiv_medrxiv" > "address"',
                  'biorxiv', url, params, False, preprints)

    def psyarxiv(self):
        conf = self.settings.get('preprints', {}).get('psyarxiv', {}) if isinstance(self.settings.get('preprints'), dict) else {}
        template = conf.get('address') or PSYARXIV
        queries = conf.get('queries') or ['psychiatry']
        url, params = with_query(template.replace('{q}', '').replace('{from}', ''),
                                 {'q': str(queries[0]), 'from': day(self.now, 30), 'per_page': '2'})

        def preprints(body):
            reply = as_json(body)
            need(reply, 'total', int, '')
            papers = need(reply, 'results', list, '')
            for paper in papers:
                for key in ('title', 'doi', 'firstPostedAt'):
                    if not isinstance(paper, dict) or key not in paper:
                        raise Shape('a preprint in the answer has no "%s"' % key)
            return 'answers in the shape the job reads (%d preprints match its first search, last 30 days)' % int(reply['total'])

        self.look('PsyArXiv', False, 'job/settings.json, "preprints" > "psyarxiv" > "address"',
                  'psyarxiv', url, params, False, preprints)

    def europe_pmc(self):
        conf = self.settings.get('preprints', {}).get('europe_pmc', {}) if isinstance(self.settings.get('preprints'), dict) else {}
        query = 'SRC:PPR AND FIRST_PDATE:[%s TO %s]' % (day(self.now, 45), day(self.now))
        url, params = with_query(conf.get('address') or EUROPE_PMC,
                                 {'query': query, 'format': 'json', 'resultType': 'lite', 'pageSize': '1', 'cursorMark': '*'})

        def preprints(body):
            reply = as_json(body)
            count = need(reply, 'hitCount', int, '')
            papers = need(need(reply, 'resultList', dict, ''), 'result', list, ' in "resultList"')
            if count == 0:
                raise Shape('it holds no preprint at all from the last 45 days. It has had such holes before; '
                            'bioRxiv is asked directly, so little is lost')
            for paper in papers:
                for key in ('id', 'source', 'title'):
                    if key not in paper:
                        raise Shape('a preprint in the answer has no "%s"' % key)
            return '%d preprints from the last 45 days' % count

        self.look('Europe PMC', False, 'job/settings.json, "preprints" > "europe_pmc" > "address"',
                  'europepmc', url, params, False, preprints)

    def trials(self):
        conf = self.settings.get('trials') if isinstance(self.settings.get('trials'), dict) else {}
        changes = {'format': 'json', 'countTotal': 'true', 'pageSize': '1', 'fields': 'NCTId,OverallStatus'}
        for key in ('query.cond', 'query.intr'):
            if conf.get(key):
                changes[key] = str(conf[key])
        url, params = with_query(conf.get('address') or TRIALS, changes)

        def studies(body):
            reply = as_json(body)
            count = need(reply, 'totalCount', int, '')
            found = need(reply, 'studies', list, '')
            if count == 0 or not found:
                raise Shape('it finds no trial at all for the conditions and treatments in job/settings.json')
            section = need(found[0], 'protocolSection', dict, ' in a trial')
            need(need(section, 'identificationModule', dict, ' in a trial'), 'nctId', str, ' in a trial')
            need(need(section, 'statusModule', dict, ' in a trial'), 'overallStatus', str, ' in a trial')
            return '%d trials match, and each still carries its number and status' % count

        self.look('ClinicalTrials.gov', False, 'job/settings.json, "trials" > "address"',
                  'trials', url, params, False, studies)

    # -- the public page and GitHub

    def local_stamp(self):
        try:
            with open(os.path.join(self.root, 'data', 'status.js'), encoding='utf-8') as handle:
                text = handle.read()
            return json.loads(text[text.index('(') + 1:text.rindex(')')])
        except (OSError, ValueError):
            return {}

    def first_run(self):
        """When this repository first ran on GitHub, from its own run log (check/runs/); '' if never.

        The workflow adds one line to that log at every run, so a copy without the log has never
        run on GitHub: its page cannot be expected to exist yet.
        """
        folder = os.path.join(self.root, 'check', 'runs')
        try:
            names = sorted(name for name in os.listdir(folder) if name.endswith('.txt'))
        except OSError:
            return ''
        for name in names:
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as handle:
                    for line in handle:
                        if re.match(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\t', line):
                            return line.split('\t', 1)[0]
            except (OSError, ValueError):
                continue
        return ''

    def page(self):
        if not self.repo:
            self.skip('The public page', 'no repository name. Give one: python3 check/live.py --repo OWNER/NAME')
            return
        owner, name = self.repo.split('/', 1)
        address = 'https://%s.github.io/%s/data/status.js' % (owner, name)
        here = self.local_stamp().get('run')
        now = self.now

        def status_file(body):
            text = body.decode('utf-8', 'replace')
            try:
                status = json.loads(text[text.index('(') + 1:text.rindex(')')])
            except ValueError:
                raise Shape('the page answers, but data/status.js is not the status file. It begins: %s'
                            % clean(text[:60], 60))
            hours = hours_since(status.get('run'), now)
            if hours is None:
                raise Shape('data/status.js on the page carries no readable time stamp')
            words = 'the page was last refreshed %s' % ago(hours)
            if hours >= STALE_HOURS:
                raise Stale('%s. Newer papers are missing. Either GitHub has stopped running the job, or the job '
                            'fails every time: see the lines about GitHub below and the Actions tab' % words)
            if status.get('ok') is False:
                raise Stale('%s, by a run that failed. Its own words: %s' % (words, clean(status.get('cause') or 'no cause given', 200)))
            if here and status.get('run') and here != status.get('run') and (hours_since(here, now) or 0) < hours:
                words += '. This copy of the repository holds a newer run than the page shows: GitHub may not have rebuilt the page yet'
            return words

        not_yet = ''
        if not self.first_run():
            not_yet = ('nothing is at https://%s.github.io/%s/ yet, and this copy has never run on GitHub. To publish it: '
                       'on GitHub, Settings, then Pages, "Deploy from a branch", branch main, folder / (root); '
                       'then Actions, Refresh, Run workflow' % (owner, name))
        self.look('The public page', True, 'GitHub Pages: on GitHub, Settings, then Pages, "Deploy from a branch", branch main, '
                  'folder / (root). A repository that was made private or renamed loses its page', 'pages', address,
                  None, False, status_file, not_yet=not_yet)

    def github(self):
        if not self.repo:
            self.skip('GitHub, the repository', 'no repository name. Give one: python3 check/live.py --repo OWNER/NAME')
            return
        headers = {'Accept': 'application/vnd.github+json'}
        token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
        if token:
            headers['Authorization'] = 'Bearer ' + token      # GitHub's own token for this run; never printed
        where = 'the address https://api.github.com is in .github/workflows/refresh.yml and js/sync.js'
        base = '%s/repos/%s' % (GITHUB, self.repo)
        now = self.now

        def repository(body):
            reply = as_json(body)
            need(reply, 'full_name', str, '')
            if str(reply['full_name']).lower() != self.repo.lower():
                raise Shape('the repository now goes by another name, %s. A renamed repository changes the '
                            "page's address, and what each device saved stays behind at the old one" % clean(reply['full_name'], 80))
            if reply.get('private'):
                raise Shape('the repository is private. On a free account a private repository cannot publish a page')
            if reply.get('archived') or reply.get('disabled'):
                raise Shape('the repository is archived or disabled, so the job can no longer save its work')
            if reply.get('has_pages') is False:
                raise Shape('GitHub Pages is switched off for the repository, so there is no public page')
            return 'the repository is public and publishes a page'

        not_yet = ''
        first = self.first_run()
        if not first:
            not_yet = ('GitHub shows no public repository named %s yet, and this copy has never run there. '
                       'Create it, push this folder to it, and switch on Pages' % self.repo)
        if not self.look('GitHub, the repository', True, where, 'github', base, None, False, repository, headers,
                         not_yet=not_yet):
            return

        def schedule(body):
            reply = as_json(body)
            for flow in need(reply, 'workflows', list, ''):
                if str(flow.get('path', '')).endswith('/refresh.yml'):
                    state = str(flow.get('state'))
                    if state == 'disabled_inactivity':
                        raise Shape('GitHub has switched the schedule off, because the repository saw no commit for '
                                    '60 days. On GitHub: Actions, then Refresh, then "Enable workflow"')
                    if state != 'active':
                        raise Shape('the schedule is switched off (GitHub says "%s"). On GitHub: Actions, then '
                                    'Refresh, then "Enable workflow"' % clean(state, 40))
                    return 'GitHub lists the schedule as switched on (that alone proves little: see the next line)'
            raise Shape('GitHub knows no workflow named refresh.yml in this repository')

        self.look('GitHub, the schedule', True, where, 'github', base + '/actions/workflows', None, False, schedule, headers)

        def last_run(body):
            reply = as_json(body)
            runs = need(reply, 'workflow_runs', list, '')
            if not runs:
                age = hours_since(first, now)
                if age is None or age < QUIET_HOURS:
                    # A new repository: GitHub takes up to a day or two to start a new schedule.
                    return ('no scheduled run yet, which is normal for the first two days (this repository first ran '
                            '%s). If none has come by then, push any small commit to the main branch'
                            % (ago(age) if age is not None else 'on GitHub not at all so far'))
                raise Shape('GitHub has no scheduled run on record (it keeps 90 days). A new schedule sometimes '
                            'never starts: push any small commit to the main branch to register it again')
            hours = hours_since(runs[0].get('created_at'), now)
            if hours is None:
                raise Shape('the newest scheduled run carries no readable time')
            words = 'the schedule last started a run %s' % ago(hours)
            if hours >= QUIET_HOURS:
                raise Stale('%s. GitHub is often a day late, but not this late: it has dropped the schedule or '
                            'switched it off. Start a run by hand (Actions, Refresh, Run workflow); a push to the '
                            'main branch registers the schedule again' % words)
            end = runs[0].get('conclusion')
            if end not in (None, 'success'):
                raise Stale('%s, and that run ended as "%s": open it under Actions to read why' % (words, clean(end, 30)))
            return words

        self.look('GitHub, the last scheduled run', True, where, 'github', base + '/actions/runs',
                  {'event': 'schedule', 'per_page': '1'}, False, last_run, headers)


# ---------------------------------------------------------------- main

def read_json(path):
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def report(checks, road, started):
    shown = {'fine': 'fine', 'moved': 'MOVED', 'changed shape': 'CHANGED SHAPE', 'silent': 'SILENT',
             'stale': 'STALE', 'not asked': 'not asked', 'not published': 'not published yet'}
    no_fault = ('fine', 'not asked', 'not published')
    width = max(len(row[1]) for row in checks.rows) if checks.rows else 10
    for verdict, name, words, _essential, _where in checks.rows:
        print(' %-17s  %-*s  %s' % (shown[verdict], width, name, words if verdict in no_fault else ''))
    print()
    needed = [row for row in checks.rows if row[0] not in no_fault and row[3]]
    extra = [row for row in checks.rows if row[0] not in no_fault and not row[3]]
    unpublished = [row for row in checks.rows if row[0] == 'not published']
    for title, rows in (('What is wrong (%d):' % len(needed), needed),
                        ('Not fine, but the site works without %s (%d):' % ('it' if len(extra) == 1 else 'these', len(extra)), extra)):
        if not rows:
            continue
        print(title)
        for index, (verdict, name, words, _essential, where) in enumerate(rows, 1):
            print('%2d. %s: %s. %s.' % (index, name, shown[verdict].lower(), words[:1].upper() + words[1:]))
            if where and verdict in ('moved', 'changed shape'):
                print('    Where to look: %s.' % where)
        print()
    if not needed and not extra and unpublished:
        print('Nothing is wrong. (The site is not published yet: the lines above say how.)')
    elif not needed and not extra:
        print('Nothing is wrong.')
    elif not needed:
        print('Everything the site cannot do without is fine.')
    else:
        print('README.md has a table of what breaks and what to do. REPAIR.md is a ready-made message for an')
        print('AI assistant: give it that file together with this report.')
    print('%d requests in %d seconds.' % (road.count, time.time() - started))
    return 1 if needed else 0


def main(argv):
    root = os.path.dirname(HERE)
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    args = list(argv[1:])
    while args:
        arg = args.pop(0)
        if arg == '--root' and args:
            root = os.path.abspath(args.pop(0))
        elif arg == '--repo' and args:
            repo = args.pop(0)
        else:
            print(__doc__)
            return 2
    started = time.time()
    now = datetime.datetime.now(datetime.timezone.utc)
    settings = read_json(os.path.join(root, 'job', 'settings.json'))
    reading = read_json(os.path.join(root, 'job', 'reading.json'))
    road = Road(root)
    checks = Checks(root, road, settings, reading, '', now)
    if not repo:
        repo = str(checks.local_stamp().get('repo') or '')
    if repo and not re.match(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$', repo):
        print('The repository name should look like OWNER/NAME.')
        return 2
    checks.repo = repo
    print('Reading Desk, live check. %s UTC.' % now.strftime('%d %B %Y %H:%M'))
    print('Requests go by %s.' % road.by)
    if not settings:
        print('job/settings.json is missing or does not parse, so built-in addresses are used and the '
              "job's own searches are not tried. Run check/offline.py first.")
    print('One small request to each source:')
    print()
    for check in (checks.pubmed, checks.crossref, checks.biorxiv, checks.psyarxiv, checks.europe_pmc,
                  checks.trials, checks.page, checks.github):
        try:
            check()
        except Exception as error:                   # one broken check must not hide the others
            checks.rows.append(('changed shape', check.__name__, 'this check itself failed (%s: %s)'
                                % (type(error).__name__, clean(error, 100)), False, 'check/live.py'))
    return report(checks, road, started)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
