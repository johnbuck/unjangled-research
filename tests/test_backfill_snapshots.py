#!/usr/bin/env python3
"""Offline tests for backfill_snapshots.py (epic saved-sources, story
2.3, E2-R4: on-request snapshots for legacy runs; epic 6 story 3,
E6-R3: a damaged store line is one ERROR naming the store file and its
line; epic 7 story 2, E7-R4: a source_id outside the schema's 16-hex
shape is named in one NOTE and skipped, never fetched).

No network: urllib.request.urlopen is replaced with canned responses
(the tests/test_verify_citations_v2.py seam, reused from that module).
Run directories live in temp dirs; the legacy run under
tests/fixtures/trace_citation/legacy-run substitutes for the real
research/agent-web-access-legal-sources-20261011 run, which is
git-ignored and absent from a fresh worktree. trace_citation runs are
also wrapped in the stub (its fake records zero calls: the walker
never fetches). Nothing writes inside the repo.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'scripts', 'backfill_snapshots.py')
LEGACY_FIXTURE = os.path.join(HERE, 'fixtures', 'trace_citation',
                              'legacy-run')

# The urlopen stub seam, the fake responses and the store-row helpers
# are the verifier test module's own (the story's named seam).
sys.path.insert(0, HERE)
import test_verify_citations_v2 as vc2  # noqa: E402

PAGE_HTML = vc2.PAGE_HTML
URL = vc2.URL
URL2 = 'https://example.com/other'
GENUINE_QUOTE = vc2.GENUINE_QUOTE

# The legacy fixture run's three sources (registration order 1, 2, 3).
L1 = 'https://law.example.gov/opinions/cfaa-nosal-2012'
L2 = 'https://law.example.gov/statutes/cfaa-section-1030'
L3 = 'https://law.example.gov/analyses/hiq-linkedin-tos'
SID1 = '3f5a9c1d2e4b6078'
SID2 = 'a07b8c9d1e2f3456'
SID3 = 'b9f8e7d6c5b4a321'


class MainHarness(unittest.TestCase):
    """Runs backfill_snapshots.main(), verify_citations_v2.main() and
    trace_citation.main() in-process against temp run dirs and the
    mocked urlopen."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
        import verify_citations_v2
        import backfill_snapshots
        import trace_citation
        sys.modules.setdefault('verify_citations_v2', verify_citations_v2)
        sys.modules.setdefault('backfill_snapshots', backfill_snapshots)
        sys.modules.setdefault('trace_citation', trace_citation)
        cls.verify = verify_citations_v2

    def run_backfill(self, run_dir, routes=None, fake=None,
                     extra_args=None):
        """Return (exit_code, parsed_json_or_stdout_dict); the fake is
        returned so tests can assert which URLs were fetched."""
        fake = fake if fake is not None else vc2.FakeUlopen(routes or {})
        out, err = io.StringIO(), io.StringIO()
        argv = ['backfill_snapshots', '--dir', run_dir,
                *(extra_args or [])]
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', fake), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    sys.modules['backfill_snapshots'].main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        stdout = out.getvalue()
        if stdout.strip().startswith('{'):
            # pure JSON on stdout (json.loads rejects extra data), so
            # the NOTE lines' stderr and the fake ride along as keys
            report = json.loads(stdout)
            report['_stdout'] = stdout
            report['_stderr'] = err.getvalue()
            report['_fake'] = fake
            return code, report
        return code, {'stdout': stdout, 'stderr': err.getvalue(),
                      'fake': fake}

    def run_gate(self, run_dir, routes):
        """Run verify_citations_v2.main() in-process (the 2.1 writer):
        the byte-for-byte parity reference."""
        fake = vc2.FakeUlopen(routes)
        out, err = io.StringIO(), io.StringIO()
        argv = ['verify_citations_v2', '--dir', run_dir, '--json']
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', fake), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    sys.modules['verify_citations_v2'].main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, json.loads(out.getvalue())

    def run_trace(self, run_dir, citation, extra_args=None):
        """Run trace_citation.main() in-process. The urlopen patch
        proves the walker never fetches (the fake's calls come back so
        each test can assert it stayed empty)."""
        fake = vc2.RaisingUlopen(self.network_error())
        out, err = io.StringIO(), io.StringIO()
        argv = ['trace_citation', '--dir', run_dir,
                '--citation', str(citation), *(extra_args or [])]
        old_argv, sys.argv = sys.argv, argv
        try:
            with unittest.mock.patch('urllib.request.urlopen', fake), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    sys.modules['trace_citation'].main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue(), fake

    def network_error(self):
        import socket
        return urllib.error.URLError(
            socket.gaierror(-2, 'Name or service not known'))

    def make_run(self, sources=None, evidence=None, display=None):
        """A 2.1-shaped fixture run: stores, an optional display map,
        no snapshots yet."""
        if sources is None:
            sources = [vc2.source_row()]
        if evidence is None:
            evidence = [vc2.quote_row('ev_ok_001', GENUINE_QUOTE)]
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        vc2.write_jsonl(os.path.join(tmpdir, 'sources.jsonl'), sources)
        vc2.write_jsonl(os.path.join(tmpdir, 'evidence.jsonl'), evidence)
        if display is not None:
            with open(os.path.join(tmpdir, 'display_numbers.json'),
                      'w') as f:
                json.dump(display, f)
        return tmpdir

    def legacy_run(self):
        """A copy of the substituted legacy Oct 11 run: no display map,
        no snapshots, pre-snapshot stores."""
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        shutil.copytree(LEGACY_FIXTURE, tmpdir, dirs_exist_ok=True)
        return tmpdir


