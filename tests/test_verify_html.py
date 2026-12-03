"""verify_html: the post-render completeness gate for the themed renderer.

The script must exit 0 on a valid neutral-theme render of every report
fixture (E2-R7), and exit 1 naming each loss on HTML that lost content:
a dropped '### Sources…' subsection, a lost link URL, a lost '| x | --- |'
table row, and a dropped bibliography note — including on the 65ea2cd
renderer's output (renderer files are identical to 4ce5be8, the epic
base), saved here as HTML fixtures. Inside each entry's own ref-N row
the author, the year (or 'n.d.') and every URL the markdown entry
states must appear as visible text (E3-R9): stripping any of them from
one row is one error naming that entry and the missing part. A legacy
report (6.2, E6-R2) passes clean: the '[E:…]' markers the builder drops
are not lost text and a file:// Sources link line is expected as the
reader-facing note, while a note that is really lost, or shown as raw
markdown, still fails. A marker an author quotes in code is authored
text: it is expected on the page and its loss is named. House style:
plain asserts, no pytest; nothing writes inside the skill directory
(renders and mutated HTML go to a system temp dir).
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
FIXTURES = os.path.join(HERE, "fixtures", "render")
FORMATS = os.path.join(HERE, "fixtures", "formats")

# The committed report fixtures (an explicit list, not a glob: parallel
# tickets add fixtures to this directory while they build).
REPORTS = [
    os.path.join(FIXTURES, "fidelity_report.md"),
    os.path.join(FIXTURES, "bibliography_rule_report.md"),
    os.path.join(FIXTURES, "facet_match_report.md"),
    os.path.join(FIXTURES, "verify_html_report.md"),
    # 2.8's fixture: links inside list items and 'text (URL)' summary
    # links (crashed the list-marker slicing before the review fix)
    os.path.join(FIXTURES, "link_fidelity_report.md"),
    os.path.join(FORMATS, "comparison.md"),
    os.path.join(FORMATS, "discovery_catalog.md"),
    os.path.join(FORMATS, "quick_brief.md"),
    os.path.join(FORMATS, "research_summary.md"),
    # 3.8: the Sources-heading twin, a legacy '## Bibliography' report
    # and the print fixture whose rows carry 'n.d.', a publisher, a
    # URL-only row and a 150-character URL
    os.path.join(HERE, "fixtures", "sources_heading",
                 "quick_brief_sources.md"),
    os.path.join(HERE, "fixtures", "valid_report.md"),
    os.path.join(HERE, "fixtures", "print", "green_tea_bibliography.md"),
    # 6.2: the two legacy reports — markers in the prose (both) and a
    # file:// link line in Sources (the first)
    os.path.join(FIXTURES, "legacy_report.md"),
    os.path.join(FIXTURES, "kpi_caption_report.md"),
]

# The rich-forms fixture: authors ('Lee, K. & Park, M.'), years, 'n.d.'
# rows with and without an author, and URLs in every row.
BIB_RULE = os.path.join(FIXTURES, "bibliography_rule_report.md")
# 6.2: the legacy fixture's local-file link target, as the page shows it
# (esc() writes the apostrophe as &#x27;).
LEGACY = os.path.join(FIXTURES, "legacy_report.md")
FILE_LOG_URL = "file:///srv/research/runs/demo/bench-log.txt"
LEGACY_NOTE = f'<p class="rf-ref-note rf-fine">this run&#x27;s test log ({FILE_LOG_URL})</p>'
# A report about this skill: the '[E:...]' tag quoted in code (authored
# text the builder keeps) and one marker in prose (dropped).
CODE_MARKER_REPORT = (
    "# Tagging\n\n"
    "## Overview\n\n"
    "Reports once carried `[E:0f3a9c2d41b7e586]` tags in prose [1].\n\n"
    "## Detail\n\n"
    "| Shape | Text |\n|---|---|\n"
    "| quoted | `[E:abc]` |\n"
    "| in prose | gone [E:def] |\n\n"
    "## Sources\n\n[1] A (2026). \"T\". https://example.com/a\n"
)


def _render(md, out_dir):
    out = os.path.join(out_dir, os.path.basename(md).replace(".md", ".html"))
    r = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "render_report.py"),
         "--report", md, "--theme", "neutral", "--out", out],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    with open(out, encoding="utf-8") as f:
        return f.read(), out


def _verify(html_path, md_path):
    r = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "verify_html.py"),
         "--html", html_path, "--md", md_path],
        capture_output=True, text=True,
    )
    return r.returncode, r.stdout + r.stderr


def _mutate_row(html, n, pattern, repl=""):
    """Apply re.sub(pattern, repl) inside entry n's own ref-N row only."""
    row_re = re.compile(
        r'(<div class="rf-ref" id="ref-%d">)(.*?)(</div>)' % n, re.S)
    m = row_re.search(html)
    assert m, f"row ref-{n} not found in rendered HTML"
    body = re.sub(pattern, repl, m.group(2))
    return html[:m.start(2)] + body + html[m.end(2):]


