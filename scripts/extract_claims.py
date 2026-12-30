#!/usr/bin/env python3
"""
Atomic Claim Extractor — decomposes report sections into typed claims.

CLI subcommands:
  extract      Parse a markdown report into atomic claims (claims.jsonl)
  add          Manually add a single claim
  list         List the latest extraction's claims, optionally filtered by
               section or type
  stats        Show claim statistics for the latest extraction (counts by
               type/status)

list and stats select the same rows verify scores (max extraction_id,
doc_position order, the selection citation_manager.cited_order_ids makes):
a claims.jsonl with no stamped rows at all is treated as one extraction.

Claim identity:
  claim_id = sha256(section_id + normalized_text)[:16]

Extraction stamping:
  Every row carries the extraction_id of the run that appended it and a
  1-based doc_position counting sentences in document order. Re-running
  extract supersedes unchanged sentences with fresh rows, so the rows of
  the latest extraction_id are exactly the current report in document
  order (citation-order numbering reads them this way).

Claim types (per GPT Pro's refinement of Codex's proposal):
  - factual: hard-fails on lack of support
  - synthesis: needs traceability, softer threshold
  - recommendation: needs traceability, softer threshold
  - speculation: labeled, no support gate
  - scope: a sentence about the report's own coverage; never scored
    (E2-R4)

Under a heading that names an action or recommendation section (Action
Items, Recommendations, Recommendation, Next Steps — alone or followed by
more words, e.g. "Next Steps for Teachers") every sentence is a
recommendation whatever its wording; only a sentence carrying a citation
marker and a number stays factual (bug 11).

A scope sentence about the report itself is typed scope, not factual
(E2-R4): either the document is the sentence subject — "this" plus up
to two words plus a format noun ("this brief", "this report", "this
note", "this short note", "this comprehensive report"), then up to
three words and a limitation phrase ("only covers", "covers only",
"focuses only on", "is limited to", "excludes", "does not cover") — or
the sentence carries "outside the scope of this <format noun>". Plain
"This report covers X" stays factual: its object can presuppose a fact
("the market, which grew sharply"). A sentence with a citation marker,
a number outside its markers (a year range naming the report's period
excepted), or an assertion marker (a spelled quantity; a causal,
change or finding verb; a comparative or superlative; a relative
clause) stays factual.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

# Shared bibliography rule (E1-R1): this script must not keep its own
# split or citation regex.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from bibliography import extract_citations, reader_facing_text  # noqa: E402
from forum_sources import without_forum_entries  # noqa: E402
from jsonl_helpers import (  # noqa: E402
    append_jsonl,
    fail_json as _fail,
    json_type_name,
    parse_json_arg,
    read_jsonl_guarded,
    require_run_dir,
)
from verify_claim_support import latest_extraction_rows  # noqa: E402


# ---------------------------------------------------------------------------
# Claim ID computation
# ---------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r'\s+')


def normalize_text(text: str) -> str:
    """Normalize for stable hashing."""
    return _WHITESPACE_RE.sub(' ', text.strip()).lower()


def compute_claim_id(section_id: str, text: str) -> str:
    """sha256(section_id + normalized_text)[:16] hex."""
    payload = section_id + normalize_text(text)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Report parsing helpers
# ---------------------------------------------------------------------------

# Section header patterns
SECTION_PATTERNS = [
    (re.compile(r'^##\s+Executive\s+Summary', re.I), 'executive_summary'),
    (re.compile(r'^##\s+Introduction', re.I), 'introduction'),
    (re.compile(r'^##\s+Finding\s+(\d+)', re.I), lambda m: f'finding_{m.group(1)}'),
    (re.compile(r'^##\s+Synthesis', re.I), 'synthesis'),
    (re.compile(r'^##\s+Limitations', re.I), 'limitations'),
    (re.compile(r'^##\s+Recommendations', re.I), 'recommendations'),
    (re.compile(r'^##\s+Conclusion', re.I), 'conclusion'),
    (re.compile(r'^##\s+(.+)', re.I), lambda m: re.sub(r'\W+', '_', m.group(1).strip().lower())[:30]),
]

# Action/recommendation sections (bug 11): the headings that name an
# action or recommendation section across the format templates and
# validate_report.FORMATS' required sections — Action Items
# (quick-brief), Recommendations (comprehensive-report), Recommendation
# (comparison), Next Steps (research-summary); discovery-catalog has
# none. Matched on whole slug words, in the slug forms SECTION_PATTERNS
# produce: the id itself or the id followed by more words, because
# validate_report's required-section gate accepts any '##' heading that
# contains the name ("Next Steps for Teachers" -> next_steps_for_teachers,
# "Recommendation: Option A" -> recommendation_option_a). A near-name
# like "Recommended tools" or "Action Plan" keeps today's classification.
ACTION_SECTION_IDS = frozenset({
    'action_items', 'recommendations', 'recommendation', 'next_steps',
})


def is_action_section(section_id: str) -> bool:
    """True when section_id is an action-section id, alone or as the
    leading slug words of a longer heading."""
    return any(section_id == base or section_id.startswith(base + '_')
               for base in ACTION_SECTION_IDS)

# A digit-run number (quantity, percentage, year) inside a sentence.
NUMBER_IN_TEXT_RE = re.compile(r'\b\d+(?:\.\d+)?\b')

# Citation groups in the shared form ([1], [1, 2], [1,2]; numbers capped
# at 1-3 digits, as bibliography.CITATION_RE holds) — stripped before the
# number check so a marker's own digits do not count as a number.
CITATION_GROUP_RE = re.compile(r'\[\d{1,3}(?:\s*,\s*\d{1,3})*\]')

# A scope sentence about the report itself (E2-R4), in the two shapes
# the report templates and the review produce, matched on lowered text:
# the document as sentence subject — "this" plus up to two words plus
# one of the six format-noun head words (brief, report, note, summary,
# catalog, comparison), then up to three filler words and a limitation
# phrase ("This brief only covers…", "This note is limited to…", "This
# catalog does not cover…"); plain "covers"/"focuses on" without a
# limit is not scope (OB 2.2 review) — or the coverage prepositional form
# ("…outside the scope of this short note"). Whole words only, so
# "discovers"/"uncovers" do not fire; sentence-initial for the subject
# form, so a document reference inside a later clause ("the chapter
# that this report summarizes covers…") does not fire either.
_SCOPE_NOUN = r'(?:\w+\s+){0,2}(?:brief|report|note|summary|catalog|comparison)\b'
SCOPE_SENTENCE_RE = re.compile(
    r'^\s*this\s+' + _SCOPE_NOUN +
    r'(?:\s+\w+){0,3}\s+(?P<verb>'
    r'(?:only|solely|exclusively)\s+(?:covers|focuses\s+on|addresses|discusses|examines)'
    r'|covers\s+only|focuses\s+(?:only|solely|exclusively)\s+on'
    r'|is\s+(?:limited|restricted|confined)\s+to|excludes'
    r'|does\s+not\s+(?:cover|address|include|discuss|examine))\b'
    r'|\boutside\s+the\s+scope\s+of\s+this\s+' + _SCOPE_NOUN
)

# A scope-shaped sentence can still carry a factual assertion in its
# object ("This report covers the market, which grew sharply"; "This
# brief covers how smoking causes cancer"; "This note covers the largest
# producer"). The OB 2.2 review probe found 24 of 30 such sentences
# slipping out of the scored set, so any of these markers keeps the
# sentence factual: a spelled-out quantity, a causal or change verb, a
# finding verb, a comparative or superlative, or a relative clause that
# predicates something of the covered topic. False hits only return the
# sentence to factual, the pre-E2-R4 behaviour.
SCOPE_ASSERTION_RE = re.compile(
    r'%|\b(?:'
    # quantities spelled out
    r'two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen'
    r'|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?'
    r'|thousands?|millions?|billions?|trillions?|dozens?|half|halves|thirds?'
    r'|quarters?|percent|percentage|majority|minority|most|least|twice'
    r'|doubl\w*|tripl\w*|halv\w*'
    # causal and change verbs
    r'|caus\w*|because|due\s+to|leads?\s+to|led\s+to|results?\s+in|resulted\s+in'
    r'|driv\w*|drove|contribut\w*|reduc\w*|rais\w*|lower\w*|increas\w*'
    r'|decreas\w*|ris(?:e|es|en|ing)|rose|f[ae]ll|falls|falling|drop\w*'
    r'|gr[eo]w\w*|declin\w*|outpac\w*|outperform\w*|exceed\w*|dominat\w*'
    r'|improv\w*|worsen\w*|boost\w*|surg\w*|spik\w*|plung\w*|soar\w*'
    r'|jump\w*|prevent\w*|protect\w*|harm\w*|kill\w*|cur(?:e|es|ed)|toxic'
    r'|effective|linked|associated|correlat\w*|why'
    # outcomes and records
    r'|success\w*|fail\w*|benefit\w*|gains?|loss(?:es)?|record|first'
    # finding verbs
    r'|finds?|found|shows?|showed|shown|demonstrat\w*|reveal\w*|conclud\w*'
    r'|confirm\w*|establish\w*|prov(?:e|es|ed|en)|indicat\w*'
    # comparatives and superlatives
    r'|than|more|less|fewer|better|worse|higher|lower|larger|smaller|bigger'
    r'|greater|faster|slower|cheaper|stronger|weaker|leading|top'
    r'|(?!(?:interest|forest|test|west|honest|harvest|request|manifest|digest'
    r'|protest|contest|invest|arrest|rest|nest|quest|conquest|modest|earnest'
    r'|chest|guest|pest|vest|zest|crest|behest|unrest|attest|ingest|pretest'
    r'|retest|southwest|northwest|midwest|priest|tempest|bequest|latest'
    r'|suggest)\b)[a-z]+est'
    # relative clauses that predicate something of the covered topic
    r'|which|who|whose|whom'
    r')\b'
)
# "that" opens a predicating clause only after the coverage verb; before
# it ("That work sits outside the scope…") it is a demonstrative.
SCOPE_RELATIVE_THAT_RE = re.compile(r'\bthat\b')

# A year or year range naming a report's period ("the period 2020–2024",
# "since 2015") is coverage, not a quantity; stripped before the number
# check. A bracketed year ([2024]) is not stripped and still counts.
SCOPE_YEAR_RE = re.compile(
    r'\b(?:(?:from|between)\s+)?(?:1[89]|20)\d\d\s*(?:–|—|-|to|and|through|until)\s*(?:1[89]|20)\d\d\b'
    r'|\b(?:since|from|through|until|between|before|after|during|in)\s+(?:1[89]|20)\d\d\b'
)

# Fenced code block lines, matching scripts/bibliography.py: a fence
# opens on ``` or ~~~ (info string allowed) and closes on a bare fence.
FENCE_OPEN_RE = re.compile(r'^(?:```|~~~)')
FENCE_CLOSE_RE = re.compile(r'^(?:```|~~~)[ \t]*\r?$')

# Sentence splitting (basic but handles abbreviations)
SENTENCE_RE = re.compile(r'(?<=[.!?])\s+(?=[A-Z])')


def classify_claim(text: str, section_id: str) -> str:
    """Heuristic claim type classification."""
    lower = text.lower()

    # Recommendation indicators
    if any(w in lower for w in ['should', 'recommend', 'suggest', 'advise', 'consider']):
        return 'recommendation'

    # Action/recommendation sections (bug 11): the templates leave their
    # action items uncited and phrase them as directives, so wording
    # alone must not make them factual — whatever the wording, the
    # sentence is a recommendation. The one exception is a sentence that
    # carries a citation marker and a number outside the markers: it
    # asserts a cited quantitative fact and stays factual. Citation
    # markers are read by the shared rule (E1-R1), so [2024] is a year,
    # not a citation.
    if is_action_section(section_id):
        without_markers = CITATION_GROUP_RE.sub('', text)
        if extract_citations(text) and NUMBER_IN_TEXT_RE.search(without_markers):
            return 'factual'
        return 'recommendation'

    # Scope sentences about the report itself (E2-R4): the format
    # templates invite them, they cannot be cited, and classing them
    # factual failed first reports' strict gate on their most honest
    # sentences (review F9). The sentence must have the document as its
    # subject with a limitation phrase, or carry the "outside the scope of
    # this <noun>" form; a sentence with a citation marker, or with a
    # number outside its markers, asserts a cited or quantitative fact
    # and stays factual. Citation markers are read by the shared rule
    # (E1-R1), so [2024] is a year, not a citation — and its digits
    # count as a number, keeping the sentence factual either way.
    # A scope-shaped sentence whose object asserts something (a spelled
    # quantity, a causal, change or finding verb, a comparative or
    # superlative, a relative clause) also stays factual — see
    # SCOPE_ASSERTION_RE.
    scope = SCOPE_SENTENCE_RE.search(lower)
    if scope:
        without_markers = SCOPE_YEAR_RE.sub('', CITATION_GROUP_RE.sub('', lower))
        after_verb = lower[scope.end():] if scope.group('verb') else ''
        if (extract_citations(text)
                or NUMBER_IN_TEXT_RE.search(without_markers)
                or SCOPE_ASSERTION_RE.search(lower)
                or SCOPE_RELATIVE_THAT_RE.search(after_verb)):
            return 'factual'
        return 'scope'

    # Speculation indicators
    if any(w in lower for w in ['might', 'could potentially', 'it is possible', 'may eventually',
                                 'hypothetically', 'speculatively']):
        return 'speculation'

    # Synthesis indicators (often in synthesis/conclusion sections)
    if section_id in ('synthesis', 'conclusion', 'limitations'):
        if any(w in lower for w in ['overall', 'taken together', 'collectively',
                                     'the evidence suggests', 'this implies']):
            return 'synthesis'

    # Default: factual
    return 'factual'


def parse_sections(markdown: str) -> list[tuple[str, str]]:
    """Parse markdown into (section_id, content) pairs."""
    lines = markdown.split('\n')
    sections = []
    current_id = 'preamble'
    current_lines = []
    in_fence = False

    for line in lines:
        # A '## ' line inside a fenced code block is an example, not a
        # section heading (same rule as scripts/bibliography.py).
        if in_fence:
            if FENCE_CLOSE_RE.match(line):
                in_fence = False
            current_lines.append(line)
            continue
        if FENCE_OPEN_RE.match(line):
            in_fence = True
            current_lines.append(line)
            continue
        matched = False
        for pattern, id_or_fn in SECTION_PATTERNS:
            m = pattern.match(line)
            if m:
                if current_lines:
                    sections.append((current_id, '\n'.join(current_lines)))
                current_id = id_or_fn(m) if callable(id_or_fn) else id_or_fn
                current_lines = []
                matched = True
                break
        if not matched:
            current_lines.append(line)

    if current_lines:
        sections.append((current_id, '\n'.join(current_lines)))

    return sections


def extract_sentences(text: str) -> list[str]:
    """Split text into sentences, filtering noise."""
    # Remove markdown formatting noise
    text = re.sub(r'^[-*]\s+', '', text, flags=re.M)  # bullet points
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)  # bold
    text = re.sub(r'\*([^*]+)\*', r'\1', text)  # italic

    # Strip the bibliography section entirely — its entries are citations,
    # not claims (shared rule, E1-R1; post-bibliography appendices stay)
    text = reader_facing_text(text)

    sentences = SENTENCE_RE.split(text)
    result = []
    for s in sentences:
        s = s.strip()
        # Filter out very short fragments, headings, empty lines, and bibliography-entry patterns
        if len(s) > 30 and not s.startswith('#') and not s.startswith('|'):
            # Skip bibliography-style entries: "[N] Author(s) (year). Title..."
            if re.match(r'^\[\d+\]\s', s):
                continue
            result.append(s)
    return result


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def cmd_extract(args: argparse.Namespace) -> None:
    """Extract atomic claims from a markdown report.

    Every appended row carries the run's ``extraction_id`` and a 1-based
    ``doc_position`` counting sentences in document order. Rows for
    already-known claim_ids are appended again as superseding rows (fresh
    extraction_id and doc_position): claims.jsonl stays append-only, and
    the latest extraction is exactly the current report, so consumers
    (cited-order numbering) never mix rows from older extractions.

    The store is read through the shared guarded reader before anything
    is appended: a claims.jsonl line that is not valid JSON or not a
    JSON object is one {"error": ...} line naming the file and its
    line, exit 1, with nothing written.
    """
    report_path = args.report
    if not os.path.exists(report_path):
        print(json.dumps({'error': f'Report not found: {report_path}'}), file=sys.stderr)
        sys.exit(1)

    with open(report_path) as f:
        markdown = f.read()

    claims_path = os.path.join(args.dir, 'claims.jsonl')
    existing_ids = {r['claim_id']
                    for r in read_jsonl_guarded(claims_path, 'extract')
                    if r.get('claim_id')}

    # Drop the bibliography section by the shared rule (E1-R1) before
    # splitting into sections: its entries are citations, not claims, and
    # post-bibliography appendices stay. parse_sections consumes headings,
    # so the section-level reader_facing_text call cannot see this one.
    # Reddit's note lines (what could not be searched) are not claims either.
    sections = parse_sections(without_forum_entries(reader_facing_text(markdown)))
    extraction_id = datetime.now(timezone.utc).isoformat()
    added = 0
    skipped = 0
    doc_position = 0

    for section_id, content in sections:
        if section_id == 'preamble':
            continue
        sentences = extract_sentences(content)
        for sentence in sentences:
            doc_position += 1
            claim_id = compute_claim_id(section_id, sentence)
            is_new = claim_id not in existing_ids

            # Extract citation numbers from sentence (shared rule, E1-R1)
            citation_nums = extract_citations(sentence)

            claim = {
                'claim_id': claim_id,
                'section_id': section_id,
                'text': sentence,
                'claim_type': classify_claim(sentence, section_id),
                'cited_source_ids': [],  # Populated by linking step
                'evidence_ids': [],  # Populated by verify_claim_support
                'support_status': 'unverified',
                'extracted_at': datetime.now(timezone.utc).isoformat(),
                'extraction_id': extraction_id,
                'doc_position': doc_position,
                '_citation_numbers': citation_nums,  # Temporary, for linking
            }
            # Append even for known claim_ids: the superseding row carries
            # this extraction's stamp and document position. link/verify
            # re-fill cited_source_ids and evidence_ids on the fresh row.
            append_jsonl(claims_path, claim)
            if is_new:
                existing_ids.add(claim_id)
                added += 1
            else:
                skipped += 1

    print(json.dumps({
        'status': 'ok',
        'claims_added': added,
        'claims_skipped': skipped,
        'total_claims': len(existing_ids),
        'extraction_id': extraction_id,
    }))


# The JSONL store primitives and the --json / --dir input guards live
# in jsonl_helpers.py (epic 2's sweep), imported above; the per-file
# copies entry 2.7 kept are gone.


def cmd_add(args: argparse.Namespace) -> None:
    """Manually add a single claim."""
    data = parse_json_arg(
        args.json,
        '{"section_id": "finding_1", "text": "One sentence from the '
        'report.", "claim_type": "factual"}',
    )
    section_id = data.get('section_id', 'unknown')
    text = data.get('text', '')
    if text is None or text == '':
        _fail('text is required as a non-empty string, e.g. '
              '{"text": "One sentence from the report.", '
              '"section_id": "finding_1"}')
    if not isinstance(text, str):
        _fail(f'text must be a non-empty string; got a JSON '
              f'{json_type_name(text)}')
    if not isinstance(section_id, str):
        _fail(f'section_id must be a string like "finding_1" when '
              f'given; got a JSON {json_type_name(section_id)}')

    valid_types = {'factual', 'synthesis', 'recommendation', 'speculation', 'scope'}
    claim_type = data.get('claim_type', 'factual')
    if claim_type is not None and not isinstance(claim_type, str):
        _fail(f'claim_type must be one of factual, synthesis, '
              f'recommendation, speculation, scope when given; got a '
              f'JSON {json_type_name(claim_type)}')

    claim_id = compute_claim_id(section_id, text)
    claims_path = os.path.join(args.dir, 'claims.jsonl')

    require_run_dir(args.dir)
    existing = read_jsonl_guarded(claims_path, 'add')
    for row in existing:
        if row.get('claim_id') == claim_id:
            print(json.dumps({'status': 'duplicate', 'claim_id': claim_id}))
            return

    if claim_type not in valid_types:
        claim_type = 'factual'

    claim = {
        'claim_id': claim_id,
        'section_id': section_id,
        'text': text,
        'claim_type': claim_type,
        'cited_source_ids': data.get('cited_source_ids', []),
        'evidence_ids': data.get('evidence_ids', []),
        'support_status': 'unverified',
        'extracted_at': datetime.now(timezone.utc).isoformat(),
    }
    append_jsonl(claims_path, claim)
    print(json.dumps({'status': 'added', 'claim_id': claim_id}))


def cmd_list(args: argparse.Namespace) -> None:
    """List the latest extraction's claims with optional filters."""
    claims_path = os.path.join(args.dir, 'claims.jsonl')
    rows = latest_extraction_rows(read_jsonl_guarded(claims_path, 'list'))

    # Filters apply within the latest extraction; filtering first would
    # recompute "latest" over the filtered rows and could resurrect an
    # older extraction.
    if args.section:
        rows = [r for r in rows if r.get('section_id') == args.section]
    if args.type:
        rows = [r for r in rows if r.get('claim_type') == args.type]
    if args.status:
        rows = [r for r in rows if r.get('support_status') == args.status]

    print(json.dumps({'count': len(rows), 'claims': rows}, indent=2, ensure_ascii=False))


