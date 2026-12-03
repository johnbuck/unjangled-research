#!/usr/bin/env python3
# unjangled-research v3.5: the run library (index runs, find by topic).
# Locally authored. Stdlib only, Python 3.10+.
"""
library.py -- the run library for unjangled-research: index every past
run folder under a runs root into one JSON Lines file, and find related
runs by topic, so past work is findable without grepping the vault.

    python3 scripts/library.py index [--root PATH] [--out PATH]
    python3 scripts/library.py find --topic "TEXT" [--root PATH]
                                     [--limit N] [--json]
    python3 scripts/library.py status

index scans the folders directly under the runs root (the saved output
location's runs root by default -- <vault>/Research/ with a saved
Obsidian vault, ~/Documents/ without one; --root scans anywhere, the
repo's research/ included) and rewrites library.jsonl -- a rebuild,
never an incremental merge, so a stale index is repaired by re-running
index after runs are added, re-run or deleted. One row per folder that
holds a run's stores (run_manifest.json plus sources.jsonl):

    dir             run folder, relative to the runs root
    date            YYYYMMDD from the folder name (null when the name
                    carries no trailing date)
    query           the manifest's query
    format          the manifest's format (null on pre-intake runs)
    mode            the manifest's mode
    sources_count   rows in sources.jsonl
    report_path     report path relative to the runs root, from the
                    manifest's artifact_paths (null when none is
                    recorded)
    report_exists   whether the report is a file on disk at index time
    snapshots       true when snapshots.jsonl is present
    legacy          true when the manifest predates intake (no intake
                    object) -- fields derivable from the stores only

dir and report_path are stored relative to the runs root so the index
travels with the vault (an NFS vault mounts at different paths on
different machines); find resolves them against the runs root when
printing.

Folders with neither a manifest nor stores are not runs and are skipped
silently. A folder that looks like a run but is partial (exactly one of
the two missing) or malformed (an unreadable or non-object manifest, an
unparsable sources.jsonl, or a store line that is valid JSON but not an
object) is skipped with one NOTE naming the folder and the defect -- a
damaged store line by file, line number and JSON type -- never a
traceback. The default index location is the runs root's
library.jsonl; --out overrides. status prints the runs root and
index path as JSON.

find reads library.jsonl (rebuilding it first when none exists, or when
it is older than any folder under the runs root -- a new run makes the
index stale) and ranks rows by normalized token overlap: tokens are the
lowercase alphanumeric runs of each text minus a small stopword set of
common English function and question words (the, of, for, and, what,
how, ...), so a topic and a query that share only grammar words never
rank; a row's score is the share of the topic's tokens the row's query
contains. Only rows scoring above zero print; ties break by date,
newest first, then by dir name. Plain output is one line per run -- the
date, the query, and the report path resolved against the runs root
(the run folder when no report is recorded); --json prints the ranked
rows as stored,
their paths relative to the runs root. --limit caps the rows printed
(default 10). A corrupt index (unparsable lines, or lines that are not
JSON objects) is one ERROR naming the line and exit 1 -- re-run index
to rebuild it.

Exit codes:
    0  success
    1  unexpected error: unreadable or corrupt saved config, a runs
        root that is not an existing directory or cannot be read, an
        index that cannot be read or parsed, or a write failure
    2  command-line usage error (argparse convention)
    3  no output location saved yet, or the saved vault no longer
        exists -- ask the user and run scripts/output_location.py set,
        or pass --root
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

# The saved output location is output_location.py's own and the store
# read is the shared line-numbered reader: imported after the scripts
# dir is guaranteed on sys.path, the same insert pattern
# trace_citation.py uses so -I runs keep working.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from jsonl_helpers import StoreLineError, read_jsonl_objects  # noqa: E402
from output_location import (NotConfigured, VaultMissing, config_path,  # noqa: E402
                             load_config)

MANIFEST_NAME = 'run_manifest.json'
SOURCES_NAME = 'sources.jsonl'
SNAPSHOTS_NAME = 'snapshots.jsonl'
INDEX_NAME = 'library.jsonl'

_TOKEN_RE = re.compile(r'[a-z0-9]+')
# Dropped from tokenization on both sides (topic and query): the common
# English function and question words that appear in nearly every
# research question, so a topic and a query sharing only grammar words
# never rank (find's output feeds Phase 1 consulting, where noise
# crowding out signal is the failure that matters).
_STOPWORDS = frozenset((
    'a', 'about', 'an', 'and', 'any', 'are', 'as', 'at', 'be', 'been',
    'being', 'between', 'but', 'by', 'can', 'could', 'did', 'do',
    'does', 'for', 'from', 'had', 'has', 'have', 'how', 'i', 'in',
    'into', 'is', 'it', 'its', 'me', 'my', 'no', 'not', 'of', 'on',
    'or', 'our', 'should', 'than', 'that', 'the', 'their', 'them',
    'then', 'there', 'these', 'they', 'this', 'through', 'to', 'too',
    'us', 'was', 'we', 'were', 'what', 'when', 'where', 'which', 'who',
    'whom', 'whose', 'why', 'will', 'with', 'would', 'you', 'your',
))
# A clean YYYYMMDD stamp ends the name and is never preceded by another
# digit, so a 9-digit tail (run_202611011) yields no date, not a wrong one.
_TRAILING_DATE_RE = re.compile(r'(?<!\d)(\d{8})$')


def folder_date(name: str) -> "str | None":
    """The YYYYMMDD a run folder name ends with (the output-location
    layouts both stamp the folder with the run date), or None when the
    name carries no trailing date."""
    match = _TRAILING_DATE_RE.search(name)
    return match.group(1) if match else None


def tokenize(text: "str | None") -> set:
    """The topic/query token set: the lowercase alphanumeric runs of
    the text minus the stopword set -- deterministic, offline, no
    embeddings and no network."""
    return {token for token in _TOKEN_RE.findall((text or '').lower())
            if token not in _STOPWORDS}


def overlap_score(topic_tokens: set, query: "str | None") -> float:
    """The share of the topic's tokens the query contains (0.0 when the
    topic has no tokens). Normalized by the topic so a short topic that
    a long query fully covers still scores 1.0."""
    if not topic_tokens:
        return 0.0
    return len(topic_tokens & tokenize(query)) / len(topic_tokens)


def default_runs_root() -> Path:
    """The runs root the saved output location implies: <vault>/Research/
    with a saved vault, ~/Documents/ without one.

    Raises NotConfigured when nothing is saved yet, VaultMissing when
    the saved vault path is not an existing directory, ValueError for a
    corrupt config or a directory at the config path, OSError for an
    unreadable one -- output_location.py's own semantics."""
    config = load_config()
    if config is None:
        raise NotConfigured('no output location saved yet')
    vault = config.get('obsidian_vault')
    if vault is None:
        return Path.home() / 'Documents'
    vault_path = Path(vault).expanduser()
    if not vault_path.is_dir():
        raise VaultMissing('saved Obsidian vault no longer exists: %s' % vault)
    return vault_path / 'Research'


