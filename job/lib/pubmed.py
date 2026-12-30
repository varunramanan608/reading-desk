"""PubMed: searching, fetching, reading its XML, and judging a reply before it is trusted.

PubMed is reached through NCBI's E-utilities. No key and no email address are sent. What was learned
the hard way (December 2026), and is kept in the code below:

- A search is sent by POST, with the whole query in brackets and the dates as separate fields.
  With a date typed in front of an unbracketed query, one search returned 68,903 papers instead of 509.
- Papers are asked for by the day PubMed created the record (datetype=crdt). In the XML that day is the
  History date marked "entrez", not the one marked "pubmed".
- A search returns at most 9,999 papers and only a warning says that it cut the rest.
- A misspelt or retired term is dropped without an error. Only a "phrase not found" warning shows it.
- PubMed's error text can hold a raw line break, which strict JSON reading refuses.
- efetch leaves out papers it does not know, without a word. So the IDs asked for are compared with
  the IDs that came back. A few records are reports ("PubmedBookArticle"): those are skipped on purpose.
- Titles and abstracts hold markup, so text is read with itertext(), never with .text. A title keeps
  the seven inline tags the page may show (i, b, u, sub, sup, em, strong); everything else is plain text.

If NCBI ever moves E-utilities, change EUTILS below.
"""
import json
import re
import xml.etree.ElementTree as ET

from .net import SourceError
from .store import days_between

EUTILS = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
MOST = 9999          # the most papers one search can return
BATCH = 200          # papers fetched in one request
ASK_DOIS = 50        # DOIs looked up in one request


# ---------------------------------------------------------------------- small helpers

def norm_doi(doi):
    """A DOI as the job stores it: lower case, no doi.org prefix, every kind of hyphen turned into "-"."""
    doi = (doi or '').strip().lower()
    doi = re.sub(r'^(https?://)?(dx\.)?doi\.org/', '', doi)
    doi = re.sub(r'^doi:\s*', '', doi)
    return re.sub('[\u2010-\u2015\u2212]', '-', doi)


def looks_like_page(body):
    """True when a reply is a web page (an error page, a sign-in page) and not data."""
    start = body[:300].lstrip(b'\xef\xbb\xbf \t\r\n').lower()
    return start.startswith(b'<!doctype html') or start.startswith(b'<html')


def _slashes(day):
    return (day or '').replace('-', '/')


def _say_ids(ids, most=5):
    ids = list(ids)
    return ', '.join(ids[:most]) + (' and %d more' % (len(ids) - most) if len(ids) > most else '')


# ---------------------------------------------------------------------- searching

def search(ctx, query, mindate=None, maxdate=None, phrases_must_exist=False):
    """Run one PubMed search. Returns {"count": n, "ids": [PubMed IDs, newest first], "warnings": {...}}.

    mindate and maxdate are days (YYYY-MM-DD) and limit the search to records PubMed created in that span.
    Raises SourceError with a plain reason when the reply cannot be trusted:
    a web page instead of data, no list of papers, or more papers than one reply can hold.
    With phrases_must_exist, a "phrase not found" warning is also a reason: part of the query was dropped.
    """
    params = {'db': 'pubmed', 'term': '(' + query + ')', 'retmax': str(MOST), 'retmode': 'json'}
    if mindate or maxdate:
        params.update({'datetype': 'crdt', 'mindate': _slashes(mindate) or '1800/01/01',
                       'maxdate': _slashes(maxdate) or '3000/12/31'})
    body = ctx.net.get('pubmed', EUTILS + 'esearch.fcgi', params, post=True, deadline=60)
    if looks_like_page(body):
        raise SourceError('pubmed', 'PubMed sent a web page instead of search results')
    try:
        reply = json.loads(body.decode('utf-8', 'replace'), strict=False)
    except ValueError:
        raise SourceError('pubmed', 'PubMed sent search results that cannot be read')
    result = reply.get('esearchresult') if isinstance(reply, dict) else None
    if not isinstance(result, dict) or not isinstance(result.get('idlist'), list) or 'count' not in result:
        raise SourceError('pubmed', 'PubMed sent search results without a list of papers')
    try:
        count = int(result['count'])
    except (TypeError, ValueError):
        raise SourceError('pubmed', 'PubMed sent search results without a count')
    ids = [str(item) for item in result['idlist'] if str(item).isdigit()]
    if count > len(ids) or len(ids) >= MOST:
        raise SourceError('pubmed', 'PubMed listed %d papers but can send only %d at once, so some were cut' % (count, MOST))
    warnings = {}
    for box in ('warninglist', 'errorlist'):
        if isinstance(result.get(box), dict):
            for name, value in result[box].items():
                if value:
                    warnings[name] = value
    if phrases_must_exist:
        lost = []
        for name in ('quotedphrasesnotfound', 'phrasesnotfound', 'fieldsnotfound'):
            lost.extend(str(item) for item in warnings.get(name) or [])
        if lost:
            raise SourceError('pubmed', 'PubMed did not know part of the search and dropped it: %s' % '; '.join(lost)[:160])
    return {'count': count, 'ids': ids, 'warnings': warnings}


