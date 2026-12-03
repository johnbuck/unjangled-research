#!/usr/bin/env python3
"""Tests for extract_claims.py CLI."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'extract_claims.py')
FIXTURES = os.path.join(os.path.dirname(__file__), 'fixtures')


def run_ec(*args: str) -> dict | list:
    """Run extract_claims.py with args."""
    result = subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f'Exit {result.returncode}: {result.stderr}')
    return json.loads(result.stdout)


def run_ec_raw(*args: str) -> subprocess.CompletedProcess:
    """Run extract_claims.py with args, return the raw completed process."""
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True, text=True,
    )


SAMPLE_REPORT = """\
---
title: Test Research Report
---

## Executive Summary

This report examines the impact of quantum computing on cryptography [1, 2]. The field has advanced significantly since 2020, with major breakthroughs in error correction.

## Introduction

Quantum computing represents a paradigm shift in computational capability. Researchers at Google demonstrated quantum supremacy in 2019 using a 53-qubit processor [3]. This milestone confirmed theoretical predictions made decades earlier.

## Finding 1

The Shor algorithm can factor large numbers exponentially faster than classical methods [4]. Current RSA-2048 encryption could be broken by a sufficiently large quantum computer. However, such machines are estimated to require millions of physical qubits [5, 6].

## Finding 2

Post-quantum cryptography standards should be adopted within the next 5 years. Organizations should consider hybrid classical-quantum approaches during the transition period. NIST has already standardized several lattice-based algorithms [7].

## Synthesis

Taken together, the evidence suggests that quantum computing poses a real but manageable threat to current cryptographic systems. The timeline for practical quantum attacks remains uncertain, but proactive migration reduces risk substantially.

## Recommendations

Organizations should begin evaluating post-quantum cryptography solutions immediately. Security teams should conduct a cryptographic inventory to identify vulnerable systems. Companies should consider implementing crypto-agility frameworks to enable rapid algorithm switching.

## Bibliography

