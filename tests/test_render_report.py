"""Report renderer: every format fixture plus valid_report.md renders under
the neutral theme and the alt theme fixture with the header title present,
sections in model order, every body [N] linked to a matching ref-N anchor,
the KPI strip absent when key_stats is empty, a Perspectives block per
contested facet that preserves the matched subsection's every sentence,
every source heading preserved in the body, a TOC only for long reports,
no external references except bibliography links and the renderer's
own https body anchors (E2-R3), and Sources rows that show the model's
author, (year), title and URL as visible text under a Sources heading
for legacy '## Bibliography' and standard '## Sources' reports alike
(E3-R8). The CLI stops on a bad manifest or model file — not UTF-8
text, or a manifest whose top level is not an object — with one ERROR
line, exit 1 and no output file (entry 4.6).
House style: plain asserts, no pytest."""
import json
import os
import re
import subprocess
import sys
import tempfile
from html import escape, unescape

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

from build_render_model import build_model, sentences, strip_md  # noqa: E402
from render_report import render_report, FORMAT_DISPLAY  # noqa: E402

FORMATS_DIR = os.path.join(HERE, "fixtures", "formats")
CONTESTED_DIR = os.path.join(HERE, "fixtures", "contested")
RENDER_DIR = os.path.join(HERE, "fixtures", "render")
ALT_THEME = os.path.join(HERE, "fixtures", "themes", "alt")

CASES = {
    os.path.join(FORMATS_DIR, "quick_brief.md"): "quick-brief",
    os.path.join(FORMATS_DIR, "comparison.md"): "comparison",
    os.path.join(FORMATS_DIR, "research_summary.md"): "research-summary",
    os.path.join(FORMATS_DIR, "discovery_catalog.md"): "discovery-catalog",
    os.path.join(HERE, "fixtures", "valid_report.md"): "comprehensive-report",
}
THEMES = ("neutral", ALT_THEME)

_CITE_A_RE = re.compile(r'<a class="rf-cite" href="#ref-(\d+)">\[\d+\]</a>')
_SEC_ID_RE = re.compile(r'id="sec-(\d+)"')


def _build(path, manifest=None):
    with open(path, encoding="utf-8") as f:
        return build_model(f.read(), manifest, None)


def _rendered(manifest_by_path=None):
    """[(path, theme, model, html)] for every fixture under both themes."""
    out = []
    for path in CASES:
        manifest = None
        if manifest_by_path and path in manifest_by_path:
            with open(manifest_by_path[path], encoding="utf-8") as f:
                manifest = json.load(f)
        model = _build(path, manifest)
        for theme in THEMES:
            out.append((path, theme, model, render_report(model, theme=theme)))
    return out


def _body_without_bib(html):
    """The html minus the bibliography section and minus cite links, tags
    stripped: any [N] left here is an unlinked body citation."""
    text = re.sub(r'<section class="rf-bib".*?</section>', "", html, flags=re.S)
    text = _CITE_A_RE.sub("", text)
    return re.sub(r"<[^>]+>", "", text)


