"""Word-target agreement pin (OB 2.11, E2-R8 / review F18).

The per-format word ranges are stated in six places; this test parses each
one from its real source and asserts they all agree with validate_report.py,
the enforced truth. It also pins that no live doc gives per-mode word
targets (report-assembly.md once carried a 'Quick | 2,000-4,000' table,
retired in ececdc1) and that SKILL.md keeps the two axes separate: the
mode sets the research effort, the format sets the report's length.

The source-floor wording pin (E1-R1): the three docs that said floors
only warned (SKILL.md, quality-gates.md, citations.md) now state the
failure and the --allow-below-floor escape.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_report  # noqa: E402


def _num(text):
    return int(text.replace(",", ""))


def parse_range(fragment, where):
    """Parse '200-400', '800-1,500' or '1500+' into (lo, hi_or_None).

    Raises ValueError naming `where` (the file, and the format when known)
    when the fragment carries neither a lo-hi pair nor an open 'N+' form, so
    a source that silently loses its range fails loudly instead of passing
    vacuously.
    """
    m = re.search(r"(\d[\d,]*)\s*(?:[-\u2013]\s*(\d[\d,]*))?\s*(\+)?", fragment)
    if not m or not m.group(1):
        raise ValueError(f"{where}: no word range in {fragment!r}")
    lo = _num(m.group(1))
    if m.group(2):
        return (lo, _num(m.group(2)))
    if m.group(3):
        return (lo, None)
    raise ValueError(
        f"{where}: word target {fragment!r} has no 'lo-hi' range and no open 'N+'"
    )


def from_validate_report():
    return {fmt: spec["word_range"] for fmt, spec in validate_report.FORMATS.items()}


def from_format_selection():
    """The Format Overview table in references/format-selection.md."""
    text = open(os.path.join(ROOT, "references", "format-selection.md")).read()
    table = False
    out = {}
    for line in text.splitlines():
        if line.startswith("| Format | Length |"):
            table = True
            continue
        if table:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2 or not cells[0] or set(cells[0]) <= set("- "):
                if out:
                    break
                continue
            key = cells[0].lower().replace(" ", "-")
            out[key] = parse_range(cells[1], f"references/format-selection.md ({key})")
    return out


def from_intake_menu():
    """The numbered format menu inside reference/intake.md's intake block."""
    text = open(os.path.join(ROOT, "reference", "intake.md")).read()
    out = {}
    for m in re.finditer(
        r"^\s*-\s+([a-z][a-z-]*)\s+\u2014\s*(\d[\d,]*(?:\s*[-\u2013]\s*\d[\d,]*)?\+?)\s+words\b",
        text, re.M,
    ):
        out[m.group(1)] = parse_range(m.group(2), f"reference/intake.md ({m.group(1)})")
    return out


def from_report_assembly():
    """The parenthesised per-format list in reference/report-assembly.md."""
    text = open(os.path.join(ROOT, "reference", "report-assembly.md")).read()
    line = next(
        (l for l in text.splitlines() if "Word targets belong to the format" in l),
        None,
    )
    if line is None:
        raise ValueError("report-assembly.md lost its word-target line")
    inner = re.search(r"\(([^()]*)\)\s*\.", line)
    if not inner:
        raise ValueError("report-assembly.md lost its per-format list")
    out = {}
    for m in re.finditer(
        r"([a-z][a-z-]+)\s+(\d[\d,]*(?:\s*[-\u2013]\s*[\d,]+)?\+?)", inner.group(1)
    ):
        out[m.group(1)] = parse_range(
            m.group(2), f"reference/report-assembly.md ({m.group(1)})"
        )
    return out


def from_templates():
    """The Length (or Sizing) line of each references/report-templates/*.md."""
    folder = os.path.join(ROOT, "references", "report-templates")
    out = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".md"):
            continue
        text = open(os.path.join(folder, name)).read()
        m = re.search(r"^\*\*(?:Length|Sizing):?\*\*:?\s*(.+)$", text, re.M)
        if not m:
            raise ValueError(
                f"references/report-templates/{name} has no **Length**/**Sizing** line"
            )
        out[name[:-3]] = parse_range(
            m.group(1), f"references/report-templates/{name}"
        )
    return out


