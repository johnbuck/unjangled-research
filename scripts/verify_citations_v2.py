#!/usr/bin/env python3
# unjangled-research v3.5: network citation verifier (second checker).
# Locally authored. Stdlib only, Python 3.10+.
"""
verify_citations_v2.py -- re-fetch each CITED source and confirm:
  1. the source URL resolves (any 2xx; 4xx/5xx or network error = unreachable, recorded)
  2. each direct_quote row attributed to that source appears in the fetched
      visible page text (script, style, template and comments dropped; tags
      stripped; entities decoded; whitespace and quote characters normalised),
      on word boundaries, case-sensitive. A quote that misses is compared
      once more with markdown marks ('**', '__', backticks) stripped from
      both sides, so a quote copied from rendered markdown ('**2024**')
      still finds the page's plain text; words are never removed, so a
      quote with different words still misses

This is the SECOND checker. verify_citations.py checks DOIs and URLs;
this re-fetches each cited source and checks the quoted text. Disagreements
between the two are findings, not noise. Bot-walls (403) are expected
weather: they mean "unverifiable this pass," not "fabricated."

The fetched text is also saved as a run artifact: each reachable cited
source's page text lands in <run_dir>/snapshots/<source_id>.txt with
one append-only snapshots.jsonl ledger row (source_id, url, fetched_at,
status, content_sha256, file). When a fetch fails and a saved copy
exists, the quotes are checked against the saved copy and the source
is reported as covered; with no network the covered/uncovered split
is a NOTE and the exit-4 result fires only when no snapshot covered a
checked source (a checked source is not unreachable), so every exit
code keeps its documented meaning.

Only a source_id in the schema's shape (16 lowercase hex characters,
the pattern schemas/source.schema.json pins) names a snapshot file: a
sources.jsonl row with any other id is refused at the read, and the
write path and the read path refuse any other id before a file is
opened, so nothing is ever written or read outside <run_dir>/snapshots/.

The checked set is the run's display_numbers.json -- the cited map
citation_manager.py assign-display-numbers and renumber-report write.
Uncited registered sources are not fetched and are counted as
'uncited (not checked)'. Without display_numbers.json every registered
source is checked, as before, and a NOTE says renumber-report writes
the map. Plain-text output carries no hex ids (--json keeps them; a
--json result row carries the snapshot file its check used).

Exit codes:
    0  every reachable checked source verified, zero fidelity misses
    1  any fidelity miss on a reachable source, no sources to check
        (empty sources.jsonl), a run store file missing, unreadable or
        malformed (sources.jsonl, evidence.jsonl), a source row with no
        source_id or with one that is not a 16-hex id (the schema's
        shape -- the id names the snapshot file, so nothing else may
        become one), a display number whose source is not registered, or
        an unreadable display_numbers.json
    2  every checked source unreachable (nothing verifiable — recorded, not failed)
    4  no network: citations could not be checked — every fetch failed
        with a network error and no snapshot covered a checked source
        (deliver the report marked "citations not checked";
        reference/quality-gates.md step 11)
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone

# Shared "no network" rule, the append-only store primitive and the
# line-numbered store read (epic 2, E2-R1): imported after the scripts
# dir is guaranteed on sys.path (it is sys.path[0] when run as a script;
# tests insert it; the explicit insert keeps -I runs working).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from forum_sources import (completed_row, is_forum_source,  # noqa: E402
                           is_never_fetched, read_thread_records)
from jsonl_helpers import (SOURCE_ID_PATTERN, StoreLineError,  # noqa: E402
                           append_jsonl, is_source_id,
                           read_jsonl_objects)
from network_errors import (NO_NETWORK_EXIT, NO_NETWORK_NOTE,  # noqa: E402
                            is_network_error, no_network,
                            refuse_reddit_redirects)

UA ='unjangled-research/3.5 (citation-verifier)'
MIN_QUOTE_LEN = 20
SNAPSHOTS_DIR = 'snapshots'
SNAPSHOT_LEDGER = 'snapshots.jsonl'

# Content a reader never sees: comments, scripts, styles, templates.
_HIDDEN_RE = re.compile(
    r'<!--.*?-->|<(script|style|template)\b[^>]*>.*?</\1\s*>', re.S | re.I)
# A tag: '<' + letter (or '/', '!', '?'), attributes may quote a '>'.
_TAG_RE = re.compile(
    r'<(/?)([A-Za-z][A-Za-z0-9-]*)(?:"[^"]*"|\'[^\']*\'|[^\'">])*>|<[!?][^>]*>')
# Inline elements render without a break, so removing them must not split a
# word ('<span>T</span>he' reads 'The'). Every other tag becomes a space.
_INLINE_TAGS = frozenset({
    'a', 'abbr', 'b', 'bdi', 'bdo', 'cite', 'code', 'data', 'del', 'dfn', 'em',
    'font', 'i', 'ins', 'kbd', 'mark', 'q', 's', 'samp', 'small', 'span',
    'strike', 'strong', 'sub', 'sup', 'time', 'tt', 'u', 'var', 'wbr',
})
_WS_RE = re.compile(r'\s+')
# Markdown marks a stored quote may carry when it was copied from
# rendered markdown rather than from the page: bold ('**'), strong
# emphasis by underscores ('__') and code spans (backticks). Only the
# second comparison removes them (strip_md_marks); a single '*' or '_'
# is a word's own character and stays.
_MD_MARKS_RE = re.compile(r'`+|\*\*|__')
_QUOTE_TRANS = str.maketrans({
    '\u201c': '"', '\u201d': '"', '\u2033': '"',
    '\u2018': "'", '\u2019': "'", '\u2032': "'",
    # invisible characters that break a match: soft hyphen, zero-width space, BOM
    '\u00ad': None, '\u200b': None, '\ufeff': None,
})


def norm_text(s: str) -> str:
    """Whitespace collapsed, quote characters folded to ASCII."""
    return _WS_RE.sub(' ', s.translate(_QUOTE_TRANS)).strip()


def _tag_sub(m: re.Match) -> str:
    name = (m.group(2) or '').lower()
    return '' if name in _INLINE_TAGS else ' '


def page_text(body: str) -> str:
    """HTML body -> visible page text: hidden blocks dropped, tags stripped,
    then entities decoded (in that order, so an encoded '&lt;' stays text),
    then normalised."""
    text = _HIDDEN_RE.sub(' ', body)
    text = _TAG_RE.sub(_tag_sub, text)
    text = html.unescape(text)
    return norm_text(text)


def quote_in_page(quote: str, page: str) -> bool:
    """True if the normalised quote occurs in the page text on word boundaries,
    so 'profit rose' does not match inside 'nonprofit rose'."""
    pat = re.escape(quote)
    if re.match(r'\w', quote):
        pat = r'(?<!\w)' + pat
    if re.search(r'\w$', quote):
        pat += r'(?!\w)'
    return re.search(pat, page) is not None


def strip_md_marks(s: str) -> str:
    """``s`` without markdown bold, underscore-emphasis and code-span
    marks ('**', '__', backticks). Words are untouched, so two texts
    that differ in a word still differ after this."""
    return _MD_MARKS_RE.sub('', s)


def fetch(url: str, timeout: int = 30) -> "tuple[str, int, Exception | None]":
    """Return (body, status, exception). Non-fatal on any error; the
    exception is returned (not raised) so the caller can classify it
    against the shared no-network rule. The union is quoted so the def
    survives Python 3.9 (where X | Y on types is a TypeError at def
    time, e.g. under -I runs the version guard cannot intercept)."""
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    refuse_reddit_redirects()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(2_000_000).decode('utf-8', errors='replace'), r.status, None
    except urllib.error.HTTPError as e:
        return '', e.code, None
    except Exception as e:
        return '', -1, e


def _reason(exc: "Exception | None") -> str:
    """Short human reason for a fetch failure (no hex ids, one line)."""
    if exc is None:
        return 'fetch failed'
    inner = getattr(exc, 'reason', None)
    text = str(inner if inner is not None else exc)
    text = text.strip() or exc.__class__.__name__
    return text[:80]


def snapshot_rel_path(source_id: str) -> "str | None":
    """The snapshot file's path relative to the run dir -- the one path
    the write path and the read path share. None for a source_id that
    is not in the schema's 16-hex shape: such an id names no file, so
    no path is ever built from it."""
    if not is_source_id(source_id):
        return None
    return f'{SNAPSHOTS_DIR}/{source_id}.txt'


def write_snapshot(run_dir: str, source_id: str, url: str, text: str,
                   *, fetched_at: "str | None" = None,
                   thread: "dict | None" = None) -> "tuple[dict | None, str | None]":
    """The snapshot write path: write <run_dir>/snapshots/<source_id>.txt
    (the page text after its normalisation) and append one
    snapshots.jsonl ledger row (source_id, url, fetched_at, status,
    content_sha256, file relative to the run dir). Re-fetching a source
    refreshes its file and appends a new row -- the ledger is
    append-only like the other run stores. Returns (row, None), or
    (None, reason) when the source_id is not in the schema's 16-hex
    shape -- checked before any file is opened, since the id is the
    file name and nothing else may become a path -- or when the run
    folder could not be written; the caller decides how to report that.
    This is the one write path: backfill_snapshots.py saves legacy
    runs' snapshots through it, and forum_ingest.py saves archive
    snapshots, giving ``fetched_at`` the time the archive answered and,
    for a row registered before the ingest, the ``thread`` record the row
    lacks."""
    if not is_source_id(source_id):
        return None, (f'source_id {source_id!r} is not a 16-hex id '
                      f'(the schema\'s shape, {SOURCE_ID_PATTERN}) -- no '
                      'snapshot file can be named for it')
    row = {
        'source_id': source_id,
        'url': url,
        'fetched_at': fetched_at or datetime.now(timezone.utc).isoformat(),
        'status': 'ok',
        'content_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
        'file': snapshot_rel_path(source_id),
    }
    if thread is not None:
        row['thread'] = thread
    try:
        os.makedirs(os.path.join(run_dir, SNAPSHOTS_DIR), exist_ok=True)
        with open(os.path.join(run_dir, SNAPSHOTS_DIR,
                               f'{source_id}.txt'), 'w',
                  encoding='utf-8') as f:
            f.write(text)
        append_jsonl(os.path.join(run_dir, SNAPSHOT_LEDGER), row)
    except OSError as exc:
        return None, (exc.strerror or str(exc))
    return row, None


def read_snapshot(run_dir: str, source_id: str) -> "str | None":
    """The saved page text for one source, or None when no snapshot
    exists (or it cannot be read -- a snapshot that cannot be read
    covers nothing). A source_id outside the schema's 16-hex shape is
    the same None, and no file is opened for it."""
    if not is_source_id(source_id):
        return None
    try:
        with open(os.path.join(run_dir, SNAPSHOTS_DIR,
                               f'{source_id}.txt'), encoding='utf-8') as f:
            return f.read()
    except OSError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='verify_citations_v2',
        description='Quote-fidelity check for unjangled-research: re-fetch '
                    'each cited source,\nconfirm its stored direct quotes '
                    'appear in the page text, and save each\nfetched page '
                    'as a run snapshot',
        epilog="""\
