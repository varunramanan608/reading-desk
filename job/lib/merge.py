"""One paper, one card.

    paper_id(paper)         -> its name in the log: the DOI in lower case, or "pmid:N"
    to_line(paper)          -> its line for the log, before scores and verdicts
    link_up(papers, store)  -> [(paper, verdict)]: is each paper new, or part of one we know?

Verdicts:
    ("new", None)           not seen before: it gets its own line and is judged as usual
    ("same", id)            the very paper the log holds under this id (same DOI or PMID).
                            Write a change if it brings news, such as its PubMed ID.
    ("published_of", id)    the published version of the preprint with this id. If that
                            preprint had a card, this paper joins it and gets no new card.
                            One exception, decided in job/refresh.py (card_again): when
                            that card is at least preprints.card_again_after_days old
                            (job/settings.json) and this paper earns a card itself, the
                            card moves to this paper and lists the preprint under "also".
    ("preprint_of", id)     a preprint of the paper with this id, which is its published
                            version or an earlier preprint of the same study. No card.
    ("comment_on", id)      a commentary on the paper with this id. No card: it joins that
                            paper's card under "also".
The id belongs to a line in the log or to a paper in the same list. The list comes back
with every "new" paper first, so a paper is never named before it has been seen.

How two records are known to be one study: PubMed's own links (UpdateIn, UpdateOf), the
links Crossref and the preprint servers give, or the same first author with a title that
differs by at most two words and one of the two being a preprint. A commentary is known
by PubMed's CommentOn link, or by having no abstract (or the type Comment, Editorial or
Letter) while every word of its title is in the title of a paper in the same journal and
issue. A correction or retraction notice is never joined to anything: it is its own line.
Nothing here asks the network anything.
"""
import datetime
import functools
import hashlib
import re
import unicodedata

try:
    from . import score as _score
except ImportError:      # the modules are also used straight from this folder
    import score as _score

TITLE_LOOK_BACK_DAYS = 730     # how far back a preprint is looked for by title; PubMed's own links reach any distance
NEAR_DAYS = 180                # how far back other papers are looked for: a commentary's paper, a preprint's journal version
COMMENT_TITLE_WORDS = 4        # a commentary is matched by title only if its title has at least this many telling words
SHORT_ABSTRACT = 200           # an abstract shorter than this counts as none
COMMENT_TYPES = ('Comment', 'Editorial', 'Letter')
# A correction or retraction notice repeats the title of its paper. It is never a version of it.
NOTICE_TYPES = ('Published Erratum', 'Retraction Notice', 'Retraction of Publication', 'Expression of Concern')
NOTICE_LINKS = ('ErratumFor', 'RetractionOf', 'ExpressionOfConcernFor')

# Tags that sources leave in titles and the page does not allow. Their text is kept.
OTHER_TAGS = re.compile(
    r'</?(?:sc|scp|span|font|br|p|div|a|small|big|tt|code|title|italic|bold|underline|roman|monospace|ext-link|xref|'
    r'named-content|styled-content|inline-formula|math|semantics|annotation|mrow|mi|mo|mn|msub|msup|msubsup|mfrac|'
    r'mtext|mspace|mstyle|script|style|img|svg|iframe|object|embed|form|input|button|link|meta|html|head|body|'
    r'(?:mml|jats):[A-Za-z0-9-]+)(?:\s[^<>]*)?/?>', re.I)

GREEK = {'\u03b1': 'alpha', '\u03b2': 'beta', '\u03b3': 'gamma', '\u03b4': 'delta', '\u03b5': 'epsilon',
         '\u03b8': 'theta', '\u03ba': 'kappa', '\u03bb': 'lambda', '\u03bc': 'mu', '\u03c3': 'sigma',
         '\u03c4': 'tau', '\u03c9': 'omega'}
SMALL_WORDS = frozenset('a an and are as at by for from in is of on or s the to with without'.split())
COMMENT_WORDS = frozenset('author authors comment commentary comments concerning correspondence editor editorial invited '
                          'letter re regarding reply response'.split())
JOINED_WORDS = {
    'comment_on': 'A commentary: it joins the card of the paper it discusses.',
    'preprint_of': 'A preprint of a paper that is already listed: it joins that paper.',
    'published_of': 'The published version of a preprint that is already listed.',
}


# ---------------------------------------------------------------- names and lines

