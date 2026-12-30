#!/usr/bin/env python3
"""Reading Desk: the offline half of the health check.

    python3 check/offline.py

It takes under a minute and never touches the network. It asks one question:
is what is in this folder sound? It looks at

    files       the few files the site cannot do without are here
    code        every Python file compiles on this Python, and needs nothing installed
    workflows   the two GitHub workflows keep their rules (no ready-made actions, ...)
    settings    job/settings.json and job/reading.json parse, and make sense
    questions   each question reads the same in data/questions.js and job/reading.json
    patterns    every regular expression compiles
    data        every data file parses, and none is over 1 MB (a joined month: 3 MB)
    sizes       no folder holds more than 3,000 files; the whole stays far under 1 GB
    privacy     nothing here speaks about the reader, and no abstract is stored
    tests       tests/run.py passes (saved replies only; no network)

It prints one line for each of these, then what is wrong, in plain English.
Exit status: 0 when nothing is wrong, 1 when something is.

Options:
    --root DIR    check the copy of the repository in DIR (default: the folder above check/)
    --no-tests    leave out tests/run.py

Standard library only. Runs on Python 3.9 and later. It changes no file.
"""
import ast
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))

# Files the page loads every day stay under 1 MB; at most 3,000 entries in a folder.
BIG_FILE = 1000 * 1000
NEARLY_BIG = 800 * 1000
# A finished month joined into one file is the one exception. It holds one line for every paper the
# job saw that month (about 2,200 papers and 1 MB in 2026, and the field grows), it is written once,
# and the page loads it only when the reader steps back to that month or searches it.
BIG_MONTH = 3 * 1000 * 1000
NEARLY_BIG_MONTH = 2 * 1000 * 1000
FULL_FOLDER = 3000
NEARLY_FULL = 2500
HUGE_FILE = 50 * 1000 * 1000        # GitHub refuses files of 100 MB and warns from 50 MB
STATE_SIZE = 100 * 1000             # job/state.json is meant to stay small
# One sentence of an abstract may be quoted. Of 33,000 real result sentences, one in 10,000 was
# longer than 1,000 characters; anything over 1,200 is a paragraph, not a sentence.
SENTENCE = 1200
TEST_SECONDS = 240

SKIP_FOLDERS = ('.git', '__pycache__', 'node_modules')
TEXT_ENDINGS = ('.py', '.js', '.json', '.html', '.css', '.md', '.yml', '.yaml', '.txt', '.xml', '.jsonl', '')

# Settings keys whose text is a regular expression (besides everything under "patterns").
REGEX_KEYS = ('title', 'method', 'condition', 'except_title', 'front_matter', 'phrase', 'pattern', 'regex')
WHERE_WORDS = ('title', 'abstract', 'abstract twice', 'anywhere')


class Report:
    """Collects one line for each thing looked at, and the list of what is wrong."""

    def __init__(self):
        self.lines = []
        self.wrong = []
        self.notes = []

    def section(self, name, problems, fine_text):
        """Close one section: `problems` is the list of what was wrong in it."""
        if problems:
            self.lines.append(' WRONG  %-10s %d thing%s wrong' % (name, len(problems), '' if len(problems) == 1 else 's'))
            self.wrong.extend(problems)
        else:
            self.lines.append(' fine   %-10s %s' % (name, fine_text))

    def skipped(self, name, why):
        self.lines.append(' -      %-10s %s' % (name, why))

    def note(self, text):
        self.notes.append(text)


def rel(root, path):
    return os.path.relpath(path, root).replace(os.sep, '/')


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def walk(root):
    """Every file in the repository, as (path, size), leaving out git's own folder and caches."""
    for folder, names, files in os.walk(root):
        names[:] = sorted(n for n in names if n not in SKIP_FOLDERS)
        for name in sorted(files):
            path = os.path.join(folder, name)
            try:
                yield path, os.path.getsize(path)
            except OSError:
                continue


def size_words(size):
    if size >= 1000 * 1000:
        return '%.1f MB' % (size / 1000000.0)
    return '%d KB' % (size // 1000)


# ---------------------------------------------------------------- JSON with good error messages

def load_json(root, path, problems, strict_keys=False):
    """Parse a JSON file. On failure add a plain sentence to problems and return None."""
    name = rel(root, path)
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError) as error:
        problems.append('%s cannot be read: %s.' % (name, error))
        return None
    twice = []

    def pairs(items):
        seen = {}
        for key, value in items:
            if key in seen:
                twice.append(key)
            seen[key] = value
        return seen

    try:
        data = json.loads(text, object_pairs_hook=pairs) if strict_keys else json.loads(text)
    except ValueError as error:
        where = ''
        if hasattr(error, 'lineno'):
            where = ' at line %d, column %d' % (error.lineno, error.colno)
        problems.append('%s is not valid JSON%s: %s. A comma, a bracket or a quotation mark is probably '
                        'missing or left over just before that place.' % (name, where, getattr(error, 'msg', error)))
        return None
    for key in sorted(set(twice)):
        problems.append('%s has the key "%s" twice in the same block. Only the last one counts, so one of '
                        'them is a mistake.' % (name, key))
    return data


