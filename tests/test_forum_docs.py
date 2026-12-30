"""The Reddit recipe says what the run must do, the method docs link to it,
and the lines it asks for in a report block nothing."""

import glob
import http.server
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import unittest

import test_forum_gates as gates
import test_run_gate_chain as chain
from forum_helpers import ROOT, ingest, load, rows, tree

from forum_sources import is_reddit_url, without_forum_entries

RECIPE = 'reference/reddit-archives.md'
METHODOLOGY = 'reference/methodology.md'
DISCOVERY = 'references/discovery-criteria.md'
CITATIONS = 'references/citations.md'
SKILL = 'SKILL.md'
README = 'README.md'

GAP = 'Not cited: thread <post id> (r/<subreddit>) - no archive returned it'
QA_NOTE = 'archive gap: <n> Reddit item(s) uncited (no archive returned them)'
DOWN = 'Reddit was not searched: no archive answered.'
COVERAGE = ('Reddit was searched in a local copy of the Arctic Shift downloads, '
            'which ends on <YYYY-MM-DD>. Nothing later was searched.')
HELD_FROM = 'r/<subreddit> is held there from <YYYY-MM-DD> only.'


def doc(path):
    """The file's text with its line breaks and indents folded to one space."""
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return ' '.join(f.read().split())


def section(path, heading):
    """The text under ``heading`` up to the next heading of its level."""
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        text = f.read()
    level = len(heading) - len(heading.lstrip('#'))
    after = text.split(f'\n{heading}\n', 1)[1]
    return ' '.join(re.split(rf'\n#{{1,{level}}} ', after)[0].split())


class TheRecipe(unittest.TestCase):
    def says(self, *phrases):
        text = doc(RECIPE)
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_source_order_and_the_stores_capability_wording(self):
        order = section(RECIPE, '## Source order')
        places = [order.index(name) for name in
                  ('**The archive store**', '**Arctic Shift**', '**PullPush**')]
        self.assertEqual(places, sorted(places))
        self.says('an archive search service at a base URL the harness is configured with',
                  'A harness with none configured skips this step',
                  'REDDIT_ARCHIVE_URL', 'works normally without one',
                  'http://<archive-host>:<port>')

    def test_rate_429_and_no_bulk(self):
        self.says('at most about 2 requests per second to a remote archive',
                  'On a 429', 'X-RateLimit-Reset',
                  'No bulk pulls through any API, the store included')

    def test_budget_by_depth(self):
        budget = section(RECIPE, '## Budget')
        for row in ('| quick | 10 | 1 | 3 |', '| standard | 25 | 2 | 4 |',
                    '| deep | 50 | 3 | 5 |', '| ultradeep | 100 | 5 | 8 |'):
            with self.subTest(row=row):
                self.assertIn(row, budget)
        self.assertIn('Every request to any archive counts', budget)

    def test_the_four_searches_and_the_thread_lookup(self):
        self.says('/api/posts/search?subreddit=', '&query=', '/api/posts/ids?ids=',
                  '/api/comments/search?link_id=', '&body=', 'limit=25000',
                  'https://arctic-shift.photon-reddit.com')

    def test_what_the_running_service_offers(self):
        self.says('every subreddit', 'up to 25', 'word*', 'data_range', '`busy:',
                  'at least 170 s', 'at least 50 s', 'name the subreddits')

    def test_keyword_fallback(self):
        self.says('narrow the date range or lower `limit`',
                  'the by-date search in place of the keyword search')

    def test_save_raw_and_keep_the_address_out(self):
        self.says('unmodified', '--retrieved-at', 'arctic_shift_local',
                  'without the base address')

    def test_the_report_lines(self):
        self.says(GAP, QA_NOTE, DOWN, COVERAGE, HELD_FROM,
                  'Search Trail', 'Methodology', 'Limitations')

    def test_the_label_wording(self):
        self.says('Forum source, not fully corroborated')

    def test_pullpush_is_the_fallback_through_a_browser_grade_fetcher(self):
        step = section(RECIPE, '## PullPush, the last resort')
        for phrase in ('neither the store nor Arctic Shift', 'a browser-grade fetcher',
                       'With no such fetcher, skip PullPush',
                       'https://api.pullpush.io/reddit/search/submission/?ids=',
                       'https://api.pullpush.io/reddit/search/comment/?link_id=',
                       '--archive pullpush', 'not been tried against the live service'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)
        self.assertLess(step.index('Scrapling'), step.index('Camoufox'))
        self.assertIn('examples', step)

    def test_the_gap_line_carries_no_title(self):
        self.assertNotIn('<thread title>', doc(RECIPE))
        self.says('r/unknown')

    def test_the_stores_subreddit_list_is_asked_once_and_is_not_budgeted(self):
        picking = section(RECIPE, '## Choosing subreddits')
        for phrase in ('/api/subreddits', '?match=', 'once per run', 'first', 'last',
                       'does not count against the budget', 'answers 404',
                       'does not count the store as down', "the topic's own communities"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, picking)
        self.assertIn('except the one subreddit list', section(RECIPE, '## Budget'))
        self.assertNotIn('not their names', doc(RECIPE))
        self.assertIn('/api/subreddits', section(DISCOVERY, '## Tier D Reddit queries'))

    def test_match_is_described_as_looking_in_the_about_text_too(self):
        """A store with about texts matches the text as well as the name; an older one, names only."""
        picking = section(RECIPE, '## Choosing subreddits')
        for phrase in ('keeps only the entries whose name or about text holds the word',
                       'on an older store only the names containing it',
                       'search it along with the names'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, picking)
        self.assertNotIn('keeps only the names containing the part', doc(RECIPE))

    def test_no_request_goes_to_reddit(self):
        with open(os.path.join(ROOT, RECIPE), encoding='utf-8') as f:
            urls = re.findall(r'https?://[^\s`)\]"]+', f.read())
        self.assertTrue(urls)
        self.assertEqual([u for u in urls if is_reddit_url(u)], [])
        self.says('Never request reddit.com or redd.it', 'Never open the link')


