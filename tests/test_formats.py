"""Format-aware verification: each template's fixture passes its own
format's validation, readability gate, HTML conversion, and claim
extraction — and fails comprehensive-format validation (proving the
validator actually distinguishes formats)."""
import subprocess
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "formats")

CASES = [
    ("quick_brief.md", "quick-brief"),
    ("comparison.md", "comparison"),
    ("research_summary.md", "research-summary"),
    ("discovery_catalog.md", "discovery-catalog"),
    # E3-R5 (entry 3.2): the legacy 'Sources Consulted' twin — same body,
    # legacy audit-trail heading, still passing its format.
    ("discovery_catalog_legacy.md", "discovery-catalog"),
]


def run_validator(fixture, fmt):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "..", "scripts", "validate_report.py"),
         "--report", os.path.join(FIXTURES, fixture), "--format", fmt],
        capture_output=True, text=True,
    )
    return r.returncode == 0


def run_validator_file(path, fmt):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "..", "scripts", "validate_report.py"),
         "--report", path, "--format", fmt],
        capture_output=True, text=True,
    )
    return r.returncode == 0


def test_each_fixture_passes_own_format():
    for fixture, fmt in CASES:
        assert run_validator(fixture, fmt), f"{fixture} must pass as {fmt}"


def test_each_fixture_fails_comprehensive_default():
    for fixture, fmt in CASES:
        assert not run_validator(fixture, "comprehensive-report"), (
            f"{fixture} must FAIL comprehensive validation — otherwise the "
            f"format-awareness is not discriminating"
        )


def test_readability_gate_passes_each_format():
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    from readability_check import measure, evaluate
    for fixture, fmt in CASES:
        m = measure(open(os.path.join(FIXTURES, fixture)).read())
        fails, warns, advisories = evaluate(m)
        assert not fails, f"{fixture}: {fails}"


def test_html_conversion_each_format():
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    from md_to_html import convert_markdown_to_html
    markers = {
        "quick_brief.md": "Key Points",
        "comparison.md": "Overview",
        "research_summary.md": "Executive Summary",
        "discovery_catalog.md": "Selection Criteria",
        "discovery_catalog_legacy.md": "Selection Criteria",
    }
    for fixture, fmt in CASES:
        text = open(os.path.join(FIXTURES, fixture)).read()
        content_html, bib_html = convert_markdown_to_html(text)
        assert markers[fixture] in content_html, fixture
        assert "[1]" in bib_html or "Bibliography" in bib_html, fixture


def test_claims_exclude_bibliography_each_format():
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    from extract_claims import extract_sentences
    for fixture, fmt in CASES:
        text = open(os.path.join(FIXTURES, fixture)).read()
        sents = extract_sentences(text)
        assert not any(s.startswith("[") for s in sents), fixture
        assert not any("Journal" in s and "(202" in s for s in sents), fixture


def test_list_marker_bibliography_accepted():
    """Repair-loop finding from a live run: '- [1] ...' entries must validate, not
    just bare '[1] ...' lines."""
    import tempfile
    body = open(os.path.join(FIXTURES, "quick_brief.md")).read()
    bib = "\n".join(
        f"- [{n}] Author. (2024). Title {n}. Journal."
        for n in (1, 2, 3)
    )
    text = body.split("## Bibliography")[0] + "## Bibliography\n" + bib + "\n"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        assert run_validator_file(path, "quick-brief"), "list-marker bib must pass"
    finally:
        os.unlink(path)


def test_search_trail_rename_and_legacy_twin():
    """E3-R5: the discovery-catalog fixture's audit-trail heading is
    '## Search Trail', the legacy twin keeps '## Sources Consulted', and
    both pass their format. Fails on 418e47c: the fixture still had the
    legacy heading and the twin did not exist."""
    new = open(os.path.join(FIXTURES, "discovery_catalog.md")).read()
    old = open(os.path.join(FIXTURES, "discovery_catalog_legacy.md")).read()
    assert "## Search Trail" in new and "## Sources Consulted" not in new
    assert "## Sources Consulted" in old and "## Search Trail" not in old
    assert run_validator("discovery_catalog.md", "discovery-catalog")
    assert run_validator("discovery_catalog_legacy.md", "discovery-catalog")


def test_both_catalogs_infer_discovery_catalog():
    """E3-R5 (ticket verify): build_render_model infers discovery-catalog
    for the Search Trail fixture and its legacy twin, through the pipe
    entry in FORMATS.required — with no edit to build_render_model.py."""
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    from build_render_model import build_model
    for name in ("discovery_catalog.md", "discovery_catalog_legacy.md"):
        model = build_model(open(os.path.join(FIXTURES, name)).read(), None, None)
        assert model["format"] == "discovery-catalog", name


TEMPLATES = os.path.join(HERE, "..", "references", "report-templates")
TEMPLATE_FORMATS = [
    ("quick-brief.md", "quick-brief"),
    ("comparison.md", "comparison"),
    ("research-summary.md", "research-summary"),
    ("discovery-catalog.md", "discovery-catalog"),
    ("comprehensive-report.md", "comprehensive-report"),
]


def template_skeleton(path):
    """The content of a template's ```markdown skeleton block: the text a
    report following the template starts from. The template file itself
    is guidance plus that fenced example, and a fenced heading never
    counts as a section (OB 4.5), so the section gate reads the skeleton
    alone."""
    lines = open(path, encoding="utf-8").read().splitlines()
    start = lines.index("```markdown") + 1
    end = lines.index("```", start)
    return "\n".join(lines[start:end]) + "\n"


def missing_sections(path, fmt):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "..", "scripts", "validate_report.py"),
         "--report", path, "--format", fmt],
        capture_output=True, text=True,
    )
    return [l for l in (r.stdout + r.stderr).splitlines() if "Missing sections" in l]


def test_templates_carry_their_format_sections():
    """A report that follows a template's headings must not fail its own
    format's section gate (other checks fail on an unfilled skeleton).
    Each references/report-templates/ file presents its skeleton inside
    one ```markdown fence, so the gate runs on the extracted skeleton
    (OB 4.5: a fenced heading satisfies no section check);
    templates/report_template.md is an unfenced report and runs as is."""
    import tempfile
    for template, fmt in TEMPLATE_FORMATS:
        skeleton = template_skeleton(os.path.join(TEMPLATES, template))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, template)
            with open(path, "w", encoding="utf-8") as f:
                f.write(skeleton)
            missing = missing_sections(path, fmt)
        assert not missing, (template, missing)
    default = os.path.join(HERE, "..", "templates", "report_template.md")
    assert not missing_sections(default, "comprehensive-report")


if __name__ == "__main__":
    test_each_fixture_passes_own_format()
    test_each_fixture_fails_comprehensive_default()
    test_readability_gate_passes_each_format()
    test_html_conversion_each_format()
    test_claims_exclude_bibliography_each_format()
    test_list_marker_bibliography_accepted()
    test_search_trail_rename_and_legacy_twin()
    test_both_catalogs_infer_discovery_catalog()
    test_templates_carry_their_format_sections()
    print("all 9 format tests ran and passed")
