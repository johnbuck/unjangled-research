#!/usr/bin/env python3
"""Gate-chain runner tests (vision-library epic gates-that-fail, story 1.2).

The runner under test is scripts/run_gate_chain.py: the documented Phase 8
chain as one failing unit. Pinned here, on fixture runs built the way
tests/test_gate_chain_docs.py builds them (a temp run folder at the end of
assembly: sources registered, the provisional registration-order map saved,
the draft written with those numbers, evidence captured):

- steps run in the documented order, 1-15 when the HTML report was chosen
  at intake and 1-12 when the run is markdown-only;
- an injected gate failure makes the runner exit 1 naming the step, the
  gate and its exit code, with the gate's own repair output echoed;
- a store line that is valid JSON but not an object fails the chain at
  the step that first reads it (step 1 for sources.jsonl, step 2 for
  claims.jsonl, step 3 for evidence.jsonl) as a failed step whose one
  JSON error line names the file and its line -- never a crashed step
  with a traceback (epic 6 story 3, E6-R3, and its follow-through);
- a passing run exits 0;
- a no-network run gets step 11's note under the report title, the
  qa_notes manifest entry, and exit 0 -- never added a second time on a
  re-run;
- a below-floor run with the forwarded --allow-below-floor escape exits 0
  with validate_report's WARN and the 'below floor justified: <reason>'
  qa_notes entry; without the flag it fails at step 9;
- the retry count: consecutive failed attempts are counted and reported,
  and a passing run resets them; after 3 retry cycles the runner refuses
  to run and leaves the decision to the operator (backlog bug 6);
- a draft whose bibliography is out of step with the saved display-number
  map fails the chain at step 4 with renumber-report's one JSON error line
  echoed and nothing written, and passes once the report follows the map
  (backlog bug 6);
- the run's theme reaches the render and theme-QA steps (epic 7 story 1):
  under every shipped theme but neutral the chain renders that theme's
  surface and gates it as that theme, the argv handed to steps 13 and 15
  carrying --theme <theme> (recorded at run_step, the seam the runner
  runs gates through); a manifest that records no theme renders neutral
  and passes; a manifest naming a theme that cannot load fails at step
  13 as a failed step -- the renderer's one ERROR line, no report.html,
  no traceback;
- a manifest theme holding a control character is refused before the
  opening NOTE and any step (one ERROR line, exit 1), so a newline in
  the theme can no longer forge a step line (epic 7 story 2, adjacent
  fix from the 7.1 review);
- a display_numbers.json that is not valid JSON or not a JSON object
  fails the chain at step 1 as a failed step, the gate's one JSON error
  line echoed and the damaged file left as it was (epic 7 story 2,
  E7-R6);
- SKILL.md's Phase 8 paragraph names the one command.

Offline: the network gates run in-process against the same
urllib.request.urlopen stub seam tests/test_verify_citations_v2.py and
tests/test_no_network.py use (the runner runs every gate in-process, so
no new monkey-patch level is introduced). Everything writes inside temp
run dirs only. No pip dependencies. Run:
python3 tests/test_run_gate_chain.py
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURE_DIR = os.path.join(HERE, "fixtures", "gate_chain")
SKILL_MD = os.path.join(ROOT, "SKILL.md")

sys.path.insert(0, SCRIPTS)
import citation_manager  # noqa: E402
import check_theme  # noqa: E402
import run_gate_chain  # noqa: E402

PAGES = {
    "https://example.com/alpha":
        "<html><body><p>Daily two-question exit tickets lifted retention of "
        "covered material across the trial classrooms in 2024.</p></body></html>",
    "https://example.com/gamma":
        "<html><body><p>Weekly checks suited stable curricula, and teachers "
        "tuned feedback frequency to the calendar.</p></body></html>",
    "https://example.com/beta":
        "<html><body><p>Completion stayed under three minutes whenever each "
        "formative ticket held two questions.</p></body></html>",
    "https://example.com/delta":
        "<html><body><p>Marginal notes on ticket trials that the brief never "
        "relies on.</p></body></html>",
}
QUOTES = {
    "https://example.com/alpha":
        "Daily two-question exit tickets lifted retention of covered material "
        "across the trial classrooms in 2024.",
    "https://example.com/gamma":
        "Weekly checks suited stable curricula, and teachers tuned feedback "
        "frequency to the calendar.",
    "https://example.com/beta":
        "Completion stayed under three minutes whenever each formative ticket "
        "held two questions.",
    "https://example.com/delta":
        "Marginal notes on ticket trials that the brief never relies on.",
}
FABRICATED_QUOTE = ("This sentence appears on none of the canned pages and "
                    "was never published anywhere.")
UNCITED_SENTENCE = ("The district also mandated a ninety-second cap for every "
                    "grade level in 2025.")
SOURCE_META = {
    "https://example.com/alpha": ("Alpha Analytics",
                                  "Retention pace in classroom practice", "2024"),
    "https://example.com/beta": ("Beta Education Notes",
                                 "Time cost of formative checks", "2023"),
    "https://example.com/gamma": ("Gamma Teaching Quarterly",
                                  "Feedback frequency for stable curricula", "2022"),
    "https://example.com/delta": ("Delta Education Press",
                                  "Uncited marginalia in ticket trials", "2021"),
}
FORMAT = "quick-brief"
ESCAPED_REASON = "only two reachable sources exist for this niche topic"

# The documented chain, as the runner's per-step NOTE lines report it:
# (step number, script, subcommand) in run order. Independent of the
# runner's own STEPS constant, which tests/test_gate_chain_docs.py pins
# to reference/quality-gates.md's chain section.
EXPECTED_ORDER = [
    (1, "citation_manager.py", "assign-display-numbers"),
    (2, "extract_claims.py", "extract"),
    (3, "verify_claim_support.py", "link"),
    (4, "citation_manager.py", "renumber-report"),
    (5, "citation_manager.py", "export-bibliography"),
    (6, "extract_claims.py", "extract"),
    (7, "verify_claim_support.py", "link"),
    (8, "verify_claim_support.py", "verify"),
    (9, "validate_report.py", None),
    (10, "readability_check.py", None),
    (11, "verify_citations.py", None),
    (12, "verify_citations_v2.py", None),
    (13, "render_report.py", None),
    (14, "verify_html.py", None),
    (15, "check_theme.py", None),
]

_STEP_LINE_RE = re.compile(
    r"^NOTE: step (\d+)/15 ([a-z_0-9]+\.py)(?: ([a-z-]+))? -- exit (\d+)")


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
    """url -> (status, body); status >= 400 raises HTTPError."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append(url)
        status, body = self.routes.get(url, (404, b""))
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "canned error", None, None)
        return FakeResponse(body, status)


