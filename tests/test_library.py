#!/usr/bin/env python3
"""Offline tests for library.py (epic run-library, story 3.1, E3-R1 and
E3-R2: the run index and the topic find).

No network: the library scans local folders only. Runs roots live in
temp dirs built with tempfile. The Oct 11 legacy run is rebuilt here as
a same-shaped replica (version 1.0.0 manifest without intake, 24
sources.jsonl rows, the report beside the stores) because the real
research/agent-web-access-legal-sources-20261011 run is git-ignored and
absent from a fresh worktree -- the same substitution
test_trace_citation.py makes. Default-runs-root tests point
XDG_CONFIG_HOME at a temp dir so the real saved choice never leaks in.
Nothing writes inside the repo.

Story 3.2 adds the index-permission tests: umask for a new index (and
for find's rebuild and --out), the existing mode kept on rewrite —
mkstemp's 0600 must not reach the vault, an NFS share other machines
and agent personas read. Its review also put the query into find's
plain line (date, query, report path — the Phase 1 consult presents the
lines as-is), with the exact-line tests updated to match.

Epic 6 story 3 (E6-R3) routes both store reads through
jsonl_helpers.read_jsonl_objects, the one line-numbered reader, so a
damaged sources.jsonl line is a NOTE naming the file, its line number
and the JSON type, and a damaged index line an ERROR naming the line.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, '..', 'scripts')
SCRIPT = os.path.join(SCRIPTS, 'library.py')

LEGACY_NAME = 'agent-web-access-legal-sources-20261011'
LEGACY_QUERY = ('What tools and access paths let homelab research agents '
                'reliably retrieve legal cases and other bot-walled web '
                'content, and how should that access be exposed to the '
                'agents?')
LEGACY_REPORT = 'agent-web-access-legal-sources.md'

# A store line that is valid JSON but not an object, and the JSON type
# the report names for it (E6-R3; the verifier test module's list).
DAMAGED_LINES = (
    ('"a string"', 'string'), ('42', 'number'), ('true', 'boolean'),
    ('[1, 2]', 'list'), ('null', 'null'),
)

sys.path.insert(0, SCRIPTS)
import library  # noqa: E402


def write_jsonl(path, rows):
    with open(path, 'w', encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')


def source_row(n):
    return {'source_id': 'sid%04d000000001' % n,
            'title': 'Source %d' % n,
            'raw_url': 'https://example.com/src/%d' % n,
            'registered_at': '2026-10-11T14:02:37+00:00'}


class MainHarness(unittest.TestCase):
    """Runs library.main() in-process against temp runs roots."""

    @classmethod
    def setUpClass(cls):
        sys.modules.setdefault('library', library)

    def run_main(self, argv):
        """(exit_code, stdout, stderr) for one library.py invocation;
        argparse usage errors exit 2 through SystemExit, so that is
        captured too."""
        out, err = io.StringIO(), io.StringIO()
        old_argv, sys.argv = sys.argv, ['library'] + argv
        try:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    code = sys.modules['library'].main()
                except SystemExit as exc:
                    code = exc.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue()

    def temp_root(self):
        root = tempfile.mkdtemp(prefix='ur-lib-root-')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root

    def make_run(self, root, name, query, *, mode='standard', fmt=None,
                 intake=None, report='report.md', sources=3,
                 version='3.0.0', snapshots=False):
        """One run folder: manifest + sources.jsonl + report file."""
        run_dir = Path(root) / name
        run_dir.mkdir(parents=True)
        manifest = {'version': version, 'query': query, 'mode': mode}
        if fmt is not None:
            manifest['format'] = fmt
        manifest['started_at'] = '2026-11-30T09:00:00+00:00'
        manifest['finished_at'] = None
        manifest['artifact_paths'] = {
            'sources': 'sources.jsonl', 'evidence': 'evidence.jsonl',
            'claims': 'claims.jsonl', 'report': report,
        }
        if intake is not None:
            manifest['intake'] = intake
        with open(run_dir / 'run_manifest.json', 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2)
            f.write('\n')
        write_jsonl(run_dir / 'sources.jsonl',
                    [source_row(n) for n in range(1, sources + 1)])
        if report is not None:
            with open(run_dir / report, 'w', encoding='utf-8') as f:
                f.write('# %s\n' % query)
        if snapshots:
            write_jsonl(run_dir / 'snapshots.jsonl', [
                {'source_id': 'sid0001000000001',
                 'url': 'https://example.com/src/1',
                 'fetched_at': '2026-11-30T10:00:00+00:00',
                 'status': 'saved', 'content_sha256': '0' * 64,
                 'file': 'snapshots/sid0001000000001.txt'}])
        return run_dir

    def make_legacy_run(self, root, name=LEGACY_NAME, sources=24):
        """The Oct 11 run's shape: a 1.0.0 manifest with no intake, the
        report named after the topic, the stores beside it."""
        return self.make_run(
            root, name, LEGACY_QUERY, mode='deep', fmt=None, intake=None,
            report=LEGACY_REPORT, sources=sources, version='1.0.0')

    def read_rows(self, path):
        with open(path, encoding='utf-8') as f:
            return [json.loads(line) for line in f if line.strip()]

    def index(self, root, out=None):
        argv = ['index', '--root', root]
        if out is not None:
            argv += ['--out', out]
        return self.run_main(argv)

    @contextlib.contextmanager
    def xdg_temp(self):
        """A temp XDG_CONFIG_HOME so the saved output location under
        test is this test's alone, never the real one."""
        xdg = tempfile.mkdtemp(prefix='ur-lib-xdg-')
        self.addCleanup(shutil.rmtree, xdg, ignore_errors=True)
        old = os.environ.get('XDG_CONFIG_HOME')
        os.environ['XDG_CONFIG_HOME'] = xdg
        try:
            yield xdg
        finally:
            if old is None:
                os.environ.pop('XDG_CONFIG_HOME', None)
            else:
                os.environ['XDG_CONFIG_HOME'] = old

    def save_config(self, xdg, vault):
        config_dir = Path(xdg) / 'unjangled-research'
        config_dir.mkdir(parents=True, exist_ok=True)
        with open(config_dir / 'config.json', 'w', encoding='utf-8') as f:
            json.dump({'obsidian_vault': vault}, f)


