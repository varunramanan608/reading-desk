/* Reading Desk: the "This week" screen.
 *
 * Routes:  #week                    the current week, Monday to Sunday by the reader's clock
 *          #week/<monday>           an earlier week
 *          #week/<monday>/<group>   everything the job found that week in one group
 *
 * What it shows, in this order:
 *   1. the week's cards;
 *   2. the rest of the best in each group, as titles (pick.js chooses them and says how many;
 *      a title opens its card);
 *   3. meeting abstracts on the focus, when a conference supplement arrived that week;
 *   4. "You may have missed", for four weeks after the job makes that list (once a quarter).
 *
 * A card whose last line has been on screen here for a second counts as seen, as on Today.
 * A paper belongs to the week of the day the job first saw it.
 * This file ranks nothing itself: the job gives the points and js/pick.js picks.
 * It never counts unread or missed papers and never offers "load more".
 *
 * Needs js/core.js, js/pick.js and js/card.js. js/store.js is optional: without it no title is grey.
 */
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD || !RD.route) { return; }
  var el = RD.el;
  var watcher = null;     // tells when a card of the week has been on screen for a second

  /* ---------- small helpers ---------- */

  function isDay(text) {
    return typeof text === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(text);
  }

  // "21 Dec to 27 Dec"
  function span(monday) {
    return RD.dates.show(monday) + ' to ' + RD.dates.show(RD.dates.add(monday, 6));
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function status() {
    return (RD.data && RD.data.status && RD.data.status()) || {};
  }

  // The eight groups in display order. core.js keeps the list.
  function groups() { return RD.groups || []; }

  // Tells whether this device showed a title on an earlier day. Such titles are grey.
  function seenBefore() {
    var today = RD.dates.today();
    var seen = {};
    try {
      if (RD.store && RD.store.seenTitles) { seen = RD.store.seenTitles() || {}; }
    } catch (e) {
      seen = {};
    }
    return function (id) {
      var day = seen[id];
      return typeof day === 'string' && day < today;
    };
  }

  // pick.js hands back paper ids. This gives the papers.
  function asPapers(ids, byId) {
    return (ids || []).map(function (id) { return byId[id]; }).filter(Boolean);
  }

  // A list of titles. Each row is made by card.js and opens as a card in place.
  // heading: the heading level an opened card's title gets, one below the list's own heading.
  // note: an optional function giving a few words to show after the journal and date.
  function titleList(papers, grey, heading, note) {
    var list = el('ul', {class: 'rows lists-titles'});
    papers.forEach(function (paper) {
      list.appendChild(RD.titleRow(paper, {grey: grey(paper.id), heading: heading, note: note ? note(paper) : ''}));
    });
    return list;
  }

  /* ---------- which files hold which days ---------- */

  // The first day the job has papers for, or '' when the status does not say.
  function firstDay() {
    var files = status().files || {};
    var first = '';
    (files.days || []).forEach(function (day) {
      if (isDay(day) && (!first || day < first)) { first = day; }
    });
    (files.months || []).forEach(function (month) {
      var day = month + '-01';
      if (isDay(day) && (!first || day < first)) { first = day; }
    });
    return first;
  }

  // The months that have files, newest first, between two days: ["2026-12", "2026-11", ...]
  // Each comes with the first and last day to ask core.js for.
  function monthsWithFiles(oldest, newest) {
    var files = status().files || {};
    var found = {};
    (files.months || []).forEach(function (month) {
      if (!/^\d{4}-\d{2}$/.test(month)) { return; }
      var year = Number(month.slice(0, 4));
      var next = Number(month.slice(5)) + 1;
      if (next > 12) { next = 1; year += 1; }
      var firstOfNext = year + '-' + (next < 10 ? '0' : '') + next + '-01';
      found[month] = {from: month + '-01', to: RD.dates.add(firstOfNext, -1)};
    });
    (files.days || []).forEach(function (day) {
      if (!isDay(day)) { return; }
      var month = day.slice(0, 7);
      if (!found[month]) { found[month] = {from: day, to: day}; }
      if (day < found[month].from) { found[month].from = day; }
      if (day > found[month].to) { found[month].to = day; }
    });
    return Object.keys(found).filter(function (month) {
      return month >= oldest.slice(0, 7) && month <= newest.slice(0, 7);
    }).sort().reverse().map(function (month) { return found[month]; });
  }

  /* ---------- links to other weeks ---------- */

  function weekLinks(monday, thisMonday, groupId) {
    var tail = groupId ? '/' + groupId : '';
    var links = el('p', {class: 'lists-nav'});
    var earlier = RD.dates.add(monday, -7);
    var first = firstDay();
    if (!first || RD.dates.add(earlier, 6) >= first) {
      links.appendChild(el('a', {href: '#week/' + earlier + tail, text: 'Earlier: ' + span(earlier)}));
    }
    if (monday < thisMonday) {
      var later = RD.dates.add(monday, 7);
      if (later < thisMonday) {
        links.appendChild(el('a', {href: '#week/' + later + tail, text: 'Later: ' + span(later)}));
      }
      links.appendChild(el('a', {href: groupId ? '#week/' + thisMonday + tail : '#week', text: 'This week'}));
    }
    return links;
  }

  /* ---------- the week ---------- */

  function groupBlock(group, mine, any, grey, monday, current) {
    var block = el('section', {class: 'week-group'});
    block.appendChild(el('h4', {text: group.label}));
    if (mine.length) {
      block.appendChild(titleList(mine, grey, 'h5'));
    } else if (any) {
      block.appendChild(el('p', {class: 'lists-quiet', text: 'Nothing more here.'}));
    } else {
      block.appendChild(el('p', {class: 'lists-quiet',
        text: current ? 'Nothing found yet this week.' : 'Nothing found that week.'}));
    }
    if (any) {
      var words = current ? 'Everything found this week' : 'Everything found that week';
      block.appendChild(el('p', {class: 'lists-more'},
        el('a', {href: '#week/' + monday + '/' + group.id, text: words,
          attr: {'aria-label': words + ': ' + group.label}})));
    }
    return block;
  }

  // A conference supplement that arrived this week: its abstracts on the focus.
  // They are not in PubMed and never become cards, so the job lists them apart.
  function meetingBlock(living, monday, grey) {
    var sunday = RD.dates.add(monday, 6);
    var block = el('section', {class: 'week-extra'});
    block.appendChild(el('h3', {class: 'lists-sub', text: 'Meeting abstracts'}));
    var any = false;
    ((living && living.meetings) || []).forEach(function (meeting) {
      if (!meeting || !isDay(meeting.day) || meeting.day < monday || meeting.day > sunday) { return; }
      var papers = [];
      (meeting.on_focus || []).forEach(function (item) {
        if (!item || !item.id || !item.t) { return; }
        papers.push(RD.data.find(item.id) || {
          id: item.id, pmid: '', t: item.t, fa: item.fa || '', la: '', j: meeting.journal || '',
          d: meeting.day, day: meeting.day, src: 'crossref', by: [], g: {}, x: 'meeting', np: true,
          why: 'A meeting abstract from a conference supplement. It is listed because its title is on ' +
            'your focus. PubMed does not list meeting abstracts, and they never become cards.'
        });
      });
      if (!papers.length) { return; }
      any = true;
      block.appendChild(el('p', {class: 'lists-quiet',
        text: (meeting.journal || 'A journal') + ' registered a conference supplement on ' +
          RD.dates.show(meeting.day) + '. These are its abstracts on your focus. PubMed does not list ' +
          'them, and they never become cards.'}));
      block.appendChild(titleList(papers, grey, 'h4'));
    });
    return any ? block : null;
  }

  // Once a quarter the job lists up to five papers that never had a card and that cards in the
  // focus now cite. The list is shown with the week it was made in and the three weeks after.
  function missedBlock(living, monday, grey) {
    var missed = living && living.may_have_missed;
    if (!missed || !isDay(missed.made) || !missed.papers || !missed.papers.length) { return null; }
    var madeMonday = RD.dates.monday(missed.made);
    if (monday < madeMonday || monday > RD.dates.add(madeMonday, 21)) { return null; }

    var entries = missed.papers.slice(0, 5);
    var block = el('section', {class: 'week-extra'});
    block.appendChild(el('h3', {class: 'lists-sub', text: 'You may have missed'}));
    block.appendChild(el('p', {class: 'lists-quiet',
      text: 'Papers that never had a card, and that cards in your focus now cite. The job makes this ' +
        'list once a quarter. This one is from ' + RD.dates.show(missed.made) + '.'}));
    var list = el('ul', {class: 'rows lists-titles'});
    block.appendChild(list);
    var note = el('p', {class: 'lists-quiet', role: 'status'});
    block.appendChild(note);

    // Draw what is known; return the ids still to be looked up.
    function draw() {
      clear(list);
      var lack = [];
      entries.forEach(function (entry) {
        var paper = (entry && typeof entry === 'object') ? entry : RD.data.find(entry);
        if (paper && paper.id && paper.t) {
          list.appendChild(RD.titleRow(paper, {grey: grey(paper.id), heading: 'h4'}));
        } else if (typeof entry === 'string') {
          lack.push(entry);
        }
      });
      return lack;
    }

    var lack = draw();
    if (lack.length) {
      // These papers are months old, so their lines are in older files. Open those only when asked.
      var some = lack.length < entries.length;
      var button = el('button', {type: 'button', class: 'lists-button',
        text: some ? 'Show the others' : 'Show them'});
      var holder = el('p', {class: 'lists-act'}, button);
      block.insertBefore(holder, note);
      button.addEventListener('click', function () {
        block.removeChild(holder);
        note.textContent = 'Looking through earlier months.';
        var months = monthsWithFiles(RD.dates.add(missed.made, -500), missed.made);
        function step() {
          if (!draw().length || !months.length) { return Promise.resolve(); }
          var month = months.shift();
          return RD.data.papers(month.from, month.to).then(step, step);
        }
        step().then(function () {
          note.textContent = draw().length ? 'Some of them could not be found in the job’s files.' : '';
        });
      });
    }
    return block;
  }

  function drawWeek(box, monday, thisMonday, papers, living) {
    var current = monday === thisMonday;
    var grey = seenBefore();
    var byId = {};
    papers.forEach(function (paper) { byId[paper.id] = paper; });

    var picked = RD.pick.weekLists({papers: papers, monday: monday}) || {};
    var cards = asPapers(picked.cards, byId);
    var isCard = {};
    cards.forEach(function (paper) { isCard[paper.id] = true; });

    clear(box);
    box.appendChild(el('h2', {class: 'lists-h',
      text: current ? 'This week: ' + span(monday) : 'The week of ' + span(monday)}));
    box.appendChild(weekLinks(monday, thisMonday, ''));

    var cols = el('div', {class: 'week-cols'});
    box.appendChild(cols);

    // 1. The week's cards.
    var cardBox = el('section', {class: 'week-cards', attr: {'aria-label': 'Cards of the week'}});
    cols.appendChild(cardBox);
    // A card read here counts as seen, as on Today, so that Today does not show it again.
    var seenCards = {};
    try { seenCards = (RD.store && RD.store.seenCards && RD.store.seenCards()) || {}; } catch (e) { seenCards = {}; }
    cards.forEach(function (paper) {
      var card = RD.card(paper, {position: '', open: false});
      cardBox.appendChild(card);
      if (!seenCards[paper.id] && watcher && RD.store && RD.store.sawCard) {
        watcher.add(card.querySelector('.act'), function () { RD.store.sawCard(paper.id, RD.dates.today()); });
      }
    });
    var failed = !!(RD._core && RD._core.trouble().length);      // a file that did not load is not an empty week
    if (!cards.length) {
      var none;
      if (failed) {
        none = 'Not all of this week\u2019s papers could be loaded.';
      } else if (!papers.length) {
        none = current ? 'Nothing has arrived yet this week.' : 'The job found nothing that week.';
      } else {
        none = current ? 'No paper has cleared the bar yet this week.' : 'No paper cleared the bar that week.';
      }
      cardBox.appendChild(el('p', {class: 'lists-done', text: none}));
    }

    // 2. The rest of the best in each group, as titles.
    var side = el('div', {class: 'week-side'});
    cols.appendChild(side);
    if (papers.length) {
      side.appendChild(el('h3', {class: 'lists-sub', text: 'Also this week'}));
      side.appendChild(el('p', {class: 'lists-quiet',
        text: 'The best of the rest: in your focus, in each field and in the leading journals. ' +
          'A title opens its card.'}));
      groups().forEach(function (group) {
        var mine = asPapers(picked[group.id], byId).filter(function (paper) { return !isCard[paper.id]; });
        var any = papers.some(function (paper) { return paper.g && paper.g[group.id] !== undefined; });
        side.appendChild(groupBlock(group, mine, any, grey, monday, current));
      });
    }

    // 3 and 4. Meeting abstracts, and the quarterly second look.
    var meetings = meetingBlock(living, monday, grey);
    if (meetings) { side.appendChild(meetings); }
    var missed = missedBlock(living, monday, grey);
    if (missed) { side.appendChild(missed); }

    box.appendChild(weekLinks(monday, thisMonday, ''));
  }

  /* ---------- everything found in one group ---------- */

  function drawGroup(box, monday, thisMonday, group, papers) {
    var current = monday === thisMonday;
    var grey = seenBefore();
    var mine = papers.filter(function (paper) { return paper.g && paper.g[group.id] !== undefined; });
    // The same order the bars use: most points, then found by more searches, then newest.
    mine.sort(function (a, b) {
      var pa = Number(a.g[group.id]) || 0;
      var pb = Number(b.g[group.id]) || 0;
      if (pa !== pb) { return pb - pa; }
      var sa = (a.by || []).length;
      var sb = (b.by || []).length;
      if (sa !== sb) { return sb - sa; }
      if (a.d !== b.d) { return String(a.d) < String(b.d) ? 1 : -1; }
      return a.id < b.id ? -1 : 1;
    });

    clear(box);
    box.appendChild(el('h2', {class: 'lists-h', text: group.label + ': everything found, ' + span(monday)}));
    box.appendChild(el('p', {class: 'lists-nav'},
      el('a', {href: current ? '#week' : '#week/' + monday,
        text: current ? 'Back to this week' : 'Back to the week of ' + span(monday)})));

    var column = el('div', {class: 'lists-column'});
    box.appendChild(column);
    if (mine.length) {
      column.appendChild(el('p', {class: 'lists-quiet',
        text: 'Every paper the job found for this group in that week, highest points first. ' +
          'A title opens its card, which says why the paper was or was not shown.'}));
      column.appendChild(titleList(mine, grey, 'h3', function (paper) {
        var points = Math.round(Number(paper.g[group.id]) * 100) / 100;
        return points + (points === 1 ? ' point' : ' points') + (paper.card ? ', had a card' : '');
      }));
    } else {
      column.appendChild(el('p', {class: 'lists-done',
        text: RD._core && RD._core.trouble().length ? 'Not all of this week\u2019s papers could be loaded.' : current ? 'The job has found nothing for this group yet this week.' :
          'The job found nothing for this group that week.'}));
    }
    box.appendChild(weekLinks(monday, thisMonday, group.id));
  }

  /* ---------- the screen ---------- */

  function render(main, args) {
    args = args || [];
    if (watcher) { watcher.stop(); }
    watcher = RD.cardWatcher ? RD.cardWatcher() : null;
    var thisMonday = RD.dates.monday(RD.dates.today());
    var monday = isDay(args[0]) ? RD.dates.monday(args[0]) : thisMonday;
    if (monday > thisMonday) { monday = thisMonday; }
    var group = null;
    if (args[1]) {
      groups().forEach(function (one) { if (one.id === args[1]) { group = one; } });
    }

    // Everything this screen draws goes inside one box, so a late answer cannot touch another screen.
    var box = el('div', {class: 'lists week'});
    main.appendChild(box);
    box.appendChild(el('p', {class: 'lists-quiet', role: 'status', text: 'Loading the week.'}));

    var papers = RD.data.papers(monday, RD.dates.add(monday, 6));
    var living = group ? Promise.resolve({}) :
      Promise.resolve().then(function () { return RD.data.living(); }).then(null, function () { return {}; });

    Promise.all([papers, living]).then(function (got) {
      if (group) {
        drawGroup(box, monday, thisMonday, group, got[0] || []);
      } else {
        drawWeek(box, monday, thisMonday, got[0] || [], got[1] || {});
      }
    }).then(null, function (problem) {
      if (window.console && window.console.error) { window.console.error(problem); }
      clear(box);
      box.appendChild(el('h2', {class: 'lists-h', text: 'This week'}));
      box.appendChild(el('p', {text: 'This week’s papers could not be loaded. Check the connection, then try again.'}));
      box.appendChild(el('p', {class: 'lists-act'},
        el('button', {type: 'button', class: 'lists-button', text: 'Try again', on: {click: function () { RD.refresh(); }}})));
      box.appendChild(weekLinks(monday, thisMonday, ''));
    });
  }

  RD.route('week', {title: 'This week', render: render});
})();
