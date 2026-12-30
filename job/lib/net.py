"""The one door to the internet for the whole job.

Every part of the job asks for a web address through Net.get(). That keeps these rules in one place:

- requests to one site are spaced out (at least half a second apart);
- "too many requests" (429) and server errors (5xx) are tried again three times, with a growing pause;
- every request has a deadline over the whole request, not over each read;
- if this computer's own list of certificates fails, the system list in /etc/ssl/cert.pem is tried.
  Certificate checking is never switched off;
- nothing that names a person is sent: no email address, no key, and a plain User-Agent;
- the body of a refused request is never printed (a 429 reply repeats the address it came from).

For tests, the same door can answer from saved replies (--fixtures), save replies as it goes
(--record) or pretend that a source is broken (--break). Text that comes back is data. It is never run.
"""
import hashlib
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = 'reading-desk/1.0'
FALLBACK_CERTIFICATES = '/etc/ssl/cert.pem'
REMOVED = '[abstract text removed]'

# Least seconds between the starts of two requests to one site.
GAP = 0.5
GAPS = {'api.crossref.org': 1.0, 'clinicaltrials.gov': 1.0}

# How many times a request is tried again after "too many requests" or a server error,
# and the pauses between the tries: PAUSE x 1, x 4, x 9 seconds (2, 8 and 18).
RETRIES = 3
PAUSE = 2.0

# Only encrypted addresses are fetched. (The tests add "http" to reach a pretend server on this computer.)
SCHEMES = ('https',)

# Replies from these sources are never saved by --record: their address holds the owner's name.
NEVER_SAVED = ('pages',)

MODES = ('down', 'errorpage', 'empty')

ERROR_PAGE = (b'<!DOCTYPE html>\n<html><head><title>Service unavailable</title></head>\n'
              b'<body><h1>Service unavailable</h1><p>Please try again later.</p></body></html>\n')


class _NoDowngrade(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to another encrypted address. A site must not be able to send the job
    to an address where nothing is checked."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme not in SCHEMES:
            raise urllib.error.HTTPError(newurl, code, 'redirect to an address that is not https', headers, fp)
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)


class SourceError(Exception):
    """A source could not be used. `reason` is a plain sentence fit for the page."""

    def __init__(self, source, reason, status=None):
        Exception.__init__(self, '%s: %s' % (source, reason))
        self.source = source
        self.reason = reason
        self.status = status          # the HTTP status, when the server sent one


class Deadline(object):
    """A stopwatch that runs down. `left()` is the number of seconds still to go (never below 0)."""

    def __init__(self, seconds):
        self.seconds = float(seconds)
        self._ends = time.monotonic() + self.seconds

    def left(self):
        return max(0.0, self._ends - time.monotonic())


class _Step(object):
    """Used by Net.step(): remembers what the job is doing, and how long it may still take."""

    def __init__(self, net, name, deadline):
        self.net, self.name, self.deadline = net, name, deadline

    def __enter__(self):
        self.before = (self.net.doing, self.net.limit)
        self.net.doing, self.net.limit = self.name, self.deadline
        return self.deadline

    def __exit__(self, kind, error, trace):
        self.net.doing, self.net.limit = self.before
        return False