def known_found(ctx, query, known):
    """Which of a search's known papers the search still returns. One request."""
    if not known:
        return []
    wanted = ' OR '.join('%s[uid]' % pmid for pmid in known)
    return search(ctx, '(%s) AND (%s)' % (query, wanted))['ids']


def usual_a_day(settings_search, memory):
    """How many papers a day this search usually brings: the median of its own last 90 runs,
    or the weekly figure in the settings while it has fewer than 14 runs to go by."""
    counts = sorted((memory or {}).get('counts', {}).values())
    if len(counts) >= 14:
        middle = len(counts) // 2
        return counts[middle] if len(counts) % 2 else (counts[middle - 1] + counts[middle]) / 2.0
    usual = (settings_search.get('usual_per_week') or {}).get('median')
    return usual / 7.0 if usual else None


def doubts(settings_search, memory, today, found_known, a_day):
    """Reasons why a search that answered may still be incomplete. An empty list means it looks whole.

    The papers are kept either way; the page names the field as "may be incomplete".
    memory     what the job remembers about this search: {"newest": day, "counts": {day: papers a day}}
    found_known  the known papers that came back (None when that check could not be made)
    a_day      papers a day over the span just searched (None when unknown)
    """
    reasons = []
    newest = (memory or {}).get('newest')
    if newest and days_between(newest, today) > 5:
        reasons.append('its newest paper is from %s, more than five days ago' % newest)
    known = [str(pmid) for pmid in settings_search.get('known_papers') or []]
    if known and found_known is not None:
        gone = [pmid for pmid in known if pmid not in set(found_known)]
        if len(gone) > -(-len(known) // 10):         # more than one in ten
            reasons.append('%d of its %d known papers did not come back (PubMed IDs %s)' % (len(gone), len(known), _say_ids(gone)))
    usual = usual_a_day(settings_search, memory)
    if usual and a_day is not None and (a_day < usual / 4.0 or a_day > usual * 4.0):
        reasons.append('it brought %.1f papers a day where about %.1f are usual' % (a_day, usual))
    return reasons


# ---------------------------------------------------------------------- fetching

def fetch_some(ctx, pmids):
    """Fetch records, 200 at a time. Returns (records, skipped, missing).

    skipped: book records, left out on purpose.  missing: IDs PubMed did not return. A reply that is a
    web page, cannot be read, or lacks more than one in ten of the papers asked for raises SourceError.
    """
    pmids = [str(pmid).strip() for pmid in pmids if str(pmid).strip().isdigit()]
    records, skipped, missing = [], [], []
    for start in range(0, len(pmids), BATCH):
        chunk = pmids[start:start + BATCH]
        body = ctx.net.get('pubmed', EUTILS + 'efetch.fcgi', {'db': 'pubmed', 'id': ','.join(chunk), 'retmode': 'xml'},
                           post=True, deadline=120)
        got, books = parse(body)
        have = set(record['pmid'] for record in got) | set(books)
        lost = [pmid for pmid in chunk if pmid not in have]
        if len(chunk) >= 3 and len(lost) > max(1, len(chunk) // 10):
            # One paper in ten may be missing (PubMed sometimes lists a record it cannot yet send).
            # More than that means the reply is wrong.
            raise SourceError('pubmed', 'PubMed returned only %d of %d papers asked for' % (len(chunk) - len(lost), len(chunk)))
        wanted = set(chunk)
        records.extend(record for record in got if record['pmid'] in wanted)
        skipped.extend(books)
        missing.extend(lost)
    return records, skipped, missing


def fetch(ctx, pmids):
    """Fetch records. Returns (records, skipped book records). Raises SourceError if any paper is missing."""
    records, skipped, missing = fetch_some(ctx, pmids)
    if missing:
        raise SourceError('pubmed', 'PubMed did not return these papers: %s' % _say_ids(missing))
    return records, skipped


def which_dois(ctx, dois, keep=None, known=None):
    """Ask PubMed which of these DOIs it holds. Returns {doi: PubMed ID} for the ones it has.

    50 DOIs a request. A DOI PubMed does not know earns a "phrase not found" warning; here that is the answer.
    If `keep` is a dict, the full record of each paper found is put into it under its DOI.
    `known` is (doi, PubMed ID) of a paper PubMed is known to hold. It is added to every request, and a
    reply without it is rejected: an empty reply must never be read as "PubMed has none of these".
    """
    held = {}
    dois = [norm_doi(doi) for doi in dois]
    dois = [doi for doi in dois if doi and '"' not in doi and doi.isascii()]
    proof = [norm_doi(known[0])] if known and known[0] and '"' not in known[0] else []
    for start in range(0, len(dois), ASK_DOIS):
        chunk = dois[start:start + ASK_DOIS]
        ids = search(ctx, ' OR '.join('"%s"[aid]' % doi for doi in chunk + proof))['ids']
        if proof:
            if str(known[1]) not in ids:
                raise SourceError('pubmed', 'PubMed did not find a paper it is known to hold, so its answer about the others cannot be trusted')
            ids = [pmid for pmid in ids if pmid != str(known[1])]
        if not ids:
            continue
        records, skipped, missing = fetch_some(ctx, ids[:BATCH])
        wanted = set(chunk)
        for record in records:
            if norm_doi(record.get('doi')) in wanted:
                held[norm_doi(record['doi'])] = record['pmid']
                if keep is not None:
                    keep[norm_doi(record['doi'])] = record
    return held


# ---------------------------------------------------------------------- reading the XML
# This parser was tested on 50,000 records. Change it with care, and run the tests afterwards.

def _text(node):
    if node is None:
        return ''
    return re.sub(r'\s+', ' ', ''.join(node.itertext())).strip()


TITLE_TAGS = ('i', 'b', 'u', 'sub', 'sup', 'em', 'strong')


def _title(node):
    """A title on one line. The seven inline tags the page may show are kept, so that 5-HT<sub>7</sub>
    stays a subscript; any other tag is dropped and its text stays. Text is never read as markup:
    a "<" that PubMed sent as text is still text here."""
    if node is None:
        return ''
    parts = []

    def walk(element, outermost):
        keep = not outermost and element.tag in TITLE_TAGS
        if keep:
            parts.append('<%s>' % element.tag)
        parts.append(element.text or '')
        for child in element:
            walk(child, False)
            parts.append(child.tail or '')
        if keep:
            parts.append('</%s>' % element.tag)

    walk(node, True)
    return re.sub(r'\s+', ' ', ''.join(parts)).strip()


_MONTHS = dict((name, number + 1) for number, name in enumerate(
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']))


def _date(node):
    """YYYY, YYYY-MM or YYYY-MM-DD from a PubMed date element, as text."""
    if node is None:
        return ''
    year = _text(node.find('Year'))
    if not year:
        medline = _text(node.find('MedlineDate'))
        match = re.search(r'(1[89]|20)\d\d', medline)
        return match.group(0) if match else ''
    month = _text(node.find('Month'))
    day = _text(node.find('Day'))
    if month and not month.isdigit():
        month = str(_MONTHS.get(month[:3].lower(), '')) or ''
    out = year
    if month:
        out += '-%02d' % int(month)
        if day and day.isdigit():
            out += '-%02d' % int(day)
    return out


def _record(node):
    """One <PubmedArticle> as a dict."""
    cit = node.find('MedlineCitation')
    art = cit.find('Article')
    rec = {'pmid': _text(cit.find('PMID'))}
    rec['title'] = _title(art.find('ArticleTitle'))
    vernacular = _text(art.find('VernacularTitle'))
    if vernacular:
        rec['vernacular_title'] = vernacular
    journal = art.find('Journal')
    rec['journal'] = _text(journal.find('ISOAbbreviation')) or _text(cit.find('MedlineJournalInfo/MedlineTA'))
    rec['journal_full'] = _text(journal.find('Title'))
    rec['issn'] = [_text(x) for x in journal.findall('ISSN')] + [_text(x) for x in cit.findall('MedlineJournalInfo/ISSNLinking')]
    issue = journal.find('JournalIssue')
    rec['volume'] = _text(issue.find('Volume')) if issue is not None else ''
    rec['issue'] = _text(issue.find('Issue')) if issue is not None else ''
    rec['pages'] = _text(art.find('Pagination/MedlinePgn'))
    rec['pubdate'] = _date(issue.find('PubDate')) if issue is not None else ''
    rec['epubdate'] = _date(art.find('ArticleDate'))
    authors = []
    for author in art.findall('AuthorList/Author'):
        last = _text(author.find('LastName'))
        collective = _text(author.find('CollectiveName'))
        if last:
            authors.append({'last': last, 'fore': _text(author.find('ForeName')), 'initials': _text(author.find('Initials'))})
        elif collective:
            # A group name can carry an email address or a postal address: keep the name only.
            authors.append({'collective': re.sub(r'\S+@\S+', '', collective).split('. Electronic address')[0].strip(' .,;')})
    rec['authors'] = authors
    sections = []
    for part in art.findall('Abstract/AbstractText'):
        sections.append({'label': part.get('Label') or '', 'text': _text(part)})
    rec['abstract'] = sections
    rec['abstract_copyright'] = _text(art.find('Abstract/CopyrightInformation'))
    rec['language'] = [_text(x) for x in art.findall('Language')]
    rec['pubtypes'] = [_text(x) for x in art.findall('PublicationTypeList/PublicationType')]
    rec['keywords'] = [_text(x) for x in cit.findall('KeywordList/Keyword')]
    rec['mesh'] = [_text(x.find('DescriptorName')) for x in cit.findall('MeshHeadingList/MeshHeading')]
    data = node.find('PubmedData')
    ids = {}
    dates = {}
    refs = []
    rec['status'] = ''
    if data is not None:
        for item in data.findall('ArticleIdList/ArticleId'):
            ids[item.get('IdType')] = _text(item)
        for item in data.findall('History/PubMedPubDate'):
            dates[item.get('PubStatus')] = _date(item)
        rec['status'] = _text(data.find('PublicationStatus'))
        for ref in data.findall('ReferenceList//Reference'):
            entry = {}
            for item in ref.findall('ArticleIdList/ArticleId'):
                entry[item.get('IdType')] = _text(item)
            if entry:
                refs.append(entry)
    rec['doi'] = (ids.get('doi') or '').lower()
    if not rec['doi']:
        for item in art.findall('ELocationID'):
            if item.get('EIdType') == 'doi':
                rec['doi'] = _text(item).lower()
    rec['pmc'] = ids.get('pmc', '')
    rec['entrez'] = dates.get('entrez', '')
    rec['history'] = dates
    rec['references'] = refs
    notices = []
    for item in cit.findall('CommentsCorrectionsList/CommentsCorrections'):
        notices.append({'type': item.get('RefType'), 'source': _text(item.find('RefSource')), 'pmid': _text(item.find('PMID'))})
    rec['notices'] = notices
    return rec


def parse(xml_bytes):
    """Read efetch XML. Returns (records, skipped): skipped lists the book records left out on purpose.

    A record that cannot be read is left out; the caller notices, because it compares the IDs it
    asked for with the IDs that came back.
    """
    if looks_like_page(xml_bytes):
        raise SourceError('pubmed', 'PubMed sent a web page instead of papers')
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        raise SourceError('pubmed', 'PubMed sent papers in a form that cannot be read')
    if root.tag != 'PubmedArticleSet':
        raise SourceError('pubmed', 'PubMed sent something other than a set of papers')
    records, skipped = [], []
    for node in root:
        if node.tag == 'PubmedBookArticle':
            skipped.append(_text(node.find('.//PMID')))
            continue
        if node.tag != 'PubmedArticle':
            continue
        try:
            record = _record(node)
        except Exception:       # one odd record must not cost the other 199
            continue
        if record.get('pmid'):
            records.append(record)
    return records, skipped


# ---------------------------------------------------------------------- a record as the job uses it

def is_day(text):
    return bool(re.match(r'^\d{4}-\d{2}-\d{2}$', text or ''))


def complete(record, found_by=None):
    """Add the fields every paper in the job has: id, source, found_by, created, online, preprint.

    created  the day PubMed first listed it (the History date marked "entrez")
    online   the day the paper went online: the electronic date, else the print date when it has a
             day, else created. A date later than created (an issue dated ahead) counts as created.
    """
    record['doi'] = norm_doi(record.get('doi'))
    record['id'] = record['doi'] or 'pmid:%s' % record.get('pmid', '')
    record['source'] = 'pubmed'
    if found_by is not None:
        record['found_by'] = list(found_by)
    record.setdefault('found_by', [])
    created = record.get('entrez') or ''
    record['created'] = created if is_day(created) else ''
    online = ''
    for candidate in (record.get('epubdate'), record.get('pubdate')):
        if is_day(candidate):
            online = candidate
            break
    if not online or (record['created'] and online > record['created']):
        online = record['created'] or online
    record['online'] = online
    record['preprint'] = 'Preprint' in (record.get('pubtypes') or [])
    return record
