#!/usr/bin/env python3
"""Known days: real records that break naive code, each one a test.

    python3 tests/test_traps.py        (or: python3 tests/run.py traps)

Every paper here is real: its title, authors, journal, dates and IDs are PubMed's. Its abstract is
invented text that keeps what makes the record a trap (the numbers, the trap words, the section
labels). The job runs as a separate program on saved records and saved replies; nothing here uses
the network. The runs use the frozen settings in tests/fixtures/ (the settings the records and
replies were saved with), so a change to job/settings.json cannot break them. Four runs are made
once, then every test reads their data files:

    december     the saved records of 1 to 27 December 2026, replayed
    long story   the same file from January 2025 on, so that preprints meet their published versions
    old papers   two classics on the days PubMed listed them (2006 and 2014)
    live day     a normal run on 24 December 2026, answered from tests/fixtures/replies

Which test covers which trap:

    always shown         AlwaysShown         PMID 43234192 (by 24 Dec), 43154659 (by 9 Dec, also when
                                             its preprint 42326824 had the card in June)
    never a card         NeverCarded         43234825, 43224322, 43109324, 43228621, 43118762
    one paper, one card  OneCard             42326824+43154659, 42064946+43033174, 41889898+42970675,
                                             42619925+43060003, 43103436+43103437
    card facts           CardFacts           43154659, 43167279, 43147129, 43171285, 43178844, 43240427,
                                             43186420, 37329519, 26303665, 10551504, 43227559, 43250188
    display              Display             43186734 (subscript; and 43148807, a superscript, which the
                                             list of traps does not name), 43219637 (MathML), 39814019
                                             (an email address in a group's name), 43231818 (TeX); the
                                             Crossref title with line breaks (42695707) is in test_parse.py
    retracted            Retracted           16541076, 25054836
    reference lists      ReferenceLists      43231693 (no list yet), 43234192 (cites five classics)
    search words         SearchWords         ECoG and ECOG, DBS as dried blood spot, OCD as two other
                                             things, "itch" in "switch", TACS and VTA. These read
                                             job/settings.json as it is today: a word with two meanings
                                             is a matter of the patterns themselves, not of the code
    not in PubMed        NotInPubMed         10.1038/s44220-026-00725-2, 10.1038/s44220-026-00758-7
    meeting abstracts    MeetingAbstracts    two conference supplements (388 and 635 items)
    records              Records             43222470 (a book record), 43122220 (two dates, ten years apart)
    numbers              Numbers             43103436, 37414064 (middle dots); see also test_numbers.py
    not a protocol       NotAProtocol        42389422, 41491448

In the card facts a blank is right and a wrong fact is a fault, so those tests pass when a slot is
left empty and fail when it says the wrong thing.

One paper, one card, over time (the rule that 42326824 and 43154659 test): a published version joins
the card its preprint had. Only when that card is at least "card_again_after_days" old (settings,
under "preprints"; 30 days) and the published version earns a card itself does the card move to the
published version, which then lists the preprint under "also". tests/test_rules.py tests the same
rule on invented papers, with the setting at 30 and at 0.
"""
import concurrent.futures
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402  tests/run.py: the shared helpers

desk.use_job_code()

WORLD = {}          # name -> what one run left behind
ROOTS = []


def _december():
    root = desk.make_root()
    ROOTS.append(root)
    done = desk.replay(root, desk.WINDOW_FIRST, desk.WINDOW_LAST)
    return {'done': done, 'log': desk.Log(root) if done.code == 0 else None}


def _long_story():
    root = desk.make_root()
    ROOTS.append(root)
    done = desk.replay(root, '2025-01-01', desk.WINDOW_LAST)
    return {'done': done, 'log': desk.Log(root) if done.code == 0 else None}


def _old_papers():
    root = desk.make_root()
    ROOTS.append(root)
    done = desk.replay(root, '2006-03-17', '2006-03-17')
    if done.code == 0:
        done = desk.replay(root, '2014-07-24', '2014-07-24')
    return {'done': done, 'log': desk.Log(root) if done.code == 0 else None}


def _live_day():
    if not desk.have_replies():
        return {'done': None, 'log': None}
    root = desk.base_root()
    ROOTS.append(root)
    done = desk.run_saved(root, desk.DAY_NOW)
    return {'done': done, 'log': desk.Log(root), 'status': desk.status(root), 'living': desk.living(root),
            'state': desk.read_json(os.path.join(root, 'job', 'state.json')) if done.code in (0, 1) else {}}


def setUpModule():
    if not desk.have_fixtures():
        return
    makers = {'december': _december, 'long story': _long_story, 'old papers': _old_papers, 'live day': _live_day}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = dict((name, pool.submit(maker)) for name, maker in makers.items())
        for name, future in futures.items():
            try:
                WORLD[name] = future.result()
            except Exception as error:                     # the tests that need this run will say so
                WORLD[name] = {'done': None, 'log': None, 'error': str(error)}