def _resolve_root(args_root: "str | None") -> "tuple[Path | None, int, str | None]":
    """(root, exit_code, error) for --root or the saved default. An
    explicit root must be an existing directory; the default follows
    output_location.py's exit-3 ask-the-user convention."""
    if args_root:
        root = Path(os.path.abspath(os.path.expanduser(args_root)))
        if not root.is_dir():
            return (None, 1,
                    'ERROR: runs root %s is not an existing directory; '
                    'pass --root with the folder that holds the run '
                    'folders' % root)
        return root, 0, None
    try:
        return default_runs_root(), 0, None
    except NotConfigured:
        return (None, 3,
                'ERROR: no output location saved yet — ask the user for '
                'their Obsidian vault (or none), run '
                'scripts/output_location.py set --vault PATH or set '
                '--no-vault, or pass --root, then run library.py again')
    except VaultMissing as exc:
        return (None, 3,
                'ERROR: %s — ask the user for the vault again, then run '
                'scripts/output_location.py set, or pass --root' % exc)
    except (ValueError, OSError) as exc:
        return None, 1, 'ERROR: %s' % exc


def _read_manifest(path: Path) -> "tuple[dict | None, str | None]":
    """(manifest, defect) -- the parsed run_manifest.json, or the defect
    string that names why it cannot be used. A manifest that is not a
    JSON object is a defect, not a row with nulls: no field of the row
    would be trustworthy."""
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        return None, 'run_manifest.json could not be read or parsed (%s)' % exc
    if not isinstance(data, dict):
        return None, 'run_manifest.json is not a JSON object'
    return data, None


