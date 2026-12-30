#!/usr/bin/env python3
"""Every number in an evidence table is inside the words it came from.

    python3 tests/test_numbers.py        (or: python3 tests/run.py numbers)

The question pages show evidence tables (data/questions.js). Each row stores, beside what it shows,
the few words of the source that each number came from: its "match" words. This test reads every
row and fails if a number that the row shows is not in its match words. Change one digit in a row
and it fails; to prove that, the test itself changes one digit of every number, in a copy, and
checks that the change is caught.

Before a number is compared, both sides are made plain: some journals print the decimal point as a
middle dot (5·5) and the minus as its own sign, and thin or non-breaking spaces look like spaces.
Number words up to ninety-nine count as numbers ("Thirty-two patients" covers 32).

Not checked here, because it needs the sources: that the match words are in the paper word for
word. That check is made when the tables are built.

What counts as "shown": n, design, target, blinded, open_label, success, largest_blinded_n, signal,
found_in, held_out and what_counts; and the notes, where years, 0 and 1, and the numbers inside
PubMed, PMC and trial-registry IDs are let through.
"""
import copy
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as desk                                     # noqa: E402

QUESTIONS = os.path.join(desk.ROOT, 'data', 'questions.js')
SHOWN = ('n', 'design', 'target', 'blinded', 'open_label', 'success', 'largest_blinded_n',
         'signal', 'found_in', 'held_out', 'what_counts')
UNITS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve',
         'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen']
TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90}
REPLACED = '25054836'       # retracted and replaced: PubMed still shows its old numbers


def covered_by(words):
    """Every number the match words hold, digits and number words alike."""
    found = set()
    for text in words:
        found |= desk.numbers(text)
        lower = desk.normal(text).lower()
        for match in re.finditer(r'\b(%s)(?:[- ](one|two|three|four|five|six|seven|eight|nine))?\b' % '|'.join(TENS), lower):
            found.add(str(TENS[match.group(1)] + (UNITS.index(match.group(2)) if match.group(2) else 0)))
        for value, word in enumerate(UNITS):
            if re.search(r'\b%s\b' % word, lower):
                found.add(str(value))
    return found


def shown_in_notes(text):
    text = re.sub(r'PMID:?\s*\d+|PMC\d+|NCT\d+|ISRCTN\d+', ' ', desk.normal(text))
    return set(number for number in desk.numbers(text) if number not in ('0', '1') and not re.match(r'^(?:19|20)\d\d$', number))


def problems(row):
    """What is wrong with one row, as plain sentences. An empty list means the row is sound."""
    name = row.get('trial') or row.get('study') or 'a row without a name'
    words = row.get('match')
    if not isinstance(words, list) or not words or not all(isinstance(text, str) and text.strip() for text in words):
        return ['%s (PubMed ID %s) has no match words, so none of its numbers can be checked.' % (name, row.get('pmid'))]
    covered = covered_by(words)
    wrong = []
    for field in SHOWN:
        value = row.get(field)
        if value is None or isinstance(value, bool):
            continue
        for number in sorted(desk.numbers(value)):
            if number not in covered:
                wrong.append('%s (PubMed ID %s): the number %s shown under "%s" is not in the row\'s match words.'
                             % (name, row.get('pmid'), number, field))
    for number in sorted(shown_in_notes(row.get('notes') or '')):
        if number not in covered:
            wrong.append('%s (PubMed ID %s): the number %s in the notes is not in the row\'s match words.' % (name, row.get('pmid'), number))
    if str(row.get('pmid')) == REPLACED and not row.get('match_from_pmid'):
        wrong.append('%s (PubMed ID %s) was retracted and replaced. Its numbers must come from the replacement or from a paper '
                     'that quotes it, named in "match_from_pmid".' % (name, row.get('pmid')))
    return wrong


def one_digit_changed(row):
    """Copies of a row, each with one digit of one shown number changed to a number the match words do not hold."""
    covered = covered_by(row.get('match') or [])
    for field in SHOWN:
        value = row.get(field)
        if value is None or isinstance(value, bool):
            continue
        plain = desk.normal(str(value))
        for match in desk.NUMBER.finditer(plain):
            number = match.group(0)
            for step in range(1, 10):
                other = number[:-1] + str((int(number[-1]) + step) % 10)
                text = plain[:match.start()] + other + plain[match.end():]
                if desk.numbers(text) - covered:
                    break               # this change makes a number that the match words do not hold
            else:
                continue
            changed = copy.deepcopy(row)
            changed[field] = int(text) if isinstance(value, int) else float(text) if isinstance(value, float) else text
            yield field, number, other, changed


def tables():
    questions = desk.read_call(QUESTIONS)
    if questions is None:
        return None
    return [(question.get('id'), question['table']) for question in questions if isinstance(question.get('table'), dict)]


