#!/usr/bin/env python3
"""A stand-in for GitHub, for testing the page's private backup on one computer.

It answers the three calls the page makes (js/sync.js), the way GitHub answers them:

    GET  /repos/{owner}/{repo}                    is the repository there, and private?
    GET  /repos/{owner}/{repo}/contents/{path}    one file (base64) or a folder's list
    PUT  /repos/{owner}/{repo}/contents/{path}    write a file; needs the current "sha"

and it copies the traps that matter: a file over 1 MB comes back as a normal reply with empty
content; a write with an old "sha" answers 409; a bad key answers 401; a key that cannot see the
repository answers 404; replies may be reused for a minute unless the page asks otherwise; the
"Cache-Control" request header is not allowed across sites.

It also serves the site's own files, so that the page and the stand-in can run together:

    python3 tests/standin/github_standin.py
    ... then open the address it prints, and paste the key it prints into Kept, under Backup.

Nothing here leaves this computer: it listens on 127.0.0.1 only. Standard library only;
works with Python 3.9 and later. tests/browser/backup_test.py uses it as a module.
"""

import argparse
import base64
import hashlib
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ONE_MB = 1000000

# Keys the stand-in knows when it is run by hand. They are not real keys and open nothing.
GOOD_KEY = 'github_pat_standin_GOOD_key_for_tests_only'
EXPIRED_KEY = 'github_pat_standin_EXPIRED_key_for_tests'
READ_ONLY_KEY = 'github_pat_standin_READONLY_key_for_test'

ALLOWED_HEADERS = ('Authorization, Content-Type, If-Match, If-Modified-Since, If-None-Match, '
                   'If-Unmodified-Since, Accept-Encoding, X-GitHub-OTP, X-Requested-With, User-Agent, '
                   'X-GitHub-Api-Version')
EXPOSED_HEADERS = ('ETag, Link, Location, Retry-After, X-RateLimit-Limit, X-RateLimit-Remaining, '
                   'X-RateLimit-Used, X-RateLimit-Reset, X-GitHub-Request-Id, Deprecation, Sunset')


def blob_sha(data):
    """The name git gives a file with this content (what GitHub calls its "sha")."""
    return hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()


