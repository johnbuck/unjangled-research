"""Known-answer tests for validate_report's bibliography adoption and
facet coverage (E1-R2, E1-R3): uncited entries, bracketed years,
appendix citations, the '## Sources' alias, and code-span exclusion.
Epic-bibliography-fidelity entry 3.1 (E3-R2): the bibliography is
required as "Sources" through split_bibliography — a '## Sources' report
passes, a misnamed heading fails with the one rename message, a missing
one is told to write '## Sources'. Entry 3.2 (E3-R5): the discovery
catalog's audit-trail section is "Search Trail"; the legacy "Sources
Consulted" still passes, a catalog with neither names only "Search
Trail", and neither heading ever counts as the bibliography.
Epic-first-run-docs entry 4.5: a '## ' heading inside a fenced code
block (``` or ~~~, info strings allowed, closed or not) satisfies no
required- or recommended-section check — the gate runs on
bibliography.py's fence mask (the rule split_bibliography applies), so
a fenced heading satisfies neither the gate nor inference.
The source-floor flip (E1-R1): a below-floor bibliography fails (exit 1)
naming the count, the format and the floor; --allow-below-floor
"<reason>" is the one escape — WARN, and with --manifest the reason is
recorded in qa_notes (set when null, appended after '; ' otherwise);
an empty reason exits 2; an at-floor run warns nothing and writes
nothing. Story 7.3 (E7-R3): the record is recognised by its
'below floor justified:' prefix, so a reason holding ';' is recorded
once however many times the escape re-runs, and a re-run with another
reason writes nothing — the first recorded reason stands."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "validate_report")
SCRIPT = os.path.join(HERE, "..", "scripts", "validate_report.py")


def run(report, fmt="comprehensive-report", manifest=None):
    cmd = [sys.executable, SCRIPT, "--report", os.path.join(FIX, report),
           "--format", fmt]
    if manifest:
        cmd += ["--manifest", os.path.join(FIX, manifest)]
    return subprocess.run(cmd, capture_output=True, text=True)


SOURCES_DIR = os.path.join(HERE, "fixtures", "sources_heading")


def run_path(path, fmt="quick-brief"):
    return subprocess.run(
        [sys.executable, SCRIPT, "--report", path, "--format", fmt],
        capture_output=True, text=True,
    )


def error_items(r):
    """The '• ' error items of validate_report's summary block."""
    return [l.strip()[2:] for l in r.stdout.splitlines() if l.strip().startswith("•")]


def test_uncited_entry_fails_naming_entry():
    r = run("report_uncited_entry.md")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Uncited bibliography entries (never cited in the body): [4]" in r.stdout, \
        "the uncited entry [4] must be named in the errors"


def test_year_brackets_are_not_citations():
    r = run("report_year_brackets.md")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "2024" not in "".join(
        l for l in r.stdout.splitlines() if "citations" in l.lower()
    ), "a bracketed year in prose must never be treated as a citation"


def test_appendix_citation_counts_as_cited():
    r = run("report_appendix_citation.md")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Uncited" not in r.stdout, \
        "a [4] cited in a post-bibliography appendix is cited in the body"


def test_uncovered_facet_fails_naming_facet():
    r = run("report_uncovered_facet.md", manifest="manifest_two_facets.json")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Perspectives section does not cover listed contested facets" in r.stdout
    assert "replication across cohorts" in r.stdout, \
        "the uncovered facet must be named in the error"


def test_covered_facet_passes():
    r = run("report_uncovered_facet.md", manifest="manifest_one_facet.json")
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_positional_fallback():
    """Two listed facets and two unrelated subsections must NOT pass: the
    matcher has no positional fallback (F3's defect class)."""
    text = open(os.path.join(FIX, "report_uncovered_facet.md")).read()
    persp = (
        "## Perspectives on the Contested Facets\n\n"
        "### The harm camp\n\nCase one [1].\n\n"
        "### The null camp\n\nCase two [2].\n\n"
    )
    assert "## Perspectives on the Contested Facets" in text
    body = text.replace(
        "## Perspectives on the Contested Facets\n\n"
        "### Facet: effect size of screen time on attention\n\n"
        "The strongest case for real harm assembles the cohort evidence "
        "with consistent direction across instruments [1]. The strongest "
        "case for null assembles the controlled studies where effects "
        "vanish under covariate adjustment [2].\n\n",
        persp,
    )
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", path,
             "--format", "comprehensive-report",
             "--manifest", os.path.join(FIX, "manifest_two_facets.json")],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "does not cover" in r.stdout
        assert "effect size of screen time on attention" in r.stdout
        assert "replication across cohorts" in r.stdout
    finally:
        os.unlink(path)


