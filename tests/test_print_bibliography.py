#!/usr/bin/env python3
"""Print fidelity of the themed Sources list (epic-bibliography-fidelity
entry 3.7, E3-R8/E3-R10): every source row shows its URL as visible
text, so the printed PDF must carry each source whole — author, (year),
title, publisher and the full URL — with long URLs wrapped inside the
page instead of running off it.

Always-on: the last print block wraps .rf-ref-url mid-token
(overflow-wrap:anywhere — measured in the sandbox: an unbreakable
130-character path reached xMax 596.40pt on a 595.276pt A4 page without
the rule, 531.38pt with it, zero stderr lines) and prints URLs in ink
beside the linked titles; the green tea fixture keeps its shape (a
'## Sources' quick brief whose rows cover the render forms: authors+year,
an n.d. year, a 150-character unbreakable URL, a publisher row, and a
no-URL row; every row states its author and year so entry 6's exact
null-row pin over the fixture tree stays true without editing it —
missing-part omission is covered by tests/test_render_report.py's
synthetic-model matrix).

The sandbox test reads the WeasyPrint binary from UR_WEASYPRINT and
skips when unset, so the suite stays stdlib-only and green without the
sandbox (E1-R9 pattern, E3-R10: no new message outside the tests). With
it set, it renders the fixture to PDF and requires zero ERROR lines;
pdftotext text (lines joined) holds every entry's author, year, title
and full URL — URLs matched with all whitespace removed, which
reassembles mid-token wraps exactly and is why the fixture's short URLs
carry no hyphens (pdftotext drops a hyphen at a line break); every URL
word's pdftotext -bbox xMax stays inside its own page width (1pt
tolerance for renderer rounding); and the print-complete long fixture
keeps at least 97% of its HTML body word tokens (lines joined before
tokenizing, so wrapped URL tokens do not read as lost). Read-only
outside its temp dir; no pip dependencies."""
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
PAGE_CSS = os.path.join(ROOT, "assets", "render", "page.css")
FIXTURE = os.path.join(HERE, "fixtures", "print", "green_tea_bibliography.md")
LONG_FIXTURE = os.path.join(HERE, "fixtures", "print", "long_report.md")
LONG_MANIFEST = os.path.join(HERE, "fixtures", "print",
                             "manifest_long_report.json")

GREEN_TEA_URL = "https://en.wikipedia.org/wiki/Green_tea"
GREEN_TEA_ROW = f'[1] Wikipedia (2025). "Green tea". {GREEN_TEA_URL}'
# 150 characters total: a 130-character unbreakable [a-z] path segment
LONG_URL = "https://example.org/" + "greentea" * 16 + "xy"

sys.path.insert(0, SCRIPTS)
from build_render_model import build_model  # noqa: E402
from render_report import render_report  # noqa: E402


def test_print_block_wraps_and_inks_source_urls():
    """The last print block carries the URL wrap rule (overflow-wrap:
    anywhere on .rf-ref-url) and the URL's place in the ink link-color
    rule beside .rf-ref-link; the screen styles for the new row parts
    exist outside the print block, wrapping long URLs in the
    minmax(0,1fr) column on screen too; and no CSS comment carries the
    literal '@media print' that test_render_report rfinds."""
    with open(PAGE_CSS, encoding="utf-8") as f:
        css = f.read()
    at = css.rfind("@media print")
    print_block = css[at:]
    assert re.search(r"\.rf-ref-url\{overflow-wrap:anywhere\}", print_block), \
        "no .rf-ref-url overflow-wrap rule in the last print block"
    assert ".rf-toc a,.rf-cite,.rf-ref-link,.rf-ref-url{color:var(--rf-ink)}" \
        in print_block, "printed URLs are not in the ink link-color rule"
    screen_css = css[:at]
    assert ".rf-ref-authors" in screen_css and ".rf-ref-year" in screen_css
    assert re.search(r"\.rf-ref-url\{[^}]*overflow-wrap:anywhere\}", screen_css), \
        "no screen wrap rule for .rf-ref-url"
    for comment in re.findall(r"/\*.*?\*/", css, re.S):
        assert "@media print" not in comment