def norm_doi(doi):
    doi = (doi or '').strip().lower()
    doi = re.sub(r'^(?:https?://)?(?:dx\.)?doi\.org/', '', doi)
    doi = re.sub(r'^doi:\s*', '', doi)
    return re.sub('[\u2010-\u2015\u2212]', '-', doi)


def paper_id(paper):
    """The DOI in lower case; "pmid:N" if there is none. The same paper always gets the same id."""
    doi = norm_doi(paper.get('doi'))
    if doi:
        return doi
    pmid = str(paper.get('pmid') or '').strip()
    if pmid:
        return 'pmid:' + pmid
    if paper.get('id'):
        return paper['id']
    words = ' '.join(title_words(paper.get('title') or ''))
    return 'title:' + hashlib.sha1(words.encode('utf-8')).hexdigest()[:16]


def _surname(author):
    if not isinstance(author, dict):
        return ''
    name = author.get('last') or author.get('family') or ''
    if not name:
        # A group. Its name field can carry an email or postal address: keep the name only.
        name = author.get('collective') or author.get('name') or ''
        name = re.sub(r'\S+@\S+', '', name).split('. Electronic address')[0]
    return re.sub(r'\s+', ' ', name).strip(' .,;')


def online_date(paper):
    """The day the paper went online: epubdate, else pubdate when it has a day, else the day it was listed."""
    if paper.get('online'):
        return paper['online']
    created = paper.get('created') or paper.get('entrez') or ''
    for key in ('epubdate', 'pubdate'):
        day = paper.get(key) or ''
        if len(day) == 10:
            # A print date can lie in the future; a paper was not online after the day it was listed.
            return created if len(created) == 10 and day > created else day
    return created or paper.get('pubdate') or ''


def display_title(title):
    """A title for the log: spaces collapsed, and tags the page does not allow dropped by name."""
    return re.sub(r'\s+', ' ', OTHER_TAGS.sub('', title or '')).strip()


def to_line(paper):
    """The log line for a paper, before points and verdicts are added."""
    authors = [name for name in (_surname(a) for a in paper.get('authors') or []) if name]
    pmid = str(paper.get('pmid') or '').strip()
    line = {
        'id': paper_id(paper),
        'pmid': pmid,
        't': display_title(paper.get('title')),
        'fa': authors[0] if authors else '',
        'la': authors[-1] if len(authors) > 1 else '',
        'j': paper.get('journal') or paper.get('journal_full') or '',
        'd': online_date(paper),
        'src': paper.get('source') or 'pubmed',
        'by': _score.found_by(paper),
    }
    if not pmid:
        line['np'] = True
    if _score.is_preprint(paper):
        line['pre'] = True
    if paper.get('pmc'):
        line['free'] = paper['pmc']
    return line


# ---------------------------------------------------------------- comparing titles

def _fold(text):
    """Lower case, accents dropped, Greek letters spelled out."""
    text = unicodedata.normalize('NFKD', text.lower())
    return ''.join(GREEK.get(c, c) for c in text if not unicodedata.combining(c))


@functools.lru_cache(maxsize=100000)
def _words(title):
    return tuple(re.findall(r'[a-z0-9]+', _fold(_score.clean(OTHER_TAGS.sub(' ', title)))))


def title_words(title):
    """A title as a list of plain words: lower case, tags and punctuation dropped."""
    return list(_words(title or ''))


def author_key(name):
    return re.sub(r'[^a-z]', '', _fold(name or ''))