def read_call(text):
    """A data file is one call, like DESK.day({...}); return (name of the call, list of its arguments)."""
    start = text.index('(')
    end = text.rindex(')')
    head = text[:start].strip()
    if not re.match(r'^(window\.)?DESK\.[a-z_]+$', head):
        raise ValueError('it does not start with DESK.name(')
    if text[end + 1:].strip() not in (';', ''):
        raise ValueError('there is text after the closing bracket')
    return head.split('.')[-1], json.loads('[' + text[start + 1:end] + ']')


# ---------------------------------------------------------------- code

def local_modules(root):
    """Names that an import can mean inside this repository: its own files and folders."""
    names = set()
    for path, _size in walk(root):
        if path.endswith('.py'):
            names.add(os.path.splitext(os.path.basename(path))[0])
            names.add(os.path.basename(os.path.dirname(path)))
    return names


def comes_with_python(name):
    """True if the module `name` is part of Python itself, not something installed afterwards."""
    known = getattr(sys, 'stdlib_module_names', None)          # Python 3.10 and later
    if known is not None:
        return name in known
    if name in sys.builtin_module_names:
        return True
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    origin = (spec.origin or '').replace(os.sep, '/')
    return 'site-packages' not in origin and 'dist-packages' not in origin


def check_code(root, report):
    problems = []
    count = 0
    local = local_modules(root)
    # Calls that newer Pythons have withdrawn or will withdraw. Written in two halves so that
    # this file does not find itself.
    old_calls = [('utc' + 'now(', 'datetime.now(datetime.timezone.utc)'),
                 ('utcfrom' + 'timestamp(', 'datetime.fromtimestamp(seconds, datetime.timezone.utc)')]
    for path, _size in walk(root):
        if not path.endswith('.py'):
            continue
        name = rel(root, path)
        count += 1
        try:
            source = read_text(path)
        except (OSError, UnicodeDecodeError) as error:
            problems.append('%s cannot be read: %s.' % (name, error))
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                tree = ast.parse(source, filename=name)
                compile(source, name, 'exec')
        except SyntaxError as error:
            words = str(error.msg).rstrip('.')
            if 'invalid escape sequence' in words:
                # Today this is only a warning; it is reported here because a later Python will refuse it.
                problems.append('%s, line %s, has a backslash that Python warns about today and will refuse '
                                'later (%s). Write the backslash twice, or put the letter r before the opening '
                                'quotation mark.' % (name, error.lineno, words))
            else:
                problems.append('%s does not compile on Python %d.%d: line %s: %s.'
                                % (name, sys.version_info[0], sys.version_info[1], error.lineno, words))
            continue
        except Warning as error:
            problems.append('%s compiles, but Python %d.%d warns about it, and a later Python will refuse it: %s.'
                            % (name, sys.version_info[0], sys.version_info[1], error))
            continue
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                modules = [node.module or '']
            for module in modules:
                top = module.split('.')[0]
                if top and top not in local and not comes_with_python(top):
                    problems.append('%s imports "%s", which is not part of Python itself. The rule: the job, the '
                                    'tests and the checks need nothing installed.' % (name, top))
        for needle, instead in old_calls:
            if needle in source:
                problems.append('%s calls %s), which newer Pythons withdraw. Use %s.' % (name, needle, instead))
    report.section('code', problems, '%d Python files compile on Python %d.%d and need nothing installed'
                   % (count, sys.version_info[0], sys.version_info[1]))


# ---------------------------------------------------------------- workflows

