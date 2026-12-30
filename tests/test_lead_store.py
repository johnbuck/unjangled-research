"""lead_store.py: one row per recorded lead, a found lead must name a
registered non-forum source, and the latest row of a lead is the record."""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from forum_helpers import ROOT, NoNetwork, ingest, read, rows, run

import forum_sources

WEB = 'https://example.com/release-notes'
REDDIT_AS_WEB = 'https://www.reddit.com/r/selfhosted/comments/9zzzzz/x/'
POINT = 'Updates break when the tag floats'


class LeadRun(unittest.TestCase):
    def setUp(self):
        self.run_dir = tempfile.mkdtemp(prefix='lead_store_')
        self.addCleanup(shutil.rmtree, self.run_dir, ignore_errors=True)
        code, out, err = ingest(self.run_dir, 'post.json', 'comments.json')
        self.assertEqual(code, 0, err)
        self.forum = json.loads(out)['source_id']
        self.web = self.register(WEB)

    def register(self, url):
        code, out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                             '--json', json.dumps({'raw_url': url, 'title': 'Notes',
                                                   'authors': ['Org'], 'year': '2025'}))
        self.assertEqual(code, 0, err)
        return json.loads(out)['source_id']

    def add(self, **fields):
        data = {'source_id': self.forum, 'point': POINT, 'searches': ['floating tag'],
                'outcome': 'found', 'primary_source_ids': [self.web]}
        data.update(fields)
        data = {k: v for k, v in data.items() if v is not None}
        return run('lead_store', 'add', '--json', json.dumps(data), '--dir', self.run_dir)

    def leads(self):
        return rows(self.run_dir, 'leads.jsonl')

    def corroborated(self):
        stored, problem = forum_sources.read_leads(self.run_dir)
        self.assertIsNone(problem)
        return forum_sources.corroborated_source_ids(stored, self.run_dir)

    def drop_source(self, source_id):
        """Take a row out of sources.jsonl, as a hand edit would."""
        path = os.path.join(self.run_dir, 'sources.jsonl')
        kept = [r for r in rows(self.run_dir, 'sources.jsonl') if r['source_id'] != source_id]
        with open(path, 'w', encoding='utf-8') as f:
            f.writelines(json.dumps(r) + '\n' for r in kept)


class SearchesKeepNoArchiveAddress(LeadRun):
    def test_an_archive_request_recorded_as_a_search(self):
        with mock.patch.dict(os.environ, {'REDDIT_ARCHIVE_URL': 'http://archive-box:8123'}):
            code, _out, err = self.add(searches=[
                'http://user:changeme@archive-box.example:8123/api/posts/search?query=tag',
                'archive-box:8123 floating tag',
                'https://github.com/example/repo release notes'])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.leads()[0]['searches'], [
            '/api/posts/search?query=tag', 'floating tag',
            'https://github.com/example/repo release notes'])


class ThePrimaryMustStandAndNotBeAForum(LeadRun):
    FORUM_PAGE = 'https://news.ycombinator.com/item?id=424242'

    def forum_page(self):
        code, out, err = run('citation_manager', 'register-source', '--dir', self.run_dir,
                             '--json', json.dumps({'raw_url': self.FORUM_PAGE, 'title': 'HN',
                                                   'source_type': 'forum'}))
        self.assertEqual(code, 0, err)
        return json.loads(out)['source_id']

    def test_a_forum_page_of_another_site_is_no_primary(self):
        page = self.forum_page()
        for primaries in ([page], [self.web, page]):
            with self.subTest(primaries=primaries):
                code, _out, err = self.add(primary_source_ids=primaries)
                self.assertEqual(code, 1, err)
                self.assertIn('forum page', err)
        self.assertEqual(self.leads(), [])

    def test_a_row_recorded_before_the_rule_does_not_count(self):
        page = self.forum_page()
        with open(os.path.join(self.run_dir, 'leads.jsonl'), 'w', encoding='utf-8') as f:
            f.write(json.dumps({'lead_id': 'a' * 16, 'source_id': self.forum,
                                'outcome': 'found', 'primary_source_ids': [page]}) + '\n')
        self.assertEqual(self.corroborated(), set())

    def test_a_removed_primary_brings_the_label_back(self):
        self.add()
        self.assertEqual(self.corroborated(), {self.forum})
        self.drop_source(self.web)
        self.assertEqual(self.corroborated(), set())
        code, out, err = run('citation_manager', 'export-bibliography', '--dir',
                             self.run_dir, '--style', 'markdown')
        self.assertEqual(code, 0, err)
        self.assertIn(forum_sources.FORUM_LABEL, out)

    def test_one_primary_left_is_enough(self):
        other = self.register('https://docs.example.com/pinning')
        self.add(primary_source_ids=[self.web, other])
        self.drop_source(self.web)
        self.assertEqual(self.corroborated(), {self.forum})

    def test_the_agent_is_told_to_record_the_drop(self):
        for path in ('references/citations.md', 'SKILL.md'):
            with self.subTest(path=path):
                with open(os.path.join(ROOT, path), encoding='utf-8') as f:
                    text = ' '.join(f.read().split())
                self.assertIn('record that lead again as `none_found`', text)