class Net(object):
    """get() returns the body of a reply as bytes, or raises SourceError with a plain reason."""

    def __init__(self, fixtures=None, record=None, breaks=None, offline=False, log=None):
        self.fixtures = fixtures      # a folder of saved replies: answer from it and never touch the network
        self.record = record          # a folder: save every reply into it while running
        self.breaks = dict(breaks or {})   # {'pubmed': 'down', 'search:focus': 'empty'}
        self.offline = offline        # True: refuse every request (a replay needs no network)
        self.log = log or (lambda text: None)
        self.count = 0                # requests in this run (also the ones answered from saved replies)
        self.counts = {}              # the same, for each source
        self.doing = ''               # what the job is doing now, e.g. 'search:focus' (see step())
        self.limit = None             # the Deadline of the step that is running, if it has one
        self._last = {}               # site -> when the last request to it started
        self._context = None
        self._fallback = False
        if record:
            os.makedirs(record, exist_ok=True)

    def step(self, name, deadline=None):
        """`with net.step('search:focus', deadline):` names the work and gives it a time limit.

        Every request made inside ends when the step's time is used up, whoever makes it.
        The name is what --break search:focus=down looks for.
        """
        return _Step(self, name, deadline)

    # ------------------------------------------------------------------ the one public call

    def get(self, source, url, params=None, post=False, deadline=60):
        """Fetch one address. `params` (a dict) goes in the query string, or in a form body when post=True."""
        params = dict((str(k), _plain(v)) for k, v in (params or {}).items())
        mode = self.breaks.get(self.doing) or self.breaks.get(source)
        if self.offline and not mode and not self.fixtures:
            raise SourceError(source, 'this run may not use the network')
        self.count += 1
        self.counts[source] = self.counts.get(source, 0) + 1
        if mode == 'down':
            raise SourceError(source, 'no connection (this run was told to break it)')
        if mode == 'errorpage':
            return ERROR_PAGE
        if mode == 'empty':
            return empty_reply(source, url, params)
        key = request_key(source, url, params, post)
        if self.fixtures:
            return self._saved(source, key)
        if self.limit is not None:
            deadline = min(deadline, self.limit.left())
            if deadline <= 0:
                raise SourceError(source, 'the time allowed for this step (%d seconds) was used up' % self.limit.seconds)
        body = self._fetch(source, url, params, post, deadline)
        if self.record and source not in NEVER_SAVED:
            self._save(source, key, url, params, post, body)
        return body

    # ------------------------------------------------------------------ saved replies

    def _saved(self, source, key):
        name = None
        index = _read_index(self.fixtures)
        if key in index:
            name = index[key].get('file')
        for candidate in [name] + [key + ending for ending in ('.json', '.xml', '.txt')]:
            if candidate and os.path.isfile(os.path.join(self.fixtures, candidate)):
                with open(os.path.join(self.fixtures, candidate), 'rb') as handle:
                    return handle.read()
        raise SourceError(source, 'no saved reply for this request (%s)' % key)

    def _save(self, source, key, url, params, post, body):
        body = without_abstracts(body)
        start = body.lstrip()[:1]
        name = key + ('.json' if start in (b'{', b'[') else '.xml' if start == b'<' else '.txt')
        write_atomic(os.path.join(self.record, name), body)
        index = _read_index(self.record)
        index[key] = {'source': source, 'url': url, 'params': params, 'post': bool(post), 'file': name}
        text = json.dumps(index, indent=1, sort_keys=True, ensure_ascii=True) + '\n'
        write_atomic(os.path.join(self.record, 'index.json'), text.encode('ascii'))

    # ------------------------------------------------------------------ the network

    def _fetch(self, source, url, params, post, deadline):
        data = None
        full = url
        if params:
            encoded = urllib.parse.urlencode(sorted(params.items()))
            if post:
                data = encoded.encode('ascii')
            else:
                full = url + ('&' if '?' in url else '?') + encoded
        site = urllib.parse.urlsplit(full).hostname or ''
        if urllib.parse.urlsplit(full).scheme not in SCHEMES:
            raise SourceError(source, 'only https addresses are fetched')
        clock = Deadline(deadline)
        reason, status = 'no reply', None
        tries = 0
        while tries <= RETRIES:
            if clock.left() <= 0:
                break
            if tries:
                self.count += 1         # a second try is one more request to the site, so it is counted
                self.counts[source] = self.counts.get(source, 0) + 1
            self._take_turn(site, clock)
            outcome = _within(clock.left(), lambda: self._once(full, data, clock))
            kind = outcome[0]
            if kind == 'ok':
                return outcome[1]
            if kind == 'certificate':
                if not self._fallback and os.path.exists(FALLBACK_CERTIFICATES):
                    # This computer's own list of certificate authorities is missing or out of date.
                    # Use the system's list instead. Checking stays on.
                    self._fallback = True
                    self._context = None
                    self.log('  certificate check failed; trying again with %s' % FALLBACK_CERTIFICATES)
                    continue
                raise SourceError(source, outcome[1])
            if kind == 'refused':
                raise SourceError(source, outcome[1], outcome[2])
            reason, status = outcome[1], outcome[3]
            tries += 1
            if tries <= RETRIES:
                pause = min(max(outcome[2] or 0, PAUSE * tries * tries), 30)
                if clock.left() <= pause:
                    break
                time.sleep(pause)
        if clock.left() <= 0:
            reason = 'no full reply within %d seconds (%s)' % (deadline, reason)
        elif tries > 1:
            reason += ', tried %d times' % tries
        raise SourceError(source, reason, status)

    def _take_turn(self, site, clock):
        gap = GAPS.get(site, GAP)
        wait = self._last.get(site, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, max(0.0, clock.left())))
        self._last[site] = time.monotonic()

    def _once(self, full, data, clock):
        """One try. Returns ('ok', bytes), ('again', reason, pause, status), ('refused', reason, status)
        or ('certificate', reason)."""
        if self._context is None:
            if self._fallback:
                self._context = ssl.create_default_context(cafile=FALLBACK_CERTIFICATES)
            else:
                self._context = ssl.create_default_context()
        site = urllib.parse.urlsplit(full).hostname or 'the site'
        request = urllib.request.Request(full, data=data, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self._context), _NoDowngrade())
        try:
            with opener.open(request, timeout=max(1.0, min(30.0, clock.left()))) as reply:
                chunks = []
                while True:
                    if clock.left() <= 0:
                        return ('again', 'the reply from %s came too slowly' % site, 0, None)
                    chunk = reply.read1(1 << 16)      # read1 returns after one read, so the clock is checked often
                    if not chunk:
                        break
                    chunks.append(chunk)
                body = b''.join(chunks)
                # read1() does not complain when the connection is cut half way, so the length is checked here.
                announced = str(reply.headers.get('Content-Length') or '').strip()
                if announced.isdigit() and len(body) < int(announced):
                    return ('again', 'the reply from %s was cut off half way' % site, 0, None)
                return ('ok', body)
        except urllib.error.HTTPError as error:
            code = error.code
            pause = 0
            try:
                pause = int(error.headers.get('Retry-After') or 0)
            except (TypeError, ValueError, AttributeError):
                pause = 0
            try:
                error.close()           # the body is never read or printed: a 429 repeats the caller's address
            except Exception:
                pass
            if code == 429:
                return ('again', '%s said "too many requests" (429)' % site, pause, code)
            if 500 <= code < 600:
                return ('again', '%s answered with a server error (%d)' % (site, code), pause, code)
            return ('refused', '%s refused the request (%d)' % (site, code), code)
        except urllib.error.URLError as error:
            cause = getattr(error, 'reason', error)
            if isinstance(cause, ssl.SSLCertVerificationError):
                return ('certificate', 'the certificate of %s could not be checked' % site)
            return ('again', 'no connection to %s (%s)' % (site, type(cause).__name__), 0, None)
        except ssl.SSLCertVerificationError:
            return ('certificate', 'the certificate of %s could not be checked' % site)
        except Exception as error:      # timeouts, connections cut half way, half-sent replies
            return ('again', 'the connection to %s broke (%s)' % (site, type(error).__name__), 0, None)


