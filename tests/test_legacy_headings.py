#!/usr/bin/env python3
"""Twin-parity tests for the Sources and legacy headings (entry 3.10,
E3-R2/E3-R3/E3-R10).

Every fixture family under tests/fixtures/sources_heading/ runs the whole
Phase 8 gate chain offline — in its own temp run dir, sources registered,
network mocked — plus every other bibliography reader a
`grep -l -i bibliography scripts/*.py` finds (md_to_html.py,
readability_window_check.py; research_engine.py only mentions the
subcommand in a usage string and never reads a report, recorded in the
plan). Each heading variant of a family must give every gate the same
exit code and byte-equal stdout/stderr/artifacts once the two heading
lines, the run-dir path and extraction timestamps are normalised. One
intended difference, named here: renumber-report keeps the report's own
`## Sources` / `## Bibliography` heading as written (E3-R3), pinned
directly. A `## References` run stops at renumber-report with the one
shared rename message (E3-R1) and verify_citations.py reports the same
message before any network call.

Offline: urlopen is patched with canned routes; nothing writes inside
the repo. Run: python3 tests/test_legacy_headings.py
"""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
FIXDIR = os.path.join(HERE, "fixtures", "sources_heading")

sys.path.insert(0, SCRIPTS)
import build_render_model  # noqa: E402
import check_theme  # noqa: E402
import citation_manager  # noqa: E402
import extract_claims  # noqa: E402
import md_to_html  # noqa: E402
import readability_check  # noqa: E402
import readability_window_check  # noqa: E402
import render_deck  # noqa: E402
import render_pptx  # noqa: E402
import render_report  # noqa: E402
import validate_report  # noqa: E402
import verify_citations  # noqa: E402
import verify_citations_v2  # noqa: E402
import verify_claim_support  # noqa: E402
import verify_html  # noqa: E402
from bibliography import rename_message  # noqa: E402

MODULES = {
    "assign": citation_manager,
    "extract": extract_claims,
    "link": verify_claim_support,
    "renumber": citation_manager,
    "export-bibliography": citation_manager,
    "verify": verify_claim_support,
    "validate": validate_report,
    "readability": readability_check,
    "verify_citations": verify_citations,
    "verify_citations_v2": verify_citations_v2,
    "build_render_model": build_render_model,
    "render_report": render_report,
    "verify_html": verify_html,
    "check_theme": check_theme,
    "render_deck": render_deck,
    "render_pptx": render_pptx,
    "md_to_html": md_to_html,
    "readability_window": readability_window_check,
}


# ---------------------------------------------------------------------------
# Canned network: every fixture URL answers 200 with a page whose text
# holds the family's stored evidence quote (v2 fidelity).
# ---------------------------------------------------------------------------

def _page(quote: str) -> bytes:
    return f"<html><body><p>{quote}</p></body></html>".encode("utf-8")


