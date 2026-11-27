"""Render model builder: every fixture yields a schema-valid model whose
key_stats are verbatim report numbers, the bibliography stays out of
sections, and a contested manifest yields facets with two sides each."""
import json
import os
import re
import string
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

from build_render_model import (  # noqa: E402
    CONNECTOR_WORDS,
    _stat_label,
    build_model,
    build_bibliography,
    build_sources,
    parse_report,
    sentences,
    strip_md,
)

from schema_validator import schema_errors  # noqa: E402
from bibliography import split_bibliography  # noqa: E402

FORMATS_DIR = os.path.join(HERE, "fixtures", "formats")
CONTESTED_DIR = os.path.join(HERE, "fixtures", "contested")
RENDER_DIR = os.path.join(HERE, "fixtures", "render")
SCHEMA_PATH = os.path.join(HERE, "..", "schemas", "render_model.schema.json")

CASES = [
    (os.path.join(FORMATS_DIR, "quick_brief.md"), "quick-brief"),
    (os.path.join(FORMATS_DIR, "comparison.md"), "comparison"),
    (os.path.join(FORMATS_DIR, "research_summary.md"), "research-summary"),
    (os.path.join(FORMATS_DIR, "discovery_catalog.md"), "discovery-catalog"),
    (os.path.join(HERE, "fixtures", "valid_report.md"), "comprehensive-report"),
    # E3-R2 (entry 3.1): a '## Sources' report infers its format through
    # the renamed FORMATS condition like any other fixture.
    (os.path.join(HERE, "fixtures", "sources_heading",
                  "quick_brief_sources.md"), "quick-brief"),
]

MODEL_KEYS = [
    "title", "subtitle", "date", "format", "executive_summary", "key_stats",
    "sections", "findings", "contested_facets", "sources",
]


def validate_model(model):
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    return schema_errors(schema, model)


def build(path, manifest=None, fmt=None):
    with open(path, encoding="utf-8") as f:
        return build_model(f.read(), manifest, fmt)


def test_model_builds_for_every_fixture():
    for path, fmt in CASES:
        model = build(path)
        assert sorted(model.keys()) == sorted(MODEL_KEYS), path
        assert model["title"], path
        assert model["format"] == fmt, (path, model["format"], fmt)
        assert model["sources"], path


