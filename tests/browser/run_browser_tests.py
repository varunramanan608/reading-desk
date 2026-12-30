#!/usr/bin/env python3
"""Test 12, "Reading": every screen of the page in a real browser, opened from disk.

    python3 tests/browser/run_browser_tests.py [--site DIR] [--data DIR] [--out DIR] [--chrome PATH] [--only today,week]

    --site DIR    the top folder of the site (default: the folder two above this file)
    --data DIR    a data folder to show in place of the site's own data/ (for example a sample)
    --out DIR     where the screenshots and the saved pages go (default: a new folder in the temporary directory)
    --only LIST   parts to test, by name: today, week, classics, question, guide, kept, search, how, print, visits

What it does. It starts Chrome or Chromium without a window and drives it from here, with
nothing but Python's standard library. The page is opened from disk (file://), never from a
server, and nothing is added to the page: it is measured from outside, the way the browser's
own developer tools would. The browser is cut off from the network, so the page under test
cannot reach PubMed or GitHub from here.

Every screen (Today, This week, Classics, a question page, a reading guide, Kept, Search,
How it works) is opened at 390 x 844 and at 1440 x 900, in light and in dark, twice: once
with ordinary data and once with the data of hostile_data.py, in which every text is an
attack. Each time it saves a screenshot and a copy of the page as the browser holds it, and
checks:

    it drew       the right screen, with text on it; no "undefined", no error message, no script error
    width         nothing is wider than the window
    44 px         every button, field and stand-alone link is at least 44 px high
    contrast      every piece of text has a contrast of at least 4.5 to 1 with what is behind it
    no harm       no script, image, frame or handler came out of the data; no javascript: link
    manners       no progress bar, no "load more", no count of unread or missed papers

Once for each screen it also walks the page with the Tab key, as a reader without a mouse
would: every button, link and field must take the focus, in the order of the page, and show
where the focus is. Nothing that takes clicks may be out of reach of the keyboard.

It also checks, without a browser, the colours named in css/desk.css (4.5 to 1 in both
looks) and that the page's own code never turns text into HTML; and with the browser, that
a title with <sub>, <sup> and <i> shows real subscript, superscript and italics, that each
question page prints on two sides of one sheet, and that a reader who comes back after a
week and a half finds at most 15 cards, none of them seen before, and the same classic.

What it cannot check is said at the end of its report.

Exit status: 0 everything passed, 1 something failed, 2 not run (no Chrome or Chromium found).
Standard library only. Works on Python 3.9 and later, on a Mac or on Linux.
"""
import argparse
import base64
import datetime
import fcntl
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import hostile_data  # noqa: E402  (the data set in which every text is an attack)

SCREEN_NAMES = ['today', 'week', 'classics', 'question', 'guide', 'kept', 'search', 'how']
SIZES = [(390, 844), (1440, 900)]
THEMES = ['light', 'dark']
SMALLEST = 44          # px: BUILD_PROMPT section 5, "Manners". This number is the test: do not lower it.
CONTRAST = 4.5         # to 1, for every text
SIDES_OF_PAPER = 2     # a question page prints on one sheet, front and back
MOST_A_DAY = 5
MOST_ON_RETURN = 15


class NotRun(Exception):
    """The browser could not be started. The message says why."""


class BrowserError(Exception):
    """The browser did not do what it was asked."""


# ---------------------------------------------------------------------------------------------
# Talking to Chrome
# ---------------------------------------------------------------------------------------------
# Chrome started with --remote-debugging-pipe reads commands on file number 3 and answers on
# file number 4. A command is one line of JSON that ends with a zero byte; so is an answer.
# This is the same channel the well-known browser test tools use. No port is opened.

def find_chrome(given):
    candidates = [given, os.environ.get('CHROME'),
                  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                  '/Applications/Chromium.app/Contents/MacOS/Chromium',
                  shutil.which('google-chrome'), shutil.which('google-chrome-stable'),
                  shutil.which('chromium'), shutil.which('chromium-browser'), shutil.which('chrome')]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


STARTING = threading.Lock()     # one Chrome is started at a time


