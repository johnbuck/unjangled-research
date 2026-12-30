#!/usr/bin/env python3
"""
Evidence Store — append-only evidence persistence for unjangled-research.

CLI subcommands:
  init         Create empty evidence.jsonl in a run directory
  add          Append an evidence row, return evidence_id
              Rejects --json that is not valid JSON, not an object or
              not UTF-8 text,
              a missing or unknown evidence_type (valid values come
              from schemas/evidence.schema.json), required fields that
              are missing or not strings, a --dir that is not a usable
              run directory, and a source_id that is not
              registered in the run's sources.jsonl, with exit 1
  list         List evidence rows, optionally filtered by source_id
  export       Export evidence as JSON array
  remove       Delete rows by evidence_id and name each one removed; an
              id that matches no row is an error and nothing is removed

Every store read goes through the shared line-numbered reader (epic 6
story 3, E6-R3): a sources.jsonl or evidence.jsonl line that is not
valid JSON or not a JSON object is one {"error": ...} line on stderr
naming the file and its 1-based line number, exit 1, with nothing
written -- never a traceback.

Evidence identity:
  evidence_id = sha256(source_id + normalized_quote + locator)[:16]

State is append-only JSONL. A row is never edited after capture; remove
is the one command that takes a row out, so a badly cut quote can be
added again correctly.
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

# The shared JSONL store primitives and --json / --dir input guards
# (epic 2's sweep) live beside this script; the insert keeps -I runs
# working (verify_citations_v2.py's pattern).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from jsonl_helpers import (  # noqa: E402
    StoreLineError,
    append_jsonl,
    fail_json as _fail,
    json_type_name,
    parse_json_arg,
    read_jsonl_guarded,
    read_jsonl_objects,
    require_run_dir,
    rewrite_jsonl,
)


# ---------------------------------------------------------------------------
# Evidence ID computation
# ---------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r'\s+')


def normalize_quote(quote: str) -> str:
    """Normalize whitespace for stable hashing."""
    return _WHITESPACE_RE.sub(' ', quote.strip()).lower()


def compute_evidence_id(source_id: str, quote: str, locator: str | None) -> str:
    """sha256(source_id + normalized_quote + locator)[:16] hex."""
    payload = source_id + normalize_quote(quote) + (locator or '')
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


VALID_EVIDENCE_TYPES = (
    'direct_quote',
    'paraphrase',
    'data_point',
    'figure_reference',
    'methodology',
)


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def cmd_init(args: argparse.Namespace) -> None:
    """Create empty evidence.jsonl if it doesn't exist."""
    out_dir = os.path.abspath(args.dir)
    path = os.path.join(out_dir, 'evidence.jsonl')
    if not os.path.exists(path):
        os.makedirs(out_dir, exist_ok=True)
        open(path, 'w').close()
    print(json.dumps({'status': 'ok', 'path': path}))


