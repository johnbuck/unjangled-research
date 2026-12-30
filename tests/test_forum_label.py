"""The lead records decide a forum source's label, rating and place in the
source floor; the report's prose decides none of them."""

import json
import os
import shutil
import unittest

import test_forum_gates as gates
from forum_helpers import ROOT, run

import forum_sources

LABEL = gates.LABEL
PLAIN_ENTRY = (f'[3] "Nightly image updates". r/selfhosted, 2024-04-10. {gates.PROVENANCE} '
               f'{gates.THREAD}')
FLOOR = ('--allow-below-floor', 'forum test')


class RecordedRun(gates.ForumRun):
    def record(self, outcome='found', point='Pin your image versions'):
        primary = [self.ids[gates.ALPHA]] if outcome == 'found' else []
        code, _out, err = run('lead_store', 'add', '--dir', self.run_dir, '--json', json.dumps({
            'source_id': self.sid, 'point': point, 'searches': ['pin image versions'],
            'outcome': outcome, 'primary_source_ids': primary}))
        self.assertEqual(code, 0, err)

    def damage_leads(self):
        with open(os.path.join(self.run_dir, 'leads.jsonl'), 'a', encoding='utf-8') as f:
            f.write('{broken\n')

    def renumbered_entry(self):
        for command in (('extract_claims', 'extract', '--report', self.report),
                        ('verify_claim_support', 'link'),
                        ('citation_manager', 'renumber-report')):
            code, out, err = run(*command, '--dir', self.run_dir)
            self.assertEqual(code, 0, out + err)
        self.assertEqual(code, 0, out + err)
        return next(l for l in self.report_text().splitlines() if l.startswith('[3] "'))

    def exported_entry(self):
        code, out, err = run('citation_manager', 'export-bibliography', '--dir',
                             self.run_dir, '--style', 'markdown')
        self.assertEqual(code, 0, err)
        return next(l for l in out.splitlines() if l.startswith('[3] "'))

    def write_report(self, text):
        with open(self.report, 'w', encoding='utf-8') as f:
            f.write(text)


class TheLabelFollowsTheRecords(RecordedRun):
    def test_no_lead_labels_the_entry(self):
        self.assertEqual(self.renumbered_entry(), gates.ENTRY)
        self.assertEqual(self.exported_entry(), gates.ENTRY)

    def test_a_found_lead_takes_the_label_off(self):
        self.record()
        self.assertEqual(self.renumbered_entry(), PLAIN_ENTRY)
        self.assertEqual(self.exported_entry(), PLAIN_ENTRY)

    def test_the_label_comes_back_when_a_lead_is_not_found(self):
        self.record()
        self.renumbered_entry()
        self.record('none_found', point='A second point')
        self.assertEqual(self.renumbered_entry(), gates.ENTRY)

    def test_prose_changes_nothing(self):
        plain = self.report_text()
        worded = plain.replace('## Key Points',
                               f'This is a {LABEL.lower()[:-1]}. {LABEL}\n\n## Key Points')
        for text in (plain, worded):
            self.write_report(text)
            self.assertEqual(self.renumbered_entry(), gates.ENTRY)
        self.record()
        for text in (plain, worded):
            self.write_report(text)
            self.assertEqual(self.renumbered_entry(), PLAIN_ENTRY)

    def test_a_label_typed_into_the_entry_is_replaced_from_the_records(self):
        self.record()
        self.write_report(self.report_text().replace(
            '"Feedback frequency', f'"{LABEL[:-1]} Feedback frequency'))
        self.assertEqual(self.renumbered_entry(), PLAIN_ENTRY)

    def test_a_damaged_record_file_leaves_the_label_on(self):
        self.record()
        self.damage_leads()
        self.assertEqual(self.renumbered_entry(), gates.ENTRY)
        self.assertEqual(self.exported_entry(), gates.ENTRY)


class TheRating(RecordedRun):
    def scores(self, expect=0):
        code, out, err = run('source_evaluator', '--dir', self.run_dir)
        self.assertEqual(code, expect, err)
        summary = json.loads(out)
        return summary, {s['source_id']: s for s in summary['sources']}

    def test_50_without_and_65_with_a_record(self):
        _summary, before = self.scores()
        forum = before[self.sid]
        self.assertEqual((forum['overall_score'], forum['recommendation']), (50.0, 'low_trust'))
        self.assertEqual(forum['factors']['corroboration'], 'not corroborated')
        self.record()
        _summary, after = self.scores()
        forum = after[self.sid]
        self.assertEqual((forum['overall_score'], forum['recommendation']),
                         (65.0, 'moderate_trust'))
        self.assertEqual(forum['factors']['corroboration'],
                         'corroborated by a registered primary source')
        for url in (gates.ALPHA, gates.BETA):
            sid = self.ids[url]
            self.assertEqual(after[sid], before[sid])
            self.assertNotIn('corroboration', after[sid]['factors'])

    def test_a_damaged_record_file_is_noted_and_scores_50(self):
        self.record()
        self.damage_leads()
        code, out, err = run('source_evaluator', '--dir', self.run_dir)
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        scored = {s['source_id']: s for s in summary['sources']}
        self.assertEqual(scored[self.sid]['overall_score'], 50.0)
        self.assertEqual(summary['defects'], [])
        self.assertIn('NOTE: ', err)
        self.assertIn('leads.jsonl', err)
        self.assertIn('not corroborated', err)

    def test_a_bare_reddit_url_scores_50(self):
        for url in (gates.THREAD, 'https://redd.it/1zz9q4k'):
            code, out, err = run('source_evaluator', '--url', url)
            self.assertEqual(code, 0, err)
            score = json.loads(out)
            self.assertEqual(score['overall_score'], 50.0)
            self.assertEqual(score['factors']['corroboration'], 'not corroborated')
        code, out, _ = run('source_evaluator', '--url', 'https://notreddit.com/a')
        self.assertNotIn('corroboration', json.loads(out)['factors'])


