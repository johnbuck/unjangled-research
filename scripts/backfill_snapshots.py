#!/usr/bin/env python3
# unjangled-research v3.5: snapshot backfill for legacy runs.
# Locally authored. Stdlib only, Python 3.10+.
"""
backfill_snapshots.py -- give an existing run the snapshots it never
saved: fetch each CITED source (the set trace_citation.py walks -- the
display_numbers.json map when the run has one, every registered source
in registration order when it does not) and save each reachable one's
page text as <run_dir>/snapshots/<source_id>.txt with one append-only
snapshots.jsonl ledger row (source_id, url, fetched_at, status,
content_sha256, file) -- through the same write path the
quote-fidelity gate uses, so a backfilled snapshot is what a live gate
run would have saved. The stores (sources.jsonl, evidence.jsonl) are
never touched.

Backfill is fetch-and-save only: it does not re-check quotes (that is
the gate's job). After a backfill, trace_citation.py --citation N ends
at the snapshot instead of the no-snapshot note.

A source that already has a snapshot (a ledger row AND a readable
snapshot file) is skipped by default, so re-runs are idempotent: no
fetch, no new ledger row, no file change -- a source with no snapshot
(an earlier backfill's unreachable ones) is retried. --refresh
re-fetches already-snapshotted sources too, refreshing their files and
appending new ledger rows (the ledger is append-only like the other
run stores). Unreachable and non-http sources record no snapshot and
are named in the output. A source whose source_id is not in the
schema's 16-hex shape is named in one NOTE and skipped the same way:
the id is the snapshot's file name, so no snapshot can be named for
it (the gate refuses such a row instead). Plain-text output carries no
hex ids (--json keeps them).

Exit codes:
    0  the backfill ran: every outcome is in the output (saved,
        skipped, or named unreachable)
    1  no sources to backfill (empty sources.jsonl), a run store file
        (sources.jsonl) missing, unreadable or malformed, an unreadable
        display_numbers.json or snapshots.jsonl, or a display number
        whose source is not registered
    2  every fetched source unreachable (nothing saved -- recorded,
        not failed)
    4  no network: every fetch failed with a network error (the shared
        no-network rule; nothing was saved this run)
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import json
import os
import sys

# The fetch, the page-text normalisation and the snapshot write path
# are the quote-fidelity gate's own (the story 2.1 write path), the
# no-network rule and the line-numbered store read are the shared ones:
# imported after the scripts dir is guaranteed on sys.path, the same
# insert pattern verify_citations_v2.py uses so -I runs keep working.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from forum_sources import is_never_fetched  # noqa: E402
from jsonl_helpers import (StoreLineError, is_source_id,  # noqa: E402
                           read_jsonl_objects)
from verify_citations_v2 import (_reason, fetch, page_text,  # noqa: E402
                                 read_snapshot, write_snapshot)
from network_errors import (NO_NETWORK_EXIT, NO_NETWORK_NOTE,  # noqa: E402
                            is_network_error, no_network)


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='backfill_snapshots',
        description='Snapshot backfill for unjangled-research: fetch the '
                    'cited sources of an\nexisting run and save their page '
                    'text as run snapshots through\nthe gate\'s own write '
                    'path',
        epilog="""\
Exit codes:
  0  the backfill ran: every outcome is in the output (saved, skipped,
     or named unreachable)
  1  no sources to backfill (empty sources.jsonl), a run store file
     (sources.jsonl) missing, unreadable or malformed, an unreadable
     display_numbers.json or snapshots.jsonl, or a display number whose
     source is not registered
  2  every fetched source unreachable (nothing saved -- recorded, not
     failed)
  4  no network: every fetch failed with a network error (the shared
     no-network rule; nothing was saved this run)