def _read_sources(path: Path) -> "tuple[list | None, str | None]":
    """(rows, defect) for sources.jsonl through the shared line-numbered
    reader: a line that is not valid JSON, or is valid JSON but not an
    object, is a defect naming its line, never a traceback later."""
    try:
        return read_jsonl_objects(str(path)), None
    except StoreLineError as exc:
        return None, ('sources.jsonl could not be read or parsed (line %d '
                      '%s)' % (exc.line, exc.reason))
    except (ValueError, OSError) as exc:
        return None, 'sources.jsonl could not be read or parsed (%s)' % exc


def build_row(run_dir: Path, manifest: dict, source_count: int) -> dict:
    """One index row from the manifest and stores. Fields the manifest
    does not carry (a pre-intake manifest's format, an unrecorded
    report) are null, never guessed. dir and report_path are stored
    relative to the runs root (the scan is one level deep, so the
    folder name is that relative path) so the index travels with the
    vault; a manifest that records an absolute report path keeps it
    absolute, as written."""
    query = manifest.get('query')
    mode = manifest.get('mode')
    fmt = manifest.get('format')
    intake = manifest.get('intake')
    if fmt is None and isinstance(intake, dict):
        fmt = intake.get('format')
    artifact_paths = manifest.get('artifact_paths')
    report_rel = (artifact_paths.get('report')
                  if isinstance(artifact_paths, dict) else None)
    report_row = None
    report_abs = None
    if isinstance(report_rel, str) and report_rel:
        report_abs = str(run_dir / report_rel)
        if os.path.isabs(report_rel):
            report_row = report_abs
        else:
            report_row = os.path.normpath(
                os.path.join(run_dir.name, report_rel))
    return {
        'dir': run_dir.name,
        'date': folder_date(run_dir.name),
        'query': query if isinstance(query, str) else None,
        'format': fmt if isinstance(fmt, str) else None,
        'mode': mode if isinstance(mode, str) else None,
        'sources_count': source_count,
        'report_path': report_row,
        'report_exists': bool(report_abs and os.path.isfile(report_abs)),
        'snapshots': (run_dir / SNAPSHOTS_NAME).is_file(),
        # A manifest without an intake object predates intake: the run
        # is indexed from what its stores can derive, flagged legacy.
        'legacy': not isinstance(intake, dict),
    }


def scan_root(root: Path) -> "tuple[list, list]":
    """(rows, notes) for every run folder directly under the root.

    A folder is a run when it holds run_manifest.json AND sources.jsonl
    (the manifest carries the row's metadata, sources.jsonl is the
    store). Folders with neither are not runs and are skipped silently;
    folders with exactly one, or with a malformed manifest or store, are
    skipped with one NOTE each -- the scan never raises on a bad folder.
    Rows are written newest-first (date descending, undated last, then
    dir name) so a plain read of the file reads the history top-down."""
    rows: list = []
    notes: list = []
    for name in sorted(os.listdir(root)):
        run_dir = root / name
        if not run_dir.is_dir():
            continue  # a file under the runs root (the index itself) is not a run
        manifest_path = run_dir / MANIFEST_NAME
        sources_path = run_dir / SOURCES_NAME
        has_manifest = manifest_path.is_file()
        has_sources = sources_path.is_file()
        if not has_manifest and not has_sources:
            continue  # not a run folder: the vault holds plain note folders too
        if not has_manifest:
            notes.append('%s skipped — sources.jsonl without '
                         'run_manifest.json (a partial run folder); the '
                         'index row needs the manifest\'s query and mode'
                         % name)
            continue
        if not has_sources:
            notes.append('%s skipped — run_manifest.json without '
                         'sources.jsonl (a partial run folder); a run '
                         'folder needs both' % name)
            continue
        manifest, defect = _read_manifest(manifest_path)
        if manifest is None:
            notes.append('%s skipped — %s; fix the file or re-create the '
                         'run, then run library.py index again'
                         % (name, defect))
            continue
        source_rows, defect = _read_sources(sources_path)
        if source_rows is None:
            notes.append('%s skipped — %s; fix the file or re-create the '
                         'run, then run library.py index again'
                         % (name, defect))
            continue
        rows.append(build_row(run_dir, manifest, len(source_rows)))
    rows.sort(key=_index_sort_key)
    return rows, notes


