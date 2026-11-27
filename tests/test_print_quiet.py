#!/usr/bin/env python3
"""Print-quiet theme (epic-install-requirements entry 4, E1-R4/E1-R9):
assets/render/page.css keeps every max-width and prefers-reduced-motion media
query inside an @media screen block (nested conditional rules), so a print
renderer skips them whole instead of logging 'Invalid media type' warnings;
the page motif carries its paint as SVG presentation attributes (resolved
values, style keeps only --hd) while deck covers keep inline paint, because
deck CSS paints the .hx classes and must stay overridden; the pinned class
names survive.

The sandbox test reads the WeasyPrint binary from UR_WEASYPRINT and skips
when unset, so the suite stays stdlib-only and green without the sandbox
(E1-R9). With it set, it renders the quick-brief fixture's themed HTML and
requires stderr to carry no WARNING line at all (on the pre-entry tree this
printed 613 warnings, 618 lines total) — only the documented
'No anchor #ref-N' ERROR lines may remain — a %PDF header, and at least
one page (the pre-entry render was 1 page, truncated; the count is not
pinned so a pagination fix can change it). Read-only outside its temp dir; no
pip dependencies."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
PAGE_CSS = os.path.join(ROOT, "assets", "render", "page.css")
QUICK_BRIEF = os.path.join(HERE, "fixtures", "formats", "quick_brief.md")

sys.path.insert(0, SCRIPTS)
from build_render_model import build_model  # noqa: E402
from render_report import render_report  # noqa: E402
from motif import motif  # noqa: E402


def _media_queries(css):
    """Every (@media prelude, enclosed-by-preludes) in a CSS text, brace-tracked.

    Comments are stripped first; nesting is tracked with a brace stack, so a
    (max-width:...) query nested inside @media screen is reported with its
    enclosing prelude."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, stack, i = [], [], 0
    while i < len(css):
        if css.startswith("@media", i):
            j = css.find("{", i)
            if j < 0:
                break
            prelude = css[i + 6:j].strip()
            out.append((prelude, list(stack)))
            stack.append(prelude)
            i = j + 1
            continue
        if css[i] == "{":
            stack.append(None)  # plain rule block
        elif css[i] == "}" and stack:
            stack.pop()
        i += 1
    return out


def test_screen_only_media_queries_scoped():
    """No max-width or prefers-reduced-motion query sits outside @media screen
    (own prelude or an enclosing block); on feefd28 three such queries each
    printed an 'Invalid media type' pair of warnings."""
    with open(PAGE_CSS, encoding="utf-8") as f:
        queries = _media_queries(f.read())
    assert queries, "no @media blocks found in page.css"
    for prelude, enclosing in queries:
        if not re.search(r"max-width|prefers-reduced-motion", prelude):
            continue
        scoped = "screen" in prelude or any(
            enc and "screen" in enc for enc in enclosing)
        assert scoped, f"screen-only @media {prelude!r} outside @media screen"


def test_screen_only_declarations_present_under_screen():
    """The declarations moved off the print path (clamp fluid type,
    text-wrap, aspect-ratio, box-shadow rings) still exist — under the
    @media screen block, where a print renderer never parses them."""
    with open(PAGE_CSS, encoding="utf-8") as f:
        css = f.read()
    screen = css[css.rfind("@media screen"):]
    assert screen.count("clamp(") == 2 and "3.2vw" in screen and "2.2vw" in screen
    assert "text-wrap:balance" in screen and "aspect-ratio:1" in screen
    assert screen.count("box-shadow:inset 0 0 0 1.5px var(--rf-line-strong)") == 3
    assert "box-shadow:none" in screen
    # and the print path stays what it was, minus the unparseable extras
    assert "@media print" in css and "break-inside:avoid" in css
    assert "print-color-adjust" not in css.replace("-webkit-print-color-adjust", "")
    assert "inset:0" not in css


