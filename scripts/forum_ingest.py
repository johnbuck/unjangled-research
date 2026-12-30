#!/usr/bin/env python3
# unjangled-research: forum ingest. Locally authored. Stdlib only, Python 3.10+.
"""
forum_ingest.py -- turn one saved Reddit thread into a forum source: the
harness saves an archive's answers as files, this command reads them and
writes one sources.jsonl row with provenance, one readable snapshot
(snapshots/<source_id>.txt, the file quotes are checked against) with its
ledger row, and an unchanged copy of each capture file beside it. It makes
no network request.

Usage:
    python3 scripts/forum_ingest.py --dir <run_dir> --archive <id> \\
        --capture <post.json> --capture <comments.json> \\
        --query "<requests used>" --retrieved-at <ISO 8601 UTC> [--refresh]

Exit codes:
    0  the thread is saved, or was already saved (one JSON object)
    1  unknown archive id, damaged capture, capture set with no post,
        another archive than the first ingest, unusable run folder,
        malformed store or failed write (one {"error": ...} line)
    2  a missing or malformed flag (argparse convention)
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
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urlparse

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from citation_manager import (build_source_row, canonicalize_locator,  # noqa: E402
                              compute_source_id)
from forum_sources import (FORUM_TYPE, completed_row, is_reddit_url,  # noqa: E402
                           read_thread_records, thread_key, without_archive_address)
from jsonl_helpers import (append_jsonl, fail_json, is_source_id,  # noqa: E402
                           read_jsonl_guarded, require_run_dir)
from verify_citations_v2 import (SNAPSHOT_LEDGER, SNAPSHOTS_DIR,  # noqa: E402
                                 read_snapshot, snapshot_rel_path,
                                 write_snapshot)

SITE = 'https://www.reddit.com'
SETTLING = timedelta(hours=48)
WITHHELD = 'withheld: under 48 hours old at retrieval'

_ID_RE = re.compile(r'^[a-z0-9]+$', re.IGNORECASE)
_SUBREDDIT_RE = re.compile(r'^[A-Za-z0-9_-]+$')
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_RETRIEVED_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|\+00:00)$')


class CaptureError(Exception):
    """A capture set that cannot become a thread: the file and why."""

    def __init__(self, file: str, reason: str):
        super().__init__(f'{file}: {reason}')
        self.file, self.reason = file, reason


# ---------------------------------------------------------------------------
# Adapters: the only code that reads an archive's field names
# ---------------------------------------------------------------------------

def _text(value) -> str:
    """A field as storable text: entities decoded (the archives keep
    '&gt;' and '&amp;'), CRLF folded, unpaired surrogates replaced."""
    if not isinstance(value, str):
        return ''
    value = unescape(value).replace('\r\n', '\n').replace('\r', '\n')
    return value.encode('utf-8', 'replace').decode('utf-8').strip()


def _line(value) -> str:
    """A field that must stay on one line."""
    return ' '.join(_text(value).split())


def _number(value) -> "int | None":
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _created(value) -> "int | None":
    """created_utc as epoch seconds: a number or a numeric string."""
    if isinstance(value, bool):
        return None
    try:
        seconds = int(float(value))
        datetime.fromtimestamp(seconds, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return seconds


def _bare(value) -> "str | None":
    """An id without its 't1_' / 't3_' kind prefix, or None."""
    if not isinstance(value, str):
        return None
    value = value.split('_', 1)[1] if value[:3] in ('t1_', 't3_') else value
    return value.lower() if _ID_RE.match(value) else None


def _path(value, *ids) -> "str | None":
    """A record's permalink path when it names these ids (post, then
    comment), else None: the caller builds it instead."""
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    if value.startswith(SITE + '/'):
        value = value[len(SITE):]
    if not value.startswith('/r/') or '?' in value or '#' in value:
        return None
    parts = value.strip('/').split('/')
    if len(parts) < 4 or parts[0] != 'r' or parts[2] != 'comments' \
            or parts[3].lower() != ids[0]:
        return None
    if len(ids) > 1 and parts[-1].lower() != ids[1]:
        return None
    return value


def _crosspost_of(post: dict) -> "str | None":
    """The original post's address when this one is a crosspost."""
    parent = _bare(post.get('crosspost_parent'))
    if parent is None:
        return None
    listed = post.get('crosspost_parent_list')
    for original in listed if isinstance(listed, list) else []:
        path = (_path(original.get('permalink'), parent)
                if isinstance(original, dict) else None)
        if path:
            return SITE + path
    return f'{SITE}/comments/{parent}/'