def _index_sort_key(row: dict) -> tuple:
    date = row.get('date')
    if isinstance(date, str) and date.isdigit():
        return (0, -int(date), str(row.get('dir') or ''))
    return (1, 0, str(row.get('dir') or ''))


def _rank_sort_key(score: float, row: dict) -> tuple:
    """find's order: score descending, then date descending (an undated
    or odd date sorts last), then dir name -- deterministic throughout."""
    date = row.get('date')
    if isinstance(date, str) and date.isdigit():
        date_key = (0, -int(date))
    else:
        date_key = (1, 0)
    return (-score,) + date_key + (str(row.get('dir') or ''),)


def write_index(out_path: Path, rows: list) -> None:
    """Rewrite the index atomically (a temp file beside it, then
    os.replace) -- a rebuild, never a merge, and never a half-written
    library.jsonl. The final file keeps normal permissions: the mode an
    existing index already had, or what a plain open() gives a newly
    created file (0o666 & ~umask) -- mkstemp's 0600 must not reach the
    vault, an NFS share other machines and agent personas read. Raises
    OSError when the index cannot be written."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = os.stat(out_path).st_mode & 0o777
    except OSError:
        # No index on disk yet: what a plain open() gives a newly
        # created file, so the shared vault's index is as readable as
        # every other file the skill writes.
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    fd, tmp = tempfile.mkstemp(dir=str(out_path.parent),
                               prefix=INDEX_NAME + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        # mkstemp creates the temp 0600; chmod to the kept or umask mode
        # before the replace (validate_report.py's manifest rewrite
        # keeps an existing file's mode the same way).
        os.chmod(tmp, mode)
        os.replace(tmp, out_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_index(path: Path) -> list:
    """The index's rows through the shared line-numbered reader, every
    line checked to be a JSON object -- a valid-JSON non-object line
    never reaches the ranker. Raises ValueError with the repair named by
    the caller when the file cannot be read, parsed, or holds a line
    that is not a JSON object (the line named)."""
    try:
        return read_jsonl_objects(str(path))
    except StoreLineError as exc:
        raise ValueError('%s could not be read or parsed (line %d %s)'
                         % (path, exc.line, exc.reason)) from None
    except (ValueError, OSError) as exc:
        raise ValueError('%s could not be read or parsed (%s)'
                         % (path, exc)) from None


def cmd_index(args: argparse.Namespace) -> int:
    root, code, error = _resolve_root(args.root)
    if error:
        print(error, file=sys.stderr)
        return code
    out_path = (Path(os.path.abspath(os.path.expanduser(args.out)))
                if args.out else root / INDEX_NAME)
    try:
        rows, notes = scan_root(root)
    except OSError as exc:
        print('ERROR: runs root %s could not be read (%s)'
              % (root, exc.strerror or exc), file=sys.stderr)
        return 1
    for note in notes:
        print('NOTE: %s' % note)
    try:
        write_index(out_path, rows)
    except OSError as exc:
        print('ERROR: cannot write %s: %s' % (out_path, exc), file=sys.stderr)
        return 1
    print('--- %d runs indexed -> %s' % (len(rows), out_path))
    return 0


def _display_path(value, root: Path) -> "str | None":
    """A row path for find's plain output. Rows carry runs-root-relative
    paths, so they are resolved against the runs root; a path already
    absolute (a hand-edited row, or an index written before rows went
    relative) prints unchanged. None for missing or non-string values."""
    if not isinstance(value, str) or not value:
        return None
    if os.path.isabs(value):
        return value
    return os.path.normpath(os.path.join(str(root), value))


def _index_is_stale(root: Path, index_path: Path) -> bool:
    """True when a run folder (a directory directly under the runs root;
    files like the index itself do not count) is newer than the index
    file -- the cheap freshness check behind find's rebuild. A folder's
    mtime moves when the folder is created, renamed, or gains or loses a
    direct child, which is the new-run signal; a corrupt index never
    reaches this check (the read errors first), so corruption stays the
    documented exit-1 repair."""
    try:
        index_mtime = os.path.getmtime(index_path)
    except OSError:
        return True
    try:
        names = os.listdir(root)
    except OSError:
        return False  # the scan and read paths report unreadable roots
    for name in names:
        child = root / name
        try:
            if not child.is_dir():
                continue  # a file under the runs root (the index itself)
            if os.path.getmtime(child) > index_mtime:
                return True
        except OSError:
            continue
    return False


def cmd_find(args: argparse.Namespace) -> int:
    def emit_note(line: str) -> None:
        """Plain-text NOTE lines go to stdout; under --json stdout
        stays pure JSON, so they go to stderr there."""
        print(line, file=sys.stderr if args.json else sys.stdout)

    root, code, error = _resolve_root(args.root)
    if error:
        print(error, file=sys.stderr)
        return code
    index_path = root / INDEX_NAME
    rebuild_reason = None
    if index_path.is_file():
        try:
            rows = read_index(index_path)
        except ValueError as exc:
            print('ERROR: %s; re-run scripts/library.py index to rebuild '
                  'it' % exc, file=sys.stderr)
            return 1
        if _index_is_stale(root, index_path):
            # Runs landed after the last index: find repairs the index
            # (the epic's rebuild-on-demand rule), never merges it.
            rebuild_reason = 'stale'
    else:
        # No index yet: find builds it first, so the first find on a
        # fresh install works.
        rebuild_reason = 'missing'
    if rebuild_reason is not None:
        try:
            rows, notes = scan_root(root)
        except OSError as exc:
            print('ERROR: runs root %s could not be read (%s)'
                  % (root, exc.strerror or exc), file=sys.stderr)
            return 1
        try:
            write_index(index_path, rows)
        except OSError as exc:
            print('ERROR: cannot write %s: %s' % (index_path, exc),
                  file=sys.stderr)
            return 1
        if rebuild_reason == 'missing':
            emit_note('NOTE: no library.jsonl at %s — rebuilt it (%d runs) '
                      'before searching' % (root, len(rows)))
        else:
            emit_note('NOTE: library.jsonl at %s is older than the run '
                      'folders — rebuilt it (%d runs) before searching'
                      % (root, len(rows)))
        for note in notes:
            emit_note('NOTE: %s' % note)

    topic_tokens = tokenize(args.topic)
    scored = [(overlap_score(topic_tokens, row.get('query'))
               if isinstance(row.get('query'), str) else 0.0, row)
              for row in rows]
    ranked = sorted((pair for pair in scored if pair[0] > 0),
                    key=lambda pair: _rank_sort_key(pair[0], pair[1]))
    top = ranked[:args.limit]
    if args.json:
        print(json.dumps([row for _score, row in top], indent=2,
                         ensure_ascii=False))
    else:
        for _score, row in top:
            date = row.get('date') or '-'
            # Every printed row scored above zero, so it carries a
            # query; line breaks inside it flatten so one line per run
            # holds -- the Phase 1 consult presents these lines as-is.
            query = ((row.get('query') or '').replace('\r', ' ')
                     .replace('\n', ' ') or '-')
            path = (_display_path(row.get('report_path'), root)
                    or _display_path(row.get('dir'), root) or '-')
            print('%s  %s  %s' % (date, query, path))
    if not top:
        emit_note('NOTE: no runs match the topic "%s"' % args.topic)
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    """Report the default runs root and index path as JSON. Like
    output_location.py status, this reports the state instead of
    failing on it: unconfigured prints configured false with nulls and
    exits 0; only a corrupt config is an error."""
    report = {
        'configured': False,
        'vault_exists': None,
        'runs_root': None,
        'index': None,
        'config_file': str(config_path()),
    }
    try:
        config = load_config()
        root = default_runs_root()
    except NotConfigured:
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except VaultMissing:
        report['configured'] = True
        report['vault_exists'] = False
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 1
    vault = config.get('obsidian_vault') if config else None
    report['configured'] = True
    report['vault_exists'] = (Path(vault).expanduser().is_dir()
                              if vault is not None else None)
    report['runs_root'] = str(root)
    report['index'] = str(root / INDEX_NAME)
    print(json.dumps(report, ensure_ascii=False))
    return 0


def _nonempty_topic(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError('topic must not be empty')
    return value


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('limit must be a whole number')
    if number <= 0:
        raise argparse.ArgumentTypeError('limit must be 1 or more')
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='library',
        description='Run library for unjangled-research: index every past '
                    'run folder under a runs root into library.jsonl and '
                    'search it by topic,\nso past work stays findable '
                    'without grepping the vault',
        epilog="""\
