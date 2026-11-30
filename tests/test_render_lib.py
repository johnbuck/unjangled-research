"""Engine adoption checks: the demo renders both files offline-complete
(no external src/href/@import/url references), esc() escapes HTML, the motif
SVG carries no text elements, the rendered classes are fully renamed, and no
file under skills/unjangled-research carries a trace of the engine's origin.
The origin-trace walk skips nested git repositories — the public-cut child
in public/ is a separate repo with its own suite — and a regression test
proves that rule on a synthetic tree, without the private denylist.
Origin and leak terms are read at runtime from the private, gitignored
.leak-denylist — the repo root's, or the main checkout's root when this runs
from a worktree — and both checks skip when that file is absent, so this
public file carries no private names (vendor/ dictionaries are skipped —
pre-existing corpus data)."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SCRIPTS = os.path.join(ROOT, "scripts")
ASSETS = os.path.join(ROOT, "assets", "render")


def leak_denylist_path():
    """The private .leak-denylist (gitignored): this checkout's root, or
    the main checkout's root when this is a git worktree. None if absent."""
    candidates = [os.path.join(ROOT, '.leak-denylist')]
    try:
        common = subprocess.run(
            ['git', '-C', ROOT, 'rev-parse', '--path-format=absolute',
             '--git-common-dir'], capture_output=True, text=True,
            timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        common = ''
    if common:
        candidates.append(os.path.join(os.path.dirname(common),
                                       '.leak-denylist'))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def leak_hit_lines(text, denylist_path):
    """Denylist lines whose term matches text, using the leak hook's format:
    plain lines are case-insensitive fixed strings, 're:' lines are
    case-insensitive regexes, '#' lines and blank lines are ignored. Returns
    line numbers only, so a failure never prints a private term."""
    hits = []
    low = text.lower()
    with open(denylist_path, encoding="utf-8") as fh:
        for number, raw in enumerate(fh, 1):
            entry = raw.strip()
            if not entry or entry.startswith('#'):
                continue
            if entry.startswith('re:'):
                if re.search(entry[3:], text, re.IGNORECASE):
                    hits.append(number)
            elif entry.lower() in low:
                hits.append(number)
    return hits


def run_demo(d):
    r = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "render_lib.py"), "--demo", d],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr


def demo_texts():
    """Render the demo into a throwaway dir; return (page_html, deck_html)."""
    with tempfile.TemporaryDirectory() as d:
        run_demo(d)
        page_html = open(os.path.join(d, "demo-page.html"), encoding="utf-8").read()
        deck_html = open(os.path.join(d, "demo-deck.html"), encoding="utf-8").read()
        return page_html, deck_html


def test_missing_theme_is_one_error_line():
    """OB 2.13 sweep: --theme naming a theme that does not exist is one
    ERROR line and exit 1 with nothing written (it tracebacked with
    ValueError on d43f4c8)."""
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "render_lib.py"),
             "--demo", d, "--theme", "no-such-theme"],
            capture_output=True, text=True,
        )
        assert r.returncode == 1, (r.returncode, r.stderr)
        assert r.stdout == "", r.stdout
        assert "Traceback" not in r.stderr, r.stderr
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        assert len(lines) == 1, r.stderr
        assert lines[0].startswith("ERROR:"), lines[0]
        assert "no-such-theme" in lines[0], lines[0]
        assert "--theme" in lines[0], lines[0]
        assert os.listdir(d) == [], os.listdir(d)


def test_demo_writes_both_files():
    with tempfile.TemporaryDirectory() as d:
        run_demo(d)
        for name in ("demo-page.html", "demo-deck.html"):
            path = os.path.join(d, name)
            assert os.path.isfile(path) and os.path.getsize(path) > 100, name
            assert "Sample data" in open(path, encoding="utf-8").read(), name


def test_no_http_references():
    """Self-contained output: no http:// or https:// in any src, href, @import,
    or url() of the generated files or the shipped CSS (checked as plain
    substrings, which is strictly stronger)."""
    texts = list(demo_texts())
    for fn in sorted(os.listdir(ASSETS)):
        with open(os.path.join(ASSETS, fn), encoding="utf-8") as f:
            texts.append(f.read())
    for i, text in enumerate(texts):
        assert "http://" not in text, f"http reference in output #{i}"
        assert "https://" not in text, f"https reference in output #{i}"
        assert "@import" not in text, f"@import in output #{i}"


def test_esc_escapes_html():
    sys.path.insert(0, SCRIPTS)
    from render_lib import esc
    raw = '<script>"a" & \'b\'</script>'
    out = esc(raw)
    assert "<" not in out and ">" not in out, out
    assert "&lt;script&gt;" in out and "&quot;a&quot;" in out, out
    assert "&amp;" in out and "&#x27;b&#x27;" in out, out


