#!/usr/bin/env python3
"""Print completeness (epic-install-requirements entry 10, E1-R4/E1-R9):
a full-length themed report must reach the WeasyPrint PDF whole. On 908dc57
the page-level grid containers did not fragment, so a 4,700-word report
printed as a 1-page PDF keeping 0.5% of its body text (the bibliography
and every section past the title block vanished); the print rules in
assets/render/page.css now let the page skeleton and the boxed panels flow
as blocks on paper.

Always-on: the last print block carries the pagination rules, and the long
fixture keeps its shape (10+ '##' sections, a 30-entry bibliography).

The sandbox test reads the WeasyPrint binary from UR_WEASYPRINT and skips
when unset, so the suite stays stdlib-only and green without the sandbox
(E1-R9). With it set, it renders the fixture to PDF and requires more than
one page, zero ERROR lines, no WARNING beyond the documented auto-fit one,
and — when pdftotext is available — at least 97% of the HTML body's running
word tokens in the PDF text (a multiset: a lost paragraph of common words
counts against it, which a set of word types would hide). Read-only outside its temp dir; no pip dependencies."""
import collections
import json
import os
import unicodedata
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
PAGE_CSS = os.path.join(ROOT, "assets", "render", "page.css")
FIXTURE = os.path.join(HERE, "fixtures", "print", "long_report.md")
FIXTURE_MANIFEST = os.path.join(HERE, "fixtures", "print",
                                "manifest_long_report.json")

sys.path.insert(0, SCRIPTS)
from build_render_model import build_model  # noqa: E402
from render_report import render_report  # noqa: E402


def test_print_block_lets_the_skeleton_flow():
    """The page-skeleton containers (.rf-page, .rf-report, .rf-doc, .rf-sec,
    .rf-bib) are reset to block flow inside the print rules — on 908dc57 the
    last print block held no display rule and the grid containers clipped at
    page one."""
    with open(PAGE_CSS, encoding="utf-8") as f:
        css = f.read()
    print_block = css[css.rfind("@media print"):]
    assert "display:block" in print_block, "no block-flow rule in print"
    for cls in (".rf-page", ".rf-report", ".rf-doc", ".rf-sec", ".rf-bib"):
        assert cls in print_block, f"{cls} missing from the print block"
    # grid gaps survive as margins so the vertical rhythm is kept
    assert ".rf-report>*+*" in print_block and "margin-top" in print_block
    # boxed panels flow as blocks too: WeasyPrint mis-sizes grid rows whose
    # text wraps, so their text spilled out of the box over the next block
    for cls in (".rf-summary", ".rf-summary-body", ".rf-persp-sides",
                ".rf-persp-side"):
        assert re.search(re.escape(cls) + r"[,{]", print_block), \
            f"{cls} missing from the print block"
    # long sections may break; headings stay with what follows them
    assert ".rf-sec{break-inside:auto}" in print_block
    assert "break-after:avoid" in print_block


def test_long_fixture_shape():
    """The fixture stays a long multi-section report: 10+ '##' sections,
    about 5,000 words, and a 30-entry numbered bibliography."""
    with open(FIXTURE, encoding="utf-8") as f:
        text = f.read()
    h2 = re.findall(r"(?m)^## ", text)
    assert len(h2) >= 10, f"only {len(h2)} '##' sections"
    words = len(text.split())
    assert 4000 <= words <= 6000, f"{words} words, expected about 5,000"
    entries = re.findall(r"(?m)^\[(\d+)\]", text)
    assert len(entries) == 30 and sorted(map(int, entries)) == list(range(1, 31)), \
        f"{len(entries)} bibliography entries, expected 30 numbered [1]..[30]"