def check_workflows(root, report):
    problems = []
    folder = os.path.join(root, '.github', 'workflows')
    names = sorted(n for n in os.listdir(folder) if n.endswith(('.yml', '.yaml'))) if os.path.isdir(folder) else []
    if not names:
        report.section('workflows', ['.github/workflows holds no workflow, so GitHub will never run the job. '
                                     'refresh.yml belongs there.'], '')
        return
    for name in names:
        path = os.path.join(folder, name)
        shown = rel(root, path)
        try:
            lines = read_text(path).split('\n')
        except (OSError, UnicodeDecodeError) as error:
            problems.append('%s cannot be read: %s.' % (shown, error))
            continue
        for number, line in enumerate(lines, 1):
            bare = line.strip()
            if bare.startswith('#'):
                continue
            if re.match(r'^(-\s*)?uses\s*:', bare):
                problems.append('%s, line %d, uses a ready-made action ("uses:"). The rule is "run:" steps only: '
                                'ready-made actions stop working every few years.' % (shown, number))
            if '\t' in line:
                problems.append('%s, line %d, holds a tab. YAML allows only spaces for indenting.' % (shown, number))
            if 'x-github-api-version' in bare.lower():
                problems.append('%s, line %d, names a GitHub API version. Leave that header out: a named '
                                'version stops working about two years later.' % (shown, number))
            if re.match(r'^runs-on\s*:', bare) and 'ubuntu-latest' not in bare:
                problems.append('%s, line %d, does not run on ubuntu-latest. Pinned versions are withdrawn.'
                                % (shown, number))
            if re.match(r'^(-\s*)?name\s*:.*\b(setup-python|pip install)\b', bare) or re.match(r'^(sudo\s+)?(pip3?|apt(-get)?)\s+install\b', bare):
                problems.append('%s, line %d, installs something. The job must run on what the computer '
                                'already has.' % (shown, number))
    refresh = os.path.join(folder, 'refresh.yml')
    if not os.path.exists(refresh):
        problems.append('.github/workflows/refresh.yml is missing, so GitHub will never run the daily job.')
    else:
        text = read_text(refresh)
        for need, why in (('contents: write', 'the job cannot save its work'),
                          ('issues: write', 'the Sunday issue and the alarm cannot be opened'),
                          ('pages: write', 'the job cannot ask for the page to be rebuilt')):
            if not re.search(r'^\s*%s\s*$' % re.escape(need), text, re.M):
                problems.append('.github/workflows/refresh.yml no longer has the permission "%s". Without it %s.'
                                % (need, why))
        crons = re.findall(r'^\s*-\s*cron\s*:\s*[\'"]([^\'"]*)[\'"]', text, re.M)
        if not crons:
            problems.append('.github/workflows/refresh.yml has no schedule ("cron" line), so the job runs only '
                            'when someone presses the button.')
        for cron in crons:
            if len(cron.split()) != 5:
                problems.append('.github/workflows/refresh.yml has the schedule "%s". A schedule has five parts: '
                                'minute, hour, day, month, weekday.' % cron)
        if 'python3 job/refresh.py' not in text:
            problems.append('.github/workflows/refresh.yml no longer runs "python3 job/refresh.py".')
        if not re.search(r'^\s*timeout-minutes\s*:', text, re.M):
            problems.append('.github/workflows/refresh.yml has no time limit ("timeout-minutes"). A hung request '
                            'could then use up the whole run and leave no time to save or to raise the alarm.')
    report.section('workflows', problems, '%s keep their rules ("run:" steps only, no pinned versions)'
                   % ' and '.join(names))


# ---------------------------------------------------------------- settings and patterns

def compiles(pattern):
    """'' if the regular expression compiles without a warning, else the reason in Python's words."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            re.compile(pattern, re.I)
    except (re.error, Warning, RecursionError, OverflowError) as error:
        return str(error)
    return ''


def each_regex(node, trail):
    """Yield (where it is, pattern) for every regular expression in a settings tree."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = trail + [str(key)]
            if key in ('patterns', 'titles') and isinstance(value, dict):
                # A block of named patterns: every text in it is a regular expression.
                for name, pattern in value.items():
                    if isinstance(pattern, str):
                        yield '%s > "%s"' % (' > '.join('"%s"' % t for t in here), name), pattern
            elif key == 'topics' and isinstance(value, list):
                for pair in value:
                    if isinstance(pair, (list, tuple)) and len(pair) == 2 and isinstance(pair[1], str):
                        yield '%s > "%s"' % (' > '.join('"%s"' % t for t in here), pair[0]), pair[1]
                    else:
                        for found in each_regex(pair, here):
                            yield found
            elif isinstance(value, str) and (key in REGEX_KEYS or key.endswith(('_pattern', '_regex'))):
                yield ' > '.join('"%s"' % t for t in here), value
            else:
                for found in each_regex(value, here):
                    yield found
    elif isinstance(node, list):
        for index, value in enumerate(node):
            for found in each_regex(value, trail + ['item %d' % (index + 1)]):
                yield found


def line_parts(line):
    """A scoring line as (pattern name, where, points), or None if it has another shape."""
    if isinstance(line, (list, tuple)) and len(line) >= 3:
        return line[0], line[1], line[2]
    if isinstance(line, dict):
        name = line.get('pattern', line.get('name'))
        if name is not None and 'where' in line and 'points' in line:
            return name, line['where'], line['points']
    return None


def check_lines(lines, patterns, place, problems):
    if not isinstance(lines, list):
        return
    for line in lines:
        parts = line_parts(line)
        if parts is None:
            continue
        name, where, points = parts
        if name not in patterns:
            problems.append('job/settings.json: a scoring line in %s uses the pattern "%s", but "patterns" has no '
                            'pattern of that name. Check the spelling, or add the pattern.' % (place, name))
        if isinstance(where, str) and where not in WHERE_WORDS:
            match = re.match(r'^title with(?:out)? (\w+)$', where)
            if not match:
                problems.append('job/settings.json: a scoring line in %s looks in "%s". It can look in: %s, '
                                '"title with <pattern name>" or "title without <pattern name>".'
                                % (place, where, ', '.join(WHERE_WORDS)))
            elif match.group(1) not in patterns:
                problems.append('job/settings.json: a scoring line in %s says "%s", but "patterns" has no pattern '
                                'named "%s".' % (place, where, match.group(1)))
        if isinstance(points, bool) or not isinstance(points, (int, float)):
            problems.append('job/settings.json: a scoring line in %s gives "%s" as its points. Points are a '
                            'number, such as 2 or -1.5, without quotation marks.' % (place, points))


