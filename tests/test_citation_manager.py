#!/usr/bin/env python3
"""Smoke tests for citation_manager.py CLI."""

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

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'citation_manager.py')


def run_cm(*args: str) -> dict:
    """Run citation_manager.py with args, return parsed JSON from stdout."""
    result = subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f'Exit {result.returncode}: {result.stderr}')
    return json.loads(result.stdout) if result.stdout.strip().startswith(('{', '[')) else result.stdout


def run_cm_raw(*args: str) -> subprocess.CompletedProcess:
    """Run citation_manager.py with args, return the raw completed process."""
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True, text=True,
    )


def assert_json_error_line(result: subprocess.CompletedProcess, *parts: str) -> str:
    """The register-source error contract: exit 1, empty stdout, exactly
    one stderr line that parses as JSON with the given parts in its
    error, no traceback. Shared by the JSON-input and publisher classes."""
    assert result.returncode == 1, repr(result.stderr)
    assert result.stdout == ''
    assert 'Traceback' not in result.stderr
    lines = [l for l in result.stderr.splitlines() if l.strip()]
    assert len(lines) == 1, repr(result.stderr)
    error = json.loads(lines[0])['error']
    for part in parts:
        assert part in error, (part, error)
    return error


class TestInitRun(unittest.TestCase):
    def test_creates_manifest_and_artifacts(self):
        with tempfile.TemporaryDirectory() as d:
            out = run_cm('init-run', '--out-dir', d, '--query', 'test question', '--mode', 'deep')
            self.assertEqual(out['status'], 'ok')

            # Manifest exists and has correct fields
            manifest = json.load(open(os.path.join(d, 'run_manifest.json')))
            self.assertEqual(manifest['version'], '3.0.0')
            self.assertEqual(manifest['query'], 'test question')
            self.assertEqual(manifest['mode'], 'deep')
            self.assertIsNotNone(manifest['started_at'])
            self.assertIsNone(manifest['finished_at'])
            self.assertEqual(manifest['artifact_paths']['sources'], 'sources.jsonl')

            # Empty JSONL files exist
            for name in ('sources.jsonl', 'evidence.jsonl', 'claims.jsonl'):
                path = os.path.join(d, name)
                self.assertTrue(os.path.exists(path), f'{name} missing')
                self.assertEqual(os.path.getsize(path), 0)


class TestInitRunIntake(unittest.TestCase):
    """Epic 6 intake flags: --outputs records the intake object and the
    top-level format; bad values exit nonzero naming the flag; without
    --outputs the manifest is unchanged from before intake existed."""

    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, here)
        from schema_validator import load_schema, schema_errors
        cls.manifest_schema = load_schema(
            os.path.join(here, '..', 'schemas', 'run_manifest.schema.json'))
        cls.schema_errors = staticmethod(schema_errors)

    def init(self, out_dir, *extra):
        return run_cm('init-run', '--out-dir', out_dir,
                      '--query', 'intake test', '--mode', 'deep', *extra)

    def load(self, out_dir):
        with open(os.path.join(out_dir, 'run_manifest.json')) as f:
            return json.load(f)

    def run_failing(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, 'init-run', *args],
            capture_output=True, text=True,
        )

    def test_full_intake_flags_write_schema_valid_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--outputs', 'markdown, html_report,pdf',
                      '--format', 'research-summary',
                      '--contested-posture', 'verdict',
                      '--audience', 'signal leads',
                      '--time-window', 'last 2 years',
                      '--answered-by', 'user',
                      '--defaults-accepted')
            m = self.load(d)
            self.assertEqual(m['format'], 'research-summary')
            self.assertEqual(m['intake'], {
                'outputs': ['markdown', 'html_report', 'pdf'],
                'format': 'research-summary',
                'mode': 'deep',
                'theme': 'neutral',
                'contested_posture': 'verdict',
                'audience': 'signal leads',
                'time_window': 'last 2 years',
                'answered_by': 'user',
                'defaults_accepted': True,
            })
            self.assertEqual(m['format'], m['intake']['format'])
            self.assertEqual(m['mode'], m['intake']['mode'])
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_intake_defaults_without_optional_flags(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--outputs', 'html_deck',
                      '--format', 'quick-brief', '--answered-by', 'request')
            m = self.load(d)
            self.assertEqual(m['intake']['theme'], 'neutral')
            self.assertEqual(m['intake']['contested_posture'], 'describe')
            self.assertFalse(m['intake']['defaults_accepted'])
            self.assertNotIn('audience', m['intake'])
            self.assertNotIn('time_window', m['intake'])
            self.assertEqual(m['format'], m['intake']['format'])
            self.assertEqual(m['mode'], m['intake']['mode'])
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_unknown_output_exits_nonzero_naming_flag(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'markdown,epub',
                             '--format', 'research-summary', '--answered-by', 'user')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--outputs', r.stderr)
        self.assertIn('epub', r.stderr)

    def test_duplicate_outputs_rejected(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'pptx,pptx',
                             '--format', 'comparison', '--answered-by', 'user')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--outputs', r.stderr)
        self.assertIn('duplicate', r.stderr)

    def test_bad_format_exits_nonzero_naming_flag(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'markdown',
                             '--format', 'bogus', '--answered-by', 'user')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--format', r.stderr)

    def test_bad_posture_exits_nonzero_naming_flag(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'markdown',
                             '--format', 'research-summary',
                             '--contested-posture', 'maybe', '--answered-by', 'user')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--contested-posture', r.stderr)

    def test_outputs_without_format_rejected(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'markdown',
                             '--answered-by', 'user')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--format', r.stderr)
        self.assertIn('--outputs', r.stderr)

    def test_outputs_without_answered_by_rejected(self):
        r = self.run_failing('--out-dir', 'unused', '--outputs', 'markdown',
                             '--format', 'research-summary')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--answered-by', r.stderr)

    def test_intake_flag_without_outputs_rejected(self):
        r = self.run_failing('--out-dir', 'unused', '--format', 'research-summary')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('--outputs', r.stderr)
        self.assertIn('--format', r.stderr)

    def test_no_intake_flags_manifest_unchanged(self):
        """No intake flags: no intake object, no top-level format.
        provider_config.primary is null since entry 1.5 (E1-R5): no
        provider is recorded unless --search-provider says one.
        contested_facets is null since entry 2.5 (E2-R6): the flag was
        absent, so the facets are not recorded yet ([] is kept for an
        answered "none")."""
        with tempfile.TemporaryDirectory() as d:
            self.init(d)
            m = self.load(d)
            self.assertNotIn('intake', m)
            self.assertNotIn('format', m)
            self.assertEqual(list(m), [
                'version', 'query', 'mode', 'started_at', 'finished_at',
                'assumptions', 'provider_config', 'report_dir',
                'artifact_paths', 'continuation', 'contested_facets',
            ])
            stripped = {k: v for k, v in m.items() if k != 'started_at'}
            self.assertEqual(stripped, {
                'version': '3.0.0',
                'query': 'intake test',
                'mode': 'deep',
                'finished_at': None,
                'assumptions': [],
                'provider_config': {'primary': None, 'scholarly': None},
                'report_dir': os.path.abspath(d),
                'artifact_paths': {
                    'sources': 'sources.jsonl',
                    'evidence': 'evidence.jsonl',
                    'claims': 'claims.jsonl',
                    'report': 'report.md',
                },
                'continuation': None,
                'contested_facets': None,
            })
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])


class TestSearchProvider(unittest.TestCase):
    """Epic 1 entry 5 (E1-R5, finding F5): init-run records the search
    provider actually used via --search-provider, or null when the flag
    is absent (feefd28 hard-coded 'search-cli'); the schema accepts
    both, and manifests written before this change still validate."""

    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, here)
        from schema_validator import load_schema, schema_errors
        cls.manifest_schema = load_schema(
            os.path.join(here, '..', 'schemas', 'run_manifest.schema.json'))
        cls.schema_errors = staticmethod(schema_errors)

    def load(self, out_dir):
        with open(os.path.join(out_dir, 'run_manifest.json')) as f:
            return json.load(f)

    def test_without_flag_records_null(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'provider test')
            m = self.load(d)
            self.assertIsNone(m['provider_config']['primary'])
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_with_flag_records_the_value(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'provider test',
                   '--search-provider', 'harness-web-search')
            m = self.load(d)
            self.assertEqual(m['provider_config']['primary'],
                             'harness-web-search')
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_flag_works_without_outputs(self):
        """--search-provider records the environment, not an intake
        choice: no --outputs needed, and build_intake must not treat
        it as a stray intake flag."""
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'provider test',
                   '--search-provider', 'search-cli')
            m = self.load(d)
            self.assertNotIn('intake', m)
            self.assertEqual(m['provider_config']['primary'], 'search-cli')

    def test_flag_alongside_intake_flags(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'provider test',
                   '--outputs', 'markdown', '--format', 'quick-brief',
                   '--answered-by', 'request',
                   '--search-provider', 'harness-web-search')
            m = self.load(d)
            self.assertEqual(m['intake']['format'], 'quick-brief')
            self.assertEqual(m['provider_config']['primary'],
                             'harness-web-search')
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_legacy_manifest_with_search_cli_primary_still_validates(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'provider test')
            m = self.load(d)
            m['provider_config']['primary'] = 'search-cli'  # a feefd28 manifest
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])


class TestContestedFacets(unittest.TestCase):
    """Epic 2 entry 5 (E2-R6, finding F15): init-run records contested
    facets from a repeatable --contested-facet flag — one facet per flag,
    in flag order — or null ("not recorded yet") when the flag is absent
    (1721ce0 wrote no key). The schema accepts arrays and null (null =
    not recorded yet, [] = answered 'none'), and manifests written
    before the field existed still validate."""

    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, here)
        from schema_validator import load_schema, schema_errors
        cls.manifest_schema = load_schema(
            os.path.join(here, '..', 'schemas', 'run_manifest.schema.json'))
        cls.schema_errors = staticmethod(schema_errors)

    def load(self, out_dir):
        with open(os.path.join(out_dir, 'run_manifest.json')) as f:
            return json.load(f)

    def test_two_flags_write_both_facets_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test',
                   '--contested-facet', 'whether gains persist past a term',
                   '--contested-facet', 'the daily grading cost')
            self.assertEqual(
                self.load(d)['contested_facets'],
                ['whether gains persist past a term', 'the daily grading cost'])

    def test_two_flags_manifest_validates(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test',
                   '--contested-facet', 'dose response', '--contested-facet',
                   'long-term retention, measured after a year')
            self.assertEqual(
                self.schema_errors(self.manifest_schema, self.load(d)), [])

    def test_no_flag_writes_null(self):
        """Orchestrator decision: an unanswered facets question is null,
        so it can be told apart from an answered "none" ([])."""
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            self.assertIn('contested_facets', m)
            self.assertIsNone(m['contested_facets'])
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_empty_facet_flag_is_rejected(self):
        """OB 2.13 sweep: a blank --contested-facet is one ERROR line,
        exit 1, nothing written — the same refusal set-contested-facets
        gives (init-run wrote [""] with exit 0 on d43f4c8)."""
        with tempfile.TemporaryDirectory() as d:
            r = run_cm_raw('init-run', '--out-dir', d, '--query', 'x',
                           '--contested-facet', '   ')
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout, '')
            self.assertNotIn('Traceback', r.stderr)
            lines = [l for l in r.stderr.splitlines() if l.strip()]
            self.assertEqual(len(lines), 1, r.stderr)
            self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
            self.assertIn('empty', lines[0])
            self.assertIn('set-contested-facets', lines[0])
            self.assertFalse(os.path.exists(os.path.join(d, 'run_manifest.json')))

    def test_facet_is_an_alias_of_contested_facet(self):
        """OB 2.13 sweep: --facet is the short spelling, matching
        set-contested-facets; both names work alone and mixed. The help
        block asserts only '--facet TEXT' because argparse prints
        '--contested-facet TEXT, --facet TEXT' on Python 3.10-3.12 and
        '--contested-facet, --facet TEXT' on 3.13+."""
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'x',
                   '--facet', 'alpha dispute', '--facet', 'beta dispute')
            self.assertEqual(self.load(d)['contested_facets'],
                             ['alpha dispute', 'beta dispute'])
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'x',
                   '--contested-facet', 'alpha dispute',
                   '--facet', 'beta dispute')
            self.assertEqual(self.load(d)['contested_facets'],
                             ['alpha dispute', 'beta dispute'])
        r = run_cm_raw('init-run', '--help')
        self.assertEqual(r.returncode, 0)
        self.assertIn('--facet TEXT', r.stdout)

    def test_schema_accepts_empty_list(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            m['contested_facets'] = []  # answered "none"
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_flag_works_without_outputs(self):
        """--contested-facet records a scope-phase finding, not an intake
        choice: no --outputs needed, and build_intake must not treat it
        as a stray intake flag."""
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test',
                   '--contested-facet', 'safety in adolescents')
            m = self.load(d)
            self.assertNotIn('intake', m)
            self.assertEqual(m['contested_facets'], ['safety in adolescents'])

    def test_schema_accepts_null(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            m['contested_facets'] = None  # not recorded yet
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_old_manifest_without_the_field_still_validates(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            del m['contested_facets']  # a 1721ce0 manifest
            self.assertEqual(self.schema_errors(self.manifest_schema, m), [])

    def test_non_string_facet_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            m['contested_facets'] = [1]
            self.assertTrue(self.schema_errors(self.manifest_schema, m))

    def test_string_instead_of_list_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'facet test')
            m = self.load(d)
            m['contested_facets'] = 'dose response'
            self.assertTrue(self.schema_errors(self.manifest_schema, m))


class TestInitRunOverwriteGuard(unittest.TestCase):
    """Epic 2 entry 5 (E2-R6, E2-R10): a second init-run on a folder that
    already holds run_manifest.json exits 1 with one ERROR line naming
    the file and --force and writes nothing, where 1721ce0 overwrote the
    manifest with exit 0; --force overwrites deliberately."""

    def run_init(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, 'init-run', *args],
            capture_output=True, text=True,
        )

    def read_manifest(self, d):
        with open(os.path.join(d, 'run_manifest.json'), 'rb') as f:
            return f.read()

    def test_second_init_run_refuses_without_writing(self):
        with tempfile.TemporaryDirectory() as d:
            first = self.run_init('--out-dir', d, '--query', 'first run')
            self.assertEqual(first.returncode, 0, first.stderr)
            before = self.read_manifest(d)

            second = self.run_init('--out-dir', d, '--query', 'second run')
            self.assertEqual(second.returncode, 1)
            lines = second.stderr.strip().splitlines()
            self.assertEqual(len(lines), 1, second.stderr)
            self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
            self.assertIn('run_manifest.json', lines[0])
            self.assertIn('--force', lines[0])
            self.assertNotIn('Traceback', second.stderr)
            self.assertEqual(self.read_manifest(d), before)  # byte-identical

    def test_refused_run_creates_no_artifact_files(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'run_manifest.json'), 'w') as f:
                f.write('{}\n')  # a folder holding only a manifest
            r = self.run_init('--out-dir', d, '--query', 'stranger run')
            self.assertEqual(r.returncode, 1)
            for name in ('sources.jsonl', 'evidence.jsonl', 'claims.jsonl'):
                self.assertFalse(os.path.exists(os.path.join(d, name)), name)
            self.assertEqual(self.read_manifest(d), b'{}\n')

    def test_guard_fires_before_intake_validation(self):
        """An existing run is refused even when the flags are also wrong:
        refusing to touch it outranks flag validation."""
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(
                self.run_init('--out-dir', d, '--query', 'q').returncode, 0)
            r = self.run_init('--out-dir', d, '--format', 'quick-brief')
            self.assertEqual(r.returncode, 1)
            self.assertTrue(r.stderr.startswith('ERROR:'), r.stderr)

    def test_force_overwrites_the_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_init(
                '--out-dir', d, '--query', 'first run').returncode, 0)
            second = self.run_init(
                '--out-dir', d, '--query', 'second run', '--force',
                '--contested-facet', 'reversibility')
            self.assertEqual(second.returncode, 0, second.stderr)
            m = json.loads(self.read_manifest(d))
            self.assertEqual(m['query'], 'second run')
            self.assertEqual(m['contested_facets'], ['reversibility'])

    def test_force_on_a_fresh_folder_just_creates(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_init('--out-dir', d, '--query', 'q', '--force')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.exists(os.path.join(d, 'run_manifest.json')))

    def test_directory_in_the_manifests_place_is_named(self):
        """run_manifest.json's path being a directory is a detectable
        filesystem state, not a traceback: one ERROR line naming the
        path and the repair, with and without --force (E2-R10)."""
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, 'run_manifest.json'))
            for extra in ((), ('--force',)):
                r = self.run_init('--out-dir', d, '--query', 'q', *extra)
                self.assertEqual(r.returncode, 1)
                lines = r.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, r.stderr)
                self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
                self.assertIn('is a directory', lines[0])
                self.assertNotIn('Traceback', r.stderr)

    def test_help_lists_exit_codes(self):
        r = self.run_init('--help')
        self.assertEqual(r.returncode, 0)
        self.assertIn('Exit codes:', r.stdout)
        for code in ('0', '1', '2'):
            self.assertIn(code, r.stdout)