class RaisingUrlopen:
    """Every call raises the same exception (the no-network shape)."""

    def __init__(self, exc):
        self.exc = exc

    def __call__(self, req, timeout=None):
        raise self.exc


ROUTES = {url: (200, body.encode("utf-8")) for url, body in PAGES.items()}
NO_NETWORK = RaisingUrlopen(
    urllib.error.URLError(OSError(101, "Network is unreachable")))

NEUTRAL_SURFACE_TOKEN = "--rf-surface:#FFFFFF"


def shipped_themes() -> list:
    """Every theme folder under themes/, by name -- the ones intake offers."""
    themes_dir = os.path.join(ROOT, "themes")
    return sorted(n for n in os.listdir(themes_dir)
                  if os.path.isfile(os.path.join(themes_dir, n, "theme.json")))


def theme_surface_token(name: str) -> str:
    """The :root token css_vars() writes for the theme's surface colour."""
    with open(os.path.join(ROOT, "themes", name, "theme.json"),
              encoding="utf-8") as f:
        return f"--rf-surface:{json.load(f)['colors']['surface']}"


def run_gate(module, argv):
    """One gate's main() in-process; return (exit_code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    old_argv, sys.argv = sys.argv, argv
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                ret = module.main()
                code = 0 if ret is None else ret
            except SystemExit as e:
                code = e.code if e.code is not None else 0
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), err.getvalue()


class RunnerCase(unittest.TestCase):
    """A temp run folder at the end of assembly, before Phase 8, built
    the way tests/test_gate_chain_docs.py builds one -- plus the in-process
    runner call with the network stubbed through the urlopen seam."""

    FIXTURE = None        # report fixture file name
    REGISTRATION = ()     # source URLs in registration order
    EVIDENCED = None      # URLs with a quote in evidence.jsonl (None: all)
    OUTPUTS = ("markdown",)
    THEME = "neutral"     # the theme init-run records in intake.theme

    def setUp(self):
        self.build_run()

    def build_run(self, theme=None):
        """Build the fixture run (sources registered, the provisional map
        saved, the fixture copied, evidence captured) with intake.theme
        = theme, self.THEME by default. Each call makes a fresh folder,
        removed with the test."""
        self.run_dir = tempfile.mkdtemp(prefix="run_gate_chain_")
        self.addCleanup(shutil.rmtree, self.run_dir, ignore_errors=True)
        self.report = os.path.join(self.run_dir, "report.md")
        self.manifest = os.path.join(self.run_dir, "run_manifest.json")
        c, _, e = run_gate(citation_manager, [
            "citation_manager", "init-run", "--out-dir", self.run_dir,
            "--query", "exit-ticket cadence", "--mode", "quick",
            "--outputs", ",".join(self.OUTPUTS), "--format", FORMAT,
            "--theme", theme or self.THEME, "--answered-by", "user"])
        assert c == 0, e
        self.ids = {}
        for url in self.REGISTRATION:
            org, title, year = SOURCE_META[url]
            c, o, e = run_gate(citation_manager, [
                "citation_manager", "register-source", "--dir", self.run_dir,
                "--json", json.dumps({"raw_url": url, "title": title,
                                      "authors": [org], "year": year})])
            assert c == 0, e
            self.ids[url] = json.loads(o)["source_id"]
        c, _, e = run_gate(citation_manager, [
            "citation_manager", "assign-display-numbers", "--dir", self.run_dir])
        assert c == 0, e
        shutil.copy(os.path.join(FIXTURE_DIR, self.FIXTURE), self.report)
        self.evidence_urls = (self.REGISTRATION if self.EVIDENCED is None
                              else self.EVIDENCED)
        with open(os.path.join(self.run_dir, "evidence.jsonl"), "w") as f:
            for i, url in enumerate(self.evidence_urls, 1):
                f.write(json.dumps({
                    "evidence_id": f"ev_{i:03}",
                    "source_id": self.ids[url],
                    "quote": QUOTES[url],
                    "evidence_type": "direct_quote",
                }) + "\n")

    def run_runner(self, network=None, argv_extra=(), run_dir=None):
        """run_gate_chain.main() in-process; return (code, stdout, stderr).
        The network stub replaces urllib.request.urlopen -- the same seam
        the citation-gate tests patch -- and time.sleep keeps
        verify_citations' rate limiting from slowing the run. The argv
        each gate receives is recorded in self.gate_argv by step number,
        at run_step -- the seam the runner runs gates through in process
        (there is no subprocess to spy on)."""
        out, err = io.StringIO(), io.StringIO()
        argv = ["run_gate_chain", "--dir", run_dir or self.run_dir,
                *argv_extra]
        old_argv, sys.argv = sys.argv, argv
        self.gate_argv = {}
        real_run_step = run_gate_chain.run_step

        def recording_run_step(step, gate_argv):
            self.gate_argv[step["n"]] = list(gate_argv)
            return real_run_step(step, gate_argv)

        patches = [unittest.mock.patch("time.sleep", lambda s: None),
                   unittest.mock.patch.object(run_gate_chain, "run_step",
                                              recording_run_step)]
        if network is not None:
            patches.append(unittest.mock.patch("urllib.request.urlopen",
                                               network))
        try:
            with contextlib.ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        ret = run_gate_chain.main()
                        code = 0 if ret is None else ret
                    except SystemExit as e:
                        code = e.code if e.code is not None else 0
        finally:
            sys.argv = old_argv
        return code, out.getvalue(), err.getvalue()

    def step_lines(self, stdout: str) -> list:
        """(step number, script, subcommand) for every step NOTE line."""
        steps = []
        for line in stdout.splitlines():
            m = _STEP_LINE_RE.match(line)
            if m:
                steps.append((int(m.group(1)), m.group(2), m.group(3)))
        return steps

    def read_manifest(self) -> dict:
        with open(self.manifest, encoding="utf-8") as f:
            return json.load(f)

    def write_manifest(self, manifest: dict) -> None:
        with open(self.manifest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
            f.write("\n")

    def set_theme(self, theme) -> None:
        """Record intake.theme in the manifest by hand -- what a hand-edited
        manifest, or a re-run of init-run --force --theme, would hold."""
        manifest = self.read_manifest()
        manifest["intake"]["theme"] = theme
        self.write_manifest(manifest)

    def html_path(self) -> str:
        return os.path.join(self.run_dir, "report.html")

    def read_html(self) -> str:
        with open(self.html_path(), encoding="utf-8") as f:
            return f.read()

    def assert_rendered_in(self, out: str, theme: str) -> None:
        """The chain passed in the documented order, its opening NOTE
        names theme, report.html carries that theme's surface token and
        not neutral's, and the argv handed to steps 13 and 15 carries
        --theme theme."""
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER)
        self.assertIn(f"gate chain -- {self.run_dir}, format {FORMAT}, "
                      f"theme {theme}, steps 1-15", out)
        html = self.read_html()
        self.assertIn(theme_surface_token(theme), html)
        if theme != "neutral":
            self.assertNotIn(NEUTRAL_SURFACE_TOKEN, html)
        self.assertEqual(
            self.gate_argv[13],
            ["--report", self.report, "--manifest", self.manifest,
             "--format", FORMAT, "--theme", theme, "--out", self.html_path()])
        self.assertEqual(self.gate_argv[15],
                         [self.html_path(), "--theme", theme])

    def append_fabricated_quote(self):
        with open(os.path.join(self.run_dir, "evidence.jsonl"), "a") as f:
            f.write(json.dumps({
                "evidence_id": "ev_fabricated",
                "source_id": self.ids["https://example.com/alpha"],
                "quote": FABRICATED_QUOTE,
                "evidence_type": "direct_quote",
            }) + "\n")

    def restore_evidence(self):
        """Drop the fabricated row (the agent's repair)."""
        with open(os.path.join(self.run_dir, "evidence.jsonl"),
                  encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
        rows = [r for r in rows if r["evidence_id"] != "ev_fabricated"]
        with open(os.path.join(self.run_dir, "evidence.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def inject_uncited_sentence(self):
        """A report defect (not an evidence one): a factual sentence no
        citation or evidence backs, failing step 8's strict verify."""
        marker = "\n\n## Action Items"
        with open(self.report, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(marker, text)
        with open(self.report, "w", encoding="utf-8") as f:
            f.write(text.replace(marker,
                                 f"\n\n{UNCITED_SENTENCE}{marker}", 1))

    def remove_uncited_sentence(self):
        """The report-side repair: delete the sentence (the chain's own
        documented repair for an unsupported claim that has to go)."""
        with open(self.report, encoding="utf-8") as f:
            text = f.read()
        with open(self.report, "w", encoding="utf-8") as f:
            f.write(text.replace(f"\n\n{UNCITED_SENTENCE}\n\n## Action Items",
                                 "\n\n## Action Items", 1))


class TestFullChainHtml(RunnerCase):
    """intake chose the HTML report: the runner runs steps 1-15."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")

    def test_passing_run_runs_steps_in_documented_order_and_exits_0(self):
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER)
        self.assertIn("gate chain passed", out)
        self.assertTrue(os.path.isfile(os.path.join(self.run_dir,
                                                    "report.html")))
        # a passing run leaves no retry state behind
        self.assertFalse(os.path.exists(
            os.path.join(self.run_dir, run_gate_chain.STATE_NAME)))

    def test_injected_failure_exits_1_naming_step_and_repair(self):
        self.append_fabricated_quote()
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1)
        self.assertIn("gate chain failed at step 12/15 "
                      "(verify_citations_v2.py) -- exit 1", err)
        # the gate's own output is echoed and names the repair
        self.assertIn("quote not found", out)
        self.assertIn("correct or remove this quote", out)
        # the failed attempt is counted for the retry rule
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["last_failed_step"], 12)
        self.assertIn("re-run this command", err)


class TestChainCarriesTheIntakeTheme(RunnerCase):
    """Epic 7 story 1 (E7-R1): intake chose a theme other than neutral and
    the HTML report; the runner reads intake.theme from the manifest, hands
    --theme <theme> to step 13 (render_report.py) and step 15
    (check_theme.py), and report.html comes out in that theme and passes
    the theme gate as that theme. Before this story both steps ran with no
    --theme and an ink run rendered neutral's white (F-CHAIN-THEME)."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")

    def test_every_shipped_theme_but_neutral_renders_and_gates_in_it(self):
        self.assertIn("ink", shipped_themes())
        for theme in shipped_themes():
            if theme == "neutral":
                continue
            with self.subTest(theme=theme):
                self.build_run(theme)
                code, out, err = self.run_runner(FakeUrlopen(ROUTES))
                self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
                self.assert_rendered_in(out, theme)
                # the theme gate passes on that page, in that theme
                c, o, e = run_gate(check_theme, [
                    "check_theme", self.html_path(), "--theme", theme])
                self.assertEqual(c, 0, o + e)
                self.assertIn(f"checked {self.html_path()}: 0 error(s),", o)
                self.assertIn(f"theme qa [{theme}]: 1 file(s), 0 error(s),",
                              o)

    def test_the_gate_needs_the_theme_to_be_clean(self):
        """Why step 15 needs the theme: the ink page the chain rendered,
        checked without --theme (the old step 15), warns off-palette
        colours and a dark surface; checked as ink it is clean."""
        self.build_run("ink")
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        _, as_neutral, _ = run_gate(check_theme,
                                    ["check_theme", self.html_path()])
        self.assertIn("checked theme 'neutral':", as_neutral)
        self.assertIn(f"WARN: {self.html_path()}: dark surface", as_neutral)
        self.assertNotIn(f"checked {self.html_path()}: 0 error(s), "
                         "0 warning(s)", as_neutral)
        _, as_ink, _ = run_gate(check_theme, [
            "check_theme", self.html_path(), "--theme", "ink"])
        self.assertNotIn("WARN:", as_ink)
        self.assertIn(f"checked {self.html_path()}: 0 error(s), "
                      "0 warning(s)", as_ink)
        self.assertIn("theme qa [ink]: 1 file(s), 0 error(s), "
                      "0 warning(s)", as_ink)


class TestThemeBoundaries(RunnerCase):
    """The boundaries of the runner's theme rule: a manifest that records
    no theme, or none that is a non-empty string, renders neutral and
    passes; a manifest with no intake at all is markdown-only by the
    chain's own rule and passes; a manifest naming a theme that cannot
    load fails at step 13 as a failed step -- the renderer's own one
    ERROR line naming the theme, no report.html, no traceback."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")
    THEME = "ink"

    def test_manifest_without_a_theme_renders_neutral_and_passes(self):
        manifest = self.read_manifest()
        del manifest["intake"]["theme"]
        self.write_manifest(manifest)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assert_rendered_in(out, "neutral")

    def test_theme_that_is_not_a_non_empty_string_renders_neutral(self):
        for theme in ("", None, 7, ["ink"]):
            with self.subTest(theme=theme):
                self.build_run()
                self.set_theme(theme)
                code, out, err = self.run_runner(FakeUrlopen(ROUTES))
                self.assertEqual(code, 0,
                                 f"stdout:\n{out}\nstderr:\n{err}")
                self.assert_rendered_in(out, "neutral")

    def test_manifest_with_no_intake_is_markdown_only_and_passes(self):
        """A manifest with no intake object records no outputs either: the
        chain's own rule ends it at step 12, so nothing is rendered; the
        theme the runner resolves for it is neutral."""
        manifest = self.read_manifest()
        del manifest["intake"]
        self.write_manifest(manifest)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER[:12])
        self.assertIn(f"gate chain -- {self.run_dir}, format {FORMAT}, "
                      "theme neutral, steps 1-12", out)
        self.assertFalse(os.path.exists(self.html_path()))
        self.assertNotIn(13, self.gate_argv)
        self.assertNotIn(15, self.gate_argv)

    def test_theme_that_cannot_load_fails_at_step_13(self):
        self.set_theme("no-such-theme")
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertIn("gate chain failed at step 13/15 "
                      "(render_report.py) -- exit 1", err)
        # the renderer's own one ERROR line is echoed, naming the theme
        self.assertEqual(
            sum(1 for line in err.splitlines()
                if line.startswith("ERROR: no-such-theme: no theme.json "
                                   "under ")), 1)
        self.assertNotIn("Traceback", out + err)
        # steps 1-12 ran, step 13 failed, nothing ran after it
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER[:13])
        self.assertIn("NOTE: step 13/15 render_report.py -- exit 1 (FAIL)",
                      out)
        self.assertNotIn(15, self.gate_argv)
        # the opening NOTE names the theme the manifest recorded
        self.assertIn(f"gate chain -- {self.run_dir}, format {FORMAT}, "
                      "theme no-such-theme, steps 1-15", out)
        # nothing was written, and the failed attempt is counted
        self.assertFalse(os.path.exists(self.html_path()))
        with open(os.path.join(self.run_dir,
                               run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual(state["last_failed_step"], 13)
        self.assertEqual(state["attempts"], 1)


class TestResolveTheme(unittest.TestCase):
    """The runner's theme rule, read from the manifest alone."""

    def test_intake_theme_is_taken_verbatim(self):
        self.assertEqual(
            run_gate_chain.resolve_theme({"intake": {"theme": "ink"}}), "ink")
        self.assertEqual(
            run_gate_chain.resolve_theme(
                {"intake": {"theme": "tests/fixtures/themes/alt"}}),
            "tests/fixtures/themes/alt")
        # a whitespace-only name is a theme that cannot load: step 13
        # fails naming it rather than rendering neutral silently
        self.assertEqual(
            run_gate_chain.resolve_theme({"intake": {"theme": " "}}), " ")

    def test_no_usable_theme_is_neutral(self):
        for manifest in ({}, {"intake": None}, {"intake": "ink"},
                         {"intake": []}, {"intake": {}},
                         {"intake": {"theme": ""}},
                         {"intake": {"theme": None}},
                         {"intake": {"theme": 7}},
                         {"intake": {"theme": ["ink"]}},
                         {"theme": "ink"}, {"format": "ink"}):
            with self.subTest(manifest=manifest):
                self.assertEqual(run_gate_chain.resolve_theme(manifest),
                                 "neutral")


class TestMarkdownOnly(RunnerCase):
    """intake chose markdown only: the chain ends at step 12."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def test_markdown_only_run_ends_at_step_12(self):
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER[:12])
        self.assertFalse(os.path.exists(os.path.join(self.run_dir,
                                                     "report.html")))
        self.assertIn("markdown-only", out)


class TestNoNetwork(RunnerCase):
    """Every fetch fails with a network error: both citation gates exit 4,
    the runner applies step 11's note and qa_notes rules itself and the
    run passes -- and a re-run adds neither a second time."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")

    def test_no_network_gets_note_qa_notes_and_exit_0(self):
        code, out, err = self.run_runner(NO_NETWORK)
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        steps = self.step_lines(out)
        self.assertEqual(steps, EXPECTED_ORDER)
        # steps 11 and 12 both reported the no-network exit code
        step_codes = {}
        for line in out.splitlines():
            m = _STEP_LINE_RE.match(line)
            if m:
                step_codes[int(m.group(1))] = int(m.group(4))
        self.assertEqual(step_codes[11], 4)
        self.assertEqual(step_codes[12], 4)
        # the note sits directly under the report's title
        with open(self.report, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertTrue(lines[0].startswith("# "))
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], run_gate_chain.CITATIONS_NOTE)
        # the qa_notes manifest entry is recorded
        self.assertEqual(self.read_manifest()["qa_notes"],
                         run_gate_chain.QA_NO_NETWORK)
        # the note rides the rendered report too
        with open(os.path.join(self.run_dir, "report.html"),
                  encoding="utf-8") as f:
            self.assertIn("Citations not checked:", f.read())
        self.assertIn("not a failure", out)

    def test_no_network_never_adds_the_note_twice(self):
        first_code, first_out, _ = self.run_runner(NO_NETWORK)
        self.assertEqual(first_code, 0, first_out)
        code, out, err = self.run_runner(NO_NETWORK)
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        with open(self.report, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("**Citations not checked:**"), 1)
        segments = [s.strip() for s in
                    self.read_manifest()["qa_notes"].split(";")]
        self.assertEqual(segments, [run_gate_chain.QA_NO_NETWORK])
        self.assertIn("already under the title", out)
        self.assertIn("already in qa_notes", out)


class TestBelowFloorEscape(RunnerCase):
    """A 2-of-3-floor quick-brief: without the flag the chain fails at
    step 9; the forwarded --allow-below-floor escape passes the chain
    with validate_report's WARN and the qa_notes justification."""

    FIXTURE = "quick_brief_below_floor.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    EVIDENCED = ("https://example.com/alpha", "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def test_below_floor_without_the_flag_fails_at_step_9(self):
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1)
        self.assertIn("gate chain failed at step 9/15 "
                      "(validate_report.py) -- exit 1", err)
        # the gate's own repair is echoed: the floor error names the flag
        self.assertIn("Only 2 sources for quick-brief (floor: ", out)
        self.assertIn("below-floor", out)

    def test_below_floor_with_the_forwarded_escape_passes(self):
        code, out, err = self.run_runner(
            FakeUrlopen(ROUTES),
            argv_extra=["--allow-below-floor", ESCAPED_REASON])
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        # the WARN validate_report prints on the escape is echoed (step 9
        # runs the report gate whose warnings are the run's QA notes)
        self.assertIn("below floor justified", out)
        # and the reason is recorded in qa_notes
        self.assertEqual(self.read_manifest()["qa_notes"],
                         f"below floor justified: {ESCAPED_REASON}")
        self.assertIn("gate chain passed", out)


class TestRetryCounting(RunnerCase):
    """The chain's retry rule, as the runner counts it: a failed attempt
    is recorded, the next run re-runs from step 1 and reports the retry
    cycle, an unedited report is called out, and a pass resets."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def test_fixed_failure_reports_retry_and_resets_on_pass(self):
        self.inject_uncited_sentence()
        code, _out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, err)
        self.remove_uncited_sentence()
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertIn("chain attempt 2", out)
        self.assertIn("0 of 3 retry cycles used", out)
        self.assertIn("report.md was edited since the failed attempt", out)
        self.assertFalse(os.path.exists(
            os.path.join(self.run_dir, run_gate_chain.STATE_NAME)))

    def read_state(self):
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME)) as f:
            return json.load(f)

    def write_state(self, **state):
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME),
                  "w") as f:
            json.dump(state, f)

    def fail_at(self, step):
        """Run the chain once, expecting a failure at that step."""
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, err)
        self.assertIn(f"gate chain failed at step {step}/15", err)
        return out, err

    def test_a_later_step_is_progress_and_an_earlier_one_counts(self):
        self.inject_uncited_sentence()
        self.fail_at(8)
        self.assertEqual(self.read_state()["retries"], 0)
        self.remove_uncited_sentence()
        self.append_fabricated_quote()
        out, _err = self.fail_at(12)
        self.assertIn("not counted as a retry cycle", out)
        self.assertEqual((self.read_state()["attempts"],
                          self.read_state()["retries"]), (2, 0))
        self.fail_at(12)    # the same step
        self.assertEqual(self.read_state()["retries"], 1)
        self.inject_uncited_sentence()
        out, _err = self.fail_at(8)    # an earlier one
        self.assertIn("retry cycle 2 of 3 used", out)
        self.assertEqual((self.read_state()["attempts"],
                          self.read_state()["retries"]), (4, 2))

    def test_ten_failed_runs_stop_the_chain_whatever_the_retries(self):
        self.inject_uncited_sentence()
        self.write_state(attempts=9, retries=0, last_failed_step=1)
        _out, err = self.fail_at(8)
        self.assertIn("ERROR: 10 failed runs used and still failing", err)
        self.assertEqual((self.read_state()["attempts"],
                          self.read_state()["retries"]), (10, 0))
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual((code, out), (1, ""), err)
        self.assertTrue(err.startswith(
            "ERROR: 10 failed runs already used and still failing"), err)
        self.assertIn("The operator must decide what happens next", err)
        self.assertEqual(self.gate_argv, {})

    def test_old_state_file_still_counts(self):
        """A file written before 'retries' existed: every failed run after
        the first was a counted retry."""
        self.inject_uncited_sentence()
        self.write_state(attempts=4, report_sha256=None, last_failed_step=8)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("3 retry cycles already used", err)

        self.write_state(attempts=2, report_sha256=None, last_failed_step=8)
        self.fail_at(8)
        self.assertEqual((self.read_state()["attempts"],
                          self.read_state()["retries"]), (3, 2))

    def test_unedited_failure_is_called_out_and_counted(self):
        self.append_fabricated_quote()
        code, _out, _err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, err)
        self.assertIn("chain attempt 2", out)
        # the repair was to evidence.jsonl, so report.md itself is
        # unchanged -- the runner says so instead of claiming an edit
        self.assertIn("report.md is unchanged since the failed attempt", out)
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual(state["attempts"], 2)

    def test_cap_is_a_hard_stop_after_three_retry_cycles(self):
        """Backlog bug 6: the 3-retry-cycle cap stops the runner. After
        the first attempt and three retry cycles have failed, the next
        invocation exits 1 before any gate runs, with one ERROR line
        that says the operator must decide, names gate_chain.json as the
        file whose removal allows another round, and forbids an agent to
        remove it without the operator's go-ahead. On ec3ab97 that
        invocation printed the cap error and then ran the chain anyway.
        A passing run still clears the counter."""
        self.inject_uncited_sentence()
        for attempt in range(1, 5):    # the first attempt, then cycles 1-3
            code, out, err = self.run_runner(FakeUrlopen(ROUTES))
            self.assertEqual(code, 1, err)
            self.assertEqual(len(self.step_lines(out)), 8, out)
            if attempt == 4:
                # the run that uses the last cycle already says who decides
                self.assertIn("ERROR: 3 retry cycles used and still failing",
                              err)
                self.assertIn("The operator must decide what happens next",
                              err)
        state_path = os.path.join(self.run_dir, run_gate_chain.STATE_NAME)
        with open(state_path) as f:
            state_before = f.read()
        self.assertEqual(json.loads(state_before)["attempts"], 4)
        with open(self.report, "rb") as f:
            report_before = f.read()

        code, out, err = self.run_runner(FakeUrlopen(ROUTES))

        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        # nothing ran: no step line, not even the opening NOTE
        self.assertEqual(out, "", "the refused run printed to stdout")
        self.assertEqual(self.gate_argv, {}, "a gate was handed its argv")
        error_lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(error_lines), 1, err)
        self.assertNotIn("Traceback", err)
        line = error_lines[0]
        self.assertTrue(
            line.startswith("ERROR: 3 retry cycles already used and still "
                            "failing"), line)
        for phrase in ("stop and report the issues to the user",
                       "no gate was run",
                       "The operator must decide what happens next",
                       state_path,
                       "allows another round of attempts",
                       "an agent must not remove it without the operator's "
                       "go-ahead"):
            self.assertTrue(phrase in line, f"{phrase!r} not in: {line}")
        # the state file is the lock and is left as it was; the report too
        with open(state_path) as f:
            self.assertEqual(f.read(), state_before)
        with open(self.report, "rb") as f:
            self.assertEqual(f.read(), report_before)

        # the operator's repair: the report fixed and the state file
        # removed by the operator -- the next run starts at attempt 1,
        # and passing still clears the counter
        self.remove_uncited_sentence()
        os.unlink(state_path)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertIn("gate chain passed -- 12 steps, attempt 1", out)
        self.assertNotIn("chain attempt", out)
        self.assertFalse(os.path.exists(state_path))


class TestOutOfStepBibliography(RunnerCase):
    """Backlog bug 6, end to end through the runner: a draft whose
    bibliography numbers the sources in another order than they were
    registered (the author numbered the body by her own list). The map
    and the report then disagree about what [N] means. On ec3ab97
    renumber-report saw the disagreement, dropped it, and the chain
    passed with the retention sentence citing the wrong source; now the
    chain stops at step 4, names the disagreement and writes nothing,
    and passes once the report follows the map's numbering."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def test_chain_stops_at_step_4_and_passes_once_report_and_map_agree(self):
        with open(self.report, encoding="utf-8") as f:
            text = f.read()
        heading = "\n## Bibliography\n"
        body, bibliography = text.split(heading, 1)
        # her list: beta is [1] and alpha is [2], in the body and in the list
        body = re.sub(r"\[(\d)\]",
                      lambda m: {"1": "[2]", "2": "[1]"}.get(
                          m.group(1), m.group(0)), body)
        self.assertIn("lift retention of covered material by a clear margin [2].", body)
        lines = bibliography.splitlines(keepends=True)
        first = next(i for i, l in enumerate(lines) if l.startswith("[1]"))
        second = next(i for i, l in enumerate(lines) if l.startswith("[2]"))
        lines[first], lines[second] = (
            lines[second].replace("[2]", "[1]", 1),
            lines[first].replace("[1]", "[2]", 1))
        with open(self.report, "w", encoding="utf-8") as f:
            f.write(body + heading + "".join(lines))
        map_path = os.path.join(self.run_dir, "display_numbers.json")
        with open(map_path, "rb") as f:
            map_before = f.read()
        with open(self.report, "rb") as f:
            report_before = f.read()

        code, out, err = self.run_runner(FakeUrlopen(ROUTES))

        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertEqual([step[0] for step in self.step_lines(out)], [1, 2, 3, 4])
        self.assertIn("step 4/15 citation_manager.py renumber-report -- exit 1 "
                      "(FAIL)", out)
        self.assertIn("ERROR: gate chain failed at step 4/15 "
                      "(citation_manager.py renumber-report) -- exit 1", err)
        # the gate's one JSON line is echoed, naming both numbers, the
        # source the report lists and the source the records give
        json_lines = [line for line in err.splitlines()
                      if line.startswith('{"error"')]
        self.assertEqual(len(json_lines), 1, err)
        payload = json.loads(json_lines[0])
        self.assertIn("disagrees with the saved display-number map",
                      payload["error"])
        self.assertIn('[1] the report lists Time cost of formative checks '
                      '(https://example.com/beta), which the map numbers [2]',
                      payload["error"])
        self.assertIn('[2] the report lists Retention pace in classroom '
                      'practice (https://example.com/alpha), which the map '
                      'numbers [1]', payload["error"])
        self.assertEqual([m["number"] for m in payload["mismatches"]], [1, 2])
        # nothing was written: report, map; the attempt is on record
        with open(self.report, "rb") as f:
            self.assertEqual(f.read(), report_before)
        with open(map_path, "rb") as f:
            self.assertEqual(f.read(), map_before)
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual((state["attempts"], state["last_failed_step"]), (1, 4))

        # the repair the error names, one way: the report brought back to
        # the map's numbering (the fixture as written) -- the chain passes
        shutil.copy(os.path.join(FIXTURE_DIR, self.FIXTURE), self.report)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertIn("gate chain passed -- 12 steps, attempt 2", out)
        self.assertFalse(os.path.exists(
            os.path.join(self.run_dir, run_gate_chain.STATE_NAME)))


class TestCrashedGate(RunnerCase):
    """A gate that raises an ordinary exception (not SystemExit, not a
    documented exit code) is a failed step, not a runner crash: the
    runner exits 1 naming the step, echoes the gate's output and the
    crash's traceback the way the subprocess form would show it, and
    counts the attempt for the retry rule."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def test_crashed_gate_fails_the_chain_naming_the_step(self):
        with unittest.mock.patch("readability_check.main",
                                 side_effect=RuntimeError("gate crashed")):
            code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertIn("gate chain failed at step 10/15 "
                      "(readability_check.py) -- exit 1", err)
        # the crash is echoed (traceback on the gate's stderr), not
        # re-raised as the runner's own traceback
        self.assertIn("Traceback (most recent call last):", err)
        self.assertIn("RuntimeError: gate crashed", err)
        # the crashed attempt is counted like any failure
        with open(os.path.join(self.run_dir, run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["last_failed_step"], 10)


class TestDamagedStoreLine(RunnerCase):
    """A store line that is valid JSON but not an object (epic 6 story 3,
    E6-R3) fails the chain at the step that first reads the store as a
    failed step, never a crashed one: step 1 (citation_manager.py
    assign-display-numbers) for sources.jsonl, step 3
    (verify_claim_support.py link) for evidence.jsonl. Both read through
    jsonl_helpers.read_jsonl_guarded, so the gate's own output is one
    JSON error line naming the file and its line -- no traceback is
    echoed -- and the chain stops there."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown",)

    def run_with_damaged_line(self, store: str, payload: str):
        """The fixture run with the damaged line appended to one store.
        Returns (code, stdout, stderr, the damaged line's 1-based number,
        the run folder's display_numbers.json mtime before the run)."""
        map_path = os.path.join(self.run_dir, "display_numbers.json")
        map_mtime = os.stat(map_path).st_mtime_ns
        rows = 0
        with open(os.path.join(self.run_dir, store), encoding="utf-8") as f:
            rows = sum(1 for line in f if line.strip())
        with open(os.path.join(self.run_dir, store), "a",
                  encoding="utf-8") as f:
            f.write(payload + "\n")
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        return code, out, err, rows + 1, map_mtime

    def assert_failed_step(self, out: str, err: str, step: int,
                           script: str, sub: str, store: str,
                           line_no: int, json_type: str):
        self.assertNotIn("Traceback", out + err)
        self.assertNotIn("AttributeError", out + err)
        # the steps up to and including the failing one ran, in the
        # documented order, and the chain stopped there
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER[:step])
        self.assertIn(f"NOTE: step {step}/15 {script} {sub} -- exit 1 (FAIL)",
                      out)
        self.assertIn(f"gate chain failed at step {step}/15 ({script} {sub})"
                      " -- exit 1", err)
        path = os.path.join(self.run_dir, store)
        self.assertIn(f'{{"error": "{path} is malformed (line {line_no} '
                      f"is not a JSON object (it is a JSON {json_type})); "
                      "fix the file or re-create the run, then run "
                      f'{sub} again"}}', out + err)
        with open(os.path.join(self.run_dir,
                               run_gate_chain.STATE_NAME)) as f:
            state = json.load(f)
        self.assertEqual(state["last_failed_step"], step)

    def test_damaged_sources_line_fails_cleanly_at_step_1(self):
        code, out, err, line_no, map_mtime = self.run_with_damaged_line(
            "sources.jsonl", "42")
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assert_failed_step(out, err, 1, "citation_manager.py",
                                "assign-display-numbers", "sources.jsonl",
                                line_no, "number")
        # nothing was written: step 1 exits before it saves the map
        map_path = os.path.join(self.run_dir, "display_numbers.json")
        self.assertEqual(os.stat(map_path).st_mtime_ns, map_mtime)

    def test_damaged_evidence_line_fails_cleanly_at_step_3(self):
        code, out, err, line_no, map_mtime = self.run_with_damaged_line(
            "evidence.jsonl", "null")
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assert_failed_step(out, err, 3, "verify_claim_support.py",
                                "link", "evidence.jsonl", line_no, "null")
        # step 1 passed and step 2 (extract) ran before the chain stopped
        self.assertTrue(os.path.exists(os.path.join(self.run_dir,
                                                    "claims.jsonl")))

    def test_damaged_claims_line_fails_cleanly_at_step_2(self):
        """Story 6.3's follow-through: a damaged claims.jsonl fails at
        step 2 (extract_claims.py extract), the first step that reads it,
        as a failed step -- before, extract crashed with TypeError and
        the runner reported a crashed step with the traceback echoed."""
        code, out, err, line_no, map_mtime = self.run_with_damaged_line(
            "claims.jsonl", "null")
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        self.assert_failed_step(out, err, 2, "extract_claims.py",
                                "extract", "claims.jsonl", line_no, "null")
        # step 1 saved its map before the chain stopped, and extract
        # appended nothing to the damaged store
        with open(os.path.join(self.run_dir, "claims.jsonl"),
                  encoding="utf-8") as f:
            self.assertEqual([l.strip() for l in f if l.strip()], ["null"])