def balanced(query):
    """'' if the brackets and quotation marks of a PubMed search pair up, else what does not."""
    depth = 0
    for char in query:
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth < 0:
                return 'a closing bracket ")" comes before its opening bracket'
    if depth:
        return '%d opening bracket%s "(" never closed' % (depth, ' is' if depth == 1 else 's are')
    if query.count('[') != query.count(']'):
        return 'the square brackets do not pair up (%d "[" and %d "]")' % (query.count('['), query.count(']'))
    if query.count('"') % 2:
        return 'there is an odd number of quotation marks, so one phrase is never closed'
    return ''


def whole_number(value):
    return isinstance(value, int) and not isinstance(value, bool)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_settings(root, report):
    problems = []
    path = os.path.join(root, 'job', 'settings.json')
    if not os.path.exists(path):
        report.section('settings', ['job/settings.json is missing. The job reads every word, quota and address '
                                    'from it and cannot run without it.'], '')
        return None
    settings = load_json(root, path, problems, strict_keys=True)
    if settings is None:
        report.section('settings', problems, '')
        return None
    if not isinstance(settings, dict):
        report.section('settings', ['job/settings.json should be one block in curly brackets.'], '')
        return None

    # The file is public. Nothing private belongs in it.
    text = read_text(path)
    if re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}', text):
        problems.append('job/settings.json holds something that looks like an email address. The file is public, '
                        'and the job sends no address to anyone: take it out.')
    for key in re.findall(r'"([^"]*(?:api[_-]?key|token|secret|password)[^"]*)"\s*:\s*"[^"]+"', text, re.I):
        problems.append('job/settings.json holds a value under "%s". The file is public: a key or password never '
                        'goes in it. README.md says where a key goes.' % key)

    site = settings.get('site')
    if not isinstance(site, dict):
        problems.append('job/settings.json has no "site" block (name, cards a day, ...).')
    else:
        a_day = site.get('cards_a_day')
        if not whole_number(a_day) or not 1 <= a_day <= 20:
            problems.append('job/settings.json: "site" > "cards_a_day" is %r. It is a whole number from 1 to 20, '
                            'without quotation marks.' % (a_day,))
        on_return = site.get('cards_on_return')
        if on_return is not None and (not whole_number(on_return) or (whole_number(a_day) and on_return < a_day)):
            problems.append('job/settings.json: "site" > "cards_on_return" is %r. It is a whole number, and not '
                            'smaller than "cards_a_day".' % (on_return,))

    groups = settings.get('groups') if isinstance(settings.get('groups'), dict) else {}
    order = settings.get('group_order') if isinstance(settings.get('group_order'), list) else []
    patterns = settings.get('patterns') if isinstance(settings.get('patterns'), dict) else {}
    if not groups:
        problems.append('job/settings.json has no "groups" block, so no paper can be placed or scored.')
    if not patterns:
        problems.append('job/settings.json has no "patterns" block, so no paper can be scored.')
    for group in order:
        if group not in groups:
            problems.append('job/settings.json: "group_order" names "%s", but "groups" has no such group.' % group)
    for group in groups:
        if order and group not in order:
            problems.append('job/settings.json: the group "%s" is missing from "group_order", so the page would '
                            'never show it.' % group)

    searches = settings.get('searches')
    seen = set()
    if not isinstance(searches, list) or not searches:
        problems.append('job/settings.json has no "searches" list. Without a search the job finds nothing.')
        searches = []
    for index, search in enumerate(searches, 1):
        if not isinstance(search, dict):
            problems.append('job/settings.json: search number %d is not a block in curly brackets.' % index)
            continue
        ident = search.get('id')
        label = 'the search "%s"' % ident if ident else 'search number %d' % index
        if not ident or not isinstance(ident, str):
            problems.append('job/settings.json: search number %d has no "id".' % index)
        elif ident in seen:
            problems.append('job/settings.json: two searches have the id "%s".' % ident)
        else:
            seen.add(ident)
            if groups and ident not in groups:
                problems.append('job/settings.json: %s has no group of the same name in "groups", so its papers '
                                'could not be scored.' % label)
        query = search.get('query')
        if not isinstance(query, str) or not query.strip():
            problems.append('job/settings.json: %s has no "query".' % label)
        else:
            fault = balanced(query)
            if fault:
                problems.append('job/settings.json: in the query of %s, %s. PubMed would not say so: it would '
                                'quietly answer a different question.' % (label, fault))
        known = search.get('known_papers')
        if known is not None and (not isinstance(known, list) or any(not re.match(r'^\d+$', str(p)) for p in known)):
            problems.append('job/settings.json: "known_papers" of %s should be a list of PubMed IDs, digits only, '
                            'each in quotation marks.' % label)

    for ident, group in groups.items():
        if not isinstance(group, dict):
            problems.append('job/settings.json: the group "%s" is not a block in curly brackets.' % ident)
            continue
        for key in ('weekly_places', 'list_places'):
            places = group.get(key)
            if places is None and key == 'list_places':
                continue
            if not number(places) or places < 0:
                problems.append('job/settings.json: "groups" > "%s" > "%s" is %r. A quota is a number, zero or '
                                'more, without quotation marks.' % (ident, key, places))
        check_lines(group.get('lines'), patterns, 'the group "%s"' % ident, problems)
    check_lines(settings.get('lines_for_every_group'), patterns, '"lines_for_every_group"', problems)
    unless = settings.get('no_abstract', {}).get('unless_title_has') if isinstance(settings.get('no_abstract'), dict) else None
    for name in unless or []:
        if isinstance(name, str) and name not in patterns:
            problems.append('job/settings.json: "no_abstract" > "unless_title_has" names the pattern "%s", but '
                            '"patterns" has no pattern of that name.' % name)

    watch = settings.get('journal_watch')
    if isinstance(watch, dict):
        address = watch.get('address')
        if not isinstance(address, str) or not address.startswith('https://'):
            problems.append('job/settings.json: "journal_watch" > "address" should be a web address that starts '
                            'with https://.')
        for key in ('journals', 'core'):
            for journal in watch.get(key) or []:
                if not isinstance(journal, dict):
                    continue
                issns = journal.get('issns')
                if not isinstance(issns, list) or not issns:
                    problems.append('job/settings.json: the watched journal "%s" has no "issns" list.'
                                    % journal.get('name', '?'))
                    continue
                for issn in issns:
                    if not re.match(r'^\d{4}-\d{3}[\dXx]$', str(issn)):
                        problems.append('job/settings.json: the journal "%s" has the ISSN "%s". An ISSN looks '
                                        'like 1234-5678 (the last sign may be X).' % (journal.get('name', '?'), issn))
    else:
        problems.append('job/settings.json has no "journal_watch" block. The journal watch is one of the two '
                        'sources the job cannot do without.')

    limits = settings.get('limits')
    if isinstance(limits, dict):
        for key, value in limits.items():
            if not number(value) or value <= 0:
                problems.append('job/settings.json: "limits" > "%s" is %r. A limit is a number above zero.'
                                % (key, value))
    canary = settings.get('known_retraction')
    if canary is not None and not re.match(r'^\d+$', str(canary)):
        problems.append('job/settings.json: "known_retraction" should be one PubMed ID, digits only.')

    report.section('settings', problems, 'job/settings.json parses: %d searches, %d groups, %d named patterns'
                   % (len(searches), len(groups), len(patterns)))
    return settings


