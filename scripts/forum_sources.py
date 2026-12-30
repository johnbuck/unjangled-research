"""Shared rules for forum (Reddit) sources.

One home for what the ingest command, the registry, the gates and the
trace must agree on: which thread a locator names, which sources are never
requested, what a provenance object holds, and how a forum source's entry
reads. The label and provenance wording live here only.

Internal module of unjangled-research: run with --help for the note.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import urlparse

FORUM_TYPE = 'forum'
LEADS_FILE = 'leads.jsonl'

_THREAD_PATH_RE = re.compile(r'^/r/([^/]+)/comments/([a-z0-9]+)(?:/|$)', re.IGNORECASE)
_PROVENANCE_KEYS = ('archive', 'archive_name', 'query', 'retrieved_at',
                    'data_first', 'data_through', 'raw_sha256', 'raw_files')
_ARCHIVE_ID_RE = re.compile(r'^[a-z0-9_]+$')
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_SHA_RE = re.compile(r'^[0-9a-f]{64}$')
RAW_FILE_RE = re.compile(r'^snapshots/[0-9a-f]{16}\.raw\.[1-9]\d*\.json$')

FORUM_LABEL = 'Forum source, not fully corroborated'
PROVENANCE_PREFIX = 'Archive: '

_SUBREDDIT_PATH_RE = re.compile(r'^/r/([A-Za-z0-9_-]+)/')
_SCHEME_RE = re.compile(r'\b[A-Za-z][A-Za-z0-9+.-]*://')
# Characters that would end the quoted title, read as a citation marker, open
# a markdown link or be taken as markdown emphasis inside a source entry.
_TITLE_MARKS = str.maketrans({'"': "'", '\u201c': "'", '\u201d': "'",
                              '[': '(', ']': ')', '`': "'", '*': '\u2217'})
_ENTRY_LINE_RE = re.compile(r'^[ \t]*(?:[-*][ \t]+)?\[\d+\][ \t]+(.*)$', re.MULTILINE)


def host_of(url) -> str:
    """The lower-cased host of a URL, '' when it has none."""
    if not isinstance(url, str):
        return ''
    try:
        return (urlparse(url.strip()).hostname or '').rstrip('.')
    except ValueError:
        return ''


def is_reddit_url(url) -> bool:
    """True for reddit.com and redd.it (short links and media) and their
    subdomains."""
    host = host_of(url)
    return any(host == domain or host.endswith('.' + domain)
               for domain in ('reddit.com', 'redd.it'))


def thread_key(locator) -> "tuple[str, str] | None":
    """(subreddit, post id) in lower case for a Reddit thread or comment
    permalink, whatever its title slug; None for anything else."""
    if not is_reddit_url(locator):
        return None
    m = _THREAD_PATH_RE.match(urlparse(locator.strip()).path)
    return (m.group(1).lower(), m.group(2).lower()) if m else None


def is_never_fetched(src: dict) -> bool:
    """True for a source no script may request: any row on reddit.com or
    redd.it."""
    return is_reddit_url(src.get('raw_url') or src.get('canonical_locator'))


def is_forum_source(src: dict) -> bool:
    """A forum row with a Reddit address, the only rows the archive rules
    apply to. A forum row for any other site is an ordinary web page."""
    return src.get('source_type') == FORUM_TYPE and is_never_fetched(src)


def read_thread_records(run_dir: str) -> "dict[str, dict]":
    """{source_id: thread record} from the snapshot ledger. forum_ingest.py
    writes one beside the snapshot of a row that was registered first, since
    the source registry is never rewritten. A ledger that cannot be read
    gives none."""
    records = {}
    try:
        with open(os.path.join(run_dir, 'snapshots.jsonl'), encoding='utf-8') as f:
            lines = f.read().split('\n')
    except (OSError, UnicodeDecodeError):
        return records
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get('source_id'), str) \
                and isinstance(row.get('thread'), dict):
            records[row['source_id']] = row['thread']
    return records


def completed_row(src: dict, records: dict) -> dict:
    """A Reddit row with no provenance, read as the forum source its thread
    record says it is; the row's own title and date stand where it has them.
    Every other row comes back as it is."""
    if not is_never_fetched(src):
        return src
    if src.get('source_type') == FORUM_TYPE and isinstance(src.get('provenance'), dict):
        return src
    record = records.get(src.get('source_id'))
    if not record or provenance_problem(record.get('provenance')):
        return src
    row = dict(src, source_type=FORUM_TYPE, provenance=record['provenance'])
    for key in ('title', 'year', 'published_at'):
        if not row.get(key) and record.get(key):
            row[key] = record[key]
    return row


def provenance_line(src: dict) -> str:
    """'Archive: <name>, data <first> to <through>, retrieved <date>'; the
    data clause only when the row states a range."""
    stated = src.get('provenance')
    stated = stated if isinstance(stated, dict) else {}
    parts = [PROVENANCE_PREFIX
             + str(stated.get('archive_name') or stated.get('archive') or 'not recorded')]
    first, through = stated.get('data_first'), stated.get('data_through')
    if first and through:
        parts.append(f'data {first} to {through}')
    parts.append(f'retrieved {str(stated.get("retrieved_at") or "")[:10] or "not recorded"}')
    return ', '.join(parts)


def forum_note(src: dict, corroborated: bool = False) -> str:
    """The sentences a forum source's entry carries: the label while the
    source is not corroborated, then the provenance line."""
    sentences = [] if corroborated else [FORUM_LABEL]
    sentences.append(provenance_line(src))
    return ' '.join(f'{s}.' for s in sentences)


def _entry_title(title) -> str:
    """A thread title as it can stand inside an entry's quoted title: one
    line, no link scheme, no inner quotes, square brackets or markdown marks.
    The snapshot keeps the title as posted."""
    text = _SCHEME_RE.sub('', ' '.join(str(title or '').split()))
    return text.translate(_TITLE_MARKS).rstrip('. ') or 'Untitled'


def forum_entry(number: int, src: dict, corroborated: bool = False) -> str:
    """[N] "Title". r/<sub>, <date>. <label and provenance> <permalink>.
    No handle: the row's authors are never read."""
    url = str(src.get('raw_url') or src.get('canonical_locator') or '').strip()
    origin = str(src.get('published_at') or '')[:10] or 'n.d.'
    for locator in (src.get('canonical_locator'), url):
        if is_reddit_url(locator):
            m = _SUBREDDIT_PATH_RE.match(urlparse(locator.strip()).path)
            if m:
                origin = f'r/{m.group(1)}, {origin}'
                break
    return (f'[{number}] "{_entry_title(src.get("title"))}". {origin.rstrip(".")}. '
            f'{forum_note(src, corroborated)} {url}').rstrip()


