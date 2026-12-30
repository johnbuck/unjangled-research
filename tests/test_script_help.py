"""Every script in scripts/ answers --help (epic 2, E2-R9).

Two layers:

- Every scripts/*.py: `--help` from a temp cwd, plain and under
  `python3 -I`, exits 0, prints something, and writes no file into the
  cwd. (tests/test_python_guard.py pins the -I half for exit codes only;
  this file adds the plain half, non-empty stdout and the no-file rule.)
- The internal modules: `--help` and `-h`, plain and `-I`, print the
  exact internal-module NOTE line as the first stdout line (one more
  plain purpose line may follow), exit 0, print nothing on stderr, and
  run no demo or self-test. On 1721ce0 bibliography.py, python_guard.py
  and slide_plan.py printed nothing, and motif.py and theme.py ran their
  self-tests.
- The internal modules imported in a fresh interpreter are silent
  (side-effect free), and run with no arguments they keep today's
  behaviour: motif.py and theme.py self-test, the rest stay silent.

Entry 12's layers (E2-R9, E2-R10): every user-facing script's --help,
plain and under -I, names unjangled-research and lists its exit codes;
no script's --help says "deep-research", "v3.0" or an internal id
(E1-R…, E2-R…, H…, OB…, F…); no file in scripts/ says "deep-research
v3.0"; ATTRIBUTION.md still credits the upstream project.

No test writes inside the skill directory; subprocesses run from temp
working directories only.
"""

import glob
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
ATTRIBUTION = os.path.join(ROOT, "ATTRIBUTION.md")

# Internal modules of unjangled-research (E2-R9): libraries, not user
# commands. network_errors.py (entry 1) carries the same note already;
# jsonl_helpers.py is the sweep's shared JSON/JSONL helper module.
INTERNAL_MODULES = [
    "bibliography.py",
    "forum_sources.py",
    "jsonl_helpers.py",
    "motif.py",
    "python_guard.py",
    "slide_plan.py",
    "theme.py",
]

# Everything else in scripts/ is a user command whose --help must name
# unjangled-research and list its exit codes. network_errors.py is entry
# 1's internal module: its no-argument run prints the NOTE line, so it
# cannot join INTERNAL_MODULES' silent no-args test, but it is not a
# user command either (E2-R9).
NON_USER_FACING = INTERNAL_MODULES + [
    "network_errors.py",
]

# Internal ids never shown to a user (E2-R10: messages name no internal
# id): requirement ids from the epic tree, initiative handles, onboarding
# findings and review ids.
INTERNAL_ID_PATTERNS = [
    re.compile(r"\bE\d+-R\d+\b"),
    re.compile(r"\bH\d+\b"),
    re.compile(r"\bOB[ -]?\d+\b"),
    re.compile(r"\bF\d+\b"),
]

UPSTREAM_REPO = "199-biotechnologies/claude-deep-research-skill"


def internal_note(name):
    """The exact E2-R9 line every internal module prints first."""
    return ("NOTE: " + name + " is an internal module of unjangled-research, "
            "not a user command; see SKILL.md for the commands.")


def run_help(path, arg, isolated=False):
    """Run `path arg` from an empty temp cwd; return (proc, files_written)."""
    with tempfile.TemporaryDirectory(prefix="ur-help-") as tmp:
        cmd = [sys.executable] + (["-I"] if isolated else []) + [path, arg]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              cwd=tmp, timeout=120)
        return proc, sorted(os.listdir(tmp))


def test_internal_modules_import_and_run_behaviour():
    """Importing each module is side-effect free, and a run with no
    arguments keeps today's behaviour: motif.py and theme.py run their
    self-tests, the other three stay silent (I/O matrix rows 2, 3, 5)."""
    self_tests = {"motif.py": "cover:", "theme.py": "theme self-test ok"}
    for name in INTERNAL_MODULES:
        # import in a fresh interpreter: silent, exit 0
        with tempfile.TemporaryDirectory(prefix="ur-help-imp-") as tmp:
            env = dict(os.environ)
            env["PYTHONPATH"] = SCRIPTS + os.pathsep + env.get("PYTHONPATH", "")
            proc = subprocess.run(
                [sys.executable, "-c", "import " + name[:-3]],
                capture_output=True, text=True, cwd=tmp, env=env, timeout=120)
            assert proc.returncode == 0 and proc.stdout == "" \
                and proc.stderr == "", (
                f"import {name[:-3]} had side effects: exit {proc.returncode}, "
                f"stdout={proc.stdout!r}, stderr={proc.stderr!r}")
        # no arguments: today's behaviour, byte for byte
        path = os.path.join(SCRIPTS, name)
        with tempfile.TemporaryDirectory(prefix="ur-help-run-") as tmp:
            proc = subprocess.run([sys.executable, path],
                                  capture_output=True, text=True,
                                  cwd=tmp, timeout=120)
            assert proc.returncode == 0, (
                f"{name} with no args: exit {proc.returncode}; "
                f"stderr={proc.stderr[-300:]!r}")
            if name in self_tests:
                assert self_tests[name] in proc.stdout, (
                    f"{name} with no args lost its self-test: {proc.stdout!r}")
            else:
                assert proc.stdout == "" and proc.stderr == "", (
                    f"{name} with no args should stay silent: "
                    f"stdout={proc.stdout!r}, stderr={proc.stderr!r}")


