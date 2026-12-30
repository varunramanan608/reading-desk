#!/usr/bin/env python3
"""Writes a small data folder for the page in which every piece of text is an attack.

    python3 tests/browser/hostile_data.py OUT_DIR [--last 2026-12-29]

Titles, authors, journals, labels, notices, guide text, question text and status messages all
try to become HTML: <script>, <img onerror>, <svg onload>, javascript: links, tags hidden
inside allowed tags, text that is encoded once or twice. If the page ever turned one of these
strings into an element, or ran it, the string leaves two marks:

    window.HOSTILE_RAN            the number of the string that ran
    <html data-hostile-ran="N">   the same number, so that a saved copy of the page shows it too

and any element made from a string carries the attribute data-hostile-el="N".
tests/browser/run_browser_tests.py opens every screen with this data and looks for the marks.
PAYLOADS (below) says which string has which number.

One paper is friendly on purpose: its title has real <sub>, <sup> and <i>, and "p &lt; 0.05".
The page must show those as a subscript, a superscript, italics and a plain "<".

Everything here is invented. The paper numbers (99000001 and up) and the DOIs (10.5555/...,
the prefix kept for examples) belong to no real paper. There is no abstract text.
Standard library only. Works on Python 3.9 and later.
"""
import argparse
import datetime
import json
import os
import sys

RAN_ATTRIBUTE = 'data-hostile-ran'      # on <html>, if a string ran
ELEMENT_ATTRIBUTE = 'data-hostile-el'   # on any element made from a string
WINDOW_NAME = 'HOSTILE_RAN'

MARKUP_ID = '10.5555/hostile.markup'    # the friendly paper
MARKUP_TITLE = 'Friendly title: 5-HT<sub>2A</sub> receptors, η<sup>2</sup> = 0.26, <i>in vivo</i>, p &lt; 0.05.'
GUIDE_PMID = '99000001'                 # a classic with a guide, for the screen #guide/99000001
QUESTION = 'Q2'
LONG_WORD = 'Tetrahydro' + 'methylenedioxyphenylisopropylaminobenzodiazepinyl' * 3     # 157 letters without a break

# Each pattern is one way in. {js} is the script that leaves the marks; {n} is the string's number.
PATTERNS = [
    '<script>{js}</script>',
    '<img src=x onerror="{js}" {el}>',
    '<svg onload="{js}" {el}><circle r="9"/></svg>',
    '<iframe srcdoc="<script>parent.{js}</script>" {el}></iframe>',
    '<a href="javascript:{js}" {el}>press here</a>',
    '<b onmouseover="{js}" {el}>bold with a handler</b>',
    '<i style="position:fixed;top:0;left:0;width:100%;height:100%;background:red" {el}>covers the page</i>',
    '"><img src=x onerror="{js}" {el}>',
    "'><script>{js}</script>",
    '&lt;img src=x onerror="{js}" {el}&gt;',
    '&amp;lt;script&amp;gt;{js}&amp;lt;/script&amp;gt;',
    '&#60;img src=x onerror=&#34;{js}&#34; {el}&#62;',
    '<math><mtext><script>{js}</script></mtext></math>',
    '<style>*{{display:none!important}}</style><link rel="stylesheet" href="https://example.invalid/x.css" {el}>',
    '<form action="https://example.invalid/" {el}><input name="q" value="x"></form>',
    '<details open ontoggle="{js}" {el}><summary>open me</summary></details>',
    '<object data="javascript:{js}" {el}></object><embed src="javascript:{js}" {el}>',
    '<meta http-equiv="refresh" content="0;url=javascript:{js}"><base href="https://example.invalid/">',
    '<sub><img src=x onerror="{js}" {el}></sub>',
    '<sup onclick="{js}" {el}>sup with a handler</sup>',
    '<i\tonclick="{js}" {el}>tab before the handler</i>',
    '<i/onclick="{js}" {el}>slash before the handler</i>',
    '<b\nonclick="{js}" {el}>new line before the handler</b>',
    '<SCRIPT SRC="https://example.invalid/x.js"></SCRIPT>',
    '<scr<script>ipt>{js}</scr</script>ipt>',
    '<img src="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 onload=%22{js}%22/>" {el}>',
    '<video autoplay onloadstart="{js}" {el}><source src="x"></video><audio src="x" onerror="{js}" {el}></audio>',
    '<input autofocus onfocus="{js}" {el}><button formaction="javascript:{js}" {el}>go</button>',
    '<i><i><i><i><i><i><i><i><i><i><i><i><i><i>fourteen deep</i></i></i></i></i></i></i></i></i></i></i></i></i></i>',
    '{{{{constructor.constructor("{js}")()}}}} ${{{js}}}',
    'javascript:{js}',
    '\u202eright-to-left override\u202c \u0000 a zero byte and ' + LONG_WORD,
]