# family -> {format, init mode, fixtures, sources in fixture numbering
# order: (raw_url, author, title, year, evidence quote)}
FAMILIES = {
    "quick_brief": {
        "format": "quick-brief",
        "mode": "quick",
        "fixtures": ["quick_brief_sources.md", "quick_brief_bibliography.md"],
        "sources": [
            ("https://example.org/drip-water-use", "Merriam, L.",
             "Drip versus sprinkler water use in small plots", "2024",
             "Drip lines cut water use by thirty to fifty percent in "
             "comparable plots across two seasons."),
            ("https://example.org/foliar-disease", "Okafor, T.",
             "Foliar disease under overhead watering", "2023",
             "Overhead watering raised leaf disease reports in humid "
             "weeks compared with drip lines."),
            ("https://example.org/drip-trial", "Vance, P.",
             "A community garden's two-season drip trial", "2025",
             "The trial garden reported healthier tomatoes and half the "
             "watering labour after switching to drip."),
        ],
    },
    "comprehensive": {
        "format": "comprehensive-report",
        "mode": "standard",
        "fixtures": ["comprehensive_sources.md",
                     "comprehensive_bibliography.md"],
        "sources": [
            ("https://example.org/roof-catchment", "Meridian Water District",
             "Roof catchment yield for small buildings", "2024",
             "A sixty square metre shed roof yielded twenty-nine thousand "
             "litres in a year of average rainfall."),
            ("https://example.org/rainfall-records", "Meridian Water District",
             "Annual rainfall records for the eastern valleys", "2024",
             "Annual rainfall over the eastern valleys averaged six "
             "hundred and four millimetres in 2024."),
            ("https://example.org/tank-sizing", "Lindqvist, A.",
             "Storage sizing for seasonal supply", "2022",
             "A four thousand litre tank covered dry-season watering for "
             "plots up to two hundred square metres."),
            ("https://example.org/first-flush", "Rahman, S.",
             "First-flush diverters and water quality", "2021",
             "Discarding the first millimetre of runoff removed most leaf "
             "litter and bird droppings from stored water."),
            ("https://example.org/grant-programme", "Municipal Green Grant Office",
             "Green grant programme guidance for community groups", "2025",
             "Community groups may request up to four thousand euros "
             "toward water storage."),
            ("https://example.org/two-season-trial", "Alderton, R.",
             "A community garden's two-season irrigation trial", "2025",
             "The trial garden reported healthier tomatoes and half the "
             "watering labour after switching to drip."),
            ("https://example.org/water-quality-tests", "Duarte, C.",
             "Water quality tests on harvested rainwater", "2026",
             "Harvested rainwater met irrigation standards for lead and "
             "bacteria in every test performed."),
            ("https://example.org/drip-water-study", "Merriam, L.",
             "Drip versus sprinkler water use in small plots", "2024",
             "Drip lines cut water use by thirty to fifty percent in "
             "comparable plots."),
            ("https://example.org/mulch-trial", "Vance, P.",
             "Mulch depth and evaporation losses", "2023",
             "A seven centimetre straw mulch cut evaporation losses by "
             "roughly two fifths."),
            ("https://example.org/mosquito-control", "Brennan, K.",
             "Mosquito control in open storage tanks", "2022",
             "Fine mesh covers and a monthly bacillus treatment kept "
             "mosquito larvae out of open tanks."),
        ],
    },
    "catalog": {
        "format": "discovery-catalog",
        "mode": "quick",
        "fixtures": ["catalog_search_trail_sources.md",
                     "catalog_search_trail_bibliography.md",
                     "catalog_sources_consulted_sources.md",
                     "catalog_sources_consulted_bibliography.md"],
        # strict-parity groups (same trail name); across groups the two
        # trail names are different WORDS, so readability_check's
        # textstat grades may differ by hundredths (see INTENDED_DIFFS)
        "groups": [["catalog_search_trail_sources.md",
                    "catalog_search_trail_bibliography.md"],
                   ["catalog_sources_consulted_sources.md",
                    "catalog_sources_consulted_bibliography.md"]],
        "sources": [
            ("https://github.com/laurent22/joplin", "GitHub",
             "Joplin repo metrics", "2026",
             "Joplin held 48,000 stars with a release two weeks old at "
             "the snapshot date."),
            ("https://github.com/obsidianmd/obsidian-releases", "GitHub",
             "Obsidian.md repo metrics", "2026",
             "The Obsidian mirror carried 9,200 stars and a release in "
             "the first week of October."),
            ("https://github.com/zadam/trilium", "GitHub",
             "Trilium Notes repo metrics", "2026",
             "Trilium Notes showed 28,000 stars and commits in the last "
             "week of September."),
            ("https://repology.org/project/joplin", "Repology",
             "Joplin packaging", "2026",
             "Repology listed Joplin packaging in four distributions."),
            ("https://repology.org/project/joplin/versions", "Repology",
             "Joplin packaging across distributions", "2026",
             "Joplin versions appeared across four distributions in the "
             "Repology index."),
            ("https://github.com/awesome-selfhosted/awesome-selfhosted",
             "awesome-selfhosted", "Note-taking section", "2026",
             "The awesome-selfhosted note-taking section names Joplin "
             "first among editors."),
            ("https://example.org/tool-catalog", "tool-catalog dataset",
             "Note-taking category", "2026",
             "The tool-catalog dataset note-taking category lists eight "
             "candidates."),
            ("https://github.com/awesome-selfhosted/awesome-selfhosted-data",
             "awesome-selfhosted-data", "Joplin YAML entry", "2026",
             "The awesome-selfhosted-data YAML entry records Joplin's "
             "license and repository."),
        ],
    },
}