[1] Smith et al. (2023). Quantum Computing Advances.
[2] Johnson (2024). Cryptographic Implications.
"""


class TestExtract(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        # Create empty claims.jsonl
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()
        # Write sample report
        self.report_path = os.path.join(self.tmpdir, 'report.md')
        with open(self.report_path, 'w') as f:
            f.write(SAMPLE_REPORT)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_extract_finds_claims(self):
        out = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'ok')
        self.assertGreater(out['claims_added'], 5)

    def test_extract_idempotent(self):
        out1 = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        out2 = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        self.assertEqual(out2['claims_added'], 0)
        self.assertEqual(out2['claims_skipped'], out1['claims_added'])

    def test_claim_types_assigned(self):
        run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        out = run_ec('stats', '--dir', self.tmpdir)
        # Should have at least factual and recommendation types
        self.assertIn('factual', out['by_type'])
        self.assertIn('recommendation', out['by_type'])

    def test_sections_detected(self):
        run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        out = run_ec('stats', '--dir', self.tmpdir)
        self.assertIn('finding_1', out['by_section'])
        self.assertIn('finding_2', out['by_section'])
        self.assertIn('recommendations', out['by_section'])


class TestAdd(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_add_and_dedup(self):
        claim = json.dumps({
            'section_id': 'finding_1',
            'text': 'Quantum computers can break RSA encryption.',
            'claim_type': 'factual',
        })
        out1 = run_ec('add', '--json', claim, '--dir', self.tmpdir)
        self.assertEqual(out1['status'], 'added')
        self.assertEqual(len(out1['claim_id']), 16)

        out2 = run_ec('add', '--json', claim, '--dir', self.tmpdir)
        self.assertEqual(out2['status'], 'duplicate')

    def test_add_with_sources(self):
        claim = json.dumps({
            'section_id': 'finding_1',
            'text': 'NIST standardized CRYSTALS-Kyber in 2024.',
            'claim_type': 'factual',
            'cited_source_ids': ['abcdef0123456789'],
            'evidence_ids': ['1234567890abcdef'],
        })
        out = run_ec('add', '--json', claim, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')

    def test_add_scope_type_is_kept(self):
        # E2-R4: add accepts claim_type scope; on 1721ce0 it silently
        # coerced the row to factual.
        claim = json.dumps({
            'section_id': 'summary',
            'text': 'This brief only covers what the compounds are.',
            'claim_type': 'scope',
        })
        out = run_ec('add', '--json', claim, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertEqual(rows[0]['claim_type'], 'scope')


class TestAddJsonInput(unittest.TestCase):
    """E2-R7/F17: extract_claims.py add's --json input failures are one
    {"error": ...} JSON line on stderr with exit 1, not a traceback. On
    d88b045 malformed JSON, a non-object top level and wrongly typed
    fields printed tracebacks (claim_type non-strings silently coerced
    to factual), and an unusable --dir gave FileNotFoundError."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def claims_bytes(self) -> bytes:
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'rb') as f:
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
        before = self.claims_bytes()
        result = run_ec_raw('add', '--json', "{'text': 'x'}",
                            '--dir', self.tmpdir)
        self.assert_json_error(
            result, '--json is not valid JSON', 'double quotes',
            'line 1 column 2')
        self.assertEqual(self.claims_bytes(), before)

    def test_truncated_json(self):
        result = run_ec_raw('add', '--json', '{"text": "One sentence."',
                            '--dir', self.tmpdir)
        self.assert_json_error(result, '--json is not valid JSON', 'double quotes')

    def test_non_object_top_level(self):
        for raw in ('[1]', '"x"', '5', 'null'):
            with self.subTest(raw=raw):
                result = run_ec_raw('add', '--json', raw, '--dir', self.tmpdir)
                self.assert_json_error(
                    result, '--json must be a JSON object', '"text"')

    def test_top_level_nan_is_not_a_json_object(self):
        # OB 2.13 sweep: Python's JSON parser accepts NaN; the error must
        # say the input is not valid JSON and not a JSON object, never
        # "got a JSON number".
        for raw in ('NaN', 'Infinity', '-Infinity'):
            with self.subTest(raw=raw):
                result = run_ec_raw('add', '--json=' + raw, '--dir', self.tmpdir)
                error = self.assert_json_error(
                    result, '--json must be a JSON object')
                self.assertIn('not valid JSON', error)
                self.assertNotIn('JSON number', error)
                # Named as typed, not Python's nan/inf spelling.
                self.assertIn(f'got {raw},', error)

    def test_missing_text(self):
        result = run_ec_raw('add', '--json', '{"section_id": "summary"}',
                            '--dir', self.tmpdir)
        self.assert_json_error(result, 'text is required', '"text"')
        self.assertEqual(self.claims_bytes(), b'')

    def test_wrongly_typed_claim_type_on_a_duplicate_still_errors(self):
        # OB 2.7 review: the duplicate short-circuit must not swallow a
        # wrongly typed claim_type; claim_id hashes only section_id and
        # text, so the bad type rides a row d88b045 accepted silently.
        run_ec('add', '--json', json.dumps({
            'section_id': 'finding_1',
            'text': 'One sentence from the report.',
            'claim_type': 'factual',
        }), '--dir', self.tmpdir)
        result = run_ec_raw('add', '--json', json.dumps({
            'section_id': 'finding_1',
            'text': 'One sentence from the report.',
            'claim_type': 5,
        }), '--dir', self.tmpdir)
        self.assert_json_error(result, 'claim_type must', 'got a JSON')

    def test_text_that_is_not_utf8_is_one_json_error_line(self):
        """A lone surrogate (a \\ud800 escape in otherwise valid JSON, or
        non-UTF-8 argv bytes) tracebacked with UnicodeEncodeError in the
        id hash or the jsonl write on d88b045 and on the first 2.7 build."""
        before = self.claims_bytes()
        escaped = '{"text": "a\\ud800b", "section_id": "s1"}'
        result = run_ec_raw('add', '--json', escaped, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "text"', 'UTF-8')
        title = '{"text": "ok", "note": "\\udcff", "section_id": "s1"}'
        result = run_ec_raw('add', '--json', title, '--dir', self.tmpdir)
        self.assert_json_error(result, '--json field "note"', 'UTF-8')
        raw = ('{"text": "a' + chr(0xFFFD) + 'b", "section_id": "s1"}').encode('utf-8')
        raw = raw.replace(chr(0xFFFD).encode('utf-8'), b'\xff\xfe')
        result = subprocess.run(
            [sys.executable.encode(), SCRIPT.encode(), b'add', b'--json', raw,
             b'--dir', self.tmpdir.encode()],
            capture_output=True, text=True)
        self.assert_json_error(result, '--json field "text"', 'UTF-8')
        self.assertEqual(self.claims_bytes(), before)

    def test_wrongly_typed_fields(self):
        cases = (
            ({'text': 5}, 'text must'),
            ({'text': 0}, 'text must'),
            ({'text': ['a sentence']}, 'text must'),
            ({'text': 'One sentence from the report.', 'section_id': 5},
             'section_id must'),
            ({'text': 'One sentence from the report.', 'claim_type': 5},
             'claim_type must'),
        )
        for payload, part in cases:
            with self.subTest(payload=payload):
                result = run_ec_raw('add', '--json', json.dumps(payload),
                                    '--dir', self.tmpdir)
                self.assert_json_error(result, part, 'got a JSON')
                self.assertEqual(self.claims_bytes(), b'')

    def test_unknown_string_claim_type_still_coerces(self):
        # Parity with d88b045: a string claim_type outside the valid
        # set is coerced to factual, not an error.
        out = run_ec('add', '--json', json.dumps({
            'text': 'One sentence from the report.', 'claim_type': 'bogus',
        }), '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertEqual(rows[0]['claim_type'], 'factual')

    def test_missing_run_dir(self):
        result = run_ec_raw(
            'add', '--json', '{"text": "One sentence from the report."}',
            '--dir', os.path.join(self.tmpdir, 'does-not-exist'))
        self.assert_json_error(result, 'is not a run directory', 'init-run')

    def test_run_dir_is_a_file(self):
        file_path = os.path.join(self.tmpdir, 'plain.txt')
        with open(file_path, 'w') as f:
            f.write('not a dir')
        result = run_ec_raw(
            'add', '--json', '{"text": "One sentence from the report."}',
            '--dir', file_path)
        self.assert_json_error(result, 'is not a run directory')

    def test_unreadable_run_dir(self):
        locked = tempfile.mkdtemp()
        try:
            if os.geteuid() == 0:
                self.skipTest('permissions do not stop root; nothing to pin')
            os.chmod(locked, 0)
            result = run_ec_raw(
                'add', '--json', '{"text": "One sentence from the report."}',
                '--dir', locked)
            self.assert_json_error(result, 'cannot be read')
        finally:
            os.chmod(locked, 0o755)
            os.rmdir(locked)

    def test_claims_file_row_that_is_not_an_object(self):
        # OB 2.7 review: a line that parses to valid non-object JSON is
        # malformed input, not an AttributeError traceback.
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            f.write('5\n')
        result = run_ec_raw(
            'add', '--json', '{"text": "One sentence from the report."}',
            '--dir', self.tmpdir)
        self.assert_json_error(result, 'claims.jsonl', 'malformed')

    def test_valid_input_behaves_as_at_d88b045(self):
        out = run_ec('add', '--json', json.dumps({
            'section_id': 'finding_1',
            'text': 'Quantum computers can break RSA encryption.',
            'claim_type': 'factual',
        }), '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'added')
        self.assertEqual(len(out['claim_id']), 16)

    def test_help_lists_exit_codes(self):
        result = run_ec_raw('add', '--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        self.assertIn('not valid JSON', result.stdout)
        # The script-level epilog covers add's malformed --json too.
        top = run_ec_raw('--help')
        self.assertEqual(top.returncode, 0)
        self.assertIn('Exit codes', top.stdout)
        self.assertIn('input error', top.stdout)
        self.assertIn('not valid JSON', top.stdout)


class TestListAndStats(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()
        # Add mixed claims
        for sec, text, ctype in [
            ('finding_1', 'The sky appears blue due to Rayleigh scattering.', 'factual'),
            ('finding_1', 'Light wavelengths scatter differently in the atmosphere.', 'factual'),
            ('synthesis', 'Overall, atmospheric optics explains most visual phenomena.', 'synthesis'),
            ('recommendations', 'Researchers should investigate polarization effects further.', 'recommendation'),
        ]:
            run_ec('add', '--json', json.dumps({
                'section_id': sec, 'text': text, 'claim_type': ctype,
            }), '--dir', self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_list_all(self):
        out = run_ec('list', '--dir', self.tmpdir)
        self.assertEqual(out['count'], 4)

    def test_list_by_section(self):
        out = run_ec('list', '--dir', self.tmpdir, '--section', 'finding_1')
        self.assertEqual(out['count'], 2)

    def test_list_by_type(self):
        out = run_ec('list', '--dir', self.tmpdir, '--type', 'recommendation')
        self.assertEqual(out['count'], 1)

    def test_stats(self):
        out = run_ec('stats', '--dir', self.tmpdir)
        self.assertEqual(out['total'], 4)
        self.assertEqual(out['by_type']['factual'], 2)
        self.assertEqual(out['by_type']['synthesis'], 1)
        self.assertEqual(out['by_type']['recommendation'], 1)


class TestListStatsLatestExtraction(unittest.TestCase):
    """list and stats count only the latest extraction (ticket 3.8): the
    same selection verify scores and cited_order_ids numbers — rows of the
    max extraction_id in doc_position order; unstamped (manual add) rows
    never contribute when stamped rows exist; a file with no stamped rows
    at all is one extraction, keep-last per claim_id."""

    E1 = '2026-01-01T00:00:00+00:00'
    E2 = '2026-01-02T00:00:00+00:00'

    def row(self, claim_id, text, ctype='factual', status='unverified',
            extraction_id=None, doc_position=None):
        row = {
            'claim_id': claim_id,
            'section_id': 'finding_1',
            'text': text,
            'claim_type': ctype,
            'cited_source_ids': [],
            'evidence_ids': [],
            'support_status': status,
        }
        if extraction_id is not None:
            row['extraction_id'] = extraction_id
            row['doc_position'] = doc_position or 1
        return row

    def write(self, rows):
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w') as f:
            for row in rows:
                f.write(json.dumps(row) + '\n')

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        # E1 held a claim whose sentence the report no longer contains
        # (clm_deleted) and an earlier row of clm_kept; E2 is the latest
        # extraction: clm_new (pos 1) and the superseding clm_kept (pos 2).
        # clm_manual is a manual `add` row (no extraction_id).
        self.write([
            self.row('clm_deleted',
                     'The population of Mars is 500 million as of 2025.',
                     status='unsupported', extraction_id=self.E1,
                     doc_position=1),
            self.row('clm_kept', 'Quantum computers can break RSA encryption.',
                     extraction_id=self.E1, doc_position=2),
            self.row('clm_new',
                     'Researchers should investigate lattice schemes.',
                     ctype='recommendation', extraction_id=self.E2,
                     doc_position=1),
            self.row('clm_kept', 'Quantum computers can break RSA encryption.',
                     extraction_id=self.E2, doc_position=2),
            self.row('clm_manual',
                     'The population of Venus is 700 million as of 2025.'),
        ])

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_list_only_latest_extraction_in_doc_order(self):
        out = run_ec('list', '--dir', self.tmpdir)
        self.assertEqual(out['count'], 2)
        self.assertEqual([c['claim_id'] for c in out['claims']],
                         ['clm_new', 'clm_kept'])

    def test_deleted_and_manual_rows_absent(self):
        out = run_ec('list', '--dir', self.tmpdir)
        ids = [c['claim_id'] for c in out['claims']]
        self.assertNotIn('clm_deleted', ids)
        self.assertNotIn('clm_manual', ids)

    def test_stats_only_latest_extraction(self):
        out = run_ec('stats', '--dir', self.tmpdir)
        self.assertEqual(out['total'], 2)
        self.assertEqual(out['by_type'].get('factual'), 1)
        self.assertEqual(out['by_type'].get('recommendation'), 1)
        self.assertEqual(out['by_status'].get('unverified'), 2)

    def test_status_filter_never_resurrects_older_extraction(self):
        # Only E1 carries an unsupported row; filtering first would make E1
        # the "latest" over the filtered set and list clm_deleted.
        out = run_ec('list', '--dir', self.tmpdir, '--status', 'unsupported')
        self.assertEqual(out['count'], 0)

    def test_legacy_file_lists_whole_file_keep_last(self):
        self.write([
            self.row('clm_a', 'The population of Mars is 500 million as of 2025.'),
            self.row('clm_a', 'The population of Mars is 900 million as of 2025.'),
            self.row('clm_b', 'The population of Venus is 700 million as of 2025.'),
        ])
        out = run_ec('list', '--dir', self.tmpdir)
        self.assertEqual(out['count'], 2)
        texts = [c['text'] for c in out['claims']]
        self.assertIn('The population of Mars is 900 million as of 2025.', texts)
        self.assertNotIn('The population of Mars is 500 million as of 2025.', texts)


class TestClaimID(unittest.TestCase):
    """Unit tests for compute_claim_id."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        from extract_claims import compute_claim_id, classify_claim
        cls.compute_id = staticmethod(compute_claim_id)
        cls.classify = staticmethod(classify_claim)

    def test_deterministic(self):
        id1 = self.compute_id('finding_1', 'Test claim.')
        id2 = self.compute_id('finding_1', 'Test claim.')
        self.assertEqual(id1, id2)

    def test_section_matters(self):
        id1 = self.compute_id('finding_1', 'Same text.')
        id2 = self.compute_id('finding_2', 'Same text.')
        self.assertNotEqual(id1, id2)

    def test_classify_recommendation(self):
        self.assertEqual(
            self.classify('Organizations should adopt PQC immediately.', 'recommendations'),
            'recommendation',
        )

    def test_classify_factual(self):
        self.assertEqual(
            self.classify('RSA-2048 uses 2048-bit keys.', 'finding_1'),
            'factual',
        )

    def test_classify_synthesis(self):
        self.assertEqual(
            self.classify('Taken together, the results indicate a clear trend.', 'synthesis'),
            'synthesis',
        )


class TestBibliographyRule(unittest.TestCase):
    """F2 regression (E1-R1/E1-R12): a '### Sources of funding' subsection
    is body, not a bibliography. On 35d132d everything from it on was
    dropped (only 6 junk claims); all 25 body claims must be extracted,
    and bibliography entries must never become claims."""

    FUNDING_FIXTURE = os.path.join(FIXTURES, 'bibliography', 'funding_subsection_report.md')
    ENTRY_FORMS_FIXTURE = os.path.join(FIXTURES, 'bibliography', 'entry_forms_report.md')

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_claims_after_funding_subsection_extracted(self):
        out = run_ec('extract', '--report', self.FUNDING_FIXTURE, '--dir', self.tmpdir)
        self.assertEqual(out['status'], 'ok')
        self.assertEqual(out['claims_added'], 25)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertTrue(
            any('foundation partnered with three universities' in r['text'] for r in rows),
            'first funding sentence must survive as a claim',
        )
        self.assertTrue(
            any('Matching gift programs' in r['text'] for r in rows),
            'last funding sentence must survive as a claim',
        )

    def test_bibliography_entries_are_not_claims(self):
        run_ec('extract', '--report', self.FUNDING_FIXTURE, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertFalse(
            any(r['section_id'] in ('bibliography', 'sources') for r in rows),
            'bibliography entries are citations, not claims',
        )
        self.assertFalse(any('Alpha Institute' in r['text'] for r in rows))

    def test_postbib_appendix_claims_kept(self):
        run_ec('extract', '--report', self.ENTRY_FORMS_FIXTURE, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertTrue(
            any('appendix material' in r['text'].lower() for r in rows),
            'post-bibliography appendix stays in claim scope',
        )

    def test_sources_named_body_sections_and_fenced_heading_kept(self):
        """Review fix: only the real bibliography is dropped. '## Data
        sources', '### Sources of funding' and '## Sources of funding' are
        body; a fenced '## Bibliography' example is not a section heading,
        so the prose after the fence stays a claim (the builder's
        section-id skip dropped it)."""
        fixture = os.path.join(FIXTURES, 'bibliography', 'sources_named_sections_report.md')
        run_ec('extract', '--report', fixture, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        texts = ' '.join(r['text'] for r in rows)
        for phrase in ('national registries', 'national foundation paid',
                       'Corporate sponsors', 'Body prose continues',
                       'appendix material'):
            self.assertIn(phrase, texts)
        for entry in ('Alpha Institute', 'Beta Trust', 'Gamma Corp'):
            self.assertNotIn(entry, texts, 'bibliography entries are not claims')
        self.assertNotIn('bibliography', {r['section_id'] for r in rows})

    def test_citation_numbers_exclude_years_and_code(self):
        report = os.path.join(self.tmpdir, 'report.md')
        with open(report, 'w') as f:
            f.write(
                '## Finding\n\n'
                'The Q4 revenue increased by 23 percent [4, 5] while the design from [2024] '
                'and the snippet `config[9]` stay out of the citation numbers.\n'
            )
        run_ec('extract', '--report', report, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertEqual(rows[0]['_citation_numbers'], [4, 5])


class TestActionSectionClassification(unittest.TestCase):
    """Bug 11: a sentence under a heading that names an action or
    recommendation section (Action Items, Recommendations, Recommendation,
    Next Steps) is a recommendation whatever its wording; only a sentence
    carrying both a citation marker and a number stays factual. On
    bc009a4 every row below but the two pins classified the template's
    uncited action items as factual, and verify --strict failed the
    documented chain at step 8."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        from extract_claims import classify_claim
        cls.classify = staticmethod(classify_claim)

    def test_template_action_item_is_recommendation(self):
        self.assertEqual(
            self.classify('Adopt daily exit tickets with a cap of two questions.', 'action_items'),
            'recommendation',
        )

    def test_all_four_action_section_ids(self):
        for section_id in ('action_items', 'recommendations', 'recommendation', 'next_steps'):
            self.assertEqual(
                self.classify('Complete the migration within 30 days.', section_id),
                'recommendation',
                section_id,
            )

    def test_cited_sentence_with_number_stays_factual(self):
        self.assertEqual(
            self.classify('Adopt the cadence that lifted retention by 12 points [2].', 'next_steps'),
            'factual',
        )

    def test_cited_sentence_without_number_is_recommendation(self):
        self.assertEqual(
            self.classify('Prefer the weekly cadence for stable classes [3].', 'action_items'),
            'recommendation',
        )

    def test_uncited_sentence_with_number_is_recommendation(self):
        self.assertEqual(
            self.classify('Complete the migration within 30 days.', 'next_steps'),
            'recommendation',
        )

    def test_speculation_wording_in_action_section_is_recommendation(self):
        self.assertEqual(
            self.classify('Pilot deployments might reveal further constraints.', 'action_items'),
            'recommendation',
        )

    def test_bracketed_year_is_not_a_citation_marker(self):
        self.assertEqual(
            self.classify('Review the plan drafted in [2024] again this term.', 'next_steps'),
            'recommendation',
        )

    def test_near_name_heading_keeps_today_classification(self):
        self.assertEqual(
            self.classify('Complete the migration within 30 days.', 'recommended_tools'),
            'factual',
        )

    def test_longer_action_headings_are_action_sections(self):
        # validate_report's required-section gate accepts any '##' heading
        # containing the name, so these headings pass structure; their
        # slug forms must classify like the bare ids.
        for section_id in ('action_items_this_term_', 'next_steps_for_teachers',
                           'recommendation_option_a', 'recommendations_for_districts'):
            self.assertEqual(
                self.classify('Adopt daily exit tickets with a cap of two questions.', section_id),
                'recommendation',
                section_id,
            )

    def test_prefix_match_is_on_whole_slug_words(self):
        for section_id in ('action_plan', 'recommended_actions', 'next_stepsx',
                           'our_recommendation', 'key_findings_and_recommendations'):
            self.assertEqual(
                self.classify('The district runs twelve schools.', section_id),
                'factual',
                section_id,
            )

    def test_non_action_sections_stay_factual(self):
        for section_id in ('summary', 'key_points', 'executive_summary'):
            self.assertEqual(
                self.classify('The district runs twelve schools.', section_id),
                'factual',
                section_id,
            )

    def test_should_rule_still_first(self):
        self.assertEqual(
            self.classify('Teams should adopt the daily cadence.', 'key_points'),
            'recommendation',
        )


class TestScopeClassification(unittest.TestCase):
    """E2-R4/F9: a sentence that refers to the document and states its
    coverage or limits is scope, not a factual claim — the format
    templates invite them and they cannot be cited. On 1721ce0 the
    review's two sentences classed factual and failed verify --strict."""

    SCOPE_SENTENCE_1 = (
        'This brief only covers what the compounds are and where they '
        'occur naturally.'
    )
    SCOPE_SENTENCE_2 = 'That work sits outside the scope of this short note.'

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
        from extract_claims import classify_claim
        cls.classify = staticmethod(classify_claim)

    def test_review_scope_sentences_are_scope(self):
        for sentence in (self.SCOPE_SENTENCE_1, self.SCOPE_SENTENCE_2):
            self.assertEqual(self.classify(sentence, 'summary'), 'scope', sentence)

    def test_every_format_noun_with_a_coverage_phrase(self):
        cases = [
            ('This report only covers deployment regions in prose form.', 'report', 'only covers'),
            ('This note is limited to peer-reviewed evidence.', 'note', 'is limited to'),
            ('This summary focuses only on authentication options.', 'summary', 'focuses only on'),
            ('This catalog does not cover deprecated libraries.', 'catalog', 'does not cover'),
            ('This comparison covers only the shortlisted tools.', 'comparison', 'covers only'),
            ('This brief does not address pricing.', 'brief', 'does not address'),
            ('This report excludes private companies.', 'report', 'excludes'),
        ]
        for sentence, noun, phrase in cases:
            self.assertIn(noun, sentence.lower())
            self.assertIn(phrase, sentence.lower())
            self.assertEqual(self.classify(sentence, 'summary'), 'scope', sentence)

    def test_words_between_this_and_the_noun_still_match(self):
        # The review's "this short note" carries an adjective in the slot.
        self.assertEqual(
            self.classify('The safety data sits outside the scope of this short note.', 'summary'),
            'scope',
        )
        self.assertEqual(
            self.classify('This comprehensive report only covers the migration.', 'summary'),
            'scope',
        )

    def test_cited_sentence_stays_factual(self):
        self.assertEqual(
            self.classify('This report finds that catechins lower blood pressure [2].', 'summary'),
            'factual',
        )

    def test_number_outside_markers_stays_factual(self):
        self.assertEqual(
            self.classify('This brief covers 12 compounds in total.', 'summary'),
            'factual',
        )

    def test_bracketed_year_keeps_sentence_factual(self):
        # [2024] is a year, not a citation (shared rule), and its digits
        # count as a number outside the markers.
        self.assertEqual(
            self.classify('This note covers the compounds identified in [2024].', 'summary'),
            'factual',
        )

    def test_this_report_findings_stay_factual(self):
        # "finds"/"examines" are not coverage phrases, so a factual
        # opening about the report's findings never classes scope.
        for sentence in (
            'This report finds that catechins are abundant in brewed leaves.',
            'This report examines the impact of quantum computing on cryptography.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'factual', sentence)

    def test_third_person_coverage_stays_factual(self):
        # valid_report.md: "The report covers comprehensive research..."
        self.assertEqual(
            self.classify('The report covers comprehensive research on the test topic.', 'summary'),
            'factual',
        )

    def test_coverage_word_without_document_reference_stays_factual(self):
        self.assertEqual(
            self.classify('The study covers three regions in detail.', 'finding_1'),
            'factual',
        )

    def test_coverage_word_inside_another_word_stays_factual(self):
        # "discovers"/"uncovers" contain "covers" but are finding verbs;
        # the coverage words match whole words only.
        for sentence in (
            'This report discovers that catechins degrade quickly.',
            'This report uncovers a flaw in the trial data.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'factual', sentence)

    def test_document_reference_in_a_later_clause_stays_factual(self):
        # The document reference must be the sentence subject (or the
        # "outside the scope of this <noun>" form); a "this X" inside a
        # later clause whose own subject states coverage does not fire.
        for sentence in (
            'This is a summary; the chapter covers two centuries.',
            'The chapter that this report summarizes covers the era.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'factual', sentence)

    def test_plain_coverage_without_a_limit_stays_factual(self):
        # OB 2.2 review: a plain "This report covers <noun phrase>" let
        # 24 of 30 probe sentences with a presupposed fact in the object
        # ("the market, which grew sharply", "the largest producer")
        # out of the scored set. Only limitation forms ("only covers",
        # "is limited to", "does not cover", "outside the scope of")
        # are scope; plain coverage keeps the pre-E2-R4 factual type.
        for sentence in (
            'This report covers the European market.',
            'This brief focuses on consumer devices.',
            'This report covers the recession, a period of mass layoffs.',
            'This brief covers the region\'s rapid recovery.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'factual', sentence)

    def test_limited_scope_carrying_an_assertion_stays_factual(self):
        # OB 2.2 review probe: a limitation-shaped sentence whose object
        # states a quantity, cause, change, finding, comparison,
        # superlative or relative-clause predicate is a factual claim.
        for sentence in (
            'This report only covers forty percent of the market.',
            'This report only covers 40% of the market.',
            'This brief only covers twelve countries.',
            'This report only covers the majority of global lithium supply.',
            'This brief only covers how smoking causes lung cancer.',
            'This report only covers why the bridge collapsed.',
            'This report focuses only on why tariffs raised consumer prices.',
            'This report only covers the market, which grew sharply last year.',
            'This brief only covers EGCG, which lowers blood pressure.',
            'This report is limited to the firms that dominate the sector.',
            'This catalog only covers every compound that is toxic to cats.',
            'This report only covers a market that is larger than the auto industry.',
            'This brief focuses only on solar, now cheaper than coal.',
            'This report only covers the largest producer in the world.',
            'This summary only covers the regions hit hardest by the drought.',
            'This report only covers the leading cause of death in adults.',
            'This report only covers the drug and finds it reduces mortality.',
            'This comparison only covers both models and shows the newer one is faster.',
            'This note only covers the increase in emissions caused by the policy.',
            'This report only covers rising unemployment due to automation.',
            'This summary only covers the decline in prices after the merger.',
            'This report only covers the economic gains from the reform.',
            'This report only covers Tesla\'s record quarterly profit.',
            'This brief only covers the failed rollout of the new system.',
            'Lithium, which doubled in price, is outside the scope of this report.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'factual', sentence)

    def test_limited_scope_with_a_report_period_is_scope(self):
        # A year range naming the report's period is coverage, not a
        # quantity; a bracketed year still counts (see above).
        for sentence in (
            'This report only covers the period 2020–2024.',
            'This report is limited to the period from 2015 to 2024.',
            'This note only covers events since 2015.',
        ):
            self.assertEqual(self.classify(sentence, 'summary'), 'scope', sentence)

    def test_recommendation_words_beat_scope(self):
        self.assertEqual(
            self.classify('This report recommends focusing on retention.', 'summary'),
            'recommendation',
        )

    def test_action_section_beats_scope(self):
        self.assertEqual(
            self.classify('This brief covers two actions for next term.', 'action_items'),
            'recommendation',
        )


class TestScopeFixtureExtraction(unittest.TestCase):
    """tests/fixtures/quick_brief_scope.md: the quick-brief template
    filled with the review's two scope sentences, one planted uncited
    factual Summary sentence, and a cited "This report finds ... [2]"
    sentence (entry 4 reuses this fixture)."""

    FIXTURE = os.path.join(FIXTURES, 'quick_brief_scope.md')

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def rows(self):
        run_ec('extract', '--report', self.FIXTURE, '--dir', self.tmpdir)
        return run_ec('list', '--dir', self.tmpdir)['claims']

    def test_scope_sentences_typed_scope(self):
        rows = self.rows()
        # The second review sentence rides a semicolon-joined sentence.
        matches = [
            [r for r in rows if r['text'].startswith('This brief only covers what the compounds')],
            [r for r in rows if 'That work sits outside the scope of this short note' in r['text']],
        ]
        for rows_for_sentence, label in zip(matches, ('review sentence 1', 'review sentence 2')):
            self.assertEqual(len(rows_for_sentence), 1, label)
            self.assertEqual(rows_for_sentence[0]['claim_type'], 'scope', label)

    def test_exactly_two_scope_rows(self):
        scope_rows = [r for r in self.rows() if r['claim_type'] == 'scope']
        self.assertEqual(len(scope_rows), 2)

    def test_planted_uncited_summary_sentence_stays_factual(self):
        rows = self.rows()
        planted = [r for r in rows
                   if r['text'].startswith('The four catechin compounds')]
        self.assertEqual(len(planted), 1)
        self.assertEqual(planted[0]['claim_type'], 'factual')
        self.assertEqual(planted[0]['section_id'], 'summary')

    def test_cited_report_finds_sentence_stays_factual(self):
        rows = self.rows()
        cited = [r for r in rows if r['text'].startswith('This report finds')]
        self.assertEqual(len(cited), 1)
        self.assertEqual(cited[0]['claim_type'], 'factual')

    def test_key_points_factual_action_items_recommendation(self):
        by_section = {}
        for r in self.rows():
            by_section.setdefault(r['section_id'], set()).add(r['claim_type'])
        self.assertEqual(by_section.get('key_points'), {'factual'})
        self.assertEqual(by_section.get('action_items'), {'recommendation'})


class TestHelpListsExitCodes(unittest.TestCase):
    """E2-R10: extract_claims.py names its exit codes in --help."""

    def test_help_exit_codes(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, '--help'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        self.assertIn('input error', result.stdout)


class TestTemplateFixtureExtraction(unittest.TestCase):
    """The bug-11 fixture: the quick-brief template filled exactly as
    written. Action Items extract as recommendations (uncited, directive
    wording); Summary and Key Points stay factual."""

    FIXTURE = os.path.join(FIXTURES, 'claims', 'quick_brief_template.md')

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_action_items_recommendation_summary_factual(self):
        run_ec('extract', '--report', self.FIXTURE, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        by_section = {}
        for r in rows:
            by_section.setdefault(r['section_id'], set()).add(r['claim_type'])
        self.assertEqual(by_section.get('action_items'), {'recommendation'})
        for section_id in ('summary', 'key_points'):
            self.assertEqual(by_section.get(section_id), {'factual'}, section_id)


class TestExtractionStamping(unittest.TestCase):
    """E1-R8/F13: rows carry extraction_id + doc_position; re-extract
    supersedes, so the latest extraction is exactly the current report
    in document order and never mixes rows from older extractions."""

    REPORT_V1 = (
        '# Stamped Report\n\n'
        '## Finding 1\n\n'
        'First sentence cites the earliest registered source [1].\n'
        'Second sentence cites a later registered source [2].\n'
        'Third sentence exists only in the first version of the report.\n\n'
        '## Bibliography\n\n[1] A. [2] B.\n'
    )
    REPORT_V2 = (
        '# Stamped Report\n\n'
        '## Finding 1\n\n'
        'Second sentence cites a later registered source [2].\n'
        'First sentence cites the earliest registered source [1].\n'
        'A rewritten third sentence replaced the original one entirely.\n\n'
        '## Bibliography\n\n[1] A. [2] B.\n'
    )

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        open(os.path.join(self.tmpdir, 'claims.jsonl'), 'w').close()
        self.report_path = os.path.join(self.tmpdir, 'report.md')
        with open(self.report_path, 'w') as f:
            f.write(self.REPORT_V1)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    @staticmethod
    def _latest(claims_path):
        rows = [json.loads(l) for l in open(claims_path) if l.strip()]
        stamped = [r for r in rows if r.get('extraction_id')]
        latest = max(r['extraction_id'] for r in stamped)
        latest_rows = [r for r in stamped if r['extraction_id'] == latest]
        latest_rows.sort(key=lambda r: r['doc_position'])
        return rows, latest_rows

    def test_rows_stamped_in_document_order(self):
        out = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        rows = run_ec('list', '--dir', self.tmpdir)['claims']
        self.assertEqual(len(rows), 3)
        ids = {r['extraction_id'] for r in rows}
        self.assertEqual(ids, {out['extraction_id']})
        positions = [r['doc_position'] for r in rows]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual([r['text'][:5] for r in rows], ['First', 'Secon', 'Third'])
        self.assertEqual(rows[0]['doc_position'], 1)

    def test_reextract_supersedes_and_latest_extraction_is_current_report(self):
        run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        # The edit swaps the first two sentences and rewrites the third.
        with open(self.report_path, 'w') as f:
            f.write(self.REPORT_V2)
        out2 = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        self.assertGreater(out2['claims_added'], 0)   # the rewritten sentence
        self.assertGreater(out2['claims_skipped'], 0)  # the two kept sentences

        claims_path = os.path.join(self.tmpdir, 'claims.jsonl')
        all_rows, latest = self._latest(claims_path)
        # Superseded rows stay in the append-only file.
        self.assertGreater(len(all_rows), len(latest))
        self.assertTrue(any('exists only in the first version' in r['text'] for r in all_rows))
        # The latest extraction is exactly the current report, in the
        # current document order — the old third sentence is gone and
        # the swapped order is reflected.
        self.assertEqual([r['text'][:5] for r in latest], ['Secon', 'First', 'A rew'])

    def test_list_shows_only_the_latest_extraction(self):
        """Ticket 3.8: list selects the latest extraction (was: keep-last
        over every claim_id ever extracted, which kept listing a sentence
        the report no longer contains)."""
        run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        with open(self.report_path, 'w') as f:
            f.write(self.REPORT_V2)
        second = run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        out = run_ec('list', '--dir', self.tmpdir)
        # Exactly the current report's sentences; the deleted third
        # sentence's stale claim_id is gone.
        self.assertEqual(out['count'], 3)
        ids = [r['claim_id'] for r in out['claims']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(any('exists only in the first version' in r['text']
                             for r in out['claims']))
        # Every listed row comes from the second extraction.
        current = [r for r in out['claims']
                   if r.get('extraction_id') == second['extraction_id']]
        self.assertEqual(len(current), 3)


class TestDamagedClaimsStore(unittest.TestCase):
    """Epic 6 story 3's follow-through (E6-R3): extract, list and stats
    read claims.jsonl through jsonl_helpers.read_jsonl_guarded, so a line
    that is valid JSON but not an object -- a string, a number, a
    boolean, an array or null -- or a line that does not parse is exit 1,
    stdout empty, one {"error": ...} line on stderr naming the store file
    and its 1-based line number, no traceback, and claims.jsonl unchanged.
    The lenient read_jsonl came before: extract reached r['claim_id'] and
    crashed with TypeError (gate chain step 2 reported a crashed step with
    the traceback echoed); list and stats crashed with AttributeError."""

    DAMAGED = (('"a string"', 'string'), ('42', 'number'),
               ('true', 'boolean'), ('[1, 2]', 'list'), ('null', 'null'))
    # (the command's tokens, the subcommand its error names)
    COMMANDS = (
        (('extract', '--report', '{report}', '--dir', '{dir}'), 'extract'),
        (('list', '--dir', '{dir}'), 'list'),
        (('stats', '--dir', '{dir}'), 'stats'),
    )

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.report_path = os.path.join(self.tmpdir, 'report.md')
        with open(self.report_path, 'w') as f:
            f.write(SAMPLE_REPORT)
        run_ec('extract', '--report', self.report_path, '--dir', self.tmpdir)
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'rb') as f:
            self.good = f.read()
        self.assertTrue(self.good)

    def damage(self, damaged_line: str) -> int:
        """claims.jsonl as a blank line, its good rows, then the damaged
        line: blank lines never shift the count. Returns the damaged
        line's 1-based number."""
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'wb') as f:
            f.write(b'\n' + self.good + damaged_line.encode('utf-8') + b'\n')
        return self.good.count(b'\n') + 2

    def assert_refused(self, args: tuple, line_no: int, reason_head: str,
                       rerun: str) -> None:
        path = os.path.join(self.tmpdir, 'claims.jsonl')
        with open(path, 'rb') as f:
            before = f.read()
        argv = [a.format(report=self.report_path, dir=self.tmpdir)
                for a in args]
        result = run_ec_raw(*argv)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, '')
        for word in ('Traceback', 'TypeError', 'AttributeError'):
            self.assertNotIn(word, result.stderr)
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, repr(result.stderr))
        error = json.loads(lines[0])['error']
        self.assertTrue(error.startswith(
            f'{path} is malformed (line {line_no} {reason_head}'), error)
        self.assertTrue(error.endswith(
            f'; fix the file or re-create the run, then run {rerun} again'),
            error)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), before)

    def test_damaged_line_is_one_json_error_naming_store_and_line(self):
        # every subcommand, every non-object shape: the error names the
        # store path, the line and the JSON type
        for args, rerun in self.COMMANDS:
            for damaged, json_type in self.DAMAGED:
                with self.subTest(command=rerun, line=damaged):
                    line_no = self.damage(damaged)
                    self.assert_refused(
                        args, line_no,
                        f'is not a JSON object (it is a JSON {json_type}))',
                        rerun)

    def test_unparsable_line_keeps_is_malformed_and_gains_the_line(self):
        for args, rerun in self.COMMANDS:
            with self.subTest(command=rerun):
                line_no = self.damage('{oops')
                self.assert_refused(args, line_no,
                                    'is not valid JSON Lines (', rerun)

    def test_blank_lines_do_not_shift_the_count_or_change_a_run(self):
        # a blank first line and blank lines between the rows: every
        # subcommand runs as on the plain store
        with open(os.path.join(self.tmpdir, 'claims.jsonl'), 'wb') as f:
            f.write(b'\n' + b'\n\n'.join(self.good.splitlines()) + b'\n')
        self.assertGreater(run_ec('extract', '--report', self.report_path,
                                  '--dir', self.tmpdir)['claims_skipped'], 0)
        self.assertGreater(run_ec('list', '--dir', self.tmpdir)['count'], 0)
        self.assertGreater(run_ec('stats', '--dir', self.tmpdir)['total'], 0)

    def test_missing_claims_store_still_extracts(self):
        # a run folder with no claims.jsonl yet: the guarded reader reads
        # a missing store as empty, so the first extract writes it
        os.remove(os.path.join(self.tmpdir, 'claims.jsonl'))
        out = run_ec('extract', '--report', self.report_path,
                     '--dir', self.tmpdir)
        self.assertEqual(out['claims_added'], out['total_claims'])
        self.assertGreater(out['claims_added'], 0)

    def test_help_states_the_damaged_store_exit(self):
        result = run_ec_raw('--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit codes', result.stdout)
        self.assertIn('not valid JSON', result.stdout)
        self.assertIn('line number', result.stdout)


if __name__ == '__main__':
    unittest.main()