def test_green_tea_fixture_shape():
    """The fixture stays a '## Sources' quick brief whose rows cover
    every author/year/url form, and the model builder still parses each
    row to the shape the renderer expects (entry 6's field names)."""
    with open(FIXTURE, encoding="utf-8") as f:
        text = f.read()
    assert re.search(r"(?m)^## Sources[ \t]*$", text), \
        "fixture lost its '## Sources' heading"
    assert not re.search(r"(?m)^##[ \t]Bibliography", text)
    assert GREEN_TEA_ROW in text
    assert LONG_URL in text and len(LONG_URL) == 150
    path = LONG_URL[len("https://example.org/"):]
    assert len(path) == 130 and re.fullmatch(r"[a-z0-9]+", path), \
        "the long URL's path must stay one unbreakable token"
    entries = re.findall(r"(?m)^\[(\d+)\] (.+)$", text)
    assert [int(n) for n, _ in entries] == list(range(1, len(entries) + 1))
    assert any("http" not in rest for _, rest in entries), "no no-URL row"
    model = build_model(text, None, None)
    assert model["format"] == "quick-brief"
    by_n = {s["n"]: s for s in model["sources"]}
    assert by_n[1]["authors"] == "Wikipedia" and by_n[1]["year"] == "2025"
    assert by_n[1]["title"] == "Green tea" and by_n[1]["url"] == GREEN_TEA_URL
    assert by_n[2]["url"] == LONG_URL
    assert any(s["year"] == "n.d." for s in model["sources"])
    assert all(s["authors"] and s["year"] for s in model["sources"]), \
        "every fixture row states its author and year (entry 6's exact " \
        "null-row pin over the fixture tree must stay true unedited)"
    assert any(s.get("publisher") for s in model["sources"])
    assert any(not s.get("url") for s in model["sources"])
    # short URLs stay hyphen-free: pdftotext drops a hyphen at a line
    # break, so a wrapped hyphenated URL would not reassemble exactly
    for s in model["sources"]:
        if s["url"] and s["url"] != LONG_URL:
            assert "-" not in s["url"], s["url"]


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
    """Running word tokens as a multiset: NFKC (pdftotext emits
    ligatures), case-folded \\w+ runs, counted."""
    text = unicodedata.normalize("NFKC", text).lower()
    return collections.Counter(re.findall(r"\w+", text))


def _url_bbox_overruns(bbox_html, urls, tol=1.0):
    """([(url, word, xMax, width)], {urls never found}) — every URL word
    whose pdftotext -bbox xMax passes its own page width by more than
    tol, plus the URLs absent from the word stream. URL words are found
    by concatenating each page's words and locating the URL in the
    stream, so mid-token wraps map onto the exact word elements."""
    overruns = []
    missing = set(urls)
    for m in re.finditer(r'<page width="([\d.]+)"[^>]*>(.*?)</page>',
                         bbox_html, re.S):
        width = float(m.group(1))
        words = [(float(w.group(2)), w.group(3))
                 for w in re.finditer(
                     r'<word xMin="([\d.]+)" yMin="[\d.]+" xMax="([\d.]+)" '
                     r'yMax="[\d.]+">([^<]*)</word>', m.group(2))]
        stream = ""
        spans = []
        for x_max, txt in words:
            spans.append((len(stream), len(stream) + len(txt), x_max, txt))
            stream += txt
        for url in list(missing):
            i = stream.find(url)
            if i < 0:
                continue
            missing.discard(url)
            j = i + len(url)
            for start, end, x_max, txt in spans:
                if start < j and end > i and x_max > width + tol:
                    overruns.append((url, txt, x_max, width))
    return overruns, missing