def cmd_stats(args: argparse.Namespace) -> None:
    """Show claim statistics for the latest extraction."""
    claims_path = os.path.join(args.dir, 'claims.jsonl')
    unique = latest_extraction_rows(read_jsonl_guarded(claims_path, 'stats'))

    by_type = {}
    by_status = {}
    by_section = {}
    for r in unique:
        t = r.get('claim_type', 'unknown')
        s = r.get('support_status', 'unknown')
        sec = r.get('section_id', 'unknown')
        by_type[t] = by_type.get(t, 0) + 1
        by_status[s] = by_status.get(s, 0) + 1
        by_section[sec] = by_section.get(sec, 0) + 1

    print(json.dumps({
        'total': len(unique),
        'by_type': by_type,
        'by_status': by_status,
        'by_section': by_section,
    }, indent=2))


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog='extract_claims',
        description='Atomic claim extraction and ledger for unjangled-research',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'Exit codes:\n'
            '  0  success\n'
            '  1  input error: extract with a missing report file, or add\n'
            '     with --json that is not valid JSON, not an object or not\n'
            '     UTF-8 text, a required field missing or wrongly typed, an\n'
            '     unusable --dir, or add without text — each reported as\n'
            '     one {"error": ...} JSON line on stderr. Any subcommand\n'
            '     also exits 1 when a claims.jsonl line is not valid JSON\n'
            '     or not a JSON object: one {"error": ...} line names the\n'
            '     file and its line number, and nothing is written\n'
            '  2  command-line usage error (argparse convention)'
        ),
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # extract
    p_ext = sub.add_parser('extract', help='Extract claims from markdown report')
    p_ext.add_argument('--report', required=True, help='Path to report.md')
    p_ext.add_argument('--dir', required=True, help='Run directory containing claims.jsonl')

    # add
    p_add = sub.add_parser(
        'add', help='Manually add a single claim',
        epilog='Exit codes: 0 added (or duplicate); 1 --json is not valid '
               'JSON, not an object or not UTF-8 text, text missing or not a string, '
               'section_id or claim_type not a string, --dir not a '
               'usable run directory, or claims.jsonl malformed or '
               'unreadable — each reported as one {"error": ...} JSON '
               'line on stderr; 2 command-line usage errors '
               '(argparse convention).')
    p_add.add_argument('--json', required=True, help='JSON with section_id, text, claim_type')
    p_add.add_argument('--dir', required=True, help='Run directory')

    # list
    p_list = sub.add_parser('list', help='List claims')
    p_list.add_argument('--dir', required=True, help='Run directory')
    p_list.add_argument('--section', default=None, help='Filter by section_id')
    p_list.add_argument('--type', default=None, help='Filter by claim_type')
    p_list.add_argument('--status', default=None, help='Filter by support_status')

    # stats
    p_stats = sub.add_parser('stats', help='Claim statistics')
    p_stats.add_argument('--dir', required=True, help='Run directory')

    args = parser.parse_args()
    dispatch = {
        'extract': cmd_extract,
        'add': cmd_add,
        'list': cmd_list,
        'stats': cmd_stats,
    }
    dispatch[args.command](args)


if __name__ == '__main__':
    main()
