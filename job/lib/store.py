"""The data files: what the job has ever seen, kept as small dated files that the page can load.

    data/days/2026-12-23.js     one file for each day that has papers (appended to, never rebuilt)
    data/months/2026-11.js      a finished month joined into one file; its day files are then deleted
    data/cards/2026-11.js       the cards of that month, with later changes already applied
    data/status.js              how the last run went
    data/living.js              the lists the job keeps alive

Every file is one call, for example DESK.day({...});  so the page can load it with a <script> tag,
also when it is opened from disk. Python reads it back by taking the text between the first "(" and
the last ")". Inside a day file every paper is one line and every change is one line:

    DESK.day({"day":"2026-12-23","bars":{...},"papers":[
    {...},
    {...}
    ],"changes":[
    {...}
    ]});

A change amends an earlier paper without touching the file it is in. It is written into the file of
the day it happened. Readers apply changes in day order after loading.

Every write goes to a temporary file first and is then renamed, so a run that is killed half way
leaves either the old file or the new one, never half of one.
"""
import copy
import datetime
import json
import os


class StoreError(Exception):
    """A data file cannot be read. The message names the file in plain words."""


def dumps(value):
    """One compact line of JSON in plain ASCII, so that no browser or editor can misread it."""
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'))


def unwrap(text):
    """The JSON inside DESK.something( ... );"""
    start = text.find('(')
    end = text.rfind(')')
    if start < 0 or end <= start:
        raise ValueError('no call found')
    return json.loads(text[start + 1:end])