def _plain_text(html):
    """Tag-stripped, entity-unescaped, whitespace-normalized body text."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", html)))


def _md_headings(text):
    """h2/h3 heading texts from the source markdown, bibliography excluded."""
    headings = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#{2,3}\s+(.*)$", line)
        if not m:
            continue
        heading = re.sub(r"\s+", " ", strip_md(m.group(1))).strip()
        if heading.lower() not in ("bibliography", "sources"):
            headings.append(heading)
    return headings


def test_header_title_subtitle_date_eyebrow():
    for path, theme, model, html in _rendered():
        assert f"<h1>{model['title']}</h1>" in html, (path, theme)
        assert f'<p class="rf-eyebrow">{FORMAT_DISPLAY[model["format"]]}</p>' in html, (path, theme)
        if model["subtitle"]:
            assert model["subtitle"] in html, (path, theme)
        if model["date"]:
            assert f'<p class="rf-meta">{model["date"]}</p>' in html, (path, theme)
        assert model["title"] in re.search(r"<title>(.*?)</title>", html).group(1), (path, theme)


def test_sections_in_model_order():
    for path, theme, model, html in _rendered():
        ids = [int(n) for n in _SEC_ID_RE.findall(html)]
        assert ids == sorted(ids), (path, theme, ids)
        assert len(ids) == len(set(ids)), (path, theme, ids)
        h2_indexes = [i for i, s in enumerate(model["sections"]) if s["level"] == 2]
        assert set(ids) <= set(h2_indexes), (path, theme)
        # every h2 section except the one rendered as the executive summary block
        assert len(ids) >= len(h2_indexes) - 1, (path, theme)


def test_citations_linked_to_matching_anchors():
    for path, theme, model, html in _rendered():
        anchors = set(re.findall(r'id="ref-(\d+)"', html))
        for n in _CITE_A_RE.findall(html):
            assert n in anchors, (path, theme, n)
        assert anchors, (path, theme)
        leftovers = re.findall(r"\[(\d{1,3})\]", _body_without_bib(html))
        assert not leftovers, (path, theme, leftovers)


def test_kpi_strip_matches_key_stats():
    for path, theme, model, html in _rendered():
        if not model["key_stats"]:
            assert 'class="rf-kpis"' not in html, (path, theme)
            continue
        cards = re.findall(r'<div class="rf-kpi">.*?</div>', html, re.S)
        assert len(cards) == len(model["key_stats"]), (path, theme)
        for stat, card in zip(model["key_stats"], cards):
            assert stat["value"] in card, (path, theme, stat)
            assert stat["label"] in card, (path, theme)
            if stat["ref"] is not None:
                assert f'href="#ref-{stat["ref"]}"' in card, (path, theme, stat)
            else:
                assert 'href="#ref-' not in card, (path, theme, stat)


def test_bibliography_numbered_with_anchor_links():
    for path, theme, model, html in _rendered():
        rows = re.findall(r'<div class="rf-ref" id="ref-(\d+)">', html)
        assert [int(n) for n in rows] == [s["n"] for s in model["sources"]], (path, theme)
        for src in model["sources"]:
            row = re.search(rf'<div class="rf-ref" id="ref-{src["n"]}">(.*?)</span></div>', html, re.S)
            assert row, (path, theme, src)
            assert src["title"] in row.group(1), (path, theme, src)
            if src["url"]:
                assert f'<a class="rf-ref-link" href="{src["url"]}">{src["title"]}</a>' in row.group(1), (path, theme, src)


def test_bibliography_rows_show_author_year_and_url():
    """E3-R8: every row shows the model's author, (year), title and URL
    as visible text — '[N] Author (Year). Title — Publisher. URL' — on
    the legacy '## Bibliography' fixture and the '## Sources' twin, the
    URL a live rf-ref-url link whose visible text is the URL itself; a
    link row keeps its linked title and gains the URL text, and when
    every part is stated they appear in that order."""
    for path in (os.path.join(RENDER_DIR, "bibliography_rule_report.md"),
                 os.path.join(HERE, "fixtures", "sources_heading",
                              "quick_brief_sources.md")):
        model = _build(path)
        for theme in THEMES:
            html = render_report(model, theme=theme)
            for src in model["sources"]:
                row = re.search(
                    rf'<div class="rf-ref" id="ref-{src["n"]}">(.*?)</span></div>',
                    html, re.S)
                assert row, (path, theme, src)
                body = row.group(1)
                text = _plain_text(body)
                if src["authors"]:
                    assert src["authors"] in text, (path, theme, src)
                if src["year"]:
                    assert f'({src["year"]})' in text, (path, theme, src)
                assert src["title"] in text, (path, theme, src)
                if src["url"]:
                    anchor = (f'<a class="rf-ref-url" href="{src["url"]}">'
                              f'{src["url"]}</a>')
                    assert anchor in body, (path, theme, src)
                else:
                    assert "rf-ref-url" not in body, (path, theme, src)
                if src["authors"] and src["year"] and src["url"]:
                    order = [text.find(p) for p in (
                        src["authors"], f'({src["year"]})',
                        src["title"], src["url"])]
                    assert -1 not in order and order == sorted(order), \
                        (path, theme, src)


def test_sources_heading_and_contents_entry():
    """The rendered section says Sources for every report — the legacy
    '## Bibliography' fixture included — in the heading, the aria-label
    and the contents entry, while the refs/ref-N anchor names the
    citations and verify_html.py link to stay (E3-R8)."""
    legacy_path = os.path.join(RENDER_DIR, "bibliography_rule_report.md")
    sources_path = os.path.join(HERE, "fixtures", "sources_heading",
                                "quick_brief_sources.md")
    for path in (legacy_path, sources_path):
        for theme in THEMES:
            html = render_report(_build(path), theme=theme)
            assert '<section class="rf-bib" id="refs" aria-label="Sources">' in html, (path, theme)
            assert '<h2 class="section-title">Sources</h2>' in html, (path, theme)
            assert 'aria-label="Bibliography"' not in html, (path, theme)
            assert '<h2 class="section-title">Bibliography</h2>' not in html, (path, theme)
            assert 'id="ref-1"' in html, (path, theme)
    # a report long enough for a contents entry: it reads Sources and
    # still points at the refs anchor (the legacy fixture's body holds
    # only four h2 sections, too few for a TOC)
    html = render_report(_build(os.path.join(HERE, "fixtures", "valid_report.md")))
    assert re.search(r'<a href="#refs"><span class="rf-toc-num">\d+</span>Sources</a>', html)
    assert not re.search(r'<a href="#refs"><span class="rf-toc-num">\d+</span>Bibliography</a>', html)


def _mini_model(sources):
    return {
        "title": "Row shapes", "subtitle": None, "date": None,
        "format": "quick-brief", "executive_summary": [], "key_stats": [],
        "sections": [{"heading": "Summary", "level": 2,
                      "html": '<h2 class="section-title">Summary</h2><p>Body.</p>'}],
        "findings": [], "contested_facets": [], "sources": sources,
    }


def test_bibliography_missing_parts_and_escaping():
    """Every missing part vanishes cleanly (E3-R8): no '()', no null or
    None text, no doubled or stray period (an author ending in '.' gets
    no second one), an empty string counts as missing, a row without a
    URL keeps its title span and publisher, and every field text goes
    through esc() — hrefs included, so no raw field text is markup."""
    url = "https://example.org/tea"
    cases = [
        ({"authors": "Wikipedia", "year": "2025", "title": "Green tea",
          "publisher": "WHO Press", "url": url},
         "Wikipedia (2025). Green tea — WHO Press. https://example.org/tea"),
        ({"authors": None, "year": "n.d.", "title": "Notes",
          "publisher": None, "url": url},
         "(n.d.). Notes. https://example.org/tea"),
        ({"authors": "Smith, J.", "year": None, "title": "Title",
          "publisher": None, "url": url},
         "Smith, J. Title. https://example.org/tea"),
        ({"authors": "Smith, J.", "year": "2025", "title": "Title",
          "publisher": None, "url": url},
         "Smith, J. (2025). Title. https://example.org/tea"),
        ({"authors": None, "year": None, "title": "Title",
          "publisher": None, "url": url},
         "Title. https://example.org/tea"),
        ({"authors": "", "year": "2025", "title": "Title",
          "publisher": None, "url": url},
         "(2025). Title. https://example.org/tea"),
        ({"authors": None, "year": None, "title": "Green tea studies, vol. 2.",
          "publisher": None, "url": url},
         "Green tea studies, vol. 2. https://example.org/tea"),
        ({"authors": None, "year": None, "title": "Title",
          "publisher": "Foo Inc.", "url": url},
         "Title — Foo Inc. https://example.org/tea"),
        # a URL-only row ('[3] https://…' parses to an empty title) shows
        # the URL once, never as title and URL both
        ({"authors": None, "year": None, "title": "",
          "publisher": None, "url": url},
         "https://example.org/tea"),
        ({"authors": "Org", "year": "2024", "title": None,
          "publisher": "WHO Press", "url": url},
         "Org (2024). WHO Press. https://example.org/tea"),
    ]
    for src, expected in cases:
        html = render_report(_mini_model([dict(src, n=1)]))
        row = re.search(r'<div class="rf-ref" id="ref-1">(.*?)</span></div>',
                        html, re.S)
        assert row, src
        body = re.sub(r'^<span class="rf-ref-num">\[\d+\]</span>', "",
                      row.group(1))
        text = _plain_text(body)
        assert text.startswith(expected), (src, text)
        assert text.count(src["url"]) == 1, (src, text)
        for banned in ("None", "null", "()", "..", "— ."):
            assert banned not in text, (src, banned, text)
    # only an https:// URL is ever live: http:, javascript: (any case,
    # leading space) and data: targets from a hand-made model stay text
    for bad in ("http://example.org/a", "javascript:alert(1)",
                " JavaScript:alert(1)", "data:text/html,x"):
        html = render_report(_mini_model([{
            "n": 1, "authors": None, "year": None, "title": "T",
            "publisher": None, "url": bad}]))
        row = re.search(r'<div class="rf-ref" id="ref-1">(.*?)</span></div>',
                        html, re.S).group(1)
        assert "<a " not in row and "href" not in row, (bad, row)
        assert '<span class="rf-ref-title">T</span>' in row, (bad, row)
        assert f'<span class="rf-ref-url">{escape(bad)}</span>' in row, (bad, row)
    html = render_report(_mini_model([{
        "n": 1, "authors": None, "year": None, "title": "T",
        "publisher": None, "url": "HTTPS://Example.org/a"}]))
    assert '<a class="rf-ref-url" href="HTTPS://Example.org/a">' in html
    # a row without a URL: title span, no anchors, publisher kept
    html = render_report(_mini_model([{
        "n": 1, "authors": "Arden, M.", "year": "2020",
        "title": "Printed circular", "publisher": "Tea Trade Circular",
        "url": None}]))
    row = re.search(r'<div class="rf-ref" id="ref-1">(.*?)</span></div>',
                    html, re.S).group(1)
    assert '<span class="rf-ref-title">Printed circular</span>' in row
    assert 'class="rf-ref-link"' not in row and "rf-ref-url" not in row
    assert _plain_text(re.sub(
        r'^<span class="rf-ref-num">\[\d+\]</span>', "", row)
    ).startswith("Arden, M. (2020). Printed circular — Tea Trade Circular")
    # escaping: entities in text and href, no raw field text as markup
    html = render_report(_mini_model([{
        "n": 1, "authors": 'Lee <K.> & "Park"', "year": "2024",
        "title": "Quoted & angled", "publisher": "P<O>",
        "url": "https://example.org/a?x=1&y=2"}]))
    row = re.search(r'<div class="rf-ref" id="ref-1">(.*?)</span></div>',
                    html, re.S).group(1)
    assert '<span class="rf-ref-authors">Lee &lt;K.&gt; &amp; &quot;Park&quot;</span>' in row
    assert ('<a class="rf-ref-url" href="https://example.org/a?x=1&amp;y=2">'
            'https://example.org/a?x=1&amp;y=2</a>') in row
    assert "Lee <K.>" not in row and 'href="https://example.org/a?x=1&y=2"' not in row


def test_no_external_references_except_bibliography_links():
    """Body https anchors are the renderer's own link output (E2-R3), so
    they are allowed beside bibliography links; every other external
    reference — src=, http:// hrefs, @import, url() — stays forbidden, and
    no anchor carries any scheme but https (data: URIs in src= are the
    theme's own inline assets, not links)."""
    rendered = list(_rendered())
    fidelity_path = os.path.join(RENDER_DIR, "fidelity_report.md")
    fidelity_model = _build(fidelity_path)
    for theme in THEMES:
        rendered.append((fidelity_path, theme, fidelity_model,
                         render_report(fidelity_model, theme=theme)))
    fidelity_html = next(h for p, t, m, h in rendered if p == fidelity_path)
    assert '<a href="https://example.com/protocol">protocol page</a>' in fidelity_html
    for path, theme, model, html in rendered:
        stripped = re.sub(r'<a class="rf-ref-link" href="[^"]+">.*?</a>', "", html)
        stripped = re.sub(r'<a class="rf-ref-url" href="[^"]+">.*?</a>', "", stripped)
        stripped = re.sub(r'<a href="https://[^"]*">.*?</a>', "", stripped)
        assert not re.search(r'(?:src|href)\s*=\s*["\']https?://', stripped), (path, theme)
        assert not re.search(r'<a[^>]+href="(?!https://|#)', stripped, re.I), (path, theme)
        assert "@import" not in html, (path, theme)
        assert not re.search(r"url\(\s*['\"]?https?://", html, re.I), (path, theme)


def test_toc_only_for_long_reports():
    for path, theme, model, html in _rendered():
        h2_count = sum(1 for s in model["sections"] if s["level"] == 2)
        if h2_count > 4:
            assert '<nav class="rf-toc"' in html, (path, theme)
            toc_links = re.findall(r'<a href="#(sec-\d+|refs)">', html)
            ids = set(_SEC_ID_RE.findall(html)) | {"refs"}
            for anchor in toc_links:
                assert anchor.split("-")[-1] in ids, (path, theme, anchor)
        else:
            assert '<nav class="rf-toc"' not in html, (path, theme)


def test_alt_theme_swaps_footer_and_motif():
    for path in CASES:
        model = _build(path)
        neutral = render_report(model, theme="neutral")
        alt = render_report(model, theme=ALT_THEME)
        assert "— Research report" in neutral and "Research report ·" in alt, path
        assert 'class="motif"' in neutral, path
        assert 'class="motif"' not in alt, path
        assert 'src="data:image/svg+xml' in alt, path


def test_executive_summary_rendered_once():
    for path, theme, model, html in _rendered():
        if not model["executive_summary"]:
            continue
        assert '<section class="rf-summary"' in html, (path, theme)
        plain = re.sub(r'<a class="rf-cite"[^>]*>(\[\d+\])</a>', r"\1", html)
        first_para = model["executive_summary"][0]
        assert first_para in plain, (path, theme)
        assert plain.count(first_para) == 1, (path, theme)


def test_perspectives_block_per_contested_facet():
    manifest_path = os.path.join(CONTESTED_DIR, "manifest_with_facets.json")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    with_manifest = _build(os.path.join(CONTESTED_DIR, "report_with_perspectives.md"), manifest)
    html = render_report(with_manifest)
    assert '<section class="rf-sec rf-persp"' in html
    for facet in with_manifest["contested_facets"]:
        assert f'<h3 class="rf-persp-facet-title">{facet["facet"]}</h3>' in html, facet
        assert len(re.findall(r'class="rf-persp-side [ab]"', html)) >= 2 * len(
            with_manifest["contested_facets"])
    for side_label in ("real harm", "null", "harm literature", "Critics"):
        assert side_label in html, side_label
    plain = _build(os.path.join(CONTESTED_DIR, "report_with_perspectives.md"))
    no_facets = render_report(plain)
    assert 'class="rf-persp-side' not in no_facets
    assert "Facet: effect size of screen time on attention" in no_facets


def test_perspectives_subsection_content_preserved():
    """Regression (story 3.2 review): a manifest facet worded 'Alpha vs.
    beta: ...' pairs with a subsection headed 'Alpha versus beta', and the
    rendered report keeps EVERY sentence of that subsection in its body —
    the Perspectives block may condense, never drop."""
    with open(os.path.join(RENDER_DIR, "facet_match_manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    report_path = os.path.join(RENDER_DIR, "facet_match_report.md")
    model = _build(report_path, manifest)
    facet = model["contested_facets"][0]
    assert len(facet["sides"]) >= 2 and facet["html"], facet
    for theme in THEMES:
        plain = _plain_text(render_report(model, theme=theme))
        with open(report_path, encoding="utf-8") as f:
            text = f.read()
        body = text.split("### Alpha versus beta", 1)[1].split("## Limitations", 1)[0]
        for para in re.split(r"\n\s*\n", body):
            para = re.sub(r"\s+", " ", strip_md(para)).strip()
            for sent in sentences(para):
                assert sent in plain, (theme, sent)
        for side in facet["sides"]:
            assert side["label"] in plain, (theme, side)


def test_source_headings_preserved_in_body():
    """Content preservation, general: every h2/h3 heading text in the source
    markdown (bibliography excluded) appears in the rendered body text."""
    paths = list(CASES) + [
        os.path.join(CONTESTED_DIR, "report_with_perspectives.md"),
        os.path.join(RENDER_DIR, "facet_match_report.md"),
    ]
    for path in paths:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        plain = _plain_text(render_report(_build(path)))
        for heading in _md_headings(text):
            assert heading in plain, (path, heading)


def test_cli_model_and_report_paths():
    with tempfile.TemporaryDirectory() as d:
        model_path = os.path.join(d, "model.json")
        out1 = os.path.join(d, "from-model.html")
        out2 = os.path.join(d, "from-report.html")
        model = _build(os.path.join(HERE, "fixtures", "valid_report.md"))
        with open(model_path, "w", encoding="utf-8") as f:
            json.dump(model, f)
        for argv in (
            [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
             "--model", model_path, "--out", out1],
            [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
             "--report", os.path.join(HERE, "fixtures", "valid_report.md"),
             "--theme", ALT_THEME, "--out", out2],
        ):
            r = subprocess.run(argv, capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
        for out in (out1, out2):
            html = open(out, encoding="utf-8").read()
            assert "<h1>Research Report: Test Topic</h1>" in html, out
            assert 'id="ref-10"' in html, out
        assert "Research Report: Test Topic — Research report" in open(out1, encoding="utf-8").read()
        assert "Research report · Research Report: Test Topic" in open(out2, encoding="utf-8").read()


def test_cli_bad_theme_exits_1_clean_error():
    """A theme whose fonts.css escapes its folder fails the CLI with one
    clean ERROR line naming the field — no traceback, no output file."""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(ROOT, "themes", "neutral", "theme.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
        data["fonts"]["css"] = "../outside.css"
        folder = os.path.join(d, "bad-theme")
        os.makedirs(folder)
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)
        out = os.path.join(d, "report.html")
        r = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
             "--report", os.path.join(HERE, "fixtures", "valid_report.md"),
             "--theme", folder, "--out", out],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, (r.returncode, r.stderr)
        assert r.stderr.startswith("ERROR: "), r.stderr
        assert "fonts.css" in r.stderr and "outside the theme folder" in r.stderr
        assert "\n" not in r.stderr.strip()
        assert "Traceback" not in r.stderr
        assert not os.path.exists(out)


def test_manifest_not_utf8_is_one_error_line():
    """A manifest that is not UTF-8 text is one ERROR line and exit 1
    with no --out file (it tracebacked with UnicodeDecodeError on
    ad1692e); the guard copies build_render_model.py's wording with this
    renderer's name in the repair."""
    report = os.path.join(HERE, "fixtures", "clean_report.md")
    with tempfile.TemporaryDirectory() as d:
        manifest = os.path.join(d, "run_manifest.json")
        with open(manifest, "wb") as f:
            f.write(b"\xff\xfe\x7b\x22\x61\x22\x3a\x20\x31\x7d")
        out = os.path.join(d, "report.html")
        r = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
             "--report", report, "--manifest", manifest, "--out", out],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert r.stdout == "", r.stdout
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert manifest in lines[0] and "not UTF-8" in lines[0], lines[0]
        assert "init-run --force" in lines[0]
        assert "render_report again" in lines[0], lines[0]
        assert not os.path.exists(out)


def test_manifest_not_an_object_is_one_error_line():
    """A manifest that is valid JSON but not an object ('[1, 2]', 'null',
    '5') is one ERROR line and exit 1 with no --out file, in
    build_render_model's words (list and number tracebacked with
    AttributeError in build_model on ad1692e, and null silently rendered
    as if no manifest was given)."""
    report = os.path.join(HERE, "fixtures", "clean_report.md")
    for body in ("[1, 2]", "null", "5", "\"text\""):
        with tempfile.TemporaryDirectory() as d:
            manifest = os.path.join(d, "run_manifest.json")
            with open(manifest, "w", encoding="utf-8") as f:
                f.write(body)
            out = os.path.join(d, "report.html")
            r = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
                 "--report", report, "--manifest", manifest, "--out", out],
                capture_output=True, text=True,
            )
            assert r.returncode == 1, (body, r.stdout, r.stderr)
            assert r.stdout == "", r.stdout
            assert "Traceback" not in r.stderr, r.stderr
            lines = [l for l in r.stderr.splitlines() if l.strip()]
            assert len(lines) == 1, r.stderr
            assert lines[0].startswith("ERROR:"), lines[0]
            assert manifest in lines[0] and "not a run manifest" in lines[0], \
                lines[0]
            assert "init-run --force" in lines[0]
            assert not os.path.exists(out), body


