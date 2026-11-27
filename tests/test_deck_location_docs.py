#!/usr/bin/env python3
"""Deck-location doc checks (epic-first-run-docs entry 2, E4-R3).

Checked here:

  1. reference/slide-decks.md states the one deck location: Paths A and
     B beside the report in its run folder, Path C in the run folder
     output_location.py run-dir prints — both layouts named exactly
     once — plus the deck.json / deck.html / deck.pptx (and
     report_deck.html / report_deck.pptx) names;
  2. no doc under README.md, SKILL.md, reference/, references/ or
     templates/ writes a deck to a literal /tmp path, and the worked
     example sends its preview renders to a mktemp -d scratch folder;
  3. every scripts/*.py command in the worked example parses against
     that script's real (subcommand-aware) argparse --help;
  4. the worked example runs exactly as written from the skill
     directory in a temp HOME with a saved no-vault choice: run-dir
     names the folder, the doc's slide list lands there as deck.json,
     the renders without --out write deck.html and deck.pptx beside it,
     and each renderer prints the path it wrote. The LibreOffice
     preview commands are noted-and-skipped when the tools are absent
     (they are checks, not deliverables).

Fails on ad1692e (no stated location; the /tmp/q3-deck example).
Writes only in temp dirs; needs no network.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
GUIDE = os.path.join(ROOT, "reference", "slide-decks.md")

VAULT_LAYOUT = "<vault>/Research/[Topic]_[YYYYMMDD]/"
NO_VAULT_LAYOUT = "~/Documents/[Topic]_Research_[YYYYMMDD]/"
WORKED_HEADING = "## Worked example"
LOCATION_HEADING = "## Where a deck lands"

# A doc command: python3, then scripts/X.py, then a tail that stops at
# the end of the line or the closing backtick of a code span.
DOC_COMMAND_RE = re.compile(
    r"(python3)(\s+)(scripts/[A-Za-z0-9_]+\.py)([^\n`]*)")

DECK_SCRIPTS = ("deck_spec.py", "render_deck.py", "render_pptx.py",
                "check_theme.py")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def doc_paths():
    """README.md, SKILL.md and every .md under reference/, references/
    and templates/ — every doc a deck example may appear in."""
    paths = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "SKILL.md")]
    for base in ("reference", "references", "templates"):
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, base)):
            dirnames.sort()
            for name in sorted(filenames):
                if name.endswith(".md"):
                    paths.append(os.path.join(dirpath, name))
    return paths


def worked_example_section():
    text = read(GUIDE)
    assert WORKED_HEADING in text, "slide-decks.md has no worked example"
    body = text[text.index(WORKED_HEADING) + len(WORKED_HEADING):]
    nxt = body.find("\n## ")
    return body if nxt == -1 else body[:nxt]


def flag_tokens(tokens):
    """Flags of a command tail, tolerating bracket notation
    ([deck.json]) and =-joined values."""
    flags = []
    for token in tokens:
        token = token.lstrip("[").split("=", 1)[0]
        if token.startswith("-") and len(token) > 1:
            flags.append(token)
    return flags


def worked_commands():
    """Every python3 scripts/X.py command in the worked example, in doc
    order: {lineno, command, script, sub, flags}. The tail is cut at
    shell separators (&&, ||, |, ;) so a piped second command — the
    run-dir JSON extraction — is not mis-read as flags of the first."""
    out = []
    for lineno, line in enumerate(worked_example_section().splitlines(), 1):
        for m in DOC_COMMAND_RE.finditer(line):
            tail = re.split(r"\s&&|\s\|\||\s\|\s|;", m.group(4))[0]
            tokens = tail.split()
            sub = None
            if tokens and not tokens[0].startswith("-"):
                sub, tokens = tokens[0], tokens[1:]
            out.append({
                "lineno": lineno,
                "command": m.group(1) + " " + m.group(3) + tail,
                "script": m.group(3),
                "sub": sub,
                "flags": flag_tokens(tokens),
            })
    return out


def test_guide_states_the_one_deck_location():
    text = read(GUIDE)
    assert "output_location.py" in text, (
        "slide-decks.md does not name output_location.py")
    assert "run-dir" in text, "slide-decks.md does not name run-dir"
    assert text.count(VAULT_LAYOUT) == 1, (
        "the vault layout must be stated exactly once in slide-decks.md "
        f"(found {text.count(VAULT_LAYOUT)})")
    assert text.count(NO_VAULT_LAYOUT) == 1, (
        "the no-vault layout must be stated exactly once in slide-decks.md "
        f"(found {text.count(NO_VAULT_LAYOUT)})")
    assert "beside the report" in text, (
        "slide-decks.md does not send Paths A and B beside the report")
    for name in ("deck.json", "deck.html", "deck.pptx",
                 "report_deck.html", "report_deck.pptx"):
        assert name in text, f"slide-decks.md does not name {name}"
    # the statement itself lives in one section, with the exit-3
    # ask-once flow and the Paths A/B rule — not scattered phrases
    assert LOCATION_HEADING in text, (
        f"slide-decks.md has no {LOCATION_HEADING!r} section")
    body = text[text.index(LOCATION_HEADING) + len(LOCATION_HEADING):]
    nxt = body.find("\n## ")
    section = body if nxt == -1 else body[:nxt]
    for token in ("Paths A and B", "beside the report", "Path C",
                  "run-dir", VAULT_LAYOUT, NO_VAULT_LAYOUT, "Exit 3",
                  "ask the user once", "set --vault PATH", "set --no-vault",
                  "never ask again", "deck.json"):
        assert token in section, (
            f"the {LOCATION_HEADING!r} section does not say {token!r}")


def test_no_doc_writes_a_deck_to_tmp():
    failures = []
    for path in doc_paths():
        rel = os.path.relpath(path, ROOT)
        for lineno, line in enumerate(read(path).splitlines(), 1):
            if "/tmp" not in line:
                continue
            if any(s in line for s in DECK_SCRIPTS) or "deck" in line.lower():
                failures.append(f"{rel}:{lineno}: {line.strip()[:90]}")
    assert failures == [], (
        "deck examples written to a literal /tmp path:\n  "
        + "\n  ".join(failures))


def test_worked_example_previews_use_a_scratch_folder():
    section = worked_example_section()
    assert "/tmp" not in section, (
        "the worked example names a literal /tmp path")
    assert "mktemp -d" in section, (
        "the worked example's previews must go to a mktemp -d scratch "
        "folder, not a deliverables folder")


def test_worked_example_commands_parse():
    cmds = worked_commands()
    assert any(c["script"].endswith("output_location.py")
               and c["sub"] == "run-dir" for c in cmds), (
        "the worked example never asks run-dir for the run folder")
    failures = []
    for c in cmds:
        script_file = os.path.join(ROOT, c["script"])
        if not os.path.isfile(script_file):
            failures.append(
                f"line {c['lineno']}: {c['script']} does not exist")
            continue
        argv = [sys.executable, script_file]
        argv += [c["sub"], "--help"] if c["sub"] else ["--help"]
        run = subprocess.run(argv, capture_output=True, text=True)
        if run.returncode != 0:
            failures.append(
                f"line {c['lineno']}: {' '.join(argv[1:])} exited "
                f"{run.returncode}")
            continue
        help_text = run.stdout + run.stderr
        for flag in c["flags"]:
            if not re.search(re.escape(flag) + r"(?![\w-])", help_text):
                where = "%s --help" % c["sub"] if c["sub"] else "--help"
                failures.append(
                    f"line {c['lineno']}: {flag} missing from "
                    f"{c['script']} {where}")
    assert failures == [], (
        "worked-example commands that do not parse against their "
        "script:\n  " + "\n  ".join(failures))


def test_worked_example_runs_as_written():
    cmds = worked_commands()
    with tempfile.TemporaryDirectory() as tmp:
        home = os.path.join(tmp, "home")
        xdg = os.path.join(tmp, "xdg")
        os.makedirs(home)
        os.makedirs(xdg)
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=xdg)

        def run_doc(argv):
            return subprocess.run(argv, cwd=ROOT, capture_output=True,
                                  text=True, env=env)

        # the doc's location section: with no saved choice an agent asks
        # once and saves; the test saves the no-vault choice, as the
        # worked example's run-dir then prints the Documents layout
        saved = run_doc(["python3", os.path.join(
            ROOT, "scripts", "output_location.py"), "set", "--no-vault"])
        assert saved.returncode == 0, saved.stderr

        # 1. the run-dir block, exactly as written (the RUN_DIR
        #    assignment and the mkdir), then print what it assigned
        rd = next(c for c in cmds
                  if c["script"].endswith("output_location.py")
                  and c["sub"] == "run-dir")
        rd_block = next(b for b in re.findall(
            r"```bash\n(.*?)```", worked_example_section(), re.S)
            if "output_location.py run-dir" in b)
        result = run_doc(["bash", "-ec",
                          rd_block + '\nprintf "%s" "$RUN_DIR"\n'])
        assert result.returncode == 0, (rd_block, result.stderr)
        run_dir = result.stdout
        assert os.path.isdir(run_dir), (
            f"the run-dir block did not create {run_dir!r}")
        assert run_dir.startswith(home + os.sep + "Documents" + os.sep), (
            f"with no vault saved the folder must be under "
            f"{home}{os.sep}Documents, got {run_dir}")
        assert "/Q3_support_review_Research_" in run_dir, run_dir

        # 2. the doc's slide list, written as deck.json in that folder
        blocks = re.findall(r"```json\n(.*?)```",
                            worked_example_section(), re.S)
        assert blocks, "the worked example shows no slide list"
        deck = json.loads(blocks[0])
        with open(os.path.join(run_dir, "deck.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(deck, fh, indent=2)
            fh.write("\n")

        # 3. every other worked-example command, in doc order, as
        #    written ($RUN_DIR from the assignment above)
        run_env = dict(env, RUN_DIR=run_dir)
        for c in cmds:
            if c is rd:
                continue
            run = subprocess.run(["bash", "-c", c["command"]], cwd=ROOT,
                                 capture_output=True, text=True,
                                 env=run_env)
            assert run.returncode == 0, (c["command"], run.stderr)
            if "deck_spec.py" in c["command"]:
                assert "valid:" in run.stdout, run.stdout
            if "render_deck.py" in c["command"]:
                assert f"wrote {run_dir}deck.html" in run.stdout, run.stdout
            if "render_pptx.py" in c["command"]:
                assert f"wrote {run_dir}deck.pptx" in run.stdout, run.stdout

        # 4. the files land where the doc says, input intact
        with open(os.path.join(run_dir, "deck.json"), encoding="utf-8") as fh:
            reloaded = json.load(fh)
        assert reloaded == deck, "a renderer overwrote the slide list"
        for name in ("deck.json", "deck.html", "deck.pptx"):
            path = os.path.join(run_dir, name)
            assert os.path.isfile(path), path
            assert os.path.getsize(path) > 0, path

        # 5. the preview block (mktemp -d / soffice / pdftoppm — not
        #    scripts/*.py commands, so not in worked_commands): run it
        #    as written where the tools exist, skip with a note
        #    elsewhere; it is a check, not a deliverable
        preview_blocks = [b for b in re.findall(
            r"```bash\n(.*?)```", worked_example_section(), re.S)
            if "soffice" in b]
        assert preview_blocks, "the worked example has no preview block"
        if shutil.which("soffice") and shutil.which("pdftoppm"):
            preview = subprocess.run(["bash", "-c", preview_blocks[0]],
                                     cwd=ROOT, capture_output=True,
                                     text=True, env=run_env)
            assert preview.returncode == 0, (preview_blocks[0],
                                             preview.stderr)
        else:
            print("NOTE: skipping the worked example's LibreOffice "
                  "preview commands — soffice or pdftoppm not installed")


if __name__ == "__main__":
    test_guide_states_the_one_deck_location()
    test_no_doc_writes_a_deck_to_tmp()
    test_worked_example_previews_use_a_scratch_folder()
    test_worked_example_commands_parse()
    test_worked_example_runs_as_written()
    print("all 5 deck-location doc checks ran and passed")