def _write_mutated(d, html, name="mutated.html"):
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def test_valid_renders_pass():
    """A neutral-theme render of every report fixture verifies clean
    (fails on 4ce5be8, whose script errors on every themed report)."""
    with tempfile.TemporaryDirectory() as d:
        for md in REPORTS:
            _, out = _render(md, d)
            rc, text = _verify(out, md)
            assert rc == 0, f"{md}:\n{text}"
            assert "PASS" in text


def test_old_renderer_fidelity_names_each_loss():
    """The 65ea2cd render of entry 1's fixture lost the funding
    subsection's text, the link and the '| x | --- |' row; each is
    named (plus the escaped-text and citation losses). Its title-only
    bibliography rows lost every year and URL text too, and each entry's
    own loss is named (3.8)."""
    rc, text = _verify(
        os.path.join(FIXTURES, "fidelity_report_65ea2cd.html"),
        os.path.join(FIXTURES, "fidelity_report.md"))
    assert rc == 1
    for needle in (
        "Funding came from three public grants",
        "lost link: 'protocol page' (https://example.com/protocol)",
        "lost table row: | dashes | x | --- |",
        "citation [2] missing from the rendered body",
        "bibliography entry [1] lost its year: 2024",
        "bibliography entry [1] lost its URL: https://example.com/fidelity",
        "bibliography entry [2] lost its year: 2023",
        "bibliography entry [2] lost its URL: https://example.com/funding",
    ):
        assert needle in text, needle


def test_old_renderer_fixture_names_note_loss():
    """The 65ea2cd render of the verify_html fixture also lost the
    bibliography note; it is named with the other losses."""
    rc, text = _verify(
        os.path.join(FIXTURES, "verify_html_report_65ea2cd.html"),
        os.path.join(FIXTURES, "verify_html_report.md"))
    assert rc == 1
    for needle in (
        "bibliography note lost: All URLs verified March 2026.",
        "Support came from two fellowships",
        "lost link: 'protocol page' (https://example.com/protocol)",
        "lost table row: | dashes | x | --- |",
    ):
        assert needle in text, needle


def test_hand_edited_render_names_lost_section_and_entry():
    """Surgically removing a subsection and a bibliography row from an
    otherwise valid render fails, naming both."""
    import re
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(os.path.join(FIXTURES, "verify_html_report.md"), d)
        html = re.sub(
            r"<h3[^>]*>Sources of support</h3>.*?</section>", "", html, flags=re.S)
        html = re.sub(r'<div class="rf-ref" id="ref-2">.*?</div>', "", html,
                      flags=re.S)
        mutated = os.path.join(d, "mutated.html")
        with open(mutated, "w", encoding="utf-8") as f:
            f.write(html)
        rc, text = _verify(mutated, os.path.join(FIXTURES, "verify_html_report.md"))
        assert rc == 1
        assert "Support came from two fellowships" in text
        assert "bibliography entry [2]" in text


def test_stripped_anchor_fails():
    """Collapsing the body's https anchor back to plain text (the old
    renderer's loss) fails, naming the link and its URL."""
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(os.path.join(FIXTURES, "verify_html_report.md"), d)
        html = html.replace(
            '<a href="https://example.com/protocol">protocol page</a>',
            "protocol page")
        mutated = os.path.join(d, "stripped.html")
        with open(mutated, "w", encoding="utf-8") as f:
            f.write(html)
        rc, text = _verify(mutated, os.path.join(FIXTURES, "verify_html_report.md"))
        assert rc == 1
        assert "lost link: 'protocol page' (https://example.com/protocol)" in text