class TestLegacyBackfill(MainHarness):
    """The story's acceptance: one backfill of a legacy run saves one
    snapshot and ledger row per reachable cited source in the 2.1
    format; the stores stay untouched; the trace then walks to the
    snapshot while an un-backfilled run keeps the note."""

    def test_saves_one_snapshot_and_row_per_reachable_cited_source(self):
        d = self.legacy_run()
        code, rep = self.run_backfill(d, {L1: (200, PAGE_HTML),
                                          L2: (200, PAGE_HTML),
                                          L3: (403, '')})
        self.assertEqual(code, 0)
        # every registered source was fetched (registration order)
        self.assertEqual(rep['fake'].calls, [L1, L2, L3])
        rows = vc2.read_snapshot_ledger(d)
        self.assertEqual(len(rows), 2)
        for row in rows:
            # the 2.1 row shape: exactly the six fields
            self.assertEqual(sorted(row),
                             ['content_sha256', 'fetched_at', 'file',
                              'source_id', 'status', 'url'])
            self.assertEqual(row['status'], 'ok')
            self.assertEqual(row['file'],
                             f"snapshots/{row['source_id']}.txt")
            path = os.path.join(d, row['file'])
            with open(path, 'rb') as f:
                # content_sha256 is over the file's exact bytes
                self.assertEqual(
                    row['content_sha256'],
                    hashlib.sha256(f.read()).hexdigest())
            # fetched_at is an ISO 8601 date-time
            self.assertIsInstance(datetime.fromisoformat(
                row['fetched_at']), datetime)
            # the saved copy is the page text after the gate's
            # normalisation
            with open(path, encoding='utf-8') as f:
                self.assertEqual(f.read(),
                                 self.verify.page_text(PAGE_HTML))
        self.assertTrue(os.path.isfile(
            os.path.join(d, 'snapshots', f'{SID1}.txt')))
        self.assertTrue(os.path.isfile(
            os.path.join(d, 'snapshots', f'{SID2}.txt')))
        # the unreachable source records no snapshot and is named
        self.assertFalse(os.path.exists(
            os.path.join(d, 'snapshots', f'{SID3}.txt')))
        out = rep['stdout']
        self.assertIn('hiQ round-up', out)
        self.assertIn(L3, out)
        self.assertIn('unreachable (HTTP 403)', out)
        self.assertIn('no snapshot saved', out)
        self.assertIn('--- 2 snapshots saved / 1 unreachable', out)

    def test_registration_order_note_names_the_repair(self):
        d = self.legacy_run()
        code, rep = self.run_backfill(d, {L1: (403, ''),
                                          L2: (403, ''), L3: (403, '')})
        self.assertEqual(code, 2)
        note_lines = [l for l in rep['stdout'].splitlines()
                      if l.startswith('NOTE:') and 'display_numbers.json' in l]
        self.assertEqual(len(note_lines), 1)
        self.assertIn('every registered source was fetched', note_lines[0])
        self.assertIn('renumber-report', note_lines[0])

    def test_stores_are_untouched_by_a_backfill(self):
        d = self.legacy_run()
        with open(os.path.join(d, 'sources.jsonl'), 'rb') as f:
            sources_before = f.read()
        with open(os.path.join(d, 'evidence.jsonl'), 'rb') as f:
            evidence_before = f.read()
        code, _ = self.run_backfill(d, {L1: (200, PAGE_HTML),
                                        L2: (200, PAGE_HTML),
                                        L3: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        with open(os.path.join(d, 'sources.jsonl'), 'rb') as f:
            self.assertEqual(f.read(), sources_before)
        with open(os.path.join(d, 'evidence.jsonl'), 'rb') as f:
            self.assertEqual(f.read(), evidence_before)

    def test_trace_walks_to_the_snapshot_after_backfill(self):
        d = self.legacy_run()
        code, _ = self.run_backfill(d, {L1: (200, PAGE_HTML),
                                        L2: (403, ''), L3: (403, '')})
        # one source saved, two unreachable: the backfill itself is a
        # success (exit 0), the unreachable split is in the output
        self.assertEqual(code, 0)
        code, out, err, fake = self.run_trace(d, 1)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertIn(f'snapshot: snapshots/{SID1}.txt', out)
        self.assertIn('fetched: ', out)
        self.assertIn('sha256: ', out)
        self.assertNotIn('no snapshot saved', out + err)
        # the unreachable source kept nothing saved: its trace keeps
        # the note-only ending
        code, out, err, fake = self.run_trace(d, 3)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertIn('no snapshot saved', out)

    def test_un_backfilled_run_keeps_the_note_only_trace(self):
        d = self.legacy_run()
        code, out, err, fake = self.run_trace(d, 1)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertIn(f'live URL: {L1}', out)
        self.assertIn('NOTE: no snapshot saved (run predates snapshots)',
                      out)
        self.assertNotIn('snapshot: snapshots/', out)
        # nothing was backfilled into it
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))


