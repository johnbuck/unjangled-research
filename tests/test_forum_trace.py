"""trace_citation.py on a forum source: the walk prints the provenance line
and the raw captures, reads run-folder files only, and names a missing or
changed file without failing."""

import hashlib
import json
import os
import shutil
import tempfile
import unittest

from forum_helpers import NoNetwork, ingest, rows, run, tree

THREAD = 'https://www.reddit.com/r/selfhosted/comments/1zz9q4k/nightly_image_updates/'
QUOTE = 'I would pin every image tag and upgrade each service'
PROVENANCE = ('Archive: Arctic Shift downloads, local copy, data 2014-07-08 to '
              '2026-11-30, retrieved 2026-12-28')


class Traced(unittest.TestCase):
    def setUp(self):
        self.net = NoNetwork()
        self.net.__enter__()
        self.addCleanup(self.net.__exit__, None, None, None)
        self.addCleanup(lambda: self.assertEqual(self.net.urls, []))
        self.tmp = tempfile.mkdtemp(prefix='ur-forum-trace-')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.run_dir = os.path.join(self.tmp, 'run')
        os.mkdir(self.run_dir)
        code, out, err = ingest(self.run_dir, 'post.json', 'comments.json')
        self.assertEqual(code, 0, err)
        self.sid = json.loads(out)['source_id']
        code, _out, err = run(
            'evidence_store', 'add', '--dir', self.run_dir, '--json', json.dumps({
                'source_id': self.sid, 'quote': QUOTE,
                'evidence_type': 'direct_quote', 'locator': f'{THREAD}zzq3ghj/'}))
        self.assertEqual(code, 0, err)
        code, _out, err = run('citation_manager', 'assign-display-numbers',
                              '--dir', self.run_dir)
        self.assertEqual(code, 0, err)

    def trace(self, *extra, run_dir=None, number=1):
        before = tree(run_dir or self.run_dir)
        code, out, err = run('trace_citation', '--dir', run_dir or self.run_dir,
                             '--citation', str(number), *extra)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(tree(run_dir or self.run_dir), before)
        return out, err

    def notes(self, out):
        return [line for line in out.splitlines() if line.startswith('NOTE:')]

    def raw(self, n):
        return f'snapshots/{self.sid}.raw.{n}.json'

    def raw_line(self, n):
        with open(os.path.join(self.run_dir, self.raw(n)), 'rb') as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return f'    raw capture: {self.raw(n)} (sha256 {digest[:12]}…)'


class TheWalk(Traced):
    def test_plain_output(self):
        out, err = self.trace()
        lines = out.splitlines()
        ledger, = rows(self.run_dir, 'snapshots.jsonl')
        self.assertEqual(lines[0], f'[1] Nightly image updates ({THREAD})')
        for line in (f'      1. direct_quote (locator: {THREAD}zzq3ghj/)',
                     f'         "{QUOTE}"',
                     '    forum: archive snapshot (reddit.com is never requested)',
                     f'    snapshot: snapshots/{self.sid}.txt',
                     '    fetched: 2026-12-28T09:30:00Z',
                     f'    sha256: {ledger["content_sha256"][:12]}…',
                     f'    provenance: {PROVENANCE}',
                     self.raw_line(1), self.raw_line(2)):
            self.assertIn(line, lines)
        self.assertEqual(self.notes(out), [])
        self.assertEqual(err, '')
        for handle in ('maple_relay', 'lantern_mole'):
            self.assertNotIn(handle, out)

    def test_json(self):
        out, _err = self.trace('--json')
        report = json.loads(out)
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual(report['forum'], {'provenance': row['provenance'],
                                           'provenance_line': PROVENANCE,
                                           'label': 'Forum source, not fully corroborated',
                                           'corroborated': False, 'leads': []})

    def test_a_copied_run_folder_reads_the_same(self):
        first, _ = self.trace()
        copy = os.path.join(self.tmp, 'elsewhere')
        shutil.copytree(self.run_dir, copy)
        shutil.rmtree(self.run_dir)
        second, _ = self.trace(run_dir=copy)
        self.assertEqual(second, first)


