"""The bars: how many points a paper needs today, and the verdict on one paper.

Quotas, not a cut-off. Each group has a number of places a week (job/settings.json).
Every day each group ranks its papers of the last 90 days: most points first, then found
by more searches, then newest. The bar is the paper in the last place the quota allows.
If twice as many papers are published next year, the bar rises and the reading load stays
the same.

    bars = set_bars(history_lines, day, settings)
    verdict = judge(line, bars, settings, must)          -> {"card", "m", "list", "why"}

history_lines are the log lines of the days before `day` (each with its "day").
`line` is today's log line with "g" (points by group), "by" (searches) and, if it can
never be a card, "x".
"""
import datetime

try:
    from . import score as _score
except ImportError:      # the modules are also used straight from this folder
    import score as _score

NEVER_WORDS = {
    'protocol': 'it is a study protocol, with no results yet',
    'correction': 'it is a correction or retraction notice, not a paper',
    'bibliometric': 'it is a bibliometric analysis',
    'language': 'it is not in English',
    'type': 'its publication type is on the never-card list',
    'meeting': 'it is a meeting abstract from a conference supplement',
    'off topic': 'a search word is used here in another sense',
    'preprint outside focus': 'it is a preprint outside the focus',
    'preprint quota': 'it is a preprint, and the week already had its share of preprints',
}
ALWAYS_WORDS = 'its title pairs brain stimulation, surgery or recording with a condition in the focus'


def add_days(day, n):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


def days_between(early, late):
    return (datetime.date.fromisoformat(late) - datetime.date.fromisoformat(early)).days


def _filed(line):
    """The day a line was filed under, as YYYY-MM-DD, or '' if it does not say."""
    day = line.get('day') or line.get('d') or ''
    return day if len(day) == 10 else ''


def searches_of(line):
    """How many searches found a paper. One that no search found counts the groups it was placed in instead."""
    return len(line.get('by') or line.get('g') or [])


def _places(per_week, history_days, window):
    """Places in the ranking for a weekly quota: 13 weeks' worth for a full window, less in proportion."""
    if history_days >= window:
        return max(1, int(per_week * int(window / 7.0 + 0.5) + 0.5))
    return max(1, int(per_week * history_days / 7.0 + 0.5))


def _sd(values, least):
    if len(values) < 2:
        return least
    mean = sum(values) / len(values)
    spread = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
    return max(least, spread)


def set_bars(history_lines, day, settings):
    """Today's bars from the lines of the days before `day`.

    Returns {"card": {group: [points, searches]}, "list": {...}, "sd": {group: number},
             "history_days": n, "preprint_cards": n}.
    A group with no ranked paper in the window gets no bar: nothing in it can clear by points
    until there is something to rank against. "preprint_cards" counts the preprints that
    had a card in the seven days before `day`, not counting always-shown titles; judge()
    adds to it as it gives cards, so pass the same bars to every judge() call of a run.
    """
    rules = settings['bar']
    window = rules.get('window_days', 90)
    first = add_days(day, -window)
    week_ago = add_days(day, -7)
    ranked_lines, earliest, recent_preprints = [], None, []
    for line in history_lines:
        filed = _filed(line)
        if filed and not (first <= filed < day):
            continue
        if filed and (earliest is None or filed < earliest):
            earliest = filed
        if line.get('merged_into'):
            continue
        if line.get('card') and line.get('pre') and filed >= week_ago:
            recent_preprints.append(line)
        if not line.get('x'):
            ranked_lines.append(line)
    if earliest:
        history_days = min(window, days_between(earliest, day))
        if history_days >= window - 3:
            history_days = window       # a quiet day or two at the far end is not a shorter history
    else:
        history_days = window if ranked_lines else 0

    bars = {'card': {}, 'list': {}, 'sd': {}, 'history_days': history_days, 'preprint_cards': 0}
    times = rules.get('sd_places_times', 4)
    least = rules.get('min_sd', 0.5)
    for group in settings['group_order']:
        quota = settings['groups'][group]
        ranked = []
        for line in ranked_lines:
            points = (line.get('g') or {}).get(group)
            if points is not None:
                ranked.append((points, searches_of(line), line.get('d') or ''))
        if not ranked:
            continue
        ranked.sort(reverse=True)
        card_place = min(len(ranked), _places(quota['weekly_places'], history_days, window))
        list_place = min(len(ranked), _places(quota.get('list_places', 8), history_days, window))
        best = ranked[:_places(quota['weekly_places'] * times, history_days, window)]
        bars['card'][group] = [ranked[card_place - 1][0], ranked[card_place - 1][1]]
        bars['list'][group] = [ranked[list_place - 1][0], ranked[list_place - 1][1]]
        bars['sd'][group] = round(_sd([entry[0] for entry in best], least), 3)

    if recent_preprints:
        scorer = _score.Scorer(settings, None)
        bars['preprint_cards'] = sum(1 for line in recent_preprints if not scorer.must_card({'title': line.get('t') or ''}))
    return bars


def _group_words(settings, group):
    """A group's label as it reads inside a sentence: "your focus", "the leading journals"."""
    label = settings['groups'].get(group, {}).get('label') or group
    if label.startswith('From '):
        label = label[5:]
    if len(label) > 1 and label[1:2].islower():
        label = label[0].lower() + label[1:]
    return label