def test_manifest_unreadable_or_invalid_is_one_error_line():
    """A manifest that is a directory, has no read permission, is empty,
    starts with a UTF-8 BOM or is not valid JSON is one ERROR line that
    names the file and says what to do, exit 1, no --out file (the
    directory and the unreadable file tracebacked with IsADirectoryError
    and PermissionError before the OB 4.6 review). A BOM is refused as
    invalid JSON, as build_render_model and deck_spec refuse it: init-run
    never writes one."""
    report = os.path.join(HERE, "fixtures", "clean_report.md")
    bodies = [("dir", None), ("empty", b""), ("bom", b"\xef\xbb\xbf{}"),
              ("invalid", b"{bad")]
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        bodies.append(("unreadable", b"{}"))
    for case, body in bodies:
        with tempfile.TemporaryDirectory() as d:
            manifest = os.path.join(d, "run_manifest.json")
            if body is None:
                os.mkdir(manifest)
            else:
                with open(manifest, "wb") as f:
                    f.write(body)
            if case == "unreadable":
                os.chmod(manifest, 0)
            out = os.path.join(d, "report.html")
            try:
                r = subprocess.run(
                    [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
                     "--report", report, "--manifest", manifest,
                     "--out", out],
                    capture_output=True, text=True,
                )
            finally:
                if case == "unreadable":
                    os.chmod(manifest, 0o600)
            assert r.returncode == 1, (case, r.stdout, r.stderr)
            assert r.stdout == "", r.stdout
            assert "Traceback" not in r.stderr, (case, r.stderr)
            lines = [l for l in r.stderr.splitlines() if l.strip()]
            assert len(lines) == 1, (case, r.stderr)
            assert lines[0].startswith("ERROR:"), lines[0]
            assert manifest in lines[0], lines[0]
            assert lines[0].endswith("then run render_report again"), lines[0]
            assert not os.path.exists(out), case


