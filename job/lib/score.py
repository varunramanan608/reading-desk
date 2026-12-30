"""Points for one paper.

The points are named lines in job/settings.json: a word pattern, where it must appear and
what it is worth. This module reads the lines and adds them up. It never touches the
network or the clock. To change what the page shows, change the settings file, not this
code.

    scorer = Scorer(settings, learned)      learned: the content of job/learned.json, or None
    scorer.excluded(paper)   -> why it can never be a card ('' if it can)
    scorer.must_card(paper)  -> True if its title is on the always-card list
    scorer.groups(paper)     -> the groups it belongs to, in display order
    scorer.score(paper)      -> {group: points}
    scorer.explain(paper, g) -> [(line name, points)] behind the score in group g
    scorer.topic(paper)      -> the focus topic for the card's heading, e.g. "OCD"

A paper is a dict in the job's shape: title, abstract (PubMed's sections or one string),
journal, issn, pubtypes, language, found_by, preprint, created.

The learned line is one more line, the same in every group. Its file, job/learned.json, is
    {"intercept": x, "weights": {"name": w, ...}, "mean": m, "sd": s}
and its value for a paper is (p - mean) / sd, where p = 1 / (1 + exp(-(intercept + the
weights of the names the paper has))). learned_features() says what the names are. The
settings give the weight it is multiplied by. No file, or a file that cannot be read,
counts zero. The file may also hold "title_only": a second model of the same shape, trained
on titles alone. A paper without an abstract (under 200 characters) is judged by it, on
its title; when the file has none, by the main model on its title.
"""
import html
import json
import math
import re

INLINE_TAGS = re.compile(r'</?(?:i|b|u|sub|sup|em|strong)\s*/?>')
JATS_TAGS = re.compile(r'</?jats:[A-Za-z0-9-]+[^<>]*>')
WORD = re.compile(r'[a-z0-9]+')
WHERE_WORDS = {
    'title': 'in the title',
    'abstract': 'in the abstract',
    'abstract twice': 'twice in the abstract',
    'anywhere': 'in the title or abstract',
}
WITHOUT = re.compile(r'title without (\w+)$')
WITH = re.compile(r'title with (\w+)$')


def clean(text):
    """Text ready for matching: entities decoded, the seven inline tags dropped, spaces collapsed."""
    return re.sub(r'\s+', ' ', INLINE_TAGS.sub('', html.unescape(text or ''))).strip()


def title_of(paper):
    return clean(paper.get('title') or paper.get('t') or '')


def abstract_of(paper):
    """The abstract as one string. PubMed gives labelled sections; other sources give one string."""
    abstract = paper.get('abstract')
    if not abstract:
        return ''
    if isinstance(abstract, str):
        text = abstract
    else:
        parts = []
        for part in abstract:
            if isinstance(part, dict):
                parts.append(part.get('text') or '')
            else:
                parts.append(str(part))
        text = ' '.join(parts)
    return clean(JATS_TAGS.sub(' ', text))


def is_preprint(paper):
    return bool(paper.get('preprint') or paper.get('pre') or 'Preprint' in (paper.get('pubtypes') or []))


def found_by(paper):
    found = paper.get('found_by')
    if found is None:
        found = paper.get('by')
    return list(found or [])


def learned_features(title, abstract):
    """What the learned line can weigh for one paper, as a set of names.

    "word"            the word is in the title or the abstract
    "two words"       the two words stand next to each other in the title or the abstract
    "title:word"      the word is in the title
    "title:two words" the two words stand next to each other in the title
    Words are runs of letters and digits in lower case. Whoever trains the weights must
    build its features with this same function.
    """
    t = WORD.findall(clean(title).lower())
    a = WORD.findall(clean(abstract).lower())
    names = set(t)
    names.update(a)
    t_pairs = [' '.join(pair) for pair in zip(t, t[1:])]
    names.update(t_pairs)
    names.update(' '.join(pair) for pair in zip(a, a[1:]))
    names.update('title:' + word for word in t)
    names.update('title:' + pair for pair in t_pairs)
    return names


def paper_features(paper):
    """learned_features() for a paper record: its title and abstract, cleaned as the scorer cleans them."""
    return learned_features(title_of(paper), abstract_of(paper))