def arctic_shift_thread(documents: list) -> dict:
    """The thread model from Arctic Shift-shaped answers (the live API and
    the local archive store): ``documents`` is [(file, parsed JSON)] in
    --capture order, each {"data": [records]}."""
    posts: dict = {}
    comments: dict = {}
    for name, doc in documents:
        records = doc.get('data') if isinstance(doc, dict) else None
        if not isinstance(records, list):
            error = doc.get('error') if isinstance(doc, dict) else None
            raise CaptureError(name, f'the archive answered with an error: {_line(error)}'
                               if error else 'no "data" list of records')
        for record in records:
            if not isinstance(record, dict):
                raise CaptureError(name, 'a record is not a JSON object')
            rid = _bare(record.get('id'))
            if rid is None:
                raise CaptureError(name, 'a record has no usable "id"')
            if 'link_id' in record or 'body' in record:
                comments.setdefault(rid, (name, record))
            elif 'title' in record:
                posts.setdefault(rid, (name, record))
            else:
                raise CaptureError(name, f'record {rid} is neither a post nor a comment')
    files = ', '.join(name for name, _doc in documents)
    if not posts:
        raise CaptureError(files, 'no post in the capture; save the post\'s '
                                  'answer too and pass it with --capture')
    if len(posts) > 1:
        extra = list(posts.values())[1][0]
        raise CaptureError(extra, 'more than one post; one capture set is one thread')
    post_id, (post_file, post) = next(iter(posts.items()))
    subreddit = _line(post.get('subreddit'))
    if not _SUBREDDIT_RE.match(subreddit):
        raise CaptureError(post_file, 'the post names no usable "subreddit"')

    items = []
    for rid, (name, record) in comments.items():
        if _bare(record.get('link_id')) != post_id:
            raise CaptureError(name, f'comment {rid} belongs to another thread')
        items.append({
            'kind': 'comment', 'id': rid,
            'handle': _line(record.get('author')) or None,
            'created_utc': _created(record.get('created_utc')),
            'parent': _bare(record.get('parent_id')),
            'body': _text(record.get('body')),
            'score': _number(record.get('score')), 'replies': None,
            'permalink': _path(record.get('permalink'), post_id, rid),
        })
    link = _line(post.get('url'))
    body = _text(post.get('selftext'))
    if link.startswith('http') and not is_reddit_url(link):
        body = f'link: {link}' + (f'\n\n{body}' if body else '')
    return {
        'subreddit': subreddit.lower(),
        'post_id': post_id,
        'crosspost_of': _crosspost_of(post),
        'title': _line(post.get('title')),
        'post': {
            'kind': 'post', 'id': post_id,
            'handle': _line(post.get('author')) or None,
            'created_utc': _created(post.get('created_utc')),
            'parent': None,
            'body': body,
            'score': _number(post.get('score')),
            'replies': _number(post.get('num_comments')),
            'permalink': _path(post.get('permalink'), post_id),
        },
        'comments': items,
    }


def _base36(number: int) -> str:
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    text = ''
    while number:
        number, rest = divmod(number, 36)
        text = digits[rest] + text
    return text or '0'


def pullpush_thread(documents: list) -> dict:
    """The thread model from PullPush answers. Its documented records use
    Reddit's field names, as Arctic Shift's do; older Pushshift-style ones
    give ``link_id`` and ``parent_id`` as the id's plain number."""
    def with_text_ids(record):
        if not isinstance(record, dict):
            return record
        return {key: _base36(value) if key in ('link_id', 'parent_id')
                and _number(value) is not None and value > 0 else value
                for key, value in record.items()}

    read = []
    for name, doc in documents:
        if isinstance(doc, dict) and isinstance(doc.get('data'), list):
            doc = {**doc, 'data': [with_text_ids(r) for r in doc['data']]}
        read.append((name, doc))
    return arctic_shift_thread(read)


# archive id -> (display name, parse function).
ADAPTERS = {
    'arctic_shift_local': ('Arctic Shift downloads, local copy', arctic_shift_thread),
    'arctic_shift': ('Arctic Shift', arctic_shift_thread),
    'pullpush': ('PullPush', pullpush_thread),
}


# ---------------------------------------------------------------------------
# Common code: no archive field or id below
# ---------------------------------------------------------------------------

