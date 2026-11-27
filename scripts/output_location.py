#!/usr/bin/env python3
"""Output location for unjangled-research (epic 1, E1-R6/H23).

The first time the skill needs an output folder, the agent asks the
user where their Obsidian vault is, or whether they have none, and
saves the answer with `set`. Scripts never prompt on stdin; `run-dir`
exits 3 instead, which is the agent's signal to ask the user once and
never again.

Config file: $XDG_CONFIG_HOME/unjangled-research/config.json, or
~/.config/unjangled-research/config.json when XDG_CONFIG_HOME is unset,
empty or relative. Content: {"obsidian_vault": "<absolute path>"} or
{"obsidian_vault": null} for no vault. Unknown keys are ignored.

Run-folder layouts (the topic slug is filesystem-safe; see topic_slug):
  vault:    <vault>/Research/<Topic>_<YYYYMMDD>/
  no vault: ~/Documents/<Topic>_Research_<YYYYMMDD>/

CLI:
  python3 scripts/output_location.py status
      Print {"configured": bool, "obsidian_vault": path|null,
             "vault_exists": bool|null, "config_file": path}. Exit 0.
  python3 scripts/output_location.py set --vault PATH
  python3 scripts/output_location.py set --no-vault
      Save the choice and print {"config_file": ..., "obsidian_vault": ...}.
  python3 scripts/output_location.py run-dir --topic "TEXT" [--date YYYYMMDD]
      Print {"dir": "<folder>/"} for the topic (date defaults to today).
  python3 scripts/output_location.py run-dir --topic "TEXT" --no-save-fallback
      For runs where nobody can be asked (an orchestrator stated every
      choice): with no saved location, or a saved vault that vanished,
      print the no-vault ~/Documents folder for this run only. Nothing is
      saved — the next interactive run still exits 3 and asks. A valid
      saved choice still wins over the flag. A vanished vault also prints
      one NOTE: line on stderr so the agent can tell the user.

Exit codes: 0 success; 1 unexpected error (unreadable or corrupt config,
a directory where the config file belongs — remove or rename it — or a
`set --vault` path that is not an existing directory); 2 command-line
usage errors (argparse convention); 3 no choice saved yet, or the saved
vault no longer exists — the agent asks the user and runs `set`. With
--no-save-fallback the two exit-3 states resolve to the no-vault folder
instead (a corrupt config or a directory in the config path still exits 1:
look at it, don't paper over it).

This module is also the library other scripts import: research_engine.py
takes its default run folder and topic slug from here (resolve_run_dir,
documents_run_dir, topic_slug).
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
from datetime import datetime
from pathlib import Path
from typing import Optional

APP_DIR = 'unjangled-research'
CONFIG_NAME = 'config.json'

# One message for every command: a directory where the config file belongs
# cannot be fixed by asking the user for a vault, so each command says what
# happened and what to do next (exit 1, never the ask-the-user exit 3).
_DIR_AT_CONFIG_PATH = (
    '%s is a directory, not the config file — remove or rename it, then '
    'run scripts/output_location.py set to save the output location again')


class NotConfigured(RuntimeError):
    """No output location saved yet: the agent asks the user and runs set."""


class VaultMissing(RuntimeError):
    """The saved Obsidian vault path no longer exists."""


def config_path() -> Path:
    xdg = os.environ.get('XDG_CONFIG_HOME', '').strip()
    if xdg and os.path.isabs(xdg):
        base = Path(xdg)
    else:
        base = Path.home() / '.config'
    return base / APP_DIR / CONFIG_NAME


def load_config() -> Optional[dict]:
    """The parsed config, or None when no config file exists.

    Raises ValueError when the config path itself is a directory, for
    JSON that is not an object, or whose obsidian_vault is neither a
    path string nor null."""
    path = config_path()
    if path.is_dir():
        raise ValueError(_DIR_AT_CONFIG_PATH % path)
    if not path.is_file():
        return None
    with open(path, encoding='utf-8') as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError('%s: config is not valid JSON: %s' % (path, exc)) from None
        except UnicodeDecodeError as exc:
            raise ValueError('%s: config is not UTF-8 text: %s' % (path, exc)) from None
    if not isinstance(data, dict):
        raise ValueError('%s: config must be a JSON object' % path)
    vault = data.get('obsidian_vault')
    if vault is not None:
        if not isinstance(vault, str):
            raise ValueError('%s: obsidian_vault must be a path string or null'
                             % path)
        if not vault.strip() or not Path(vault).expanduser().is_absolute():
            raise ValueError('%s: obsidian_vault must be an absolute path '
                             '(or null) — re-run set --vault with an '
                             'absolute path' % path)
    return data


def save_choice(vault: Optional[str]) -> Path:
    """Write {"obsidian_vault": vault} atomically; returns the config path.

    Raises ValueError when the config path itself is a directory, OSError
    when the config directory cannot be made or written."""
    path = config_path()
    if path.is_dir():
        raise ValueError(_DIR_AT_CONFIG_PATH % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=CONFIG_NAME + '.',
                               suffix='.tmp')
    try:
        with os.fdopen(fd, 'w') as fh:
            json.dump({'obsidian_vault': vault}, fh, indent=2)
            fh.write('\n')
        # mkstemp creates 0600; chmod to plain-open() permissions so the
        # config matches what a normal write gives (research_engine.py's
        # state file uses the same dance).
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def topic_slug(text: str) -> str:
    """The [Topic] folder name: lowercase, non-alphanumerics collapsed to
    '_', trimmed to 40 characters, first letter capitalised, 'Research'
    when nothing survives. Surviving characters are [a-z0-9_] only, which
    every filesystem Obsidian runs on accepts; no leading dot is
    possible. This is the same rule research_engine.py used for
    ~/Documents run folders, now shared by both layouts."""
    topic = re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')
    topic = topic[:40].strip('_') or 'Research'
    return topic[0].upper() + topic[1:]


def documents_run_dir(topic: str, date: Optional[str] = None) -> Path:
    stamp = date or datetime.now().strftime('%Y%m%d')
    return Path.home() / 'Documents' / ('%s_Research_%s' % (topic_slug(topic), stamp))


def vault_run_dir(vault: str, topic: str, date: Optional[str] = None) -> Path:
    stamp = date or datetime.now().strftime('%Y%m%d')
    return Path(vault).expanduser() / 'Research' / ('%s_%s' % (topic_slug(topic), stamp))


def resolve_run_dir(topic: str, date: Optional[str] = None) -> Path:
    """The run folder for the saved choice.

    Raises NotConfigured when nothing is saved yet, VaultMissing when the
    saved vault path is not an existing directory, ValueError for a
    corrupt config or a directory at the config path, OSError for an
    unreadable one."""
    config = load_config()
    if config is None:
        raise NotConfigured('no output location saved yet')
    vault = config.get('obsidian_vault')
    if vault is None:
        return documents_run_dir(topic, date)
    if not Path(vault).expanduser().is_dir():
        raise VaultMissing('saved Obsidian vault no longer exists: %s' % vault)
    return vault_run_dir(vault, topic, date)


def _date_arg(value: str) -> str:
    if not re.fullmatch(r'\d{8}', value):
        raise argparse.ArgumentTypeError('date must be YYYYMMDD, e.g. 20261120')
    try:
        datetime.strptime(value, '%Y%m%d')
    except ValueError:
        raise argparse.ArgumentTypeError('not a real date: %s' % value)
    return value


def _nonempty_vault(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError('vault path must not be empty')
    return value


def cmd_status(_args: argparse.Namespace) -> int:
    try:
        config = load_config()
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 1
    vault = config.get('obsidian_vault') if config else None
    print(json.dumps({
        'configured': config is not None,
        'obsidian_vault': vault,
        'vault_exists': (Path(vault).expanduser().is_dir()
                         if vault is not None else None),
        'config_file': str(config_path()),
    }))
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    if args.no_vault:
        vault = None
    else:
        vault_path = Path(args.vault).expanduser()
        if not vault_path.is_dir():
            print('ERROR: vault path is not an existing directory: %s'
                  % vault_path, file=sys.stderr)
            return 1
        vault = str(vault_path.resolve())
    try:
        path = save_choice(vault)
    except ValueError as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print('ERROR: cannot write %s: %s' % (config_path(), exc),
              file=sys.stderr)
        return 1
    print(json.dumps({'config_file': str(path), 'obsidian_vault': vault}))
    return 0


def cmd_run_dir(args: argparse.Namespace) -> int:
    try:
        folder = resolve_run_dir(args.topic, args.date)
    except NotConfigured:
        if getattr(args, 'no_save_fallback', False):
            folder = documents_run_dir(args.topic, args.date)
        else:
            print('ERROR: output location not configured yet — ask the user for '
                  'their Obsidian vault (or none), then run '
                  'scripts/output_location.py set --vault PATH or set --no-vault',
                  file=sys.stderr)
            return 3
    except VaultMissing as exc:
        if getattr(args, 'no_save_fallback', False):
            folder = documents_run_dir(args.topic, args.date)
            print('NOTE: %s — using the no-vault folder for this run only; '
                  'the saved choice is unchanged' % exc, file=sys.stderr)
        else:
            print('ERROR: %s — ask the user for the vault again, then run '
                  'scripts/output_location.py set' % exc, file=sys.stderr)
            return 3
    except (ValueError, OSError) as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 1
    print(json.dumps({'dir': str(folder) + os.sep}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Owns the unjangled-research output location: remembers '
                    'the Obsidian vault\nchoice and computes run folders. '
                    'Scripts never prompt; on exit 3 the agent\nasks the '
                    'user once and runs set.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 scripts/output_location.py status
  python3 scripts/output_location.py set --vault ~/Obsidian/MyVault
  python3 scripts/output_location.py set --no-vault
  python3 scripts/output_location.py run-dir --topic "PostgreSQL vs Supabase" --date 20261120

Exit codes:
  0  success
  1  unexpected error: unreadable or corrupt config, a directory where the
     config file belongs (remove or rename it), or a set --vault path that
     is not an existing directory
  2  command-line usage error (argparse convention)
  3  no choice saved yet, or the saved vault no longer exists — the agent
     asks the user and runs set; with --no-save-fallback these resolve to
     the no-vault folder instead (a corrupt config or a directory at the
     config path still exits 1)
        """,
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p_status = sub.add_parser(
        'status', help='report whether a location is configured, and which')
    p_status.set_defaults(func=cmd_status)

    p_set = sub.add_parser('set', help='save the output location choice')
    group = p_set.add_mutually_exclusive_group(required=True)
    group.add_argument('--vault', type=_nonempty_vault, default=None,
                       metavar='PATH',
                       help='path to the Obsidian vault root (an existing '
                            'directory)')
    group.add_argument('--no-vault', action='store_true',
                       help='no Obsidian vault: run folders go to '
                            '~/Documents')
    p_set.set_defaults(func=cmd_set)

    p_run = sub.add_parser(
        'run-dir', help='print the run folder for a topic as {"dir": ...}')
    p_run.add_argument('--topic', required=True,
                       help='research question or topic (slugified to a '
                            'filesystem-safe folder name)')
    p_run.add_argument('--date', type=_date_arg, default=None,
                       help='run date as YYYYMMDD (default: today)')
    p_run.add_argument('--no-save-fallback', action='store_true',
                       help='when nobody can be asked and nothing is saved '
                            '(or the saved vault vanished): print the '
                            'no-vault ~/Documents folder for this run '
                            'only, saving nothing — the next interactive '
                            'run still asks')
    p_run.set_defaults(func=cmd_run_dir)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