class TheMethodDocs(unittest.TestCase):
    def test_the_chain_has_a_reddit_step(self):
        chain_text = section(METHODOLOGY, '#### Search fallback chain')
        self.assertIn('**Reddit step.**', chain_text)
        self.assertIn('](reddit-archives.md)', chain_text)
        self.assertIn('an archive search service', chain_text)
        self.assertIn('never request reddit.com or redd.it', chain_text)

    def test_tier_d_query_recipe(self):
        tier = section(DISCOVERY, '## Tier D Reddit queries')
        for phrase in ('Which subreddits', 'Which search', 'What to save',
                       "the topic's own communities", '../reference/reddit-archives.md'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, tier)

    def test_the_other_docs_link_the_recipe(self):
        self.assertIn('../reference/reddit-archives.md', doc(CITATIONS))
        self.assertIn('./reference/reddit-archives.md', doc(SKILL))

    def test_the_setup_docs_say_how_to_set_the_address(self):
        setup = section(README, '## Reddit archive (optional)')
        for phrase in ('export REDDIT_ARCHIVE_URL=http://<archive-host>:<port>',
                       'works normally without', 'reference/reddit-archives.md'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, setup)

    def test_no_skill_doc_names_a_host(self):
        # An archive store's folder stays out of the published files, this one
        # included, so it is found by what it holds. A published copy has none.
        stores = [os.path.basename(os.path.dirname(path))
                  for path in glob.glob(os.path.join(ROOT, '*', 'store.py'))]
        policy = os.path.join(ROOT, '.leakguard.toml')
        if os.path.exists(policy):
            with open(policy, encoding='utf-8') as f:
                if re.search(r'(?m)^\[public_cut\]$', f.read()):
                    self.assertTrue(stores, 'no store folder found to check for')
        for path in (RECIPE, METHODOLOGY, DISCOVERY, CITATIONS, SKILL, README):
            with self.subTest(path=path):
                text = doc(path)
                self.assertIsNone(re.search(r'\b\d{1,3}(\.\d{1,3}){3}\b', text))
                self.assertIsNone(re.search(r'\w\.(lan|local|internal|ts\.net)\b', text))
                for folder in stores:
                    self.assertNotIn(folder, text)


