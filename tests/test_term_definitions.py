#!/usr/bin/env python3
"""Term-definition doc checks (epic-first-run-docs entry 4, E4-R6/E4-R7).

Every entry in TERMS pins one term in one of README.md, SKILL.md or
reference/methodology.md: the term must appear, and its first
occurrence must sit in or after a sentence that defines it — the
entry's marker phrase must appear in the sentence of first use or in
the one before it. A term that vanished from its pinned file fails
("not found"), so a pairing can never pass vacuously. To cover a new
term, append one row to TERMS.

The five review terms (gate chain, Phase 8, Phases 1-8, FFS, facet)
are covered in every file that uses them; the further terms the
earlier reviews named (discovery catalog, locators, support status,
Obsidian vault, gate, claim support, render model, theme, run folder,
run manifest, format, mode), and the ones the independent review
added (slide list, display numbers, contested posture, continuation
agents), are pinned the same way. "gate" matches "gates" too, so a
plural first use ("quality gates", "Phase 8 gates") counts.

Fails on ad1692e and on feefd28: each of the five review terms is
reported (undefined at its first use, or not yet present) in the one
collected failure message. Read-only: reads the three docs, writes
nothing, needs no network.
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

FILES = {
    "README.md": os.path.join(ROOT, "README.md"),
    "SKILL.md": os.path.join(ROOT, "SKILL.md"),
    "reference/methodology.md": os.path.join(ROOT, "reference",
                                             "methodology.md"),
}

# One row per term and file: (file, term, first-use pattern, definition
# marker). Patterns are word-boundary regexes, matched case-insensitively
# against frontmatter-stripped text. "gate" also matches "gates", so a
# plural first use counts; singular only for "mode" and "theme" ("modes",
# "failure modes", "themed" must not satisfy them); "facet" matches the
# plural so "contested-facets" is covered; "run[ _]manifest" matches the
# prose term and the run_manifest.json file name; "Phases 1[-–]8" matches
# the hyphen and en-dash spellings; "claim[- ]support" matches the
# hyphenated "Claim-support".
TERMS = [
    # the five review terms, in every file that uses them
    ("README.md", "gate chain", r"gate chains?", "fixed sequence"),
    ("SKILL.md", "gate chain", r"gate chains?", "fixed sequence"),
    ("reference/methodology.md", "gate chain", r"gate chains?",
     "fixed sequence"),
    ("SKILL.md", "Phase 8", r"Phase 8", "final phase"),
    ("reference/methodology.md", "Phase 8", r"Phase 8", "final phase"),
    ("SKILL.md", "Phases 1-8", r"Phases 1[-\u2013]8", "numbered stages"),
    ("reference/methodology.md", "FFS", r"\bFFS\b", "First Finish Search"),
    ("README.md", "facet", r"\bfacets?\b", "sub-question"),
    ("SKILL.md", "facet", r"\bfacets?\b", "sub-question"),
    ("reference/methodology.md", "facet", r"\bfacets?\b",
     "sub-question"),
    # the further terms the earlier reviews named
    ("README.md", "discovery catalog", r"discovery\s+catalogs?",
     "candidate tools"),
    ("README.md", "locators", r"\blocators\b",
     "page, section or timestamp"),
    ("SKILL.md", "locators", r"\blocators\b",
     "page, section or timestamp"),
    ("README.md", "support status", r"support status",
     "how well evidence backs"),
    ("SKILL.md", "support status", r"support status",
     "how well evidence backs"),
    ("README.md", "Obsidian vault", r"Obsidian vaults?", "note-taking app"),
    ("SKILL.md", "Obsidian vault", r"Obsidian vaults?", "note-taking app"),
    ("README.md", "gate", r"\bgates?\b", "automated check"),
    ("SKILL.md", "gate", r"\bgates?\b", "automated check"),
    ("reference/methodology.md", "gate", r"\bgates?\b",
     "pass-or-fail check"),
    ("README.md", "claim support", r"claim[- ]support", "evidence backing"),
    ("SKILL.md", "claim support", r"claim[- ]support", "evidence backing"),
    ("reference/methodology.md", "claim support", r"claim[- ]support",
     "evidence backing"),
    ("SKILL.md", "render model", r"render models?",
     "builds from the report"),
    ("README.md", "theme", r"\btheme\b",
     "colors, fonts and optional logo"),
    ("SKILL.md", "theme", r"\btheme\b",
     "colors, fonts and optional logo"),
    ("README.md", "run folder", r"run folders?\b", "holds the run's outputs"),
    ("SKILL.md", "run folder", r"run folders?\b",
     "holding one run's outputs"),
    ("README.md", "run manifest", r"run[ _]manifests?", "recorded choices"),
    ("SKILL.md", "run manifest", r"run[ _]manifests?", "recorded choices"),
    ("reference/methodology.md", "run manifest", r"run[ _]manifests?",
     "recorded choices"),
    ("README.md", "format", r"\bformats?\b", "shape and length"),
    ("SKILL.md", "format", r"\bformats?\b", "shape and length"),
    ("reference/methodology.md", "format", r"\bformats?\b",
     "fixed JSON shape"),
    ("SKILL.md", "mode", r"\bmode\b", "research effort"),
    ("reference/methodology.md", "mode", r"\bmode\b", "research effort"),
    # terms the independent review found undefined at first use
    ("README.md", "slide list", r"slide lists?\b", "JSON file listing"),
    ("README.md", "display numbers", r"display[_ ]numbers",
     "maps each citation number"),
    ("SKILL.md", "contested posture", r"contested posture",
     "no winner picked"),
    ("reference/methodology.md", "continuation agents",
     r"continuation agents?", "rest of a long report"),
]

_TEXTS = {}


def read(rel):
    if rel not in _TEXTS:
        with open(FILES[rel], encoding="utf-8") as f:
            _TEXTS[rel] = f.read()
    return _TEXTS[rel]


def strip_frontmatter(text):
    """Drop a leading YAML frontmatter block (the trigger description is
    metadata, not prose a reader learns terms from)."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + len("\n---\n"):]
    return text