class TestIndex(MainHarness):
    """index writes one row per run folder and skips the rest."""

    def test_legacy_oct11_run_row(self):
        root = self.temp_root()
        self.make_legacy_run(root)
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        rows = self.read_rows(os.path.join(root, 'library.jsonl'))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        # row paths are relative to the runs root: the index travels
        # with the vault, whose mount point differs per machine
        self.assertEqual(row['dir'], LEGACY_NAME)
        self.assertEqual(row['date'], '20261011')
        self.assertEqual(row['query'], LEGACY_QUERY)
        self.assertIsNone(row['format'])
        self.assertEqual(row['mode'], 'deep')
        self.assertEqual(row['sources_count'], 24)
        self.assertEqual(row['report_path'],
                         os.path.join(LEGACY_NAME, LEGACY_REPORT))
        self.assertTrue(row['report_exists'])
        self.assertFalse(row['snapshots'])
        self.assertTrue(row['legacy'])
        self.assertIn('--- 1 runs indexed -> ', out)
        self.assertIn('library.jsonl', out)

    def test_modern_run_row(self):
        root = self.temp_root()
        self.make_run(root, 'Postgres_vs_Supabase_20261130',
                      'PostgreSQL vs Supabase for analytics workloads',
                      fmt='comparison',
                      intake={'format': 'comparison', 'mode': 'standard',
                              'outputs': ['markdown_report'],
                              'theme': 'neutral',
                              'contested_posture': 'describe',
                              'answered_by': 'user',
                              'defaults_accepted': False},
                      sources=5, snapshots=True)
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        row = self.read_rows(os.path.join(root, 'library.jsonl'))[0]
        self.assertEqual(row['format'], 'comparison')
        self.assertFalse(row['legacy'])
        self.assertTrue(row['snapshots'])
        self.assertEqual(row['sources_count'], 5)
        self.assertEqual(row['date'], '20261130')
        self.assertTrue(row['report_exists'])

    def test_two_runs_indexed_and_non_run_folder_skipped(self):
        root = self.temp_root()
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        self.make_run(root, 'run_b_20261130', 'beta topic words')
        not_a_run = Path(root) / 'just_notes'
        not_a_run.mkdir()
        (not_a_run / 'README.md').write_text('notes, not a run\n',
                                             encoding='utf-8')
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        rows = self.read_rows(os.path.join(root, 'library.jsonl'))
        self.assertEqual(sorted(r['dir'].split(os.sep)[-1] for r in rows),
                         ['run_a_20261101', 'run_b_20261130'])
        self.assertNotIn('just_notes', out + err)
        self.assertIn('--- 2 runs indexed -> ', out)
        # rows are written newest first
        self.assertEqual([r['date'] for r in rows],
                         ['20261130', '20261101'])

    def test_rebuild_not_merge(self):
        root = self.temp_root()
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        self.index(root)
        first = Path(root, 'library.jsonl').read_text(encoding='utf-8')
        self.index(root)
        second = Path(root, 'library.jsonl').read_text(encoding='utf-8')
        self.assertEqual(first, second)

    def test_out_override_leaves_default_absent(self):
        root = self.temp_root()
        out = os.path.join(self.temp_root(), 'elsewhere', 'library.jsonl')
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        code, out_text, err = self.index(root, out=out)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isfile(out))
        self.assertFalse(os.path.exists(os.path.join(root, 'library.jsonl')))
        self.assertIn(out, out_text)

    def test_empty_root_indexes_zero_runs(self):
        root = self.temp_root()
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertIn('--- 0 runs indexed -> ', out)
        self.assertEqual(self.read_rows(os.path.join(root, 'library.jsonl')),
                         [])

    def test_root_not_a_directory_exits_1(self):
        code, out, err = self.run_main(
            ['index', '--root', os.path.join(self.temp_root(), 'nope')])
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('ERROR: runs root', err)
        self.assertIn('not an existing directory', err)