class AnArchiveThatDoesNotDeliver(unittest.TestCase):
    """A store with nothing, or busy, leaves the run as it was."""

    def setUp(self):
        self.run_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run_dir)

    def refused(self, capture, reason):
        code, _out, err = ingest(self.run_dir, capture)
        self.assertEqual(code, 1, err)
        self.assertIn(reason, err)
        self.assertEqual(tree(self.run_dir), {})

    def test_an_answer_that_holds_nothing(self):
        self.refused('not_held.json', 'no post in the capture')

    def test_a_busy_answer(self):
        self.refused('busy.json', 'the archive answered with an error: busy:')

    def test_the_next_archive_ingests(self):
        """Arctic Shift's answer states no date range."""
        captures = []
        for name in ('post.json', 'comments.json'):
            answer = load(name)
            answer.pop('data_range', None)
            path = os.path.join(self.run_dir, f'live-{name}')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(answer, f)
            captures.append(path)
        code, _out, err = ingest(self.run_dir, *captures, archive='arctic_shift')
        self.assertEqual(code, 0, err)
        row, = rows(self.run_dir, 'sources.jsonl')
        self.assertEqual((row['provenance']['archive_name'],
                          row['provenance']['data_through']), ('Arctic Shift', None))


def add_lines(report, *lines):
    """A Limitations section with ``lines``, ahead of the sources list."""
    with open(report, encoding='utf-8') as f:
        text = f.read()
    marker = '\n## Bibliography\n'
    assert marker in text, 'fixture report has no sources list'
    block = '\n## Limitations\n\n' + '\n\n'.join(lines) + '\n'
    with open(report, 'w', encoding='utf-8') as f:
        f.write(text.replace(marker, block + marker, 1))


GAP_LINE = 'Not cited: thread 1zz9q4k (r/selfhosted) - no archive returned it'
# a short link names no subreddit
UNKNOWN = 'Not cited: thread 3zzq8w (r/unknown) - no archive returned it'
# a title where the id goes: each of these is an ordinary sentence of the report
TITLED = (
    'Not cited: Teams saw 40% fewer outages [7] (r/selfhosted) — no archive returned it',
    'Not cited: thread Teams saw 40% fewer outages (r/selfhosted) - no archive returned it',
    'Not cited: thread 1zz9q4k saw 40% fewer outages (r/selfhosted) - no archive returned it',
    'Not cited: thread 1zz9q4k (r/selfhosted) - teams saw 40% fewer outages',
    'Not cited: thread 1zz9q4k (r/selfhosted) — no archive returned it',
)
NOTE = 'archive gap: 1 Reddit item(s) uncited (no archive returned them)'
COVERAGE_LINE = (COVERAGE.replace('<YYYY-MM-DD>', '2026-11-30') + ' '
                 + HELD_FROM.replace('<subreddit>', 'selfhosted')
                 .replace('<YYYY-MM-DD>', '2014-07-08'))


class TheNoteLines(unittest.TestCase):
    """Claim support and the placeholder checks leave the four fixed lines
    alone, and nothing else."""

    def test_each_line_is_set_aside_whole(self):
        for line in (DOWN, GAP_LINE, '- ' + GAP_LINE, UNKNOWN, COVERAGE_LINE,
                     HELD_FROM.replace('<subreddit>', 'docker')
                     .replace('<YYYY-MM-DD>', '2014-07-08')):
            with self.subTest(line=line):
                self.assertEqual(without_forum_entries(f'a\n{line}\nb'), 'a\n\nb')

    def test_the_gap_line_may_end_with_one_full_stop(self):
        for line in (GAP_LINE + '.', '- ' + UNKNOWN + '.'):
            with self.subTest(line=line):
                self.assertEqual(without_forum_entries(f'a\n{line}\nb'), 'a\n\nb')
        for line in (GAP_LINE + '..', GAP_LINE + ' .', GAP_LINE + '!',
                     GAP_LINE + '. Teams saw 40% fewer outages'):
            with self.subTest(line=line):
                self.assertEqual(without_forum_entries(line), line)

    def test_a_line_that_says_more_is_read(self):
        for line in (DOWN + ' Uptime fell by 40%.',
                     'Teams saw 40% fewer outages. ' + GAP_LINE,
                     COVERAGE_LINE + ' Nobody there reports failures.',
                     'Reddit was searched and 40% agreed.', *TITLED):
            with self.subTest(line=line):
                self.assertEqual(without_forum_entries(line), line)


