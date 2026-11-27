#!/usr/bin/env python3
"""Install-docs tests (epic-install-requirements entry 2, E1-R2/E1-R3/
E1-R5 facts, findings F1, F2, F5; regression rule E1-R9).

Checked here, over README.md and requirements.txt plus a scan of every
doc for one rule:

  1. README's Install section has an "Optional tools" table whose header
     names the tool, what it enables, how to install it and what happens
     without it, with a row each for WeasyPrint, search-cli and
     LibreOffice (or a .pptx viewer);
  2. the WeasyPrint row carries the E1-R3 route word for word: uv tool
     or pipx first, the distro package second, Pango named with the link
     to WeasyPrint's first-steps page — and neither README nor
     requirements.txt says `pip install weasyprint`;
  3. the search-cli row says it is optional, needs API keys, installs
     from its current tap (paperfoot/tap; the old 199-biotechnologies
     tap no longer carries it) or cargo, and that the harness's built-in
     web search is the default without it;
  4. README states Python 3.10+ and that research runs need outbound
     internet while the test suite runs offline;
  5. README never calls requirements.txt an install list, and no doc
     tells users to run `pip install -r requirements.txt`;
  6. requirements.txt is a comment-only reference list of the same tools
     and routes that says it is not a pip requirements file.

Read-only: reads docs, asserts, writes nothing, needs no network. Fails
on feefd28 (no table, "Optional extras are listed in requirements.txt",
`pip install weasyprint` in requirements.txt, no network sentence).
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

README = os.path.join(ROOT, "README.md")
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")

PANGO_LINK = ("https://doc.courtbouillon.org/weasyprint/"
              "stable/first_steps.html")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def readme_lines():
    return read(README).splitlines()


def requirements_lines():
    return read(REQUIREMENTS).splitlines()


def doc_paths():
    """README, SKILL.md, requirements.txt and every .md under reference/,
    references/ and templates/ — the set the pip-install-r rule scans."""
    paths = [README, REQUIREMENTS]
    skill = os.path.join(ROOT, "SKILL.md")
    if os.path.exists(skill):
        paths.append(skill)
    for base in ("reference", "references", "templates"):
        base_path = os.path.join(ROOT, base)
        for dirpath, dirnames, filenames in os.walk(base_path):
            dirnames.sort()
            for filename in sorted(filenames):
                if filename.endswith(".md"):
                    paths.append(os.path.join(dirpath, filename))
    return paths


def table_rows(lines):
    """(index, text) of every markdown table row, with its header row
    and the separator that must follow one."""
    return [(i, line) for i, line in enumerate(lines)
            if line.startswith("|")]


def row_for(lines, needle):
    """The single table row mentioning needle (case-insensitive)."""
    hits = [line for _, line in table_rows(lines)
            if needle.lower() in line.lower()]
    if len(hits) != 1:
        raise AssertionError(
            f"expected exactly one table row naming {needle!r}, "
            f"found {len(hits)}: {hits}")
    return hits[0]


class TestOptionalToolsTable(unittest.TestCase):
    """E1-R2/F1: the Install section states every optional tool, what it
    enables, how to install it, and what happens without it."""

    def test_table_header_names_the_four_columns(self):
        lines = readme_lines()
        headers = [line for _, line in table_rows(lines)
                   if "Optional tool" in line]
        self.assertEqual(len(headers), 1,
                         "expected exactly one 'Optional tool' table header")
        header = headers[0]
        for column in ("What it enables", "How to install",
                       "What happens without it"):
            self.assertIn(column, header, column)
        index = lines.index(header)
        separator = lines[index + 1] if index + 1 < len(lines) else ""
        self.assertTrue(
            re.match(r"^\|[-\s|]+\|$", separator),
            f"no table separator row after the header: {separator!r}")
        self.assertIn("optional tools", read(README).lower())

    def test_rows_cover_every_optional_tool(self):
        lines = readme_lines()
        for tool in ("WeasyPrint", "search-cli", "LibreOffice"):
            row_for(lines, tool)  # raises unless exactly one row names it

    def test_weasyprint_row_carries_the_e1r3_route(self):
        row = row_for(readme_lines(), "WeasyPrint")
        for part in ("uv tool install weasyprint",
                     "pipx install weasyprint",
                     "pacman -S python-weasyprint",
                     "apt install weasyprint",
                     "brew install weasyprint",
                     "Pango",
                     PANGO_LINK):
            self.assertIn(part, row, part)
        self.assertIn("HTML report is the deliverable", row)

    def test_search_cli_row_states_the_facts(self):
        row = row_for(readme_lines(), "search-cli")
        for part in ("brew install paperfoot/tap/search-cli",
                     "cargo install agent-search", "API keys",
                     "built-in web search", "default"):
            self.assertIn(part, row, part)
        self.assertTrue("optional" in row.lower(),
                        "row must say search-cli is optional")

    def test_libreoffice_row_states_the_facts(self):
        row = row_for(readme_lines(), "LibreOffice")
        for part in (".pptx", "brew install --cask libreoffice"):
            self.assertIn(part, row, part)


class TestPythonAndNetwork(unittest.TestCase):
    """E1-R2: the install section states the Python floor and the
    network split (research runs need outbound internet; tests do not)."""

    def test_readme_states_python_310(self):
        self.assertIn("Python 3.10", read(README))

    def test_readme_states_the_network_split(self):
        text = read(README)
        self.assertIn("outbound internet", text)
        self.assertIn("offline", text)


def logical_lines(path):
    """(text,) with backslash-newline continuations joined, as
    doc_hygiene defines a logical line here; one command split across
    physical lines stays one line to judge."""
    joined = []
    text = ""
    for line in read(path).splitlines():
        if line.endswith("\\"):
            text += line[:-1] + " "
        else:
            joined.append(text + line)
            text = ""
    if text:
        joined.append(text)
    return joined


class TestNoPipInstallSteering(unittest.TestCase):
    """E1-R2/F1/F2: README never calls requirements.txt an install list,
    no doc tells users to run `pip install -r requirements.txt`, and
    neither README nor requirements.txt says `pip install weasyprint`."""

    def test_readme_mentions_of_requirements_are_the_reference_note(self):
        # Wrapped prose: judge the collapsed text, not physical lines.
        text = re.sub(r"\s+", " ", read(README))
        self.assertNotIn("install list", text)
        self.assertNotIn("Optional extras are listed in", text)
        self.assertIn(
            "requirements.txt` is not a pip requirements file", text)

    def test_no_doc_tells_users_to_pip_install_r(self):
        # A line may name the command only to forbid it ("do not run
        # `pip install -r requirements.txt`"); an affirmative mention —
        # no negation on the same logical line — is the failure.
        offenders = []
        for path in doc_paths():
            for line in logical_lines(path):
                if "pip install -r" not in line:
                    continue
                before = line[:line.index("pip install -r")].lower()
                # The negation must govern the command itself ("do not
                # run `pip install -r"), not a "don't" earlier on the line.
                if not re.search(r"\b(do not|don't|never)\s+(run\s+)?`?$",
                                 before):
                    offenders.append(
                        f"{os.path.relpath(path, ROOT)}: {line.strip()[:80]}")
        self.assertEqual(
            offenders, [],
            "docs must not tell users to run `pip install -r "
            "requirements.txt` (it is not a pip file)")

    def test_neither_file_gives_the_dead_search_cli_tap(self):
        # search-cli moved to paperfoot/search-cli; the old
        # 199-biotechnologies tap has no search-cli formula.
        for path in (README, REQUIREMENTS):
            self.assertNotIn("brew tap 199-biotechnologies/tap", read(path),
                             os.path.basename(path))

    def test_neither_file_says_pip_install_weasyprint(self):
        for path in (README, REQUIREMENTS):
            self.assertNotIn(
                "pip install weasyprint", read(path),
                f"{os.path.basename(path)} must give the E1-R3 route, "
                "not a bare pip install")


class TestRequirementsFile(unittest.TestCase):
    """E1-R2: requirements.txt is a comment-only reference list of the
    same tools and routes, labelled as not a pip requirements file."""

    def test_comment_only(self):
        for lineno, line in enumerate(requirements_lines(), 1):
            if line.strip():
                self.assertTrue(
                    line.startswith("#"),
                    f"requirements.txt:{lineno} is not a comment: "
                    f"{line.strip()[:80]}")

    def test_says_it_is_not_a_pip_file(self):
        text = read(REQUIREMENTS).lower()
        self.assertIn("not a pip requirements file", text)

    def test_lists_the_same_tools_and_routes_as_the_table(self):
        text = read(REQUIREMENTS)
        for part in ("weasyprint", "search-cli", "LibreOffice",
                     "uv tool install weasyprint",
                     "pipx install weasyprint",
                     "brew install paperfoot/tap/search-cli",
                     PANGO_LINK):
            self.assertIn(part, text, part)


if __name__ == "__main__":
    unittest.main(verbosity=2)