def write_text(path, text):
    """Write a whole text file through a temporary file and a rename."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temporary = path + '.tmp'
    with open(temporary, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def add_days(day, n):
    """'2026-12-30', -1 -> '2026-12-29'. Days are text everywhere; only this function does sums."""
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


def days_between(earlier, later):
    return (datetime.date.fromisoformat(later) - datetime.date.fromisoformat(earlier)).days


def day_text(day, bars, papers, changes):
    """The inside of a day file: `papers` and `changes` are lists of JSON texts, one for each line."""
    parts = ['{"day":%s,"bars":%s,"papers":[' % (dumps(day), dumps(bars or {}))]
    if papers:
        parts.append(',\n'.join(papers))
    parts.append('],"changes":[')
    if changes:
        parts.append(',\n'.join(changes))
    parts.append(']}')
    return '\n'.join(parts)


class Store(object):
    """Reads and writes everything under data/. Loads the files once a run, when first asked."""

    def __init__(self, root):
        self.root = root
        self.folder = os.path.join(root, 'data')
        self._ready = False
        self._days = {}          # day -> {'bars': {...}, 'papers': [lines with changes applied and "day" added]}
        self._by_id = {}         # paper id -> its line
        self._by_pmid = {}       # PubMed ID -> its line
        self._day_files = set()  # days that have a file in data/days
        self._months = set()     # months that have a file in data/months
        self._month_cache = (None, None)

    # ------------------------------------------------------------------ places

    def _path(self, kind, name):
        return os.path.join(self.folder, kind, name + '.js')

    def _names(self, kind):
        folder = os.path.join(self.folder, kind)
        if not os.path.isdir(folder):
            return []
        return sorted(name[:-3] for name in os.listdir(folder) if name.endswith('.js'))

    def files(self):
        """What the page may load: {"days": [...], "months": [...], "cards": [...]}."""
        return {'days': self._names('days'), 'months': self._names('months'), 'cards': self._names('cards')}

    # ------------------------------------------------------------------ loading

    def _need(self):
        if self._ready:
            return
        self._clear_leftovers()
        waiting = []         # (day, changes) to apply once every paper is known
        for month in self._names('months'):
            self._months.add(month)
            for day_object in self._read(self._path('months', month)).get('days', []):
                waiting.append((day_object['day'], self._take(day_object)))
        for day in self._names('days'):
            self._day_files.add(day)
            day_object = self._read(self._path('days', day))
            day_object['day'] = day
            waiting.append((day, self._take(day_object)))
        waiting.sort(key=lambda pair: pair[0])
        for day, changes in waiting:
            for change in changes:
                self._apply(change)
        self._ready = True

    def _clear_leftovers(self):
        """A run that was killed between writing and renaming leaves a .tmp file. It is never the truth."""
        for kind in ('days', 'months', 'cards', ''):
            folder = os.path.join(self.folder, kind)
            if os.path.isdir(folder):
                for name in os.listdir(folder):
                    if name.endswith('.tmp'):
                        try:
                            os.remove(os.path.join(folder, name))
                        except OSError:
                            pass

    def _read(self, path):
        try:
            value = unwrap(read_text(path))
            if not isinstance(value, dict):
                raise ValueError('not an object')
            return value
        except (OSError, ValueError) as error:
            raise StoreError('%s cannot be read (%s). Restore it from an earlier commit.'
                             % (os.path.relpath(path, self.root), str(error)[:80]))

    def _take(self, day_object):
        """Index the papers of one day. Returns its changes, to be applied later in day order."""
        day = day_object['day']
        entry = self._days.setdefault(day, {'bars': {}, 'papers': []})
        if day_object.get('bars') and not entry['bars']:
            entry['bars'] = day_object['bars']
        for line in day_object.get('papers', []):
            if not isinstance(line, dict) or not line.get('id') or line['id'] in self._by_id:
                continue                # a paper is logged once; a second copy is ignored
            line['day'] = day
            self._index(line)
            entry['papers'].append(line)
        return [change for change in day_object.get('changes', []) if isinstance(change, dict)]

    def _index(self, line):
        self._by_id.setdefault(line['id'], line)
        if line.get('pmid'):
            self._by_pmid.setdefault(str(line['pmid']), line)
        for other in line.get('pmids') or []:        # other PubMed IDs of the same paper
            self._by_pmid.setdefault(str(other), line)

    def _apply(self, change):
        """Apply one change to the line it names. Returns True if the line is now different."""
        line = self._by_id.get(change.get('id'))
        if line is None:
            return False
        before = dumps(line)
        for key, value in (change.get('set') or {}).items():
            if key in ('id', 'day'):
                continue
            if value is None:
                line.pop(key, None)
            else:
                line[key] = value
        if change.get('merged_into'):
            line['merged_into'] = change['merged_into']
        self._index(line)
        return dumps(line) != before

    # ------------------------------------------------------------------ reading

    def days(self):
        """Every day that has papers, oldest first."""
        self._need()
        return sorted(day for day, entry in self._days.items() if entry['papers'])

    def reached(self, today, wanted=None):
        """How far the log itself reaches: the newest day before `today` with a paper that passes the test
        `wanted` (a function of the line). Used only when the job's own memory is lost. If no paper passes
        the test, it is the first day of the log: better to look back too far than to leave a hole."""
        days = [day for day in self.days() if day < today]
        for day in reversed(days):
            if wanted is None or any(wanted(line) for line in self._days[day]['papers']):
                return day
        return days[0] if days else today

    def bars(self, day):
        """The bars that were set on that day, or {} if the day has none yet."""
        self._need()
        return copy.deepcopy(self._days.get(day, {}).get('bars') or {})

    def lines(self, day):
        """The papers logged on one day, with changes applied and "day" added."""
        self._need()
        return [dict(line) for line in self._days.get(day, {}).get('papers', [])]

    def recent(self, day, n):
        """The papers of the n days before `day` (not `day` itself), oldest day first."""
        self._need()
        out = []
        for back in range(n, 0, -1):
            entry = self._days.get(add_days(day, -back))
            if entry:
                out.extend(dict(line) for line in entry['papers'])
        return out

    def find(self, id_or_pmid):
        """The line of one paper, by its id (a DOI in lower case, or "pmid:N") or by its PubMed ID."""
        self._need()
        key = str(id_or_pmid or '').strip()
        line = self._by_id.get(key) or self._by_id.get(key.lower()) or self._by_pmid.get(key)
        if line is None and key.lower().startswith('pmid:'):
            line = self._by_pmid.get(key[5:])
        return dict(line) if line is not None else None

    def load(self, day):
        """One day as it is stored: {"day", "bars", "papers", "changes"}, or None. Changes are not applied."""
        found = None
        month = day[:7]
        if os.path.isfile(self._path('months', month)):
            if self._month_cache[0] != month:
                self._month_cache = (month, self._read(self._path('months', month)))
            for day_object in self._month_cache[1].get('days', []):
                if day_object.get('day') == day:
                    found = {'day': day, 'bars': day_object.get('bars') or {},
                             'papers': list(day_object.get('papers', [])), 'changes': list(day_object.get('changes', []))}
        if os.path.isfile(self._path('days', day)):
            day_object = self._read(self._path('days', day))
            if found is None:
                found = {'day': day, 'bars': {}, 'papers': [], 'changes': []}
            found['bars'] = found['bars'] or day_object.get('bars') or {}
            found['papers'].extend(day_object.get('papers', []))
            found['changes'].extend(day_object.get('changes', []))
        return found

    # ------------------------------------------------------------------ writing a day

    def _layout(self, day):
        """The day file as (bars, paper texts, change texts). The texts are kept exactly as they were written."""
        path = self._path('days', day)
        if not os.path.isfile(path):
            return {}, [], []
        text = read_text(path)
        rows = text.rstrip('\n').split('\n')
        try:
            middle = rows.index('],"changes":[')
            if not rows[0].startswith('DESK.day({"day":') or not rows[0].endswith(',"papers":[') or rows[-1] != ']});':
                raise ValueError('not laid out one paper a line')
            bars = json.loads(rows[0][len('DESK.day('):-len(',"papers":[')] + '}').get('bars') or {}
            papers = [row[:-1] if row.endswith(',') else row for row in rows[1:middle]]
            changes = [row[:-1] if row.endswith(',') else row for row in rows[middle + 1:-1]]
            if any(not (row.startswith('{') and row.endswith('}')) for row in papers + changes):
                raise ValueError('not laid out one paper a line')
            return bars, papers, changes
        except ValueError:
            # Somebody edited the file by hand. Its content still counts; only the layout is made new.
            day_object = self._read(path)
            return (day_object.get('bars') or {}, [dumps(line) for line in day_object.get('papers', [])],
                    [dumps(change) for change in day_object.get('changes', [])])

    def _write_day(self, day, bars, papers, changes):
        write_text(self._path('days', day), 'DESK.day(' + day_text(day, bars, papers, changes) + ');\n')
        self._day_files.add(day)

    def append(self, day, bars, lines):
        """Add papers to a day. Returns how many were written.

        Earlier lines of the file stay exactly as they are. A paper that is already logged (on any day)
        is left out. If the day already has bars they are kept: a second run on one day reuses them.
        """
        self._need()
        fresh, seen = [], set()
        for line in lines:
            if line.get('id') and line['id'] not in self._by_id and line['id'] not in seen:
                seen.add(line['id'])
                fresh.append(dict((key, value) for key, value in line.items() if key != 'day'))
        entry = self._days.get(day)
        known_bars = entry['bars'] if entry else {}
        if not fresh and (known_bars or not bars):
            return 0
        file_bars, papers, changes = self._layout(day)
        self._write_day(day, known_bars or file_bars or bars or {}, papers + [dumps(line) for line in fresh], changes)
        entry = self._days.setdefault(day, {'bars': {}, 'papers': []})
        if not entry['bars']:
            entry['bars'] = known_bars or file_bars or bars or {}
        for line in fresh:
            line['day'] = day
            self._index(line)
            entry['papers'].append(line)
        return len(fresh)

    def change(self, day, change):
        """Record a change to an earlier paper in the file of `day`. Returns False if it changes nothing.

        change: {"id": ..., "set": {...}}  or  {"id": <preprint id>, "merged_into": <published id>}.
        Writing the same change twice is harmless: the second time nothing is written.
        """
        self._need()
        line = self._by_id.get(change.get('id'))
        if line is None:
            return False
        trial = dict(line)
        for key, value in (change.get('set') or {}).items():
            if key in ('id', 'day'):
                continue
            if value is None:
                trial.pop(key, None)
            else:
                trial[key] = value
        if change.get('merged_into'):
            trial['merged_into'] = change['merged_into']
        if dumps(trial) == dumps(line):
            return False
        file_bars, papers, changes = self._layout(day)
        known_bars = self._days.get(day, {}).get('bars') or {}
        self._write_day(day, known_bars or file_bars, papers, changes + [dumps(change)])
        self._days.setdefault(day, {'bars': known_bars or file_bars, 'papers': []})
        self._apply(change)
        month = line['day'][:7]
        if line.get('card') and os.path.isfile(self._path('cards', month)):
            self._write_cards(month)      # keep the cards of a finished month true, e.g. after a retraction
        return True

    # ------------------------------------------------------------------ months

    def join_months(self, today):
        """Join every finished month that still has day files into one file. Returns the months joined.

        A month is finished on the 8th of the month after it. The month's day files are deleted once
        the month file and its cards file are safely written.
        """
        self._need()
        joined = []
        for month in sorted(set(day[:7] for day in self._day_files)):
            year, number = int(month[:4]), int(month[5:7])
            due = '%04d-%02d-08' % ((year + 1, 1) if number == 12 else (year, number + 1))
            if today >= due:
                self._join(month)
                joined.append(month)
        self._mend_cards()
        return joined

    def _mend_cards(self):
        """Write again every cards file that no longer says what the log says. A run killed between writing
        a change (a retraction, say) and the cards file it belongs to leaves such a file behind."""
        for month in sorted(self._months):
            cards = [line for day in sorted(d for d in self._days if d[:7] == month)
                     for line in self._days[day]['papers'] if line.get('card')]
            try:
                if self._read(self._path('cards', month)).get('papers') == json.loads(dumps(cards)):
                    continue
            except StoreError:
                pass
            self._write_cards(month)

    def _join(self, month):
        merged = {}
        if os.path.isfile(self._path('months', month)):
            # A day file for a month that was joined before (a late paper, or a run killed while
            # deleting day files): fold it into the month file, leaving out what is already there.
            for day_object in self._read(self._path('months', month)).get('days', []):
                merged[day_object['day']] = day_object
        for day in sorted(d for d in self._day_files if d[:7] == month):
            day_object = self._read(self._path('days', day))
            day_object['day'] = day
            if day not in merged:
                merged[day] = day_object
                continue
            target = merged[day]
            have = set(line.get('id') for line in target.get('papers', []))
            target.setdefault('papers', []).extend(line for line in day_object.get('papers', []) if line.get('id') not in have)
            had = set(dumps(change) for change in target.get('changes', []))
            target.setdefault('changes', []).extend(c for c in day_object.get('changes', []) if dumps(c) not in had)
            if not target.get('bars'):
                target['bars'] = day_object.get('bars') or {}
        texts = []
        for day in sorted(merged):
            day_object = merged[day]
            texts.append(day_text(day, day_object.get('bars') or {}, [dumps(line) for line in day_object.get('papers', [])],
                                  [dumps(change) for change in day_object.get('changes', [])]))
        write_text(self._path('months', month),
                   'DESK.month({"month":%s,"days":[\n%s\n]});\n' % (dumps(month), ',\n'.join(texts)))
        self._months.add(month)
        self._month_cache = (None, None)
        self._write_cards(month)
        for day in sorted(d for d in self._day_files if d[:7] == month):
            os.remove(self._path('days', day))
            self._day_files.discard(day)

    def _write_cards(self, month):
        cards = []
        for day in sorted(d for d in self._days if d[:7] == month):
            cards.extend(dumps(line) for line in self._days[day]['papers'] if line.get('card'))
        write_text(self._path('cards', month),
                   'DESK.cards({"month":%s,"papers":[\n%s\n]});\n' % (dumps(month), ',\n'.join(cards)))

    # ------------------------------------------------------------------ status and living lists

    def write_status(self, status):
        write_text(os.path.join(self.folder, 'status.js'),
                   'DESK.status(' + json.dumps(status, indent=1, ensure_ascii=True) + ');\n')

    def read_status(self):
        """The last status written, or None if there is none or it cannot be read."""
        try:
            status = unwrap(read_text(os.path.join(self.folder, 'status.js')))
            return status if isinstance(status, dict) else None
        except (OSError, ValueError):
            return None

    def write_living(self, living):
        """Write data/living.js, but only if its content changed. Returns True if it was written."""
        path = os.path.join(self.folder, 'living.js')
        text = 'DESK.living(' + json.dumps(living, indent=1, ensure_ascii=True) + ');\n'
        try:
            if read_text(path) == text:
                return False
        except OSError:
            pass
        write_text(path, text)
        return True

    def read_living(self):
        try:
            living = unwrap(read_text(os.path.join(self.folder, 'living.js')))
            return living if isinstance(living, dict) else None
        except (OSError, ValueError):
            return None
