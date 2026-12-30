#!/usr/bin/env python3
"""
Themed report renderer: turns a render model (build_render_model.py JSON)
into a self-contained themed HTML page per E2-R1 — header with title,
subtitle, date, and the format's display name as the eyebrow; KPI cards
from key_stats; executive summary; sections in model order; a Perspectives
block per contested facet; a numbered bibliography whose id="ref-N" anchors
the in-text [N] citations link to; footer from the theme's label template.

    python3 render_report.py --model render_model.json [--theme neutral] [--out report.html]
    python3 render_report.py --report report.md [--manifest run_manifest.json] \
        [--format comprehensive-report] [--theme neutral] [--out report.html]

Without --out the report is written beside the input file (E1-R7):
<stem>.html, so --report report.md writes report.html.

A theme that fails to load (missing keys, an asset path escaping its
folder) exits 1 with a single `ERROR: <message>` line on stderr.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import re
import sys
from html import unescape
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from build_render_model import build_model, _summary_candidates, PERSPECTIVES_RE  # noqa: E402
from render_lib import default_out_path, load_json_or_exit, page, page_header, page_footer, esc  # noqa: E402
from theme import load_theme  # noqa: E402

FORMAT_DISPLAY = {
    "comprehensive-report": "Comprehensive Report",
    "research-summary": "Research Summary",
    "comparison": "Comparison",
    "quick-brief": "Quick Brief",
    "discovery-catalog": "Discovery Catalog",
}
FOOTER_SECTION = "Research report"
TOC_MIN_SECTIONS = 5
CITATION_RE = re.compile(r"\[(\d{1,3})\]")
_DIV_RE = re.compile(r"</?div[^>]*>")
_HR_PARA_RE = re.compile(r"<p>\s*(?:-{3,}|\*{3,}|_{3,})\s*</p>")


def _clean_section_html(html):
    """Make an md_to_html fragment renderable inside its own section wrapper:
    drop the wrapper divs (fragment boundaries leave them unbalanced) and
    drop thematic-break paragraphs. Converter-generated anchors, including
    https prose links, are kept as-is instead of collapsing links to their
    text (E2-R3)."""
    html = _DIV_RE.sub("", html)
    html = _HR_PARA_RE.sub("", html)
    return html.strip()


def _link_citations(text, valid_ns):
    """[N] → <a href="#ref-N" class="rf-cite">[N]</a> for every N that has a
    bibliography anchor; unresolvable markers stay plain text."""
    def repl(m):
        n = int(m.group(1))
        if n in valid_ns:
            return f'<a class="rf-cite" href="#ref-{n}">[{n}]</a>'
        return m.group(0)
    return CITATION_RE.sub(repl, text)


def _summary_index(model, fmt):
    for name in _summary_candidates(fmt):
        for i, sec in enumerate(model["sections"]):
            if sec["level"] == 2 and sec["heading"].strip().lower() == name.lower():
                return i
    return None


def _perspectives_group(model):
    """(index of the Perspectives/Debate h2, its h3 children) or (None, [])."""
    sections = model["sections"]
    for i, sec in enumerate(sections):
        if sec["level"] == 2 and PERSPECTIVES_RE.search(sec["heading"]):
            children = []
            j = i + 1
            while j < len(sections) and sections[j]["level"] == 3:
                children.append(j)
                j += 1
            return i, children
    return None, []


def _rendered_facet_headings(facets):
    """Headings of subsections whose html is carried inside the Perspectives
    block; only those are skipped in the normal section flow."""
    headings = set()
    for facet in facets:
        for m in re.finditer(
            r'<h3 class="subsection-title">(.*?)</h3>', facet.get("html") or "", re.S
        ):
            headings.add(unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip().lower())
    return headings


def _kpi_strip(stats, valid_ns):
    cards = []
    for stat in stats:
        ref = stat.get("ref")
        link = ""
        if ref is not None and ref in valid_ns:
            link = f'<a class="rf-cite" href="#ref-{ref}">[{ref}]</a>'
        cards.append(
            f'<div class="rf-kpi"><span class="rf-kpi-label">{esc(stat.get("label") or "")}</span>'
            f'<span class="rf-kpi-num">{esc(stat.get("value") or "")}</span>'
            f'<span class="rf-kpi-note">{link}</span></div>'
        )
    return f'<section class="rf-kpis" aria-label="Key statistics">{"".join(cards)}</section>'


def _toc(entries):
    items = "".join(
        f'<li><a href="#{anchor}"><span class="rf-toc-num">{n:02d}</span>{esc(label)}</a></li>'
        for n, (label, anchor) in enumerate(entries, 1)
    )
    return ('<nav class="rf-toc" aria-label="Contents">'
            f'<p class="rf-toc-title">Contents</p><ol>{items}</ol></nav>')


def _summary_block(heading, paragraphs, valid_ns):
    ps = "".join(
        f'<p>{_link_citations(esc(p), valid_ns)}</p>' for p in paragraphs
    )
    return (f'<section class="rf-summary" aria-label="Executive summary">'
            f'<p class="rf-eyebrow">{esc(heading)}</p>'
            f'<div class="rf-summary-body">{ps}</div></section>')


def _perspectives_block(heading, facets, anchor, valid_ns):
    facet_html = []
    for facet in facets:
        sides = []
        for j, side in enumerate(facet.get("sides") or []):
            cls = "a" if j % 2 == 0 else "b"
            label = side.get("label") or f"Side {j + 1}"
            summary = side.get("summary") or ""
            sides.append(
                f'<div class="rf-persp-side {cls}"><p class="rf-eyebrow">{esc(label)}</p>'
                f'<p class="rf-persp-text">{_link_citations(esc(summary), valid_ns)}</p></div>'
            )
        sub_html = _link_citations(
            _clean_section_html(facet.get("html") or ""), valid_ns)
        panel = (
            f'<article class="rf-persp-facet">'
            f'<h3 class="rf-persp-facet-title">{esc(facet.get("facet") or "Contested facet")}</h3>'
        )
        if sides:
            panel += f'<div class="rf-persp-sides">{"".join(sides)}</div>'
        if sub_html:
            panel += f'<div class="rf-persp-body">{sub_html}</div>'
        facet_html.append(panel + "</article>")
    return (f'<section class="rf-sec rf-persp" id="{anchor}" aria-label="Perspectives">'
            f'<h2 class="section-title">{esc(heading)}</h2>'
            f'<div class="rf-persp-list">{"".join(facet_html)}</div></section>')


def _bib_note(note):
    # rf-fine is page.css's own small muted note style, so a note reads as
    # a note beside the 14px source rows; the hook class stays
    return f'<p class="rf-ref-note rf-fine">{esc(note["text"])}</p>'


# Styles the title note. Passed to page() only when the model has a note,
# so a report without one renders byte-identical to before the note
# existed (it is not in assets/render/page.css, which every page inlines).
# Print-safe properties only: WeasyPrint renders it without warnings.
TITLE_NOTE_CSS = (".rf-title-note{margin:0;padding:10px 14px;"
                  "border-left:3px solid var(--rf-line);font-size:15px;"
                  "color:var(--rf-muted)}")


def _title_note(text):
    """The report's title note as visible body text: escape first, then
    let its **bold** through — authored markup never becomes a tag."""
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc(text))


def _bibliography(sources, notes=()):
    """Numbered source rows as '[N] Author (Year). Title — Publisher.
    URL' — every part the model states, each through esc(), each omitted
    cleanly when missing (no '()', no null/None text, no doubled period:
    an author ending in '.' gets no second one). The URL is visible text
    in rf-ref-url, so a reader of the printed PDF can find every source;
    an https:// URL makes it and the rf-ref-link title live links, any
    other scheme stays plain text. A row with a URL and no title shows
    the URL once.
    The section is headed Sources (E3-R8) whatever the report's own
    heading said, while the refs/ref-N anchor names stay. The model's
    unnumbered bib_notes sit after the rows that preceded them in the
    report (no number, no ref-N id, so a note is never a citation
    target)."""
    by_pos = {}
    for note in notes:
        by_pos.setdefault(note.get("after", 0), []).append(_bib_note(note))
    rows = list(by_pos.pop(0, []))
    for i, src in enumerate(sources, 1):
        n = src["n"]
        authors = src.get("authors")
        year = src.get("year")
        head_spans = []
        if authors:
            head_spans.append(f'<span class="rf-ref-authors">{esc(authors)}</span>')
        if year:
            head_spans.append(f'<span class="rf-ref-year">({esc(year)})</span>')
        prefix = ""
        if head_spans:
            head = " ".join(p for p in (authors, f"({year})" if year else "") if p)
            prefix = " ".join(head_spans) + ("" if head.endswith(".") else ".") + " "
        src_url = src.get("url") or ""
        publisher = src.get("publisher")
        # only an https:// URL is ever a live link (md_to_html's prose-link
        # rule): an http:, javascript: or other target from a hand-made
        # model stays visible text, never an href
        live = src_url[:8].lower() == "https://"
        # a URL-only row shows its URL once, in the rf-ref-url slot,
        # instead of repeating it as the title
        title_raw = src.get("title") or ("" if src_url else f"Source {n}")
        if not title_raw:
            link = ""
        elif live:
            link = (f'<a class="rf-ref-link" href="{esc(src_url)}">'
                    f'{esc(title_raw)}</a>')
        else:
            link = f'<span class="rf-ref-title">{esc(title_raw)}</span>'
        if publisher and link:
            pub = f' <span class="rf-ref-pub">— {esc(publisher)}</span>'
        elif publisher:  # no title: the publisher opens the row, no dash
            pub = f'<span class="rf-ref-pub">{esc(publisher)}</span>'
        else:
            pub = ""
        url = ""
        note = src.get("note")
        if note:
            # a forum source's label and provenance line, where the entry
            # states them: after the subreddit and date, before the link
            sep = "" if (publisher or title_raw).endswith(".") else "."
            pub += f'{sep} <span class="rf-ref-note rf-fine">{esc(note)}</span>'
        if src_url:
            # the period that closes the entry lands with the URL — one
            # only: the title or publisher it follows may keep its own
            # ('…vol. 2.', 'Foo Inc.'), like the head's own guard
            tail = note or publisher or title_raw
            sep = (("" if tail.endswith(".") else ".") + " ") if tail else ""
            url_text = esc(src_url)
            url = (f'{sep}<a class="rf-ref-url" href="{url_text}">{url_text}</a>'
                   if live else f'{sep}<span class="rf-ref-url">{url_text}</span>')
        rows.append(
            f'<div class="rf-ref" id="ref-{n}"><span class="rf-ref-num">[{n}]</span>'
            f'<span class="rf-ref-body">{prefix}{link}{pub}{url}</span></div>'
        )
        rows.extend(by_pos.pop(i, []))
    for pos in sorted(by_pos):
        rows.extend(by_pos[pos])
    return ('<section class="rf-bib" id="refs" aria-label="Sources">'
            '<h2 class="section-title">Sources</h2>'
            f'<div class="rf-refs">{"".join(rows)}</div></section>')


def render_report(model, theme="neutral"):
    """Compose the themed report page from a render model dict."""
    sections = model.get("sections") or []
    sources = model.get("sources") or []
    valid_ns = {src["n"] for src in sources}
    fmt = model.get("format") or "comprehensive-report"
    display = FORMAT_DISPLAY.get(fmt, fmt.replace("-", " ").title())
    title = model.get("title") or "Untitled report"
    subtitle = model.get("subtitle")
    date = model.get("date")

    summary_idx = _summary_index(model, fmt)
    summary_paras = [p for p in (model.get("executive_summary") or []) if p.strip()]
    persp_idx, persp_children = _perspectives_group(model)
    facets = model.get("contested_facets") or []
    # the Perspectives block replaces the original section only when at
    # least one facet matched a subsection (sides or html); otherwise the
    # section renders as normal body so no content is dropped
    matched_any = any(f.get("html") or f.get("sides") for f in facets)
    use_persp_block = bool(facets) and persp_idx is not None and matched_any
    skipped = {summary_idx} if (summary_idx is not None and summary_paras) else set()
    if use_persp_block:
        in_block = _rendered_facet_headings(facets)
        for j in persp_children:
            if sections[j]["heading"].strip().lower() in in_block:
                skipped.add(j)

    h2_indexes = [i for i, sec in enumerate(sections) if sec["level"] == 2]

    parts = [page_header(display, title, sub=subtitle, meta=date, theme=theme)]

    if model.get("title_note"):
        parts.append(f'<p class="rf-title-note">{_title_note(model["title_note"])}</p>')

    if model.get("key_stats"):
        parts.append(_kpi_strip(model["key_stats"], valid_ns))

    toc_entries = [
        (sections[i]["heading"], f"sec-{i}")
        for i in h2_indexes if i not in skipped
    ]
    bib_notes = model.get("bib_notes") or []
    if sources or bib_notes:
        toc_entries.append(("Sources", "refs"))
    if len(h2_indexes) >= TOC_MIN_SECTIONS:
        parts.append(_toc(toc_entries))

    if summary_idx is not None and summary_paras:
        parts.append(_summary_block(sections[summary_idx]["heading"], summary_paras, valid_ns))

    doc = []
    for i, sec in enumerate(sections):
        if use_persp_block and i == persp_idx:
            doc.append(_perspectives_block(
                sections[persp_idx]["heading"], facets, f"sec-{persp_idx}", valid_ns))
            continue
        if i in skipped:
            continue
        html = _clean_section_html(sec.get("html") or "")
        if sec["level"] == 2:
            if html:
                html = html.replace(
                    '<h2 class="section-title">',
                    f'<h2 class="section-title" id="sec-{i}">', 1)
                html = _link_citations(html, valid_ns)
            else:
                html = (f'<h2 class="section-title" id="sec-{i}">{esc(sec["heading"])}</h2>')
        else:
            if not html:
                html = f'<h3 class="subsection-title">{esc(sec["heading"])}</h3>'
            else:
                html = _link_citations(html, valid_ns)
        doc.append(f'<section class="rf-sec rf-l{sec["level"]}">{html}</section>')
    parts.append(f'<div class="rf-doc">{"".join(doc)}</div>')

    if sources or bib_notes:
        parts.append(_bibliography(sources, bib_notes))

    parts.append(page_footer(theme=theme, title=title, section=FOOTER_SECTION,
                             right=date or ""))
    body = f'<div class="rf-report">{"".join(parts)}</div>'
    if model.get("title_note"):
        return page(title, body, extra_css=TITLE_NOTE_CSS, theme=theme)
    return page(title, body, theme=theme)


def main():
    ap = argparse.ArgumentParser(
        description="Render a themed HTML report for unjangled-research "
                    "from a render model",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 render_report.py --model render_model.json --out report.html
  python3 render_report.py --report report.md --manifest run_manifest.json --out report.html
  python3 render_report.py --report report.md --theme themes/neutral --out report.html

Exit codes:
  0  HTML report written
  1  input or render error (bad theme, missing or unreadable files,
     invalid JSON, or a manifest or model that is not UTF-8 text or
     not a JSON object)
  2  command-line usage error (argparse convention)
        """,
    )
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--model", help="render model JSON (from build_render_model.py)")
    src.add_argument("--report", "-r", help="report markdown; the model is built in-process")
    ap.add_argument("--manifest", "-m", default=None, help="run_manifest.json for --report")
    ap.add_argument("--format", "-f", default=None,
                    choices=sorted(FORMAT_DISPLAY.keys()),
                    help="report format; default: manifest value, else inferred")
    ap.add_argument("--theme", default="neutral", metavar="NAME_OR_PATH",
                    help="theme name under themes/ or a theme folder path (default: neutral)")
    ap.add_argument("--out", "-o", default=None,
                    help="write the HTML report here (default: beside the input, <stem>.html)")
    args = ap.parse_args()

    # a bad theme (missing keys, an asset path escaping its folder) fails
    # with one clean ERROR line before anything renders
    try:
        load_theme(args.theme)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.model:
        if args.manifest or args.format:
            ap.error("--manifest/--format apply to --report, not --model")
        model = load_json_or_exit(
            args.model, "render_report",
            "re-create it with build_render_model, then run "
            "render_report again",
            object_label="render model")
        missing = [k for k in ("title", "sections", "sources") if k not in model]
        if missing:
            print(f"ERROR: render model is missing {', '.join(missing)}: {args.model}",
                  file=sys.stderr)
            sys.exit(1)
    else:
        report_path = Path(args.report)
        if not report_path.exists():
            print(f"ERROR: report not found: {report_path}", file=sys.stderr)
            sys.exit(1)
        manifest = None
        if args.manifest:
            manifest = load_json_or_exit(
                args.manifest, "render_report",
                "re-create the run with init-run --force, then run "
                "render_report again",
                object_label="run manifest")
        model = build_model(report_path.read_text(encoding="utf-8"), manifest, args.format)

    html = render_report(model, theme=args.theme)
    try:
        out = Path(args.out) if args.out is not None else default_out_path(
            args.model or args.report, ".html")
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