def test_summary_link_url_loss_is_reported():
    """2.6 review fix 2: a summary link whose URL was deleted from the
    rendered HTML is a real loss (since 2.8, strip_md renders summary
    links as 'text (URL)', so text alone means the URL was lost). With
    the pre-fix summary leniency (link text accepted without its URL),
    this mutated render passes and the loss goes unreported."""
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(os.path.join(FIXTURES, "link_fidelity_report.md"), d)
        # the summary paragraph holds the plain-text form; the body's copy
        # is a live anchor, so this replacement touches only the summary
        assert html.count("protocol page (https://example.com/protocol)") == 1
        html = html.replace("protocol page (https://example.com/protocol)",
                            "protocol page")
        mutated = os.path.join(d, "summary-url-lost.html")
        with open(mutated, "w", encoding="utf-8") as f:
            f.write(html)
        rc, text = _verify(mutated, os.path.join(FIXTURES, "link_fidelity_report.md"))
        assert rc == 1
        assert "lost link: 'protocol page' (https://example.com/protocol)" in text


def test_rf_doc_loss_not_hidden_by_summary_or_kpi_copy():
    """2.6 review fix 3: a link deleted from the rf-doc region is
    reported even though the summary still holds the same text, and a
    summary link's URL deleted from the summary is reported even though
    a KPI card still holds it. With body lines checked against the whole
    page (the pre-fix scope), every copy of the lost link sits outside
    the region it vanished from and hides the loss."""
    md = os.path.join(FIXTURES, "link_fidelity_report.md")
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(md, d)
        # the mirror literal exists in the summary and once in rf-doc;
        # delete only the rf-doc copy (its scope) — the summary keeps one
        assert html.count("mirror (http://example.com/mirror)") == 2
        d0 = html.find('<div class="rf-doc"')
        d1 = html.find('<section class="rf-bib"', d0)
        doc = html[d0:d1].replace("mirror (http://example.com/mirror)",
                                  "mirror", 1)
        html = html[:d0] + doc + html[d1:]
        # the registry literal exists in the summary paragraph and in a
        # KPI card label; delete only the summary-paragraph copy — the
        # KPI card keeps one
        assert html.count("cohort registry (https://example.com/registry)") == 2
        s0 = html.find('<div class="rf-summary-body">')
        s1 = html.find("</div>", s0)
        summary = html[s0:s1].replace(
            "cohort registry (https://example.com/registry)", "cohort registry", 1)
        html = html[:s0] + summary + html[s1:]
        mutated = os.path.join(d, "doc-loss-hidden.html")
        with open(mutated, "w", encoding="utf-8") as f:
            f.write(html)
        rc, text = _verify(mutated, md)
        assert rc == 1
        assert "lost link: 'mirror' (http://example.com/mirror)" in text
        assert ("lost link: 'cohort registry' (https://example.com/registry)"
                in text)


def test_missing_html_file_exits_1():
    rc, text = _verify(
        os.path.join(FIXTURES, "no-such-file.html"),
        os.path.join(FIXTURES, "verify_html_report.md"))
    assert rc == 1
    assert "not found" in text


def test_entry_year_loss_fails():
    """Removing entry 1's year text from its own row fails with one
    error naming '[1]' and the year (3.8; fa680ea's script passed the
    row, its URL check only looked for an href)."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        assert '<span class="rf-ref-year">(2023)</span>' in html
        html = _mutate_row(
            html, 1, r'<span class="rf-ref-year">\(2023\)</span> ?')
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        assert "bibliography entry [1] lost its year: 2023" in text
        assert text.count("bibliography entry [1]") == 1


def test_entry_nd_year_loss_fails():
    """An '(n.d.)' row that lost its 'n.d.' text is named the same way,
    while its author and URL keep the row's other parts green."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        html = _mutate_row(
            html, 2, r'<span class="rf-ref-year">\(n\.d\.\)</span> ?')
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        assert "bibliography entry [2] lost its year: n.d." in text
        assert text.count("bibliography entry [2]") == 1


