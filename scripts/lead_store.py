#!/usr/bin/env python3
"""
Lead records for unjangled-research.

A forum source is a lead: a pointer to primary sources. After searching for
one, record what was found, one row per point:

    python3 scripts/lead_store.py add --dir RUN_DIR --json
      '{"source_id": "<forum source id>", "point": "<what the thread raised>",
        "searches": ["<query>"], "outcome": "found",
        "primary_source_ids": ["<source id>"]}'

outcome is "found" or "none_found". A "found" lead names at least one
registered source that is neither a forum page nor on Reddit; "none_found"
names none. searches may be left out. Rows go to RUN_DIR/leads.jsonl.
Recording the same point again answers "duplicate" and the new row becomes
the record.

A forum source is corroborated when it has at least one lead and every
lead's latest row is "found" with a primary source it names still
registered. The bibliography step, source_evaluator.py, the source floor
and trace_citation.py read these rows.

Exit codes: 0 recorded; 1 refused, with one {"error": ...} line on stderr
and nothing written; 2 usage.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:  # python -I / -P: script dir not on sys.path
    sys.path.insert(0, _HERE)
from evidence_store import normalize_quote  # noqa: E402
from forum_sources import (LEADS_FILE, can_corroborate, completed_row,  # noqa: E402
                           is_forum_source, is_never_fetched, read_thread_records,
                           without_archive_address)
from jsonl_helpers import append_jsonl, read_jsonl_guarded  # noqa: E402

OUTCOMES = ('found', 'none_found')


def refuse(message: str):
    print(json.dumps({'error': message}), file=sys.stderr)
    sys.exit(1)


def lead_id(source_id: str, point: str) -> str:
    """sha256(source_id + normalised point)[:16]: the same point is the same
    lead whatever its spacing or letter case."""
    payload = source_id + normalize_quote(point)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def strings(data: dict, key: str) -> list:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        refuse(f'{key} must be a list of strings')
    return value


def cmd_add(args: argparse.Namespace) -> None:
    try:
        data = json.loads(args.json)
    except ValueError as exc:
        refuse(f'--json is not valid JSON: {exc}')
    if not isinstance(data, dict):
        refuse('--json must be a JSON object')
    source_id, point, outcome = (data.get(k) for k in ('source_id', 'point', 'outcome'))
    if not isinstance(source_id, str) or not source_id:
        refuse('source_id is required: the forum source the lead comes from')
    if not isinstance(point, str) or not point.strip():
        refuse('point is required: what the thread raised')
    if outcome not in OUTCOMES:
        refuse('outcome must be "found" or "none_found"')
    searches = strings(data, 'searches')
    primaries = strings(data, 'primary_source_ids')

    sources = {row.get('source_id'): row for row in read_jsonl_guarded(
        os.path.join(args.dir, 'sources.jsonl'), 'add')}
    if source_id not in sources:
        refuse(f"source_id '{source_id}' is not registered in sources.jsonl")
    if not is_forum_source(completed_row(sources[source_id], read_thread_records(args.dir))):
        refuse(f"source_id '{source_id}' is not a Reddit forum source; only one has leads")

    if outcome == 'none_found' and primaries:
        refuse('a none_found lead names no primary_source_ids')
    if outcome == 'found' and not primaries:
        refuse('a found lead names at least one registered source in primary_source_ids')
    for primary in primaries:
        if primary not in sources:
            refuse(f"primary source '{primary}' is not registered in sources.jsonl; "
                   'register it with citation_manager.py register-source first')
        if is_never_fetched(sources[primary]):
            refuse(f"primary source '{primary}' is a Reddit page; a thread is not "
                   'corroborated by Reddit')
        if not can_corroborate(sources[primary]):
            refuse(f"primary source '{primary}' is a forum page; a lead is not "
                   'corroborated by another forum')
    # a search may be an archive request; the run keeps no archive address
    searches = [without_archive_address(s) for s in searches]

    path = os.path.join(args.dir, LEADS_FILE)
    recorded = read_jsonl_guarded(path, 'add')
    row = {
        'lead_id': lead_id(source_id, point),
        'source_id': source_id,
        'point': point.strip(),
        'searches': searches,
        'outcome': outcome,
        'primary_source_ids': primaries,
        'recorded_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    status = ('duplicate' if any(r.get('lead_id') == row['lead_id'] for r in recorded)
              else 'added')
    append_jsonl(path, row)
    print(json.dumps({'status': status, 'lead_id': row['lead_id'], 'source_id': source_id}))


def main() -> None:
    parser = argparse.ArgumentParser(
        prog='lead_store.py',
        description='Record the leads an unjangled-research run took from forum '
                    'sources, and what the search for a primary source found.',
        epilog='Exit codes: 0 recorded (or recorded again); 1 refused, with one '
               '{"error": ...} line on stderr; 2 usage.')
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser(
        'add', help='append one lead row to the run\'s leads.jsonl',
        description='Append one lead row. A "found" lead must name a registered '
                    'source that is not a forum page and not on Reddit.',
        epilog='Exit codes: 0 recorded; 1 refused; 2 usage.')
    add.add_argument('--json', required=True,
                     help='{"source_id", "point", "searches", "outcome": '
                          '"found"|"none_found", "primary_source_ids"}')
    add.add_argument('--dir', required=True, help='run folder')
    add.set_defaults(func=cmd_add)
    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