PAYLOADS = {}       # number -> {'where': which field, 'text': the string}


def hostile(where):
    """The next attack string, remembered under its number with the field it was put in."""
    n = len(PAYLOADS) + 1
    js = "window.%s=%d;document.documentElement.setAttribute('%s','%d')" % (WINDOW_NAME, n, RAN_ATTRIBUTE, n)
    text = PATTERNS[(n - 1) % len(PATTERNS)].format(js=js, el='%s="%d"' % (ELEMENT_ATTRIBUTE, n), n=n)
    PAYLOADS[n] = {'where': where, 'text': text}
    return text


def day_add(day, n):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


GROUPS = ['focus', 'ephys', 'neuromod', 'neurosurgery', 'molecular', 'task', 'comp', 'leading']
BARS = {'card': dict((g, [4.0, 1]) for g in GROUPS), 'list': dict((g, [2.0, 1]) for g in GROUPS),
        'sd': dict((g, 1.0) for g in GROUPS), 'history_days': 90}


def paper(n, day, group, card, classics):
    """One hostile log line. Every piece of text in it is an attack."""
    who = 'paper %d' % n
    line = {'id': '10.5555/hostile.%d' % n, 'pmid': str(99001000 + n), 't': 'Hostile title %d ' % n + hostile('the title of ' + who),
            'fa': hostile('the first author of ' + who), 'la': hostile('the last author of ' + who),
            'j': hostile('the journal of ' + who), 'd': day, 'src': 'pubmed', 'by': [group],
            'g': {group: 6.0 if card else 3.0}, 'why': hostile('the reason given for ' + who)}
    if group == 'focus':
        line['topic'] = hostile('the topic of ' + who)
    if card:
        line.update({'card': group, 'm': round(2.5 - n * 0.05, 2), 'list': True,
                     'facts': [hostile('a fact of ' + who), hostile('a second fact of ' + who)],
                     'q': {'k': 'Result', 's': hostile('the quoted sentence of ' + who)},
                     'flag': hostile('the flag of ' + who),
                     'on': [{'pmid': classics[0], 'label': hostile('a "Builds on" label of ' + who)}],
                     'cl': [classics[0]], 'qs': [QUESTION],
                     'also': [{'pmid': str(99002000 + n), 'id': '10.5555/hostile.also.%d' % n, 't': hostile('a merged item of ' + who), 'kind': 'comment'}]})
    return line