def tearDownModule():
    desk.remove(*ROOTS)


class Trap(unittest.TestCase):
    """What every class below shares: getting at a run, and at one paper in it."""
    longMessage = False

    def run_of(self, name):
        if not desk.have_fixtures():
            self.skipTest('tests/fixtures/records.jsonl or job/refresh.py is not here')
        world = WORLD.get(name) or {}
        if name == 'live day' and not desk.have_replies():
            self.skipTest('tests/fixtures/replies is not here')
        if world.get('error'):
            self.fail('The run "%s" could not be made: %s' % (name, world['error']))
        done = world.get('done')
        if done is None or world.get('log') is None or done.code not in (0,):
            self.fail('The run "%s" did not end well (exit status %s). The end of what the job printed:\n%s'
                      % (name, done.code if done else 'none', done.tail() if done else ''))
        if 'no saved reply' in done.out:
            self.fail('The run "%s" asked for something that tests/fixtures/replies does not hold, so the saved '
                      'replies no longer match the job. The job said:\n%s'
                      % (name, '\n'.join(row for row in done.out.split('\n') if 'no saved reply' in row or 'FAILED' in row)[:900]))
        return world

    def paper(self, name, pmid_or_doi):
        log = self.run_of(name)['log']
        line = log.find(pmid_or_doi)
        if line is None:
            self.fail('%s is not in the log of the run "%s" at all, so nothing can be said about it.' % (pmid_or_doi, name))
        return log, line

    def record(self, pmid):
        if not desk.have_fixtures():
            self.skipTest('tests/fixtures/records.jsonl is not here')
        from lib import pubmed
        for record in desk.saved_records():
            if record['pmid'] == pmid:
                return pubmed.complete(record)
        self.fail('PubMed ID %s is not among the saved records.' % pmid)

    def facts_of(self, pmid):
        from lib import facts
        record = self.record(pmid)
        found = facts.card_facts(record)
        return record, list(found.get('facts') or []), found.get('q'), found.get('flag')


# ------------------------------------------------------------------------------------------ always shown

class AlwaysShown(Trap):

    def shown_by(self, name, pmid, last_day, what):
        log, line = self.paper(name, pmid)
        card = log.card_of(line)
        self.assertIsNotNone(card, '%s (PubMed ID %s) has no card. The job says: %s' % (what, pmid, line.get('why')))
        self.assertLessEqual(card['day'], last_day, '%s (PubMed ID %s) got its card on %s, later than %s.'
                             % (what, pmid, card['day'], last_day))
        return card

    def test_capsulotomy_for_ocd(self):
        """Always shown: laser capsulotomy for OCD, 47 patients (43234192), by 24 December"""
        self.shown_by('december', '43234192', '2026-12-24', 'The capsulotomy series')

    def test_dbs_after_failed_capsulotomy(self):
        """Always shown: DBS after failed capsulotomy, three patients (43154659), by 9 December"""
        self.shown_by('december', '43154659', '2026-12-09', 'The paper on DBS after failed capsulotomy')

    def test_dbs_after_failed_capsulotomy_when_its_preprint_had_the_card(self):
        """Always shown: the same paper is shown again as published by 9 December, 169 days after its preprint's card"""
        card = self.shown_by('long story', '43154659', '2026-12-09', 'The paper on DBS after failed capsulotomy')
        log, published = self.paper('long story', '43154659')
        self.assertEqual(card['id'], published['id'], 'Its medRxiv preprint (PubMed ID 42326824) had a card on %s, and that is the '
                         'only card. A card that old moves to the published version, so that the paper is shown once more as '
                         'published (settings: "preprints" > "card_again_after_days").' % card['day'])
        self.assertIn('published version is shown again', published.get('why', ''),
                      'The "why" does not say that this paper was shown before as a preprint: %s' % published.get('why'))

    def test_capsulotomy_for_ocd_in_a_normal_run(self):
        """Always shown: the same capsulotomy paper gets its card in a normal run on 24 December"""
        card = self.shown_by('live day', '43234192', '2026-12-24', 'The capsulotomy series')
        self.assertEqual(card['card'], 'focus', 'Its card is filed under "%s", not under the focus.' % card['card'])


# ------------------------------------------------------------------------------------------ never a card

