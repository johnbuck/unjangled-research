#!/usr/bin/env python3
"""Offline tests for trace_citation.py (epic saved-sources, story 2.2,
E2-R3: the citation trace; epic 6 story 3, E6-R3: a damaged store line
is one ERROR naming the store file and its line).

No network: the trace reads local files only. Run directories live in
temp dirs; the entry-1-shaped fixture run's snapshot is written through
verify_citations_v2.write_snapshot, the same write path the gate ships.
The legacy run under tests/fixtures/trace_citation/legacy-run
substitutes for the real research/agent-web-access-legal-sources-
20261011 run, which is git-ignored and absent from a fresh worktree
(no display_numbers.json, no snapshots, pre-snapshot stores). Nothing
writes inside the repo.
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

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'scripts', 'trace_citation.py')
LEGACY_FIXTURE = os.path.join(HERE, 'fixtures', 'trace_citation',
                              'legacy-run')
PAGE_FIXTURE = os.path.join(HERE, 'fixtures', 'verify_citations_v2',
                            'example_page.html')

URL = 'https://example.com/results'
SID = 'a1b2c3d4e5f60718'
EID = 'b2c3d4e5f6071801'
GENUINE_QUOTE = ('Revenue & profit rose sharply in Q4, beating every '
                 'forecast on Wall Street.')

HEX_ID_RE = re.compile(r'[0-9a-f]{16}')

with open(PAGE_FIXTURE, encoding='utf-8') as _f:
    PAGE_HTML = _f.read()


def write_jsonl(path, rows):
    with open(path, 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')


def short_sha(sha):
    return sha[:12] + '…' if len(sha) > 12 else sha


# A store line that is valid JSON but not an object, and the JSON type
# the error names for it (E6-R3; the verifier test module's list).
DAMAGED_LINES = (
    ('"a string"', 'string'), ('42', 'number'), ('true', 'boolean'),
    ('[1, 2]', 'list'), ('null', 'null'),
)


def tree_state(d):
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
    """Runs trace_citation.main() in-process against temp run dirs."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
        import verify_citations_v2
        import trace_citation
        sys.modules.setdefault('verify_citations_v2', verify_citations_v2)
        sys.modules.setdefault('trace_citation', trace_citation)
        cls.verify = verify_citations_v2

    def run_main(self, run_dir, citation, extra_args=None):
        """Return (exit_code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        argv = ['trace_citation', '--dir', run_dir,
                '--citation', str(citation), *(extra_args or [])]
        old_argv, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    sys.modules['trace_citation'].main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue()

    def make_run(self, sources=None, evidence=None, display=None):
        """The entry-1-shaped fixture run: stores, an optional display
        map, no snapshot yet (write_snapshot adds one)."""
        if sources is None:
            sources = [{
                'source_id': SID, 'title': 'Example Results',
                'raw_url': URL, 'canonical_locator': URL,
                'source_type': 'web', 'metadata_status': 'unverified',
                'registered_at': '2026-11-30T09:14:02+00:00',
            }]
        if evidence is None:
            evidence = [{
                'evidence_id': EID, 'source_id': SID,
                'quote': GENUINE_QUOTE, 'evidence_type': 'direct_quote',
                'locator': '§2', 'captured_at': '2026-11-30T10:00:00+00:00',
            }]
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        write_jsonl(os.path.join(tmpdir, 'sources.jsonl'), sources)
        write_jsonl(os.path.join(tmpdir, 'evidence.jsonl'), evidence)
        if display is not None:
            with open(os.path.join(tmpdir, 'display_numbers.json'), 'w') as f:
                json.dump(display, f)
        return tmpdir

    def snapshot_run(self, text=None):
        """A run whose snapshot exists, written through the gate's own
        write path (one ledger row, one file)."""
        d = self.make_run(display={SID: 2})
        text = text if text is not None else self.verify.page_text(PAGE_HTML)
        row, err = self.verify.write_snapshot(d, SID, URL, text)
        self.assertIsNone(err)
        return d, row

    def read_ledger(self, d):
        with open(os.path.join(d, 'snapshots.jsonl')) as f:
            return [json.loads(l) for l in f if l.strip()]


class TestFullChain(MainHarness):
    """The trace prints the whole chain and ends at the snapshot."""

    def test_plain_chain_reaches_the_snapshot(self):
        d, row = self.snapshot_run()
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 0)
        self.assertIn(f'[2] Example Results ({URL})', out)
        self.assertIn('registered: 2026-11-30T09:14:02+00:00', out)
        self.assertIn('1 row(s) cite this source', out)
        self.assertIn('1. direct_quote (locator: §2)', out)
        self.assertIn(f'"{GENUINE_QUOTE}"', out)
        self.assertIn(f'snapshot: snapshots/{SID}.txt', out)
        self.assertIn(f"fetched: {row['fetched_at']}", out)
        self.assertIn(f"sha256: {short_sha(row['content_sha256'])}", out)
        self.assertNotIn('no snapshot saved', out + err)
        self.assertNotIn('no display_numbers.json', out + err)
        # a healthy saved copy raises no file note either
        self.assertNotIn('could not be read', out + err)
        self.assertNotIn('no longer matches', out + err)

    def test_json_keeps_ids_and_the_full_sha(self):
        d, row = self.snapshot_run()
        code, out, err = self.run_main(d, 2, ['--json'])
        self.assertEqual(code, 0)
        rep = json.loads(out)
        self.assertEqual(rep['display_map'], 'display_numbers.json')
        self.assertEqual(rep['citation'], 2)
        self.assertEqual(rep['source']['source_id'], SID)
        self.assertEqual(rep['source']['display_number'], 2)
        self.assertEqual(rep['source']['title'], 'Example Results')
        self.assertEqual(rep['source']['url'], URL)
        self.assertEqual(rep['evidence'][0]['evidence_id'], EID)
        self.assertEqual(rep['evidence'][0]['quote'], GENUINE_QUOTE)
        self.assertEqual(rep['evidence'][0]['locator'], '§2')
        self.assertEqual(rep['snapshot']['content_sha256'],
                         row['content_sha256'])
        self.assertEqual(rep['snapshot']['file'], f'snapshots/{SID}.txt')
        self.assertEqual(rep['snapshot']['fetched_at'], row['fetched_at'])

    def test_latest_ledger_row_wins(self):
        d, _ = self.snapshot_run()
        # a second fetch refreshes the file and appends a row: the
        # ledger's last row for the source is the newest record
        text2 = self.verify.page_text(PAGE_HTML) + \
            ' A second pass appended this line.'
        row2, err = self.verify.write_snapshot(d, SID, URL, text2)
        self.assertIsNone(err)
        self.assertEqual(len(self.read_ledger(d)), 2)
        first = self.read_ledger(d)[0]
        self.assertNotEqual(first['content_sha256'], row2['content_sha256'])
        code, out, _ = self.run_main(d, 2)
        self.assertEqual(code, 0)
        self.assertIn(f"fetched: {row2['fetched_at']}", out)
        self.assertIn(f"sha256: {short_sha(row2['content_sha256'])}", out)
        self.assertNotIn(short_sha(first['content_sha256']), out)

    def test_run_with_no_evidence_rows_for_the_source(self):
        d = self.make_run(evidence=[], display={SID: 2})
        code, out, _ = self.run_main(d, 2)
        self.assertEqual(code, 0)
        self.assertIn('no rows cite this source', out)


class TestLegacyRun(MainHarness):
    """A run with no display map and no snapshots (the substituted
    legacy Oct 11 run): registration order, live URL, note-only."""

    def legacy_run(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        shutil.copytree(LEGACY_FIXTURE, tmpdir, dirs_exist_ok=True)
        return tmpdir

    def test_ends_at_the_live_url_with_the_no_snapshot_note(self):
        d = self.legacy_run()
        code, out, err = self.run_main(d, 1)
        self.assertEqual(code, 0)
        self.assertIn('[1] Nosal v. United States, 676 F.3d 854 '
                      '(9th Cir. 2012)', out)
        self.assertIn('registered: 2026-10-11T14:02:37+00:00', out)
        self.assertIn('2 row(s) cite this source', out)
        self.assertIn('direct_quote (locator: § II.B)', out)
        self.assertIn('live URL: https://law.example.gov/opinions/'
                      'cfaa-nosal-2012', out)
        self.assertIn('NOTE: no snapshot saved (run predates snapshots)',
                      out)
        self.assertNotIn('snapshot: snapshots/', out)

    def test_registration_order_note_names_the_repair(self):
        d = self.legacy_run()
        code, out, _ = self.run_main(d, 1)
        self.assertEqual(code, 0)
        note_lines = [l for l in out.splitlines()
                      if l.startswith('NOTE:') and 'display_numbers.json' in l]
        self.assertEqual(len(note_lines), 1)
        self.assertIn('registration order', note_lines[0])
        self.assertIn('renumber-report', note_lines[0])

    def test_registration_order_numbers_follow_the_store(self):
        d = self.legacy_run()
        code, out, _ = self.run_main(d, 3)
        self.assertEqual(code, 0)
        self.assertIn('[3] Terms of service and automated access: '
                      'the hiQ round-up', out)

    def test_json_legacy_snapshot_is_null(self):
        d = self.legacy_run()
        code, out, err = self.run_main(d, 2, ['--json'])
        self.assertEqual(code, 0)
        rep = json.loads(out)
        self.assertIsNone(rep['snapshot'])
        self.assertEqual(rep['display_map'], 'registration order')
        self.assertEqual(rep['source']['title'],
                         'Computer Fraud and Abuse Act, 18 U.S.C. § 1030 '
                         '— scope memorandum')
        # notes moved to stderr so stdout stays pure JSON
        self.assertNotIn('NOTE:', out)
        self.assertIn('NOTE: no snapshot saved', err)

    def test_legacy_exit_code_matches_the_snapshot_exit_code(self):
        snap_d, _ = self.snapshot_run()
        legacy_d = self.legacy_run()
        snap_code, _, _ = self.run_main(snap_d, 2)
        legacy_code, _, _ = self.run_main(legacy_d, 1)
        self.assertEqual(snap_code, legacy_code)
        self.assertEqual(legacy_code, 0)


class TestBogusCitation(MainHarness):
    """A number that maps to no source is exit 1 naming the defect."""

    def test_number_with_no_source_exits_1(self):
        d = self.make_run(display={SID: 2})
        code, out, err = self.run_main(d, 7)
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        error_lines = [l for l in (out + err).splitlines()
                       if l.startswith('ERROR:')]
        self.assertEqual(len(error_lines), 1)
        self.assertIn('[7]', error_lines[0])
        self.assertIn('maps to no source', error_lines[0])

    def test_zero_is_not_a_citation(self):
        d = self.make_run(display={SID: 2})
        code, out, err = self.run_main(d, 0)
        self.assertEqual(code, 1)
        self.assertIn('[0]', out + err)

    def test_map_entry_for_an_unregistered_source_exits_1(self):
        d = self.make_run(display={SID: 2, 'deadbeefdeadbeef': 7})
        code, out, err = self.run_main(d, 7)
        self.assertEqual(code, 1)
        self.assertIn('not registered', out + err)

    def test_number_beyond_registration_order_exits_1(self):
        d = self.make_run()
        code, out, err = self.run_main(d, 5)
        self.assertEqual(code, 1)
        self.assertIn('maps to no source', out + err)


class TestPlainOutputHexIds(MainHarness):
    """Plain output identifies rows by number, title, URL and quote,
    never by a hex id; the snapshot file path (a location, not an
    identifier) and the shortened sha256 are the only hex allowed."""

    def test_plain_output_carries_no_hex_ids(self):
        d, _ = self.snapshot_run()
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 0)
        for line in (out + err).splitlines():
            if 'snapshots/' in line or line.lstrip().startswith('sha256:'):
                continue
            self.assertIsNone(HEX_ID_RE.search(line), line)
        # evidence ids never print at all; the source id appears only
        # inside the snapshot file path
        self.assertNotIn(EID, out + err)
        self.assertEqual((out + err).count(SID), 1)
        self.assertIn(f'snapshots/{SID}.txt', out)

    def test_plain_output_shortens_the_sha(self):
        d, row = self.snapshot_run()
        code, out, _ = self.run_main(d, 2)
        self.assertEqual(code, 0)
        sha_line = [l for l in out.splitlines()
                    if l.lstrip().startswith('sha256:')][0]
        self.assertNotIn(row['content_sha256'], sha_line)
        self.assertIn(short_sha(row['content_sha256']), sha_line)


class TestStoreErrors(MainHarness):
    """A store that is missing, unreadable or malformed is one ERROR
    line and exit 1, never a traceback."""

    def test_missing_sources_store(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        write_jsonl(os.path.join(d, 'evidence.jsonl'), [])
        code, out, err = self.run_main(d, 1)
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('ERROR: sources.jsonl is missing', out + err)

    def test_missing_evidence_store(self):
        d = self.make_run(evidence=None, display={SID: 2})
        os.remove(os.path.join(d, 'evidence.jsonl'))
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 1)
        self.assertIn('ERROR: evidence.jsonl is missing', out + err)

    def test_unreadable_sources_store(self):
        d = self.make_run(display={SID: 2})
        os.remove(os.path.join(d, 'sources.jsonl'))
        # a directory where the file belongs: reading it fails for
        # every user, so the store is unreadable, not missing
        os.mkdir(os.path.join(d, 'sources.jsonl'))
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('could not be read', out + err)

    def test_corrupt_display_map(self):
        d = self.make_run(display={SID: 2})
        with open(os.path.join(d, 'display_numbers.json'), 'w') as f:
            f.write('{not json')
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 1)
        self.assertIn('not a readable display-number map', out + err)

    def test_corrupt_snapshot_ledger(self):
        d, _ = self.snapshot_run()
        with open(os.path.join(d, 'snapshots.jsonl'), 'w') as f:
            f.write('not json at all\n')
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('snapshots.jsonl', out + err)
        self.assertIn('not valid JSON Lines', out + err)

    def test_ledger_row_whose_file_is_gone(self):
        d, row = self.snapshot_run()
        os.remove(os.path.join(d, 'snapshots', f'{SID}.txt'))
        code, out, err = self.run_main(d, 2)
        # the walk still ends at the ledger row's record, with the loss
        # reported, not hidden -- and not a failure
        self.assertEqual(code, 0)
        self.assertIn(f"snapshot: snapshots/{SID}.txt", out)
        self.assertIn(f"fetched: {row['fetched_at']}", out)
        self.assertIn('could not be read', out + err)

    def test_ledger_row_whose_file_changed(self):
        d, row = self.snapshot_run()
        # the file on disk no longer hashes to the row's sha256: the
        # mismatch is named, the row still prints, and it is not a
        # failure
        with open(os.path.join(d, 'snapshots', f'{SID}.txt'), 'w') as f:
            f.write('tampered after the ledger row was written')
        code, out, err = self.run_main(d, 2)
        self.assertEqual(code, 0)
        self.assertNotIn('Traceback', out + err)
        self.assertIn(f"snapshot: snapshots/{SID}.txt", out)
        self.assertIn(f"fetched: {row['fetched_at']}", out)
        self.assertIn('no longer matches', out + err)

    def test_ledger_row_whose_file_changed_json_keeps_the_row(self):
        d, row = self.snapshot_run()
        with open(os.path.join(d, 'snapshots', f'{SID}.txt'), 'w') as f:
            f.write('tampered after the ledger row was written')
        code, out, err = self.run_main(d, 2, ['--json'])
        self.assertEqual(code, 0)
        rep = json.loads(out)
        # the JSON body stays the ledger row -- the fetch-time record
        self.assertEqual(rep['snapshot']['content_sha256'],
                         row['content_sha256'])
        # the mismatch note rides stderr so stdout stays pure JSON
        self.assertIn('no longer matches', err)
        self.assertNotIn('NOTE:', out)


class TestDamagedStoreLines(MainHarness):
    """E6-R3: a store line that is valid JSON but not an object -- a
    string, a number, a boolean, an array or null -- is one ERROR line
    naming the store file and its 1-based line number, exit 1, with
    nothing written: plain mode prints it on stdout, under --json it
    goes to stderr and stdout holds no partial JSON. On 88502a2 the
    walker tracebacked with AttributeError. The read is
    jsonl_helpers.read_jsonl_objects, the one reader behind
    verify_citations_v2.py, backfill_snapshots.py, read_jsonl_guarded
    and library.py; the walker imports no fetch path, so nothing can
    be fetched either way."""

    STORES = ('sources.jsonl', 'evidence.jsonl', 'snapshots.jsonl')

    def damaged_run(self, store, damaged_line):
        """A run with a display map and a snapshot (so the walk reaches
        the ledger), the store rewritten as a blank line, its good row,
        then the damaged line: blank lines never shift the count, so it
        is line 3."""
        d, _row = self.snapshot_run()
        path = os.path.join(d, store)
        with open(path) as f:
            good = f.readline()
        with open(path, 'w') as f:
            f.write('\n' + good + damaged_line + '\n')
        return d

    def assert_one_error(self, d, store, json_mode, defect):
        """Run the walk for [2]; exit 1 with exactly one line, the ERROR,
        on the mode's note channel, naming the store path, 'line 3' and
        the defect; no Python wording; the run folder untouched."""
        before = tree_state(d)
        code, out, err = self.run_main(d, 2, ['--json'] if json_mode else [])
        self.assertEqual(code, 1)
        for channel in (out, err):
            self.assertNotIn('Traceback', channel)
            self.assertNotIn('AttributeError', channel)
            self.assertNotIn('TypeError', channel)
        lines = (out + err).strip().splitlines()
        self.assertEqual(len(lines), 1, out + err)
        line = lines[0]
        self.assertTrue(line.startswith('ERROR:'), line)
        self.assertIn(f'{os.path.join(d, store)} line 3 {defect}', line)
        self.assertIn('fix the file or re-create the run, then run '
                      'trace_citation again', line)
        if json_mode:
            self.assertEqual(out, '')
            self.assertIn('ERROR:', err)
        else:
            self.assertEqual(err, '')
            self.assertIn('ERROR:', out)
        self.assertEqual(tree_state(d), before)

    def test_non_object_line_is_one_error_naming_store_and_line(self):
        for store in self.STORES:
            for damaged, json_type in DAMAGED_LINES:
                for json_mode in (False, True):
                    with self.subTest(store=store, line=damaged,
                                      json=json_mode):
                        d = self.damaged_run(store, damaged)
                        self.assert_one_error(
                            d, store, json_mode,
                            f'is not a JSON object (it is a JSON {json_type})')

    def test_unparsable_line_keeps_its_wording_and_gains_its_number(self):
        for store in self.STORES:
            for json_mode in (False, True):
                with self.subTest(store=store, json=json_mode):
                    d = self.damaged_run(store, '{"source_id": "abc')
                    self.assert_one_error(
                        d, store, json_mode,
                        'is not valid JSON Lines (Unterminated string')

    def test_cli_damaged_ledger_is_one_error_line_and_exit_1(self):
        """The real subprocess, plain mode: one stdout line, quiet
        stderr."""
        d = self.damaged_run('snapshots.jsonl', '[]')
        r = subprocess.run(
            [sys.executable, SCRIPT, '--dir', d, '--citation', '2'],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, '')
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertIn(f'{os.path.join(d, "snapshots.jsonl")} line 3 is not '
                      'a JSON object (it is a JSON list)', lines[0])


class TestHelpAndUsage(unittest.TestCase):
    """The script's --help names the project and lists exit codes."""

    def test_help_documents_exit_codes(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        for code_line in ('0', '1', '2'):
            self.assertIn(code_line, result.stdout)
        self.assertIn('unjangled-research', result.stdout)

    def test_usage_shows_trace_citation(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('usage: trace_citation', result.stdout)


if __name__ == '__main__':
    unittest.main()