def test_sandbox_pdf_shows_every_source_whole():
    binary = os.environ.get("UR_WEASYPRINT", "")
    if not (binary and os.path.isfile(binary) and os.access(binary, os.X_OK)):
        print("NOTE: UR_WEASYPRINT unset or not executable — skipping "
              "the sandbox PDF test")
        return
    if not shutil.which("pdftotext"):
        print("NOTE: pdftotext not available — skipping "
              "the sandbox PDF test")
        return
    with open(FIXTURE, encoding="utf-8") as f:
        model = build_model(f.read(), None, None)
    html = render_report(model)
    with tempfile.TemporaryDirectory(prefix="ur_print_bib_") as tmp:
        html_path = os.path.join(tmp, "green_tea.html")
        pdf_path = os.path.join(tmp, "green_tea.pdf")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        result = subprocess.run([binary, html_path, pdf_path], cwd=tmp,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        errors = [l for l in result.stderr.splitlines()
                  if l.strip() and "ERROR" in l]
        assert not errors, f"{len(errors)} ERROR lines: {errors[:3]}"
        # every entry's author, year and title in the joined text, every
        # full URL in the whitespace-removed text (mid-token wraps
        # reassemble exactly; the fixture's short URLs carry no hyphens)
        text = subprocess.run(["pdftotext", pdf_path, "-"],
                              capture_output=True, text=True).stdout
        joined = " ".join(text.split())
        squashed = re.sub(r"\s+", "", text)
        for src in model["sources"]:
            if src["authors"]:
                assert src["authors"] in joined, src
            if src["year"]:
                assert f"({src['year']})" in joined, src
            assert src["title"] in joined, src
            if src["url"]:
                assert src["url"] in squashed, src
        # every URL word stays inside its page width
        bbox = subprocess.run(["pdftotext", "-bbox", pdf_path, "-"],
                              capture_output=True, text=True).stdout
        urls = [s["url"] for s in model["sources"] if s["url"]]
        overruns, missing = _url_bbox_overruns(bbox, urls)
        assert not missing, f"URLs absent from the bbox word stream: {missing}"
        assert not overruns, \
            f"{len(overruns)} URL words past the page edge: {overruns[:3]}"

        # the print-complete long fixture keeps its coverage now that
        # URL text is part of every row's HTML body
        with open(LONG_FIXTURE, encoding="utf-8") as f:
            long_md = f.read()
        with open(LONG_MANIFEST, encoding="utf-8") as f:
            manifest = json.load(f)
        long_model = build_model(long_md, manifest)
        assert len(long_model["sources"]) == 30, "long fixture lost its bibliography"
        long_html = render_report(long_model)
        lh_path = os.path.join(tmp, "long_report.html")
        lp_path = os.path.join(tmp, "long_report.pdf")
        with open(lh_path, "w", encoding="utf-8") as f:
            f.write(long_html)
        r2 = subprocess.run([binary, lh_path, lp_path], cwd=tmp,
                            capture_output=True, text=True, timeout=180)
        assert r2.returncode == 0, r2.stderr
        long_text = subprocess.run(["pdftotext", lp_path, "-"],
                                   capture_output=True, text=True).stdout
        parser = _BodyWords()
        parser.feed(long_html)
        html_words = _word_tokens(" ".join(parser.chunks))
        pdf_words = _word_tokens(" ".join(long_text.split()))
        kept = sum((html_words & pdf_words).values())
        total = sum(html_words.values())
        coverage = 100 * kept / total
        assert coverage >= 97.0, (
            f"only {coverage:.1f}% of the long fixture's word tokens "
            f"({kept}/{total}) reached the PDF; most lost: "
            f"{(html_words - pdf_words).most_common(10)}")
    print(f"green tea PDF: every source whole; long fixture coverage "
          f"{coverage:.1f}%")


if __name__ == "__main__":
    test_print_block_wraps_and_inks_source_urls()
    test_green_tea_fixture_shape()
    test_sandbox_pdf_shows_every_source_whole()
    print("all 3 print-bibliography tests ran and passed")
