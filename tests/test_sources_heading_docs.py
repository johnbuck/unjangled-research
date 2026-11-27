#!/usr/bin/env python3
"""Sources-heading doc pins (epic-bibliography-fidelity entry 9,
E3-R4/E3-R5): every live doc and template names `## Sources` as the
heading a new report writes and `## Search Trail` as a discovery
catalog's audit-trail section. The scan fails on any mention of an old
heading name unless it is one of the exact legacy phrasings, with the
marker right beside the name (the README migration note, the
quality-gates legacy note, the format-table cell naming the accepted
legacy name, "the legacy `## Bibliography` heading"). Positive pins: every report
template skeleton carries `## Sources`; the catalog template carries
`## Search Trail`; README and quality-gates each carry the one note.
Read-only, offline. Fails on 9ddc856, whose templates and docs
prescribed the old headings."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

TEMPLATES = os.path.join(ROOT, "references", "report-templates")
REPORT_TEMPLATE = os.path.join(ROOT, "templates", "report_template.md")
README = os.path.join(ROOT, "README.md")
QUALITY_GATES = os.path.join(ROOT, "reference", "quality-gates.md")

# An old name: any `#`-heading spelled Bibliography or Sources Consulted
# (any case, any spacing, so `## BIBLIOGRAPHY` and `##Bibliography` count),
# the capitalised word Bibliography (a section name such as
# "**Bibliography** (CRITICAL)"), or "Sources Consulted" in title case.
# Lower-case "Sources consulted: 12" methodology prose and lower-case
# generic "bibliography" prose stay legal.
OLD_NAME_RE = re.compile(
    r"(?i:#{1,6}[ \t]*(?:bibliography|sources[ \t]+consulted)\b)"
    r"|\bBibliography\b|Sources Consulted")

# The only legal mentions of an old name: the exact legacy phrasings,
# with the marker right beside the name. A marker word elsewhere on the
# line ("Use ## Bibliography; it is accepted") exempts nothing. `\s+` lets
# a phrasing wrap across lines. OB 3.11 adds SKILL.md's one phrase.
LEGACY_PHRASES = [re.compile(p) for p in (
    # "the legacy `## Bibliography` heading"
    r"legacy\s+`## Bibliography`",
    # the quality-gates format-table cell
    r"\(Sources\s+Consulted\s+accepted\)",
    # the README migration note and the quality-gates legacy note
    r"Older\s+reports\s+headed\s+`## Bibliography`,\s+or\s+with\s+a\s+"
    r"`Sources\s+Consulted`\s+section,\s+still\s+(?:work|pass\s+every\s+gate)"
    r"\s+and\s+need\s+no\s+change",
    # SKILL.md's required-section line (OB 3.11)
    r"Bibliography\s+accepted\s+for\s+older\s+reports",
)]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def live_docs():
    """README, SKILL.md (OB 3.11: the first file a new agent reads) plus
    every .md under reference/, references/ and templates/ — the docs
    and templates that tell the agent what to write. archive/,
    benchmarks/ and ATTRIBUTION.md are not live instructions;
    tests/fixtures keep the legacy headings on purpose."""
    paths = [README, os.path.join(ROOT, "SKILL.md")]
    for base in ("reference", "references", "templates"):
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, base)):
            dirnames.sort()
            for name in sorted(filenames):
                if name.endswith(".md"):
                    paths.append(os.path.join(dirpath, name))
    return sorted(set(paths))


def blank_legacy_phrases(text):
    """The text with every exact legacy phrasing blanked out. Newlines
    inside a blanked phrase are kept so line numbers stay true."""
    for phrase in LEGACY_PHRASES:
        text = phrase.sub(
            lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    return text


def offending_lines(paths):
    """(path, lineno, line) for every scanned line that still names an
    old heading once the exact legacy phrasings are blanked out."""
    bad = []
    for path in paths:
        original = read(path).splitlines()
        blanked = blank_legacy_phrases(read(path)).splitlines()
        for i, line in enumerate(blanked, 1):
            if OLD_NAME_RE.search(line):
                bad.append((os.path.relpath(path, ROOT), i,
                            original[i - 1].strip()))
    return bad


def test_no_doc_prescribes_the_old_headings():
    bad = offending_lines(live_docs())
    assert not bad, bad


def test_every_report_template_heads_its_sources_section():
    paths = sorted(
        os.path.join(TEMPLATES, n) for n in os.listdir(TEMPLATES)
        if n.endswith(".md")
    ) + [REPORT_TEMPLATE]
    assert len(paths) == 6, paths
    for path in paths:
        text = read(path)
        assert "## Sources" in text, path
        assert "## Bibliography" not in text, path


def test_catalog_template_uses_search_trail():
    text = read(os.path.join(TEMPLATES, "discovery-catalog.md"))
    assert "## Search Trail" in text
    assert "Sources Consulted" not in text


def test_readme_carries_the_migration_note():
    text = re.sub(r"\s+", " ", read(README))
    assert "## Sources" in text
    assert "## Search Trail" in text
    assert "Older reports headed `## Bibliography`" in text
    assert "still work and need no change" in text


def test_quality_gates_carries_the_legacy_note_once():
    text = read(QUALITY_GATES)
    assert text.count("still pass every gate and need no change") == 1


if __name__ == "__main__":
    test_no_doc_prescribes_the_old_headings()
    test_every_report_template_heads_its_sources_section()
    test_catalog_template_uses_search_trail()
    test_readme_carries_the_migration_note()
    test_quality_gates_carries_the_legacy_note_once()
    print("all 5 sources-heading-docs tests ran and passed")