def words_apart(a, b, limit):
    """How many words must be added, dropped or swapped to turn list a into list b; stops counting past limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    row = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        new = [i]
        for j, other in enumerate(b, 1):
            new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (word != other)))
        if min(new) > limit:
            return limit + 1
        row = new
    return row[-1]


def same_title(a, b):
    """True if two word lists are one title: at most two words apart, fewer for a short title."""
    longer = max(len(a), len(b))
    if longer < 3:
        return False
    allowed = 0 if longer < 6 else (1 if longer < 12 else 2)
    return words_apart(a, b, allowed) <= allowed


def _has_abstract(paper):
    return len(_score.abstract_of(paper)) >= SHORT_ABSTRACT


def _is_notice(paper):
    if set(paper.get('pubtypes') or []) & set(NOTICE_TYPES):
        return True
    return any(notice.get('type') in NOTICE_LINKS for notice in paper.get('notices') or [])


def _may_be_comment(paper):
    if _score.is_preprint(paper) or _is_notice(paper):
        return False
    return bool(set(paper.get('pubtypes') or []) & set(COMMENT_TYPES)) or not _has_abstract(paper)


def _comment_words(words):
    return set(w for w in words if w not in SMALL_WORDS and w not in COMMENT_WORDS)


def _doi_in(text):
    match = re.search(r'\b(10\.\d{4,9}/\S+)', text or '')
    return norm_doi(match.group(1).rstrip('.,;')) if match else ''


def _named_links(paper):
    """What the record itself says it belongs to: [(kind, PMID or DOI)], kind "version" or "comment"."""
    links = []
    for notice in paper.get('notices') or []:
        kind = {'UpdateIn': 'version', 'UpdateOf': 'version', 'CommentOn': 'comment'}.get(notice.get('type'))
        if kind:
            for ref in (str(notice.get('pmid') or '').strip(), norm_doi(notice.get('doi')), _doi_in(notice.get('source'))):
                if ref:
                    links.append((kind, ref))
    relation = paper.get('relation')
    if isinstance(relation, dict):
        for name in ('is-preprint-of', 'has-preprint'):
            for item in relation.get(name) or []:
                if isinstance(item, dict) and item.get('id-type') == 'doi' and item.get('id'):
                    links.append(('version', norm_doi(item['id'])))
    for key in ('published', 'published_doi'):
        value = paper.get(key)
        if isinstance(value, str) and value.strip().lower().startswith('10.'):
            links.append(('version', norm_doi(value)))
    return links


# ---------------------------------------------------------------- what is already known

class _Entry:
    """One known paper, from the log or from earlier in the list, reduced to what linking needs."""

    def __init__(self, ident, pmid, pre, words, author, journal, issue, day, full, root):
        self.id = ident
        self.pmid = pmid
        self.pre = pre
        self.words = words          # the title as a list of words
        self.author = author        # first author's surname, folded
        self.journal = journal      # journal name in lower case
        self.issue = issue          # "volume(issue)" or ''
        self.day = day              # the day it went online
        self.full = full            # True if it has an abstract, so it is not itself a commentary
        self.root = root            # the id of the paper whose card it belongs to


def _entry_of_paper(paper, root=None):
    ident = paper_id(paper)
    authors = paper.get('authors') or []
    volume, issue = paper.get('volume') or '', paper.get('issue') or ''
    return _Entry(ident, str(paper.get('pmid') or '').strip(), _score.is_preprint(paper), title_words(paper.get('title') or ''),
                  author_key(_surname(authors[0])) if authors else '', (paper.get('journal') or '').lower().rstrip('.'),
                  '%s(%s)' % (volume, issue) if volume and issue else '', online_date(paper), _has_abstract(paper),
                  root or ident)


def _entry_of_line(line):
    return _Entry(line.get('id') or '', str(line.get('pmid') or ''), bool(line.get('pre')), title_words(line.get('t') or ''),
                  author_key(line.get('fa')), (line.get('j') or '').lower().rstrip('.'), '', line.get('d') or '', True,
                  line.get('merged_into') or line.get('id') or '')


class _Known:
    """The log and the papers already handled in this list, indexed for the three ways of linking."""

    def __init__(self, store):
        self.store = store
        self.by_id, self.by_pmid, self.by_author, self.by_journal = {}, {}, {}, {}

    def add(self, entry):
        self.by_id.setdefault(entry.id, entry)
        if entry.pmid:
            self.by_pmid.setdefault(entry.pmid, entry)
        if entry.author and len(entry.words) >= 3:
            self.by_author.setdefault(entry.author, []).append(entry)
        if entry.journal:
            self.by_journal.setdefault(entry.journal, []).append(entry)

    def read_log(self, oldest, newest):
        """Index the lines of the log that a paper listed between these two days could belong to:
        preprints of the last TITLE_LOOK_BACK_DAYS days, and everything of the last NEAR_DAYS days."""
        recent = getattr(self.store, 'recent', None)
        if recent is None:
            return
        try:
            first, last = datetime.date.fromisoformat(oldest), datetime.date.fromisoformat(newest)
        except ValueError:
            return          # a date that is no date: the log is then asked paper by paper only
        near = (first - datetime.timedelta(days=NEAR_DAYS)).isoformat()
        day_after = (last + datetime.timedelta(days=1)).isoformat()
        for line in recent(day_after, TITLE_LOOK_BACK_DAYS + (last - first).days) or []:
            if line.get('id') and (line.get('pre') or (line.get('day') or near) >= near):
                self.add(_entry_of_line(line))

    def find(self, ref):
        """A known paper by id, DOI or PMID: first in this list, then anywhere in the log."""
        if not ref:
            return None
        entry = self.by_id.get(ref) or self.by_pmid.get(ref)
        if entry is None and self.store is not None:
            try:
                line = self.store.find(ref)
            except LookupError:
                line = None
            if line and line.get('id'):
                entry = _entry_of_line(line)
        return entry

    def root(self, entry):
        """The id of the paper whose card this entry belongs to (follows merges in the log)."""
        seen = set()
        while entry.root != entry.id and entry.root not in seen:
            seen.add(entry.id)
            parent = self.find(entry.root)
            if parent is None:
                return entry.root
            entry = parent
        return entry.id


def _other_version(paper, mine, known):
    """A known preprint or published version of the same study, or None."""
    for kind, ref in _named_links(paper):
        other = known.find(ref) if kind == 'version' else None
        if other is not None and other.id != mine.id and (mine.pre or other.pre):
            return other
    if mine.author and len(mine.words) >= 3:
        for other in known.by_author.get(mine.author, []):
            if other.id == mine.id or not (mine.pre or other.pre):
                continue
            if mine.pre and other.pre and mine.journal == other.journal:
                continue      # two preprints on one server are two studies, however alike their titles
            if same_title(mine.words, other.words):
                return other
    return None


def _commented(paper, mine, known):
    """The known paper this one comments on, or None."""
    for kind, ref in _named_links(paper):
        other = known.find(ref) if kind == 'comment' else None
        if other is not None and other.id != mine.id:
            return other
    if not _may_be_comment(paper):
        return None
    words = _comment_words(mine.words)
    if len(words) < COMMENT_TITLE_WORDS:
        return None
    for other in known.by_journal.get(mine.journal, []):
        if other.id == mine.id or other.pre or not other.full:
            continue
        same_issue = bool(mine.issue) and mine.issue == other.issue
        same_day = len(mine.day) == 10 and mine.day == other.day and not (mine.issue and other.issue)
        if not (same_issue or same_day):
            continue
        theirs = set(other.words)
        if words <= theirs and len(_comment_words(other.words)) > len(words):
            return other
    return None


def link_up(papers, store=None):
    """Say for each paper whether it is new or belongs to a paper already known. See the top of this file.

    papers  the papers of one run, from every source
    store   the log: find(id or PMID) -> line or None, and recent(day, n) -> lines. May be None.
    Papers are taken in the order the sources first listed them, so that one run over many
    days gives the same answers as a run each day. Every paper comes back exactly once.
    """
    known = _Known(store)
    listed = [p.get('created') or p.get('entrez') or '' for p in papers]
    days = sorted(day for day in listed if len(day) == 10)
    if store is not None and days:
        known.read_log(days[0], days[-1])

    # Oldest first. Among papers listed on one day: those that name no other paper first, a full
    # paper before a commentary, a journal paper before a preprint; then by id, so that the order
    # the sources happened to give never changes an answer.
    order = sorted(range(len(papers)), key=lambda i: (listed[i], bool(_named_links(papers[i])), _may_be_comment(papers[i]),
                                                      _score.is_preprint(papers[i]), paper_id(papers[i]), i))
    verdicts = {}
    for i in order:
        paper = papers[i]
        mine = _entry_of_paper(paper)
        same = known.find(mine.id) or known.find(mine.pmid)
        if same is not None:
            verdicts[i] = ('same', same.id)
            continue
        notice = _is_notice(paper)
        target = None if notice else _commented(paper, mine, known)
        if target is not None:
            verdicts[i] = ('comment_on', target.id)
            mine.root = known.root(target)
        else:
            other = None if notice else _other_version(paper, mine, known)
            if other is None:
                verdicts[i] = ('new', None)
            elif mine.pre:
                mine.root = known.root(other)
                verdicts[i] = ('preprint_of', mine.root)
            else:
                # The published version points at the preprint itself, also when that preprint
                # was already joined to something else.
                root = known.find(known.root(other))
                mine.root = root.id if root is not None and root.pre else other.id
                verdicts[i] = ('published_of', mine.root)
        mine.full = mine.full and verdicts[i][0] != 'comment_on'
        known.add(mine)

    first = [i for i in range(len(papers)) if verdicts[i][0] == 'new']
    rest = [i for i in range(len(papers)) if verdicts[i][0] != 'new']
    return [(papers[i], verdicts[i]) for i in first + rest]