def cmd_add(args: argparse.Namespace) -> None:
    """Append evidence row, print evidence_id."""
    data = parse_json_arg(
        args.json,
        '{"source_id": "<id>", "quote": "<captured text>", '
        '"evidence_type": "direct_quote"}',
    )
    source_id = data.get('source_id', '')
    quote = data.get('quote', '')
    if (source_id is None or source_id == '') or (quote is None or quote == ''):
        _fail('source_id and quote are required non-empty strings, e.g. '
              '{"source_id": "<id>", "quote": "<captured text>", '
              '"evidence_type": "direct_quote"}')
    for field, value in (('source_id', source_id), ('quote', quote)):
        if not isinstance(value, str):
            _fail(f'{field} must be a non-empty string; got a JSON '
                  f'{json_type_name(value)}')

    # No default: a missing type used to become 'direct_quote', and
    # verify_citations_v2 checks direct_quote rows verbatim against the page.
    evidence_type = data.get('evidence_type')
    if evidence_type is None:
        print(json.dumps({
            'error': (
                'evidence_type is required; '
                f"valid values: {', '.join(VALID_EVIDENCE_TYPES)}"
            ),
        }), file=sys.stderr)
        sys.exit(1)
    if not isinstance(evidence_type, str):
        # A non-string is a wrongly typed field, not an unknown value:
        # name its JSON type (OB 2.7 review's nit).
        _fail(f'evidence_type must be one of '
              f"{', '.join(VALID_EVIDENCE_TYPES)}; got a JSON "
              f'{json_type_name(evidence_type)}')
    if evidence_type not in VALID_EVIDENCE_TYPES:
        print(json.dumps({
            'error': (
                f"unknown evidence_type '{evidence_type}'; "
                f"valid values: {', '.join(VALID_EVIDENCE_TYPES)}"
            ),
        }), file=sys.stderr)
        sys.exit(1)

    locator = data.get('locator')
    if locator and not isinstance(locator, str):
        _fail(f'locator must be a string like "page 3", "section 2.1" or '
              f'a URL fragment when given; got a JSON '
              f'{json_type_name(locator)}')

    require_run_dir(args.dir)
    sources_path = os.path.join(args.dir, 'sources.jsonl')
    # One {"error": ...} line naming the fault and the repair, with no
    # Python exception wording (OB 2.7 review's nit: the old line leaked
    # "'list' object has no attribute 'get'"). A damaged line is named by
    # its 1-based line number and what is wrong with it; an unparsable
    # one is "not valid JSON Lines" without the parser's wording. A
    # missing sources.jsonl reads as empty, so the source_id check below
    # reports it as not registered.
    try:
        source_rows = read_jsonl_objects(sources_path)
    except FileNotFoundError:
        source_rows = []
    except OSError as exc:
        _fail(f'{sources_path} could not be read ({exc.strerror or exc}); '
              'fix the file or re-create the run, then run add again')
    except StoreLineError as exc:
        reason = exc.reason
        if reason.startswith('is not valid JSON Lines'):
            reason = 'is not valid JSON Lines'
        _fail(f'sources.jsonl is malformed (line {exc.line} {reason}), '
              'cannot check source_id; fix the file or re-create the run, '
              'then run add again')
    except ValueError:
        _fail('sources.jsonl is malformed, cannot check source_id; fix '
              'the file or re-create the run, then run add again')
    registered = {row.get('source_id') for row in source_rows}
    if source_id not in registered:
        print(json.dumps({
            'error': (
                f"source_id '{source_id}' is not registered in sources.jsonl; "
                'register it with citation_manager.py register-source first'
            ),
        }), file=sys.stderr)
        sys.exit(1)

    evidence_id = compute_evidence_id(source_id, quote, locator)
    evidence_path = os.path.join(args.dir, 'evidence.jsonl')

    # Check for duplicate (read_jsonl_guarded: one {"error": ...} line
    # for a store that cannot be read, parsed, or holds a non-object
    # row, instead of a traceback).
    existing = read_jsonl_guarded(evidence_path, 'add')
    for row in existing:
        if row.get('evidence_id') == evidence_id:
            print(json.dumps({
                'status': 'duplicate',
                'evidence_id': evidence_id,
            }))
            return

    row = {
        'evidence_id': evidence_id,
        'source_id': source_id,
        'retrieval_query': data.get('retrieval_query'),
        'locator': locator,
        'quote': quote,
        'evidence_type': evidence_type,
        'captured_at': datetime.now(timezone.utc).isoformat(),
    }
    append_jsonl(evidence_path, row)
    print(json.dumps({
        'status': 'added',
        'evidence_id': evidence_id,
        'source_id': source_id,
    }))


def cmd_list(args: argparse.Namespace) -> None:
    """List evidence rows, optionally filtered."""
    evidence_path = os.path.join(args.dir, 'evidence.jsonl')
    rows = read_jsonl_guarded(evidence_path, 'list')

    if args.source_id:
        rows = [r for r in rows if r.get('source_id') == args.source_id]

    # Deduplicate by evidence_id
    seen = set()
    unique = []
    for r in rows:
        eid = r.get('evidence_id')
        if eid not in seen:
            seen.add(eid)
            unique.append(r)

    print(json.dumps({
        'count': len(unique),
        'evidence': unique,
    }, indent=2, ensure_ascii=False))


def cmd_export(args: argparse.Namespace) -> None:
    """Export all evidence as JSON array."""
    evidence_path = os.path.join(args.dir, 'evidence.jsonl')
    rows = read_jsonl_guarded(evidence_path, 'export')

    # Deduplicate
    seen = set()
    unique = []
    for r in rows:
        eid = r.get('evidence_id')
        if eid not in seen:
            seen.add(eid)
            unique.append(r)

    print(json.dumps(unique, indent=2, ensure_ascii=False))


