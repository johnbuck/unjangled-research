#!/usr/bin/env python3
"""
Citation Manager — stable source identity and run manifest management.

CLI subcommands:
  init-run             Create run_manifest.json + empty artifact JSONL files
  set-contested-facets Record contested facets on an existing run manifest
  register-source      Append a source to sources.jsonl, return source_id
  set-title            Correct the title of a registered source
  assign-display-numbers  Generate stable_id -> display_number mapping
  export-bibliography   Render bibliography from sources.jsonl
  renumber-report       Renumber the report's citations in cited order

Source identity:
  source_id = sha256(canonical_locator)[:16]
  canonical_locator = doi:..., arxiv:..., or normalized URL

Display numbers:
  assign-display-numbers saves the run's map to display_numbers.json
  (registration order by default; --cited-order numbers only the sources
  the report cites, in first-citation order taken from cited_source_ids
  in claims.jsonl, latest extraction, document order). verify_claim_
  support.py link resolves [N] through that file; export-bibliography
  numbers entries by it.

Full numbering flow (epic 3 documents this sequence):
  init-run -> register-source (each) -> assign-display-numbers
  -> write report draft with those numbers -> extract_claims.py extract
  -> verify_claim_support.py link -> renumber-report (rebuilds the map
  in cited order and rewrites the report in one step)
  -> export-bibliography
  After any later report edit: re-run extract, link, renumber-report.
  Renumbering never drops attribution the reader could see: a registry
  row with no author (or no year, title, publisher or URL) keeps that
  text from the report's existing entry, found through the old display
  number; a row that has the field wins (E3-R7).
  Re-running any step is safe:
  - renumber-report is idempotent, and it exits 1 without writing when
    claims.jsonl does not match the report (re-run extract and link) or
    when the report's bibliography heading is a misnamed one — a
    near-miss such as "## References" (rename it as the error line
    says) — or when it has two source lists (keep one), or when the
    report's bibliography disagrees with the saved map: its entry at a
    number names another source than the map gives that number, so the
    report's [N] markers were written against a numbering the map does
    not share. One error line names every such number, the source the
    report lists, the source the records give and the repair. A
    bibliography renumber-report wrote never trips it; any scheme://
    locator (file:// included) is read as an entry's URL;
  - assign-display-numbers keeps every saved number and only appends
    newly registered sources, so a source added after renumbering gets
    the next free number to cite it with;
  - assign-display-numbers --cited-order is the standalone cited-order
    mode (saves the map without touching a report). It exits 1 instead
    of changing a number the current map (or registration order, when
    none is saved) gives a source, because renumber-report and link read
    the report's markers through that map. --force overrides.

  Every subcommand reads its stores (sources.jsonl, claims.jsonl)
  through the shared guarded reader (epic 6 story 3, E6-R3): a store
  line that is not valid JSON or not a JSON object is one {"error": ...}
  line on stderr naming the file and its line number, exit 1, with
  nothing written -- never a traceback. export-bibliography also refuses
  a source row with no source_id the same way (its line is named).

  Every command that reads display_numbers.json -- assign-display-numbers,
  export-bibliography and renumber-report -- reads it through one shared
  reader: a map that is not valid JSON, cannot be read, or is valid JSON
  but not an object is one {"error": ...} line on stderr naming the file
  and the repair (delete or fix the file, then run assign-display-numbers
  to write a fresh map), exit 1, nothing written. assign-display-numbers
  refuses rather than numbering afresh over a map it cannot read: a
  report's [N] markers may already use the damaged map's numbers. A
  missing map is still "no map saved", each command's rule for that as
  before (registration order; renumber-report's not-found error).

State is append-only JSONL; set-title is the one command that rewrites
a stored row. No mutable citation numbers in state files.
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
import tempfile
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse, urlunparse

# Shared bibliography rule (E1-R1) for splitting the report and matching
# citation markers. CITATION_RE finds the [N] / [N, M] groups; mask_code
# is the helper's offset-preserving code mask (fences and inline spans),
# used so markers inside code are never renumbered.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from bibliography import (  # noqa: E402
    BIB_HEADING_RE,
    CITATION_RE,
    STANDARD_HEADING,
    mask_code,
    misnamed_heading,
    parse_entries,
    reader_facing_text,
    rename_message,
    split_bibliography,
)
from forum_sources import (FORUM_TYPE, completed_row,  # noqa: E402
                           corroborated_source_ids, forum_entry,
                           is_forum_entry, is_forum_source, is_reddit_url,
                           provenance_problem, read_leads, read_thread_records)
from jsonl_helpers import (  # noqa: E402
    DisplayMapError,
    append_jsonl,
    fail_json as _fail,
    json_type_name,
    parse_json_arg,
    read_display_map,
    read_jsonl_guarded,
    require_run_dir,
    rewrite_jsonl,
)

DISPLAY_MAP_FILENAME = 'display_numbers.json'

# The one repair every display-map reader names: step 1 refuses the same
# file, so a fresh map is the repair.
DISPLAY_MAP_REPAIR = ('delete or fix the file, then run '
                      '"citation_manager.py assign-display-numbers --dir '
                      '<run>" to write a fresh map')

# Intake choices (epic 6) that init-run records in the manifest's
# intake object when --outputs is passed. Mirrors the enums in
# schemas/run_manifest.schema.json.
INTAKE_OUTPUTS = ('markdown', 'html_report', 'html_deck', 'pptx', 'pdf')
INTAKE_FORMATS = ('comparison', 'comprehensive-report', 'discovery-catalog', 'quick-brief', 'research-summary')
INTAKE_POSTURES = ('describe', 'verdict')
INTAKE_ANSWERED_BY = ('user', 'orchestrator', 'request')


# ---------------------------------------------------------------------------
# Canonical locator normalization
# ---------------------------------------------------------------------------

DOI_RE = re.compile(r'(?:https?://(?:dx\.)?doi\.org/|doi:)(10\.\d{4,}/\S+)', re.IGNORECASE)
ARXIV_RE = re.compile(r'(?:https?://arxiv\.org/abs/|arxiv:)(\d{4}\.\d{4,}(?:v\d+)?)', re.IGNORECASE)

# URL query params that are tracking noise, not content identifiers
TRACKING_PARAMS = frozenset([
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'ref', 'source', 'fbclid', 'gclid', 'mc_cid', 'mc_eid',
])


def canonicalize_locator(raw_url: str) -> str:
    """Derive a canonical locator from a raw URL or identifier string.

    Priority: DOI > arXiv > normalized URL.
    """
    # DOI
    m = DOI_RE.search(raw_url)
    if m:
        return f'doi:{m.group(1).rstrip(".")}'

    # arXiv
    m = ARXIV_RE.search(raw_url)
    if m:
        return f'arxiv:{m.group(1)}'

    # Normalized URL: lowercase scheme+host, strip fragment and tracking params
    parsed = urlparse(raw_url)
    scheme = (parsed.scheme or 'https').lower()
    host = (parsed.hostname or '').lower()
    path = parsed.path.rstrip('/')
    # Filter query params
    if parsed.query:
        pairs = []
        for part in parsed.query.split('&'):
            kv = part.split('=', 1)
            if kv[0].lower() not in TRACKING_PARAMS:
                pairs.append(part)
        query = '&'.join(sorted(pairs))
    else:
        query = ''
    return urlunparse((scheme, host, path, '', query, ''))


def compute_source_id(canonical_locator: str) -> str:
    """sha256(canonical_locator)[:16] hex."""
    return hashlib.sha256(canonical_locator.encode('utf-8')).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Display-number map and citation order
# ---------------------------------------------------------------------------

def display_map_path(run_dir: str) -> str:
    return os.path.join(run_dir, DISPLAY_MAP_FILENAME)


def load_display_map(run_dir: str) -> "dict[str, int] | None":
    """Read display_numbers.json -> {source_id: display_number}, or None
    when no map is saved. A map that cannot be read as one -- not valid
    JSON, unreadable, or valid JSON but not an object -- is one
    {"error": ...} line on stderr and exit 1 before anything is written:
    the saved numbers cannot be kept, so nothing is numbered afresh over
    it (a report's [N] markers may already use the damaged map's
    numbers)."""
    path = display_map_path(run_dir)
    try:
        return read_display_map(path)
    except DisplayMapError as exc:
        _fail(f'{path} {exc.reason}; {DISPLAY_MAP_REPAIR}')


def save_display_map(run_dir: str, mapping: dict[str, int]) -> str:
    path = display_map_path(run_dir)
    with open(path, 'w') as f:
        json.dump(mapping, f, indent=2)
        f.write('\n')
    return path


def registration_order_map(sources: list[dict]) -> dict[str, int]:
    """Registration-order numbering over unique source_ids (gapless)."""
    mapping: dict[str, int] = {}
    for src in sources:
        sid = src.get('source_id')
        if sid and sid not in mapping:
            mapping[sid] = len(mapping) + 1
    return mapping


def cited_order_ids(claims_rows: list[dict]) -> "list[str] | None":
    """Source ids in first-citation order, latest extraction only.

    Rows of the latest extraction_id (the max in claims.jsonl) are sorted
    by doc_position — document order — and their cited_source_ids are
    collected in row order, deduplicated keeping first occurrence. Rows
    without an extraction_id (manual `add`) never contribute. Returns
    None when claims.jsonl holds no stamped rows.
    """
    stamped = [r for r in claims_rows if r.get('extraction_id')]
    if not stamped:
        return None
    latest = max(r['extraction_id'] for r in stamped)
    rows = [r for r in stamped if r.get('extraction_id') == latest]
    rows.sort(key=lambda r: r.get('doc_position', float('inf')))
    ids: list[str] = []
    seen = set()
    for row in rows:
        for sid in row.get('cited_source_ids', []):
            if sid not in seen:
                seen.add(sid)
                ids.append(sid)
    return ids


def cited_order_map(run_dir: str, command: str) -> dict[str, int]:
    """Cited-only, first-citation-order numbering from claims.jsonl.

    Fails loudly (exit 1) when claims.jsonl holds no extraction rows or
    cites ids that are not registered in sources.jsonl. Both stores are
    read through read_jsonl_guarded, so a line that is not valid JSON or
    not a JSON object is one JSON error line naming the file and its
    line instead of a traceback; ``command`` is the subcommand that
    error names as the one to re-run.
    """
    claims_path = os.path.join(run_dir, 'claims.jsonl')
    sources_path = os.path.join(run_dir, 'sources.jsonl')
    claims = read_jsonl_guarded(claims_path, command)
    sources = read_jsonl_guarded(sources_path, command)

    ids = cited_order_ids(claims)
    if ids is None:
        print(json.dumps({
            'error': f'no extraction rows in {claims_path} — run '
                     '"extract_claims.py extract" before cited-order numbering',
        }), file=sys.stderr)
        sys.exit(1)

    known = {s.get('source_id') for s in sources}
    unknown = [sid for sid in ids if sid not in known]
    if unknown:
        print(json.dumps({
            'error': 'cited source_ids not registered in sources.jsonl',
            'source_ids': unknown,
        }), file=sys.stderr)
        sys.exit(1)

    return {sid: i for i, sid in enumerate(ids, 1)}


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

# The JSONL store primitives and the --json / --dir input guards
# live in jsonl_helpers.py (epic 2's sweep), imported above; the
# per-file copies entry 2.7 kept are gone.


def build_intake(args: argparse.Namespace) -> "dict | None":
    """Validate the intake flags and build the manifest's intake object.

    Returns None when --outputs was not passed, so a no-intake init-run
    writes exactly the manifest it wrote before. With --outputs, format
    and answered_by are required (they have no default); any other
    intake flag without --outputs is an error rather than a silent
    no-op. intake.mode copies --mode, and cmd_init_run writes the same
    value as the top-level mode and format, keeping the equality the
    schema describes.
    """
    if args.outputs is None:
        stray = [flag for flag, on in (
            ('--format', args.format is not None),
            ('--theme', args.theme != 'neutral'),
            ('--contested-posture', args.contested_posture != 'describe'),
            ('--audience', args.audience is not None),
            ('--time-window', args.time_window is not None),
            ('--answered-by', args.answered_by is not None),
            ('--defaults-accepted', args.defaults_accepted),
        ) if on]
        if stray:
            verb = 'requires' if len(stray) == 1 else 'require'
            _fail(f'{", ".join(stray)} {verb} --outputs')
        return None

    outputs = [o.strip() for o in args.outputs.split(',') if o.strip()]
    allowed = ', '.join(INTAKE_OUTPUTS)
    if not outputs:
        _fail(f'--outputs: no deliverables given; choose from {allowed}')
    unknown = [o for o in outputs if o not in INTAKE_OUTPUTS]
    if unknown:
        _fail(f'--outputs: unknown value(s) {", ".join(unknown)}; choose from {allowed}')
    dupes = sorted({o for o in outputs if outputs.count(o) > 1})
    if dupes:
        _fail(f'--outputs: duplicate value(s) {", ".join(dupes)}; list each deliverable once')
    if args.format is None:
        _fail(f'--format is required with --outputs (choose from {", ".join(INTAKE_FORMATS)})')
    if args.answered_by is None:
        _fail(f'--answered-by is required with --outputs (choose from {", ".join(INTAKE_ANSWERED_BY)})')

    intake = {
        'outputs': outputs,
        'format': args.format,
        'mode': args.mode,
        'theme': args.theme,
        'contested_posture': args.contested_posture,
    }
    if args.audience is not None:
        intake['audience'] = args.audience
    if args.time_window is not None:
        intake['time_window'] = args.time_window
    intake['answered_by'] = args.answered_by
    intake['defaults_accepted'] = args.defaults_accepted
    return intake


def cmd_init_run(args: argparse.Namespace) -> None:
    """Create run_manifest.json and empty JSONL artifact files.

    With --outputs, also records the operator's intake choices (epic 6):
    the intake object plus the top-level format, so build_render_model
    reads the chosen format from the manifest. provider_config.primary
    records the search provider the run actually uses
    (--search-provider), or null when the flag is absent.
    contested_facets records the facets the scope phase found actively
    disputed (--contested-facet, repeatable), or null ("not recorded
    yet") when the flag is absent; an answered "none" is [], which
    set-contested-facets (epic 2 entry 6) writes.

    Refuses (exit 1, one ERROR line, nothing written) when the folder
    already holds a run_manifest.json, because overwriting a run's
    manifest by accident would orphan its artifacts; --force overrides,
    and set-contested-facets (epic 2 entry 6) rewrites contested_facets
    on an existing manifest without re-running init-run.
    """
    out_dir = os.path.abspath(args.out_dir)
    manifest_path = os.path.join(out_dir, 'run_manifest.json')
    if os.path.isdir(manifest_path):
        print(
            f'ERROR: {manifest_path} is a directory, not a run manifest; '
            'nothing was written. Remove or rename it, then run init-run '
            'again.',
            file=sys.stderr,
        )
        sys.exit(1)
    if os.path.exists(manifest_path) and not args.force:
        print(
            f'ERROR: {out_dir} already holds a run (run_manifest.json '
            'exists); nothing was written. Pass --force to overwrite it, '
            'or point --out-dir at a new folder.',
            file=sys.stderr,
        )
        sys.exit(1)
    if args.contested_facet and any(not x.strip() for x in args.contested_facet):
        # A blank facet can never be covered by a Perspectives
        # subsection (set-contested-facets refuses it for the same
        # reason), so refuse it here too, before anything is written.
        print(
            'ERROR: a --contested-facet value is empty; give each facet '
            'as non-empty text, or omit the flag (contested_facets stays '
            'null, not recorded yet) and record the facets later with '
            'set-contested-facets.',
            file=sys.stderr,
        )
        sys.exit(1)

    intake = build_intake(args)  # exits nonzero on bad intake input

    os.makedirs(out_dir, exist_ok=True)

    artifact_paths = {
        'sources': 'sources.jsonl',
        'evidence': 'evidence.jsonl',
        'claims': 'claims.jsonl',
        'report': 'report.md',
    }

    manifest = {
        'version': '3.0.0',
        'query': args.query or '',
        'mode': args.mode,
    }
    if intake is not None:
        manifest['format'] = intake['format']
    manifest.update({
        'started_at': datetime.now(timezone.utc).isoformat(),
        'finished_at': None,
        'assumptions': [],
        'provider_config': {
            'primary': args.search_provider,
            'scholarly': None,
        },
        'report_dir': out_dir,
        'artifact_paths': artifact_paths,
        'continuation': None,
        'contested_facets': (list(args.contested_facet)
                             if args.contested_facet else None),
    })
    if intake is not None:
        if (manifest['format'] != intake['format']
                or manifest['mode'] != intake['mode']):
            _fail('intake.format/intake.mode must equal the top-level '
                  'format/mode in run_manifest.json')
        manifest['intake'] = intake

    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write('\n')

    # Create empty artifact files
    for name in ('sources', 'evidence', 'claims'):
        p = os.path.join(out_dir, artifact_paths[name])
        if not os.path.exists(p):
            open(p, 'w').close()

    print(json.dumps({'status': 'ok', 'manifest': manifest_path, 'dir': out_dir}))


def cmd_set_contested_facets(args: argparse.Namespace) -> None:
    """Rewrite only contested_facets on an existing run_manifest.json.

    methodology.md records the facets at the end of Phase 1, after
    init-run has run, so this is the post-init way to answer the
    facets question without editing the JSON by hand: --facet TEXT,
    repeatable, one facet per flag, in flag order; --none records an
    answered "none" ([]). Exactly one of the two forms is required —
    neither leaves the question unanswered (that is init-run's null).
    Every other field, and the key order, are preserved; the write is
    atomic (a temp file in the run dir, then os.replace).
    """
    run_dir = os.path.abspath(args.dir)
    manifest_path = os.path.join(run_dir, 'run_manifest.json')
    try:
        with open(manifest_path, encoding='utf-8') as f:
            manifest = json.load(f)
    except FileNotFoundError:
        print(
            f'ERROR: no run_manifest.json in {run_dir}; run init-run '
            'first, then record the facets with set-contested-facets.',
            file=sys.stderr,
        )
        sys.exit(1)
    except OSError as e:
        print(
            f'ERROR: {manifest_path} could not be read '
            f'({e.strerror or e}); fix the file or re-create the run '
            'with init-run --force, then run set-contested-facets again.',
            file=sys.stderr,
        )
        sys.exit(1)
    except ValueError as e:
        print(
            f'ERROR: {manifest_path} is not valid JSON ({e}); fix it or '
            're-create it with init-run --force, then run '
            'set-contested-facets again.',
            file=sys.stderr,
        )
        sys.exit(1)
    if not isinstance(manifest, dict):
        print(
            f'ERROR: {manifest_path} is not a run manifest (its top '
            'level is not an object); re-create it with init-run '
            '--force, then run set-contested-facets again.',
            file=sys.stderr,
        )
        sys.exit(1)
    if bool(args.facet) == bool(args.none):
        print(
            'ERROR: pass --facet TEXT for each disputed facet '
            '(repeatable), or --none when the run found no live '
            'disagreement; exactly one of the two, so an unanswered '
            'facets question never looks like an answered one.',
            file=sys.stderr,
        )
        sys.exit(1)
    facets = list(args.facet) if args.facet else []
    if any(not x.strip() for x in facets):
        # A blank facet can never be covered by a Perspectives
        # subsection, so validate_report would fail it with an
        # unreadable empty name; refuse it here instead.
        print(
            'ERROR: a --facet value is empty; give each facet as '
            'non-empty text, or use --none when the run found no live '
            'disagreement.',
            file=sys.stderr,
        )
        sys.exit(1)
    manifest['contested_facets'] = facets

    fd, tmp_path = tempfile.mkstemp(dir=run_dir, prefix='run_manifest.',
                                    suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
            f.write('\n')
        # mkstemp creates 0600; keep the manifest's own mode so the
        # rewrite changes only the file's content.
        os.chmod(tmp_path, os.stat(manifest_path).st_mode & 0o777)
        os.replace(tmp_path, manifest_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    if facets:
        listed = ', '.join(json.dumps(x, ensure_ascii=False) for x in facets)
        print(f'Recorded contested facets in {manifest_path}: {listed}')
    else:
        print(f'Recorded contested facets in {manifest_path}: none ([])')


def build_source_row(source_id: str, canonical: str, raw_url: str, *,
                     title: str = '', authors=None, year=None,
                     published_at=None, source_type: str = 'web',
                     metadata_status: str = 'unverified',
                     publisher: "str | None" = None,
                     provenance: "dict | None" = None) -> dict:
    """One sources.jsonl row, the shape register-source and forum_ingest
    both write. ``publisher`` and ``provenance`` appear only when set."""
    row = {
        'source_id': source_id,
        'canonical_locator': canonical,
        'raw_url': raw_url,
        'title': title,
        'authors': authors,
        'year': year,
        'published_at': published_at,
        'source_type': source_type,
        'metadata_status': metadata_status,
        'registered_at': datetime.now(timezone.utc).isoformat(),
    }
    if publisher is not None:
        row['publisher'] = publisher
    if provenance is not None:
        row['provenance'] = provenance
    return row


def cmd_register_source(args: argparse.Namespace) -> None:
    """Register a source, append to sources.jsonl, print source_id."""
    data = parse_json_arg(
        args.json,
        '{"raw_url": "https://example.com/page", "title": "Source title"}',
    )
    raw_url = data.get('raw_url', data.get('url', ''))
    if raw_url is None or raw_url == '':
        _fail('raw_url is required as a non-empty string, e.g. '
              '{"raw_url": "https://example.com/page", '
              '"title": "Source title"}')
    if not isinstance(raw_url, str):
        _fail(f'raw_url must be a non-empty string like '
              f'"https://example.com/page"; got a JSON '
              f'{json_type_name(raw_url)}')

    canonical_in = data.get('canonical_locator')
    if canonical_in and not isinstance(canonical_in, str):
        _fail(f'canonical_locator must be a string like '
              f'"doi:10.1038/s41586-023-06745-9", "arxiv:2305.14251" or '
              f'a URL; got a JSON {json_type_name(canonical_in)}')
    canonical = canonical_in or canonicalize_locator(raw_url)
    source_id = compute_source_id(canonical)

    # publisher: an optional string, or null when the source names none.
    # A blank string is stored as no publisher (there is nothing to show
    # in the bibliography entry).
    publisher_in = data.get('publisher')
    if publisher_in is not None and not isinstance(publisher_in, str):
        _fail(f'publisher must be a string like "Penguin"; got a '
              f'JSON {json_type_name(publisher_in)}')
    publisher = publisher_in if isinstance(publisher_in, str) \
        and publisher_in.strip() else None

    # provenance belongs to a forum source only; anywhere else it is
    # refused rather than dropped without a word.
    provenance = data.get('provenance')
    if provenance is not None:
        if data.get('source_type') != FORUM_TYPE:
            _fail(f'provenance is only for "source_type": "{FORUM_TYPE}"; '
                  'remove it, or register the source as that type')
        problem = provenance_problem(provenance)
        if problem:
            _fail(problem)

    require_run_dir(args.dir)
    sources_path = os.path.join(args.dir, 'sources.jsonl')

    # Check for duplicate
    existing = read_jsonl_guarded(sources_path, 'register-source')
    for row in existing:
        if row.get('source_id') == source_id:
            print(json.dumps({
                'status': 'duplicate',
                'source_id': source_id,
                'canonical_locator': canonical,
            }))
            return

    append_jsonl(sources_path, build_source_row(
        source_id, canonical, raw_url,
        title=data.get('title', ''),
        authors=data.get('authors'),
        year=data.get('year'),
        published_at=data.get('published_at'),
        source_type=data.get('source_type', 'web'),
        metadata_status=data.get('metadata_status', 'unverified'),
        publisher=publisher,
        provenance=provenance))
    out = {
        'status': 'registered',
        'source_id': source_id,
        'canonical_locator': canonical,
    }
    # A source with neither an author segment nor a publisher still
    # registers (exit 0); the warning says its bibliography entry will
    # show only the title. No stderr line — stdout JSON only. The
    # author predicate mirrors _format_bib_entry's for every shape: a
    # non-blank string is one author (OB 3.11), a list with a non-blank
    # item shows an author segment, and any other value — a dict, a
    # number, a bool — renders none, so none counts here either.
    authors = data.get('authors')
    if isinstance(authors, str):
        has_author = bool(authors.strip())
    elif isinstance(authors, list):
        has_author = any(str(a).strip() for a in authors)
    else:
        has_author = False
    if not has_author and publisher is None \
            and not (data.get('source_type') == FORUM_TYPE
                     and is_reddit_url(raw_url)):
        # A repeat call for the same source returns "duplicate" and
        # stores nothing, so the advice is for the registrations to come.
        out['warning'] = ('registered with neither authors nor a '
                          'publisher, so its bibliography entry will show '
                          'only the title; registering the same source '
                          'again will not add them, so add "authors" or '
                          '"publisher" in --json when registering each '
                          'source')
    print(json.dumps(out))


def cmd_set_title(args: argparse.Namespace) -> None:
    """Correct the title of one registered source. The source_id, its
    locator and every other field and row stay as they are."""
    title = ' '.join(args.title.split())
    if not title:
        _fail('--title is required as a non-empty string')
    try:
        title.encode('utf-8')
    except UnicodeEncodeError:
        _fail('--title contains bytes that are not valid UTF-8')
    require_run_dir(args.dir)
    sources_path = os.path.join(args.dir, 'sources.jsonl')
    rows = read_jsonl_guarded(sources_path, 'set-title')
    old = [r for r in rows if r.get('source_id') == args.source_id]
    if not old:
        _fail(f'source_id {args.source_id!r} is not registered in '
              'sources.jsonl; register-source prints the id, also when it '
              'answers "duplicate"')
    try:
        rewrite_jsonl(
            sources_path,
            lambda row: {**row, 'title': title}
            if row.get('source_id') == args.source_id else row)
    except OSError as exc:
        _fail(f'{sources_path} could not be written ({exc.strerror or exc}); '
              'the title was not changed — fix its permissions or free some '
              'space, then run set-title again')
    print(json.dumps({
        'status': 'updated',
        'source_id': args.source_id,
        'old_title': old[0].get('title', ''),
        'title': title,
    }, ensure_ascii=False))


def extend_display_map(saved: dict[str, int], sources: list[dict]) -> dict[str, int]:
    """Keep every saved number; give each registered source that has no
    number yet the next free one, in registration order."""
    mapping = dict(saved)
    nxt = max(mapping.values(), default=0) + 1
    for sid in registration_order_map(sources):
        if sid not in mapping:
            mapping[sid] = nxt
            nxt += 1
    return mapping


def map_conflicts(current: dict[str, int], new: dict[str, int]) -> list[str]:
    """Ways ``new`` would change what an existing [N] means: a source
    whose number changes, or a number that would point at a different
    source. Dropping entries is not a conflict (a marker for a dropped
    number fails loudly in renumber-report)."""
    current_by_num = {n: sid for sid, n in current.items()}
    out = []
    for sid, n in new.items():
        if sid in current and current[sid] != n:
            out.append(f'{sid}: [{current[sid]}] would become [{n}]')
        elif sid not in current and n in current_by_num:
            out.append(f'[{n}] would move from {current_by_num[n]} to {sid}')
    return out


def cmd_assign_display_numbers(args: argparse.Namespace) -> None:
    """Map stable source IDs to display numbers and save them to the run.

    Default: registration order over every registered source — the
    provisional numbering the draft is written with. When the run
    already has a saved map, its numbers are kept and only newly
    registered sources are appended, so re-running it never changes
    what a written [N] means.

    --cited-order: only the sources the report cites, in first-citation
    order read from cited_source_ids in claims.jsonl (latest extraction,
    document order). It refuses (exit 1) to replace a current numbering
    it would change — the saved map, or registration order when none is
    saved, which is what link resolved the report's markers through —
    because link and renumber-report would then read the report's
    markers through the wrong map. renumber-report is the step that
    renumbers a report; --force overrides when no report uses the
    current numbering.

    Both modes write display_numbers.json, which link,
    export-bibliography and renumber-report read. A saved map that
    cannot be read -- not valid JSON, unreadable, or valid JSON but not
    an object -- is refused with one {"error": ...} line and exit 1,
    nothing written: keeping every saved number needs the saved map, and
    a report's [N] markers may already use its numbers.
    """
    sources_path = os.path.join(args.dir, 'sources.jsonl')
    sources = read_jsonl_guarded(sources_path, 'assign-display-numbers')
    saved = load_display_map(args.dir)

    if args.cited_order:
        mapping = cited_order_map(args.dir, 'assign-display-numbers')
        current = saved if saved is not None else registration_order_map(sources)
        conflicts = map_conflicts(current, mapping)
        if conflicts and not args.force:
            where = (display_map_path(args.dir) if saved is not None
                     else 'registration order (no display_numbers.json saved; '
                          'link falls back to it)')
            print(json.dumps({
                'error': 'cited-order numbering would change what existing [N] '
                         f'markers mean under the current numbering, {where}. '
                         'A report written with the current numbers would then '
                         'be read through the wrong map by link and '
                         'renumber-report. Run "renumber-report --dir <run>" to '
                         'renumber the report and save the cited-order map '
                         'together, or pass --force if no report uses the '
                         'current numbering',
                'conflicts': conflicts,
            }), file=sys.stderr)
            sys.exit(1)
    else:
        mapping = extend_display_map(saved or {}, sources)

    save_display_map(args.dir, mapping)
    print(json.dumps(mapping, indent=2))


# The (YYYY) or (n.d.) group that ends an authored entry's author
# segment (E3-R7): only an old line carrying this group holds a keepable
# author, year, title, publisher or URL.
_PRIOR_YEAR_RE = re.compile(r'\((\d{4}|n\.d\.)\)')

# The locators a prior entry's last token can carry to count as its URL:
# any scheme followed by '://' (https, file, ftp, s3, ...), and the bare
# doi:/arxiv: forms.
_PRIOR_URL_RE = re.compile(r'^(?:[A-Za-z][A-Za-z0-9+.\-]*://|doi:|arxiv:)')

# A quoted title's closing quote: followed by the '.' the export form
# writes after it, or by the end of the entry.
_PRIOR_CLOSE_QUOTE_RE = re.compile(r'"(?=\.|\s*$)')


def _locator_key(locator: str) -> str:
    """Compare form of a locator: canonical, then scheme- and
    'www.'-insensitive, so http/https or www spellings of one page match."""
    key = canonicalize_locator(locator.strip())
    return re.sub(r'^(?:https?://)?(?:www\.)?', '', key)


_CMP_DOI_RE = re.compile(
    r'^(?:(?:https?://)?(?:www\.)?(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/.+)$',
    re.IGNORECASE)
_CMP_ARXIV_ID = r'(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[a-z]{2})?/\d{7})'
_CMP_ARXIV_ID_RE = re.compile(r'^arxiv:' + _CMP_ARXIV_ID + r'(?:v\d+)?$',
                              re.IGNORECASE)
_CMP_ARXIV_PATH_RE = re.compile(r'^/(?:abs|pdf)/(.+?)(?:v\d+)?(?:\.pdf)?/?$',
                                re.IGNORECASE)
_CMP_DEFAULT_PORTS = {'http': 80, 'https': 443}


def _identity_key(locator: str) -> str:
    """Compare form that names the work, not its spelling, used only to
    decide whether a report's entry and a registry row name the same
    source (never to register or number one; canonicalize_locator and
    source ids are untouched). Beyond _locator_key it treats these as
    one source: DOI letter case and a percent-encoded DOI or path
    (``%C3%A9`` and ``é``, ``%7E`` and ``~``, any hex case), the
    ``doi:``, ``doi.org`` and ``dx.doi.org`` forms, an arXiv abstract,
    PDF and versioned address (``abs/ID``, ``pdf/IDvN.pdf``, ``arxiv:ID``,
    any arxiv.org host), and a default port. Addresses that differ in
    host, path or query value stay different sources."""
    text = locator.strip()
    m = _CMP_DOI_RE.match(text)
    if m:
        return 'doi:' + unquote(m.group(1)).rstrip('.').lower()
    m = _CMP_ARXIV_ID_RE.match(text)
    if m:
        return 'arxiv:' + m.group(1).lower()
    if '://' not in text:
        text = 'https://' + text
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or '').lower()
    if scheme in ('http', 'https'):
        if host.startswith('www.'):
            host = host[4:]
        if host.endswith('arxiv.org'):
            m = _CMP_ARXIV_PATH_RE.match(unquote(parsed.path))
            if m:
                return 'arxiv:' + m.group(1).lower()
        try:
            port = parsed.port
        except ValueError:
            port = None
        if port and port != _CMP_DEFAULT_PORTS[scheme]:
            host = f'{host}:{port}'
        prefix = host
    else:
        prefix = f'{scheme}://{host}'
    path = unquote(parsed.path).rstrip('/')
    pairs = sorted(unquote(part) for part in parsed.query.split('&')
                   if part and part.split('=', 1)[0].lower()
                   not in TRACKING_PARAMS)
    query = '?' + '&'.join(pairs) if pairs else ''
    return f'{prefix}{path}{query}'


def _locator_keys(locator: str) -> set:
    """Every compare form of one locator: the existing key and the
    identity key. Two locators name one source when any key is shared."""
    return {_locator_key(locator), _identity_key(locator)}


def _row_locator_keys(src: dict) -> set:
    """Compare forms of a registry row's locators (canonical first, then
    raw). Empty when the row carries no locator."""
    keys: set = set()
    for v in (src.get('canonical_locator'), src.get('raw_url')):
        if isinstance(v, str) and v.strip():
            keys |= _locator_keys(v)
    return keys


# Sentence punctuation a hand-written entry may leave on its URL when the
# line ends like prose ('... https://example.org/x.') or wraps the URL
# in parentheses ('(https://example.org/x).'): the comparison tries the
# URL without it as well, so such an entry still names its own source.
_URL_TRAILING_PUNCT = '.,;)'


def _prior_url_keys(prior_url: str) -> set:
    """Compare forms of an old entry's URL: as written, and without
    sentence punctuation at its end."""
    keys = _locator_keys(prior_url)
    trimmed = prior_url.rstrip(_URL_TRAILING_PUNCT)
    if trimmed:
        keys |= _locator_keys(trimmed)
    return keys


def _prior_names_other_source(prior: dict, src: dict) -> bool:
    """True only when the old entry's URL and the registry row's locator
    are both known and differ: the report's entry at that number names
    another source than the records give it. An old entry without a URL,
    or a row without a locator, cannot be told apart, so it is False."""
    prior_url = (prior.get('url') or '').strip()
    if not prior_url:
        return False
    row_keys = _row_locator_keys(src)
    if not row_keys:
        return False
    return _prior_url_keys(prior_url).isdisjoint(row_keys)


def _prior_describes_row(prior: dict, src: dict) -> bool:
    """True unless the old entry's URL names a different source than the
    registry row (E3-R7 mismatch guard). The old entry is found through
    the old display number; when that number was reused, or the authored
    list was out of step with the map, its author would otherwise be
    pasted onto another source. An old entry without a URL, or a row
    without a locator, cannot be told apart and is trusted. A False
    answer is also the mismatch renumber-report refuses on
    (_prior_names_other_source)."""
    return not _prior_names_other_source(prior, src)


def _parse_prior_entry(text: str) -> dict:
    """Parse an authored bibliography entry — the text after its ``[N]``
    marker — into the field texts renumber-report keeps when the source's
    registry row lacks them (E3-R7).

    Only the export/review form parses: an optional author segment, then
    a ``(YYYY)`` or ``(n.d.)`` group, then the title (``"…"`` quoted in
    the export form, bare in the review form), an optional publisher
    segment and an optional URL. The URL is the last token when it
    starts with any ``scheme://`` (``https``, ``file``, ``ftp``, ...) or
    with ``doi:``/``arxiv:``; a local file's ``file://`` path is read
    here like any web URL, never left in the publisher segment. A line
    without the year group — ``[1]
    First. https://…`` or ``[1] GitHub. Joplin repo metrics, retrieved
    2026-10-06. https://…`` — carries no author E3-R7 recognises, so it
    parses to nothing and renumber takes every field from the row. Every
    value is '' when absent; the caller uses it row-wins, never-lose.
    """
    prior = {'author': '', 'year': '', 'title': '', 'publisher': '', 'url': ''}
    # A forum entry has no year group; its title and permalink are still
    # read, so the numbering mismatch guard covers it.
    if is_forum_entry(text):
        stripped = text.strip()
        prior['title'] = stripped[1:stripped.find('"', 1)]
        prior['url'] = stripped.split()[-1]
        return prior
    m = _PRIOR_YEAR_RE.search(text)
    if m is None:
        return prior
    prior['author'] = text[:m.start()].strip()
    if m.group(1) != 'n.d.':
        prior['year'] = m.group(1)
    rest = text[m.end():].lstrip()
    if rest.startswith('.'):
        rest = rest[1:].lstrip()
    if rest.startswith('"'):
        # The closing quote is the first one the export form's '".'
        # delimiter follows (or that ends the line), so a title with
        # inner quotes ('"A "nested" quote".') stays whole; otherwise
        # the first later quote closes it.
        close = _PRIOR_CLOSE_QUOTE_RE.search(rest, 1)
        end = close.start() if close else rest.find('"', 1)
        if end != -1:
            prior['title'] = rest[1:end].strip().rstrip('.')
            rest = rest[end + 1:].strip()
            if rest.startswith('.'):
                rest = rest[1:].lstrip()
        else:
            # An unclosed quote is not a quoted title; drop the stray
            # opening quote so the remainder parses as the unquoted form
            # instead of leaking the quote into the title.
            rest = rest[1:].lstrip()
    tokens = rest.split()
    if tokens and _PRIOR_URL_RE.match(tokens[-1]):
        prior['url'] = tokens[-1]
        tokens = tokens[:-1]
    middle = ' '.join(tokens).strip()
    if middle.endswith('.'):
        middle = middle[:-1].rstrip()
    # After a quoted title the remainder is the publisher slot (the
    # segment build_render_model.py already reads as the publisher);
    # without quotes the remainder is the title itself.
    if prior['title']:
        prior['publisher'] = middle
    else:
        prior['title'] = middle
    return prior


def _format_bib_entry(number: int, src: dict, prior: "dict | None" = None, *,
                      corroborated: bool = False) -> str:
    """One bibliography entry: [N] Author (Year). "Title". Publisher. URL

    No markdown link (the renderer must read the title from the quoted
    segment), and no double period: the author segment keeps its own
    punctuation, the title drops a trailing period, and the URL is bare.
    A registered publisher (3.4) renders after the title, stripped.

    Each field is row-wins, never-lose (E3-R7): the registry row's value
    renders when the row has one, and ``prior`` — the field texts of the
    report's existing entry for this source, found through the old
    display number — fills the fields the row lacks, so renumbering
    never drops authorship (or a year, title, publisher or URL) the
    reader could see before. A truthy ``authors`` that is neither a list
    nor a string renders no author instead of raising; a string is one
    author, rendered whole.

    A forum source has its own entry form (forum_sources.forum_entry):
    no author, and after the date the label, unless ``corroborated``, and
    the provenance line.
    """
    if is_forum_source(src):
        return forum_entry(number, src, corroborated)
    keep = prior or {}
    authors = src.get('authors')
    author_str = ''
    if authors and isinstance(authors, (list, str)):
        # A string author is one name, the whole string ('Wikipedia'),
        # not a list of characters (OB 3.11 reverses the per-character
        # render 3.4/3.5 pinned: 'W et al.' was a bug, whatever stored
        # the string shape).
        if isinstance(authors, str):
            names = [authors.strip()] if authors.strip() else []
        else:
            names = [str(a).strip() for a in authors if str(a).strip()]
        if len(names) == 1:
            author_str = names[0]
        elif len(names) == 2:
            author_str = f'{names[0]} & {names[1]}'
        elif names:
            author_str = f'{names[0]} et al.'
    if not author_str:
        author_str = (keep.get('author') or '').strip()
    year = src.get('year')
    if not year:
        year = (keep.get('year') or '').strip()
    year_str = f'({year})' if year else '(n.d.)'
    title = (src.get('title') or '').strip().rstrip('.')
    if not title:
        title = (keep.get('title') or '').strip().rstrip('.')
    if not title:
        title = 'Untitled'
    url = (src.get('raw_url') or '').strip()
    if not url:
        url = (keep.get('url') or '').strip()
    publisher = (src.get('publisher') or '').strip().rstrip('.')
    if not publisher:
        publisher = (keep.get('publisher') or '').strip().rstrip('.')
    head = f'[{number}] '
    if author_str:
        head += f'{author_str} '
    line = f'{head}{year_str}. "{title}".'
    if publisher:
        line += f' {publisher}.'
    if url:
        line += f' {url}'
    return line.rstrip()


def cmd_export_bibliography(args: argparse.Namespace) -> None:
    """Generate bibliography from sources.jsonl, numbered by the run's
    display-number map when one has been saved (registration order
    otherwise). A cited-order map exports exactly the cited sources.
    The markdown style starts with the standard '## Sources' heading
    (bibliography.py's STANDARD_HEADING). The sources are read with
    source_id required: a row without one (absent, null, empty or not a
    string) is one JSON error line naming the file and its line, exit 1
    -- the row could never be numbered, and indexing it crashed with a
    KeyError. A saved display_numbers.json that cannot be read -- not
    valid JSON, unreadable, or not a JSON object -- is the same one JSON
    error line and exit 1 (its repair names assign-display-numbers),
    nothing written."""
    sources_path = os.path.join(args.dir, 'sources.jsonl')
    sources = read_jsonl_guarded(sources_path, 'export-bibliography',
                                 require=('source_id',))

    # Deduplicate by source_id, preserve order
    seen = set()
    unique = []
    for src in sources:
        if src['source_id'] not in seen:
            seen.add(src['source_id'])
            unique.append(src)

    saved_map = load_display_map(args.dir)
    if saved_map is not None:
        unique = [s for s in unique if s.get('source_id') in saved_map]
        unique.sort(key=lambda s: saved_map[s['source_id']])
        numbering = {s['source_id']: saved_map[s['source_id']] for s in unique}
    else:
        numbering = registration_order_map(sources)

    style = args.style

    if style == 'markdown':
        corroborated = corroborated_source_ids(read_leads(args.dir)[0], args.dir)
        records = read_thread_records(args.dir)
        lines = [STANDARD_HEADING, '']
        for src in unique:
            lines.append(_format_bib_entry(
                numbering[src['source_id']], completed_row(src, records),
                corroborated=src['source_id'] in corroborated))
        print('\n'.join(lines))

    elif style == 'json':
        out = []
        for src in unique:
            out.append({
                'display_number': numbering[src['source_id']],
                'source_id': src['source_id'],
                'canonical_locator': src['canonical_locator'],
                'title': src.get('title', ''),
                'authors': src.get('authors'),
                'year': src.get('year'),
                'raw_url': src.get('raw_url', ''),
            })
        print(json.dumps(out, indent=2, ensure_ascii=False))

    else:
        print(f'Unknown style: {style}', file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# renumber-report
# ---------------------------------------------------------------------------

def _rewrite_markers(text: str, old_num_to_sid: dict, new_map: dict) -> tuple[str, list[int], int, set]:
    """Rewrite every citation marker in ``text`` through the old map to the
    new numbers. Markers inside fenced code or code spans are left alone.
    Returns (new_text, stale_numbers, rewritten_count, source_ids_cited)."""
    masked = mask_code(text)
    out = []
    last = 0
    stale: list[int] = []
    cited: set = set()
    count = 0
    for m in CITATION_RE.finditer(masked):
        nums = [int(x.strip()) for x in m.group(1).split(',')]
        new_nums = []
        ok = True
        for n in nums:
            sid = old_num_to_sid.get(n)
            if sid is not None:
                cited.add(sid)
            if sid is None or sid not in new_map:
                ok = False
                stale.append(n)
                break
            new_nums.append(new_map[sid])
        if not ok:
            continue
        out.append(text[last:m.start()])
        out.append('[' + ', '.join(str(n) for n in new_nums) + ']')
        last = m.end()
        count += 1
    out.append(text[last:])
    return ''.join(out), stale, count, cited


def _source_label(src: dict) -> str:
    """'<title> (<locator>)' as an error line names a source."""
    url = (src.get('raw_url') or src.get('canonical_locator') or '').strip()
    title = (src.get('title') or '').strip() or '(untitled)'
    return f'{title} ({url})' if url else title


def _mismatch_detail(old_num: int, prior: dict, row: dict,
                     sources: "list[dict]",
                     old_map: dict) -> "tuple[str, dict]":
    """One bibliography/map mismatch: the clause the error line makes of
    it, and the structured record beside it. The report's side is the
    locator its entry carries. When a registered source has that
    locator, the clause names that source and the number the map gives
    it; otherwise the report's entry names no registered source."""
    report_url = (prior.get('url') or '').strip()
    keys = _prior_url_keys(report_url)
    named = next((s for s in sources
                  if not keys.isdisjoint(_row_locator_keys(s))), None)
    if named is None:
        report_side = (f'[{old_num}] the report lists no registered source '
                       f'({report_url})')
    else:
        named_num = old_map.get(named.get('source_id'))
        numbered = (f', which the map numbers [{named_num}]'
                    if named_num is not None
                    else ', which the map does not number')
        report_side = (f'[{old_num}] the report lists '
                       f'{_source_label(named)}{numbered}')
    record = {
        'number': old_num,
        'report_url': report_url,
        'report_source_id': named.get('source_id') if named else None,
        'record_source_id': row.get('source_id'),
        'record_title': (row.get('title') or '').strip(),
        'record_url': (row.get('raw_url')
                       or row.get('canonical_locator') or '').strip(),
    }
    clause = (f'{report_side}, and the map gives [{old_num}] to '
              f'{_source_label(row)}')
    return clause, record


def _mismatch_error(details: "list[str]") -> str:
    """The one error line a bibliography out of step with the map gets."""
    return (
        'the report\'s bibliography disagrees with the saved display-number '
        'map: ' + '; '.join(details) + '. '
        'The report\'s [N] markers were written against a numbering '
        'display_numbers.json does not share (a list ordered differently '
        'from the map, or a number guessed for a source registered late), '
        'so renumbering would write the wrong source under that number; '
        'nothing was written. Make the report and the map agree, then '
        're-run the chain from step 1: either cite each source under the '
        'number the map gives it and delete the hand-written entry '
        '(renumber-report writes the bibliography), or, when the report\'s '
        'own numbering is the intended one, correct display_numbers.json '
        '-- its keys are the sources\' ids in sources.jsonl -- so each [N] '
        'names the source the report\'s entry [N] names, then '
        're-run extract and link'
    )


def cmd_renumber_report(args: argparse.Namespace) -> None:
    """Renumber the report's citations in cited order.

    Builds the cited-only, first-citation-order map from claims.jsonl
    (latest extraction), saves it as the run's display_numbers.json, and
    rewrites the report: every body [N] marker goes through
    old-number -> source_id -> new-number, and the bibliography section
    is regenerated from the new map. A bibliography that does not match
    the body's markers is a defect, so both are rewritten together.
    Regeneration never drops text the reader could see: a registry row
    with no author (or no year, title, publisher or URL) keeps that
    field from the report's existing entry, found through the old
    display number; a row that has the field still wins (E3-R7).

    The report's own heading is kept as written: an existing '## Sources'
    or legacy '## Bibliography' heading stays, and a report with no
    bibliography gains one '## Sources' section (STANDARD_HEADING). A
    misnamed heading ('## References', '## Works Cited', ...) is refused
    with one {"error": ...} line carrying the shared rename message —
    exit 1, nothing written — because appending beside it would leave
    the report with two source lists. A report that already has two
    accepted headings (two source lists) is refused the same way. A
    saved display_numbers.json that cannot be read -- not valid JSON,
    unreadable, or not a JSON object -- is refused before anything is
    written too: the report's markers are mapped through it, so a
    damaged map is one JSON error line and exit 1.

    A bibliography out of step with that map is refused the same way.
    The report's existing entry at a cited source's old number is read
    through _parse_prior_entry; when its URL names another source than
    the registry row the map gives that number, the report and the
    records disagree about what [N] means (a list ordered differently
    from the map, or a number guessed for a source registered late) and
    renumbering would write the wrong source under it. One JSON error
    line then names every such number, the source the report lists and
    the source the records give, and the repair; exit 1 before the
    report or the map is written. A bibliography this command wrote
    never trips it: each entry carries the row's own locator. Any
    scheme:// locator is read as an entry's URL, file:// included.
    Two spellings of one address are one source (_identity_key: http and
    https, www., a trailing slash, tracking parameters, a fragment, the
    default port, percent-encoding, DOI letter case and the doi:/doi.org
    forms, arXiv abstract/PDF/versioned addresses); addresses that
    cannot be known to be one page (a redirect, a short link, an
    archived copy) are different, and stop with the error above.
    """
    run_dir = args.dir
    report_path = args.report or os.path.join(run_dir, 'report.md')
    if not os.path.exists(report_path):
        print(json.dumps({'error': f'Report not found: {report_path}'}), file=sys.stderr)
        sys.exit(1)

    # The OLD map is the one the report's current markers were written
    # with. Without it the old numbers are unknowable.
    old_map = load_display_map(run_dir)
    if old_map is None:
        print(json.dumps({
            'error': f'{display_map_path(run_dir)} not found — the report\'s '
                     'current numbers cannot be mapped back to sources. Run '
                     '"assign-display-numbers --dir <run>" first',
        }), file=sys.stderr)
        sys.exit(1)
    old_num_to_sid = {int(num): sid for sid, num in old_map.items()}

    new_map = cited_order_map(run_dir, 'renumber-report')  # exits 1 on bad claims data

    sources_path = os.path.join(run_dir, 'sources.jsonl')
    sources = read_jsonl_guarded(sources_path, 'renumber-report')
    by_sid = {}
    for src in sources:
        by_sid.setdefault(src.get('source_id'), src)

    with open(report_path) as f:
        text = f.read()

    # A misnamed bibliography heading means split_bibliography below sees
    # no bibliography, so the appended '## Sources' section would sit
    # beside the misnamed one — two source lists. Refuse instead; every
    # write happens after this point.
    bad_heading = misnamed_heading(text)
    if bad_heading is not None:
        print(json.dumps({'error': rename_message(bad_heading)}),
              file=sys.stderr)
        sys.exit(1)
    # Two accepted headings ('## Sources' and '## Bibliography', or one
    # twice) are two source lists already: only the first is regenerated,
    # so the second would survive as a stale copy. Refuse rather than
    # delete authored text; the author keeps one and re-runs.
    bib_headings = [m.group(0).rstrip()
                    for m in BIB_HEADING_RE.finditer(mask_code(text))]
    if len(bib_headings) > 1:
        print(json.dumps({
            'error': 'the report has ' + str(len(bib_headings)) + ' source '
                     'lists, under ' + ', '.join(f'"{h}"' for h in bib_headings)
                     + '; keep one, headed "## Sources", delete the others, '
                     'then re-run renumber-report',
        }), file=sys.stderr)
        sys.exit(1)

    before, section = split_bibliography(text)
    if section is None:
        # No bibliography yet: everything is body; one is appended below.
        heading_line = STANDARD_HEADING
        body = text
        tail = ''
    else:
        heading_start = len(before)
        heading_line_end = text.find('\n', heading_start)
        if heading_line_end == -1:
            heading_line_end = len(text)
        heading_line = text[heading_start:heading_line_end].rstrip('\r')
        after = reader_facing_text(text)
        tail = after[len(before):]
        body = text[:heading_start]

    body_new, stale_body, n_body, cited_body = _rewrite_markers(body, old_num_to_sid, new_map)
    tail_new, stale_tail, n_tail, cited_tail = _rewrite_markers(tail, old_num_to_sid, new_map)
    stale = sorted(set(stale_body + stale_tail))
    if stale:
        print(json.dumps({
            'error': 'report cites number(s) with no source in the current '
                     'display map and cited set — re-run extract_claims.py '
                     'extract and verify_claim_support.py link, then renumber. '
                     'If they are current, the marker sits where extract does '
                     'not read claims (text before the first ## heading): '
                     'move the citation into a section',
            'stale_markers': [f'[{n}]' for n in stale],
        }), file=sys.stderr)
        sys.exit(1)
    # Every source the claims cite must be cited by the report's markers
    # read through the saved map. If not, claims.jsonl is stale (the
    # report changed after the last extract/link) or link resolved the
    # markers through a different map than the one saved now — either
    # way the new numbering would be built from the wrong citations.
    not_in_report = [sid for sid in new_map if sid not in (cited_body | cited_tail)]
    if not_in_report:
        print(json.dumps({
            'error': 'claims.jsonl cites source(s) that the report\'s markers '
                     'do not cite through the saved display map — the report '
                     'changed after the last extract/link, or the map changed '
                     'after link. Re-run extract_claims.py extract and '
                     'verify_claim_support.py link, then renumber',
            'source_ids': not_in_report,
        }), file=sys.stderr)
        sys.exit(1)

    # E3-R7: a registry row that lacks an author (or a year, title,
    # publisher or URL) must not drop the text the report's existing
    # entry already showed. Each old entry is found through the OLD
    # display number — the map the report's current markers were written
    # with — and only the (YYYY)/(n.d.) form parses (_parse_prior_entry);
    # other line shapes keep nothing, so 3.3's pinned outputs stand.
    prior_by_sid = {}
    # An old entry whose URL names another source than the row the map
    # gives that number: the report and the records disagree about what
    # [N] means. Recorded for every cited source, refused below before
    # any write; nothing is lent from such an entry either.
    details: "list[str]" = []
    mismatches: "list[dict]" = []
    if section is not None:
        old_entries: dict[int, str] = {}
        for num, rest in parse_entries(section):
            old_entries.setdefault(num, rest)
        found = []
        for sid in new_map:
            old_num = old_map.get(sid)
            if old_num is not None and old_num in old_entries:
                found.append((old_num, sid))
        # Bibliography order, so the error reads top to bottom.
        for old_num, sid in sorted(found):
            prior = _parse_prior_entry(old_entries[old_num])
            if _prior_describes_row(prior, by_sid[sid]):
                prior_by_sid[sid] = prior
            else:
                detail, record = _mismatch_detail(
                    old_num, prior, by_sid[sid], sources, old_map)
                details.append(detail)
                mismatches.append(record)
    if mismatches:
        print(json.dumps({
            'error': _mismatch_error(details),
            'mismatches': mismatches,
        }), file=sys.stderr)
        sys.exit(1)

    # the run's lead records, never the report's prose, decide the label
    corroborated = corroborated_source_ids(read_leads(run_dir)[0], run_dir)
    records = read_thread_records(run_dir)
    entries = [_format_bib_entry(new_map[sid], completed_row(by_sid[sid], records),
                                 prior_by_sid.get(sid),
                                 corroborated=sid in corroborated)
               for sid in new_map]
    if section is None:
        new_text = body_new.rstrip('\n') + '\n\n' + heading_line + '\n\n' + '\n'.join(entries) + '\n'
    else:
        new_text = body_new + heading_line + '\n\n' + '\n'.join(entries) + '\n'
        if tail_new:
            if not tail_new.startswith('\n'):
                new_text += '\n'
            new_text += tail_new
        if not new_text.endswith('\n'):
            new_text += '\n'

    with open(report_path, 'w') as f:
        f.write(new_text)

    save_display_map(run_dir, new_map)
    print(json.dumps({
        'status': 'ok',
        'report': os.path.abspath(report_path),
        'cited_sources': len(new_map),
        'markers_rewritten': n_body + n_tail,
        'display_numbers': new_map,
    }, indent=2))


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog='citation_manager',
        description='Stable source identity and run manifest management '
                    'for unjangled-research',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'Exit codes:\n'
            '  0  success\n'
            '  1  input error (each subcommand names its own cases; the\n'
            '     JSON-speaking subcommands report it as one {"error": ...}\n'
            '     JSON line on stderr)\n'
            '  2  command-line usage error (argparse convention)'
        ),
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # init-run
    p_init = sub.add_parser(
        'init-run',
        help='Create run manifest and empty artifact files',
        epilog='Exit codes: 0 run created; 1 run_manifest.json already '
               'exists in --out-dir and --force was not given, the manifest '
               'path is a directory, a --contested-facet/--facet value is '
               'empty, or an intake-flag error (nothing is written); '
               '2 command-line usage errors (argparse convention).')
    p_init.add_argument('--out-dir', required=True, help='Output directory for the research run')
    p_init.add_argument('--query', default='', help='Original research question')
    p_init.add_argument('--mode', default='standard', choices=['quick', 'standard', 'deep', 'ultradeep'])
    p_init.add_argument('--search-provider', default=None,
                        help='Search provider this run actually uses '
                             '(search-cli when "command -v search" finds it, '
                             'otherwise the harness\'s built-in web search, '
                             'e.g. harness-web-search); written to '
                             'provider_config.primary, null when omitted')
    p_init.add_argument('--contested-facet', '--facet', action='append',
                        default=None, metavar='TEXT',
                        help='A facet of the topic the scope phase found '
                             'actively disputed; repeat the flag for each '
                             'facet (one facet per flag; --facet is the '
                             'short spelling, matching '
                             'set-contested-facets). Written to '
                             'contested_facets in the manifest; null '
                             '(not recorded yet) when the flag is omitted')
    p_init.add_argument('--force', action='store_true',
                        help='Overwrite an existing run_manifest.json in '
                             '--out-dir (the artifact JSONL files are only '
                             'ever created, never truncated)')
    p_init.add_argument('--outputs', default=None,
                        help='Comma-separated deliverables chosen at intake '
                             f'({", ".join(INTAKE_OUTPUTS)}); passing this records '
                             'the intake object in the manifest')
    p_init.add_argument('--format', default=None, choices=INTAKE_FORMATS,
                        help='Research format chosen at intake; required with '
                             '--outputs, and also written as the top-level '
                             'manifest format')
    p_init.add_argument('--theme', default='neutral',
                        help='Theme chosen at intake (default: neutral)')
    p_init.add_argument('--contested-posture', default='describe', choices=INTAKE_POSTURES,
                        help='Contested-topics posture chosen at intake (default: describe)')
    p_init.add_argument('--audience', default=None, help='Audience named at intake (optional)')
    p_init.add_argument('--time-window', default=None, help='Time window named at intake (optional)')
    p_init.add_argument('--answered-by', default=None, choices=INTAKE_ANSWERED_BY,
                        help='Who answered the intake (user, orchestrator, or '
                             'request); required with --outputs')
    p_init.add_argument('--defaults-accepted', action='store_true',
                        help='The operator accepted the recommended defaults')

    # set-contested-facets
    p_set = sub.add_parser(
        'set-contested-facets',
        help='Record contested facets on an existing run manifest',
        epilog='Exit codes: 0 recorded; 1 run_manifest.json missing in '
               '--dir, unreadable or corrupt (a top level that is not an '
               'object included), neither or both of --facet and '
               '--none given, or an empty --facet value (nothing is '
               'written); 2 command-line usage '
               'errors (argparse convention).')
    p_set.add_argument('--dir', required=True,
                       help='Run directory holding run_manifest.json')
    p_set.add_argument('--facet', action='append', default=None,
                       metavar='TEXT',
                       help='A facet of the topic the scope phase found '
                            'actively disputed; repeat the flag for each '
                            'facet (one facet per flag), in order. Written '
                            'to contested_facets, replacing any earlier '
                            'answer')
    p_set.add_argument('--none', action='store_true',
                       help='Record the answer "none" — no live '
                            'disagreement found (writes [])')

    # register-source
    p_reg = sub.add_parser(
        'register-source', help='Register a source and return its stable ID',
        epilog='Exit codes: 0 registered (or duplicate; a source registered '
               'with neither authors nor a publisher also carries a '
               '"warning" key in its stdout JSON saying its bibliography '
               'entry will show only the title — the source is still '
               'registered); 1 --json is not valid JSON, not an object or '
               'not UTF-8 text, raw_url is missing or not a string, '
               'canonical_locator or publisher is not a string, --dir is '
               'not a usable run directory, or sources.jsonl is malformed '
               'or unreadable — each reported as one {"error": ...} JSON '
               'line on stderr; 2 command-line usage errors '
               '(argparse convention).')
    p_reg.add_argument('--json', required=True, help='JSON object with at least raw_url and title')
    p_reg.add_argument('--dir', required=True, help='Run directory containing sources.jsonl')

    # set-title
    p_title = sub.add_parser(
        'set-title', help='Correct the title of a registered source',
        epilog='Exit codes: 0 title updated; 1 --title is empty or not '
               'UTF-8, the source_id is not registered, --dir is not a '
               'usable run directory, or sources.jsonl is malformed, '
               'unreadable or not writable — each reported as one '
               '{"error": ...} JSON line '
               'on stderr with nothing written; 2 command-line usage errors '
               '(argparse convention).')
    p_title.add_argument('--source-id', required=True,
                         help='The id register-source printed')
    p_title.add_argument('--title', required=True, help='The correct title')
    p_title.add_argument('--dir', required=True, help='Run directory containing sources.jsonl')

    # assign-display-numbers
    p_num = sub.add_parser(
        'assign-display-numbers', help='Map stable source IDs to display numbers',
        epilog='Exit codes: 0 map printed and saved; 1 a store line that is '
               'not valid JSON or not a JSON object, a display_numbers.json '
               'that is not valid JSON, cannot be read or is not a JSON '
               'object (nothing is written: the saved numbers cannot be '
               'kept, so the command refuses rather than number afresh over '
               'it), or the --cited-order guards (no extraction rows, '
               'unregistered cited ids, a numbering conflict) -- each one '
               '{"error": ...} JSON line on stderr; 2 command-line usage '
               'errors (argparse convention).')
    p_num.add_argument('--dir', required=True, help='Run directory containing sources.jsonl')
    p_num.add_argument('--cited-order', action='store_true',
                       help='Number only the cited sources, in first-citation order '
                            'read from cited_source_ids in claims.jsonl (latest '
                            'extraction, document order). Refuses to change '
                            'the numbers an existing report uses; '
                            'renumber-report does that')
    p_num.add_argument('--force', action='store_true',
                       help='With --cited-order: replace the current numbering '
                            'even though it changes existing numbers (only '
                            'when no report uses them)')

    # export-bibliography
    p_bib = sub.add_parser(
        'export-bibliography', help='Generate bibliography from sources',
        epilog='Exit codes: 0 bibliography printed; 1 a store line that is '
               'not valid JSON or not a JSON object, a source row with no '
               'source_id, or a display_numbers.json that is not valid '
               'JSON, cannot be read or is not a JSON object -- each one '
               '{"error": ...} JSON line on stderr, nothing written; 2 '
               'command-line usage errors (argparse convention).')
    p_bib.add_argument('--dir', required=True, help='Run directory containing sources.jsonl')
    p_bib.add_argument('--style', default='markdown', choices=['markdown', 'json'])

    # renumber-report
    p_ren = sub.add_parser('renumber-report',
                           help='Renumber the report\'s citations in cited order '
                                '(rewrites [N] markers and the bibliography)',
                           epilog='Exit codes: 0 report renumbered; 1 the report '
                                   'was not found, no display_numbers.json is '
                                   'saved, the saved display_numbers.json is '
                                   'not valid JSON, cannot be read or is not '
                                   'a JSON object, claims.jsonl holds no '
                                   'extraction rows or cites unregistered '
                                   'sources, the report\'s bibliography '
                                   'heading is misnamed (rename it as the '
                                   'error line says) or it has two source '
                                   'lists (keep one), the report\'s markers '
                                   'do not match claims.jsonl (re-run '
                                   'extract and link), or the report\'s '
                                   'bibliography names, at a number, a '
                                   'different source than the saved map gives '
                                   'that number (the error names each such '
                                   'number, the source the report lists, the '
                                   'source the records give and the repair) '
                                   '— each reported as one '
                                   '{"error": ...} JSON line on stderr with '
                                   'nothing written; 2 command-line usage '
                                   'errors (argparse convention).')
    p_ren.add_argument('--dir', required=True, help='Run directory (map and stores)')
    p_ren.add_argument('--report', default=None,
                       help='Path to the report (default: <dir>/report.md)')

    args = parser.parse_args()

    dispatch = {
        'init-run': cmd_init_run,
        'set-contested-facets': cmd_set_contested_facets,
        'register-source': cmd_register_source,
        'set-title': cmd_set_title,
        'assign-display-numbers': cmd_assign_display_numbers,
        'export-bibliography': cmd_export_bibliography,
        'renumber-report': cmd_renumber_report,
    }
    dispatch[args.command](args)


if __name__ == '__main__':
    main()
