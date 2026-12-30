#!/usr/bin/env python3
"""Offline tests for verify_citations_v2.py (E1-R5, F8; epic 2, E2-R1/E2-R5;
epic saved-sources E2-R1/E2-R2: snapshot persistence and quotes checked
against the saved copies; epic 6 story 3, E6-R3: a damaged store line is
one ERROR naming the store file and its line; epic 7 story 2, E7-R4: a
source_id outside the schema's 16-hex shape is refused at the read, and
the snapshot write and read paths refuse it before any file is opened;
backlog bug 6: a quote carrying markdown marks is compared once more
with the marks stripped from both sides).

No network: urllib.request.urlopen is replaced with canned responses.
Run directories live in temp dirs; nothing writes inside the repo.
"""

import contextlib
import hashlib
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
from datetime import datetime

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'verify_citations_v2.py')
FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'verify_citations_v2', 'example_page.html')
SCHEMAS = os.path.join(os.path.dirname(__file__), '..', 'schemas')
DOC_PATH = os.path.join(os.path.dirname(__file__), '..', 'reference', 'quality-gates.md')

URL = 'https://example.com/results'
BOGUS_URL = 'https://example.com/bogus'
WALL_URL = 'https://example.com/wall'

HEX_ID_RE = re.compile(r'[0-9a-f]{16}')

# The default fixture source's id: a source id in the schema's shape
# (^[0-9a-f]{16}$), which the gate now requires of every row -- a
# hand-written name such as 'src_ex_001' is refused at the read, because
# the id is the snapshot's file name.
SID = '0123456789abcdef'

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


def quote_row(eid: str, quote: str, source_id: str = SID, **extra) -> dict:
    row = {
        'evidence_id': eid,
        'source_id': source_id,
        'quote': quote,
        'evidence_type': 'direct_quote',
    }
    row.update(extra)
    return row


def source_row(source_id: str = SID, url: str = URL) -> dict:
    return {'source_id': source_id, 'title': 'Example Results', 'raw_url': url}


def read_snapshot_ledger(d: str) -> list:
    """The run's snapshots.jsonl rows (one helper for every test class)."""
    with open(os.path.join(d, 'snapshots.jsonl')) as f:
        return [json.loads(l) for l in f if l.strip()]


# A store line that is valid JSON but not an object, and the JSON type
# the error names for it (E6-R3). Shared with the trace and backfill
# test modules, which import this module for the stub seam.
DAMAGED_LINES = (
    ('"a string"', 'string'), ('42', 'number'), ('true', 'boolean'),
    ('[1, 2]', 'list'), ('null', 'null'),
)

# A fetch the damaged-store tests must never see: the stub records the
# call, and the tests assert it stayed empty.
NO_FETCH = OSError('a damaged store must be reported before any fetch')


def tree_state(d: str) -> dict:
    """Every file under d with its size and mtime: the before/after
    proof that a run left nothing written."""
    state = {}
    for base, _dirs, files in os.walk(d):
        for name in files:
            path = os.path.join(base, name)
            st = os.stat(path)
            state[os.path.relpath(path, d)] = (st.st_size, st.st_mtime_ns)
    return state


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


class TestMarkdownMarksInQuotes(MainHarness):
    """Backlog bug 6: a quote copied from rendered markdown keeps the
    marks ('**2024**', '`two`'), while the fetched page carries them as
    tags that page_text dropped. On ec3ab97 such a quote was a fidelity
    miss and failed the chain at step 12 although its words were on the
    page. A quote that misses is compared once more with '**', '__' and
    backticks stripped from both sides; words are never removed, so a
    quote with different words still misses."""

    PAGE = (
        '<html><body>'
        '<p>Daily two-question exit tickets lifted retention of covered '
        'material across the trial classrooms in <strong>2024</strong>.</p>'
        '<p>Completion stayed under three minutes whenever each formative '
        'ticket held <code>two</code> questions.</p>'
        '<p>Weekly checks suited <b>stable</b> curricula.</p>'
        '</body></html>'
    )
    PLAIN = ('Daily two-question exit tickets lifted retention of covered '
             'material across the trial classrooms in 2024.')

    def status_of(self, quote: str, page: str | None = None) -> tuple:
        d = self.make_run([source_row()], [quote_row('ev_md_001', quote)])
        code, rep = self.run_main({URL: (200, page or self.PAGE)}, d)
        return code, rep['detail'][0]['status']

    def test_marks_are_ignored_but_words_are_not(self):
        """The marks do not keep a quote from its page text, and the
        second comparison cannot make other words match."""
        for quote in (
            'Daily two-question exit tickets lifted retention of covered '
            'material across the trial classrooms in **2024**.',
            'Daily two-question exit tickets lifted retention of covered '
            'material across the trial classrooms in __2024__.',
            'Completion stayed under three minutes whenever each formative '
            'ticket held `two` questions.',
            'Completion stayed under three minutes whenever each formative '
            'ticket held ``two`` questions.',
            'Weekly checks suited **stable** curricula.',
        ):
            with self.subTest(quote=quote):
                code, status = self.status_of(quote)
                self.assertEqual((code, status), (0, 'verified'))
        # ... and the second comparison cannot make other words match:
        # another year, another count, another word, with or without marks
        for quote in (
            'Daily two-question exit tickets lifted retention of covered '
            'material across the trial classrooms in **2099**.',
            'Completion stayed under three minutes whenever each formative '
            'ticket held `three` questions.',
            'Daily two-question exit tickets lifted **attention** of covered '
            'material across the trial classrooms in 2024.',
        ):
            with self.subTest(quote=quote):
                code, status = self.status_of(quote)
                self.assertEqual((code, status), (1, 'MISS'))

    def test_code_identifiers_with_double_underscores_keep_their_words(self):
        """A dunder name is found as written; a quote naming another
        identifier misses with or without the underscores, so stripping
        '__' never turns one word into another."""
        page = ('<html><body><p>The class defines __init__ and __repr__ '
                'for every record.</p></body></html>')
        for quote, expected in (
            ('The class defines __init__ and __repr__ for every record.',
             (0, 'verified')),
            ('The class defines `__init__` and `__repr__` for every record.',
             (0, 'verified')),
            ('The class defines __init__ and __str__ for every record.',
             (1, 'MISS')),
            ('The class defines `__new__` and `__repr__` for every record.',
             (1, 'MISS')),
            ('The class defines __init__ and __repr__ for every document.',
             (1, 'MISS')),
        ):
            with self.subTest(quote=quote):
                self.assertEqual(self.status_of(quote, page=page), expected)

    def test_unmarked_quote_on_a_raw_markdown_page_verifies(self):
        """A page served as raw markdown keeps its marks in the visible
        text. The plain quote finds it only through the second
        comparison, which strips the page too; the marked quote against
        that page was always found by the first."""
        raw = ('Daily two-question exit tickets lifted retention of covered '
               'material across the trial classrooms in **2024**.')
        self.assertEqual(self.status_of(self.PLAIN, page=raw), (0, 'verified'))
        self.assertEqual(self.status_of(raw, page=raw), (0, 'verified'))

    def test_strip_removes_only_the_marks(self):
        import verify_citations_v2 as v2
        self.assertEqual(v2.strip_md_marks('a **b** `c` ``d`` __e__ f_g *h*'),
                         'a b c d e f_g *h*')
        self.assertEqual(v2.strip_md_marks('snake_case and 2*3'),
                         'snake_case and 2*3')

    def test_help_and_doc_state_the_second_comparison(self):
        """The command's --help and quality-gates.md step 12 say that a
        missing quote is compared once more without the marks."""
        proc = subprocess.run(
            [sys.executable, SCRIPT, '--help'], capture_output=True, text=True)
        self.assertIn('markdown marks', ' '.join(proc.stdout.split()))
        with open(DOC_PATH, encoding='utf-8') as f:
            squashed = ' '.join(f.read().split())
        phrase = 'compared once more with markdown marks'
        self.assertTrue(phrase in squashed,
                        f'reference/quality-gates.md does not say {phrase!r} '
                        '(step 12)')