def cmd_remove(args: argparse.Namespace) -> None:
    """Delete the rows with the given evidence_ids and name them."""
    require_run_dir(args.dir)
    evidence_path = os.path.join(args.dir, 'evidence.jsonl')
    rows = read_jsonl_guarded(evidence_path, 'remove')
    wanted = set(args.id)
    removed = [r for r in rows if r.get('evidence_id') in wanted]
    unknown = wanted - {r.get('evidence_id') for r in removed}
    if unknown:
        _fail(f"no evidence row has the id {', '.join(sorted(unknown))}; "
              'nothing was removed (evidence_store.py list shows the ids)')
    try:
        rewrite_jsonl(
            evidence_path,
            lambda row: None if row.get('evidence_id') in wanted else row)
    except OSError as exc:
        _fail(f'{evidence_path} could not be written '
              f'({exc.strerror or exc}); nothing was removed — fix its '
              'permissions or free some space, then run remove again')
    print(json.dumps({
        'status': 'removed',
        'count': len(removed),
        'removed': [{key: r.get(key) for key in
                     ('evidence_id', 'source_id', 'evidence_type', 'quote')}
                    for r in removed],
    }, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog='evidence_store',
        description='Append-only evidence persistence for unjangled-research',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'Exit codes:\n'
            '  0  success (init, add, list, export, remove)\n'
            '  1  input error, reported as one {"error": ...} JSON\n'
            '     line on stderr: in add, --json not valid JSON, not an\n'
            '     object or not UTF-8 text, a required field missing or\n'
            '     not a string, an unknown evidence_type, a source_id not\n'
            '     registered in sources.jsonl, sources.jsonl or\n'
            '     evidence.jsonl malformed or unreadable, or --dir not a\n'
            '     usable run directory; in list, export and remove, an\n'
            '     evidence.jsonl line that is not valid JSON or not a\n'
            '     JSON object (its line number is named); in remove, an\n'
            '     --id that matches no row, or a failed write\n'
            '  2  command-line usage error (argparse convention)'
        ),
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # init
    p_init = sub.add_parser('init', help='Create empty evidence.jsonl')
    p_init.add_argument('--dir', required=True, help='Run directory')

    # add
    p_add = sub.add_parser(
        'add', help='Append evidence row',
        epilog='Exit codes: 0 added (or duplicate); 1 --json is not valid '
               'JSON, not an object or not UTF-8 text, source_id/quote missing or not '
               'strings, locator not a string, evidence_type missing or '
               'unknown, source_id not registered in sources.jsonl, '
               'sources.jsonl or evidence.jsonl malformed or unreadable '
               '(a damaged line\'s number is named), '
               'or --dir not a usable run directory — each reported as '
               'one {"error": ...} JSON line on stderr; 2 command-line '
               'usage errors (argparse convention).')
    p_add.add_argument('--json', required=True, help='JSON with source_id, quote, evidence_type (all required), locator, retrieval_query')
    p_add.add_argument('--dir', required=True, help='Run directory containing evidence.jsonl')

    # list
    p_list = sub.add_parser('list', help='List evidence rows')
    p_list.add_argument('--dir', required=True, help='Run directory')
    p_list.add_argument('--source-id', default=None, help='Filter by source_id')

    # export
    p_export = sub.add_parser('export', help='Export all evidence as JSON array')
    p_export.add_argument('--dir', required=True, help='Run directory')

    # remove
    p_remove = sub.add_parser(
        'remove', help='Delete evidence rows and name them',
        epilog='Exit codes: 0 removed; 1 an --id matches no row (nothing '
               'is removed), evidence.jsonl malformed, unreadable or not '
               'writable, or '
               '--dir not a usable run directory — each reported as one '
               '{"error": ...} JSON line on stderr; 2 command-line usage '
               'errors (argparse convention).')
    p_remove.add_argument('--dir', required=True, help='Run directory containing evidence.jsonl')
    p_remove.add_argument('--id', required=True, action='append',
                          help='evidence_id to remove; repeat for more than one')

    args = parser.parse_args()

    dispatch = {
        'init': cmd_init,
        'add': cmd_add,
        'list': cmd_list,
        'export': cmd_export,
        'remove': cmd_remove,
    }
    dispatch[args.command](args)


if __name__ == '__main__':
    main()