def test_internal_modules_say_what_they_are():
    """--help and -h, plain and -I: the NOTE line first, exit 0, quiet,
    no side effects — and no self-test output (motif.py, theme.py ran
    theirs on 1721ce0)."""
    for name in INTERNAL_MODULES:
        path = os.path.join(SCRIPTS, name)
        for arg in ("--help", "-h"):
            for isolated in (False, True):
                proc, written = run_help(path, arg, isolated)
                mode = ("-I " if isolated else "") + arg
                assert proc.returncode == 0, (
                    f"{name} {mode}: exit {proc.returncode}; "
                    f"stderr={proc.stderr[-400:]!r}")
                assert proc.stderr == "", (
                    f"{name} {mode}: unexpected stderr: {proc.stderr!r}")
                lines = proc.stdout.splitlines()
                assert 1 <= len(lines) <= 2, (
                    f"{name} {mode}: expected 1-2 lines, got "
                    f"{len(lines)}: {proc.stdout[:300]!r}")
                assert lines[0] == internal_note(name), (
                    f"{name} {mode}: first line is {lines[0]!r}, "
                    f"expected {internal_note(name)!r}")
                assert lines[-1].strip(), (
                    f"{name} {mode}: empty purpose line in {proc.stdout!r}")
                assert written == [], (
                    f"{name} {mode}: --help wrote files: {written}")


def test_every_script_help_exits_zero_and_prints():
    """Every scripts/*.py answers --help with exit 0 and non-empty stdout,
    plain and under -I, writing no file into the cwd (F22: three modules
    printed nothing on 1721ce0)."""
    scripts = sorted(glob.glob(os.path.join(SCRIPTS, "*.py")))
    assert len(scripts) >= 26, f"expected python_guard.py plus 25 scripts"
    for path in scripts:
        name = os.path.basename(path)
        for isolated in (False, True):
            proc, written = run_help(path, "--help", isolated)
            mode = "-I" if isolated else "plain"
            assert proc.returncode == 0, (
                f"{name} --help ({mode}): exit {proc.returncode}; "
                f"stderr={proc.stderr[-400:]!r}")
            assert proc.stdout.strip(), (
                f"{name} --help ({mode}): printed nothing")
            assert written == [], (
                f"{name} --help ({mode}): wrote files: {written}")


def test_user_facing_help_names_unjangled_research_and_lists_exit_codes():
    """Every user-facing scripts/*.py --help, plain and under -I, names
    unjangled-research and lists its exit codes (E2-R9, orchestrator
    decision 2). On d386a15 fifteen descriptions named neither."""
    scripts = sorted(glob.glob(os.path.join(SCRIPTS, "*.py")))
    assert scripts, "no scripts found"
    for path in scripts:
        name = os.path.basename(path)
        if name in NON_USER_FACING:
            continue
        for isolated in (False, True):
            proc, written = run_help(path, "--help", isolated)
            mode = "-I" if isolated else "plain"
            assert proc.returncode == 0, (
                f"{name} --help ({mode}): exit {proc.returncode}; "
                f"stderr={proc.stderr[-400:]!r}")
            assert "unjangled-research" in proc.stdout, (
                f"{name} --help ({mode}) does not name unjangled-research")
            assert "exit code" in proc.stdout.lower(), (
                f"{name} --help ({mode}) lists no exit codes")
            assert written == [], (
                f"{name} --help ({mode}): wrote files: {written}")


def test_no_help_says_old_names_versions_or_internal_ids():
    """No script's --help, plain or under -I, says "deep-research",
    "v3.0" or an internal id (E2-R9, E2-R10). On d386a15 four
    descriptions said "deep-research v3.0" and four more printed
    E…-R… ids."""
    scripts = sorted(glob.glob(os.path.join(SCRIPTS, "*.py")))
    assert scripts, "no scripts found"
    for path in scripts:
        name = os.path.basename(path)
        for isolated in (False, True):
            proc, _written = run_help(path, "--help", isolated)
            mode = "-I" if isolated else "plain"
            assert proc.returncode == 0, (
                f"{name} --help ({mode}): exit {proc.returncode}")
            assert "deep-research" not in proc.stdout, (
                f"{name} --help ({mode}) says the old project name")
            assert "v3.0" not in proc.stdout, (
                f"{name} --help ({mode}) says the old version")
            for pattern in INTERNAL_ID_PATTERNS:
                match = pattern.search(proc.stdout)
                assert match is None, (
                    f"{name} --help ({mode}) prints internal id "
                    f"{match.group(0)!r}")


def test_sources_have_no_old_name_and_attribution_keeps_upstream_credit():
    """No file in scripts/ says "deep-research v3.0" (the four argparse
    descriptions and evidence_store.py's docstring said it on d386a15),
    and ATTRIBUTION.md still credits the upstream project the skill
    forked (E2-R9: the upstream credit stays in ATTRIBUTION.md)."""
    for path in sorted(glob.glob(os.path.join(SCRIPTS, "*.py"))):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        assert "deep-research v3.0" not in text, (
            f"{os.path.basename(path)} still says 'deep-research v3.0'")
    with open(ATTRIBUTION, encoding="utf-8") as f:
        attribution = f.read()
    assert UPSTREAM_REPO in attribution, (
        "ATTRIBUTION.md no longer credits the upstream project")
    assert "deep-research" in attribution, (
        "ATTRIBUTION.md no longer names the upstream skill by name")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"all {len(tests)} script_help tests ran and passed")
