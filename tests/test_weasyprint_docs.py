#!/usr/bin/env python3
"""WeasyPrint install-route docs (epic-install-requirements entry 3,
E1-R3/E1-R9): the two WeasyPrint docs give the E1-R3 install route (uv
tool or pipx first, the distro package second, Pango named with its
link); no doc under reference/ (recursive) or SKILL.md says
`pip install weasyprint` or uses `import weasyprint` as the availability
check; the agent checks `command -v weasyprint` before a PDF render
(SKILL.md) and for the intake menu (reference/intake.md), whose PDF
option stays visible with the "not available here — install with
`uv tool install weasyprint`" note; one open-PDF rule, identical in
SKILL.md and html-generation.md, with "Open the PDF" gone; and the
themed render's warning wall is documented as expected.

The sandbox render test reads the WeasyPrint binary from UR_WEASYPRINT
and skips when unset, so the suite stays stdlib-only and green without
the sandbox (E1-R9). With it set, the test renders the quick-brief
fixture to themed HTML, converts it to a PDF (non-empty, %PDF header) in
a temp dir, and checks nothing was written inside the skill directory.
Read-only outside its temp dir; no pip dependencies."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
SKILL = os.path.join(ROOT, "SKILL.md")
REFERENCE = os.path.join(ROOT, "reference")
HTML_GEN = os.path.join(REFERENCE, "html-generation.md")
WGP = os.path.join(REFERENCE, "weasyprint_guidelines.md")
INTAKE = os.path.join(REFERENCE, "intake.md")
QUICK_BRIEF = os.path.join(HERE, "fixtures", "formats", "quick_brief.md")
PANGO_LINK = "https://doc.courtbouillon.org/weasyprint/stable/first_steps.html"
OPEN_PDF_RULE = "Report the PDF path to the user; do not launch a viewer."
NOT_AVAILABLE_NOTE = ("not available here — install with "
                      "`uv tool install weasyprint`")

sys.path.insert(0, SCRIPTS)
from build_render_model import build_model  # noqa: E402
from render_report import render_report  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def squash(text):
    return re.sub(r"\s+", " ", text)


def reference_docs():
    """SKILL.md plus every .md under reference/, recursive."""
    paths = [SKILL]
    for dirpath, dirnames, filenames in os.walk(REFERENCE):
        dirnames.sort()
        for name in sorted(filenames):
            if name.endswith(".md"):
                paths.append(os.path.join(dirpath, name))
    return paths


def skill_files():
    """The set of files under the skill directory (no __pycache__), so
    the render test can prove it writes nothing there."""
    found = set()
    for dirpath, dirnames, filenames in os.walk(ROOT):
        if "__pycache__" in dirpath.split(os.sep):
            continue
        for name in filenames:
            found.add(os.path.relpath(os.path.join(dirpath, name), ROOT))
    return found


def test_install_route_in_both_weasyprint_docs():
    for path in (HTML_GEN, WGP):
        text = squash(read(path))
        # uv tool / pipx first, the distro package second
        assert "uv tool install weasyprint" in text, path
        assert "pipx install weasyprint" in text, path
        assert text.index("uv tool install weasyprint") < text.index(
            "pacman -S python-weasyprint"), path
        for token in ("pacman -S python-weasyprint",
                      "apt install weasyprint",
                      "brew install weasyprint"):
            assert token in text, (path, token)
        # Pango named, with the link
        assert "Pango" in text, path
        assert PANGO_LINK in text, path


def test_no_pip_install_route_or_import_check():
    for path in reference_docs():
        text = read(path)
        assert "pip install weasyprint" not in text, path
        assert "import weasyprint" not in text, path


def test_command_v_check_in_skill_and_intake():
    for path in (SKILL, INTAKE):
        assert "command -v weasyprint" in read(path), path


def test_missing_tool_message_in_skill_and_html_gen():
    """Matrix row: WeasyPrint missing at the PDF step — the user is told
    the HTML report is the deliverable and the run continues."""
    for path in (SKILL, HTML_GEN):
        text = squash(read(path))
        assert "HTML report is the deliverable" in text, path
        assert "run continues" in text, path


def test_one_open_pdf_rule_and_open_the_pdf_gone():
    for path in (SKILL, HTML_GEN):
        text = read(path)
        assert OPEN_PDF_RULE in text, path
        assert "Open the PDF" not in text, path


def test_expected_warnings_documented():
    text = squash(read(HTML_GEN))
    assert "warnings are expected" in text
    assert "PDF is still fine" in text


def test_error_paragraph_matches_the_paginating_theme():
    """Refactor sweep (entry 1.9), from entry 1.10's build record: the theme
    paginates, so the old one-page-truncation description is gone; any
    ERROR line still means an incomplete PDF whose complete deliverable is
    the HTML report, and -q stays forbidden."""
    text = squash(read(HTML_GEN))
    assert "runs to many pages" in text, "pagination is the documented norm"
    assert "should no longer appear on any render" in text
    assert "the PDF is incomplete" in text
    assert "HTML report as the complete deliverable" in text
    assert "no `-q`" in text or "no -q" in text
    assert "one page and dropped" not in text, (
        "the pre-1.10 truncation description must not come back")
    assert "little more than the title block" not in text


def test_intake_pdf_option_stays_visible_with_note():
    intake = read(INTAKE)
    assert NOT_AVAILABLE_NOTE in intake
    assert re.search(r"(?m)^   - PDF — ", intake), "PDF menu line gone"


def test_sandbox_renders_quick_brief_fixture_to_pdf():
    binary = os.environ.get("UR_WEASYPRINT", "")
    if not (binary and os.path.isfile(binary) and os.access(binary, os.X_OK)):
        print("NOTE: UR_WEASYPRINT unset or not executable — skipping "
              "the sandbox render test")
        return
    before = skill_files()
    with tempfile.TemporaryDirectory(prefix="ur_weasyprint_") as tmp:
        with open(QUICK_BRIEF, encoding="utf-8") as f:
            model = build_model(f.read(), None, None)
        html_path = os.path.join(tmp, "quick_brief.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(render_report(model))
        pdf_path = os.path.join(tmp, "quick_brief.pdf")
        result = subprocess.run([binary, html_path, pdf_path], cwd=tmp,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        with open(pdf_path, "rb") as f:
            head = f.read(5)
        assert head == b"%PDF-", head
        assert os.path.getsize(pdf_path) > 0
    assert not (skill_files() - before), skill_files() - before


if __name__ == "__main__":
    test_install_route_in_both_weasyprint_docs()
    test_no_pip_install_route_or_import_check()
    test_command_v_check_in_skill_and_intake()
    test_missing_tool_message_in_skill_and_html_gen()
    test_one_open_pdf_rule_and_open_the_pdf_gone()
    test_expected_warnings_documented()
    test_error_paragraph_matches_the_paginating_theme()
    test_intake_pdf_option_stays_visible_with_note()
    test_sandbox_renders_quick_brief_fixture_to_pdf()
    print("all 9 weasyprint-docs tests ran and passed")