class NeverCarded(Trap):

    def no_card(self, name, pmid, what, reason=None):
        log, line = self.paper(name, pmid)
        self.assertIsNone(log.card_of(line), '%s (PubMed ID %s) got a card under "%s". The job says: %s'
                          % (what, pmid, line.get('card'), line.get('why')))
        if reason:
            self.assertEqual(line.get('x'), reason, '%s (PubMed ID %s) should be marked "%s"; it is marked "%s".'
                             % (what, pmid, reason, line.get('x')))

    def test_reinforcement_learning_for_radiology_reports(self):
        """Never a card: reinforcement learning, but for writing radiology reports (43234825)"""
        self.no_card('december', '43234825', 'The paper on radiology reports')

    def test_closed_loop_for_childrens_teeth(self):
        """Never a card: closed-loop, but for children's teeth (43224322)"""
        self.no_card('december', '43224322', 'The paper on caries in children')

    def test_bibliometric_analysis(self):
        """Never a card: a bibliometric analysis of brain stimulation in addiction (43109324)"""
        self.no_card('long story', '43109324', 'The bibliometric analysis', 'bibliometric')

    def test_closed_loop_opioid_dosing(self):
        """Never a card: closed-loop and opioid, but anaesthetic dosing (43228621)"""
        self.no_card('december', '43228621', 'The paper on fentanyl dosing')

    def test_corrigendum(self):
        """Never a card: a corrigendum (43118762)"""
        self.no_card('december', '43118762', 'The corrigendum', 'correction')


# ------------------------------------------------------------------------------------------ one paper, one card

class OneCard(Trap):

    def one_card(self, first, second, what):
        log, a = self.paper('long story', first)
        log, b = self.paper('long story', second)
        own = [line for line in (a, b) if line.get('card') and not line.get('merged_into')]
        self.assertLess(len(own), 2, '%s: both records have a card of their own (PubMed IDs %s and %s).' % (what, first, second))
        joined = (a.get('merged_into') == b['id'] or b.get('merged_into') == a['id']
                  or b['id'] in [item.get('id') for item in a.get('also') or []]
                  or a['id'] in [item.get('id') for item in b.get('also') or []])
        self.assertTrue(joined, '%s: the two records (PubMed IDs %s and %s) are not joined. Each stands alone in the log.'
                        % (what, first, second))
        return a, b, own

    def test_medrxiv_preprint_and_published(self):
        """One card: a medRxiv preprint and its published version (42326824, 43154659)"""
        preprint, published, own = self.one_card('42326824', '43154659', 'Preprint and published version')
        self.assertEqual(len(own), 1, 'Neither the preprint nor the published version has a card, though the title is always shown.')
        # The preprint had its card on 22 June 2026 and the published version came on 8 December: more
        # than "card_again_after_days", so the card has moved and the preprint is listed with it.
        self.assertEqual(own[0]['id'], published['id'], 'The card is still with the preprint of June; after %d days it belongs '
                         'to the published version.' % desk.days_apart(preprint['day'], published['day']))
        self.assertEqual(preprint.get('merged_into'), published['id'], 'The preprint is not joined to its published version.')
        self.assertIn(('42326824', 'preprint'), [(item.get('pmid'), item.get('kind')) for item in published.get('also') or []],
                      'The card of the published version does not list its preprint under "also".')

    def test_titles_that_differ_slightly(self):
        """One card: preprint and published version whose titles differ slightly (42064946, 43033174)"""
        self.one_card('42064946', '43033174', 'Preprint and published version with slightly different titles')

    def test_biorxiv_preprint_and_published(self):
        """One card: a bioRxiv preprint and its published version (41889898, 42970675)"""
        self.one_card('41889898', '42970675', 'Preprint and published version')

    def test_same_study_on_two_preprint_servers(self):
        """One card: the same study on two preprint servers, titles one word apart (42619925, 43060003)"""
        self.one_card('42619925', '43060003', 'One study on two preprint servers')

    def test_trial_and_its_commentary(self):
        """One card: a trial and the commentary on it, same journal and issue (43103436, 43103437)"""
        a, b, own = self.one_card('43103436', '43103437', 'Trial and commentary')
        self.assertIsNone(b.get('card'), 'The commentary (PubMed ID 43103437) has the card; it belongs to the trial.')
        self.assertIn('43103437', [item.get('pmid') for item in a.get('also') or []],
                      'The card of the trial does not list the commentary under "also".')


# ------------------------------------------------------------------------------------------ card facts

PEOPLE = re.compile(r'(?<![\d.,/])(\d[\d,]*)\s+(?:[a-z-]+\s+)?(?:patients?|participants?|people|persons?|subjects?|individuals?|'
                    r'adults?|women|men|children|volunteers|cases)\b', re.I)
TRIAL_WORDS = re.compile(r'randomi[sz]ed|sham|placebo', re.I)


def counts_of_people(facts):
    return [int(number.replace(',', '')) for fact in facts for number in PEOPLE.findall(fact)]