Exit codes:
  0  every reachable checked source verified, zero fidelity misses
  1  any fidelity miss on a reachable source, no sources to check, a
     run store file missing, unreadable or malformed (sources.jsonl,
     evidence.jsonl), a source row with no source_id or with one that
     is not a 16-hex id (the schema's shape: the id names the snapshot
     file), a display number whose source is not registered, or an
     unreadable display_numbers.json
  2  every checked source unreachable (recorded, not failed)
  4  no network: citations could not be checked -- deliver the report
     marked "citations not checked" (reference/quality-gates.md step 11)

Each reachable cited source's page text is saved under snapshots/ with
a snapshots.jsonl ledger row; when a fetch fails and a saved copy
exists, quotes are checked against the saved copy, so exit 4 fires
only when no snapshot covered a checked source. Only a source_id in
the schema's shape (16 lowercase hex characters) names a snapshot
file; a row with any other id is refused before any fetch.

A stored quote that is not found on the page is compared once more
with markdown marks ('**', '__', backticks) stripped from both sides,
so a quote copied from rendered markdown still verifies; words are
never removed, so a quote with different words is still a miss.

Only the sources in the run's display_numbers.json are checked; uncited
registered sources are counted as uncited (not checked). Without that
map every registered source is checked and a NOTE says so.
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='Run directory')
    ap.add_argument('--json', action='store_true', help='JSON output')
    args = ap.parse_args()

    def emit_note(line: str) -> None:
        """Plain-text NOTE/ERROR lines go to stdout; under --json stdout
        stays pure JSON, so they go to stderr there."""
        print(line, file=sys.stderr if args.json else sys.stdout)

    def read_store(path: str,
                   require: "tuple[str, ...]" = (),
                   id_shape: "tuple[str, ...]" = ()) -> "list[dict]":
        """Read one JSONL store; a file that is missing or unreadable is
        one ERROR line and exit 1, not a traceback -- and so is a line
        that is not valid JSON or not a JSON object: the shared reader's
        error names the file and its line. ``require`` and ``id_shape``
        are the reader's: a row without one of the required fields (a
        source row with no source_id), or with a source_id that is not
        in the schema's 16-hex shape, is the same one ERROR line, before
        any fetch."""
        try:
            return read_jsonl_objects(path, require, id_shape)
        except FileNotFoundError:
            emit_note(f'ERROR: {os.path.basename(path)} is missing in '
                      f'{args.dir}; run citation_manager.py init-run and '
                      'register sources first, then run '
                      'verify_citations_v2 again')
            sys.exit(1)
        except OSError as exc:
            emit_note(f'ERROR: {path} could not be read '
                      f'({exc.strerror or exc}); fix its permissions, '
                      'then run verify_citations_v2 again')
            sys.exit(1)
        except StoreLineError as exc:
            emit_note(f'ERROR: {exc}; fix the file or re-create the run, '
                      'then run verify_citations_v2 again')
            sys.exit(1)
        except ValueError as exc:
            emit_note(f'ERROR: {path} is not valid JSON Lines ({exc}); '
                      'fix the file or re-create the run, then run '
                      'verify_citations_v2 again')
            sys.exit(1)

    # A source row with no source_id can never be numbered, fetched as
    # itself or reported by label: it is refused at the read, its line
    # named, with or without a display map. So is a row whose source_id
    # is not in the schema's 16-hex shape: the id is the snapshot's file
    # name, and nothing else may become one, so the row is refused
    # before any fetch could save under it.
    sources = read_store(os.path.join(args.dir, 'sources.jsonl'),
                         require=('source_id',), id_shape=('source_id',))
    evidence = read_store(os.path.join(args.dir, 'evidence.jsonl'))

    # E2-R5: the checked set is the cited set in display_numbers.json.
    # Without the map, every registered source is checked (today's
    # behaviour) and a NOTE names the command that writes the map.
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
        emit_note('NOTE: no display_numbers.json in the run directory: could '
                  'not tell cited from uncited sources, so every registered '
                  'source was checked; citation_manager.py renumber-report '
                  'writes the map.')

    results = []
    misses = []
    unreachable = 0
    skipped_short = 0
    uncited = 0
    # Snapshots: rows written this pass, and sources whose quotes were
    # checked against a saved copy (a fetch failed, the copy existed).
    snapshots_saved = 0
    snapshot_checked = 0
    # Cited forum sources with no saved copy: each fails the run by name.
    forum_missing: list = []
    # E2-R1 accounting: every fetch of a checked source is one attempt;
    # the ones that failed with a network error feed the shared rule.
    net_attempts = 0
    net_failures = 0

    def label(src: dict) -> str:
        """Plain-text source label: display number, title, URL — no hex ids."""
        url = src.get('raw_url') or src.get('canonical_locator', '') or ''
        title = src.get('title') or '(untitled)'
        if display is not None and src['source_id'] in display:
            return f"[{display[src['source_id']]}] {title} ({url})"
        return f"{title} ({url})"

    def check_quotes(src: dict, sid, page: str, snapshot) -> None:
        """Check one source's direct quotes against one page text -- the
        live page or a saved snapshot -- recording each result row with
        the snapshot file the check used (None when none was saved).

        Quote and page go through norm_text alike: a saved forum
        thread keeps its authors' line breaks, non-breaking spaces and
        curly quotes. On a miss the two are compared once
        more with markdown marks ('**', '__', backticks) stripped from
        both sides: a quote copied from rendered markdown keeps the
        marks, while a rendered page carries them as tags that
        page_text dropped, so '**2024**' is the page's '2024'. Words are
        never removed, so a quote with different words still misses."""
        nonlocal skipped_short
        page = norm_text(page)
        src_quotes = [e for e in evidence
                      if e.get('source_id') == sid and e.get('evidence_type') == 'direct_quote']
        for q_row in src_quotes:
            q = norm_text(q_row.get('quote', ''))
            if len(q) < MIN_QUOTE_LEN:
                skipped_short += 1
                results.append({'source_id': sid, 'evidence_id': q_row['evidence_id'],
                                'status': f'skipped (short quote, <{MIN_QUOTE_LEN} chars)',
                                'snapshot': snapshot})
                emit_note(f'NOTE: {label(src)} quote too short to check '
                          f'(under {MIN_QUOTE_LEN} characters) — skipped, not a miss')
                continue
            ok = quote_in_page(q, page)
            if not ok:
                bare = strip_md_marks(q)
                if bare:
                    ok = quote_in_page(bare, strip_md_marks(page))
            results.append({'source_id': sid, 'evidence_id': q_row['evidence_id'],
                            'status': 'verified' if ok else 'MISS',
                            'snapshot': snapshot})
            if ok:
                emit_note(f'NOTE: {label(src)} quote verified')
            else:
                misses.append(q_row['evidence_id'])
                emit_note(f'ERROR: {label(src)} quote not found: '
                          f'"{q[:80]}" — correct or remove this quote')

    # A cited display number whose source is not registered is a defect
    # the network cannot explain; it keeps exit 1 even without a network.
    registered = {src.get('source_id') for src in sources}
    missing_ids = []
    if display is not None:
        for sid, num in display.items():
            if sid not in registered:
                missing_ids.append((num, sid))

    check_list = []
    for src in sources:
        sid = src.get('source_id')
        url = src.get('raw_url') or src.get('canonical_locator', '')
        if display is not None and sid not in display:
            uncited += 1
            results.append({'source_id': sid, 'url': url[:80],
                            'status': 'uncited (not checked)',
                            'snapshot': None})
            emit_note(f'NOTE: {label(src)} uncited — not checked')
            continue
        check_list.append(src)
        if is_never_fetched(src):
            # No request: the saved copy is the only thing to check.
            forum = is_forum_source(completed_row(src, read_thread_records(args.dir)))
            saved = read_snapshot(args.dir, sid)
            if saved is not None:
                snapshot_checked += 1
                why = ('forum source — quotes checked against the archive '
                       'snapshot' if forum else 'reddit.com is never requested '
                       '— quotes checked against the saved snapshot')
                emit_note(f'NOTE: {label(src)} {why}, no request made')
                check_quotes(src, sid, saved, snapshot_rel_path(sid))
            elif forum:
                forum_missing.append(sid)
                results.append({'source_id': sid, 'url': url[:80],
                                'status': 'no snapshot', 'snapshot': None})
                emit_note(f'ERROR: {label(src)} is a forum source with no saved '
                          'snapshot — run forum_ingest.py on its raw capture; '
                          'its quotes were not checked')
            else:
                unreachable += 1
                results.append({'source_id': sid, 'url': url[:80],
                                'status': 'unreachable (reddit.com is never '
                                          'requested)', 'snapshot': None})
                emit_note(f'NOTE: {label(src)} unreachable (reddit.com is never '
                          'requested) — quotes not checked; to check them, '
                          'register the thread with forum_ingest.py')
            continue
        if not url.startswith('http'):
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (non-http)',
                            'snapshot': None})
            emit_note(f'NOTE: {label(src)} skipped (non-http locator) — '
                      'nothing to fetch')
            continue
        body, code, exc = fetch(url)
        net_attempts += 1
        if exc is not None and is_network_error(exc):
            net_failures += 1
        if 200 <= code < 300 and body:
            # The live fetch is the source of a new snapshot: the page
            # text is saved before the quotes are checked against it.
            page = page_text(body)
            row = None
            write_err = None
            if sid:
                row, write_err = write_snapshot(args.dir, sid, url, page)
            if row is not None:
                snapshots_saved += 1
                check_quotes(src, sid, page, row['file'])
            else:
                if write_err is not None:
                    emit_note(f'NOTE: {label(src)} snapshot could not be '
                              f'saved ({write_err}) — quotes still checked '
                              'against the live page')
                check_quotes(src, sid, page, None)
        else:
            reason = f'HTTP {code}' if code != -1 else _reason(exc)
            saved = read_snapshot(args.dir, sid)
            if saved is not None:
                # A saved copy covers the source: its quotes are checked
                # against the snapshot, so it is checked, not unreachable.
                snapshot_checked += 1
                emit_note(f'NOTE: {label(src)} fetch failed ({reason}) — '
                          'quotes checked against the saved snapshot')
                check_quotes(src, sid, saved, snapshot_rel_path(sid))
            else:
                unreachable += 1
                results.append({'source_id': sid, 'url': url[:80],
                                'status': f'unreachable ({reason})',
                                'snapshot': None})
                emit_note(f'NOTE: {label(src)} unreachable ({reason}) — '
                          'quotes not checked')

    report = {
        'run_dir': os.path.abspath(args.dir),
        'sources_checked': len(check_list),
        'reachable': (len(check_list) - unreachable - snapshot_checked
                      - len(forum_missing)),
        'unreachable': unreachable,
        'skipped_short_quotes': skipped_short,
        'fidelity_misses': len(misses),
        'miss_ids': misses,
        'detail': results,
        'snapshots_saved': snapshots_saved,
        'snapshot_checked': snapshot_checked,
    }
    if display is not None:
        report['cited_only'] = True
        report['uncited'] = uncited

    # Exit order (E2-R1/E2-R5): a defect the network cannot explain keeps
    # exit 1; then the no-network result (exit 4) replaces every other
    # outcome, exactly as in verify_citations.py -- but only when no
    # snapshot covered a checked source: a covered source's quotes were
    # checked, so "citations could not be checked" would be false and the
    # covered/uncovered split is a NOTE instead; then today's rules.
    all_fetches_net_failed = no_network(net_attempts, net_failures)
    hit_no_network = (not missing_ids and not forum_missing
                      and snapshot_checked == 0 and all_fetches_net_failed)
    if hit_no_network:
        report['no_network'] = True

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        summary = (f"--- {report['reachable']} reachable / {unreachable} "
                   f"unreachable / {len(misses)} misses / "
                   f"{skipped_short} skipped (short quotes)")
        if snapshot_checked:
            summary += f" / {snapshot_checked} checked against snapshots"
        if snapshots_saved:
            summary += f" / {snapshots_saved} snapshots saved"
        if display is not None:
            summary += f" / {uncited} uncited (not checked)"
        print(summary)

    for num, _sid in sorted(missing_ids, key=lambda t: str(t[0])):
        emit_note(f'ERROR: display number [{num}] names a source that is not '
                  'registered in sources.jsonl — re-run the numbering steps '
                  '(quality-gates.md#phase-8-gate-chain, steps 1-5)')
    if hit_no_network:
        emit_note(NO_NETWORK_NOTE)
        sys.exit(NO_NETWORK_EXIT)
    if all_fetches_net_failed and snapshot_checked > 0:
        emit_note(
            f'NOTE: no network, but {snapshot_checked} of {len(check_list)} '
            f'checked sources were covered by saved snapshots — their '
            f'quotes were checked against the saved copies; {unreachable} '
            f'had no snapshot and were not checked. This is not the '
            f'no-network result: citations were partially checked. Deliver '
            f'the report and tell the user which quotes were verified from '
            f'the saved copies.')
    if missing_ids or forum_missing:
        sys.exit(1)
    if misses:
        sys.exit(1)
    if not sources:
        print('no sources to verify: nothing was checked', file=sys.stderr)
        sys.exit(1)
    if check_list and unreachable == len(check_list):
        sys.exit(2)
    sys.exit(0)


if __name__ == '__main__':
    main()