class TestParityWithGateRun(MainHarness):
    """A backfilled snapshot is what a live gate run would have saved:
    same fetch, same page_text() normalisation, same ledger row."""

    def test_backfill_saves_what_the_gate_saves(self):
        gate_dir = self.make_run()
        backfill_dir = self.make_run()
        code, _ = self.run_gate(gate_dir, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        code, _ = self.run_backfill(backfill_dir, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        gate_snap = os.path.join(gate_dir, 'snapshots', f'{vc2.SID}.txt')
        backfill_snap = os.path.join(backfill_dir, 'snapshots',
                                     f'{vc2.SID}.txt')
        with open(gate_snap, 'rb') as f:
            gate_bytes = f.read()
        with open(backfill_snap, 'rb') as f:
            backfill_bytes = f.read()
        # byte-for-byte the same saved copy
        self.assertEqual(backfill_bytes, gate_bytes)
        gate_row = vc2.read_snapshot_ledger(gate_dir)[0]
        backfill_row = vc2.read_snapshot_ledger(backfill_dir)[0]
        # the same ledger row (only the fetch timestamp can differ)
        self.assertEqual(sorted(backfill_row), sorted(gate_row))
        for key in gate_row:
            if key != 'fetched_at':
                self.assertEqual(backfill_row[key], gate_row[key], key)


class TestSkipAndIdempotency(MainHarness):
    """A source that already has a snapshot is skipped by default (a
    ledger row AND a readable file), so re-runs are idempotent;
    --refresh re-fetches, refreshing the file and appending a row."""

    def test_second_run_fetches_nothing_and_writes_nothing(self):
        d = self.make_run()
        code, _ = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        with open(os.path.join(d, 'snapshots.jsonl'), 'rb') as f:
            ledger_before = f.read()
        with open(os.path.join(d, 'snapshots', f'{vc2.SID}.txt'),
                  'rb') as f:
            file_before = f.read()
        code, rep = self.run_backfill(d, {})
        self.assertEqual(code, 0)
        # idempotent: no fetch, no new row, no file change
        self.assertEqual(rep['fake'].calls, [])
        with open(os.path.join(d, 'snapshots.jsonl'), 'rb') as f:
            self.assertEqual(f.read(), ledger_before)
        with open(os.path.join(d, 'snapshots', f'{vc2.SID}.txt'),
                  'rb') as f:
            self.assertEqual(f.read(), file_before)
        self.assertIn('already has a snapshot — skipped', rep['stdout'])
        self.assertIn('1 skipped (already snapshotted)', rep['stdout'])
        self.assertIn('--- 0 snapshots saved', rep['stdout'])

    def test_refresh_refetches_refreshes_file_and_appends_row(self):
        d = self.make_run()
        code, _ = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        first_rows = vc2.read_snapshot_ledger(d)
        changed = PAGE_HTML + \
            '<p>A later edit appended this paragraph.</p>'
        code, rep = self.run_backfill(d, {URL: (200, changed)},
                                      extra_args=['--refresh'])
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [URL])
        rows = vc2.read_snapshot_ledger(d)
        # the ledger is append-only: the first row is untouched, a new
        # row lands, and one file holds the re-fetched text
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], first_rows[0])
        with open(os.path.join(d, 'snapshots', f'{vc2.SID}.txt'),
                  encoding='utf-8') as f:
            self.assertEqual(f.read(), self.verify.page_text(changed))

    def test_row_without_file_is_refetched(self):
        # a half-written state: the ledger row exists, its file does
        # not -- the source does not count as snapshotted, and the
        # re-fetch repairs the file
        d = self.make_run()
        code, _ = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        os.remove(os.path.join(d, 'snapshots', f'{vc2.SID}.txt'))
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [URL])
        self.assertTrue(os.path.isfile(
            os.path.join(d, 'snapshots', f'{vc2.SID}.txt')))
        self.assertEqual(len(vc2.read_snapshot_ledger(d)), 2)

    def test_file_without_row_is_refetched(self):
        # the other half-written state: the file exists, no ledger row
        # names it -- the trace could not walk to it, so it re-fetches
        d = self.make_run()
        code, _ = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        os.remove(os.path.join(d, 'snapshots.jsonl'))
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [URL])
        self.assertEqual(len(vc2.read_snapshot_ledger(d)), 1)

    def test_unreachable_sources_are_retried_on_re_runs(self):
        # a source with no snapshot is never skipped: a re-run retries
        # it (and stays idempotent in outcome -- nothing is written)
        d = self.make_run()
        code, _ = self.run_backfill(d, {URL: (403, '')})
        self.assertEqual(code, 2)
        code, rep = self.run_backfill(d, {URL: (403, '')})
        self.assertEqual(code, 2)
        self.assertEqual(rep['fake'].calls, [URL])
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))