class EverySourceDown(chain.RunnerCase):
    """A run of web sources only: no Reddit item was had."""

    FIXTURE = chain.TestFullChainHtml.FIXTURE
    REGISTRATION = chain.TestFullChainHtml.REGISTRATION
    OUTPUTS = ('markdown', 'html_report')

    def test_the_report_passes_with_the_down_line_and_the_gap_line(self):
        manifest = os.path.join(self.run_dir, 'run_manifest.json')
        with open(manifest, encoding='utf-8') as f:
            data = json.load(f)
        data['qa_notes'] = NOTE
        with open(manifest, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        add_lines(self.report, DOWN, GAP_LINE, UNKNOWN)
        code, out, err = self.run_runner(gates.Spy())
        self.assertEqual(code, 0, f'stdout:\n{out}\nstderr:\n{err}')
        with open(self.report, encoding='utf-8') as f:
            written = f.read().splitlines()
        self.assertIn(DOWN, written)
        self.assertIn(GAP_LINE, written)
        with open(manifest, encoding='utf-8') as f:
            self.assertTrue(json.load(f)['qa_notes'].startswith(NOTE))
        self.assertIn('no archive answered', self.read_html())


class ATitleWhereTheIdGoes(chain.RunnerCase):
    """The claim check reads it, so it cannot carry an uncited claim in."""

    FIXTURE = chain.TestFullChainHtml.FIXTURE
    REGISTRATION = chain.TestFullChainHtml.REGISTRATION

    def test_claim_support_reads_it(self):
        add_lines(self.report, TITLED[1])
        code, out, err = self.run_runner(gates.Spy())
        self.assertEqual(code, 1, out)
        self.assertIn('40% fewer outages', err)
        self.assertIn('no citation', err)


class TheCurlExample(unittest.TestCase):
    """The recipe's example, run as written against a local stand-in."""

    def command(self):
        with open(os.path.join(ROOT, RECIPE), encoding='utf-8') as f:
            blocks = re.findall(r'```sh\n(.*?)\n```', f.read(), re.S)
        example, = [b for b in blocks if b.startswith('curl ')]
        return shlex.split(example)

    def test_a_switched_off_store_costs_seconds(self):
        args = self.command()
        self.assertLessEqual(int(args[args.index('--connect-timeout') + 1]), 10)

    @unittest.skipUnless(shutil.which('curl'), 'curl runs the example')
    def test_it_saves_into_a_run_folder_with_no_captures_folder(self):
        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            def log_message(self, *_args):
                pass

        server = http.server.HTTPServer(('127.0.0.1', 0), Answer)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        base = f'http://127.0.0.1:{server.server_port}'
        args = [a.replace('[folder]', folder).replace('$REDDIT_ARCHIVE_URL', base)
                for a in self.command()]
        env = {k: v for k, v in os.environ.items() if not k.lower().endswith('_proxy')}
        done = subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(os.listdir(os.path.join(folder, 'captures')),
                         ['comments-rolled-back.json'])


class TheAttribution(unittest.TestCase):
    def test_every_forum_test_file_is_listed(self):
        for name in sorted(os.listdir(os.path.join(ROOT, 'tests'))):
            if name.startswith('test_forum_') and name.endswith('.py'):
                with self.subTest(name=name):
                    self.assertIn(f'tests/{name}', doc('ATTRIBUTION.md'))


class AStoreFedRunWithTheCoverageLine(gates.ForumRun):
    OUTPUTS = ('markdown', 'html_report')

    def test_the_date_range_and_the_line_are_both_delivered(self):
        add_lines(self.report, COVERAGE_LINE)
        self.chain_passes()
        report = self.report_text()
        self.assertIn(gates.PROVENANCE, report)
        self.assertEqual(report.splitlines().count(COVERAGE_LINE), 1)
        self.assertIn('Nothing later was searched', self.read_html())


if __name__ == '__main__':
    unittest.main()