class TestSetContestedFacets(unittest.TestCase):
    """Epic 2 entry 6 (E2-R6, E2-R10): set-contested-facets rewrites only
    contested_facets on an existing manifest — --facet TEXT repeatable in
    flag order, --none an explicit answered "none" ([]), exactly one of
    the two required — so the agent records the facets without editing
    the JSON by hand."""

    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, here)
        from schema_validator import load_schema, schema_errors
        cls.manifest_schema = load_schema(
            os.path.join(here, '..', 'schemas', 'run_manifest.schema.json'))
        cls.schema_errors = staticmethod(schema_errors)

    def run_set(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, 'set-contested-facets', *args],
            capture_output=True, text=True,
        )

    def init(self, d, *extra):
        return run_cm('init-run', '--out-dir', d, '--query', 'facet test',
                      *extra)

    def load(self, d):
        with open(os.path.join(d, 'run_manifest.json')) as f:
            return json.load(f)

    def read_bytes(self, d):
        with open(os.path.join(d, 'run_manifest.json'), 'rb') as f:
            return f.read()

    def one_error_line(self, r):
        lines = r.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith('ERROR:'), lines[0])
        self.assertNotIn('Traceback', r.stderr)

    def test_two_facets_recorded_in_order_no_other_key_changed(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--contested-facet', 'original facet')
            before = self.load(d)
            r = self.run_set('--dir', d,
                             '--facet', 'whether gains persist past a term',
                             '--facet', 'the daily grading cost')
            self.assertEqual(r.returncode, 0, r.stderr)
            after = self.load(d)
            self.assertEqual(after['contested_facets'],
                             ['whether gains persist past a term',
                              'the daily grading cost'])
            self.assertEqual(list(after), list(before))  # key order kept
            after.pop('contested_facets')
            before.pop('contested_facets')
            self.assertEqual(after, before)  # nothing else changed
            self.assertEqual(
                self.schema_errors(self.manifest_schema, self.load(d)), [])

    def test_none_records_empty_list(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--contested-facet', 'stale answer')
            r = self.run_set('--dir', d, '--none')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.load(d)['contested_facets'], [])
            self.assertEqual(
                self.schema_errors(self.manifest_schema, self.load(d)), [])

    def test_success_line_is_plain_and_names_what_was_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d)
            r = self.run_set('--dir', d, '--facet', 'dose response')
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, r.stdout)
            self.assertFalse(lines[0].startswith('{'), lines[0])
            self.assertIn('dose response', lines[0])
            r = self.run_set('--dir', d, '--none')
            self.assertEqual(r.returncode, 0, r.stderr)
            line = r.stdout.strip()
            self.assertFalse(line.startswith('{'), line)
            self.assertIn('none', line)

    def test_no_temp_file_left_behind_and_mode_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d)
            manifest = os.path.join(d, 'run_manifest.json')
            mode = os.stat(manifest).st_mode & 0o777
            self.assertEqual(self.run_set('--dir', d, '--none').returncode, 0)
            self.assertEqual(sorted(os.listdir(d)),
                             ['claims.jsonl', 'evidence.jsonl',
                              'run_manifest.json', 'sources.jsonl'])
            # mkstemp writes 0600; the rewrite must keep the manifest's
            # own mode, changing only its content.
            self.assertEqual(os.stat(manifest).st_mode & 0o777, mode)

    def test_manifest_without_the_key_gains_it(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d)
            m = self.load(d)
            del m['contested_facets']  # a 1721ce0 manifest
            with open(os.path.join(d, 'run_manifest.json'), 'w') as f:
                json.dump(m, f, indent=2)
                f.write('\n')
            r = self.run_set('--dir', d, '--facet', 'late answer')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.load(d)['contested_facets'], ['late answer'])

    def test_missing_manifest_exits_1_one_error_line(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_set('--dir', d, '--facet', 'x')
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertIn('run_manifest.json', r.stderr)
            self.assertIn('init-run', r.stderr)

    def test_corrupt_manifest_exits_1_one_error_line(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d)
            with open(os.path.join(d, 'run_manifest.json'), 'w') as f:
                f.write('{"version": "3.0.0", oops}\n')
            r = self.run_set('--dir', d, '--facet', 'x')
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertIn('not valid JSON', r.stderr)

    def test_non_object_manifest_exits_1_one_error_line(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'run_manifest.json'), 'w') as f:
                f.write('[1, 2]\n')
            r = self.run_set('--dir', d, '--facet', 'x')
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertIn('not a run manifest', r.stderr)

    def test_directory_in_the_manifests_place_exits_1_one_error_line(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, 'run_manifest.json'))
            r = self.run_set('--dir', d, '--none')
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertIn('could not be read', r.stderr)

    def test_neither_flag_exits_1_leaving_manifest_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--contested-facet', 'original')
            before = self.read_bytes(d)
            r = self.run_set('--dir', d)
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertIn('--facet', r.stderr)
            self.assertIn('--none', r.stderr)
            self.assertEqual(self.read_bytes(d), before)  # byte-identical

    def test_both_flags_exits_1_leaving_manifest_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--contested-facet', 'original')
            before = self.read_bytes(d)
            r = self.run_set('--dir', d, '--facet', 'x', '--none')
            self.assertEqual(r.returncode, 1)
            self.one_error_line(r)
            self.assertEqual(self.read_bytes(d), before)

    def test_empty_facet_exits_1_leaving_manifest_untouched(self):
        # A blank facet can never be covered by a Perspectives section.
        for bad in ('', '   '):
            with tempfile.TemporaryDirectory() as d:
                self.init(d)
                before = self.read_bytes(d)
                r = self.run_set('--dir', d, '--facet', 'real', '--facet', bad)
                self.assertEqual(r.returncode, 1, repr(bad))
                self.one_error_line(r)
                self.assertIn('--facet', r.stderr)
                self.assertEqual(self.read_bytes(d), before)

    def test_interrupted_write_leaves_manifest_intact(self):
        # The rewrite goes to a temp file and os.replace swaps it in, so
        # a failure before the swap leaves the old manifest whole and no
        # temp file behind.
        import argparse
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location('cm_under_test', SCRIPT)
        cm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cm)
        with tempfile.TemporaryDirectory() as d:
            self.init(d, '--contested-facet', 'original')
            before = self.read_bytes(d)
            args = argparse.Namespace(dir=d, facet=['new'], none=False)
            with mock.patch.object(cm.os, 'replace',
                                   side_effect=OSError(28, 'No space left')):
                with self.assertRaises(OSError):
                    cm.cmd_set_contested_facets(args)
            self.assertEqual(self.read_bytes(d), before)
            self.assertEqual([f for f in os.listdir(d) if f.endswith('.tmp')],
                             [])

    def test_usage_errors_exit_2(self):
        self.assertEqual(self.run_set('--nope').returncode, 2)
        self.assertEqual(
            subprocess.run(
                [sys.executable, SCRIPT, 'set-contested-facets'],
                capture_output=True, text=True,
            ).returncode, 2)

    def test_help_lists_exit_codes(self):
        r = self.run_set('--help')
        self.assertEqual(r.returncode, 0)
        self.assertIn('Exit codes:', r.stdout)
        for code in ('0', '1', '2'):
            self.assertIn(code, r.stdout)


class TestSetContestedFacetsDocs(unittest.TestCase):
    """Ticket 2.6 verify: a doc check finds set-contested-facets in
    methodology.md and SKILL.md, and every flag they give the command
    appears in its real --help."""

    def test_docs_name_the_command_and_its_flags_resolve(self):
        here = os.path.dirname(os.path.abspath(__file__))
        help_r = subprocess.run(
            [sys.executable, SCRIPT, 'set-contested-facets', '--help'],
            capture_output=True, text=True)
        self.assertEqual(help_r.returncode, 0, help_r.stderr)
        for flag in ('--dir', '--facet', '--none'):
            self.assertIn(flag, help_r.stdout)
        for doc in (os.path.join(here, '..', 'SKILL.md'),
                    os.path.join(here, '..', 'reference', 'methodology.md')):
            with open(doc) as f:
                lines = [l for l in f.read().splitlines()
                         if 'set-contested-facets' in l]
            self.assertTrue(
                lines, f'set-contested-facets missing from {doc}')
            self.assertTrue(
                any('--dir' in l and '--facet' in l for l in lines),
                f'{doc} does not give the command with --dir/--facet')


class TestRegisterSource(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'test')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_register_and_dedup(self):
        src = json.dumps({
            'raw_url': 'https://arxiv.org/abs/2305.14251',
            'title': 'FActScore',
            'source_type': 'academic',
            'year': '2023',
        })
        out1 = run_cm('register-source', '--json', src, '--dir', self.tmpdir)
        self.assertEqual(out1['status'], 'registered')
        self.assertEqual(len(out1['source_id']), 16)
        self.assertTrue(out1['canonical_locator'].startswith('arxiv:'))

        # Same URL -> duplicate
        out2 = run_cm('register-source', '--json', src, '--dir', self.tmpdir)
        self.assertEqual(out2['status'], 'duplicate')
        self.assertEqual(out2['source_id'], out1['source_id'])

    def test_published_at_round_trips(self):
        with_ts = json.dumps({
            'raw_url': 'https://example.com/post',
            'title': 'Post',
            'published_at': '2024-01-15T00:00:00Z',
        })
        run_cm('register-source', '--json', with_ts, '--dir', self.tmpdir)
        without_ts = json.dumps({
            'raw_url': 'https://example.com/undated',
            'title': 'Undated',
        })
        run_cm('register-source', '--json', without_ts, '--dir', self.tmpdir)
        sources_path = os.path.join(self.tmpdir, 'sources.jsonl')
        rows = [json.loads(l) for l in open(sources_path) if l.strip()]
        self.assertEqual(rows[0]['published_at'], '2024-01-15T00:00:00Z')
        self.assertIsNone(rows[1]['published_at'])

    def test_doi_canonicalization(self):
        src = json.dumps({
            'raw_url': 'https://doi.org/10.1038/s41586-023-06745-9',
            'title': 'Some Nature paper',
        })
        out = run_cm('register-source', '--json', src, '--dir', self.tmpdir)
        self.assertTrue(out['canonical_locator'].startswith('doi:10.1038/'))

    def test_url_normalization(self):
        src1 = json.dumps({
            'raw_url': 'https://Example.Com/article?utm_source=google&id=42',
            'title': 'Test',
        })
        src2 = json.dumps({
            'raw_url': 'https://example.com/article?id=42&utm_medium=email',
            'title': 'Test duplicate',
        })
        out1 = run_cm('register-source', '--json', src1, '--dir', self.tmpdir)
        out2 = run_cm('register-source', '--json', src2, '--dir', self.tmpdir)
        # Both should resolve to same canonical locator -> same source_id
        self.assertEqual(out1['source_id'], out2['source_id'])
        self.assertEqual(out2['status'], 'duplicate')