class CardFacts(Trap):
    """A blank slot passes. A wrong one fails."""

    def quote_is_from_the_abstract(self, record, quote):
        if not quote:
            return
        sections = [section['text'] for section in record['abstract']]
        self.assertTrue(any(quote['s'] in text for text in sections),
                        'The sentence shown is not in the abstract word for word: "%s"' % quote['s'])
        self.assertIn(quote.get('k'), ('Result', 'Authors conclude'), 'The sentence is labelled "%s".' % quote.get('k'))

    def people(self, facts, allowed, pmid, why):
        wrong = [number for number in counts_of_people(facts) if number not in allowed]
        self.assertEqual(wrong, [], 'PubMed ID %s: the facts line says %s, which counts %s as the people studied. %s'
                         % (pmid, facts, wrong, why))

    def no_trial_words(self, facts, pmid, why):
        wrong = [fact for fact in facts if TRIAL_WORDS.search(fact)]
        self.assertEqual(wrong, [], 'PubMed ID %s: the facts line says "%s". %s' % (pmid, '; '.join(wrong), why))

    def test_three_patients_and_vta(self):
        """Card facts: 3 patients had both operations; VTA is "volume of tissue activated" (43154659)"""
        record, facts, quote, flag = self.facts_of('43154659')
        self.people(facts, [3], '43154659', 'Three patients had both operations; the 12 are a comparison group.')
        self.assertFalse([fact for fact in facts if 'tegmental' in fact.lower()],
                         'The facts line names the ventral tegmental area (%s). In this abstract VTA means volume of tissue activated.' % facts)
        self.quote_is_from_the_abstract(record, quote)

    def test_viewpoint_that_mentions_trials(self):
        """Card facts: a viewpoint that mentions other people's randomised trials (43167279)"""
        record, facts, quote, flag = self.facts_of('43167279')
        self.no_trial_words(facts, '43167279', 'It is a viewpoint; the randomised trials it mentions are other people\'s.')
        self.people(facts, [], '43167279', 'A viewpoint has no participants.')
        self.quote_is_from_the_abstract(record, quote)

    def test_one_woman_with_randomised_stimulation(self):
        """Card facts: one woman, with randomised, blinded stimulation, is a single case (43147129)"""
        record, facts, quote, flag = self.facts_of('43147129')
        self.no_trial_words(facts, '43147129', 'It is one patient; only the order of stimulation was randomised.')
        self.people(facts, [1], '43147129', 'One woman was studied; 13 is the number of electrodes and 77 her age.')
        self.assertIn(flag, (None, 'Single case'), 'Its flag is "%s".' % flag)
        self.quote_is_from_the_abstract(record, quote)

    def test_23_analysed_of_27_operated(self):
        """Card facts: 23 analysed, 27 operated, arms of 16 and 7: a retrospective series of 23 (43171285)"""
        record, facts, quote, flag = self.facts_of('43171285')
        self.people(facts, [23], '43171285', '23 were analysed; 27 had the operation; 16 and 7 are the two arms.')
        self.no_trial_words(facts, '43171285', 'The abstract calls the cohort nonrandomized.')
        self.assertFalse([fact for fact in facts if re.search(r'\bcohort\b', fact, re.I)],
                         'The bare word "cohort" is printed in the facts line: %s' % facts)
        self.quote_is_from_the_abstract(record, quote)

    def test_case_report_of_one_woman(self):
        """Card facts: a case report of one woman is a single case (43178844)"""
        record, facts, quote, flag = self.facts_of('43178844')
        self.no_trial_words(facts, '43178844', 'It is a case report of one woman.')
        self.people(facts, [1], '43178844', 'One woman was treated.')
        self.assertIn(flag, (None, 'Single case'), 'Its flag is "%s".' % flag)
        self.quote_is_from_the_abstract(record, quote)

    def test_reference_dataset_is_not_the_sample(self):
        """Card facts: 391 is a reference dataset; the treated groups are 19, 22 and 19 (43240427)"""
        record, facts, quote, flag = self.facts_of('43240427')
        self.assertFalse([fact for fact in facts if '391' in fact],
                         'The facts line shows 391 (%s). That is the size of a reference dataset, not of the study.' % facts)
        self.quote_is_from_the_abstract(record, quote)

    def test_null_result_is_shown_as_one(self):
        """Card facts: 32 patients, randomised and sham-controlled, and the null result quoted as it is (43186420)"""
        record, facts, quote, flag = self.facts_of('43186420')
        self.people(facts, [32], '43186420', 'Thirty-two patients were randomised; 16 is one arm.')
        design = [fact for fact in facts if TRIAL_WORDS.search(fact) or re.search(r'open|series|case|cohort', fact, re.I)]
        if design:
            self.assertTrue(re.search(r'randomi[sz]ed', design[0], re.I) and re.search(r'sham', design[0], re.I),
                            'The design is shown as "%s"; the trial was randomised and sham-controlled.' % design[0])
        wanted = 'Active stimulation was not superior to sham on Y-BOCS at day 28 (adjusted difference 0.07; 95% CI -2.58 to 2.71; p = 0.96).'
        if quote:
            self.assertEqual((quote.get('k'), desk.normal(quote.get('s'))), ('Result', wanted),
                             'The main result is a null result and must be shown as one. Shown instead: %s' % quote)

    def test_open_label_study_that_mentions_a_trial(self):
        """Card facts: an open-label study of four that mentions a randomised trial in its conclusion (37329519)"""
        record, facts, quote, flag = self.facts_of('37329519')
        self.no_trial_words(facts, '37329519', 'The study was open-label with one arm; the randomised, sham-controlled trial '
                            'in its last sentence is a later one that is only being started.')
        self.people(facts, [4], '37329519', 'Four participants were enrolled.')
        self.quote_is_from_the_abstract(record, quote)

    def test_blinded_crossover_without_a_trial_label(self):
        """Card facts: a blinded crossover in 17 of 24, which PubMed does not label as a trial (26303665)"""
        record, facts, quote, flag = self.facts_of('26303665')
        self.people(facts, [24, 17], '26303665', '24 patients were followed; 17 took part in the blinded crossover; 18 is a later visit.')
        wrong = [fact for fact in facts if re.search(r'randomi[sz]ed', fact, re.I)]
        self.assertEqual(wrong, [], 'The facts line says "%s"; the abstract says blinded crossover and nothing of randomising.' % '; '.join(wrong))
        self.quote_is_from_the_abstract(record, quote)

    def test_letter_that_pubmed_labels_a_randomised_trial(self):
        """Card facts: four patients in a letter, though PubMed labels it a randomised trial (10551504)"""
        record, facts, quote, flag = self.facts_of('10551504')
        self.no_trial_words(facts, '10551504', 'It is a letter about four patients; PubMed\'s label is wrong.')
        self.people(facts, [4], '10551504', 'Four patients were treated.')
        self.quote_is_from_the_abstract(record, quote)

    def test_letter_without_abstract(self):
        """Card facts: a letter with no abstract shows no sentence, and still gets its card (43227559)"""
        record, facts, quote, flag = self.facts_of('43227559')
        self.assertIsNone(quote, 'A sentence is shown for a paper that has no abstract: %s' % quote)
        self.people(facts, [], '43227559', 'A letter without an abstract states no number.')
        self.no_trial_words(facts, '43227559', 'It is a letter.')
        log, line = self.paper('december', '43227559')
        self.assertIsNotNone(log.card_of(line), 'The letter has no card. It deserves one: %s' % line.get('why'))

    def test_tissue_fractions_are_not_people(self):
        """Card facts: 72 tissue fractions from 24 people are not 72 participants (43250188)"""
        record, facts, quote, flag = self.facts_of('43250188')
        self.assertFalse([fact for fact in facts if re.search(r'\b72\b', fact)],
                         'The facts line shows 72 (%s). Those are tissue fractions; they came from 24 people.' % facts)
        self.quote_is_from_the_abstract(record, quote)


