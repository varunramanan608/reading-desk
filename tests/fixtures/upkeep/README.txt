Saved replies for tests/test_upkeep.py, taken from PubMed and Crossref on 30 December 2026.

esearch_serious.json       the weekly check for three classics and the known retraction (PubMed ID 16541076)
esearch_errata.json        the same papers, asked for corrections
esearch_word_dropped.json  the same, with a search word PubMed does not know: it drops the word and says so
                           only in "errorlist"
esearch_dois.json          three DOIs looked up at once; the one PubMed does not hold is named in "warninglist"
efetch_notices.xml         three records cut down to what the tests read. Their abstracts are replaced by
                           invented text: no abstract is kept in this repository.
crossref_journal_list.json four items of one journal, as Crossref lists them