class MissingAndChanged(Traced):
    def test_no_snapshot(self):
        os.remove(os.path.join(self.run_dir, 'snapshots.jsonl'))
        os.remove(os.path.join(self.run_dir, f'snapshots/{self.sid}.txt'))
        out, _ = self.trace()
        note, = self.notes(out)
        self.assertIn('no snapshot saved for this forum source', note)
        self.assertIn('run forum_ingest.py on its raw capture', note)
        self.assertNotIn('live URL', out)
        self.assertNotIn('predates', out)
        self.assertIn(f'    provenance: {PROVENANCE}', out)
        out, err = self.trace('--json')
        self.assertIn('forum source', json.loads(out)['snapshot_note'])
        self.assertIn('forum_ingest.py', err)

    def test_snapshot_file_gone_or_changed(self):
        path = os.path.join(self.run_dir, f'snapshots/{self.sid}.txt')
        with open(path, 'a', encoding='utf-8') as f:
            f.write('edited\n')
        note, = self.notes(self.trace()[0])
        self.assertIn('no longer matches', note)
        self.assertIn('forum_ingest.py --refresh', note)
        os.remove(path)
        note, = self.notes(self.trace()[0])
        self.assertIn('could not be read', note)
        self.assertIn('run forum_ingest.py on its raw capture', note)

    def test_raw_file_gone(self):
        os.remove(os.path.join(self.run_dir, self.raw(2)))
        out, _ = self.trace()
        note, = self.notes(out)
        self.assertIn(f'raw capture {self.raw(2)} is missing', note)
        self.assertIn('restore it', note)
        self.assertIn(self.raw_line(1), out)

    def test_raw_file_changed(self):
        with open(os.path.join(self.run_dir, self.raw(1)), 'a') as f:
            f.write(' ')
        note, = self.notes(self.trace()[0])
        self.assertIn(f'raw capture {self.raw(1)} no longer matches', note)
        self.assertIn('restore it', note)

    def test_a_path_outside_the_snapshots_folder_is_not_read(self):
        path = os.path.join(self.run_dir, 'sources.jsonl')
        row, = rows(self.run_dir, 'sources.jsonl')
        row['provenance']['raw_files'] = ['../../etc/hostname']
        row['provenance']['raw_sha256'] = ['0' * 64]
        with open(path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(row) + '\n')
        note, = self.notes(self.trace()[0])
        self.assertIn('is not a raw capture file name', note)

    def test_hand_registered_row_without_provenance(self):
        row, = rows(self.run_dir, 'sources.jsonl')
        del row['provenance']
        with open(os.path.join(self.run_dir, 'sources.jsonl'), 'w') as f:
            f.write(json.dumps(row) + '\n')
        out, _ = self.trace()
        self.assertIn('    provenance: Archive: not recorded, retrieved not recorded', out)
        self.assertIn(self.raw_line(1), out)          # the snapshot header names it

    def test_the_captures_of_a_refresh_are_checked_too(self):
        code, _out, err = ingest(self.run_dir, 'post.json', 'comments.json',
                                 retrieved='2027-01-15T10:00:00Z', extra=('--refresh',))
        self.assertEqual(code, 0, err)
        out, _ = self.trace()
        self.assertEqual(self.notes(out), [])
        for n in (1, 2, 3, 4):
            self.assertIn(self.raw_line(n), out)
        os.remove(os.path.join(self.run_dir, self.raw(3)))
        with open(os.path.join(self.run_dir, self.raw(4)), 'a') as f:
            f.write(' ')
        gone, changed = self.notes(self.trace()[0])
        self.assertIn(f'raw capture {self.raw(3)} is missing', gone)
        self.assertIn(f'raw capture {self.raw(4)} no longer matches', changed)


class OtherSources(Traced):
    def test_a_web_source_traces_as_before(self):
        code, _out, err = run('citation_manager', 'register-source', '--dir',
                              self.run_dir, '--json', json.dumps(
                                  {'raw_url': 'https://example.com/a', 'title': 'A'}))
        self.assertEqual(code, 0, err)
        os.remove(os.path.join(self.run_dir, 'display_numbers.json'))
        out, _ = self.trace(number=2)
        row = rows(self.run_dir, 'sources.jsonl')[1]
        self.assertEqual(out.splitlines()[1:], [
            '[2] A (https://example.com/a)',
            f'    registered: {row["registered_at"]}',
            '    evidence: no rows cite this source',
            '    snapshot: none saved for this run',
            '    live URL: https://example.com/a',
            'NOTE: no snapshot saved (run predates snapshots)'])
        report = json.loads(self.trace('--json', number=2)[0])
        self.assertNotIn('forum', report)
        self.assertEqual(report['snapshot_note'],
                         'no snapshot saved (run predates snapshots)')


if __name__ == '__main__':
    unittest.main()
