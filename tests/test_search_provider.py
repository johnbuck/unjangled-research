#!/usr/bin/env python3
"""Search-provider doc checks (epic-install-requirements entry 5,
E1-R5/E1-R9, findings F5 and F6; extended by epic-first-run-docs
entry 3, E4-R2).

Checked here, read-only over the docs:

  1. reference/methodology.md holds the ONE search fallback chain: an
     ordered list whose first step checks `command -v search`, phrased
     by capability (search-cli; the harness's built-in web search tool;
     its URL-fetch tool; curl), and that chain's list opener appears
     exactly once across the scanned docs — no second chain anywhere;
  2. the forbidden strings are gone: no "always use first" for
     search-cli, no `type="neural"` (WebSearch has no type parameter),
     and no harness-only tool names — "Task tool", "WebSearch",
     "WebFetch", "mcp__", plus the dodges "Task(", "subagent_type",
     "Agent tool", "web_search", "web_fetch", "Grep/Read",
     "Bash tool" — in any scanned doc, SKILL.md included;
  3. reference/intake.md and reference/report-assembly.md link the
     chain by its anchor instead of restating it, and their init-run
     examples record the provider with --search-provider;
     references/source-access.md links the chain the same way, at
     ../reference/methodology.md#search-fallback-chain;
  4. every scanned doc that mentions search-cli says it needs API keys
     or a paid login and gives the current install route (the paperfoot
     tap or cargo), matching README's row.

Fails on ad1692e (methodology.md's "Task tool" lines, no
source-access.md link) and on feefd28 ("always use first", two
disagreeing chains, `type="neural"`, no --search-provider anywhere).
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SKILL = os.path.join(ROOT, "SKILL.md")
METHODOLOGY = os.path.join(ROOT, "reference", "methodology.md")
INTAKE = os.path.join(ROOT, "reference", "intake.md")
ASSEMBLY = os.path.join(ROOT, "reference", "report-assembly.md")
SOURCE_ACCESS = os.path.join(ROOT, "references", "source-access.md")
README = os.path.join(ROOT, "README.md")

# The single chain's ordered-list opener: "1. ... command -v search ...".
# Bullet lists and pointer sentences never match, so only a restated
# chain (a second numbered list opening with the check) trips this.
CHAIN_OPENER = re.compile(r"(?m)^1\. .*\bcommand -v search\b")

CHAIN_ANCHOR = "#search-fallback-chain"
SOURCE_ACCESS_LINK = "../reference/methodology.md" + CHAIN_ANCHOR
INSTALL_ROUTES = ("brew install paperfoot/tap/search-cli",
                  "cargo install agent-search")

# Tool names only one harness has; the docs name the capability
# instead (a subagent, local file search and reading, the harness's
# built-in web search tool). The rest close the easy dodges: the
# Task call syntax and its parameter, the same tool's newer name
# ("Agent tool"), the snake_case web tools other harnesses ship, and
# the old Grep/Read and Bash-tool lines.
# Case-sensitive, so "web search" and "Claude Code" stay allowed.
FORBIDDEN_TOOL_NAMES = ("Task tool", "WebSearch", "WebFetch", "mcp__",
                        "Task(", "subagent_type", "Agent tool",
                        "web_search", "web_fetch", "Grep/Read",
                        "Bash tool")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def doc_paths():
    """SKILL.md and README plus every .md under reference/,
    references/ and templates/ — the doc set the wording rules
    scan."""
    paths = [SKILL, README]
    for base in ("reference", "references", "templates"):
        base_path = os.path.join(ROOT, base)
        for dirpath, dirnames, filenames in os.walk(base_path):
            dirnames.sort()
            for filename in sorted(filenames):
                if filename.endswith(".md"):
                    paths.append(os.path.join(dirpath, filename))
    return paths


def chain_steps():
    """The chain's ordered steps: the first contiguous run of numbered
    lines after the '#### Search fallback chain' heading. Stops at the
    first non-numbered line, so later numbered lists in the file (Step
    3's results checklist) never contaminate the count."""
    text = read(METHODOLOGY)
    assert "#### Search fallback chain" in text, (
        "methodology.md has no '#### Search fallback chain' heading")
    tail = text[text.index("#### Search fallback chain"):]
    steps = []
    for line in tail.splitlines()[1:]:
        if re.match(r"^\d+\. ", line):
            steps.append(line)
        elif steps:
            break
    return steps


def test_methodology_chain_checks_search_first_and_is_capability_phrased():
    steps = chain_steps()
    assert len(steps) == 4, f"expected a 4-step chain, got {len(steps)}"
    assert "command -v search" in steps[0], "step 1 must check command -v search"
    assert "search-cli" in steps[0], "step 1 names search-cli as the found tool"
    assert re.search(r"harness's built-in web search", steps[1]), steps[1]
    assert "URL-fetch" in steps[2], steps[2]
    assert "curl" in steps[3], steps[3]


def test_the_chain_appears_once_across_the_docs():
    # Count every opener, not just the files holding one: a second
    # ordered chain inside methodology.md itself must fail too.
    holders = [os.path.relpath(p, ROOT)
               for p in doc_paths()
               for _ in CHAIN_OPENER.findall(read(p))]
    assert holders == [os.path.relpath(METHODOLOGY, ROOT)], (
        f"the chain's ordered list must appear once, in methodology.md, "
        f"found: {holders}")


def test_forbidden_chain_strings_are_gone():
    offenders = []
    for path in doc_paths():
        rel = os.path.relpath(path, ROOT)
        text = read(path)
        if "always use first" in text:
            offenders.append(f"{rel}: 'always use first' for search-cli")
        if 'type="neural"' in text:
            offenders.append(f'{rel}: type="neural" (no such WebSearch parameter)')
    assert offenders == [], offenders


def test_no_scanned_doc_names_a_harness_specific_tool():
    offenders = []
    for path in doc_paths():
        rel = os.path.relpath(path, ROOT)
        text = read(path)
        for needle in FORBIDDEN_TOOL_NAMES:
            if needle in text:
                offenders.append(f"{rel}: names {needle}")
    assert offenders == [], offenders


def test_methodology_records_the_provider_through_the_flag():
    text = read(METHODOLOGY)
    assert "--search-provider" in text, (
        "methodology.md must say how the provider is recorded")
    assert "provider_config.primary" in text


def test_intake_and_assembly_link_the_chain_and_record_the_provider():
    for path in (INTAKE, ASSEMBLY):
        rel = os.path.relpath(path, ROOT)
        text = read(path)
        assert ("methodology.md" + CHAIN_ANCHOR) in text, (
            f"{rel} must link methodology.md's chain, not restate it")
        assert "--search-provider" in text, (
            f"{rel} init-run examples must record the provider")


def test_source_access_links_the_chain():
    text = read(SOURCE_ACCESS)
    assert SOURCE_ACCESS_LINK in text, (
        "source-access.md must link methodology.md's chain, not restate "
        "it")


def test_docs_mentioning_search_cli_give_keys_notice_and_route():
    offenders = []
    for path in doc_paths():
        text = read(path)
        if "search-cli" not in text:
            continue
        rel = os.path.relpath(path, ROOT)
        if not re.search(r"API keys|paid ", text):
            offenders.append(f"{rel}: mentions search-cli without the "
                             "API-keys/paid-login notice")
        for route in INSTALL_ROUTES:
            if route not in text:
                offenders.append(f"{rel}: missing install route '{route}'")
    assert offenders == [], offenders


def test_engine_prompt_points_at_the_chain():
    """scripts/research_engine.py's RETRIEVE prompt links the chain by its
    anchor instead of restating it (refactor sweep, entry 1.9; entry 1.5
    routed the old 'Primary: search-cli / Fallback' bullets here)."""
    text = read(os.path.join(ROOT, "scripts", "research_engine.py"))
    assert ("reference/methodology.md" + CHAIN_ANCHOR) in text, (
        "research_engine.py must point at methodology.md's chain")
    assert "Primary: search-cli" not in text, (
        "research_engine.py restates a primary/fallback chain the "
        "retrieval prompt no longer owns")


if __name__ == "__main__":
    test_methodology_chain_checks_search_first_and_is_capability_phrased()
    test_the_chain_appears_once_across_the_docs()
    test_forbidden_chain_strings_are_gone()
    test_no_scanned_doc_names_a_harness_specific_tool()
    test_methodology_records_the_provider_through_the_flag()
    test_intake_and_assembly_link_the_chain_and_record_the_provider()
    test_source_access_links_the_chain()
    test_docs_mentioning_search_cli_give_keys_notice_and_route()
    test_engine_prompt_points_at_the_chain()
    print("all 9 search-provider doc checks ran and passed")
