#!/usr/bin/env python3
"""Shared JSON and JSONL helpers for the store scripts (epic 2, sweep).

citation_manager.py, evidence_store.py and extract_claims.py each held a
private copy of these helpers (epic 2 entry 2.7's file-lane rule put one
copy in each script; the 2.7 review's surrogate fix then had to land
three times by hand, which is the drift risk this module removes). The
copies were byte-identical apart from one comment, so this module is
that code, verbatim, with one home:

- append_jsonl / read_jsonl — the append-only JSONL store primitives;
- fail_json — the one {"error": ...} line on stderr plus exit 1 the
  JSON-speaking subcommands use for every input error;
- json_type_name — the JSON name for a parsed value's type;
- parse_json_arg — parse a --json argument or fail_json: malformed JSON
  (E2-R7 golden text), a top level that is not a JSON object, and text
  that cannot be stored as UTF-8 (a lone surrogate);
- require_run_dir — fail_json when --dir is not a usable run directory;
- read_jsonl_guarded — read_jsonl with one {"error": ...} line for a
  store file that cannot be read, parsed, or holds a line that is not a
  JSON object, instead of a traceback.

Internal module of unjangled-research: run with --help for the note.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import json
import os
import sys


def append_jsonl(path: str, obj: dict) -> None:
    with open(path, 'a') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def read_jsonl(path: str) -> list[dict]:
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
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


def read_jsonl_guarded(path: str, command: str) -> list[dict]:
    """read_jsonl with one {"error": ...} line for a store file that
    cannot be read or parsed (a line that is not a JSON object
    included), instead of a traceback."""
    try:
        rows = read_jsonl(path)
    except (ValueError, OSError) as exc:
        fail_json(f'{path} is malformed or could not be read ({exc}); fix '
                  f'the file or re-create the run, then run {command} again')
    if not all(isinstance(row, dict) for row in rows):
        fail_json(f'{path} is malformed (a line is not a JSON object); fix '
                  f'the file or re-create the run, then run {command} again')
    return rows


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