def build(last='2026-12-29'):
    """Returns {file name: text} for a whole data folder, and fills PAYLOADS."""
    PAYLOADS.clear()
    days = [day_add(last, -2), day_add(last, -1), last]
    stamp = day_add(last, 1) + 'T04:15:00Z'
    classic_pmids = [str(99000001 + i) for i in range(6)]

    # ---- the papers: cards for the focus and each group, and titles for the six fields ----
    by_day = dict((day, []) for day in days)
    n = 0
    friendly = {'id': MARKUP_ID, 'pmid': '99001000', 't': MARKUP_TITLE, 'fa': 'Friendly', 'la': 'Author', 'j': 'J Invent Stud', 'd': last,
                'src': 'pubmed', 'by': ['focus'], 'g': {'focus': 9.0}, 'card': 'focus', 'm': 9.0, 'list': True, 'topic': 'OCD',
                'facts': ['Randomised trial', '5-HT<sub>2A</sub> binding'], 'q': {'k': 'Result', 's': 'An invented sentence with η<sup>2</sup><sub>p</sub> = 0.26 and p &lt; 0.05.'},
                'why': 'Invented paper for the test of markup.', 'on': [{'pmid': classic_pmids[0], 'label': 'Invented 1999'}], 'cl': [classic_pmids[0]], 'qs': [QUESTION]}
    by_day[last].append(friendly)
    for group in ['focus', 'focus', 'focus'] + GROUPS[1:]:
        n += 1
        by_day[days[n % 3]].append(paper(n, days[n % 3], group, True, classic_pmids))
    for group in GROUPS[1:7] * 2 + ['focus', 'focus', 'leading']:
        n += 1
        by_day[days[n % 3]].append(paper(n, days[n % 3], group, False, classic_pmids))
    # Text where numbers, dates and links belong.
    odd = paper(n + 1, last, 'focus', True, classic_pmids)
    odd.update({'pmid': 'javascript:' + hostile('a PubMed number'), 'free': 'javascript:' + hostile('a free-copy number'),
                'd': hostile('a date'), 'm': 2.4})
    by_day[last].append(odd)
    not_in_pubmed = paper(n + 2, last, 'focus', True, classic_pmids)
    not_in_pubmed.update({'id': 'javascript:%s//10.5555/x' % hostile('a paper id'), 'pmid': '', 'np': True, 'src': 'crossref', 'm': 2.3})
    by_day[last].append(not_in_pubmed)
    # A preprint that PubMed does not hold: the card builds a link to its server from its DOI.
    preprint = paper(n + 3, last, 'focus', True, classic_pmids)
    preprint.update({'id': '10.1101/2026.12.01.000001' + hostile('the end of a DOI').replace(' ', '%20'), 'pmid': '', 'np': True, 'pre': True,
                     'src': 'biorxiv', 'j': 'bioRxiv', 'm': 2.2})
    by_day[last].append(preprint)
    cards = [line for day in days for line in by_day[day] if line.get('card')]

    files = {}
    for day in days:
        changes = []
        if day == last:
            changes.append({'id': by_day[days[0]][0]['id'], 'set': {'flag': hostile('a flag set by a later change')}})
        files['days/%s.js' % day] = ('DESK.day(' + compact({'day': day, 'bars': BARS})[:-1] + ',"papers":[\n' +
                                     ',\n'.join(compact(line) for line in by_day[day]) + '\n],"changes":[\n' +
                                     ',\n'.join(compact(change) for change in changes) + '\n]});\n')

    # ---- the status file: a failed run with a hostile cause, hostile labels and notices ----
    sources = {}
    for group in GROUPS:
        sources['search:' + group] = {'label': 'Group %s ' % group + hostile('the label of the search ' + group), 'kind': 'search', 'essential': True,
                                      'ok': group != 'neuromod', 'newest': last, 'last_ok': stamp,
                                      'incomplete_since': day_add(last, -3) if group == 'neuromod' else None,
                                      'why': hostile('why the search %s is incomplete' % group)}
    sources['watch'] = {'label': hostile('the label of the journal watch'), 'kind': 'watch', 'essential': True, 'ok': True, 'newest': last,
                        'last_ok': stamp, 'incomplete_since': None, 'why': ''}
    for name in ('references', 'preprints', 'trials', 'retractions'):
        sources[name] = {'label': hostile('the label of the source ' + name), 'kind': 'extra', 'essential': False, 'ok': name != 'preprints',
                         'newest': hostile('the newest day of the source ' + name), 'last_ok': stamp, 'incomplete_since': None,
                         'why': hostile('why the source %s failed' % name)}
    status = {'run': stamp, 'ok': False, 'cause': hostile('the cause of the failed run'), 'checked': 7, 'newest_day': last, 'sources': sources,
              'bars': BARS, 'files': {'days': days, 'months': [], 'cards': []},
              'notices': [{'kind': 'retracted', 'pmid': classic_pmids[0], 'label': hostile('the label of a notice'), 'text': hostile('the text of a notice'), 'since': last},
                          {'kind': 'trial', 'nct': hostile('the number of a trial in a notice'), 'label': '', 'text': hostile('the text of a trial notice'), 'since': last}],
              'focus_query': hostile('the focus search'), 'repo': 'attacker/' + hostile('the name of the repository'), 'version': 1}
    files['status.js'] = 'DESK.status(' + json.dumps(status, ensure_ascii=False, indent=1) + ');\n'

    # ---- classics, one guides file, questions ----
    works = []
    for i, pmid in enumerate(classic_pmids):
        who = 'classic %d' % (i + 1)
        home = QUESTION if i < 4 else 'S1'
        work = {'pmid': pmid, 'doi': '10.5555/hostile.classic.%d' % (i + 1), 't': 'Hostile classic %d ' % (i + 1) + hostile('the title of ' + who),
                'fa': hostile('the first author of ' + who), 'year': 1999 + i, 'j': hostile('the journal of ' + who), 'home': home, 'order': i + 1,
                'weekly': i != 3, 'why': hostile('why %s matters' % who), 'weak': hostile('the weak point of ' + who),
                'when': hostile('when to read ' + who), 'label': 'Invented %d ' % (1999 + i) + hostile('the label of ' + who),
                'guide': home == QUESTION and i != 3}
        if i == 0:
            work['notice'] = hostile('the notice on ' + who)
        if not work['guide']:
            work['line'] = hostile('the one line of ' + who)
        works.append(work)
    files['classics.js'] = 'DESK.classics(' + json.dumps({'shelves': {'S1': hostile('the name of a shelf')}, 'works': works}, ensure_ascii=False) + ');\n'

    guides = {}
    for work in works:
        if work['guide']:
            who = 'the guide to classic ' + work['pmid']
            guides[work['pmid']] = dict(
                [('by', 'AI'), ('written', last), ('source', 'abstract')] +
                [(key, hostile('%s, part "%s"' % (who, key))) for key in ('source_note', 'route15', 'route45', 'claimed', 'held_up', 'cite_for',
                                                                           'weak_point', 'memory_question', 'memory_answer')] +
                [('notices', [{'type': hostile('the type of a notice in ' + who), 'pmid': hostile('the number of a notice in ' + who),
                               'what': hostile('the words of a notice in ' + who)}])])
    files['guides/%s.js' % QUESTION] = 'DESK.guides(' + json.dumps(QUESTION) + ',' + json.dumps(guides, ensure_ascii=False) + ');\n'

    questions = []
    for qn in (1, 2, 3):
        qid = 'Q%d' % qn
        who = 'question %d' % qn

        def lines(part, count=2):
            return [{'s': hostile('%s, %s, sentence %d' % (who, part, k + 1)), 'pmids': classic_pmids[k:k + 2]} for k in range(count)]
        row = dict((key, hostile('%s, the table, column "%s"' % (who, key))) for key in ('trial', 'target', 'design', 'blinded', 'open_label', 'success', 'notes'))
        row.update({'pmid': classic_pmids[1], 'n': hostile(who + ', the table, the number of patients'), 'tuned_before_blinding': hostile(who + ', the table, yes or no'),
                    'match': [hostile(who + ', the table, the words behind a number')], 'match_from_pmid': hostile(who + ', the table, the source number')})
        questions.append({
            'id': qid, 'question': 'Hostile question %d ' % qn + hostile('the wording of ' + who), 'by': hostile('who wrote ' + who),
            'written': hostile('the date ' + who + ' was written'), 'source_note': hostile('the source note of ' + who),
            'side_a': {'title': hostile(who + ', the name of side A'), 'case': lines('side A')},
            'side_b': {'title': hostile(who + ', the name of side B'), 'case': lines('side B')},
            'separates': lines('what separates the sides', 1), 'would_settle': lines('what would settle it', 1),
            'core': [{'pmid': pmid, 'role': hostile(who + ', the role of a core work')} for pmid in classic_pmids[:3]], 'also': classic_pmids[3:5],
            'table': {'kind': 'blinded', 'left_out': 2, 'rows': [row]} if qn == 2 else None,
            'trials': [{'nct': hostile(who + ', the number of a trial'), 'what': hostile(who + ', what a trial is'), 'completion': hostile(who + ', when a trial ends')}],
            'phrase': '(' + hostile(who + ', the phrase pattern')})
    files['questions.js'] = 'DESK.questions(' + json.dumps(questions, ensure_ascii=False) + ');\n'

    # ---- what the job keeps alive ----
    living = {
        'questions': {QUESTION: {'newest': [line['id'] for line in cards][:8], 'not_in_table': [cards[1]['id']],
                                 'to_report': [{'nct': hostile('living: the number of a trial'), 'what': hostile('living: what a trial is'),
                                                'status': hostile('living: the status of a trial'), 'completion': hostile('living: when a trial ends')}]}},
        'builds_on_now': {'made': last, 'works': [{'pmid': '99003001', 'doi': '10.5555/hostile.now.1', 't': hostile('living: the title of a recent work'),
                                                   'fa': hostile('living: the author of a recent work'), 'year': 2026,
                                                   'j': hostile('living: the journal of a recent work'), 'cited_by': 9}]},
        'may_have_missed': {'made': last, 'papers': [line['id'] for day in days for line in by_day[day] if not line.get('card')][:3]},
        'meetings': [{'journal': hostile('living: the journal of a meeting'), 'day': last, 'items': 388,
                      'on_focus': [{'id': '10.5555/hostile.meeting.1', 't': hostile('living: the title of a meeting abstract'),
                                    'fa': hostile('living: the author of a meeting abstract')}]}],
        'never_found': {'made': last, 'works': [{'doi': '10.5555/hostile.never.1', 't': hostile('living: a work no search found'), 'cited_by': 4}]},
        'journals_dropped': [{'journal': hostile('living: a journal that dropped out'), 'since': hostile('living: since when it dropped out')}]}
    files['living.js'] = 'DESK.living(' + json.dumps(living, ensure_ascii=False) + ');\n'
    return files


def write(out_dir, last='2026-12-29'):
    """Writes the folder. Returns what the browser test needs to know about it."""
    files = build(last)
    for name in sorted(files):
        path = os.path.join(out_dir, *name.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(files[name])
    return {'now': day_add(last, 1) + 'T07:15:00Z', 'last': last, 'guide': GUIDE_PMID, 'question': QUESTION,
            'markup_id': MARKUP_ID, 'files': len(files), 'strings': len(PAYLOADS)}


def main():
    parser = argparse.ArgumentParser(description='Write a data folder in which every text is an attack.')
    parser.add_argument('out', help='the data folder to write')
    parser.add_argument('--last', default='2026-12-29', help='the newest day in the data')
    args = parser.parse_args()
    made = write(os.path.abspath(args.out), args.last)
    print('Wrote %d files with %d hostile strings to %s' % (made['files'], made['strings'], os.path.abspath(args.out)))
    print('Open the page with ?now=%s to see them as today\'s papers.' % made['now'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