class TestRegisterSourceJsonInput(unittest.TestCase):
    """E2-R7/F17: register-source's --json input failures are one
    {"error": ...} JSON line on stderr with exit 1, not a traceback. On
    d88b045 malformed JSON, a non-object top level, a wrongly typed
    field and an unusable --dir each printed a Python traceback."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'json input')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def sources_bytes(self) -> bytes:
        with open(os.path.join(self.tmpdir, 'sources.jsonl'), 'rb') as f:
            return f.read()

    def assert_json_error(self, result: subprocess.CompletedProcess, *parts: str) -> str:
        """exit 1, empty stdout, exactly one stderr line that parses as
        JSON with the given parts in its error, no traceback."""
        return assert_json_error_line(result, *parts)

    def test_single_quotes_is_one_json_error_line(self):
        before = self.sources_bytes()
        result = run_cm_raw(
            'register-source', '--json', "{'raw_url': 'x'}", '--dir', self.tmpdir)
        self.assert_json_error(
            result, '--json is not valid JSON', 'double quotes',
            'line 1 column 2')
        self.assertEqual(self.sources_bytes(), before)

    def test_truncated_json(self):
        result = run_cm_raw(
            'register-source', '--json', '{"raw_url": "https://x.example/1"',
            '--dir', self.tmpdir)
        self.assert_json_error(result, '--json is not valid JSON', 'double quotes')

    def test_non_object_top_level(self):
        for raw in ('[1, 2]', '"https://example.com"', '7', 'null'):
            with self.subTest(raw=raw):
                result = run_cm_raw(
                    'register-source', '--json', raw, '--dir', self.tmpdir)
                self.assert_json_error(
                    result, '--json must be a JSON object', '"raw_url"')

    def test_top_level_nan_is_not_a_json_object(self):
        # OB 2.13 sweep: Python's JSON parser accepts NaN; the error must
        # say the input is not valid JSON and not a JSON object, never
        # "got a JSON number".
        for raw in ('NaN', 'Infinity', '-Infinity'):
            with self.subTest(raw=raw):
                result = run_cm_raw(
                    'register-source', '--json=' + raw, '--dir', self.tmpdir)
                error = self.assert_json_error(
                    result, '--json must be a JSON object')
                self.assertIn('not valid JSON', error)
                self.assertNotIn('JSON number', error)
                # Named as typed, not Python's nan/inf spelling.
                self.assertIn(f'got {raw},', error)

    def test_missing_raw_url(self):
        before = self.sources_bytes()
        result = run_cm_raw(
            'register-source', '--json', '{"title": "No url"}', '--dir', self.tmpdir)
        self.assert_json_error(result, 'raw_url is required', '"raw_url"')
        self.assertEqual(self.sources_bytes(), before)

    def test_text_that_is_not_utf8_is_one_json_error_line(self):
        """A lone surrogate (a \\ud800 escape in otherwise valid JSON, or
        non-UTF-8 argv bytes) tracebacked with UnicodeEncodeError in the
        id hash or the jsonl write on d88b045 and on the first 2.7 build."""
        before = self.sources_bytes()
        escaped = '{"raw_url": "a\\ud800b", "title": "t"}'
        result = run_cm_raw('register-source', '--json', escaped, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "raw_url"', 'UTF-8')
        title = '{"raw_url": "ok", "note": "\\udcff", "title": "t"}'
        result = run_cm_raw('register-source', '--json', title, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "note"', 'UTF-8')
        raw = ('{"raw_url": "a' + chr(0xFFFD) + 'b", "title": "t"}').encode('utf-8')
        raw = raw.replace(chr(0xFFFD).encode('utf-8'), b'\xff\xfe')
        result = subprocess.run(
            [sys.executable.encode(), SCRIPT.encode(), b'register-source', b'--json', raw,
             b'--dir', self.tmpdir.encode()],
            capture_output=True, text=True)
        self.assert_json_error(result, '--json field "raw_url"', 'UTF-8')
        self.assertEqual(self.sources_bytes(), before)

    def test_wrongly_typed_fields(self):
        cases = (
            ({'raw_url': 5, 'title': 'T'}, 'raw_url must'),
            ({'raw_url': ['https://x.example']}, 'raw_url must'),
            ({'raw_url': True}, 'raw_url must'),
            ({'raw_url': 'https://x.example/1', 'canonical_locator': 5},
             'canonical_locator must'),
        )
        for payload, part in cases:
            with self.subTest(payload=payload):
                result = run_cm_raw(
                    'register-source', '--json', json.dumps(payload),
                    '--dir', self.tmpdir)
                self.assert_json_error(result, part, 'got a JSON')
                self.assertEqual(self.sources_bytes(), b'')

    def test_missing_run_dir(self):
        result = run_cm_raw(
            'register-source', '--json', '{"raw_url": "https://x.example/1"}',
            '--dir', os.path.join(self.tmpdir, 'does-not-exist'))
        self.assert_json_error(result, 'is not a run directory', 'init-run')

    def test_run_dir_is_a_file(self):
        file_path = os.path.join(self.tmpdir, 'plain.txt')
        with open(file_path, 'w') as f:
            f.write('not a dir')
        result = run_cm_raw(
            'register-source', '--json', '{"raw_url": "https://x.example/1"}',
            '--dir', file_path)
        self.assert_json_error(result, 'is not a run directory')

    def test_unreadable_run_dir(self):
        locked = tempfile.mkdtemp()
        try:
            if os.geteuid() == 0:
                self.skipTest('permissions do not stop root; nothing to pin')
            os.chmod(locked, 0)
            result = run_cm_raw(
                'register-source', '--json',
                '{"raw_url": "https://x.example/1"}', '--dir', locked)
            self.assert_json_error(result, 'cannot be read')
        finally:
            os.chmod(locked, 0o755)
            os.rmdir(locked)

    def test_sources_file_row_that_is_not_an_object(self):
        # OB 2.7 review: a line that parses to valid non-object JSON is
        # malformed input, not an AttributeError traceback.
        with open(os.path.join(self.tmpdir, 'sources.jsonl'), 'w') as f:
            f.write('5\n')
        result = run_cm_raw(
            'register-source', '--json', '{"raw_url": "https://x.example/1"}',
            '--dir', self.tmpdir)
        self.assert_json_error(result, 'sources.jsonl', 'malformed')

    def test_valid_input_behaves_as_at_d88b045(self):
        src = json.dumps({
            'raw_url': 'https://arxiv.org/abs/2305.14251',
            'title': 'FActScore',
            'source_type': 'academic',
            'year': '2023',
        })
        out = run_cm('register-source', '--json', src, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'registered')
        self.assertEqual(len(out['source_id']), 16)
        self.assertTrue(out['canonical_locator'].startswith('arxiv:'))
        with open(os.path.join(self.tmpdir, 'sources.jsonl')) as f:
            rows = [json.loads(l) for l in f if l.strip()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['title'], 'FActScore')
        self.assertEqual(rows[0]['year'], '2023')

    def test_help_lists_exit_codes(self):
        result = run_cm_raw('register-source', '--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        self.assertIn('not valid JSON', result.stdout)


class TestRegisterSourcePublisher(unittest.TestCase):
    """OB 3.4 (E3-R6): register-source stores an optional `publisher`
    string and, when the source has neither a non-empty `authors` list
    nor a publisher, adds one `warning` key to its stdout JSON — the
    source is still registered and the exit stays 0, with no stderr
    line (orchestrator decision 3). On 82e4a81 the publisher key was
    dropped silently and no warning was ever printed."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'publisher')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def register_raw(self, payload):
        return run_cm_raw('register-source', '--json', json.dumps(payload),
                          '--dir', self.tmpdir)

    def rows(self):
        with open(os.path.join(self.tmpdir, 'sources.jsonl')) as f:
            return [json.loads(l) for l in f if l.strip()]

    def test_publisher_is_stored_on_the_source_row(self):
        out = run_cm('register-source', '--json', json.dumps({
            'raw_url': 'https://example.com/book', 'title': 'Book',
            'publisher': 'Penguin',
        }), '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'registered')
        self.assertNotIn('warning', out)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['publisher'], 'Penguin')

    def test_no_author_and_no_publisher_registers_with_one_warning(self):
        result = self.register_raw({'raw_url': 'https://example.com/anon',
                                    'title': 'Anonymous page'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        out = json.loads(result.stdout)
        self.assertEqual(out['status'], 'registered')
        self.assertEqual(set(out),
                         {'status', 'source_id', 'canonical_locator',
                          'warning'})
        warning = out['warning']
        self.assertIn('authors', warning)
        self.assertIn('publisher', warning)
        self.assertIn('add', warning)
        self.assertIn('only the title', warning)
        self.assertNotIn(out['source_id'], warning)
        self.assertEqual(len(self.rows()), 1)

    def test_authors_or_publisher_means_no_warning(self):
        payloads = (
            {'raw_url': 'https://example.com/a1', 'title': 'A',
             'authors': ['Wikipedia']},
            {'raw_url': 'https://example.com/p1', 'title': 'P',
             'publisher': 'Penguin'},
            {'raw_url': 'https://example.com/both', 'title': 'B',
             'authors': ['Wikipedia'], 'publisher': 'Penguin'},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                result = self.register_raw(payload)
                self.assertEqual(result.returncode, 0, result.stderr)
                out = json.loads(result.stdout)
                self.assertEqual(out['status'], 'registered')
                self.assertNotIn('warning', out)

    def test_string_authors_renders_an_author_segment_so_no_warning(self):
        # A truthy non-list authors is schema-invalid but stored as-is
        # (2.7 pass-through parity), and _format_bib_entry renders it as
        # one whole author ("Wikipedia", OB 3.11), so the warning's
        # claim that the entry will show only the title would be false.
        # The author predicate mirrors _format_bib_entry for every shape.
        result = self.register_raw({'raw_url': 'https://example.com/str',
                                    'title': 'Str authors',
                                    'authors': 'Wikipedia'})
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertNotIn('warning', out)
        exported = run_cm_raw('export-bibliography', '--dir', self.tmpdir,
                              '--style', 'markdown')
        self.assertIn('[1] Wikipedia (', exported.stdout, exported.stdout)

    def test_dict_authors_render_no_author_so_warning_fires(self):
        # OB 3.11: the predicate narrows to the shapes _format_bib_entry
        # renders — a dict renders no author (3.5's guard), so the
        # warning now fires where 3.4's per-key iteration claimed an
        # author was present.
        result = self.register_raw({'raw_url': 'https://example.com/dict',
                                    'title': 'Dict authors',
                                    'authors': {'name': 'X'}})
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIn('warning', out)
        exported = run_cm_raw('export-bibliography', '--dir', self.tmpdir,
                              '--style', 'markdown')
        entry = exported.stdout.splitlines()[2]
        self.assertTrue(entry.startswith('[1] (n.d.). "Dict authors".'),
                        entry)

    def test_empty_authors_list_still_warns(self):
        for i, authors in enumerate(([], [''], ['  ', ''])):
            with self.subTest(authors=authors):
                result = self.register_raw({
                    'raw_url': f'https://example.com/blank-authors-{i}',
                    'title': 'Blank authors', 'authors': authors})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('warning', json.loads(result.stdout))

    def test_blank_publisher_is_treated_as_no_publisher(self):
        result = self.register_raw({'raw_url': 'https://example.com/blank',
                                    'title': 'Blank', 'publisher': '   '})
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out['status'], 'registered')
        self.assertIn('warning', out)
        self.assertNotIn('publisher', self.rows()[0])

    def test_null_publisher_is_absent(self):
        result = self.register_raw({'raw_url': 'https://example.com/nullpub',
                                    'title': 'Null publisher',
                                    'publisher': None})
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIn('warning', out)
        self.assertNotIn('publisher', self.rows()[0])

    def test_non_string_publisher_is_one_json_error_line(self):
        before = open(os.path.join(self.tmpdir, 'sources.jsonl'), 'rb').read()
        cases = ((5, 'number'), (['Penguin'], 'list'), (True, 'boolean'),
                 (0, 'number'))
        for payload, type_name in cases:
            with self.subTest(payload=payload):
                result = self.register_raw({
                    'raw_url': 'https://example.com/bad', 'title': 'Bad',
                    'publisher': payload})
                assert_json_error_line(result, 'publisher must be a string',
                                       'got a JSON ' + type_name)
                self.assertEqual(
                    open(os.path.join(self.tmpdir, 'sources.jsonl'), 'rb').read(),
                    before)

    def test_duplicate_output_carries_no_warning(self):
        payload = {'raw_url': 'https://example.com/anon', 'title': 'Anon'}
        self.register_raw(payload)
        result = self.register_raw(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out['status'], 'duplicate')
        self.assertEqual(set(out),
                         {'status', 'source_id', 'canonical_locator'})
        self.assertEqual(len(self.rows()), 1)

    def test_warning_does_not_promise_a_repeat_call_adds_the_fields(self):
        # Independent review: a repeat register-source call for the same
        # source is a duplicate that stores nothing, so the warning must
        # not tell the agent to fix this source by re-registering it.
        first = json.loads(self.register_raw(
            {'raw_url': 'https://example.com/late', 'title': 'Late'}).stdout)
        again = self.register_raw(
            {'raw_url': 'https://example.com/late', 'title': 'Late',
             'publisher': 'Penguin', 'authors': ['Jane Doe']})
        self.assertEqual(json.loads(again.stdout)['status'], 'duplicate')
        self.assertNotIn('publisher', self.rows()[0])
        self.assertIsNone(self.rows()[0]['authors'])
        self.assertIn('again will not add them', first['warning'])

    def test_help_names_the_warning_and_the_publisher_exit_code(self):
        result = run_cm_raw('register-source', '--help')
        self.assertEqual(result.returncode, 0)
        flat = ' '.join(result.stdout.split())
        self.assertIn('Exit codes', flat)
        self.assertIn('warning', flat)
        self.assertIn('publisher is not a string', flat)


class TestRegisterSourceExampleDocs(unittest.TestCase):
    """E3-R6: the register-source example in reference/report-assembly.md
    shows authors and publisher, and passes only keys register-source
    reads. The read-key set is parsed from cmd_register_source's source,
    so the check cannot drift."""

    ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')

    def test_example_shows_authors_and_publisher_and_only_read_keys(self):
        with open(os.path.join(self.ROOT, 'reference', 'report-assembly.md')) as f:
            text = f.read()
        match = re.search(r"register-source[^\n]*\\\n\s*--json '([^']+)'", text)
        self.assertIsNotNone(match, 'the register-source example is gone')
        payload = json.loads(match.group(1))
        self.assertIn('authors', payload)
        self.assertIn('publisher', payload)

        with open(os.path.join(self.ROOT, 'scripts', 'citation_manager.py')) as f:
            script = f.read()
        body = script[script.index('def cmd_register_source'):]
        body = body[:body.index('\ndef ')]
        read_keys = set(re.findall(r"data\.get\('([a-z_]+)'", body))
        self.assertTrue(read_keys)
        for key in payload:
            self.assertIn(key, read_keys, key)


class TestAssignDisplayNumbers(unittest.TestCase):
    def test_assigns_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')

            for i, url in enumerate(['https://a.com/1', 'https://b.com/2', 'https://c.com/3']):
                run_cm('register-source', '--json', json.dumps({
                    'raw_url': url, 'title': f'Source {i+1}',
                }), '--dir', d)

            mapping = run_cm('assign-display-numbers', '--dir', d)
            self.assertEqual(len(mapping), 3)
            # Values should be 1, 2, 3
            self.assertEqual(sorted(mapping.values()), [1, 2, 3])

    def test_saves_map_to_run_dir(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            for url in ('https://a.com/1', 'https://b.com/2'):
                run_cm('register-source', '--json', json.dumps({
                    'raw_url': url, 'title': 'T',
                }), '--dir', d)
            mapping = run_cm('assign-display-numbers', '--dir', d)
            with open(os.path.join(d, 'display_numbers.json')) as f:
                self.assertEqual(json.load(f), mapping)

    def test_cited_order_numbers_only_cited_in_first_citation_order(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            ids = []
            for i, url in enumerate(['https://a.com/1', 'https://b.com/2', 'https://c.com/3']):
                out = run_cm('register-source', '--json', json.dumps({
                    'raw_url': url, 'title': f'Source {i+1}',
                }), '--dir', d)
                ids.append(out['source_id'])

            # Latest extraction cites S2 first, then S1; S3 never. An older
            # extraction (superseded) cites S3 first — it must not leak.
            def claim(cid, text, cites, extraction, pos):
                return json.dumps({
                    'claim_id': cid, 'section_id': 'summary', 'text': text,
                    'claim_type': 'factual', 'cited_source_ids': cites,
                    'evidence_ids': [], 'support_status': 'unverified',
                    'extraction_id': extraction, 'doc_position': pos,
                })

            with open(os.path.join(d, 'claims.jsonl'), 'w') as f:
                f.write(claim('a' * 16, 'old ' * 10, [ids[2]], '2026-01-01T00:00:00', 1) + '\n')
                f.write(claim('b' * 16, 'new ' * 10, [ids[1]], '2026-01-02T00:00:00', 1) + '\n')
                f.write(claim('c' * 16, 'newer ' * 10, [ids[0]], '2026-01-02T00:00:00', 2) + '\n')

            # No saved map: registration order is the current numbering and
            # the cited order would change it, so the plain call refuses.
            refused = subprocess.run(
                [sys.executable, SCRIPT, 'assign-display-numbers', '--dir', d, '--cited-order'],
                capture_output=True, text=True,
            )
            self.assertEqual(refused.returncode, 1)
            self.assertIn('conflicts', refused.stderr)

            mapping = run_cm('assign-display-numbers', '--dir', d, '--cited-order', '--force')
            self.assertEqual(mapping, {ids[1]: 1, ids[0]: 2})

    def test_reassign_keeps_saved_numbers_and_appends_new_sources(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            ids = [run_cm('register-source', '--json', json.dumps({
                'raw_url': url, 'title': 'T'}), '--dir', d)['source_id']
                for url in ('https://a.com/1', 'https://b.com/2')]
            with open(os.path.join(d, 'display_numbers.json'), 'w') as f:
                json.dump({ids[1]: 1}, f)  # e.g. a cited-order map
            new = run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://c.com/3', 'title': 'T'}), '--dir', d)['source_id']
            mapping = run_cm('assign-display-numbers', '--dir', d)
            self.assertEqual(mapping, {ids[1]: 1, ids[0]: 2, new: 3})

    def test_cited_order_matching_current_numbers_is_allowed(self):
        """Dropping uncited entries without moving any number is safe."""
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            ids = [run_cm('register-source', '--json', json.dumps({
                'raw_url': url, 'title': 'T'}), '--dir', d)['source_id']
                for url in ('https://a.com/1', 'https://b.com/2')]
            run_cm('assign-display-numbers', '--dir', d)
            with open(os.path.join(d, 'claims.jsonl'), 'w') as f:
                f.write(json.dumps({
                    'claim_id': 'a' * 16, 'section_id': 'summary', 'text': 'x ' * 20,
                    'claim_type': 'factual', 'cited_source_ids': [ids[0]],
                    'evidence_ids': [], 'support_status': 'unverified',
                    'extraction_id': '2026-01-01T00:00:00', 'doc_position': 1,
                }) + '\n')
            mapping = run_cm('assign-display-numbers', '--dir', d, '--cited-order')
            self.assertEqual(mapping, {ids[0]: 1})


class TestCitedOrderErrors(unittest.TestCase):
    def test_no_extraction_rows(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            result = subprocess.run(
                [sys.executable, SCRIPT, 'assign-display-numbers', '--dir', d, '--cited-order'],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn('no extraction rows', result.stderr)

    def test_unregistered_cited_source(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            bogus = '0123456789abcdef'
            with open(os.path.join(d, 'claims.jsonl'), 'w') as f:
                f.write(json.dumps({
                    'claim_id': 'a' * 16, 'section_id': 'summary', 'text': 'x ' * 20,
                    'claim_type': 'factual', 'cited_source_ids': [bogus],
                    'evidence_ids': [], 'support_status': 'unverified',
                    'extraction_id': '2026-01-01T00:00:00', 'doc_position': 1,
                }) + '\n')
            result = subprocess.run(
                [sys.executable, SCRIPT, 'assign-display-numbers', '--dir', d, '--cited-order'],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn(bogus, result.stderr)


class TestExportBibliography(unittest.TestCase):
    def test_markdown_export(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://arxiv.org/abs/2305.14251',
                'title': 'FActScore',
                'authors': ['Min, S.', 'Krishna, K.'],
                'year': '2023',
                'source_type': 'academic',
            }), '--dir', d)

            out = run_cm('export-bibliography', '--dir', d, '--style', 'markdown')
            self.assertIn('[1]', out)
            self.assertIn('FActScore', out)
            self.assertIn('Min, S. & Krishna, K.', out)

    def test_markdown_export_format_no_link_no_double_period(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://example.com/paper',
                'title': 'A Study.',
                'authors': ['Smith, J.'],
                'year': '2024',
            }), '--dir', d)
            out = run_cm('export-bibliography', '--dir', d, '--style', 'markdown')
            out = out.rstrip('\n')
            self.assertEqual(out.splitlines()[0], '## Sources')
            self.assertEqual(
                out,
                '## Sources\n\n'
                '[1] Smith, J. (2024). "A Study". https://example.com/paper',
            )
            self.assertNotIn('](https', out)          # no markdown link
            self.assertNotIn('..', out)               # no double period
            self.assertNotIn('[A Study]', out)        # title not bracketed

    def test_markdown_export_missing_author_and_year(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://example.com/undated',
                'title': 'Undated Note',
            }), '--dir', d)
            out = run_cm('export-bibliography', '--dir', d, '--style', 'markdown')
            out = out.rstrip('\n')
            self.assertEqual(
                out,
                '## Sources\n\n'
                '[1] (n.d.). "Undated Note". https://example.com/undated',
            )

    def test_export_numbers_by_saved_map(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            first = run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://a.com/1', 'title': 'First',
            }), '--dir', d)['source_id']
            second = run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://b.com/2', 'title': 'Second',
            }), '--dir', d)['source_id']
            third = run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://c.com/3', 'title': 'Third',
            }), '--dir', d)['source_id']

            # A cited-order map covering only two sources, reversed.
            with open(os.path.join(d, 'display_numbers.json'), 'w') as f:
                json.dump({third: 1, first: 2}, f)

            out = run_cm('export-bibliography', '--dir', d, '--style', 'json')
            self.assertEqual([r['title'] for r in out], ['Third', 'First'])
            self.assertEqual([r['display_number'] for r in out], [1, 2])
            self.assertNotIn(second, [r['source_id'] for r in out])

    def test_json_export(self):
        with tempfile.TemporaryDirectory() as d:
            run_cm('init-run', '--out-dir', d, '--query', 'test')
            run_cm('register-source', '--json', json.dumps({
                'raw_url': 'https://example.com/paper',
                'title': 'Test Paper',
            }), '--dir', d)

            out = run_cm('export-bibliography', '--dir', d, '--style', 'json')
            self.assertEqual(len(out), 1)
            self.assertEqual(out[0]['display_number'], 1)
            self.assertEqual(out[0]['title'], 'Test Paper')


