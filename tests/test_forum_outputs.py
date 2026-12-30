"""The HTML report, the deck and the pptx carry a forum entry's label and
provenance line, through one note on the render model's source row."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile

import test_forum_gates as gates
from forum_helpers import ROOT, run
from schema_validator import load_schema, schema_errors

import deck_spec
from build_render_model import build_model
from render_deck import render_deck
from render_pptx import render_pptx, render_pptx_slides
from slide_plan import plan_slides

LABELLED = f'{gates.LABEL} {gates.PROVENANCE}'
ORIGIN = 'r/selfhosted, 2024-04-10'
MODEL_SCHEMA = load_schema(os.path.join(ROOT, 'schemas', 'render_model.schema.json'))


class Outputs(gates.ForumRun):
    """A passed chain with the HTML report, the thread cited as [3]."""

    OUTPUTS = ('markdown', 'html_report')
    CORROBORATED = False
    NOTE = LABELLED

    def setUp(self):
        super().setUp()
        if self.CORROBORATED:
            code, _out, err = run('lead_store', 'add', '--dir', self.run_dir, '--json', json.dumps({
                'source_id': self.sid, 'point': 'Pin image tags', 'outcome': 'found',
                'primary_source_ids': [self.ids[gates.ALPHA]]}))
            self.assertEqual(code, 0, err)
            self.ESCAPE = ()
        self.chain_output = self.chain_passes()
        self.model = build_model(self.report_text())

    def forum_row(self, rows):
        return next(r for r in rows if r['n'] == 3)

    def test_the_model_carries_the_note(self):
        row = self.forum_row(self.model['sources'])
        self.assertEqual((row['publisher'], row['note'], row['url']),
                         (ORIGIN, self.NOTE, gates.THREAD))
        for other in self.model['sources']:
            if other['n'] != 3:
                self.assertNotIn('note', other)
        self.assertEqual(schema_errors(MODEL_SCHEMA, self.model), [])

    def test_the_html_report_prints_it_in_the_row(self):
        html = self.read_html()
        row = re.search(r'<div class="rf-ref" id="ref-3">.*?</div>', html, re.S).group(0)
        self.assertIn(f'<span class="rf-ref-note rf-fine">{self.NOTE}</span>', row)
        self.assertIn(ORIGIN, row)
        self.assertEqual(html.count('rf-ref-note'), 1)

    @unittest.skipUnless(shutil.which('weasyprint') and shutil.which('pdftotext'),
                         'weasyprint and pdftotext are needed to read a PDF')
    def test_the_pdf_prints_it(self):
        pdf = os.path.join(self.run_dir, 'report.pdf')
        subprocess.run(['weasyprint', os.path.join(self.run_dir, 'report.html'), pdf],
                       check=True, capture_output=True)
        text = subprocess.run(['pdftotext', pdf, '-'], check=True, capture_output=True,
                              text=True).stdout
        self.assertIn(' '.join(self.NOTE.split()), ' '.join(text.split()))

    def test_the_html_checks_pass(self):
        html = os.path.join(self.run_dir, 'report.html')
        for command in (('readability_check', self.report),
                        ('verify_html', '--html', html, '--md', self.report),
                        ('check_theme', html, '--theme', 'neutral')):
            code, out, err = run(*command)
            self.assertIn(code, (0, 2) if command[0] == 'readability_check' else (0,),
                          out + err)

    def test_the_deck_prints_it(self):
        html = render_deck(self.model)
        self.assertIn(f'<span class="fine">{self.NOTE}</span>', html)
        path = os.path.join(self.run_dir, 'deck.html')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(html)
        code, out, err = run('check_theme', path, '--theme', 'neutral')
        self.assertEqual(code, 0, out + err)

    def test_the_pptx_prints_it(self):
        path = os.path.join(self.run_dir, 'deck.pptx')
        render_pptx(self.model, path)
        with zipfile.ZipFile(path) as z:
            text = ''.join(z.read(n).decode('utf-8') for n in z.namelist()
                           if n.startswith('ppt/slides/slide'))
        self.assertIn(self.NOTE, text)

    def test_the_slide_list_carries_it_and_validates(self):
        deck = deck_spec.slides_from_plan(self.model)      # validates what it returns
        sources = next(s for s in deck['slides'] if s['layout'] == 'sources')
        self.assertEqual(self.forum_row(sources['sources'])['note'], self.NOTE)
        schema = load_schema(os.path.join(ROOT, 'schemas', 'deck_spec.schema.json'))
        self.assertEqual(schema_errors(schema, deck), [])
        planned = next(s for s in plan_slides(self.model) if s['kind'] == 'sources')
        self.assertEqual(self.forum_row(planned['sources'])['note'], self.NOTE)
        # the exported list renders the same note
        path = os.path.join(self.run_dir, 'from-list.pptx')
        render_pptx_slides(deck, path)
        with zipfile.ZipFile(path) as z:
            self.assertIn(self.NOTE, ''.join(
                z.read(n).decode('utf-8') for n in z.namelist()
                if n.startswith('ppt/slides/slide')))


class Corroborated(Outputs):
    CORROBORATED = True
    NOTE = gates.PROVENANCE


def long_model(total, forum):
    """A render model with ``total`` sources; those numbered in ``forum``
    carry a note."""
    sources = [{'n': n, 'title': f'Source {n}', 'publisher': 'Press',
                'url': f'https://example.com/{n}',
                **({'note': f'{LABELLED} #{n}.'} if n in forum else {})}
               for n in range(1, total + 1)]
    return {'title': 'Long list', 'subtitle': 'Every source listed',
            'format': 'quick-brief', 'sources': sources}


class MoreSourcesThanOneSlide(unittest.TestCase):
    """Twelve fit on the slide. A forum source keeps its label and archive
    line wherever it stands in the list."""

    def slide(self, model):
        return next(s for s in plan_slides(model) if s['kind'] == 'sources')

    def outputs(self, model):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        deck = deck_spec.slides_from_plan(model)
        schema = load_schema(os.path.join(ROOT, 'schemas', 'deck_spec.schema.json'))
        self.assertEqual(schema_errors(schema, deck), [])
        texts = [render_deck(model)]
        for render, source in ((render_pptx, model), (render_pptx_slides, deck)):
            path = os.path.join(folder, f'{len(texts)}.pptx')
            render(source, path)
            with zipfile.ZipFile(path) as z:
                texts.append(''.join(z.read(n).decode('utf-8') for n in z.namelist()
                                     if n.startswith('ppt/slides/slide')))
        return texts

    def test_a_forum_source_past_the_twelfth_is_shown(self):
        model = long_model(20, forum={3, 15, 18})
        spec = self.slide(model)
        shown = [s['n'] for s in spec['sources']]
        self.assertEqual(shown, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 18])
        self.assertEqual(spec['more_sources'], 8)
        for text in self.outputs(model):
            for n in (3, 15, 18):
                self.assertIn(f'#{n}.', text)
            self.assertIn('+8 more in the full report', text)
            self.assertNotIn('forum sources among them', text)

    def test_forum_sources_that_cannot_all_fit_are_named(self):
        model = long_model(20, forum=set(range(6, 21)))
        spec = self.slide(model)
        self.assertEqual([s['n'] for s in spec['sources']], list(range(6, 18)))
        for text in self.outputs(model):
            self.assertIn('+8 more in the full report, forum sources among them: '
                          '[18], [19], [20]', text)

    def test_a_list_with_no_forum_source_is_unchanged(self):
        spec = self.slide(long_model(20, forum=set()))
        self.assertEqual([s['n'] for s in spec['sources']], list(range(1, 13)))
        self.assertNotIn('more_forum', spec)


class AListWithNoForumEntry(unittest.TestCase):
    def test_no_note_key(self):
        model = build_model('# T\n\n## Summary\n\nText [1].\n\n## Sources\n\n'
                            '[1] Org (2024). "Archive: old papers, retrieved". Press. '
                            'https://example.com/a\n')
        self.assertNotIn('note', model['sources'][0])


if __name__ == '__main__':
    unittest.main()