class TestCitedOnlyChecking(MainHarness):
    """E2-R5: only the sources in display_numbers.json are fetched; an
    uncited registered source is not checked and cannot fail the run."""

    def test_uncited_bad_quote_not_fetched_and_exits_0(self):
        # the run's only bad quote belongs to the uncited source: exit 0
        # (feefd28 fetched it and exited 1)
        cited = source_row('a1b2c3d4e5f60718', URL)
        uncited = source_row('ffff90abcdef0123', BOGUS_URL)
        evidence = [quote_row('ev_ok_001', GENUINE_QUOTE, 'a1b2c3d4e5f60718'),
                    quote_row('ev_bad_001', FABRICATED_QUOTE, 'ffff90abcdef0123')]
        d = self.make_run([cited, uncited], evidence,
                          display={'a1b2c3d4e5f60718': 1})
        fake = FakeUlopen({URL: (200, PAGE_HTML), BOGUS_URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d, fake=fake)
        self.assertEqual(code, 0)
        self.assertNotIn(BOGUS_URL, fake.calls)
        self.assertEqual(rep['uncited'], 1)
        statuses = {r['source_id']: r['status'] for r in rep['detail']}
        self.assertEqual(statuses['ffff90abcdef0123'], 'uncited (not checked)')
        self.assertEqual(rep['fidelity_misses'], 0)

    def test_uncited_counted_in_text_output(self):
        cited = source_row('a1b2c3d4e5f60718', URL)
        uncited = source_row('ffff90abcdef0123', BOGUS_URL)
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
             source_row('ffff90abcdef0123', BOGUS_URL)],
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
        other = 'ffff90abcdef0123'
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


