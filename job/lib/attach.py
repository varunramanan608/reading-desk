"""Tie a new paper to the classics and the open questions through its reference list.

    attach(line, cited_dois, cited_pmids, reading) -> {"on": [...], "cl": [...], "qs": [...]}

"cl"  the PubMed IDs of every classic the paper cites.
"on"  up to two of them for the card's "Builds on" line: the two whose titles share most
      words with the paper's own title. Short and common words do not count.
"qs"  the questions the paper bears on: it cites two of a question's papers, or one of
      them and the question's phrase is in its title or abstract.
Everything comes from job/reading.json and the reference list. No network, no judgement.
"""
import re

try:
    from . import score as _score
except ImportError:      # the modules are also used straight from this folder
    import score as _score

# Words too common in titles to say that two papers are about the same thing.
COMMON = frozenset('''
about after against among analysis approach associated association based before between beyond case cases
clinical controlled data during effect effects evidence from have human humans into model models multiple
novel outcome outcomes over patient patients randomised randomized report results review role series study
studies than that their these this through toward towards treatment trial trials under using versus what
when which with within without
'''.split())


def norm_doi(doi):
    doi = (doi or '').strip().lower()
    doi = re.sub(r'^(?:https?://)?(?:dx\.)?doi\.org/', '', doi)
    doi = re.sub(r'^doi:\s*', '', doi)
    return re.sub('[\u2010-\u2015\u2212]', '-', doi)


def title_words(title):
    """The words of a title that carry its subject: four letters or more, not common, plural s dropped."""
    words = set()
    for word in re.findall(r'[a-z0-9]+', _score.clean(title).lower()):
        if len(word) < 4 or word in COMMON:
            continue
        if word.endswith('s') and not word.endswith('ss') and len(word) > 4:
            word = word[:-1]
        if word not in COMMON:
            words.add(word)
    return words


def _phrase_found(phrase, texts):
    if not phrase:
        return False
    try:
        pattern = re.compile(phrase, re.I)
    except re.error:
        return False      # a broken phrase in the reading list must not stop the job
    return any(text and pattern.search(text) for text in texts)


def attach(line, cited_dois, cited_pmids, reading):
    """What a paper builds on and which questions it bears on.

    line         the paper's log line (title in "t"); a full record with "title" and "abstract" works too
    cited_dois   the DOIs in its reference list
    cited_pmids  the PubMed IDs in its reference list, when the source gives them
    reading      the content of job/reading.json
    """
    dois = set(norm_doi(d) for d in cited_dois or [] if d)
    pmids = set(str(p).strip() for p in cited_pmids or [] if p)
    own_pmid = str(line.get('pmid') or '')
    own_doi = norm_doi(line.get('doi') or line.get('id') or '')
    title = line.get('t') or line.get('title') or ''
    abstract = _score.abstract_of(line)

    cited, doi_of = [], {}
    for work in reading.get('classics') or []:
        pmid, doi = str(work.get('pmid') or ''), norm_doi(work.get('doi'))
        if doi:
            doi_of[pmid] = doi
        if (pmid and pmid == own_pmid) or (doi and doi == own_doi):
            continue      # the paper is this classic: it does not build on itself
        if (pmid and pmid in pmids) or (doi and doi in dois):
            cited.append(work)

    own_words = title_words(title)
    ranked = sorted(range(len(cited)), key=lambda i: (-len(own_words & title_words(cited[i].get('t') or '')),
                                                      not cited[i].get('weekly'), i))
    on = [{'pmid': str(cited[i]['pmid']), 'label': cited[i].get('label') or ''} for i in ranked[:2]]

    qs = []
    for question in reading.get('questions') or []:
        count = 0
        for pmid in question.get('pmids') or []:
            pmid = str(pmid)
            if pmid == own_pmid:
                continue
            if pmid in pmids or (doi_of.get(pmid) and doi_of[pmid] in dois):
                count += 1
        if count >= 2 or (count == 1 and _phrase_found(question.get('phrase'), (_score.clean(title), abstract))):
            qs.append(question['id'])
    return {'on': on, 'cl': [str(work['pmid']) for work in cited], 'qs': qs}
