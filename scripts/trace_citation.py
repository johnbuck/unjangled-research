#!/usr/bin/env python3
# unjangled-research v3.5: citation trace (the saved-sources walker).
# Locally authored. Stdlib only, Python 3.10+.
"""
trace_citation.py -- walk one report citation [N] end to end, reading
run-folder files only (no network, nothing written):

    [N] -> display_numbers.json -> the source row (title, URL,
           registered_at) -> every evidence row citing it (quote,
           evidence type, locator) -> the saved snapshot (path,
           fetched_at, content sha256) from the snapshots.jsonl ledger

A run without a snapshot for the source (a legacy run that predates
snapshots) ends at the live URL with
"NOTE: no snapshot saved (run predates snapshots)" and the same exit
code as the snapshot ending -- the walk is note-only, never a failure.
A snapshot file that cannot be read, or whose content no longer hashes
to its ledger row's sha256, is reported in a NOTE naming the file --
the ledger row stays the fetch-time record -- and still exits 0.
When the ledger holds several rows for one source, the latest row is
the trace's record. A run missing display_numbers.json resolves [N]
by registration order and says so in a NOTE naming the command that
writes the map (the same NOTE the citation verifier prints, adapted to
the walker's action).

A forum source also prints its provenance line, each raw capture file
with its sha256, and how many leads leads.jsonl records for it and found,
with whether the label is on. A capture that is gone or changed, a missing
snapshot or a damaged leads.jsonl is named in a NOTE, and the walk still
exits 0. Its address is never requested.

Plain output identifies sources and evidence rows by display number,
title, URL, quote and locator -- never by hex id. The snapshot line
prints the file path (whose name is the source id) and a shortened
sha256 (12 characters plus an ellipsis); --json keeps source_id,
evidence_id and the full content hash.

Exit codes:
    0  the chain printed -- to the saved snapshot, or to the live URL
        when the run has no snapshot for the source
    1  a citation number that maps to no source, or a run store file
        (sources.jsonl, evidence.jsonl, display_numbers.json,
        snapshots.jsonl) missing, unreadable or malformed
    2  command-line usage error (argparse convention)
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

# The snapshot read path and the snapshot file-name convention are the
# story 2.1 write path's own (epic 2, E2-R3), and the store read is the
# shared line-numbered reader: imported after the scripts dir is
# guaranteed on sys.path, the same insert pattern verify_citations_v2.py
# uses so -I runs keep working.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from forum_sources import (FORUM_LABEL, RAW_FILE_RE, completed_row,  # noqa: E402
                           corroborated_source_ids, is_forum_source,
                           latest_leads, provenance_line, read_leads,
                           read_thread_records)
from jsonl_helpers import StoreLineError, read_jsonl_objects  # noqa: E402
from verify_citations_v2 import read_snapshot, snapshot_rel_path  # noqa: E402

SHORT_SHA = 12


def short_sha(sha: str) -> str:
    """A git-short-style sha for plain output: 12 characters plus an
    ellipsis, so no 16-character hex run (a hex id) ever prints outside
    the snapshot file path."""
    return sha[:SHORT_SHA] + '…' if len(sha) > SHORT_SHA else sha


def latest_snapshot_row(rows: list, source_id: str) -> "dict | None":
    """The latest ledger row for one source: the ledger is append-only,
    so the last row naming the source in file order is the newest
    record. None when no row names it."""
    latest = None
    for row in rows:
        if row.get('source_id') == source_id:
            latest = row
    return latest


def registration_order_map(sources: list) -> "dict[int, str]":
    """{display_number: source_id} in registration order (file order,
    duplicate and empty ids skipped) -- the documented provisional
    numbering link falls back to."""
    num_to_sid: dict = {}
    for src in sources:
        sid = src.get('source_id')
        if sid and sid not in num_to_sid.values():
            num_to_sid[len(num_to_sid) + 1] = sid
    return num_to_sid


def invert_display_map(sid_to_num: dict) -> "dict[int, str]":
    """{source_id: display_number} -> {display_number: source_id},
    coercing values to int the way link resolves [N]; entries whose
    number is not an int are skipped."""
    num_to_sid: dict = {}
    for sid, num in sid_to_num.items():
        try:
            num_to_sid[int(num)] = sid
        except (TypeError, ValueError):
            continue
    return num_to_sid


def header_captures(snapshot_text: str) -> "list[tuple[str, str]]":
    """[(file, sha256)] of the raw capture lines in a snapshot's header: the
    captures of the latest write, where the row keeps the first one's."""
    header = snapshot_text.split('\n\n', 1)[0]
    return re.findall(r'^raw capture: (\S+) sha256=([0-9a-f]{64})$', header, re.MULTILINE)


