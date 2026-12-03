#!/usr/bin/env python3
"""Tests for evidence_store.py CLI, including F17 input validation."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'evidence_store.py')

VALID_TYPES = ('direct_quote', 'paraphrase', 'data_point', 'figure_reference', 'methodology')


def run_es_raw(*args: str) -> subprocess.CompletedProcess:
    """Run evidence_store.py with args, return the raw completed process."""
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True, text=True,
    )


def run_es(*args: str) -> dict | list:
    """Run evidence_store.py with args, return parsed JSON from stdout."""
    result = run_es_raw(*args)
    if result.returncode != 0:
        raise RuntimeError(f'Exit {result.returncode}: {result.stderr}')
    return json.loads(result.stdout)


def register_source(run_dir: str, source_id: str) -> None:
    """Append a source row (source.schema.json shape) to run_dir/sources.jsonl."""
    row = {
        'source_id': source_id,
        'canonical_locator': f'test://{source_id}',
        'raw_url': f'https://example.com/{source_id}',
        'title': f'Test source {source_id}',
        'source_type': 'web',
        'metadata_status': 'unverified',
        'registered_at': '2026-11-18T00:00:00+00:00',
    }
    with open(os.path.join(run_dir, 'sources.jsonl'), 'a') as f:
        f.write(json.dumps(row) + '\n')


class TestInit(unittest.TestCase):
    def test_creates_empty_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = run_es('init', '--dir', d)
            self.assertEqual(out['status'], 'ok')
            path = os.path.join(d, 'evidence.jsonl')
            self.assertTrue(os.path.exists(path))
            self.assertEqual(os.path.getsize(path), 0)


class TestAddEvidence(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_es('init', '--dir', self.tmpdir)
        register_source(self.tmpdir, 'abcdef0123456789')
        register_source(self.tmpdir, 'aaaaaaaaaaaaaaaa')
        register_source(self.tmpdir, 'bbbbbbbbbbbbbbbb')

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_add_and_dedup(self):
        ev = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'FActScore decomposes generation into atomic facts.',
            'evidence_type': 'direct_quote',
            'locator': 'page 3',
            'retrieval_query': 'factuality evaluation methods',
        })
        out1 = run_es('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(out1['status'], 'added')
        self.assertEqual(len(out1['evidence_id']), 16)

        # Same quote -> duplicate
        out2 = run_es('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(out2['status'], 'duplicate')
        self.assertEqual(out2['evidence_id'], out1['evidence_id'])

    def test_whitespace_normalization(self):
        ev1 = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': '  FActScore   decomposes   generation  into atomic facts.  ',
            'evidence_type': 'direct_quote',
        })
        ev2 = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'FActScore decomposes generation into atomic facts.',
            'evidence_type': 'direct_quote',
        })
        out1 = run_es('add', '--json', ev1, '--dir', self.tmpdir)
        out2 = run_es('add', '--json', ev2, '--dir', self.tmpdir)
        # Should be same ID due to normalization
        self.assertEqual(out1['evidence_id'], out2['evidence_id'])
        self.assertEqual(out2['status'], 'duplicate')

    def test_different_sources_different_ids(self):
        ev1 = json.dumps({
            'source_id': 'aaaaaaaaaaaaaaaa',
            'quote': 'Same quote text.',
            'evidence_type': 'paraphrase',
        })
        ev2 = json.dumps({
            'source_id': 'bbbbbbbbbbbbbbbb',
            'quote': 'Same quote text.',
            'evidence_type': 'paraphrase',
        })
        out1 = run_es('add', '--json', ev1, '--dir', self.tmpdir)
        out2 = run_es('add', '--json', ev2, '--dir', self.tmpdir)
        self.assertNotEqual(out1['evidence_id'], out2['evidence_id'])
        self.assertEqual(out2['status'], 'added')


class TestAddValidation(unittest.TestCase):
    """F17: unknown evidence_type and unregistered source_id are rejected."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_es('init', '--dir', self.tmpdir)
        register_source(self.tmpdir, 'abcdef0123456789')

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def read_rows(self) -> list[dict]:
        with open(os.path.join(self.tmpdir, 'evidence.jsonl')) as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_unknown_evidence_type_rejected(self):
        ev = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'Some quote.',
            'evidence_type': 'paraphrse',
        })
        result = run_es_raw('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 1)
        self.assertIn('paraphrse', result.stderr)
        for valid in VALID_TYPES:
            self.assertIn(valid, result.stderr)
        self.assertEqual(self.read_rows(), [])

    def test_unregistered_source_rejected(self):
        ev = json.dumps({
            'source_id': 'cccccccccccccccc',
            'quote': 'Some quote.',
            'evidence_type': 'direct_quote',
        })
        result = run_es_raw('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 1)
        self.assertIn('cccccccccccccccc', result.stderr)
        self.assertIn('sources.jsonl', result.stderr)
        self.assertEqual(self.read_rows(), [])

    def test_missing_sources_file_rejects(self):
        with tempfile.TemporaryDirectory() as d:
            run_es('init', '--dir', d)
            ev = json.dumps({
                'source_id': 'abcdef0123456789',
                'quote': 'Some quote.',
                'evidence_type': 'direct_quote',
            })
            result = run_es_raw('add', '--json', ev, '--dir', d)
            self.assertEqual(result.returncode, 1)
            self.assertIn('sources.jsonl', result.stderr)
            with open(os.path.join(d, 'evidence.jsonl')) as f:
                self.assertEqual(f.read(), '')

    def test_valid_add_still_appends(self):
        ev = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'A valid captured paraphrase.',
            'evidence_type': 'paraphrase',
        })
        out = run_es('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['evidence_type'], 'paraphrase')

    def test_missing_evidence_type_rejected(self):
        # A missing type must not default to direct_quote: verify_citations_v2
        # checks direct_quote rows verbatim against the page (F17).
        ev = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'An untyped capture.',
        })
        result = run_es_raw('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(result.returncode, 1)
        self.assertIn('evidence_type is required', result.stderr)
        for valid in VALID_TYPES:
            self.assertIn(valid, result.stderr)
        self.assertEqual(self.read_rows(), [])

    def test_malformed_sources_file_rejects_cleanly(self):
        # OB 2.13 sweep: the line names the fault and the repair and no
        # Python exception wording (the old line ended with
        # "'list' object has no attribute 'get'" on non-object rows).
        for payload in ('\n   \n{"source_id": "abc', '[1]\n', '"row"\n'):
            with self.subTest(payload=payload):
                with open(os.path.join(self.tmpdir, 'sources.jsonl'), 'w') as f:
                    f.write(payload)
                ev = json.dumps({
                    'source_id': 'abcdef0123456789',
                    'quote': 'Some quote.',
                    'evidence_type': 'direct_quote',
                })
                result = run_es_raw('add', '--json', ev, '--dir', self.tmpdir)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                err = json.loads(result.stderr)
                self.assertIn('sources.jsonl is malformed', err['error'])
                self.assertIn('cannot check source_id', err['error'])
                self.assertIn('fix the file or re-create the run', err['error'])
                self.assertNotIn('has no attribute', err['error'])
                self.assertNotIn('Expecting', err['error'])
                self.assertEqual(self.read_rows(), [])

    def test_blank_lines_in_sources_file_are_ignored(self):
        with open(os.path.join(self.tmpdir, 'sources.jsonl'), 'a') as f:
            f.write('\n   \n')
        ev = json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'Some quote.',
            'evidence_type': 'direct_quote',
        })
        out = run_es('add', '--json', ev, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        self.assertEqual(len(self.read_rows()), 1)

    def test_damaged_sources_line_is_named_by_its_line(self):
        # Epic 6 story 3's follow-through: the malformed-sources error
        # names the damaged line's 1-based number (blank lines never
        # shift the count) and what is wrong with it. An unparsable line
        # stays "not valid JSON Lines" with no parser wording; the
        # pinned parts of the line (cannot check source_id; the repair)
        # are unchanged.
        good = json.dumps({'source_id': 'abcdef0123456789',
                           'canonical_locator': 'test://abcdef0123456789',
                           'raw_url': 'https://example.com/abcdef0123456789'})
        for payload, line_no, detail in (
                (good + '\n\n[1]\n', 3, 'is not a JSON object (it is a JSON list)'),
                ('"row"\n', 1, 'is not a JSON object (it is a JSON string)'),
                ('\n' + good + '\n{"source_id": "abc', 3, 'is not valid JSON Lines'),
        ):
            with self.subTest(payload=payload):
                with open(os.path.join(self.tmpdir, 'sources.jsonl'), 'w') as f:
                    f.write(payload)
                result = run_es_raw(
                    'add', '--json', json.dumps({
                        'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                        'evidence_type': 'direct_quote',
                    }), '--dir', self.tmpdir)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                err = json.loads(result.stderr)
                self.assertIn(f'sources.jsonl is malformed (line {line_no} '
                              f'{detail})', err['error'])
                self.assertIn('cannot check source_id', err['error'])
                self.assertIn('fix the file or re-create the run, then run '
                              'add again', err['error'])
                for word in ('Expecting', 'Unterminated', 'has no attribute'):
                    self.assertNotIn(word, err['error'])
                self.assertEqual(self.read_rows(), [])


class TestAddJsonInput(unittest.TestCase):
    """E2-R7/F17: evidence_store.py add's --json input failures are one
    {"error": ...} JSON line on stderr with exit 1, not a traceback. On
    d88b045 malformed JSON, a non-object top level and wrongly typed
    fields printed tracebacks (or a confusing "not registered" line),
    and an unusable --dir reported "not registered"."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_es('init', '--dir', self.tmpdir)
        register_source(self.tmpdir, 'abcdef0123456789')

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def evidence_bytes(self) -> bytes:
        with open(os.path.join(self.tmpdir, 'evidence.jsonl'), 'rb') as f:
            return f.read()

    def assert_json_error(self, result, *parts: str) -> str:
        """exit 1, empty stdout, exactly one stderr line that parses as
        JSON with the given parts in its error, no traceback."""
        self.assertEqual(result.returncode, 1, repr(result.stderr))
        self.assertEqual(result.stdout, '')
        self.assertNotIn('Traceback', result.stderr)
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, repr(result.stderr))
        error = json.loads(lines[0])['error']
        for part in parts:
            self.assertIn(part, error)
        return error

    def test_single_quotes_is_one_json_error_line(self):
        before = self.evidence_bytes()
        result = run_es_raw('add', '--json', "{'source_id': 'x'}",
                            '--dir', self.tmpdir)
        self.assert_json_error(
            result, '--json is not valid JSON', 'double quotes',
            'line 1 column 2')
        self.assertEqual(self.evidence_bytes(), before)

    def test_truncated_json(self):
        result = run_es_raw('add', '--json',
                            '{"source_id": "abcdef0123456789"',
                            '--dir', self.tmpdir)
        self.assert_json_error(result, '--json is not valid JSON', 'double quotes')

    def test_non_object_top_level(self):
        for raw in ('[1]', '"x"', '7', 'null'):
            with self.subTest(raw=raw):
                result = run_es_raw('add', '--json', raw, '--dir', self.tmpdir)
                self.assert_json_error(
                    result, '--json must be a JSON object', '"source_id"')

    def test_top_level_nan_is_not_a_json_object(self):
        # OB 2.13 sweep: Python's JSON parser accepts NaN; the error must
        # say the input is not valid JSON and not a JSON object, never
        # "got a JSON number".
        for raw in ('NaN', 'Infinity', '-Infinity'):
            with self.subTest(raw=raw):
                result = run_es_raw('add', '--json=' + raw, '--dir', self.tmpdir)
                error = self.assert_json_error(
                    result, '--json must be a JSON object')
                self.assertIn('not valid JSON', error)
                self.assertNotIn('JSON number', error)
                # Named as typed, not Python's nan/inf spelling.
                self.assertIn(f'got {raw},', error)

    def test_non_string_evidence_type_named_by_type(self):
        # OB 2.7 review nit, fixed by the sweep: a wrongly typed
        # evidence_type is reported by its JSON type, not "unknown".
        for value in ('[1]', '5', 'true', '{"k": 1}'):
            with self.subTest(value=value):
                ev = json.dumps({
                    'source_id': 'abcdef0123456789',
                    'quote': 'Some quote.',
                    'evidence_type': json.loads(value),
                })
                result = run_es_raw('add', '--json', ev, '--dir', self.tmpdir)
                error = self.assert_json_error(
                    result, 'evidence_type must be one of', 'got a JSON')
                self.assertNotIn('unknown evidence_type', error)

    def test_missing_required_fields(self):
        result = run_es_raw('add', '--json', '{"locator": "page 3"}',
                            '--dir', self.tmpdir)
        self.assert_json_error(
            result, 'source_id and quote are required', '"evidence_type"')

    def test_text_that_is_not_utf8_is_one_json_error_line(self):
        """A lone surrogate (a \\ud800 escape in otherwise valid JSON, or
        non-UTF-8 argv bytes) tracebacked with UnicodeEncodeError in the
        id hash or the jsonl write on d88b045 and on the first 2.7 build."""
        before = self.evidence_bytes()
        escaped = '{"quote": "a\\ud800b", "source_id": "abcdef0123456789", "evidence_type": "paraphrase"}'
        result = run_es_raw('add', '--json', escaped, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "quote"', 'UTF-8')
        title = '{"quote": "ok", "note": "\\udcff", "source_id": "abcdef0123456789", "evidence_type": "paraphrase"}'
        result = run_es_raw('add', '--json', title, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "note"', 'UTF-8')
        raw = ('{"quote": "a' + chr(0xFFFD) + 'b", "source_id": "abcdef0123456789", "evidence_type": "paraphrase"}').encode('utf-8')
        raw = raw.replace(chr(0xFFFD).encode('utf-8'), b'\xff\xfe')
        result = subprocess.run(
            [sys.executable.encode(), SCRIPT.encode(), b'add', b'--json', raw,
             b'--dir', self.tmpdir.encode()],
            capture_output=True, text=True)
        self.assert_json_error(result, '--json field "quote"', 'UTF-8')
        self.assertEqual(self.evidence_bytes(), before)

    def test_wrongly_typed_fields(self):
        cases = (
            ({'source_id': 5, 'quote': 'q', 'evidence_type': 'paraphrase'},
             'source_id must'),
            ({'source_id': ['a'], 'quote': 'q', 'evidence_type': 'paraphrase'},
             'source_id must'),
            ({'source_id': 'abcdef0123456789', 'quote': 9,
              'evidence_type': 'paraphrase'}, 'quote must'),
            ({'source_id': 'abcdef0123456789', 'quote': 0,
              'evidence_type': 'paraphrase'}, 'quote must'),
            ({'source_id': 'abcdef0123456789', 'quote': 'q',
              'evidence_type': 'paraphrase', 'locator': 5}, 'locator must'),
        )
        for payload, part in cases:
            with self.subTest(payload=payload):
                result = run_es_raw('add', '--json', json.dumps(payload),
                                    '--dir', self.tmpdir)
                self.assert_json_error(result, part, 'got a JSON')
                self.assertEqual(self.evidence_bytes(), b'')

    def test_missing_run_dir_names_the_dir(self):
        result = run_es_raw(
            'add', '--json', json.dumps({
                'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                'evidence_type': 'direct_quote',
            }), '--dir', os.path.join(self.tmpdir, 'does-not-exist'))
        self.assert_json_error(result, 'is not a run directory', 'init-run')

    def test_run_dir_is_a_file(self):
        file_path = os.path.join(self.tmpdir, 'plain.txt')
        with open(file_path, 'w') as f:
            f.write('not a dir')
        result = run_es_raw(
            'add', '--json', json.dumps({
                'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                'evidence_type': 'direct_quote',
            }), '--dir', file_path)
        self.assert_json_error(result, 'is not a run directory')

    def test_unreadable_run_dir(self):
        locked = tempfile.mkdtemp()
        try:
            if os.geteuid() == 0:
                self.skipTest('permissions do not stop root; nothing to pin')
            os.chmod(locked, 0)
            result = run_es_raw(
                'add', '--json', json.dumps({
                    'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                    'evidence_type': 'direct_quote',
                }), '--dir', locked)
            self.assert_json_error(result, 'cannot be read')
        finally:
            os.chmod(locked, 0o755)
            os.rmdir(locked)

    def test_unreadable_sources_file_names_the_read_problem(self):
        # OB 2.7 review: a permissions failure is not "malformed"; the
        # error says the file could not be read and how to fix it.
        sources_path = os.path.join(self.tmpdir, 'sources.jsonl')
        if os.geteuid() == 0:
            self.skipTest('permissions do not stop root; nothing to pin')
        os.chmod(sources_path, 0)
        try:
            result = run_es_raw(
                'add', '--json', json.dumps({
                    'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                    'evidence_type': 'direct_quote',
                }), '--dir', self.tmpdir)
            self.assert_json_error(result, 'could not be read')
            self.assertNotIn('malformed', result.stderr)
        finally:
            os.chmod(sources_path, 0o644)

    def test_evidence_file_row_that_is_not_an_object(self):
        # OB 2.7 review: a line that parses to valid non-object JSON is
        # malformed input, not an AttributeError traceback.
        with open(os.path.join(self.tmpdir, 'evidence.jsonl'), 'w') as f:
            f.write('5\n')
        result = run_es_raw(
            'add', '--json', json.dumps({
                'source_id': 'abcdef0123456789', 'quote': 'Some quote.',
                'evidence_type': 'direct_quote',
            }), '--dir', self.tmpdir)
        self.assert_json_error(result, 'evidence.jsonl', 'malformed')

    def test_valid_input_behaves_as_at_d88b045(self):
        out = run_es('add', '--json', json.dumps({
            'source_id': 'abcdef0123456789',
            'quote': 'A valid captured paraphrase.',
            'evidence_type': 'paraphrase',
        }), '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        self.assertEqual(len(out['evidence_id']), 16)
        with open(os.path.join(self.tmpdir, 'evidence.jsonl')) as f:
            rows = [json.loads(l) for l in f if l.strip()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['quote'], 'A valid captured paraphrase.')

    def test_help_lists_exit_codes(self):
        for args in (('--help',), ('add', '--help')):
            with self.subTest(args=args):
                result = run_es_raw(*args)
                self.assertEqual(result.returncode, 0)
                self.assertIn('Exit codes', result.stdout)
                self.assertIn('not valid JSON', result.stdout)


class TestListAndExport(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        run_es('init', '--dir', self.tmpdir)
        register_source(self.tmpdir, 'src_aaa')
        register_source(self.tmpdir, 'src_bbb')
        # Add 3 evidence items from 2 sources
        for src, quote in [
            ('src_aaa', 'First quote from source A.'),
            ('src_aaa', 'Second quote from source A.'),
            ('src_bbb', 'Quote from source B.'),
        ]:
            run_es('add', '--json', json.dumps({
                'source_id': src,
                'quote': quote,
                'evidence_type': 'direct_quote',
            }), '--dir', self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_list_all(self):
        out = run_es('list', '--dir', self.tmpdir)
        self.assertEqual(out['count'], 3)

    def test_list_filtered(self):
        out = run_es('list', '--dir', self.tmpdir, '--source-id', 'src_aaa')
        self.assertEqual(out['count'], 2)

        out = run_es('list', '--dir', self.tmpdir, '--source-id', 'src_bbb')
        self.assertEqual(out['count'], 1)

    def test_export(self):
        out = run_es('export', '--dir', self.tmpdir)
        self.assertIsInstance(out, list)
        self.assertEqual(len(out), 3)
        # Each has required fields
        for row in out:
            self.assertIn('evidence_id', row)
            self.assertIn('source_id', row)
            self.assertIn('quote', row)
            self.assertIn('evidence_type', row)
            self.assertIn('captured_at', row)

    def test_damaged_evidence_line_refuses_list_and_export(self):
        # Epic 6 story 3's follow-through: list and export read
        # evidence.jsonl through the guarded reader too, so a line that
        # is valid JSON but not an object is exit 1 with one JSON error
        # line naming the file and its 1-based line, and the store is
        # left as it was. Before, the row reached r.get and crashed with
        # AttributeError.
        path = os.path.join(self.tmpdir, 'evidence.jsonl')
        with open(path, 'rb') as f:
            good = f.read()
        line_no = good.count(b'\n') + 1
        for sub in ('list', 'export'):
            for damaged, json_type in (('null', 'null'), ('[1]', 'list'),
                                       ('"x"', 'string')):
                with self.subTest(sub=sub, line=damaged):
                    with open(path, 'wb') as f:
                        f.write(good + (damaged + '\n').encode('utf-8'))
                    result = run_es_raw(sub, '--dir', self.tmpdir)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, '')
                    for word in ('Traceback', 'AttributeError'):
                        self.assertNotIn(word, result.stderr)
                    lines = [l for l in result.stderr.splitlines() if l.strip()]
                    self.assertEqual(len(lines), 1, repr(result.stderr))
                    error = json.loads(lines[0])['error']
                    self.assertIn(f'{path} is malformed (line {line_no} is not '
                                  f'a JSON object (it is a JSON {json_type}))',
                                  error)
                    self.assertTrue(error.endswith(
                        f'; fix the file or re-create the run, then run {sub} '
                        'again'), error)
                    with open(path, 'rb') as f:
                        self.assertEqual(f.read(),
                                         good + (damaged + '\n').encode('utf-8'))
        with open(path, 'wb') as f:
            f.write(good)


class TestEvidenceID(unittest.TestCase):
    """Unit tests for compute_evidence_id."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        from evidence_store import compute_evidence_id, normalize_quote
        cls.compute_id = staticmethod(compute_evidence_id)
        cls.normalize = staticmethod(normalize_quote)

    def test_deterministic(self):
        id1 = self.compute_id('src_a', 'test quote', 'page 1')
        id2 = self.compute_id('src_a', 'test quote', 'page 1')
        self.assertEqual(id1, id2)

    def test_locator_matters(self):
        id1 = self.compute_id('src_a', 'test quote', 'page 1')
        id2 = self.compute_id('src_a', 'test quote', 'page 2')
        self.assertNotEqual(id1, id2)

    def test_normalize_whitespace(self):
        self.assertEqual(
            self.normalize('  hello   world  '),
            'hello world',
        )


if __name__ == '__main__':
    unittest.main()