def _within(seconds, work):
    """Run work() but stop waiting after `seconds`. This is the deadline over the whole request:
    a server that sends one byte now and then cannot hold the job for ever."""
    box = {}

    def run():
        try:
            box['outcome'] = work()
        except BaseException as error:      # never lose an error inside the thread
            box['outcome'] = ('again', 'the request failed (%s)' % type(error).__name__, 0, None)

    thread = threading.Thread(target=run)
    thread.daemon = True
    thread.start()
    thread.join(max(0.1, seconds) + 1.0)
    if thread.is_alive():
        return ('again', 'no full reply in time', 0, None)
    return box.get('outcome') or ('again', 'the request failed', 0, None)


def _plain(value):
    if isinstance(value, (list, tuple)):
        return ','.join(str(item) for item in value)
    return str(value)


# ---------------------------------------------------------------------- saved replies: names and contents

def request_key(source, url, params=None, post=False):
    """The name under which a reply is saved: the source, the last word of the address, and a short
    hash of the address and its sorted parameters. The same request always gives the same name."""
    pairs = sorted((str(k), _plain(v)) for k, v in (params or {}).items())
    text = ('POST ' if post else 'GET ') + url + '\n' + '\n'.join('%s=%s' % pair for pair in pairs)
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
    path = urllib.parse.urlsplit(url).path.rstrip('/')
    word = re.sub(r'[^a-z0-9]+', '-', path.rsplit('/', 1)[-1].lower()).strip('-')[:24] or 'request'
    return '%s-%s-%s' % (re.sub(r'[^a-z0-9]+', '-', source.lower()), word, digest)


def _read_index(folder):
    try:
        with open(os.path.join(folder, 'index.json'), encoding='utf-8') as handle:
            index = json.load(handle)
        return index if isinstance(index, dict) else {}
    except (OSError, ValueError):
        return {}


