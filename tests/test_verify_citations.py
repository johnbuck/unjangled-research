#!/usr/bin/env python3
"""Offline tests for verify_citations.py (E1-R4, F7; E2-R1 no-network;
backlog bug 6: a non-http locator is not checked).

No network: urllib.request.urlopen is replaced with canned routes (DOI
JSON metadata and URL HEAD responses alike) or raising fakes (the
no-network cases), and time.sleep is neutralised. Reports are read from
tests/fixtures/verify_citations/; nothing writes inside the repo. Run:
python3 tests/test_verify_citations.py
"""

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'scripts'))
FIXDIR = os.path.join(os.path.dirname(__file__), 'fixtures', 'verify_citations')
SOURCES_DIR = os.path.join(os.path.dirname(__file__), 'fixtures',
                           'sources_heading')

sys.path.insert(0, SCRIPTS)
import verify_citations  # noqa: E402


def doi_body(title: str, year: int) -> bytes:
    return json.dumps({
        'title': title,
        'issued': {'date-parts': [[year]]},
        'author': [{'family': 'Mesa', 'given': 'Ana'}],
        'container-title': 'Journal of Coastal Dynamics',
    }).encode('utf-8')


ROUTES = {
    'https://doi.org/10.48550/genuine-alpha': (
        200, doi_body('Field Measurements of Coastal Erosion Rates', 2021)),
    'https://doi.org/10.48550/genuine-beta': (
        200, doi_body('Longitudinal Survey of Urban Heat Island Effects', 2019)),
    'https://doi.org/10.48550/genuine-gamma': (
        200, doi_body('Experimental Analysis of Soil Permeability Gradients', 2020)),
    'https://doi.org/10.48550/wrong-paper': (
        200, doi_body('Fiscal Policy Responses in Eastern Europe', 2021)),
    'https://doi.org/10.48550/missing-one': (404, b''),
    'https://doi.org/10.48550/missing-two': (404, b''),
    'https://example.org/web-finding': (200, b''),
}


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