def test_motif_has_no_text_elements():
    sys.path.insert(0, SCRIPTS)
    from motif import motif
    svg = motif(seed=3)
    assert svg.startswith('<svg class="motif"'), svg[:40]
    assert 'aria-hidden="true"' in svg
    for tag in ("<text", "<tspan", "<title", "<desc", "<label"):
        assert tag not in svg.lower(), tag
    assert "<polygon" not in svg, "hexagon cells must not return"
    assert '<circle class="hx hx-o"' in svg and '<circle class="hx hx-fill"' in svg


def test_output_classes_renamed():
    page_html, deck_html = demo_texts()
    for text in (page_html, deck_html):
        assert "bh-" not in text, "old bh- class or token survived"
        assert "data-asset" not in text, "host-frame attribute survived"
        assert "Bridge" not in text, "host bridge code survived"
    path = leak_denylist_path()
    if path is None:
        return  # denylist absent: the literal checks above still ran
    for name, text in (("page", page_html), ("deck", deck_html)):
        hits = leak_hit_lines(text, path)
        assert not hits, f"origin traces in demo {name}: denylist lines {hits}"


def origin_trace_hits(root, denylist_path):
    """Walk the tree at root and return denylist hits as (relpath, line)
    pairs. The skill is the repo root; process material around it (archived
    review copies, benchmarks, planning docs, private research output,
    vendored libs) is out of scope for debranding. A directory carrying its
    own .git is a separate checkout, not part of this tree: the leakguard
    public-cut child at public/ (git-ignored here, exported to GitHub,
    running its own suite) is skipped by that rule, and so is any future
    nested clone — the rule reads the repository marker, never a folder
    name."""
    skip = {"vendor", "__pycache__", "archive", "benchmarks",
            "_bmad-output", "_bmad", "bmad", "research"}
    # scripts/source_evaluator.py's credibility domain list and DOI resolver
    # map hold public publisher domains, some of which share a word with a
    # private denylist entry. Lines there that carry a quoted domain literal
    # are dropped before matching; the rest of that file and every other file
    # are scanned in full. No term is named here.
    domain_literal = re.compile(r"""['"][a-z0-9.-]+\.(?:com|org|net|edu|gov)['"]""")
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [x for x in dirnames
                       if x not in skip and not x.startswith(".")
                       and not os.path.exists(os.path.join(dirpath, x, ".git"))]
        for fn in filenames:
            if fn.startswith("."):
                continue  # dot-files: the worktree .git pointer, the denylist itself
            file_path = os.path.join(dirpath, fn)
            try:
                with open(file_path, encoding="utf-8") as f:
                    text = f.read()
            except (UnicodeDecodeError, IsADirectoryError):
                continue
            rel = os.path.relpath(file_path, root)
            if rel == os.path.join("scripts", "source_evaluator.py"):
                text = "\n".join(ln for ln in text.splitlines()
                                  if not domain_literal.search(ln))
            for line in leak_hit_lines(text, denylist_path):
                hits.append((rel, line))
    return hits


def test_no_origin_traces():
    """No file of the skill tree carries a trace of the engine's origin.
    Nested checkouts — the public cut child in the main checkout — are
    separate repositories with their own suites and are not scanned.
    Skipped when the denylist is absent."""
    path = leak_denylist_path()
    if path is None:
        return
    hits = origin_trace_hits(ROOT, path)
    assert not hits, f"origin traces found (file, denylist line): {hits}"