def test_sources_alias_bibliography_parses():
    """'## Sources' is a bibliography per the shared rule (E1-R1): its
    entries parse and every-entry-cited runs — and since E3-R2 the
    structure gate requires it as "Sources" through split_bibliography,
    the same report now passes where feefd28 failed it with 'Missing
    sections: Bibliography'."""
    src = open(os.path.join(HERE, "fixtures", "formats", "quick_brief.md")).read()
    body = src.split("## Bibliography")[0]
    bib = ("## Sources\n"
           "[1] Author, A. (2024). One. Journal.\n"
           "- [2] Author, B. (2023). Two. Journal.\n"
           "* [3] Author, C. (2022). Three. Journal.\n")
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body + bib)
        path = f.name
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", path, "--format", "quick-brief"],
            capture_output=True, text=True,
        )
        assert r.returncode == 0, "a '## Sources' report passes every gate"
        assert "Missing sections" not in r.stdout
        assert "Missing '## Sources' section" not in r.stdout
        assert "Missing 'Bibliography' section" not in r.stdout
        assert "Uncited bibliography entries" not in r.stdout
        assert "gaps in numbering" not in r.stdout
    finally:
        os.unlink(path)


def test_sources_heading_fixture_passes():
    """E3-R2's headline case: the '## Sources' quick brief passes the
    structure gate (exit 0) where 9ddc856 printed 'Missing sections:
    Bibliography' and exited 1."""
    r = run_path(os.path.join(SOURCES_DIR, "quick_brief_sources.md"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Missing sections" not in r.stdout


def test_references_twin_one_rename_error():
    """A '## References' report fails with exactly one error item: the
    shared rename message naming the heading (E3-R1, E3-R2, E3-R10)."""
    r = run_path(os.path.join(SOURCES_DIR, "quick_brief_references.md"))
    assert r.returncode == 1, r.stdout + r.stderr
    items = error_items(r)
    assert len(items) == 1, items
    assert items[0] == (
        'the bibliography heading "## References" is not recognised; '
        'rename it to "## Sources" ("## Bibliography" is still accepted '
        "for older reports)"
    )
    assert "Traceback" not in r.stderr


def test_works_cited_twin_one_rename_error():
    """The '## Works Cited' twin fails the same way, naming its heading."""
    r = run_path(os.path.join(SOURCES_DIR, "quick_brief_works_cited.md"))
    assert r.returncode == 1, r.stdout + r.stderr
    items = error_items(r)
    assert len(items) == 1, items
    assert items[0].startswith('the bibliography heading "## Works Cited"')
    assert 'rename it to "## Sources"' in items[0]


def test_no_bibliography_names_sources_heading():
    """A report with no bibliography heading at all (misnamed or not) is
    told to write '## Sources' (E3-R2)."""
    src = open(os.path.join(SOURCES_DIR, "quick_brief_sources.md")).read()
    body = src.split("## Sources")[0]
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = run_path(path)
        assert r.returncode == 1, r.stdout + r.stderr
        assert "Missing '## Sources' section" in r.stdout
        assert "rename it to" not in r.stdout
    finally:
        os.unlink(path)


def test_search_trail_catalog_passes():
    """E3-R5: the discovery-catalog fixture's audit-trail section is
    '## Search Trail' and passes its format, where 418e47c failed the
    renamed heading with 'Missing sections: Sources Consulted'."""
    path = os.path.join(HERE, "fixtures", "formats", "discovery_catalog.md")
    text = open(path).read()
    assert "## Search Trail" in text
    assert "## Sources Consulted" not in text
    r = run_path(path, fmt="discovery-catalog")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Missing sections" not in r.stdout


def test_legacy_sources_consulted_catalog_still_passes():
    """E3-R5: the legacy twin keeps '## Sources Consulted' and still
    passes its format; the twin file is new, so this fails on 418e47c."""
    path = os.path.join(HERE, "fixtures", "formats",
                        "discovery_catalog_legacy.md")
    text = open(path).read()
    assert "## Sources Consulted" in text
    assert "## Search Trail" not in text
    r = run_path(path, fmt="discovery-catalog")
    assert r.returncode == 0, r.stdout + r.stderr


def test_catalog_with_neither_trail_section_names_search_trail():
    """A catalog with neither '## Search Trail' nor the legacy '##
    Sources Consulted' fails naming only 'Search Trail' — one clear
    error item, no mention of the legacy name (E3-R5, E3-R10)."""
    src = open(os.path.join(HERE, "fixtures", "formats",
                            "discovery_catalog.md")).read()
    body = src.replace("## Search Trail", "## Search Log")
    assert "## Search Trail" not in body
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        items = error_items(r)
        assert items == ["Missing sections: Search Trail"], items
        assert "Traceback" not in r.stderr
    finally:
        os.unlink(path)


def test_subheading_satisfies_neither_gate_nor_inference():
    """OB 3.11 sweep (deferred-work): a '### Search Trail' subheading
    used to pass the section check (the regex matched the trailing hashes
    of '###') while build_render_model's infer_format reads only '##'
    headings — the two disagreed. The check is anchored to exactly two
    hashes, so the subheading fails the gate naming Search Trail and the
    model still infers the comprehensive default; the two agree."""
    src = open(os.path.join(HERE, "fixtures", "formats",
                            "discovery_catalog.md")).read()
    body = src.replace("## Search Trail", "### Search Trail")
    assert "### Search Trail" in body
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        assert "Missing sections: Search Trail" in r.stdout, r.stdout
        assert "Traceback" not in r.stderr
        model = subprocess.run(
            [sys.executable, os.path.join(HERE, "..", "scripts",
                                          "build_render_model.py"),
             "--report", path],
            capture_output=True, text=True)
        assert model.returncode == 0, model.stderr
        assert json.loads(model.stdout)["format"] == "comprehensive-report", \
            model.stdout[:400]
    finally:
        os.unlink(path)


def _catalog_with_trail(trail_block):
    """A temp copy of the discovery-catalog fixture whose '## Search
    Trail' line is replaced by trail_block; run with fmt=discovery-
    catalog through the caller's subprocess, cleaned up by the caller
    via the returned path."""
    src = open(os.path.join(HERE, "fixtures", "formats",
                            "discovery_catalog.md")).read()
    assert "## Search Trail\n" in src, "fixture drift: no trail heading"
    body = src.replace("## Search Trail\n", trail_block, 1)
    f = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False)
    f.write(body)
    f.close()
    return f.name


def _inferred_format(path):
    """build_render_model's format inference for a report path — the
    other heading reader the gate must agree with."""
    model = subprocess.run(
        [sys.executable, os.path.join(HERE, "..", "scripts",
                                      "build_render_model.py"),
         "--report", path],
        capture_output=True, text=True)
    assert model.returncode == 0, model.stderr
    return json.loads(model.stdout)["format"]


def test_fenced_search_trail_fails_naming_search_trail():
    """Entry 4.5 (deferred-work, found by the OB 3.11 review): a '##
    Search Trail' line inside a ``` fence used to pass the section
    check while infer_format never saw it as a heading — the two
    disagreed. The gate now runs on the shared fence mask, so the
    fenced heading fails naming Search Trail and the model still
    infers the comprehensive default; the two agree."""
    path = _catalog_with_trail("```\n## Search Trail\n```\n")
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        assert error_items(r) == ["Missing sections: Search Trail"], r.stdout
        assert "Traceback" not in r.stderr
        assert _inferred_format(path) == "comprehensive-report"
    finally:
        os.unlink(path)


def test_fenced_sources_heading_still_fails():
    """A fenced '## Sources' never satisfied the bibliography rule
    (split_bibliography masks fences), so the report still fails with
    the one "Missing '## Sources' section" error — unchanged by 4.5."""
    src = open(os.path.join(SOURCES_DIR, "quick_brief_sources.md")).read()
    body = src.split("## Sources")[0] + "```\n## Sources\n```\n"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = run_path(path)
        assert r.returncode == 1, r.stdout + r.stderr
        assert error_items(r) == ["Missing '## Sources' section"], r.stdout
        assert "Missing sections" not in r.stdout
    finally:
        os.unlink(path)


def test_fence_inside_a_list_satisfies_neither():
    """A fence indented under a list item holds an indented heading:
    indented lines never match '^##[ \t]+', so the trail heading
    satisfies neither the gate nor inference on either tree (the mask
    only opens fences at column 0; nothing here changes)."""
    path = _catalog_with_trail(
        "- Kept in the run notes:\n\n"
        "  ```text\n"
        "  ## Search Trail\n"
        "  ```\n"
    )
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        assert error_items(r) == ["Missing sections: Search Trail"], r.stdout
        assert _inferred_format(path) == "comprehensive-report"
    finally:
        os.unlink(path)


def test_unclosed_fence_masks_to_end_of_file():
    """An unclosed fence masks to EOF (the shared fence rule), so the
    fenced trail heading fails the gate AND the later '## Bibliography'
    heading is masked too — two error items, not a pass (ad1692e:
    exit 0)."""
    path = _catalog_with_trail("```\n## Search Trail\n")
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        items = error_items(r)
        # The EOF mask also strips the later entries' citations, so
        # two source-count warnings ride along; the two errors are
        # what this test pins.
        assert "Missing sections: Search Trail" in items, r.stdout
        assert "Missing '## Sources' section" in items, r.stdout
    finally:
        os.unlink(path)


def test_tilde_fence_masks_like_backticks():
    """A ~~~ fence with an info string is masked exactly like a ```
    fence: the fenced trail heading satisfies no section check
    (ad1692e: exit 0)."""
    path = _catalog_with_trail("~~~markdown\n## Search Trail\n~~~\n")
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 1, r.stdout + r.stderr
        assert error_items(r) == ["Missing sections: Search Trail"], r.stdout
    finally:
        os.unlink(path)


def test_catalog_with_both_trail_sections_passes():
    """Decision (entry 3.2): a catalog holding both '## Search Trail'
    and a legacy '## Sources Consulted' passes — either heading
    satisfies the presence gate, and no duplicate-section warning
    exists."""
    src = open(os.path.join(HERE, "fixtures", "formats",
                            "discovery_catalog.md")).read()
    body = src.replace(
        "## Search Trail\n",
        "## Search Trail\n\nLegacy mirror kept [1].\n\n"
        "## Sources Consulted\n", 1,
    )
    # Guards so the test cannot degenerate into validating the plain
    # fixture where the heading anchor is absent (418e47c: no Search
    # Trail — the replace is a no-op there, so these asserts fail).
    assert "## Search Trail" in body
    assert body.count("## Sources Consulted") == 1
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = run_path(path, fmt="discovery-catalog")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "Missing sections" not in r.stdout
    finally:
        os.unlink(path)


def test_search_trail_never_stands_in_for_bibliography():
    """Entry 3.1's review finding keeps holding under both names: a
    catalog with '## Search Trail', or the legacy '## Sources Consulted',
    but no bibliography heading at all is told to write '## Sources' —
    neither trail heading ever satisfies it."""
    for name, heading in (("discovery_catalog.md", "## Search Trail"),
                          ("discovery_catalog_legacy.md",
                           "## Sources Consulted")):
        src = open(os.path.join(HERE, "fixtures", "formats", name)).read()
        body = src.split("## Bibliography")[0]
        assert heading in body, name
        with tempfile.NamedTemporaryFile("w", suffix=".md",
                                         delete=False) as f:
            f.write(body)
            path = f.name
        try:
            r = run_path(path, fmt="discovery-catalog")
            assert r.returncode == 1, (name, r.stdout + r.stderr)
            assert error_items(r) == ["Missing '## Sources' section"], name
        finally:
            os.unlink(path)


def test_code_span_citation_not_counted():
    """A citation inside a code span is not a body citation, so its entry
    must surface as uncited (shared rule: code excluded)."""
    src = open(os.path.join(FIX, "report_uncited_entry.md")).read()
    body = src.replace(
        "A third cohort series reports intermediate effects that shrink "
        "with better controls [3].",
        "A third cohort series reports intermediate effects that shrink "
        "with better controls `[3]`.",
    )
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", path,
             "--format", "comprehensive-report"],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "never cited in the body): [3], [4]" in r.stdout
    finally:
        os.unlink(path)