ROUTES = {
    src[0]: (200, _page(src[4]))
    for fam in FAMILIES.values()
    for src in fam["sources"]
}


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body, self.status = body, status

    def read(self, n: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeUrlopen:
    """url -> (status, body); status >= 400 raises HTTPError. Records
    every call so tests can prove no network call happened."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append(url)
        status, body = self.routes.get(url, (404, b""))
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "canned error",
                                         None, None)
        return FakeResponse(body, status)


# ---------------------------------------------------------------------------
# Normalisation: the run dir path, ISO timestamps (extraction_id,
# registered_at) and the two heading-name pairs collapse to tokens. The
# trail pair is replaced first so '## Sources Consulted' never feeds the
# '## Sources' rule. Names are replaced, never removed, so a gate that
# mentions a heading on one twin only still differs.
# ---------------------------------------------------------------------------

_TS_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")


def normalize(text: str, run_dir: str) -> str:
    text = text.replace(run_dir, "<RUN>")
    text = _TS_RE.sub("<TS>", text)
    # the trail pair first, bare bigram included (the render model stores
    # section headings without their hashes); never a bare 'Sources'
    # alone — too common a word to collapse
    text = text.replace("Sources Consulted", "<TRAILHEADING>")
    text = text.replace("Search Trail", "<TRAILHEADING>")
    text = text.replace("## Bibliography", "<BIBHEADING>")
    text = text.replace("## Sources", "<BIBHEADING>")
    return text


def run_gate(module, argv, fake=None):
    """Run one gate's main() in-process; return (exit_code, stdout, stderr).

    The network is always mocked: a recording FakeUrlopen over ROUTES by
    default, or the given fake — a test that leaks a real fetch fails
    offline instead of reaching the network."""
    out, err = io.StringIO(), io.StringIO()
    old_argv, sys.argv = sys.argv, argv
    patcher = unittest.mock.patch(
        "urllib.request.urlopen",
        fake if fake is not None else FakeUrlopen(ROUTES))
    try:
        with patcher, \
                unittest.mock.patch("time.sleep", lambda s: None), \
                warnings.catch_warnings(), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            # a GC-timed ResourceWarning from a renderer's css read is
            # harness noise, not gate output; it must not break parity
            warnings.simplefilter("ignore", ResourceWarning)
            try:
                ret = module.main()
                code = 0 if ret is None else ret
            except SystemExit as e:
                code = e.code if e.code is not None else 0
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), err.getvalue()


class VariantRun:
    """One fixture's full offline gate run, in its own temp run dir."""

    def __init__(self, fixture: str, spec: dict):
        self.fixture = fixture
        self.spec = spec
        self.dir = tempfile.mkdtemp(prefix="legacy_headings_")
        self.report = os.path.join(self.dir, "report.md")
        self.manifest = os.path.join(self.dir, "run_manifest.json")
        c, _, e = run_gate(citation_manager, [
            "citation_manager", "init-run", "--out-dir", self.dir,
            "--query", "source heading parity", "--mode", spec["mode"]])
        assert c == 0, e
        for raw_url, author, title, year, _quote in spec["sources"]:
            c, o, e = run_gate(citation_manager, [
                "citation_manager", "register-source", "--dir", self.dir,
                "--json", json.dumps({"raw_url": raw_url, "title": title,
                                      "authors": [author], "year": year})])
            assert c == 0, e
        c, _, e = run_gate(citation_manager, [
            "citation_manager", "assign-display-numbers", "--dir", self.dir])
        assert c == 0, e
        shutil.copy(os.path.join(FIXDIR, fixture), self.report)
        with open(os.path.join(self.dir, "evidence.jsonl"), "w",
                  encoding="utf-8") as f:
            for i, src in enumerate(spec["sources"], 1):
                f.write(json.dumps({
                    "evidence_id": f"ev_{i:03}",
                    "source_id": self.source_id(src[0]),
                    "quote": src[4],
                    "evidence_type": "direct_quote",
                }) + "\n")

    def source_id(self, raw_url: str) -> str:
        with open(os.path.join(self.dir, "sources.jsonl"),
                  encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if row.get("raw_url") == raw_url:
                    return row["source_id"]
        raise AssertionError(f"{raw_url} not registered")

    # (step name, module key, extra argv builder) in run order — the
    # documented chain first, then the extra bibliography readers.
    def argv_for(self, key: str):
        d, r, m, fmt = self.dir, self.report, self.manifest, \
            self.spec["format"]
        html = os.path.join(d, "report.html")
        deck = os.path.join(d, "deck.html")
        pptx = os.path.join(d, "deck.pptx")
        return {
            "assign": ["assign-display-numbers", "--dir", d],
            "extract": ["extract", "--report", r, "--dir", d],
            "link": ["link", "--dir", d],
            "renumber": ["renumber-report", "--dir", d],
            "export-bibliography": ["export-bibliography", "--dir", d,
                                    "--style", "markdown"],
            "verify": ["verify", "--dir", d, "--strict"],
            "validate": ["--report", r, "--format", fmt, "--manifest", m],
            "readability": [r],
            "verify_citations": ["--report", r],
            "verify_citations_v2": ["--dir", d],
            "build_render_model": ["--report", r],
            "render_report": ["--report", r, "--manifest",
                              m, "--format", fmt, "--out", html],
            "verify_html": ["--html", html, "--md", r],
            "check_theme": [html],
            "render_deck": ["--report", r, "--out", deck],
            "render_pptx": ["--report", r, "--out", pptx],
            "md_to_html": [r],
            "readability_window": ["--bad", r, "--good", r],
        }[key]

    CHAIN = ["assign", "extract", "link", "renumber", "export-bibliography",
             "extract", "link", "verify", "validate", "readability",
             "verify_citations", "verify_citations_v2",
             "build_render_model", "render_report", "verify_html",
             "check_theme", "render_deck", "render_pptx", "md_to_html"]

    def run_step(self, key: str):
        return run_gate(MODULES[key], [key_and_prog(key)] +
                        self.argv_for(key))

    def snapshot(self) -> dict:
        names = ["report.md", "display_numbers.json", "claims.jsonl",
                 "sources.jsonl", "evidence.jsonl", "report.html",
                 "deck.html", "deck.pptx"]
        snap = {"report_raw": self.read("report.md")}
        for name in names:
            path = os.path.join(self.dir, name)
            if not os.path.isfile(path):
                snap[name] = None
                continue
            with open(path, "rb") as f:
                data = f.read()
            if name == "deck.pptx":
                snap[name] = data  # deterministic zip (fixed ZIP_DATE)
            else:
                snap[name] = normalize(data.decode("utf-8"), self.dir)
        return snap

    def read(self, name: str) -> str:
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def run_all(self) -> dict:
        steps = {}
        for key in self.CHAIN:
            code, out, err = self.run_step(key)
            steps[key] = (code, normalize(out, self.dir),
                          normalize(err, self.dir))
        return {"steps": steps, "snapshot": self.snapshot()}

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def key_and_prog(key: str) -> str:
    """sys.argv[0]: a name each script's parser accepts (subcommand
    parsers read their own prog from the subparser)."""
    return {"assign": "citation_manager",
            "renumber": "citation_manager",
            "export-bibliography": "citation_manager",
            "extract": "extract_claims",
            "link": "verify_claim_support",
            "verify": "verify_claim_support"}.get(key, key)


PASS_CODES = {"readability": (0, 2)}  # readability: 2 = warnings only

# Intended twin differences, named in one place (ticket rule):
# 1. renumber-report keeps the report's own '## Sources' / '## Bibliography'
#    heading as written (E3-R3, epic Decision 2026-11-20) — pinned directly
#    by test_bibliography_variant_keeps_its_heading; every other byte of
#    the renumbered report matches (asserted there).
# 2. readability_check's textstat grades measure the body's own words, and
#    '## Search Trail' and '## Sources Consulted' are different words —
#    across trail-name groups the grades may differ by hundredths while
#    the exit code and every verdict stay equal.
TRAIL_TOLERANT_STEPS = {"readability"}
_NUM_EQ_RE = re.compile(r"=-?\d+(?:\.\d+)?")
# Intended difference 3: the trail section's slug feeds extract_claims
# section ids ('search_trail' vs 'sources_consulted') and the claim_id
# hash of every sentence under it — across trail-name groups those ids
# differ while every row's text, type and counts stay equal.
_TRAIL_SLUGS = ("search_trail", "sources_consulted")
_CLAIM_ID_RE = re.compile(r'"claim_id": "[0-9a-f]{16}"')


def _slug_normalize(text: str) -> str:
    for slug in _TRAIL_SLUGS:
        text = text.replace(slug, "<TRAILSLUG>")
    return _CLAIM_ID_RE.sub('"claim_id": "<CLAIMID>"', text)


class FamilyMixin:
    """Shared machinery: run every variant of one family once. Mixed into
    unittest.TestCase subclasses (never collected alone)."""
    FAMILY = None

    @classmethod
    def setUpClass(cls):
        spec = FAMILIES[cls.FAMILY]
        cls.spec = spec
        cls.results = {}
        for fixture in spec["fixtures"]:
            run = VariantRun(fixture, spec)
            try:
                cls.results[fixture] = run.run_all()
            finally:
                run.close()

    def test_every_gate_passed_on_every_variant(self):
        for fixture, result in self.results.items():
            for key, (code, out, err) in result["steps"].items():
                self.assertIn(code, PASS_CODES.get(key, (0,)),
                              f"{fixture}: step {key} exited {code}\n"
                              f"{out}\n{err}")

    def _group_of(self, fixture: str) -> int:
        groups = self.spec.get("groups")
        if not groups:
            return 0
        for i, group in enumerate(groups):
            if fixture in group:
                return i
        raise AssertionError(f"{fixture} in no parity group")

    def _pairs(self):
        """(reference, other) fixture pairs: every variant against the
        family's first, plus every variant against its own parity
        group's first — so same-trail twins are always compared strictly,
        never only through the cross-trail tolerance."""
        fixtures = self.spec["fixtures"]
        pairs = [(fixtures[0], fx) for fx in fixtures[1:]]
        for group in self.spec.get("groups", []):
            pairs += [(group[0], fx) for fx in group[1:]
                      if (group[0], fx) not in pairs]
        return pairs

    def test_all_variants_agree_on_every_gate(self):
        for first_fx, fixture in self._pairs():
            first = self.results[first_fx]
            other = self.results[fixture]
            cross_trail = self._group_of(fixture) != self._group_of(first_fx)
            for key in VariantRun.CHAIN:
                got, want = first["steps"][key], other["steps"][key]
                if cross_trail and key in TRAIL_TOLERANT_STEPS:
                    self.assertEqual(got[0], want[0],  # exit code still
                                     f"{key} exit differs")           # equal
                    self.assertEqual(_NUM_EQ_RE.sub("=<N>", got[1]),
                                     _NUM_EQ_RE.sub("=<N>", want[1]),
                                     f"{key} differs between {first_fx} "
                                     f"and {fixture}")
                    self.assertEqual(got[2], want[2])
                    continue
                self.assertEqual(got, want,
                                 f"{key} differs between {first_fx} and "
                                 f"{fixture}")
            for name, data in first["snapshot"].items():
                if name == "report_raw":
                    continue  # holds the heading line: intended
                    # difference 1, pinned by
                    # test_bibliography_variant_keeps_its_heading against
                    # the normalised report.md above
                other_data = other["snapshot"][name]
                if cross_trail and isinstance(data, str):
                    data, other_data = (_slug_normalize(data),
                                        _slug_normalize(other_data))
                self.assertEqual(
                    data, other_data,
                    f"artifact {name} differs between {first_fx} and "
                    f"{fixture}")

    def test_readability_window_reads_both_headings_alike(self):
        """The one reader that takes a labelled PAIR, not one report:
        every orientation of the family's variants must give the same
        exit code and output (its exit 1/2 is a validation verdict about
        threshold transfer, not a report failure — only parity pins the
        heading rule)."""
        fixtures = self.spec["fixtures"]
        runs = {}
        for bad in fixtures:
            for good in fixtures:
                runs[(bad, good)] = run_gate(
                    readability_window_check,
                    ["readability_window_check",
                     "--bad", os.path.join(FIXDIR, bad),
                     "--good", os.path.join(FIXDIR, good)])
        reference = runs[(fixtures[0], fixtures[0])]
        for pair, (code, out, err) in runs.items():
            self.assertEqual((code, out, err), reference,
                             f"readability_window differs on {pair}")

    def test_bibliography_variant_keeps_its_heading(self):
        """The one intended difference (E3-R3): the renumbered report of
        a legacy twin keeps '## Bibliography' as written, while every
        other byte matches its Sources twin."""
        std = self.spec["fixtures"][0]
        legacy = next((f for f in self.spec["fixtures"]
                       if f.endswith("_bibliography.md")), None)
        if legacy is None:
            self.skipTest("family has no legacy heading twin")
        std_lines = self.results[std]["snapshot"]["report_raw"].splitlines()
        leg_lines = self.results[legacy]["snapshot"]["report_raw"].splitlines()
        self.assertIn("## Sources", std_lines)
        self.assertIn("## Bibliography", leg_lines)
        self.assertEqual(
            [l for l in std_lines if l != "## Sources"],
            [l for l in leg_lines if l != "## Bibliography"])


class TestQuickBriefFamily(FamilyMixin, unittest.TestCase):
    FAMILY = "quick_brief"


class TestComprehensiveFamily(FamilyMixin, unittest.TestCase):
    FAMILY = "comprehensive"

    def test_funding_subsection_and_appendix_stay_body(self):
        """The '### Sources of funding' body subsection and the appendix
        after the bibliography are never read as the bibliography, on
        every variant — parity alone would miss a gate that misread
        both twins the same way."""
        for fixture, result in self.results.items():
            with self.subTest(fixture=fixture):
                code, out, _err = result["steps"]["build_render_model"]
                model = json.loads(out)
                self.assertEqual(len(model["sources"]), 10)
                headings = []

                def walk(node):
                    if isinstance(node, dict):
                        if "heading" in node:
                            headings.append(node["heading"])
                        for value in node.values():
                            walk(value)
                    elif isinstance(node, list):
                        for value in node:
                            walk(value)

                walk(model["sections"])
                self.assertIn("Sources of funding", headings)
                self.assertIn("Appendix: Seasonal water log", headings)
                claims = [json.loads(line) for line in
                          result["snapshot"]["claims.jsonl"].splitlines()]
                sections = {row["section_id"] for row in claims}
                self.assertIn("appendix_seasonal_water_log", sections)
                self.assertTrue(any("Municipal Green Grant programme"
                                    in row["text"] for row in claims))


class TestCatalogFamily(FamilyMixin, unittest.TestCase):
    FAMILY = "catalog"


class TestReferencesRunStopsAtRenumber(unittest.TestCase):
    """A '## References' report: the chain's numbering steps run, then
    renumber-report refuses with entry 1's rename message and leaves the
    report and display_numbers.json byte-identical (E3-R3)."""

    @classmethod
    def setUpClass(cls):
        spec = FAMILIES["quick_brief"]
        cls.variant = VariantRun("quick_brief_references.md", spec)
        cls.pre = {}
        for key in ("assign", "extract", "link"):
            code, out, err = cls.variant.run_step(key)
            cls.pre[key] = code
        cls.before_report = cls.variant.read("report.md")
        with open(os.path.join(cls.variant.dir, "display_numbers.json")) as f:
            cls.before_map = f.read()
        cls.renumber = cls.variant.run_step("renumber")

    @classmethod
    def tearDownClass(cls):
        cls.variant.close()

    def test_numbering_steps_before_renumber_pass(self):
        for key, code in self.pre.items():
            self.assertEqual(code, 0, key)

    def test_renumber_refuses_with_one_rename_message_line(self):
        code, out, err = self.renumber
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(),
                         json.dumps({"error":
                                     rename_message("## References")}))

    def test_report_and_map_untouched(self):
        self.assertEqual(self.variant.read("report.md"), self.before_report)
        with open(os.path.join(self.variant.dir, "display_numbers.json")) as f:
            self.assertEqual(f.read(), self.before_map)

    def test_validate_and_verify_citations_name_the_rename(self):
        # the structure gate (3.1's rule) and the citation verifier
        # (this entry) both fail the fixture with the shared message;
        # verify_citations makes no network call doing it
        code, out, err = run_gate(
            validate_report, ["validate_report", "--report", self.variant.report,
                              "--format", "quick-brief",
                              "--manifest", self.variant.manifest])
        self.assertEqual(code, 1)
        self.assertIn(rename_message("## References"), out)

        fake = FakeUrlopen({})
        code, out, err = run_gate(
            verify_citations, ["verify_citations", "--report",
                               self.variant.report], fake=fake)
        self.assertEqual(code, 1)
        error_lines = [l for l in out.splitlines()
                       if l.startswith("ERROR: ")]
        self.assertEqual(len(error_lines), 1, out)
        self.assertEqual(error_lines[0],
                         f"ERROR: {rename_message('## References')}")
        self.assertEqual(fake.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=0)