def check_reading(root, report):
    problems = []
    path = os.path.join(root, 'job', 'reading.json')
    if not os.path.exists(path):
        report.skipped('reading', 'job/reading.json is not here (the job then attaches no paper to a classic or a question)')
        return None
    reading = load_json(root, path, problems, strict_keys=True)
    classics, questions = [], []
    if isinstance(reading, dict):
        classics = reading.get('classics') if isinstance(reading.get('classics'), list) else []
        questions = reading.get('questions') if isinstance(reading.get('questions'), list) else []
        for work in classics:
            if not isinstance(work, dict) or not re.match(r'^\d+$', str(work.get('pmid', ''))):
                problems.append('job/reading.json: a classic has no PubMed ID, or one that is not digits only: %s.'
                                % json.dumps(work)[:80])
        ids = set()
        for question in questions:
            if not isinstance(question, dict) or not question.get('id'):
                problems.append('job/reading.json: a question has no "id".')
                continue
            if question['id'] in ids:
                problems.append('job/reading.json: two questions have the id "%s".' % question['id'])
            ids.add(question['id'])
            for pmid in question.get('pmids') or []:
                if not re.match(r'^\d+$', str(pmid)):
                    problems.append('job/reading.json: question %s lists "%s" as a PubMed ID. A PubMed ID is '
                                    'digits only.' % (question['id'], pmid))
    elif reading is not None:
        problems.append('job/reading.json should be one block in curly brackets.')
    report.section('reading', problems, 'job/reading.json parses: %d classics, %d questions' % (len(classics), len(questions)))
    return reading


def check_questions(root, reading, report):
    """The questions live in two files: what the page shows and what the job uses. They must agree."""
    path = os.path.join(root, 'data', 'questions.js')
    if not isinstance(reading, dict) or not os.path.exists(path):
        report.skipped('questions', 'data/questions.js or job/reading.json is not here, so they cannot be compared')
        return
    try:
        _call, args = read_call(read_text(path))
    except (OSError, UnicodeDecodeError, ValueError):
        report.skipped('questions', 'data/questions.js does not parse (see "data" below)')
        return
    shown = dict((q.get('id'), q) for q in (args[0] if args and isinstance(args[0], list) else []) if isinstance(q, dict))
    used = dict((q.get('id'), q) for q in reading.get('questions') or [] if isinstance(q, dict))
    problems = []
    squash = lambda text: ' '.join(str(text or '').split())
    for ident in sorted(set(shown) | set(used), key=str):
        if ident not in used:
            problems.append('The question %s is in data/questions.js but not in job/reading.json, so the job files '
                            'no new paper under it.' % ident)
        elif ident not in shown:
            problems.append('The question %s is in job/reading.json but not in data/questions.js, so the page has '
                            'no page for it.' % ident)
        else:
            for key, what in (('question', 'is worded differently'), ('phrase', 'has a different "phrase"')):
                if squash(shown[ident].get(key)) != squash(used[ident].get(key)):
                    problems.append('The question %s %s in data/questions.js and in job/reading.json. The two '
                                    'files must say the same: change both.' % (ident, what))
    report.section('questions', problems, '%d questions say the same in data/questions.js and job/reading.json' % len(shown))


