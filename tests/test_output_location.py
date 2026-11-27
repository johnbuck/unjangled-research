"""Tests for scripts/output_location.py (epic 1, E1-R6/E1-R9).

The output location is asked for once and remembered: `set` saves the
Obsidian-vault choice in $XDG_CONFIG_HOME/unjangled-research/config.json
(or ~/.config/... when XDG_CONFIG_HOME is unset, empty or relative),
`run-dir` prints {"dir": ...} for the topic, and exit 3 (one ERROR line)
is the agent's signal to ask the user — no script ever prompts.

Every subprocess runs with HOME and XDG_CONFIG_HOME pointed at temp dirs
(E1-R9): nothing is written inside the skill directory or the real home,
and a leaked XDG_CONFIG_HOME from the outer environment cannot affect
the results.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
SCRIPT = os.path.join(SCRIPTS, "output_location.py")


class TempEnv:
    """A temp HOME + temp XDG_CONFIG_HOME pair for one test."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ur-outloc-")
        self.home_dir = os.path.join(self._tmp.name, "home")
        self.xdg = os.path.join(self._tmp.name, "xdg")
        self.work = os.path.join(self._tmp.name, "work")
        for d in (self.home_dir, self.xdg, self.work):
            os.makedirs(d)

    def cli(self, *args, xdg=None, drop_xdg=False):
        env = dict(os.environ)
        env["HOME"] = self.home_dir
        if drop_xdg:
            env.pop("XDG_CONFIG_HOME", None)
        else:
            env["XDG_CONFIG_HOME"] = self.xdg if xdg is None else xdg
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            capture_output=True, text=True, env=env,
            cwd=self.work, timeout=120,
        )

    def config_file(self):
        return os.path.join(self.xdg, "unjangled-research", "config.json")

    def read_config(self):
        with open(self.config_file(), encoding="utf-8") as fh:
            return json.load(fh)

    def write_config(self, text):
        os.makedirs(os.path.dirname(self.config_file()), exist_ok=True)
        with open(self.config_file(), "w", encoding="utf-8") as fh:
            fh.write(text)

    def close(self):
        self._tmp.cleanup()


def one_error_line(result):
    """Assert stderr is exactly one ERROR: line; return it."""
    lines = [l for l in result.stderr.splitlines() if l.strip()]
    assert len(lines) == 1, f"expected one stderr line, got {result.stderr!r}"
    assert lines[0].startswith("ERROR:"), f"not an ERROR line: {lines[0]!r}"
    return lines[0]


def test_help_answers_zero():
    env = TempEnv()
    try:
        for args in (["--help"], ["status", "--help"],
                     ["set", "--help"], ["run-dir", "--help"]):
            r = env.cli(*args)
            assert r.returncode == 0, f"{args}: {r.stderr!r}"
    finally:
        env.close()


def test_run_dir_without_config_exits_3_and_tells_agent_to_ask():
    env = TempEnv()
    try:
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert r.returncode == 3, f"exit {r.returncode}: {r.stderr!r}"
        assert r.stdout == "", f"stdout not empty: {r.stdout!r}"
        line = one_error_line(r)
        assert "ask the user" in line and "set" in line and "vault" in line
        assert "Traceback" not in r.stderr
    finally:
        env.close()


def test_set_vault_then_run_dir_prints_vault_research_folder():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        r = env.cli("set", "--vault", vault)
        assert r.returncode == 0, r.stderr
        saved = env.read_config()
        assert saved == {"obsidian_vault": os.path.realpath(vault)}

        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout) == {
            "dir": os.path.realpath(vault) + "/Research/Topic_20261120/"}
        assert not os.path.exists(os.path.join(vault, "Research")), \
            "run-dir must compute, never create folders"
    finally:
        env.close()


def test_set_no_vault_then_run_dir_prints_documents_folder():
    env = TempEnv()
    try:
        r = env.cli("set", "--no-vault")
        assert r.returncode == 0, r.stderr
        assert env.read_config() == {"obsidian_vault": None}

        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout) == {
            "dir": os.path.join(env.home_dir, "Documents",
                                "Topic_Research_20261120") + os.sep}
    finally:
        env.close()


def test_run_dir_after_vault_deleted_exits_3():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        env.cli("set", "--vault", vault)
        os.rmdir(vault)
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert r.returncode == 3, f"exit {r.returncode}: {r.stderr!r}"
        assert r.stdout == ""
        one_error_line(r)
    finally:
        env.close()