class FakeUrlopen:
    """url -> (status, body); status >= 400 raises HTTPError; unknown url 404."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append(url)
        status, body = self.routes.get(url, (404, b''))
        if status >= 400:
            raise urllib.error.HTTPError(url, status, 'canned error', None, None)
        return FakeResponse(body, status)


class MainHarness(unittest.TestCase):
    """Runs verify_citations.main() in-process against a mocked urlopen."""

    def run_main(self, fixture: str, extra_args=(), fake=None) -> tuple:
        report = os.path.join(FIXDIR, fixture)
        urlopen = fake if fake is not None else FakeUrlopen(ROUTES)
        out, err = io.StringIO(), io.StringIO()
        argv = ['verify_citations', '--report', report, *extra_args]
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', urlopen), \
                    unittest.mock.patch('time.sleep', lambda s: None), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    verify_citations.main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue()


class TestEntryFormsAndSectionEnd(MainHarness):
    """Every E1-R1 entry form parses; only '## ' ends the section."""

    def test_dash_star_and_plain_entries_with_subsection_inside_parse_fully(self):
        code, out = self.run_main('entry_forms_report.md')
        self.assertEqual(code, 0)
        self.assertIn('Found 3 citations', out)
        self.assertIn('DOI Verified: 3/3', out)
        self.assertIn('CITATION VERIFICATION PASSED', out)

    def test_sources_alias_heading_is_a_bibliography(self):
        code, out = self.run_main('sources_heading_report.md')
        self.assertEqual(code, 0)
        self.assertIn('Found 1 citations', out)
        self.assertIn('CITATION VERIFICATION PASSED', out)


class TestDefaultFailsOnBadResults(MainHarness):
    """No flags: suspicious or under-half-verified runs exit non-zero."""

    def test_fabricated_citation_exits_nonzero_with_no_flags(self):
        code, out = self.run_main('fabricated_report.md')
        self.assertEqual(code, 1)
        self.assertIn('Title mismatch', out)
        self.assertIn('FAIL: Suspicious citations detected', out)

    def test_under_half_verified_exits_nonzero(self):
        code, out = self.run_main('under_half_report.md')
        self.assertEqual(code, 1)
        self.assertIn('FAIL: Less than 50% of citations verified (1/3)', out)

    def test_entry_with_no_doi_or_url_is_suspicious(self):
        code, out = self.run_main('no_verification_report.md')
        self.assertEqual(code, 1)
        self.assertIn('No DOI or URL', out)
        self.assertIn('FAIL: Suspicious citations detected', out)


FILE_LOCATOR = 'file_locator_report.md'
FILE_URL = 'file:///run/probe_log.md'
DOC_PATH = os.path.join(SCRIPTS, '..', 'reference', 'quality-gates.md')


def _two_file_entries_report(tmp: str) -> str:
    """One verified web entry beside two file:// entries (recent years,
    the shape that made them suspicious before the fix)."""
    path = os.path.join(tmp, 'report.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(
            '# Brief\n\n## Analysis\n\n'
            'One web finding and two of the run\'s own files [1] [2] [3].\n'
            '\n## Bibliography\n\n'
            '[1] Fontaine, L. (2020). "Standalone Web Finding About Seasonal '
            'Migration". https://example.org/web-finding\n'
            '[2] Operator (2025). "Probe Log of Endpoint Requests". Homelab '
            'notes. file:///run/probe_log.md\n'
            '[3] Operator (2026). "Harvest Log of Thread Requests". Homelab '
            'notes. file:///run/harvest_log.md\n')
    return path


class TestNonHttpLocator(MainHarness):
    """Backlog bug 6: an entry whose only locator is not http(s) -- a
    local file:// path -- is not checked, the way verify_citations_v2.py
    skips the same source. On ec3ab97 the first checker called it
    suspicious ("Recent year (2026) with no verification method", "No DOI
    or URL - cannot verify") and failed the run at chain step 11, so a
    report that cites its own run artifact could not be delivered."""

    def test_file_entry_is_not_checked_and_never_suspicious(self):
        fake = FakeUrlopen(ROUTES)
        code, out = self.run_main(FILE_LOCATOR, fake=fake)
        self.assertEqual(code, 0, out)
        self.assertIn('Found 3 citations', out)
        self.assertIn('Suspicious: 0/3', out)
        self.assertIn('Unverified: 0/3', out)
        self.assertIn('Not checked: 1/3', out)
        self.assertIn('NOT CHECKED CITATIONS', out)
        self.assertIn(f'[3] Non-http locator, not checked: {FILE_URL}', out)
        self.assertNotIn('No DOI or URL', out)
        self.assertNotIn('no verification method', out)
        self.assertNotIn('FAIL:', out)
        self.assertIn('CITATION VERIFICATION PASSED', out)
        # nothing is fetched for it: only the two web entries were tried
        self.assertEqual(len(fake.calls), 2, fake.calls)
        self.assertFalse(any('file://' in url for url in fake.calls), fake.calls)

    def test_file_entries_sit_outside_the_half_verified_share_and_strict(self):
        """One verified web entry beside two file entries passes: the
        share is over the checkable entries (1 of 1), and --strict, which
        fails an entry verified by neither DOI nor URL, does not fail a
        not-checked one."""
        with tempfile.TemporaryDirectory(prefix='ur-vc-') as tmp:
            report = _two_file_entries_report(tmp)
            for extra in ((), ('--strict',)):
                with self.subTest(args=extra):
                    code, out = self.run_main(report, list(extra))
                    self.assertEqual(code, 0, out)
                    self.assertIn('Not checked: 2/3', out)
                    self.assertIn('Suspicious: 0/3', out)
                    self.assertNotIn('Less than 50%', out)
                    self.assertNotIn('STRICT MODE', out)
                    self.assertIn('CITATION VERIFICATION PASSED', out)

    def test_no_network_run_with_a_file_entry_exits_4(self):
        """Every web entry fails with a network error: the run is the
        no-network result (exit 4, deliver marked "citations not
        checked"), not a failure on the file entry."""
        fake = RaisingUrlopen(
            urllib.error.URLError(OSError(101, 'Network is unreachable')))
        code, out = self.run_main(FILE_LOCATOR, fake=fake)
        self.assertEqual(code, 4, out)
        self.assertEqual(out.count('no network: citations could not be checked'), 1)
        self.assertNotIn('FAIL:', out)

    def test_file_entry_flagged_by_an_offline_rule_stays_suspicious(self):
        """The locator never makes an entry suspicious; a title an
        offline rule flags still does, on a file:// entry as on any
        other."""
        with open(os.path.join(FIXDIR, FILE_LOCATOR), encoding='utf-8') as f:
            text = f.read()
        text = text.replace('"Probe Log of Endpoint Requests"',
                            '"Placeholder TBD example"', 1)
        self.assertIn('Placeholder TBD example', text)
        with tempfile.TemporaryDirectory(prefix='ur-vc-') as tmp:
            path = os.path.join(tmp, 'report.md')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
            code, out = self.run_main(path)
        self.assertEqual(code, 1)
        self.assertIn('Suspicious: 1/3', out)
        self.assertIn('Not checked: 0/3', out)
        self.assertIn('Placeholder text in title', out)
        self.assertIn('FAIL: Suspicious citations detected', out)

    def test_help_and_doc_state_the_not_checked_outcome(self):
        """The command's --help and reference/quality-gates.md say what a
        non-http locator means for this gate."""
        help_text = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, 'verify_citations.py'),
             '--help'], capture_output=True, text=True).stdout
        self.assertIn('not checked', ' '.join(help_text.split()))
        with open(DOC_PATH, encoding='utf-8') as f:
            squashed = ' '.join(f.read().split())
        for phrase in ('never suspicious, never counted unverified',
                       'skips the same source the same way'):
            self.assertTrue(phrase in squashed,
                            f'reference/quality-gates.md does not say '
                            f'{phrase!r} (step 11, the not-checked entry)')


