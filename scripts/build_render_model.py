#!/usr/bin/env python3
"""
Render model builder: turns a finished report (markdown) plus its optional
run manifest into the single JSON document the report renderer (epic 2) and
deck renderer (epic 3) consume. Section HTML comes from md_to_html's
converter; format inference and per-format structure come from
validate_report's FORMATS table.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import json
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from bibliography import (  # noqa: E402
    mask_code,
    parse_entries,
    reader_facing_text,
    split_bibliography,
)
from forum_sources import is_forum_entry, split_forum_note  # noqa: E402
from md_to_html import convert_markdown_to_html, _convert_content_section  # noqa: E402
from render_lib import load_json_or_exit  # noqa: E402
from validate_report import FORMATS, DEFAULT_FORMAT  # noqa: E402

SUMMARY_FALLBACKS = ("Summary", "Executive Summary", "Overview")
FINDINGS_SECTIONS = {
    "comprehensive-report": ("Key Findings", "Findings", "Main Analysis"),
    "research-summary": ("Key Findings", "Findings"),
    "comparison": ("Key Findings", "Findings", "Detailed Analysis"),
    "quick-brief": ("Key Findings", "Findings", "Key Points"),
    "discovery-catalog": ("Key Findings", "Findings", "Project Dossiers"),
}
BULLET_FINDINGS_HEADINGS = {"key points", "key findings", "findings"}
PERSPECTIVES_RE = re.compile(
    r"(perspectiv|debate|contested|all[- ]sides|steelman)", re.IGNORECASE
)
FINDING_PREFIX_RE = re.compile(r"^finding\s+\d+\s*[:.\-–—]\s*", re.IGNORECASE)
CITATION_RE = re.compile(r"\[(\d+)\]")
STAT_PATTERNS = [
    re.compile(r"\b(?:19|20)\d{2}\s*[–—-]\s*(?:(?:19|20)\d{2}|present)\b"),
    re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:%|percent\b)"),
    re.compile(
        r"[$€£¥]\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|bn|m|million|billion|trillion))?\b"
    ),
    re.compile(r"\b\d[\d,]*(?:\.\d+)?\s+(?:[a-z][a-z\-]*[a-rt-z]\s+)?[a-z][a-z\-]*(?:ies|es|s)\b"),
]
COUNT_UNIT_RE = STAT_PATTERNS[3]
STOP_UNITS = {
    "as", "is", "was", "has", "its", "us", "vs", "this", "thus", "less",
    "versus", "does", "gets", "across",
}
STAT_EXCLUDED_HEADINGS_RE = re.compile(
    r"\b(methodolog|method|criteri|limitation|scope|approach)", re.IGNORECASE
)


def _valid_stat(match):
    if match.re is not COUNT_UNIT_RE:
        return True
    num, _, unit = match.group(0).strip().partition(" ")
    if re.fullmatch(r"(?:18|19|20)\d{2}", num):
        return False
    return unit not in STOP_UNITS


CAMP_PATTERNS = [
    re.compile(
        r"case (?:for|against)\s+(.{2,60}?)"
        r"(?=\s+(?:assembles|argues|rests|cites|builds|draws|contends|holds|points)|[,.]|$)"
    ),
    re.compile(
        r"(?:proponents|advocates|supporters|defenders)\s+of\s+(.{2,60}?)"
        r"(?=\s+(?:defend|argue|hold|maintain|cite|contend|report)|[,.]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|\.\s+)(critics|opponents|skeptics|proponents|advocates|supporters)\b",
        re.IGNORECASE,
    ),
]


# A markdown link, in the same grammar md_to_html's converter rewrites:
# no pipe in text or target (a link must never straddle a table cell),
# at most one level of balanced parentheses in the target. Both paths
# rewrite the same set of links.
_MD_LINK_RE = re.compile(r"\[([^\]|]+)\]\(((?:[^()\s|]|\([^()\s|]*\))+)\)")


def strip_md(s):
    """Markdown stripped for plain-text contexts (summaries, findings,
    bullets, stat captions): a link of any scheme keeps its URL beside
    its text — 'text (URL)' — instead of collapsing to bare text and
    losing the URL (E2-R3)."""
    s = _MD_LINK_RE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"\*(.+?)\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


# A legacy evidence marker ('[E:<hex>]', banned from prose by
# references/citations.md) together with the whitespace before it. One
# pattern for the whole report text (build_model, before it is parsed,
# E6-R2) and for a caption's sentence (_clean_sentence).
EVIDENCE_MARKER_RE = re.compile(r"\s*\[E:[^\]]*\]")


def strip_evidence_markers(text):
    """The report text without its legacy '[E:…]' evidence markers, each
    taken with the whitespace before it, so '(test log [E:…] [E:…]).'
    becomes '(test log).' — no double space, no orphaned bracket. '[N]'
    citations, links and every authored word stay.

    Prose only. The markers are found on bibliography.mask_code's view of
    the text, where code spans and fenced blocks are blank, so a marker an
    author quotes in code ('reports once carried `[E:...]` tags') is
    authored text and stays — the code rule '[N]' citations already
    follow. A text whose only markers are in code comes back as written."""
    masked = mask_code(text)
    if EVIDENCE_MARKER_RE.search(masked) is None:
        return text
    kept = []
    last = 0
    for m in EVIDENCE_MARKER_RE.finditer(masked):
        # Where the marker's '[' sits. The match's leading whitespace was
        # read off the masked view, where a blanked code character is a
        # space too, so it is taken again from the text itself.
        span = m.group(0)
        start = m.start() + len(span) - len(span.lstrip())
        while start > last and text[start - 1].isspace():
            start -= 1
        kept.append(text[last:start])
        last = m.end()
    kept.append(text[last:])
    return "".join(kept)


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def short(s, n=300):
    s = s.strip()
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(" ,;:")


def norm_heading(h):
    return re.sub(r"\s+", " ", re.sub(r"[*`]", "", h)).strip().lower()


def parse_report(text):
    """Split body and bibliography through the shared helper
    (bibliography.py: exact case-sensitive '## Bibliography'/'## Sources'
    outside code fences), then scan the body for preamble and sections."""
    _, bib_section = split_bibliography(text)
    body = reader_facing_text(text)
    sections = []
    preamble = []
    current = None
    in_fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        m = None if in_fence else re.match(r"^(#{2,3})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            current = {"heading": m.group(2).strip(), "level": level, "lines": []}
            sections.append(current)
            continue
        if current is not None:
            current["lines"].append(line)
        else:
            preamble.append(line)
    return {
        "preamble": preamble,
        "sections": sections,
        "bib_body": bib_section or "",
    }


def parse_preamble(preamble_lines):
    """Title, subtitle, title note and date from the preamble.

    The title note is the first run of blockquote (>) lines after the
    title — the no-network "Citations not checked" note the agent adds
    directly under the report's title (reference/quality-gates.md
    step 11). Its text keeps its inline markdown; the '>' markers go.
    """
    title = None
    subtitle = None
    date = None
    note_parts = []
    note_done = False
    seen_title = False
    for line in preamble_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if not seen_title and stripped.startswith("# ") and not stripped.startswith("## "):
            title = stripped[2:].strip()
            seen_title = True
            continue
        if seen_title and not note_done and stripped.startswith(">"):
            text = stripped.lstrip(">").strip()
            if text:
                note_parts.append(text)
            continue
        if note_parts:
            note_done = True
        if seen_title and subtitle is None:
            m = re.match(r"^\*(.+)\*$", stripped)
            if m:
                subtitle = m.group(1).strip()
                continue
        m = re.match(r"^\*{0,2}Date\*{0,2}\s*:\s*(.+)$", stripped, re.IGNORECASE)
        if m:
            date = re.sub(r"\*", "", m.group(1)).strip()
    note = " ".join(note_parts) or None
    return title or "", subtitle, date, note


def infer_format(parsed):
    h2 = [s["heading"] for s in parsed["sections"] if s["level"] == 2]
    has_bib_section = bool(parsed["bib_body"].strip())

    def heading_has(token):
        return any(re.search(token, h, re.IGNORECASE) for h in h2)

    for fmt in ("quick-brief", "comparison", "research-summary", "discovery-catalog"):
        required = FORMATS[fmt]["required"]
        if all(
            # The bibliography requirement ("Sources", E3-R2) is satisfied
            # only by a real bibliography section — never by the heading
            # regex, which '## Sources Consulted' would satisfy.
            has_bib_section if req == "Sources"
            else any(heading_has(alt) for alt in req.split("|"))
            for req in required
        ):
            return fmt
    return DEFAULT_FORMAT


def build_sections(text, parsed):
    from html import unescape

    content_html, _ = convert_markdown_to_html(text)
    lines = content_html.split("\n")
    markers = []
    for i, line in enumerate(lines):
        m = re.search(r'<h2 class="section-title">(.*?)</h2>', line)
        if '<h2 class="section-title">' in line and m:
            markers.append((2, norm_heading(unescape(re.sub(r"<[^>]+>", "", m.group(1)))), i))
            continue
        m = re.search(r'<h3 class="subsection-title">(.*?)</h3>', line)
        if '<h3 class="subsection-title">' in line and m:
            markers.append((3, norm_heading(unescape(re.sub(r"<[^>]+>", "", m.group(1)))), i))
    fragments = {}
    for idx, (level, heading, start) in enumerate(markers):
        end = markers[idx + 1][2] if idx + 1 < len(markers) else len(lines)
        fragments.setdefault((level, heading), []).append(
            "\n".join(lines[start:end]).strip()
        )
    used = {}
    out = []
    for sec in parsed["sections"]:
        key = (sec["level"], norm_heading(sec["heading"]))
        idx = used.get(key, 0)
        bucket = fragments.get(key, [])
        if idx < len(bucket):
            html = bucket[idx]
        elif sec["level"] == 2:
            html = _convert_content_section(
                f"## {sec['heading']}\n\n" + "\n".join(sec["lines"]).strip()
            ).strip()
        else:
            html = ""
        used[key] = idx + 1
        out.append({"heading": sec["heading"], "level": sec["level"], "html": html})
    return out


def _summary_candidates(fmt):
    candidates = []
    spec_summary = FORMATS.get(fmt, {}).get("summary_section")
    if spec_summary:
        candidates.append(spec_summary)
    candidates += [c for c in SUMMARY_FALLBACKS if c not in candidates]
    return candidates


def _summary_section_index(parsed, fmt):
    for name in _summary_candidates(fmt):
        for i, sec in enumerate(parsed["sections"]):
            if sec["level"] == 2 and sec["heading"].lower() == name.lower():
                return i
    return None


def _findings_section_indexes(parsed, fmt):
    names = {norm_heading(n) for n in FINDINGS_SECTIONS.get(
        fmt, FINDINGS_SECTIONS[DEFAULT_FORMAT])}
    return [
        i for i, sec in enumerate(parsed["sections"])
        if sec["level"] == 2 and norm_heading(sec["heading"]) in names
    ]


def _section_group(parsed, idx):
    sections = parsed["sections"]
    group = [sections[idx]]
    j = idx + 1
    while j < len(sections) and sections[j]["level"] == 3:
        group.append(sections[j])
        j += 1
    return group


def build_executive_summary(parsed, fmt):
    idx = _summary_section_index(parsed, fmt)
    if idx is None:
        return []
    body = "\n".join(parsed["sections"][idx]["lines"]).strip()
    paras = [strip_md(p) for p in re.split(r"\n\s*\n", body)]
    return [p for p in paras if p and not re.fullmatch(r"[-*=_|]+", p.strip())]


def _clean_headline(h):
    h = strip_md(h)
    h = FINDING_PREFIX_RE.sub("", h)
    return h.rstrip(" .:;").strip()


def _finding(headline, raw_text):
    refs = []
    for m in CITATION_RE.finditer(raw_text):
        n = int(m.group(1))
        if n not in refs:
            refs.append(n)
    body = short(" ".join(sentences(strip_md(raw_text))[:2]))
    return {"headline": headline, "body": body, "refs": refs}


def _findings_from_body(heading, body):
    found = []
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    for para in paras:
        m = re.match(r"^\*\*(.+?)\*\*(.*)", para, re.DOTALL)
        if m:
            found.append(_finding(_clean_headline(m.group(1)), para))
    if found:
        return found
    if norm_heading(heading) in BULLET_FINDINGS_HEADINGS:
        for line in body.splitlines():
            m = re.match(r"^[-*]\s+(.*)$", line.strip())
            if not m:
                continue
            item = m.group(1)
            bm = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", item)
            if bm:
                headline = _clean_headline(bm.group(1))
                raw = bm.group(2) or item
            else:
                plain = strip_md(item)
                headline = short(sentences(plain)[0], 90).rstrip(" .") if plain else ""
                raw = item
            if headline:
                found.append(_finding(headline, raw))
    return found


def build_findings(parsed, fmt):
    out = []
    for idx in _findings_section_indexes(parsed, fmt):
        sec = parsed["sections"][idx]
        children = _section_group(parsed, idx)[1:]
        if children:
            for child in children:
                raw = re.sub(
                    r"(?m)^\s*\**\s*Sources\s*\**:.*$", "", "\n".join(child["lines"])
                ).strip()
                out.append(_finding(_clean_headline(child["heading"]), raw))
        else:
            body = "\n".join(sec["lines"]).strip()
            out.extend(_findings_from_body(sec["heading"], body))
    return out


def _first_stat(sent):
    candidates = []
    for pat in STAT_PATTERNS:
        for m in pat.finditer(sent):
            if _valid_stat(m):
                candidates.append(m)
                break
    if not candidates:
        return None
    return min(candidates, key=lambda m: m.start()).group(0).strip()


# Words a caption never starts or ends on: prepositions, conjunctions,
# articles, pronouns, copulas, and quantity modifiers.
CONNECTOR_WORDS = {
    "a", "an", "the", "and", "or", "but", "nor", "yet", "so", "of", "to",
    "with", "from", "in", "for", "by", "at", "on", "as", "than", "versus",
    "vs", "v", "into", "onto", "upon", "about", "over", "under",
    "between", "among", "across", "through", "during", "within",
    "without", "per", "via", "including", "called", "is", "are", "was",
    "were", "be", "been", "being", "am", "has", "have", "had", "do",
    "does", "did", "will", "would", "can", "could", "should", "may",
    "might", "must", "its", "their", "his", "her", "our", "your", "my",
    "this", "that", "these", "those", "which", "who", "whom", "whose",
    "what", "it", "they", "he", "she", "we", "you", "i", "more", "most",
    "less", "least", "fewer", "some", "such", "both", "either",
    "neither", "each", "all", "any", "no", "not", "if", "then",
    "because", "since", "although", "though", "however", "thus",
    "therefore", "when", "while", "where", "after", "before",
}
# Linking verbs a caption also never starts or ends on: "A third cohort
# tracked 1,323 ..." must not caption as "third cohort tracked".
VERB_EDGE_WORDS = {
    "tracked", "pooled", "carries", "carried", "clears", "totaled",
    "totalled", "totaling", "totalling", "reached", "found", "showed",
    "reported", "explained", "ran", "analyzed", "analysed", "surveyed",
    "enrolled", "examined", "included", "spanning", "covering",
    "comprising", "averaging", "involving", "affecting", "tracking",
    "rose", "fell", "increased", "decreased", "dropped", "climbed",
}
# Value units that measure rather than count: the counted noun is not in
# the value, so the caption prefers the words before the value. A
# duration is one ("19 months on median" names no thing counted; "47
# islanding events" does), and so are points and degrees of change.
MEASURE_UNITS = {
    "percent", "percentage", "points", "degrees", "times",
    "thousand", "million", "billion", "trillion",
    "second", "seconds", "minute", "minutes", "hour", "hours",
    "day", "days", "week", "weeks", "month", "months",
    "year", "years", "decade", "decades",
}
CAPTION_MIN_WORDS = 3
CAPTION_MAX_WORDS = 8
_EDGE_STRIP_RE = re.compile(r"[,;:.!?…—–\"']")
_CLAUSE_CLOSE_RE = re.compile(r"[,;:.!?…—–]$")
_COORD_CONJ = ("and", "but", "nor")
# Every coordinating conjunction ends a subject walk: "bundles ... or
# comes with $5" is one clause, whatever joins its verb phrases.
_COORD_ALL = _COORD_CONJ + ("or", "yet", "so")
# Clause punctuation: a caption never holds it (E6-R1 rule 3). A comma or
# dash that closes a clause still ends a span, as before.
_CLAUSE_PUNCT_RE = re.compile(r"[,;:…—–!?]")
_URL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://\S*")
# A word that ends a sentence. The sentence splitter misses one closed by
# bold markers ("...the schedule driver.** The median queue interval
# reached 19 months"), so a walk back stops here too: a caption never
# crosses a full stop into the sentence before its value.
_FULL_STOP_RE = re.compile(r"\.[\"'”’)\]]*$")

# E6-R1: a caption is a noun phrase that describes its own number, so a
# recognised verb anywhere in it rejects it. No tagger exists here, so a
# verb is a word from this lemma list in an inflected form. A lemma is
# listed only when none of its forms is also a common noun or adjective
# of report prose: the forms the 2026-12-01 review found missing (come,
# draw, grow, sit, test, lead) are in, while find, read, write, hear,
# teach, sell, miss, warn, know and analyse stay out ("finding",
# "reading", "hearing", "teaching", "selling", "missing", "warning",
# "known", "analyses"), as do support, study, project, report, launch
# and connect. A listed word costs a caption, and dropping is the
# acceptable failure.
VERB_LEMMAS = {
    "carry", "show", "explain", "run", "enroll", "examine", "include",
    "comprise", "involve", "affect",
    "come", "draw", "grow", "sit", "test", "lead",
    "be", "have", "do", "get", "make", "give", "take", "keep", "stay",
    "remain", "happen", "seem", "become", "begin", "provide", "add",
    "tell", "say", "think", "see", "believe", "suggest",
    "require", "allow", "achieve", "deliver", "generate", "receive",
    "skip", "shrink", "stretch", "weigh", "avoid",
    "undergo", "outpace", "outperform", "underperform", "understand",
    "choose", "speak", "throw", "bring", "buy", "seek",
    "send", "catch", "hold", "put", "let",
}
IRREGULAR_VERB_FORMS = {
    "be": ("was", "were", "been", "being", "am", "is", "are"),
    "have": ("had",), "do": ("did", "done", "doing"), "get": ("got", "gotten"),
    "make": ("made",), "give": ("gave", "given"), "take": ("took", "taken"),
    "keep": ("kept",), "tell": ("told",), "say": ("said",),
    "think": ("thought",), "see": ("saw", "seen"),
    "begin": ("began", "begun"), "become": ("became",), "come": ("came",),
    "draw": ("drew", "drawn"), "grow": ("grew", "grown"), "sit": ("sat",),
    "run": ("ran",), "lead": ("led",), "show": ("shown",),
    "hold": ("held",), "understand": ("understood",),
    "choose": ("chose", "chosen"), "speak": ("spoke", "spoken"),
    "throw": ("threw", "thrown"),
    "bring": ("brought",), "buy": ("bought",), "seek": ("sought",),
    "send": ("sent",), "catch": ("caught",), "shrink": ("shrank", "shrunk"),
}
# Forms of lemmas kept out of the list because another form of theirs is
# a noun ("call", "spend", "sell").
_EXTRA_VERB_FORMS = VERB_EDGE_WORDS | {"called", "spent", "sold"}
# A caption never opens on a quantity (E6-R1 rule 4).
NUMBER_WORDS = {
    "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
    "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred",
    "thousand", "million", "billion", "trillion", "dozen", "half",
    "quarter", "couple", "several", "many", "numerous", "multiple",
}
# Words directly before a value that modify its quantity ("more than
# 2,000", "about 40"): skipped before the attachment word is read.
QUANTITY_MODIFIERS = {
    "more", "less", "fewer", "than", "over", "under", "about", "around",
    "approximately", "roughly", "nearly", "almost", "some", "circa",
    "close", "only", "just", "least",
}
# The word through which a value attaches to the noun phrase before it
# ("support and contributions from more than 50 technology partners").
PREPOSITION_WORDS = {
    "of", "to", "with", "from", "in", "for", "by", "at", "on", "as",
    "than", "versus", "vs", "v", "into", "onto", "upon", "about", "over",
    "under", "between", "among", "across", "through", "during", "within",
    "without", "per", "via", "including", "near", "toward", "towards",
    "against", "along", "amid", "beside", "besides", "beyond", "despite",
    "except", "off", "outside", "past", "regarding", "until", "unto",
    "after", "before", "since",
}
# Words that open a clause inside a noun phrase walk.
CLAUSE_WORDS = {
    "that", "which", "who", "whom", "whose", "when", "where", "while",
    "because", "although", "though", "if", "unless", "whereas",
}
# Skipped between a verb and its subject ("has grown", "now sits"), and
# never kept at a caption edge: a trailing adverb is dropped.
AUX_WORDS = {
    "has", "have", "had", "is", "are", "was", "were", "be", "been",
    "being", "am", "will", "would", "can", "could", "should", "may",
    "might", "must", "do", "does", "did",
}
ADVERB_WORDS = {
    "now", "currently", "still", "today", "again", "also", "typically",
    "often", "usually", "sometimes", "rarely", "already", "even", "then",
    "there", "here", "instead", "otherwise", "meanwhile", "recently",
    "previously", "formerly", "originally", "initially", "finally",
    "notably", "largely", "mostly", "partly", "partially", "overall",
    "together", "alone", "well", "far", "always", "never", "not",
}


def _regular_verb_forms(lemma):
    """The lemma with its -s, -ed and -ing forms, the consonant doubling
    of "run" -> "running" and the y -> i of "carry" -> "carried" included."""
    if lemma == "be":
        return {"be"}
    forms = {lemma}
    if lemma.endswith(("s", "sh", "ch", "x", "z", "o")):
        forms.add(lemma + "es")
    elif re.search(r"[^aeiou]y$", lemma):
        forms.add(lemma[:-1] + "ies")
    else:
        forms.add(lemma + "s")
    if lemma.endswith("e"):
        if lemma.endswith(("ee", "oe", "ye")):
            forms.add(lemma + "ed")
        else:
            forms.add(lemma[:-1] + "d")
        forms.add(lemma[:-1] + "ing")
    else:
        forms.add(lemma + "ed")
        forms.add(lemma + "ing")
        if re.search(r"[aeiou][bdgmnprst]$", lemma):
            forms.add(lemma + lemma[-1] + "ed")
            forms.add(lemma + lemma[-1] + "ing")
    return forms


VERB_FORMS = frozenset(
    _EXTRA_VERB_FORMS
    | {form for lemma in VERB_LEMMAS for form in _regular_verb_forms(lemma)}
    | {form for forms in IRREGULAR_VERB_FORMS.values() for form in forms}
)
_EDGE_STOP_SET = CONNECTOR_WORDS | VERB_EDGE_WORDS | ADVERB_WORDS


def _edge_word(tok):
    return _EDGE_STRIP_RE.sub("", tok).lower()


def _has_alnum(tok):
    return any(ch.isalnum() for ch in tok)


def _numish(tok):
    """A token that IS a number ("81,234", "2022,", "$4") rather than an
    identifier that merely contains one ("A2A", "Agent2Agent")."""
    return bool(re.match(r"^[$€£¥]?\d", tok))


def _balanced(s):
    return (s.count('"') % 2 == 0 and s.count("(") == s.count(")")
            and s.count("[") == s.count("]"))


def _clean_sentence(sent):
    # strip_md runs first, as story 6.1 built it: a caption is plain text
    # with no code formatting, so its marker strip reads the sentence as
    # prose all through
    text = strip_evidence_markers(strip_md(sent))
    return re.sub(r"\s*\[\d+\]", "", text).strip()


def _is_verb(tok):
    """A word from VERB_FORMS. A token with an internal hyphen is a
    compound modifier ("browser-rendered", "pay-as-you-go"), never a
    verb."""
    if "-" in tok:
        return False
    return _edge_word(tok.strip("([{\"'“‘)}]\"”’")) in VERB_FORMS


def _punct_bearing(tok):
    """Clause punctuation anywhere in the token, a URL's own ':' excepted
    ("(https://example.com/registry)" carries none)."""
    return bool(_CLAUSE_PUNCT_RE.search(_URL_RE.sub("", tok)))


def _unbalanced(tok):
    return tok.count("(") != tok.count(")") or tok.count("[") != tok.count("]")


def _after_span(words, cap):
    """Contiguous words after the value: stops before a stand-alone
    punctuation token, a digit-bearing token (another value), a
    coordinating conjunction, a verb form, a token with an unbalanced
    bracket or clause punctuation inside it ("(test"), and after a token
    that closes a clause ("symptoms,")."""
    span = []
    for tok in words:
        if not _has_alnum(tok) or _numish(tok):
            break
        if _edge_word(tok) in _COORD_CONJ or _is_verb(tok):
            break
        if _unbalanced(tok) or _punct_bearing(tok[:-1]):
            break
        span.append(tok)
        if _CLAUSE_CLOSE_RE.search(tok) or len(span) >= cap:
            break
    return span


def _np_boundary(tok, cross):
    """The left edge of a noun phrase: a verb form, a clause word, clause
    punctuation, a word that ends a sentence, a stand-alone punctuation
    token or a digit-bearing token.
    `cross` names what the walk steps over instead: a preposition (a
    subject carries its own prepositional phrases) or "and" (a governing
    noun phrase may be coordinated: "support and contributions")."""
    if (not _has_alnum(tok) or _numish(tok) or _punct_bearing(tok)
            or _FULL_STOP_RE.search(tok)):
        return True
    w = _edge_word(tok)
    if _is_verb(tok) or w in AUX_WORDS or w in CLAUSE_WORDS:
        return True
    if cross == "preposition":
        return w in _COORD_ALL
    if cross == "and":
        return w in PREPOSITION_WORDS or (w in _COORD_ALL and w != "and")
    return True


def _walk_back(words, end, cross):
    """The contiguous words before index `end`, back to the first noun
    phrase boundary or the sentence start, at most CAPTION_MAX_WORDS once
    the connectors at its left edge are trimmed. A walk the cap cuts
    short is the tail of a longer noun phrase, not the noun phrase —
    its head lies before the span ("...period for projects of this type
    in the sample") — so nothing is returned for it."""
    span = []
    i = end
    capped = False
    while i > 0:
        tok = words[i - 1]
        if _np_boundary(tok, cross):
            break
        if (len(span) >= CAPTION_MAX_WORDS
                and _edge_word(tok) not in _EDGE_STOP_SET):
            capped = True
            break
        span.append(tok)
        i -= 1
    span.reverse()
    return [] if capped else span


def _subject(words, verb_at):
    """The subject of the verb at index `verb_at`: auxiliaries and
    adverbs between them are skipped ("has grown", "now sits"), then the
    contiguous words back to a clause boundary. A coordinating
    conjunction before the verb joins verb phrases ("bundles ... and
    comes with $5"), so it ends the walk."""
    i = verb_at
    while i > 0 and _edge_word(words[i - 1]) in AUX_WORDS | ADVERB_WORDS:
        i -= 1
    return _walk_back(words, i, "preposition")


def _own_noun_phrases(unit, after):
    """The value's own noun phrase: its count noun plus the words after
    it, the count noun's words counting toward the minimum. A measure
    value takes instead what it is a measure of: the noun phrase after a
    leading "of" ("96 percent of critical-load hours"). Any other
    preposition opens an adverbial ("30 percent across its business
    units"), which names nothing the value measures."""
    if unit:
        window = _after_span(after, CAPTION_MAX_WORDS - len(unit))
        return [unit + window] if window else []
    if after and _edge_word(after[0]) == "of":
        window = _after_span(after[1:], CAPTION_MAX_WORDS)
        return [window] if window else []
    return []


def _attached_noun_phrases(before):
    """Candidates from before the value, in order: the noun phrase the
    value attaches to through a preposition or a quantity modifier, then
    the subject of a verb the value complements. Nothing when the word
    directly before the value, quantity modifiers aside, is neither: no
    attachment, no caption from before (E6-R1 rule 2)."""
    i = len(before)
    while i > 0 and _edge_word(before[i - 1]) in QUANTITY_MODIFIERS:
        i -= 1
    if i == 0:
        return []
    word = _edge_word(before[i - 1])
    out = []
    if word in PREPOSITION_WORDS:
        np = _walk_back(before, i - 1, "and")
        if np:
            out.append(np)
        elif i >= 2 and _is_verb(before[i - 2]):
            out.append(_subject(before, i - 2))
    if _is_verb(before[i - 1]):
        out.append(_subject(before, i - 1))
    return out


def _edge_junk(tok):
    """Punctuation alone, a bracketed/parenthetical fragment, or a
    dangling close bracket: never fit at a caption edge."""
    if not _has_alnum(tok):
        return True
    if tok[0] in "([":
        return True
    return tok[-1] in ")]"


def _trim_edges(span):
    span = list(span)
    while True:
        changed = False
        while span and _edge_word(span[-1]) in _EDGE_STOP_SET:
            span.pop()
            changed = True
        while span and _edge_word(span[0]) in _EDGE_STOP_SET:
            span.pop(0)
            changed = True
        while span and _edge_junk(span[-1]):
            span.pop()
            changed = True
        while span and _edge_junk(span[0]):
            span.pop(0)
            changed = True
        if not changed:
            break
    return span


def _unit_words(value):
    """The value's count noun when it has one: "2,587 tenth-graders" ->
    ["tenth-graders"]; measure words ("4.6 percent") count for nothing."""
    toks = value.split()
    i = 0
    while i < len(toks) and _numish(toks[i]):
        i += 1
    unit = toks[i:]
    if not unit or _edge_word(unit[0]) in MEASURE_UNITS:
        return []
    return unit


def _caption(span, text, value):
    """A candidate span as a caption, or None. One contiguous 3-8-word
    run of the sentence, never spliced across the value, never opening
    or closing on a connector or an adverb; never a clause (clause
    punctuation or a verb form anywhere) and never opening on a quantity
    (E6-R1 rules 3 and 4)."""
    span = _trim_edges(span)
    if not CAPTION_MIN_WORDS <= len(span) <= CAPTION_MAX_WORDS:
        return None
    label = " ".join(span).strip(" \t,;:.!?…—–\"'")
    words = label.split()
    if not CAPTION_MIN_WORDS <= len(words) <= CAPTION_MAX_WORDS:
        return None
    if value in label or label not in text or not _balanced(label):
        return None
    if _edge_junk(words[0]) or _edge_junk(words[-1]):
        return None
    if _edge_word(words[0]) in _EDGE_STOP_SET:
        return None
    if _edge_word(words[-1]) in _EDGE_STOP_SET:
        return None
    if any(_punct_bearing(w) or _is_verb(w) for w in words):
        return None
    if _edge_word(words[0]) in NUMBER_WORDS:
        return None
    return label


def _stat_label(sent, value):
    """A caption for a key stat: a noun phrase that describes its own
    number (E6-R1). A count value tries its own noun phrase first — the
    count noun plus the words after it — and the noun phrase before it
    second; a value with no count noun tries the noun phrase before it
    first. The noun phrase before the value is the one the value attaches
    to through a preposition, a quantity modifier or a verb it
    complements. When no candidate survives, return None: the caller
    drops the stat rather than show a fragment."""
    text = _clean_sentence(sent)
    idx = text.find(value)
    if idx < 0:
        return None
    before = text[:idx].split()
    after = text[idx + len(value):].split()
    unit = _unit_words(value)
    own = _own_noun_phrases(unit, after)
    attached = _attached_noun_phrases(before)
    candidates = own + attached if unit else attached + own
    for cand in candidates:
        label = _caption(cand, text, value)
        if label:
            return label
    return None


def build_key_stats(parsed, fmt, limit=6):
    order = []
    summary_idx = _summary_section_index(parsed, fmt)
    if summary_idx is not None:
        order.extend(_section_group(parsed, summary_idx))
    for idx in _findings_section_indexes(parsed, fmt):
        order.extend(_section_group(parsed, idx))
    stats = []
    seen = set()
    for sec in order:
        if STAT_EXCLUDED_HEADINGS_RE.search(sec["heading"]):
            continue
        for line in sec["lines"]:
            s = line.strip()
            if not s or s.startswith("|") or s.startswith("#"):
                continue
            s = re.sub(r"^\s*[-*]\s+", "", s)
            for sent in sentences(s):
                value = _first_stat(sent)
                if not value or value in seen:
                    continue
                label = _stat_label(sent, value)
                if not label:
                    continue
                seen.add(value)
                ref_m = CITATION_RE.search(sent)
                stats.append({
                    "value": value,
                    "label": label,
                    "ref": int(ref_m.group(1)) if ref_m else None,
                })
                if len(stats) == limit:
                    return stats
    return stats


def _camp_label(sent):
    for pat in CAMP_PATTERNS:
        m = pat.search(sent)
        if m:
            label = m.group(1).strip(" ,;:.\"'")
            label = re.sub(r"^the\s+", "", label, flags=re.IGNORECASE).strip()
            return short(label, 60) or None
    return None


CASE_OPEN_RE = re.compile(
    r"^\s*the\s+(.{2,60}?)\s+case\b(?!\s+(?:for|of|against|that)\b)", re.IGNORECASE
)
LIST_OR_TABLE_RE = re.compile(r"^\s*(?:[-*+]\s+\S|>\s*\|?\s*-|\|)")


def _content_paragraphs(body):
    """Blank-line-separated blocks of the subsection body with list items,
    table rows, and blank lines dropped."""
    paras = []
    for block in re.split(r"\n\s*\n", body or ""):
        lines = [line.strip() for line in block.splitlines()
                 if line.strip() and not LIST_OR_TABLE_RE.match(line)]
        text = " ".join(lines).strip()
        if text:
            paras.append(text)
    return paras


def _side_label(paragraph, index):
    """'<Words> case' when the paragraph opens 'The <words> case'; else the
    first sentence's camp marker; else 'Position N'."""
    m = CASE_OPEN_RE.match(paragraph)
    if m:
        words = m.group(1).strip()
        return words[0].upper() + words[1:] + " case"
    first = sentences(paragraph)[:1]
    camp = _camp_label(first[0]) if first else None
    if camp:
        return camp
    return f"Position {index + 1}"


def _side_summary(paragraph, limit=300):
    """The paragraph's first two sentences (citations kept), trimmed at a
    sentence boundary when one fits and otherwise at a word boundary."""
    text = ""
    for sent in sentences(paragraph)[:2]:
        if text and len(text) + 1 + len(sent) > limit:
            break
        text = f"{text} {sent}".strip()
    return text if len(text) <= limit else short(text, limit)


def _sides_from_sentences(text):
    """Single-paragraph fallback: camp markers pick their own sentences, and
    without any, cited sentences stand in. Sides are labelled Position N,
    and the cited-sentence filler never runs once a camp marker was found —
    no two sides from one sentence run."""
    sents = sentences(strip_md(text))
    picks = [s for s in sents if _camp_label(s)]
    if not picks:
        picks = [s for s in sents if CITATION_RE.search(s)][:2]
    return [{"label": f"Position {i + 1}", "summary": short(s, 300)}
            for i, s in enumerate(picks[:4])]


def _sides(body):
    """One side per paragraph — the contested-topics house style steelsmans
    each side in its own paragraph — labelled 'X case' / camp marker /
    'Position N', max four, in paragraph order. A single-paragraph
    subsection falls back to sentence-level extraction."""
    paras = [strip_md(p) for p in _content_paragraphs(body)]
    if len(paras) <= 1:
        return _sides_from_sentences(paras[0] if paras else "")
    sides = []
    labels = set()
    for i, para in enumerate(paras[:4]):
        label = _side_label(para, i)
        if label.casefold() in labels:
            label = f"Position {i + 1}"
        labels.add(label.casefold())
        sides.append({"label": label, "summary": _side_summary(para)})
    return sides


FACET_VS_RE = re.compile(r"\b(?:vs\.?|v\.)", re.IGNORECASE)
FACET_PUNCT_RE = re.compile(r"[^\w\s]")


def _facet_tokens(text):
    """Normalization for facet/heading comparison: casefold, vs./vs/v. to
    'versus', punctuation stripped, then tokenized."""
    text = FACET_VS_RE.sub(" versus ", text.casefold())
    return FACET_PUNCT_RE.sub(" ", text).split()


def _facet_short_name(facet):
    """The facet's name before its first colon or question mark, when
    present — 'Alpha vs. beta: does...' compares as 'Alpha versus beta'."""
    head = re.split(r"[:?]", facet, maxsplit=1)[0].strip()
    return head or facet


def _facet_heading_overlap(facet, heading):
    """Token overlap of the facet's short name against a subsection heading:
    matched content tokens over the shorter side's tokens."""
    f_tokens = set(_facet_tokens(_facet_short_name(facet)))
    h_tokens = set(_facet_tokens(heading))
    if not f_tokens or not h_tokens:
        return 0.0
    return len(f_tokens & h_tokens) / min(len(f_tokens), len(h_tokens))


def _match_facets_to_children(facets, children):
    """Pair manifest facets with Perspectives subsections: token overlap
    first (>= 0.6), then a positional fallback when facet and subsection
    counts agree but some facets stayed unmatched. One child index (or
    None) per facet."""
    assigned = [None] * len(facets)
    taken = set()
    for fi, facet in enumerate(facets):
        for ci, child in enumerate(children):
            if ci in taken:
                continue
            if _facet_heading_overlap(facet, child["heading"]) >= 0.6:
                assigned[fi] = ci
                taken.add(ci)
                break
    if len(facets) == len(children):
        unmatched = [fi for fi, ci in enumerate(assigned) if ci is None]
        free = [ci for ci in range(len(children)) if ci not in taken]
        for fi, ci in zip(unmatched, free):
            assigned[fi] = ci
    return assigned


def build_contested_facets(manifest, parsed, built_sections):
    if not manifest:
        return []
    facets = manifest.get("contested_facets") or []
    if not facets:
        return []
    sections = parsed["sections"]
    persp_idx = None
    for i, sec in enumerate(sections):
        if sec["level"] == 2 and PERSPECTIVES_RE.search(sec["heading"]):
            persp_idx = i
            break
    child_indexes = []
    if persp_idx is not None:
        j = persp_idx + 1
        while j < len(sections) and sections[j]["level"] == 3:
            child_indexes.append(j)
            j += 1
    children = [sections[k] for k in child_indexes]
    assigned = _match_facets_to_children(facets, children)
    out = []
    for facet, ci in zip(facets, assigned):
        body, html = "", ""
        if ci is not None:
            child = children[ci]
            body = "\n".join(child["lines"]).strip()
            html = (built_sections[child_indexes[ci]].get("html") or "").strip()
            if not html and body:
                html = _convert_content_section(
                    f"### {child['heading']}\n\n{body}"
                ).strip()
        out.append({"facet": facet, "sides": _sides(body), "html": html})
    return out


# The dates a '(...)' group states besides 'n.d.': a plain or suffixed
# year ('2024', '2025a'), 'in press' (any case) or 'YYYY, Month' with a
# full month name and an optional period. One grammar for the author/year
# head (_BIB_YEAR_GROUP_RE) and the title parse below (_author_like,
# _bib_segments), so a date the head keeps is never also read as the
# title (OB 3.11 review: 'Smith, J. (2025a). Title. Press.' once gave
# the title '(2025a)' and rendered the date twice). The segment grammar
# drops '(n.d.)' beside those forms for the same reason (OB 4.7:
# 'Smith, J. (n.d.). Some title. Press.' once gave the title '(n.d.)').
_BIB_STATED_DATE = (
    r"(?:18|19|20)\d{2}[a-z]?|(?i:in\s+press)|"
    r"(?:18|19|20)\d{2},\s+(?:January|February|March|April|May|June|July|"
    r"August|September|October|November|December)\.?"
)
_BIB_DATE_SEG_RE = re.compile(rf"\((?:n\.d\.|{_BIB_STATED_DATE})\)")
# A comma-surname head ('Smith, J') and a further lone initial ('A').
_BIB_SURNAME_INITIAL_RE = re.compile(r"^[A-Z][\w'’\-]+,\s*[A-Z]\.?$")
_BIB_LONE_INITIAL_RE = re.compile(r"[A-Z]")


def _author_like(seg):
    if _BIB_DATE_SEG_RE.search(seg):
        return True
    return bool(_BIB_SURNAME_INITIAL_RE.match(seg))


def _initials_end(segs):
    """Index of the first segment after a 'Smith, J' head's further lone
    initials ('Smith, J. A. Title' splits 'Smith, J' / 'A' / 'Title'), so
    the author ends where the title starts; a last segment is never
    taken, since it is the title (OB 3.11 review)."""
    k = 1
    while k < len(segs) - 1 and _BIB_LONE_INITIAL_RE.fullmatch(segs[k]):
        k += 1
    return k


# The quoted title of 'Author (Year). "Title". URL' (the export format)
# and of the older '"Title". Publisher.' form: it opens at the start of a
# '. '-separated segment and runs to the LAST '"' that ends a segment, so
# quotes and '. ' inside the title ('The "A2A" survey', 'the 3 p.m.
# question', 'Intro to "X". Part 2') stay in it.
_QUOTED_TITLE_RE = re.compile(r'(?:^|\.\s+)"(.+)"(?=\.?\s*$|\.\s)')


def _bib_segments(text):
    """'. '-separated segments with standalone date segments dropped."""
    return [
        s for s in _bib_raw_segments(text)
        if not _BIB_DATE_SEG_RE.fullmatch(s)
    ]


def _bib_raw_segments(text):
    """'. '-separated segments, standalone date segments kept."""
    return [
        s.strip()
        for s in re.split(r"\.\s+", text.strip().rstrip("."))
        if s.strip()
    ]


# A segment that is a dotted acronym the '. ' split cut from the words
# after it ('U.S' of 'U.S. Census Bureau').
_BIB_ACRONYM_SEG_RE = re.compile(r"(?:[A-Z]\.)+[A-Z]")


# An access note ('Retrieved March 3, 2024', 'Accessed 2024-03-03'):
# when the entry was read, never who published it.
_BIB_ACCESS_NOTE_RE = re.compile(
    r"(?i:retrieved|accessed|available|archived|last\s+(?:accessed|updated))\b"
)


def _bib_publisher(tail):
    """The last segment of the entry's tail, or None — rejoined to a
    dotted acronym the split cut from it, so 'U.S. Census Bureau' is
    the publisher, never 'Census Bureau' (OB 4.7 review)."""
    if not tail:
        return None
    i = len(tail) - 1
    while i > 0 and _BIB_ACRONYM_SEG_RE.fullmatch(tail[i - 1]):
        i -= 1
    return ". ".join(tail[i:])


def _bib_head_date(raw):
    """Index of the standalone date segment that closes the entry's
    author/year head, or None: the first date segment, with one name's
    worth of text before it (the slot rule) and a segment after it. The
    title is the segment after it, so a several-author head ('Lee, K. &
    Park, M. (2023). Title.') is never cut into a title '& Park, M'
    (OB 4.7 review)."""
    for i, seg in enumerate(raw[:-1]):
        if _BIB_DATE_SEG_RE.fullmatch(seg):
            return i if _bib_year_slot_ok(". ".join(raw[:i])) else None
    return None


def _parse_bib_numbered(text):
    url_m = re.search(r"(https?://\S+)", text)
    url = url_m.group(1).rstrip(".,);") if url_m else None
    text2 = text.replace(url_m.group(1), " ", 1) if url_m else text
    qm = _QUOTED_TITLE_RE.search(text2.strip())
    if qm and is_forum_entry(text):
        # The label and the provenance line go to the row's note, whole;
        # the subreddit and date before them stand where a publisher does.
        origin, note = split_forum_note(text2.strip()[qm.end():])
        return {"title": qm.group(1), "url": url, "publisher": origin, "note": note}
    raw = _bib_raw_segments(text2)
    segs = [s for s in raw if not _BIB_DATE_SEG_RE.fullmatch(s)]
    head_date = _bib_head_date(raw)
    if head_date is not None:
        head_name = _bib_name(". ".join(raw[:head_date]))
    if qm:
        # Everything before the quoted title is author/year material and
        # never a publisher; only segments after the title can hold one.
        title = qm.group(1)
        after = text2.strip()[qm.end():].lstrip(".")
        rest = [s for s in _bib_segments(after) if not _author_like(s)]
        publisher = _bib_publisher(rest)
    elif _bib_title_less(text2.strip()) is not None:
        # OB 4.7: a title-less entry ends on its date group
        # ('Smith, J. A. (2016). <URL>'): the author is everything
        # before the date, the title is empty and the row shows the
        # author, the year and the URL.
        title = ""
        publisher = None
    elif head_date is not None and (
        head_date == 0
        or _author_like(segs[0])
        or (head_name is not None and (
            _bib_person_shaped(head_name)
            or _bib_sentence_case(". ".join(raw[head_date + 1:]))
        ))
    ):
        # OB 4.7 review: the title is the segment after the head's date
        # group, so a date-led entry ('(n.d.). Title. Press.') never
        # swaps title and publisher and a several-author head ('Lee, K.
        # & Park, M. (n.d.). Title.') is never read as the title. The
        # head qualifies on the author parse's own rule (a person's
        # name, or any name before a sentence-case title), so the
        # author and the title never repeat one run.
        title = raw[head_date + 1]
        rest = [s for s in raw[head_date + 2:]
                if not _BIB_DATE_SEG_RE.fullmatch(s)]
        publisher = _bib_publisher(rest)
    elif len(segs) >= 2 and _author_like(segs[0]):
        k = _initials_end(segs) if _BIB_SURNAME_INITIAL_RE.match(segs[0]) else 1
        title = segs[k]
        publisher = _bib_publisher(segs[k + 1:])
    elif len(segs) == 2 and _BIB_DATE_SEG_RE.search(segs[1]):
        # OB 4.7 review: a short head before a date-closed segment and
        # nothing else ('Vitamin D. Benefits (2024). <URL>', 'U.S.
        # Census Bureau (2021). <URL>') is one run the split cut, not a
        # publisher-first entry: the run is the title (the reading
        # 'Wikipedia (2025). <URL>' always had) and no publisher.
        title = strip_md(". ".join(segs))
        publisher = None
    elif len(segs) >= 2 and len(segs[0].split()) <= 2:
        title = segs[1]
        rest = segs[2:]
        publisher = _bib_publisher(rest) if rest else segs[0]
    else:
        title = strip_md(segs[0]) if segs else strip_md(text2)
        # OB 4.7: a multi-segment entry with no date group whose head is
        # neither author material nor a short publisher-first head still
        # states its publisher ('Report Of The Year 2025b. Publisher.
        # <URL>' kept the title and dropped the publisher). A
        # sentence-case last segment is a subtitle or a description and
        # a 'Retrieved ...' segment an access note, never a publisher, so
        # either stays null (OB 4.7 review).
        publisher = None
        if len(segs) >= 2 and not _BIB_DATE_SEG_RE.search(text2):
            candidate = _bib_publisher(segs[1:])
            if not _bib_sentence_case(candidate) \
                    and not _BIB_ACCESS_NOTE_RE.match(candidate):
                publisher = candidate
    return {"title": title, "url": url, "publisher": publisher}


# A date group of an entry's author/year head, kept as the entry states
# it: '(YYYY)' on the 18xx-20xx range the script's rules already use,
# '(n.d.)', a suffixed '(YYYYa)'/'(YYYYb)', '(in press)' (any case), or
# '(YYYY, Month)' with a full month name. The year field keeps the text
# inside the parens exactly as written ('2025a', 'in press',
# '2025, March'), so two same-year entries stay distinguishable and a
# reader sees the date the report states (OB 3.11; before, only the
# plain forms parsed and the others left the year null). The group must
# close on sentence punctuation or the end of the entry: glued to
# trailing words it is title material.
_BIB_YEAR_GROUP_RE = re.compile(
    rf"\((n\.d\.|{_BIB_STATED_DATE})\)(?=$|[.,;:])",
)

# A lower-case word still found inside names ('Ministry of Health',
# 'Roe, R. et al.', 'van der Berg', 'de la Cruz') plus the author joins
# '&'/'and'.
_BIB_NAME_LC_WORDS = frozenset((
    "&", "and", "or", "of", "the", "for", "et", "al", "van", "von",
    "der", "den", "de", "la", "le", "del", "di", "da", "du", "des",
    "y", "e", "el", "und", "los", "las",
))


def _bib_name_continues(prev_piece, piece):
    """A '. '-separated piece that may follow the lead author inside one
    name: a further author ('& Park, M.', 'and Kim, S.', 'et al.'), a
    piece whose predecessor ended on a dotted acronym ('U.S' before
    'Department of Education'), or a further dotted initial of a
    comma-surname head ('Smith, J' before 'A.' — OB 3.11), alone or
    opening the next author ('Smith, J' before 'A., & Jones, B' — OB
    4.7 review; the widening is that narrow so 'Vitamin D' + 'Benefits'
    still reads as a title, not a name)."""
    if re.match(r"^(?:&|and\s|et\s+al\b)", piece):
        return True
    if re.search(r"(?:[A-Z]\.)+[A-Z]$", prev_piece):
        return True
    return bool(
        re.match(r"[A-Z]\.?(?:$|,\s)", piece)
        and re.search(r",[A-Z]$", prev_piece.replace(" ", ""))
    )


def _bib_year_slot_ok(before):
    """The text before a year group is one name's worth: one '. '-piece,
    then only pieces that continue the name — so a year is never read
    from the middle of a title ('Title. With (2024). Publisher' gives
    nothing)."""
    pieces = [p for p in re.split(r"\.\s+", before.strip()) if p]
    return all(
        _bib_name_continues(pieces[i - 1], pieces[i])
        for i in range(1, len(pieces))
    )


def _bib_name(text):
    """The author segment of an entry's author/year head, or None.

    The text reads as a name when no quote mark or parenthesis survives
    in it and every word carries an upper-case letter ('Alpha
    Analytics', 'eLife') or is a lower-case word found inside names or
    an author join; a bare number never reads as one. One closing period
    goes unless it ends an initial ('Smith, J.') or 'et al.'. Markdown
    emphasis is stripped ('*The Economist*' gives 'The Economist'),
    since the renderer escapes the field and would print the
    asterisks."""
    t = re.sub(r"\s+", " ", strip_md(text)).strip()
    if not t or re.search(r'["()“”‟„]', t):
        return None
    m = re.search(r"[\s.]*$", t)
    head, closing = t[: m.start()], t[m.start():]
    if not head:
        return None
    for word in head.split():
        core = word.strip(".,;:")
        if not core or not (
            any(c.isupper() for c in core) or core in _BIB_NAME_LC_WORDS
        ):
            return None
    if "." in closing and (
        _ends_on_initial(head) or head.endswith(" et al")
    ):
        head += "."
    return head


def _ends_on_initial(head):
    """True when the last word is one upper-case letter — an initial
    whose period belongs to the name ('Smith, J.', 'Γειά, Σ.'), not the
    sentence's."""
    last = head.split()[-1]
    return len(last) == 1 and last.isupper()


# Words a Title Case title still writes in lower case. A lower-case word
# outside this set marks a sentence-case title ('Homework trial term
# report'), the form an author-date entry gives its title.
_BIB_TITLE_CASE_LC_WORDS = frozenset((
    "a", "an", "the", "and", "or", "nor", "but", "of", "in", "on", "at",
    "to", "for", "by", "with", "from", "as", "via", "vs", "into", "over",
    "per", "than", "upon",
))


def _bib_person_shaped(name):
    """True when the name is a person's: 'et al.', one lone capital
    ('A'), or an initial — one capital after a comma or before a period
    ('Smith, J.', 'Lee, K. & Park, M.'). A capital ending a title
    ('Vitamin D') or a dotted acronym ('U.S.') is none of these."""
    if re.search(r"\bet al\b", name):
        return True
    words = name.split()
    if len(words) == 1 and len(name) == 1 and name.isupper():
        return True
    for prev, word in zip([""] + words, words):
        core = word.rstrip(".,;:")
        if len(core) == 1 and core.isupper() and (
            word[1:2] == "." or prev.endswith(",")
        ):
            return True
    return False


def _bib_sentence_case(after):
    """True when the first segment after the year group is a
    sentence-case title: it holds a lower-case word a Title Case title
    would capitalise ('First source', 'Grant matching effects'). A
    publisher ('World Bank', 'MIT Press') or a Title Case title never
    does."""
    segs = _bib_segments(after)
    if not segs:
        return False
    for word in strip_md(segs[0]).split():
        core = re.sub(r"[^\w]", "", word)
        if core.isalpha() and core.islower() and \
                core not in _BIB_TITLE_CASE_LC_WORDS:
            return True
    return False


def _bib_title_less(stripped):
    """The author/year head of a title-less entry, or None (OB 4.7).

    A title-less entry ends on its date group ('Smith, J. A. (2016).
    <URL>'): nothing follows the group but the closing period. Its
    author is everything before the date and its title is empty, so the
    row shows the author, the year and the URL. The head qualifies only
    when it passes the slot rule (so 'Vitamin D. Benefits (2024)' still
    reads nothing), reads as a name, and is a person's name — which a
    Title Case run ('Wikipedia') never is, so an organisation-shaped
    head keeps the title parse it always had, a miss, never a wrong
    value."""
    for ym in _BIB_YEAR_GROUP_RE.finditer(stripped):
        before = stripped[: ym.start()]
        after = stripped[ym.end():].lstrip(". ").strip()
        if after:
            continue
        authors = _bib_name(before)
        if _bib_year_slot_ok(before) and authors is not None \
                and _bib_person_shaped(authors):
            return {"authors": authors, "year": ym.group(1)}
        break  # the entry's last group: nothing later can be title-less
    return None


def _parse_bib_author_year(text):
    """The entry's own author and year head, never its title's (E3-R8).

    Returns ``{"authors", "year"}``: ``authors`` is the author segment
    as the entry writes it, several authors included ('Lee, K. & Park,
    M.'), or None; ``year`` is the text inside the entry's date group,
    kept exactly as stated ('2025', 'n.d.', '2025a', 'in press',
    '2025, March'), or None. A field the entry does not state, or does
    not state in a form the builder can tell from the title, is null —
    never a guessed value.

    How the head is read (the entry loses its URL first, by the
    replacement the title parse uses, so nothing in a URL can become an
    author or a year):

    1. ``<author> (date). <title>`` — the date group (a year, 'n.d.',
       a suffixed year, 'in press', or a 'YYYY, Month' date, each kept
       as stated) sits in the entry's author/year slot, before any
       quoted title, with one name's worth of text before it and a
       title after it; the year is kept even when that text is not a
       name ('World development report (2024). World Bank.' gives year
       '2024'). With no quoted title, a capitalised run that is not a
       person's name is the author only when a sentence-case title
       follows ('Alpha Org (2024). First source.'); before a publisher
       or a Title Case title it may be the title itself, so 'World
       Development Report (2024). World Bank.' gives no author. A
       title-less entry that ends on its date group keeps its whole
       person-shaped head as the author with an empty title
       ('Smith, J. A. (2016). <URL>' — OB 4.7).
    2. Else a quoted title — the material before it is author/year
       material ('Smith, J. (in press). "T"', 'Wikipedia. "T"'), and a
       year group right after the title is the year ('"T". (2024).
       Publisher'); any other group leaves the year null.
    3. Else an opening 'Surname, I.' segment is the author, with no
       year ('Smith, J. Structured phonics sequences.').
    4. Else both are null: a first segment the title parse calls the
       publisher ('GitHub. Joplin repo metrics...'), a title alone, a
       link entry."""
    url_m = re.search(r"(https?://\S+)", text)
    text2 = text.replace(url_m.group(1), " ", 1) if url_m else text
    stripped = text2.strip()
    head = _bib_title_less(stripped)
    if head is not None:
        # OB 4.7: 'Smith, J. A. (2016). <URL>' — the author is
        # everything before the date, the title is empty, and the row
        # shows author, year and URL.
        return head
    qm = _QUOTED_TITLE_RE.search(stripped)
    quote_at = qm.start(1) - 1 if qm is not None else len(stripped)
    authors = None
    year = None
    for ym in _BIB_YEAR_GROUP_RE.finditer(stripped):
        if ym.end() > quote_at:
            break  # at or after the quoted title: not the author/year slot
        before = stripped[: ym.start()]
        after = stripped[ym.end():].lstrip(". ").strip()
        if not _bib_year_slot_ok(before) or not after:
            continue
        year = ym.group(1)
        authors = _bib_name(before)
        if (
            authors is not None
            and qm is None
            and not _bib_person_shaped(authors)
            and not _bib_sentence_case(after)
        ):
            # 'World Development Report (2024). World Bank.': with no
            # quoted title and no sentence-case title after the group,
            # a capitalised run before it may be the title itself.
            authors = None
        break
    if year is None and qm is not None:
        before = re.sub(r"\s*\([^)]*\)", "", stripped[:quote_at])
        authors = _bib_name(before)
        after = stripped[qm.end():].lstrip(". ").strip()
        ym = _BIB_YEAR_GROUP_RE.match(after)
        if ym is not None:
            year = ym.group(1)
    elif year is None:
        segs = _bib_segments(text2)
        if segs and _BIB_SURNAME_INITIAL_RE.match(segs[0]):
            # 'Smith, J. A. Title' keeps both initials, where the title
            # parse starts the title (OB 3.11 review).
            head = ". ".join(segs[:_initials_end(segs)])
            authors = head if head.endswith(".") else head + "."
    return {"authors": authors, "year": year}


# A markdown link entry: '- [Title](https://…)' (the pre-export bib form).
_BIB_LINK_RE = re.compile(r"^[-*]?\s*\[([^\]]+)\]\((https?://[^)]+)\)\s*$")
# A thematic rule: structure, not authored words.
_BIB_RULE_RE = re.compile(r"-{3,}|\*{3,}|_{3,}")
# What a non-entry Sources line wears before its words: heading hashes
# ('### Primary sources') and a list marker ('- [this run's test
# log](file:///…)'), both dropped before the plain-text rule reads it.
_BIB_NOTE_HEADING_RE = re.compile(r"^#{1,6}\s+")
_BIB_NOTE_LIST_RE = re.compile(r"^(?:[-*+]|\d+\.)\s+")


def bib_note_text(line):
    """The reader-facing text of a Sources line that is neither a numbered
    entry nor an https link entry: the heading hashes and any list marker
    dropped, then strip_md — a markdown link reduced to 'text (URL)', bold
    and italic markers removed — the same reduction md_to_html's converter
    applies to a non-https prose link. So '- [this run's test log]
    (file:///…)' is the unnumbered note "this run's test log (file:///…)":
    no raw '](' on the page and no anchor to a local file (E6-R2). A plain
    note ('All URLs verified March 2026.') is its own text as written. A
    line the rule empties keeps the text it had."""
    text = _BIB_NOTE_HEADING_RE.sub("", line)
    return strip_md(_BIB_NOTE_LIST_RE.sub("", text)) or text


def build_bibliography(bib_body):
    """Split the bibliography section into ``(sources, notes)``.

    Sources: '[N]' entries via the shared helper's entry rule, and markdown
    link entries numbered past the highest '[N]' (so they never collide with
    one). Every source row carries the entry's own author and year head —
    ``authors`` (the author segment as the entry writes it, or null) and
    ``year`` (the date group's text as stated — '2025', 'n.d.', '2025a',
    'in press', '2025, March' — or null), read by
    ``_parse_bib_author_year`` and never guessed; link rows carry both as
    null. Notes: every other authored line (a 'verified on' line, a
    '### Primary sources' label, a '- [title](file:///…)' link line), kept
    unnumbered as ``{"text", "after"}`` where ``text`` is the line as a
    reader sees it (``bib_note_text``) and ``after`` counts the sources rows
    before it, so the renderer can place it in order. A note never takes a
    number: numbering one would shift or shadow the [N] that body citations
    point at. Only blank lines and thematic rules are dropped."""
    next_auto = max((n for n, _ in parse_entries(bib_body)), default=0) + 1
    sources = []
    notes = []
    for line in bib_body.splitlines():
        s = line.strip()
        if not s or _BIB_RULE_RE.fullmatch(s):
            continue
        parsed = parse_entries(s)
        if parsed:
            n, rest = parsed[0]
            sources.append({
                "n": n,
                **_parse_bib_numbered(rest),
                **_parse_bib_author_year(rest),
            })
            continue
        lm = _BIB_LINK_RE.match(s)
        if lm:
            sources.append({
                "n": next_auto,
                "title": strip_md(lm.group(1)),
                "url": lm.group(2),
                "publisher": None,
                "authors": None,
                "year": None,
            })
            next_auto += 1
            continue
        notes.append({"text": bib_note_text(s), "after": len(sources)})
    return sources, notes


def build_sources(bib_body):
    """The numbered sources rows of the bibliography section."""
    return build_bibliography(bib_body)[0]


def build_model(report_text, manifest=None, fmt=None):
    # E6-R2: legacy '[E:…]' evidence markers leave the text here, before it
    # is parsed, so everything downstream of the model is clean at once —
    # the section HTML, the summary, findings, captions, and every renderer
    # that reads the model (report and deck).
    report_text = strip_evidence_markers(report_text)
    parsed = parse_report(report_text)
    title, subtitle, date, title_note = parse_preamble(parsed["preamble"])
    if fmt is None and isinstance(manifest, dict):
        for key in ("format", "report_format"):
            value = manifest.get(key)
            if value in FORMATS:
                fmt = value
                break
    if fmt is None:
        fmt = infer_format(parsed)
    if date is None and isinstance(manifest, dict):
        started = manifest.get("started_at")
        if isinstance(started, str) and started[:4].isdigit():
            date = started[:10]
    sections = build_sections(report_text, parsed)
    sources, bib_notes = build_bibliography(parsed["bib_body"])
    model = {
        "title": title,
        "subtitle": subtitle,
        "date": date,
        "format": fmt,
        "executive_summary": build_executive_summary(parsed, fmt),
        "key_stats": build_key_stats(parsed, fmt),
        "sections": sections,
        "findings": build_findings(parsed, fmt),
        "contested_facets": build_contested_facets(manifest, parsed, sections),
        "sources": sources,
    }
    if bib_notes:
        model["bib_notes"] = bib_notes
    if title_note:
        model["title_note"] = title_note
    return model


def main():
    parser = argparse.ArgumentParser(
        description="Build the unjangled-research render model JSON from a "
                    "finished report",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 build_render_model.py --report report.md
  python3 build_render_model.py --report report.md --manifest run_manifest.json --out render_model.json

Exit codes:
  0  model JSON written (to --out, or stdout when omitted)
  1  report or manifest file not found, or the manifest is not valid
     JSON, unreadable, or not a JSON object
  2  command-line usage error (argparse convention)
        """,
    )
    parser.add_argument("--report", "-r", required=True, help="Path to report markdown")
    parser.add_argument("--manifest", "-m", default=None, help="Path to run_manifest.json")
    parser.add_argument(
        "--format", "-f", default=None, choices=sorted(FORMATS.keys()),
        help="Report format; default: manifest value, else inferred from headings, else comprehensive-report",
    )
    parser.add_argument("--out", "-o", default=None, help="Write JSON here (stdout when omitted)")
    args = parser.parse_args()

    report_path = Path(args.report)
    if not report_path.exists():
        print(f"ERROR: report not found: {report_path}", file=sys.stderr)
        sys.exit(1)
    manifest = None
    if args.manifest:
        manifest = load_json_or_exit(
            args.manifest, "build_render_model",
            "re-create the run with init-run --force, then run "
            "build_render_model again",
            object_label="run manifest")

    model = build_model(report_path.read_text(encoding="utf-8"), manifest, args.format)
    payload = json.dumps(model, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
