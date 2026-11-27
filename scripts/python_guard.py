"""Python version gate for unjangled-research (epic 1, E1-R1).

Every script in scripts/ imports this module as its first statement after
its docstring (and any __future__ imports), before any sibling module or
3.10-only annotation is evaluated. On Python older than 3.10 the import
itself prints one line and exits 1; on 3.10+ the module is silent.

The import sits in `try: ... except ModuleNotFoundError: pass` because
`python3 -I`, `-P` and PYTHONSAFEPATH drop the script's own directory from
sys.path; those runs skip the check and behave exactly as before it existed.

This file sticks to syntax old interpreters can parse (no f-strings, no
annotations) so the gate never fails to load on the very Pythons it is
refusing. It is exempt from its own first-import rule. Run directly with
--help or -h it prints the internal-module note and exits 0 — after the
version check, so an old Python still gets the refusal first.
"""

import sys

if sys.version_info < (3, 10):
    sys.exit("unjangled-research needs Python 3.10+; found " + sys.version.split()[0])

if __name__ == "__main__":
    # Internal module (epic 2, E2-R9): --help says what this is, exit 0.
    # The version check above has already run, so on an old Python the
    # refusal line still comes first (tests/test_python_guard.py).
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        print("NOTE: python_guard.py is an internal module of unjangled-research, "
              "not a user command; see SKILL.md for the commands.")
        print("It stops runs on Python older than 3.10; every command in SKILL.md "
              "already runs it, so there is nothing to run by hand.")
        sys.exit(0)