class TestUnreachableAndNoNetwork(MainHarness):
    """Unreachable and non-http sources record no snapshot and are
    named; every-unreachable is exit 2; all-network-failure is the
    shared exit 4."""

    def test_all_unreachable_exits_2_and_names_every_source(self):
        d = self.legacy_run()
        code, rep = self.run_backfill(d, {L1: (403, ''),
                                          L2: (500, ''),
                                          L3: (403, '')})
        self.assertEqual(code, 2)
        out = rep['stdout']
        for title in ('Nosal', 'Computer Fraud and Abuse Act',
                      'hiQ round-up'):
            self.assertIn(title, out)
        self.assertIn('unreachable (HTTP 403)', out)
        self.assertIn('unreachable (HTTP 500)', out)
        self.assertIn('3 unreachable', out)
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_no_network_exits_4_with_the_shared_note(self):
        d = self.make_run()
        fake = vc2.RaisingUlopen(self.network_error())
        code, rep = self.run_backfill(d, {}, fake=fake)
        self.assertEqual(code, 4)
        self.assertIn('no network: citations could not be checked',
                      rep['stdout'])
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_mixed_http_and_network_failures_exit_2_not_4(self):
        sid2 = 'a1b2c3d4e5f60718'
        d = self.make_run(
            sources=[vc2.source_row(), vc2.source_row(sid2, URL2)])
        fake = vc2.RaisingUlopen(
            self.network_error(),
            routes={URL: urllib.error.HTTPError(
                URL, 403, 'canned error', None, None)})
        code, rep = self.run_backfill(d, {}, fake=fake)
        # one 403 and one DNS failure: not every attempt was a network
        # error, so the no-network exit does not fire
        self.assertEqual(code, 2)
        self.assertNotIn('no network: citations could not be checked',
                         rep['stdout'])
        self.assertIn('unreachable (HTTP 403)', rep['stdout'])

    def test_snapshot_write_failure_is_a_note_not_a_failure(self):
        d = self.make_run()
        # a file where the snapshots dir belongs: the write path cannot
        # create the directory, deterministically, for any user
        open(os.path.join(d, 'snapshots'), 'w').close()
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        self.assertIn('snapshot could not be saved', rep['stdout'])
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_non_http_source_is_named_and_not_fetched(self):
        d = self.make_run(
            sources=[vc2.source_row(url='doi:10.1234/example')])
        code, rep = self.run_backfill(d, {})
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [])
        self.assertIn('skipped (non-http locator)', rep['stdout'])
        self.assertIn('1 skipped (non-http)', rep['stdout'])
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))
        self.assertFalse(
            os.path.exists(os.path.join(d, 'snapshots.jsonl')))

    def test_source_without_an_id_is_named_and_not_fetched(self):
        # the snapshot's file name is the source id: nothing can be
        # saved without one, so nothing is fetched
        d = self.make_run(
            sources=[{'title': 'No Id Source', 'raw_url': URL}])
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [])
        self.assertIn('has no source_id', rep['stdout'])
        self.assertFalse(os.path.exists(os.path.join(d, 'snapshots')))