def raw_captures(run_dir: str, src: dict, snapshot_text: "str | None" = None
                 ) -> "list[tuple[str, str, str | None]]":
    """[(file, recorded sha256, note or None)] for the raw capture files a
    forum row's provenance records and its snapshot header names. Only a name
    in the schema's shape is opened."""
    recorded = {}
    provenance = src.get('provenance')
    if isinstance(provenance, dict):
        files, digests = provenance.get('raw_files'), provenance.get('raw_sha256')
        if isinstance(files, list) and isinstance(digests, list):
            recorded = {str(n): str(d) for n, d in zip(files, digests)}
    for name, digest in header_captures(snapshot_text or ''):
        recorded.setdefault(name, digest)
    found = []
    for name, digest in recorded.items():
        note = None
        if not RAW_FILE_RE.match(name):
            note = (f'NOTE: "{name}" is not a raw capture file name — fix '
                    'provenance.raw_files in sources.jsonl')
        else:
            try:
                with open(os.path.join(run_dir, name), 'rb') as f:
                    actual = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                note = (f'NOTE: raw capture {name} is missing or unreadable — '
                        'restore it from a copy of the run folder; its sha256 '
                        'is on record')
            else:
                if actual != digest:
                    note = (f'NOTE: raw capture {name} no longer matches its '
                            'recorded sha256 — restore it from a copy of the '
                            'run folder; the file changed after it was saved')
        found.append((name, digest, note))
    return found


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='trace_citation',
        description='Citation trace for unjangled-research: walk one report '
                    'citation [N] end to end\n(display number, source row, '
                    'evidence quotes, saved snapshot), reading\nrun-folder '
                    'files only -- no network, nothing written',
        epilog="""\
Exit codes:
  0  the chain printed -- to the saved snapshot, or to the live URL
     when the run has no snapshot for the source (same exit code)
  1  a citation number that maps to no source, or a run store file
     (sources.jsonl, evidence.jsonl, display_numbers.json,
     snapshots.jsonl) missing, unreadable or malformed
  2  command-line usage error (argparse convention)

A run without display_numbers.json resolves [N] by registration order
(a NOTE names the repair). A run without a snapshot ends at the live
URL with a no-snapshot note. A snapshot that is gone, unreadable, or
no longer matches its ledger row's sha256 is named in a NOTE. Plain
output carries no hex ids; the snapshot line prints the file path and
a shortened sha256, and --json keeps source_id, evidence_id and the
full content hash.

A forum source also prints its provenance line, raw capture files and
lead counts; a missing snapshot, a missing or changed capture or a
damaged leads.jsonl is a NOTE, exit 0.
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='Run directory')
    ap.add_argument('--citation', required=True, type=int,
                    help='The citation number [N] to trace')
    ap.add_argument('--json', action='store_true', help='JSON output')
    args = ap.parse_args()

    def emit_note(line: str) -> None:
        """Plain-text NOTE/ERROR lines go to stdout; under --json stdout
        stays pure JSON, so they go to stderr there."""
        print(line, file=sys.stderr if args.json else sys.stdout)

    def read_store(path: str, missing_hint: str) -> "list[dict]":
        """Read one JSONL store; a file that is missing or unreadable is
        one ERROR line and exit 1, not a traceback -- and so is a line
        that is not valid JSON or not a JSON object: the shared reader's
        error names the file and its line."""
        try:
            return read_jsonl_objects(path)
        except FileNotFoundError:
            emit_note(f'ERROR: {os.path.basename(path)} is missing in '
                      f'{args.dir}; {missing_hint}')
            sys.exit(1)
        except OSError as exc:
            emit_note(f'ERROR: {path} could not be read '
                      f'({exc.strerror or exc}); fix its permissions, '
                      'then run trace_citation again')
            sys.exit(1)
        except StoreLineError as exc:
            emit_note(f'ERROR: {exc}; fix the file or re-create the run, '
                      'then run trace_citation again')
            sys.exit(1)
        except ValueError as exc:
            emit_note(f'ERROR: {path} is not valid JSON Lines ({exc}); '
                      'fix the file or re-create the run, then run '
                      'trace_citation again')
            sys.exit(1)

    sources = read_store(
        os.path.join(args.dir, 'sources.jsonl'),
        'run citation_manager.py init-run and register sources first, '
        'then run trace_citation again')
    evidence = read_store(
        os.path.join(args.dir, 'evidence.jsonl'),
        'capture quotes with evidence_store.py add, then run '
        'trace_citation again')

    # [N] resolves through the run's display-number map; a run without
    # one (a legacy run) falls back to registration order and says so.
    map_path = os.path.join(args.dir, 'display_numbers.json')
    num_to_sid: "dict[int, str] | None" = None
    display_map_source = 'display_numbers.json'
    if os.path.exists(map_path):
        try:
            with open(map_path) as f:
                sid_to_num = json.load(f)
        except (OSError, ValueError):
            sid_to_num = None
        if not isinstance(sid_to_num, dict):
            emit_note('ERROR: display_numbers.json in the run directory is '
                      'not a readable display-number map — re-run the '
                      'numbering steps (quality-gates.md#phase-8-gate-chain, '
                      'steps 1-5)')
            sys.exit(1)
        num_to_sid = invert_display_map(sid_to_num)
    else:
        num_to_sid = registration_order_map(sources)
        display_map_source = 'registration order'
        emit_note('NOTE: no display_numbers.json in the run directory: '
                  'citation numbers were resolved by registration order, '
                  'not the run\'s saved map; citation_manager.py '
                  'renumber-report writes the map.')

    # A number that maps to no source is the one defect the trace fails
    # on: the walk cannot start.
    sid = num_to_sid.get(args.citation) if num_to_sid else None
    if sid is None:
        emit_note(f'ERROR: citation [{args.citation}] maps to no source in '
                  'this run — fix the citation number or re-run the '
                  'numbering steps (quality-gates.md#phase-8-gate-chain, '
                  'steps 1-5)')
        sys.exit(1)
    src = next((s for s in sources if s.get('source_id') == sid), None)
    if src is None:
        # A map entry whose source is not registered: the number points
        # at a row the run does not hold, so the walk cannot start.
        emit_note(f'ERROR: citation [{args.citation}] maps to a source that '
                  'is not registered in sources.jsonl — re-run the '
                  'numbering steps (quality-gates.md#phase-8-gate-chain, '
                  'steps 1-5)')
        sys.exit(1)

    ev_rows = [e for e in evidence if e.get('source_id') == sid]

    # The snapshot record: the latest snapshots.jsonl row naming the
    # source. A missing ledger (a legacy run) is the note-only path; a
    # corrupt one is a defect the walk cannot explain.
    ledger_rows = []
    ledger_path = os.path.join(args.dir, 'snapshots.jsonl')
    if os.path.exists(ledger_path):
        ledger_rows = read_store(
            ledger_path,
            'it holds the run\'s saved-copy records; re-run '
            'verify_citations_v2 to write them, then run '
            'trace_citation again')
    snap_row = latest_snapshot_row(ledger_rows, sid)
    snap_file = None
    if snap_row is not None:
        snap_file = snap_row.get('file') or snapshot_rel_path(sid)

    # The saved copy the chain ends at: a ledger row whose file cannot
    # be read, or whose content no longer hashes to the row's sha256,
    # is reported in one NOTE, not hidden -- the row stays the
    # fetch-time record either way.
    file_note = None
    if snap_row is not None:
        snap_text = read_snapshot(args.dir, sid)
        if snap_text is None:
            file_note = (f'NOTE: the snapshot file could not be read '
                         f'({snap_file}) — the saved copy is gone or '
                         'unreadable; the ledger row above is the last '
                         'record')
        elif snap_row.get('content_sha256') and \
                hashlib.sha256(snap_text.encode('utf-8')).hexdigest() \
                != snap_row['content_sha256']:
            file_note = (f'NOTE: the snapshot file no longer matches the '
                         f'ledger row\'s sha256 ({snap_file}) — the saved '
                         'copy changed after the row was written; the row '
                         'above is the fetch-time record')

    # A forum source is never requested, so its walk ends in the run
    # folder: the saved copy, the provenance line and the raw captures.
    src = completed_row(src, read_thread_records(args.dir))
    forum = is_forum_source(src)
    captures = (raw_captures(args.dir, src, snap_text if snap_row else None)
                if forum else [])
    leads, corroborated, lead_problem = [], False, None
    if forum:
        lead_rows, lead_problem = read_leads(args.dir)
        leads = latest_leads(lead_rows).get(sid, [])
        corroborated = sid in corroborated_source_ids(lead_rows, args.dir)
    lead_note = (f'NOTE: {lead_problem}; the source counts as not corroborated '
                 '— fix or remove that line' if lead_problem else None)
    no_snapshot_note = ('no snapshot saved for this forum source — run '
                        'forum_ingest.py on its raw capture' if forum
                        else 'no snapshot saved (run predates snapshots)')
    if forum and file_note is not None:
        refresh = '' if snap_text is None else ' --refresh'
        file_note += f'; run forum_ingest.py{refresh} on its raw capture'

    url = src.get('raw_url') or src.get('canonical_locator', '') or ''
    title = src.get('title') or '(untitled)'
    registered = src.get('registered_at') or '(not recorded)'

    if args.json:
        report = {
            'run_dir': os.path.abspath(args.dir),
            'citation': args.citation,
            'display_map': display_map_source,
            'source': {
                'source_id': sid,
                'display_number': args.citation,
                'title': title,
                'url': url,
                'registered_at': registered,
            },
            'evidence': [
                {'evidence_id': e.get('evidence_id'),
                 'evidence_type': e.get('evidence_type'),
                 'quote': e.get('quote', ''),
                 'locator': e.get('locator')}
                for e in ev_rows
            ],
            'snapshot': snap_row,
        }
        if snap_row is None:
            report['snapshot_note'] = no_snapshot_note
            emit_note(f'NOTE: {no_snapshot_note}')
        elif file_note is not None:
            emit_note(file_note)
        if forum:
            report['forum'] = {'provenance': src.get('provenance'),
                               'provenance_line': provenance_line(src),
                               'label': None if corroborated else FORUM_LABEL,
                               'corroborated': corroborated,
                               'leads': leads}
            for _name, _digest, note in captures:
                if note is not None:
                    emit_note(note)
            if lead_note:
                emit_note(lead_note)
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f'[{args.citation}] {title} ({url or "no URL"})')
        print(f'    registered: {registered}')
        if ev_rows:
            print(f'    evidence: {len(ev_rows)} row(s) cite this source')
            for i, e in enumerate(ev_rows, 1):
                locator = e.get('locator')
                loc_seg = f'locator: {locator}' if locator else 'no locator'
                quote = ' '.join(str(e.get('quote', '')).split())
                print(f'      {i}. {e.get("evidence_type", "(no type)")} '
                      f'({loc_seg})')
                print(f'         "{quote}"')
        else:
            print('    evidence: no rows cite this source')
        if forum:
            print('    forum: archive snapshot (reddit.com is never requested)')
        if snap_row is not None:
            print(f'    snapshot: {snap_file}')
            print(f'    fetched: {snap_row.get("fetched_at", "(not recorded)")}')
            print(f'    sha256: {short_sha(str(snap_row.get("content_sha256", "")))}')
            if file_note is not None:
                emit_note(file_note)
        else:
            print('    snapshot: none saved for this run')
            if not forum:
                print(f'    live URL: {url or "no URL"}')
            emit_note(f'NOTE: {no_snapshot_note}')
        if forum:
            print(f'    provenance: {provenance_line(src)}')
            for name, digest, note in captures:
                if note is None:
                    print(f'    raw capture: {name} (sha256 {short_sha(digest)})')
                else:
                    emit_note(note)
            found = sum(row.get('outcome') == 'found' for row in leads)
            recorded = (f'{len(leads)} recorded, {found} found' if leads
                        else 'none recorded')
            state = ('corroborated, no label' if corroborated
                     else 'not corroborated, label on')
            print(f'    leads: {recorded} — {state}')
            if lead_note:
                emit_note(lead_note)
    sys.exit(0)


if __name__ == '__main__':
    main()