# ------------------------------------------------------------------------------------------ display

class Display(Trap):

    def test_subscript_in_a_title(self):
        """Display: a title with a subscript keeps it all the way to the data file (43186734)"""
        log, line = self.paper('december', '43186734')
        self.assertIn('5-HT<sub>7</sub>', line['t'], 'The data file gives the title as "%s": the subscript is gone.' % line['t'])

    def test_superscript_in_a_title(self):
        """Display: a title with a superscript keeps it too (43148807)"""
        log, line = self.paper('december', '43148807')
        self.assertIn('<sup>13</sup>C', line['t'], 'The data file gives the title as "%s": the superscript is gone.' % line['t'])

    def test_email_in_a_group_name(self):
        """Display: an email address in a group author's name never reaches a data file (39814019)"""
        record = self.record('39814019')
        self.assertIn('@', record['authors'][0].get('collective', ''),
                      'The saved record no longer carries an address in the group\'s name, so this test proves nothing.')
        log, line = self.paper('long story', '39814019')
        self.assertEqual(line['fa'], 'Major Depressive Disorder Working Group of the Psychiatric Genomics Consortium')
        text = log.text()
        self.assertNotIn('example.org', text, 'The (invented) address from the group\'s name is in a data file.')
        self.assertNotIn('Electronic address', text, 'The words "Electronic address" from the group\'s name are in a data file.')

    def test_mathml_in_an_abstract(self):
        """Display: MathML inside an abstract never reaches a data file (43219637)"""
        record, facts, quote, flag = self.facts_of('43219637')
        self.assertFalse(quote and re.search(r'<|mml:', quote['s']), 'The sentence shown holds markup: %s' % quote)
        text = self.run_of('december')['log'].text()
        self.assertNotIn('mml:', text, 'MathML is in a data file.')

    def test_tex_is_never_quoted(self):
        """Display: a sentence with raw TeX is never quoted (43231818)"""
        record, facts, quote, flag = self.facts_of('43231818')
        self.assertTrue(any('$' in section['text'] for section in record['abstract']),
                        'The saved record no longer holds TeX, so this test proves nothing.')
        self.assertFalse(quote and re.search(r'\$|\\times|\\[a-z]+\{', quote['s']), 'A sentence with TeX is quoted: %s' % quote)
        log, line = self.paper('december', '43231818')
        shown = (line.get('q') or {}).get('s', '')
        self.assertNotRegex(shown, r'\$|\\times', 'The card of 43231818 quotes a sentence with TeX: %s' % shown)