def test_body_phrase_needs_whole_tokens():
    """A substring crossing token boundaries is not coverage: prose about
    'screen timeout policies' must not cover the facet 'screen time'."""
    text = open(os.path.join(FIX, "report_uncovered_facet.md")).read()
    body = text.replace(
        "### Facet: effect size of screen time on attention\n\n"
        "The strongest case for real harm assembles the cohort evidence "
        "with consistent direction across instruments [1]. The strongest "
        "case for null assembles the controlled studies where effects "
        "vanish under covariate adjustment [2].",
        "### The camps\n\n"
        "Screen timeout policies varied by district, and the camps read "
        "the same cohorts differently [1] [2].",
    )
    assert body != text, "fixture drift: perspectives subsection not found"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write('{"version": "1.0", "query": "q", "mode": "deep", '
                '"contested_facets": ["screen time"]}')
        mpath = f.name
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", path,
             "--format", "comprehensive-report", "--manifest", mpath],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "does not cover" in r.stdout and "screen time" in r.stdout
    finally:
        os.unlink(path)
        os.unlink(mpath)


def _uncovered(facets, headings, text=""):
    sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
    from validate_report import ReportValidator
    return ReportValidator._uncovered_facets(facets, text, headings)


def test_facet_label_covers_paraphrased_facet():
    """Real-report shape (a11y and PS runs, 2026-10/11): a long question-
    form facet, paraphrased in a '### Facet N:' heading, is covered by its
    explicit ordinal label. Unlabelled, the same paraphrase is not."""
    facet = ("Whether a PlayStation can join the home server with NO inbound "
             "port and NO third-party tunnel by riding Xbox Live / NetherNet "
             "relays (community hope vs. documented NetherNet architecture)")
    other = "Whether playit.gg's free tier is sound as the primary exposure"
    heads = ["Facet 1: Can Xbox Live relays replace the public endpoint entirely?",
             "Facet 2: Is playit.gg's free tier sound as the primary exposure?"]
    assert _uncovered([facet, other], heads) == []
    assert _uncovered([facet, other],
                      [h.split(": ", 1)[1] for h in heads]) == [facet]