class TestDisplayMapRun(MainHarness):
    """With display_numbers.json the fetch set is the cited set; an
    uncited registered source is not fetched and cannot fail the run."""

    def test_map_limits_the_fetch_set(self):
        sid1 = 'a1b2c3d4e5f60718'
        sid2 = 'ffff90abcdef0123'
        d = self.make_run(
            sources=[vc2.source_row(sid1, URL),
                     vc2.source_row(sid2, URL2)],
            display={sid1: 1})
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML),
                                          URL2: (200, PAGE_HTML)})
        self.assertEqual(code, 0)
        self.assertEqual(rep['fake'].calls, [URL])
        self.assertTrue(os.path.isfile(
            os.path.join(d, 'snapshots', f'{sid1}.txt')))
        self.assertFalse(os.path.exists(
            os.path.join(d, 'snapshots', f'{sid2}.txt')))
        # plain output labels by display number, title and URL
        self.assertIn('[1] Example Results', rep['stdout'])
        self.assertIn('uncited — not fetched', rep['stdout'])
        self.assertIn('1 uncited (not fetched)', rep['stdout'])

    def test_map_names_unregistered_source_exits_1_before_any_fetch(self):
        d = self.make_run(display={vc2.SID: 1,
                                   'deadbeefdeadbeef': 7})
        fake = vc2.FakeUlopen({URL: (200, PAGE_HTML)})
        code, rep = self.run_backfill(d, {}, fake=fake)
        # a broken numbering is repaired before any fetch: the fetch
        # set itself is unreliable
        self.assertEqual(code, 1)
        self.assertEqual(fake.calls, [])
        error_lines = [l for l in rep['stdout'].splitlines()
                       if l.startswith('ERROR:')]
        self.assertEqual(len(error_lines), 1)
        self.assertIn('[7]', error_lines[0])
        self.assertIn('not registered', error_lines[0])


class TestStoreErrors(MainHarness):
    """A run store that is missing, unreadable or malformed is one
    ERROR line and exit 1, never a traceback; nothing is fetched."""

    def test_corrupt_map_exits_1_before_any_fetch(self):
        d = self.make_run()
        with open(os.path.join(d, 'display_numbers.json'), 'w') as f:
            f.write('{not json')
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', rep['stdout'] + rep['stderr'])
        self.assertIn('not a readable display-number map',
                      rep['stdout'])
        self.assertEqual(rep['fake'].calls, [])

    def test_corrupt_ledger_exits_1_before_any_fetch(self):
        d = self.make_run()
        with open(os.path.join(d, 'snapshots.jsonl'), 'w') as f:
            f.write('not json at all\n')
        code, rep = self.run_backfill(d, {URL: (200, PAGE_HTML)})
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', rep['stdout'] + rep['stderr'])
        self.assertIn('snapshots.jsonl', rep['stdout'])
        self.assertIn('not valid JSON Lines', rep['stdout'])
        self.assertEqual(rep['fake'].calls, [])