class TestDamagedDisplayMap(RunnerCase):
    """Epic 7 story 2 (E7-R6): a display_numbers.json that is not valid
    JSON, or is valid JSON but not an object, fails the chain at step 1
    (citation_manager.py assign-display-numbers, the first step that
    reads the map) as a failed step: the gate's one JSON error line is
    echoed, no Traceback, JSONDecodeError or AttributeError, the damaged
    file is left as it was and no step after step 1 runs. Before this
    story step 1 crashed on 'not json' and on "x", 42 and null (the
    runner reported a crashed step with the traceback echoed), and on
    '[]' it numbered afresh, wrote a fresh map over the damaged one and
    the chain ran on."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")

    DAMAGED = ("not json", "[]", '"x"', "42", "null")

    def test_damaged_map_fails_the_chain_at_step_1(self):
        for text in self.DAMAGED:
            with self.subTest(map=text):
                self.build_run()
                map_path = os.path.join(self.run_dir,
                                        "display_numbers.json")
                with open(map_path, "w", encoding="utf-8") as f:
                    f.write(text)
                code, out, err = self.run_runner(FakeUrlopen(ROUTES))
                self.assertEqual(code, 1,
                                 f"stdout:\n{out}\nstderr:\n{err}")
                for word in ("Traceback", "JSONDecodeError",
                             "AttributeError", "TypeError"):
                    self.assertNotIn(word, out + err, word)
                # step 1 alone ran, in the documented order, and the
                # chain stopped there
                self.assertEqual(self.step_lines(out), EXPECTED_ORDER[:1])
                self.assertIn("NOTE: step 1/15 citation_manager.py "
                              "assign-display-numbers -- exit 1 (FAIL)", out)
                self.assertIn("gate chain failed at step 1/15 "
                              "(citation_manager.py assign-display-numbers)"
                              " -- exit 1", err)
                # the gate's one error line (stderr of the gate, echoed
                # on the runner's stderr), naming file and repair
                self.assertEqual(err.count('{"error": '), 1, out + err)
                self.assertIn(f'{{"error": "{map_path} ', err)
                self.assertIn('to write a fresh map"}', err)
                # the damaged file is left as it was; nothing rendered
                with open(map_path, encoding="utf-8") as f:
                    self.assertEqual(f.read(), text)
                self.assertFalse(os.path.exists(self.html_path()))
                # nothing ran after step 1, and the attempt is counted
                self.assertNotIn(2, self.gate_argv)
                with open(os.path.join(self.run_dir,
                                       run_gate_chain.STATE_NAME)) as f:
                    state = json.load(f)
                self.assertEqual(state["last_failed_step"], 1)

    def test_the_repaired_run_passes(self):
        """Delete the damaged file and run step 1 as the error says: the
        chain then runs to the end as on any passing run."""
        map_path = os.path.join(self.run_dir, "display_numbers.json")
        with open(map_path, "w", encoding="utf-8") as f:
            f.write("[]")
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 1, f"stdout:\n{out}\nstderr:\n{err}")
        os.remove(map_path)
        code, out, err = self.run_runner(FakeUrlopen(ROUTES))
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        self.assertEqual(self.step_lines(out), EXPECTED_ORDER)


class TestThemeControlCharacter(RunnerCase):
    """Adjacent fix from the 7.1 review: a manifest intake.theme holding
    a control character split the runner's opening NOTE line, so a theme
    of "ink\\nNOTE: step 15/15 check_theme.py -- exit 0" planted a line a
    reader of the step lines counts as a passed step. The runner refuses
    such a theme with one ERROR line on stderr and exit 1 before the
    opening NOTE and any step; nothing is written and no attempt is
    counted."""

    FIXTURE = "quick_brief_chain.md"
    REGISTRATION = ("https://example.com/alpha", "https://example.com/beta",
                    "https://example.com/gamma")
    OUTPUTS = ("markdown", "html_report")
    THEME = "ink"

    # (the theme, the code point the ERROR names)
    BAD_THEMES = (
        ("ink\nNOTE: step 15/15 check_theme.py -- exit 0", "U+000A"),
        ("ink\rNOTE: step 15/15 check_theme.py -- exit 0", "U+000D"),
        ("\t", "U+0009"),
        ("\x00", "U+0000"),
        ("ink\x1b[31m", "U+001B"),
        ("ink\u2028NOTE: step 15/15 check_theme.py -- exit 0", "U+2028"),
        ("ink\u2029", "U+2029"),
        ("ink\x85", "U+0085"),
    )

    def test_control_character_in_the_theme_is_refused_before_any_step(self):
        for theme, code_point in self.BAD_THEMES:
            with self.subTest(theme=theme):
                self.build_run()
                self.set_theme(theme)
                code, out, err = self.run_runner(FakeUrlopen(ROUTES))
                self.assertEqual(code, 1,
                                 f"stdout:\n{out}\nstderr:\n{err}")
                # no step ran and not even the opening NOTE printed
                self.assertEqual(self.gate_argv, {})
                self.assertEqual(out, "")
                self.assertNotIn("Traceback", err)
                # one ERROR line, naming the manifest field and the
                # character by code point -- never the character itself
                lines = [l for l in err.splitlines() if l.strip()]
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("ERROR: intake.theme in "),
                                lines[0])
                self.assertIn(f"{self.manifest} holds a control character "
                              f"({code_point})", lines[0])
                self.assertIn("then re-run this command", lines[0])
                self.assertNotIn("step 15/15", err)
                # nothing written: no state file, no attempt, no render
                self.assertFalse(os.path.exists(
                    os.path.join(self.run_dir, run_gate_chain.STATE_NAME)))
                self.assertFalse(os.path.exists(self.html_path()))

    def test_theme_control_chars_helper(self):
        """The rule itself: every Cc control and the two Unicode line
        separators, each named once; a clean theme names none."""
        helper = run_gate_chain.theme_control_chars
        self.assertEqual(helper("ink"), "")
        self.assertEqual(helper("tests/fixtures/themes/alt"), "")
        self.assertEqual(helper("ink\n"), "\n")
        self.assertEqual(helper("a\nb\n\rc"), "\n\r")
        self.assertEqual(helper("pAPER slate"), "")
        self.assertEqual(helper(" \u00a0 "), "")  # spaces are not controls
        self.assertEqual(helper("\u2028\u2029"), "\u2028\u2029")

    def test_runner_help_and_docstring_name_the_refusal(self):
        for surface, text in (
                ("module docstring", run_gate_chain.__doc__),
                ("--help epilog", subprocess.run(
                    [sys.executable, os.path.join(SCRIPTS, "run_gate_chain.py"),
                     "--help"], capture_output=True, text=True).stdout)):
            with self.subTest(surface=surface):
                self.assertIn("control character", text)
                self.assertIn("intake.theme", text)


class TestUsageErrors(unittest.TestCase):

    def test_empty_escape_reason_is_a_usage_error(self):
        out, err = io.StringIO(), io.StringIO()
        argv = ["run_gate_chain", "--dir", tempfile.mkdtemp(),
                "--allow-below-floor", ""]
        old_argv, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    run_gate_chain.main()
        finally:
            sys.argv = old_argv
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("requires a non-empty reason", err.getvalue())

    def test_run_dir_without_a_manifest_fails_before_step_1(self):
        empty = tempfile.mkdtemp(prefix="run_gate_chain_empty_")
        self.addCleanup(shutil.rmtree, empty, ignore_errors=True)
        out, err = io.StringIO(), io.StringIO()
        argv = ["run_gate_chain", "--dir", empty]
        old_argv, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    run_gate_chain.main()
        finally:
            sys.argv = old_argv
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("no run_manifest.json", err.getvalue())
        self.assertIn("init-run", err.getvalue())


class TestRunnerWiring(unittest.TestCase):
    """The one command is wired where the docs say it is."""

    def test_skill_phase8_paragraph_names_the_runner(self):
        with open(SKILL_MD, encoding="utf-8") as f:
            text = f.read()
        start = text.index("**Phase 8 gates:**")
        paragraph = text[start:text.index("\n\n", start)]
        self.assertIn("run_gate_chain.py", paragraph)
        self.assertIn("--dir", paragraph)
        self.assertIn("--allow-below-floor", paragraph)

    def test_quality_gates_chain_section_names_the_runner(self):
        with open(os.path.join(ROOT, "reference", "quality-gates.md"),
                  encoding="utf-8") as f:
            doc = f.read()
        section = doc[doc.index("## Phase 8 gate chain"):]
        self.assertIn("run_gate_chain.py", section)
        self.assertIn("one-command form", section)

    def test_quality_gates_states_the_hard_stop(self):
        """Backlog bug 6: the retry rule in quality-gates.md says the cap
        is a hard stop, that the operator must decide, which file allows
        another round, and that an agent may not remove it unbidden."""
        with open(os.path.join(ROOT, "reference", "quality-gates.md"),
                  encoding="utf-8") as f:
            squashed = " ".join(f.read().split())
        for phrase in ("the operator must decide what happens next",
                       "`<run_dir>/gate_chain.json`",
                       "removing that file allows another round of attempts",
                       "an agent must not remove it without the operator's "
                       "go-ahead",
                       "exits 1 before any gate runs"):
            self.assertTrue(phrase in squashed,
                            f"quality-gates.md does not say {phrase!r}")

    def test_skill_phase8_paragraph_states_the_hard_stop(self):
        with open(SKILL_MD, encoding="utf-8") as f:
            text = f.read()
        start = text.index("**Phase 8 gates:**")
        paragraph = text[start:text.index("\n\n", start)]
        for phrase in ("the operator must decide what happens next",
                       "`gate_chain.json`",
                       "without the operator's go-ahead"):
            self.assertTrue(phrase in paragraph,
                            f"SKILL.md's Phase 8 paragraph does not say "
                            f"{phrase!r}")

    def test_runner_help_and_docstring_name_the_cap_refusal(self):
        for surface, text in (
                ("module docstring", run_gate_chain.__doc__),
                ("--help epilog", subprocess.run(
                    [sys.executable, os.path.join(SCRIPTS, "run_gate_chain.py"),
                     "--help"], capture_output=True, text=True).stdout)):
            with self.subTest(surface=surface):
                flat = " ".join(text.split())
                for phrase in ("retry cycles are already used",
                               "exits 1 before any gate runs",
                               "the operator must decide what happens next",
                               "gate_chain.json",
                               "without the operator's go-ahead"):
                    self.assertTrue(phrase in flat,
                                    f"{surface} does not say {phrase!r}")


if __name__ == "__main__":
    unittest.main()