def test_set_vault_missing_or_not_a_directory_exits_1_without_writing():
    env = TempEnv()
    try:
        r = env.cli("set", "--vault", os.path.join(env.work, "nope"))
        assert r.returncode == 1, f"exit {r.returncode}"
        one_error_line(r)
        assert "existing directory" in r.stderr

        plain = os.path.join(env.work, "file.txt")
        with open(plain, "w") as fh:
            fh.write("x")
        r = env.cli("set", "--vault", plain)
        assert r.returncode == 1
        one_error_line(r)
        assert not os.path.exists(env.config_file()), \
            "a failed set must not write the config"
    finally:
        env.close()


def test_set_usage_errors_exit_2():
    env = TempEnv()
    try:
        for args in (["set"], ["set", "--vault", env.home_dir, "--no-vault"],
                     ["set", "--vault", ""],
                     ["run-dir"], ["run-dir", "--topic", "X", "--date", "20261"],
                     ["run-dir", "--topic", "X", "--date", "99999999"]):
            r = env.cli(*args)
            assert r.returncode == 2, f"{args}: exit {r.returncode}"
            assert "Traceback" not in r.stderr
    finally:
        env.close()


def test_corrupt_or_wrong_type_config_exits_1_naming_the_file():
    env = TempEnv()
    try:
        for text in ('{not json', '{"obsidian_vault": 42}',
                     '["a list"]', '{"obsidian_vault": ""}',
                     '{"obsidian_vault": "relative/Vault"}'):
            env.write_config(text)
            for args in (["run-dir", "--topic", "T", "--date", "20261120"],
                         ["status"]):
                r = env.cli(*args)
                assert r.returncode == 1, f"{text!r} {args}: exit {r.returncode}"
                line = one_error_line(r)
                assert env.config_file() in line, \
                    f"error must name the config file: {line!r}"
        # Bytes that are not UTF-8 also name the file (no bare codec error).
        with open(env.config_file(), "wb") as fh:
            fh.write(b'\xff\xfe{"obsidian_vault": null}')
        for args in (["run-dir", "--topic", "T"], ["status"]):
            r = env.cli(*args)
            assert r.returncode == 1, f"non-UTF-8 {args}: exit {r.returncode}"
            line = one_error_line(r)
            assert env.config_file() in line, \
                f"error must name the config file: {line!r}"
    finally:
        env.close()


def test_extra_config_keys_are_ignored():
    env = TempEnv()
    try:
        env.write_config('{"obsidian_vault": null, "future_field": 1}')
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["dir"].endswith(
            "Documents/Topic_Research_20261120/")
    finally:
        env.close()


def test_status_reports_each_state():
    env = TempEnv()
    try:
        r = env.cli("status")
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout) == {
            "configured": False, "obsidian_vault": None,
            "vault_exists": None, "config_file": env.config_file()}

        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        env.cli("set", "--vault", vault)
        r = env.cli("status")
        assert r.returncode == 0, r.stderr
        state = json.loads(r.stdout)
        assert state["configured"] is True
        assert state["vault_exists"] is True
        assert state["obsidian_vault"] == os.path.realpath(vault)

        os.rmdir(vault)
        r = env.cli("status")
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["vault_exists"] is False

        env.cli("set", "--no-vault")
        r = env.cli("status")
        assert r.returncode == 0, r.stderr
        state = json.loads(r.stdout)
        assert state["configured"] is True and state["obsidian_vault"] is None
    finally:
        env.close()


def test_xdg_unset_empty_or_relative_falls_back_to_home_config():
    env = TempEnv()
    try:
        fallback = os.path.join(env.home_dir, ".config",
                                "unjangled-research", "config.json")
        for kwargs in ({"drop_xdg": True}, {"xdg": ""},
                       {"xdg": "relative/path"}):
            r = env.cli("set", "--no-vault", **kwargs)
            assert r.returncode == 0, f"{kwargs}: {r.stderr}"
            assert os.path.isfile(fallback), \
                f"XDG_CONFIG_HOME={kwargs!r} must not be used"
            assert not os.path.exists(os.path.join(env.work, "relative")), \
                "a relative XDG_CONFIG_HOME must not write under the cwd"
            # remove between iterations: each case must write the fallback
            # itself, not inherit it from the previous one
            os.remove(fallback)
    finally:
        env.close()