class TestDamagedStoreLines(MainHarness):
    """E6-R3: a store line that is valid JSON but not an object -- a
    string, a number, a boolean, an array or null -- is one ERROR line
    naming the store file and its 1-based line number, exit 1, before
    any fetch and with nothing written: plain mode prints it on stdout,
    under --json it goes to stderr and stdout holds no partial JSON. On
    88502a2 the script tracebacked with AttributeError. The backfill
    reads sources.jsonl and snapshots.jsonl (never evidence.jsonl);
    the read is jsonl_helpers.read_jsonl_objects, the one reader behind
    verify_citations_v2.py, trace_citation.py, read_jsonl_guarded and
    library.py."""

    STORES = ('sources.jsonl', 'snapshots.jsonl')

    def damaged_run(self, store, damaged_line):
        """A 2.1-shaped run with a display map (so the no-map NOTE stays
        quiet and the ERROR is the run's only line) and a ledger (so
        both stores exist), the store rewritten as a blank line, its
        good row, then the damaged line: blank lines never shift the
        count, so it is line 3."""
        d = self.make_run(display={vc2.SID: 1})
        path = os.path.join(d, store)
        if store == 'snapshots.jsonl':
            _row, err = self.verify.write_snapshot(
                d, vc2.SID, URL, self.verify.page_text(PAGE_HTML))
            self.assertIsNone(err)
        with open(path) as f:
            good = f.readline()
        with open(path, 'w') as f:
            f.write('\n' + good + damaged_line + '\n')
        return d

    def assert_one_error(self, d, store, json_mode, defect):
        """exit 1 with exactly one line, the ERROR, on the mode's note
        channel, naming the store path, 'line 3' and the defect; no
        Python wording; no fetch; the run folder untouched."""
        before = vc2.tree_state(d)
        fake = vc2.RaisingUlopen(vc2.NO_FETCH)
        code, rep = self.run_backfill(
            d, fake=fake, extra_args=['--json'] if json_mode else [])
        out, err = rep['stdout'], rep['stderr']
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
                      'backfill_snapshots again', line)
        if json_mode:
            self.assertEqual(out, '')
            self.assertIn('ERROR:', err)
        else:
            self.assertEqual(err, '')
            self.assertIn('ERROR:', out)
        self.assertEqual(fake.calls, [])
        self.assertEqual(vc2.tree_state(d), before)

    def test_non_object_line_is_one_error_naming_store_and_line(self):
        for store in self.STORES:
            for damaged, json_type in vc2.DAMAGED_LINES:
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


