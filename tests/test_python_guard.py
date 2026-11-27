"""Tests for scripts/python_guard.py — the Python version gate (epic 1, E1-R1/E1-R9).

Always-on tests: the guard refuses a patched old version with exactly one
line and exit 1, stays silent on the current interpreter, parses as
old-Python syntax; every scripts/*.py parses as Python 3.9 and imports the
guard (try/except ModuleNotFoundError) as its first statement after the
docstring (and any __future__ imports); and `python3 -I` runs, which drop
the script's dir from sys.path, still work as they did before the guard.

Sandbox-only test: with UR_PYTHON39 set to a real Python 3.9 binary, every
scripts/*.py run with --help under it prints exactly the refusal line and
exits 1 with no traceback (on feefd28 evidence_store.py raised TypeError).
Without UR_PYTHON39 that test skips cleanly (E1-R9).

No test writes inside the skill directory; subprocesses run with cwd and
PYTHONPATH pointed at temp or absolute locations only.
"""

import ast
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
GUARD = os.path.join(SCRIPTS, "python_guard.py")
REFUSAL = "unjangled-research needs Python 3.10+; found "


def _run(code):
    """Run `code` in a fresh interpreter with scripts/ importable; cwd is a temp dir."""
    env = dict(os.environ)
    env["PYTHONPATH"] = SCRIPTS + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryDirectory(prefix="ur-guard-") as tmp:
        return subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=tmp,
            env=env,
            timeout=60,
        )


def test_refuses_patched_old_version():
    """A patched 3.9 version_info makes importing the guard exit 1 with one line."""
    code = (
        "import sys\n"
        "sys.version_info = (3, 9, 21, 'final', 0)\n"
        "sys.version = '3.9.21 (patched for the guard test)'\n"
        "import python_guard\n"
        "print('guard did not exit')\n"
    )
    r = _run(code)
    assert r.returncode == 1, f"exit {r.returncode}; stderr={r.stderr!r}"
    assert r.stdout == "", f"stdout not empty: {r.stdout!r}"
    assert r.stderr == REFUSAL + "3.9.21\n", f"stderr: {r.stderr!r}"
    assert "Traceback" not in r.stderr, "refusal printed a traceback"


def test_silent_on_current_interpreter():
    """Importing the guard unpatched prints nothing and exits 0."""
    r = _run("import python_guard\nprint('imported')\n")
    assert r.returncode == 0, f"exit {r.returncode}; stderr={r.stderr!r}"
    assert r.stdout == "imported\n", f"stdout: {r.stdout!r}"
    assert r.stderr == "", f"guard spoke on 3.10+: {r.stderr!r}"


def test_guard_source_parses_as_old_python():
    """The guard itself must load on the Pythons it refuses: old-syntax check."""
    with open(GUARD, encoding="utf-8") as fh:
        source = fh.read()
    ast.parse(source, filename=GUARD, feature_version=(3, 0))
    assert "sys.exit" in source and "(3, 10)" in source


def test_every_script_parses_as_python39():
    """The guard only works if 3.9 can parse a script far enough to run its
    first import: no scripts/*.py may use 3.10-only parse-time syntax (E1-R1).

    feature_version=(3, 9) rejects `match`, `except*`, `type` statements and
    PEP 695 generics. It does not reject PEP 701 f-strings (3.12 nested
    quotes); the sandbox-only real-3.9 run below catches those.
    """
    checked = 0
    for path in sorted(glob.glob(os.path.join(SCRIPTS, "*.py"))):
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        try:
            ast.parse(source, filename=path, feature_version=(3, 9))
        except SyntaxError as exc:
            raise AssertionError(
                f"{os.path.basename(path)}:{exc.lineno}: 3.10-only syntax "
                f"({exc.msg}); Python 3.9 would fail before the guard runs. "
                "Move the body into an imported module (E1-R1).") from None
        checked += 1
    assert checked >= 26, f"expected python_guard.py plus 25 scripts, checked {checked}"


def test_every_script_imports_guard_first():
    """First statement after the docstring (and __future__ lines) is the guard."""
    checked = 0
    for path in sorted(glob.glob(os.path.join(SCRIPTS, "*.py"))):
        name = os.path.basename(path)
        if name == "python_guard.py":
            continue  # the guard does not import itself
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        body = list(tree.body)
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body = body[1:]  # module docstring is only ever node 0
        while (body and isinstance(body[0], ast.ImportFrom)
                and body[0].module == "__future__"):
            body = body[1:]
        assert body, f"{name}: nothing after its docstring"
        first = body[0]
        # try: import python_guard / except ModuleNotFoundError: pass
        assert isinstance(first, ast.Try), (
            f"{name}: first statement after the docstring is "
            f"{type(first).__name__}, not the guarded try/import")
        assert (len(first.body) == 1 and isinstance(first.body[0], ast.Import)
                and [a.name for a in first.body[0].names] == ["python_guard"]), (
            f"{name}: try body must be exactly `import python_guard`")
        assert (len(first.handlers) == 1
                and isinstance(first.handlers[0].type, ast.Name)
                and first.handlers[0].type.id == "ModuleNotFoundError"
                and len(first.handlers[0].body) == 1
                and isinstance(first.handlers[0].body[0], ast.Pass)
                and not first.orelse and not first.finalbody), (
            f"{name}: guard must be caught only as ModuleNotFoundError: pass")
        checked += 1
    assert checked >= 25, f"expected 25 guarded scripts, checked {checked}"


