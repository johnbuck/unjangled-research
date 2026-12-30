"""The archive rules apply to Reddit addresses and nothing else, and no script
ends up on Reddit by following a link or a redirect."""

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from forum_helpers import rows, run

import forum_sources

NEWS = 'https://news.ycombinator.com/item?id=424242'
QUOTE = 'the pinned build kept every service running through the upgrade'
PAGE = f'<html><body><p>We found that {QUOTE}.</p></body></html>'


class Page:
    status = 200

    def __init__(self, body):
        self.body = body.encode('utf-8')

    def read(self, *_a):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class Run(unittest.TestCase):
    def setUp(self):
        self.run_dir = tempfile.mkdtemp(prefix='reddit_only_')
        self.addCleanup(shutil.rmtree, self.run_dir, ignore_errors=True)

    def register(self, url, **fields):
        data = {'raw_url': url, 'title': 'Pinned builds', 'year': '2025', **fields}
        code, out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                             '--json', json.dumps(data))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def quote(self, source_id):
        with open(os.path.join(self.run_dir, 'evidence.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'evidence_id': source_id, 'source_id': source_id,
                                'quote': QUOTE, 'evidence_type': 'direct_quote'}) + '\n')

    def command(self, *args):
        with mock.patch('time.sleep', lambda s: None):
            code, out, err = run(*args)
        return code, out + err

    def quotes_gate(self):
        return self.command('verify_citations_v2', '--dir', self.run_dir)


class AForumRowOffReddit(Run):
    """A forum row for another site is an ordinary web page."""

    def setUp(self):
        super().setUp()
        self.answer = self.register(NEWS, source_type='forum', authors=['pinner'])
        self.sid = self.answer['source_id']
        self.quote(self.sid)

    def test_it_is_fetched_and_checked(self):
        asked = []

        def serve(request, *_a, **_k):
            asked.append(request.full_url)
            return Page(PAGE)

        with mock.patch('urllib.request.urlopen', serve):
            code, out = self.quotes_gate()
        self.assertEqual((code, asked), (0, [NEWS]), out)
        self.assertIn('quote verified', out)

    def test_it_is_written_scored_and_traced_as_a_web_page(self):
        code, out = self.command('citation_manager', 'export-bibliography', '--dir',
                                 self.run_dir, '--style', 'markdown')
        self.assertIn(f'[1] pinner (2025). "Pinned builds". {NEWS}', out.splitlines())
        code, out = self.command('source_evaluator', '--dir', self.run_dir)
        score, = json.loads(out)['sources']
        self.assertNotIn('corroboration', score['factors'])
        code, out = self.command('trace_citation', '--dir', self.run_dir, '--citation', '1')
        self.assertEqual(code, 0, out)
        for word in ('forum:', 'leads:', 'provenance:'):
            self.assertNotIn(word, out)
        code, out = self.command('lead_store', 'add', '--dir', self.run_dir, '--json', json.dumps(
            {'source_id': self.sid, 'point': 'p', 'outcome': 'none_found'}))
        self.assertEqual(code, 1, out)
        self.assertEqual(rows(self.run_dir, 'leads.jsonl'), [])

    def test_it_gets_the_web_warning_for_no_authors(self):
        answer = self.register('https://lobste.rs/s/abc', source_type='forum')
        self.assertIn('warning', answer)


class RedditAddresses(unittest.TestCase):
    def test_every_reddit_host(self):
        for url in ('https://v.redd.it/abc', 'https://i.redd.it/a.png',
                    'https://preview.redd.it/a.png?x=1', 'https://redd.it/1zz9q4k',
                    'https://old.reddit.com/r/x/'):
            self.assertTrue(forum_sources.is_reddit_url(url), url)
        for url in ('https://notredd.it/a', 'https://redd.it.example.com/a',
                    'https://notreddit.com/'):
            self.assertFalse(forum_sources.is_reddit_url(url), url)


class Redirects(BaseHTTPRequestHandler):
    ROUTES = {'/thread': 'https://www.reddit.com/r/selfhosted/comments/1zz9q4k/x/',
              '/video': 'https://v.redd.it/abc', '/moved': '/page'}

    def answer(self):
        target = self.ROUTES.get(self.path)
        if target:
            self.send_response(302)
            self.send_header('Location', target)
        else:
            self.send_response(200 if self.path == '/page' else 404)
        body = PAGE.encode() if self.path == '/page' else b''
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command == 'GET':
            self.wfile.write(body)

    do_GET = do_HEAD = answer

    def log_message(self, *_a):
        pass


class ARedirectToReddit(Run):
    """A real redirect from a server on this machine. Any https request is
    recorded and refused, so nothing can leave the machine."""

    def setUp(self):
        super().setUp()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Redirects)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_address[1]}'
        self.left = []

        def https_open(_handler, request):
            self.left.append(request.full_url)
            raise urllib.error.URLError('no network in tests')

        for patch in (mock.patch.object(urllib.request.HTTPSHandler, 'https_open', https_open),
                      mock.patch.dict(os.environ, {'no_proxy': '*', 'NO_PROXY': '*'}),
                      mock.patch.object(urllib.request, '_opener', None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_quote_gate_records_it_as_not_checked(self):
        for path in ('/thread', '/video'):
            self.quote(self.register(self.base + path)['source_id'])
        code, out = self.quotes_gate()
        self.assertEqual(code, 2, out)          # recorded, not failed
        self.assertEqual(out.count('redirects to Reddit, which is never requested'), 2, out)
        self.assertEqual(self.left, [])

    def test_other_redirects_are_still_followed(self):
        self.quote(self.register(self.base + '/moved')['source_id'])
        code, out = self.quotes_gate()
        self.assertEqual(code, 0, out)
        self.assertIn('quote verified', out)

    def reachability(self, *urls, extra=()):
        report = os.path.join(self.run_dir, 'report.md')
        entries = [f'[{n}] Org (2024). "Title {n}". {url}' for n, url in enumerate(urls, 1)]
        with open(report, 'w', encoding='utf-8') as f:
            f.write('# T\n\n## Body\n\nText.\n\n## Sources\n\n' + '\n'.join(entries) + '\n')
        return self.command('verify_citations', '--report', report, *extra)

    def test_the_reachability_gate_never_fails_on_it(self):
        for extra in ((), ('--strict',)):
            code, out = self.reachability(self.base + '/thread', extra=extra)
            self.assertEqual(code, 0, out)
            self.assertIn('Not checked: 1/1', out)
            self.assertIn('redirects to Reddit', out)
        self.assertEqual(self.left, [])

    def test_it_does_not_drag_the_verified_share_down(self):
        code, out = self.reachability(self.base + '/thread', self.base + '/gone')
        self.assertEqual(code, 0, out)


if __name__ == '__main__':
    unittest.main()