def check_patterns(settings, reading, report):
    problems = []
    count = 0
    for source, tree in (('job/settings.json', settings), ('job/reading.json', reading)):
        if tree is None:
            continue
        for place, pattern in each_regex(tree, []):
            count += 1
            fault = compiles(pattern)
            if fault:
                problems.append('%s: the pattern at %s does not compile: %s. The pattern is: %s'
                                % (source, place, fault, pattern if len(pattern) < 200 else pattern[:200] + ' ...'))
            elif pattern == '' or re.search(r'(^|[^\\])\|\s*$|^\s*\||\|\|', pattern):
                problems.append('%s: the pattern at %s is empty, or has an empty choice (a "|" at one end, or two '
                                'together). It would match every paper.' % (source, place))
    if settings is None and reading is None:
        report.skipped('patterns', 'no settings to read patterns from')
    else:
        report.section('patterns', problems, '%d regular expressions compile' % count)


# ---------------------------------------------------------------- data

DAY_NAME = re.compile(r'^\d{4}-\d{2}-\d{2}\.js$')
MONTH_NAME = re.compile(r'^\d{4}-\d{2}\.js$')
STAMP = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')


def check_paper_lines(name, papers, problems):
    """Light checks on the paper lines of one day or month: each has an id and a title, none holds an abstract."""
    if not isinstance(papers, list):
        problems.append('%s: "papers" should be a list.' % name)
        return 0
    faults = 0
    for paper in papers:
        if not isinstance(paper, dict) or not paper.get('id') or 't' not in paper:
            faults += 1
            continue
        if 'abstract' in paper or 'ab' in paper:
            problems.append('%s: the paper %s carries an abstract. Abstracts are never stored here: most are under '
                            'copyright, and one complaint can take the whole site down.' % (name, paper['id']))
        quote = paper.get('q')
        if isinstance(quote, dict) and len(str(quote.get('s', ''))) > SENTENCE:
            problems.append('%s: the quoted sentence of the paper %s is %d characters long. At most one sentence '
                            'of an abstract may be stored.' % (name, paper['id'], len(str(quote.get('s', '')))))
    if faults:
        problems.append('%s: %d paper line%s no "id" or no title "t".' % (name, faults, ' has' if faults == 1 else 's have'))
    return len(papers)


def check_data(root, report):
    problems = []
    data = os.path.join(root, 'data')
    if not os.path.isdir(data):
        report.section('data', ['The folder data/ is missing, so the page has nothing to show. Run the job once: '
                                'python3 job/refresh.py'], '')
        return
    files = 0
    papers = 0
    status = None
    for path, size in walk(data):
        name = rel(root, path)
        base = os.path.basename(path)
        if os.path.basename(os.path.dirname(path)) == 'months':
            if size > BIG_MONTH:
                problems.append('%s is %s. A month of papers joined into one file stays under 3 MB, or a phone on a '
                                'weak signal cannot step back to it. Find out why it grew: one line a paper is '
                                'about 450 bytes.' % (name, size_words(size)))
            elif size > NEARLY_BIG_MONTH:
                report.note('%s is %s, close to the 3 MB limit for a month file.' % (name, size_words(size)))
        elif size > BIG_FILE:
            problems.append('%s is %s. Files in data/ stay under 1 MB (a joined month under 3 MB): a phone on a weak '
                            'signal has to load them. Split it, or find out why it grew.' % (name, size_words(size)))
        elif size > NEARLY_BIG:
            report.note('%s is %s, close to the 1 MB limit for a data file.' % (name, size_words(size)))
        if not base.endswith('.js'):
            if not base.endswith(('.txt', '.md', '.json')):
                report.note('%s is in data/ but is not a data file of the page.' % name)
            continue
        files += 1
        try:
            call, args = read_call(read_text(path))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            problems.append('%s does not parse: %s. Every data file is one call, like DESK.day({...}); with '
                            'JSON inside the brackets. The page would stop at this file.' % (name, error))
            continue
        first = args[0] if args else None
        folder = os.path.basename(os.path.dirname(path))
        if base == 'status.js' and folder == 'data':
            status = first
        elif folder == 'days':
            if not DAY_NAME.match(base):
                problems.append('%s: a day file is named like 2026-12-30.js.' % name)
            elif not isinstance(first, dict) or first.get('day') != base[:-3]:
                problems.append('%s: the day written inside the file is not the day in its name.' % name)
            if isinstance(first, dict):
                papers += check_paper_lines(name, first.get('papers'), problems)
        elif folder in ('months', 'cards'):
            if not MONTH_NAME.match(base):
                problems.append('%s: a month file is named like 2026-11.js.' % name)
            elif not isinstance(first, dict) or first.get('month') != base[:-3]:
                problems.append('%s: the month written inside the file is not the month in its name.' % name)
            if isinstance(first, dict) and folder == 'cards':
                check_paper_lines(name, first.get('papers'), problems)
            if isinstance(first, dict) and folder == 'months':
                for day in first.get('days') or []:
                    if isinstance(day, dict):
                        papers += check_paper_lines('%s, day %s' % (name, day.get('day')), day.get('papers'), problems)

    if status is None:
        problems.append('data/status.js is missing or does not parse. The page reads it first and cannot start '
                        'without it. Run the job once: python3 job/refresh.py')
    elif not isinstance(status, dict):
        problems.append('data/status.js should hold one block in curly brackets.')
    else:
        if not STAMP.match(str(status.get('run', ''))):
            problems.append('data/status.js: "run" is %r. It is the time stamp of the last run, like '
                            '2026-12-30T07:41:12Z. The workflow looks for exactly that text on the public page.'
                            % (status.get('run'),))
        if not isinstance(status.get('ok'), bool):
            problems.append('data/status.js: "ok" should be true or false.')
        listed = status.get('files') if isinstance(status.get('files'), dict) else {}
        for kind in ('days', 'months', 'cards'):
            folder = os.path.join(data, kind)
            on_disk = set(n[:-3] for n in os.listdir(folder) if n.endswith('.js')) if os.path.isdir(folder) else set()
            named = set(str(n) for n in listed.get(kind) or [])
            for missing in sorted(named - on_disk)[:5]:
                problems.append('data/status.js lists data/%s/%s.js, but that file is not there. The page would '
                                'ask for it and get nothing.' % (kind, missing))
            unlisted = sorted(on_disk - named)
            if unlisted and listed:
                report.note('%d file%s in data/%s not listed in data/status.js (for example %s.js), so the page '
                            'will not load %s.' % (len(unlisted), ' is' if len(unlisted) == 1 else 's are', kind,
                                                   unlisted[0], 'it' if len(unlisted) == 1 else 'them'))
        if status.get('ok') is False:
            report.note('The last run failed. Its own words: %s' % (str(status.get('cause') or 'no cause given')[:300]))

    for name in ('state.json', 'learned.json'):
        path = os.path.join(root, 'job', name)
        if os.path.exists(path):
            load_json(root, path, problems)
            if name == 'state.json' and os.path.getsize(path) > STATE_SIZE:
                report.note('job/state.json is %s. It is the memory of the job and is meant to stay under 100 KB; '
                            'something in it is growing.' % size_words(os.path.getsize(path)))
    report.section('data', problems, '%d data files parse, holding %d paper lines; none is over its size limit' % (files, papers))


