/* Reading Desk: the "How it works" screen.
 *
 * Route:  #how
 *
 * In plain words: whether the job is working and the newest paper from each source; what to do when
 * something breaks; how papers are chosen, each sentence with the file that decides it; the library
 * link (the one setting made here); what is public and what stays on the device; what to do when a
 * device is lost; the yearly check; and the notices PubMed asks every tool to show.
 *
 * Two kinds of text:
 *   - Sentences written here describe how the job works. They hold no number that a setting can
 *     change, so editing job/settings.json never makes this page untrue.
 *   - Numbers come from data/status.js (bars, sources) and, when the page is on the web, from
 *     job/settings.json itself. A page opened from disk cannot read that file and names it instead.
 *
 * Needs js/core.js. js/store.js is optional: without it the library link cannot be saved.
 */
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD || !RD.route) { return; }
  var el = RD.el;

  // The store's name for the library link pattern. RD.links.fullText in core.js reads the same name.
  var LIBRARY = 'setting:library';

  // NCBI's own words, copied on 30 December 2026 from the page named below. They are a work of the
  // U.S. government and say themselves that they may be copied. If NCBI changes them, copy them again.
  var NCBI_PAGE = 'https://www.ncbi.nlm.nih.gov/home/about/policies/';
  var NCBI_READ = '30 December 2026';
  var NCBI_DISCLAIMER = [
    'Liability: For documents and software available from this server, the U.S. Government does not warrant or assume any legal liability or responsibility for the accuracy, completeness, or usefulness of any information, apparatus, product, or process disclosed.',
    'Endorsement: NCBI does not endorse or recommend any commercial products, processes, or services. The views and opinions of authors expressed on NCBI\'s Web sites do not necessarily state or reflect those of the U.S. Government, and they may not be used for advertising or product endorsement purposes.'
  ];
  var NCBI_COPYRIGHT = [
    'Information that is created by or for the US government on this site is within the public domain. Public domain information on the National Library of Medicine (NLM) Web pages may be freely distributed and copied. However, it is requested that in any subsequent use of this work, NLM be given appropriate acknowledgment.',
    'NOTE: This site contains resources which incorporate material contributed or licensed by individuals, companies, or organizations that may be protected by U.S. and foreign copyright laws. These include, but are not limited to PubMed Central (PMC) (see PMC Copyright Notice), Bookshelf (see Bookshelf Copyright Notice), OMIM (see OMIM Copyright Status), and PubChem. All persons reproducing, redistributing, or making commercial use of this information are expected to adhere to the terms and conditions asserted by the copyright holder. Transmission or reproduction of protected items beyond that allowed by fair use (PDF) as defined in the copyright laws requires the written permission of the copyright owners.'
  ];

  // What each source is, beside its label.
  var SOURCE_WORDS = {
    'watch': 'journals that PubMed holds late or not at all',
    'references': 'reference lists from Crossref, for “Builds on”',
    'preprints': 'bioRxiv, medRxiv and PsyArXiv',
    'trials': 'ClinicalTrials.gov',
    'retractions': 'a weekly look at every carded paper and classic'
  };

  // Where a pattern must appear for a points line to count (the second item of a line in the settings).
  var WHERE = {
    'title': 'in the title',
    'abstract': 'in the abstract, not in the title',
    'abstract twice': 'twice or more in the abstract, not in the title',
    'anywhere': 'in the title or the abstract'
  };

  /* ---------- small helpers ---------- */

  function isDay(text) {
    return typeof text === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(text);
  }

  function status() {
    return (RD.data && RD.data.status && RD.data.status()) || {};
  }

  function store() {
    return (RD.store && RD.store.get && RD.store.set) ? RD.store : null;
  }

  // "owner/name" of the public repository, when the job has told the page.
  function repo() {
    var name = status().repo;
    return (typeof name === 'string' && /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(name)) ? name : '';
  }

  function p() {
    var node = el('p', {});
    for (var i = 0; i < arguments.length; i += 1) {
      var part = arguments[i];
      if (part === null || part === undefined) { continue; }
      node.appendChild(typeof part === 'string' ? document.createTextNode(part) : part);
    }
    return node;
  }

  function quiet(text) {
    return el('p', {class: 'lists-quiet', text: text});
  }

  // A file of this site, named in a sentence. With a repository it opens on GitHub; without, it is just named.
  function file(path) {
    var name = repo();
    if (!name) { return el('code', {text: path}); }
    return el('a', {href: 'https://github.com/' + name + '/blob/main/' + path, attr: {rel: 'noopener noreferrer'}},
      el('code', {text: path}));
  }

  // A link that leaves the page.
  function away(href, words) {
    return el('a', {href: href, text: words, attr: {rel: 'noopener noreferrer'}});
  }

  // A workflow's own page on GitHub, where "Run workflow" is. Without a repository: words only.
  function workflow(fileName, words) {
    var name = repo();
    if (!name) { return document.createTextNode(words); }
    return away('https://github.com/' + name + '/actions/workflows/' + fileName, words);
  }

  function num(value) {
    return String(Math.round(Number(value) * 100) / 100).replace('-', '\u2212');
  }

  function part(id, title) {
    var box = el('section', {class: 'how-part'});
    box.appendChild(el('h3', {class: 'lists-sub', id: 'how-' + id, text: title, attr: {tabindex: '-1'}}));
    return box;
  }

  function bullets(items) {
    var list = el('ul', {class: 'how-list'});
    items.forEach(function (item) {
      if (item === null || item === undefined) { return; }
      list.appendChild(typeof item === 'string' ? el('li', {text: item}) : item);
    });
    return list;
  }

  function li() {
    var node = el('li', {});
    for (var i = 0; i < arguments.length; i += 1) {
      var piece = arguments[i];
      node.appendChild(typeof piece === 'string' ? document.createTextNode(piece) : piece);
    }
    return node;
  }

  /* ---------- 1. Is it working? ---------- */

  // The job's own words on a source, without the full stop it may or may not end in.
  function whyWords(source) {
    return String(source.why || '').replace(/\s+/g, ' ').replace(/[.\s]+$/, '');
  }

  function sourceState(source) {
    var why = whyWords(source);
    if (!source.ok) {
      // An extra that has never run has not failed: it has not had its turn yet.
      if (!source.last_ok && !source.essential && /not run yet/i.test(why)) { return {bad: false, text: 'Has not run yet.'}; }
      return {bad: true, text: 'Failed on the last run' + (why ? ': ' + why : '') + '.' +
        (source.last_ok ? ' It last worked ' + RD.dates.ago(source.last_ok) + '.' : '')};
    }
    if (source.incomplete_since) {
      return {bad: true, text: 'May be incomplete since ' +
        (isDay(source.incomplete_since) ? RD.dates.show(source.incomplete_since) : source.incomplete_since) +
        (why ? ': ' + why : '') + '.'};
    }
    return {bad: false, text: 'Working.'};
  }

  function statePart(st, living) {
    var box = part('state', 'Is it working?');
    box.appendChild(p('A small program, the job, runs on GitHub a few times a day. It asks PubMed and Crossref ' +
      'for new papers, gives each one points and writes plain files. This page only reads those files. ' +
      'No AI, no server and no account stands behind it.'));

    if (typeof st.run !== 'string' || st.run.length < 16) {
      box.appendChild(el('p', {class: 'lists-warn', text: 'The page has no word from the job: data/status.js is missing or empty.'}));
      return box;
    }
    var when = RD.dates.ago(st.run) + ' (' + RD.dates.show(st.run.slice(0, 10)) + ', ' + st.run.slice(11, 16) + ' UTC)';
    if (st.ok) {
      box.appendChild(p('The job last ran ' + when + ', and it worked.' +
        (isDay(st.newest_day) && typeof st.checked === 'number' ?
          ' On its newest day, ' + RD.dates.show(st.newest_day) + ', it logged ' + st.checked + ' new papers.' : '')));
    } else {
      box.appendChild(el('p', {class: 'lists-warn',
        text: 'The job last ran ' + when + ', and it failed: ' + (st.cause || 'it gave no cause') +
          '. The papers already here are kept.'}));
    }
    box.appendChild(p('GitHub starts the job when it gets round to it: often hours late, sometimes a day or more. ' +
      'So the page promises no time. The line at the top of every screen works out the age from your own clock.'));

    var sources = st.sources || {};
    var names = Object.keys(sources);

    // A line for each source in trouble: the essential ones first.
    names.filter(function (name) { return sources[name].essential; }).concat(
      names.filter(function (name) { return !sources[name].essential; })).forEach(function (name) {
      var source = sources[name];
      var state = sourceState(source);
      if (!state.bad) { return; }
      box.appendChild(el('p', {class: 'lists-warn',
        text: (source.label || name) + ': ' + state.text + (source.essential ?
          ' The page needs this source. It keeps the last good papers and says so at the top.' :
          ' This source is an extra. The page goes on without it.')}));
    });

    if (names.length) {
      box.appendChild(el('h4', {text: 'The newest paper from each source'}));
      var table = el('table', {class: 'how-sources'});
      table.appendChild(el('thead', {}, el('tr', {},
        el('th', {text: 'Source', attr: {scope: 'col'}}),
        el('th', {text: 'Newest paper', attr: {scope: 'col'}}),
        el('th', {text: 'State', attr: {scope: 'col'}}))));
      var body = el('tbody', {});
      names.forEach(function (name) {
        var source = sources[name];
        var words = source.kind === 'search' ? 'a PubMed search' : (SOURCE_WORDS[name] || '');
        var first = el('th', {attr: {scope: 'row'}}, String(source.label || name));
        if (words) { first.appendChild(el('span', {class: 'how-small', text: words})); }
        body.appendChild(el('tr', {}, first,
          el('td', {text: isDay(source.newest) ? RD.dates.show(source.newest) : ''}),
          el('td', {text: sourceState(source).text})));
      });
      table.appendChild(body);
      box.appendChild(table);
    }

    var dropped = (living && living.journals_dropped) || [];
    if (dropped.length) {
      box.appendChild(el('p', {class: 'lists-warn',
        text: 'PubMed seems to have stopped taking in: ' + dropped.map(function (one) {
          return String(one.journal) + (isDay(one.since) ? ' (since ' + RD.dates.show(one.since) + ')' : '');
        }).join(', ') + '. The journal watch can cover a journal like that: the README says how to add one.'}));
    }
    return box;
  }

  /* ---------- 2. When something breaks ---------- */

  function brokenPart() {
    var box = part('broken', 'When something breaks');
    var steps = el('ol', {class: 'how-list'});
    steps.appendChild(li('Read the line at the top of any screen. “Last updated 4 days ago” means the job has ' +
      'stopped. A field that “may be incomplete” means one search is in trouble. After three days without ' +
      'an update the job’s workflow also opens an alarm issue in the repository, and GitHub emails it to you ' +
      'if your notifications are set to email.'));
    steps.appendChild(li('Run the check. On GitHub, open ', workflow('check.yml', 'the Check workflow'),
      ' (the repository, then Actions, then Check) and press “Run workflow”. Nothing needs installing. ' +
      'It says in plain English whether the code is sound and whether a source has moved or changed.'));
    steps.appendChild(li('Repair it. ', file('REPAIR.md'), ' is a ready-made message for any AI assistant, or for ' +
      'a friend who codes: paste it in together with what the check said. ', file('UPDATE.md'),
      ' does the same for bringing the question pages and reading guides up to date. ', file('README.md'),
      ' says how to change a word, a quota, a question or a source’s address by hand.'));
    steps.appendChild(li('Or run it yourself. The job is one command on any computer with Python 3.9 or later. ' +
      'Download the repository, open a terminal in its folder and type ', el('code', {text: 'python3 job/refresh.py'}),
      '. Then open ', el('code', {text: 'index.html'}), ' from that folder: the page works from disk too.'));
    steps.appendChild(li('If the schedule has stopped: GitHub switches a schedule off after 60 days without a ' +
      'change to the repository, and now and then by mistake. Open ', workflow('refresh.yml', 'the Refresh workflow'),
      ', press “Enable workflow” if it is offered, then “Run workflow”.'));
    box.appendChild(steps);
    return box;
  }

  /* ---------- 3. How papers are chosen ---------- */

  function barsList(st) {
    var bars = st.bars || {};
    var card = bars.card || {};
    var list = bars.list || {};
    var rows = [];
    (RD.groups || []).forEach(function (group) {
      if (!card[group.id]) { return; }
      rows.push(group.label + ': ' + num(card[group.id][0]) + ' points for a card' +
        (list[group.id] ? ', ' + num(list[group.id][0]) + ' for the second bar' : '') + '.');
    });
    return rows;
  }

  function chosenPart(st) {
    var box = part('chosen', 'How papers are chosen');
    var searches = Object.keys(st.sources || {}).filter(function (name) { return name.indexOf('search:') === 0; }).length;

    box.appendChild(p(el('span', {class: 'lists-label', text: 'Where they come from. '}),
      (searches ? searches + ' PubMed searches run' : 'PubMed searches run') + ' on every refresh: one for your focus, ' +
      'one for each field and one for the leading journals. They look for words in titles, abstracts and ' +
      'keywords, because most new records have no subject headings yet. A paper belongs to every group whose ' +
      'search found it. The searches, word for word: ', file('job/settings.json'), '.'));
    box.appendChild(p('PubMed holds some journals late or not at all, so the job also asks Crossref what a list ' +
      'of such journals has registered, and places those papers by their words. Whole conference supplements ' +
      'arrive this way. Their abstracts never become cards; the ones on your focus are listed under “Meeting ' +
      'abstracts” on This week. The list of journals: ', file('job/settings.json'), '.'));

    box.appendChild(p(el('span', {class: 'lists-label', text: 'Points. '}),
      'Each group has named lines: a word pattern, where it must appear, and its points. A compulsivity or ' +
      'addiction word in the title is one such line; so are a named target, recording inside the human brain, ' +
      'stimulation or lesion surgery, a randomised or sham-controlled trial. A movement disorder with no ' +
      'psychiatric word loses points, and so does a case report. In the fields the journal adds points; in ' +
      'your focus its name earns nothing. A paper without an abstract is judged on its title and is never ' +
      'marked down for that. Every line and its points: ', file('job/settings.json'),
      '. The code that adds them up: ', file('job/lib/score.py'), '.'));
    box.appendChild(p('One more line is learned: a small word model, trained once, during the build, on papers ' +
      'that an AI had labelled as must know, want to know or skip. It is plain arithmetic in the job, and no AI ' +
      'runs when the page refreshes. If its file is missing it counts zero. The file: ', file('job/learned.json'), '.'));

    box.appendChild(p(el('span', {class: 'lists-label', text: 'Places, not a cut-off. '}),
      'Each group has a number of places a week for cards. Every day the job ranks each group’s papers of ' +
      'the last months and puts that group’s bar at the last place inside its quota. Among papers with equal ' +
      'points, the one that more searches found comes first, then the newest. So when a field grows, its bar ' +
      'rises and your reading does not. A second bar marks the best of the rest: the job writes the facts ' +
      'line and the quoted sentence for papers that clear it too. It has its own number of places a week, so ' +
      'it lies below the bar for a card in a group with few places for cards, and above it in a group with ' +
      'many. This week lists each group’s best papers of the week by points. The code: ',
      file('job/lib/bars.py'), ' and ', file('js/pick.js'), '.'));
    var rows = barsList(st);
    if (rows.length) {
      box.appendChild(p('The bars on the newest day' +
        (st.bars && typeof st.bars.history_days === 'number' ? ', set from ' + st.bars.history_days + ' days of history' : '') + ':'));
      box.appendChild(bullets(rows));
    }
    box.appendChild(p(el('span', {class: 'lists-label', text: 'The margin. '}),
      'How far a paper clears a bar, measured against the spread of that group’s best scores, with a push for ' +
      'your focus. A card is filed under the group where its margin is largest, and Today shows the largest ' +
      'margins first.'));

    box.appendChild(p(el('span', {class: 'lists-label', text: 'Always a card, never a card. '}),
      'A title that pairs stimulation or lesion surgery with OCD, compulsion, tics or a related disorder always ' +
      'gets a card. So does one that pairs an implant, a lesion, recording inside the brain, closed-loop ' +
      'stimulation, temporal interference or focused ultrasound with any psychiatric condition. Study protocols, ' +
      'corrections, bibliometric studies and papers not in English never do, whatever their points. Both rules: ',
      file('job/settings.json'), '.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'One paper, one card. '}),
      'A paper is known by its DOI, with its PubMed ID as a second name. A preprint shares the card of its ' +
      'published version, and a commentary joins the card of the paper it discusses. Preprints enter your focus ' +
      'only, a few a week at most, and are always labelled. The code: ', file('job/lib/merge.py'), '.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Words for a season. '}),
      'A few words for your current topic can add points for some months and then lapse by themselves. They go ' +
      'under “season_words” in ', file('job/settings.json'),
      '. That file is public, so an unpublished idea does not belong in it.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'On the card. '}),
      'The facts line and the quoted sentence are taken from the abstract by fixed rules, with no AI. A slot ' +
      'the rules are not sure of is left blank, and the sentence is copied word for word. The rules: ',
      file('job/lib/facts.py'), '.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'How far to trust the card. '}),
      'In December 2026 the rules were checked twice, each time on 200 abstracts they had never seen, by judges ' +
      'who had not written them. Every quoted sentence was word for word. Of the facts shown, 96 in 100 were ' +
      'right in the first check and 94 in 100 in the second; the aim was 95. Of the sentences labelled “Result”, ' +
      '85 in 100 were the main finding both times; the aim was 90. A third and larger check, on 1,000 more ' +
      'abstracts, gave 95 in 100 for the facts and 90 in 100 for “Result”. The others were true results of the paper, ' +
      'but lesser ones. Sentences labelled “Authors conclude” were right 97 times in 100. So read “Result” as ' +
      '“a result”, and open the abstract before you rely on a card.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'How far to trust the choice. '}),
      'On eight weeks kept aside and never used to set the points, about nine cards in ten were papers this ' +
      'page was built to show, and about half of the papers nearest the focus got a card (roughly 26 such ' +
      'papers arrive in a week, against about 19 cards). Two thirds of them were either a card or on that ' +
      'week’s lists. This week and Search are there for the rest.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Corrections and retractions. '}),
      'Every week the job looks for retraction, replacement and correction notices on the classics and on every ' +
      'paper that had a card, and this page does the same for the papers you kept. Other papers that a question ' +
      'page or a guide names in passing are not watched: open them in PubMed before you rely on them.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'The log. '}),
      'The job keeps one line for every paper it has ever seen: its groups, its points, the bars of that day, ' +
      'whether it was shown, and why. ', el('a', {href: '#search', text: 'Search'}),
      ' reads that log. Give it a PubMed ID or a DOI and it answers “Why didn’t I see this?”.'));

    var live = el('div', {class: 'how-live'});
    box.appendChild(live);
    return {box: box, live: live};
  }

  // The settings file is JSON. A page opened from disk cannot read it; a page on the web can.
  function loadSettings() {
    if (!/^https?:$/.test(window.location.protocol) || !window.fetch) { return Promise.resolve(null); }
    return window.fetch('job/settings.json', {cache: 'no-cache'}).then(function (reply) {
      return reply.ok ? reply.json() : null;
    }).then(null, function () { return null; });
  }

  // One points line of the settings, in words: ["compulsivity", "title", 3.0]
  function lineWords(one, names) {
    var what = names[one[0]] || String(one[0]).replace(/_/g, ' ');
    var where = WHERE[one[1]];
    if (!where) {
      var without = /^title without (\w+)$/.exec(String(one[1]));
      var together = /^title with (\w+)$/.exec(String(one[1]));
      where = without ? 'in a title that has no ' + (names[without[1]] || without[1].replace(/_/g, ' ')).replace(/^an? /, '') :
        together ? 'in the title together with ' + (names[together[1]] || together[1].replace(/_/g, ' ')) :
        String(one[1]);
    }
    return what.charAt(0).toUpperCase() + what.slice(1) + ', ' + where + ': ' + num(one[2]);
  }

  // The numbers as the settings file has them now. Every read is guarded: a changed file must not break the page.
  function numbers(settings) {
    var box = el('div', {});
    var groups = settings.groups || {};
    var order = (settings.group_order || Object.keys(groups)).filter(function (id) { return groups[id]; });
    var names = settings.plain_names || {};
    var items = [];

    function each(key, unit) {
      return order.filter(function (id) { return typeof groups[id][key] === 'number'; }).map(function (id) {
        return String(groups[id].label || id) + ' ' + num(groups[id][key]) + (unit || '');
      }).join('; ');
    }

    // Only what the job itself reads from the file is listed. How many cards a day the page shows
    // is decided in js/pick.js, so it is not repeated here.
    if (each('weekly_places')) { items.push('Places a week for cards: ' + each('weekly_places') + '.'); }
    if (each('list_places')) { items.push('Places a week inside the second bar: ' + each('list_places') + '.'); }
    var bar = settings.bar || {};
    if (typeof bar.window_days === 'number') {
      items.push('The bars look back ' + bar.window_days + ' days.' + (typeof bar.place_at === 'number' ?
        ' A paper that no search found joins a group when that group’s own lines give it ' + num(bar.place_at) + ' points or more.' : ''));
    }
    var pushed = order.filter(function (id) { return Number(groups[id].push) > 0; }).map(function (id) {
      return String(groups[id].label || id) + ' ' + num(groups[id].push);
    });
    if (pushed.length) { items.push('Push added to the margin: ' + pushed.join('; ') + '.'); }
    if (settings.learned_line && typeof settings.learned_line.weight === 'number') {
      items.push('The learned line counts ' + num(settings.learned_line.weight) + ' times its value.');
    }
    if (settings.preprints && typeof settings.preprints.per_week === 'number') {
      items.push('Preprints: at most ' + settings.preprints.per_week + ' cards a week.');
    }
    var season = settings.season_words;
    if (season && season.words) {
      var words = season.words.map(function (one) { return (one && one.word) ? String(one.word) : String(one); });
      items.push('Words for the season: ' + (words.length ? words.join(', ') : 'none set') + '. Room for ' +
        num(season.max) + ', ' + num(season.points) + ' points each, for ' + num(season.expire_after_months) + ' months.');
    }
    var usual = (settings.searches || []).filter(function (one) {
      return one && one.usual_per_week && typeof one.usual_per_week.median === 'number';
    }).map(function (one) { return String(one.label || one.id) + ' about ' + one.usual_per_week.median; });
    if (usual.length) { items.push('What each search usually finds in a week: ' + usual.join('; ') + '.'); }
    var watched = ((settings.journal_watch || {}).journals || []).map(function (one) { return String(one.name); });
    if (watched.length) { items.push('Journals watched through Crossref: ' + watched.join('; ') + '.'); }

    if (!items.length) { return null; }
    box.appendChild(el('h4', {text: 'The numbers now'}));
    box.appendChild(p('Read a moment ago from ', file('job/settings.json'), ', the file the job itself reads.'));
    box.appendChild(bullets(items));

    // Points, line by line, one closed list a group.
    var tiers = settings.journal_tiers || {};
    var common = (settings.lines_for_every_group || []).map(function (one) { return lineWords(one, names); });
    if (settings.case_report && typeof settings.case_report.points === 'number') {
      common.push('A case report, by its title: ' + num(settings.case_report.points));
    }
    var none = settings.no_abstract;
    if (none && typeof none.points_then === 'number') {
      common.push('No abstract to judge by, and the title has ' + (none.unless_title_has || []).map(function (name) {
        return names[name] || String(name).replace(/_/g, ' ');
      }).join(' or ') + ': ' + num(none.points_then));
    }
    order.forEach(function (id) {
      var group = groups[id];
      if (!group.lines || !group.lines.length) { return; }
      var lines = group.lines.map(function (one) { return lineWords(one, names); });
      var jp = Number(group.journal_points) || 0;
      if (jp && tiers['1'] && tiers['2']) {
        lines.push('The journal: ' + num(jp) + ' for a tier 1 journal (there are ' + tiers['1'].length + '), ' +
          num(jp * 2) + ' for a tier 2 journal (' + tiers['2'].length + ')');
      } else {
        lines.push('The journal: no points');
      }
      box.appendChild(el('details', {class: 'how-points'},
        el('summary', {text: 'Points in ' + String(group.label || id)}),
        bullets(lines.concat(common))));
    });
    return box;
  }

  /* ---------- 4. The library link ---------- */

  // Is this a pattern the page can build a link from? Returns '' or what is wrong, in words.
  function patternFault(pattern) {
    if (!/^https:\/\//i.test(pattern)) { return 'The pattern must start with https://'; }
    if (!/\{(doi|doi_url|encoded|doi_url_encoded|pmid)\}/.test(pattern)) {
      return 'The pattern must say where the paper goes: write {doi} or {encoded} in it.';
    }
    if (/PROXY|DOMAIN|\/ID\//.test(pattern)) {
      return 'Replace PROXY, DOMAIN or ID with your library’s own. The library can tell you what it is.';
    }
    if (/\s/.test(pattern)) { return 'The pattern must not hold a space.'; }
    return '';
  }

  function libraryPart() {
    var box = part('library', 'The library link');
    box.appendChild(p('“Full text” goes to a free copy when there is one. Otherwise it goes to the publisher, ' +
      'where a paywall may stop you. If your university library gives an off-campus link, put its pattern here ' +
      'and those papers will open through the library instead. Ask the library for its “off-campus link ' +
      'prefix”. Libraries change these, so test it once a year.'));

    var keep = store();
    var saved = '';
    try { saved = keep ? (keep.get(LIBRARY) || '') : ''; } catch (e) { saved = ''; }
    if (typeof saved !== 'string') { saved = ''; }

    var input = el('input', {id: 'how-library-box', type: 'text', class: 'search-input',
      attr: {autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', inputmode: 'url',
        placeholder: 'https://doi.org/{doi}', 'aria-describedby': 'how-library-hint'}});
    input.value = saved;
    var note = el('p', {class: 'lists-quiet', role: 'status'});

    function say(text, bad) {
      note.className = bad ? 'lists-warn' : 'lists-quiet';
      note.textContent = text;
    }

    // Save what is in the box. Returns true when the stored pattern now matches the box.
    function save() {
      var pattern = input.value.trim();
      if (!keep) { say('This browser cannot remember settings here, so the link cannot be saved.', true); return false; }
      if (pattern) {
        var fault = patternFault(pattern);
        if (fault) { say(fault, true); return false; }
      }
      try { keep.set(LIBRARY, pattern); } catch (e) { say('The setting could not be saved on this device.', true); return false; }
      say(pattern ? 'Saved on this device.' : 'No library link is set. Full text goes straight to the publisher.', false);
      return true;
    }

    // A real paper to test with: a recent one with a DOI and no free copy, a carded one if there is one.
    // It is picked while the screen is drawn, so that the click itself can open the new tab.
    var sample = null;
    Promise.resolve().then(function () {
      var today = RD.dates.today();
      return RD.data.papers(RD.dates.add(today, -7), today);
    }).then(function (papers) {
      (papers || []).forEach(function (one) {
        var fits = one && /^10\./.test(one.id || '') && !one.free && !one.pre;
        if (fits && (!sample || (one.card && !sample.card))) { sample = one; }
      });
    }).then(null, function () { sample = null; });

    var tried = el('p', {class: 'lists-quiet'});

    // Open that paper through the saved pattern, the same way a card's "Full text" does.
    function test() {
      while (tried.firstChild) { tried.removeChild(tried.firstChild); }
      if (!save()) { return; }
      if (!input.value.trim()) { return; }
      if (!sample || !RD.links || !RD.links.fullText) {
        say('There is no paper to test with yet. Try again when the page has papers.', true);
        return;
      }
      // A copy with nothing but its names: the link is built now and stored nowhere.
      var link = RD.links.fullText({id: sample.id, pmid: sample.pmid, t: sample.t, j: sample.j, d: sample.d});
      // core.js falls back to the plain doi.org link when it cannot use a pattern. That is not a test.
      var plainStart = 'https://doi.org/';
      var fellBack = String(link || '').indexOf(plainStart) === 0 && input.value.trim().indexOf(plainStart) !== 0;
      if (!/^https:\/\//i.test(link || '') || fellBack) {
        say('The page could not build a link from this pattern. Check it against the three kinds above.', true);
        return;
      }
      window.open(link, '_blank', 'noopener,noreferrer');
      say('Saved, and opened a paper from ' + String(sample.j || 'this week') + ' in a new tab. If the sign-in of ' +
        'the library appears and then the paper, the pattern works.', false);
      tried.appendChild(document.createTextNode('No new tab? Use this: '));
      tried.appendChild(el('a', {href: link, text: link, attr: {target: '_blank', rel: 'noopener noreferrer'}}));
    }

    box.appendChild(el('label', {class: 'lists-label', text: 'Link pattern', attr: {'for': 'how-library-box'}}));
    box.appendChild(input);
    box.appendChild(el('p', {class: 'lists-quiet', id: 'how-library-hint',
      text: 'Write {doi} where the paper’s DOI goes, or {encoded} where the whole doi.org address goes, encoded. ' +
        'The three common kinds, with your library’s own part in capitals:'}));
    box.appendChild(bullets([
      li('EZproxy: ', el('code', {text: 'https://PROXY/login?qurl={encoded}'})),
      li('OpenAthens: ', el('code', {text: 'https://go.openathens.net/redirector/DOMAIN?url={encoded}'})),
      li('LibKey: ', el('code', {text: 'https://libkey.io/libraries/ID/{doi}'}))
    ]));
    box.appendChild(el('p', {class: 'lists-act'},
      el('button', {type: 'button', class: 'lists-button', text: 'Save', on: {click: function () { save(); }}}),
      el('button', {type: 'button', class: 'lists-button', text: 'Test this link', on: {click: test}}),
      el('button', {type: 'button', class: 'lists-button', text: 'Use no library link',
        on: {click: function () { input.value = ''; save(); }}})));
    box.appendChild(note);
    box.appendChild(tried);
    box.appendChild(quiet('The pattern names your university. It is kept on this device and in your private ' +
      'backup, never in the public files. The link for a paper is built when you press Full text and is stored nowhere.'));
    if (!keep) { say('This browser cannot remember settings here, so the link cannot be saved.', true); }
    return box;
  }

  /* ---------- 5 and 6. What is public; a lost device ---------- */

  function publicPart() {
    var box = part('public', 'What is public and what is not');
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Public. '}),
      'Anyone who has the address can open this page, its code and its whole history on GitHub. That covers ' +
      'every paper the job found and which ones had cards; the searches, points and quotas; the reading guides ' +
      'and question pages, which an AI wrote and which say so; and the weekly and alarm issues. The page asks ' +
      'search engines not to list it, but its address is not a secret.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Never public. '}),
      'What you keep. The lines and answers you write. Which classics you have read. Which cards and titles you ' +
      'have seen, and when you last came. Your settings, the library link among them. All of it lives in this ' +
      'browser. If you add a backup key it is also copied to your private repository on GitHub, which only you ' +
      'can open. Nothing on the public page, in its files or in its issues shows what you kept, read or wrote.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'What your browser sends. '}),
      'It fetches the page’s files from GitHub. It asks PubMed, by paper number, for abstracts, for the paper ' +
      'you look up in Search, for retraction notices on the papers you kept and, when you export for EndNote, for ' +
      'the full author lists of the papers in the export; and it runs the focus search ' +
      'behind “Check PubMed now”. PubMed sees those numbers and your internet address, as on any visit to ' +
      'PubMed; it is not told who you are. Crossref is asked the same way about a DOI that PubMed does not ' +
      'have: for its title when you look it up in Search, and for its abstract when a card that PubMed does ' +
      'not hold is among the day’s papers. With a backup key, the browser talks to GitHub about your private ' +
      'repository. A full-text link opens the publisher, PubMed Central or your library. The page uses no ' +
      'trackers, sets no cookies and loads no fonts or code from other sites.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'The key. '}),
      'A backup key stays on the one device it was pasted into. It is never put in the backup, an export, a ' +
      'link or a log, and the page refuses a key when it is opened from disk.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'On an iPhone. '}),
      'Open the page from the home screen. Safari may clear what an ordinary tab remembers after some days ' +
      'without a visit; the home-screen copy keeps its own memory.'));
    return box;
  }

  function lostPart() {
    var box = part('lost', 'If a device is lost');
    box.appendChild(p('Each device has its own key, so one can be cut off alone. From any other device, sign in ' +
      'to GitHub, open Settings, then Developer settings, then Personal access tokens, then ',
      away('https://github.com/settings/personal-access-tokens', 'Fine-grained tokens'),
      ', and delete the key of the lost device. Nobody can use it after that, and your other devices go on ' +
      'working. Whatever that device had backed up is still in your private repository.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Never publish another site from this GitHub account. '}),
      'Every site published from one account shares one address, and so one store in your browser. Another ' +
      'site there could read your key and your notes.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Do not rename the repository or the account. '}),
      'The page’s address would change, and the saved key and anything not yet backed up would stay behind at ' +
      'the old one.'));
    box.appendChild(p(el('span', {class: 'lists-label', text: 'Keep the recovery codes. '}),
      'If two-factor access and the recovery codes are both lost, GitHub will not restore the account, and the ' +
      'private notes go with it. Twice a year, Kept suggests saving a copy somewhere other than GitHub.'));
    return box;
  }

  /* ---------- 7. The yearly check ---------- */

  function yearlyPart(living) {
    var box = part('yearly', 'The yearly check');
    box.appendChild(p('Each January the job checks itself and puts the answers in the first Sunday email of the ' +
      'year: known papers that the searches no longer find; works your focus now cites that no search ever ' +
      'found, whose titles hold the words to add; and sources that have gone quiet. It ends with one blunt ' +
      'question: “Did you keep a paper from this page in most months last year? If not, change it or switch it off.”'));
    box.appendChild(p('Three things only you can check, once a year:'));
    box.appendChild(bullets([
      'The library link still opens a paper. Test it above.',
      'Each device still says “Backed up” in Kept. GitHub removes a key that has gone a year without use.',
      'A copy of what you kept exists somewhere other than GitHub. Export is in Kept.'
    ]));

    var never = (living && living.never_found && living.never_found.works) || [];
    if (never.length) {
      box.appendChild(el('h4', {text: 'Cited by your focus, found by no search'}));
      box.appendChild(quiet('Works that the last year of focus cards cite and that no search has ever found' +
        (isDay(living.never_found.made) ? ', counted on ' + RD.dates.show(living.never_found.made) : '') +
        '. When this list grows, the search words are ageing: its titles hold the words to add.'));
      var list = el('ul', {class: 'how-list how-works'});
      never.forEach(function (work) {
        if (!work || !work.t) { return; }
        var row = el('li', {});
        var doi = typeof work.doi === 'string' && /^10\.\d{4,9}\/\S+$/.test(work.doi) ? work.doi : '';
        var title = doi ? el('a', {href: 'https://doi.org/' + encodeURIComponent(doi).replace(/%2F/gi, '/'),
          attr: {rel: 'noopener noreferrer'}}) : el('span', {});
        title.appendChild(RD.inline(String(work.t)));
        row.appendChild(title);
        if (typeof work.cited_by === 'number') {
          row.appendChild(el('span', {class: 'how-small', text: 'cited by ' + work.cited_by + ' focus cards'}));
        }
        list.appendChild(row);
      });
      box.appendChild(list);
    }
    return box;
  }

  /* ---------- 8. Credit and notices ---------- */

  function creditPart() {
    var box = part('credit', 'Credit and notices');
    box.appendChild(p('The paper records, and the abstracts shown when you open a card, come from PubMed, a ' +
      'database of the U.S. National Library of Medicine (NLM), through the E-utilities of its National Center ' +
      'for Biotechnology Information (NCBI). Thanks are due to the NLM. This page is not a product of the NLM ' +
      'or NCBI. They have not reviewed it and do not endorse it.'));
    box.appendChild(p('Most abstracts belong to their publishers or authors. That is why this site stores none: ' +
      'each one is fetched from PubMed when you open its card, and kept only on your device. Other records ' +
      'come from Crossref, bioRxiv, medRxiv, PsyArXiv, Europe PMC and ClinicalTrials.gov.'));
    box.appendChild(el('h4', {text: 'NCBI’s disclaimer'}));
    NCBI_DISCLAIMER.forEach(function (words) {
      box.appendChild(el('p', {class: 'how-quote', text: '“' + words + '”'}));
    });
    box.appendChild(el('h4', {text: 'NCBI’s copyright notice'}));
    NCBI_COPYRIGHT.forEach(function (words) {
      box.appendChild(el('p', {class: 'how-quote', text: '“' + words + '”'}));
    });
    box.appendChild(p('Copied word for word on ' + NCBI_READ + ' from ',
      away(NCBI_PAGE, 'NCBI’s Website and Data Usage Policies and Disclaimers'),
      ', where the current wording is. “This server” and “this site” in it mean NCBI’s, not this page.'));
    return box;
  }

  /* ---------- the screen ---------- */

  function render(main) {
    var box = el('div', {class: 'lists how'});
    main.appendChild(box);
    box.appendChild(el('h2', {class: 'lists-h', text: 'How it works'}));

    var st = status();
    var column = el('div', {class: 'lists-column'});
    var jump = el('p', {class: 'lists-nav how-jump'});
    box.appendChild(jump);
    box.appendChild(column);

    var state = el('div', {});
    var yearly = el('div', {});
    var chosen = chosenPart(st);
    state.appendChild(statePart(st, null));
    yearly.appendChild(yearlyPart(null));
    [state, brokenPart(), chosen.box, libraryPart(), publicPart(), lostPart(), yearly, creditPart()].forEach(function (node) {
      column.appendChild(node);
    });

    // Links to each part. They scroll; they do not change the address, which belongs to the screens.
    Array.prototype.forEach.call(column.querySelectorAll('h3[id]'), function (head) {
      jump.appendChild(el('button', {type: 'button', class: 'lists-link', text: head.textContent, on: {click: function () {
        var now = document.getElementById(head.id);
        if (!now) { return; }
        now.scrollIntoView();
        try { now.focus(); } catch (e) { /* scrolling is enough */ }
      }}}));
    });

    // Two parts say more once the job's living file is in: journals PubMed dropped, works no search found.
    Promise.resolve().then(function () { return RD.data.living(); }).then(function (living) {
      if (!living || !box.parentNode) { return; }
      if ((living.journals_dropped || []).length) {
        state.replaceChild(statePart(st, living), state.firstChild);
      }
      if (living.never_found && (living.never_found.works || []).length) {
        yearly.replaceChild(yearlyPart(living), yearly.firstChild);
      }
    }).then(null, function () { /* the page is complete without it */ });

    // The numbers, when the settings file can be read.
    loadSettings().then(function (settings) {
      var made = null;
      try { made = settings ? numbers(settings) : null; } catch (e) { made = null; }
      if (made) {
        chosen.live.appendChild(made);
      } else {
        chosen.live.appendChild(p('The numbers behind all of this, every quota and every point, are in ',
          file('job/settings.json'), '. This page lists them here when it can read that file. ' +
          'It cannot when it is opened from disk.'));
      }
    });
  }

  RD.route('how', {title: 'How it works', render: render});
})();