def test_model_not_utf8_is_one_error_line():
    """The shared reader's non-UTF-8 branch covers --model too: a render
    model that is not UTF-8 text is one ERROR line, exit 1, no --out
    file (it tracebacked with UnicodeDecodeError on ad1692e), with a
    repair that names build_render_model."""
    with tempfile.TemporaryDirectory() as d:
        model = os.path.join(d, "render_model.json")
        with open(model, "wb") as f:
            f.write(b"\xff\xfe\x7b\x7d")
        out = os.path.join(d, "report.html")
        r = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
             "--model", model, "--out", out],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert r.stdout == "", r.stdout
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert model in lines[0] and "not UTF-8" in lines[0], lines[0]
        assert "build_render_model" in lines[0], lines[0]
        assert not os.path.exists(out)


def test_model_not_an_object_is_one_error_line():
    """A render model that is valid JSON but not an object ('[1, 2]',
    'null', '5') is one ERROR line and exit 1 with no --out file (5 and
    null tracebacked with TypeError in the missing-keys check on
    3c9c5ad); the shared reader's object guard refuses it before the
    keys are checked."""
    for body in ("[1, 2]", "null", "5", "\"text\""):
        with tempfile.TemporaryDirectory() as d:
            model = os.path.join(d, "render_model.json")
            with open(model, "w", encoding="utf-8") as f:
                f.write(body)
            out = os.path.join(d, "report.html")
            r = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
                 "--model", model, "--out", out],
                capture_output=True, text=True,
            )
            assert r.returncode == 1, (body, r.stdout, r.stderr)
            assert r.stdout == "", r.stdout
            assert "Traceback" not in r.stderr, r.stderr
            lines = [l for l in r.stderr.splitlines() if l.strip()]
            assert len(lines) == 1, (body, r.stderr)
            assert lines[0].startswith("ERROR:"), lines[0]
            assert model in lines[0] and "not a render model" in lines[0], \
                lines[0]
            assert "build_render_model" in lines[0], lines[0]
            assert not os.path.exists(out), body