Examples:
  python3 scripts/library.py index
  python3 scripts/library.py index --root research --out /tmp/library.jsonl
  python3 scripts/library.py find --topic "web access for research agents"
  python3 scripts/library.py find --topic "PostgreSQL analytics" --limit 5 --json
  python3 scripts/library.py status

One row per run folder: dir (relative to the runs root), date
(YYYYMMDD from the folder name), query, format, mode, sources_count,
report_path with report_exists (report_path is relative to the runs
root too, so the index travels with the vault), snapshots (true when
snapshots.jsonl is present), and legacy (true when the manifest
predates intake). The index is a rebuild, never a merge: re-run index
after runs are added, re-run or deleted (find rebuilds a missing or
outdated index before searching). find ranks by the share of the
topic's tokens (lowercase alphanumeric runs, common English stopword
words dropped from both sides) each run's query contains; ties break
newest first. Malformed or partial run folders are skipped with a
NOTE, never a traceback.

Exit codes:
  0  success
  1  unexpected error: unreadable or corrupt saved config, a runs root
     that is not an existing directory or cannot be read, an index that
     cannot be read or parsed (re-run index to rebuild it), or a write
     failure
  2  command-line usage error (argparse convention)
  3  no output location saved yet, or the saved vault no longer exists
     — ask the user and run scripts/output_location.py set, or pass
     --root
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)

    p_index = sub.add_parser(
        'index', help='rebuild library.jsonl from a scan of the runs root')
    p_index.add_argument('--root', default=None, metavar='PATH',
                         help='runs root to scan (default: the saved output '
                              'location\'s runs root — <vault>/Research/ or '
                              '~/Documents/)')
    p_index.add_argument('--out', default=None, metavar='PATH',
                         help='where to write library.jsonl (default: '
                              '<runs root>/library.jsonl)')
    p_index.set_defaults(func=cmd_index)

    p_find = sub.add_parser(
        'find', help='rank runs by topic overlap and print the top rows')
    p_find.add_argument('--topic', required=True, type=_nonempty_topic,
                        help='topic text to search the library with')
    p_find.add_argument('--root', default=None, metavar='PATH',
                        help='runs root whose library is searched (default: '
                             'the saved output location\'s runs root; the '
                             'index is rebuilt first when none exists or '
                             'it is older than the run folders)')
    p_find.add_argument('--limit', type=_positive_int, default=10,
                        metavar='N',
                        help='how many runs to print (default: 10)')
    p_find.add_argument('--json', action='store_true',
                        help='print the ranked rows as a JSON array')
    p_find.set_defaults(func=cmd_find)

    p_status = sub.add_parser(
        'status', help='print the runs root and index path as JSON')
    p_status.set_defaults(func=cmd_status)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
