"""A forum source in the gate chain: its quotes are checked against the
saved snapshot, reddit.com is never requested, a missing snapshot fails by
name, and its source entry carries the label and the provenance line."""

import json
import os
import shutil
import unittest
from unittest import mock

import test_run_gate_chain as chain
from forum_helpers import NoNetwork, ingest, load, rows, run

THREAD = 'https://www.reddit.com/r/selfhosted/comments/1zz9q4k/nightly_image_updates/'
ALPHA, BETA = 'https://example.com/alpha', 'https://example.com/beta'
QUOTE = ('I would pin every image tag and upgrade each service by hand')
LABEL = 'Forum source, not fully corroborated.'
PROVENANCE = ('Archive: Arctic Shift downloads, local copy, data 2014-07-08 to '
              '2026-11-30, retrieved 2026-12-28.')
ENTRY = (f'[3] "Nightly image updates". r/selfhosted, 2024-04-10. {LABEL} {PROVENANCE} '
         f'{THREAD}')
HANDLES = ('lantern_mole', 'quill_otter', 'harbor_fox_12', 'maple_relay',
           'tin_kettle', 'copper_wren')
NO_SNAPSHOT = 'is a forum source with no saved snapshot'
AWKWARD_TITLE = (
    'Is "latest" safe? [3] etc. TODO FIXME XXX TBD and so on [1-5] (2024) '
    'https://example.org/x would continue, Additional citations [citation '
    'needed] “curly” **bold** `code` <script>x</script> a | b.')


class Spy(chain.FakeUrlopen):
    """The canned pages; anything else is a 404. ``calls`` keeps the URLs."""

    def __init__(self):
        super().__init__(chain.ROUTES)

    def reddit(self):
        return [u for u in self.calls if 'reddit.com' in u or 'redd.it' in u]


class ForumRun(chain.RunnerCase):
    """Two web sources and one ingested thread, cited as [3]."""

    FIXTURE = 'forum_chain.md'
    REGISTRATION = (ALPHA, BETA)
    TITLE = None
    # an uncorroborated thread does not count toward the floor of three
    ESCAPE = ('--allow-below-floor', 'two web sources and one thread')

    def setUp(self):
        self.build_run()
        self.sid = self.ingest_thread(self.TITLE)
        self.add_quote(self.sid, QUOTE, 'ev_forum')
        # the run's numbering takes in the thread, so direct gate runs see it
        code, _out, err = run('citation_manager', 'assign-display-numbers',
                              '--dir', self.run_dir)
        self.assertEqual(code, 0, err)

    def ingest_thread(self, title):
        capture = 'post.json'
        if title is not None:
            doc = load('post.json')
            doc['data'][0]['title'] = title
            capture = os.path.join(self.run_dir, 'post-capture.json')
            with open(capture, 'w', encoding='utf-8') as f:
                json.dump(doc, f)
        code, out, err = ingest(self.run_dir, capture, 'comments.json')
        self.assertEqual(code, 0, err)
        return json.loads(out)['source_id']

    def add_quote(self, source_id, quote, evidence_id):
        with open(os.path.join(self.run_dir, 'evidence.jsonl'), 'a') as f:
            f.write(json.dumps({'evidence_id': evidence_id, 'source_id': source_id,
                                'quote': quote, 'evidence_type': 'direct_quote'}) + '\n')

    def gate(self, script, *args, network=None):
        """One command with the canned network; (code, output, spy)."""
        spy = network or Spy()
        with mock.patch('urllib.request.urlopen', spy), \
                mock.patch('time.sleep', lambda s: None):
            code, out, err = run(script, *args)
        return code, out + err, spy

    def report_text(self):
        with open(self.report, encoding='utf-8') as f:
            return f.read()

    def chain_passes(self):
        spy = Spy()
        code, out, err = self.run_runner(spy, argv_extra=self.ESCAPE)
        self.assertEqual(code, 0, f'stdout:\n{out}\nstderr:\n{err}')
        self.assertEqual(spy.reddit(), [])
        return out

    def snapshot_path(self):
        return os.path.join(self.run_dir, 'snapshots', f'{self.sid}.txt')