def check_learned(model):
    """Return the model if it has the right shape, else None. A wrong file counts zero; it never stops the job."""
    try:
        if not isinstance(model, dict) or not isinstance(model['weights'], dict):
            return None
        numbers = [model['intercept'], model['mean'], model['sd']] + list(model['weights'].values())
        for number in numbers:
            if isinstance(number, bool) or not isinstance(number, (int, float)) or number != number:
                return None
        if model['sd'] <= 0:
            return None
        return model
    except (KeyError, TypeError):
        return None


def load_learned(path):
    """Read job/learned.json. Missing, unreadable or misshapen: None, which counts zero."""
    try:
        with open(path, encoding='utf-8') as f:
            return check_learned(json.load(f))
    except (OSError, ValueError):
        return None


def add_months(day, months):
    """'2027-01-15' plus 6 months -> '2027-07-15'. Text in, text out; only used to compare dates."""
    try:
        year, month = int(day[0:4]), int(day[5:7])
    except (ValueError, TypeError):
        return ''
    month += months
    while month > 12:
        year, month = year + 1, month - 12
    return '%04d-%02d%s' % (year, month, day[7:])


def show_points(points):
    """3.0 -> '3', 1.5 -> '1.5', -2.0 -> '-2'."""
    text = ('%.2f' % points).rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


NEEDED = ('patterns', 'groups', 'lines_for_every_group', 'case_report', 'no_abstract', 'never_card', 'always_card',
          'journal_tiers', 'bar', 'learned_line')


def compile_pattern(name, pattern):
    """A regular expression from the settings, matched without regard to capitals. A broken one is named."""
    try:
        return re.compile(pattern, re.I)
    except (re.error, TypeError) as error:
        raise ValueError('settings: the pattern "%s" is not a regular expression that works (%s)' % (name, error))


