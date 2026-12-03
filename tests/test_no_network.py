#!/usr/bin/env python3
"""No-network result tests for the citation gates (epic 2, E2-R1/E2-R2,
finding F7).

The E2-R1 rule and NOTE line live in scripts/network_errors.py; both
citation verifiers use them (verify_citations.py here,
verify_citations_v2.py from entry 3, which extends this file). This
file pins: the real no-network run under 'unshare -rn' (skipped with a
note when unshare is unavailable or unprivileged user namespaces are
disabled), the classification and rule in network_errors.py, its
internal-module --help line (E2-R9), the render of a report carrying
the E2-R2 note, and the exit-4 steps in reference/quality-gates.md.

Offline except the unshare run, which executes in a network namespace
that has no network. Nothing writes inside the repo. Run:
python3 tests/test_no_network.py
"""

import contextlib
import errno
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, 'scripts')
FIXDIR = os.path.join(HERE, 'fixtures', 'verify_citations')
NOTE_FIXTURE = os.path.join(FIXDIR, 'no_network_note_report.md')
DOC_PATH = os.path.join(ROOT, 'reference', 'quality-gates.md')

sys.path.insert(0, SCRIPTS)
import network_errors  # noqa: E402
import verify_citations  # noqa: E402
import render_report  # noqa: E402
import verify_html  # noqa: E402

E2_R2_NOTE_MD = ('> **Citations not checked:** there was no network access '
                 'when this report was checked, so its sources and quotes '
                 'were not verified.')