def is_forum_entry(text: str) -> bool:
    """True for the text after '[N]' of an entry forum_entry wrote."""
    text = text.strip()
    return (text.startswith('"') and PROVENANCE_PREFIX in text
            and 'retrieved ' in text and is_reddit_url(text.split()[-1]))


def split_forum_note(after_title: str) -> "tuple[str, str]":
    """(subreddit and date, label and provenance sentences) of the text that
    follows a forum entry's title, its link removed. The sentences come back
    unchanged: the render model carries them as the source's note."""
    text = after_title.strip().lstrip('.').strip()
    starts = [i for i in (text.find(FORUM_LABEL), text.find(PROVENANCE_PREFIX)) if i >= 0]
    start = min(starts, default=len(text))
    return text[:start].strip(' .'), text[start:].strip()


_COVERAGE_NOTE = (r'Reddit was searched in a local copy of the Arctic Shift downloads, '
                  r'which ends on \d{4}-\d{2}-\d{2}\. Nothing later was searched\.')
_HELD_NOTE = r'r/[A-Za-z0-9_-]+ is held there from \d{4}-\d{2}-\d{2} only\.'
# the lines reference/reddit-archives.md has a report carry, each a whole line
_RUN_NOTE_RE = re.compile(
    r'^[ \t]*(?:[-*][ \t]+)?(?:'
    # a post id and nothing a thread's author wrote: no title can ride in
    r'Not cited: thread [0-9a-z]{1,13} \(r/[A-Za-z0-9_-]+\) - no archive returned it\.?'
    r'|Reddit was not searched: no archive answered\.'
    rf'|{_COVERAGE_NOTE}(?: {_HELD_NOTE})*'
    rf'|{_HELD_NOTE}'
    r')[ \t\r]*$', re.MULTILINE)