# ------------------------------------------------------------------------------------------ retracted

class Retracted(Trap):

    def test_retracted_and_the_title_does_not_say_so(self):
        """Retracted: a retracted paper is flagged though its title does not say so (16541076)"""
        log, line = self.paper('old papers', '16541076')
        self.assertRegex(line.get('flag') or '', r'(?i)retract', 'Its line carries the flag "%s", not "Retracted".' % line.get('flag'))
        self.assertIsNone(line.get('q'), 'A sentence from the abstract of a retracted paper is quoted: %s' % line.get('q'))

    def test_retracted_and_replaced(self):
        """Retracted: a paper that was retracted and replaced is flagged, and its old abstract is never quoted (25054836)"""
        log, line = self.paper('old papers', '25054836')
        self.assertRegex(line.get('flag') or '', r'(?i)replac|retract|republish',
                         'Its line carries the flag "%s". PubMed says it was retracted and republished.' % line.get('flag'))
        self.assertIsNone(line.get('q'), 'PubMed still shows the abstract as first published, with the old result. '
                          'A sentence from it is quoted: %s' % line.get('q'))
        record, facts, quote, flag = self.facts_of('25054836')
        self.assertIsNone(quote, 'card_facts quotes the old abstract of a replaced paper: %s' % quote)


# ------------------------------------------------------------------------------------------ reference lists

FIVE_CLASSICS = ['25054836', '24444853', '39187171', '29358360', '37730990']


class ReferenceLists(Trap):

    def test_cites_five_classics(self):
        """Reference lists: the capsulotomy paper cites five of the classics (43234192)"""
        log, line = self.paper('live day', '43234192')
        cited = line.get('cl')
        self.assertIsNotNone(cited, 'Its line has no "cl": its reference list was never read.')
        missing = [pmid for pmid in FIVE_CLASSICS if pmid not in cited]
        self.assertEqual(missing, [], 'Its reference list holds these classics, but the line does not name them: %s (it names %s).'
                         % (', '.join(missing), ', '.join(cited) or 'none'))
        builds_on = [item.get('pmid') for item in line.get('on') or []]
        self.assertTrue(0 < len(builds_on) <= 2 and set(builds_on) <= set(cited),
                        '"Builds on" should name one or two of the classics it cites; it names %s.' % builds_on)

    def test_no_list_yet_is_not_an_empty_list(self):
        """Reference lists: no list at Crossref yet does not mean "cites nothing" (43231693)"""
        world = self.run_of('live day')
        log, line = self.paper('live day', '43231693')
        self.assertNotIn('cl', line, 'Crossref has no reference list for this paper yet, but its line says "cl": %s, '
                         'as if its list had been read.' % line.get('cl'))
        memory = desk.json.dumps(world['state'])
        self.assertIn(line['id'], memory, 'The job does not remember (in job/state.json) to ask again for the reference list of %s.' % line['id'])


# ------------------------------------------------------------------------------------------ search words

class SearchWords(Trap):
    """Words that mean two things. These titles are invented; the rules are job/settings.json as it is today."""

    def scorer(self):
        if not os.path.isfile(os.path.join(desk.ROOT, 'job', 'settings.json')):
            self.skipTest('job/settings.json is not here')
        from lib import score
        return score.Scorer(desk.read_json(os.path.join(desk.ROOT, 'job', 'settings.json')), None)

    def paper_with(self, title):
        return {'title': title, 'abstract': [], 'pubtypes': ['Journal Article'], 'language': ['eng'], 'found_by': ['neuromod'],
                'journal': 'J Invented Stud', 'issn': [], 'keywords': [], 'mesh': [], 'created': '2026-12-20'}

    def not_always(self, title, why):
        scorer = self.scorer()
        paper = self.paper_with(title)
        self.assertFalse(scorer.must_card(paper), 'The title "%s" is on the always-show list. %s' % (title, why))
        return scorer, paper

    def test_ecog_the_cancer_score(self):
        """Search words: ECOG is also a cancer score"""
        self.not_always('ECOG performance status and depression in patients receiving chemotherapy',
                        'Here ECOG is the performance score used in cancer trials, not electrocorticography.')

    def test_dbs_dried_blood_spot(self):
        """Search words: DBS also means dried blood spot"""
        scorer, paper = self.not_always('Dried blood spot (DBS) sampling to monitor antidepressant levels in depression',
                                        'Here DBS means dried blood spot.')
        self.assertTrue(scorer.excluded(paper), 'A dried-blood-spot paper is not kept off the cards.')

    def test_ocd_two_other_meanings(self):
        """Search words: OCD also means osteochondritis dissecans and organic carbon detection"""
        scorer, paper = self.not_always('Stereotactic drilling for osteochondritis dissecans (OCD) of the knee',
                                        'Here OCD is a knee condition.')
        self.assertTrue(scorer.excluded(paper), 'A paper on osteochondritis dissecans is not kept off the cards.')
        scorer, paper = self.not_always('Liquid chromatography with organic carbon detection (LC-OCD) and closed-loop control',
                                        'Here OCD is a laboratory method.')
        self.assertTrue(scorer.excluded(paper), 'A paper on organic carbon detection is not kept off the cards.')

    def test_itch_in_switch_and_aging_in_imaging(self):
        """Search words: "itch" must not match "switch", nor "aging" "imaging\""""
        scorer = self.scorer()
        for word, inside in (('itch', 'task switching in adults'), ('aging', 'functional imaging of the cortex')):
            for name, pattern in sorted(scorer.patterns.items()):
                if re.search(r'(?:^|[|(])%s(?:$|[|)])' % word, pattern.pattern):
                    self.assertIsNone(pattern.search(inside), 'The pattern "%s" looks for "%s" and finds it inside "%s". '
                                      'Match whole words.' % (name, word, inside))

    def test_tacs_the_questionnaire_and_vta(self):
        """Search words: TACS is also a questionnaire, and VTA also means volume of tissue activated"""
        self.not_always('Validation of the TACS questionnaire in obsessive-compulsive disorder',
                        'Here TACS is a questionnaire, not a kind of brain stimulation.')
        record, facts, quote, flag = self.facts_of('43154659')
        self.assertFalse([fact for fact in facts if 'tegmental' in fact.lower()],
                         'VTA is read as ventral tegmental area where the abstract spells out "volume of tissue activated": %s' % facts)