def test_isolated_mode_unchanged_on_current_interpreter():
    """`python3 -I` drops the script's dir from sys.path. Scripts that ran
    under -I before the guard (no sibling import, or their own sys.path
    insert) must still run: the guard import is skipped, not fatal."""
    with tempfile.TemporaryDirectory(prefix="ur-guard-I-") as tmp:
        for name in ("evidence_store.py", "validate_report.py", "theme.py"):
            r = subprocess.run(
                [sys.executable, "-I", os.path.join(SCRIPTS, name), "--help"],
                capture_output=True, text=True, timeout=120, cwd=tmp,
            )
            assert r.returncode == 0, (
                f"{name} under -I: exit {r.returncode}; stderr={r.stderr[-400:]!r}")
            assert "python_guard" not in r.stderr, f"{name} under -I: {r.stderr!r}"


def test_every_script_help_runs_under_isolated_mode():
    """Every script answers `--help` with exit 0 under `python3 -I` from any
    cwd (refactor sweep, entry 1.9): the 8 renderer scripts that imported
    siblings without putting their own directory on sys.path crashed with
    ModuleNotFoundError under -I/-P on aebc196; each now carries the
    _HERE/sys.path.insert block (validate_report.py's pattern) before its
    sibling imports.

    md_to_html.py's entry-1.9 exemption (it had no argparse, so --help was
    a file argument that exited 1) is gone: epic-gate-messages entry 2.8
    gave it an argparse --help, so it exits 0 under -I like every other
    script, with no special case left.
    """
    with tempfile.TemporaryDirectory(prefix="ur-guard-Iall-") as tmp:
        scripts = sorted(glob.glob(os.path.join(SCRIPTS, "*.py")))
        assert len(scripts) >= 26, "expected python_guard.py plus 25 scripts"
        for path in scripts:
            name = os.path.basename(path)
            r = subprocess.run(
                [sys.executable, "-I", path, "--help"],
                capture_output=True, text=True, timeout=120, cwd=tmp,
            )
            assert r.returncode == 0, (
                f"{name} under -I: exit {r.returncode}; "
                f"stderr={r.stderr[-400:]!r}")
            assert "ModuleNotFoundError" not in r.stderr, (
                f"{name} under -I: {r.stderr!r}")


def test_scripts_stop_cleanly_on_python39():
    """Sandbox-only (UR_PYTHON39): every script under real 3.9 exits 1, one line."""
    exe = os.environ.get("UR_PYTHON39")
    if not exe:
        print("skip: UR_PYTHON39 not set; 3.9 sandbox unavailable (E1-R9)")
        return
    with tempfile.TemporaryDirectory(prefix="ur-guard39-") as tmp:
        probe = subprocess.run(
            [exe, "-c", "import sys; print(sys.version.split()[0])"],
            capture_output=True, text=True, timeout=60, cwd=tmp,
        )
        assert probe.returncode == 0, f"UR_PYTHON39 unusable: {probe.stderr!r}"
        expected = REFUSAL + probe.stdout.strip() + "\n"
        assert probe.stdout.strip().startswith("3.9"), (
            f"UR_PYTHON39 is {probe.stdout.strip()}, not a 3.9")
        scripts = sorted(glob.glob(os.path.join(SCRIPTS, "*.py")))
        assert len(scripts) >= 26, f"expected python_guard.py plus 25 scripts"
        for path in scripts:
            name = os.path.basename(path)
            r = subprocess.run(
                [exe, path, "--help"],
                capture_output=True, text=True, timeout=120, cwd=tmp,
            )
            assert r.returncode == 1, f"{name}: exit {r.returncode} on 3.9"
            assert r.stdout == "", f"{name}: stdout on 3.9: {r.stdout[:200]!r}"
            assert r.stderr == expected, f"{name}: stderr on 3.9: {r.stderr[:400]!r}"
            assert "Traceback" not in r.stderr, f"{name}: traceback on 3.9"
            print(f"  3.9 refuses {name}: {r.stderr.strip()}")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"all {len(tests)} python_guard tests ran and passed")