def test_entry_url_loss_fails():
    """Removing entry 1's visible URL element fails with one error
    naming '[1]' and the URL, even though the title link's href still
    holds it."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        html = _mutate_row(
            html, 1, r'<a class="rf-ref-url"[^>]*>[^<]*</a> ?')
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        assert ("bibliography entry [1] lost its URL: "
                "https://arxiv.org/abs/2305.14251") in text
        assert text.count("bibliography entry [1]") == 1


def test_entry_author_loss_fails():
    """Removing entry 4's author span fails with one error naming '[4]'
    and the author; the title and URL in the same row stay green."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        html = _mutate_row(
            html, 4, r'<span class="rf-ref-authors">[^<]*</span> ?')
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        assert "bibliography entry [4] lost its author: Alpha Analytics" in text
        assert text.count("bibliography entry [4]") == 1


def test_removed_bibliography_row_fails():
    """Deleting entry 3's whole row gives exactly its 'missing its row'
    error — no cascade of part errors under a missing row (the row is
    checked once, and entries 1-4 keep passing their own checks)."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        row_re = re.compile(r'<div class="rf-ref" id="ref-3">.*?</div>\n?',
                            re.S)
        assert row_re.search(html)
        html = row_re.sub("", html)
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        assert "bibliography entry [3] missing its row" in text
        assert text.count("bibliography entry [3]") == 1


def test_escaped_text_and_unstated_parts_do_not_false_fail():
    """A rendered report whose entries carry '&' and '<' in author and
    title, '&' inside a URL, a plain-http URL, a no-year entry, a no-URL
    entry and a 150-character URL verifies clean: escaped characters
    match after unescaping, wrapping is CSS-only (the HTML text run
    stays whole), and an entry the markdown states without a year, URL
    or author is not a failure."""
    long_url = "https://example.com/long/" + "x" * 140
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "verify_html_escaped.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write(
                "# Escaped text keeps verifying\n\n"
                "## Findings\n\n"
                "Body with a citation [1] and two more [2] [3] [4].\n\n"
                "## Sources\n\n"
                '[1] Lee & Park <Editors> (2024). "A & B <study>". '
                "https://example.com/a?x=1&y=2\n"
                '[2] Smith, J. "No year stated". Journal of Testing. '
                "http://example.com/plain\n"
                "[3] Alpha Analytics (2024). Internal memo series, no URL.\n"
                f'[4] Long, U. (2021). "Long links stay whole". {long_url}\n')
        html, out = _render(md, d)
        assert "&amp;" in html and "&lt;" in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        assert "PASS" in text


def test_masked_year_and_author_losses_still_fail():
    """A year whose digits recur in the row's URL and an author whose
    name recurs in the row's title are still losses when their own
    spans go missing: each part is required inside its own row span, so
    a bare match elsewhere in the row cannot stand in (review probe for
    the first version of the check, which passed both silently)."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "masked.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write(
                "# Masked digits do not hide losses\n\n"
                "## Findings\n\n"
                "The body cites both entries [1] [2].\n\n"
                "## Sources\n\n"
                '[1] Alpha Analytics (2024). "Annual survey of masked '
                'digits". https://example.com/reports/2024/final\n'
                '[2] Beta Bureau (2023). "The Beta Bureau method". '
                "https://example.com/method\n")
        html, out = _render(md, d)
        stripped = _mutate_row(
            _mutate_row(
                html, 1, r'<span class="rf-ref-year">\([^)]*\)</span> ?'),
            2, r'<span class="rf-ref-authors">[^<]*</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its year: 2024" in text
        assert "bibliography entry [2] lost its author: Beta Bureau" in text


def _bib_errors(text, n):
    return [line for line in text.splitlines()
            if line.startswith(f"ERROR: bibliography entry [{n}]")]


def test_entry_url_link_repointed_fails():
    """Entry 1's visible URL text kept but its rf-ref-url link pointed
    elsewhere is one error naming '[1]', the wrong address and the
    entry's URL (independent review; fa680ea passed it because the title
    link's href still held the URL somewhere in the section)."""
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        html = _mutate_row(
            html, 1,
            r'(<a class="rf-ref-url") href="https://arxiv\.org/abs/2305\.14251"',
            r'\1 href="https://elsewhere.example/x"')
        rc, text = _verify(_write_mutated(d, html), BIB_RULE)
        assert rc == 1
        lines = _bib_errors(text, 1)
        assert len(lines) == 1, text
        assert ("links to https://elsewhere.example/x instead of its URL: "
                "https://arxiv.org/abs/2305.14251") in lines[0]


def test_swapped_urls_and_misplaced_year_fail():
    """Two rows that traded URLs (text and links) each name their own
    lost URL, and a year moved into another row is named as the first
    row's lost year (independent review; fa680ea's section-wide checks
    passed both, since every URL and year was still somewhere in the
    section)."""
    url1 = "https://arxiv.org/abs/2305.14251"
    url2 = "https://example.com/gamma"
    with tempfile.TemporaryDirectory() as d:
        html, _ = _render(BIB_RULE, d)
        swapped = _mutate_row(html, 1, re.escape(url1), "\0")
        swapped = _mutate_row(swapped, 2, re.escape(url2), url1)
        swapped = _mutate_row(swapped, 1, "\0", url2)
        rc, text = _verify(_write_mutated(d, swapped), BIB_RULE)
        assert rc == 1
        assert _bib_errors(text, 1) == [
            f"ERROR: bibliography entry [1] lost its URL: {url1} — fix the "
            "report or theme and re-render; never edit the HTML"], text
        assert len(_bib_errors(text, 2)) == 1
        assert f"bibliography entry [2] lost its URL: {url2}" in text

        span = '<span class="rf-ref-year">(2023)</span>'
        moved = _mutate_row(html, 1, re.escape(span) + " ?")
        moved = _mutate_row(moved, 7, r'(<span class="rf-ref-body">)',
                            r"\1" + span + " ")
        rc, text = _verify(_write_mutated(d, moved, "moved.html"), BIB_RULE)
        assert rc == 1
        assert len(_bib_errors(text, 1)) == 1, text
        assert "bibliography entry [1] lost its year: 2023" in text


def test_year_stated_as_2025a_or_in_press_is_required():
    """Coupling pin (OB 3.11, reversing 3.8's null-parse pin): verify
    requires what build_render_model's _parse_bib_author_year reads, no
    more — and the parser now keeps '(2025a)' and '(in press)' exactly
    as stated, so the renderer shows the date and verify requires it: a
    clean render passes, and a row whose year span is stripped fails
    naming the entry and the stated date. On 34b2414 the parser left
    both null, the renderer showed no date and the row above passed
    with the span stripped."""
    sys.path.insert(0, SCRIPTS)
    from build_render_model import _parse_bib_author_year
    entries = ['Lee, K. (2025a). "First paper of the year". '
               "https://example.com/lee-a",
               'Smith, J. (in press). "Forthcoming work". '
               "https://example.com/smith"]
    assert _parse_bib_author_year(entries[0])["year"] == "2025a"
    assert _parse_bib_author_year(entries[1])["year"] == "in press"
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "stated_years.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# Stated years\n\n## Findings\n\n"
                    "The body cites both [1] [2].\n\n## Sources\n\n"
                    + "".join(f"[{i}] {e}\n" for i, e in enumerate(entries, 1)))
        html, out = _render(md, d)
        assert "(2025a)" in html and "(in press)" in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-year">\([^)]*\)</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its year: 2025a" in text