def read_captures(paths: list) -> list:
    """[(path, bytes, parsed JSON)] in flag order; exit 1 naming a file
    that cannot be read or is not JSON."""
    captures = []
    for path in paths:
        try:
            with open(path, 'rb') as f:
                data = f.read()
            captures.append((path, data, json.loads(data.decode('utf-8-sig'))))
        except OSError as exc:
            fail_json(f'{path} could not be read ({exc.strerror or exc}); nothing written')
        except (ValueError, RecursionError):
            fail_json(f'{path} is not valid JSON; nothing written')
    return captures


def data_range(captures: list) -> "tuple[str | None, str | None]":
    """The date range the first capture that states one gives beside its
    records; (None, None) when none does."""
    for _path_, _data, doc in captures:
        stated = doc.get('data_range') if isinstance(doc, dict) else None
        if isinstance(stated, dict):
            first, through = stated.get('first'), stated.get('through')
            if all(isinstance(d, str) and _DATE_RE.match(d) for d in (first, through)):
                return first, through
    return None, None


def _stamp(seconds: "int | None") -> str:
    if seconds is None:
        return 'unknown'
    return datetime.fromtimestamp(seconds, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def unsettled(item: dict, retrieved: datetime) -> bool:
    """True while the item's score and comment count are not final: under
    48 hours old at retrieval, or of unknown age."""
    if item['created_utc'] is None:
        return True
    return retrieved - datetime.fromtimestamp(item['created_utc'], timezone.utc) < SETTLING


def comments_line(thread: dict, young: bool) -> "tuple[str, bool | None]":
    """The snapshot's statement of which comments it holds, and whether
    the thread is partial (None when the post's count cannot say)."""
    held, total = len(thread['comments']), thread['post']['replies']
    if young:
        return (f'comments: {held} returned (total withheld: the post is under '
                '48 hours old at retrieval)'), None
    if total is None:
        return f'comments: {held} returned (total unknown: the capture states none)', None
    if held < total:
        return (f'comments: {held} of {total} returned (partial thread: the archive '
                'returned only the comments listed below)'), True
    if held == total:
        return f'comments: {held} of {total} returned (complete)', False
    return f'comments: {held} returned (the post counts {total})', False


def item_header(item: dict, thread_url: str, young: bool) -> str:
    fields = [f'[{item["kind"]}]', f'id={item["id"]}',
              f'created={_stamp(item["created_utc"])}',
              f'handle={item["handle"] or "unknown"}']
    counts = [('score', item['score'])]
    if item['kind'] == 'post':
        counts.append(('replies', item['replies']))
    for name, value in counts:
        if young:
            fields.append(f'{name} {WITHHELD}')
        else:
            fields.append(f'{name}={value if value is not None else "unknown"}')
    parent = item['parent'] or ('none' if item['kind'] == 'post' else 'unknown')
    if item['permalink']:
        link = SITE + item['permalink']
    else:
        link = thread_url if item['kind'] == 'post' else f'{thread_url}{item["id"]}/'
    fields += [f'parent={parent}', f'permalink={link}']
    return ' '.join(fields)


def render_snapshot(thread: dict, thread_url: str, archive: str, archive_name: str,
                    retrieved_at: str, raw: list) -> "tuple[str, dict]":
    """The snapshot text and {'comments', 'partial', 'unsettled_items'}.
    ``raw`` is [(relative file, sha256)] of this write's captures."""
    retrieved = datetime.fromisoformat(retrieved_at.replace('Z', '+00:00'))
    post = thread['post']
    subreddit = thread_url.split('/r/', 1)[1].split('/', 1)[0]
    held, partial = comments_line(thread, unsettled(post, retrieved))
    lines = ['Reddit thread archive snapshot',
             f'thread: {thread_url}',
             f'title: {thread["title"]}',
             f'subreddit: r/{subreddit}',
             *([f'crosspost of: {thread["crosspost_of"]}']
               if thread.get('crosspost_of') else []),
             f'archive: {archive_name} ({archive})',
             f'retrieved: {retrieved_at}']
    lines += [f'raw capture: {name} sha256={digest}' for name, digest in raw]
    lines.append(held)
    young_items = 0
    for item in [post] + thread['comments']:
        young = unsettled(item, retrieved)
        young_items += young
        lines += ['', item_header(item, thread_url, young)]
        if item['body']:
            lines += ['', item['body']]
    stats = {'comments': len(thread['comments']), 'partial': partial,
             'unsettled_items': young_items}
    return '\n'.join(lines) + '\n', stats


def store_raw(run_dir: str, source_id: str, captures: list) -> list:
    """Copy each capture, byte for byte, to the next free
    snapshots/<source_id>.raw.<n>.json; [(relative file, sha256)]."""
    folder = os.path.join(run_dir, SNAPSHOTS_DIR)
    os.makedirs(folder, exist_ok=True)
    numbered = re.compile(re.escape(source_id) + r'\.raw\.(\d+)\.json$')
    found = [int(m.group(1)) for m in map(numbered.match, os.listdir(folder)) if m]
    number = max(found, default=0)
    written = []
    for _path_, data, _doc in captures:
        number += 1
        name = f'{source_id}.raw.{number}.json'
        with open(os.path.join(folder, name), 'xb') as f:
            f.write(data)
        written.append((f'{SNAPSHOTS_DIR}/{name}', hashlib.sha256(data).hexdigest()))
    return written


def _names_the_thread(url: str) -> bool:
    """True for a thread's own address, not a single comment's."""
    return len(urlparse(url.strip()).path.strip('/').split('/')) <= 5


def ingest(run_dir: str, archive: str, paths: list, query: str,
           retrieved_at: str, refresh: bool = False) -> dict:
    """Save one thread; the JSON object the command prints. Every refusal
    exits 1 before anything is written."""
    if archive not in ADAPTERS:
        fail_json(f'unknown archive "{archive}"; known: {", ".join(sorted(ADAPTERS))}; '
                  'nothing written')
    archive_name, parse = ADAPTERS[archive]
    # the run folder travels; the user's archive address does not go with it
    query = without_archive_address(query, every_url=True) or 'request not recorded'
    require_run_dir(run_dir)
    captures = read_captures(paths)
    try:
        thread = parse([(path, doc) for path, _data, doc in captures])
    except CaptureError as exc:
        fail_json(f'{exc}; nothing written')

    post = thread['post']
    path = post['permalink'] or f'/r/{thread["subreddit"]}/comments/{thread["post_id"]}/'
    raw_url = SITE + path.rstrip('/') + '/'
    canonical = canonicalize_locator(raw_url)
    source_id = compute_source_id(canonical)

    sources = read_jsonl_guarded(os.path.join(run_dir, 'sources.jsonl'),
                                 'forum_ingest', require=('source_id',))
    # any row for this thread, whatever it was registered as, is completed
    # rather than joined by a second row for the same page
    key = (thread['subreddit'], thread['post_id'])
    matching = [s for s in sources
                if key in (thread_key(s.get('canonical_locator')), thread_key(s.get('raw_url')))]
    row = next((s for s in matching if s.get('source_type') == FORUM_TYPE),
               matching[0] if matching else None)
    if row is not None:
        source_id, canonical = row['source_id'], row.get('canonical_locator')
        if not is_source_id(source_id):
            fail_json(f'the registered row for this thread has the source_id '
                      f'{source_id!r}, which is not a 16-hex id; fix sources.jsonl; '
                      'nothing written')
        # the row's own slug stays, unless its address is one comment's
        raw_url = next((u.rstrip('/') + '/' for u in (row.get('raw_url'), canonical)
                        if thread_key(u) == key and _names_the_thread(u)), raw_url)
    elif any(s['source_id'] == source_id for s in sources):
        fail_json(f'{raw_url} has the source_id of a row for another page; fix '
                  'sources.jsonl; nothing written')

    ledger = read_jsonl_guarded(os.path.join(run_dir, SNAPSHOT_LEDGER), 'forum_ingest')
    current = completed_row(row, read_thread_records(run_dir)) if row else {}
    provenance = current.get('provenance')
    if not isinstance(provenance, dict):
        provenance = {}
    # a row that says nothing of an archive has no thread saved yet, whatever
    # page text an earlier check may have stored for it
    saved = (any(r.get('source_id') == source_id for r in ledger)
             and read_snapshot(run_dir, source_id) is not None
             and bool(row is None or provenance))
    result ={'status': 'reused' if row is not None else 'registered',
              'source_id': source_id, 'canonical_locator': canonical,
              'snapshot_file': snapshot_rel_path(source_id)}
    if saved and not refresh:
        stated = [provenance.get('data_first'), provenance.get('data_through')]
        result.update(snapshot='kept', comments=None, partial=None,
                      unsettled_items=None,
                      raw_files=provenance.get('raw_files', []),
                      data_range=stated if all(stated) else None)
        return result
    if provenance.get('archive', archive) != archive:
        fail_json(f'this thread was first saved from "{provenance["archive"]}"; its row '
                  'keeps that provenance, so save it again with --archive '
                  f'{provenance["archive"]}; nothing written')

    first, through = data_range(captures)
    try:
        raw = store_raw(run_dir, source_id, captures)
        text, stats = render_snapshot(thread, raw_url, archive, archive_name,
                                      retrieved_at, raw)
        created = post['created_utc']
        published = _stamp(created)[:10] if created is not None else None
        details = {
            'title': thread['title'],
            'year': published[:4] if published else None,
            'published_at': published,
            'provenance': {
                'archive': archive, 'archive_name': archive_name,
                'query': query, 'retrieved_at': retrieved_at,
                'data_first': first, 'data_through': through,
                'raw_sha256': [digest for _name, digest in raw],
                'raw_files': [name for name, _digest in raw],
            },
        }
        # sources.jsonl is never rewritten: what a row registered first lacks
        # goes beside the snapshot, in its ledger row
        written, problem = write_snapshot(
            run_dir, source_id, raw_url, text, fetched_at=retrieved_at,
            thread=details if row is not None and not provenance else None)
        if written is None:
            fail_json(f'the snapshot could not be saved ({problem})')
        if row is None:
            append_jsonl(os.path.join(run_dir, 'sources.jsonl'), build_source_row(
                source_id, canonical, raw_url, source_type=FORUM_TYPE, **details))
    except OSError as exc:
        fail_json(f'--dir {run_dir} could not be written ({exc.strerror or exc})')
    result.update(snapshot='refreshed' if saved else 'written',
                  raw_files=[name for name, _digest in raw],
                  data_range=[first, through] if first else None, **stats)
    return result


def _retrieval_time(value: str) -> str:
    """--retrieved-at as 'YYYY-MM-DDTHH:MM:SSZ'."""
    try:
        if not _RETRIEVED_RE.match(value):
            raise ValueError
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise argparse.ArgumentTypeError(
            f'"{value}" is not ISO 8601 UTC, like 2026-12-28T09:30:00Z')
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def _not_blank(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError('must not be empty')
    return value.encode('utf-8', 'replace').decode('utf-8').strip()


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='forum_ingest',
        description='Forum ingest for unjangled-research: save one Reddit thread, '
                    'from the\narchive answers already on disk, as a forum source '
                    'with a snapshot\nquotes can be checked against. No request is made.',
        epilog="""\
Give one --capture per saved answer of one thread, unedited: the post's
answer and the comments' answer (further comment pages too). The request
used and the time the archive answered go in --query and --retrieved-at.

A thread already saved is reused and its first copy kept. --refresh writes
the snapshot again from new captures of the same archive; the source row
is never rewritten.

Example:
  python3 scripts/forum_ingest.py --dir <run_dir> --archive arctic_shift_local \\
    --capture post.json --capture comments.json \\
    --query "posts/ids?ids=abc123; comments/search?link_id=abc123&limit=25000" \\
    --retrieved-at 2026-12-28T09:30:00Z

Exit codes:
  0  saved, or already saved: one JSON object (status, source_id,
     canonical_locator, snapshot, snapshot_file, comments, partial,
     unsettled_items, raw_files, data_range)
  1  unknown archive id, damaged capture, no post, a refresh from another
     archive, unusable run folder, malformed store or failed write
  2  a missing or malformed flag (argparse convention)
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='Run directory')
    ap.add_argument('--archive', required=True,
                    help='Which archive answered: ' + ', '.join(sorted(ADAPTERS)))
    ap.add_argument('--capture', required=True, action='append', metavar='FILE',
                    help='A saved answer of the thread; repeat for each file')
    ap.add_argument('--query', required=True, type=_not_blank,
                    help='The request or requests that returned the captures')
    ap.add_argument('--retrieved-at', required=True, type=_retrieval_time,
                    help='When the archive answered, ISO 8601 UTC')
    ap.add_argument('--refresh', action='store_true',
                    help='Write the snapshot again from these captures')
    ap.add_argument('--json', action='store_true',
                    help='Accepted; the output is JSON either way')
    args = ap.parse_args()
    print(json.dumps(ingest(args.dir, args.archive, args.capture, args.query,
                            args.retrieved_at, args.refresh)))


if __name__ == '__main__':
    main()
