#!/usr/bin/env python3
"""Shared JSON and JSONL helpers for the store scripts (epic 2, sweep).

citation_manager.py, evidence_store.py and extract_claims.py each held a
private copy of these helpers (epic 2 entry 2.7's file-lane rule put one
copy in each script; the 2.7 review's surrogate fix then had to land
three times by hand, which is the drift risk this module removes). The
copies were byte-identical apart from one comment, so this module is
that code, verbatim, with one home:

- append_jsonl / read_jsonl — the append-only JSONL store primitives
  (read_jsonl, the unchecked original, has no caller left in the store
  scripts: every store read goes through the line-numbered reader below);
- StoreLineError / read_jsonl_objects — read_jsonl with every line
  checked to be a JSON object, read line by line so a line that is not
  valid JSON or is valid JSON but not an object is one ValueError naming
  the store file and its 1-based line number (the JSON type named): the
  one reader behind read_jsonl_guarded, library.py's readers and the
  read_store of verify_citations_v2.py, trace_citation.py and
  backfill_snapshots.py, whose own copies crashed on such a line. Its
  ``require`` argument refuses a row without a named non-empty string
  field (a sources row's source_id) the same way, its line named, and
  its ``id_shape`` argument refuses a named field whose string is not
  a source id in the schema's shape -- the one place a read-time
  refusal, the snapshot write path and the snapshot read path share
  that shape (SOURCE_ID_PATTERN, is_source_id);
- fail_json — the one {"error": ...} line on stderr plus exit 1 the
  JSON-speaking subcommands use for every input error;
- json_type_name — the JSON name for a parsed value's type;
- parse_json_arg — parse a --json argument or fail_json: malformed JSON
  (E2-R7 golden text), a top level that is not a JSON object, and text
  that cannot be stored as UTF-8 (a lone surrogate);
- require_run_dir — fail_json when --dir is not a usable run directory;
- read_jsonl_guarded — read_jsonl_objects with one {"error": ...} line
  for a store file that cannot be read or parsed, or holds a line that
  is not a JSON object (the line named), instead of a traceback;
- DisplayMapError / read_display_map — the one reader of a run's
  display_numbers.json (citation_manager.py's three map commands and
  verify_claim_support.py link read through it): a map that cannot be
  read, is not valid JSON or is not a JSON object is one ValueError
  naming the file and the defect, never a traceback and never a map
  numbered afresh over a damaged one.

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
import tempfile

# The schema's source_id shape, verbatim: schemas/source.schema.json and
# schemas/source_snapshot.schema.json pin the same pattern. An id becomes
# a file name only when it is this shape, so nothing else can name a
# path under <run_dir>/snapshots/.
SOURCE_ID_PATTERN = r'^[0-9a-f]{16}$'
SOURCE_ID_RE = re.compile(SOURCE_ID_PATTERN)


def is_source_id(value) -> bool:
    """True when value is a source id in the schema's shape: a string
    of exactly 16 lowercase hex characters. A fullmatch, so a trailing
    newline never passes (Python's `$` alone would accept one)."""
    return (isinstance(value, str)
            and SOURCE_ID_RE.fullmatch(value) is not None)


def append_jsonl(path: str, obj: dict) -> None:
    with open(path, 'a') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def rewrite_jsonl(path: str, change) -> None:
    """Rewrite a store through a temp file and os.replace, so it is
    never half written. change(row) returns the row itself to keep its
    line byte for byte, another dict to write in its place, or None to
    drop it. Only for a store already read through read_jsonl_guarded,
    so every non-blank line parses."""
    with open(path, encoding='utf-8', newline='') as f:
        lines = f.readlines()
    kept = []
    for line in lines:
        if line.strip():
            row = json.loads(line.strip())
            new = change(row)
            if new is None:
                continue
            if new is not row:
                line = json.dumps(new, ensure_ascii=False) + '\n'
        kept.append(line)
    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                    suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.writelines(kept)
        # mkstemp creates 0600; keep the store's own mode.
        os.chmod(tmp_path, os.stat(path).st_mode & 0o777)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def read_jsonl(path: str) -> list[dict]:
    """The unchecked original: every non-blank line parsed, nothing
    checked. No script reads a store through it any more -- the store
    reads go through read_jsonl_objects or read_jsonl_guarded below."""
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


class StoreLineError(ValueError):
    """The error read_jsonl_objects raises for a store line that cannot
    be used: `path` is the store file as given, `line` its 1-based
    number, `reason` the defect without either -- 'is not valid JSON
    Lines (...)' or 'is not a JSON object (...)'. str() is the three
    together, so a caller that prints the exception names the file and
    the line; one that keeps its own wording takes the parts."""

    def __init__(self, path: str, line: int, reason: str):
        super().__init__(f'{path} line {line} {reason}')
        self.path = path
        self.line = line
        self.reason = reason


def read_jsonl_objects(path: str,
                       require: "tuple[str, ...]" = (),
                       id_shape: "tuple[str, ...]" = ()) -> list[dict]:
    """read_jsonl with every line checked to be a JSON object, read line
    by line so a bad line names its own number: a line that is not valid
    JSON, or is valid JSON but not an object, raises StoreLineError (a
    ValueError) for '<path> line <n> is not valid JSON Lines (<parser
    message>)' or '<path> line <n> is not a JSON object (it is a JSON
    <type>)'. A line nested deeper than Python's parser can read is
    'is not valid JSON Lines (nested deeper than the JSON parser can
    read)', never a RecursionError. Blank lines are skipped and never
    shift the count. A missing file raises FileNotFoundError and an
    unreadable one OSError: whether an absent store is empty
    (read_jsonl's rule) or the missing hint is the caller's, so the
    reader decides neither.

    ``require`` names fields every row must carry as a non-empty string
    -- a sources row's source_id: a row without one raises StoreLineError
    for '<path> line <n> has no 'source_id'' (absent, null or empty) or
    '<path> line <n> has a 'source_id' that is not a string (it is a
    JSON <type>)', so a command that indexes rows by the field never
    reaches a KeyError. The object check comes first, so a non-object
    line is reported as that whatever ``require`` says.

    ``id_shape`` names fields whose string must also be a source id in
    the schema's shape (SOURCE_ID_PATTERN, 16 lowercase hex characters)
    -- for a reader whose ids become file names: a row whose value is
    a string but not that shape raises StoreLineError for '<path> line
    <n> has a 'source_id' that is not a 16-hex id (<value!r>)'. The
    ``require`` check comes first, so an absent, empty or non-string
    value is reported as that; a reader whose ids never become paths
    passes ``require`` alone and reads any non-empty id as before."""
    rows = []
    with open(path, encoding='utf-8') as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except RecursionError:
                # Python's parser gives up on very deep nesting with
                # RecursionError (a RuntimeError, not a ValueError);
                # the line is still one that cannot be used, and the
                # reason must not carry the interpreter's wording.
                raise StoreLineError(
                    path, number,
                    'is not valid JSON Lines (nested deeper than the JSON '
                    'parser can read)') from None
            except ValueError as exc:
                raise StoreLineError(
                    path, number,
                    f'is not valid JSON Lines ({exc})') from None
            if isinstance(row, float) and (row != row or row in _INF_VALUES):
                # Python's parser accepts NaN, Infinity and -Infinity
                # as bare words; JSON does not, so the line is not valid
                # JSON Lines rather than a JSON number.
                raise StoreLineError(
                    path, number,
                    'is not valid JSON Lines (NaN and Infinity are not '
                    'JSON values)')
            if not isinstance(row, dict):
                raise StoreLineError(
                    path, number,
                    f'is not a JSON object (it is a JSON '
                    f'{json_type_name(row)})')
            for key in require:
                value = row.get(key)
                if value is None or value == '':
                    raise StoreLineError(path, number, f'has no {key!r}')
                if not isinstance(value, str):
                    raise StoreLineError(
                        path, number,
                        f'has a {key!r} that is not a string (it is a JSON '
                        f'{json_type_name(value)})')
            for key in id_shape:
                value = row.get(key)
                if isinstance(value, str) and value != '' \
                        and not is_source_id(value):
                    # repr keeps a whitespace-only or control-character
                    # id visible and the error on one line.
                    raise StoreLineError(
                        path, number,
                        f'has a {key!r} that is not a 16-hex id '
                        f'({value!r})')
            rows.append(row)
    return rows


def fail_json(message: str) -> None:
    print(json.dumps({'error': message}), file=sys.stderr)
    sys.exit(1)


_JSON_TYPE_NAMES = (
    (dict, 'object'), (list, 'list'), (str, 'string'),
    (bool, 'boolean'), (int, 'number'), (float, 'number'),
)

# The two infinities: a float equal to either is a Python-only JSON
# extension, like NaN (which is the only float not equal to itself).
_INF_VALUES = (float('inf'), float('-inf'))


def json_type_name(value) -> str:
    """The JSON name for a parsed value's type ('null' for None)."""
    for py_type, name in _JSON_TYPE_NAMES:
        if isinstance(value, py_type):
            return name
    return 'null'


def parse_json_arg(raw: str, example: str) -> dict:
    """Parse a --json argument or exit 1 with one {"error": ...} line:
    malformed JSON (E2-R7 golden text, parser message and position
    included), a top level that is not a JSON object, and text that
    cannot be stored as UTF-8 (a lone surrogate from a \\ud800 escape or
    non-UTF-8 argv bytes, which would traceback in the id hash)."""
    try:
        data = json.loads(raw)
    except ValueError as exc:
        fail_json(f'--json is not valid JSON ({exc}); quote every key and '
                  'string with double quotes')
    if not isinstance(data, dict):
        # Python's parser accepts NaN, Infinity and -Infinity; JSON does
        # not, so they are rejected here explicitly instead of being
        # reported as a JSON number.
        if isinstance(data, float) and (data != data or data in _INF_VALUES):
            # Name the value as it was typed, not Python's nan/inf.
            typed = ('NaN' if data != data
                     else 'Infinity' if data > 0 else '-Infinity')
            fail_json(f'--json must be a JSON object like {example}; got '
                      f'{typed}, which is not valid JSON (NaN and Infinity '
                      'are not JSON values) and not a JSON object')
        fail_json(f'--json must be a JSON object like {example}; got a '
                  f'JSON {json_type_name(data)}')
    for key, value in data.items():
        try:
            json.dumps({key: value}, ensure_ascii=False).encode('utf-8')
        except UnicodeEncodeError:
            fail_json(f'--json field {json.dumps(key)} contains text that is '
                      'not valid UTF-8 (a lone surrogate escape such as '
                      '\\ud800, or non-UTF-8 bytes); pass the value as UTF-8 '
                      'text')
    return data


def require_run_dir(run_dir: str) -> None:
    """Exit 1 with one {"error": ...} line when --dir is not a usable
    run directory: missing, not a directory, or unreadable."""
    if not os.path.isdir(run_dir):
        fail_json(f'--dir {run_dir} is not a run directory; run init-run '
                  'first, or point --dir at the run folder')
    try:
        os.listdir(run_dir)
    except OSError as exc:
        fail_json(f'--dir {run_dir} cannot be read ({exc.strerror or exc}); '
                  'fix its permissions, or point --dir at the run folder')


def read_jsonl_guarded(path: str, command: str,
                       require: "tuple[str, ...]" = ()) -> list[dict]:
    """read_jsonl_objects with one {"error": ...} line for a store file
    that cannot be read, parsed, or holds a line that is not a JSON
    object (the line named), instead of a traceback; a missing store is
    empty, as read_jsonl. ``require`` is read_jsonl_objects's: a row
    missing one of those fields is reported the same way, its line
    named, inside the same 'is malformed' line."""
    try:
        rows = read_jsonl_objects(path, require)
    except FileNotFoundError:
        return []
    except StoreLineError as exc:
        fail_json(f'{path} is malformed (line {exc.line} {exc.reason}); fix '
                  f'the file or re-create the run, then run {command} again')
    except (ValueError, OSError) as exc:
        fail_json(f'{path} is malformed or could not be read ({exc}); fix '
                  f'the file or re-create the run, then run {command} again')
    return rows


class DisplayMapError(ValueError):
    """The error read_display_map raises for a display-number map that
    cannot be read as one: `path` is the map file as given, `reason` the
    defect without it -- 'is not valid JSON (<parser message>)', 'is not
    a JSON object (it is a JSON <type>)', 'could not be read (<reason>)'
    or the nested-too-deep wording. str() is the two together."""

    def __init__(self, path: str, reason: str):
        super().__init__(f'{path} {reason}')
        self.path = path
        self.reason = reason


def read_display_map(path: str) -> "dict | None":
    """A run's display_numbers.json parsed to the JSON object it must
    hold, or None when the file is missing (no map saved -- whether that
    is a fallback or an error is the caller's rule, as today). Raises
    DisplayMapError (a ValueError) when the file cannot be read, is not
    valid JSON (the parser's message and position), is nested deeper
    than the parser can read, or is valid JSON but not an object (the
    JSON type named): the map's readers turn that into their one
    {"error": ...} line and exit 1, instead of a traceback or a map
    numbered afresh over one a report may already use."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except OSError as exc:
        raise DisplayMapError(
            path, f'could not be read ({exc.strerror or exc})') from None
    except RecursionError:
        raise DisplayMapError(
            path,
            'is not valid JSON (nested deeper than the JSON parser can '
            'read)') from None
    except ValueError as exc:
        raise DisplayMapError(path, f'is not valid JSON ({exc})') from None
    if not isinstance(data, dict):
        raise DisplayMapError(
            path,
            f'is not a JSON object (it is a JSON {json_type_name(data)})')
    return data


if __name__ == '__main__':
    # Internal module (E2-R9, entry 2.9's shape): --help and -h say what
    # this is, exit 0, and nothing else runs; no arguments stay silent.
    if '--help' in sys.argv[1:] or '-h' in sys.argv[1:]:
        print('NOTE: jsonl_helpers.py is an internal module of '
              'unjangled-research, not a user command; see SKILL.md for '
              'the commands.')
        print('Shared JSON/JSONL input guards for citation_manager.py, '
              'evidence_store.py and extract_claims.py; run those '
              'commands, not this module.')
        sys.exit(0)