class QuoteAgainstSnapshot(ForumRun):
    def test_matching_quote_passes_with_no_network_at_all(self):
        with NoNetwork() as net:
            os.remove(os.path.join(self.run_dir, 'evidence.jsonl'))
            self.add_quote(self.sid, QUOTE, 'ev_forum')
            self.add_quote(self.sid, 'Have you tried a scheduled updater container?', 'ev_2')
            code, out, _ = run('verify_citations_v2', '--dir', self.run_dir, '--json')
        report = json.loads(out)
        statuses = {r.get('evidence_id'): r['status'] for r in report['detail']}
        self.assertEqual((statuses['ev_forum'], statuses['ev_2']),
                         ('verified', 'verified'))
        self.assertEqual(report['fidelity_misses'], 0)
        self.assertEqual(net.reddit_urls(), [])

    def test_changed_quote_fails(self):
        self.add_quote(self.sid, QUOTE.replace('by hand', 'automatically'), 'ev_bad')
        code, out, spy = self.gate('verify_citations_v2', '--dir', self.run_dir)
        self.assertEqual(code, 1, out)
        self.assertIn('quote not found', out)
        self.assertIn('forum source — quotes checked against the archive snapshot, '
                      'no request made', out)
        self.assertEqual(spy.reddit(), [])


class MissingSnapshot(ForumRun):
    def test_the_chain_fails_naming_the_source_once(self):
        os.remove(self.snapshot_path())
        spy = Spy()
        code, out, err = self.run_runner(spy, argv_extra=self.ESCAPE)
        self.assertEqual(code, 1)
        self.assertIn('step 12/15 (verify_citations_v2.py) -- exit 1', err)
        errors = [l for l in (out + err).splitlines() if NO_SNAPSHOT in l]
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith('ERROR: [3] Nightly image updates ('))
        self.assertIn('run forum_ingest.py on its raw capture', errors[0])
        self.assertEqual(spy.reddit(), [])

    def test_no_network_does_not_hide_it(self):
        os.remove(self.snapshot_path())
        code, out, _ = self.gate('verify_citations_v2', '--dir', self.run_dir,
                                 network=chain.NO_NETWORK)
        self.assertEqual(code, 1, out)
        self.assertIn(NO_SNAPSHOT, out)


class NeverRequested(ForumRun):
    WEB_REDDIT = 'https://old.reddit.com/r/homelab/comments/9zzzzz/a_thread/'

    def setUp(self):
        super().setUp()
        code, _out, err = run('citation_manager', 'register-source', '--dir',
                              self.run_dir, '--json',
                              json.dumps({'raw_url': self.WEB_REDDIT, 'title': 'Web link'}))
        self.assertEqual(code, 0, err)
        os.remove(os.path.join(self.run_dir, 'display_numbers.json'))

    def test_quote_gate_reports_the_web_link_unreachable(self):
        code, out, spy = self.gate('verify_citations_v2', '--dir', self.run_dir)
        self.assertEqual(code, 0, out)
        self.assertIn('Web link (%s) unreachable (reddit.com is never requested)'
                      % self.WEB_REDDIT, out)
        self.assertIn('register the thread with forum_ingest.py', out)
        self.assertNotIn(NO_SNAPSHOT, out)
        self.assertEqual(spy.reddit(), [])

    def test_reachability_gate_counts_snapshot_entries(self):
        with open(self.report, 'a', encoding='utf-8') as f:
            f.write(f'[4] "Web link". {self.WEB_REDDIT}\n')
        code, out, spy = self.gate('verify_citations', '--report', self.report,
                                   '--strict')
        self.assertIn('Snapshot Verified: 2/4', out)
        self.assertEqual(spy.reddit(), [])
        self.assertEqual(sorted(spy.calls), [ALPHA, BETA])

    def test_no_snapshot_line_without_a_reddit_entry(self):
        with open(self.report, encoding='utf-8') as f:
            text = f.read()
        with open(self.report, 'w', encoding='utf-8') as f:
            f.write(text.replace(THREAD, 'https://example.com/gamma'))
        _code, out, _spy = self.gate('verify_citations', '--report', self.report)
        self.assertNotIn('Snapshot Verified', out)

    def test_backfill_names_each_once_and_fetches_neither(self):
        for extra in ((), ('--refresh',)):
            with self.subTest(extra=extra):
                code, out, spy = self.gate('backfill_snapshots', '--dir',
                                           self.run_dir, *extra)
                self.assertEqual(code, 0, out)
                notes = [l for l in out.splitlines()
                         if 'forum source — not fetched; its snapshot comes from '
                            'forum_ingest.py' in l]
                self.assertEqual(len(notes), 2, out)
                self.assertEqual(spy.reddit(), [])