def write_atomic(path, data):
    """Write bytes to a temporary file beside `path`, then rename it: a reader never sees half a file."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temporary = path + '.tmp'
    with open(temporary, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


_ABSTRACT_XML = re.compile(br'(<AbstractText\b[^>]*[^/>]>|<AbstractText>)(.*?)(</AbstractText>)', re.S)
_LONG_TEXT_KEYS = ('description', 'summary', 'briefsummary', 'brief_summary', 'detaileddescription', 'detailed_description')
_EXCERPT_KEYS = ('snippet',)        # PsyArXiv's search results carry a piece of the abstract under this name
_EMAIL = re.compile(br'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')
NO_ADDRESS = b'address@example.org'


def without_abstracts(body):
    """The same reply with every abstract replaced by invented text.

    Most abstracts carry a copyright line, so a saved reply must not hold one. PubMed's XML keeps its
    abstracts in <AbstractText>; the JSON sources keep them under a key with "abstract" in its name.
    Authors' email addresses (PubMed and Europe PMC print them inside affiliations and group names)
    are replaced by an invented one, so that no saved reply holds a real person's address.
    A reply that holds neither is returned byte for byte.
    """
    start = body.lstrip()[:1]
    if start == b'<':
        body = _ABSTRACT_XML.sub(lambda m: m.group(1) + REMOVED.encode('ascii') + m.group(3), body)
    elif start in (b'{', b'['):
        try:
            reply = json.loads(body.decode('utf-8', 'replace'), strict=False)
        except ValueError:
            reply = None
        if reply is not None and _blank_abstracts(reply):
            body = json.dumps(reply, ensure_ascii=False).encode('utf-8')
    return _EMAIL.sub(NO_ADDRESS, body)


def _blank_abstracts(node):
    """Replace abstracts inside parsed JSON, in place. Returns True if anything was replaced."""
    changed = False
    if isinstance(node, dict):
        for key in list(node):
            value = node[key]
            name = str(key).lower()
            if 'abstract' in name and isinstance(value, str):
                if value and value != REMOVED:
                    node[key] = REMOVED
                    changed = True
            elif name in _LONG_TEXT_KEYS and isinstance(value, str) and len(value) > 300:
                node[key] = REMOVED
                changed = True
            elif name in _EXCERPT_KEYS and isinstance(value, str):
                if value and value != REMOVED:
                    node[key] = REMOVED
                    changed = True
            elif _blank_abstracts(value):
                changed = True
    elif isinstance(node, list):
        for item in node:
            if _blank_abstracts(item):
                changed = True
    return changed


# ---------------------------------------------------------------------- --break NAME=empty

def empty_reply(source, url, params=None):
    """A well-formed reply with nothing in it, as each source would send one. Used by --break NAME=empty."""
    if source == 'pubmed':
        if 'efetch' in url:
            return b'<?xml version="1.0" ?>\n<!DOCTYPE PubmedArticleSet>\n<PubmedArticleSet></PubmedArticleSet>\n'
        return json.dumps({'header': {'type': 'esearch', 'version': '0.3'},
                           'esearchresult': {'count': '0', 'retmax': '0', 'retstart': '0', 'idlist': [],
                                             'translationset': [], 'querytranslation': ''}}).encode('ascii')
    if source == 'crossref':
        if re.search(r'/works/.', url):
            return json.dumps({'status': 'ok', 'message-type': 'work', 'message': {}}).encode('ascii')
        return json.dumps({'status': 'ok', 'message-type': 'work-list',
                           'message': {'total-results': 0, 'items': [], 'items-per-page': 0}}).encode('ascii')
    if source in ('biorxiv', 'medrxiv'):
        return json.dumps({'messages': [{'status': 'no posts found'}], 'collection': []}).encode('ascii')
    if source == 'europepmc':
        return json.dumps({'version': '6.9', 'hitCount': 0, 'resultList': {'result': []}}).encode('ascii')
    if source == 'trials':
        return json.dumps({'studies': [], 'totalCount': 0}).encode('ascii')
    if source == 'psyarxiv':
        return json.dumps({'data': [], 'results': [], 'total': 0}).encode('ascii')
    return b'{}'


def parse_breaks(text):
    """'pubmed=down,search:focus=empty' -> {'pubmed': 'down', 'search:focus': 'empty'}. Raises ValueError."""
    breaks = {}
    for part in (text or '').split(','):
        part = part.strip()
        if not part:
            continue
        name, sign, mode = part.partition('=')
        if not sign or mode not in MODES:
            raise ValueError('--break wants NAME=MODE with MODE one of %s; got "%s"' % (', '.join(MODES), part))
        breaks[name.strip()] = mode
    return breaks