def test_facet_parenthetical_gloss_ignored():
    """A '(x vs y framings)' gloss frames the sides; it is not part of the
    facet's name, so a heading naming the facet covers it."""
    facet = ("How much of WCAG conformance automated testing covers "
             "(issue-volume vs criterion-coverage framings)")
    assert _uncovered([facet], ["How much of WCAG conformance can "
                                "automated testing cover?"]) == []


def test_one_heading_covers_one_facet():
    """Two facets differing in one key word and one heading for only one
    of them: the other stays uncovered (no double counting)."""
    facets = ["Economic impact on workers", "Economic impact on consumers"]
    assert _uncovered(facets, ["Economic impact on consumers"]) == \
        ["Economic impact on workers"]
    assert _uncovered(facets, ["Economic impact on consumers",
                               "Economic impact on workers"]) == []


def test_out_of_range_or_duplicate_label_does_not_cover():
    assert _uncovered(["Alpha topic", "Beta topic"],
                      ["Facet 3: x", "Facet 1: y"]) == ["Beta topic"]
    assert _uncovered(["Alpha topic", "Beta topic"],
                      ["Facet 1: x", "Facet 1: y"]) == ["Beta topic"]


def test_facet_label_end_to_end_and_hint():
    """Through the CLI: '### Facet 2:' covers the second facet; without
    it, the error names the facet and says how to label it."""
    text = open(os.path.join(FIX, "report_uncovered_facet.md")).read()
    add = ("### Facet 2: Do the cohorts agree with each other?\n\n"
           "The replication camp's strongest case rests on the second cohort [2].\n\n"
           "## Limitations")
    body = text.replace("## Limitations", add, 1)
    assert body != text, "fixture drift: Limitations heading not found"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", path,
             "--format", "comprehensive-report",
             "--manifest", os.path.join(FIX, "manifest_two_facets.json")],
            capture_output=True, text=True,
        )
        assert r.returncode == 0, r.stdout + r.stderr
    finally:
        os.unlink(path)
    r = run("report_uncovered_facet.md", manifest="manifest_two_facets.json")
    assert "labelled '### Facet N: ...' in manifest order" in r.stdout