class TheEntry(ForumRun):
    def test_bibliography_entry(self):
        out = self.chain_passes()
        self.assertIn('gate chain passed', out)
        report = self.report_text()
        self.assertIn(ENTRY, report.splitlines())
        for handle in HANDLES:
            self.assertNotIn(handle, report)

    def test_hand_registered_row_with_no_provenance_or_date(self):
        code, out, err = run('citation_manager', 'register-source', '--dir',
                             self.run_dir, '--json', json.dumps({
                                 'raw_url': 'https://www.reddit.com/r/Homelab/comments/9zzzzz/x/',
                                 'source_type': 'forum', 'authors': ['someone_else']}))
        self.assertEqual(code, 0, err)
        self.assertNotIn('warning', json.loads(out))
        os.remove(os.path.join(self.run_dir, 'display_numbers.json'))
        code, out, _ = run('citation_manager', 'export-bibliography', '--dir',
                           self.run_dir, '--style', 'markdown')
        self.assertIn(f'[4] "Untitled". r/Homelab, n.d. {LABEL} Archive: not recorded, '
                      'retrieved not recorded. '
                      'https://www.reddit.com/r/Homelab/comments/9zzzzz/x/', out.splitlines())
        self.assertNotIn('someone_else', out)

    def test_an_entry_under_another_number_is_refused(self):
        self.chain_passes()
        text = self.report_text()
        swapped = (text.replace('[2] Beta', '[9] Beta').replace('[3] "Nightly', '[2] "Nightly')
                   .replace('[9] Beta', '[3] Beta'))
        with open(self.report, 'w', encoding='utf-8') as f:
            f.write(swapped)
        before = self.report_text()
        code, _out, err = run('citation_manager', 'renumber-report', '--dir', self.run_dir)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(json.loads(err)['mismatches']), 2)
        self.assertEqual(self.report_text(), before)


class TheChain(ForumRun):
    OUTPUTS = ('markdown', 'html_report')

    def test_markdown_and_html_pass_in_order(self):
        out = self.chain_passes()
        self.assertEqual(self.step_lines(out), chain.EXPECTED_ORDER)
        _code, checked, _spy = self.gate('verify_citations', '--report', self.report)
        self.assertIn('Snapshot Verified: 1/3', checked)
        html = self.read_html()
        for text in (LABEL[:-1], PROVENANCE[:-1], 'r/selfhosted, 2024-04-10'):
            self.assertIn(text, html)


class AwkwardTitle(TheChain):
    TITLE = AWKWARD_TITLE

    def test_markdown_and_html_pass_in_order(self):
        out = self.chain_passes()
        self.assertEqual(self.step_lines(out), chain.EXPECTED_ORDER)
        entry = next(l for l in self.report_text().splitlines()
                     if l.startswith('[3] "'))
        self.assertTrue(entry.endswith(f' {PROVENANCE} {THREAD}'), entry)
        self.assertEqual(entry.count('"'), 2)
        self.assertEqual(entry.count('https://'), 1)
        self.assertIn("Is 'latest' safe? (3) etc. TODO", entry)
        self.assertNotIn('<script>x', self.read_html())
        # the snapshot keeps the title as posted
        with open(self.snapshot_path(), encoding='utf-8') as f:
            self.assertIn(f'title: {AWKWARD_TITLE}\n', f.read())
        # and a second pass over the written entry still passes
        self.chain_passes()

    def test_the_text_checks_still_read_the_rest_of_the_report(self):
        self.chain_passes()
        with open(self.report, 'a', encoding='utf-8') as f:
            f.write('\n## Appendix\n\nTODO write this.\n')
        code, out, _ = self.gate('validate_report', '--report', self.report,
                                 '--format', chain.FORMAT)
        self.assertNotEqual(code, 0)
        self.assertIn('placeholder', out)


if __name__ == '__main__':
    unittest.main()
