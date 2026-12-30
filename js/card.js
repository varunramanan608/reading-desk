/* Reading Desk: the card.

   RD.card(paper, {position: '1 of 5', open: false}) -> <article>   the one way a paper is shown
   RD.titleRow(paper, {grey: false}) -> <li>                        one title in a list; it opens as a card in place
   RD.cardWatcher() -> {add(node, done), stop()}                    tells when a card has been on screen for a second

   Closed, a card shows what the daily job wrote down: group, title, journal, date, authors,
   the facts line, one quoted sentence, at most one flag, and "Builds on".
   Open, it adds the abstract, which the page fetches from PubMed and keeps on the device. The
   abstract is never stored in the repository. A paper that PubMed does not hold says so in
   plain words; if Crossref has its abstract, that is shown instead. Either way the card gives
   why the paper was chosen, its links and "Copy for an assistant".

   Everything fetched is put on the page as text (RD.inline, textContent). Needs core.js.
*/
(function () {
  'use strict';

  var RD = window.RD;
  if (!RD || !RD.el) { return; }
  var el = RD.el;
  var S = RD._core.store;
  var count = 0;

  // The six facts the reader looks for first, as questions to paste into any assistant.
  var SIX_QUESTIONS = [
    'What was the sample size, in total and in each group?',
    'What was the stimulation or lesion target, and how was it chosen and checked?',
    'What signal was recorded, from where, and how?',
    'What task did the participants do, and what did it measure?',
    'What predicted response to the treatment, and how strongly?',
    'If the trial failed or the result was negative, why did it fail?'
  ];

  function idOf(paper) { return String(paper.id || (paper.pmid ? 'pmid:' + paper.pmid : '')); }

  function groupLabel(id) {
    var label = '';
    (RD.groups || []).forEach(function (group) { if (group.id === id) { label = group.label; } });
    return label;
  }

  // "Your focus: OCD", "Neuromodulation", or "Not ranked yet" for a paper the job has not judged.
  function whereWords(paper) {
    var group = paper.card || '';
    if (!group && paper.g) {
      Object.keys(paper.g).forEach(function (id) {
        if (!group || Number(paper.g[id]) > Number(paper.g[group])) { group = id; }
      });
    }
    var label = groupLabel(group);
    if (!label) { return 'Not ranked yet'; }
    return group === 'focus' && paper.topic ? label + ': ' + paper.topic : label;
  }

  // PubMed ends every title with a full stop. The page leaves it off.
  function titleText(paper) {
    var t = String(paper.t || '').trim();
    if (/[^.]\.$/.test(t) && !/\b(?:[A-Za-z]\.){2,}$/.test(t)) { t = t.slice(0, -1); }
    return t || 'No title';
  }

  // "Brain Stimul, 22 Dec. Lange … Vinke"
  function sourceWords(paper) {
    var parts = [paper.j, RD.dates.show(paper.d)].filter(Boolean).join(', ');
    var who = paper.fa ? (paper.la && paper.la !== paper.fa ? paper.fa + ' \u2026 ' + paper.la : paper.fa) : '';
    var text = parts && who ? parts + '. ' + who : parts || who;
    if (paper.np) { text += (text ? '. ' : '') + 'Not in PubMed yet'; }
    return text;
  }

  function sectionLabel(label) {
    label = String(label || '').trim();
    return label ? label.charAt(0).toUpperCase() + label.slice(1).toLowerCase() : '';
  }

  function publisherLink(paper) {
    var id = String(paper.id || '');
    return /^10\.\d{4,9}\/\S+$/.test(id) ? 'https://doi.org/' + encodeURIComponent(id) : '';
  }

  function freeLink(paper) {
    return /^PMC\d+$/.test(paper.free || '') ? 'https://pmc.ncbi.nlm.nih.gov/articles/' + paper.free + '/' : '';
  }

  // An outside link. The address of this page is not passed on to the other site.
  function outside(address, words) {
    return el('a', {href: address, rel: 'noopener noreferrer'}, words);
  }

  // Why there is no abstract from PubMed, in one sentence.
  function noPubMedWords(paper) {
    return paper.np || paper.pre ? 'PubMed does not hold this paper yet, so there is no abstract to show here.'
      : 'PubMed does not hold this paper, so there is no abstract to show here.';
  }

  // The text that "Copy for an assistant" puts on the clipboard.
  function assistantText(paper, abstract) {
    var lines = ['Title: ' + RD._core.plain(titleText(paper))];
    var source = sourceWords(paper);
    if (source) { lines.push(source); }
    if (paper.pmid) { lines.push('PubMed ID: ' + paper.pmid); }
    if (publisherLink(paper)) { lines.push('DOI: ' + paper.id); }
    // A retraction, a concern or a correction goes with the text: whoever reads the answer must know.
    var flagged = RD._core.gravity(paper.flag) ? paper.flag : abstract && abstract.mark ? RD._core.markFlag(abstract.mark) : '';
    if (flagged) {
      lines.push('', 'WARNING: ' + String(flagged).replace(/\.$/, '') + '.' + (RD._core.gravity(flagged) === 3
        ? ' Take no number from this abstract. PubMed can keep the old abstract of a paper that was withdrawn. Start your answer with this warning.' : ''));
    }
    lines.push('', 'Abstract:');
    if (abstract && abstract.sections && abstract.sections.length) {
      abstract.sections.forEach(function (part) {
        lines.push((part.label ? sectionLabel(part.label) + ': ' : '') + RD._core.plain(part.text));
      });
    } else if (!RD.links.pubmed(paper)) {
      lines.push('(' + noPubMedWords(paper).replace(/\.$/, '') + '. Paste the abstract in by hand, in place of this line.)');
    } else {
      lines.push('(The abstract is not on this device. Paste it in by hand, in place of this line.)');
    }
    lines.push('', 'Answer each question from the abstract above and nothing else. Where the abstract does not say, write "not stated".');
    SIX_QUESTIONS.forEach(function (question, i) { lines.push((i + 1) + '. ' + question); });
    return lines.join('\n');
  }

  function copyText(text, button, box) {
    function done() {
      RD.say('Copied.');
      button.textContent = 'Copied';
      setTimeout(function () { button.textContent = 'Copy for an assistant'; }, 2500);
    }
    function byHand() {
      // The browser would not copy by itself: show the text, selected, to copy by hand.
      var old = box.querySelector('textarea');
      if (old) { old.parentNode.removeChild(old); }
      var area = el('textarea', {class: 'copybox', attr: {readonly: true, rows: '8', 'aria-label': 'Text to copy'}});
      area.value = text;
      box.appendChild(area);
      area.focus();
      area.select();
      RD.say('Select the text and copy it.');
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, byHand);
        return;
      }
    } catch (e) { /* fall through */ }
    byHand();
  }

  RD.card = function (paper, options) {
    paper = paper || {};
    options = options || {};
    var id = idOf(paper);
    var n = ++count;
    var heading = /^h[2-6]$/.test(options.heading || '') ? options.heading : 'h3';
    var article = el('article', {class: 'card', data: {id: id}});
    var abstract = null;                         // what PubMed sent, once it is here
    var more = null;                             // the open part, made the first time the card is opened

    // --- the closed card ---
    var where = el('p', {class: 'where'}, el('span', {text: whereWords(paper)}));
    if (options.position) {
      where.appendChild(document.createTextNode(' '));        // so that the two are read as two things
      where.appendChild(el('span', {text: options.position}));
    }
    article.appendChild(where);
    var title = el(heading, {class: 'title', tabindex: '-1'}, RD.inline(titleText(paper)));
    article.appendChild(title);
    var source = sourceWords(paper);
    if (source) { article.appendChild(el('p', {class: 'src', text: source})); }
    if (Array.isArray(paper.facts) && paper.facts.length) {
      article.appendChild(el('p', {class: 'facts'}, RD.inline(paper.facts.join(', '))));
    }
    if (paper.q && paper.q.s) {
      article.appendChild(el('p', {class: 'said'},
        el('span', {text: (paper.q.k === 'Authors conclude' ? 'Authors conclude' : 'Result') + ':'}),
        ' \u201c', RD.inline(paper.q.s), '\u201d'));
    }
    var flag = paper.flag || (paper.pre ? 'Preprint' : '');      // a preprint always says so, unless a graver flag stands there
    if (flag) {
      article.appendChild(el('p', {class: /retract|replac|correct|concern/i.test(flag) ? 'flag fix' : 'flag', text: flag}));
    }
    if (Array.isArray(paper.on) && paper.on.length) {
      var on = el('p', {class: 'on'}, el('span', {text: 'Builds on:'}), ' ');
      paper.on.slice(0, 2).forEach(function (work, i) {
        if (!work || !work.pmid) { return; }
        if (i) { on.appendChild(document.createTextNode(', ')); }
        on.appendChild(el('a', {href: '#guide/' + encodeURIComponent(work.pmid), title: 'PubMed ID ' + work.pmid,
          text: work.label || 'PubMed ' + work.pmid}));
      });
      article.appendChild(on);
    }

    // --- the three buttons ---
    var moreId = 'card-more-' + n;
    var abstractButton = el('button', {type: 'button', attr: {'aria-expanded': 'false', 'aria-controls': moreId}, on: {click: toggle}}, 'Abstract');
    var keepButton = el('button', {type: 'button', on: {click: keep}});
    // "Full text" is an ordinary link to the free copy, the DOI or PubMed. If the reader has
    // set a library link, the address through the library is worked out at the moment the link
    // is used, from the setting as it is then. It is never stored.
    var plainAddress = freeLink(paper) || publisherLink(paper) || RD.links.pubmed(paper);
    var fullText = plainAddress ? outside(plainAddress, 'Full text') : null;
    if (fullText) {
      ['click', 'auxclick', 'contextmenu', 'pointerdown'].forEach(function (kind) {
        fullText.addEventListener(kind, function () {
          var address = RD.links.fullText(paper);
          if (address) { fullText.setAttribute('href', address); }
        });
      });
    }
    var act = el('p', {class: 'act'}, abstractButton, keepButton, fullText);
    if (typeof options.onClose === 'function') {
      act.appendChild(el('button', {type: 'button', class: 'quiet', on: {click: function () { options.onClose(); }}}, 'Close'));
    }
    article.appendChild(act);
    var notStored = el('p', {class: 'note fix', role: 'alert'});
    notStored.hidden = true;
    article.appendChild(notStored);

    function showKept() {
      var able = S.has('keep') && S.has('isKept') && !!id;
      var kept = able && !!S.call('isKept', [id], false);
      keepButton.textContent = kept ? 'Kept' : 'Keep';
      keepButton.setAttribute('aria-pressed', kept ? 'true' : 'false');
      keepButton.disabled = !able;
      if (!able) { keepButton.title = 'Keeping is not available: part of the page did not load.'; }
      return kept;
    }
    function keep() {
      if (showKept()) {
        S.call('unkeep', [id]);
        RD.say('No longer kept. Kept can bring it back.');
      } else {
        S.call('keep', [paper, {q: (paper.qs && paper.qs[0]) || ''}]);
        // "Kept" is only true if the browser stored it.
        var why = S.call('_unsaved', [], '');
        notStored.textContent = why;
        notStored.hidden = !why;
        if (!why) { RD.say('Kept.'); }
      }
      showKept();
    }
    showKept();

    // --- the open card ---
    function build() {
      more = el('div', {class: 'more', id: moreId});

      var abstractBox = el('div', {class: 'abstract'});
      more.appendChild(abstractBox);
      fillAbstract(abstractBox);

      if (Array.isArray(paper.qs) && paper.qs.length) {
        // One question follows "Bears on:" on its line. Several get a line each, because a
        // question's wording is long.
        var bears = el('div', {class: 'bears'});
        var links = {}, order = [];
        paper.qs.forEach(function (q) {
          if (!/^[A-Za-z0-9_-]+$/.test(String(q)) || links[q]) { return; }
          links[q] = el('a', {href: '#q/' + q, text: 'Question ' + String(q).replace(/^Q/i, '')});
          order.push(q);
        });
        if (order.length === 1) {
          bears.appendChild(el('p', {}, el('span', {text: 'Bears on:'}), ' ', links[order[0]]));
        } else if (order.length) {
          bears.appendChild(el('p', {}, el('span', {text: 'Bears on:'})));
          order.forEach(function (q) { bears.appendChild(el('p', {}, links[q])); });
        }
        if (order.length) { more.appendChild(bears); }
        RD.data.questions().then(function (questions) {        // add the wording of each question, if it loads
          (questions || []).forEach(function (question) {
            if (question && links[question.id] && question.question) {
              links[question.id].textContent = 'Question ' + String(question.id).replace(/^Q/i, '') + ': ' + RD._core.plain(question.question);
            }
          });
        }, function () {});
      }

      if (paper.why) {
        more.appendChild(el('p', {class: 'why'}, el('span', {text: paper.card ? 'Why it was chosen:' : 'Why it was not a card:'}), ' ', String(paper.why)));
      }

      (Array.isArray(paper.also) ? paper.also : []).forEach(function (item) {
        if (!item || !item.t) { return; }
        var kind = item.kind === 'comment' ? 'Comment on this paper:' : item.kind === 'preprint' ? 'Its preprint:' :
          item.kind === 'published' ? 'Published version:' : 'Also:';
        var link = RD.links.pubmed(item) || publisherLink(item);
        more.appendChild(el('p', {class: 'also'}, el('span', {text: kind}), ' ',
          link ? outside(link, RD.inline(String(item.t))) : RD.inline(String(item.t))));
      });

      var go = el('p', {class: 'go'});
      var own = RD.links.preprint(paper);        // a preprint's page on its own server, where the page knows the server
      if (RD.links.pubmed(paper)) { go.appendChild(outside(RD.links.pubmed(paper), 'PubMed')); }
      if (own) { go.appendChild(outside(own.url, 'On ' + own.name)); }
      if (publisherLink(paper)) {
        var doiLink = outside(publisherLink(paper), paper.pre ? 'DOI' : 'Publisher\u2019s page');
        doiLink.title = 'DOI ' + paper.id;
        go.appendChild(doiLink);
      }
      if (freeLink(paper)) { go.appendChild(outside(freeLink(paper), 'Free full text')); }
      // A file download can leave a page that was added to an iPhone's home screen stuck, so the
      // EndNote file is offered in a browser only. (Kept exports many papers at once, from the Mac.)
      var installed = window.navigator.standalone === true ||
        !!(window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
      if (RD.links.ris(paper) && !installed) { go.appendChild(outside(RD.links.ris(paper), 'For EndNote')); }
      if (go.firstChild) { more.appendChild(go); }

      var copyBox = el('div', {class: 'copy'});
      var copyButton = el('button', {type: 'button', on: {click: function () {
        copyText(assistantText(paper, abstract), copyButton, copyBox);
      }}}, 'Copy for an assistant');
      copyBox.appendChild(el('p', {class: 'act'}, copyButton));
      more.appendChild(copyBox);

      article.appendChild(more);
    }

    function showAbstract(box, from) {
      abstract.sections.forEach(function (part) {
        box.appendChild(el('p', {}, part.label ? el('b', {text: sectionLabel(part.label) + '. '}) : null, RD.inline(part.text)));
      });
      box.appendChild(el('p', {class: 'small', text: from}));
    }

    // A paper PubMed does not hold. The card says so, and works as it is. If Crossref has the
    // abstract (publishers and some preprint servers give it one), that is shown under the
    // sentence; if Crossref cannot be reached or has none, nothing more is said.
    function fillWithoutPubMed(box) {
      box.appendChild(el('p', {class: 'note', text: noPubMedWords(paper)}));
      if (!publisherLink(paper)) { return; }
      RD._core.crossrefAbstract(paper.id).then(function (found) {
        if (!found || !found.sections.length || !box.isConnected) { return; }
        abstract = found;
        showAbstract(box, 'Abstract from Crossref, as the ' + (paper.pre ? 'preprint server' : 'publisher') + ' gave it.');
      }, function () {});
    }

    function fillAbstract(box) {
      box.textContent = '';
      if (!RD.links.pubmed(paper)) {
        fillWithoutPubMed(box);
        return;
      }
      box.appendChild(el('p', {class: 'note', text: 'Fetching the abstract from PubMed\u2026'}));
      RD.pubmed.abstracts([paper.pmid]).then(function (found) {
        box.textContent = '';
        abstract = found[String(paper.pmid)] || null;
        if (!abstract) {
          box.appendChild(el('p', {class: 'note', text: 'PubMed did not return this paper.'}));
          return;
        }
        if (!abstract.sections.length) {
          box.appendChild(el('p', {class: 'note', text: 'This paper has no abstract in PubMed.'}));
          return;
        }
        // PubMed's record, read just now, can know of a retraction that the daily job has not met yet.
        var graver = RD._core.gravity(abstract.mark) > RD._core.gravity(paper.flag) ? RD._core.markFlag(abstract.mark) : '';
        if (graver) { box.appendChild(el('p', {class: 'flag fix', text: graver + ', says PubMed.'})); }
        if (RD._core.gravity(graver || paper.flag) === 3) {
          box.appendChild(el('p', {class: 'fix', text: 'PubMed can keep the old abstract of a paper that was retracted or replaced. Do not take a number from this one.'}));
        }
        showAbstract(box, 'Abstract from PubMed.' + (abstract.copyright ? ' ' + abstract.copyright : ''));
      }, function () {
        box.textContent = '';
        box.appendChild(el('p', {class: 'note'}, 'The abstract could not be fetched. PubMed may be busy, or there is no connection. ',
          el('button', {type: 'button', class: 'quiet', on: {click: function () { fillAbstract(box); }}}, 'Try again')));
      });
    }

    function toggle() {
      var open = abstractButton.getAttribute('aria-expanded') !== 'true';
      if (open && !more) { build(); }
      if (more) { more.hidden = !open; }
      abstractButton.setAttribute('aria-expanded', open ? 'true' : 'false');
      abstractButton.textContent = open ? 'Hide abstract' : 'Abstract';
      article.classList.toggle('open', open);
    }

    if (options.open) { toggle(); }
    return article;
  };

  // "A card counts as seen once its last line has been on screen for one second."
  // RD.cardWatcher() -> {add(node, done), stop()}: done() is called once, when the node has been
  // fully in view for a second while the page itself was in view. Today and This week hand it
  // the last line of each card (and Today each title in the field lists).
  RD.cardWatcher = function () {
    var items = [];                              // {node, done, timer}
    var observer = null;
    function drop(item) {
      var at = items.indexOf(item);
      if (at >= 0) { items.splice(at, 1); }
    }
    function look(entries) {
      entries.forEach(function (entry) {
        var item = null;
        items.forEach(function (one) { if (one.node === entry.target) { item = one; } });
        if (!item) { return; }
        var inView = entry.isIntersecting && entry.intersectionRatio >= 0.95;
        if (inView && !item.timer) {
          item.timer = setTimeout(function () {
            item.timer = null;
            if (document.visibilityState !== 'visible' || !item.node.isConnected) { return; }   // looked at again when the page is back
            observer.unobserve(item.node);
            drop(item);
            item.done();
          }, 1000);
        } else if (!inView && item.timer) {
          clearTimeout(item.timer);
          item.timer = null;
        }
      });
    }
    function again() {                           // the page came back into view: ask about every element afresh
      if (document.visibilityState !== 'visible' || !observer) { return; }
      items.forEach(function (item) {
        observer.unobserve(item.node);
        observer.observe(item.node);
      });
    }
    if (window.IntersectionObserver) {
      observer = new IntersectionObserver(look, {threshold: [0, 0.95, 1]});
      document.addEventListener('visibilitychange', again);
    }
    return {
      add: function (node, done) {
        if (!observer || !node) { return; }
        items.push({node: node, done: done, timer: null});
        observer.observe(node);
      },
      stop: function () {
        if (observer) { observer.disconnect(); }
        document.removeEventListener('visibilitychange', again);
        items.forEach(function (item) { clearTimeout(item.timer); });
        items = [];
      }
    };
  };

  // One title in a list: "Title  Journal, 24 Dec". Pressing it opens the paper as a card in
  // place; the card's Close button puts the title back.
  RD.titleRow = function (paper, options) {
    paper = paper || {};
    options = options || {};
    var li = el('li', {class: options.grey ? 'row seen' : 'row', data: {id: idOf(paper)}});
    var small = [paper.j, RD.dates.show(paper.d)].filter(Boolean).join(', ');
    if (paper.np) { small += (small ? ' \u00b7 ' : '') + 'not in PubMed yet'; }
    if (options.note) { small += (small ? ' \u00b7 ' : '') + options.note; }
    var button = el('button', {type: 'button', class: 'rowtitle', attr: {'aria-expanded': 'false'}},
      el('span', {class: 'in'}, el('span', {class: 't'}, RD.inline(titleText(paper))), small ? ' ' : null, small ? el('small', {text: small}) : null));
    var card = null;
    function close() {
      if (card && card.parentNode) { card.parentNode.removeChild(card); }
      card = null;
      button.hidden = false;
      button.setAttribute('aria-expanded', 'false');
      li.classList.remove('opened');
      button.focus();
    }
    button.addEventListener('click', function () {
      card = RD.card(paper, {open: true, onClose: close, heading: options.heading || 'h4'});
      button.hidden = true;
      button.setAttribute('aria-expanded', 'true');
      li.classList.add('opened');
      li.appendChild(card);
      var title = card.querySelector('.title');
      if (title) { title.focus(); }
    });
    li.appendChild(button);
    return li;
  };
})();