# ------------------------------------------------------------------------------------------ not in PubMed

class NotInPubMed(Trap):

    def found_and_carded(self, doi, what):
        log, line = self.paper('live day', doi)
        self.assertEqual((line.get('src'), line.get('np'), line.get('pmid')), ('crossref', True, ''),
                         '%s should be logged as found at Crossref and "not in PubMed yet". Its line says: source %s, np %s, PubMed ID "%s".'
                         % (what, line.get('src'), line.get('np'), line.get('pmid')))
        self.assertTrue(line.get('g'), '%s was found but placed in no group, so it can never be ranked.' % what)
        self.assertIsNotNone(log.card_of(line), '%s was found by the journal watch but has no card. The job says: %s' % (what, line.get('why')))

    def test_meta_analysis_of_dbs_for_depression(self):
        """Not in PubMed: the journal watch finds the meta-analysis of DBS for depression and gives it a card"""
        self.found_and_carded('10.1038/s44220-026-00725-2', 'The meta-analysis in Nature Mental Health')

    def test_framework_for_choosing_neuromodulation(self):
        """Not in PubMed: the journal watch finds the framework for choosing neuromodulation and gives it a card"""
        self.found_and_carded('10.1038/s44220-026-00758-7', 'The framework paper in Nature Mental Health')

    def test_a_paper_pubmed_holds_is_not_logged_twice(self):
        """Not in PubMed: a paper that Crossref lists and PubMed already holds is not logged a second time"""
        log = self.run_of('live day')['log']
        self.assertEqual(log.twice, [], 'These papers are in the log twice: %s' % log.twice[:5])
        doubles = [line['id'] for line in log.lines if line.get('src') == 'crossref' and not line.get('np')]
        self.assertEqual(doubles, [], 'Papers from the journal watch that are not marked "not in PubMed yet": %s' % doubles[:5])


# ------------------------------------------------------------------------------------------ meeting abstracts

class MeetingAbstracts(Trap):

    def supplement(self, journal_word, day, items):
        world = self.run_of('live day')
        log = world['log']
        found = [meeting for meeting in world['living'].get('meetings') or []
                 if journal_word in meeting.get('journal', '') and meeting.get('day') == day]
        self.assertEqual(len(found), 1, 'data/living.js should list one conference supplement of %s registered on %s; it lists %d. '
                         'All it lists: %s' % (journal_word, day, len(found),
                                               [(m.get('journal'), m.get('day'), m.get('items')) for m in world['living'].get('meetings') or []]))
        meeting = found[0]
        self.assertEqual(meeting.get('items'), items, 'The supplement has %d items; the file says %s.' % (items, meeting.get('items')))
        self.assertGreaterEqual(len(meeting.get('on_focus') or []), 5, 'Only %d of its abstracts are listed as on the focus.'
                                % len(meeting.get('on_focus') or []))
        for entry in meeting['on_focus']:
            line = log.find(entry['id'])
            if line is not None:
                self.assertIsNone(log.card_of(line), 'The meeting abstract "%s" got a card.' % entry.get('t', '')[:80])
        return meeting

    def test_stereotactic_supplement(self):
        """Meeting abstracts: 388 abstracts registered in one day are listed, the ones on the focus named, none carded"""
        self.supplement('Stereotactic and Functional Neurosurgery', '2026-12-16', 388)

    def test_neuromodulation_supplement(self):
        """Meeting abstracts: 635 abstracts with titles like "P217 ..." are listed, none carded"""
        meeting = self.supplement('Neuromodulation', '2026-12-02', 635)
        self.assertTrue(any(re.match(r'^(?:OP|P)\d{3}\b', entry.get('t', '')) for entry in meeting['on_focus']),
                        'None of the listed abstracts has a title that begins with its poster number.')

    def test_no_meeting_abstract_has_a_card(self):
        """Meeting abstracts: no paper marked as a meeting abstract has a card"""
        log = self.run_of('live day')['log']
        marked = [line for line in log.lines if line.get('x') == 'meeting']
        self.assertTrue(marked, 'No line in the log is marked as a meeting abstract.')
        carded = [line['t'][:70] for line in marked if log.card_of(line) is not None]
        self.assertEqual(carded, [], 'Meeting abstracts with a card: %s' % carded[:3])


