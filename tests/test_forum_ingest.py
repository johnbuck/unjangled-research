"""forum_ingest.py: a saved thread becomes a forum source, a snapshot and
kept raw files, with no network."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from forum_helpers import (HERE, RETRIEVED, ROOT, SCRIPTS, NoNetwork, fixture,
                           ingest, load, read, rows, run, tree)
import forum_ingest
from schema_validator import load_schema, schema_errors

SOURCE_SCHEMA = load_schema(os.path.join(ROOT, 'schemas', 'source.schema.json'))
LEDGER_SCHEMA = load_schema(os.path.join(ROOT, 'schemas', 'source_snapshot.schema.json'))
THREAD = 'https://www.reddit.com/r/selfhosted/comments/1zz9q4k/nightly_image_updates/'
PAIR = ('post.json', 'comments.json')


class Base(unittest.TestCase):
    def setUp(self):
        self.net = NoNetwork()
        self.net.__enter__()
        self.addCleanup(self.net.__exit__, None, None, None)
        self.addCleanup(lambda: self.assertEqual(self.net.urls, []))
        self.tmp = tempfile.mkdtemp(prefix='ur-forum-')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.run_dir = os.path.join(self.tmp, 'run')
        os.mkdir(self.run_dir)

    def saved(self, *captures, **kwargs):
        code, out, err = ingest(self.run_dir, *(captures or PAIR), **kwargs)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def refused(self, *captures, expect=1, **kwargs):
        before = tree(self.run_dir)
        code, out, err = ingest(self.run_dir, *(captures or PAIR), **kwargs)
        self.assertEqual(code, expect, out + err)
        self.assertEqual(out, '')
        self.assertEqual(tree(self.run_dir), before)
        return err

    def capture(self, name, doc):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))
        return path

    def post_with(self, **fields):
        doc = load('post.json')
        doc['data'][0].update(fields)
        for key, value in fields.items():
            if value is None:
                del doc['data'][0][key]
        return self.capture('post-edited.json', doc)

    def comments_with(self, records, name='comments-edited.json'):
        return self.capture(name, {'data': records})

    def snapshot(self, source_id):
        return read(self.run_dir, f'snapshots/{source_id}.txt').decode('utf-8')

    def header(self, text, item_id):
        return next(line for line in text.splitlines() if f' id={item_id} ' in line)


class RegisterAndSave(Base):
    def test_row_snapshot_ledger_and_raw_files(self):
        out = self.saved()
        sid = out['source_id']
        canonical = THREAD.rstrip('/')
        self.assertEqual(sid, hashlib.sha256(canonical.encode()).hexdigest()[:16])
        self.assertEqual(out, {
            'status': 'registered', 'source_id': sid, 'canonical_locator': canonical,
            'snapshot': 'written', 'snapshot_file': f'snapshots/{sid}.txt',
            'comments': 6, 'partial': True, 'unsettled_items': 0,
            'raw_files': [f'snapshots/{sid}.raw.1.json', f'snapshots/{sid}.raw.2.json'],
            'data_range': ['2014-07-08', '2026-11-30']})

        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual(schema_errors(SOURCE_SCHEMA, row), [])
        self.assertEqual(
            (row['source_type'], row['raw_url'], row['title'], row['authors'],
             row['year'], row['published_at']),
            ('forum', THREAD, 'Nightly image updates', None, '2024', '2024-04-10'))
        provenance = row['provenance']
        self.assertEqual(
            (provenance['archive'], provenance['archive_name'], provenance['query'],
             provenance['retrieved_at'], provenance['data_first'],
             provenance['data_through']),
            ('arctic_shift_local', 'Arctic Shift downloads, local copy',
             'posts/ids?ids=1zz9q4k', RETRIEVED, '2014-07-08', '2026-11-30'))
        for name, raw, digest in zip(PAIR, provenance['raw_files'],
                                     provenance['raw_sha256']):
            with open(fixture(name), 'rb') as f:
                original = f.read()
            self.assertEqual(read(self.run_dir, raw), original)
            self.assertEqual(digest, hashlib.sha256(original).hexdigest())

        ledger, = rows(self.run_dir, 'snapshots.jsonl')
        text = self.snapshot(sid)
        self.assertEqual(ledger['fetched_at'], RETRIEVED)
        self.assertEqual(ledger['content_sha256'],
                         hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(ledger['url'], THREAD)

    def test_snapshot_layout(self):
        out = self.saved()
        text = self.snapshot(out['source_id'])
        lines = text.splitlines()
        self.assertEqual(lines[:6], [
            'Reddit thread archive snapshot', f'thread: {THREAD}',
            'title: Nightly image updates', 'subreddit: r/selfhosted',
            'archive: Arctic Shift downloads, local copy (arctic_shift_local)',
            f'retrieved: {RETRIEVED}'])
        self.assertIn('comments: 6 of 11 returned (partial thread: the archive '
                      'returned only the comments listed below)', lines)
        self.assertEqual(
            self.header(text, '1zz9q4k'),
            '[post] id=1zz9q4k created=2024-04-10T04:23:31Z handle=lantern_mole '
            f'score=1 replies=11 parent=none permalink={THREAD}')
        self.assertEqual(
            self.header(text, 'zzq3ghj'),
            '[comment] id=zzq3ghj created=2024-04-10T09:13:09Z handle=maple_relay '
            f'score=1 parent=zzq2def permalink={THREAD}zzq3ghj/')
        self.assertIn('Have you tried a scheduled updater container?', text)
        self.assertEqual(sum(l.startswith('[comment] ') for l in lines), 6)

    def test_no_stated_date_range_is_null(self):
        out = self.saved('old_post.json', 'old_comments.json')
        self.assertIsNone(out['data_range'])
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertIsNone(row['provenance']['data_first'])
        self.assertIsNone(row['provenance']['data_through'])

    def test_comment_without_permalink_gets_one_and_deleted_is_ordinary(self):
        out = self.saved('old_post.json', 'old_comments.json')
        text = self.snapshot(out['source_id'])
        thread = ('https://www.reddit.com/r/selfhosted/comments/3zzq8w/'
                  'self_hosted_help_desk_for_relatives/')
        self.assertTrue(self.header(text, 'zzr1abc').endswith(f'permalink={thread}zzr1abc/'))
        deleted = self.header(text, 'zzr2def')
        self.assertIn('handle=[deleted] score=1 parent=zzr1abc', deleted)
        self.assertIn(deleted + '\n\n[deleted]\n', text)
        self.assertIs(out['partial'], False)

    def test_no_slug_is_invented(self):
        out = self.saved(self.post_with(permalink=None))
        self.assertEqual(out['canonical_locator'],
                         'https://www.reddit.com/r/selfhosted/comments/1zz9q4k')

    def test_a_foreign_permalink_is_not_trusted(self):
        out = self.saved(self.post_with(permalink='https://example.org/r/a/comments/x/y/'))
        self.assertEqual(out['canonical_locator'],
                         'https://www.reddit.com/r/selfhosted/comments/1zz9q4k')

    def test_link_post_keeps_its_link(self):
        out = self.saved(self.post_with(url='https://github.com/example/tool'))
        self.assertIn('\n\nlink: https://github.com/example/tool\n\nEvery service here',
                      self.snapshot(out['source_id']))

    def test_entities_and_bad_characters(self):
        path = self.post_with(selftext='A &amp; B\r\n&gt; quoted \ud800', title='x\n  y')
        out = self.saved(path)
        text = self.snapshot(out['source_id'])
        self.assertIn('A & B\n> quoted ?', text)
        self.assertIn('title: x y\n', text)

    def test_comment_pages_are_merged_once(self):
        records = load('comments.json')['data']
        first = self.comments_with(records[:4], 'page1.json')
        second = self.comments_with(records[3:], 'page2.json')
        out = self.saved('post.json', first, second)
        self.assertEqual(out['comments'], 6)
        self.assertEqual(len(out['raw_files']), 3)

    def test_comment_count_statements(self):
        cases = [
            (6, False, 'comments: 6 of 6 returned (complete)'),
            (4, False, 'comments: 6 returned (the post counts 4)'),
            (None, None, 'comments: 6 returned (total unknown: the capture states none)'),
        ]
        for count, partial, line in cases:
            with self.subTest(count=count):
                shutil.rmtree(self.run_dir)
                os.mkdir(self.run_dir)
                out = self.saved(self.post_with(num_comments=count), 'comments.json')
                self.assertEqual(out['partial'], partial)
                self.assertIn(line, self.snapshot(out['source_id']).splitlines())


class UnsettledItems(Base):
    def test_young_items_show_no_score_or_count(self):
        post = load('post.json')['data'][0]
        records = load('comments.json')['data'][:2]
        records[0]['created_utc'] = post['created_utc'] + 3600
        records[0]['score'] = 987654
        records[1]['created_utc'] = None
        records[1]['score'] = 876543
        out = self.saved(self.post_with(score=765432, num_comments=654321),
                         self.comments_with(records),
                         retrieved='2024-04-12T04:23:30Z')   # one second short of 48 h
        text = self.snapshot(out['source_id'])
        self.assertEqual(out['unsettled_items'], 3)
        for number in ('987654', '876543', '765432', '654321'):
            self.assertNotIn(number, text)
        withheld = 'withheld: under 48 hours old at retrieval'
        self.assertIn(f'score {withheld} replies {withheld}', self.header(text, '1zz9q4k'))
        self.assertIn(f'score {withheld} parent=', self.header(text, 'zzq1abc'))
        self.assertIn('created=unknown', self.header(text, 'zzq2def'))
        self.assertIn('comments: 2 returned (total withheld: the post is under 48 hours '
                      'old at retrieval)', text)
        self.assertIsNone(out['partial'])

    def test_48_hours_old_is_settled(self):
        out = self.saved('post.json', retrieved='2024-04-12T04:23:31Z')
        self.assertEqual(out['unsettled_items'], 0)
        self.assertIn('score=1 replies=11', self.snapshot(out['source_id']))


class Refusals(Base):
    def test_missing_flags(self):
        base = {'--dir': self.run_dir, '--archive': 'arctic_shift', '--capture':
                fixture('post.json'), '--query': 'q', '--retrieved-at': RETRIEVED}
        for missing in base:
            with self.subTest(flag=missing):
                args = [x for k, v in base.items() if k != missing for x in (k, v)]
                code, out, err = run('forum_ingest', *args)
                self.assertEqual((code, out), (2, ''))
                self.assertIn(missing, err)
                self.assertEqual(tree(self.run_dir), {})

    def test_bad_retrieval_time_and_blank_query(self):
        for value in ('yesterday', '2026-12-28', '2026-12-28T09:30:00',
                      '2026-12-28T09:30:00+02:00', '2026-13-28T09:30:00Z'):
            with self.subTest(value=value):
                self.assertIn('--retrieved-at', self.refused(expect=2, retrieved=value))
        self.assertIn('--query', self.refused(expect=2, query='  '))

    def test_utc_offset_spelling_is_accepted(self):
        out = self.saved(retrieved='2026-12-28T09:30:00.250+00:00')
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual(row['provenance']['retrieved_at'], RETRIEVED, out)

    def test_unknown_archive(self):
        err = self.refused(archive='pushshift_mirror')
        self.assertIn('pushshift_mirror', err)

    def test_damaged_captures_name_the_file(self):
        post = load('post.json')['data'][0]
        comment = load('comments.json')['data'][0]
        cases = {
            'broken.json': '{"data": [',
            'deep.json': '[' * 100000,
            'nodata.json': {'rows': []},
            'error.json': {'data': None, 'error': 'the search took too long'},
            'string.json': {'data': ['x']},
            'noid.json': {'data': [{'title': 't'}]},
            'other.json': {'data': [{'id': 'zzz'}]},
            'twoposts.json': {'data': [post, dict(post, id='1b3zzzz')]},
            'foreign.json': {'data': [post, dict(comment, link_id='t3_1b3zzzz')]},
            'nosub.json': {'data': [dict(post, subreddit='../x')]},
            'commentsonly.json': {'data': [comment]},
        }
        for name, doc in cases.items():
            with self.subTest(case=name):
                err = self.refused(self.capture(name, doc))
                self.assertIn(name, err)
                self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn('took too long', self.refused(
            self.capture('error.json', cases['error.json'])))
        self.assertIn('missing.json', self.refused(os.path.join(self.tmp, 'missing.json')))

    def test_not_a_run_folder(self):
        code, _out, err = ingest(os.path.join(self.tmp, 'nowhere'), *PAIR)
        self.assertEqual(code, 1)
        self.assertIn('not a run directory', err)

    def test_malformed_store(self):
        with open(os.path.join(self.run_dir, 'sources.jsonl'), 'w') as f:
            f.write('not json\n')
        self.assertIn('sources.jsonl is malformed', self.refused())

    def test_a_crosspost_names_the_original(self):
        original = '/r/homelab/comments/zz1orig/the_first_post/'
        cases = [
            ({'crosspost_parent': 't3_zz1orig',
              'crosspost_parent_list': [{'id': 'zz1orig', 'permalink': original}]},
             f'crosspost of: https://www.reddit.com{original}'),
            ({'crosspost_parent': 't3_zz1orig'},
             'crosspost of: https://www.reddit.com/comments/zz1orig/'),
        ]
        for extra, line in cases:
            with self.subTest(line=line):
                shutil.rmtree(self.run_dir)
                os.mkdir(self.run_dir)
                out = self.saved(self.post_with(**extra))
                text = self.snapshot(out['source_id'])
                self.assertIn(line, text.split('\n\n')[0].splitlines())
        shutil.rmtree(self.run_dir)
        os.mkdir(self.run_dir)
        self.assertNotIn('crosspost', self.snapshot(self.saved()['source_id']))


class Reingest(Base):
    def test_repeat_keeps_the_first_copy(self):
        first = self.saved()
        before = tree(self.run_dir)
        again = self.saved(retrieved='2026-12-29T00:00:00Z')
        self.assertEqual(tree(self.run_dir), before)
        self.assertEqual(again, {
            'status': 'reused', 'source_id': first['source_id'],
            'canonical_locator': first['canonical_locator'], 'snapshot': 'kept',
            'snapshot_file': first['snapshot_file'], 'comments': None,
            'partial': None, 'unsettled_items': None,
            'raw_files': first['raw_files'], 'data_range': first['data_range']})

    def test_another_slug_is_the_same_thread(self):
        first = self.saved()
        before = tree(self.run_dir)
        renamed = self.post_with(
            permalink='/r/SelfHosted/comments/1zz9q4k/a_different_slug/')
        again = self.saved(renamed, 'comments.json')
        self.assertEqual((again['status'], again['source_id']),
                         ('reused', first['source_id']))
        self.assertEqual(tree(self.run_dir), before)

    def test_a_hand_row_with_a_short_link_still_gets_thread_permalinks(self):
        code, _out, err = run(
            'citation_manager', 'register-source', '--dir', self.run_dir, '--json',
            json.dumps({'raw_url': 'https://redd.it/1zz9q4k', 'source_type': 'forum',
                        'canonical_locator': THREAD.rstrip('/')}))
        self.assertEqual(code, 0, err)
        out = self.saved()
        self.assertEqual(out['status'], 'reused')
        self.assertIn(f'thread: {THREAD}\n', self.snapshot(out['source_id']))

    def test_refresh_adds_files_and_a_ledger_row_only(self):
        first = self.saved()
        row_bytes = read(self.run_dir, 'sources.jsonl')
        sid = first['source_id']
        renamed = self.post_with(permalink='/r/selfhosted/comments/1zz9q4k/new_slug/',
                                 selftext='Edited since.')
        out = self.saved(renamed, 'comments.json', retrieved='2027-01-15T10:00:00Z',
                         extra=('--refresh',))
        self.assertEqual((out['status'], out['snapshot']), ('reused', 'refreshed'))
        self.assertEqual(out['raw_files'], [f'snapshots/{sid}.raw.3.json',
                                            f'snapshots/{sid}.raw.4.json'])
        self.assertEqual(read(self.run_dir, 'sources.jsonl'), row_bytes)
        self.assertEqual([r['fetched_at'] for r in rows(self.run_dir, 'snapshots.jsonl')],
                         [RETRIEVED, '2027-01-15T10:00:00Z'])
        text = self.snapshot(sid)
        self.assertIn('Edited since.', text)
        self.assertIn(f'thread: {THREAD}\n', text)          # the first slug stays
        self.assertIn(f'raw capture: snapshots/{sid}.raw.3.json', text)
        with open(fixture('post.json'), 'rb') as f:
            self.assertEqual(read(self.run_dir, f'snapshots/{sid}.raw.1.json'), f.read())

    def test_refresh_from_another_archive_is_refused(self):
        self.saved()
        err = self.refused(archive='arctic_shift', extra=('--refresh',))
        self.assertIn('arctic_shift_local', err)

    def test_a_row_without_its_snapshot_is_saved_again(self):
        sid = self.saved()['source_id']
        os.remove(os.path.join(self.run_dir, f'snapshots/{sid}.txt'))
        self.assertIn('arctic_shift_local', self.refused(archive='arctic_shift'))
        out = self.saved()
        self.assertEqual((out['status'], out['snapshot']), ('reused', 'written'))
        self.assertEqual(len(rows(self.run_dir, 'sources.jsonl')), 1)
        self.assertIn('Nightly image updates', self.snapshot(sid))


class AThreadRegisteredByHand(Base):
    """Ingest completes a row registered first: it keeps the row, records the
    thread beside the snapshot, and every reader takes the blanks from there."""

    LINE = ('Archive: Arctic Shift downloads, local copy, data 2014-07-08 to 2026-11-30, '
            'retrieved 2026-12-28.')

    def register(self, **fields):
        code, out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                             '--json', json.dumps({'raw_url': THREAD, **fields}))
        self.assertEqual(code, 0, err)
        sid = json.loads(out)['source_id']
        with open(os.path.join(self.run_dir, 'evidence.jsonl'), 'w', encoding='utf-8') as f:
            f.write(json.dumps({'evidence_id': 'e1', 'source_id': sid,
                                'quote': 'pin every image tag and upgrade each service',
                                'evidence_type': 'direct_quote'}) + '\n')
        return sid

    def command(self, *args):
        code, out, err = run(*args, '--dir', self.run_dir)
        return code, out + err

    def entry(self):
        code, out = self.command('citation_manager', 'export-bibliography',
                                 '--style', 'markdown')
        self.assertEqual(code, 0, out)
        return next(l for l in out.splitlines() if l.startswith('[1] '))

    def completes(self, sid, title):
        registry = read(self.run_dir, 'sources.jsonl')
        out = self.saved()
        self.assertEqual((out['status'], out['source_id'], out['snapshot']),
                         ('reused', sid, 'written'))
        self.assertEqual(read(self.run_dir, 'sources.jsonl'), registry)   # append-only
        ledger, = rows(self.run_dir, 'snapshots.jsonl')
        self.assertEqual(schema_errors(LEDGER_SCHEMA, ledger), [])
        self.assertEqual(self.entry(),
                         f'[1] "{title}". r/selfhosted, 2024-04-10. Forum source, not fully '
                         f'corroborated. {self.LINE} {THREAD}')
        code, out = self.command('trace_citation', '--citation', '1')
        self.assertIn(f'provenance: {self.LINE[:-1]}', out)
        code, out = self.command('source_evaluator')
        self.assertEqual(json.loads(out)['sources'][0]['overall_score'], 50.0)
        code, out = self.command('lead_store', 'add', '--json', json.dumps(
            {'source_id': sid, 'point': 'p', 'outcome': 'none_found'}))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved()['snapshot'], 'kept')
        self.assertEqual(len(rows(self.run_dir, 'snapshots.jsonl')), 1)

    def test_a_forum_row_without_provenance(self):
        sid = self.register(source_type='forum', title='My title')
        self.completes(sid, 'My title')

    def test_a_web_row_for_the_thread(self):
        sid = self.register(authors=['someone'])
        code, out = self.command('verify_citations_v2')
        self.assertIn('register the thread with forum_ingest.py', out)
        self.completes(sid, 'Nightly image updates')
        code, out = self.command('verify_citations_v2')
        self.assertEqual(code, 0, out)
        self.assertIn('quote verified', out)

    def test_a_web_row_for_one_comment(self):
        code, out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                             '--json', json.dumps({'raw_url': THREAD + 'zzq3ghj/'}))
        self.assertEqual(code, 0, err)
        out = self.saved()
        self.assertEqual(out['source_id'],
                         rows(self.run_dir, 'sources.jsonl')[0]['source_id'])
        self.assertIn(f'thread: {THREAD}\n', self.snapshot(out['source_id']))
        self.assertEqual(len(rows(self.run_dir, 'sources.jsonl')), 1)


class TheArchiveAddressStaysOut(Base):
    """--query may arrive with the user's private archive address in it; no
    file of the run keeps the scheme, the host or the credentials."""

    PRIVATE = (b'archive-box', b'192.0.2.7', b'2001:db8', b'changeme', b':8123')
    ASKED = '/api/posts/ids?ids=1zz9q4k'
    ADDRESSES = ('http://archive-box.example:8123', 'https://user:changeme@archive-box:8123',
                 'HTTP://192.0.2.7:8123', 'http://[2001:db8::1]:8123',
                 '//archive-box.example', 'archive-box:8123', '192.0.2.7:8123',
                 'user:changeme@archive-box.example:8123')

    def recorded(self):
        row, = rows(self.run_dir, 'sources.jsonl')
        return row['provenance']['query']

    def assert_nowhere(self):
        for path, data in tree(self.run_dir).items():
            for private in self.PRIVATE:
                with self.subTest(path=path, private=private):
                    self.assertNotIn(private, data)

    def test_every_way_of_writing_it(self):
        for address in self.ADDRESSES:
            with self.subTest(address=address):
                shutil.rmtree(self.run_dir)
                os.mkdir(self.run_dir)
                self.saved(query=f'GET {address}{self.ASKED}; {address}/api/comments/search'
                                 '?link_id=1zz9q4k&limit=25000')
                self.assertEqual(self.recorded(), f'GET {self.ASKED}; /api/comments/search'
                                                  '?link_id=1zz9q4k&limit=25000')
                self.assert_nowhere()

    def test_an_address_and_nothing_else(self):
        self.saved(query='http://user:changeme@archive-box.example:8123')
        self.assertEqual(self.recorded(), 'request not recorded')
        self.assert_nowhere()

    def test_the_configured_address_without_a_request_path(self):
        with mock.patch.dict(os.environ, {'REDDIT_ARCHIVE_URL': 'http://archive-box:8123'}):
            self.saved(query='archive-box:8123 posts/ids?ids=1zz9q4k')
        self.assertEqual(self.recorded(), 'posts/ids?ids=1zz9q4k')
        self.assert_nowhere()

    def test_a_request_written_as_asked_is_kept(self):
        for query in ('posts/ids?ids=1zz9q4k; comments/search?link_id=1zz9q4k&limit=25000',
                      'reddit/search/submission/?ids=1zz9q4k', self.ASKED):
            with self.subTest(query=query):
                shutil.rmtree(self.run_dir)
                os.mkdir(self.run_dir)
                self.saved(query=query)
                self.assertEqual(self.recorded(), query)

    def test_a_store_named_like_an_ordinary_word(self):
        ordinary = 'subreddit=nas&body=nas rebuild'
        with mock.patch.dict(os.environ, {'REDDIT_ARCHIVE_URL': 'http://nas'}):
            self.saved(query=ordinary)
            self.assertEqual(self.recorded(), ordinary)
            # lead searches go through the same call, without every_url
            strip = forum_ingest.without_archive_address
            self.assertEqual(strip(ordinary), ordinary)
            for written, kept in (
                    (f'GET http://nas{self.ASKED}', f'GET {self.ASKED}'),
                    ('HTTP://user:changeme@NAS/api/status', '/api/status'),
                    ('http://nas:8123 posts', 'posts'),
                    ('see http://nas', 'see'),
                    ('//nas posts', 'posts'),
                    ('nas:8123 posts', 'posts'),
                    ('user:changeme@nas posts', 'posts'),
                    (f'nas{self.ASKED}', self.ASKED)):
                with self.subTest(written=written):
                    self.assertEqual(strip(written), kept)

    def test_the_record_beside_a_hand_registered_row(self):
        code, _out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                              '--json', json.dumps({'raw_url': THREAD, 'source_type': 'web'}))
        self.assertEqual(code, 0, err)
        self.saved(query=f'http://user:changeme@archive-box.example:8123{self.ASKED}')
        self.assertIn(self.ASKED.encode(), read(self.run_dir, 'snapshots.jsonl'))
        self.assert_nowhere()


class InventedFixtures(unittest.TestCase):
    """The fixtures are published with the skill: the ids and names in them are
    made up."""

    def test_ids_and_authors(self):
        made_up = {'lantern_mole', 'quill_otter', 'harbor_fox_12', 'maple_relay',
                   'tin_kettle', 'copper_wren', 'slate_heron', 'pebble_finch',
                   '[deleted]'}
        for name in ('post.json', 'comments.json', 'old_post.json', 'old_comments.json'):
            for record in load(name)['data']:
                self.assertRegex(record['id'], 'zz', name)
                self.assertIn(record['author'], made_up, name)


class TheQuotingRule(unittest.TestCase):
    def test_the_instructions_say_where_quotes_come_from(self):
        for name in ('references/citations.md', 'SKILL.md'):
            with open(os.path.join(ROOT, name), encoding='utf-8') as f:
                text = ' '.join(f.read().split())
            self.assertIn('copy quotes from the snapshot text, not from rendered text', text,
                          name)
            self.assertIn('never quote a header line as if a person had said it', text, name)


class Seam(Base):
    def test_common_code_reads_only_the_thread_model(self):
        def parse(documents):
            item = {'kind': 'post', 'id': 'abc', 'handle': None, 'created_utc': 0,
                    'parent': None, 'body': 'hello there', 'score': None,
                    'replies': 0, 'permalink': None}
            return {'subreddit': 'x', 'post_id': 'abc', 'title': 'T', 'post': item,
                    'comments': []}

        capture = self.capture('anything.json', {'whatever': 1})
        with mock.patch.dict(forum_ingest.ADAPTERS, {'fixture': ('Fixture', parse)}):
            out = self.saved(capture, archive='fixture')
        text = self.snapshot(out['source_id'])
        self.assertIn('archive: Fixture (fixture)', text)
        self.assertIn('handle=unknown score=unknown replies=0 parent=none '
                      'permalink=https://www.reddit.com/r/x/comments/abc/\n', text)


class HandRegistration(Base):
    def register(self, **fields):
        data = {'raw_url': THREAD, 'source_type': 'forum', 'title': 't'}
        data.update(fields)
        return run('citation_manager', 'register-source', '--dir', self.run_dir,
                   '--json', json.dumps(data))

    def provenance(self):
        return {'archive': 'arctic_shift', 'archive_name': 'Arctic Shift', 'query': 'q',
                'retrieved_at': RETRIEVED, 'data_first': None, 'data_through': None,
                'raw_sha256': [], 'raw_files': []}

    def test_forum_row_keeps_provenance(self):
        code, _out, err = self.register(provenance=self.provenance())
        self.assertEqual(code, 0, err)
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual(row['provenance'], self.provenance())
        self.assertEqual(schema_errors(SOURCE_SCHEMA, row), [])

    def test_forum_row_without_provenance(self):
        self.assertEqual(self.register()[0], 0)
        self.assertNotIn('provenance', rows(self.run_dir, 'sources.jsonl')[0])

    def test_refusals(self):
        bad = [dict(source_type='web', provenance=self.provenance()),
               dict(provenance='text'), dict(provenance={'archive': 'x'})]
        for key, value in (('archive', 'Arctic Shift'), ('retrieved_at', 'today'),
                           ('data_first', '2026'), ('raw_files', ['../x']),
                           ('raw_sha256', 'abc'), ('query', 3)):
            broken = copy.deepcopy(self.provenance())
            broken[key] = value
            bad.append(dict(provenance=broken))
        for fields in bad:
            with self.subTest(fields=fields):
                code, _out, err = self.register(**fields)
                self.assertEqual(code, 1, err)
                self.assertIn('provenance', json.loads(err)['error'])
                self.assertEqual(rows(self.run_dir, 'sources.jsonl'), [])


class CommandLine(unittest.TestCase):
    def test_runs_isolated_from_another_directory(self):
        with tempfile.TemporaryDirectory(prefix='ur-forum-cli-') as tmp:
            args = [sys.executable, '-I', os.path.join(SCRIPTS, 'forum_ingest.py'),
                    '--dir', tmp, '--archive', 'arctic_shift_local', '--query', 'q',
                    '--retrieved-at', RETRIEVED, '--json',
                    '--capture', os.path.join(HERE, 'fixtures', 'forum', 'post.json')]
            proc = subprocess.run(args, capture_output=True, text=True, cwd=tmp,
                                  timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)['status'], 'registered')


if __name__ == '__main__':
    unittest.main()