def _run_with_manifest(manifest_text, report="report_uncovered_facet.md",
                       fmt="comprehensive-report"):
    """validate_report on a fixture report with an inline manifest."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(manifest_text)
        mpath = f.name
    try:
        return subprocess.run(
            [sys.executable, SCRIPT, "--report", os.path.join(FIX, report),
             "--format", fmt, "--manifest", mpath],
            capture_output=True, text=True,
        )
    finally:
        os.unlink(mpath)


def note_lines(r):
    return [l for l in r.stderr.splitlines() if l.startswith("NOTE:")]


def test_unrecorded_null_facets_note():
    """Null contested_facets on a comprehensive run (entry 2.6): one NOTE
    line on stderr naming set-contested-facets and --none; a warning —
    the exit code stays what it was without the NOTE."""
    r = _run_with_manifest('{"version": "1.0", "query": "q", "mode": "deep", '
                           '"format": "comprehensive-report", '
                           '"contested_facets": null}')
    assert r.returncode == 0, r.stdout + r.stderr
    notes = note_lines(r)
    assert len(notes) == 1, r.stderr
    assert "set-contested-facets" in notes[0]
    assert "--none" in notes[0]
    assert "not recorded" in notes[0]
    # Names the manifest's own folder, so the command runs as printed.
    run_dir = os.path.realpath(tempfile.gettempdir())
    assert f"--dir {run_dir} " in notes[0], notes[0]


def test_unrecorded_missing_key_note():
    """A manifest with no contested_facets key at all (pre-2.5 manifests)
    gets the same NOTE; with no manifest format the CLI --format (here
    the comprehensive-report default) decides."""
    r = _run_with_manifest('{"version": "1.0", "query": "q", "mode": "deep"}')
    assert r.returncode == 0, r.stdout + r.stderr
    notes = note_lines(r)
    assert len(notes) == 1, r.stderr
    assert "set-contested-facets" in notes[0]


def test_empty_list_is_an_answer_no_note():
    """[] is an answered "none", not an unrecorded question: no NOTE, and
    the run passes as before."""
    r = _run_with_manifest('{"version": "1.0", "query": "q", "mode": "deep", '
                           '"format": "comprehensive-report", '
                           '"contested_facets": []}')
    assert r.returncode == 0, r.stdout + r.stderr
    assert note_lines(r) == []


def test_recorded_facets_no_note_exit_unchanged():
    """Non-empty facets keep the 246b55c gate behavior and never print
    the unrecorded NOTE."""
    r = run("report_uncovered_facet.md", manifest="manifest_two_facets.json")
    assert r.returncode == 1, r.stdout + r.stderr
    assert note_lines(r) == []


def test_other_format_no_note():
    """A quick-brief run is never asked the facets question."""
    m = ('{"version": "1.0", "query": "q", "mode": "deep", '
         '"format": "quick-brief", "contested_facets": null}')
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(m)
        mpath = f.name
    quick = os.path.join(HERE, "fixtures", "formats", "quick_brief.md")
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", quick,
             "--format", "quick-brief", "--manifest", mpath],
            capture_output=True, text=True,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert note_lines(r) == []
    finally:
        os.unlink(mpath)


def test_manifest_format_beats_cli_format():
    """The manifest is the run's record: a comprehensive-report manifest
    gets the NOTE even when the CLI says quick-brief."""
    m = ('{"version": "1.0", "query": "q", "mode": "deep", '
         '"format": "comprehensive-report", "contested_facets": null}')
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(m)
        mpath = f.name
    quick = os.path.join(HERE, "fixtures", "formats", "quick_brief.md")
    try:
        r = subprocess.run(
            [sys.executable, SCRIPT, "--report", quick,
             "--format", "quick-brief", "--manifest", mpath],
            capture_output=True, text=True,
        )
        notes = note_lines(r)
        assert len(notes) == 1, r.stderr
        assert "set-contested-facets" in notes[0]
    finally:
        os.unlink(mpath)


# --- The source-floor flip (E1-R1): fail, escape, record -------------

def _floor_run(report="report_below_floor.md", fmt="comprehensive-report",
               manifest=None, allow=None):
    """validate_report on a below-floor fixture, with the escape flag
    and an optional manifest (a real path: the escape's qa_notes write
    lands in the manifest's own folder)."""
    cmd = [sys.executable, SCRIPT, "--report", os.path.join(FIX, report),
           "--format", fmt]
    if manifest is not None:
        cmd += ["--manifest", manifest]
    if allow is not None:
        cmd += ["--allow-below-floor", allow]
    return subprocess.run(cmd, capture_output=True, text=True)


def _manifest_dir(qa_notes, fmt="comprehensive-report"):
    """A temp run dir holding run_manifest.json (contested_facets
    answered 'none', so no NOTE rides along; qa_notes always written,
    null included, so 'set when null' and 'no write' are observable);
    returns its path."""
    tmp = tempfile.mkdtemp(prefix="floor_escape_")
    mpath = os.path.join(tmp, "run_manifest.json")
    manifest = {"version": "1.0", "query": "q", "mode": "deep",
                "format": fmt, "contested_facets": [],
                "qa_notes": qa_notes}
    with open(mpath, "w") as f:
        json.dump(manifest, f)
    return mpath


def _read_manifest(mpath):
    with open(mpath) as f:
        return json.load(f)


def test_below_floor_fails_naming_count_format_floor():
    """E1-R1: a below-floor bibliography fails (exit 1) with one error
    naming the count, the format, the floor and the escape."""
    r = _floor_run()
    assert r.returncode == 1, r.stdout + r.stderr
    items = error_items(r)
    floor_errors = [i for i in items
                    if i.startswith("Only 2 sources for "
                                    "comprehensive-report (floor: ≥10)")]
    assert len(floor_errors) == 1, items
    assert "--allow-below-floor" in floor_errors[0], floor_errors
    assert "Traceback" not in r.stderr


def test_escape_passes_with_unrecorded_warn():
    """--allow-below-floor without --manifest: exit 0, the WARN names
    the count, format, floor and reason, and says it is unrecorded."""
    r = _floor_run(allow="reason")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Only 2 sources for comprehensive-report (floor: ≥10)" in r.stdout
    assert "below floor justified: reason" in r.stdout
    assert "unrecorded" in r.stdout
    assert "ERRORS" not in r.stdout


def test_escape_sets_qa_notes_when_null():
    """With a manifest whose qa_notes is null, the escape records
    'below floor justified: <reason>' — key order preserved, atomic (no
    temp file left behind), and the WARN names the reason."""
    mpath = _manifest_dir(qa_notes=None)
    try:
        r = _floor_run(manifest=mpath, allow="reason")
        assert r.returncode == 0, r.stdout + r.stderr
        manifest = _read_manifest(mpath)
        assert manifest["qa_notes"] == "below floor justified: reason"
        assert list(manifest) == ["version", "query", "mode", "format",
                                  "contested_facets", "qa_notes"]
        assert os.listdir(os.path.dirname(mpath)) == ["run_manifest.json"]
        assert "below floor justified: reason" in r.stdout
        assert "unrecorded" not in r.stdout
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


def test_escape_appends_qa_notes_after_semicolon():
    """A manifest whose qa_notes is already a string keeps it: the note
    is appended after '; ' (the exit-4 note's rule)."""
    mpath = _manifest_dir(qa_notes="citations not checked: no network")
    try:
        r = _floor_run(manifest=mpath, allow="reason")
        assert r.returncode == 0, r.stdout + r.stderr
        manifest = _read_manifest(mpath)
        assert manifest["qa_notes"] == (
            "citations not checked: no network; "
            "below floor justified: reason"
        )
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


def test_escape_records_the_note_once_across_re_runs():
    """Idempotency (the exit-4 note's rule ends 'do not add them a
    second time'): a second escape run on the same manifest leaves
    qa_notes holding the note exactly once — the append is skipped —
    and the WARN still prints on the re-run."""
    mpath = _manifest_dir(qa_notes="citations not checked: no network")
    try:
        first = _floor_run(manifest=mpath, allow="reason")
        assert first.returncode == 0, first.stdout + first.stderr
        second = _floor_run(manifest=mpath, allow="reason")
        assert second.returncode == 0, second.stdout + second.stderr
        manifest = _read_manifest(mpath)
        assert manifest["qa_notes"] == (
            "citations not checked: no network; "
            "below floor justified: reason"
        )
        assert manifest["qa_notes"].count("below floor justified") == 1
        assert "below floor justified: reason" in second.stdout
        assert "unrecorded" not in second.stdout
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


# --- story 7.3 (E7-R3): the recorded note is matched by its prefix -------

EXIT4_NOTE = "citations not checked: no network"
RECORDED_WARN = ("Only 2 sources for comprehensive-report (floor: ≥10) — "
                 "{note} (recorded in run_manifest.json qa_notes)")
NOT_WRITTEN = ("(not written: an earlier below-floor justification is "
               "already recorded in run_manifest.json qa_notes and stands)")


def _bytes(mpath):
    with open(mpath, "rb") as f:
        return f.read()


def test_escape_reason_with_semicolon_is_recorded_once():
    """E7-R3 (F-SEMI), the retrospective's reproduction: the reason holds
    '; ', so on dfd51c6 the note never equalled a ';'-split segment of
    qa_notes and the second run appended it again. A segment beginning
    'below floor justified:' is now the note whichever reason follows:
    two runs leave the exact string, the justification once, and the WARN
    — naming the reason, saying it is recorded — on both."""
    mpath = _manifest_dir(qa_notes=EXIT4_NOTE)
    try:
        note = "below floor justified: pilot run; two seed sources"
        first = _floor_run(manifest=mpath, allow="pilot run; two seed sources")
        assert first.returncode == 0, first.stdout + first.stderr
        assert RECORDED_WARN.format(note=note) in first.stdout, first.stdout
        written = _bytes(mpath)
        second = _floor_run(manifest=mpath, allow="pilot run; two seed sources")
        assert second.returncode == 0, second.stdout + second.stderr
        assert RECORDED_WARN.format(note=note) in second.stdout, second.stdout
        for r in (first, second):
            assert "unrecorded" not in r.stdout
            assert "Traceback" not in r.stderr
        assert _bytes(mpath) == written, "the re-run wrote the manifest"
        qa_notes = _read_manifest(mpath)["qa_notes"]
        assert qa_notes == f"{EXIT4_NOTE}; {note}", qa_notes
        assert qa_notes.count("below floor justified") == 1, qa_notes
        assert os.listdir(os.path.dirname(mpath)) == ["run_manifest.json"]
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


def test_escape_reason_ending_in_semicolon_is_recorded_once():
    """E7-R3: a reason that ends in ';' (and the bare ';' itself) never
    survived the old strip-and-compare — the note's last segment strips
    to less than the note — so a re-run appended it again. From a null
    qa_notes the first run sets the note (set-when-null); the second
    leaves the file as it is, and the WARN prints on both."""
    for reason in ("only two seed sources;", "pilot; run;", ";"):
        mpath = _manifest_dir(qa_notes=None)
        try:
            note = f"below floor justified: {reason}"
            first = _floor_run(manifest=mpath, allow=reason)
            assert first.returncode == 0, first.stdout + first.stderr
            written = _bytes(mpath)
            second = _floor_run(manifest=mpath, allow=reason)
            assert second.returncode == 0, second.stdout + second.stderr
            for r in (first, second):
                assert RECORDED_WARN.format(note=note) in r.stdout, (
                    reason, r.stdout)
                assert "unrecorded" not in r.stdout
            assert _bytes(mpath) == written, (reason, "the re-run wrote")
            qa_notes = _read_manifest(mpath)["qa_notes"]
            assert qa_notes == note, (reason, qa_notes)
            assert qa_notes.count("below floor justified") == 1, qa_notes
            assert os.listdir(os.path.dirname(mpath)) == ["run_manifest.json"]
        finally:
            os.unlink(mpath)
            os.rmdir(os.path.dirname(mpath))


def test_escape_rerun_with_another_reason_writes_nothing_and_warns():
    """E7-R3 rule 2: a prior justification is recognised by its prefix,
    so a re-run with a different reason writes nothing — the first
    recorded reason stands (one justification per run) — and still
    passes with its own WARN, which names the reason given now and says
    it was not written. On dfd51c6 the second reason was appended as a
    second justification."""
    mpath = _manifest_dir(qa_notes=EXIT4_NOTE)
    try:
        first = _floor_run(manifest=mpath, allow="pilot run")
        assert first.returncode == 0, first.stdout + first.stderr
        assert RECORDED_WARN.format(
            note="below floor justified: pilot run") in first.stdout
        written = _bytes(mpath)
        second = _floor_run(manifest=mpath, allow="two seed sources")
        assert second.returncode == 0, second.stdout + second.stderr
        assert _bytes(mpath) == written, "the re-run wrote the manifest"
        assert _read_manifest(mpath)["qa_notes"] == (
            f"{EXIT4_NOTE}; below floor justified: pilot run"
        )
        assert ("Only 2 sources for comprehensive-report (floor: ≥10) — "
                "below floor justified: two seed sources "
                + NOT_WRITTEN) in second.stdout, second.stdout
        assert "unrecorded" not in second.stdout
        assert "Traceback" not in second.stderr
        assert os.listdir(os.path.dirname(mpath)) == ["run_manifest.json"]
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


def test_broken_manifest_fails_the_escape():
    """A manifest that cannot be parsed fails the escape (exit 1, the
    justification could not be recorded) with a 'Cannot read manifest'
    error."""
    tmp = tempfile.mkdtemp(prefix="floor_broken_")
    mpath = os.path.join(tmp, "run_manifest.json")
    with open(mpath, "w") as f:
        f.write("not json")
    try:
        r = _floor_run(manifest=mpath, allow="reason")
        assert r.returncode == 1, r.stdout + r.stderr
        assert any(i.startswith("Cannot read manifest")
                   for i in error_items(r)), r.stdout
        assert "Traceback" not in r.stderr
    finally:
        os.unlink(mpath)
        os.rmdir(tmp)


def test_empty_reason_is_a_usage_error():
    """--allow-below-floor "" exits 2 (argparse convention)."""
    r = _floor_run(allow="")
    assert r.returncode == 2, (r.returncode, r.stdout + r.stderr)
    assert "non-empty reason" in r.stderr


def test_at_floor_no_warning_and_no_write():
    """quick_brief.md (3/3, at floor): exit 0 with the flag given, no
    floor warning, and qa_notes stays null — nothing is written."""
    mpath = _manifest_dir(qa_notes=None, fmt="quick-brief")
    try:
        quick = os.path.join(HERE, "fixtures", "formats", "quick_brief.md")
        cmd = [sys.executable, SCRIPT, "--report", quick,
               "--format", "quick-brief", "--manifest", mpath,
               "--allow-below-floor", "not needed"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "(floor:" not in r.stdout
        assert "below floor" not in r.stdout
        assert _read_manifest(mpath)["qa_notes"] is None
        assert os.listdir(os.path.dirname(mpath)) == ["run_manifest.json"]
    finally:
        os.unlink(mpath)
        os.rmdir(os.path.dirname(mpath))


if __name__ == "__main__":
    test_uncited_entry_fails_naming_entry()
    test_year_brackets_are_not_citations()
    test_appendix_citation_counts_as_cited()
    test_uncovered_facet_fails_naming_facet()
    test_covered_facet_passes()
    test_no_positional_fallback()
    test_sources_alias_bibliography_parses()
    test_sources_heading_fixture_passes()
    test_references_twin_one_rename_error()
    test_works_cited_twin_one_rename_error()
    test_no_bibliography_names_sources_heading()
    test_search_trail_catalog_passes()
    test_legacy_sources_consulted_catalog_still_passes()
    test_catalog_with_neither_trail_section_names_search_trail()
    test_subheading_satisfies_neither_gate_nor_inference()
    test_fenced_search_trail_fails_naming_search_trail()
    test_fenced_sources_heading_still_fails()
    test_fence_inside_a_list_satisfies_neither()
    test_unclosed_fence_masks_to_end_of_file()
    test_tilde_fence_masks_like_backticks()
    test_catalog_with_both_trail_sections_passes()
    test_search_trail_never_stands_in_for_bibliography()
    test_code_span_citation_not_counted()
    test_body_phrase_needs_whole_tokens()
    test_facet_label_covers_paraphrased_facet()
    test_facet_parenthetical_gloss_ignored()
    test_one_heading_covers_one_facet()
    test_out_of_range_or_duplicate_label_does_not_cover()
    test_facet_label_end_to_end_and_hint()
    test_unrecorded_null_facets_note()
    test_unrecorded_missing_key_note()
    test_empty_list_is_an_answer_no_note()
    test_recorded_facets_no_note_exit_unchanged()
    test_other_format_no_note()
    test_manifest_format_beats_cli_format()
    test_below_floor_fails_naming_count_format_floor()
    test_escape_passes_with_unrecorded_warn()
    test_escape_sets_qa_notes_when_null()
    test_escape_appends_qa_notes_after_semicolon()
    test_escape_records_the_note_once_across_re_runs()
    test_escape_reason_with_semicolon_is_recorded_once()
    test_escape_reason_ending_in_semicolon_is_recorded_once()
    test_escape_rerun_with_another_reason_writes_nothing_and_warns()
    test_broken_manifest_fails_the_escape()
    test_empty_reason_is_a_usage_error()
    test_at_floor_no_warning_and_no_write()
    print("all 46 validate_report tests ran and passed")