class TestIndexPermissions(MainHarness):
    """The index is written with normal file permissions: what a plain
    open() gives a newly created file (0o666 & ~umask), and the mode an
    existing index already had on rewrite -- mkstemp's 0600 must not
    reach the vault, an NFS share other machines and agent personas
    read."""

    def umask_mode(self):
        mask = os.umask(0)
        os.umask(mask)
        return 0o666 & ~mask

    def index_mode(self, path):
        return os.stat(path).st_mode & 0o777

    def test_new_index_gets_umask_permissions(self):
        root = self.temp_root()
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.index_mode(os.path.join(root, 'library.jsonl')),
            self.umask_mode())

    def test_new_out_index_gets_umask_permissions(self):
        root = self.temp_root()
        out = os.path.join(self.temp_root(), 'elsewhere', 'library.jsonl')
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        code, out_text, err = self.index(root, out=out)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.index_mode(out), self.umask_mode())

    def test_rewritten_index_keeps_its_existing_mode(self):
        root = self.temp_root()
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        index_path = os.path.join(root, 'library.jsonl')
        self.index(root)
        os.chmod(index_path, 0o640)
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.index_mode(index_path), 0o640)

    def test_find_rebuild_writes_umask_permissions(self):
        root = self.temp_root()
        self.make_run(root, 'run_a_20261101', 'alpha topic words')
        code, out, err = self.run_main(
            ['find', '--topic', 'alpha topic', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.index_mode(os.path.join(root, 'library.jsonl')),
            self.umask_mode())


class TestSkippedFolders(MainHarness):
    """Malformed or partial run folders are one NOTE and a skip, never a
    traceback -- including the line that is valid JSON but not an
    object, which the older read_store copies crash on."""

    def scanned_root_with_bad_folder(self, maker):
        root = self.temp_root()
        self.make_run(root, 'good_run_20261101', 'good topic words')
        maker(Path(root) / 'bad_run_20261101')
        return root

    def assert_bad_folder_skipped(self, root, needle):
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        notes = [line for line in (out + err).splitlines()
                 if line.startswith('NOTE:')]
        self.assertEqual(len(notes), 1, notes)
        self.assertIn('bad_run_20261101', notes[0])
        self.assertIn('skipped', notes[0])
        self.assertIn(needle, notes[0])
        rows = self.read_rows(os.path.join(root, 'library.jsonl'))
        self.assertEqual([r['dir'].split(os.sep)[-1] for r in rows],
                         ['good_run_20261101'])

    def test_manifest_not_json(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'sources.jsonl').write_text('{}\n', encoding='utf-8')
            (bad / 'run_manifest.json').write_text('{not json',
                                                   encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(root, 'could not be read or parsed')

    def test_manifest_not_an_object(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'sources.jsonl').write_text('{}\n', encoding='utf-8')
            (bad / 'run_manifest.json').write_text('[1, 2]\n',
                                                   encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(root, 'not a JSON object')

    def test_sources_line_valid_json_not_an_object(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'run_manifest.json').write_text(
                '{"query": "q", "mode": "standard"}\n', encoding='utf-8')
            (bad / 'sources.jsonl').write_text(
                '{"source_id": "a"}\n42\n', encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(
            root, 'not a JSON object')

    def test_damaged_sources_line_note_names_the_line_and_type(self):
        # E6-R3: the NOTE names the line -- a blank line, a good row,
        # then the damaged line, so blank lines never shift the count --
        # and the JSON type the line holds, for every non-object shape.
        for damaged, json_type in DAMAGED_LINES:
            def maker(bad, damaged=damaged):
                bad.mkdir()
                (bad / 'run_manifest.json').write_text(
                    '{"query": "q", "mode": "standard"}\n', encoding='utf-8')
                (bad / 'sources.jsonl').write_text(
                    '\n{"source_id": "a"}\n' + damaged + '\n', encoding='utf-8')
            with self.subTest(line=damaged):
                root = self.scanned_root_with_bad_folder(maker)
                self.assert_bad_folder_skipped(
                    root, 'sources.jsonl could not be read or parsed (line 3 '
                          'is not a JSON object (it is a JSON %s))' % json_type)

    def test_unparsable_sources_line_note_names_its_line(self):
        # E6-R3: today's "could not be read or parsed" NOTE keeps its
        # wording and gains the line number.
        def maker(bad):
            bad.mkdir()
            (bad / 'run_manifest.json').write_text(
                '{"query": "q", "mode": "standard"}\n', encoding='utf-8')
            (bad / 'sources.jsonl').write_text(
                '{"source_id": "a"}\n\n{"oops\n', encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(
            root, 'sources.jsonl could not be read or parsed (line 3 is '
                  'not valid JSON Lines (Unterminated string')

    def test_sources_not_json(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'run_manifest.json').write_text(
                '{"query": "q", "mode": "standard"}\n', encoding='utf-8')
            (bad / 'sources.jsonl').write_text('not json at all\n',
                                               encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(root, 'could not be read or parsed')

    def test_partial_folder_sources_without_manifest(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'sources.jsonl').write_text('{}\n', encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(root, 'partial run folder')

    def test_partial_folder_manifest_without_sources(self):
        def maker(bad):
            bad.mkdir()
            (bad / 'run_manifest.json').write_text(
                '{"query": "q", "mode": "standard"}\n', encoding='utf-8')
        root = self.scanned_root_with_bad_folder(maker)
        self.assert_bad_folder_skipped(root, 'partial run folder')


class TestFind(MainHarness):
    """find ranks by token overlap, ties newest first, and rebuilds the
    index when none exists."""

    def two_topic_root(self):
        root = self.temp_root()
        self.make_run(root, 'pg_20261101',
                      'PostgreSQL vs Supabase for analytics ETL pipelines')
        self.make_run(root, 'solar_20261130',
                      'analytics dashboards for solar farms')
        return root

    def test_related_topic_ranks_first(self):
        root = self.two_topic_root()
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'PostgreSQL analytics ETL', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        lines = [line for line in out.splitlines() if line and
                 not line.startswith('NOTE:')]
        # the topic's four tokens all sit in the pg query (1.0) while the
        # solar query holds only "analytics" (0.25): pg first, both listed
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('pg_20261101', lines[0])
        self.assertIn('solar_20261130', lines[1])
        self.assertTrue(lines[0].startswith('20261101'))
        self.assertTrue(lines[1].startswith('20261130'))

    def test_unrelated_topic_matches_nothing(self):
        root = self.two_topic_root()
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'quantum computing benchmarks',
             '--root', root])
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('NOTE: no runs match the topic', out)
        self.assertNotIn('pg_20261101', out)

    def test_ties_break_newest_first(self):
        root = self.temp_root()
        query = 'PostgreSQL vs Supabase for analytics workloads'
        self.make_run(root, 'older_20261101', query)
        self.make_run(root, 'newer_20261130', query)
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'supabase analytics', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines() if line]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('newer_20261130', lines[0])
        self.assertIn('older_20261101', lines[1])
        self.assertTrue(lines[0].startswith('20261130'))

    def test_equal_score_and_date_break_by_dir_name(self):
        root = self.temp_root()
        query = 'PostgreSQL vs Supabase for analytics workloads'
        self.make_run(root, 'beta_20261101', query)
        self.make_run(root, 'alpha_20261101', query)
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'supabase analytics', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines() if line]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('alpha_20261101', lines[0])
        self.assertIn('beta_20261101', lines[1])

    def test_nine_digit_tail_is_not_a_date(self):
        # A malformed folder tail (run_202611011) is not a clean
        # YYYYMMDD stamp: the row records no date rather than the last
        # eight digits of the tail.
        root = self.temp_root()
        self.make_run(root, 'run_202611011', 'shared topic words')
        code, out, err = self.index(root)
        self.assertEqual(code, 0, err)
        rows = self.read_rows(os.path.join(root, 'library.jsonl'))
        self.assertEqual(rows[0]['date'], None)

    def test_plain_line_is_date_query_and_report_path(self):
        root = self.temp_root()
        self.make_run(root, 'pg_20261101',
                      'PostgreSQL vs Supabase for analytics workloads')
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'supabase analytics', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines() if line]
        self.assertEqual(
            lines[0],
            '20261101  PostgreSQL vs Supabase for analytics workloads  %s'
            % os.path.join(root, 'pg_20261101', 'report.md'))

    def test_query_line_break_flattens_to_one_line(self):
        # A row whose query embeds a line break (the manifest is JSON,
        # nothing forbids it) still prints one line per run -- the
        # Phase 1 consult presents find's lines as-is.
        root = self.temp_root()
        with open(os.path.join(root, 'library.jsonl'), 'w',
                  encoding='utf-8') as f:
            f.write(json.dumps({'dir': 'hand_made_20261101',
                                'query': 'multi\nline\rquery words',
                                'date': '20261101',
                                'report_path': 'hand_made_20261101/'
                                               'report.md'}) + '\n')
        code, out, err = self.run_main(
            ['find', '--topic', 'multi line', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(lines, ['20261101  multi line query words  %s'
                                 % os.path.join(root, 'hand_made_20261101',
                                                'report.md')])

    def test_rebuilds_when_no_index_exists(self):
        root = self.two_topic_root()
        self.assertFalse(os.path.exists(os.path.join(root, 'library.jsonl')))
        code, out, err = self.run_main(
            ['find', '--topic', 'PostgreSQL analytics ETL', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertIn('NOTE: no library.jsonl at %s' % root, out)
        self.assertIn('rebuilt it (2 runs)', out)
        self.assertTrue(os.path.isfile(os.path.join(root, 'library.jsonl')))
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(len(lines), 2, lines)

    def test_reads_an_existing_index_without_rebuilding(self):
        root = self.two_topic_root()
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'PostgreSQL analytics ETL', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertNotIn('rebuilt', out + err)

    def test_find_rebuilds_a_stale_index(self):
        # A run folder newer than the index (a run landed after the
        # last index) makes find rebuild before searching, so new runs
        # never sit silently outside the library.
        root = self.temp_root()
        self.make_run(root, 'old_20261101', 'machine learning pipelines')
        self.index(root)
        new_run = self.make_run(root, 'new_20261130',
                                'machine learning evaluation')
        future = time.time() + 1000
        os.utime(new_run, (future, future))
        code, out, err = self.run_main(
            ['find', '--topic', 'machine learning', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('NOTE: library.jsonl at %s is older than the run '
                      'folders' % root, out)
        self.assertIn('rebuilt it (2 runs)', out)
        rows = self.read_rows(os.path.join(root, 'library.jsonl'))
        self.assertEqual(len(rows), 2)
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('new_20261130', lines[0])
        self.assertIn('old_20261101', lines[1])

    def test_corrupt_index_errors_even_when_run_folders_are_newer(self):
        # Corruption keeps precedence over staleness: the read fails
        # first, so a corrupt index is always the documented exit-1
        # repair, never silently rebuilt away.
        root = self.temp_root()
        run = self.make_run(root, 'pg_20261101',
                            'PostgreSQL vs Supabase for analytics workloads')
        with open(os.path.join(root, 'library.jsonl'), 'w',
                  encoding='utf-8') as f:
            f.write('{"dir": "x"}\n42\n')
        future = time.time() + 1000
        os.utime(run, (future, future))
        code, out, err = self.run_main(
            ['find', '--topic', 'supabase analytics', '--root', root])
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('not a JSON object', out + err)
        self.assertIn('index to rebuild it', out + err)

    def test_absolute_row_path_prints_unchanged(self):
        # Rows written before paths went relative (or hand-edited) keep
        # absolute paths, and find prints them as they are.
        root = self.temp_root()
        abs_report = os.path.join(self.temp_root(), 'legacy_report.md')
        with open(abs_report, 'w', encoding='utf-8') as f:
            f.write('# old\n')
        with open(os.path.join(root, 'library.jsonl'), 'w',
                  encoding='utf-8') as f:
            f.write(json.dumps({'dir': 'hand_made_20261101',
                                'query': 'publishing tools',
                                'date': '20261101',
                                'report_path': abs_report}) + '\n')
        code, out, err = self.run_main(
            ['find', '--topic', 'publishing tools', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(lines,
                         ['20261101  publishing tools  %s' % abs_report])

    def test_a_new_file_under_the_root_does_not_rebuild(self):
        # Only folders count toward freshness: a stray file newer than
        # the index (not the run folders) leaves the index alone.
        root = self.two_topic_root()
        self.index(root)
        stray = Path(root) / 'a_new_note.md'
        stray.write_text('note\n', encoding='utf-8')
        code, out, err = self.run_main(
            ['find', '--topic', 'PostgreSQL analytics ETL', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertNotIn('rebuilt', out + err)

    def test_tokenize_drops_the_stopword_set(self):
        self.assertEqual(library.tokenize('The OF and'), set())
        self.assertEqual(library.tokenize('What the best tools'),
                         {'best', 'tools'})
        self.assertEqual(library.tokenize(None), set())
        self.assertEqual(library.tokenize('PostgreSQL 3.16'),
                         {'postgresql', '3', '16'})

    def test_shared_stopwords_alone_do_not_rank(self):
        # A topic and a query sharing only grammar words (the, of, and,
        # what) do not count as related; one sharing a content word
        # does. This is the noise Phase 1 consulting would otherwise
        # read at the start of every run.
        root = self.temp_root()
        self.make_run(root, 'grammar_20261101',
                      'The role of standards and what they cover')
        self.make_run(root, 'content_20261130',
                      'publishing workflows for research agents')
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'the future of publishing', '--root', root])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('content_20261130', lines[0])
        self.assertNotIn('grammar_20261101', out)

    def test_stopword_only_topic_matches_nothing(self):
        root = self.two_topic_root()
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'the of and for what', '--root', root])
        self.assertEqual(code, 0, err)
        self.assertIn('NOTE: no runs match the topic', out)
        self.assertNotIn('pg_20261101', out)
        self.assertNotIn('solar_20261130', out)

    def test_limit_caps_the_rows_printed(self):
        root = self.temp_root()
        for n, date in enumerate(('20261101', '20261102', '20261103')):
            self.make_run(root, 'run_%s' % date,
                          'shared topic words %d' % n)
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'shared topic words', '--root', root,
             '--limit', '2'])
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines()
                 if line and not line.startswith('NOTE:')]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('20261103', lines[0])
        self.assertIn('20261102', lines[1])

    def test_json_prints_the_ranked_rows_only(self):
        root = self.two_topic_root()
        self.index(root)
        code, out, err = self.run_main(
            ['find', '--topic', 'PostgreSQL analytics ETL', '--root', root,
             '--json'])
        self.assertEqual(code, 0, err)
        rows = json.loads(out)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['dir'], 'pg_20261101')
        self.assertEqual(rows[0]['query'],
                         'PostgreSQL vs Supabase for analytics ETL '
                         'pipelines')
        self.assertNotIn('NOTE:', out)

    def test_corrupt_index_line_not_an_object_exits_1(self):
        root = self.temp_root()
        self.make_run(root, 'pg_20261101',
                      'PostgreSQL vs Supabase for analytics workloads')
        with open(os.path.join(root, 'library.jsonl'), 'w',
                  encoding='utf-8') as f:
            f.write('{"dir": "x"}\n42\n')
        code, out, err = self.run_main(
            ['find', '--topic', 'supabase analytics', '--root', root])
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('ERROR:', out + err)
        self.assertIn('not a JSON object', out + err)
        self.assertIn('index to rebuild it', out + err)

    def test_corrupt_index_not_json_exits_1(self):
        root = self.temp_root()
        with open(os.path.join(root, 'library.jsonl'), 'w',
                  encoding='utf-8') as f:
            f.write('not json at all\n')
        code, out, err = self.run_main(
            ['find', '--topic', 'anything', '--root', root])
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', out + err)
        self.assertIn('could not be read or parsed', out + err)

    def assert_corrupt_index_error(self, index_text, needle):
        """E6-R3, plain and --json: exit 1, stdout empty, one ERROR on
        stderr reading '<index> could not be read or parsed (<needle>'
        with the rebuild named; the corrupt index is left for index to
        rebuild."""
        root = self.temp_root()
        self.make_run(root, 'pg_20261101',
                      'PostgreSQL vs Supabase for analytics workloads')
        index = os.path.join(root, 'library.jsonl')
        for json_mode in (False, True):
            with self.subTest(json=json_mode):
                with open(index, 'w', encoding='utf-8') as f:
                    f.write(index_text)
                argv = ['find', '--topic', 'supabase analytics',
                        '--root', root]
                if json_mode:
                    argv.append('--json')
                code, out, err = self.run_main(argv)
                self.assertEqual(code, 1)
                self.assertNotIn('Traceback', out + err)
                self.assertEqual(out, '')
                errors = [line for line in err.splitlines()
                          if line.startswith('ERROR:')]
                self.assertEqual(len(errors), 1, err)
                self.assertIn(f'{index} could not be read or parsed ({needle}',
                              errors[0])
                self.assertIn('index to rebuild it', errors[0])
                with open(index, encoding='utf-8') as f:
                    self.assertEqual(f.read(), index_text)

    def test_damaged_index_line_error_names_the_line_and_type(self):
        # a blank line, a good row, then the damaged line: line 3 is
        # the file's own count, for every non-object shape
        for damaged, json_type in DAMAGED_LINES:
            with self.subTest(line=damaged):
                self.assert_corrupt_index_error(
                    '\n{"dir": "x"}\n' + damaged + '\n',
                    'line 3 is not a JSON object (it is a JSON %s))'
                    % json_type)

    def test_unparsable_index_line_error_names_its_line(self):
        # today's "could not be read or parsed" ERROR keeps its wording
        # and gains the line number
        self.assert_corrupt_index_error(
            '{"dir": "x"}\n{oops\n', 'line 2 is not valid JSON Lines (')

    def test_topic_required_and_nonempty(self):
        root = self.two_topic_root()
        code, out, err = self.run_main(['find', '--root', root])
        self.assertEqual(code, 2)
        code, out, err = self.run_main(
            ['find', '--topic', '   ', '--root', root])
        self.assertEqual(code, 2)

    def test_limit_must_be_positive(self):
        root = self.two_topic_root()
        code, out, err = self.run_main(
            ['find', '--topic', 'x', '--root', root, '--limit', '0'])
        self.assertEqual(code, 2)


class TestDefaultRoot(MainHarness):
    """The default runs root follows the saved output location; with
    nothing saved, index and find exit 3 the way run-dir does."""

    def test_unconfigured_index_and_find_exit_3(self):
        with self.xdg_temp() as xdg:
            self.assertFalse(os.path.exists(
                os.path.join(xdg, 'unjangled-research')))
            for argv in (['index'], ['find', '--topic', 'anything']):
                code, out, err = self.run_main(argv)
                self.assertEqual(code, 3)
                self.assertNotIn('Traceback', out + err)
                self.assertIn('ERROR:', err)
                self.assertIn('output_location.py set', err)

    def test_status_unconfigured_reports_nulls(self):
        with self.xdg_temp():
            code, out, err = self.run_main(['status'])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(report['configured'], False)
            self.assertIsNone(report['runs_root'])
            self.assertIsNone(report['index'])
            self.assertIn('config_file', report)

    def test_saved_vault_scans_vault_research(self):
        with self.xdg_temp() as xdg:
            vault = tempfile.mkdtemp(prefix='ur-lib-vault-')
            self.addCleanup(shutil.rmtree, vault, ignore_errors=True)
            self.save_config(xdg, vault)
            research = Path(vault) / 'Research'
            research.mkdir()
            self.make_run(research, 'pg_20261101',
                          'PostgreSQL vs Supabase for analytics')
            code, out, err = self.run_main(['index'])
            self.assertEqual(code, 0, err)
            index_path = research / 'library.jsonl'
            self.assertTrue(index_path.is_file())
            rows = self.read_rows(str(index_path))
            self.assertEqual(rows[0]['dir'], 'pg_20261101')
            self.assertIn(str(index_path), out)

    def test_status_with_saved_vault_names_root_and_index(self):
        with self.xdg_temp() as xdg:
            vault = tempfile.mkdtemp(prefix='ur-lib-vault-')
            self.addCleanup(shutil.rmtree, vault, ignore_errors=True)
            self.save_config(xdg, vault)
            code, out, err = self.run_main(['status'])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(report['configured'], True)
            self.assertEqual(report['vault_exists'], True)
            self.assertEqual(report['runs_root'],
                             os.path.join(vault, 'Research'))
            self.assertEqual(report['index'],
                             os.path.join(vault, 'Research',
                                          'library.jsonl'))

    def test_vanished_vault_exits_3_and_status_reports_it(self):
        with self.xdg_temp() as xdg:
            gone = os.path.join(self.temp_root(), 'vanished-vault')
            self.save_config(xdg, gone)
            code, out, err = self.run_main(['index'])
            self.assertEqual(code, 3)
            self.assertIn('no longer exists', err)
            code, out, err = self.run_main(['status'])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(report['configured'], True)
            self.assertFalse(report['vault_exists'])
            self.assertIsNone(report['runs_root'])


class TestHelpAndUsage(unittest.TestCase):
    """The script's --help names the project and lists exit codes, and
    each subcommand's help carries its flags."""

    def run_help(self, *args):
        with tempfile.TemporaryDirectory(prefix='ur-lib-help-') as tmp:
            proc = subprocess.run(
                [sys.executable, SCRIPT, *args],
                capture_output=True, text=True, cwd=tmp, timeout=120)
            return proc, sorted(os.listdir(tmp))

    def test_help_documents_exit_codes(self):
        proc, written = self.run_help('--help')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('unjangled-research', proc.stdout)
        self.assertIn('Exit codes', proc.stdout)
        for code_line in ('0', '1', '2', '3'):
            self.assertIn(code_line, proc.stdout)
        self.assertEqual(written, [])

    def test_usage_shows_library(self):
        proc, _ = self.run_help('--help')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('usage: library', proc.stdout)
        self.assertIn('{index,find,status}', proc.stdout)

    def test_subcommand_help_carries_its_flags(self):
        for sub, flags in (('index', ('--root', '--out')),
                           ('find', ('--topic', '--root', '--limit',
                                     '--json')),
                           ('status', ())):
            proc, _ = self.run_help(sub, '--help')
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for flag in flags:
                self.assertIn(flag, proc.stdout)


if __name__ == '__main__':
    unittest.main()