class Recording(LeadRun):
    def test_a_found_lead_is_appended(self):
        with NoNetwork() as net:
            code, out, err = self.add()
        self.assertEqual((code, err, net.urls), (0, '', []))
        answer = json.loads(out)
        self.assertEqual(answer['status'], 'added')
        self.assertEqual(answer['source_id'], self.forum)
        [row] = self.leads()
        self.assertEqual(row['lead_id'], answer['lead_id'])
        self.assertEqual((row['point'], row['searches'], row['outcome'],
                          row['primary_source_ids']),
                         (POINT, ['floating tag'], 'found', [self.web]))
        self.assertRegex(row['recorded_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(self.corroborated(), {self.forum})

    def test_the_row_matches_the_schema(self):
        self.add()
        with open(os.path.join(ROOT, 'schemas', 'lead.schema.json'), encoding='utf-8') as f:
            schema = json.load(f)
        [row] = self.leads()
        self.assertEqual(sorted(row), sorted(schema['required']))
        self.assertEqual(sorted(row), sorted(schema['properties']))
        self.assertFalse(schema['additionalProperties'])
        self.assertIn(row['outcome'], schema['properties']['outcome']['enum'])
        for key in ('lead_id', 'source_id'):
            self.assertRegex(row[key], schema['properties'][key]['pattern'])

    def test_searches_may_be_left_out(self):
        code, _out, err = self.add(searches=None, outcome='none_found',
                                   primary_source_ids=None)
        self.assertEqual(code, 0, err)
        [row] = self.leads()
        self.assertEqual((row['searches'], row['primary_source_ids']), ([], []))
        self.assertEqual(self.corroborated(), set())

    def test_the_latest_row_of_a_point_is_the_record(self):
        self.add()
        code, out, err = self.add(point='  updates BREAK when the\ttag floats ',
                                  outcome='none_found', primary_source_ids=[])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['status'], 'duplicate')
        self.assertEqual(len(self.leads()), 2)
        self.assertEqual(self.leads()[0]['lead_id'], self.leads()[1]['lead_id'])
        self.assertEqual(self.corroborated(), set())
        self.add()
        self.assertEqual(self.corroborated(), {self.forum})

    def test_every_point_needs_a_found_row(self):
        self.add()
        self.add(point='The project says it is fixed', outcome='none_found',
                 primary_source_ids=[])
        self.assertEqual(self.corroborated(), set())
        self.add(point='The project says it is fixed')
        self.assertEqual(self.corroborated(), {self.forum})


class Refusals(LeadRun):
    def refused(self, *words, **fields):
        before = os.path.exists(os.path.join(self.run_dir, 'leads.jsonl'))
        code, out, err = self.add(**fields)
        self.assertEqual((code, out), (1, ''), err)
        [line] = err.strip().splitlines()
        message = json.loads(line)['error']
        for word in words:
            self.assertIn(word, message)
        self.assertEqual(os.path.exists(os.path.join(self.run_dir, 'leads.jsonl')), before)

    def test_found_names_a_registered_non_forum_source(self):
        self.refused('primary_source_ids', primary_source_ids=[])
        self.refused('primary_source_ids', primary_source_ids=None)
        self.refused('0123456789abcdef', 'not registered',
                     primary_source_ids=['0123456789abcdef'])
        self.refused(self.forum, 'Reddit', primary_source_ids=[self.forum])
        self.refused('Reddit', primary_source_ids=[self.web, self.forum])

    def test_a_reddit_address_registered_as_web_is_no_primary(self):
        other = self.register(REDDIT_AS_WEB)
        self.refused(other, 'Reddit', primary_source_ids=[other])

    def test_the_lead_belongs_to_a_registered_forum_source(self):
        self.refused('not registered', source_id='0123456789abcdef')
        self.refused('forum source', source_id=self.web)

    def test_bad_fields(self):
        self.refused('point', point='   ')
        self.refused('point', point=None)
        self.refused('outcome', outcome='probably')
        self.refused('searches', searches='floating tag')
        self.refused('primary_source_ids', primary_source_ids=self.web)
        self.refused('none_found', outcome='none_found')
        self.refused('source_id', source_id=None)

    def test_json_that_is_no_object(self):
        for text in ('not json', '[1]'):
            code, out, err = run('lead_store', 'add', '--json', text, '--dir', self.run_dir)
            self.assertEqual((code, out), (1, ''))
            self.assertIn('error', json.loads(err))

    def test_a_damaged_file_is_not_appended_to(self):
        path = os.path.join(self.run_dir, 'leads.jsonl')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"lead_id": \n')
        before = read(self.run_dir, 'leads.jsonl')
        self.refused('leads.jsonl')
        self.assertEqual(read(self.run_dir, 'leads.jsonl'), before)

    def test_usage_errors_exit_2(self):
        self.assertEqual(run('lead_store')[0], 2)
        self.assertEqual(run('lead_store', 'add', '--dir', self.run_dir)[0], 2)


class Reading(LeadRun):
    def test_a_missing_file_is_no_leads(self):
        self.assertEqual(forum_sources.read_leads(self.run_dir), ([], None))

    def test_a_damaged_file_is_no_leads_and_a_reason(self):
        self.add()
        for bad in ('{"lead_id": ', '[1]', '"text"'):
            with open(os.path.join(self.run_dir, 'leads.jsonl'), 'a', encoding='utf-8') as f:
                f.write(bad + '\n')
            stored, problem = forum_sources.read_leads(self.run_dir)
            self.assertEqual(stored, [])
            self.assertIn('leads.jsonl', problem)
        with open(os.path.join(self.run_dir, 'leads.jsonl'), 'wb') as f:
            f.write(b'\xff\xfe\n')
        self.assertEqual(forum_sources.read_leads(self.run_dir)[0], [])

    def test_a_point_holding_a_line_separator_reads_back(self):
        self.add(point='one\u2028two')
        self.assertEqual(self.corroborated(), {self.forum})


if __name__ == '__main__':
    unittest.main()
