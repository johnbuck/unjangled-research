#!/usr/bin/env python3
"""Offline tests for verify_citations_v2.py (E1-R5, F8; epic 2, E2-R1/E2-R5).

No network: urllib.request.urlopen is replaced with canned responses.
Run directories live in temp dirs; nothing writes inside the repo.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.request

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'verify_citations_v2.py')
FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'verify_citations_v2', 'example_page.html')

URL = 'https://example.com/results'
BOGUS_URL = 'https://example.com/bogus'
WALL_URL = 'https://example.com/wall'

HEX_ID_RE = re.compile(r'[0-9a-f]{16}')

with open(FIXTURE, encoding='utf-8') as _f:
    PAGE_HTML = _f.read()

GENUINE_QUOTE = 'Revenue & profit rose sharply in Q4, beating every forecast on Wall Street.'
CURLY_QUOTE = 'The board called the result "unprecedented" in its statement to investors.'
FABRICATED_QUOTE = 'This sentence appears nowhere in the fetched page at all.'


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeUlopen:
    """url -> (status, body); status >= 400 raises HTTPError."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=30):
        url = req.full_url
        self.calls.append(url)
        status, body = self.routes.get(url, (404, ''))
        if status >= 400:
            raise urllib.error.HTTPError(url, status, 'canned error', None, None)
        return FakeResponse(body.encode('utf-8'), status)


class RaisingUlopen:
    """Every call (or a per-URL exception map) raises the given error."""

    def __init__(self, exc, routes: dict | None = None):
        self.exc = exc
        self.routes = routes or {}
        self.calls = []

    def __call__(self, req, timeout=30):
        url = req.full_url
        self.calls.append(url)
        raise self.routes.get(url, self.exc)