# ------------------------------------------------------------------------------------------ records

class Records(Trap):

    def test_book_record_is_skipped_on_purpose(self):
        """Records: a report that PubMed sends as a book record is skipped on purpose, and the run is still good (43222470)"""
        world = self.run_of('live day')
        self.assertIn('1 reports skipped on purpose', world['done'].out,
                      'The job does not say that it skipped the book record. It said:\n%s'
                      % '\n'.join(row for row in world['done'].out.split('\n') if 'PubMed sent' in row))
        self.assertTrue(world['status'].get('ok'), 'The run is marked as failed: %s' % world['status'].get('cause'))
        self.assertIsNone(world['log'].find('43222470'), 'The book record is in the log as if it were a paper.')
        self.assertTrue(world['status']['sources']['search:focus']['ok'], 'The focus search is marked as failed: %s'
                        % world['status']['sources']['search:focus'].get('why'))

    def test_the_entrez_date_decides(self):
        """Records: a paper from 2016 that PubMed listed in December 2026 is filed in December 2026 (43122220)"""
        log, line = self.paper('december', '43122220')
        self.assertEqual(line['day'], '2026-12-02', 'It is filed under %s. PubMed listed it on 2 December 2026 (the date marked '
                         '"entrez"); its date marked "pubmed" is 2016, where Today never looks.' % line['day'])


# ------------------------------------------------------------------------------------------ numbers

class Numbers(Trap):

    def middle_dots(self, pmid):
        record, facts, quote, flag = self.facts_of(pmid)
        text = ' '.join([record['title']] + [section['text'] for section in record['abstract']])
        self.assertIn('\u00b7', text, 'The saved record of %s no longer prints its decimals with a middle dot, so this test proves nothing.' % pmid)
        there = desk.numbers(text)
        for fact in facts:
            for number in desk.numbers(fact):
                self.assertIn(number, there, 'PubMed ID %s: the facts line shows %s ("%s"), which is not a number of the abstract.'
                              % (pmid, number, fact))
        if quote:
            self.assertTrue(any(quote['s'] in section['text'] for section in record['abstract']),
                            'The sentence shown is not in the abstract word for word: "%s"' % quote['s'])
            self.assertTrue(desk.numbers(quote['s']) <= there, 'A number of the quoted sentence is not found in the abstract once '
                            'middle dots and minus signs are made plain.')

    def test_lancet_neurology(self):
        """Numbers: decimals printed with a middle dot, and a real minus sign (43103436)"""
        self.middle_dots('43103436')
        self.assertEqual(desk.normal('5\u00b77 points [95% CI \u221210\u00b78 to \u22120\u00b77]'), '5.7 points [95% CI -10.8 to -0.7]')

    def test_lancet(self):
        """Numbers: the same in a classic (37414064)"""
        self.middle_dots('37414064')
        self.assertEqual(desk.normal('n=77;\u2009\u22128\u00b72,\u00a0SD\u202f7\u00b72'), 'n=77; -8.2, SD 7.2')


# ------------------------------------------------------------------------------------------ not a protocol

class NotAProtocol(Trap):

    def kept(self, pmid, what):
        log, line = self.paper('long story', pmid)
        self.assertNotEqual(line.get('x'), 'protocol', '%s (PubMed ID %s) is excluded as a study protocol. In its title '
                            '"protocol" is a treatment schedule.' % (what, pmid))
        self.assertIsNone(line.get('x'), '%s (PubMed ID %s) is kept off the cards as "%s".' % (what, pmid, line.get('x')))

    def test_sham_controlled_trial_of_a_stimulation_protocol(self):
        """Not a protocol: a sham-controlled trial of a 5-week stimulation protocol in gambling disorder (42389422)"""
        self.kept('42389422', 'The sham-controlled trial')

    def test_systematic_review_of_stimulation_protocols(self):
        """Not a protocol: a systematic review of stimulation for OCD (41491448)"""
        self.kept('41491448', 'The systematic review')


if __name__ == '__main__':
    desk.main()