class _BodyWords(HTMLParser):
    """Visible body text: <style>, <script> and <svg>
    (the decorative motif) carry no body words."""
    SKIP = {"style", "script", "svg"}

    def __init__(self):
        super().__init__()
        self._depth = 0
        self._in_body = False
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self._in_body = True
        if tag in self.SKIP:
            self._depth += 1

    def handle_endtag(self, tag):
        if tag == "body":
            self._in_body = False
        if tag in self.SKIP and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if self._in_body and self._depth == 0:
            self.chunks.append(data)


def _word_tokens(text):
    """Running word tokens as a multiset: NFKC (pdftotext emits ligatures),
    case-folded \\w+ runs, counted."""
    text = unicodedata.normalize("NFKC", text).lower()
    return collections.Counter(re.findall(r"\w+", text))


def test_sandbox_pdf_holds_the_whole_report():
    binary = os.environ.get("UR_WEASYPRINT", "")
    if not (binary and os.path.isfile(binary) and os.access(binary, os.X_OK)):
        print("NOTE: UR_WEASYPRINT unset or not executable — skipping "
              "the sandbox PDF-completeness test")
        return
    with open(FIXTURE, encoding="utf-8") as f:
        report_md = f.read()
    with open(FIXTURE_MANIFEST, encoding="utf-8") as f:
        manifest = json.load(f)
    model = build_model(report_md, manifest)
    assert len(model["key_stats"]) >= 3 and len(model["sources"]) == 30, \
        "fixture lost its KPI cards or bibliography"
    html = render_report(model)
    with tempfile.TemporaryDirectory(prefix="ur_print_complete_") as tmp:
        html_path = os.path.join(tmp, "long_report.html")
        pdf_path = os.path.join(tmp, "long_report.pdf")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        result = subprocess.run([binary, html_path, pdf_path], cwd=tmp,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        errors = [l for l in lines if "ERROR" in l]
        assert not errors, f"{len(errors)} ERROR lines: {errors[:3]}"
        # the only tolerated WARNING is the theme's documented auto-fit one
        # (reference/html-generation.md); a new warning kind is a regression
        auto_fit = 'WARNING: "auto-fit" and "auto-fill" are unsupported in repeat()'
        for line in lines:
            if "WARNING" in line:
                assert line.strip() == auto_fit, f"new WARNING kind: {line}"
        # more than one page: on 908dc57 the clipped grid printed 1 page
        if shutil.which("pdfinfo"):
            pages = subprocess.run(["pdfinfo", pdf_path], capture_output=True,
                                   text=True)
            m = re.search(r"^Pages:\s+(\d+)$", pages.stdout, re.M)
            count = int(m.group(1)) if m else 1
        else:  # pdfinfo absent: count page objects in the raw PDF
            with open(pdf_path, "rb") as f:
                count = len(re.findall(rb"/Type\s*/Page[^s]", f.read()))
        assert count > 1, f"{count} page(s): the report was clipped"
        # at least 97% of the HTML body's running word tokens reach the PDF
        # text: each token counts up to the number of times the PDF has it
        if not shutil.which("pdftotext"):
            print("NOTE: pdftotext not available — skipping the "
                  "body-word coverage assertion")
            return
        parser = _BodyWords()
        parser.feed(html)
        html_words = _word_tokens(" ".join(parser.chunks))
        pdf_text = subprocess.run(["pdftotext", pdf_path, "-"],
                                  capture_output=True, text=True).stdout
        pdf_words = _word_tokens(pdf_text)
        kept = sum((html_words & pdf_words).values())
        total = sum(html_words.values())
        coverage = 100 * kept / total
        assert coverage >= 97.0, (
            f"only {coverage:.1f}% of the HTML body word tokens "
            f"({kept}/{total}) reached the PDF; most lost: "
            f"{(html_words - pdf_words).most_common(10)}")


if __name__ == "__main__":
    test_print_block_lets_the_skeleton_flow()
    test_long_fixture_shape()
    test_sandbox_pdf_holds_the_whole_report()
    print("all 3 print-complete tests ran and passed")