INVENTED = {    # an invented row, in the shape of a real one, with every oddity in it
    'trial': 'Invented 2099', 'pmid': '99000001', 'target': 'left orbitofrontal cortex', 'n': 32,
    'design': 'randomised, sham-controlled (16 active, 16 sham), 10 sessions over 2 weeks',
    'blinded': 'no difference at day 28: 0.07 (95% CI -2.58 to 2.71)', 'open_label': None, 'tuned_before_blinding': False,
    'success': 'a fall of 35% or more',
    'match': ['Thirty-two patients were randomised in blocks to active or sham stimulation (16 each).',
              'ten sessions over 2\u00a0weeks; response was a fall of 35% or more',
              'at day 28 (adjusted difference 0\u00b707; 95%\u2009CI \u22122\u00b758 to 2\u00b771)'],
    'notes': 'Registered as NCT01234567 in 2023; PMID 99000001.'}


class TheChecker(unittest.TestCase):
    """The check itself, on an invented row: it must pass what is right and catch what is wrong."""
    longMessage = False

    def test_a_sound_row_passes(self):
        """The check passes a row whose numbers are all in its match words (middle dots, minus signs, number words)"""
        self.assertEqual(problems(INVENTED), [])

    def test_one_changed_digit_fails(self):
        """The check fails when one digit of any shown number is changed"""
        tried = 0
        for field, number, other, changed in one_digit_changed(INVENTED):
            tried += 1
            self.assertTrue(problems(changed), 'In the invented row, %s under "%s" was changed to %s and the check did not notice.' % (number, field, other))
        self.assertGreaterEqual(tried, 10, 'Only %d numbers of the invented row were tried.' % tried)

    def test_a_number_in_the_notes_counts(self):
        """The check reads the notes too, but lets years and ID numbers through"""
        row = dict(INVENTED, notes='Only 27 of them finished. Registered as NCT01234567 in 2023; PMID 99000001; PMC1234567.')
        self.assertEqual(len(problems(row)), 1, 'The check should object to 27 and to nothing else; it says: %s' % problems(row))

    def test_a_row_without_match_words_fails(self):
        """The check fails a row that has no match words"""
        self.assertTrue(problems(dict(INVENTED, match=[])))
        self.assertTrue(problems(dict(INVENTED, match=None)))

    def test_a_replaced_paper_needs_its_source_named(self):
        """The check wants "match_from_pmid" on a row for the paper that was retracted and replaced"""
        row = dict(INVENTED, pmid=REPLACED)
        self.assertTrue(any('retracted and replaced' in text for text in problems(row)))
        self.assertEqual(problems(dict(row, match_from_pmid='26509602')), [])


class TheTables(unittest.TestCase):
    """The evidence tables of data/questions.js."""
    longMessage = False

    def rows(self):
        found = tables()
        if found is None:
            self.skipTest('data/questions.js is not here yet, so no evidence table could be checked')
        rows = [(question, row) for question, table in found for row in table.get('rows') or []]
        if not rows:
            self.skipTest('data/questions.js holds no evidence table yet')
        return found, rows

    def test_every_number_is_in_its_match_words(self):
        """Every number shown in an evidence row is inside that row's match words"""
        found, rows = self.rows()
        wrong = []
        for question, row in rows:
            wrong.extend('%s, %s' % (question, text) for text in problems(row))
        self.assertEqual(wrong, [], '%d numbers in the evidence tables are not backed by their match words:\n%s'
                         % (len(wrong), '\n'.join(wrong[:12])))

    def test_one_changed_digit_in_any_row_is_caught(self):
        """Change one digit of any number in any evidence row, and the check fails"""
        found, rows = self.rows()
        tried, slipped = 0, []
        for question, row in rows:
            if problems(row):
                continue                    # the row is already reported by the test above
            for field, number, other, changed in one_digit_changed(row):
                tried += 1
                if not problems(changed):
                    slipped.append('%s, %s: %s under "%s" changed to %s' % (question, row.get('trial') or row.get('study'), number, field, other))
        self.assertEqual(slipped, [], 'These changes of one digit were not noticed:\n%s' % '\n'.join(slipped[:8]))
        self.assertGreater(tried, 0, 'No number was found in any row, so nothing was tried.')

    def test_tables_keep_their_shape(self):
        """Each table has at most 12 rows, says how many were left out, and each row names its paper"""
        found, rows = self.rows()
        for question, table in found:
            self.assertIn(table.get('kind'), ('blinded', 'held_out'), '%s: the table is of the unknown kind "%s".' % (question, table.get('kind')))
            self.assertLessEqual(len(table.get('rows') or []), 12, '%s: the table has %d rows; 12 is the most.' % (question, len(table.get('rows') or [])))
            self.assertTrue(isinstance(table.get('left_out'), int) and table['left_out'] >= 0,
                            '%s: the table does not say how many trials were left out.' % question)
        for question, row in rows:
            self.assertRegex(str(row.get('pmid') or ''), r'^\d+$', '%s: a row (%s) carries no PubMed ID.' % (question, row.get('trial') or row.get('study')))


if __name__ == '__main__':
    desk.main()