class Browser:
    def __init__(self, chrome, profile):
        with STARTING:
            self._start(chrome, profile)
        self._buffer = bytearray()
        self._id = 0
        self.events = []
        self.session = None
        try:
            target = self.call('Target.createTarget', {'url': 'about:blank'}, browser=True, seconds=30)['targetId']
            self.session = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True}, browser=True)['sessionId']
            for domain in ('Page', 'Runtime', 'Log'):
                self.call(domain + '.enable')
            self.call('Emulation.setFocusEmulationEnabled', {'enabled': True})
        except (BrowserError, OSError) as problem:
            self.close()
            raise NotRun('Chrome started but did not answer: %s' % problem)

    def _start(self, chrome, profile):
        to_chrome_read, self._write = os.pipe()
        self._read, from_chrome_write = os.pipe()

        def wire():     # runs in the new process just before it becomes Chrome
            a = fcntl.fcntl(to_chrome_read, fcntl.F_DUPFD, 10)
            b = fcntl.fcntl(from_chrome_write, fcntl.F_DUPFD, 10)
            os.dup2(a, 3)
            os.dup2(b, 4)

        args = [chrome, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                '--user-data-dir=' + profile, '--remote-debugging-pipe',
                # Cut off from the network: no name can be looked up, so no request leaves this computer.
                '--host-resolver-rules=MAP * ~NOTFOUND', '--disable-background-networking', '--disable-component-update',
                '--disable-sync', '--disable-default-apps', '--disable-extensions', '--metrics-recording-only',
                '--hide-scrollbars', '--force-color-profile=srgb', '--force-device-scale-factor=1', 'about:blank']
        if sys.platform.startswith('linux'):
            args.insert(1, '--no-sandbox')          # GitHub's machines run as a user that Chrome's sandbox refuses
        try:
            # Chrome reads its orders on descriptor 3 and answers on 4. wire() puts the two pipes there inside
            # the new process; everything else this program has open is closed by the system when Chrome
            # starts, because Python opens every file that way. (Naming 3 and 4 in pass_fds instead made the
            # start fail with "Bad file descriptor" whenever another part of this test, running beside this
            # one, had just closed a file with one of those numbers.)
            self.process = subprocess.Popen(args, preexec_fn=wire, close_fds=False,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as problem:
            raise NotRun('Chrome could not be started: %s' % problem)
        finally:
            os.close(to_chrome_read)
            os.close(from_chrome_write)

    def _next(self, seconds):
        """One message from Chrome."""
        deadline = time.time() + seconds
        while True:
            end = self._buffer.find(b'\0')
            if end >= 0:
                message = bytes(self._buffer[:end])
                del self._buffer[:end + 1]
                return json.loads(message.decode('utf-8'))
            left = deadline - time.time()
            if left <= 0:
                raise BrowserError('no answer from Chrome in %d seconds' % seconds)
            ready, _, _ = select.select([self._read], [], [], left)
            if ready:
                chunk = os.read(self._read, 1 << 20)
                if not chunk:
                    raise BrowserError('Chrome closed')
                self._buffer.extend(chunk)

    def call(self, method, params=None, browser=False, seconds=30):
        self._id += 1
        message = {'id': self._id, 'method': method, 'params': params or {}}
        if self.session and not browser:
            message['sessionId'] = self.session
        data = json.dumps(message).encode('utf-8') + b'\0'
        while data:
            data = data[os.write(self._write, data):]
        while True:
            reply = self._next(seconds)
            if reply.get('id') == self._id:
                if 'error' in reply:
                    raise BrowserError('%s: %s' % (method, reply['error'].get('message', 'error')))
                return reply.get('result', {})
            self.events.append(reply)

    def js(self, expression, seconds=30):
        """Works something out inside the page and returns the value. Nothing is left behind in the page."""
        result = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True, 'awaitPromise': True}, seconds=seconds)
        if result.get('exceptionDetails'):
            details = result['exceptionDetails']
            raise BrowserError('the measuring script failed: %s' % (details.get('exception', {}).get('description') or details.get('text')))
        return result.get('result', {}).get('value')

    def size(self, width, height, theme):
        self.call('Emulation.setDeviceMetricsOverride', {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
        # Only the light or dark wish of the device is set. The kind of medium is left alone, so that printing prints.
        self.call('Emulation.setEmulatedMedia', {'media': '', 'features': [{'name': 'prefers-color-scheme', 'value': theme}]})

    def open(self, address, seconds=15):
        """Loads an address afresh and waits until the screen has stopped changing. Returns the script errors seen."""
        self.call('Page.navigate', {'url': 'about:blank'})
        self.events = []
        self.call('Page.navigate', {'url': address})
        deadline = time.time() + seconds
        last, same, state = None, 0, 'loading'
        while time.time() < deadline:
            time.sleep(0.12)
            try:
                state = self.js(PAGE_STATE)
            except BrowserError:
                state = 'loading'
            if state and state.startswith('ready'):
                same = same + 1 if state == last else 0
                if same >= 3:
                    break
            last = state
        return state

    def errors(self):
        """Script errors and page complaints since the last open(). Failed network requests are expected here: the network is cut."""
        out = []
        for event in self.events:
            method, params = event.get('method'), event.get('params', {})
            if method == 'Runtime.exceptionThrown':
                details = params.get('exceptionDetails', {})
                out.append('script error: %s' % (details.get('exception', {}).get('description') or details.get('text') or 'unknown').split('\n')[0])
            elif method == 'Log.entryAdded':
                entry = params.get('entry', {})
                if entry.get('level') == 'error' and entry.get('source') != 'network':
                    out.append('%s: %s' % (entry.get('source'), entry.get('text', '').split('\n')[0]))
            elif method == 'Runtime.consoleAPICalled' and params.get('type') in ('error', 'assert'):
                words = ' '.join(str(arg.get('value', arg.get('description', ''))) for arg in params.get('args', []))
                out.append('the page reported: %s' % words.split('\n')[0][:300])
        return out

    def key(self, name, code, number, text=None):
        down = {'type': 'keyDown' if text else 'rawKeyDown', 'key': name, 'code': code, 'windowsVirtualKeyCode': number, 'nativeVirtualKeyCode': number}
        if text:
            down['text'] = text
        self.call('Input.dispatchKeyEvent', down)
        self.call('Input.dispatchKeyEvent', {'type': 'keyUp', 'key': name, 'code': code, 'windowsVirtualKeyCode': number, 'nativeVirtualKeyCode': number})

    def screenshot(self, path):
        data = base64.b64decode(self.call('Page.captureScreenshot', {'format': 'png'}, seconds=60)['data'])
        with open(path, 'wb') as handle:
            handle.write(data)
        return len(data)

    def pdf_pages(self, save_as=None):
        """How many sides of A4 the page prints on."""
        data = base64.b64decode(self.call('Page.printToPDF', {'paperWidth': 8.27, 'paperHeight': 11.69, 'printBackground': False}, seconds=60)['data'])
        if save_as:
            with open(save_as, 'wb') as handle:
                handle.write(data)
        counts = [int(n) for n in re.findall(rb'/Type\s*/Pages\b[^>]*?/Count\s+(\d+)', data)] + [int(n) for n in re.findall(rb'/Count\s+(\d+)[^>]*?/Type\s*/Pages\b', data)]
        return max(counts) if counts else len(re.findall(rb'/Type\s*/Page\b(?!s)', data))

    def close(self):
        try:
            if self.process.poll() is None:
                try:
                    self.call('Browser.close', browser=True, seconds=5)
                except (BrowserError, OSError):
                    pass
                try:
                    self.process.wait(8)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(5)
        finally:
            for number in (self._read, self._write):
                try:
                    os.close(number)
                except OSError:
                    pass


# ---------------------------------------------------------------------------------------------
# What is asked of the page (plain JavaScript, run by the browser from outside the page)
# ---------------------------------------------------------------------------------------------

PAGE_STATE = r"""
(function () {
  var main = document.getElementById('main');
  if (document.readyState !== 'complete' || !main) { return 'loading'; }
  if (!main.getAttribute('data-screen')) { return 'starting'; }
  var waiting = main.querySelector('.wait, .cl-wait');
  if (waiting && /Loading|Fetching/.test(waiting.textContent)) { return 'waiting'; }
  return 'ready ' + document.body.textContent.length + ' ' + document.getElementsByTagName('*').length;
})()
"""

# Shared helpers for the scripts below.
HELPERS = r"""
  function shown(el) {
    if (!el.getClientRects().length) { return false; }
    if (el.checkVisibility && !el.checkVisibility()) { return false; }
    // What is inside a closed <details> is not on the page, except its summary line.
    for (var d = el.parentElement && el.parentElement.closest('details:not([open])'); d; d = d.parentElement && d.parentElement.closest('details:not([open])')) {
      var line = d.querySelector(':scope > summary');
      if (!line || !line.contains(el)) { return false; }
    }
    var s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none';
  }
  function words(el) { return (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim(); }
  function where(el) {
    var parts = [];
    for (var e = el; e && e.nodeType === 1 && parts.length < 4; e = e.parentElement) {
      var one = e.localName + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/).join('.') : '');
      parts.unshift(one);
      if (e.id) { break; }
    }
    return parts.join(' > ');
  }
  var FOCUS = 'a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex], [contenteditable=""], [contenteditable=true]';
  function takesFocus(el) {
    if (!el.matches(FOCUS) || el.disabled || !shown(el)) { return false; }
    var t = el.getAttribute('tabindex');
    if (t !== null && parseInt(t, 10) < 0) { return false; }
    if (t !== null && !el.matches('a[href], button, input, select, textarea, summary') && isNaN(parseInt(t, 10))) { return false; }
    return !el.closest('[inert]');
  }
  function focusList() {
    var radios = {};
    return Array.prototype.filter.call(document.querySelectorAll(FOCUS), function (el) {
      if (!takesFocus(el)) { return false; }
      if (el.localName === 'input' && el.type === 'radio' && el.name) {      // one stop for a whole group of radio buttons
        if (radios[el.name]) { return false; }
        radios[el.name] = true;
      }
      return true;
    });
  }
"""

MEASURE = r"""
(function () {
""" + HELPERS + r"""
  var doc = document.documentElement, main = document.getElementById('main'), W = window.innerWidth;
  var out = {};
  out.screen = main ? main.getAttribute('data-screen') : '';
  out.title = document.title;
  out.mainText = main ? words(main) : '';
  out.allText = words(document.body);
  out.visibility = document.visibilityState;
  out.background = getComputedStyle(document.body).backgroundColor;
  out.theme = doc.getAttribute('data-theme') || '';

  // messages the page shows when something went wrong
  out.trouble = Array.prototype.filter.call(document.querySelectorAll('.trouble, [role=alert], .cl-wait'), shown).map(words).filter(Boolean);

  // width: the page, and the first things that stick out
  out.width = {window: W, page: Math.max(doc.scrollWidth, document.body.scrollWidth)};
  out.wide = [];
  Array.prototype.forEach.call(document.querySelectorAll('body *'), function (el) {
    if (out.wide.length >= 5 || !shown(el) || el.closest('.sr, .skip')) { return; }
    var r = el.getBoundingClientRect();
    if (r.width > 0 && (r.right > W + 1 || r.left < -1)) {
      var p = el.parentElement, pr = p ? p.getBoundingClientRect() : null;
      if (!pr || !(pr.right > W + 1 || pr.left < -1) || p === document.body) {     // name the outermost thing that sticks out
        out.wide.push(where(el) + ' (' + Math.round(r.left) + ' to ' + Math.round(r.right) + ' px): ' + words(el).slice(0, 60));
      }
    }
  });

  // things to press: their height
  out.targets = [];
  Array.prototype.forEach.call(document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [tabindex="0"]'), function (el) {
    if (!shown(el) || el.closest('.sr')) { return; }
    var box = el, kind = el.localName;
    if (kind === 'input' && (el.type === 'checkbox' || el.type === 'radio')) {      // a tick box is pressed through its label
      box = el.closest('label') || (el.id && document.querySelector('label[for="' + el.id.replace(/"/g, '') + '"]')) || el;
      kind = 'tick box';
    }
    var r = box.getBoundingClientRect(), inSentence = false;
    if (kind === 'a') {
      // A link inside a sentence is as high as its line; a link that stands alone must be 44 px.
      Array.prototype.forEach.call(el.parentNode.childNodes, function (n) {
        if (n.nodeType === 3 && n.nodeValue.replace(/[\s.,;:()\u00b7\u2026]+/g, '').length >= 3) { inSentence = true; }
      });
    }
    out.targets.push({what: where(el), kind: kind, text: words(el).slice(0, 50), h: Math.round(r.height * 10) / 10, w: Math.round(r.width * 10) / 10,
      inSentence: inSentence, off: el.disabled === true});
  });

  // the keyboard: no order of its own, and how many stops
  out.tabOrder = Array.prototype.filter.call(document.querySelectorAll('[tabindex]'), function (el) { return parseInt(el.getAttribute('tabindex'), 10) > 0; }).map(where);
  out.stops = focusList().length;

  // what must never come out of the data
  out.made = [];
  var ownScripts = /^(js\/[a-z]+\.js|data\/[A-Za-z0-9_\/-]+\.js(\?t=\d+)?)$/;
  Array.prototype.forEach.call(document.querySelectorAll('*'), function (el) {
    var name = el.localName, i, a;
    if (name === 'script' && !ownScripts.test(el.getAttribute('src') || '')) { out.made.push('a script: ' + where(el)); }
    if (/^(iframe|frame|object|embed|img|picture|svg|math|video|audio|marquee|applet|portal)$/.test(name)) { out.made.push('<' + name + '>: ' + where(el)); }
    if (/^(style|link|meta|base|title)$/.test(name) && !el.closest('head')) { out.made.push('<' + name + '> outside the head: ' + where(el)); }
    for (i = 0; i < el.attributes.length; i++) {
      a = el.attributes[i];
      if (/^on/i.test(a.name)) { out.made.push('a handler (' + a.name + '): ' + where(el)); }
      if (a.name === 'style' || a.name === 'srcdoc') { out.made.push('an attribute ' + a.name + ': ' + where(el)); }
      if (/^(href|src|action|formaction|data|xlink:href|poster|ping)$/i.test(a.name) && /^\s*(javascript|vbscript|data|blob):/i.test(a.value) &&
          !(name === 'link' && el.closest('head'))) { out.made.push('a ' + a.value.slice(0, 20) + ' address: ' + where(el)); }
    }
  });
  out.made = out.made.slice(0, 8);
  out.hostile = {ran: String(window.HOSTILE_RAN === undefined ? '' : window.HOSTILE_RAN), mark: doc.getAttribute('data-hostile-ran') || '',
    elements: Array.prototype.map.call(document.querySelectorAll('[data-hostile-el]'), function (el) { return el.getAttribute('data-hostile-el') + ' ' + where(el); }).slice(0, 8)};

  // manners
  out.manners = [];
  if (document.querySelector('progress, meter, [role=progressbar]')) { out.manners.push('a progress bar'); }
  Array.prototype.forEach.call(document.querySelectorAll('a, button'), function (el) {
    if (shown(el) && /^(load|show) more\b/i.test(words(el))) { out.manners.push('"' + words(el) + '"'); }
  });

  // contrast of every piece of text with what is behind it
  function parse(c) {
    var m = /^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,\/]\s*([\d.]+%?))?\s*\)$/.exec(c);
    if (m) { return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : (/%$/.test(m[4]) ? parseFloat(m[4]) / 100 : +m[4])]; }
    m = /^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/.exec(c);
    if (m) { return [m[1] * 255, m[2] * 255, m[3] * 255, m[4] === undefined ? 1 : +m[4]]; }
    return null;
  }
  function over(top, under) { var a = top[3]; return [top[0] * a + under[0] * (1 - a), top[1] * a + under[1] * (1 - a), top[2] * a + under[2] * (1 - a), 1]; }
  function light(c) {
    var v = [c[0], c[1], c[2]].map(function (x) { x = x / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function behind(el) {
    var layers = [], e;
    for (e = el; e && e.nodeType === 1; e = e.parentElement) {
      var c = parse(getComputedStyle(e).backgroundColor);
      if (c === null) { return null; }
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) { break; } }
    }
    var base = [255, 255, 255, 1];                       // the browser's own white, if the page set nothing
    for (var i = layers.length - 1; i >= 0; i--) { base = over(layers[i], base); }
    return base;
  }
  out.contrast = []; out.contrastChecked = 0; out.contrastUnknown = 0; out.lowest = 99;
  var seenPairs = {};
  var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
  var node;
  while ((node = walker.nextNode())) {
    if (!/\S/.test(node.nodeValue)) { continue; }
    var el = node.parentElement;
    if (!el || !shown(el) || el.closest('.sr, script, noscript, [hidden]') || el.closest(':disabled, [aria-disabled=true]')) { continue; }
    var range = document.createRange();
    range.selectNodeContents(node);
    if (!range.getClientRects().length) { continue; }
    var style = getComputedStyle(el), fg = parse(style.color), bg = behind(el);
    if (!fg || !bg) { out.contrastUnknown++; continue; }
    var opacity = 1;
    for (var up = el; up && up.nodeType === 1; up = up.parentElement) { opacity *= parseFloat(getComputedStyle(up).opacity); }
    fg = over([fg[0], fg[1], fg[2], fg[3] * opacity], bg);
    var l1 = light(fg), l2 = light(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    out.contrastChecked++;
    if (ratio < out.lowest) { out.lowest = Math.round(ratio * 100) / 100; }
    if (ratio < LIMIT) {
      var pair = style.color + ' on ' + bg.slice(0, 3).map(Math.round).join(',');
      if (!seenPairs[pair] && out.contrast.length < 6) {
        seenPairs[pair] = true;
        out.contrast.push((Math.round(ratio * 100) / 100) + ' to 1: "' + node.nodeValue.trim().slice(0, 40) + '" in ' + where(el) + ' (' + pair + ')');
      }
    }
  }
  return JSON.stringify(out);
})()
""".replace('LIMIT', str(CONTRAST))

# Where the focus is now, as a number in the list of things that should take the focus.
FOCUS_NOW = r"""
(function () {
""" + HELPERS + r"""
  var list = focusList(), a = document.activeElement, at = list.indexOf(a);
  if (a && a.localName === 'input' && a.type === 'radio' && a.name && at < 0) {
    at = list.findIndex(function (el) { return el.localName === 'input' && el.type === 'radio' && el.name === a.name; });
  }
  var s = a ? getComputedStyle(a) : null;
  var ring = !!s && ((s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || (s.boxShadow && s.boxShadow !== 'none'));
  return JSON.stringify({at: at, total: list.length, tag: a ? a.localName : '', what: a && a !== document.body ? where(a) + ' "' + words(a).slice(0, 40) + '"' : '', ring: ring});
})()
"""

FOCUS_NAMES = r"""
(function () {
""" + HELPERS + r"""
  return JSON.stringify(focusList().map(function (el) { return where(el) + ' "' + words(el).slice(0, 40) + '"'; }));
})()
"""

# Asked about one element that has a click handler: can the keyboard reach it, or something inside it?
REACHABLE = r"""
function () {
""" + HELPERS + r"""
  if (this === document.body || this === document.documentElement) { return ''; }
  if (takesFocus(this) || this.localName === 'label' || this.closest('label')) { return ''; }
  if (!shown(this)) { return ''; }
  if (Array.prototype.some.call(this.querySelectorAll(FOCUS + ', label'), function (el) { return el.localName === 'label' || takesFocus(el); })) { return ''; }
  return where(this) + ' "' + words(this).slice(0, 40) + '"';
}
"""

MARKUP = r"""
(function () {
  var out = [];
  Array.prototype.forEach.call(document.querySelectorAll('[data-id="MARKUP_ID"]'), function (box) {
    var t = box.querySelector('.title, .t');
    if (!t) { return; }
    var sub = t.querySelector('sub'), sup = t.querySelector('sup'), i = t.querySelector('i, em');
    out.push({text: t.textContent, sub: sub ? sub.textContent : null, sup: sup ? sup.textContent : null, i: i ? i.textContent : null,
      subAlign: sub ? getComputedStyle(sub).verticalAlign : '', supAlign: sup ? getComputedStyle(sup).verticalAlign : '',
      iStyle: i ? getComputedStyle(i).fontStyle : '', children: t.querySelectorAll('*').length});
  });
  return JSON.stringify(out);
})()
""".replace('MARKUP_ID', hostile_data.MARKUP_ID)

VISIT = r"""
(function () {
  function words(el) { return el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : ''; }
  var cards = Array.prototype.map.call(document.querySelectorAll('section.today > article.card'), function (c) { return c.getAttribute('data-id'); });
  var seen = {};
  try { seen = (window.RD && RD.store && RD.store.seenCards && RD.store.seenCards()) || {}; } catch (e) { seen = {}; }
  return JSON.stringify({cards: cards, since: words(document.querySelector('section.today .since')), done: words(document.querySelector('section.today .done')),
    classic: words(document.querySelector('.classic h3')), first: words(document.querySelector('.firstline')), text: words(document.body),
    seen: Object.keys(seen), visibility: document.visibilityState});
})()
"""

# Words that would tell the reader how much she has not read. "You may have missed" is a heading the design asks for.
COUNT_WORDS = re.compile(r'\b\d+\s+(?:unread|missed|overdue)\b|\bunread\b|\boverdue\b|\bstreak\b|\byou(?: have|\'ve)? missed\b|\bmissed \d+'
                         r'|\b\d+\s+(?:more\s+)?(?:papers?|cards?|titles?)\s+(?:left|waiting|behind|to (?:read|go|catch up))\b|\bcatch(?:ing)? up\b', re.I)
BROKEN_WORDS = re.compile(r'\bundefined\b|\[object [A-Za-z]+\]|\bNaN\b|Invalid Date')
ERROR_WORDS = re.compile(r'could not be drawn|did not load|no such screen|could not be loaded|could not load|is damaged|is missing from', re.I)


# ---------------------------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------------------------

class Report:
    def __init__(self):
        self.lines = []
        self.failed = 0
        self.passed = 0
        self.table = {}           # (stage, screen) -> True (all good) or False

    def say(self, text=''):
        print(text)
        sys.stdout.flush()
        self.lines.append(text)

    def check(self, what, ok, detail='', cell=None):
        if ok:
            self.passed += 1
        else:
            self.failed += 1
            self.say('FAIL  %s%s' % (what, ('\n        ' + '\n        '.join(str(d) for d in detail)) if isinstance(detail, list) and detail
                                     else ('  (%s)' % detail if detail else '')))
        if cell:
            self.table[cell] = self.table.get(cell, True) and bool(ok)
        return bool(ok)


class Part(Report):
    """The report of one part of the test. The parts run side by side, each with a browser of its
    own, so a part keeps its lines to itself until all are done; main() then prints them in order."""

    def say(self, text=''):
        self.lines.append(text)


# ---------------------------------------------------------------------------------------------
# Checks that need no browser
# ---------------------------------------------------------------------------------------------

def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def luminance(colour):
    values = []
    for i in (1, 3, 5):
        x = int(colour[i:i + 2], 16) / 255.0
        values.append(x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4)
    return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def tokens_in(block):
    out = {}
    for name, value in re.findall(r'--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,8})\b', block):
        if len(value) == 4:
            value = '#' + ''.join(ch * 2 for ch in value[1:])
        out[name] = value[:7].lower()
    return out


def colour_tokens(css):
    """The colours of each look, as css/desk.css names them: {'light': {...}, 'dark': {...}, 'dark by setting': {...}}."""
    looks = {}
    first = re.search(r':root\s*\{([^}]*)\}', css)
    if first:
        looks['light'] = tokens_in(first.group(1))
    media = re.search(r'@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)\s*\{\s*:root[^{]*\{([^}]*)\}', css)
    if media:
        looks['dark'] = tokens_in(media.group(1))
    forced = re.search(r':root\[data-theme=["\']?dark["\']?\]\s*\{([^}]*)\}', css)
    if forced:
        looks['dark by setting'] = tokens_in(forced.group(1))
    return looks


def static_checks(site, report):
    report.say('== Without a browser')
    css_path = os.path.join(site, 'css', 'desk.css')
    looks = colour_tokens(read_text(css_path)) if os.path.exists(css_path) else {}
    report.check('css/desk.css names its colours for light and for dark', 'light' in looks and 'dark' in looks,
                 'found: %s' % ', '.join(sorted(looks)) or 'nothing')
    lowest = None
    for look in sorted(looks):
        colours = dict(looks.get('light', {}))
        colours.update(looks[look])
        texts = [name for name in ('ink', 'mute', 'link') if name in colours]
        grounds = [name for name in ('bg', 'btn') if name in colours]
        report.check('the %s look has ink, mute and link on bg and btn' % look, len(texts) == 3 and len(grounds) == 2, 'found: %s' % ', '.join(sorted(colours)))
        for text in texts:
            for ground in grounds:
                ratio = contrast(colours[text], colours[ground])
                lowest = ratio if lowest is None else min(lowest, ratio)
                report.check('contrast of --%s on --%s in the %s look is at least %.1f to 1' % (text, ground, look, CONTRAST), ratio >= CONTRAST,
                             '%s on %s is %.2f to 1' % (colours[text], colours[ground], ratio))
    if 'dark' in looks and 'dark by setting' in looks:
        report.check('dark is the same whether the device asks for it or the page is told to', looks['dark'] == looks['dark by setting'],
                     '%s / %s' % (looks['dark'], looks['dark by setting']))
    if lowest is not None:
        report.say('ok    the colours named in css/desk.css: lowest contrast %.2f to 1 (limit %.1f)' % (lowest, CONTRAST))

    # The page's own code must never turn text into HTML (SPEC section 0).
    banned = [(r'\.innerHTML\s*[+]?=', 'innerHTML'), (r'\.outerHTML\s*[+]?=', 'outerHTML'), (r'insertAdjacentHTML\s*\(', 'insertAdjacentHTML'),
              (r'document\.write(?:ln)?\s*\(', 'document.write'), (r'new\s+DOMParser\b', 'DOMParser'), (r'(?<![\w.])eval\s*\(', 'eval'),
              (r'new\s+Function\s*\(', 'new Function'), (r'\.setHTMLUnsafe\s*\(|\.createContextualFragment\s*\(', 'HTML from a string')]
    found = []
    js_dir = os.path.join(site, 'js')
    for name in sorted(os.listdir(js_dir)) if os.path.isdir(js_dir) else []:
        if name.endswith('.js'):
            for n, line in enumerate(read_text(os.path.join(js_dir, name)).splitlines(), 1):
                for pattern, word in banned:
                    if re.search(pattern, line):
                        found.append('js/%s line %d uses %s' % (name, n, word))
    if report.check('the page\'s code never makes HTML out of text', not found, found[:6]):
        report.say('ok    the page\'s code never makes HTML out of text (no innerHTML, document.write, DOMParser, eval)')

    index = read_text(os.path.join(site, 'index.html'))
    head = index.split('</head>')[0]
    inline = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>|<style\b|\sstyle\s*=|\son[a-z]+\s*=', index)
    report.check('index.html has no script, style or handler written into it', not inline, inline[:4])
    csp = re.search(r'<meta[^>]+Content-Security-Policy[^>]*>', head)
    before = head[:csp.start()] if csp else ''
    report.check('the security rules come first in the head, before anything that loads', bool(csp) and not re.search(r'<(script|link|style)\b', before))
    if csp:
        rules = csp.group(0)
        report.check('the security rules allow scripts from this site only', bool(re.search(r"script-src 'self'(?:;|\")", rules)) and 'unsafe-inline' not in rules and 'unsafe-eval' not in rules, rules[:200])


# ---------------------------------------------------------------------------------------------
# One screen, measured
# ---------------------------------------------------------------------------------------------

def file_address(folder, now, theme, route):
    return 'file://' + urllib.parse.quote(os.path.join(folder, 'index.html')) + '?now=' + now + '&theme=' + theme + '#' + route


def check_screen(browser, report, stage, name, route, expect_screen, folder, now, width, height, theme, out, backgrounds, hostile):
    label = '%s, %s, %d px, %s' % (stage, name, width, theme)
    cell = (stage, name)
    browser.size(width, height, theme)
    state = browser.open(file_address(folder, now, theme, route))
    try:
        m = json.loads(browser.js(MEASURE))
    except BrowserError as problem:
        report.check('%s: the page can be measured' % label, False, str(problem), cell)
        return None
    base = os.path.join(out, '%s-%s-%d-%s' % (stage, name, width, theme))
    shot = browser.screenshot(base + '.png')
    with open(base + '.html', 'w', encoding='utf-8') as handle:
        handle.write(browser.js('document.documentElement.outerHTML') or '')

    before = report.failed
    # it drew
    report.check('%s: the screen finished drawing' % label, state.startswith('ready'), 'still "%s" after 15 seconds' % state, cell)
    report.check('%s: it is the screen that was asked for' % label, m['screen'] == expect_screen, 'asked for %s, got "%s"' % (expect_screen, m['screen']), cell)
    report.check('%s: there is text on it' % label, len(m['mainText']) >= 40, 'only %d characters' % len(m['mainText']), cell)
    report.check('%s: the screenshot is not empty' % label, shot > 4000, '%d bytes' % shot, cell)
    broken = BROKEN_WORDS.search(m['allText'])
    report.check('%s: no "undefined" or "[object Object]" on the page' % label, not broken,
                 '...%s...' % m['allText'][max(0, broken.start() - 60):broken.end() + 40] if broken else '', cell)
    trouble = [t for t in m['trouble'] if ERROR_WORDS.search(t)]
    complaint = ERROR_WORDS.search(m['mainText'])
    report.check('%s: the page shows no error message' % label, not trouble and not complaint,
                 trouble[:3] or ['...%s...' % m['mainText'][max(0, complaint.start() - 80):complaint.end() + 60]] if (trouble or complaint) else '', cell)
    errors = browser.errors()
    report.check('%s: no script error' % label, not errors, errors[:4], cell)
    report.check('%s: the look is the one asked for' % label, m['background'] == backgrounds.get(theme, m['background']),
                 'the background is %s, the %s look has %s' % (m['background'], theme, backgrounds.get(theme)), cell)
    # width
    report.check('%s: nothing is wider than the window' % label, m['width']['page'] <= m['width']['window'] and not m['wide'],
                 ['the page is %d px wide in a window of %d' % (m['width']['page'], m['width']['window'])] + m['wide'], cell)
    # 44 px
    small = [t for t in m['targets'] if t['h'] < SMALLEST and not t['inSentence']]
    report.check('%s: every button, field and stand-alone link is at least %d px high' % (label, SMALLEST), not small,
                 ['%s px: %s "%s"' % (t['h'], t['what'], t['text']) for t in small[:6]] + (['and %d more' % (len(small) - 6)] if len(small) > 6 else []), cell)
    # contrast
    report.check('%s: every text has a contrast of at least %.1f to 1' % (label, CONTRAST), not m['contrast'] and not m['contrastUnknown'],
                 m['contrast'] + (['%d texts in a colour this test cannot read' % m['contrastUnknown']] if m['contrastUnknown'] else []), cell)
    # keyboard, as far as the page itself shows it
    report.check('%s: no element sets its own place in the Tab order' % label, not m['tabOrder'], m['tabOrder'][:4], cell)
    # no harm
    report.check('%s: nothing that can run or load came out of the data' % label, not m['made'], m['made'], cell)
    ran = m['hostile']['ran'] or m['hostile']['mark']
    named = ''
    if ran and hostile and ran.isdigit() and int(ran) in hostile_data.PAYLOADS:
        named = 'string %s, %s: %s' % (ran, hostile_data.PAYLOADS[int(ran)]['where'], hostile_data.PAYLOADS[int(ran)]['text'][:80])
    report.check('%s: no hostile string ran' % label, not ran, named or ran, cell)
    report.check('%s: no element was made from a hostile string' % label, not m['hostile']['elements'], m['hostile']['elements'], cell)
    # manners
    report.check('%s: no progress bar and no "load more"' % label, not m['manners'], ', '.join(m['manners']), cell)
    counted = COUNT_WORDS.search(m['allText'])
    report.check('%s: no count of unread or missed papers' % label, not counted,
                 '...%s...' % m['allText'][max(0, counted.start() - 60):counted.end() + 40] if counted else '', cell)
    m['failed'] = report.failed - before
    m['inSentenceSmall'] = len([t for t in m['targets'] if t['h'] < SMALLEST and t['inSentence']])
    return m


def tab_walk(browser, report, label, cell):
    """Presses Tab through the whole page. Every stop must be reached, in order, and show where the focus is."""
    names = json.loads(browser.js(FOCUS_NAMES))
    total = len(names)
    path, no_ring, outside = [], [], 0
    for _ in range(total + 6):
        browser.key('Tab', 'Tab', 9)
        now = json.loads(browser.js(FOCUS_NOW))
        if now['at'] < 0:
            outside += 1           # between the last stop and the first, the focus is on nothing: the walk goes round
            if outside > 3:
                break
            continue
        if now['at'] in path:
            break                  # round once: every stop that can be reached has been
        path.append(now['at'])
        if not now['ring']:
            no_ring.append(now['what'])
    reached = set(path)
    # The walk may start in the middle (a screen can put the focus in its search box), so the
    # order may wrap round once; apart from that it must be the order of the page.
    order_ok = sum(1 for a, b in zip(path, path[1:]) if b < a) <= 1
    missing = [names[i] for i in range(total) if i not in reached]
    report.check('%s: the Tab key reaches every button, link and field (%d stops)' % (label, total), total > 0 and not missing,
                 missing[:6] + (['and %d more' % (len(missing) - 6)] if len(missing) > 6 else []) if total else 'nothing on the page takes the focus', cell)
    report.check('%s: the Tab key goes through the page in its own order' % label, order_ok, '', cell)
    report.check('%s: the focus can be seen at every stop' % label, not no_ring, no_ring[:6], cell)
    return total, len(reached)


def click_handlers(browser, report, label, cell):
    """Nothing that takes clicks may be out of reach of the keyboard. Asks the browser which elements have a handler."""
    group = 'reading-desk-test'
    holder = browser.call('Runtime.evaluate', {'expression': 'Array.from(document.querySelectorAll("body *"))', 'objectGroup': group})['result']
    unreachable, asked = [], 0
    try:
        for item in browser.call('Runtime.getProperties', {'objectId': holder['objectId'], 'ownProperties': True})['result']:
            if not item.get('name', '').isdigit() or 'objectId' not in item.get('value', {}):
                continue
            asked += 1
            listeners = browser.call('DOMDebugger.getEventListeners', {'objectId': item['value']['objectId']}).get('listeners', [])
            if any(listener.get('type') in ('click', 'dblclick', 'mousedown', 'mouseup', 'pointerdown', 'pointerup', 'touchstart', 'touchend') for listener in listeners):
                answer = browser.call('Runtime.callFunctionOn', {'objectId': item['value']['objectId'], 'functionDeclaration': REACHABLE, 'returnByValue': True})
                if answer.get('result', {}).get('value'):
                    unreachable.append(answer['result']['value'])
    finally:
        browser.call('Runtime.releaseObjectGroup', {'objectGroup': group})
    report.check('%s: nothing that takes clicks is out of reach of the keyboard (%d elements asked)' % (label, asked), not unreachable, unreachable[:6], cell)


def keyboard_works(browser, report, label, cell):
    """On Today: Tab to the first card's Abstract button, open it with Enter, close it with the space bar."""
    state = lambda: browser.js('(function () { var b = document.querySelector("section.today article.card .act button[aria-expanded]"); '
                               'return b ? (document.activeElement === b ? "focus " : "") + b.getAttribute("aria-expanded") : "none"; })()')
    if state() == 'none':
        report.check('%s: a card can be opened from the keyboard' % label, False, 'there is no card with an Abstract button on Today', cell)
        return
    for _ in range(80):
        browser.key('Tab', 'Tab', 9)
        if state().startswith('focus'):
            break
    if not report.check('%s: the Tab key reaches the Abstract button of the first card' % label, state().startswith('focus'), state(), cell):
        return
    browser.key('Enter', 'Enter', 13, '\r')
    time.sleep(0.3)
    opened = state()
    browser.key(' ', 'Space', 32, ' ')
    time.sleep(0.3)
    closed = state()
    report.check('%s: Enter opens the card and the space bar closes it' % label, opened == 'focus true' and closed == 'focus false',
                 'after Enter: %s; after the space bar: %s' % (opened, closed), cell)


# ---------------------------------------------------------------------------------------------
# A stage: one data set, every screen
# ---------------------------------------------------------------------------------------------

def read_data(path):
    text = read_text(path)
    return json.loads(text[text.find('(') + 1:text.rfind(')')])


def copy_site(site, data, to):
    """The page with one data folder, in a folder of its own. Only what the page loads is copied."""
    if os.path.exists(to):
        shutil.rmtree(to)
    os.makedirs(to)
    shutil.copy(os.path.join(site, 'index.html'), to)
    for part in ('css', 'js'):
        shutil.copytree(os.path.join(site, part), os.path.join(to, part))
    if data:
        shutil.copytree(data, os.path.join(to, 'data'))
    return to


def screens_for(data_dir, hostile):
    """(name, route, the screen the page should say it is) for the eight screens, from what the data holds."""
    if hostile:
        question, guide = hostile['question'], hostile['guide']
    else:
        questions = read_data(os.path.join(data_dir, 'questions.js'))
        ids = [q['id'] for q in questions]
        question = 'Q2' if 'Q2' in ids else ids[0]
        works = read_data(os.path.join(data_dir, 'classics.js'))['works']
        with_guide = [w['pmid'] for w in works if w.get('guide')]
        guide = with_guide[0] if with_guide else works[0]['pmid']
    return [('today', 'today', 'today'), ('week', 'week', 'week'), ('classics', 'classics', 'classics'),
            ('question', 'q/' + question, 'q'), ('guide', 'guide/' + guide, 'guide'), ('kept', 'kept', 'kept'),
            ('search', 'search', 'search'), ('how', 'how', 'how')]


def run_stage(chrome, report, stage, folder, now, out, only, backgrounds, hostile=None):
    report.say('')
    report.say('== %s data: every screen, %s, light and dark, from disk' % (stage.capitalize(), ' and '.join('%d x %d' % s for s in SIZES)))
    profile = tempfile.mkdtemp(prefix='reading-desk-chrome-')
    browser = Browser(chrome, profile)
    try:
        screens = [s for s in screens_for(os.path.join(folder, 'data'), hostile) if not only or s[0] in only]
        for name, route, expect in screens:
            cell = (stage, name)
            notes = []
            for width, height in SIZES:
                for theme in THEMES:
                    m = check_screen(browser, report, stage, name, route, expect, folder, now, width, height, theme, out, backgrounds, hostile)
                    if m and (width, theme) == (SIZES[-1][0], THEMES[0]):
                        label = '%s, %s' % (stage, name)
                        stops, reached = tab_walk(browser, report, label, cell)
                        click_handlers(browser, report, label, cell)
                        notes.append('%d Tab stops' % stops)
                        if name == 'today':
                            keyboard_works(browser, report, label, cell)
                            # Keep the first two cards, so that Kept has something to show. (A press of the button, as a reader would.)
                            browser.open(file_address(folder, now, theme, route))
                            browser.js('Array.prototype.slice.call(document.querySelectorAll("section.today article.card"), 0, 2).forEach(function (c) { '
                                       'var b = c.querySelectorAll(".act button")[1]; if (b && b.getAttribute("aria-pressed") !== "true") { b.click(); } })')
                            time.sleep(0.3)
                        if hostile and name == 'today':
                            found = json.loads(browser.js(MARKUP))
                            good = [f for f in found if f['sub'] == '2A' and f['sup'] == '2' and f['i'] == 'in vivo' and f['subAlign'] == 'sub' and
                                    f['supAlign'] == 'super' and f['iStyle'] == 'italic' and 'p < 0.05' in f['text'] and f['children'] == 3]
                            report.check('%s: a title with <sub>, <sup> and <i> shows real subscript, superscript and italics, and "p < 0.05" as text' % label,
                                         bool(found) and len(good) == len(found), json.dumps(found)[:400] if found else 'the friendly paper is not on Today', cell)
                    if m:
                        notes.append('%d px %s: %d things to press%s, lowest contrast %s' % (
                            width, theme, len(m['targets']),
                            ' (%d links inside sentences are lower than %d px)' % (m['inSentenceSmall'], SMALLEST) if m['inSentenceSmall'] else '', m['lowest']))
            report.say('%s  %s, %s  (%s)' % ('ok   ' if report.table.get(cell, True) else 'FAIL ', stage, name, '; '.join(notes[-5:])))

        if hostile and not only:
            # Addresses that are attacks themselves, and a search that lists the hostile titles.
            odd = ['search/Hostile', 'search/' + urllib.parse.quote('<img src=x onerror="window.HOSTILE_RAN=9001;document.documentElement.setAttribute(\'data-hostile-ran\',\'9001\')">'),
                   'guide/' + urllib.parse.quote('<script>window.HOSTILE_RAN=9002</script>'), 'q/' + urllib.parse.quote('"><svg onload="window.HOSTILE_RAN=9003">'),
                   urllib.parse.quote('<img src=x onerror="window.HOSTILE_RAN=9004">'), 'week/' + urllib.parse.quote('2026-12-28"><script>window.HOSTILE_RAN=9005</script>') + '/focus',
                   'today/back/' + urllib.parse.quote('14<img src=x onerror="window.HOSTILE_RAN=9006">'), 'shelf/' + urllib.parse.quote('S1<svg onload="window.HOSTILE_RAN=9007">')]
            browser.size(SIZES[0][0], SIZES[0][1], 'light')
            bad = []
            for route in odd:
                browser.open(file_address(folder, now, 'light', route))
                m = json.loads(browser.js(MEASURE))
                if m['hostile']['ran'] or m['hostile']['mark'] or m['hostile']['elements'] or m['made']:
                    bad.append('#%s: %s' % (urllib.parse.unquote(route)[:60], m['hostile']['ran'] or m['hostile']['elements'] or m['made']))
                errors = [e for e in browser.errors() if 'script error' in e]
                if errors:
                    bad.append('#%s: %s' % (urllib.parse.unquote(route)[:60], errors[0]))
            report.check('hostile: an address that is an attack does nothing (%d addresses)' % len(odd), not bad, bad, ('hostile', 'search'))
            if not bad:
                report.say('ok     hostile addresses: %d tried, none ran, none made an element' % len(odd))
    finally:
        browser.close()
        shutil.rmtree(profile, ignore_errors=True)


def print_stage(chrome, report, folder, now, out):
    """Each question page must print on one sheet, front and back."""
    report.say('')
    report.say('== Printing the question pages')
    questions = [q['id'] for q in read_data(os.path.join(folder, 'data', 'questions.js'))]
    profile = tempfile.mkdtemp(prefix='reading-desk-chrome-')
    browser = Browser(chrome, profile)
    sides = {}
    try:
        browser.size(1440, 900, 'light')
        for q in questions:
            state = browser.open(file_address(folder, now, 'light', 'q/' + q))
            if state.startswith('ready'):
                sides[q] = browser.pdf_pages(os.path.join(out, 'print-%s.pdf' % q))
    except BrowserError as problem:
        report.check('the question pages can be printed', False, str(problem), ('sample', 'question'))
    finally:
        browser.close()
        shutil.rmtree(profile, ignore_errors=True)
    over = ['%s prints on %d sides' % (q, n) for q, n in sorted(sides.items()) if n > SIDES_OF_PAPER or n < 1]
    ok = report.check('every question page prints on one sheet, front and back', len(sides) == len(questions) and not over,
                      over or 'only %d of %d pages could be printed' % (len(sides), len(questions)), ('sample', 'question'))
    if ok:
        report.say('ok     %d question pages: %s' % (len(sides), ', '.join('%s %d' % (q, sides[q]) for q in questions)))


def long_day(day, today):
    """ "Friday 25 December", with the year when it is not this year: the way the page writes a day."""
    d = datetime.date.fromisoformat(day)
    text = '%s %d %s' % (d.strftime('%A'), d.day, d.strftime('%B'))
    return text if day[:4] == today[:4] else text + ' ' + day[:4]


def visits_stage(chrome, report, folder, out):
    """Four visits by one reader, on a clock that the test sets: a first day, a return after 11 days, a return
    after 4, and a visit in the fourth week after the first (a week that would bring a classic from the shelves)."""
    report.say('')
    report.say('== Four visits by one reader (the page\'s own memory, a clock that the test sets)')
    status = read_data(os.path.join(folder, 'data', 'status.js'))
    newest = status.get('newest_day') or (status.get('files', {}).get('days') or [''])[-1]
    cell = ('sample', 'today')
    if not newest:
        report.check('the data says which day is its newest', False, '', cell)
        return

    def plus(day, n):
        return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()
    first = plus(newest, -15)
    monday = plus(first, -datetime.date.fromisoformat(first).weekday())
    days = [first, plus(newest, -4), newest, max(plus(monday, 23), plus(newest, 5))]
    profile = tempfile.mkdtemp(prefix='reading-desk-chrome-')
    browser = Browser(chrome, profile)
    try:
        browser.size(390, 9000, 'light')         # a very tall window: every card is in view, so every card is seen
        seen_before, classic, last = set(), None, None
        for n, day in enumerate(days, 1):
            state = browser.open(file_address(folder, day + 'T09:00:00Z', 'light', 'today'))
            time.sleep(1.8)                       # a card counts as seen after one second in view
            v = json.loads(browser.js(VISIT))
            browser.screenshot(os.path.join(out, 'visit-%d-%s.png' % (n, day)))
            label = 'visit %d, on %s' % (n, day)
            report.check('%s: Today finished drawing' % label, state.startswith('ready') and bool(v['done']), state, cell)
            if n == 1:
                report.check('%s: a first visit is an ordinary day, at most %d cards' % (label, MOST_A_DAY), len(v['cards']) <= MOST_A_DAY and not v['since'],
                             '%d cards; %s' % (len(v['cards']), v['since']), cell)
                report.check('%s: with no record of a visit, the one line about a backup and a longer look back is shown' % label, 'Reconnect your backup' in v['first'], v['first'], cell)
            else:
                # How many cards the data holds since the last visit that she has not seen: asked of the page's own data loader.
                waiting = browser.js('RD.data.cards(%s, %s).then(function (list) { var seen = RD.store.seenCards(); '
                                     'return list.filter(function (p) { return !seen[p.id]; }).length; })' % (json.dumps(last), json.dumps(day)))
                report.check('%s: after more than three days away, at most %d cards' % (label, MOST_ON_RETURN), len(v['cards']) <= MOST_ON_RETURN,
                             '%d cards' % len(v['cards']), cell)
                report.check('%s: the list is not empty when there are cards she has not seen' % label, len(v['cards']) >= min(1, waiting or 0),
                             'the data holds %s unseen cards since %s; the page shows %d' % (waiting, last, len(v['cards'])), cell)
                again = sorted(set(v['cards']) & seen_before)
                report.check('%s: no card that was seen before comes back' % label, not again, again[:4], cell)
                if v['cards']:
                    report.check('%s: the list says how far back it goes' % label, bool(v['since']), 'no such line', cell)
                said = re.search(r'since your last visit, on ([^.]+)\.', v['since'])
                if said:
                    report.check('%s: the day it calls "your last visit" is the day of the last visit' % label, said.group(1).strip() == long_day(last, day),
                                 'the page says "%s"; the last visit was on %s' % (v['since'], long_day(last, day)), cell)
                report.check('%s: the classic that was waiting is still waiting' % label, bool(classic) and v['classic'] == classic,
                             'before: "%s"; now: "%s"' % (classic, v['classic']), cell)
            counted = COUNT_WORDS.search(v['text'])
            report.check('%s: no count of unread or missed papers' % label, not counted, '...%s...' % v['text'][max(0, counted.start() - 60):counted.end() + 40] if counted else '', cell)
            report.check('%s: the cards that were in view for a second are remembered as seen' % label, set(v['cards']) <= set(v['seen']),
                         '%d of %d cards remembered (the page was %s)' % (len(set(v['cards']) & set(v['seen'])), len(v['cards']), v['visibility']), cell)
            report.say('       %s: %d cards%s; classic: %s' % (label, len(v['cards']), ' ("%s")' % v['since'] if v['since'] else '', v['classic'][:60] or 'none'))
            seen_before |= set(v['cards'])
            classic = classic or v['classic']
            last = day
    except BrowserError as problem:
        report.check('the four visits could be made', False, str(problem), cell)
    finally:
        browser.close()
        shutil.rmtree(profile, ignore_errors=True)


# ---------------------------------------------------------------------------------------------

def rgb(colour):
    return 'rgb(%d, %d, %d)' % (int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16))


def main():
    parser = argparse.ArgumentParser(description='Open every screen of Reading Desk in a real browser and check it.')
    parser.add_argument('--site', default=SITE, help='the top folder of the site')
    parser.add_argument('--data', help='a data folder to show in place of the site\'s own data/')
    parser.add_argument('--out', help='where the screenshots and saved pages go')
    parser.add_argument('--chrome', help='the Chrome or Chromium program to use')
    parser.add_argument('--only', help='parts to test, separated by commas: the names of screens, "print", "visits"')
    args = parser.parse_args()

    site = os.path.abspath(args.site)
    data = os.path.abspath(args.data) if args.data else os.path.join(site, 'data')
    only = set(part.strip() for part in args.only.split(',') if part.strip()) if args.only else None
    if only and only - set(SCREEN_NAMES + ['print', 'visits']):
        print('There is no part called %s. The parts are: %s, print, visits.' % (', '.join(sorted(only - set(SCREEN_NAMES + ['print', 'visits']))), ', '.join(SCREEN_NAMES)))
        return 2
    report = Report()
    started = time.time()

    chrome = find_chrome(args.chrome)
    if not chrome:
        print('NOT RUN  No Chrome or Chromium was found, so the screens were not tested.')
        print('         Install one, or name it:  CHROME=/path/to/chrome python3 tests/browser/run_browser_tests.py')
        return 2
    if not os.path.exists(os.path.join(site, 'index.html')):
        print('NOT RUN  There is no index.html in %s.' % site)
        return 2
    if not os.path.exists(os.path.join(data, 'status.js')):
        print('NOT RUN  There is no data to show: %s has no status.js. Name a data folder with --data.' % data)
        return 2

    out = os.path.abspath(args.out) if args.out else tempfile.mkdtemp(prefix='reading-desk-screens-')
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix='reading-desk-pages-')
    report.say('Reading Desk, test 12: every screen in a real browser')
    report.say('site: %s' % site)
    report.say('browser: %s' % chrome)
    report.say('screenshots and saved pages: %s' % out)
    report.say('')
    try:
        static_checks(site, report)
        looks = colour_tokens(read_text(os.path.join(site, 'css', 'desk.css')))
        backgrounds = {}
        if 'bg' in looks.get('light', {}):
            backgrounds['light'] = rgb(looks['light']['bg'])
        if 'bg' in looks.get('dark', {}):
            backgrounds['dark'] = rgb(looks['dark']['bg'])

        sample = copy_site(site, data, os.path.join(work, 'sample'))
        status = read_data(os.path.join(sample, 'data', 'status.js'))
        run_time = datetime.datetime.strptime(status['run'], '%Y-%m-%dT%H:%M:%SZ')
        now = (run_time + datetime.timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ')       # "Updated 3 hours ago"
        # The four parts run side by side, each in a browser of its own: together they take
        # about as long as the slowest one.
        jobs = []
        if not only or only & set(SCREEN_NAMES):
            jobs.append(lambda part: run_stage(chrome, part, 'sample', sample, now, out, only, backgrounds))
            hostile_folder = copy_site(site, None, os.path.join(work, 'hostile'))
            hostile = hostile_data.write(os.path.join(hostile_folder, 'data'))
            jobs.append(lambda part: run_stage(chrome, part, 'hostile', hostile_folder, hostile['now'], out, only, backgrounds, hostile))
        if not only or 'print' in only:
            jobs.append(lambda part: print_stage(chrome, part, sample, now, out))
        if not only or 'visits' in only:
            jobs.append(lambda part: visits_stage(chrome, part, sample, out))
        parts = [Part() for job in jobs]
        problems = [None] * len(jobs)

        def one_part(n):
            try:
                jobs[n](parts[n])
            except (NotRun, BrowserError) as problem:
                problems[n] = problem
            except Exception as problem:            # a fault in the test itself must show, not vanish with its thread
                problems[n] = BrowserError('the test itself stopped: %s: %s' % (type(problem).__name__, problem))

        threads = [threading.Thread(target=one_part, args=(n,)) for n in range(len(jobs))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for part, problem in zip(parts, problems):
            for line in part.lines:
                report.say(line)
            report.passed += part.passed
            report.failed += part.failed
            for cell, good in part.table.items():
                report.table[cell] = report.table.get(cell, True) and good
        for problem in problems:
            if isinstance(problem, NotRun):
                print('NOT RUN  %s' % problem)
                return 2
        for problem in problems:
            if problem is not None:
                report.check('the browser kept answering', False, str(problem))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    report.say('')
    report.say('== Which screens pass')
    report.say('  %-10s %-8s %-8s' % ('screen', 'sample', 'hostile'))
    for name in SCREEN_NAMES:
        cells = []
        for stage in ('sample', 'hostile'):
            cells.append('-' if (stage, name) not in report.table else ('pass' if report.table[(stage, name)] else 'FAIL'))
        report.say('  %-10s %-8s %-8s' % (name, cells[0], cells[1]))
    report.say('')
    report.say('Not tested here: a real phone; Safari and Firefox; a screen reader; Shift+Tab; pressing every button with the')
    report.say('keyboard (the Tab key was walked through every screen, and one card was opened and closed with Enter and the')
    report.say('space bar). A link inside a sentence is as high as its line and was not held to %d px; the report says how many.' % SMALLEST)
    report.say('')
    report.say('%s  %d checks passed, %d failed, in %d seconds' % ('FAIL' if report.failed else 'PASS', report.passed, report.failed, time.time() - started))
    with open(os.path.join(out, 'results.txt'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(report.lines) + '\n')
    return 1 if report.failed else 0


if __name__ == '__main__':
    sys.exit(main())