def from_quality_gates():
    """The per-format targets table in reference/quality-gates.md.

    The Word target column is found by its header, so a malformed target
    cannot fall through to a neighbouring number (the Source floor).
    """
    text = open(os.path.join(ROOT, "reference", "quality-gates.md")).read()
    col = None
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if col is None:
            if line.startswith("| Format |") and "Word target" in cells:
                col = cells.index("Word target")
            continue
        if not line.startswith("|"):
            if out:
                break
            continue
        if set(cells[0]) <= set("-: "):
            continue
        if len(cells) <= col:
            raise ValueError(f"reference/quality-gates.md row has no word target: {line!r}")
        target = cells[col]
        if not re.fullmatch(r"\d[\d,]*(?:\s*[-\u2013]\s*[\d,]+)?\+?", target):
            raise ValueError(
                f"reference/quality-gates.md ({cells[0]}): Word target cell "
                f"{target!r} is not a 'lo-hi' or 'N+' range"
            )
        out[cells[0]] = parse_range(target, f"reference/quality-gates.md ({cells[0]})")
    if col is None:
        raise ValueError("reference/quality-gates.md lost its '| Format | ... | Word target |' table")
    return out


SOURCES = [
    ("scripts/validate_report.py", from_validate_report),
    ("references/format-selection.md", from_format_selection),
    ("reference/intake.md", from_intake_menu),
    ("reference/report-assembly.md", from_report_assembly),
    ("references/report-templates/", from_templates),
    ("reference/quality-gates.md", from_quality_gates),
]


def doc_set():
    """Every live doc that may state targets: SKILL.md, README.md and the
    markdown under reference/, references/ (templates included) and templates/."""
    paths = [
        os.path.join(ROOT, "SKILL.md"),
        os.path.join(ROOT, "README.md"),
    ]
    for folder in ("reference", "references", "templates"):
        base = os.path.join(ROOT, folder)
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                if name.endswith(".md"):
                    paths.append(os.path.join(dirpath, name))
    return sorted(paths)


MODE_WORD = re.compile(
    r"(?<![\w-])(quick(?!\s+[Bb]rief\b)|standard|std|deep|ultradeep|ultra)"
    r"(?![\w-])",
    re.IGNORECASE,
)
# A heading that is about a mode ('### Deep mode', '## Quick'), so the lines
# under it speak for that mode. 'Deep Research Methodology' and 'Quick Brief'
# name the product and a format, not a mode.
MODE_HEADING = re.compile(
    r"^#{1,6}\s+\W*(?:quick|standard|std|deep|ultradeep|ultra)\b(?:\s+modes?)?\W*$"
    r"|^#{1,6}\s.*\b(?:quick|standard|std|deep|ultradeep|ultra)\s+modes?\b",
    re.IGNORECASE,
)
_SEP = r"\s*(?:[-\u2013]|to)\s*"
_NUM = r"\d[\d,.]*k?"
# A word-target-looking range on a mode line, in any of the shapes a restored
# per-mode table would use. Today's legitimate mode lines (phases, minutes,
# source floors: '2-5 min', '3 phases', '10+ sources') match none of these.
MODE_WORD_TARGET = [
    # 2,000-4,000 / 2,000 to 4,000 — comma-grouped thousands
    re.compile(r"\d{1,3}(?:,\d{3})+" + _SEP + r"\d{1,3}(?:,\d{3})+", re.I),
    # 2000-4000 words / 2k-4k words / 1500+ words / 1500 words — any number before 'words'
    re.compile(_NUM + r"(?:" + _SEP + _NUM + r")?\+?\s*words", re.I),
    # three to five thousand words — spelled-out magnitudes
    re.compile(r"(?:hundred|thousand)\s+words", re.I),
    # Quick | 2000-4000 | / 2k-4k — a bare range of 3-plus digits or k, bound to no unit
    re.compile(r"(?:\d{3,}|\d+k)" + _SEP + r"(?:\d{3,}|\d+k)"
               r"(?!\s*(?:min|sec|phase|source|hour|day))", re.I),
    # Quick | 1500+ | — a bare open target of no counted unit
    re.compile(r"\d{3,}\+(?!\s*(?:min|sec|phase|source|hour|day|words))"),
]


def test_sources_parse_and_cover_every_format():
    truth = from_validate_report()
    for name, loader in SOURCES:
        got = loader()
        assert got, f"{name} parsed no formats"
        missing = set(truth) - set(got)
        extra = set(got) - set(truth)
        assert not missing and not extra, (
            f"{name} format set drifted: missing {sorted(missing)}, "
            f"extra {sorted(extra)}"
        )