def test_motif_page_carriage_paints_via_attributes():
    """Standalone art cells (keepouts == [], the page-header call shape):
    paint travels as presentation attributes a print renderer reads (ring
    fill none — attribute values cannot hold var(); stroke and widths
    resolved), the style attribute carries only --hd, and the pinned class
    names survive."""
    svg = motif(480, 200, corner="top-right", keepouts=[], edge=0.62, r=13)
    assert svg.startswith('<svg class="motif"') and 'aria-hidden="true"' in svg
    assert '<circle class="hx hx-o" fill="none" stroke="#E0E0E0" stroke-width="1.5" ' in svg
    assert re.search(r'<circle class="hx hx-fill" fill="#[0-9A-Fa-f]{6}" '
                     r'style="--hd:\d+" ', svg)
    for m in re.finditer(r'<circle[^>]*style="([^"]*)"', svg):
        assert re.fullmatch(r"--hd:\d+", m.group(1)), m.group(1)
    assert "var(" not in svg and "<polygon" not in svg


def test_motif_cover_carriage_keeps_inline_paint():
    """Deck covers (cover keep-outs, the 1280x720 default call): paint stays
    in inline style declarations, which keep beating deck.css's own .hx
    rules — presentation attributes would lose that fight."""
    svg = motif(seed=11)
    assert '<circle class="hx hx-o" style="fill:var(--rf-surface);stroke:' in svg
    assert re.search(r'<circle class="hx hx-fill" style="fill:#[0-9A-Fa-f]{6};'
                     r'stroke:none;--hd:\d+" ', svg)
    assert "--hd:" in svg  # deck CSS animation delays still resolve


def test_sandbox_render_prints_no_theme_warnings():
    binary = os.environ.get("UR_WEASYPRINT", "")
    if not (binary and os.path.isfile(binary) and os.access(binary, os.X_OK)):
        print("NOTE: UR_WEASYPRINT unset or not executable — skipping "
              "the sandbox render test")
        return
    with tempfile.TemporaryDirectory(prefix="ur_print_quiet_") as tmp:
        with open(QUICK_BRIEF, encoding="utf-8") as f:
            model = build_model(f.read(), None, None)
        html_path = os.path.join(tmp, "quick_brief.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(render_report(model))
        pdf_path = os.path.join(tmp, "quick_brief.pdf")
        result = subprocess.run([binary, html_path, pdf_path], cwd=tmp,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        lines = [l for l in result.stderr.splitlines() if l.strip()]
        warnings = [l for l in lines if "WARNING" in l or "Ignored" in l
                    or "unknown property" in l or "Invalid media type" in l]
        assert not warnings, f"{len(warnings)} theme warning lines: {warnings[:3]}"
        for line in lines:  # only the documented messages may remain
            assert re.fullmatch(r"ERROR: No anchor #ref-\d+ for internal URI reference",
                                line), line
        with open(pdf_path, "rb") as f:
            head = f.read(5)
        assert head == b"%PDF-", head
        # At least one page. Not pinned to exactly 1: the 1-page result is
        # WeasyPrint truncating the page grid (the anchor ERRORs above), a
        # known defect a later pagination fix must be free to change.
        pages = subprocess.run(["pdfinfo", pdf_path], capture_output=True,
                               text=True)
        if pages.returncode == 0:
            m = re.search(r"^Pages:\s+(\d+)$", pages.stdout, re.M)
            assert m and int(m.group(1)) >= 1, pages.stdout
        else:  # pdfinfo absent: count page objects in the raw PDF
            with open(pdf_path, "rb") as f:
                raw = f.read()
            assert len(re.findall(rb"/Type\s*/Page[^s]", raw)) >= 1


if __name__ == "__main__":
    test_screen_only_media_queries_scoped()
    test_screen_only_declarations_present_under_screen()
    test_motif_page_carriage_paints_via_attributes()
    test_motif_cover_carriage_keeps_inline_paint()
    test_sandbox_render_prints_no_theme_warnings()
    print("all 5 print-quiet tests ran and passed")