def test_format_precedence():
    path = os.path.join(FORMATS_DIR, "research_summary.md")
    with open(os.path.join(RENDER_DIR, "manifest_format.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    assert build(path)["format"] == "research-summary"
    assert build(path, manifest)["format"] == "research-summary"
    assert build(path, manifest, fmt="quick-brief")["format"] == "quick-brief"
    assert build(path, fmt="comparison")["format"] == "comparison"


def test_sources_heading_infers_and_parses():
    """E3-R2 (entry 3.1): a '## Sources' quick brief infers quick-brief
    through the renamed FORMATS condition, its three entries parse; the
    '## References' twin — no accepted heading — still falls through to
    the comprehensive default, exactly as before the rename."""
    src = os.path.join(HERE, "fixtures", "sources_heading",
                       "quick_brief_sources.md")
    model = build(src)
    assert model["format"] == "quick-brief"
    assert len(model["sources"]) == 3
    assert all(s.get("url", "").startswith("https://") for s in model["sources"])
    twin = build(os.path.join(HERE, "fixtures", "sources_heading",
                              "quick_brief_references.md"))
    assert twin["format"] == "comprehensive-report"


def test_sources_consulted_is_not_the_bibliography():
    """E3-R2 guard pin: a '## Sources Consulted' section (discovery-
    catalog's legacy audit-trail body section) never satisfies the
    bibliography requirement, so a catalog-shaped report with no
    bibliography still infers the comprehensive default."""
    text = (
        "# Catalog\n\n## Summary\n\nProse [1].\n\n"
        "## Selection Criteria\n\nCriteria.\n\n"
        "## Comparison Matrix\n\nMatrix.\n\n"
        "## Project Dossiers\n\nDossiers.\n\n"
        "## Sources Consulted\n\nEnumerated lists [1].\n"
    )
    model = build_model(text)
    assert model["format"] == "comprehensive-report"


def test_bibliography_named_body_section_does_not_satisfy_inference():
    """E3-R2 (entry 3.1): only a real bibliography section satisfies the
    'Sources' requirement — a body heading that merely contains the word
    ('## Annotated Bibliography' is not an accepted heading; E1-R1's
    exact-match rule) does not, so the report falls to the comprehensive
    default. At 9ddc856 the heading regex satisfied the 'Bibliography'
    entry and this report inferred quick-brief."""
    text = (
        "# T\n\n## Summary\n\nProse.\n\n## Key Points\n\n- One.\n\n"
        "## Action Items\n\n- Do it.\n\n"
        "## Annotated Bibliography\n\nNotes about sources, no entries.\n"
    )
    model = build_model(text)
    assert model["format"] == "comprehensive-report"
    assert [s["heading"] for s in model["sections"]] == \
        ["Summary", "Key Points", "Action Items", "Annotated Bibliography"]


def test_date_from_manifest():
    path = os.path.join(FORMATS_DIR, "research_summary.md")
    with open(os.path.join(RENDER_DIR, "manifest_format.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    assert build(path)["date"] is None
    assert build(path, manifest)["date"] == "2026-10-02"


def test_each_model_passes_schema():
    for path, fmt in CASES:
        model = build(path)
        errors = validate_model(model)
        assert not errors, (path, errors)


def test_key_stats_verbatim_and_bounded():
    for path, fmt in CASES:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        model = build(path)
        assert len(model["key_stats"]) <= 6, path
        for stat in model["key_stats"]:
            assert stat["value"] in text, (path, stat)
            assert stat["label"], (path, stat)
            assert len(stat["label"].split()) >= 3, (path, stat)
            assert stat["ref"] is None or (
                f"[{stat['ref']}]" in text), (path, stat)


def test_stat_label_handles_quote_opened_before_value():
    sent = (
        'Google\'s launch post announced "a new, open protocol called '
        'Agent2Agent (A2A), with support and contributions from more than '
        '50 technology partners" in April 2025'
    )
    label = _stat_label(sent, "50 technology partners")
    assert label, "a2a-shaped sentence must yield a label"
    words = label.split()
    assert len(words) >= 3, label
    assert label.count('"') % 2 == 0, f"unbalanced quotes: {label!r}"
    assert label.count("(") == label.count(")"), label
    assert words[-1].lower() not in CONNECTOR_WORDS, label
    assert words[0].lower() not in CONNECTOR_WORDS, label
    assert "support" in words or "contributions" in words, label


def _edge_word(word):
    return word.strip(string.punctuation).lower()


def _normalize_sentence(sent):
    text = re.sub(r"\s*\[E:[^\]]*\]", "", strip_md(sent))
    return re.sub(r"\s*\[\d+\]", "", text)


def test_stat_captions_are_contiguous_source_phrases():
    """Every caption is one contiguous 3-8-word run of its source
    sentence (markdown and citation markers removed) — never words
    joined across the removed value — and never opens or closes on a
    connector."""
    for path, fmt in CASES:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        model = build(path)
        for stat in model["key_stats"]:
            caption = re.sub(r"\s+", " ", stat["label"]).strip()
            words = caption.split()
            assert 3 <= len(words) <= 8, (path, stat, caption)
            assert _edge_word(words[0]) not in CONNECTOR_WORDS, (path, stat, caption)
            assert _edge_word(words[-1]) not in CONNECTOR_WORDS, (path, stat, caption)
            assert stat["value"] not in caption, (path, stat, caption)
            sources = []
            for line in lines:
                s = re.sub(r"^\s*[-*]\s+", "", line.strip())
                for sent in sentences(s):
                    norm = re.sub(r"\s+", " ", _normalize_sentence(sent))
                    if stat["value"] in norm:
                        sources.append(norm)
            assert sources, (path, stat, caption)
            assert any(caption in norm for norm in sources), \
                (path, stat, caption, sources)


def test_stat_label_not_spliced_across_value():
    """A value in the middle of its clause must not yield a caption
    spliced from the words on either side of it: the screen-time shape
    ('Among free of baseline symptoms') and the discovery shape
    ('GitHub mirror carries and a release')."""
    screen_time = (
        "Among 2,587 tenth-graders free of baseline symptoms, each "
        "additional high-frequency digital media activity raised the "
        "odds of later ADHD symptoms, OR 1.11, or 1.10 after covariate "
        "adjustment [5]."
    )
    label = _stat_label(screen_time, "2,587 tenth-graders")
    assert label == "tenth-graders free of baseline symptoms", label

    discovery = "The GitHub mirror carries 9,200 stars and a release this month [2]."
    label = _stat_label(discovery, "9,200 stars")
    assert label is None, label


def test_stat_label_strips_edge_punctuation_and_parenthetical():
    """The a2a shape: the span beside the value opens on a parenthetical
    fragment followed by a comma. The fragment and the dangling comma are
    stripped at the edge, the stopword trim and the 3-8-word rule are
    re-applied, and what survives must not start or end on punctuation,
    a bracket fragment, or a connector."""
    sent = (
        'Google\'s launch post announced "a new, open protocol called '
        'Agent2Agent (A2A), with support and contributions from more than '
        '50 technology partners" in April 2025'
    )
    label = _stat_label(sent, "50 technology partners")
    assert label == "support and contributions", label
    words = label.split()
    assert label[0] not in "([,;:.!?\"'", label
    assert label[-1] not in "([,;:.!?\"'", label
    assert _edge_word(words[0]) not in CONNECTOR_WORDS, label
    assert _edge_word(words[-1]) not in CONNECTOR_WORDS, label


def test_stat_dropped_when_no_clean_caption():
    """A sentence with no contiguous 3-8-word span beside the value
    yields no caption, and the stat is left out of the model rather
    than shown with a fragment."""
    sent = ("The largest meta-analysis, in JAMA Psychiatry in 2022, "
            "pooled 87 studies and 159,425 children [14].")
    assert _stat_label(sent, "87 studies") is None
    report = (
        "# Title\n\n"
        "## Summary\n\n" + sent + "\n\n"
        "## Key Findings\n\nSomething qualitative happened.\n\n"
        "## Bibliography\n\n[1] A (2024). Some publisher. J.\n"
    )
    model = build_model(report)
    values = [s["value"] for s in model["key_stats"]]
    assert "87 studies" not in values, values


def test_key_stats_skip_methodology_and_criteria():
    for path in (os.path.join(HERE, "fixtures", "valid_report.md"),
                 os.path.join(FORMATS_DIR, "discovery_catalog.md")):
        model = build(path)
        values = [s["value"] for s in model["key_stats"]]
        for banned in ("10 peer-reviewed sources", "3 independent sources", "300 stars"):
            assert banned not in values, (path, banned, values)


def test_bibliography_excluded_from_sections():
    for path, fmt in CASES:
        model = build(path)
        headings = {s["heading"].strip().lower() for s in model["sections"]}
        assert "bibliography" not in headings, path
        assert "sources" not in headings, path
        for section in model["sections"]:
            assert "bib-entry" not in section["html"], path
            assert "bibliography-content" not in section["html"], path
        ns = [s["n"] for s in model["sources"]]
        assert ns, path
        assert sorted(ns) == list(range(1, len(ns) + 1)), (path, ns)


def test_findings_extracted():
    rs = build(os.path.join(FORMATS_DIR, "research_summary.md"))
    assert len(rs["findings"]) >= 4, rs["findings"]
    assert rs["findings"][0]["refs"] == [1], rs["findings"][0]
    for f in rs["findings"]:
        assert f["headline"] and f["body"], f
        assert not re.match(r"(?i)^finding\s+\d+", f["headline"]), f["headline"]

    vr = build(os.path.join(HERE, "fixtures", "valid_report.md"))
    assert len(vr["findings"]) == 3, vr["findings"]
    assert vr["findings"][0]["refs"] == [1, 2, 3], vr["findings"][0]

    dc = build(os.path.join(FORMATS_DIR, "discovery_catalog.md"))
    assert len(dc["findings"]) >= 3, dc["findings"]


def test_contested_facets_from_manifest():
    with open(os.path.join(CONTESTED_DIR, "manifest_with_facets.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    model = build(os.path.join(CONTESTED_DIR, "report_with_perspectives.md"), manifest)
    assert len(model["contested_facets"]) == 2, model["contested_facets"]
    for facet in model["contested_facets"]:
        assert facet["facet"], facet
        assert len(facet["sides"]) >= 2, facet
        for side in facet["sides"]:
            assert side["label"], facet
            assert side["summary"], facet
    no_manifest = build(os.path.join(CONTESTED_DIR, "report_with_perspectives.md"))
    assert no_manifest["contested_facets"] == []


def test_facet_matching_survives_heading_rewording():
    """A manifest facet worded 'Alpha vs. beta: ...' must pair with a
    subsection headed 'Alpha versus beta' (vs-forms normalized, token
    overlap), carry the subsection's converted html, and extract one side
    per house-style paragraph — the substring match dropped this content
    and the sentence scan put both sides in one paragraph."""
    with open(os.path.join(RENDER_DIR, "facet_match_manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    model = build(os.path.join(RENDER_DIR, "facet_match_report.md"), manifest)
    assert not validate_model(model)
    assert len(model["contested_facets"]) == 1, model["contested_facets"]
    facet = model["contested_facets"][0]
    assert facet["html"], facet
    for needle in ("heavier alpha exposure tracks more beta problems",
                   "vanishes under controls for household factors"):
        assert needle in facet["html"], (needle, facet["html"])
    # one side per paragraph, 'X case' labels, each summary from its own paragraph
    sides = facet["sides"]
    assert len(sides) == 2, sides
    assert [s["label"] for s in sides] == ["Alpha-causation case", "Confounded-record case"], sides
    para1_only = "consistent direction across instruments"
    para2_only = "household factors and reverse causation"
    assert para1_only in sides[0]["summary"] and para2_only not in sides[0]["summary"], sides
    assert para2_only in sides[1]["summary"] and para1_only not in sides[1]["summary"], sides
    for side in sides:
        assert side["summary"], side


def test_facet_positional_fallback_when_counts_agree():
    """No token overlap, but facet count equals subsection count: the facet
    still matches positionally and carries the subsection's html."""
    report = (
        "# T\n\n"
        "## Perspectives\n\n"
        "### One completely different label\n\n"
        "The strongest case for x harm assembles the cohorts [1]. "
        "The strongest case for y null assembles the reanalyses [2].\n\n"
        "## Bibliography\n\n[1] A (2024). S1. J.\n[2] B (2023). S2. J.\n"
    )
    model = build_model(report, {"contested_facets": ["Speed of light: is it constant?"]})
    facet = model["contested_facets"][0]
    assert facet["html"], facet
    assert len(facet["sides"]) >= 2, facet


def test_sections_html_converted():
    for path, fmt in CASES:
        model = build(path)
        assert model["sections"], path
        for section in model["sections"]:
            assert section["level"] in (2, 3), (path, section)
            assert "<" in section["html"], (path, section["heading"])


BIB_RULE_REPORT = os.path.join(RENDER_DIR, "bibliography_rule_report.md")


def test_lowercase_sources_heading_stays_body_section():
    """The helper's heading rule is case-sensitive: '## sources' is a body
    section and nothing from it reaches model['sources'] (fails on
    4ce5be8, where BIBLIOGRAPHY_HEADINGS matched case-insensitively)."""
    model = build(BIB_RULE_REPORT)
    sec = next(s for s in model["sections"] if s["heading"] == "sources")
    assert "stays a body section under the case-sensitive rule" in sec["html"]
    joined = " ".join(s["title"] for s in model["sources"])
    assert "stays a body section" not in joined
    # Alone in a report, it is still only a section, never a bibliography.
    model = build_model(
        "# T\n\n## sources\n\nBody of the sources section [1].\n"
    )
    assert [s["heading"] for s in model["sections"]] == ["sources"]
    assert model["sources"] == []


def test_exact_capitalised_sources_heading_starts_bibliography():
    report = (
        "# T\n\n## Body\n\nText [1].\n\n"
        "## Sources\n\n[1] A (2024). \"S\". https://e.com/s\n"
    )
    model = build_model(report)
    assert [s["heading"] for s in model["sections"]] == ["Body"]
    assert [s["n"] for s in model["sources"]] == [1]


def test_fenced_bibliography_heading_does_not_start_bibliography():
    """A '## Bibliography' line inside a code fence is body content: it
    neither starts the bibliography nor becomes a model section."""
    with open(BIB_RULE_REPORT, encoding="utf-8") as f:
        parsed = parse_report(f.read())
    summary = next(s for s in parsed["sections"] if s["heading"] == "Summary")
    assert any("## Bibliography" in line for line in summary["lines"])
    headings = {s["heading"] for s in parsed["sections"]}
    assert "Bibliography" not in headings
    model = build(BIB_RULE_REPORT)
    assert [s["n"] for s in model["sources"]][:5] == [1, 2, 3, 4, 5]
    joined = " ".join(s["html"] for s in model["sections"])
    assert "arxiv.org/abs/2305.14251" not in joined


def test_export_format_entries_parse_clean():
    """Epic 1's export format '[N] Author (Year). "Title". URL': the right
    title and URL, publisher None for every author shape — never
    '& Park, M' or 'Org (n.d.)' (fails on 4ce5be8)."""
    model = build(BIB_RULE_REPORT)
    by_n = {s["n"]: s for s in model["sources"]}
    assert by_n[1] == {
        "n": 1, "title": "FActScore",
        "url": "https://arxiv.org/abs/2305.14251", "publisher": None,
        "authors": "Lee, K. & Park, M.", "year": "2023",
    }
    assert by_n[2]["title"] == "Feedback frequency for stable curricula"
    assert by_n[2]["publisher"] is None
    assert by_n[2]["url"] == "https://example.com/gamma"
    assert by_n[3] == {
        "n": 3, "title": "Anonymous field notes on spacing",
        "url": "https://example.com/anon", "publisher": None,
        "authors": None, "year": "n.d.",
    }
    for src in model["sources"]:
        assert src["publisher"] not in ("& Park, M", "Gamma Teaching Quarterly (n.d.)",
                                        "(n.d.)"), src


def test_export_title_with_internal_period_or_quotes():
    """A quoted title containing '. ' splits the naive segment scan, and
    inner quote marks must stay in the title (the period case fails on
    4ce5be8 with a truncated quoted-title and 'question\"' as publisher).
    A title holding '"X". ' runs to the last closing quote, never
    'Intro to "X' with 'Part 2"' as publisher."""
    model = build(BIB_RULE_REPORT)
    by_n = {s["n"]: s for s in model["sources"]}
    assert by_n[4]["title"] == "Retention, pace, and the 3 p.m. question"
    assert by_n[4]["publisher"] is None
    assert by_n[5]["title"] == 'The "A2A" protocol survey'
    assert by_n[5]["publisher"] is None
    assert by_n[6] == {
        "n": 6, "title": 'Intro to "X". Part 2',
        "url": "https://example.com/intro", "publisher": None,
        "authors": "Roe, R. et al.", "year": "2022",
    }


def test_old_quoted_form_keeps_publisher():
    """'Author, I. (Year). \"Title\". Publisher. URL' keeps its publisher
    (it sits after the quoted title) and unquoted forms are unchanged."""
    sources = build_sources(
        '[1] Smith, J. (2025). "Test Research Advances". Journal of Testing. '
        'https://example.com/paper1\n'
        '[2] Author, D. (2023). Structured phonics sequences in early '
        'intervention. Reading Research Annual.\n'
        '[3] GitHub. Joplin repo metrics, retrieved 2026-10-06. '
        'https://github.com/laurent22/joplin\n'
    )
    assert sources[0]["title"] == "Test Research Advances"
    assert sources[0]["publisher"] == "Journal of Testing"
    assert sources[1]["title"] == "Structured phonics sequences in early intervention"
    assert sources[1]["publisher"] == "Reading Research Annual"
    assert sources[2]["title"] == "Joplin repo metrics, retrieved 2026-10-06"
    assert sources[2]["publisher"] == "GitHub"


def test_bibliography_notes_kept_unnumbered():
    """Non-entry lines in the bibliography are authored words: they reach
    the model as unnumbered bib_notes, placed after the rows that preceded
    them; only blank lines and thematic rules drop (fails on 4ce5be8,
    which skipped every non-entry line). A note never takes a number, so
    it can never be mistaken for, or shadow, a cited source."""
    model = build(BIB_RULE_REPORT)
    assert model["bib_notes"] == [
        {"text": "All URLs verified March 2026.", "after": 6},
        {"text": "Primary sources", "after": 6},
    ]
    titles = [s["title"] for s in model["sources"]]
    assert "All URLs verified March 2026." not in titles
    assert "Primary sources" not in titles
    assert "---" not in titles
    assert not any(n["text"] == "---" for n in model["bib_notes"])
    # A report with no notes carries no bib_notes key (models unchanged).
    plain = build_model("# T\n\n## Bibliography\n\n[1] A (2024). \"S\". https://e.com/a\n")
    assert "bib_notes" not in plain


def test_note_before_link_entries_does_not_shift_numbers():
    """A lead-in line above link-form entries must not take [1]: body
    citations [1]/[2] point at the link entries, as on 4ce5be8."""
    sources, notes = build_bibliography(
        "The following were consulted:\n\n"
        "- [Alpha study](https://a.org)\n- [Beta study](https://b.org)\n"
    )
    assert [(s["n"], s["title"]) for s in sources] == [
        (1, "Alpha study"), (2, "Beta study")]
    assert notes == [{"text": "The following were consulted:", "after": 0}]


def test_link_entries_autonumber_past_entries():
    """A markdown link entry beside '[N]' entries gets an auto number
    past the last real one — never a duplicate n (4ce5be8 restarted at 1
    and collided with entry [1])."""
    model = build(BIB_RULE_REPORT)
    glossary = next(s for s in model["sources"] if s["title"] == "Glossary")
    assert glossary == {
        "n": 7, "title": "Glossary",
        "url": "https://example.com/glossary", "publisher": None,
        "authors": None, "year": None,
    }
    ns = [s["n"] for s in model["sources"]]
    assert ns == [1, 2, 3, 4, 5, 6, 7], ns
    sources = build_sources(
        '[1] A (2024). "S". https://e.com/a\n- [Extra](https://e.com/x)\n'
    )
    assert [s["n"] for s in sources] == [1, 2]


def test_source_authors_year_export_form():
    """E3-R8 (entry 3.6): the export form '[N] Author (Year). "Title".
    URL' keeps its author and year in the model — 418e47c built source
    rows with only n, title, url and publisher, so the themed Sources
    list could not show either."""
    sources = build_sources(
        '[1] Wikipedia (2025). "Green tea". '
        'https://en.wikipedia.org/wiki/Green_tea\n'
    )
    assert sources[0] == {
        "n": 1, "title": "Green tea",
        "url": "https://en.wikipedia.org/wiki/Green_tea",
        "publisher": None, "authors": "Wikipedia", "year": "2025",
    }


def test_source_authors_year_bulleted_entries():
    """'- [N]' and '* [N]' entries read the same author and year as the
    bare '[N] form: the shared entry rule strips the bullet before the
    rest reaches the author/year parse."""
    sources = build_sources(
        '- [1] Mesa, A. (2021). "Field Measurements". '
        'https://doi.org/10.48550/genuine-alpha\n'
        '* [2] Lee, K. & Park, M. (2023). "FActScore". '
        'https://arxiv.org/abs/2305.14251\n'
    )
    assert sources[0]["authors"] == "Mesa, A."
    assert sources[0]["year"] == "2021"
    assert sources[1]["authors"] == "Lee, K. & Park, M."
    assert sources[1]["year"] == "2023"
    bare = build_sources(
        '[1] Mesa, A. (2021). "Field Measurements". '
        'https://doi.org/10.48550/genuine-alpha\n'
    )
    assert sources[0] == bare[0]


def test_source_authors_several_authors_and_et_al():
    """The author segment is kept as the entry writes it, several
    authors and 'et al.' included, and the year with it."""
    sources = build_sources(
        '[1] Lee, K. & Park, M. (2023). "FActScore". https://e.com/1\n'
        '[2] Roe, R. et al. (2022). "Intro". https://e.com/2\n'
    )
    assert sources[0]["authors"] == "Lee, K. & Park, M."
    assert sources[0]["year"] == "2023"
    assert sources[1]["authors"] == "Roe, R. et al."
    assert sources[1]["year"] == "2022"


def test_source_year_without_author():
    """'(n.d.)' with nothing before it: the year is kept, the author is
    null — never a guessed one."""
    sources = build_sources(
        '[1] (n.d.). "Anonymous field notes on spacing". '
        'https://example.com/anon\n'
    )
    assert sources[0]["authors"] is None
    assert sources[0]["year"] == "n.d."


def test_source_author_without_year():
    """An author with no year group at all: the author is kept, the
    year stays null."""
    sources = build_sources(
        '[1] Smith, J. "Test Research Advances". Journal of Testing. '
        'https://example.com/paper1\n'
    )
    assert sources[0]["authors"] == "Smith, J."
    assert sources[0]["year"] is None
    assert sources[0]["title"] == "Test Research Advances"
    assert sources[0]["publisher"] == "Journal of Testing"


def test_source_authors_year_without_url():
    """An entry with no URL still keeps its author and year; the url
    stays null."""
    sources = build_sources('[1] A (2024). One.\n')
    assert sources[0]["authors"] == "A"
    assert sources[0]["year"] == "2024"
    assert sources[0]["url"] is None
    assert sources[0]["title"] == "One"


def test_link_entry_authors_year_null():
    """A markdown link entry states no author and no year, so both keys
    are null — every source row carries the same key set for entry 7."""
    sources = build_sources('- [Glossary](https://example.com/glossary)\n')
    assert sources[0] == {
        "n": 1, "title": "Glossary",
        "url": "https://example.com/glossary", "publisher": None,
        "authors": None, "year": None,
    }


def test_legacy_bibliography_heading_same_authors_year():
    """'## Bibliography' and '## Sources' reports parse alike: the
    fields are read from the section body split_bibliography returns,
    whichever heading started it."""
    with open(os.path.join(HERE, "fixtures", "sources_heading",
                           "quick_brief_sources.md"), encoding="utf-8") as f:
        text = f.read()
    sources = build_model(text)["sources"]
    legacy = build_model(text.replace("## Sources", "## Bibliography"))["sources"]
    assert legacy == sources
    assert [s["authors"] for s in sources] == \
        ["Merriam, L.", "Okafor, T.", "Vance, P."]
    assert [s["year"] for s in sources] == ["2024", "2023", "2025"]


def test_source_authors_year_never_guessed():
    """The forms that must stay null: a first segment the title parse
    calls the publisher, a title alone, a year group mid-entry after a
    '. '-spanning title, a group whose entry ends at it, and a group
    after a quoted title that is not right after it. Never a title read
    as an author; title, url and publisher stay as at 418e47c."""
    sources = build_sources(
        '[1] GitHub. Joplin repo metrics, retrieved 2026-10-06. '
        'https://github.com/laurent22/joplin\n'
        '[2] "Green tea". https://en.wikipedia.org/wiki/Green_tea\n'
        '[3] Title. With (2024). Publisher. https://example.org/x\n'
        '[4] World development report (2024).\n'
        '[5] "A title". Publisher (2024). https://example.org/t\n'
    )
    assert [(s["authors"], s["year"]) for s in sources] == \
        [(None, None)] * 5
    assert sources[0]["publisher"] == "GitHub"
    assert sources[0]["title"] == "Joplin repo metrics, retrieved 2026-10-06"
    assert sources[2]["title"] == "With (2024)"
    assert sources[2]["publisher"] == "Publisher"


def test_source_odd_date_groups_kept_as_stated():
    """OB 3.11 (reverses 3.6's drop-year rule): a date group the entry
    states plainly — '(2025a)', '(2025, March)', '(in press)' — is kept
    exactly as written, so two same-year entries stay distinguishable
    and the rendered Sources row shows the stated date; the author does
    not depend on how the date was written. Markdown emphasis is
    stripped from the author text; a year group right after a quoted
    title is the year."""
    sources = build_sources(
        '[1] Smith, J. (in press). "T". https://e.com/1\n'
        '[2] Smith, J. (2025a). "T". https://e.com/2\n'
        '[3] Smith, J. (2025, March). "T". https://e.com/3\n'
        '[4] *The Economist*. "T". https://e.com/4\n'
        '[5] "T". (2024). Publisher. https://e.com/5\n'
        '[6] Lee, K. (2025b). "T". https://e.com/6\n'
        '[7] Team, T. (2024, November). "T". https://e.com/7\n'
    )
    assert sources[0]["authors"] == "Smith, J."
    assert sources[0]["year"] == "in press"
    assert sources[1]["authors"] == "Smith, J."
    assert sources[1]["year"] == "2025a"
    assert sources[2]["authors"] == "Smith, J."
    assert sources[2]["year"] == "2025, March"
    assert sources[3]["authors"] == "The Economist"
    assert sources[3]["year"] is None
    assert sources[4]["authors"] is None
    assert sources[4]["year"] == "2024"
    assert sources[5]["year"] == "2025b"
    assert sources[6]["year"] == "2024, November"


def test_source_date_group_case_and_period_grammar():
    """The date-group grammar, pinned at its edges: 'in press' matches
    any case and is kept as written; the year suffix is a lower-case
    letter, the month is capitalized with an optional trailing period —
    outside that grammar the group leaves the year null, a miss, never
    a wrong value (OB 3.11 review pin)."""
    sources = build_sources(
        '[1] Smith, J. (IN PRESS). "T". https://e.com/1\n'
        '[2] Smith, J. (In Press). "T". https://e.com/2\n'
        '[3] Smith, J. (2025, March.). "T". https://e.com/3\n'
        '[4] Smith, J. (2025, march). "T". https://e.com/4\n'
        '[5] Smith, J. (2025A). "T". https://e.com/5\n'
        '[6] Smith, J. (N.D.). "T". https://e.com/6\n'
    )
    assert sources[0]["year"] == "IN PRESS"
    assert sources[1]["year"] == "In Press"
    assert sources[2]["year"] == "2025, March."
    assert sources[3]["year"] is None
    assert sources[4]["year"] is None
    assert sources[5]["year"] is None


def test_source_extra_initial_year_read_and_left_misses():
    """OB 3.11: 'Smith, J. A. (2016)' states its author and year and the
    model keeps both (the slot rule passes a dotted initial after a
    comma-surname). The near forms stay misses, never wrong values:
    'Vitamin D. Benefits (2024)' is a title, 'J. R. R. Tolkien (1954)'
    has no comma-surname head, and the honorific, bare and space-closed
    forms state no date group the grammar can read."""
    sources = build_sources(
        '[1] Smith, J. A. (2016). "T". https://e.com/1\n'
        '[2] Smith, J. A. (2016). Formative assessment effects. '
        'https://e.com/2\n'
        '[3] Vitamin D. Benefits (2024). https://e.com/3\n'
        '[4] J. R. R. Tolkien (1954). "The Fellowship of the Ring". '
        'https://e.com/4\n'
        '[5] Dr. Smith (2024). "T". https://e.com/5\n'
        '[6] Smith, J. 2020. "T". https://e.com/6\n'
        '[7] Smith (2020) "T". https://e.com/7\n'
    )
    assert (sources[0]["authors"], sources[0]["year"]) == ("Smith, J. A.", "2016")
    assert (sources[1]["authors"], sources[1]["year"]) == ("Smith, J. A.", "2016")
    assert sources[2]["year"] is None
    assert sources[3]["authors"] == "J. R. R. Tolkien"
    assert sources[3]["year"] is None
    assert sources[4]["authors"] == "Dr. Smith"
    assert sources[4]["year"] is None
    assert (sources[5]["authors"], sources[5]["year"]) == (None, None)
    assert (sources[6]["authors"], sources[6]["year"]) == (None, None)


def test_stated_date_never_read_as_the_title():
    """OB 3.11 review: with no quoted title, a stated date group the
    author/year head keeps ('(2025a)', '(in press)', '(2025, March)') is
    dropped from the title parse as '(2024)' always was, and a
    comma-surname head's further initials ('Smith, J. A.') belong to the
    author on both sides — so the title is the entry's title and the
    Sources row never shows the date or an initial twice. The builder's
    tree gave the titles '(2025a)' and 'A'."""
    sources = build_sources(
        '[1] Smith, J. (2025a). Some title about drip lines. Big Press. '
        'https://e.com/1\n'
        '[2] Smith, J. (in press). Another title on watering. '
        'https://e.com/2\n'
        '[3] Nguyen, T. (2025, March). Field notes from the coast. '
        'https://e.com/3\n'
        '[4] Smith, J. A. (2016). Formative assessment in schools. '
        'https://e.com/4\n'
        '[5] Alpha Org (2025a). First source on drip lines. https://e.com/5\n'
        '[6] Smith, J. A. Untitled notes on a theme. https://e.com/6\n'
        '[7] "Report title". (2025a). Publisher. https://e.com/7\n'
    )
    got = [(s["authors"], s["year"], s["title"], s["publisher"])
           for s in sources]
    assert got == [
        ("Smith, J.", "2025a", "Some title about drip lines", "Big Press"),
        ("Smith, J.", "in press", "Another title on watering", None),
        ("Nguyen, T.", "2025, March", "Field notes from the coast", None),
        ("Smith, J. A.", "2016", "Formative assessment in schools", None),
        ("Alpha Org", "2025a", "First source on drip lines", None),
        ("Smith, J. A.", None, "Untitled notes on a theme", None),
        (None, "2025a", "Report title", "Publisher"),
    ], got


def test_nd_group_never_read_as_the_title():
    """OB 4.7: an entry with no quoted title and an '(n.d.)' group keeps
    its real title — the segment grammar drops the standalone group the
    way it always dropped '(YYYY)', so the row never shows '(n.d.)'
    twice. An organisation head before the group is author/year
    material, not a publisher (this tree gave publisher
    'Organisation (n.d.)'). Quoted-title '(n.d.)' forms are unchanged."""
    sources = build_sources(
        '[1] Smith, J. (n.d.). Some title. Press.\n'
        '[2] Organisation (n.d.). First note. https://e.com/2\n'
        '[3] Tea Room Circle (n.d.). "Observation notes". '
        'https://e.com/3\n'
        '[4] (n.d.). "Anonymous field notes". https://e.com/4\n'
    )
    got = [(s["authors"], s["year"], s["title"], s["publisher"])
           for s in sources]
    assert got == [
        ("Smith, J.", "n.d.", "Some title", "Press"),
        ("Organisation", "n.d.", "First note", None),
        ("Tea Room Circle", "n.d.", "Observation notes", None),
        (None, "n.d.", "Anonymous field notes", None),
    ], got


def test_title_less_entry_keeps_whole_author_head():
    """OB 4.7: a title-less entry ends on its date group
    ('Smith, J. A. (2016). <URL>'): the author is everything before the
    date, the year is stated, the title is empty and the row shows
    author, year and URL (this tree read 'Smith, J.' and titled it
    'A'). A head that fails the slot rule, or is not a person's name,
    reads the whole run as the title — a miss, never a wrong value
    (the 4.7 review: 'Vitamin D. Benefits (2024)' once gave publisher
    'Vitamin D' and title 'Benefits (2024)')."""
    sources = build_sources(
        '[1] Smith, J. A. (2016). https://e.com/1\n'
        '[2] Lee, K. & Park, M. (2023). https://e.com/2\n'
        '[3] Roe, R. et al. (2022). https://e.com/3\n'
        '[4] Vitamin D. Benefits (2024). https://e.com/4\n'
        '[5] Wikipedia (2025). https://e.com/5\n'
        '[6] Smith, J. A. (2016). https://e.com/6 extra words.\n'
    )
    got = [(s["authors"], s["year"], s["title"], s["url"])
           for s in sources]
    assert got == [
        ("Smith, J. A.", "2016", "", "https://e.com/1"),
        ("Lee, K. & Park, M.", "2023", "", "https://e.com/2"),
        ("Roe, R. et al.", "2022", "", "https://e.com/3"),
        (None, None, "Vitamin D. Benefits (2024)", "https://e.com/4"),
        (None, None, "Wikipedia (2025)", "https://e.com/5"),
        ("Smith, J. A.", "2016", "extra words", "https://e.com/6"),
    ], got


def test_two_segment_no_date_entry_keeps_publisher():
    """OB 4.7: a two-segment entry with no date group and a head too
    long for the publisher-first rule keeps its publisher ('Report Of
    The Year 2025b. Publisher. <URL>' kept the title and dropped the
    publisher). Short-head and single-segment forms are unchanged."""
    sources = build_sources(
        '[1] Report Of The Year 2025b. Publisher. https://e.com/1\n'
        '[2] Report Of The Year. Publisher. https://e.com/2\n'
        '[3] GitHub. Joplin repo metrics, retrieved 2026-10-06. '
        'https://e.com/3\n'
        '[4] World development report (2024).\n'
    )
    got = [(s["authors"], s["year"], s["title"], s["publisher"])
           for s in sources]
    assert got == [
        (None, None, "Report Of The Year 2025b", "Publisher"),
        (None, None, "Report Of The Year", "Publisher"),
        (None, None, "Joplin repo metrics, retrieved 2026-10-06",
         "GitHub"),
        (None, None, "World development report (2024)", None),
    ], got


def test_odd_forms_neighbours_never_wrong():
    """OB 4.7 review: the neighbours of the three forms never put a
    wrong value in a field. A date-led entry keeps title and publisher
    in order; a several-author head before a date is never the title;
    the APA 'Smith, J. A., & Jones, B. C.' head is read whole; a dotted
    acronym publisher stays whole ('U.S. Census Bureau', never 'Census
    Bureau'); a sentence-case last segment of a date-free entry is no
    publisher; a short head cut from a date-closed run is no publisher.
    The builder's tree gave the swapped '(n.d.)' row, the title '& Park,
    M', authors 'Smith, J.', publishers 'Census Bureau', 'This report
    covers ...', 'U.S', 'Tea notes' and 'Retrieved March 3, 2024', and
    the title 'Big Org Name Here' beside the same author."""
    sources = build_sources(
        '[1] (n.d.). Some title. Press. https://e.com/1\n'
        '[2] Lee, K. & Park, M. (n.d.). Working notes on tea. '
        'Leaf Press.\n'
        '[3] Smith, J. A., & Jones, B. C. (2019). https://e.com/3\n'
        '[4] Smith, J. A., & Jones, B. C. (2019). Tea and sleep. '
        'Leaf Press.\n'
        '[5] Annual Report On Global Health. U.S. Census Bureau. '
        'https://e.com/5\n'
        '[6] Smith, J. (2024). Household income. U.S. Census Bureau. '
        'https://e.com/6\n'
        '[7] "Income tables". U.S. Census Bureau. https://e.com/7\n'
        '[8] Global Health Trends Review. This report covers trends in '
        'global health. https://e.com/8\n'
        '[9] U.S. Census Bureau (2021). https://e.com/9\n'
        '[10] van der Berg, A. (2018). Tea notes. https://e.com/10\n'
        '[11] Big Org Name Here. (2024). Tea notes. https://e.com/11\n'
        '[12] Report Of The Year. Retrieved March 3, 2024. '
        'https://e.com/12\n'
    )
    got = [(s["authors"], s["year"], s["title"], s["publisher"])
           for s in sources]
    assert got == [
        (None, "n.d.", "Some title", "Press"),
        ("Lee, K. & Park, M.", "n.d.", "Working notes on tea",
         "Leaf Press"),
        ("Smith, J. A., & Jones, B. C.", "2019", "", None),
        ("Smith, J. A., & Jones, B. C.", "2019", "Tea and sleep",
         "Leaf Press"),
        (None, None, "Annual Report On Global Health",
         "U.S. Census Bureau"),
        ("Smith, J.", "2024", "Household income", "U.S. Census Bureau"),
        (None, None, "Income tables", "U.S. Census Bureau"),
        (None, None, "Global Health Trends Review", None),
        (None, None, "U.S. Census Bureau (2021)", None),
        ("van der Berg, A.", "2018", "Tea notes", None),
        ("Big Org Name Here", "2024", "Tea notes", None),
        (None, None, "Report Of The Year", None),
    ], got


def test_source_year_kept_when_preceding_text_not_a_name():
    """'World development report (2024). World Bank.': the year group
    sits in the entry's author/year slot, so the year is kept even
    though the text before it is not a name — and no author is guessed
    from it."""
    sources = build_sources(
        '[1] World development report (2024). World Bank. '
        'https://example.org/wdr\n'
    )
    assert sources[0]["authors"] is None
    assert sources[0]["year"] == "2024"
    assert sources[0]["title"] == "World Bank"
    assert sources[0]["publisher"] is None


def test_source_title_case_title_before_year_not_an_author():
    """An author-less line whose Title Case title stands before the year
    group ('World Development Report (2024). World Bank.') gives the year
    and no author: with no quoted title and no sentence-case title after
    the group, a capitalised run that is not a person's name may be the
    title itself. A person's name, a quoted title, or a sentence-case
    title after the group still gives the author (review of 3.6)."""
    sources = build_sources(
        '[1] World Development Report (2024). World Bank. '
        'https://example.org/wdr\n'
        '[2] The State of AI (2024). McKinsey. https://e.com/2024/ai\n'
        '[3] Deep Learning (2016). MIT Press.\n'
        '[4] COVID-19 Dashboard (2020). Johns Hopkins.\n'
        '[5] Vitamin D (2024). Healthline.\n'
        '[6] U.S. History (2020). Penguin.\n'
        '[7] Alpha Org (2024). First source. https://e.com/7\n'
        '[8] World Health Organization (2024). "Global TB Report". '
        'https://e.com/8\n'
        '[9] Smith, J. (2021). *Italic Book Title*. Penguin.\n'
        '[10] A (2024). One.\n'
    )
    assert [s["authors"] for s in sources] == [
        None, None, None, None, None, None,
        "Alpha Org", "World Health Organization", "Smith, J.", "A",
    ]
    assert [s["year"] for s in sources] == [
        "2024", "2024", "2016", "2020", "2024", "2020",
        "2024", "2024", "2021", "2024",
    ]
    assert sources[0]["title"] == "World Bank"


def test_source_name_particles_and_date_separators():
    """Names hold lower-case connector words ('Office for National
    Statistics', 'de la Cruz') and a non-Latin initial keeps its period
    ('Γειά, Σ.'); a year group closed by ':' or ',' (the author-date
    styles) still gives its year, and a quoted title in any quote mark
    never becomes an author."""
    sources = build_sources(
        '[1] Office for National Statistics (2023). "T". https://e.com/1\n'
        '[2] de la Cruz, M. & García, R. (2024). "T". https://e.com/2\n'
        '[3] Γειά, Σ. (2024). "T". https://e.com/3\n'
        '[4] U.S. Department of Education (2024). "T". https://e.com/4\n'
        '[5] Wikipedia (2025): "Green tea". https://e.com/5\n'
        '[6] Wikipedia (2025), "Green tea". https://e.com/6\n'
        '[7] “Green Tea” (2024). Publisher. https://e.com/7\n'
    )
    assert [s["authors"] for s in sources] == [
        "Office for National Statistics", "de la Cruz, M. & García, R.",
        "Γειά, Σ.", "U.S. Department of Education", "Wikipedia",
        "Wikipedia", None,
    ]
    assert [s["year"] for s in sources] == [
        "2023", "2024", "2024", "2024", "2025", "2025", "2024",
    ]


def test_source_authors_year_schema_forms():
    """The two new keys are optional 'string or null' properties of
    source rows: a model with them validates, a model without them
    still validates (a 418e47c-shaped model), and a wrong type for
    either fails."""
    model = build(os.path.join(FORMATS_DIR, "quick_brief.md"))
    assert not validate_model(model)
    for src in model["sources"]:
        src.pop("authors", None)
        src.pop("year", None)
    assert not validate_model(model)
    model["sources"][0]["authors"] = 5
    assert any("authors" in e for e in validate_model(model))
    model["sources"][0]["authors"] = None
    model["sources"][0]["year"] = []
    assert any("year" in e for e in validate_model(model))


def test_fixture_bibliographies_carry_authors_and_year():
    """Every fixture bibliography: each source row carries both keys
    (authors as the entry writes it or null, year the digits, 'n.d.' or
    null), and the rows where either is null are exactly the hand-counted
    ones — the 16 publisher-first catalog entries of the two discovery
    fixtures, the '(n.d.)' entry (authors) and the Glossary link row of
    render/bibliography_rule_report.md. Fixtures that parse cleanly
    change nothing, whatever a sibling entry adds."""
    root = os.path.join(HERE, "fixtures")
    null_rows = []
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            if not name.endswith(".md"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            with open(path, encoding="utf-8") as f:
                _, section = split_bibliography(f.read())
            if section is None:
                continue
            for src in build_sources(section):
                assert "authors" in src and "year" in src, (rel, src)
                assert src["authors"] is None or (
                    isinstance(src["authors"], str) and src["authors"]
                ), (rel, src)
                assert src["year"] is None or (
                    isinstance(src["year"], str) and src["year"]
                ), (rel, src)
                if src["authors"] is None or src["year"] is None:
                    null_rows.append((rel, src["n"]))
    catalog = ("formats/discovery_catalog.md",
               "formats/discovery_catalog_legacy.md")
    expected = [(f, n) for f in catalog for n in range(1, 9)]
    expected += [
        ("render/bibliography_rule_report.md", 3),  # '(n.d.)': no author
        ("render/bibliography_rule_report.md", 7),  # the Glossary link row
    ]
    assert sorted(null_rows) == sorted(expected), null_rows


def test_report_renders_bib_notes_unnumbered():
    """render_report places each note in order, with no [N] and no ref-N
    anchor, so in-text citations only ever link to real entries."""
    from render_report import render_report
    model = build(BIB_RULE_REPORT)
    html = render_report(model)
    bib = html[html.index('id="refs"'):]
    assert '<p class="rf-ref-note">All URLs verified March 2026.</p>' in bib
    assert '<p class="rf-ref-note">Primary sources</p>' in bib
    assert bib.index('id="ref-6"') < bib.index("All URLs verified") \
        < bib.index("Primary sources") < bib.index('id="ref-7"')
    assert re.findall(r'id="ref-(\d+)"', bib) == [str(n) for n in range(1, 8)]
    assert "[8]" not in bib


def test_post_bibliography_sections_stay_in_body():
    model = build(BIB_RULE_REPORT)
    headings = [s["heading"] for s in model["sections"]]
    assert headings[-1] == "Appendix: After the Bibliography"
    assert "Post-bibliography sections stay in the body" in model["sections"][-1]["html"]


def test_bibliography_rule_fixture_model_passes_schema():
    model = build(BIB_RULE_REPORT)
    errors = validate_model(model)
    assert not errors, errors


LINK_FIDELITY_REPORT = os.path.join(RENDER_DIR, "link_fidelity_report.md")


def test_strip_md_keeps_link_urls_every_scheme():
    """Plain-text contexts keep a link's URL beside its text for every
    scheme (E2-R3): the summary, findings, bullets and stat captions
    never collapse a link to bare text (fails on 164ef39)."""
    text = ("See the [protocol](https://e.com/p?a=1&b=2), the [mirror](http://e.com/m), "
            "the [hook](javascript:alert(1)) and a [note](../drafts/n.md).")
    out = strip_md(text)
    assert "protocol (https://e.com/p?a=1&b=2)" in out
    assert "mirror (http://e.com/m)" in out
    assert "hook (javascript:alert(1))" in out
    assert "note (../drafts/n.md)" in out
    assert "](" not in out


def test_link_fidelity_fixture_keeps_urls_in_plain_text_paths():
    """The summary paragraphs, finding bodies and stat captions of the
    link-fidelity fixture each keep every link's URL as 'text (URL)'
    (fails on 164ef39, where strip_md dropped the URL)."""
    model = build(LINK_FIDELITY_REPORT)
    assert model["format"] == "research-summary"
    summary = " ".join(model["executive_summary"])
    assert "protocol page (https://example.com/protocol)" in summary
    assert "mirror (http://example.com/mirror)" in summary
    assert "demo hook (javascript:alert(1))" in summary
    assert "cohort registry (https://example.com/registry)" in summary
    bodies = " ".join(f["body"] for f in model["findings"])
    assert "release note (https://example.com/release)" in bodies
    assert "insecure mirror (http://example.com/insecure)" in bodies
    assert "script link (javascript:alert(1))" in bodies
    labels = " ".join(s["label"] for s in model["key_stats"])
    assert "(https://example.com/registry)" in labels
    assert "](http" not in bodies and "](https" not in bodies
    assert "](javascript" not in summary + bodies


def _run_cli(args):
    script = os.path.join(HERE, "..", "scripts", "build_render_model.py")
    return subprocess.run([sys.executable, script] + args,
                          capture_output=True, text=True, timeout=120)


def test_cli_manifest_not_valid_json_is_one_error_line():
    """OB 2.13 sweep: a manifest that is not valid JSON is one ERROR line
    and exit 1, not a JSONDecodeError traceback (it tracebacked on
    d43f4c8)."""
    report = os.path.join(RENDER_DIR, "fidelity_report.md")
    with tempfile.TemporaryDirectory() as tmp:
        manifest = os.path.join(tmp, "run_manifest.json")
        with open(manifest, "w", encoding="utf-8") as fh:
            fh.write('{"query": "x"')
        r = _run_cli(["--report", report, "--manifest", manifest])
        assert r.returncode == 1, (r.returncode, r.stderr)
        assert r.stdout == "", r.stdout
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert "is not valid JSON" in lines[0], lines[0]
        assert "run_manifest.json" in lines[0], lines[0]


def test_cli_manifest_non_object_is_one_error_line():
    """A manifest whose top level is not an object is the same one-line
    contract (it tracebacked with AttributeError on d43f4c8)."""
    report = os.path.join(RENDER_DIR, "fidelity_report.md")
    with tempfile.TemporaryDirectory() as tmp:
        manifest = os.path.join(tmp, "run_manifest.json")
        with open(manifest, "w", encoding="utf-8") as fh:
            fh.write('[1, 2]')
        r = _run_cli(["--report", report, "--manifest", manifest])
        assert r.returncode == 1, (r.returncode, r.stderr)
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert "not a run manifest" in lines[0], lines[0]


def test_cli_manifest_not_utf8_is_one_error_line():
    """A manifest that is not UTF-8 text is the same one-line contract
    (it tracebacked with UnicodeDecodeError before the review fix)."""
    report = os.path.join(RENDER_DIR, "fidelity_report.md")
    with tempfile.TemporaryDirectory() as tmp:
        manifest = os.path.join(tmp, "run_manifest.json")
        with open(manifest, "wb") as fh:
            fh.write(b'{"query": "\xff"}')
        r = _run_cli(["--report", report, "--manifest", manifest])
        assert r.returncode == 1, (r.returncode, r.stderr)
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert "not UTF-8" in lines[0], lines[0]


if __name__ == "__main__":
    test_model_builds_for_every_fixture()
    test_format_precedence()
    test_sources_heading_infers_and_parses()
    test_sources_consulted_is_not_the_bibliography()
    test_bibliography_named_body_section_does_not_satisfy_inference()
    test_date_from_manifest()
    test_each_model_passes_schema()
    test_key_stats_verbatim_and_bounded()
    test_stat_label_handles_quote_opened_before_value()
    test_stat_captions_are_contiguous_source_phrases()
    test_stat_label_not_spliced_across_value()
    test_stat_label_strips_edge_punctuation_and_parenthetical()
    test_stat_dropped_when_no_clean_caption()
    test_key_stats_skip_methodology_and_criteria()
    test_bibliography_excluded_from_sections()
    test_findings_extracted()
    test_contested_facets_from_manifest()
    test_facet_matching_survives_heading_rewording()
    test_facet_positional_fallback_when_counts_agree()
    test_sections_html_converted()
    test_lowercase_sources_heading_stays_body_section()
    test_exact_capitalised_sources_heading_starts_bibliography()
    test_fenced_bibliography_heading_does_not_start_bibliography()
    test_export_format_entries_parse_clean()
    test_export_title_with_internal_period_or_quotes()
    test_old_quoted_form_keeps_publisher()
    test_bibliography_notes_kept_unnumbered()
    test_note_before_link_entries_does_not_shift_numbers()
    test_link_entries_autonumber_past_entries()
    test_source_authors_year_export_form()
    test_source_authors_year_bulleted_entries()
    test_source_authors_several_authors_and_et_al()
    test_source_year_without_author()
    test_source_author_without_year()
    test_source_authors_year_without_url()
    test_link_entry_authors_year_null()
    test_legacy_bibliography_heading_same_authors_year()
    test_source_authors_year_never_guessed()
    test_source_odd_date_groups_kept_as_stated()
    test_source_extra_initial_year_read_and_left_misses()
    test_source_date_group_case_and_period_grammar()
    test_stated_date_never_read_as_the_title()
    test_nd_group_never_read_as_the_title()
    test_title_less_entry_keeps_whole_author_head()
    test_two_segment_no_date_entry_keeps_publisher()
    test_odd_forms_neighbours_never_wrong()
    test_source_year_kept_when_preceding_text_not_a_name()
    test_source_title_case_title_before_year_not_an_author()
    test_source_name_particles_and_date_separators()
    test_source_authors_year_schema_forms()
    test_fixture_bibliographies_carry_authors_and_year()
    test_report_renders_bib_notes_unnumbered()
    test_post_bibliography_sections_stay_in_body()
    test_bibliography_rule_fixture_model_passes_schema()
    test_strip_md_keeps_link_urls_every_scheme()
    test_link_fidelity_fixture_keeps_urls_in_plain_text_paths()
    test_cli_manifest_not_valid_json_is_one_error_line()
    test_cli_manifest_non_object_is_one_error_line()
    test_cli_manifest_not_utf8_is_one_error_line()
    print("all 59 render-model tests ran and passed")