def test_topic_slug_matches_the_engine_rule():
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)
    import output_location

    slug = output_location.topic_slug
    assert slug("PostgreSQL vs Supabase comparison") == \
        "Postgresql_vs_supabase_comparison"
    assert slug("What is the state of quantum computing?!") == \
        "What_is_the_state_of_quantum_computing"
    assert slug("") == "Research"
    assert slug("!!! --- ???") == "Research"
    assert slug("leading caps STAY lowercased") == "Leading_caps_stay_lowercased"
    long = slug("word " * 30)
    assert len(long) <= 40 and long == long[0].upper() + long[1:]
    assert "_" not in long[-1] and not long.endswith("_")
    for ch in long:
        assert ch.isalnum() or ch == "_", f"unsafe character {ch!r} in {long!r}"

    assert slug("Topic") == "Topic"

    docs = output_location.documents_run_dir("Topic", "20261120")
    vault = output_location.vault_run_dir("/tmp/Vault", "Topic", "20261120")
    assert docs.name == "Topic_Research_20261120"
    assert docs.parent.name == "Documents"
    assert vault.name == "Topic_20261120"
    assert vault.parent.name == "Research" and vault.parent.parent.name == "Vault"


def test_run_dir_long_topic_is_slugified_for_vault_layout():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        env.cli("set", "--vault", vault)
        question = ("PostgreSQL vs Supabase comparison!! extra words that "
                    "go on and on forever 2026")
        r = env.cli("run-dir", "--topic", question, "--date", "20261120")
        assert r.returncode == 0, r.stderr
        folder = json.loads(r.stdout)["dir"]
        name = folder.rstrip("/").rsplit("/", 1)[-1]
        assert name == "Postgresql_vs_supabase_comparison_extra_20261120"
        assert len(name) <= 40 + len("_20261120")
    finally:
        env.close()


def test_config_file_permissions_match_plain_open():
    env = TempEnv()
    try:
        r = env.cli("set", "--no-vault")
        assert r.returncode == 0, r.stderr
        sibling = os.path.join(env.work, "sibling.json")
        with open(sibling, "w") as fh:
            fh.write("{}\n")
        cfg_mode = stat.S_IMODE(os.stat(env.config_file()).st_mode)
        assert cfg_mode == stat.S_IMODE(os.stat(sibling).st_mode)
    finally:
        env.close()


def test_nothing_written_outside_temp_dirs():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        for args in (["status"], ["set", "--vault", vault],
                     ["run-dir", "--topic", "Topic", "--date", "20261120"]):
            assert env.cli(*args).returncode == 0
        allowed_roots = (env._tmp.name,)
        for root in (env.home_dir, env.xdg):
            assert root.startswith(allowed_roots)
        top = sorted(os.listdir(env._tmp.name))
        assert set(top) <= {"home", "xdg", "work"}, \
            f"writes escaped the temp dirs: {top}"
        assert os.listdir(env.work) == [], \
            "run-dir and set must not write in the working directory"
    finally:
        env.close()


def test_no_save_fallback_without_config_prints_documents_and_saves_nothing():
    """The stated-choices path with nobody to ask (refactor sweep, entry
    1.9): --no-save-fallback resolves the no-config exit 3 to the no-vault
    folder for this run only, writes no config, and leaves the next
    interactive run still asking."""
    env = TempEnv()
    try:
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120",
                    "--no-save-fallback")
        assert r.returncode == 0, f"exit {r.returncode}: {r.stderr!r}"
        assert json.loads(r.stdout) == {
            "dir": os.path.join(env.home_dir, "Documents",
                                "Topic_Research_20261120") + os.sep}
        assert r.stderr == "", f"nothing to report with no config: {r.stderr!r}"
        assert not os.path.exists(env.config_file()), \
            "--no-save-fallback must never save a choice"
        again = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert again.returncode == 3, (
            f"next interactive run must still exit 3, got "
            f"{again.returncode}")
    finally:
        env.close()


def test_no_save_fallback_with_vanished_vault_uses_documents_and_keeps_config():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        assert env.cli("set", "--vault", vault).returncode == 0
        os.rmdir(vault)
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120",
                    "--no-save-fallback")
        assert r.returncode == 0, f"exit {r.returncode}: {r.stderr!r}"
        assert json.loads(r.stdout) == {
            "dir": os.path.join(env.home_dir, "Documents",
                                "Topic_Research_20261120") + os.sep}
        assert env.read_config()["obsidian_vault"] == os.path.realpath(vault), \
            "the stale config must be left exactly as it was"
        notes = [ln for ln in r.stderr.splitlines() if ln.strip()]
        assert len(notes) == 1 and notes[0].startswith("NOTE: ") \
            and "no longer exists" in notes[0] \
            and "for this run only" in notes[0], (
            f"a vanished vault must be named in one NOTE line: {r.stderr!r}")
        again = env.cli("run-dir", "--topic", "Topic", "--date", "20261120")
        assert again.returncode == 3, (
            f"next interactive run must still exit 3, got "
            f"{again.returncode}")
    finally:
        env.close()