def sentences(text):
    """Rough sentence split, generous to wrapped prose but bounded at
    block lines: on ., ! or ? followed by whitespace; on blank lines; at
    fenced-block line boundaries (each fenced tree line is its own
    unit); and at list-item starts (a wrapped bullet stays one unit, but
    two bullets never merge). Without the block bounds, an unpunctuated
    block collapses into one giant sentence and a definition further
    down the block could satisfy an earlier first use inside it."""
    lines, fence = [], False
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            fence = not fence
            lines.append("")            # a fence edge bounds a sentence
        elif fence:
            lines.append(line + "\n")   # fenced line: its own unit
        else:
            lines.append(line)
    prepared = "\n".join(lines)
    parts = re.split(r"(?<=[.!?])\s+|\n\s*\n|\n(?=(?:[-*]\s|\d+\.\s))",
                     prepared)
    return [p for p in parts if p.strip()]


def first_use_window(rel, pattern):
    """(sentence, previous sentence) around the pattern's first
    occurrence, or (None, None) when the pattern never appears."""
    parts = sentences(strip_frontmatter(read(rel)))
    for i, part in enumerate(parts):
        if re.search(pattern, part, re.I):
            return part, (parts[i - 1] if i else "")
    return None, None


def check_term(rel, term, pattern, marker):
    sentence, previous = first_use_window(rel, pattern)
    if sentence is None:
        return (f"{rel}: the term {term!r} ({pattern}) is not used at "
                f"all — update its TERMS row or restore the term")
    window = previous + "\n" + sentence
    # collapse line wraps so a marker split across lines still matches
    window = re.sub(r"\s+", " ", window)
    if not re.search(re.escape(marker), window, re.I):
        return (f"{rel}: the first use of {term!r} sits in a sentence "
                f"that does not define it, and the one before does not "
                f"either. Expected the marker {marker!r} in that sentence "
                f"or the previous one; the sentence reads:\n"
                f"  {sentence.strip()[:200]}")
    return None


def test_every_term_is_defined_before_first_use():
    assert TERMS, "TERMS is empty — the check has nothing to pin"
    failures = []
    for rel, term, pattern, marker in TERMS:
        assert rel in FILES, f"unknown file in TERMS: {rel}"
        problem = check_term(rel, term, pattern, marker)
        if problem:
            failures.append(problem)
    assert not failures, (
        f"{len(failures)} term-definition failure(s):\n  "
        + "\n  ".join(failures))


if __name__ == "__main__":
    test_every_term_is_defined_before_first_use()
    print(f"all {len(TERMS)} term-definition checks ran and passed")