A source that already has a snapshot (a ledger row and a readable
snapshot file) is skipped, so re-runs are idempotent: no fetch, no new
ledger row, no file change; a source with no snapshot is retried.
--refresh re-fetches already-snapshotted sources, refreshing their
files and appending ledger rows (the ledger is append-only).
Unreachable and non-http sources record no snapshot and are named; so
is a source whose source_id is not a 16-hex id (the schema's shape):
no snapshot file can be named for it, so it is never fetched.
Forum sources and reddit.com addresses are never requested, --refresh
included: a forum snapshot comes from forum_ingest.py.
Plain output carries no hex ids; --json keeps them.
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='Run directory')
    ap.add_argument('--refresh', action='store_true',
                    help='Re-fetch sources that already have a snapshot: '
                         'refresh the snapshot file and append a new ledger '
                         'row')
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
                      'then run backfill_snapshots again')
            sys.exit(1)
        except StoreLineError as exc:
            emit_note(f'ERROR: {exc}; fix the file or re-create the run, '
                      'then run backfill_snapshots again')
            sys.exit(1)
        except ValueError as exc:
            emit_note(f'ERROR: {path} is not valid JSON Lines ({exc}); '
                      'fix the file or re-create the run, then run '
                      'backfill_snapshots again')
            sys.exit(1)

    sources = read_store(
        os.path.join(args.dir, 'sources.jsonl'),
        'run citation_manager.py init-run and register sources first, '
        'then run backfill_snapshots again')

    # The fetch set is the cited set the trace walks: the display map's
    # sources when the run has one, every registered source when it
    # does not (the verifier's rule, and its NOTE).
    display: "dict | None" = None
    map_path = os.path.join(args.dir, 'display_numbers.json')
    if os.path.exists(map_path):
        # An unreadable map must not crash with a traceback, nor fall
        # back silently: neither tells the agent the numbering is broken.
        try:
            with open(map_path) as f:
                display = json.load(f)
        except (OSError, ValueError):
            display = None
        if not isinstance(display, dict):
            emit_note('ERROR: display_numbers.json in the run directory is '
                      'not a readable display-number map — re-run the '
                      'numbering steps (quality-gates.md#phase-8-gate-chain, '
                      'steps 1-5)')
            sys.exit(1)
    if display is None:
        emit_note('NOTE: no display_numbers.json in the run directory: '
                  'could not tell cited from uncited sources, so every '
                  'registered source was fetched; citation_manager.py '
                  'renumber-report writes the map.')

    # The saved-snapshot record the skip rule reads: a source already
    # has a snapshot when a ledger row names it AND its file reads (a
    # half-written state -- file without row, or row without file -- is
    # re-fetched, which also repairs it). A missing ledger is a legacy
    # run: no rows; a corrupt one would gain appended rows on a broken
    # file, so it is one ERROR line and exit 1, the trace's convention.
    ledger_rows: list = []
    ledger_path = os.path.join(args.dir, 'snapshots.jsonl')
    if os.path.exists(ledger_path):
        ledger_rows = read_store(
            ledger_path,
            'it holds the run\'s saved-copy records; fix the file or '
            're-create the run, then run backfill_snapshots again')
    ledger_sids = {row.get('source_id') for row in ledger_rows}

    if not sources:
        print('no sources to backfill: nothing was fetched',
              file=sys.stderr)
        sys.exit(1)

    # A display number whose source is not registered is a numbering
    # defect the network cannot explain, and it makes the fetch set
    # itself unreliable: repair before any fetch, the verifier's ERROR.
    registered = {src.get('source_id') for src in sources}
    if display is not None:
        missing_ids = [(num, sid) for sid, num in display.items()
                       if sid not in registered]
        if missing_ids:
            for num, _sid in sorted(missing_ids, key=lambda t: str(t[0])):
                emit_note(f'ERROR: display number [{num}] names a source '
                          'that is not registered in sources.jsonl — '
                          're-run the numbering steps '
                          '(quality-gates.md#phase-8-gate-chain, steps 1-5)')
            sys.exit(1)

    results = []
    saved = 0
    skipped_existing = 0
    non_http = 0
    unreachable = 0
    uncited = 0
    never_fetched = 0
    # Every fetch of a source that still needs a snapshot is one
    # attempt; the ones that failed with a network error feed the
    # shared no-network rule.
    net_attempts = 0
    net_failures = 0

    def label(src: dict) -> str:
        """Plain-text source label: display number, title, URL — no hex ids."""
        url = src.get('raw_url') or src.get('canonical_locator', '') or ''
        title = src.get('title') or '(untitled)'
        sid = src.get('source_id')
        if display is not None and sid in display:
            return f"[{display[sid]}] {title} ({url})"
        return f"{title} ({url})"

    for src in sources:
        sid = src.get('source_id')
        url = src.get('raw_url') or src.get('canonical_locator', '') or ''
        if display is not None and sid not in display:
            uncited += 1
            results.append({'source_id': sid, 'url': url,
                            'status': 'uncited (not fetched)'})
            emit_note(f'NOTE: {label(src)} uncited — not fetched')
            continue
        if is_never_fetched(src):
            never_fetched += 1
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (never fetched)'})
            emit_note(f'NOTE: {label(src)} forum source — not fetched; its '
                      'snapshot comes from forum_ingest.py')
            continue
        if not url.startswith('http'):
            non_http += 1
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (non-http)'})
            emit_note(f'NOTE: {label(src)} skipped (non-http locator) — '
                      'nothing to fetch')
            continue
        if not sid:
            # The snapshot's file name is the source id: a source
            # without one cannot be saved, so it is never fetched.
            results.append({'source_id': None, 'url': url,
                            'status': 'skipped (no source id)'})
            emit_note(f'NOTE: {label(src)} has no source_id — a snapshot '
                      'cannot be named or saved')
            continue
        if not is_source_id(sid):
            # Only the schema's 16-hex shape may become a file name: a
            # hand-edited id outside it names no snapshot file, so it is
            # never fetched (the gate refuses the row at its read).
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (source_id is not a 16-hex '
                                      'id)'})
            emit_note(f'NOTE: {label(src)} has a source_id that is not a '
                      '16-hex id — no snapshot can be named for it; '
                      'skipped, not fetched')
            continue
        if not args.refresh and sid in ledger_sids \
                and read_snapshot(args.dir, sid) is not None:
            skipped_existing += 1
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (already snapshotted)'})
            emit_note(f'NOTE: {label(src)} already has a snapshot — '
                      'skipped (use --refresh to re-fetch)')
            continue
        body, code, exc = fetch(url)
        net_attempts += 1
        if exc is not None and is_network_error(exc):
            net_failures += 1
        if 200 <= code < 300 and body:
            # Same fetch, same normalisation, same write path as a live
            # gate run: the saved copy is byte-for-byte the gate's.
            page = page_text(body)
            row, write_err = write_snapshot(args.dir, sid, url, page)
            if row is not None:
                saved += 1
                results.append({'source_id': sid, 'url': url,
                                'status': 'saved', 'file': row['file']})
                emit_note(f'NOTE: {label(src)} snapshot saved')
            else:
                results.append({'source_id': sid, 'url': url,
                                'status': f'not saved (write failed: '
                                          f'{write_err})'})
                emit_note(f'NOTE: {label(src)} snapshot could not be '
                          f'saved ({write_err})')
        else:
            reason = f'HTTP {code}' if code != -1 else _reason(exc)
            unreachable += 1
            results.append({'source_id': sid, 'url': url,
                            'status': f'unreachable ({reason})'})
            emit_note(f'NOTE: {label(src)} unreachable ({reason}) — no '
                      'snapshot saved')

    report = {
        'run_dir': os.path.abspath(args.dir),
        'refresh': args.refresh,
        'cited': len(sources) - uncited,
        'snapshots_saved': saved,
        'skipped_existing': skipped_existing,
        'skipped_non_http': non_http,
        'unreachable': unreachable,
        'detail': results,
    }
    if display is not None:
        report['cited_only'] = True
        report['uncited'] = uncited

    # Exit order: the shared no-network rule replaces every other
    # outcome when every attempt failed with a network error; then
    # all-unreachable is the recorded exit 2, mirroring the verifier.
    hit_no_network = no_network(net_attempts, net_failures)
    if hit_no_network:
        report['no_network'] = True

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        summary = f'--- {saved} snapshots saved'
        if skipped_existing:
            summary += f' / {skipped_existing} skipped (already snapshotted)'
        if non_http:
            summary += f' / {non_http} skipped (non-http)'
        if never_fetched:
            summary += f' / {never_fetched} skipped (forum, never fetched)'
        if unreachable:
            summary += f' / {unreachable} unreachable'
        if display is not None:
            summary += f' / {uncited} uncited (not fetched)'
        print(summary)

    if hit_no_network:
        emit_note(NO_NETWORK_NOTE)
        sys.exit(NO_NETWORK_EXIT)
    if net_attempts and unreachable == net_attempts:
        sys.exit(2)
    sys.exit(0)


if __name__ == '__main__':
    main()