class TestSnapshotPersistence(MainHarness):
    """E2-R1: each reachable cited source's fetched page text is saved
    under snapshots/ with one snapshots.jsonl ledger row; re-fetching
    refreshes the file and appends a row; unreachable, non-http and
    uncited sources record no snapshot; the stores stay untouched."""

    def read_ledger(self, d: str) -> list:
        return read_snapshot_ledger(d)

    def snapshot_path(self, d: str, sid: str = SID) -> str:
        return os.path.join(d, 'snapshots', f'{sid}.txt')

    def test_first_pass_saves_one_snapshot_and_ledger_row(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        snap = self.snapshot_path(d)
        self.assertTrue(os.path.isfile(snap), snap)
        import verify_citations_v2
        with open(snap, encoding='utf-8') as f:
            text = f.read()
        # the saved copy is the page text after the gate's normalisation
        self.assertEqual(text, verify_citations_v2.page_text(PAGE_HTML))
        rows = self.read_ledger(d)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['source_id'], SID)
        self.assertEqual(row['url'], URL)
        self.assertEqual(row['status'], 'ok')
        self.assertEqual(row['file'], f'snapshots/{SID}.txt')
        self.assertEqual(row['content_sha256'],
                         hashlib.sha256(text.encode('utf-8')).hexdigest())
        # fetched_at is an ISO 8601 date-time
        self.assertIsInstance(datetime.fromisoformat(row['fetched_at']),
                              datetime)

    def test_snapshot_saved_per_reachable_cited_source(self):
        cited = source_row('a1b2c3d4e5f60718', URL)
        other = source_row('ffff90abcdef0123', BOGUS_URL)
        d = self.make_run([cited, other],
                          [quote_row('ev_ok_001', GENUINE_QUOTE,
                                     'a1b2c3d4e5f60718')],
                          display={'a1b2c3d4e5f60718': 1})
        fake = FakeUlopen({URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d, fake=fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [URL])
        rows = self.read_ledger(d)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source_id'], 'a1b2c3d4e5f60718')
        self.assertTrue(os.path.isfile(self.snapshot_path(
            d, 'a1b2c3d4e5f60718')))
        # the uncited source was never fetched: no snapshot for it
        self.assertFalse(os.path.exists(self.snapshot_path(
            d, 'ffff90abcdef0123')))
        self.assertEqual(rep['snapshots_saved'], 1)

    def test_re_fetch_refreshes_file_and_appends_ledger_row(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, _ = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        first_rows = self.read_ledger(d)
        with open(self.snapshot_path(d), encoding='utf-8') as f:
            first_text = f.read()
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        rows = self.read_ledger(d)
        # the ledger is append-only: the first row is untouched, a new
        # row lands for the re-fetch, and one file holds the text
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], first_rows[0])
        self.assertEqual(rows[1]['source_id'], SID)
        self.assertEqual(rows[1]['file'], f'snapshots/{SID}.txt')
        self.assertEqual(os.listdir(os.path.join(d, 'snapshots')),
                         [f'{SID}.txt'])
        with open(self.snapshot_path(d), encoding='utf-8') as f:
            self.assertEqual(f.read(), first_text)
        self.assertEqual(rep['snapshots_saved'], 1)

    def test_unreachable_source_records_no_snapshot(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_x_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (403, '')}, d)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots.jsonl')))
        self.assertEqual(rep['snapshots_saved'], 0)

    def test_non_http_source_records_no_snapshot(self):
        d = self.make_run([source_row(url='doi:10.1234/example')],
                          [quote_row('ev_n_001', GENUINE_QUOTE)])
        code, rep = self.run_main({}, d)
        self.assertEqual(code, 0)
        self.assertIn('skipped (non-http)', rep['detail'][0]['status'])
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_stores_are_untouched_by_a_snapshot_run(self):
        sources = [source_row()]
        evidence = [quote_row('ev_ok_001', GENUINE_QUOTE)]
        d = self.make_run(sources, evidence)
        code, _ = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        with open(os.path.join(d, 'sources.jsonl'), encoding='utf-8') as f:
            self.assertEqual(f.read(), json.dumps(sources[0]) + '\n')
        with open(os.path.join(d, 'evidence.jsonl'), encoding='utf-8') as f:
            self.assertEqual(f.read(), json.dumps(evidence[0]) + '\n')

    def test_json_report_counts_snapshots_and_marks_result_rows(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        self.assertEqual(rep['snapshots_saved'], 1)
        self.assertEqual(rep['snapshot_checked'], 0)
        self.assertEqual(rep['detail'][0]['snapshot'],
                         f'snapshots/{SID}.txt')

    def test_text_summary_counts_snapshots_saved(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        self.assertIn('1 snapshots saved', rep['stdout'])

    def test_snapshot_write_failure_is_a_note_and_the_check_still_runs(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        # a file where the snapshots dir belongs: the write path cannot
        # create the directory, deterministically, for any user
        open(os.path.join(d, 'snapshots'), 'w').close()
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        self.assertIn('snapshot could not be saved', rep['stdout'])
        self.assertIn('quote verified', rep['stdout'])
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_json_mode_marks_unwriteable_snapshot_row(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        open(os.path.join(d, 'snapshots'), 'w').close()
        code, rep = self.run_main({URL: (200, PAGE_HTML)}, d)  # --json
        self.assertEqual(code, 0)
        self.assertEqual(rep['detail'][0]['status'], 'verified')
        self.assertIsNone(rep['detail'][0]['snapshot'])


class TestQuotesCheckedAgainstSnapshots(MainHarness):
    """E2-R2: when a fetch fails and a saved copy exists, quotes are
    checked against the snapshot and the source is reported as covered;
    under no network the covered/uncovered split is a NOTE and the exit
    codes keep their documented meanings (exit 4 fires only when no
    snapshot covered a checked source)."""

    def first_pass(self, routes: dict) -> str:
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, _ = self.run_main(routes, d)
        self.assertEqual(code, 0)
        return d

    def network_error(self):
        import socket
        return urllib.error.URLError(
            socket.gaierror(-2, 'Name or service not known'))

    def test_second_pass_with_failing_stub_verifies_from_snapshots(self):
        d = self.first_pass({URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d,
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        self.assertEqual(rep['snapshot_checked'], 1)
        self.assertEqual(rep['snapshots_saved'], 0)
        self.assertEqual(rep['detail'][0]['status'], 'verified')
        self.assertEqual(rep['detail'][0]['snapshot'],
                         f'snapshots/{SID}.txt')
        # no new snapshot or ledger row: the live fetch is the only writer
        self.assertEqual(len(self.read_ledger_rows(d)), 1)
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        self.assertIn('1 checked against snapshots', rep['stdout'])
        self.assertIn('quotes checked against the saved snapshot',
                      rep['stdout'])

    def test_all_covered_second_pass_does_not_exit_4(self):
        d = self.first_pass({URL: (200, PAGE_HTML)})
        code, rep = self.run_main({}, d,
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        self.assertNotIn('no_network', rep)

    def test_partial_coverage_under_no_network_reports_the_split(self):
        sid1 = 'a1b2c3d4e5f60718'
        sid2 = 'ffff90abcdef0123'
        d = self.make_run(
            [source_row(sid1, URL), source_row(sid2, BOGUS_URL)],
            [quote_row('ev_ok_001', GENUINE_QUOTE, sid1),
             quote_row('ev_ok_002', GENUINE_QUOTE, sid2)],
            display={sid1: 1, sid2: 2})
        # first pass: only the first source is reachable, so only it is
        # snapshotted; the second stays uncovered
        code, _ = self.run_main({URL: (200, PAGE_HTML),
                                 BOGUS_URL: (403, '')}, d)
        self.assertEqual(code, 0)
        # second pass (no network at all): the covered source is still
        # checked and the uncovered one is unreachable, in JSON
        code, rep = self.run_main({}, d,
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        self.assertEqual(rep['snapshot_checked'], 1)
        self.assertEqual(rep['unreachable'], 1)
        statuses = {r['source_id']: r['status'] for r in rep['detail']}
        self.assertEqual(statuses[sid1], 'verified')
        self.assertIn('unreachable', statuses[sid2])
        # and in text: the split is one NOTE, exit 4 does not fire
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        out = rep['stdout']
        self.assertIn('no network, but 1 of 2 checked sources were covered',
                      out)
        self.assertIn('1 had no snapshot and were not checked', out)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_no_snapshots_under_no_network_still_exits_4(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 4)
        self.assertIn('no network: citations could not be checked',
                      rep['stdout'])
        self.assertNotIn('covered by saved snapshots', rep['stdout'])

    def test_fabricated_quote_misses_against_the_snapshot(self):
        d = self.make_run([source_row()],
                          [quote_row('ev_bad_001', FABRICATED_QUOTE)])
        code, _ = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 1)
        code, rep = self.run_main({}, d,
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 1)
        self.assertEqual(rep['fidelity_misses'], 1)
        self.assertEqual(rep['miss_ids'], ['ev_bad_001'])
        self.assertEqual(rep['detail'][0]['status'], 'MISS')
        self.assertEqual(rep['detail'][0]['snapshot'],
                         f'snapshots/{SID}.txt')
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 1)
        error_lines = [l for l in rep['stdout'].splitlines()
                       if l.startswith('ERROR:')]
        self.assertEqual(len(error_lines), 1)
        self.assertIn(FABRICATED_QUOTE[:80], error_lines[0])
        self.assertIn('correct or remove this quote', error_lines[0])

    def test_plain_output_with_snapshots_carries_no_hex_ids(self):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, sid)],
                          display={sid: 1})
        code, _ = self.run_main({URL: (200, PAGE_HTML)}, d, extra_args=[])
        self.assertEqual(code, 0)
        code, rep = self.run_main({}, d, extra_args=[],
                                  fake=RaisingUlopen(self.network_error()))
        self.assertEqual(code, 0)
        self.assertIsNone(HEX_ID_RE.search(rep['stdout']), rep['stdout'])

    def test_unreadable_snapshot_counts_as_no_snapshot(self):
        sid = 'a1b2c3d4e5f60718'
        d = self.make_run([source_row(sid, URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE, sid)],
                          display={sid: 1})
        code, _ = self.run_main({URL: (200, PAGE_HTML)}, d)
        self.assertEqual(code, 0)
        # replace the snapshot file with a directory: reading it fails
        # for every user, so the saved copy covers nothing
        snap = os.path.join(d, 'snapshots', f'{sid}.txt')
        os.remove(snap)
        os.mkdir(snap)
        code, rep = self.run_main({URL: (403, '')}, d, extra_args=[])
        self.assertEqual(code, 2)
        self.assertIn('unreachable (HTTP 403)', rep['stdout'])
        self.assertNotIn('checked against snapshots', rep['stdout'])

    def read_ledger_rows(self, d: str) -> list:
        return read_snapshot_ledger(d)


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
                    [source_row()])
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


class TestSharedStoreReader(unittest.TestCase):
    """jsonl_helpers.read_jsonl_objects, the one reader behind every
    store read (E6-R3), and read_jsonl_guarded on top of it: the error
    names the file, the 1-based line and the JSON type, with the parts
    kept for a caller that has its own wording; blank lines never shift
    the count; a missing store is the caller's to decide."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..',
                                        'scripts'))
        import jsonl_helpers
        cls.helpers = jsonl_helpers

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.path = os.path.join(self.d, 'evidence.jsonl')

    def write(self, text: str) -> None:
        with open(self.path, 'w') as f:
            f.write(text)

    def test_good_store_reads_rows_and_skips_blank_lines(self):
        self.write('\n{"a": 1}\n   \n{"b": [2]}\n')
        self.assertEqual(self.helpers.read_jsonl_objects(self.path),
                         [{'a': 1}, {'b': [2]}])

    def test_missing_store_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.helpers.read_jsonl_objects(self.path)

    def test_directory_in_the_stores_place_is_an_os_error(self):
        os.mkdir(self.path)
        with self.assertRaises(OSError):
            self.helpers.read_jsonl_objects(self.path)

    def test_non_object_line_raises_naming_file_line_and_type(self):
        for damaged, json_type in DAMAGED_LINES:
            with self.subTest(line=damaged):
                self.write('{"a": 1}\n\n' + damaged + '\n')
                with self.assertRaises(self.helpers.StoreLineError) as caught:
                    self.helpers.read_jsonl_objects(self.path)
                exc = caught.exception
                self.assertIsInstance(exc, ValueError)
                self.assertEqual(exc.path, self.path)
                self.assertEqual(exc.line, 3)
                self.assertEqual(exc.reason,
                                 f'is not a JSON object (it is a JSON {json_type})')
                self.assertEqual(str(exc), f'{self.path} line 3 {exc.reason}')

    def test_unparsable_line_raises_naming_file_and_line(self):
        self.write('{"a": 1}\n{"oops\n')
        with self.assertRaises(self.helpers.StoreLineError) as caught:
            self.helpers.read_jsonl_objects(self.path)
        exc = caught.exception
        self.assertEqual(exc.line, 2)
        self.assertTrue(exc.reason.startswith(
            'is not valid JSON Lines (Unterminated string'), exc.reason)
        self.assertTrue(str(exc).startswith(f'{self.path} line 2 is not '
                                            'valid JSON Lines ('), str(exc))

    def test_bare_nan_is_not_valid_json_lines(self):
        # Python's parser accepts NaN as a bare word; JSON does not, so
        # the line is not valid JSON Lines rather than a JSON number
        self.write('NaN\n')
        with self.assertRaises(self.helpers.StoreLineError) as caught:
            self.helpers.read_jsonl_objects(self.path)
        self.assertEqual(caught.exception.reason,
                         'is not valid JSON Lines (NaN and Infinity are not '
                         'JSON values)')

    def test_deeply_nested_line_is_not_valid_json_lines(self):
        # Python's parser gives up on very deep nesting with
        # RecursionError, which no caller's ValueError branch catches:
        # the reader reports the line in the same shape, without the
        # interpreter's wording (found by the story's review; before,
        # every reader tracebacked on such a line)
        self.write('{"a": 1}\n[' + '[' * 200000 + ']' * 200000 + ']\n')
        with self.assertRaises(self.helpers.StoreLineError) as caught:
            self.helpers.read_jsonl_objects(self.path)
        exc = caught.exception
        self.assertEqual(exc.line, 2)
        self.assertEqual(exc.reason,
                         'is not valid JSON Lines (nested deeper than the '
                         'JSON parser can read)')
        self.assertNotIn('RecursionError', str(exc))

    def test_required_field_missing_raises_naming_file_line_and_field(self):
        # a row that is an object with no usable source_id (story 6.3's
        # follow-through): absent, null or empty reads "has no
        # 'source_id'"; another type is named. Without `require` the
        # same rows read as before.
        for row, reason in (
                ('{"title": "No id"}', "has no 'source_id'"),
                ('{"source_id": null}', "has no 'source_id'"),
                ('{"source_id": ""}', "has no 'source_id'"),
                ('{"source_id": 42}',
                 "has a 'source_id' that is not a string (it is a JSON "
                 "number)"),
                ('{"source_id": ["a"]}',
                 "has a 'source_id' that is not a string (it is a JSON "
                 "list)")):
            with self.subTest(row=row):
                self.write('{"source_id": "abc"}\n' + row + '\n')
                with self.assertRaises(self.helpers.StoreLineError) as caught:
                    self.helpers.read_jsonl_objects(self.path, ('source_id',))
                exc = caught.exception
                self.assertIsInstance(exc, ValueError)
                self.assertEqual((exc.path, exc.line, exc.reason),
                                 (self.path, 2, reason))
        self.write('{"title": "No id"}\n')
        self.assertEqual(self.helpers.read_jsonl_objects(self.path),
                         [{'title': 'No id'}])
        # the object check comes first: a non-object line is reported as
        # that whatever `require` says
        self.write('null\n')
        with self.assertRaises(self.helpers.StoreLineError) as caught:
            self.helpers.read_jsonl_objects(self.path, ('source_id',))
        self.assertEqual(caught.exception.reason,
                         'is not a JSON object (it is a JSON null)')

    def guarded_error(self, command: str = 'add',
                      require: tuple = ()) -> str:
        """read_jsonl_guarded's one stderr line, parsed: exit 1, nothing
        on stdout."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                self.helpers.read_jsonl_guarded(self.path, command, require)
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(out.getvalue(), '')
        lines = [l for l in err.getvalue().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, err.getvalue())
        return json.loads(lines[0])['error']

    def test_guarded_required_field_is_one_json_error_naming_the_line(self):
        self.write('{"source_id": "abc"}\n{"title": "No id"}\n')
        self.assertEqual(
            self.guarded_error('export-bibliography', ('source_id',)),
            f'{self.path} is malformed (line 2 has no \'source_id\'); fix '
            'the file or re-create the run, then run export-bibliography '
            'again')

    def test_guarded_non_object_line_is_one_json_error_naming_the_line(self):
        self.write('\n[1]\n')
        self.assertEqual(
            self.guarded_error(),
            f'{self.path} is malformed (line 2 is not a JSON object (it is '
            'a JSON list)); fix the file or re-create the run, then run add '
            'again')

    def test_guarded_unparsable_line_keeps_is_malformed_and_names_the_line(self):
        self.write('not json at all\n')
        self.assertEqual(
            self.guarded_error('register-source'),
            f'{self.path} is malformed (line 1 is not valid JSON Lines '
            '(Expecting value: line 1 column 1 (char 0))); fix the file or '
            're-create the run, then run register-source again')

    def test_guarded_missing_store_is_empty(self):
        self.assertEqual(self.helpers.read_jsonl_guarded(self.path, 'add'),
                         [])


class TestDamagedStoreLines(MainHarness):
    """E6-R3: a store line that is valid JSON but not an object -- a
    string, a number, a boolean, an array or null -- is one ERROR line
    naming the store file and its 1-based line number, exit 1, before
    any fetch or write: plain mode prints it on stdout, under --json it
    goes to stderr and stdout holds no partial JSON. On 88502a2 the
    script tracebacked with AttributeError before anything else. The
    read is jsonl_helpers.read_jsonl_objects, the one reader behind
    trace_citation.py, backfill_snapshots.py, read_jsonl_guarded and
    library.py."""

    STORES = ('sources.jsonl', 'evidence.jsonl')

    def damaged_run(self, store: str, damaged_line: str) -> str:
        """A run whose store is a blank line, a good row, then the damaged
        line: blank lines never shift the count, so it is line 3."""
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        good = (json.dumps(source_row()) if store == 'sources.jsonl'
                else json.dumps(quote_row('ev_ok_001', GENUINE_QUOTE)))
        with open(os.path.join(d, store), 'w') as f:
            f.write('\n' + good + '\n' + damaged_line + '\n')
        return d

    def assert_one_error(self, code: int, rep: dict, d: str, store: str,
                         json_mode: bool, defect: str) -> None:
        """exit 1; exactly one ERROR line, on the note channel of the mode,
        naming the store path, 'line 3' and the defect; no Python
        wording; no fetch; nothing written."""
        out, err = rep['stdout'], rep['stderr']
        self.assertEqual(code, 1)
        for channel in (out, err):
            self.assertNotIn('Traceback', channel)
            self.assertNotIn('AttributeError', channel)
            self.assertNotIn('TypeError', channel)
        error_lines = [l for l in (out + err).splitlines()
                       if l.startswith('ERROR:')]
        self.assertEqual(len(error_lines), 1, out + err)
        line = error_lines[0]
        self.assertIn(f'{os.path.join(d, store)} line 3 {defect}', line)
        self.assertIn('fix the file or re-create the run, then run '
                      'verify_citations_v2 again', line)
        self.assertEqual(len((out + err).strip().splitlines()), 1, out + err)
        if json_mode:
            # the note rides stderr so stdout holds no partial JSON
            self.assertEqual(out, '')
            self.assertIn('ERROR:', err)
        else:
            self.assertEqual(err, '')
            self.assertIn('ERROR:', out)
        self.assertEqual(rep['fake'].calls, [])
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_non_object_line_is_one_error_naming_store_and_line(self):
        for store in self.STORES:
            for damaged, json_type in DAMAGED_LINES:
                for json_mode in (False, True):
                    with self.subTest(store=store, line=damaged,
                                      json=json_mode):
                        d = self.damaged_run(store, damaged)
                        fake = RaisingUlopen(NO_FETCH)
                        code, rep = self.run_main(
                            {}, d, extra_args=['--json'] if json_mode else [],
                            fake=fake)
                        self.assert_one_error(
                            code, rep, d, store, json_mode,
                            f'is not a JSON object (it is a JSON {json_type})')

    def test_unparsable_line_keeps_its_wording_and_gains_its_number(self):
        for store in self.STORES:
            for json_mode in (False, True):
                with self.subTest(store=store, json=json_mode):
                    d = self.damaged_run(store, '{"source_id": "abc')
                    fake = RaisingUlopen(NO_FETCH)
                    code, rep = self.run_main(
                        {}, d, extra_args=['--json'] if json_mode else [],
                        fake=fake)
                    self.assert_one_error(
                        code, rep, d, store, json_mode,
                        'is not valid JSON Lines (Unterminated string')

    def test_source_row_without_source_id_is_one_error_with_or_without_map(
            self):
        """Story 6.3's follow-through: a source row that is an object
        with no source_id is one ERROR naming the store and the line,
        exit 1, with or without a display map. With a map it reached the
        label helper and raised KeyError: 'source_id'; without one it was
        checked as a source with no id."""
        for with_map in (False, True):
            for json_mode in (False, True):
                with self.subTest(map=with_map, json=json_mode):
                    d = self.make_run(
                        [source_row()], [quote_row('ev_ok_001', GENUINE_QUOTE)],
                        display={SID: 1} if with_map else None)
                    with open(os.path.join(d, 'sources.jsonl'), 'a') as f:
                        f.write('\n{"title": "No id", "raw_url": '
                                '"https://example.com/no-id"}\n')
                    fake = RaisingUlopen(NO_FETCH)
                    code, rep = self.run_main(
                        {}, d, extra_args=['--json'] if json_mode else [],
                        fake=fake)
                    self.assert_one_error(
                        code, rep, d, 'sources.jsonl', json_mode,
                        "has no 'source_id'")

    def test_cli_damaged_line_is_one_error_line_and_exit_1(self):
        """The real subprocess: plain mode, one stdout line, quiet stderr."""
        d = self.damaged_run('evidence.jsonl', 'null')
        r = subprocess.run(
            [sys.executable, SCRIPT, '--dir', d],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, '')
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertIn(f'{os.path.join(d, "evidence.jsonl")} line 3 is not a '
                      'JSON object (it is a JSON null)', lines[0])


class TestGateChainStep(MainHarness):
    """run_gate_chain.py runs verify_citations_v2 in-process as step 12
    (run_step takes SystemExit's code; an ordinary exception is the
    in-process form of a crashed subprocess, reported with a traceback).
    The damaged-store error must come back as the gate's own exit 1 --
    classify() calls it a failure -- never as a crash."""

    def test_damaged_store_is_a_failed_step_not_a_crash(self):
        import run_gate_chain
        d = self.make_run([source_row()],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        with open(os.path.join(d, 'sources.jsonl'), 'a') as f:
            f.write('42\n')
        step = next(s for s in run_gate_chain.STEPS
                    if s['script'] == 'verify_citations_v2.py')
        fake = RaisingUlopen(NO_FETCH)
        with unittest.mock.patch('urllib.request.urlopen', fake):
            code, out, err = run_gate_chain.run_step(step, ['--dir', d])
        self.assertEqual(code, 1)
        self.assertEqual(run_gate_chain.classify(step['script'], code),
                         'fail')
        self.assertNotIn('Traceback', out + err)
        self.assertEqual(err, '')
        self.assertIn(f'{os.path.join(d, "sources.jsonl")} line 2 is not a '
                      'JSON object (it is a JSON number)', out)
        self.assertEqual(fake.calls, [])

    def test_unsafe_id_is_a_failed_step_not_a_fetch(self):
        """Epic 7 story 2 (E7-R4): through the runner, a row with an unsafe
        id fails step 12 with the gate's own exit 1 -- never a fetch, so
        never an exit 2 the runner would record as 'unreachable'."""
        import run_gate_chain
        d = self.make_run([source_row('../escape', URL)],
                          [quote_row('ev_ok_001', GENUINE_QUOTE)])
        step = next(s for s in run_gate_chain.STEPS
                    if s['script'] == 'verify_citations_v2.py')
        fake = RaisingUlopen(NO_FETCH)
        with unittest.mock.patch('urllib.request.urlopen', fake):
            code, out, err = run_gate_chain.run_step(step, ['--dir', d])
        self.assertEqual(code, 1)
        self.assertEqual(run_gate_chain.classify(step['script'], code),
                         'fail')
        self.assertEqual(err, '')
        self.assertNotIn('Traceback', out)
        self.assertIn(f'{os.path.join(d, "sources.jsonl")} line 1 has a '
                      "'source_id' that is not a 16-hex id ('../escape')",
                      out)
        self.assertEqual(fake.calls, [])
        self.assertEqual(os.listdir(d).count('snapshots'), 0)
        self.assertFalse(os.path.exists(os.path.join(d, 'escape.txt')))


# ---------------------------------------------------------------------------
# Epic 7 story 2 (E7-R4): a source_id outside the schema's shape names no
# file. On aa36a6e the gate read any non-empty string as an id, and
# write_snapshot joined it into <run_dir>/snapshots/<source_id>.txt, so a
# hand-edited row could send a write or a read outside the run folder.
# ---------------------------------------------------------------------------

# (the id, what makes it unsafe)
UNSAFE_IDS = (
    ('../escape', 'a path segment'),
    ('/etc/passwd', 'an absolute path'),
    ('..', 'a parent directory'),
    ('   ', 'whitespace only'),
    ('A1B2C3D4E5F60718', 'uppercase hex'),
    ('a1b2c3d4e5f607', 'one character short'),
    ('a1b2c3d4e5f60718\n', 'a trailing newline'),
)


class TestUnsafeSourceId(MainHarness):
    """The gate refuses a sources.jsonl row whose source_id is not in the
    schema's 16-hex shape at the read: one ERROR line naming the store
    and the row's 1-based line number with the repair, exit 1, before
    any fetch or write -- plain mode prints it on stdout, under --json it
    goes to stderr and stdout holds no partial JSON, and the run folder's
    tree is unchanged. On aa36a6e the row was checked as a source like
    any other and its snapshot was named by the id."""

    def unsafe_run(self, bad_id: str, with_map: bool = False) -> str:
        """A run whose sources.jsonl holds a good row (line 1) and the
        unsafe row (line 2), so the refusal names the second line."""
        display = {SID: 1, bad_id: 2} if with_map else None
        return self.make_run([source_row(), source_row(bad_id, BOGUS_URL)],
                             [quote_row('ev_ok_001', GENUINE_QUOTE)],
                             display=display)

    def assert_refused(self, code: int, rep: dict, d: str,
                       json_mode: bool, before: dict) -> None:
        out, err = rep['stdout'], rep['stderr']
        self.assertEqual(code, 1)
        for channel in (out, err):
            self.assertNotIn('Traceback', channel)
            self.assertNotIn('AttributeError', channel)
            self.assertNotIn('KeyError', channel)
        lines = (out + err).strip().splitlines()
        self.assertEqual(len(lines), 1, out + err)
        line = lines[0]
        self.assertTrue(line.startswith('ERROR:'), line)
        self.assertIn(f'{os.path.join(d, "sources.jsonl")} line 2 has a '
                      "'source_id' that is not a 16-hex id (", line)
        self.assertIn('fix the file or re-create the run, then run '
                      'verify_citations_v2 again', line)
        if json_mode:
            # the note rides stderr so stdout holds no partial JSON
            self.assertEqual(out, '')
            self.assertIn('ERROR:', err)
        else:
            self.assertEqual(err, '')
            self.assertIn('ERROR:', out)
        self.assertEqual(rep['fake'].calls, [])
        self.assertEqual(tree_state(d), before)
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_unsafe_id_is_one_error_naming_store_and_line(self):
        for bad_id, why in UNSAFE_IDS:
            for with_map in (False, True):
                for json_mode in (False, True):
                    with self.subTest(id=bad_id, why=why, map=with_map,
                                      json=json_mode):
                        d = self.unsafe_run(bad_id, with_map)
                        before = tree_state(d)
                        fake = RaisingUlopen(NO_FETCH)
                        code, rep = self.run_main(
                            {}, d, extra_args=['--json'] if json_mode else [],
                            fake=fake)
                        self.assert_refused(code, rep, d, json_mode, before)

    def test_the_id_is_echoed_visibly_and_on_one_line(self):
        """A whitespace-only id and one holding a newline are shown with
        repr, so the ERROR names what to fix and stays one line."""
        for bad_id, shown in (('   ', "'   '"),
                              ('a1b2c3d4e5f60718\n',
                               "'a1b2c3d4e5f60718\\n'")):
            with self.subTest(id=bad_id):
                d = self.unsafe_run(bad_id)
                fake = RaisingUlopen(NO_FETCH)
                code, rep = self.run_main({}, d, extra_args=[], fake=fake)
                self.assertEqual(code, 1)
                self.assertEqual(len(rep['stdout'].splitlines()), 1)
                self.assertIn(f'16-hex id ({shown}); fix the file',
                              rep['stdout'])

    # A sitecustomize that stands in for the network at the urlopen seam
    # of the real subprocess and records every call it refuses.
    NO_NETWORK_STUB = (
        "import os\n"
        "import urllib.request\n"
        "_HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "def _refuse(req, *args, **kwargs):\n"
        "    with open(os.path.join(_HERE, 'calls.txt'), 'a') as f:\n"
        "        f.write(req.full_url + '\\n')\n"
        "    raise OSError('no network in tests')\n"
        "urllib.request.urlopen = _refuse\n"
    )

    def test_cli_unsafe_id_is_one_error_line_and_exit_1(self):
        """The real subprocess, the network stubbed at urlopen: plain
        mode, one stdout line, quiet stderr, no fetch, and the run folder
        as it was."""
        d = self.unsafe_run('../escape')
        before = tree_state(d)
        stub_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, stub_dir, ignore_errors=True)
        with open(os.path.join(stub_dir, 'sitecustomize.py'), 'w') as f:
            f.write(self.NO_NETWORK_STUB)
        r = subprocess.run(
            [sys.executable, SCRIPT, '--dir', d],
            capture_output=True, text=True, timeout=120,
            env={**os.environ, 'PYTHONPATH': stub_dir},
        )
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stderr, '')
        self.assertNotIn('Traceback', r.stdout)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertIn(f'{os.path.join(d, "sources.jsonl")} line 2 has a '
                      "'source_id' that is not a 16-hex id ('../escape')",
                      lines[0])
        self.assertFalse(os.path.exists(os.path.join(stub_dir, 'calls.txt')))
        self.assertEqual(tree_state(d), before)

    def test_help_names_the_cause(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('not a 16-hex id', result.stdout)


class TestSnapshotPathsRefuseAnUnsafeId(unittest.TestCase):
    """write_snapshot, read_snapshot and snapshot_rel_path -- the one
    path the gate and backfill_snapshots.py share -- refuse an id
    outside the schema's shape before any file is opened. On aa36a6e
    write_snapshot(d, '../escape', ...) wrote <d>/escape.txt, outside
    snapshots/, and read_snapshot read it back."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        import verify_citations_v2
        sys.modules.setdefault('verify_citations_v2', verify_citations_v2)
        cls.vc2 = verify_citations_v2

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_write_refuses_before_any_file_is_opened(self):
        for bad_id, _why in UNSAFE_IDS:
            if bad_id.startswith('/'):
                continue  # never pointed at a real absolute path
            with self.subTest(id=bad_id):
                d = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, d, ignore_errors=True)
                row, reason = self.vc2.write_snapshot(
                    d, bad_id, URL, 'Revenue and profit rose in Q4.')
                self.assertIsNone(row)
                self.assertIn('is not a 16-hex id', reason)
                self.assertIn('^[0-9a-f]{16}$', reason)
                self.assertEqual(os.listdir(d), [])
        # a conforming id writes and reads as before
        row, err = self.vc2.write_snapshot(
            self.d, SID, URL, 'Revenue and profit rose in Q4.')
        self.assertIsNone(err)
        self.assertEqual(row['file'], f'snapshots/{SID}.txt')
        self.assertEqual(self.vc2.read_snapshot(self.d, SID),
                         'Revenue and profit rose in Q4.')

    def test_read_names_no_file_for_an_unsafe_id(self):
        # the file the old read path reached -- <d>/snapshots/../escape.txt
        # resolves once snapshots/ exists, as the old write path left it --
        # planted outside snapshots/ as the old write path wrote it
        os.mkdir(os.path.join(self.d, 'snapshots'))
        with open(os.path.join(self.d, 'escape.txt'), 'w') as f:
            f.write('a page saved under an unsafe id')
        self.assertIsNone(self.vc2.read_snapshot(self.d, '../escape'))
        self.assertIsNone(self.vc2.read_snapshot(self.d, '   '))
        self.assertEqual(self.vc2.read_snapshot(self.d, '/etc/passwd'), None)

    def test_rel_path_is_none_for_an_unsafe_id_and_the_path_otherwise(self):
        self.assertIsNone(self.vc2.snapshot_rel_path('../escape'))
        self.assertIsNone(self.vc2.snapshot_rel_path('a1b2c3d4e5f60718\n'))
        self.assertEqual(self.vc2.snapshot_rel_path(SID),
                         f'snapshots/{SID}.txt')


class TestReaderIdShape(unittest.TestCase):
    """jsonl_helpers.read_jsonl_objects: ``id_shape`` refuses a string
    that is not a 16-hex id, after ``require``; ``require`` alone (what
    export-bibliography reads with) still accepts any non-empty id, so
    the numbering and export commands read such a row as today."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        import jsonl_helpers
        cls.helpers = jsonl_helpers

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.path = os.path.join(self.d, 'sources.jsonl')

    def write(self, text: str) -> None:
        with open(self.path, 'w') as f:
            f.write(text)

    def guarded(self, *args) -> list:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            return self.helpers.read_jsonl_guarded(self.path, *args)

    def test_id_shape_refuses_and_require_alone_still_reads(self):
        for bad_id in ('../escape', 'A1B2C3D4E5F60718', 'a1b2c3d4e5f607',
                      '   ', 'a1b2c3d4e5f60718\n'):
            with self.subTest(id=bad_id):
                self.write(json.dumps(source_row()) + '\n'
                           + json.dumps(source_row(bad_id)) + '\n')
                # the gate's read: the id shape is required
                with self.assertRaises(self.helpers.StoreLineError) as caught:
                    self.helpers.read_jsonl_objects(
                        self.path, ('source_id',), ('source_id',))
                exc = caught.exception
                self.assertIsInstance(exc, ValueError)
                self.assertEqual((exc.path, exc.line), (self.path, 2))
                self.assertEqual(
                    exc.reason,
                    f"has a 'source_id' that is not a 16-hex id ({bad_id!r})")
                # export-bibliography's read: require alone, the row
                # reads as today (its ids never become paths)
                self.assertEqual(
                    self.helpers.read_jsonl_objects(self.path, ('source_id',)),
                    [source_row(), source_row(bad_id)])
                self.assertEqual(
                    self.guarded('export-bibliography', ('source_id',)),
                    [source_row(), source_row(bad_id)])

    def test_require_check_comes_first(self):
        # absent, null, empty or non-string: reported as that, whatever
        # id_shape says
        for row, reason in (
                ('{"title": "No id"}', "has no 'source_id'"),
                ('{"source_id": ""}', "has no 'source_id'"),
                ('{"source_id": 42}',
                 "has a 'source_id' that is not a string (it is a JSON "
                 "number)")):
            with self.subTest(row=row):
                self.write(row + '\n')
                with self.assertRaises(self.helpers.StoreLineError) as caught:
                    self.helpers.read_jsonl_objects(
                        self.path, ('source_id',), ('source_id',))
                self.assertEqual(caught.exception.reason, reason)

    def test_a_conforming_id_passes_both(self):
        self.write(json.dumps(source_row()) + '\n')
        self.assertEqual(
            self.helpers.read_jsonl_objects(self.path, ('source_id',),
                                            ('source_id',)),
            [source_row()])


class TestSourceIdShapeIsTheSchemas(unittest.TestCase):
    """One pattern, from the schema: the constant the read-time refusal,
    the write path and the read path share is the pattern
    schemas/source.schema.json and schemas/source_snapshot.schema.json
    pin for source_id, and is_source_id accepts exactly that shape."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        import jsonl_helpers
        cls.helpers = jsonl_helpers

    def test_the_constant_is_the_schemas_pattern(self):
        for name in ('source.schema.json', 'source_snapshot.schema.json'):
            with self.subTest(schema=name):
                with open(os.path.join(SCHEMAS, name), encoding='utf-8') as f:
                    schema = json.load(f)
                self.assertEqual(schema['properties']['source_id']['pattern'],
                                 self.helpers.SOURCE_ID_PATTERN)

    def test_is_source_id_accepts_exactly_the_shape(self):
        is_id = self.helpers.is_source_id
        for good in (SID, 'a1b2c3d4e5f60718', 'ffffffffffffffff',
                     '0000000000000000'):
            self.assertTrue(is_id(good), good)
        for bad in ('A1B2C3D4E5F60718', 'a1b2c3d4e5f6071',
                    'a1b2c3d4e5f607189', 'a1b2c3d4e5f60718\n',
                    ' a1b2c3d4e5f60718', 'a1b2c3d4e5f607g8',
                    'src_ex_001', '../escape', '', None, 42,
                    ['a1b2c3d4e5f60718']):
            with self.subTest(value=bad):
                self.assertFalse(is_id(bad), bad)


if __name__ == '__main__':
    unittest.main()