class TestStrict(MainHarness):
    """--strict additionally demands every entry verified by DOI or URL."""

    def test_default_tolerates_unverified_when_half_met(self):
        code, out = self.run_main('strict_unverified_report.md')
        self.assertEqual(code, 0)
        self.assertIn('CITATION VERIFICATION PASSED', out)

    def test_strict_fails_unverified_entry(self):
        code, out = self.run_main('strict_unverified_report.md', ['--strict'])
        self.assertEqual(code, 1)
        self.assertIn('STRICT MODE: Unverified citations found', out)

    def test_strict_passes_when_all_verified_by_doi_or_url(self):
        code, out = self.run_main('url_verified_report.md', ['--strict'])
        self.assertEqual(code, 0)
        self.assertIn('URL Verified: 1/2', out)
        self.assertIn('CITATION VERIFICATION PASSED', out)


class TestNoBibliography(MainHarness):
    """A report without a bibliography fails loudly, naming '## Sources'
    (E3-R2, entry 3.10); a near-miss heading gets the shared rename
    message before any network call."""

    def test_body_only_report_exits_nonzero(self):
        code, out = self.run_main('no_bibliography_report.md')
        self.assertEqual(code, 1)
        self.assertIn('ERROR: no "## Sources" section found', out)
        self.assertIn('add one (the legacy "## Bibliography" is still '
                      'accepted)', out)
        error_lines = [l for l in out.splitlines() if l.startswith('ERROR: ')]
        self.assertEqual(len(error_lines), 1, out)

    def test_misnamed_heading_fails_with_the_rename_message_no_network(self):
        # E3-R2 (entry 3.10): '## References' / '## Works Cited' reports
        # exit 1 with the one shared rename message as their single ERROR
        # line, before any network call (feefd28/056109a printed
        # 'No Bibliography section found' with no rename guidance).
        fake = FakeUrlopen({})
        for fixture in ('quick_brief_references.md',
                        'quick_brief_works_cited.md'):
            with self.subTest(fixture=fixture):
                path = os.path.join(SOURCES_DIR, fixture)
                code, out = self.run_main(path, fake=fake)
                self.assertEqual(code, 1)
                error_lines = [l for l in out.splitlines()
                               if l.startswith('ERROR: ')]
                self.assertEqual(len(error_lines), 1, out)
                heading = ('## References' if 'references' in fixture
                           else '## Works Cited')
                self.assertEqual(
                    error_lines[0],
                    f'ERROR: the bibliography heading "{heading}" is not '
                    'recognised; rename it to "## Sources" '
                    '("## Bibliography" is still accepted for older '
                    'reports)')
        self.assertEqual(fake.calls, [])

    def test_sources_heading_without_entries_names_the_entry_form(self):
        # a '## Sources' heading with no '[N]' lines: one ERROR line
        # saying what is missing and what an entry looks like
        body = ('# Brief\n\n## Summary\n\nOk [1].\n\n## Sources\n\n'
                '(no entries yet)\n')
        fake = FakeUrlopen({})
        with tempfile.TemporaryDirectory(prefix='ur-vc-') as tmp:
            path = os.path.join(tmp, 'report.md')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(body)
            code, out = self.run_main(path, fake=fake)
        self.assertEqual(code, 1)
        error_lines = [l for l in out.splitlines() if l.startswith('ERROR: ')]
        self.assertEqual(len(error_lines), 1, out)
        self.assertIn('no "[N]" entries under "## Sources"', error_lines[0])
        self.assertEqual(fake.calls, [])


