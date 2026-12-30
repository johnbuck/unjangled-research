#!/usr/bin/env python3
"""run_gate_chain.py -- the Phase 8 gate chain as one failing unit.

Runs the documented Phase 8 gate chain on one run folder as a single
command, so the chain's order, its retry discipline and its fail-the-run
verdict are code: the runner exits 0 only when every applicable step of
the canonical chain in reference/quality-gates.md passes, and exit 1
names the first failing step, its exit code, and the repair the gate's
own output names.

The chain is the canonical one in
reference/quality-gates.md#phase-8-gate-chain (steps 1-15); steps 13-15
run only when the run manifest's intake.outputs includes html_report --
a markdown-only run ends at step 12. Each step's exit code maps to
pass/fail exactly as the doc documents per step: the readability gate
passes on warnings (exit 2); verify_citations_v2's exit 2 (every
checked source unreachable) is recorded, not failed; and the citation
gates' exit 4 (no network) is the documented non-failure -- the runner
adds the "Citations not checked" note under the report's title and the
qa_notes manifest entry itself, following step 11's rules, and keeps
going (never counted toward the 3-retry-cycle maximum, never added a
second time). --allow-below-floor "<reason>" is forwarded to step 9's
validate_report verbatim, so an escaped below-floor run passes the chain
with validate_report's WARN and its qa_notes entry.

The theme steps 13 (render) and 15 (theme QA) run with is read once
per run from the run manifest's intake.theme -- the object init-run
records -- the way the format is resolved: no intake, no theme, or a
theme that is not a non-empty string means neutral. No --theme flag is
added here; the manifest is the record of what the operator chose. A
theme that cannot load fails step 13 as a failed step, with the
renderer's own one ERROR line naming the theme and no report.html
written. A theme holding a control character (a newline, a tab, an
escape sequence, a Unicode line separator) is refused before the
opening NOTE and any step with one ERROR line and exit 1: the theme is
printed in the runner's NOTE lines, and a line break in it could forge
a step line.

Every invocation runs the chain from step 1 (the chain's retry rule:
any report edit needs the numbering and claim-support blocks again) and
reports the retry count. A retry cycle is counted when the chain fails at
the same step as the failure before it, or an earlier one; a failure at a
later step is progress and is not counted. Failed runs are counted too.
Both counts live in <run_dir>/gate_chain.json and are reset (the state
file removed) by a passing run. Either of two limits is a hard stop, 3
counted retry cycles or 10 failed runs: once the 3 retry cycles are
already used, or the 10 failed runs are, the next invocation exits 1
before any gate runs. Its one ERROR line says the operator must decide
what happens next, that removing <run_dir>/gate_chain.json allows another
round of attempts, and that an agent must not remove that file without
the operator's go-ahead.

Usage:
    python3 scripts/run_gate_chain.py --dir <run_dir> [--format <format>]
    python3 scripts/run_gate_chain.py --dir <run_dir> --allow-below-floor "<reason>"

Exit codes:
    0  every applicable chain step passed
    1  a gate failed (the first failing step, its exit code and the
       repair the gate's own output names are printed), the run
       folder holds no readable run_manifest.json, the manifest's
       intake.theme holds a control character (refused before any step),
       or the 3 retry cycles or 10 failed runs are already used (refused
       before any step; the operator must decide)
    2  command-line usage error (argparse convention; includes
       --allow-below-floor with an empty reason)
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import contextlib
import hashlib
import importlib
import io
import json
import os
import sys
import tempfile
import traceback
import unicodedata

# Sibling imports (validate_report for the format list and default):
# needed under python -I / -P too, where the script's own directory is
# not on sys.path.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from validate_report import DEFAULT_FORMAT, FORMATS  # noqa: E402

REPORT_NAME = "report.md"
MANIFEST_NAME = "run_manifest.json"
HTML_NAME = "report.html"
STATE_NAME = "gate_chain.json"

# Step 11's note, exactly as reference/quality-gates.md fixes it, and
# the qa_notes entry it pairs with.
CITATIONS_NOTE = (
    "> **Citations not checked:** there was no network access when this "
    "report was checked, so its sources and quotes were not verified.")
QA_NO_NETWORK = "citations not checked: no network"

MAX_RETRY_CYCLES = 3
MAX_FAILED_RUNS = 10    # whatever steps they failed at
RENDER_FIRST_STEP = 13
DEFAULT_THEME = "neutral"

# The chain the runner executes, in the documented order. Each entry
# mirrors one numbered step of reference/quality-gates.md's chain
# section: script, subcommand and the command's flag tokens in the
# doc's own order, with the doc's <run_dir> / <format> / <theme>
# placeholders.
# The doc stays the canonical order -- the doc-truth test in
# tests/test_gate_chain_docs.py pins this list against that section, so
# the runner cannot drift from the documented chain.
STEPS = [
    {"n": 1, "script": "citation_manager.py", "sub": "assign-display-numbers",
     "args": ["--dir", "<run_dir>"]},
    {"n": 2, "script": "extract_claims.py", "sub": "extract",
     "args": ["--report", "<run_dir>/report.md", "--dir", "<run_dir>"]},
    {"n": 3, "script": "verify_claim_support.py", "sub": "link",
     "args": ["--dir", "<run_dir>"]},
    {"n": 4, "script": "citation_manager.py", "sub": "renumber-report",
     "args": ["--dir", "<run_dir>"]},
    {"n": 5, "script": "citation_manager.py", "sub": "export-bibliography",
     "args": ["--dir", "<run_dir>", "--style", "markdown"]},
    {"n": 6, "script": "extract_claims.py", "sub": "extract",
     "args": ["--report", "<run_dir>/report.md", "--dir", "<run_dir>"]},
    {"n": 7, "script": "verify_claim_support.py", "sub": "link",
     "args": ["--dir", "<run_dir>"]},
    {"n": 8, "script": "verify_claim_support.py", "sub": "verify",
     "args": ["--dir", "<run_dir>", "--strict"]},
    {"n": 9, "script": "validate_report.py", "sub": None,
     "args": ["--report", "<run_dir>/report.md", "--format", "<format>",
              "--manifest", "<run_dir>/run_manifest.json"]},
    {"n": 10, "script": "readability_check.py", "sub": None,
     "args": ["<run_dir>/report.md"]},
    {"n": 11, "script": "verify_citations.py", "sub": None,
     "args": ["--report", "<run_dir>/report.md"]},
    {"n": 12, "script": "verify_citations_v2.py", "sub": None,
     "args": ["--dir", "<run_dir>"]},
    {"n": 13, "script": "render_report.py", "sub": None,
     "args": ["--report", "<run_dir>/report.md", "--manifest",
              "<run_dir>/run_manifest.json", "--format", "<format>",
              "--theme", "<theme>", "--out", "<run_dir>/report.html"]},
    {"n": 14, "script": "verify_html.py", "sub": None,
     "args": ["--html", "<run_dir>/report.html", "--md",
              "<run_dir>/report.md"]},
    {"n": 15, "script": "check_theme.py", "sub": None,
     "args": ["<run_dir>/report.html", "--theme", "<theme>"]},
]

# Gate modules, imported once and reused (in-process execution is what
# lets the tests drive the network gates through the
# urllib.request.urlopen stub seam they already use).
_modules = {}


def _module(script: str):
    mod = _modules.get(script)
    if mod is None:
        mod = importlib.import_module(script[:-3])
        _modules[script] = mod
    return mod


def _exit_code(ret) -> int:
    """A gate's outcome as an int: main()'s return value (None = 0), or
    a SystemExit's code (a string code means the process would print it
    and exit 1)."""
    if ret is None:
        return 0
    if isinstance(ret, int):
        return ret
    return 1


def run_step(step: dict, argv: list) -> "tuple[int, str, str]":
    """Run one chain step's gate in-process: import its module, swap
    sys.argv, call main(), capture the exit code with stdout and stderr
    (returned, not printed -- the runner echoes them only where the
    chain's rules need the gate's own output). A gate that crashes --
    main() raising an ordinary exception, or the module failing to
    import -- is reported as the in-process form of a crashed
    subprocess: exit 1 with the traceback captured on stderr, so the
    chain fails naming the step instead of the runner dying with its
    own raw traceback."""
    out, err = io.StringIO(), io.StringIO()
    old_argv, sys.argv = sys.argv, [step["script"][:-3], *argv]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = _exit_code(_module(step["script"]).main())
            except SystemExit as e:
                code = _exit_code(e.code)
            except Exception:
                traceback.print_exc(file=err)
                code = 1
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), err.getvalue()


def classify(script: str, code: int) -> str:
    """One chain step's outcome, from the exit codes the doc documents
    for that gate: 'pass', 'fail', 'no_network' (the citation gates'
    exit 4 -- the documented non-failure) or 'unreachable'
    (verify_citations_v2's exit 2 -- recorded, not failed)."""
    if code == 0:
        return "pass"
    if script == "readability_check.py" and code == 2:
        return "pass"  # warnings only -- still a pass
    if script == "verify_citations.py" and code == 4:
        return "no_network"
    if script == "verify_citations_v2.py":
        if code == 4:
            return "no_network"
        if code == 2:
            return "unreachable"
    return "fail"


def read_manifest(run_dir: str) -> "tuple[dict | None, str | None]":
    """The run manifest as a dict, or (None, error message)."""
    path = os.path.join(run_dir, MANIFEST_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            manifest = json.load(f)
    except FileNotFoundError:
        return None, (f"no {MANIFEST_NAME} in {run_dir} -- "
                      "citation_manager.py init-run writes it, and the "
                      "chain's gates read it (steps 9 and 13)")
    except (OSError, ValueError) as e:
        return None, f"Cannot read manifest: {path}: {e}"
    if not isinstance(manifest, dict):
        return None, (f"Cannot read manifest: {path} is not a run manifest "
                      "(its top level is not an object)")
    return manifest, None


def wants_html(manifest: dict) -> bool:
    """Steps 13-15 run only when the HTML report was chosen at intake."""
    intake = manifest.get("intake")
    if not isinstance(intake, dict):
        return False
    outputs = intake.get("outputs")
    return isinstance(outputs, list) and "html_report" in outputs


def resolve_theme(manifest: dict) -> str:
    """The theme steps 13 and 15 run with: intake.theme from the run
    manifest (the object init-run records), used verbatim; neutral when
    the manifest has no intake, no theme, or a theme that is not a
    non-empty string. A name that matches no theme is passed on, so the
    renderer fails step 13 naming it instead of rendering neutral."""
    intake = manifest.get("intake")
    if isinstance(intake, dict):
        theme = intake.get("theme")
        if isinstance(theme, str) and theme:
            return theme
    return DEFAULT_THEME


def theme_control_chars(theme: str) -> str:
    """The characters theme may not hold, each once, in order of
    appearance: every Unicode control character (category Cc -- the
    C0 and C1 controls, tab, newline, carriage return, escape, ...) and
    the two Unicode line separators (U+2028, U+2029). Empty for a theme
    that is clean. The theme is printed in the runner's opening NOTE
    line, and any of these splits that line -- a theme holding a newline
    could forge a step line a reader counts as a passed step."""
    found = []
    for ch in theme:
        if (unicodedata.category(ch) == "Cc" or ch in "\u2028\u2029") \
                and ch not in found:
            found.append(ch)
    return "".join(found)


def add_citations_note(report_path: str) -> str:
    """Insert the citations-not-checked note directly under the report's
    title line (step 11's rule, before step 13 renders it). Returns
    'added' or 'present' -- the note is never added a second time."""
    with open(report_path, encoding="utf-8") as f:
        text = f.read()
    if CITATIONS_NOTE in text:
        return "present"
    lines = text.split("\n")
    insert_at = 0
    for i, line in enumerate(lines):
        if line.startswith("# "):
            insert_at = i + 1
            break
    if insert_at < len(lines) and lines[insert_at].strip() == "":
        lines[insert_at + 1:insert_at + 1] = [CITATIONS_NOTE, ""]
    else:
        lines[insert_at:insert_at] = ["", CITATIONS_NOTE, ""]
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return "added"


def record_qa_note(run_dir: str, note: str) -> "tuple[str, str]":
    """Append note to the manifest's qa_notes (set when null, appended
    after '; ' otherwise -- the rule both documented notes share), never
    a second time, through the same atomic write validate_report uses
    (temp file in the run dir, os.replace, mode and key order
    preserved). Returns (status, detail): status 'added' or 'present'
    with the manifest path, or 'error' with the reason."""
    manifest_path = os.path.join(run_dir, MANIFEST_NAME)
    try:
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as e:
        return "error", f"Cannot read manifest: {e}"
    if not isinstance(manifest, dict):
        return "error", (f"Cannot read manifest: {manifest_path} is not a "
                         "run manifest (its top level is not an object)")
    qa_notes = manifest.get("qa_notes")
    already_recorded = (
        isinstance(qa_notes, str)
        and note in (segment.strip() for segment in qa_notes.split(";"))
    )
    if not already_recorded:
        manifest["qa_notes"] = (f"{qa_notes}; {note}"
                                if qa_notes is not None else note)
        try:
            fd, tmp_path = tempfile.mkstemp(dir=run_dir,
                                             prefix="run_manifest.",
                                             suffix=".tmp")
        except OSError as e:
            return "error", (f"Could not record the note in "
                             f"{manifest_path}: {e}")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.chmod(tmp_path, os.stat(manifest_path).st_mode & 0o777)
            os.replace(tmp_path, manifest_path)
        except OSError as e:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return "error", (f"Could not record the note in "
                             f"{manifest_path}: {e}")
    return ("present" if already_recorded else "added"), manifest_path


def apply_no_network(run_dir: str) -> str:
    """Step 11's exit-4 steps, as step 12 restates them: add the note
    under the report's title, record the qa_notes entry, and never add
    either a second time. Returns 'ok', or 'error' when the note or the
    manifest entry could not be written (the error is already printed)
    -- a run that cannot carry its own no-network label fails."""
    report_path = os.path.join(run_dir, REPORT_NAME)
    try:
        note_state = add_citations_note(report_path)
    except OSError as e:
        print(f"ERROR: could not add the citations-not-checked note to "
              f"{report_path}: {e}", file=sys.stderr)
        return "error"
    if note_state == "added":
        print(f"NOTE: added the citations-not-checked note under the "
              f"title: {report_path}")
    else:
        print("NOTE: the citations-not-checked note is already under the "
              "title -- not added again")
    status, detail = record_qa_note(run_dir, QA_NO_NETWORK)
    if status == "error":
        print(f"ERROR: {detail}", file=sys.stderr)
        return "error"
    if status == "added":
        print(f"NOTE: recorded '{QA_NO_NETWORK}' in qa_notes: {detail}")
    else:
        print(f"NOTE: '{QA_NO_NETWORK}' is already in qa_notes -- not "
              "added again")
    return "ok"


def report_sha256(run_dir: str) -> "str | None":
    path = os.path.join(run_dir, REPORT_NAME)
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def read_state(run_dir: str) -> dict:
    """The chain's retry state: failed runs since the last pass, the
    retry cycles counted among them, the report's sha256 as the last
    attempt left it, and the step that attempt failed at. A missing or
    unreadable state file counts as no prior attempts. A file with no
    'retries' is the older format, in which every failed run after the
    first was a retry cycle."""
    state = {"attempts": 0, "retries": 0, "report_sha256": None,
             "last_failed_step": None}
    path = os.path.join(run_dir, STATE_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return state
    if not isinstance(saved, dict):
        return state
    attempts = saved.get("attempts")
    if isinstance(attempts, int) and attempts > 0:
        state["attempts"] = attempts
    retries = saved.get("retries")
    if isinstance(retries, int) and retries >= 0:
        state["retries"] = retries
    else:
        state["retries"] = max(state["attempts"] - 1, 0)
    state["report_sha256"] = saved.get("report_sha256")
    state["last_failed_step"] = saved.get("last_failed_step")
    return state


def write_state(run_dir: str, state: dict) -> None:
    path = os.path.join(run_dir, STATE_NAME)
    # written beside it, then moved over it: a cut-short write leaves the
    # old counts, where a half-written file would reset both limits
    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def clear_state(run_dir: str) -> None:
    """A passing run leaves no chain state behind."""
    try:
        os.unlink(os.path.join(run_dir, STATE_NAME))
    except FileNotFoundError:
        pass


def is_retry(state: dict, step: int) -> bool:
    """True when a failure at step counts as a retry cycle: there was a
    failure before it and the chain got no further than that one did."""
    if not state["attempts"]:
        return False
    last = state["last_failed_step"]
    return not isinstance(last, int) or step <= last


def used_up(state: dict) -> "str | None":
    """The limit the state has reached, in words, or None."""
    if state["retries"] >= MAX_RETRY_CYCLES:
        return f"{MAX_RETRY_CYCLES} retry cycles"
    if state["attempts"] >= MAX_FAILED_RUNS:
        return f"{MAX_FAILED_RUNS} failed runs"
    return None


def _retry_cap_decision(run_dir: str) -> str:
    """The sentence both retry-cap errors end with: who decides what
    happens next, which file allows another round, and who may remove
    it. The state file is the operator's to remove, never an agent's."""
    return (f"The operator must decide what happens next: removing "
            f"{os.path.join(run_dir, STATE_NAME)} allows another round "
            f"of attempts, and an agent must not remove it without the "
            f"operator's go-ahead")


def _echo_gate_output(out: str, err: str) -> None:
    """Print a gate's captured output verbatim (stdout to stdout, its
    stderr to stderr) -- the chain's rule is to read the error output,
    because the gates name the repair."""
    if out:
        print(out.rstrip("\n"))
    if err:
        print(err.rstrip("\n"), file=sys.stderr)


def _step_label(step: dict) -> str:
    return step["script"] + (f" {step['sub']}" if step["sub"] else "")


def main():
    parser = argparse.ArgumentParser(
        description="Run the whole Phase 8 gate chain on one "
                    "unjangled-research run folder as one command",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
The chain, its order and each step's exit codes are the canonical ones
in reference/quality-gates.md#phase-8-gate-chain; steps 13-15 run only
when the manifest's intake.outputs includes html_report (a markdown-only
run ends at step 12). The theme steps 13 and 15 run with is taken from
the run manifest's intake.theme (neutral when the run records none);
there is no --theme flag here. A manifest theme holding a control
character is refused with one ERROR line and exit 1 before any step
(it is printed in this command's NOTE lines, so it must stay on one
line). Every invocation runs the chain from step 1 and reports the
retry count of the chain's retry rule, kept across runs in
<run_dir>/gate_chain.json and reset by a pass. A retry cycle is counted
only when the chain fails at the same step as the failure before it, or
an earlier one. When 10 failed runs, or 3 retry cycles are already used,
the next invocation exits 1 before any gate runs: the operator must
decide what happens next, removing gate_chain.json allows another round
of attempts, and an agent must not remove it without the operator's
go-ahead.

Examples:
  python3 scripts/run_gate_chain.py --dir <run_dir>
  python3 scripts/run_gate_chain.py --dir <run_dir> --format quick-brief
  python3 scripts/run_gate_chain.py --dir <run_dir> --allow-below-floor "only 8 sources exist for this niche topic"

Exit codes:
  0  every applicable chain step passed
  1  a gate failed (the first failing step, its exit code and the repair
     the gate's own output names are printed), the run folder holds
     no readable run_manifest.json, the manifest's intake.theme
     holds a control character (refused before any step), or the 3
     retry cycles or 10 failed runs are already used (refused before
     any step; the operator must decide)
  2  command-line usage error (argparse convention; includes
     --allow-below-floor with an empty reason)
        """
    )
    parser.add_argument(
        "--dir", required=True,
        help="Run directory holding run_manifest.json, report.md and the "
             "run's stores")
    parser.add_argument(
        "--format", default=None, choices=sorted(FORMATS.keys()),
        help="Report format for the structure and render gates; default: "
             f"the manifest's format, else {DEFAULT_FORMAT}")
    parser.add_argument(
        "--allow-below-floor", default=None, metavar="REASON",
        help="Forwarded verbatim to validate_report (step 9): deliver "
             "below the format's source floor with this recorded "
             "justification")
    args = parser.parse_args()

    if (args.allow_below_floor is not None
            and not args.allow_below_floor.strip()):
        parser.error("--allow-below-floor requires a non-empty reason")

    run_dir = os.path.abspath(args.dir)
    if not os.path.isdir(run_dir):
        print(f"ERROR: no run directory: {run_dir}", file=sys.stderr)
        sys.exit(1)
    manifest, err = read_manifest(run_dir)
    if manifest is None:
        print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)

    fmt = args.format or manifest.get("format") or DEFAULT_FORMAT
    theme = resolve_theme(manifest)
    control = theme_control_chars(theme)
    if control:
        # Refused before the opening NOTE and any step: the theme is
        # printed in NOTE lines, and a control character in it could
        # forge a step line. Nothing ran, so no attempt is counted.
        print("ERROR: intake.theme in " + os.path.join(run_dir, MANIFEST_NAME)
              + " holds a control character ("
              + ", ".join(f"U+{ord(c):04X}" for c in control)
              + ") -- the theme is printed in this command's NOTE lines "
              "and must stay on one line; make it a theme name under "
              "themes/ or a theme folder path, then re-run this command",
              file=sys.stderr)
        sys.exit(1)
    html = wants_html(manifest)

    state = read_state(run_dir)
    limit = used_up(state)
    if limit:
        # Either cap is a hard stop. Refused before the opening NOTE and
        # any step, so nothing runs and no attempt is counted; the state
        # file stays exactly as it is. Removing it is the operator's
        # decision -- it is what allows another round.
        print(f"ERROR: {limit} already used and "
              "still failing -- stop and report the issues to the user; "
              "no gate was run. " + _retry_cap_decision(run_dir),
              file=sys.stderr)
        sys.exit(1)
    attempt = state["attempts"] + 1
    if attempt > 1:
        print(f"NOTE: chain attempt {attempt} -- {state['retries']} of "
              f"{MAX_RETRY_CYCLES} retry cycles used; the chain re-runs "
              "from step 1")
        current_sha = report_sha256(run_dir)
        if (state["report_sha256"] is not None
                and current_sha == state["report_sha256"]):
            print("NOTE: report.md is unchanged since the failed attempt "
                  "-- fix the defect the gate named, or the chain fails "
                  "the same way")
        elif state["report_sha256"] is not None:
            print("NOTE: report.md was edited since the failed attempt")

    plan = ("steps 1-15 (html report chosen)" if html
            else "steps 1-12 (markdown-only)")
    print(f"NOTE: gate chain -- {run_dir}, format {fmt}, theme {theme}, "
          f"{plan}")

    failed = None
    ran = 0
    no_network_hit = False
    for step in STEPS:
        if step["n"] >= RENDER_FIRST_STEP and not html:
            break
        argv = [step["sub"]] if step["sub"] else []
        argv += [a.replace("<run_dir>", run_dir).replace("<format>", fmt)
                 .replace("<theme>", theme)
                 for a in step["args"]]
        if step["n"] == 9 and args.allow_below_floor is not None:
            argv += ["--allow-below-floor", args.allow_below_floor]
        code, out, err = run_step(step, argv)
        ran += 1
        label = _step_label(step)
        outcome = classify(step["script"], code)
        if outcome == "pass":
            print(f"NOTE: step {step['n']}/15 {label} -- exit {code}")
            if step["n"] == 9 and (out or err):
                # The report gate's own output is the run's QA verdict
                # (its warnings -- e.g. the below-floor escape's WARN --
                # are what the operator must see), so it is echoed on a
                # pass too, not only on a failure.
                _echo_gate_output(out, err)
            continue
        if outcome == "no_network":
            print(f"NOTE: step {step['n']}/15 {label} -- exit {code} "
                  "(no network: citations not checked -- not a failure)")
            no_network_hit = True
            if apply_no_network(run_dir) == "error":
                failed = (step, code)
                break
            continue
        if outcome == "unreachable":
            print(f"NOTE: step {step['n']}/15 {label} -- exit {code} "
                  "(every checked source unreachable -- recorded, not "
                  "failed)")
            continue
        print(f"NOTE: step {step['n']}/15 {label} -- exit {code} (FAIL)")
        _echo_gate_output(out, err)
        failed = (step, code)
        break

    if failed is not None:
        step, code = failed
        counted = is_retry(state, step["n"])
        now = {
            "attempts": state["attempts"] + 1,
            "retries": state["retries"] + counted,
            "report_sha256": report_sha256(run_dir),
            "last_failed_step": step["n"],
        }
        write_state(run_dir, now)
        print(f"ERROR: gate chain failed at step {step['n']}/15 "
              f"({_step_label(step)}) -- exit {code}; the gate's output "
              "above names the repair -- fix it, then re-run this "
              "command (the chain re-runs from step 1)", file=sys.stderr)
        if counted:
            print(f"NOTE: retry cycle {now['retries']} of "
                  f"{MAX_RETRY_CYCLES} used")
        elif attempt > 1:
            print("NOTE: this failure is at a later step than the one before "
                  "-- progress, not counted as a retry cycle "
                  f"({now['retries']} of {MAX_RETRY_CYCLES} used)")
        limit = used_up(now)
        if limit:
            # A limit is reached: the next invocation is refused above,
            # so this run's output must say who decides.
            print(f"ERROR: {limit} used and still "
                  "failing -- stop and report the issues to the user. "
                  + _retry_cap_decision(run_dir), file=sys.stderr)
        sys.exit(1)

    clear_state(run_dir)
    print(f"NOTE: gate chain passed -- {ran} steps, attempt {attempt}")
    if no_network_hit:
        print("NOTE: citations were not checked (no network) -- tell the "
              "user the sources and quotes were not verified")
    sys.exit(0)


if __name__ == "__main__":
    main()