def test_word_targets_agree_across_sources():
    truth = from_validate_report()
    for name, loader in SOURCES[1:]:
        got = loader()
        for fmt, want in sorted(truth.items()):
            assert got[fmt] == want, (
                f"{name} says {fmt} is {got[fmt]} but validate_report.py "
                f"enforces {want}"
            )


def mode_lines(path):
    """Yield (lineno, line, why) for each line that speaks for a mode: it
    names a mode itself, sits under a heading about a mode, or sits in a
    table whose header row names modes (a transposed per-mode table)."""
    heading = None  # (lineno, text) of the mode heading in force
    table = None    # lineno of a table header that names a mode
    in_table = False
    fence = False
    for lineno, line in enumerate(open(path), 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            fence = not fence
            continue
        if not fence and re.match(r"#{1,6}\s", stripped):
            heading = (lineno, stripped) if MODE_HEADING.match(stripped) else None
            in_table = False
            table = None
            continue
        if stripped.startswith("|"):
            if not in_table:
                in_table = True
                table = lineno if MODE_WORD.search(stripped) else None
        else:
            in_table = False
            table = None
        if MODE_WORD.search(line):
            yield lineno, line, "names a mode"
        elif table is not None:
            yield lineno, line, f"is in the per-mode table headed at line {table}"
        elif heading is not None:
            yield lineno, line, f"is under {heading[1]!r} (line {heading[0]})"


def test_no_doc_gives_per_mode_word_targets():
    scanned = 0
    for path in doc_set():
        rel = os.path.relpath(path, ROOT)
        for lineno, line, why in mode_lines(path):
            scanned += 1
            for pattern in MODE_WORD_TARGET:
                m = pattern.search(line)
                assert m is None, (
                    f"{rel}:{lineno} states a word target for a mode "
                    f"({m.group(0)!r}; the line {why}): {line.strip()!r}. "
                    f"Modes set the research effort and formats set the length: "
                    f"move the number to the format's range or drop it"
                )
    assert scanned, "the per-mode scan matched no mode lines in any doc; MODE_WORD is broken"


def test_skill_keeps_mode_and_format_axes_separate():
    text = open(os.path.join(ROOT, "SKILL.md")).read()
    assert "the format sets the report's length" in text, (
        "SKILL.md no longer says the format sets the report's length"
    )
    assert "the mode sets the research effort" in text, (
        "SKILL.md no longer says the mode sets the research effort"
    )


FLOOR_DOCS = [
    ("SKILL.md", os.path.join(ROOT, "SKILL.md")),
    ("reference/quality-gates.md",
     os.path.join(ROOT, "reference", "quality-gates.md")),
    ("references/citations.md", os.path.join(ROOT, "references",
                                             "citations.md")),
]
# The pre-flip wording: floors warned and the run still passed.
FLOOR_GONE_WORDING = (
    "warns below the floor",
    "words and source floors are warnings",
    "source floors are warnings",
    "source floors are warnings that still pass",
)
# Each doc's own statement that the floor now fails.
FLOOR_FAILURE_WORDING = {
    "SKILL.md": "fails below the floor",
    "reference/quality-gates.md": "source floors are gates",
    "references/citations.md": "fewer sources than the format's floor",
}


def test_source_floor_wording_flipped():
    """Doc truth (E1-R1): the per-format source floor fails
    validate_report (exit 1) unless --allow-below-floor records a
    justification. The pre-flip docs said floors only warned; that
    wording is gone, and every doc that stated it now states the
    failure and the escape."""
    for name, path in FLOOR_DOCS:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for phrase in FLOOR_GONE_WORDING:
            assert phrase not in text, f"{name} still says {phrase!r}"
        assert FLOOR_FAILURE_WORDING[name] in text, (
            f"{name} no longer states the source-floor failure"
        )
        assert "--allow-below-floor" in text, (
            f"{name} does not document the below-floor escape"
        )


if __name__ == "__main__":
    test_sources_parse_and_cover_every_format()
    test_word_targets_agree_across_sources()
    test_no_doc_gives_per_mode_word_targets()
    test_skill_keeps_mode_and_format_axes_separate()
    test_source_floor_wording_flipped()
    print("all 5 word-target tests ran and passed")