class Scorer:
    def __init__(self, settings, learned=None):
        """Read the settings once. A settings file that cannot work stops here, with the reason in plain words."""
        missing = [name for name in NEEDED if name not in settings]
        if missing or 'focus' not in settings.get('groups', {}):
            raise ValueError('settings: missing %s' % ', '.join('"%s"' % name for name in missing or ['groups > focus']))
        self.settings = settings
        self.patterns = {name: compile_pattern(name, pattern) for name, pattern in settings['patterns'].items()}
        self.plain = settings.get('plain_names') or {}
        self.order = [g for g in settings.get('group_order') or settings['groups'] if g in settings['groups']]
        self.group = settings['groups']
        self.base_lines = [tuple(line) for line in settings['lines_for_every_group']]
        for line in self.base_lines + [tuple(l) for g in self.order for l in self.group[g]['lines']]:
            self._check_line(line)
        self.case = compile_pattern('case_report > title', settings['case_report']['title'])
        self.case_points = settings['case_report']['points']
        no_abstract = settings['no_abstract']
        self.short_abstract = no_abstract.get('under_chars', 200)
        self.no_abstract_points = no_abstract['points']
        self.no_abstract_then = no_abstract['points_then']
        self.no_abstract_names = list(no_abstract['unless_title_has'])
        for name in self.no_abstract_names:
            if name not in self.patterns:
                raise ValueError('settings: no_abstract names the unknown pattern "%s"' % name)

        never = settings['never_card']
        self.never_titles = [(reason, compile_pattern('never_card > titles > ' + reason, pattern))
                             for reason, pattern in never['titles'].items()]
        self.never_types = dict(never['publication_types'])
        self.language = never.get('language', 'eng')
        always = settings['always_card']
        self.always = [(compile_pattern('always_card > %s > method' % key, always[key]['method']),
                        compile_pattern('always_card > %s > condition' % key, always[key]['condition']))
                       for key in ('a', 'b') if key in always]
        self.always_except = compile_pattern('always_card > except_title', always['except_title'])

        self.tier = {}
        for tier, names in settings['journal_tiers'].items():
            for name in names:
                self.tier[name] = int(tier)
        # The journal watch gets a journal's full name; the tiers use PubMed's short name.
        self.short_by_issn, self.short_by_name = {}, {}
        for journal in (settings.get('journal_watch') or {}).get('journals', []):
            if journal.get('short'):
                self.short_by_name[journal['name'].lower()] = journal['short']
                for issn in journal.get('issns', []):
                    self.short_by_issn[issn.upper()] = journal['short']

        self.place_at = settings['bar'].get('place_at', 2.5)
        self.topics = [(label, compile_pattern('focus topic ' + label, pattern))
                       for label, pattern in self.group['focus'].get('topics', [])]

        season = settings.get('season_words') or {}
        self.season_points = season.get('points', 0)
        self.season = []
        for entry in (season.get('words') or [])[:season.get('max', 3)]:
            if isinstance(entry, dict) and entry.get('word') and entry.get('since'):
                until = add_months(entry['since'], season.get('expire_after_months', 6))
                pattern = re.compile(r'(?<![A-Za-z0-9])' + re.escape(entry['word'].strip()) + r'(?![A-Za-z0-9])', re.I)
                self.season.append((entry['word'].strip(), entry['since'], until, pattern))

        self.learned_weight = settings['learned_line']['weight']
        if isinstance(learned, str):
            learned = load_learned(learned)
        self.model = check_learned(learned)

    def _check_line(self, line):
        name, where = line[0], line[1]
        if name not in self.patterns:
            raise ValueError('settings: a points line names the unknown pattern "%s"' % name)
        if where not in WHERE_WORDS:
            match = WITHOUT.match(where) or WITH.match(where)
            if not match or match.group(1) not in self.patterns:
                raise ValueError('settings: a points line has the unknown place "%s"' % where)

    # ---------------------------------------------------------------- one line

    def hit(self, name, where, title, abstract):
        """Does the line (pattern name, where) fire on this title and abstract?"""
        pattern = self.patterns[name]
        if where == 'title':
            return bool(pattern.search(title))
        if where == 'abstract':
            return not pattern.search(title) and bool(pattern.search(abstract))
        if where == 'abstract twice':
            return not pattern.search(title) and len(pattern.findall(abstract)) >= 2
        if where == 'anywhere':
            return bool(pattern.search(title) or pattern.search(abstract))
        together = WITH.match(where)
        if together:
            return bool(pattern.search(title)) and bool(self.patterns[together.group(1)].search(title))
        other = WITHOUT.match(where).group(1)
        return bool(pattern.search(title)) and not self.patterns[other].search(title)

    def line_name(self, name, where):
        plain = self.plain.get(name) or name.replace('_', ' ')
        if where in WHERE_WORDS:
            return '%s %s' % (plain, WHERE_WORDS[where])
        together = WITH.match(where)
        if together:
            other = together.group(1)
            return '%s in the title together with %s' % (plain, self.plain.get(other) or other.replace('_', ' '))
        other = WITHOUT.match(where).group(1)
        return '%s in the title without %s' % (plain, self.plain.get(other) or other.replace('_', ' '))

    # ---------------------------------------------------------------- never and always

    def _never(self, paper):
        """The never-card rules that need only the paper itself."""
        if paper.get('meeting'):
            return 'meeting'
        title = title_of(paper)
        for reason, pattern in self.never_titles:
            if pattern.search(title):
                return reason
        if title.startswith('['):
            return 'language'
        language = paper.get('language')
        if language is None:
            language = paper.get('lang')
        if isinstance(language, str):
            language = [language]
        if language and self.language not in language:
            return 'language'
        for pubtype in paper.get('pubtypes') or paper.get('pt') or []:
            if pubtype in self.never_types:
                return self.never_types[pubtype] or 'type'
        return ''

    def excluded(self, paper):
        """Why this paper can never be a card, or ''. These reasons win over everything."""
        reason = self._never(paper)
        if reason:
            return reason
        if is_preprint(paper) and not self.groups(paper):
            return 'preprint outside focus'
        return ''

    def must_card(self, paper):
        """True if the title is on the always-card list. The title alone decides."""
        title = title_of(paper)
        if self.always_except.search(title):
            return False
        if not any(method.search(title) and condition.search(title) for method, condition in self.always):
            return False
        return not self._never(paper)

    # ---------------------------------------------------------------- groups

    def journal_tier(self, paper):
        """(tier, short name) of the paper's journal; tier 0 if it is not listed."""
        name = (paper.get('journal') or paper.get('j') or '').rstrip('.')
        if name in self.tier:
            return self.tier[name], name
        for issn in paper.get('issn') or []:
            short = self.short_by_issn.get(str(issn).upper())
            if short:
                return self.tier.get(short, 0), short
        for full in (name, paper.get('journal_full') or ''):
            short = self.short_by_name.get(full.lower())
            if short:
                return self.tier.get(short, 0), short
        return 0, name

    def _own_points(self, group, title, abstract):
        return sum(points for name, where, points in self.group[group]['lines'] if self.hit(name, where, title, abstract))

    def groups(self, paper):
        """The groups a paper belongs to.

        Every group whose search found it. A paper that no search found (journal watch,
        preprint server) joins each group whose own lines give it place_at points or more,
        and the focus if its title is on the always-card list. A group may set its own
        place_at, and may ask for a journal of a given tier (place_needs_tier): the leading
        journals do both, because that search goes by journal, not by subject.
        A preprint can be in the focus only.
        """
        found = set(found_by(paper))
        ids = [g for g in self.order if g in found]
        if not ids:
            title, abstract = title_of(paper), abstract_of(paper)
            tier = self.journal_tier(paper)[0]
            ids = []
            for g in self.order:
                if tier < self.group[g].get('place_needs_tier', 0):
                    continue
                if self._own_points(g, title, abstract) >= self.group[g].get('place_at', self.place_at):
                    ids.append(g)
            if 'focus' not in ids and self.must_card(paper):
                ids.insert(0, 'focus')
        if is_preprint(paper):
            return ['focus'] if 'focus' in ids or self.must_card(paper) else []
        return ids

    # ---------------------------------------------------------------- points

    def learned(self, paper):
        """The learned line: a logistic model on words, standardised. 0.0 without a model."""
        model = self.model
        if not model:
            return 0.0
        names = paper_features(paper)
        if len(abstract_of(paper)) < 200:
            # No abstract: judge the paper on its title, with the second model that was trained on titles
            # alone, so that it is never marked down for having no abstract. Without that model, use the main one.
            names = learned_features(title_of(paper), '')
            model = check_learned(model.get('title_only')) or model
        weights = model['weights']
        # fsum gives the same total whatever order the names come in, so two runs always agree
        z = model['intercept'] + math.fsum(weights[name] for name in names if name in weights)
        z = max(-60.0, min(60.0, z))
        probability = 1.0 / (1.0 + math.exp(-z))
        return (probability - model['mean']) / model['sd']

    def _shared_lines(self, paper, title, abstract):
        """Lines that count the same in every group."""
        lines = []
        for name, where, points in self.base_lines:
            if self.hit(name, where, title, abstract):
                lines.append((self.line_name(name, where), points))
        if self.case.search(title):
            lines.append(('a case report', self.case_points))
        if len(abstract) < self.short_abstract:
            if any(self.patterns[name].search(title) for name in self.no_abstract_names):
                lines.append(('no abstract so judged on its title', self.no_abstract_then))
            elif self.no_abstract_points:
                lines.append(('no abstract', self.no_abstract_points))
        created = paper.get('created') or paper.get('entrez') or ''
        for word, since, until, pattern in self.season:
            if since <= created < until and pattern.search(title):
                lines.append(('the season word "%s" in the title' % word, self.season_points))
        if self.model:
            lines.append(('the learned line', round(self.learned_weight * self.learned(paper), 2)))
        return lines

    def _group_lines(self, group, paper, title, abstract, shared):
        settings = self.group[group]
        lines = []
        for name, where, points in settings['lines']:
            if self.hit(name, where, title, abstract):
                lines.append((self.line_name(name, where), points))
        lines.extend(shared)
        # The name of a journal earns nothing in the focus, whatever the settings say.
        if group != 'focus' and settings.get('journal_points'):
            tier, short = self.journal_tier(paper)
            if tier:
                lines.append(('the journal %s' % short, round(settings['journal_points'] * tier, 2)))
        return [(name, float(points)) for name, points in lines if points]

    def explain(self, paper, group):
        """[(line name, points)] for every line that counted in this group. They add up to the score."""
        if group not in self.group:
            return []
        title, abstract = title_of(paper), abstract_of(paper)
        return self._group_lines(group, paper, title, abstract, self._shared_lines(paper, title, abstract))

    def score(self, paper):
        """{group: points} for every group the paper belongs to."""
        groups = self.groups(paper)
        if not groups:
            return {}
        title, abstract = title_of(paper), abstract_of(paper)
        shared = self._shared_lines(paper, title, abstract)
        out = {}
        for group in groups:
            total = sum(points for name, points in self._group_lines(group, paper, title, abstract, shared))
            out[group] = round(total, 2) + 0.0      # adding 0.0 turns a "-0.0" into "0.0"
        return out

    def topic(self, paper):
        """The first focus topic named in the title, else in the abstract, else ''."""
        title = title_of(paper)
        for label, pattern in self.topics:
            if pattern.search(title):
                return label
        abstract = abstract_of(paper)
        for label, pattern in self.topics:
            if pattern.search(abstract):
                return label
        return ''