def test_print_rules_keep_citations_as_text():
    with open(os.path.join(ROOT, "assets", "render", "page.css"), encoding="utf-8") as f:
        css = f.read()
    print_block = css[css.rfind("@media print"):]
    assert ".rf-cite" in print_block and "text-decoration:none" in print_block
    assert "attr(href)" not in css


def test_cli_default_out_beside_input():
    """Without --out the report is written beside its input as <stem>.html
    (E1-R7) — from --report and from --model — and the run prints the path
    written; on feefd28 this exited 2 for the missing --out. The input
    files are never modified."""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(HERE, "fixtures", "valid_report.md"),
                  encoding="utf-8") as f:
            text = f.read()
        report = os.path.join(d, "report.md")
        with open(report, "w", encoding="utf-8") as f:
            f.write(text)
        model_path = os.path.join(d, "render_model.json")
        model = _build(os.path.join(HERE, "fixtures", "valid_report.md"))
        with open(model_path, "w", encoding="utf-8") as f:
            json.dump(model, f)
        with open(model_path, encoding="utf-8") as f:
            model_text = f.read()
        for argv, out in (
            ([sys.executable, os.path.join(SCRIPTS, "render_report.py"),
              "--report", report], os.path.join(d, "report.html")),
            ([sys.executable, os.path.join(SCRIPTS, "render_report.py"),
              "--model", model_path], os.path.join(d, "render_model.html")),
        ):
            r = subprocess.run(argv, capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
            assert r.stdout.strip() == f"wrote {out}", r.stdout
            html = open(out, encoding="utf-8").read()
            assert "<h1>Research Report: Test Topic</h1>" in html
            assert 'id="ref-10"' in html
        assert open(report, encoding="utf-8").read() == text
        assert open(model_path, encoding="utf-8").read() == model_text


if __name__ == "__main__":
    test_header_title_subtitle_date_eyebrow()
    test_sections_in_model_order()
    test_citations_linked_to_matching_anchors()
    test_kpi_strip_matches_key_stats()
    test_bibliography_numbered_with_anchor_links()
    test_bibliography_rows_show_author_year_and_url()
    test_sources_heading_and_contents_entry()
    test_bibliography_missing_parts_and_escaping()
    test_no_external_references_except_bibliography_links()
    test_toc_only_for_long_reports()
    test_alt_theme_swaps_footer_and_motif()
    test_executive_summary_rendered_once()
    test_perspectives_block_per_contested_facet()
    test_perspectives_subsection_content_preserved()
    test_source_headings_preserved_in_body()
    test_cli_model_and_report_paths()
    test_cli_bad_theme_exits_1_clean_error()
    test_manifest_not_utf8_is_one_error_line()
    test_manifest_not_an_object_is_one_error_line()
    test_manifest_unreadable_or_invalid_is_one_error_line()
    test_model_not_utf8_is_one_error_line()
    test_model_not_an_object_is_one_error_line()
    test_print_rules_keep_citations_as_text()
    test_cli_default_out_beside_input()
    print("all 24 render-report tests ran and passed")