def test_stated_date_without_quoted_title_shown_once():
    """OB 3.11 review: an entry with no quoted title states its date
    once and its title survives — the title parse no longer reads
    '(2025a)' as the title, so the row is 'Smith, J. (2025a). Some
    title…' (not '(2025a). (2025a)'), verify passes it clean, and
    stripping the year span still fails."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "unquoted_dates.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# Unquoted dates\n\n## Findings\n\n"
                    "The body cites both [1] [2].\n\n## Sources\n\n"
                    "[1] Smith, J. (2025a). Some title about drip lines. "
                    "Big Press. https://example.com/smith-a\n"
                    "[2] Smith, J. A. (2016). Formative assessment in "
                    "schools. https://example.com/smith-ja\n")
        html, out = _render(md, d)
        assert html.count("(2025a)") == 1, html.count("(2025a)")
        assert "Some title about drip lines" in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-year">\([^)]*\)</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its year: 2025a" in text


def test_nd_without_quoted_title_keeps_real_title():
    """OB 4.7: an '(n.d.)' entry with no quoted title keeps its real
    title — the row states the date once ('Smith, J. (n.d.). Some
    title — Press', not '(n.d.). (n.d.)'), verify passes it clean, and
    stripping the year span or the title text each fails naming [1]."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "nd_title.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# N.d. titles\n\n## Findings\n\n"
                    "The body cites it [1].\n\n## Sources\n\n"
                    "[1] Smith, J. (n.d.). Some title. Press.\n")
        html, out = _render(md, d)
        assert html.count("(n.d.)") == 1, html.count("(n.d.)")
        assert "Some title" in html and "Press" in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-year">\([^)]*\)</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its year: n.d." in text
        stripped = _mutate_row(html, 1, r'<span class="rf-ref-authors">'
                               r'[^<]*</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its author: Smith, J." in text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-title">[^<]*</span>')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        # the pool line fires on the loss (the named needle is pinned
        # by test_pool_loss_names_the_missing_needle)
        assert "bibliography entry [1] lost its text" in text