class TestUnsafeSourceId(MainHarness):
    """Epic 7 story 2 (E7-R4): a sources.jsonl row whose source_id is not
    in the schema's 16-hex shape is named in one NOTE and skipped -- the
    gate refuses the row, the backfill explains -- with no fetch and
    nothing saved, at the exit code a row without source_id has (exit
    0: every outcome is in the output). On aa36a6e the row was fetched
    and its snapshot written under the id, outside snapshots/ for a
    path-shaped one."""

    NOTE = ('has a source_id that is not a 16-hex id — no snapshot can '
            'be named for it; skipped, not fetched')

    def test_unsafe_id_is_named_and_skipped(self):
        for bad_id, why in vc2.UNSAFE_IDS:
            # an absolute path is never given a page to save: on the old
            # write path that would have opened a real file outside the
            # run folder, so this case proves only that nothing is fetched
            absolute = bad_id.startswith('/')
            for json_mode in (False, True):
                with self.subTest(id=bad_id, why=why, json=json_mode):
                    d = self.make_run(sources=[vc2.source_row(bad_id, URL)])
                    before = vc2.tree_state(d)
                    fake = (vc2.RaisingUlopen(vc2.NO_FETCH) if absolute
                            else vc2.FakeUlopen({URL: (200, PAGE_HTML)}))
                    code, rep = self.run_backfill(
                        d, fake=fake,
                        extra_args=['--json'] if json_mode else [])
                    self.assertEqual(code, 0)
                    self.assertEqual(fake.calls, [])
                    self.assertEqual(vc2.tree_state(d), before)
                    self.assertFalse(
                        os.path.exists(os.path.join(d, 'snapshots')))
                    self.assertFalse(
                        os.path.exists(os.path.join(d, 'snapshots.jsonl')))
                    out, err = rep.get('stdout', rep.get('_stdout')), \
                        rep.get('stderr', rep.get('_stderr'))
                    note = out + err
                    for channel in (out, err):
                        self.assertNotIn('Traceback', channel)
                        self.assertNotIn('AttributeError', channel)
                    self.assertNotIn('ERROR:', note)
                    # one NOTE, naming the source by title and URL
                    note_lines = [l for l in note.splitlines()
                                  if l.startswith('NOTE:')
                                  and 'not a 16-hex id' in l]
                    self.assertEqual(len(note_lines), 1, note)
                    self.assertIn(f'NOTE: Example Results ({URL}) {self.NOTE}',
                                  note_lines[0])
                    if json_mode:
                        # stdout stays pure JSON and names the row
                        self.assertNotIn('NOTE:', out)
                        report = json.loads(out)
                        self.assertEqual(report['snapshots_saved'], 0)
                        self.assertEqual(report['detail'], [{
                            'source_id': bad_id, 'url': URL,
                            'status': 'skipped (source_id is not a 16-hex '
                                      'id)'}])
                    else:
                        self.assertEqual(err, '')
                        self.assertIn('--- 0 snapshots saved', out)

    def test_exit_code_is_the_no_source_id_rows(self):
        """A row without source_id is skipped at exit 0 today; an unsafe
        id is the same outcome for the backfill."""
        no_id = self.make_run(sources=[{'title': 'No Id Source',
                                        'raw_url': URL}])
        code_no_id, _ = self.run_backfill(no_id, {URL: (200, PAGE_HTML)})
        unsafe = self.make_run(sources=[vc2.source_row('../escape', URL)])
        code_unsafe, _ = self.run_backfill(unsafe, {URL: (200, PAGE_HTML)})
        self.assertEqual(code_unsafe, code_no_id)
        self.assertEqual(code_unsafe, 0)
        self.assertEqual(os.listdir(unsafe), ['evidence.jsonl',
                                              'sources.jsonl'])

    def test_cited_and_uncited_unsafe_rows_are_both_never_fetched(self):
        # with a map, an uncited unsafe row is "uncited — not fetched"
        # (the map's rule comes first) and a cited one is named by the
        # id rule; neither reaches the fetch
        d = self.make_run(
            sources=[vc2.source_row('../escape', URL),
                     vc2.source_row('/etc/passwd', URL2)],
            display={'../escape': 1})
        fake = vc2.FakeUlopen({URL: (200, PAGE_HTML), URL2: (200, PAGE_HTML)})
        code, rep = self.run_backfill(d, fake=fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(rep['stdout'].count('not a 16-hex id'), 1)
        self.assertIn('uncited — not fetched', rep['stdout'])
        self.assertEqual(os.listdir(d).count('snapshots'), 0)
        self.assertFalse(os.path.exists(os.path.join(d, 'escape.txt')))

    def test_help_names_the_rule(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('not a 16-hex id', result.stdout)


class TestOutputShape(MainHarness):
    """Plain output carries no hex ids; --json keeps them and stays
    pure on stdout."""

    def test_plain_output_carries_no_hex_ids(self):
        d = self.legacy_run()
        code, rep = self.run_backfill(d, {L1: (200, PAGE_HTML),
                                          L2: (200, PAGE_HTML),
                                          L3: (403, '')})
        self.assertEqual(code, 0)
        self.assertIsNone(vc2.HEX_ID_RE.search(rep['stdout']),
                          rep['stdout'])
        self.assertIsNone(vc2.HEX_ID_RE.search(rep['stderr']),
                          rep['stderr'])

    def test_json_counts_detail_and_pure_stdout(self):
        d = self.legacy_run()
        code, rep = self.run_backfill(d, {L1: (200, PAGE_HTML),
                                          L2: (200, PAGE_HTML),
                                          L3: (403, '')},
                                      extra_args=['--json'])
        self.assertEqual(code, 0)
        self.assertEqual(rep['cited'], 3)
        self.assertEqual(rep['snapshots_saved'], 2)
        self.assertEqual(rep['unreachable'], 1)
        saved_rows = [r for r in rep['detail'] if r['status'] == 'saved']
        self.assertEqual(len(saved_rows), 2)
        self.assertEqual(saved_rows[0]['source_id'], SID1)
        self.assertEqual(saved_rows[0]['file'],
                         f'snapshots/{SID1}.txt')
        # NOTE lines ride stderr so stdout stays pure JSON
        self.assertNotIn('NOTE:', rep['_stdout'])
        self.assertIn('unreachable', rep['_stderr'])


class TestDocTruth(unittest.TestCase):
    """SKILL.md's script list and references/citations.md state the
    default retry rule: a source with no snapshot is retried on a
    re-run without --refresh. Without it, "re-runs change nothing"
    reads as "only --refresh retries anything", and an operator
    retrying a previously unreachable source needlessly refreshes
    every snapshot."""

    def _backfill_line(self, rel):
        root = os.path.abspath(os.path.join(HERE, '..'))
        with open(os.path.join(root, rel), encoding='utf-8') as f:
            hits = [l for l in f.read().splitlines()
                    if 'backfill_snapshots.py' in l]
        self.assertEqual(len(hits), 1, rel)
        return hits[0]

    def test_skill_script_list_states_the_retry(self):
        line = self._backfill_line('SKILL.md')
        self.assertIn('change nothing for it', line)
        self.assertIn('is retried', line)
        self.assertIn('--refresh', line)

    def test_citations_reference_states_the_retry(self):
        line = self._backfill_line('references/citations.md')
        self.assertIn('change nothing for it', line)
        self.assertIn('is retried', line)
        self.assertIn('--refresh', line)


class TestStoreErrorsCLI(unittest.TestCase):
    """The CLI path: a run dir without usable stores is one ERROR line
    and exit 1, not a traceback (no fetch is possible from these
    states, so no network is touched)."""

    def _run_cli(self, tmpdir):
        return subprocess.run(
            [sys.executable, SCRIPT, '--dir', tmpdir],
            capture_output=True, text=True, timeout=120,
        )

    def test_missing_sources_store_is_one_error_line(self):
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

    def test_corrupt_sources_store_exits_1(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        with open(os.path.join(tmpdir, 'sources.jsonl'), 'w') as f:
            f.write('not json at all\n')
        with open(os.path.join(tmpdir, 'evidence.jsonl'), 'w') as f:
            f.write('')
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('Traceback', r.stdout + r.stderr)
        self.assertIn('not valid JSON Lines', r.stdout)

    def test_damaged_sources_line_is_one_error_line_naming_the_line(self):
        # E6-R3: a line that is valid JSON but not an object is the
        # same one ERROR line and exit 1, naming the file and the line.
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        with open(os.path.join(tmpdir, 'sources.jsonl'), 'w') as f:
            f.write('\n' + json.dumps(vc2.source_row()) + '\nfalse\n')
        with open(os.path.join(tmpdir, 'evidence.jsonl'), 'w') as f:
            f.write('')
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, '')
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertIn(f'{os.path.join(tmpdir, "sources.jsonl")} line 3 is '
                      'not a JSON object (it is a JSON boolean)', lines[0])
        self.assertNotIn('Traceback', r.stdout + r.stderr)

    def test_empty_sources_exits_1(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        open(os.path.join(tmpdir, 'sources.jsonl'), 'w').close()
        open(os.path.join(tmpdir, 'evidence.jsonl'), 'w').close()
        r = self._run_cli(tmpdir)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('Traceback', r.stdout + r.stderr)
        self.assertIn('no sources to backfill: nothing was fetched',
                      r.stderr)
        self.assertNotIn('ERROR:', r.stdout + r.stderr)


class TestHelpAndUsage(unittest.TestCase):
    """The script's --help names the project and lists exit codes."""

    def test_help_documents_exit_codes(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        for code_line in ('0', '1', '2', '4'):
            self.assertIn(code_line, result.stdout)
        self.assertIn('no network', result.stdout)
        self.assertIn('unjangled-research', result.stdout)

    def test_usage_shows_backfill_snapshots(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('usage: backfill_snapshots', result.stdout)

    def test_help_lists_the_refresh_flag(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('--refresh', result.stdout)


if __name__ == '__main__':
    unittest.main()