def _points_for(explain, group):
    """The second sentence of "why": the lines behind the score."""
    if explain is None:
        return ''
    lines = explain.get(group) if isinstance(explain, dict) else explain(group)
    if not lines:
        return ''
    return ' Points for: ' + ', '.join('%s %s' % (name, _score.show_points(points)) for name, points in lines) + '.'


def _against(points, searches, bar):
    """ "7.5 points against 5.5"; when the points are level, the number of searches that found it decides."""
    show = _score.show_points
    mine = '%s %s' % (show(points), 'point' if points == 1 else 'points')
    if points != bar[0]:
        return '%s against %s' % (mine, show(bar[0]))
    return '%s, level with the bar, %s found by %d %s against the bar\'s %d' % (
        mine, 'and' if searches >= bar[1] else 'but', searches, 'search' if searches == 1 else 'searches', bar[1])


def judge(line, bars, settings, must, explain=None):
    """Card or not, for one paper on one day.

    line     today's log line: "g" {group: points}, "by" [searches], and "x" if never a card
    bars     from set_bars(); the count of preprint cards in it is updated here
    must     True if the title is on the always-card list (Scorer.must_card)
    explain  optional: a function group -> [(line name, points)], or a dict of such lists,
             from Scorer.explain; it adds "Points for: ..." to the sentence of a card, of a
             paper on the week's list, and of a paper judged before its group has a bar. Every
             other paper gets the short sentence only: most papers are not shown.
    Returns {"card": group or None, "m": margin or None, "list": bool, "why": text}, plus
    "x": "preprint quota" when a preprint clears the bar after the week's share is used.
    The never-card reasons win over everything; then the always-card rule; then the bars.
    """
    out = {'card': None, 'm': None, 'list': False, 'why': ''}
    reason = line.get('x')
    if reason:
        out['why'] = 'Never shown as a card: %s.' % NEVER_WORDS.get(reason, reason)
        return out

    scores = line.get('g') or {}
    searches = searches_of(line)
    order = [g for g in settings['group_order'] if g in scores]
    card_bars, list_bars, sds = bars.get('card') or {}, bars.get('list') or {}, bars.get('sd') or {}
    cleared, nearest, listed = None, None, None      # each (margin, group)
    for group in order:
        points = scores[group]
        bar = card_bars.get(group)
        if bar is None:
            continue
        sd = sds.get(group) or settings['bar'].get('min_sd', 0.5)
        margin = (points - bar[0]) / sd + settings['groups'][group].get('push', 0.0)
        if nearest is None or margin > nearest[0]:
            nearest = (margin, group)
        if (points, searches) >= (bar[0], bar[1]) and (cleared is None or margin > cleared[0]):
            cleared = (margin, group)
        low = list_bars.get(group)
        if low is not None and (points, searches) >= (low[0], low[1]) and listed is None:
            listed = (margin, group)
    out['list'] = listed is not None

    if cleared and line.get('pre') and not must:
        share = (settings.get('preprints') or {}).get('per_week', 2)
        if bars.get('preprint_cards', 0) >= share:
            group = cleared[1]
            out['x'] = 'preprint quota'
            out['why'] = ('Not a card: this preprint cleared the bar for %s (%s), but %d preprints already had a card '
                          'this week.' % (_group_words(settings, group), _against(scores[group], searches, card_bars[group]),
                                          bars.get('preprint_cards', 0)))
            return out
        bars['preprint_cards'] = bars.get('preprint_cards', 0) + 1

    if cleared:
        margin, group = cleared
        out['card'] = group
        out['m'] = round(max(margin, 1.0) if must else margin, 2)
        out['why'] = 'Cleared the bar for %s: %s.' % (_group_words(settings, group),
                                                      _against(scores[group], searches, card_bars[group]))
        out['why'] += _points_for(explain, group)
        return out

    if must:
        if nearest:
            margin, group = nearest
            detail = ' Under %s it has %s.' % (_group_words(settings, group), _against(scores[group], searches, card_bars[group]))
        else:
            margin, group = 0.0, (order[0] if order else settings['group_order'][0])
            detail = ''
        out['card'] = group
        out['m'] = round(max(margin, 1.0), 2)
        out['why'] = 'Always shown: %s.%s' % (ALWAYS_WORDS, detail) + _points_for(explain, group)
        return out

    if not order:
        out['why'] = ('Not ranked: no search found it, and the words of no group gave it %s points.'
                      % _score.show_points(settings['bar'].get('place_at', 2.5)))
        return out
    if nearest is None:
        out['why'] = ('Not shown: there is no bar yet for %s, because there are no earlier papers to rank it against.'
                      % _group_words(settings, order[0])) + _points_for(explain, order[0])
        return out
    margin, group = listed if listed else nearest
    numbers = _against(scores[group], searches, card_bars[group])
    if listed:
        out['why'] = 'On the week\'s list for %s, not a card: %s.' % (_group_words(settings, group), numbers)
        out['why'] += _points_for(explain, group)
    else:
        # Kept short on purpose: most papers end here, and the line is stored for every one of them.
        out['why'] = 'Not shown. Nearest was %s: %s.' % (_group_words(settings, group), numbers)
    return out
