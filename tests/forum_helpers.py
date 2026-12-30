"""Shared helpers for the forum source tests: run a command in-process
with the network cut, and build a scratch run folder."""

import contextlib
import importlib
import io
import json
import os
import socket
import sys
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, 'scripts')
FIXTURES = os.path.join(HERE, 'fixtures', 'forum')

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

RETRIEVED = '2026-12-28T09:30:00Z'


def fixture(name):
    return os.path.join(FIXTURES, name)


def load(name):
    with open(fixture(name), encoding='utf-8') as f:
        return json.load(f)


class NoNetwork:
    """Every connection and urlopen call fails, and each URL asked for is
    recorded in ``urls``."""

    def __enter__(self):
        self.urls = []

        def refuse_url(request, *_a, **_k):
            self.urls.append(getattr(request, 'full_url', request))
            raise urllib.error.URLError(socket.gaierror(-3, 'network disabled'))

        def refuse_socket(*args, **_k):
            self.urls.append(f'socket {args[1:]}')
            raise OSError('network disabled')

        self._patches = [mock.patch('urllib.request.urlopen', refuse_url),
                         mock.patch.object(socket.socket, 'connect', refuse_socket)]
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *_exc):
        for patch in reversed(self._patches):
            patch.stop()

    def reddit_urls(self):
        return [u for u in self.urls if 'reddit.com' in u or 'redd.it' in u]


def run(script, *args):
    """(exit code, stdout, stderr) of scripts/<script>.py run in-process."""
    module = importlib.import_module(script)
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(sys, 'argv', [script + '.py', *args]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main() or 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def ingest(run_dir, *captures, archive='arctic_shift_local', retrieved=RETRIEVED,
           query='posts/ids?ids=1zz9q4k', extra=()):
    """forum_ingest on captures (fixture names or paths)."""
    args = ['--dir', run_dir, '--archive', archive, '--query', query,
            '--retrieved-at', retrieved, *extra]
    for capture in captures:
        args += ['--capture', capture if os.sep in capture else fixture(capture)]
    return run('forum_ingest', *args)


def rows(run_dir, name):
    path = os.path.join(run_dir, name)
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def read(run_dir, name):
    with open(os.path.join(run_dir, name), 'rb') as f:
        return f.read()


def tree(run_dir):
    """{relative path: bytes} of everything in a run folder."""
    found = {}
    for folder, _dirs, files in os.walk(run_dir):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), run_dir)
            found[path] = read(run_dir, path)
    return found