class TheFloor(RecordedRun):
    """quick-brief needs three sources; the run has two web ones and a thread."""

    def structure(self, *extra):
        return self.gate('validate_report', '--report', self.report,
                         '--format', 'quick-brief', *extra)

    def test_an_uncorroborated_thread_does_not_count(self):
        self.renumbered_entry()
        code, out, _ = self.structure()
        self.assertEqual(code, 1, out)
        self.assertIn('Only 2 sources for quick-brief (floor: ≥3; 1 forum source '
                      'not fully corroborated does not count)', out)

    def test_a_corroborated_thread_counts(self):
        self.record()
        self.renumbered_entry()
        code, out, _ = self.structure()
        self.assertEqual(code, 0, out)
        self.assertNotIn('does not count', out)
        self.assertIn('gate chain passed', self.chain_passes_without_a_flag())

    def chain_passes_without_a_flag(self):
        spy = gates.Spy()
        code, out, err = self.run_runner(spy)
        self.assertEqual(code, 0, f'{out}\n{err}')
        self.assertEqual(spy.reddit(), [])
        return out

    def test_the_escape_delivers_and_says_the_same(self):
        self.renumbered_entry()
        code, out, _ = self.structure(*FLOOR)
        self.assertEqual(code, 0, out)
        self.assertIn('1 forum source not fully corroborated does not count', out)

    def test_the_label_blocks_nothing_above_the_floor(self):
        # a third web source meets the floor; the labelled thread changes nothing
        text = self.report_text().replace('## Key Points',
                                          'A fourth source agrees [4].\n\n## Key Points')
        self.write_report(text + '[4] Delta (2024). "Cadence". https://example.com/delta\n')
        code, out, _ = self.structure()
        self.assertEqual(code, 0, out)


class TheTrace(RecordedRun):
    def trace(self, *extra):
        code, out, err = run('trace_citation', '--dir', self.run_dir, '--citation', '3', *extra)
        self.assertEqual(code, 0, err)
        return out

    def leads_line(self):
        return next(l for l in self.trace().splitlines() if l.startswith('    leads:'))

    def test_the_three_cases_read_differently(self):
        self.assertEqual(self.leads_line(),
                         '    leads: none recorded — not corroborated, label on')
        self.record('none_found')
        self.assertEqual(self.leads_line(),
                         '    leads: 1 recorded, 0 found — not corroborated, label on')
        self.record()
        self.record(point='A second point')
        self.assertEqual(self.leads_line(),
                         '    leads: 2 recorded, 2 found — corroborated, no label')

    def test_json(self):
        forum = json.loads(self.trace('--json'))['forum']
        self.assertEqual((forum['label'], forum['corroborated'], forum['leads']),
                         (forum_sources.FORUM_LABEL, False, []))
        self.record()
        forum = json.loads(self.trace('--json'))['forum']
        self.assertEqual((forum['label'], forum['corroborated']), (None, True))
        self.assertEqual([l['outcome'] for l in forum['leads']], ['found'])

    def test_a_damaged_record_file_is_one_note(self):
        self.record()
        self.damage_leads()
        out = self.trace()
        notes = [l for l in out.splitlines() if 'leads.jsonl' in l]
        self.assertEqual(len(notes), 1, out)
        self.assertIn('NOTE', notes[0])
        self.assertIn('label on', out)


class TheMethodDocs(unittest.TestCase):
    def doc(self, name):
        with open(os.path.join(ROOT, name), encoding='utf-8') as f:
            return ' '.join(f.read().split())

    def test_the_search_for_one_lead_is_bounded_by_depth(self):
        for name in ('references/citations.md', 'reference/methodology.md'):
            self.assertIn('quick 1, standard 2, deep 3, ultradeep 5', self.doc(name), name)

    def test_a_found_claim_is_cited_from_the_primary_source(self):
        for name in ('references/citations.md', 'reference/methodology.md'):
            self.assertIn("cite the primary source for that claim", self.doc(name), name)

    def test_the_label_wording_is_the_one_the_code_writes(self):
        self.assertIn(f'"{forum_sources.FORUM_LABEL}"', self.doc('references/citations.md'))


if __name__ == '__main__':
    unittest.main()