class RaisingUrlopen:
    """urlopen replacement: every call raises exc."""

    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    def __call__(self, req, timeout=None):
        self.calls += 1
        raise self.exc


class MixedUrlopen:
    """urlopen replacement: URLs containing a real-HTTP marker raise
    HTTPError 404 (a genuine answer), everything else raises the
    network exception."""

    def __init__(self, exc, http_marker='example.org'):
        self.exc = exc
        self.http_marker = http_marker
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append(url)
        if self.http_marker in url:
            raise urllib.error.HTTPError(url, 404, 'canned error', None, None)
        raise self.exc


class TestNoNetwork(MainHarness):
    """E2-R1: every attempt a network error ends the run with the NOTE
    line and exit 4; a mix of network errors and real HTTP answers keeps
    today's exit-1 outcome."""

    def test_all_enetunreach_exits_4_with_one_note(self):
        fake = RaisingUrlopen(urllib.error.URLError(OSError(101, 'Network is unreachable')))
        code, out = self.run_main('no_network_note_report.md', fake=fake)
        self.assertEqual(code, 4)
        self.assertEqual(out.count('no network: citations could not be checked'), 1)
        note_lines = [l for l in out.splitlines() if 'no network:' in l]
        self.assertTrue(note_lines[0].startswith('NOTE: '), note_lines[0])
        self.assertNotIn('FAIL:', out)
        self.assertEqual(fake.calls, 3)

    def test_all_dns_failures_exit_4(self):
        fake = RaisingUrlopen(
            urllib.error.URLError(socket.gaierror(-2, 'Name or service not known')))
        code, out = self.run_main('no_network_note_report.md', fake=fake)
        self.assertEqual(code, 4)
        self.assertIn('NOTE: no network: citations could not be checked', out)
        self.assertNotIn('FAIL:', out)

    def test_note_line_is_the_fixed_epic_text(self):
        fake = RaisingUrlopen(urllib.error.URLError(OSError(101, 'Network is unreachable')))
        code, out = self.run_main('no_network_note_report.md', fake=fake)
        self.assertEqual(
            'NOTE: no network: citations could not be checked. Deliver the '
            'report marked "citations not checked" (reference/quality-gates.md) '
            'and tell the user; do not retry.',
            [l for l in out.splitlines() if l.startswith('NOTE: ')][0])

    def test_mixed_dns_error_and_http_404_keeps_exit_1(self):
        fake = MixedUrlopen(
            urllib.error.URLError(socket.gaierror(-2, 'Name or service not known')))
        code, out = self.run_main('url_verified_report.md', fake=fake)
        self.assertEqual(code, 1)
        self.assertIn('FAIL: Less than 50% of citations verified (0/2)', out)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_all_real_http_404s_keep_exit_1(self):
        # every attempt got a real HTTP answer: the rule must not fire
        fake = RaisingUrlopen(urllib.error.HTTPError(
            'https://example.org/x', 404, 'canned error', None, None))
        code, out = self.run_main('no_network_note_report.md', fake=fake)
        self.assertEqual(code, 1)
        self.assertIn('FAIL: Less than 50% of citations verified (0/3)', out)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_offline_suspicious_entry_keeps_exit_1_without_network(self):
        # a citation the offline checks flag (future year, placeholder
        # title) is a defect with or without a network: it must not be
        # reported as "no network" and delivered unretried
        src = os.path.join(FIXDIR, 'no_network_note_report.md')
        with open(src, encoding='utf-8') as f:
            text = f.read()
        text = text.replace(
            '[3] Alpha Analytics (2024). "Retention pace in classroom practice".',
            '[3] Alpha Analytics (2099). "Placeholder TBD example".', 1)
        self.assertIn('(2099)', text)
        fake = RaisingUrlopen(urllib.error.URLError(OSError(101, 'Network is unreachable')))
        with tempfile.TemporaryDirectory(prefix='ur-vc-') as tmp:
            path = os.path.join(tmp, 'report.md')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
            code, out = self.run_main(path, fake=fake)
        self.assertEqual(code, 1)
        self.assertIn('FAIL: Suspicious citations detected', out)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_entry_without_doi_or_url_keeps_exit_1_without_network(self):
        src = os.path.join(FIXDIR, 'no_network_note_report.md')
        with open(src, encoding='utf-8') as f:
            text = f.read()
        text = text.replace(
            '"Retention pace in classroom practice". https://example.com/alpha',
            '"Retention pace in classroom practice".', 1)
        self.assertNotIn('example.com/alpha', text)
        fake = RaisingUrlopen(urllib.error.URLError(OSError(101, 'Network is unreachable')))
        with tempfile.TemporaryDirectory(prefix='ur-vc-') as tmp:
            path = os.path.join(tmp, 'report.md')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
            code, out = self.run_main(path, fake=fake)
        self.assertEqual(code, 1)
        self.assertIn('FAIL: Suspicious citations detected', out)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_timeouts_are_not_no_network(self):
        # a timeout is a slow network, not a missing one: exit 1 as today
        fake = RaisingUrlopen(urllib.error.URLError(socket.timeout('timed out')))
        code, out = self.run_main('no_network_note_report.md', fake=fake)
        self.assertEqual(code, 1)
        self.assertNotIn('no network: citations could not be checked', out)

    def test_partial_network_keeps_pass_fail_logic(self):
        # some calls answer, the rest fail with network errors: the rule
        # cannot fire, and the ordinary 50% decision applies
        enet = urllib.error.URLError(OSError(101, 'Network is unreachable'))
        for ok_markers, want in ((('gamma',), 1), (('gamma', 'beta'), 0)):
            def route(req, timeout=None, ok_markers=ok_markers):
                if any(m in req.full_url for m in ok_markers):
                    return FakeResponse(b'', 200)
                raise enet
            code, out = self.run_main('no_network_note_report.md', fake=route)
            self.assertEqual(code, want, out[-400:])
            self.assertNotIn('no network: citations could not be checked', out)

    def test_no_attempts_cannot_fire_the_rule(self):
        # no DOI and no URL anywhere: nothing to check, today's outcome
        code, out = self.run_main('no_verification_report.md')
        self.assertEqual(code, 1)
        self.assertNotIn('no network: citations could not be checked', out)


if __name__ == '__main__':
    unittest.main()
