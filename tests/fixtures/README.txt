What the tests of the daily job run on
======================================

Nothing in this folder is fetched when the tests run. No file here holds the text of a published
abstract: where an abstract was, there is invented text.

settings.json and reading.json
    A frozen copy of job/settings.json and job/reading.json: the two files as they were on the day
    the records and replies below were made. Every test that replays those records and replies
    runs with these copies, and with no learned line (there is no learned.json here). So those
    tests are about the code, and changing a search word, a pattern, a point, a quota or a classic
    in job/ cannot break them.
    Two things in settings.json are not as they were in job/settings.json: each search's usual
    weekly count is that of the small sample, and Europe PMC's usual count is left out.
    Four tests read the files in job/ as they are today. tests/test_live_settings.py replays the
    saved December with job/settings.json, job/reading.json and job/learned.json and checks what
    must hold for any sensible settings. The class SearchWords in tests/test_traps.py checks that
    words with two meanings stay off the always-card list. One check at the end of
    tests/test_extras.py reads the addresses of the preprint servers. One check in
    tests/test_rules.py runs the job on an empty folder, which then uses the files in job/. If
    one of these fails while the rest pass, look in job/settings.json, not in the code.
    Do not change settings.json here to follow job/settings.json. A saved reply answers one exact
    request, and these settings shape the requests and decide which papers get a card (the job
    asks for the reference list of every card). Change it only when the job itself needs a setting
    that this copy lacks, and then save new replies, as the last paragraph says.

records.jsonl
    About 260 real PubMed records, one JSON object a line, as the job holds them after reading
    PubMed's XML (plus "found_by": the searches that found each one). Used by
    `python3 job/refresh.py --replay tests/fixtures/records.jsonl --from DAY --to DAY`.
    240 of them are what PubMed listed from 1 to 27 December 2026: every trap of that month, every
    paper that stood at or above a card bar or a list bar in a replay of the real month (so the bars
    of this sample are the bars of the real month), and a spread from every search. The rest are
    traps from other days: preprints with their published versions, and a few older classics.
    Titles, authors, journals, dates, IDs and notices are PubMed's. Each abstract is invented text
    with the same sections. For most records it keeps only the words that the scoring patterns look
    for (the first two of each), between filler sentences. For the traps it is written out by hand,
    in other words than the source, keeping the numbers and the words that make the record a trap.
    One sentence of one abstract is kept word for word (PubMed ID 43186420, the null result).
    Reference lists keep only the classics and the papers of this file. A group author's name that
    carried an email address carries an invented one (at example.org), so that the rule which drops
    it can be tested. Three records were found by no search ("found_by": []): they are here because
    a careless word rule would have carded them.

replies/
    Saved replies for `python3 job/refresh.py --fixtures tests/fixtures/replies`.
    index.json maps each request to the file with its reply (job/lib/net.py explains the names).
    asked.json says which file is which, for the tests: the reply that the run which fails half way
    must not get, the reply with the records that are hard to read, the empty replies.
    The requests were shaped by settings.json above: its searches, its overlap, its addresses.
    The replies were not recorded from the real services. They come from a stand-in that knows
    only the records of records.jsonl, a few real Crossref records (two papers that PubMed does not
    hold, two conference supplements of 388 and 635 abstracts, what the watched journals registered
    from 19 to 24 December 2026, three reference lists) and the saved replies of the preprint
    servers and the trial registry in ../extras. It answers as the real service answers when it has
    nothing: an empty list, never an error. In this small world a paper counts as "not in PubMed"
    when records.jsonl does not hold it.
    They answer these runs, all starting from a replay of 1 to 22 December 2026:
    a run on 24 December; the same run with each source and each single search broken in turn; a
    second run that day; a run after 4, 30 and 300 days without one; and a run in which PubMed
    lists the new papers but does not send them, with the run that repairs it.
    error-page.html and the empty-*.json and empty-*.xml files are what `--break NAME=errorpage`
    and `--break NAME=empty` send: a web page as a normal reply, and a well-formed reply with
    nothing in it.

If the job changes what it asks (a new address, another way of asking), runs on the saved replies
fail with "no saved reply for this request". Save new replies then: run the job once against the
real services with `--record FOLDER` (it replaces abstracts as it saves), put the settings and the
reading index it ran with here as settings.json and reading.json, and set the days in tests/run.py
(DAY_NOW and the lines around it) to the days of that run.

extras/ and upkeep/ belong to tests/test_extras.py and tests/test_upkeep.py.