def write_jsonl(path: str, rows: list):
    with open(path, 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')


def quote_row(eid: str, quote: str, source_id: str = 'src_ex_001', **extra) -> dict:
    row = {
        'evidence_id': eid,
        'source_id': source_id,
        'quote': quote,
        'evidence_type': 'direct_quote',
    }
    row.update(extra)
    return row


def source_row(source_id: str = 'src_ex_001', url: str = URL) -> dict:
    return {'source_id': source_id, 'title': 'Example Results', 'raw_url': url}


class MainHarness(unittest.TestCase):
    """Runs verify_citations_v2.main() in-process against a mocked urlopen."""

    def run_main(self, routes: dict, tmpdir: str, extra_args: list | None = None,
                 fake=None) -> tuple[int, dict]:
        """Return (exit_code, parsed_json_or_stdout)."""
        fake = fake if fake is not None else FakeUlopen(routes)
        out, err = io.StringIO(), io.StringIO()
        if extra_args is None:
            extra_args = ['--json']
        argv = ['verify_citations_v2', '--dir', tmpdir, *extra_args]
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', fake), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    sys.modules['verify_citations_v2'].main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        stdout = out.getvalue()
        if stdout.strip().startswith('{'):
            return code, json.loads(stdout)
        return code, {'stdout': stdout, 'stderr': err.getvalue(), 'fake': fake}

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        import verify_citations_v2
        sys.modules.setdefault('verify_citations_v2', verify_citations_v2)

    def make_run(self, sources: list, evidence: list, display: dict | None = None) -> str:
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        write_jsonl(os.path.join(tmpdir, 'sources.jsonl'), sources)
        write_jsonl(os.path.join(tmpdir, 'evidence.jsonl'), evidence)
        if display is not None:
            with open(os.path.join(tmpdir, 'display_numbers.json'), 'w') as f:
                json.dump(display, f)
        return tmpdir


class TestPageTextMatching(MainHarness):
    """Quotes match on page text, not raw HTML."""

    def test_genuine_quote_with_entities_and_tags_matches(self):
        d = self.make_run([source_row()], [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        self.assertEqual(rep['fidelity_misses'], 0)
        self.assertEqual(rep['detail'][0]['status'], 'verified')

    def test_curly_quotes_normalise(self):
        d = self.make_run([source_row()], [quote_row('ev_q_001', CURLY_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        self.assertEqual(rep['detail'][0]['status'], 'verified')

    def test_fabricated_quote_is_miss_and_exits_1(self):
        d = self.make_run([source_row()], [quote_row('ev_bad_001', FABRICATED_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 1)
        self.assertEqual(rep['fidelity_misses'], 1)
        self.assertEqual(rep['miss_ids'], ['ev_bad_001'])
        self.assertEqual(rep['detail'][0]['status'], 'MISS')


class TestReachableStatus(MainHarness):
    """Any 2xx counts as reachable; 4xx is unreachable."""

    def test_203_is_reachable(self):
        d = self.make_run([source_row()], [quote_row('ev_203_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (203, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        self.assertEqual(rep['unreachable'], 0)
        self.assertEqual(rep['reachable'], 1)
        self.assertEqual(rep['detail'][0]['status'], 'verified')

    def test_all_unreachable_exits_2(self):
        d = self.make_run([source_row()], [quote_row('ev_x_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (403, '')}, d)
        self.assertEqual(code, 2)
        self.assertEqual(rep['unreachable'], 1)
        self.assertEqual(rep['fidelity_misses'], 0)
        self.assertIn('unreachable', rep['detail'][0]['status'])


class TestZeroSources(MainHarness):
    """An empty sources.jsonl means nothing was checked: exit 1."""

    def test_empty_sources_exits_1(self):
        d = self.make_run([], [quote_row('ev_lonely', GENUINE_QUOTE)])
        code, rep = self.run_main({}, d)
        self.assertEqual(code, 1)
        self.assertEqual(rep['sources_checked'], 0)
        self.assertEqual(rep['fidelity_misses'], 0)


class TestSkippedShortQuotes(MainHarness):
    """Short quotes are reported, not silently dropped."""

    def test_short_quote_counted_in_output(self):
        rows = [quote_row('ev_short_01', 'Too short.'), quote_row('ev_ok_002', GENUINE_QUOTE)]
        d = self.make_run([source_row()], rows)
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        self.assertEqual(rep['skipped_short_quotes'], 1)
        statuses = {r['evidence_id']: r['status'] for r in rep['detail']}
        self.assertIn('skipped (short quote', statuses['ev_short_01'])
        self.assertEqual(statuses['ev_ok_002'], 'verified')

    def test_text_output_reports_skip_count(self):
        rows = [quote_row('ev_short_02', 'Tiny.'), quote_row('ev_ok_003', GENUINE_QUOTE)]
        d = self.make_run([source_row()], rows)
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        self.assertIn('1 skipped', rep['stdout'])


class TestSupersedesFilterRemoved(MainHarness):
    """No writer for `supersedes` exists, so every evidence row is checked."""

    def test_superseded_row_is_still_checked(self):
        rows = [
            quote_row('ev_new_001', GENUINE_QUOTE, supersedes='ev_old_001'),
            quote_row('ev_old_001', CURLY_QUOTE),
        ]
        d = self.make_run([source_row()], rows)
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        statuses = {r['evidence_id']: r['status'] for r in rep['detail']}
        self.assertEqual(statuses['ev_new_001'], 'verified')
        self.assertEqual(statuses['ev_old_001'], 'verified')
        self.assertEqual(len(rep['detail']), 2)


class TestNoFalseMatches(MainHarness):
    """Normalisation must not let a quote match text a reader never sees,
    or match part of a word; it must not lose visible text either."""

    PAGE = (
        '<html><head>'
        '<style>p::after { content: "A stylesheet string posing as a quote"; }</style>'
        '<script>var s = "A sentence that lives only in the page JavaScript";</script>'
        '</head><body>'
        '<!-- A comment line the reader never sees on the page -->'
        '<p>Nonprofit income rose sharply in the fourth quarter.</p>'
        '<p>If a &lt; b and c &gt; d then the ordering holds for every input.</p>'
        '<p><span class="dropcap">T</span>he committee met <a href="/x" title="a > b">on Friday</a> to vote.</p>'
        '<p>First paragraph ends here.</p><p>Second paragraph starts here.</p>'
        '</body></html>'
    )

    def check(self, quote: str) -> str:
        d = self.make_run([source_row()], [quote_row('ev_t_001', quote)])
        _, rep = self.run_main({URL: (200, self.PAGE)}, d)
        return rep['detail'][0]['status']

    def test_script_text_does_not_match(self):
        self.assertEqual(self.check('A sentence that lives only in the page JavaScript'), 'MISS')

    def test_style_text_does_not_match(self):
        self.assertEqual(self.check('A stylesheet string posing as a quote'), 'MISS')

    def test_comment_text_does_not_match(self):
        self.assertEqual(self.check('A comment line the reader never sees'), 'MISS')

    def test_partial_word_does_not_match(self):
        self.assertEqual(self.check('profit income rose sharply in the fourth quarter.'), 'MISS')
        self.assertEqual(self.check('Nonprofit income rose sharply in the fourth'), 'verified')

    def test_encoded_angle_brackets_stay_text(self):
        self.assertEqual(self.check('If a < b and c > d then the ordering holds'), 'verified')

    def test_inline_tag_inside_word_does_not_split_it(self):
        self.assertEqual(self.check('The committee met on Friday to vote.'), 'verified')

    def test_block_tags_do_not_join_words(self):
        self.assertEqual(self.check('ends here. Second paragraph starts'), 'verified')
        self.assertEqual(self.check('ends here.Second paragraph starts'), 'MISS')


class TestCitedOnlyChecking(MainHarness):
    """E2-R5: only the sources in display_numbers.json are fetched; an
    uncited registered source is not checked and cannot fail the run."""

    def test_uncited_bad_quote_not_fetched_and_exits_0(self):
        # the run's only bad quote belongs to the uncited source: exit 0
        # (feefd28 fetched it and exited 1)
        cited = source_row('a1b2c3d4e5f60718', URL)
        uncited = source_row('ffff90abcdef01234', BOGUS_URL)
        evidence = [quote_row('ev_ok_001', GENUINE_QUOTE, 'a1b2c3d4e5f60718'),
                    quote_row('ev_bad_001', FABRICATED_QUOTE, 'ffff90abcdef01234')]
        d = self.make_run([cited, uncited], evidence,
                          display={'a1b2c3d4e5f60718': 1})
        fake = FakeUlopen({URL: (200, PAGE_HTML), BOGUS_URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d, fake=fake)
        self.assertEqual(code, 0)
        self.assertNotIn(BOGUS_URL, fake.calls)
        self.assertEqual(rep['uncited'], 1)
        statuses = {r['source_id']: r['status'] for r in rep['detail']}
        self.assertEqual(statuses['ffff90abcdef01234'], 'uncited (not checked)')
        self.assertEqual(rep['fidelity_misses'], 0)

    def test_uncited_counted_in_text_output(self):
        cited = source_row('a1b2c3d4e5f60718', URL)
        uncited = source_row('ffff90abcdef01234', BOGUS_URL)
        d = self.make_run([cited, uncited],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, 'a1b2c3d4e5f60718')],
                          display={'a1b2c3d4e5f60718': 1})
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        self.assertIn('1 uncited (not checked)', rep['stdout'])
        self.assertIn('uncited — not checked', rep['stdout'])

    def test_no_cited_sources_at_all_exits_0_without_fetching(self):
        # map present but cites nothing registered: nothing fetched, all
        # counted uncited, exit 0 (nothing was wrong)
        d = self.make_run(
            [source_row('a1b2c3d4e5f60718', URL),
             source_row('ffff90abcdef01234', BOGUS_URL)],
            [quote_row('ev_bad_001', FABRICATED_QUOTE, 'a1b2c3d4e5f60718')],
            display={})
        fake = FakeUlopen({URL: (200, PAGE_HTML), BOGUS_URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d, fake=fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(rep['uncited'], 2)
        self.assertEqual(rep['sources_checked'], 0)


class TestMissLines(MainHarness):
    """Each miss is named on its own line: source and reason, no hex ids."""

    def test_quote_miss_error_line_names_source_and_quote(self):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, URL)],
                          [quote_row('ev_bad_001', FABRICATED_QUOTE, sid)],
                          display={sid: 2})
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 1)
        error_lines = [l for l in rep['stdout'].splitlines()
                       if l.startswith('ERROR:')]
        self.assertEqual(len(error_lines), 1)
        line = error_lines[0]
        self.assertIn('[2]', line)
        self.assertIn('Example Results', line)
        self.assertIn(URL, line)
        self.assertIn(FABRICATED_QUOTE[:80], line)
        self.assertIn('correct or remove this quote', line)

    def test_plain_text_carries_no_hex_ids(self):
        sid = 'a1b2c3d4e5f60718'
        other = 'ffff90abcdef01234'
        d = self.make_run(
            [source_row(sid, URL), source_row(other, WALL_URL)],
            [quote_row('ev_bad_001', FABRICATED_QUOTE, sid),
             quote_row('ev_ok_001', GENUINE_QUOTE, other)],
            display={sid: 1, other: 2})
        code, rep = self.run_main({URL: (200, PAGE_HTML), WALL_URL: (403, '')},
                                  d, extra_args=[])
        self.assertEqual(code, 1)
        self.assertIsNone(HEX_ID_RE.search(rep['stdout']),
                          rep['stdout'])

    def test_unreachable_source_gets_its_own_note_line(self):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, WALL_URL)],
                          [quote_row('ev_x_001', GENUINE_QUOTE, sid)],
                          display={sid: 3})
        code, rep = self.run_main({WALL_URL: (403, '')}, d, extra_args=[])
        self.assertEqual(code, 2)
        note_lines = [l for l in rep['stdout'].splitlines()
                      if 'unreachable' in l and l.startswith('NOTE:')]
        self.assertEqual(len(note_lines), 1)
        self.assertIn('[3]', note_lines[0])
        self.assertIn('Example Results', note_lines[0])
        self.assertIn(WALL_URL, note_lines[0])
        self.assertIn('HTTP 403', note_lines[0])


class TestMissingMapFallback(MainHarness):
    """Without display_numbers.json every registered source is checked
    (today's behaviour) and a NOTE names the map-writing command."""

    def test_checks_every_source_and_prints_the_note(self):
        # the fabricated quote's source would be uncited under a map;
        # without the map it is checked and fails
        d = self.make_run([source_row(url=URL)],
                          [quote_row('ev_bad_001', FABRICATED_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 1)
        note_lines = [l for l in rep['stdout'].splitlines()
                      if l.startswith('NOTE:') and 'display_numbers.json' in l]
        self.assertEqual(len(note_lines), 1)
        self.assertIn('renumber-report', note_lines[0])

    def test_clean_run_still_exits_0_with_the_note(self):
        d = self.make_run([source_row(url=URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        self.assertIn('renumber-report', rep['stdout'])

    def test_json_mode_keeps_stdout_pure(self):
        d = self.make_run([source_row(url=URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)  # --json
        self.assertEqual(code, 0)
        self.assertNotIn('cited_only', rep)
        self.assertNotIn('uncited', rep)


class TestMapCitesUnregistered(MainHarness):
    """A display number whose source is not registered is a defect the
    network cannot explain: exit 1 even under no network."""

    def test_missing_cited_id_exits_1_with_error_line(self):
        d = self.make_run([source_row('a1b2c3d4e5f60718', URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, 'a1b2c3d4e5f60718')],
                          display={'a1b2c3d4e5f60718': 1, 'deadbeefdeadbeef': 7})
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 1)
        error_lines = [l for l in rep['stdout'].splitlines()
                       if l.startswith('ERROR:') and '[7]' in l]
        self.assertEqual(len(error_lines), 1)
        self.assertIn('not registered', error_lines[0])

    def test_missing_cited_id_blocks_exit_4_under_no_network(self):
        import socket
        d = self.make_run([source_row('a1b2c3d4e5f60718', URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, 'a1b2c3d4e5f60718')],
                          display={'a1b2c3d4e5f60718': 1, 'deadbeefdeadbeef': 7})
        code, rep = self.run_main({}, d, extra_args=[], fake=RaisingUlopen(
            urllib.error.URLError(socket.gaierror(-2, 'Name or service not known'))))
        self.assertEqual(code, 1)
        self.assertNotIn('no network: citations could not be checked', rep['stdout'])


class TestUnreadableMap(MainHarness):
    """A display_numbers.json that is not a JSON object (corrupt, or the
    wrong shape) is one ERROR line and exit 1 before any fetch: no
    traceback, no silent fallback, and not hidden by no network."""

    def _run_with_map_text(self, text: str, fake=None):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, sid)])
        with open(os.path.join(d, 'display_numbers.json'), 'w') as f:
            f.write(text)
        fake = fake if fake is not None else FakeUlopen({URL: (200, PAGE_HTML)})
        return self.run_main({}, d, extra_args=[], fake=fake)

    def test_corrupt_map_is_one_error_line_and_exit_1(self):
        code, rep = self._run_with_map_text('{not json')
        self.assertEqual(code, 1)
        out = rep['stdout'] + rep['stderr']
        self.assertNotIn('Traceback', out)
        errors = [l for l in rep['stdout'].splitlines() if l.startswith('ERROR:')]
        self.assertEqual(len(errors), 1)
        self.assertIn('display_numbers.json', errors[0])
        self.assertEqual(rep['fake'].calls, [])

    def test_wrong_shape_map_is_rejected(self):
        code, rep = self._run_with_map_text('["a1b2c3d4e5f60718"]')
        self.assertEqual(code, 1)
        self.assertIn('not a readable display-number map', rep['stdout'])

    def test_corrupt_map_keeps_exit_1_under_no_network(self):
        import socket
        code, rep = self._run_with_map_text('{not json', fake=RaisingUlopen(
            urllib.error.URLError(socket.gaierror(-2, 'Name or service not known'))))
        self.assertEqual(code, 1)
        self.assertNotIn('no network: citations could not be checked', rep['stdout'])


class TestTimeoutIsNotNoNetwork(MainHarness):
    """A timeout is a slow network, not a missing one: exit 2, no NOTE."""

    def test_all_timeouts_exit_2_without_the_no_network_note(self):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, URL)],
                          [quote_row('ev_x_001', GENUINE_QUOTE, sid)],
                          display={sid: 1})
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(TimeoutError(60, 'timed out')))
        self.assertEqual(code, 2)
        self.assertNotIn('no network: citations could not be checked', rep['stdout'])


class TestHelpListsExitCodes(unittest.TestCase):
    """E2-R10: the script's --help lists its exit codes."""

    def test_help_documents_0_1_2_and_4(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        for code_line in ('0', '1', '2', '4'):
            self.assertIn(code_line, result.stdout)
        self.assertIn('no network', result.stdout)


class TestProgramName(unittest.TestCase):
    """--help must show the real program name."""

    def test_usage_shows_verify_citations_v2(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('usage: verify_citations_v2', result.stdout)
        self.assertNotIn('usage: verify_citations ', result.stdout)




class TestMissingStores(unittest.TestCase):
    """OB 2.13 sweep: a run dir without sources.jsonl (or evidence.jsonl)
    is one ERROR line and exit 1, not a FileNotFoundError traceback
    (both tracebacked on d43f4c8); an empty sources.jsonl keeps epic 1's
    rule verbatim."""

    def _run_cli(self, tmpdir):
        return subprocess.run(
            [sys.executable, os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..',
                'scripts', 'verify_citations_v2.py'),
             '--dir', tmpdir],
            capture_output=True, text=True, timeout=120,
        )

    def test_no_sources_file_is_one_error_line(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        # text mode: NOTE/ERROR lines print on stdout (emit_note)
        self.assertEqual(r.stderr, '')
        self.assertNotIn('Traceback', r.stdout + r.stderr)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertIn('sources.jsonl is missing', lines[0])
        self.assertIn('init-run', lines[0])

    def test_no_evidence_file_is_one_error_line(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        write_jsonl(os.path.join(tmpdir, 'sources.jsonl'),
                    [{'source_id': 'a', 'canonical_locator': 'x'}])
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, '')
        self.assertNotIn('Traceback', r.stdout + r.stderr)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertIn('evidence.jsonl is missing', lines[0])

    def test_empty_sources_file_keeps_the_nothing_checked_rule(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        open(os.path.join(tmpdir, 'sources.jsonl'), 'w').close()
        open(os.path.join(tmpdir, 'evidence.jsonl'), 'w').close()
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('Traceback', r.stdout + r.stderr)
        self.assertIn('no sources to verify: nothing was checked', r.stderr)
        self.assertNotIn('ERROR:', r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
