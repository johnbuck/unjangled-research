"""PullPush, the last archive: its answers ingest into the same thread,
snapshot and quote check as the others."""

import json
import shutil
import tempfile
import unittest

from forum_helpers import NoNetwork, ingest, read, rows, run

import forum_ingest

THREAD = 'https://www.reddit.com/r/selfhosted/comments/1zz9q4k/nightly_image_updates/'
QUOTE = 'I would pin every image tag and upgrade each service by hand'
CAPTURES = ('pullpush_post.json', 'pullpush_comments.json')


class FromPullPush(unittest.TestCase):
    def setUp(self):
        self.run_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run_dir)

    def ingested(self):
        code, out, err = ingest(self.run_dir, *CAPTURES, archive='pullpush',
                                query='reddit/search/submission/?ids=1zz9q4k')
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        snapshot = read(self.run_dir, f'snapshots/{result["source_id"]}.txt')
        return result, snapshot.decode('utf-8')

    def test_the_three_archives_are_known(self):
        self.assertEqual(sorted(forum_ingest.ADAPTERS),
                         ['arctic_shift', 'arctic_shift_local', 'pullpush'])

    def test_the_source_row(self):
        result, _snapshot = self.ingested()
        self.assertEqual((result['comments'], result['data_range']), (2, None))
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual((row['source_type'], row['canonical_locator'].rstrip('/'),
                          row['published_at'][:10]),
                         ('forum', THREAD.rstrip('/'), '2024-04-10'))
        self.assertEqual((row['provenance']['archive'], row['provenance']['archive_name'],
                          row['provenance']['data_first']), ('pullpush', 'PullPush', None))

    def test_integer_ids_read_as_the_ids_they_are(self):
        """Older records give link_id and parent_id as plain numbers."""
        _result, snapshot = self.ingested()
        header = next(l for l in snapshot.splitlines()
                      if l.startswith('[comment] id=zzq3ghj '))
        self.assertIn('parent=zzq2def ', header)
        self.assertIn(f'permalink={THREAD}zzq3ghj/', header)
        self.assertIn('On a "shared" box', snapshot)

    def test_a_quote_checks_against_its_snapshot_with_no_network(self):
        result, _snapshot = self.ingested()
        code, _out, err = run('evidence_store', 'add', '--dir', self.run_dir, '--json',
                              json.dumps({'source_id': result['source_id'], 'quote': QUOTE,
                                          'evidence_type': 'direct_quote'}))
        self.assertEqual(code, 0, err)
        with NoNetwork() as net:
            code, out, err = run('verify_citations_v2', '--dir', self.run_dir, '--json')
        self.assertEqual(code, 0, out + err)
        self.assertEqual([r['status'] for r in json.loads(out)['detail']
                          if r.get('evidence_id')], ['verified'])
        self.assertEqual(net.reddit_urls(), [])


if __name__ == '__main__':
    unittest.main()