class World(object):
    """Everything the stand-in holds: repositories, keys, a log of calls, and the test's commands."""

    def __init__(self, repo='tester/reading-desk-notes', private=True):
        self.lock = threading.Condition()
        self.repo = repo
        self.repos = {repo: {'private': private, 'files': {}}}
        self.keys = {}            # key -> 'good' | 'expired' | 'readonly' | 'blind' (cannot see the repository)
        self.offline = False      # True: calls to GitHub get no answer at all
        self.fail_puts = []       # statuses to answer the next writes with, e.g. [409]
        self.log = []             # one dict for each call to "GitHub"
        self.asked_headers = []   # what each permission round trip ("preflight") asked to send
        self.writes = 0
        self.queues = {}          # device -> commands waiting for its page
        self.results = {}         # command id -> what the page answered
        self.next_id = 0

    # ----- for the test that drives it -----

    def add_key(self, key, state='good'):
        with self.lock:
            self.keys[key] = state

    def set_private(self, private):
        with self.lock:
            self.repos[self.repo]['private'] = bool(private)

    def files(self):
        with self.lock:
            return dict(self.repos[self.repo]['files'])

    def put_file(self, path, data):
        with self.lock:
            self.repos[self.repo]['files'][path] = data

    def calls(self, key=None, method=None):
        with self.lock:
            return [c for c in self.log
                    if (key is None or c['key'] == key) and (method is None or c['method'] == method)]

    def send(self, device, step, args=None):
        """Queue one command for a device's page; returns its id."""
        with self.lock:
            self.next_id += 1
            self.queues.setdefault(device, []).append({'id': self.next_id, 'step': step, 'args': args or {}})
            self.lock.notify_all()
            return self.next_id

    def wait_result(self, command_id, seconds):
        deadline = time.time() + seconds
        with self.lock:
            while command_id not in self.results:
                left = deadline - time.time()
                if left <= 0:
                    return None
                self.lock.wait(left)
            return self.results.pop(command_id)

    # ----- for the page being tested -----

    def next_command(self, device, seconds=20):
        deadline = time.time() + seconds
        with self.lock:
            while not self.queues.get(device):
                left = deadline - time.time()
                if left <= 0:
                    return {'step': 'none'}
                self.lock.wait(left)
            return self.queues[device].pop(0)

    def done(self, result):
        with self.lock:
            self.results[result.get('id')] = result
            self.lock.notify_all()

    # ----- "GitHub" -----

    def github(self, method, path, headers, body):
        """Answers one call. Returns (status, object to send as JSON)."""
        auth = headers.get('Authorization', '')
        key = auth.split(' ', 1)[1].strip() if ' ' in auth else ''
        entry = {'method': method, 'path': path, 'key': key, 'status': 0, 'private': None, 'at': time.time(),
                 'version_header': 'X-GitHub-Api-Version' in headers}
        with self.lock:
            self.log.append(entry)
            status, reply = self._answer(method, path, key, body, entry)
            entry['status'] = status
            return status, reply

    def _answer(self, method, path, key, body, entry):
        parts = [urllib.parse.unquote(p) for p in path.split('?')[0].strip('/').split('/')]
        if len(parts) < 3 or parts[0] != 'repos':
            return 404, {'message': 'Not Found'}
        name = parts[1] + '/' + parts[2]
        state = self.keys.get(key)
        if key and state in (None, 'expired'):
            return 401, {'message': 'Bad credentials', 'status': '401'}
        repo = self.repos.get(name)
        # A repository the key cannot see answers "Not Found", the same as one that is not there.
        if repo is None or state == 'blind' or (not key and repo['private']):
            return 404, {'message': 'Not Found', 'status': '404'}
        if len(parts) == 3:
            if method != 'GET':
                return 404, {'message': 'Not Found'}
            entry['private'] = repo['private']
            return 200, {'id': 1, 'name': parts[2], 'full_name': name, 'private': repo['private'],
                         'owner': {'login': parts[1]}, 'default_branch': 'main',
                         'permissions': {'admin': True, 'push': True, 'pull': True}}
        if parts[3] != 'contents':
            return 404, {'message': 'Not Found'}
        target = '/'.join(parts[4:])
        files = repo['files']
        if method == 'GET':
            return self._read(files, target)
        if method == 'PUT':
            if state != 'good':
                return 403, {'message': 'Resource not accessible by personal access token', 'status': '403'}
            return self._write(files, target, body)
        return 404, {'message': 'Not Found'}

    def _read(self, files, target):
        if target in files:
            data = files[target]
            reply = {'type': 'file', 'name': target.split('/')[-1], 'path': target, 'sha': blob_sha(data),
                     'size': len(data), 'encoding': 'base64', 'content': ''}
            if len(data) > ONE_MB:
                reply['encoding'] = 'none'          # the trap: a large file looks like an empty one
            else:
                packed = base64.b64encode(data).decode('ascii')
                reply['content'] = '\n'.join(packed[i:i + 60] for i in range(0, len(packed), 60)) + '\n'
            return 200, reply
        prefix = target + '/' if target else ''
        children = {}
        for path in files:
            if path.startswith(prefix):
                first = path[len(prefix):].split('/')[0]
                children.setdefault(first, []).append(path)
        if not children:
            return 404, {'message': 'This repository is empty.' if not files else 'Not Found', 'status': '404'}
        listing = []
        for first in sorted(children):
            full = prefix + first
            if full in files:
                listing.append({'type': 'file', 'name': first, 'path': full, 'sha': blob_sha(files[full]),
                                'size': len(files[full])})
            else:
                tree = hashlib.sha1(''.join(sorted(blob_sha(files[p]) for p in children[first])).encode('ascii'))
                listing.append({'type': 'dir', 'name': first, 'path': full, 'sha': tree.hexdigest(), 'size': 0})
        return 200, listing

    def _write(self, files, target, body):
        try:
            asked = json.loads(body.decode('utf-8'))
            data = base64.b64decode(asked['content'], validate=False)
            if not asked.get('message'):
                raise ValueError('no message')
        except Exception:
            return 422, {'message': 'Invalid request.', 'status': '422'}
        if self.fail_puts:
            status = self.fail_puts.pop(0)
            return status, {'message': 'The stand-in was told to answer this write with ' + str(status)}
        current = blob_sha(files[target]) if target in files else None
        given = asked.get('sha')
        if current is not None and not given:
            return 422, {'message': 'Invalid request.\n\n"sha" wasn\'t supplied.', 'status': '422'}
        if given and given != current:
            return 409, {'message': target + ' does not match ' + str(given), 'status': '409'}
        files[target] = data
        self.writes += 1
        return (200 if current else 201), {
            'content': {'type': 'file', 'name': target.split('/')[-1], 'path': target, 'sha': blob_sha(data),
                        'size': len(data)},
            'commit': {'sha': hashlib.sha1(str(self.writes).encode('ascii')).hexdigest(), 'message': asked['message']}}