# The table of subreddits searched: its exact header, then rows that hold
# a name and a count and nothing else.
_SEARCHED_TABLE_RE = re.compile(
    r'^[ \t]*\|[ \t]*Subreddit searched[ \t]*\|[ \t]*Threads cited[ \t]*\|[ \t\r]*\n'
    r'[ \t]*\|[ \t]*:?-+:?[ \t]*\|[ \t]*:?-+:?[ \t]*\|[ \t\r]*$'
    r'(?:\n[ \t]*\|[ \t]*r/[A-Za-z0-9_-]+[ \t]*\|[ \t]*\d+[ \t]*\|[ \t\r]*$)*',
    re.MULTILINE)


def without_searched_table(text: str) -> str:
    """``text`` with the table of subreddits searched blanked: rows of
    names and counts are neither a claim nor prose to measure."""
    return _SEARCHED_TABLE_RE.sub('', text)


def without_forum_entries(text: str) -> str:
    """``text`` with the forum source entries, the run's Reddit note lines
    and the table of subreddits searched blanked, for the checks they are
    no part of: a thread's title is the poster's text, not an unfinished
    report, and a note about what was or was not searched is not a claim
    to cite."""
    text = _ENTRY_LINE_RE.sub(
        lambda m: '' if is_forum_entry(m.group(1)) else m.group(0), text)
    return without_searched_table(_RUN_NOTE_RE.sub('', text))


def read_leads(run_dir: str) -> "tuple[list[dict], str | None]":
    """(rows of the run's leads.jsonl, None), or ([], why they cannot be
    read). A missing file is no leads; a damaged one is treated the same
    way, so it never blocks: every forum source is then not corroborated."""
    path = os.path.join(run_dir, LEADS_FILE)
    try:
        with open(path, encoding='utf-8') as f:
            lines = f.read().split('\n')
    except FileNotFoundError:
        return [], None
    except (OSError, UnicodeDecodeError) as exc:
        return [], f'{path}: cannot be read ({type(exc).__name__})'
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict):
            return [], f'{path}: line {number} is not a JSON object'
        rows.append(row)
    return rows, None


def latest_leads(rows: list) -> "dict[str, list[dict]]":
    """{forum source_id: the latest row of each of its leads}."""
    latest = {}
    for row in rows:
        source_id, lead_id = row.get('source_id'), row.get('lead_id')
        if isinstance(source_id, str) and isinstance(lead_id, str):
            latest[source_id, lead_id] = row
    grouped: "dict[str, list[dict]]" = {}
    for (source_id, _lead_id), row in latest.items():
        grouped.setdefault(source_id, []).append(row)
    return grouped


def can_corroborate(src: dict) -> bool:
    """A source a found lead may name: not a forum row of any site, and not
    a Reddit page."""
    return src.get('source_type') != FORUM_TYPE and not is_never_fetched(src)


def _standing_primaries(run_dir: str) -> set:
    """The ids in the run's sources.jsonl a lead may still rest on."""
    found = set()
    try:
        with open(os.path.join(run_dir, 'sources.jsonl'), encoding='utf-8') as f:
            lines = f.read().split('\n')
    except (OSError, UnicodeDecodeError):
        return found
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get('source_id'), str) \
                and can_corroborate(row):
            found.add(row['source_id'])
    return found


def corroborated_source_ids(rows: list, run_dir: str) -> set:
    """The forum sources with at least one lead whose every lead was last
    recorded as found, with a primary source it names still registered."""
    standing = _standing_primaries(run_dir)

    def holds(lead: dict) -> bool:
        named = lead.get('primary_source_ids')
        return (lead.get('outcome') == 'found' and isinstance(named, list)
                and any(isinstance(i, str) and i in standing for i in named))

    return {source_id for source_id, leads in latest_leads(rows).items()
            if all(map(holds, leads))}