def test_origin_scan_skips_nested_repos_only():
    """The nested-repository skip rule, proven without the private denylist
    or a real public/ (onboarding backlog bug 2, 2026-11-30: the main
    checkout's public/ mirror tripped the scan because the source_evaluator
    exemption is keyed to the parent's own rel path). A synthetic term
    planted inside a directory that carries its own .git — whatever the
    directory is called — is not a hit, while the same term in a plain
    folder named public, or in the outer tree, is a hit that names its
    path."""
    term = "zzorigintoken"
    with tempfile.TemporaryDirectory() as d:
        deny = os.path.join(d, ".leak-denylist")
        with open(deny, "w", encoding="utf-8") as fh:
            fh.write(f"{term}\n")
        os.makedirs(os.path.join(d, "scripts"))
        clean = os.path.join(d, "scripts", "plain.py")
        with open(clean, "w", encoding="utf-8") as fh:
            fh.write("# nothing to see\n")
        # a nested checkout, deliberately not named public: an own .git
        # marker plus a dirty mirror of the exempted file
        nested = os.path.join(d, "cutchild")
        os.makedirs(os.path.join(nested, "scripts"))
        os.mkdir(os.path.join(nested, ".git"))
        with open(os.path.join(nested, "scripts", "source_evaluator.py"),
                  "w", encoding="utf-8") as fh:
            fh.write(f"# {term}\n")
        # a folder merely named public, with no .git of its own, is scanned
        os.makedirs(os.path.join(d, "public"))
        with open(os.path.join(d, "public", "note.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(f"mentions {term}\n")
        assert sorted(origin_trace_hits(d, deny)) == [
            (os.path.join("public", "note.md"), 1)]
        with open(clean, "a", encoding="utf-8") as fh:
            fh.write(f"# {term}\n")
        assert sorted(origin_trace_hits(d, deny)) == [
            (os.path.join("public", "note.md"), 1),
            (os.path.join("scripts", "plain.py"), 1)]


def test_default_out_path_names_and_refusal():
    """The shared default-path helper (E1-R7): <stem>.html beside a report
    or slide list, <stem>_deck.html / <stem>_deck.pptx beside a report/model
    deck, <stem>.pptx beside a slide list; a default naming the input
    itself is refused."""
    sys.path.insert(0, SCRIPTS)
    from pathlib import Path
    from render_lib import default_out_path
    assert default_out_path("run/report.md", ".html") == Path("run/report.html")
    assert default_out_path("run/deck.json", ".html") == Path("run/deck.html")
    assert default_out_path("run/report.md", "_deck.html") == Path("run/report_deck.html")
    assert default_out_path("run/deck.json", ".pptx") == Path("run/deck.pptx")
    assert default_out_path("run/report.md", "_deck.pptx") == Path("run/report_deck.pptx")
    assert default_out_path(Path("run/model.json"), ".html") == Path("run/model.html")
    assert default_out_path("run/notes", ".pptx") == Path("run/notes.pptx")
    try:
        default_out_path("run/deck.html", ".html")
    except ValueError as exc:
        assert "overwrite" in str(exc) and "--out" in str(exc), exc
    else:
        raise AssertionError("default_out_path accepted overwriting its input")


def test_read_json_input_covers_every_bad_input():
    """The one shared JSON reader (epic 4 sweep): missing, unreadable (a
    directory, no read permission), not UTF-8 text, not valid JSON (an
    empty file, a UTF-8 BOM) and — with object_label — a top level that
    is not an object each raise JsonInputError with one message naming
    the file and the fix; a valid object reads back unchanged (on
    3c9c5ad no such reader exists, so this test fails there)."""
    sys.path.insert(0, SCRIPTS)
    from render_lib import JsonInputError, read_json_input

    def message(path, **kw):
        try:
            read_json_input(path, "somescript", "do the repair", **kw)
        except JsonInputError as exc:
            return str(exc)
        raise AssertionError(f"read_json_input accepted {path!r}")

    with tempfile.TemporaryDirectory() as d:
        good = os.path.join(d, "good.json")
        with open(good, "w", encoding="utf-8") as fh:
            fh.write('{"a": 1}')
        assert read_json_input(good, "somescript", "do the repair") == {"a": 1}
        assert read_json_input(
            good, "somescript", "do the repair",
            object_label="run manifest") == {"a": 1}

        missing = message(os.path.join(d, "none.json"))
        assert missing.startswith(
            "file not found: "), missing
        assert missing.endswith("check the path, then run somescript again")

        directory = os.path.join(d, "adir")
        os.mkdir(directory)
        unreadable_line = "could not be read (Is a directory)"
        unreadable = message(directory)
        assert unreadable_line in unreadable, unreadable
        assert unreadable.endswith(
            "fix the path or its permissions, then run somescript again")

        for name, body in (("empty", b""), ("bom", b"\xef\xbb\xbf{}"),
                           ("invalid", b"{bad")):
            path = os.path.join(d, name + ".json")
            with open(path, "wb") as fh:
                fh.write(body)
            line = message(path)
            assert path in line and "is not valid JSON" in line, line
            assert line.endswith("fix the file or do the repair"), line

        raw = os.path.join(d, "raw.json")
        with open(raw, "wb") as fh:
            fh.write(b"\xff\xfe\x7b\x7d")
        line = message(raw)
        assert raw in line and "not UTF-8" in line, line
        assert line.endswith("do the repair"), line

        for body in ("[1, 2]", "null", "5"):
            path = os.path.join(d, "nonobj.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            line = message(path, object_label="run manifest")
            assert "not a run manifest" in line and path in line, line
            assert line.endswith("do the repair"), line

        if hasattr(os, "geteuid") and os.geteuid() != 0:
            locked = os.path.join(d, "locked.json")
            with open(locked, "wb") as fh:
                fh.write(b"{}")
            os.chmod(locked, 0)
            try:
                line = message(locked)
                assert locked in line and "could not be read" in line, line
            finally:
                os.chmod(locked, 0o600)


if __name__ == "__main__":
    test_demo_writes_both_files()
    test_no_http_references()
    test_missing_theme_is_one_error_line()
    test_esc_escapes_html()
    test_motif_has_no_text_elements()
    test_output_classes_renamed()
    test_no_origin_traces()
    test_origin_scan_skips_nested_repos_only()
    test_default_out_path_names_and_refusal()
    test_read_json_input_covers_every_bad_input()
    print("all 10 render_lib tests ran and passed")