class TestRenumberReportHeadings(unittest.TestCase):
    """Epic 3 entry 3 (E3-R3, F10): renumber-report appends the standard
    '## Sources' heading (bibliography.py's STANDARD_HEADING) when the
    report has no bibliography, keeps an existing '## Sources' or legacy
    '## Bibliography' heading as written, and refuses a misnamed heading
    with one {"error": ...} JSON line carrying the shared rename message
    — exit 1, report and display_numbers.json untouched — where 418e47c
    appended a '## Bibliography' list beside the misnamed one, exit 0."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                        '..', 'scripts'))
        from bibliography import rename_message
        cls.rename_message = staticmethod(rename_message)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.report = os.path.join(self.tmpdir, 'report.md')
        self.map_path = os.path.join(self.tmpdir, 'display_numbers.json')
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'headings')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def register(self, url, title):
        return run_cm('register-source', '--json', json.dumps({
            'raw_url': url, 'title': title}), '--dir', self.tmpdir)['source_id']

    def write_claims(self, id_order):
        """claims.jsonl with one extraction row per source: doc order is
        the given cited order, so cited_order_map builds it as the new
        map (the same hand-written pattern TestAssignDisplayNumbers
        uses; extract and link are not needed to drive renumber)."""
        rows = []
        for pos, sid in enumerate(id_order, 1):
            rows.append(json.dumps({
                'claim_id': sid, 'section_id': 'summary',
                'text': f'Claim {pos} of the heading test run.',
                'claim_type': 'factual', 'cited_source_ids': [sid],
                'evidence_ids': [], 'support_status': 'unverified',
                'extraction_id': '2026-01-01T00:00:00',
                'doc_position': pos,
            }))
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            f.write('\n'.join(rows) + '\n')

    def read_bytes(self, path):
        with open(path, 'rb') as f:
            return f.read()

    def test_references_heading_refused_nothing_written(self):
        """Entry 1's '## References' fixture: 418e47c exited 0 and left
        the '## References' list plus an appended '## Bibliography' list."""
        here = os.path.dirname(os.path.abspath(__file__))
        fixture = os.path.join(here, 'fixtures', 'sources_heading',
                               'quick_brief_references.md')
        sids = [self.register(url, title) for url, title in (
            ('https://example.org/drip-water-use',
             'Drip versus sprinkler water use in small plots'),
            ('https://example.org/foliar-disease',
             'Foliar disease under overhead watering'),
            ('https://example.org/drip-trial',
             "A community garden's two-season drip trial"),
        )]
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(fixture, 'rb') as f:
            fixture_bytes = f.read()
        with open(self.report, 'wb') as f:
            f.write(fixture_bytes)
        self.write_claims(sids)
        before_report = self.read_bytes(self.report)
        before_map = self.read_bytes(self.map_path)

        result = run_cm_raw('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertNotIn('Traceback', result.stderr)
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, result.stderr)
        self.assertEqual(json.loads(lines[0])['error'],
                         self.rename_message('## References'))
        self.assertIn('rename it to "## Sources"', json.loads(lines[0])['error'])
        self.assertEqual(self.read_bytes(self.report), before_report)
        self.assertEqual(self.read_bytes(self.map_path), before_map)
        self.assertNotIn(b'## Bibliography', self.read_bytes(self.report))

    def test_no_bibliography_gains_one_sources_list(self):
        first = self.register('https://example.com/first', 'First source')
        second = self.register('https://example.com/second', 'Second source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The second source leads the evidence in this headingless report [2].\n'
                'The first source follows it in the citation order of this report [1].\n'
            )
        # Cited order (second cited first) reverses the registration order,
        # so the renumbering itself is visible in body and bibliography.
        self.write_claims([second, first])
        ren = run_cm('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(ren['status'], 'ok')
        self.assertEqual(ren['display_numbers'], {second: 1, first: 2})
        with open(self.report) as f:
            text = f.read()
        self.assertNotIn('## Bibliography', text)
        self.assertEqual(
            text,
            '# Brief\n\n## Summary\n\n'
            'The second source leads the evidence in this headingless report [1].\n'
            'The first source follows it in the citation order of this report [2].\n'
            '\n## Sources\n\n'
            '[1] (n.d.). "Second source". https://example.com/second\n'
            '[2] (n.d.). "First source". https://example.com/first\n'
        )

    def test_legacy_bibliography_heading_kept_as_written(self):
        first = self.register('https://example.com/first', 'First source')
        second = self.register('https://example.com/second', 'Second source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The second source leads the evidence in this legacy report [2].\n'
                'The first source follows it in the citation order of this report [1].\n'
                '\n## Bibliography\n\n'
                '[1] First. https://example.com/first\n'
                '[2] Second. https://example.com/second\n'
            )
        self.write_claims([second, first])
        ren = run_cm('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(ren['status'], 'ok')
        with open(self.report) as f:
            text = f.read()
        # The authored legacy heading stays as written; one section, one list.
        self.assertEqual(text.count('## Bibliography'), 1)
        self.assertNotIn('## Sources', text)
        self.assertEqual(
            text,
            '# Brief\n\n## Summary\n\n'
            'The second source leads the evidence in this legacy report [1].\n'
            'The first source follows it in the citation order of this report [2].\n'
            '\n## Bibliography\n\n'
            '[1] (n.d.). "Second source". https://example.com/second\n'
            '[2] (n.d.). "First source". https://example.com/first\n'
        )

    def test_sources_report_with_body_references_section_renumbers(self):
        """misnamed_heading never fires when an accepted heading exists:
        a body '## References' section in a valid report stays body text
        (the ## References twin of the accepted-heading rule in
        bibliography.py's tests)."""
        first = self.register('https://example.com/first', 'First source')
        second = self.register('https://example.com/second', 'Second source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The second source leads the evidence in this mixed report [2].\n'
                'The first source follows it in the citation order of this report [1].\n'
                '\n## Sources\n\n'
                '[1] First. https://example.com/first\n'
                '[2] Second. https://example.com/second\n'
                '\n## References\n\n'
                'Prose notes that name no markers.\n'
            )
        self.write_claims([second, first])
        ren = run_cm('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(ren['status'], 'ok')
        with open(self.report) as f:
            text = f.read()
        self.assertEqual(text.count('## Sources'), 1)
        self.assertIn('## References', text)  # tail preserved untouched
        self.assertIn('Prose notes that name no markers.', text)
        self.assertNotIn('## Bibliography', text)

    def test_sources_of_funding_subsection_never_trips_the_heading_rule(self):
        """'### Sources of funding' is neither an accepted nor a misnamed
        heading (exact '## ' names only): renumber proceeds, and the
        regeneration keeps its 418e47c shape."""
        first = self.register('https://example.com/first', 'First source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The first source carries this funding-note report [1].\n'
                '\n## Bibliography\n\n'
                '[1] First. https://example.com/first\n'
                '\n### Sources of funding\n\n'
                'No funding to declare.\n'
            )
        self.write_claims([first])
        ren = run_cm('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(ren['status'], 'ok')
        with open(self.report) as f:
            text = f.read()
        self.assertEqual(text.count('## Bibliography'), 1)
        self.assertIn('[1] (n.d.). "First source". https://example.com/first',
                      text)

    def test_two_source_lists_refused_nothing_written(self):
        """A report with both accepted headings already holds two source
        lists; 418e47c regenerated the first and left the second as a
        stale copy, exit 0. E3-R3: renumber never leaves two lists."""
        first = self.register('https://example.com/first', 'First source')
        second = self.register('https://example.com/second', 'Second source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The second source leads the evidence in this doubled report [2].\n'
                'The first source follows it in the citation order of this report [1].\n'
                '\n## Sources\n\n'
                '[1] First. https://example.com/first\n'
                '[2] Second. https://example.com/second\n'
                '\n## Bibliography\n\n'
                '[1] First. https://example.com/first\n'
                '[2] Second. https://example.com/second\n'
            )
        self.write_claims([second, first])
        before_report = self.read_bytes(self.report)
        before_map = self.read_bytes(self.map_path)
        result = run_cm_raw('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertNotIn('Traceback', result.stderr)
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, result.stderr)
        error = json.loads(lines[0])['error']
        self.assertIn('"## Sources", "## Bibliography"', error)
        self.assertIn('keep one, headed "## Sources"', error)
        self.assertEqual(self.read_bytes(self.report), before_report)
        self.assertEqual(self.read_bytes(self.map_path), before_map)

    def test_fenced_second_heading_is_not_a_second_list(self):
        """A '## Bibliography' line inside a code fence is not a heading
        (bibliography.py's code-fence rule), so it never trips the
        two-lists refusal."""
        first = self.register('https://example.com/first', 'First source')
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The first source carries this fenced-example report [1].\n\n'
                '```markdown\n## Bibliography\n```\n'
                '\n## Sources\n\n'
                '[1] First. https://example.com/first\n'
            )
        self.write_claims([first])
        ren = run_cm('renumber-report', '--dir', self.tmpdir)
        self.assertEqual(ren['status'], 'ok')

    def test_help_lists_exit_codes(self):
        result = run_cm_raw('renumber-report', '--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes:', result.stdout)
        self.assertIn('misnamed', result.stdout)
        self.assertNotIn('E3-R', result.stdout)


class TestRenumberKeepsAuthoredEntry(unittest.TestCase):
    """OB 3.5 (E3-R7, F12): when renumber-report rebuilds the Sources
    list, an entry whose registry row has no author keeps the author
    text the report's existing entry already showed — the text before
    its (YYYY)/(n.d.) group, found through the old display number — and
    year, title, publisher and URL follow the same never-lose rule; a
    row that has a field still wins. On ea850c0 the row alone rendered,
    so '[1] Wikipedia (2025).' became '[1] (2025).'."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.report = os.path.join(self.tmpdir, 'report.md')
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'keeps')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def register(self, payload):
        return run_cm('register-source', '--json', json.dumps(payload),
                      '--dir', self.tmpdir)['source_id']

    def write_claims(self, id_order):
        """claims.jsonl with one extraction row per source, doc order the
        given cited order (the hand-written pattern 3.3's headings class
        uses; extract and link are not needed to drive renumber)."""
        rows = []
        for pos, sid in enumerate(id_order, 1):
            rows.append(json.dumps({
                'claim_id': sid, 'section_id': 'summary',
                'text': f'Claim {pos} of the authored-entry test run.',
                'claim_type': 'factual', 'cited_source_ids': [sid],
                'evidence_ids': [], 'support_status': 'unverified',
                'extraction_id': '2026-01-01T00:00:00',
                'doc_position': pos,
            }))
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            f.write('\n'.join(rows) + '\n')

    def renumber(self):
        return run_cm_raw('renumber-report', '--dir', self.tmpdir)

    def read_report(self):
        with open(self.report) as f:
            return f.read()

    def write_report(self, sources_line):
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The first source carries this authored-entry report [1].\n'
                '\n## Sources\n\n' + sources_line + '\n'
            )

    def test_green_tea_author_kept_when_row_has_no_authors(self):
        """The review's F12 case: ea850c0 rewrote '[1] Wikipedia (2025).
        "Green tea". URL' to '[1] (2025). "Green tea". URL'."""
        sid = self.register({'raw_url': 'https://en.wikipedia.org/wiki/Green_tea',
                             'title': 'Green tea', 'year': '2025'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Wikipedia (2025). "Green tea". '
            'https://en.wikipedia.org/wiki/Green_tea\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] Wikipedia (2025). "Green tea". '
                      'https://en.wikipedia.org/wiki/Green_tea',
                      self.read_report())

    def test_registered_authors_replace_the_authored_text(self):
        """E3-R7: registered authors still win over the report's text."""
        sid = self.register({'raw_url': 'https://example.com/tea',
                             'title': 'Tea varieties', 'year': '2024',
                             'authors': ['Doe, J.']})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Wikipedia (2024). "Tea varieties". https://example.com/tea\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] Doe, J. (2024). "Tea varieties". '
                      'https://example.com/tea', self.read_report())
        self.assertNotIn('Wikipedia', self.read_report())

    def test_year_and_title_kept_when_row_lacks_them(self):
        sid = self.register({'raw_url': 'https://example.com/anon'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Anon Board (2021). "Field notes on spacing". '
            'https://example.com/anon\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] Anon Board (2021). "Field notes on spacing". '
                      'https://example.com/anon', self.read_report())

    def test_publisher_rendered_after_title_stripped_everywhere(self):
        """3.4's handoff: a stored '  Penguin ' renders stripped, in the
        same slot in renumber-report and export-bibliography output."""
        sid = self.register({'raw_url': 'https://example.com/book',
                             'title': 'Field guide', 'year': '2020',
                             'authors': ['Ives, B.'],
                             'publisher': '  Penguin '})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Ives, B. (2020). "Field guide". https://example.com/book\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = ('[1] Ives, B. (2020). "Field guide". Penguin. '
                    'https://example.com/book')
        self.assertIn(expected, self.read_report())
        exported = run_cm('export-bibliography', '--dir', self.tmpdir,
                          '--style', 'markdown')
        self.assertIn(expected, exported)

    def test_publisher_kept_from_authored_line_when_row_has_none(self):
        sid = self.register({'raw_url': 'https://example.com/hand',
                             'title': 'Handbook', 'year': '2019',
                             'authors': ['Lee, M.']})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Lee, M. (2019). "Handbook". Riverhead. '
            'https://example.com/hand\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] Lee, M. (2019). "Handbook". Riverhead. '
                      'https://example.com/hand', self.read_report())

    def test_line_without_year_group_keeps_nothing(self):
        """3.3's pinned shape: '[1] First. URL' carries no (YYYY)/(n.d.)
        group, so E3-R7 recognises no author and the entry comes from
        the row alone, exactly as before this entry."""
        sid = self.register({'raw_url': 'https://example.com/first',
                             'title': 'First source'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report('[1] First. https://example.com/first\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] (n.d.). "First source". https://example.com/first',
                      self.read_report())

    def test_retrieved_style_line_keeps_nothing(self):
        """The discovery-catalog fixture shape ('retrieved 2026-10-06')
        has no year group either, so its descriptive text never leaks
        into a kept author."""
        sid = self.register({'raw_url': 'https://github.com/laurent22/joplin',
                             'title': 'Joplin repo metrics'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] GitHub. Joplin repo metrics, retrieved 2026-10-06. '
            'https://github.com/laurent22/joplin\n')
        self.write_claims([sid])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] (n.d.). "Joplin repo metrics". '
                      'https://github.com/laurent22/joplin',
                      self.read_report())

    def test_bad_authors_shapes_never_crash_and_prior_author_kept(self):
        """deferred-work.md: 'authors': 5 (or true) crashed export-
        bibliography with TypeError, and renumber-report when the report
        cited the source. Both now render no author from the row; the
        report's own author text still survives the renumber (E3-R7)."""
        bad5 = self.register({'raw_url': 'https://example.com/bad5',
                              'title': 'Bad authors five', 'year': '2025',
                              'authors': 5})
        bad_true = self.register({'raw_url': 'https://example.com/badtrue',
                                  'title': 'Bad authors true', 'year': '2026',
                                  'authors': True})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        exported = run_cm_raw('export-bibliography', '--dir', self.tmpdir,
                              '--style', 'markdown')
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertNotIn('Traceback', exported.stderr)
        self.assertIn('[1] (2025). "Bad authors five". https://example.com/bad5',
                      exported.stdout)
        self.assertIn('[2] (2026). "Bad authors true". https://example.com/badtrue',
                      exported.stdout)
        self.write_report(
            '[1] Wikipedia (2025). "Bad authors five". '
            'https://example.com/bad5\n')
        self.write_claims([bad5])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn('[1] Wikipedia (2025). "Bad authors five". '
                      'https://example.com/bad5', self.read_report())

    def test_old_entry_for_another_source_stops_before_writing(self):
        """Backlog bug 6: the old entry is found through the old display
        number, so a list out of step with the map (or a reused number)
        puts another source's line there. Its URL names a different
        source than the row, so the report and the records disagree
        about what [N] means: renumber-report exits 1 with one JSON
        error naming every such number, both sources and the repair,
        and writes nothing. The result used to be dropped and the wrong
        source written with exit 0 (the test then pinned that silence)."""
        a = self.register({'raw_url': 'https://example.com/a',
                           'title': 'A title'})
        b = self.register({'raw_url': 'https://example.com/b',
                           'title': 'B title'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        report_text = (
            '# Brief\n\n## Summary\n\n'
            'The first source [1] and the second source [2].\n'
            '\n## Sources\n\n'
            '[1] Author Of B (2020). "B title". Pub B. '
            'https://example.com/b\n'
            '[2] Author Of A (2021). "A title". https://example.com/a\n')
        with open(self.report, 'w') as f:
            f.write(report_text)
        self.write_claims([b, a])
        map_path = os.path.join(self.tmpdir, 'display_numbers.json')
        with open(map_path, 'rb') as f:
            map_before = f.read()

        result = self.renumber()

        # one JSON error line, in the shape of the not_in_report error:
        # the sentence, then a list key with one record per mismatch
        assert_json_error_line(
            result,
            'disagrees with the saved display-number map',
            # every mismatched number, with the source the report lists
            # (and the number the map gives that source) ...
            '[1] the report lists B title (https://example.com/b), '
            'which the map numbers [2]',
            '[2] the report lists A title (https://example.com/a), '
            'which the map numbers [1]',
            # ... and the source the records give that number
            'the map gives [1] to A title (https://example.com/a)',
            'the map gives [2] to B title (https://example.com/b)',
            'nothing was written',
            # and how to repair it
            'Make the report and the map agree',
            're-run the chain from step 1',
            'renumber-report writes the bibliography',
            'correct display_numbers.json',
            're-run extract and link',
        )
        payload = json.loads(result.stderr.strip())
        self.assertEqual(set(payload), {'error', 'mismatches'})
        self.assertEqual([m['number'] for m in payload['mismatches']], [1, 2])
        self.assertEqual([m['report_source_id'] for m in payload['mismatches']],
                         [b, a])
        self.assertEqual([m['record_source_id'] for m in payload['mismatches']],
                         [a, b])
        self.assertEqual(payload['mismatches'][0]['report_url'],
                         'https://example.com/b')
        self.assertEqual(payload['mismatches'][0]['record_url'],
                         'https://example.com/a')
        # nothing written: the report and the map are byte-identical
        self.assertEqual(self.read_report(), report_text)
        with open(map_path, 'rb') as f:
            self.assertEqual(f.read(), map_before)

    def test_same_source_spelled_differently_still_keeps(self):
        """The mismatch guard compares canonical locators, so a doi:
        line for a doi.org row, or a URL without the row's tracking
        parameter or https scheme, is the same source and keeps."""
        doi = self.register({'raw_url': 'https://doi.org/10.1000/xyz',
                             'title': 'D'})
        web = self.register({'raw_url': 'https://example.com/p?utm_source=x',
                             'title': 'W'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(self.report, 'w') as f:
            f.write(
                '# Brief\n\n## Summary\n\n'
                'The doi source [1] and the web source [2].\n'
                '\n## Sources\n\n'
                '[1] Doi Author (2020). "D". doi:10.1000/xyz\n'
                '[2] Web Author (2019). "W". http://www.example.com/p\n')
        self.write_claims([doi, web])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.read_report()
        self.assertIn('[1] Doi Author (2020). "D". '
                      'https://doi.org/10.1000/xyz', text)
        self.assertIn('[2] Web Author (2019). "W". '
                      'https://example.com/p?utm_source=x', text)

    def test_renumber_twice_leaves_kept_text_stable(self):
        sid = self.register({'raw_url': 'https://en.wikipedia.org/wiki/Green_tea',
                             'title': 'Green tea', 'year': '2025'})
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        self.write_report(
            '[1] Wikipedia (2025). "Green tea". '
            'https://en.wikipedia.org/wiki/Green_tea\n')
        self.write_claims([sid])
        self.renumber()
        once = self.read_report()
        self.renumber()
        self.assertEqual(self.read_report(), once)


FILE_URL = 'file:///run/probe_log.md'
PROBE_TITLE = 'Probe log: endpoint requests'
# The shape renumber-report writes for the probe log's row: its author,
# year and title, the publisher the report's entry lends, the file URL.
PROBE_ENTRY = (f'[{{n}}] Operator (2026). "{PROBE_TITLE}". Homelab notes. '
               f'{FILE_URL}')


def write_cited_order_claims(tmpdir, id_order):
    """claims.jsonl with one extraction row per source, in the given
    cited order -- the shape extract and link leave behind."""
    rows = []
    for pos, sid in enumerate(id_order, 1):
        rows.append(json.dumps({
            'claim_id': sid, 'section_id': 'summary',
            'text': f'Claim {pos} of the out-of-step test run.',
            'claim_type': 'factual', 'cited_source_ids': [sid],
            'evidence_ids': [], 'support_status': 'unverified',
            'extraction_id': '2026-01-01T00:00:00',
            'doc_position': pos,
        }))
    with open(os.path.join(tmpdir, 'claims.jsonl'), 'w') as f:
        f.write('\n'.join(rows) + '\n')


class TestRenumberRefusesOutOfStepBibliography(unittest.TestCase):
    """Backlog bug 6: a report whose bibliography disagrees with the
    saved display-number map stops renumber-report before anything is
    written. On ec3ab97 the disagreement was seen (the old entry's URL
    named another source than the row) and dropped: the bibliography was
    rebuilt from the records and the chain exited 0 with a sentence
    citing a source its author never chose. A file:// locator was not
    even read as the entry's URL, so it escaped the check and landed in
    another source's publisher field.

    Here: the two shapes that reproduce it, and the proof that a
    bibliography renumber-report wrote itself never trips the stop --
    on a re-run, after a newly registered source is cited, after
    citations are reordered, and for a file:// source -- while the same
    runs refuse once the comparison is forced to answer "differs" (the
    check is armed on every one of those paths)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                        '..', 'scripts'))
        import citation_manager
        cls.cm = citation_manager

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.report = os.path.join(self.tmpdir, 'report.md')
        self.map_path = os.path.join(self.tmpdir, 'display_numbers.json')
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'out of step')

    def register(self, payload):
        return run_cm('register-source', '--json', json.dumps(payload),
                      '--dir', self.tmpdir)['source_id']

    def assign(self):
        run_cm('assign-display-numbers', '--dir', self.tmpdir)

    def renumber(self):
        return run_cm_raw('renumber-report', '--dir', self.tmpdir)

    @staticmethod
    def read(path):
        with open(path) as f:
            return f.read()

    @staticmethod
    def write(path, text):
        with open(path, 'w') as f:
            f.write(text)

    def run_inprocess(self, differs=None):
        """renumber-report through citation_manager.main() in-process; with
        ``differs`` given, _prior_describes_row is that function for the
        run. Returns (code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        old_argv, sys.argv = sys.argv, [
            'citation_manager', 'renumber-report', '--dir', self.tmpdir]
        patcher = (unittest.mock.patch.object(self.cm, '_prior_describes_row',
                                              differs)
                   if differs is not None else contextlib.nullcontext())
        try:
            with patcher, contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    self.cm.main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue()

    def http_source(self, name, year):
        return {'raw_url': f'https://example.com/{name.lower()}',
                'title': f'{name} title', 'year': year,
                'authors': [f'{name} Author']}

    def test_number_guessed_for_a_late_file_source_stops_naming_both_sources(self):
        """A run artifact registered late as a file:// source, cited under
        a number the map gives an uncited source in between. The entry's
        file:// locator is read as its URL, so the disagreement is seen:
        exit 1, [4] named with the probe log the report lists (which the
        map numbers [5]) and the source the records give, nothing
        written."""
        alpha = self.register(self.http_source('Alpha', '2024'))
        beta = self.register(self.http_source('Beta', '2023'))
        gamma = self.register(self.http_source('Gamma', '2022'))
        delta = self.register({
            'raw_url': 'https://example.com/delta',
            'title': 'Marginal notes in ticket trials', 'year': '2021',
            'authors': ['Delta Press']})
        self.assign()
        probe = self.register({'raw_url': FILE_URL, 'title': PROBE_TITLE,
                               'year': '2026', 'authors': ['Operator'],
                               'publisher': 'Homelab notes'})
        self.assign()   # keeps 1-4, numbers the probe log [5]
        report_text = (
            '# Brief\n\n## Summary\n\n'
            'Alpha carries the first point [1], beta the second [2] and '
            'gamma the third [3]. Every endpoint answered 500, as logged '
            'in `probe_log.md` [4].\n'
            '\n## Sources\n\n'
            '[1] Alpha Author (2024). "Alpha title". https://example.com/alpha\n'
            '[2] Beta Author (2023). "Beta title". https://example.com/beta\n'
            '[3] Gamma Author (2022). "Gamma title". https://example.com/gamma\n'
            + PROBE_ENTRY.format(n=4) + '\n')
        self.write(self.report, report_text)
        # the markers read through the map: [4] is delta's number
        write_cited_order_claims(self.tmpdir, [alpha, beta, gamma, delta])
        map_before = self.read(self.map_path)

        result = self.renumber()

        assert_json_error_line(
            result,
            '[4] the report lists ' + PROBE_TITLE + ' (' + FILE_URL + '), '
            'which the map numbers [5]',
            'the map gives [4] to Marginal notes in ticket trials '
            '(https://example.com/delta)',
            'nothing was written',
            'Make the report and the map agree',
            're-run the chain from step 1',
        )
        payload = json.loads(result.stderr.strip())
        self.assertEqual(len(payload['mismatches']), 1)
        self.assertEqual(payload['mismatches'][0], {
            'number': 4,
            'report_url': FILE_URL,
            'report_source_id': probe,
            'record_source_id': delta,
            'record_title': 'Marginal notes in ticket trials',
            'record_url': 'https://example.com/delta',
        })
        self.assertEqual(self.read(self.report), report_text)
        self.assertEqual(self.read(self.map_path), map_before)
        # the command's own help names the refusal (its epilog is
        # line-wrapped, so compare with the whitespace collapsed)
        help_text = ' '.join(run_cm_raw('renumber-report', '--help').stdout.split())
        self.assertIn('a different source than the saved map gives that '
                      'number', help_text)

    def test_entry_naming_an_unregistered_source_says_so(self):
        """The report's entry lists a source nothing registered: the error
        says that instead of inventing a number for it, and still names
        the source the records give that number."""
        a = self.register({'raw_url': 'https://example.com/a',
                           'title': 'A title'})
        b = self.register({'raw_url': 'https://example.com/b',
                           'title': 'B title'})
        self.assign()
        self.write(self.report, (
            '# Brief\n\n## Summary\n\n'
            'The first source [1] and something else [2].\n'
            '\n## Sources\n\n'
            '[1] A Author (2020). "A title". https://example.com/a\n'
            '[2] Someone (2021). "Not registered here". '
            'https://example.com/elsewhere\n'))
        write_cited_order_claims(self.tmpdir, [a, b])
        result = self.renumber()
        assert_json_error_line(
            result,
            '[2] the report lists no registered source '
            '(https://example.com/elsewhere), and the map gives [2] to '
            'B title (https://example.com/b)',
        )
        payload = json.loads(result.stderr.strip())
        self.assertEqual([m['number'] for m in payload['mismatches']], [2])
        self.assertIsNone(payload['mismatches'][0]['report_source_id'])
        self.assertEqual(payload['mismatches'][0]['record_source_id'], b)

    def test_sentence_punctuation_on_the_entry_url_decides_nothing(self):
        """A hand-written entry that ends like prose ('... https://x/a.')
        still names its own source, and still names another source when
        it does: the comparison reads the URL without its sentence
        punctuation, so the punctuation alone never stops the run."""
        a = self.register(self.http_source('A', '2024'))
        b = self.register(self.http_source('B', '2023'))
        c = self.register(self.http_source('C', '2022'))
        self.assign()
        head = ('# Brief\n\n## Summary\n\n'
                'A carries the first point [1], B the second [2] and C '
                'the third [3].\n\n## Sources\n\n')
        own = ('[1] A Author (2024). "A title". https://example.com/a.\n'
               '[2] B Author (2023). "B title". https://example.com/b;\n')
        # [3] names A's source, with the same prose punctuation
        self.write(self.report, head + own
                   + '[3] A Author (2024). "A title". https://example.com/a.\n')
        write_cited_order_claims(self.tmpdir, [a, b, c])
        result = self.renumber()
        assert_json_error_line(
            result,
            # only [3] disagrees, and the source it lists is recognised
            '[3] the report lists A title (https://example.com/a), '
            'which the map numbers [1]',
            'the map gives [3] to C title (https://example.com/c)',
            'its keys are the sources\' ids in sources.jsonl',
        )
        payload = json.loads(result.stderr.strip())
        self.assertEqual([m['number'] for m in payload['mismatches']], [3])
        self.assertEqual(payload['mismatches'][0]['report_source_id'], a)

        # with [3] naming its own source the same way, nothing is wrong
        self.write(self.report, head + own
                   + '[3] C Author (2022). "C title". https://example.com/c.\n')
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.read(self.report)
        self.assertIn('[1] A Author (2024). "A title". '
                      'https://example.com/a', text)
        self.assertIn('[3] C Author (2022). "C title". '
                      'https://example.com/c', text)

    SAME_SOURCE_SPELLINGS = (
        # (registered raw_url, the URL the report's entry carries)
        ('https://example.com/p', 'http://www.example.com/p/'),
        ('https://example.com/p?id=2&b=1', 'https://example.com/p?b=1&id=2'
                                           '&utm_source=x'),
        ('https://example.com/p', 'https://EXAMPLE.com:443/p#top'),
        ('https://example.com/caf%C3%A9', 'https://example.com/café'),
        ('https://example.com/café', 'https://example.com/caf%c3%a9'),
        ('https://example.com/~u', 'https://example.com/%7Eu'),
        ('https://doi.org/10.1000/ABC.1', 'doi:10.1000/abc.1'),
        ('doi:10.1000/abc', 'https://dx.doi.org/10.1000/ABC'),
        ('10.1000/abc', 'doi:10.1000/abc'),
        ('https://arxiv.org/abs/2305.14251', 'https://arxiv.org/pdf/2305.14251'),
        ('https://arxiv.org/abs/2305.14251',
         'https://arxiv.org/pdf/2305.14251v2.pdf'),
        ('https://arxiv.org/abs/2305.14251v1',
         'https://arxiv.org/abs/2305.14251v3'),
        ('arxiv:2305.14251', 'https://export.arxiv.org/abs/2305.14251v2'),
        ('https://arxiv.org/abs/hep-th/9901001',
         'https://arxiv.org/pdf/hep-th/9901001'),
    )
    DIFFERENT_SOURCES = (
        ('https://example.com/p', 'https://example.com/q'),
        ('https://example.com/p', 'https://example.com/P'),
        ('https://example.com/p?id=1', 'https://example.com/p?id=2'),
        ('https://doi.org/10.1000/abc', 'doi:10.1000/abd'),
        ('https://arxiv.org/abs/2305.14251', 'https://arxiv.org/pdf/2305.14252'),
        ('https://arxiv.org/abs/2305.14251', 'https://example.com/pdf/2305.14251'),
        ('file:///run/x.md', 'file:///run/y.md'),
        ('file:///run/x.md', 'https://example.com/run/x.md'),
    )

    def test_one_source_in_another_spelling_never_stops_the_run(self):
        """The stop is for a report that names another source, not one
        that spells the same source differently: http and https, www, a
        trailing slash, tracking parameters, a fragment, the default
        port, percent-encoding in any hex case, DOI letter case and the
        doi:/doi.org forms, and arXiv abstract, PDF and versioned
        addresses all name one source, and a different path, query
        value, DOI, arXiv number or file does not."""
        for raw, written in self.SAME_SOURCE_SPELLINGS:
            row = {'raw_url': raw,
                   'canonical_locator': self.cm.canonicalize_locator(raw)}
            prior = self.cm._parse_prior_entry(
                f'Author (2020). "Title". {written}')
            with self.subTest(registered=raw, entry=written):
                self.assertEqual(prior['url'], written)
                self.assertTrue(self.cm._prior_describes_row(prior, row))
        for raw, written in self.DIFFERENT_SOURCES:
            row = {'raw_url': raw,
                   'canonical_locator': self.cm.canonicalize_locator(raw)}
            prior = self.cm._parse_prior_entry(
                f'Author (2020). "Title". {written}')
            with self.subTest(registered=raw, entry=written):
                self.assertFalse(self.cm._prior_describes_row(prior, row))

    def test_spellings_through_the_command_pass_and_a_swap_in_them_stops(self):
        """The same, end to end: two sources whose entries are spelled
        another way (a DOI in the other case and form, an arXiv PDF
        address) pass; the same entries swapped between the two numbers
        stop naming the source each entry lists."""
        doi = self.register({'raw_url': 'https://doi.org/10.1000/ABC',
                             'title': 'Doi title', 'year': '2022',
                             'authors': ['Doe Author']})
        arx = self.register({'raw_url': 'https://arxiv.org/abs/2305.14251',
                             'title': 'Arx title', 'year': '2023',
                             'authors': ['Arx Author']})
        self.assign()
        head = ('# Brief\n\n## Summary\n\n'
                'The paper carries the first point [1] and the preprint the '
                'second [2].\n\n## Sources\n\n')
        entry_doi = 'Doe Author (2022). "Doi title". doi:10.1000/abc\n'
        entry_arx = ('Arx Author (2023). "Arx title". '
                     'https://arxiv.org/pdf/2305.14251v2\n')
        write_cited_order_claims(self.tmpdir, [doi, arx])
        self.write(self.report, head + '[1] ' + entry_doi
                   + '[2] ' + entry_arx)
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('[1] Doe Author (2022). "Doi title". '
                      'https://doi.org/10.1000/ABC', self.read(self.report))
        self.assertIn('https://arxiv.org/abs/2305.14251',
                      self.read(self.report))

        self.write(self.report, head + '[1] ' + entry_arx
                   + '[2] ' + entry_doi)
        swapped = self.read(self.report)
        result = self.renumber()
        assert_json_error_line(
            result,
            '[1] the report lists Arx title (https://arxiv.org/abs/2305.14251)'
            ', which the map numbers [2]',
            '[2] the report lists Doi title (https://doi.org/10.1000/ABC)'
            ', which the map numbers [1]',
        )
        self.assertEqual(self.read(self.report), swapped)

    def test_file_url_entry_round_trips_through_renumber(self):
        """A file:// locator is the entry's URL: the entry renumber-report
        writes back is byte for byte the one it read. Before the fix the
        URL stayed in the publisher segment and came out twice, growing
        on every run."""
        probe = self.register({'raw_url': FILE_URL, 'title': PROBE_TITLE,
                               'year': '2026', 'authors': ['Operator']})
        self.assign()
        entry = PROBE_ENTRY.format(n=1)
        report_text = ('# Brief\n\n## Summary\n\n'
                       'Every endpoint answered 500 [1].\n'
                       '\n## Sources\n\n' + entry + '\n')
        self.write(self.report, report_text)
        write_cited_order_claims(self.tmpdir, [probe])

        result = self.renumber()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.report), report_text)

    def test_bibliography_renumber_wrote_never_trips_the_stop(self):
        """The guard: every bibliography below is renumber-report's own.
        A plain re-run, a newly registered source cited at its next free
        number, reordered citations and a file:// source all pass with
        the comparison as shipped; with it forced to answer "differs"
        the same report refuses, naming every cited number -- so the
        pass is the comparison's verdict, not a path that skips it."""
        a = self.register(self.http_source('A', '2024'))
        b = self.register(self.http_source('B', '2023'))
        c = self.register(self.http_source('C', '2022'))
        self.assign()
        self.write(self.report, (
            '# Brief\n\n## Summary\n\n'
            'C carries the opening point [3]. A carries the second [1]. '
            'B carries the third [2].\n'
            '\n## Sources\n\n'
            '[1] A Author (2024). "A title". https://example.com/a\n'
            '[2] B Author (2023). "B title". https://example.com/b\n'
            '[3] C Author (2022). "C title". https://example.com/c\n'))
        write_cited_order_claims(self.tmpdir, [c, a, b])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        made = self.read(self.report)
        self.assertIn('[1] C Author (2022). "C title". https://example.com/c',
                      made)

        # (a) a plain re-run
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('disagrees', result.stderr)
        self.assertEqual(self.read(self.report), made)

        # (b) sentences moved so A is cited first: markers stay in the
        # saved numbering (A is [2] there), claims follow the new order
        moved = made.replace(
            'C carries the opening point [1]. A carries the second [2]. '
            'B carries the third [3].',
            'A carries the opening point [2]. B carries the second [3]. '
            'C carries the third [1].')
        self.assertNotEqual(moved, made)
        self.write(self.report, moved)
        write_cited_order_claims(self.tmpdir, [a, b, c])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('disagrees', result.stderr)
        reordered = self.read(self.report)
        self.assertIn('A carries the opening point [1]. B carries the '
                      'second [2]. C carries the third [3].', reordered)
        self.assertIn('[1] A Author (2024). "A title". '
                      'https://example.com/a', reordered)
        self.assertIn('[3] C Author (2022). "C title". '
                      'https://example.com/c', reordered)

        # (c) a source registered after the renumber: the map gives it
        # the next free number, the author cites it there
        d = self.register(self.http_source('D', '2021'))
        self.assign()
        self.assertEqual(json.loads(self.read(self.map_path))[d], 4)
        grown = reordered.replace(
            'C carries the third [3].',
            'C carries the third [3]. D carries the last point [4].')
        grown = grown.rstrip('\n') + (
            '\n[4] D Author (2021). "D title". https://example.com/d\n')
        self.write(self.report, grown)
        write_cited_order_claims(self.tmpdir, [a, b, c, d])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('disagrees', result.stderr)
        with_d = self.read(self.report)
        self.assertIn('D carries the last point [4].', with_d)
        self.assertIn('[4] D Author (2021). "D title". '
                      'https://example.com/d', with_d)

        # (d) a file:// source registered after that, cited at its
        # number with a hand-written entry in the export form
        probe = self.register({'raw_url': FILE_URL, 'title': PROBE_TITLE,
                               'year': '2026', 'authors': ['Operator']})
        self.assign()
        self.assertEqual(json.loads(self.read(self.map_path))[probe], 5)
        final = with_d.replace(
            'D carries the last point [4].',
            'D carries the last point [4]. Every endpoint answered 500, '
            'as logged in `probe_log.md` [5].')
        final = final.rstrip('\n') + '\n' + PROBE_ENTRY.format(n=5) + '\n'
        self.write(self.report, final)
        write_cited_order_claims(self.tmpdir, [a, b, c, d, probe])
        result = self.renumber()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('disagrees', result.stderr)
        last = self.read(self.report)
        self.assertIn(PROBE_ENTRY.format(n=5), last)
        # the file URL is the entry's URL: once, at the end
        self.assertEqual(last.count(FILE_URL), 1)
        self.assertIn('"{}". Homelab notes. {}'.format(PROBE_TITLE, FILE_URL),
                      last)

        # armed: the same tool-made bibliography, the comparison forced
        # to answer "differs" -- the refusal comes, for every number
        code, _out, err = self.run_inprocess(
            differs=lambda prior, src: False)
        self.assertEqual(code, 1, err)
        payload = json.loads(err.strip())
        self.assertEqual(set(payload), {'error', 'mismatches'})
        self.assertIn('disagrees with the saved display-number map',
                      payload['error'])
        self.assertEqual([m['number'] for m in payload['mismatches']],
                         [1, 2, 3, 4, 5])
        # and the refusal wrote nothing
        self.assertEqual(self.read(self.report), last)


class TestFormatBibEntryGuards(unittest.TestCase):
    """Unit pins for _format_bib_entry and _parse_prior_entry (OB 3.5):
    the crash guard for truthy non-list, non-string authors, the string
    shape 3.4's warning predicate mirrors, the never-lose fallbacks, and
    the prior parse's shapes (only the (YYYY)/(n.d.) form parses)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                        '..', 'scripts'))
        from citation_manager import _format_bib_entry, _parse_prior_entry
        cls.fmt = staticmethod(_format_bib_entry)
        cls.parse = staticmethod(_parse_prior_entry)

    def test_non_list_non_string_authors_render_no_author(self):
        src = {'title': 'T', 'year': 2024, 'raw_url': 'https://e.com/x'}
        for bad in (5, True, {'name': 'X'}):
            with self.subTest(authors=bad):
                self.assertEqual(self.fmt(1, dict(src, authors=bad)),
                                 '[1] (2024). "T". https://e.com/x')

    def test_string_authors_render_as_the_string(self):
        # OB 3.11 reverses the render 3.4/3.5 pinned: a string author is
        # one name, not a list of characters ("Wikipedia", never
        # "W et al."), because a register-source caller passing a plain
        # string means the whole string as the author. 3.4's no-warning
        # pin mirrors this render; keep them agreeing.
        self.assertEqual(
            self.fmt(1, {'authors': 'Wikipedia', 'title': 'T', 'year': 2024,
                         'raw_url': 'https://e.com/x'}),
            '[1] Wikipedia (2024). "T". https://e.com/x')

    def test_prior_fields_fill_only_the_gaps(self):
        prior = self.parse('Wikipedia (2025). "Green tea". https://e.com/g')
        self.assertEqual(
            self.fmt(1, {'raw_url': 'https://e.com/g'}, prior),
            '[1] Wikipedia (2025). "Green tea". https://e.com/g')
        self.assertEqual(
            self.fmt(1, {'authors': ['Doe, J.'], 'year': 2020,
                         'title': 'Own title', 'raw_url': 'https://e.com/o'},
                     prior),
            '[1] Doe, J. (2020). "Own title". https://e.com/o')

    def test_prior_url_and_publisher_kept_when_row_has_none(self):
        prior = self.parse('Anon (2021). "Notes". Penguin. https://e.com/n')
        self.assertEqual(
            self.fmt(2, {'title': 'Notes', 'year': 2021}, prior),
            '[2] Anon (2021). "Notes". Penguin. https://e.com/n')

    def test_publisher_is_stripped_and_after_the_title(self):
        self.assertEqual(
            self.fmt(1, {'title': 'Guide', 'year': 2020,
                         'publisher': '  Penguin ',
                         'raw_url': 'https://e.com/g'}),
            '[1] (2020). "Guide". Penguin. https://e.com/g')
        # A stored trailing period must not double up after the slot's
        # own period (the entry's no-double-period rule).
        self.assertEqual(
            self.fmt(1, {'title': 'Guide', 'year': 2020,
                         'publisher': 'Penguin.',
                         'raw_url': 'https://e.com/g'}),
            '[1] (2020). "Guide". Penguin. https://e.com/g')
        self.assertEqual(
            self.fmt(2, {'title': 'Bare', 'year': 2020,
                         'raw_url': 'https://e.com/b'}),
            '[2] (2020). "Bare". https://e.com/b')

    def test_parse_prior_entry_shapes(self):
        self.assertEqual(
            self.parse('Wikipedia (2025). "Green tea". https://e.com/g'),
            {'author': 'Wikipedia', 'year': '2025', 'title': 'Green tea',
             'publisher': '', 'url': 'https://e.com/g'})
        # The review's unquoted form (sources_heading fixture): the
        # remainder after the URL token is the title, not a publisher.
        p = self.parse('Merriam, L. (2024). Drip versus sprinkler water '
                       'use in small plots. https://e.org/drip-water-use')
        self.assertEqual((p['author'], p['year'],
                          p['title'], p['publisher']),
                         ('Merriam, L.', '2024',
                          'Drip versus sprinkler water use in small plots',
                          ''))
        # n.d. keeps no year; an author-less line keeps no author.
        self.assertEqual(self.parse('(2025). "Green tea". https://e.com/g'),
                         {'author': '', 'year': '2025', 'title': 'Green tea',
                          'publisher': '', 'url': 'https://e.com/g'})
        self.assertEqual(self.parse('Gamma (n.d.). "Notes". https://e.com/x'),
                         {'author': 'Gamma', 'year': '', 'title': 'Notes',
                          'publisher': '', 'url': 'https://e.com/x'})
        # Publisher slot between a quoted title and the URL (the shape
        # build_render_model.py reads as the publisher).
        p = self.parse('Mesa, A. (2021). "Field Measurements". Journal of '
                       'Coastal Dynamics. https://doi.org/10.48550/x')
        self.assertEqual((p['title'], p['publisher'], p['url']),
                         ('Field Measurements', 'Journal of Coastal Dynamics',
                          'https://doi.org/10.48550/x'))
        empty = {'author': '', 'year': '', 'title': '', 'publisher': '',
                 'url': ''}
        self.assertEqual(self.parse('First. https://e.com/first'), empty)
        self.assertEqual(
            self.parse('GitHub. Joplin repo metrics, retrieved 2026-10-06. '
                       'https://github.com/x'), empty)
        # An unclosed quote is not a quoted title (review patch): the
        # stray quote must not leak into the title, or a renumbered
        # entry would gain a doubled quote and drift on every re-run.
        self.assertEqual(
            self.parse('Wikipedia (2025). "Green tea https://e.com/g'),
            {'author': 'Wikipedia', 'year': '2025', 'title': 'Green tea',
             'publisher': '', 'url': 'https://e.com/g'})

    def test_title_with_inner_quotes_stays_whole(self):
        """3.5 review: the first later quote used to close the title, so
        '"A "nested" quote".' rendered '"A". nested" quote".' with stray
        quotes. The closing quote is the one '.' (or the end) follows."""
        p = self.parse('O\'Brien (2024). "A "nested" quote". '
                       'Pub. https://e.com/b')
        self.assertEqual((p['title'], p['publisher'], p['url']),
                         ('A "nested" quote', 'Pub', 'https://e.com/b'))
        self.assertEqual(
            self.fmt(1, {'raw_url': 'https://e.com/b'}, p),
            '[1] O\'Brien (2024). "A "nested" quote". Pub. https://e.com/b')
        # A quoted title with no period after it still closes.
        p = self.parse('Smith (2024) "No period" https://e.com/c')
        self.assertEqual((p['title'], p['url']),
                         ('No period', 'https://e.com/c'))

    def test_parse_prior_entry_reads_any_scheme_url(self):
        """Backlog bug 6: a last token with any scheme followed by '://'
        is the entry's URL. A file:// path used to stay in the publisher
        segment (and left the entry with no URL, which the mismatch
        guard trusts)."""
        from citation_manager import _prior_describes_row
        p = self.parse('Operator (2026). "Probe log". Homelab notes. '
                       'file:///run/probe_log.md')
        self.assertEqual((p['title'], p['publisher'], p['url']),
                         ('Probe log', 'Homelab notes',
                          'file:///run/probe_log.md'))
        p = self.parse('Archive (2020). "Dump". ftp://example.org/dump.tar')
        self.assertEqual((p['publisher'], p['url']),
                         ('', 'ftp://example.org/dump.tar'))
        p = self.parse('Mesa, A. (2021). "Field". Bucket. s3://bucket/key')
        self.assertEqual((p['publisher'], p['url']),
                         ('Bucket', 's3://bucket/key'))
        # the bare doi:/arxiv: forms still parse
        p = self.parse('Doi Author (2020). "D". doi:10.1000/xyz')
        self.assertEqual(p['url'], 'doi:10.1000/xyz')
        # ... so the comparison sees a file:// entry: it describes its
        # own row and names another source against any other row
        file_entry = self.parse('Operator (2026). "Probe log". Homelab '
                                'notes. file:///run/probe_log.md')
        probe_row = {'title': 'Probe log',
                     'raw_url': 'file:///run/probe_log.md',
                     'canonical_locator': 'file:///run/probe_log.md'}
        other_row = {'title': 'Other source',
                     'raw_url': 'https://example.com/other',
                     'canonical_locator': 'https://example.com/other'}
        self.assertTrue(_prior_describes_row(file_entry, probe_row))
        self.assertFalse(_prior_describes_row(file_entry, other_row))
        # an entry with no locator at all is still trusted
        self.assertTrue(_prior_describes_row(self.parse('Anon (2020). "T"'),
                                             other_row))


class TestCanonicalization(unittest.TestCase):
    """Unit tests for canonicalize_locator without running the CLI."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        from citation_manager import canonicalize_locator, compute_source_id
        cls.canonicalize = staticmethod(canonicalize_locator)
        cls.compute_id = staticmethod(compute_source_id)

    def test_doi_from_url(self):
        canonicalize_locator = self.canonicalize
        self.assertEqual(
            canonicalize_locator('https://doi.org/10.1038/s41586-023-06745-9'),
            'doi:10.1038/s41586-023-06745-9',
        )
        self.assertEqual(
            canonicalize_locator('https://dx.doi.org/10.1234/test.'),
            'doi:10.1234/test',
        )

    def test_arxiv_from_url(self):
        canonicalize_locator = self.canonicalize
        self.assertEqual(
            canonicalize_locator('https://arxiv.org/abs/2305.14251v2'),
            'arxiv:2305.14251v2',
        )
        self.assertEqual(
            canonicalize_locator('arxiv:2401.15884'),
            'arxiv:2401.15884',
        )

    def test_url_strips_tracking(self):
        canonicalize_locator = self.canonicalize
        result = canonicalize_locator('https://Example.Com/page?utm_source=x&key=val')
        self.assertNotIn('utm_source', result)
        self.assertIn('key=val', result)
        self.assertTrue(result.startswith('https://example.com'))

    def test_url_strips_fragment(self):
        canonicalize_locator = self.canonicalize
        result = canonicalize_locator('https://example.com/page#section')
        self.assertNotIn('#section', result)

    def test_url_strips_trailing_slash(self):
        canonicalize_locator = self.canonicalize
        result = canonicalize_locator('https://example.com/page/')
        self.assertFalse(result.endswith('/'))


class TestDamagedStoreLines(unittest.TestCase):
    """Epic 6 story 3 (E6-R3), as the reviewer extended it to this
    script: assign-display-numbers (plain and --cited-order),
    export-bibliography and renumber-report read sources.jsonl and
    claims.jsonl through jsonl_helpers.read_jsonl_guarded, so a line
    that is valid JSON but not an object -- a string, a number, a
    boolean, an array or null -- or a line that does not parse is the
    register-source error contract (assert_json_error_line): exit 1,
    stdout empty, one {"error": ...} line on stderr naming the store
    file and its 1-based line number, no traceback, nothing written.
    The lenient read_jsonl came before: the row reached row.get and the
    command crashed with AttributeError (gate chain step 1 reported a
    crashed step with the traceback echoed). An absent store keeps its
    rule: the guarded reader reads a missing file as empty."""

    DAMAGED = (('"a string"', 'string'), ('42', 'number'),
               ('true', 'boolean'), ('[1, 2]', 'list'), ('null', 'null'))

    # (the command's own tokens, the subcommand its error names, the
    # stores it reads)
    COMMANDS = (
        (('assign-display-numbers',), 'assign-display-numbers',
         ('sources.jsonl',)),
        (('assign-display-numbers', '--cited-order', '--force'),
         'assign-display-numbers', ('sources.jsonl', 'claims.jsonl')),
        (('export-bibliography', '--style', 'markdown'),
         'export-bibliography', ('sources.jsonl',)),
        (('renumber-report',), 'renumber-report',
         ('sources.jsonl', 'claims.jsonl')),
    )

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'damaged')
        self.sid = run_cm('register-source', '--json', json.dumps({
            'raw_url': 'https://example.com/damaged', 'title': 'Damaged',
        }), '--dir', self.tmpdir)['source_id']
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            f.write(json.dumps({
                'claim_id': 'a' * 16, 'section_id': 'summary',
                'text': 'x ' * 20, 'claim_type': 'factual',
                'cited_source_ids': [self.sid], 'evidence_ids': [],
                'support_status': 'unverified',
                'extraction_id': '2026-01-01T00:00:00', 'doc_position': 1,
            }) + '\n')
        with open(os.path.join(self.tmpdir, 'report.md'), 'w') as f:
            f.write('# Damaged\n\nA claim [1].\n')
        # every file as setUp left it, so each case starts clean
        self.pristine = {}
        for name in os.listdir(self.tmpdir):
            with open(os.path.join(self.tmpdir, name), 'rb') as f:
                self.pristine[name] = f.read()

    def damage(self, store, damaged_line):
        """Every file back as setUp left it, then the store rewritten as
        a blank line, its good lines, then the damaged line: blank lines
        never shift the count. Returns the damaged line's 1-based
        number."""
        for name, content in self.pristine.items():
            with open(os.path.join(self.tmpdir, name), 'wb') as f:
                f.write(content)
        good = self.pristine[store].decode('utf-8')
        with open(os.path.join(self.tmpdir, store), 'w') as f:
            f.write('\n' + good + damaged_line + '\n')
        return good.count('\n') + 2

    def tree_state(self):
        state = {}
        for name in sorted(os.listdir(self.tmpdir)):
            path = os.path.join(self.tmpdir, name)
            if os.path.isfile(path):
                st = os.stat(path)
                state[name] = (st.st_size, st.st_mtime_ns)
        return state

    def assert_refused(self, args, store, line_no, reason_head, rerun):
        """The command exits 1 with the one JSON error line -- '<store>
        is malformed (line <n> <reason_head>...); fix the file or
        re-create the run, then run <rerun> again' -- and the run
        folder is untouched."""
        before = self.tree_state()
        result = run_cm_raw(*args, '--dir', self.tmpdir)
        error = assert_json_error_line(result)
        self.assertTrue(error.startswith(
            f'{os.path.join(self.tmpdir, store)} is malformed '
            f'(line {line_no} {reason_head}'), error)
        self.assertTrue(error.endswith(
            f'; fix the file or re-create the run, then run {rerun} again'),
            error)
        self.assertEqual(self.tree_state(), before)

    def test_damaged_line_is_one_json_error_naming_store_and_line(self):
        # every command, every store it reads, every non-object shape:
        # the error names the store path, the line and the JSON type
        for args, rerun, stores in self.COMMANDS:
            for store in stores:
                for damaged, json_type in self.DAMAGED:
                    with self.subTest(command=rerun, args=args, store=store,
                                      line=damaged):
                        line_no = self.damage(store, damaged)
                        self.assert_refused(
                            args, store, line_no,
                            f'is not a JSON object (it is a JSON {json_type}))',
                            rerun)

    def test_unparsable_line_keeps_is_malformed_and_gains_the_line(self):
        for args, rerun, stores in self.COMMANDS:
            for store in stores:
                with self.subTest(command=rerun, args=args, store=store):
                    line_no = self.damage(store, '{oops')
                    self.assert_refused(
                        args, store, line_no,
                        'is not valid JSON Lines (', rerun)

    def test_plain_mode_does_not_read_claims(self):
        # registration-order mode reads sources.jsonl only: a damaged
        # claims.jsonl is not its business, and the map prints as before
        self.damage('claims.jsonl', 'null')
        result = run_cm_raw('assign-display-numbers', '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), {self.sid: 1})

    def test_missing_claims_store_keeps_its_own_error(self):
        # read_jsonl_guarded reads a missing store as empty, so an absent
        # claims.jsonl under --cited-order is still "no extraction rows"
        os.remove(os.path.join(self.tmpdir, 'claims.jsonl'))
        result = run_cm_raw('assign-display-numbers', '--dir', self.tmpdir,
                            '--cited-order')
        assert_json_error_line(result, 'no extraction rows')

    def test_cli_damaged_sources_line_is_one_json_error_line(self):
        """The real subprocess on the chain's step 1 command, as
        run_gate_chain meets it: one stderr line, nothing on stdout."""
        line_no = self.damage('sources.jsonl', '42')
        result = subprocess.run(
            [sys.executable, SCRIPT, 'assign-display-numbers',
             '--dir', self.tmpdir],
            capture_output=True, text=True,
        )
        error = assert_json_error_line(result)
        self.assertEqual(
            error,
            f'{os.path.join(self.tmpdir, "sources.jsonl")} is malformed '
            f'(line {line_no} is not a JSON object (it is a JSON number)); '
            'fix the file or re-create the run, then run '
            'assign-display-numbers again')

    def test_export_refuses_a_source_row_without_source_id(self):
        """Story 6.3's follow-through: a source row that is an object
        with no usable source_id -- absent, null, empty or not a string
        -- is refused by export-bibliography (markdown and json alike)
        with the same contract: exit 1, stdout empty, one JSON error
        line naming the store and the row's 1-based line, nothing
        written. Before, the row reached src['source_id'] and raised
        KeyError. A row that carries a source_id exports as before."""
        for row, reason in (
                ('{"title": "No id"}', "has no 'source_id'"),
                ('{"source_id": null, "title": "Null id"}', "has no 'source_id'"),
                ('{"source_id": "", "title": "Empty id"}', "has no 'source_id'"),
                ('{"source_id": 7, "title": "Number id"}',
                 "has a 'source_id' that is not a string (it is a JSON number)")):
            for style in ('markdown', 'json'):
                with self.subTest(row=row, style=style):
                    line_no = self.damage('sources.jsonl', row)
                    self.assert_refused(
                        ('export-bibliography', '--style', style),
                        'sources.jsonl', line_no, reason, 'export-bibliography')
        # the rows that carry a source_id are still what the export reads
        # once the damaged row is gone (no saved map: registration order
        # numbers every row)
        self.damage('sources.jsonl', '{"source_id": "mnopqrstuvwx1234", '
                                      '"title": "Second"}')
        os.remove(os.path.join(self.tmpdir, 'display_numbers.json'))
        out = run_cm('export-bibliography', '--dir', self.tmpdir,
                     '--style', 'markdown')
        self.assertIn('[1] (n.d.). "Damaged".', out)
        self.assertIn('[2] (n.d.). "Second".', out)


class TestDamagedDisplayMap(unittest.TestCase):
    """Epic 7 story 2 (E7-R6): a display_numbers.json that is not valid
    JSON, or is valid JSON but not an object, is refused by every
    citation_manager.py command that reads the map -- assign-display-numbers
    (plain and --cited-order), export-bibliography (markdown and json) and
    renumber-report -- with the register-source error contract: exit 1,
    stdout empty, one {"error": ...} line on stderr naming the file and
    the repair (delete or fix the file, then run assign-display-numbers
    to write a fresh map), no traceback, the run folder untouched.
    Before this story load_display_map read the file bare: 'not json'
    tracebacked with JSONDecodeError, '"x"' and 42 crashed on .items(),
    and '[]' or null let assign-display-numbers number afresh and write a
    fresh map over the damaged one -- a report's [N] markers may already
    use its numbers, so the command refuses instead."""

    # (the file's text, the reason the error names)
    DAMAGED = (
        ('not json', 'is not valid JSON ('),
        ('[]', 'is not a JSON object (it is a JSON list)'),
        ('"x"', 'is not a JSON object (it is a JSON string)'),
        ('42', 'is not a JSON object (it is a JSON number)'),
        ('null', 'is not a JSON object (it is a JSON null)'),
    )

    # (the command's own tokens, the subcommand its error names)
    COMMANDS = (
        (('assign-display-numbers',), 'assign-display-numbers'),
        (('assign-display-numbers', '--cited-order', '--force'),
         'assign-display-numbers'),
        (('export-bibliography', '--style', 'markdown'), 'export-bibliography'),
        (('export-bibliography', '--style', 'json'), 'export-bibliography'),
        (('renumber-report',), 'renumber-report'),
    )

    REPAIR = ('; delete or fix the file, then run "citation_manager.py '
              'assign-display-numbers --dir <run>" to write a fresh map')

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        run_cm('init-run', '--out-dir', self.tmpdir, '--query', 'damaged map')
        self.sid = run_cm('register-source', '--json', json.dumps({
            'raw_url': 'https://example.com/damaged-map', 'title': 'Damaged Map',
        }), '--dir', self.tmpdir)['source_id']
        run_cm('assign-display-numbers', '--dir', self.tmpdir)
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            f.write(json.dumps({
                'claim_id': 'b' * 16, 'section_id': 'summary',
                'text': 'x ' * 20, 'claim_type': 'factual',
                'cited_source_ids': [self.sid], 'evidence_ids': [],
                'support_status': 'unverified',
                'extraction_id': '2026-01-01T00:00:00', 'doc_position': 1,
            }) + '\n')
        with open(os.path.join(self.tmpdir, 'report.md'), 'w') as f:
            f.write('# Damaged\n\nA claim [1].\n')
        self.map_path = os.path.join(self.tmpdir, 'display_numbers.json')
        # every file as setUp left it, so each case starts clean
        self.pristine = {}
        for name in os.listdir(self.tmpdir):
            with open(os.path.join(self.tmpdir, name), 'rb') as f:
                self.pristine[name] = f.read()

    def damage_map(self, text: str) -> None:
        """Every file back as setUp left it, then display_numbers.json
        rewritten as the damaged text."""
        for name, content in self.pristine.items():
            with open(os.path.join(self.tmpdir, name), 'wb') as f:
                f.write(content)
        with open(self.map_path, 'w') as f:
            f.write(text)

    def tree_state(self) -> dict:
        state = {}
        for name in sorted(os.listdir(self.tmpdir)):
            path = os.path.join(self.tmpdir, name)
            if os.path.isfile(path):
                st = os.stat(path)
                state[name] = (st.st_size, st.st_mtime_ns)
        return state

    def assert_refused(self, args: tuple, reason: str) -> None:
        """exit 1; stdout empty; exactly one stderr line, JSON, reading
        '<map path> <reason>...; delete or fix the file, then run
        "citation_manager.py assign-display-numbers --dir <run>" to write
        a fresh map'; no traceback; the run folder untouched."""
        before = self.tree_state()
        result = run_cm_raw(*args, '--dir', self.tmpdir)
        error = assert_json_error_line(result)
        for word in ('JSONDecodeError', 'AttributeError', 'TypeError',
                     'ValueError'):
            self.assertNotIn(word, result.stderr)
        self.assertTrue(error.startswith(f'{self.map_path} {reason}'), error)
        self.assertTrue(error.endswith(self.REPAIR), error)
        self.assertEqual(self.tree_state(), before)

    def test_damaged_map_is_one_json_error_naming_file_and_repair(self):
        # every command, every damaged shape: the error names the map
        # path, the defect and the repair
        for args, command in self.COMMANDS:
            for text, reason in self.DAMAGED:
                with self.subTest(command=command, args=args, map=text):
                    self.damage_map(text)
                    self.assert_refused(args, reason)

    def test_not_json_names_the_parser_position(self):
        self.damage_map('not json')
        result = run_cm_raw('assign-display-numbers', '--dir', self.tmpdir)
        error = assert_json_error_line(result)
        self.assertEqual(
            error,
            f'{self.map_path} is not valid JSON (Expecting value: line 1 '
            'column 1 (char 0))' + self.REPAIR)

    def test_assign_display_numbers_never_writes_over_a_damaged_map(self):
        """The rule of keeping every saved number needs the saved map:
        on '[]' and null (which read as empty before) and on every other
        damaged shape the command writes nothing -- the damaged file is
        byte for byte what it was."""
        for text, reason in self.DAMAGED:
            with self.subTest(map=text):
                self.damage_map(text)
                self.assert_refused(('assign-display-numbers',), reason)
                with open(self.map_path, 'rb') as f:
                    self.assertEqual(f.read(), text.encode('utf-8'))

    def test_cli_step_1_command_as_the_chain_meets_it(self):
        """The real subprocess on the chain's step 1 command: one stderr
        line, nothing on stdout."""
        self.damage_map('[]')
        result = subprocess.run(
            [sys.executable, SCRIPT, 'assign-display-numbers',
             '--dir', self.tmpdir],
            capture_output=True, text=True,
        )
        error = assert_json_error_line(result)
        self.assertEqual(
            error,
            f'{self.map_path} is not a JSON object (it is a JSON list)'
            + self.REPAIR)

    def test_the_repair_the_error_names_works(self):
        # deleting the damaged file and running step 1 again writes a
        # fresh map: the repair the error names is the real one
        self.damage_map('not json')
        assert_json_error_line(
            run_cm_raw('renumber-report', '--dir', self.tmpdir))
        os.remove(self.map_path)
        self.assertEqual(run_cm('assign-display-numbers', '--dir', self.tmpdir),
                         {self.sid: 1})

    def test_help_lists_the_cause_under_exit_1(self):
        # each command's own --help names the map under exit 1 (the
        # text squashed, so argparse's wrapping cannot hide a phrase)
        for argv in (['assign-display-numbers', '--help'],
                     ['export-bibliography', '--help'],
                     ['renumber-report', '--help']):
            with self.subTest(argv=argv):
                result = run_cm_raw(*argv)
                self.assertEqual(result.returncode, 0)
                text = re.sub(r'\s+', ' ', result.stdout)
                self.assertIn('Exit codes:', text)
                self.assertIn('; 1 ', text)
                self.assertIn('display_numbers.json', text)
                self.assertIn('not valid JSON', text)
                self.assertIn('not a JSON object', text)


if __name__ == '__main__':
    unittest.main()