def _unshare_works():
    """True when 'unshare -rn true' runs: unshare exists and unprivileged
    user namespaces are permitted on this host."""
    if shutil.which('unshare') is None:
        return False
    try:
        r = subprocess.run(['unshare', '-rn', 'true'],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def run_main_mock(fixture, fake):
    """verify_citations.main() in-process against a raising/canned fake."""
    out, err = io.StringIO(), io.StringIO()
    argv = ['verify_citations', '--report', fixture]
    old_argv, sys.argv = sys.argv, argv
    try:
        with unittest.mock.patch('urllib.request.urlopen', fake), \
                unittest.mock.patch('time.sleep', lambda s: None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                verify_citations.main()
                code = 0
            except SystemExit as e:
                code = e.code
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), err.getvalue()


class RaisingUrlopen:
    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    def __call__(self, req, timeout=None):
        self.calls += 1
        raise self.exc


class TestRealUnshareRun(unittest.TestCase):
    """The real no-network run: a namespace with no interfaces, no mocks."""

    @unittest.skipUnless(_unshare_works(), 'unshare -rn unavailable on this host')
    def test_verify_citations_no_network_run(self):
        with tempfile.TemporaryDirectory(prefix='ur-nonet-') as tmp:
            r = subprocess.run(
                ['unshare', '-rn', sys.executable,
                 os.path.join(SCRIPTS, 'verify_citations.py'),
                 '--report', NOTE_FIXTURE],
                capture_output=True, text=True, timeout=120, cwd=tmp)
        self.assertEqual(r.returncode, 4, f'stdout tail: {r.stdout[-300:]!r}')
        self.assertEqual(r.stdout.count('no network: citations could not be checked'), 1)
        note_lines = [l for l in r.stdout.splitlines() if 'no network:' in l]
        self.assertTrue(note_lines[0].startswith('NOTE: '), note_lines[0])
        self.assertNotIn('FAIL:', r.stdout)
        self.assertNotIn('Traceback', r.stderr)

    @unittest.skipUnless(_unshare_works(), 'unshare -rn unavailable on this host')
    def test_verify_citations_no_network_run_from_any_cwd(self):
        # scripts run from any working directory (the review's "what
        # worked" list); the no-network path keeps that
        r = subprocess.run(
            ['unshare', '-rn', sys.executable,
             os.path.join(SCRIPTS, 'verify_citations.py'),
             '--report', NOTE_FIXTURE],
            capture_output=True, text=True, timeout=120, cwd=tempfile.gettempdir())
        self.assertEqual(r.returncode, 4)


class TestMockedNoNetwork(unittest.TestCase):
    """The same result through the mocked shapes measured under
    'unshare -rn' and the classic resolver-unreachable shape."""

    def test_enetunreach_every_attempt(self):
        code, out, err = run_main_mock(
            NOTE_FIXTURE, RaisingUrlopen(
                urllib.error.URLError(OSError(101, 'Network is unreachable'))))
        self.assertEqual(code, 4)
        self.assertEqual(out.count('no network: citations could not be checked'), 1)

    def test_dns_failure_every_attempt(self):
        code, out, err = run_main_mock(
            NOTE_FIXTURE, RaisingUrlopen(
                urllib.error.URLError(
                    socket.gaierror(-2, 'Name or service not known'))))
        self.assertEqual(code, 4)
        self.assertIn('NOTE: no network: citations could not be checked', out)


class TestNetworkErrorsModule(unittest.TestCase):
    """The one rule, its classifier, and the internal-module --help line."""

    def test_classifier_true_for_network_shapes(self):
        cases = [
            urllib.error.URLError(OSError(101, 'Network is unreachable')),
            urllib.error.URLError(OSError(errno.EHOSTUNREACH, 'No route to host')),
            urllib.error.URLError(socket.gaierror(-2, 'Name or service not known')),
            OSError(101, 'Network is unreachable'),
            socket.gaierror(-3, 'Temporary failure in name resolution'),
        ]
        for exc in cases:
            self.assertTrue(network_errors.is_network_error(exc), repr(exc))

    def test_classifier_false_for_real_answers_and_other_errors(self):
        cases = [
            urllib.error.HTTPError('https://x/', 404, 'Not Found', None, None),
            urllib.error.HTTPError('https://x/', 503, 'Unavail', None, None),
            TimeoutError(60, 'operation timed out'),
            OSError('weird'),
            ValueError('not an os error'),
            None,
            'not an exception',
        ]
        for exc in cases:
            self.assertFalse(network_errors.is_network_error(exc), repr(exc))

    def test_rule_needs_attempts_and_all_network(self):
        self.assertFalse(network_errors.no_network(0, 0))
        self.assertFalse(network_errors.no_network(1, 0))
        self.assertFalse(network_errors.no_network(2, 1))
        self.assertTrue(network_errors.no_network(1, 1))
        self.assertTrue(network_errors.no_network(3, 3))

    def test_note_is_one_e2_r10_line_and_exit_is_4(self):
        note = network_errors.NO_NETWORK_NOTE
        self.assertTrue(note.startswith('NOTE: '))
        self.assertNotIn('\n', note)
        self.assertIn('no network: citations could not be checked', note)
        self.assertEqual(network_errors.NO_NETWORK_EXIT, 4)

    def test_help_and_h_print_the_internal_module_line(self):
        expected = ('NOTE: network_errors.py is an internal module of '
                    'unjangled-research, not a user command; see SKILL.md '
                    'for the commands.\n')
        with tempfile.TemporaryDirectory(prefix='ur-nonet-help-') as tmp:
            for argv in (['--help'], ['-h']):
                r = subprocess.run(
                    [sys.executable, os.path.join(SCRIPTS, 'network_errors.py'), *argv],
                    capture_output=True, text=True, timeout=60, cwd=tmp)
                self.assertEqual(r.returncode, 0, argv)
                self.assertEqual(r.stdout, expected, argv)
                self.assertEqual(r.stderr, '', argv)

    def test_help_works_under_isolated_mode(self):
        expected = ('NOTE: network_errors.py is an internal module of '
                    'unjangled-research, not a user command; see SKILL.md '
                    'for the commands.\n')
        with tempfile.TemporaryDirectory(prefix='ur-nonet-I-') as tmp:
            r = subprocess.run(
                [sys.executable, '-I', os.path.join(SCRIPTS, 'network_errors.py'), '--help'],
                capture_output=True, text=True, timeout=60, cwd=tmp)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, expected)
        self.assertEqual(r.stderr, '')


# Source ids in the schema's shape (^[0-9a-f]{16}$) for the v2 fixture
# run: the gate refuses a row whose id is anything else at its read
# (epic 7 story 2).
V2_SID_ONE = '1111111111111111'
V2_SID_TWO = '2222222222222222'


