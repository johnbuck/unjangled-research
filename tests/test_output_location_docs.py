#!/usr/bin/env python3
"""Output-location doc checks (epic-install-requirements entry 8,
E1-R8/E1-R9, initiative requirement H23).

Checked here, read-only over the docs:

  1. SKILL.md, README.md, reference/intake.md, reference/report-assembly.md
     and reference/continuation.md each name output_location.py run-dir and
     both run-folder layouts — <vault>/Research/[Topic]_[YYYYMMDD]/ with a
     saved Obsidian vault, ~/Documents/[Topic]_Research_[YYYYMMDD]/ without
     one — so no doc hard-codes ~/Documents/ as the only location;
  2. SKILL.md tells the agent to ask the user once on exit 3 and never
     again, and intake.md and report-assembly.md carry the exit-3 flow;
  3. every scripts/*.py command those five docs name parses against that
     script's real argparse: the doc's subcommand (when present) answers
     --help with exit 0, and every flag the doc uses appears in it.

Fails on feefd28 (no run-dir, no vault layout, ~/Documents as the only
location). Read-only: reads docs and runs --help subprocesses; writes
nothing and needs no network.
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")

DOCS = [
    ("SKILL.md", os.path.join(ROOT, "SKILL.md")),
    ("README.md", os.path.join(ROOT, "README.md")),
    ("reference/intake.md", os.path.join(ROOT, "reference", "intake.md")),
    ("reference/report-assembly.md",
     os.path.join(ROOT, "reference", "report-assembly.md")),
    ("reference/continuation.md",
     os.path.join(ROOT, "reference", "continuation.md")),
]

VAULT_LAYOUT = "Research/[Topic]_[YYYYMMDD]/"
NO_VAULT_LAYOUT = "~/Documents/[Topic]_Research_[YYYYMMDD]/"

# A doc command: an optional python3, then scripts/X.py, then a tail that
# stops at the end of the line or the closing backtick of a code span.
DOC_COMMAND_RE = re.compile(
    r"(?:python3\s+)?(scripts/[A-Za-z0-9_]+\.py)((?: [^`\n]+)?)")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def logical_lines(path):
    """Physical lines with backslash-newline continuations joined, so one
    command split across lines is checked as one command."""
    joined = []
    start, text = None, ""
    for lineno, line in enumerate(read(path).splitlines(), 1):
        if start is None:
            start = lineno
        if line.endswith("\\"):
            text += line[:-1] + " "
        else:
            text += line
            joined.append((start, text))
            start, text = None, ""
    if start is not None:
        joined.append((start, text))
    return joined


def flag_tokens(tokens):
    """Flags of a command tail, tolerating bracket notation
    ([--date YYYYMMDD]) and =-joined values."""
    flags = []
    for token in tokens:
        token = token.lstrip("[").split("=", 1)[0]
        if token.startswith("-") and len(token) > 1:
            flags.append(token)
    return flags


def test_docs_name_run_dir_and_both_layouts():
    for rel, path in DOCS:
        text = read(path)
        assert "output_location.py" in text, (
            f"{rel} does not name output_location.py")
        assert "run-dir" in text, f"{rel} does not name run-dir"
        assert VAULT_LAYOUT in text, (
            f"{rel} does not name the vault layout "
            f"<vault>/{VAULT_LAYOUT}")
        assert NO_VAULT_LAYOUT in text, (
            f"{rel} does not name the no-vault layout {NO_VAULT_LAYOUT}")


def test_no_doc_gives_documents_as_the_only_location():
    """Checked per paragraph, so one stray ~/Documents/-only line in a doc
    that names both layouts elsewhere still fails."""
    for rel, path in DOCS:
        for para in re.split(r"\n\s*\n", read(path)):
            if "~/Documents/" in para:
                assert VAULT_LAYOUT in para, (
                    f"{rel} gives ~/Documents/ as the only location in:\n"
                    f"{para.strip()[:200]}")


def section(text, start, end):
    """The slice of text from the start marker up to the end marker."""
    assert start in text, f"marker not found: {start!r}"
    begin = text.index(start)
    stop = text.find(end, begin + len(start))
    return text[begin:] if stop == -1 else text[begin:stop]


def test_skill_says_ask_once_on_exit_3_and_never_again():
    """Both SKILL.md spots carry the exit-3 flow: the Step 0 intake section
    and the Output files section."""
    text = read(os.path.join(ROOT, "SKILL.md"))
    spots = [
        ("Step 0", section(text, "## Step 0", "\n---")),
        ("Output files", section(text, "**Output files", "**Delivery:**")),
    ]
    for name, body in spots:
        assert re.search(r"[Ee]xits? 3", body), (
            f"SKILL.md {name} does not name exit 3")
        assert "ask the user once" in body, (
            f"SKILL.md {name} must tell the agent to ask the user once")
        assert "never ask again" in body, (
            f"SKILL.md {name} must say the agent never asks again")


def test_setup_docs_carry_the_exit_3_flow():
    """intake.md and report-assembly.md also document the exit-3 flow:
    name exit 3 and the never-ask-again rule."""
    for rel in ("reference/intake.md", "reference/report-assembly.md"):
        text = read(os.path.join(ROOT, rel))
        assert "Exit 3" in text, f"{rel} does not name exit 3"
        assert "never ask again" in text, (
            f"{rel} must say the agent never asks again")


def test_no_person_fallback_documented():
    """Refactor sweep (entry 1.9), entry 1.8's recorded follow-up: the
    stated-choices path with nobody to ask must not dead-end on exit 3.
    SKILL.md's Step 0 output-location paragraph and intake.md's
    no-person section both carry the --no-save-fallback rule: for this run
    only, never `set`, the first interactive run still asks, and a folder
    the stated choices name wins."""
    spots = [
        ("SKILL.md Step 0",
         section(read(os.path.join(ROOT, "SKILL.md")),
                 "**Output location — asked once, remembered.**",
                 "\n---")),
        ("reference/intake.md",
         section(read(os.path.join(ROOT, "reference", "intake.md")),
                 "## Running with no person present",
                 "## Recording the choices")),
    ]
    for name, body in spots:
        assert "--no-save-fallback" in body, (
            f"{name} does not name run-dir --no-save-fallback")
        assert "for this run only" in body, (
            f"{name} must say the fallback folder is for this run only")
        assert re.search(r"without running `?set`?|never `?set`?", body), (
            f"{name} must say set is not run")
        assert "still asks" in body, (
            f"{name} must say the first interactive run still asks")
        assert "stated choices" in body and "wins" in body, (
            f"{name} must say a folder the stated choices name wins")


def test_doc_commands_parse_against_scripts_argparse():
    failures = []
    for rel, path in DOCS:
        for lineno, line in logical_lines(path):
            for m in DOC_COMMAND_RE.finditer(line):
                script, tail = m.group(1), m.group(2)
                script_file = os.path.join(ROOT, script)
                if not os.path.isfile(script_file):
                    failures.append(f"{rel}:{lineno}: {script} does not exist")
                    continue
                tokens = tail.split()
                sub = None
                if tokens and not tokens[0].startswith("-"):
                    sub, tokens = tokens[0], tokens[1:]
                flags = flag_tokens(tokens)
                if sub is None and not flags:
                    # A bare scripts/X.py mention carries nothing to
                    # parse; md_to_html.py answers --help with exit 0
                    # (it has had argparse since OB 2.8), and a bare
                    # mention still holds no subcommand or flags.
                    continue
                argv = [sys.executable, script_file]
                argv += [sub, "--help"] if sub else ["--help"]
                run = subprocess.run(argv, capture_output=True, text=True)
                if run.returncode != 0:
                    failures.append(
                        f"{rel}:{lineno}: {' '.join(argv)} exited "
                        f"{run.returncode}")
                    continue
                help_text = run.stdout + run.stderr
                for flag in flags:
                    if not re.search(re.escape(flag) + r"(?![\w-])",
                                     help_text):
                        failures.append(
                            f"{rel}:{lineno}: {flag} missing from {script} "
                            f"{'%s --help' % sub if sub else '--help'}")
    assert failures == [], (
        "doc commands that do not parse against their script:\n  "
        + "\n  ".join(failures))


if __name__ == "__main__":
    test_docs_name_run_dir_and_both_layouts()
    test_no_doc_gives_documents_as_the_only_location()
    test_skill_says_ask_once_on_exit_3_and_never_again()
    test_setup_docs_carry_the_exit_3_flow()
    test_no_person_fallback_documented()
    test_doc_commands_parse_against_scripts_argparse()
    print("all 6 output-location doc checks ran and passed")