# An invented status and two invented questions, so that the test page has what the real page
# gets from its data files. No real paper is named here.
STATUS_JS = ('DESK.status({"run": "2026-12-30T07:41:12Z", "ok": true, "cause": "", "checked": 0, '
             '"newest_day": "2026-12-30", "sources": {}, "bars": {}, "files": {"days": [], "months": [], "cards": []}, '
             '"notices": [], "focus_query": "", "repo": "OWNER/PUBLIC", "version": 1});\n')
QUESTIONS_JS = ('DESK.questions([{"id": "Q1", "question": "An invented first question, for the test?", "by": "AI", '
                '"written": "2026-12-30"}, {"id": "Q2", "question": "An invented second question, for the test?", '
                '"by": "AI", "written": "2026-12-30"}]);\n')

USE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Stand-in for GitHub</title></head><body>
<p>Pointing the page at the stand-in&hellip;</p>
<script>
localStorage.setItem('rd.test.api', location.origin + '/api');
localStorage.setItem('rd.repo', %s);
location.replace('/index.html#kept');
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'standin'

    def log_message(self, fmt, *args):
        if getattr(self.server, 'loud', False):
            sys.stderr.write('%s %s\n' % (self.server.role, fmt % args))

    def _send(self, status, body, content_type, extra=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _json(self, status, obj, extra=None):
        self._send(status, json.dumps(obj).encode('utf-8'), 'application/json; charset=utf-8', extra)

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(length) if length else b''

    # ----- "GitHub" -----

    def _github(self, path):
        world = self.server.world
        body = self._body()
        if world.offline:
            # No answer at all: to the page this is a dead connection.
            self.close_connection = True
            try:
                self.connection.shutdown(2)
            except OSError:
                pass
            return
        cors = {'Access-Control-Allow-Origin': '*', 'Access-Control-Expose-Headers': EXPOSED_HEADERS}
        if self.command == 'OPTIONS':
            # The browser asks first which headers the page may send. GitHub's list has no
            # Cache-Control in it, so a page that sets that header gets no answer it can use.
            with world.lock:
                world.asked_headers.append(self.headers.get('Access-Control-Request-Headers', '').lower())
            cors.update({'Access-Control-Allow-Methods': 'GET, POST, PATCH, PUT, DELETE',
                         'Access-Control-Allow-Headers': ALLOWED_HEADERS, 'Access-Control-Max-Age': '86400'})
            self._send(204, b'', 'text/plain', cors)
            return
        status, reply = world.github(self.command, path, self.headers, body)
        cors['X-RateLimit-Remaining'] = '4999'
        if self.command == 'GET':
            cors['Cache-Control'] = 'private, max-age=60, s-maxage=60'     # as GitHub does: a careless page reads stale files
        self._json(status, reply, cors)

    # ----- the test's commands, and the site's files -----

    def _control(self, path, query):
        world = self.server.world
        if path == '/control/next':
            self._json(200, world.next_command(query.get('device', [''])[0]), {'Cache-Control': 'no-store'})
        elif path == '/control/done' and self.command == 'POST':
            try:
                world.done(json.loads(self._body().decode('utf-8')))
                self._json(200, {'ok': True})
            except ValueError:
                self._json(400, {'ok': False})
        elif path == '/control/use':
            page = USE_PAGE % json.dumps(world.repo)
            self._send(200, page.encode('utf-8'), 'text/html; charset=utf-8', {'Cache-Control': 'no-store'})
        elif path == '/control/state':
            files = world.files()
            self._json(200, {'repository': world.repo, 'private': world.repos[world.repo]['private'],
                             'files': dict((p, len(files[p])) for p in sorted(files)),
                             'calls': len(world.log), 'writes': world.writes}, {'Cache-Control': 'no-store'})
        else:
            self._json(404, {'message': 'no such command'})

    def _file(self, path):
        root = os.path.realpath(self.server.site)
        if path == '/':
            path = '/index.html'
        full = os.path.realpath(os.path.join(root, urllib.parse.unquote(path).lstrip('/')))
        if full != root and not full.startswith(root + os.sep):
            self._send(404, b'not found', 'text/plain')
            return
        if not os.path.isfile(full):
            # the test page stands two folders down, so its data files are asked for there
            if path.endswith('/data/status.js'):
                public = self.server.world.repo[:-len('-notes')] if self.server.world.repo.endswith('-notes') else ''
                text = STATUS_JS.replace('OWNER/PUBLIC', public)
                self._send(200, text.encode('utf-8'), 'text/javascript; charset=utf-8', {'Cache-Control': 'no-store'})
            elif path.endswith('/data/questions.js'):
                self._send(200, QUESTIONS_JS.encode('utf-8'), 'text/javascript; charset=utf-8', {'Cache-Control': 'no-store'})
            else:
                self._send(404, b'not found', 'text/plain')
            return
        kind = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        if full.endswith('.js'):
            kind = 'text/javascript'
        if kind.startswith('text/') or kind == 'application/json':
            kind += '; charset=utf-8'
        with open(full, 'rb') as handle:
            self._send(200, handle.read(), kind, {'Cache-Control': 'no-store'})

    def _route(self):
        parsed = urllib.parse.urlsplit(self.path)
        if self.server.role == 'api':
            self._github(parsed.path)
        elif parsed.path.startswith('/api/'):
            self._github(parsed.path[4:])
        elif parsed.path.startswith('/control/'):
            self._control(parsed.path, urllib.parse.parse_qs(parsed.query))
        elif self.command in ('GET', 'HEAD'):
            self._file(parsed.path)
        else:
            self._send(405, b'not allowed', 'text/plain')

    do_GET = do_HEAD = do_PUT = do_POST = do_OPTIONS = _route


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        # A browser that closes while a request is open is not an error worth printing.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        ThreadingHTTPServer.handle_error(self, request, client_address)


def start(site, world=None, port=0, api_port=0, loud=False):
    """Starts two listeners on 127.0.0.1: one serves the site (and "GitHub" under /api/, and the
    test's commands), the other is "GitHub" alone, on another port, so that the page reaches it
    across sites as it reaches the real one. Returns (world, site address, api address, stop)."""
    world = world or World()
    servers = []
    for role, number in (('site', port), ('api', api_port)):
        server = Server(('127.0.0.1', number), Handler)
        server.role, server.world, server.site, server.loud = role, world, site, loud
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1})
        thread.daemon = True
        thread.start()
        servers.append(server)

    def stop():
        for server in servers:
            server.shutdown()
            server.server_close()

    return (world, 'http://127.0.0.1:%d' % servers[0].server_address[1],
            'http://127.0.0.1:%d' % servers[1].server_address[1], stop)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description='A stand-in for GitHub, for trying the private backup on this computer.')
    parser.add_argument('--site', default=os.path.join(here, '..', '..'), help='the folder of the site (default: this repository)')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--repo', default='tester/reading-desk-notes', help='the name of the pretend private repository')
    parser.add_argument('--public', action='store_true', help='make the pretend repository public, to see the page refuse it')
    parser.add_argument('--loud', action='store_true', help='print every request')
    args = parser.parse_args()
    world = World(args.repo, private=not args.public)
    world.add_key(GOOD_KEY)
    world.add_key(EXPIRED_KEY, 'expired')
    world.add_key(READ_ONLY_KEY, 'readonly')
    world, site, api, stop = start(args.site, world, args.port, 0, args.loud)
    print('The stand-in for GitHub is running. Nothing leaves this computer.')
    print('  Open:            ' + site + '/control/use      (the page, with its backup pointed here)')
    print('  A key that works:        ' + GOOD_KEY)
    print('  A key that has expired:  ' + EXPIRED_KEY)
    print('  A key that cannot write: ' + READ_ONLY_KEY)
    print('  What it holds:   ' + site + '/control/state')
    print('Stop it with Ctrl-C.')
    sys.stdout.flush()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        stop()
        print('Stopped.')


if __name__ == '__main__':
    main()