class TestVerifyCitationsV2NoNetwork(unittest.TestCase):
    """Entry 3 (E2-R1): verify_citations_v2.py ends a no-network run with
    the same NOTE line and exit 4 (feefd28 exited 2), through the one
    rule in network_errors.py. All network mocked except the unshare run."""

    @staticmethod
    def make_v2_run(cited=True) -> str:
        """A run dir with two http sources, one genuine quote each, and a
        cited display-number map covering both."""
        import verify_citations_v2  # noqa: F401  (module under test)
        one, two = V2_SID_ONE, V2_SID_TWO
        tmpdir = tempfile.mkdtemp(prefix='ur-nonet-v2-')
        sources = [
            {'source_id': one, 'title': 'One Results',
             'raw_url': 'https://example.com/one'},
            {'source_id': two, 'title': 'Two Results',
             'raw_url': 'https://example.com/two'},
        ]
        evidence = [
            {'evidence_id': 'ev_v2_1', 'source_id': one,
             'quote': 'Genuine quoted text from the first page.',
             'evidence_type': 'direct_quote'},
            {'evidence_id': 'ev_v2_2', 'source_id': two,
             'quote': 'Genuine quoted text from the second page.',
             'evidence_type': 'direct_quote'},
        ]
        with open(os.path.join(tmpdir, 'sources.jsonl'), 'w') as f:
            for row in sources:
                f.write(json.dumps(row) + '\n')
        with open(os.path.join(tmpdir, 'evidence.jsonl'), 'w') as f:
            for row in evidence:
                f.write(json.dumps(row) + '\n')
        if cited:
            with open(os.path.join(tmpdir, 'display_numbers.json'), 'w') as f:
                json.dump({one: 1, two: 2}, f)
        return tmpdir

    def run_v2(self, fake, tmpdir, extra_args=None):
        import verify_citations_v2
        out, err = io.StringIO(), io.StringIO()
        argv = ['verify_citations_v2', '--dir', tmpdir, *(extra_args or [])]
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', fake), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    verify_citations_v2.main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue()

    def test_enetunreach_every_attempt_exits_4(self):
        tmpdir = self.make_v2_run()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        code, out, err = self.run_v2(RaisingUrlopen(
            urllib.error.URLError(OSError(101, 'Network is unreachable'))), tmpdir)
        self.assertEqual(code, 4)
        self.assertEqual(out.count('no network: citations could not be checked'), 1)
        self.assertNotIn('Traceback', err)

    def test_dns_failure_every_attempt_exits_4(self):
        tmpdir = self.make_v2_run()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        code, out, err = self.run_v2(RaisingUrlopen(
            urllib.error.URLError(
                socket.gaierror(-2, 'Name or service not known'))), tmpdir)
        self.assertEqual(code, 4)
        self.assertIn('NOTE: no network: citations could not be checked', out)

    def test_mixed_network_error_and_http_403_keeps_exit_2(self):
        # a mix of a network error and a real HTTP answer keeps today's
        # outcome: both sources unreachable -> exit 2, no NOTE
        tmpdir = self.make_v2_run()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)

        class MixedFake:
            def __init__(self):
                self.calls = []

            def __call__(self, req, timeout=None):
                url = req.full_url
                self.calls.append(url)
                if url.endswith('/one'):
                    raise urllib.error.URLError(
                        OSError(101, 'Network is unreachable'))
                raise urllib.error.HTTPError(url, 403, 'Forbidden', None, None)

        code, out, err = self.run_v2(MixedFake(), tmpdir)
        self.assertEqual(code, 2)
        self.assertNotIn('no network: citations could not be checked', out)
        self.assertNotIn('no network: citations could not be checked', err)

    def test_json_mode_keeps_stdout_pure_and_notes_stderr(self):
        tmpdir = self.make_v2_run()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        code, out, err = self.run_v2(RaisingUrlopen(
            urllib.error.URLError(OSError(101, 'Network is unreachable'))),
            tmpdir, extra_args=['--json'])
        self.assertEqual(code, 4)
        self.assertIn('no network: citations could not be checked', err)
        report = json.loads(out)
        self.assertTrue(report['no_network'])

    def test_no_map_under_no_network_prints_both_notes_and_exits_4(self):
        tmpdir = self.make_v2_run(cited=False)
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        code, out, err = self.run_v2(RaisingUrlopen(
            urllib.error.URLError(OSError(101, 'Network is unreachable'))), tmpdir)
        self.assertEqual(code, 4)
        self.assertEqual(out.count('no network: citations could not be checked'), 1)
        self.assertIn('renumber-report', out)

    @unittest.skipUnless(_unshare_works(), 'unshare -rn unavailable on this host')
    def test_verify_citations_v2_no_network_run(self):
        tmpdir = self.make_v2_run()
        try:
            r = subprocess.run(
                ['unshare', '-rn', sys.executable,
                 os.path.join(SCRIPTS, 'verify_citations_v2.py'),
                 '--dir', tmpdir],
                capture_output=True, text=True, timeout=120, cwd=tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        self.assertEqual(r.returncode, 4, f'stdout tail: {r.stdout[-300:]!r}')
        self.assertEqual(r.stdout.count('no network: citations could not be checked'), 1)
        note_lines = [l for l in r.stdout.splitlines() if 'no network:' in l]
        self.assertTrue(note_lines[0].startswith('NOTE: '), note_lines[0])
        self.assertNotIn('Traceback', r.stderr)


class TestNoteRenders(unittest.TestCase):
    """E2-R2: the report note is visible body text in the rendered HTML,
    and verify_html passes on the pair (the note is checked, not lost)."""

    def test_render_report_shows_note_and_verify_html_passes(self):
        with tempfile.TemporaryDirectory(prefix='ur-nonet-render-') as tmp:
            html_path = os.path.join(tmp, 'report.html')
            out, err = io.StringIO(), io.StringIO()
            old_argv, sys.argv = sys.argv, [
                'render_report', '--report', NOTE_FIXTURE, '--out', html_path]
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        render_report.main()
                        code = 0
                    except SystemExit as e:
                        code = e.code
            finally:
                sys.argv = old_argv
            self.assertEqual(code, 0, err.getvalue())
            with open(html_path, encoding='utf-8') as f:
                html = f.read()
            self.assertIn('Citations not checked:', html)
            self.assertIn('there was no network access when this report was '
                          'checked, so its sources and quotes were not verified.',
                          html)
            self.assertIn('rf-title-note', html)
            # and the completeness gate accepts the pair
            out2, err2 = io.StringIO(), io.StringIO()
            old_argv, sys.argv = sys.argv, [
                'verify_html', '--html', html_path, '--md', NOTE_FIXTURE]
            try:
                with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                    try:
                        verify_html.main()
                        code2 = 0
                    except SystemExit as e:
                        code2 = e.code
            finally:
                sys.argv = old_argv
            self.assertEqual(code2, 0, out2.getvalue())
            self.assertIn('PASS', out2.getvalue())

    def test_report_without_note_carries_no_note_markup_or_css(self):
        # the note's CSS rides only on reports that have a note, so every
        # report without one renders exactly as it did before (parity)
        import build_render_model
        clean = os.path.join(HERE, 'fixtures', 'clean_report.md')
        with open(clean, encoding='utf-8') as f:
            model = build_render_model.build_model(f.read())
        self.assertNotIn('title_note', model)
        html = render_report.render_report(model)
        self.assertNotIn('rf-title-note', html)

    def test_note_text_is_escaped(self):
        import build_render_model
        with open(NOTE_FIXTURE, encoding='utf-8') as f:
            text = f.read()
        text = text.replace(
            '> **Citations not checked:** there',
            '> **Citations not checked:** <script>alert(1)</script> A & B there', 1)
        model = build_render_model.build_model(text)
        html = render_report.render_report(model)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt; A &amp; B there', html)
        self.assertIn('<strong>Citations not checked:</strong>', html)


class TestQualityGatesDoc(unittest.TestCase):
    """E2-R2: step 11 and the retry paragraph tell the agent the exit-4
    steps with the fixed note text and qa_notes line."""

    @classmethod
    def setUpClass(cls):
        with open(DOC_PATH, encoding='utf-8') as f:
            cls.doc = f.read()

    def test_step11_documents_exit_4_and_the_agent_steps(self):
        self.assertIn('exit 4 = no network', self.doc)
        self.assertIn(E2_R2_NOTE_MD, self.doc)
        self.assertIn('citations not checked: no network', self.doc)
        self.assertIn('do not retry', self.doc.lower())

    def test_retry_paragraph_exempts_exit_4(self):
        import re as _re
        squashed = _re.sub(r'\s+', ' ', self.doc)
        self.assertIn('does not count toward the 3 cycles', squashed)
        self.assertIn('does not count toward the 3-retry rule', squashed)
        self.assertIn('does not send the chain back to step 1', squashed)


if __name__ == '__main__':
    unittest.main()