_URL_AUTHORITY_RE = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*://[^\s/?#"\'<>]*')
# whatever stands before an archive request's path: scheme, credentials, host
_BEFORE_REQUEST_RE = re.compile(
    r'(?:[A-Za-z][A-Za-z0-9+.-]*:)?(?://)?[^\s;,"\'=()<>/]*'
    r'(?=/(?:api/(?:posts|comments|status|subreddits)|reddit/search)\b)')


def _configured_address_re() -> "re.Pattern | None":
    """The user's REDDIT_ARCHIVE_URL however it is written, when it is set."""
    value = os.environ.get('REDDIT_ARCHIVE_URL', '').strip()
    if '://' in value:
        value = value.split('://', 1)[1]
    host = value.split('/', 1)[0].rsplit('@', 1)[-1]
    if not host:
        return None
    name, end = re.escape(host), r'(?![\w.-])'
    if '.' in host or ':' in host:
        pattern = (r'(?<![\w.@-])(?:[A-Za-z][A-Za-z0-9+.-]*://)?(?:[^\s/@]*@)?'
                   + name + end)
    else:
        # the name may be an ordinary word: it is the address only after "//",
        # before a port, or behind a password
        pattern = (rf'(?:(?:[A-Za-z][A-Za-z0-9+.-]*:)?//(?:[^\s/@]*@)?{name}(?::\d+)?'
                   rf'|(?<![\w.@-])(?:[^\s/@:=&?;,]+:[^\s/@]*@{name}(?::\d+)?'
                   rf'|{name}:\d+)){end}')
    return re.compile(pattern, re.IGNORECASE)


def without_archive_address(text: str, every_url: bool = False) -> str:
    """``text`` with the private archive's address taken out: the configured
    one, and any scheme, credentials and host before an archive request.
    ``every_url`` takes them off every URL, for text that only records
    requests."""
    configured = _configured_address_re()
    if every_url:
        text = _URL_AUTHORITY_RE.sub('', text)
    if configured:
        text = configured.sub('', text)
    return ' '.join(_BEFORE_REQUEST_RE.sub('', text).split())


def _is_timestamp(value) -> bool:
    if not isinstance(value, str) or 'T' not in value:
        return False
    try:
        datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
    except ValueError:
        return False
    return True


def provenance_problem(value) -> "str | None":
    """Why ``value`` is not a provenance object of source.schema.json, or
    None when it is one."""
    if not isinstance(value, dict):
        return 'provenance must be a JSON object'
    missing = [k for k in _PROVENANCE_KEYS if k not in value]
    extra = [k for k in value if k not in _PROVENANCE_KEYS]
    if missing or extra:
        return ('provenance needs exactly the keys ' + ', '.join(_PROVENANCE_KEYS)
                + (f'; missing: {", ".join(missing)}' if missing else '')
                + (f'; not allowed: {", ".join(extra)}' if extra else ''))
    if not (isinstance(value['archive'], str) and _ARCHIVE_ID_RE.match(value['archive'])):
        return 'provenance.archive must be a lower-case id like "arctic_shift"'
    for key in ('archive_name', 'query'):
        if not isinstance(value[key], str):
            return f'provenance.{key} must be a string'
    if not _is_timestamp(value['retrieved_at']):
        return 'provenance.retrieved_at must be an ISO 8601 date-time'
    for key in ('data_first', 'data_through'):
        day = value[key]
        if day is not None and not (isinstance(day, str) and _DATE_RE.match(day)):
            return f'provenance.{key} must be YYYY-MM-DD or null'
    for key, shape in (('raw_sha256', _SHA_RE), ('raw_files', RAW_FILE_RE)):
        items = value[key]
        if not isinstance(items, list) or not all(
                isinstance(i, str) and shape.match(i) for i in items):
            return f'provenance.{key} is not a list in the schema\'s shape'
    return None


if __name__ == '__main__':
    if '--help' in sys.argv[1:] or '-h' in sys.argv[1:]:
        print('NOTE: forum_sources.py is an internal module of unjangled-research, '
              'not a user command; see SKILL.md for the commands.')
        print('It holds the forum source rules that forum_ingest.py, the gates '
              'and the trace share.')
        sys.exit(0)