def test_no_save_fallback_loses_to_a_valid_saved_choice():
    env = TempEnv()
    try:
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        assert env.cli("set", "--vault", vault).returncode == 0
        with_flag = env.cli("run-dir", "--topic", "Topic",
                            "--date", "20261120", "--no-save-fallback")
        without_flag = env.cli("run-dir", "--topic", "Topic",
                               "--date", "20261120")
        assert with_flag.returncode == without_flag.returncode == 0
        assert with_flag.stdout == without_flag.stdout, (
            "a valid saved choice must win over --no-save-fallback")
        assert json.loads(with_flag.stdout) == {
            "dir": os.path.realpath(vault) + "/Research/Topic_20261120/"}
    finally:
        env.close()


def test_no_save_fallback_does_not_paper_over_a_corrupt_config():
    env = TempEnv()
    try:
        env.write_config("{ not json")
        r = env.cli("run-dir", "--topic", "Topic", "--date", "20261120",
                    "--no-save-fallback")
        assert r.returncode == 1, f"exit {r.returncode}: {r.stderr!r}"
        line = one_error_line(r)
        assert "config" in line
    finally:
        env.close()


def test_config_path_is_a_directory_fails_every_command_with_one_error():
    """A directory where config.json belongs (epic 2, E2-R10): every
    command says so plainly and exits 1 — asking the user for a vault
    cannot fix it. On 1721ce0 status exited 0 with configured:false,
    run-dir exited 3, --no-save-fallback printed the documents folder,
    and set failed with 'cannot write … Is a directory'."""
    env = TempEnv()
    try:
        os.makedirs(env.config_file())  # the config path is a directory
        vault = os.path.join(env.home_dir, "Vault")
        os.makedirs(vault)
        cases = (
            ["status"],
            ["run-dir", "--topic", "T", "--date", "20261120"],
            ["run-dir", "--topic", "T", "--date", "20261120",
             "--no-save-fallback"],
            ["set", "--no-vault"],
            ["set", "--vault", vault],
        )
        for args in cases:
            r = env.cli(*args)
            assert r.returncode == 1, (
                f"{args}: exit {r.returncode}: {r.stderr!r}")
            line = one_error_line(r)
            assert env.config_file() in line, (
                f"error must name the config path: {line!r}")
            assert "is a directory" in line, line
            assert "remove or rename" in line, line
            assert "Traceback" not in r.stderr
            assert r.stdout == "", f"{args}: stdout not empty: {r.stdout!r}"
        assert os.listdir(env.config_file()) == [], \
            "nothing may be written into the directory"
        assert not any(name.startswith("config.json.")
                       for name in os.listdir(
                           os.path.dirname(env.config_file()))), \
            "set must not leave temp files beside it"
    finally:
        env.close()


def test_help_lists_exit_codes_with_the_directory_case():
    """E2-R10: --help lists the exit codes, the directory case under 1."""
    env = TempEnv()
    try:
        r = env.cli("--help")
        assert r.returncode == 0, r.stderr
        assert "Exit codes" in r.stdout
        assert "directory" in r.stdout and "remove or rename" in r.stdout
        listed = r.stdout.split("Exit codes", 1)[1].splitlines()
        for code in ("0", "1", "2", "3"):
            assert any(l.strip().startswith(code + "  ") for l in listed), \
                f"exit code {code} not listed"
    finally:
        env.close()


def test_set_write_failure_keeps_the_cannot_write_line():
    """An unwritable config dir keeps 1721ce0's OSError wording (the
    directory case is ValueError; this arm must stay byte-identical)."""
    env = TempEnv()
    try:
        cfgdir = os.path.dirname(env.config_file())
        os.makedirs(cfgdir)
        if os.geteuid() == 0:
            return  # permissions do not stop root; nothing to pin
        os.chmod(cfgdir, 0o555)
        try:
            r = env.cli("set", "--no-vault")
            assert r.returncode == 1, f"exit {r.returncode}"
            line = one_error_line(r)
            assert line.startswith("ERROR: cannot write "), line
            assert env.config_file() in line
            assert "Traceback" not in r.stderr
        finally:
            os.chmod(cfgdir, 0o755)
    finally:
        env.close()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"all {len(tests)} output_location tests ran and passed")