def check_sizes(root, report):
    problems = []
    most = (0, '')
    for folder, names, files in os.walk(root):
        names[:] = [n for n in names if n not in SKIP_FOLDERS]
        entries = len(names) + len(files)
        if entries > most[0]:
            most = (entries, rel(root, folder))
        if entries > FULL_FOLDER:
            problems.append('The folder %s holds %d files. GitHub handles at most %d in one folder well. Finished '
                            'months should have been joined into one file each: see job/lib/store.py.'
                            % (rel(root, folder), entries, FULL_FOLDER))
        elif entries > NEARLY_FULL:
            report.note('The folder %s holds %d files, close to the limit of %d.' % (rel(root, folder), entries, FULL_FOLDER))
    total = 0
    for path, size in walk(root):
        total += size
        if size > HUGE_FILE:
            problems.append('%s is %s. GitHub refuses files of 100 MB.' % (rel(root, path), size_words(size)))
        elif size > BIG_FILE and not rel(root, path).startswith('data/'):
            report.note('%s is %s. GitHub advises files under 1 MB.' % (rel(root, path), size_words(size)))
    if total > 800 * 1000 * 1000:
        problems.append('The files here add up to %s. A GitHub Pages site may be 1 GB at most.' % size_words(total))
    report.section('sizes', problems, '%s in all; the fullest folder (%s) holds %d files'
                   % (size_words(total), most[1] or '.', most[0]))


# ---------------------------------------------------------------- privacy

# An address at example.org or a no-reply address names nobody. The home folders of GitHub's own computers do not either.
EMAIL = re.compile(r'(?<![\w.%+-])[A-Za-z0-9._%+-]+@(?!example\.org\b|users\.noreply\.github\.com\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b')
HOME_FOLDER = re.compile(r'(?<![\w.])(?:/Users/|/home/|[A-Z]:\\{1,2}Users\\{1,2})(?!runner\b)\w[\w.-]*')
GITHUB_KEY = re.compile(r'\b(?:github_pat_|gh[pousr]_)(?!invented|standin)[A-Za-z0-9_]{20,}')


def personal_marks(text):
    """What in this text could name the reader or open their account: (words for it, where). The thing itself is not repeated."""
    out = []
    for pattern, what in ((EMAIL, 'an email address'), (HOME_FOLDER, 'the path of somebody\'s home folder'),
                          (GITHUB_KEY, 'what looks like a GitHub key')):
        found = pattern.search(text)
        if found:
            out.append((what, found.start()))
    return out