def test_pool_loss_names_the_missing_needle():
    """OB 4.8 sweep: the text-pool loss message names the pool item that
    is actually missing, never the pool's first item when that item is
    still present in the row (an '(n.d.)' entry with the title or the
    publisher stripped used to report 'lost its text: (n.d.)', a needle
    the row still carries — the 4.7 review's example)."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "pool_needle.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# Pool needle\n\n## Findings\n\n"
                    "The body cites it [1].\n\n## Sources\n\n"
                    "[1] Smith, J. (n.d.). Some title. Press.\n")
        html, out = _render(md, d)
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-title">[^<]*</span>')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "lost its text: Some title" in text, text
        assert "lost its text: (n.d.)" not in text, text
        stripped = _mutate_row(html, 1, r' <span class="rf-ref-pub">'
                               r'[^<]*</span>')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "lost its text: Press" in text, text
        assert "lost its text: (n.d.)" not in text, text


def test_title_less_entry_shows_author_year_and_url():
    """OB 4.7: a title-less 'Smith, J. A. (2016). <URL>' row shows the
    whole author, the year and the URL — the author span is
    'Smith, J. A.', the year span '(2016)', no title link, the URL
    once — verify passes it clean, and stripping the author, the year
    or the URL each fails naming [1] and the part."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "title_less.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# Title-less\n\n## Findings\n\n"
                    "The body cites it [1].\n\n## Sources\n\n"
                    "[1] Smith, J. A. (2016). https://example.com/x\n")
        html, out = _render(md, d)
        assert '<span class="rf-ref-authors">Smith, J. A.</span>' in html
        assert html.count("(2016)") == 1, html.count("(2016)")
        assert 'class="rf-ref-link"' not in html
        assert html.count("https://example.com/x") == 2  # href + text
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(html, 1, r'<span class="rf-ref-authors">'
                               r'[^<]*</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its author: Smith, J. A." \
            in text
        stripped = _mutate_row(
            html, 1, r'<span class="rf-ref-year">\([^)]*\)</span> ?')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its year: 2016" in text
        stripped = _mutate_row(
            html, 1, r' ?<a class="rf-ref-url"[^>]*>[^<]*</a>')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its URL: https://example.com/x" \
            in text


def test_two_segment_entry_keeps_publisher_text():
    """OB 4.7: a two-segment Title Case entry with no date group keeps
    its publisher ('Report Of The Year 2025b. Publisher. <URL>' dropped
    'Publisher' and verify failed it as lost text); the clean render
    passes and stripping the publisher span fails naming the text."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "two_segment.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# Two segments\n\n## Findings\n\n"
                    "The body cites it [1].\n\n## Sources\n\n"
                    "[1] Report Of The Year 2025b. Publisher. "
                    "https://example.com/z\n")
        html, out = _render(md, d)
        assert "Report Of The Year 2025b" in html
        assert "— Publisher" in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        stripped = _mutate_row(html, 1, r' <span class="rf-ref-pub">'
                               r'[^<]*</span>')
        rc, text = _verify(_write_mutated(d, stripped), md)
        assert rc == 1
        assert "bibliography entry [1] lost its text" in text


def test_legacy_fixture_renders_and_verifies_clean():
    """E6-R2 rule 4: the gate agrees with the render on a legacy report.
    The render holds no '[E:' text and the file:// Sources line as
    reader-facing text, and verify_html passes: the markers the builder
    dropped are not lost text (list items and table cells too), and the
    reduced link line is the note the gate expects. Before the gate
    learned the builder's two rules, this render failed with 'lost body
    text: [E:…' lines and 'bibliography note lost'."""
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(LEGACY, d)
        assert "[E:" not in html
        assert html.count(LEGACY_NOTE) == 1
        assert 'href="file:' not in html
        rc, text = _verify(out, LEGACY)
        assert rc == 0, text
        assert "PASS" in text
        assert "lost" not in text and "ERROR" not in text


def test_lost_sources_link_note_still_fails():
    """A Sources note that is really lost still fails: with the note
    paragraph removed from an otherwise clean render, verify_html exits 1
    and names the reader-facing text the model builder produces."""
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(LEGACY, d)
        assert html.count(LEGACY_NOTE) == 1
        gone = _write_mutated(d, html.replace(LEGACY_NOTE, ""))
        rc, text = _verify(gone, LEGACY)
        assert rc == 1
        assert f"bibliography note lost: this run's test log ({FILE_LOG_URL})" \
            in text, text


def test_raw_markdown_sources_line_fails():
    """The gate expects the reader-facing text, never the raw markdown: a
    page that still shows '- [this run's test log](file:///…)' literally
    — the pre-6.2 render, which passed because the raw line was on the
    page — fails, naming the note."""
    with tempfile.TemporaryDirectory() as d:
        html, out = _render(LEGACY, d)
        raw = (f'<p class="rf-ref-note rf-fine">- [this run&#x27;s test log]'
               f'({FILE_LOG_URL})</p>')
        assert raw not in html
        rc, text = _verify(_write_mutated(d, html.replace(LEGACY_NOTE, raw)),
                           LEGACY)
        assert rc == 1
        assert ("bibliography note lost: this run's test log "
                f"({FILE_LOG_URL})") in text, text


def test_code_quoted_marker_is_authored_text():
    """The gate agrees with the render on a marker quoted in code (the
    builder's strip is prose-only): the page shows it as code and
    verify_html passes; with the quoted marker deleted from the page the
    gate fails and names it as lost text. Under a textual strip on both
    sides that deletion was invisible."""
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, "code_marker_report.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write(CODE_MARKER_REPORT)
        html, out = _render(md, d)
        # the Overview line shows through the summary (plain text) and the
        # table cell as code
        assert "Reports once carried [E:0f3a9c2d41b7e586] tags in prose" in html
        assert "<td><code>[E:abc]</code></td>" in html
        assert "[E:def]" not in html
        rc, text = _verify(out, md)
        assert rc == 0, text
        gone = html.replace("<td><code>[E:abc]</code></td>", "<td></td>")
        gone = gone.replace("Reports once carried [E:0f3a9c2d41b7e586] tags",
                            "Reports once carried tags")
        assert gone != html
        rc, text = _verify(_write_mutated(d, gone), md)
        assert rc == 1
        assert ("lost body text: Reports once carried [E:0f3a9c2d41b7e586] "
                "tags in prose [1].") in text, text
        assert "lost table row: | quoted | `[E:abc]` |" in text, text


if __name__ == "__main__":
    test_valid_renders_pass()
    test_old_renderer_fidelity_names_each_loss()
    test_old_renderer_fixture_names_note_loss()
    test_hand_edited_render_names_lost_section_and_entry()
    test_stripped_anchor_fails()
    test_summary_link_url_loss_is_reported()
    test_rf_doc_loss_not_hidden_by_summary_or_kpi_copy()
    test_missing_html_file_exits_1()
    test_entry_year_loss_fails()
    test_entry_nd_year_loss_fails()
    test_entry_url_loss_fails()
    test_entry_author_loss_fails()
    test_removed_bibliography_row_fails()
    test_escaped_text_and_unstated_parts_do_not_false_fail()
    test_masked_year_and_author_losses_still_fail()
    test_entry_url_link_repointed_fails()
    test_swapped_urls_and_misplaced_year_fail()
    test_year_stated_as_2025a_or_in_press_is_required()
    test_stated_date_without_quoted_title_shown_once()
    test_nd_without_quoted_title_keeps_real_title()
    test_pool_loss_names_the_missing_needle()
    test_title_less_entry_shows_author_year_and_url()
    test_two_segment_entry_keeps_publisher_text()
    test_legacy_fixture_renders_and_verifies_clean()
    test_lost_sources_link_note_still_fails()
    test_raw_markdown_sources_line_fails()
    test_code_quoted_marker_is_authored_text()
    print("all 27 verify_html tests ran and passed")