def check_privacy(root, report):
    """The page is public. Nothing in it may speak about what the reader has or has read."""
    problems = []
    # Written in two halves so that this file does not find itself.
    phrases = ['in your ' + 'library', 'you ' + 'own', 'your ' + 'folder']
    count = 0
    for path, size in walk(root):
        ending = os.path.splitext(path)[1].lower()
        if ending not in TEXT_ENDINGS or size > 5 * BIG_FILE:
            continue
        try:
            text = read_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        count += 1
        low = text.lower()
        for phrase in phrases:
            at = low.find(phrase)
            if at != -1:
                line = low.count('\n', 0, at) + 1
                problems.append('%s, line %d, says "%s". Nothing public may say what the reader has, kept or '
                                'read: reword it.' % (rel(root, path), line, phrase))
        for what, found in personal_marks(text):
            problems.append('%s, line %d, holds %s. The repository is public: take it out.'
                            % (rel(root, path), text.count('\n', 0, found) + 1, what))
    report.section('privacy', problems, '%d text files say nothing about what the reader has or has read' % count)


# ---------------------------------------------------------------- the tests

def check_tests(root, report, wanted):
    runner = os.path.join(root, 'tests', 'run.py')
    if not wanted:
        report.skipped('tests', 'left out (--no-tests)')
        return
    if os.environ.get('READING_DESK_CHECK'):
        report.skipped('tests', 'left out: this check was started by the tests themselves')
        return
    if not os.path.exists(runner):
        report.section('tests', ['tests/run.py is missing, so nothing proves that the code still works. '
                                 'Bring the tests/ folder back from an earlier commit.'], '')
        return
    env = dict(os.environ)
    env['READING_DESK_CHECK'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    started = time.time()
    try:
        done = subprocess.run([sys.executable, '-W', 'error', runner], cwd=root, env=env, timeout=TEST_SECONDS,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        report.section('tests', ['tests/run.py was still running after %d seconds and was stopped. The tests are '
                                 'meant to take under a minute and to use saved replies only: one of them is '
                                 'probably waiting for the network.' % TEST_SECONDS], '')
        return
    except OSError as error:
        report.section('tests', ['tests/run.py could not be started: %s.' % error], '')
        return
    seconds = time.time() - started
    output = done.stdout.decode('utf-8', 'replace').rstrip().split('\n')
    if done.returncode != 0:
        tail = '\n'.join('      ' + line for line in output[-40:])
        report.section('tests', ['tests/run.py failed (status %d). The end of what it said:\n%s'
                                 % (done.returncode, tail)], '')
        return
    if seconds > 60:
        report.note('tests/run.py took %d seconds. It is meant to take under a minute.' % seconds)
    last = output[-1].strip() if output and output[-1].strip() else 'no failures'
    report.section('tests', [], 'tests/run.py passes in %d seconds (%s)' % (seconds, last[:80]))


def check_files(root, report):
    problems = []
    needed = (('index.html', 'the page itself'),
              ('.nojekyll', 'an empty file that tells GitHub to publish the files as they are'),
              ('job/refresh.py', 'the daily job'),
              ('README.md', 'the page that explains all this'),
              ('REPAIR.md', 'the repair prompt; the alarm issue quotes it'))
    for name, what in needed:
        if not os.path.exists(os.path.join(root, name)):
            problems.append('%s is missing (%s).' % (name, what))
    report.section('files', problems, 'the files the site cannot do without are all here')


# ---------------------------------------------------------------- main

def main(argv):
    root = os.path.dirname(HERE)
    tests = True
    args = list(argv[1:])
    while args:
        arg = args.pop(0)
        if arg == '--root' and args:
            root = os.path.abspath(args.pop(0))
        elif arg == '--no-tests':
            tests = False
        else:
            print(__doc__)
            return 2
    started = time.time()
    now = datetime.datetime.now(datetime.timezone.utc)
    print('Reading Desk, offline check. %s UTC, Python %d.%d.%d.'
          % (now.strftime('%d %B %Y %H:%M'), sys.version_info[0], sys.version_info[1], sys.version_info[2]))
    print('No network is used. One line for each thing looked at:')
    print()
    if sys.version_info < (3, 9):
        print('This check needs Python 3.9 or later. This is Python %d.%d.' % (sys.version_info[0], sys.version_info[1]))
        return 1
    report = Report()
    check_files(root, report)
    check_code(root, report)
    check_workflows(root, report)
    settings = check_settings(root, report)
    reading = check_reading(root, report)
    check_questions(root, reading, report)
    check_patterns(settings, reading, report)
    check_data(root, report)
    check_sizes(root, report)
    check_privacy(root, report)
    check_tests(root, report, tests)
    for line in report.lines:
        print(line)
    print()
    if report.notes:
        print('Worth knowing (not faults):')
        for note in report.notes:
            print(' - ' + note)
        print()
    if report.wrong:
        print('What is wrong (%d):' % len(report.wrong))
        for index, problem in enumerate(report.wrong, 1):
            print('%2d. %s' % (index, problem))
        print()
        print('README.md says where each thing lives. REPAIR.md is a ready-made message for an AI assistant:')
        print('give it that file together with this report.')
    else:
        print('Nothing is wrong.')
    print('Took %.1f seconds.' % (time.time() - started))
    return 1 if report.wrong else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
