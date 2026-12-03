#!/usr/bin/env python3
"""First-run doc checks (epic-first-run-docs entry 1, E4-R4/E4-R5/E4-R7;
the intake wording from epic-follow-ups-from-review entry 4, E6-R4).

Checked here, read-only over README.md and SKILL.md:

  1. README has a '## First run' section between '## Install' and
     '## Use', holding a notes-to-slides example prompt, the
     ask-once output-location sentence, and the intake sentence: the
     choices are asked through the harness's question tool when it has
     one, one numbered menu is the fallback, and "use your
     recommendations" is the menu answer that accepts every marked
     default;
  2. each depth's duration in the section equals SKILL.md's Mode
     Selection tree — parsed from SKILL.md, never hard-coded, bound to
     the mode name on one line;
  3. the section's output tree names the files the scripts really
     write: the renderer defaults derived from render_lib.default_out_path
     (report.md -> report.html; deck.json -> deck.html and deck.pptx)
     plus report.pdf and the run-folder record files;
  4. the section shows both run-folder layouts, derived from
     output_location.vault_run_dir and documents_run_dir by substituting
     [Topic]/[YYYYMMDD]/<vault> placeholders;
  5. report.html is marked as the file to open first (report.md when
     Markdown alone was chosen), the *.jsonl files are called the
     evidence trail, report.md is said to end with its ## Sources list,
     the "Citations not checked" note is explained, and the topic
     folder name rule is stated;
  6. the Use section sends a deck made from the user's own notes to its
     own run folder, and says the same intake rule as First run — the
     question tool when the harness has one, the numbered menu as the
     fallback — keeping "then runs to delivery without further
     questions".

Fails on ad1692e (no First run section) and on a scratch README with one
duration changed; the two intake pins fail on the wording at 7e24f72
("sends one menu of choices"). Read-only: reads docs and imports two
scripts modules for the derived expectations; writes nothing and needs
no network.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import output_location  # noqa: E402
import render_lib  # noqa: E402

README = os.path.join(ROOT, "README.md")
SKILL = os.path.join(ROOT, "SKILL.md")

MODES = ("quick", "standard", "deep", "ultradeep")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def section(text, start, end):
    """The slice of text from the start heading up to the end heading."""
    assert start in text, f"heading not found: {start!r}"
    begin = text.index(start)
    stop = text.find(end, begin + len(start))
    assert stop != -1, f"heading not found after {start!r}: {end!r}"
    return text[begin:stop]


def first_run_section():
    return section(read(README), "## First run", "## Use")


def mode_durations():
    """{mode: (lo, hi)} parsed from SKILL.md's Mode Selection tree, the
    one source of the durations (quick (3 phases, 2-5 min) ...)."""
    durations = {}
    for line in read(SKILL).splitlines():
        m = re.search(
            r"-->\s*(" + "|".join(MODES) + r")\s*"
            r"\(\d+\+?\s*phases,\s*(\d+)-(\d+)\s*min\)", line)
        if m:
            durations[m.group(1)] = (m.group(2), m.group(3))
    return durations


def test_section_sits_between_install_and_use():
    text = read(README)
    assert text.index("## Install") < text.index("## First run") < \
        text.index("## Use"), "First run must sit between Install and Use"


def test_deck_prompt_and_ask_once_are_in_the_section():
    """First run says intake asks through the harness's question tool
    first (pickable options, the recommendation marked in each) and
    sends one numbered menu only as the fallback, with "use your
    recommendations" still the menu answer that accepts every marked
    default (E6-R4). Fails on the earlier wording, "sends one menu of
    choices"."""
    body = first_run_section()
    flat = " ".join(body.split())
    assert re.search(r"(?i)\bnotes\b[^\n]*\bslides\b", body), (
        "the section needs a notes-to-slides example prompt")
    assert re.search(r"asks once", body), (
        "the section must say the output location is asked once")
    assert re.search(r"remembers the answer", body)
    assert re.search(
        r"Before any work starts.*?question tool when it has one", flat), (
        "the section must say the skill asks for the choices through the "
        "harness's question tool before any work, when the harness has one")
    assert re.search(r"pickable options", flat) and \
        re.search(r"recommendation marked", flat), (
            "the section must say how the tool shows each choice")
    assert "one numbered menu as the fallback" in flat, (
        "the section must say one numbered menu is the fallback for a "
        "harness without a question tool")
    assert not re.search(r"one menu of choices|sends one menu\b", flat), (
        "the section must not say the skill sends one menu: the menu is "
        "the fallback, not the whole of intake")
    assert "use your recommendations" in flat and \
        "accepts every marked default" in flat, (
            "the section must still name 'use your recommendations' as "
            "the menu answer that accepts every marked default")


def test_durations_match_skills_mode_tree():
    durations = mode_durations()
    assert set(durations) == set(MODES), (
        f"SKILL.md's Mode Selection tree did not parse into the four "
        f"modes; found: {sorted(durations)}")
    body = first_run_section()
    for mode, (lo, hi) in durations.items():
        assert re.search(
            rf"\b{mode}\b[^\n]*?\b{lo}-{hi} min\b", body), (
            f"the First run section does not give {mode} its SKILL.md "
            f"duration {lo}-{hi} min on the mode's line")


def test_tree_names_the_real_default_files():
    body = first_run_section()
    # the renderers' default names, derived from the shared helper
    for source, suffix in (("report.md", ".html"),
                           ("deck.json", ".html"),
                           ("deck.json", ".pptx")):
        out = render_lib.default_out_path(source, suffix).name
        assert source in body, source
        assert out in body, out
    # the conditional PDF and the run-folder record files (SKILL.md's
    # Output Contract plus the gate chain's numbering map)
    for name in ("report.pdf", "sources.jsonl", "evidence.jsonl",
                 "claims.jsonl", "run_manifest.json",
                 "display_numbers.json"):
        assert name in body, name


def test_tree_names_no_file_the_scripts_never_write():
    """Every file the section's fenced tree lists must be one of the
    eleven files a run really writes (the renderer defaults above plus
    the record files), so a stray file cannot drift in unnoticed."""
    allowed = {
        "report.md", "report.html", "report.pdf",
        "deck.json", "deck.html", "deck.pptx",
        "sources.jsonl", "evidence.jsonl", "claims.jsonl",
        "run_manifest.json", "display_numbers.json",
    }
    for line in first_run_section().splitlines():
        m = re.match(r"[│├└]+[\s─]*([A-Za-z_.0-9]+)", line.strip())
        if m:
            assert m.group(1) in allowed, (
                f"the tree lists {m.group(1)}, which no script writes")


def test_both_layouts_come_from_output_location():
    body = first_run_section()
    topic, date = "Topic", "20261121"

    def placeholder(path):
        # the real folder the script computes, with the run's own values
        # swapped for the README placeholders and the home directory for ~
        home = os.path.expanduser("~")
        out = str(path)
        if out.startswith(home):
            out = "~" + out[len(home):]
        out = out.replace(topic, "[Topic]").replace(date, "[YYYYMMDD]")
        return out + os.sep

    vault = placeholder(output_location.vault_run_dir("<vault>", topic, date))
    docs = placeholder(output_location.documents_run_dir(topic, date))
    for layout in (vault, docs):
        assert layout in body, (
            f"the section does not show the layout {layout}")


def test_section_marks_the_file_to_open_and_explains_the_record():
    body = first_run_section()
    assert re.search(r"report\.html[^\n]*\bopen\b", body), (
        "the tree must mark report.html as the file to open")
    assert re.search(
        r"Markdown alone was chosen[^.]*\breport\.md\b[^.]*?\bopen\b",
        body), ("the Markdown-only fallback (open report.md) is missing")
    assert "## Sources" in body, (
        "the section must say report.md ends with its ## Sources list")
    assert "evidence trail" in body
    assert "Citations not checked" in body, (
        "the section must explain the Citations not checked note")
    assert "accented" in body and "non-Latin" in body, (
        "the topic folder name rule is missing")
    limit = len(output_location.topic_slug("a" * 200))
    assert re.search(rf"joined\s+by\s+underscores\s+and\s+cut\s+to\s+"
                     rf"{limit}\s+characters", body), (
        f"the topic folder rule must say words are joined by underscores "
        f"and cut to {limit} characters (output_location.topic_slug)")
    assert "`Research`" in body, (
        "the empty-topic fallback (a folder named Research) is missing")


def test_use_sends_decks_from_notes_to_their_own_run_folder():
    use = section(read(README), "## Use", "## Tests")
    assert re.search(r"[Dd]eck\b[^\n]*\bown notes\b[^\n]*own run folder",
                     use), (
        "Use must say a deck from the user's own notes gets its own "
        "run folder")


def test_use_says_question_tool_first_with_the_menu_as_fallback():
    """Use says the same intake rule as First run (E6-R4): the choices
    are asked through the harness's question tool when it has one, one
    numbered menu is the fallback, and the run then goes to delivery
    without further questions."""
    flat = " ".join(section(read(README), "## Use", "## Tests").split())
    assert re.search(
        r"Before any work starts.*?question tool when it has one", flat), (
        "Use must say the choices are asked through the harness's "
        "question tool before any work, when the harness has one")
    assert "one numbered menu as the fallback" in flat, (
        "Use must say one numbered menu is the fallback")
    assert not re.search(r"\bin one menu\b", flat), (
        "Use must not say the choices are asked in one menu: the menu "
        "is the fallback")
    assert "then runs to delivery without further questions" in flat, (
        "Use must keep 'then runs to delivery without further questions'")


if __name__ == "__main__":
    test_section_sits_between_install_and_use()
    test_deck_prompt_and_ask_once_are_in_the_section()
    test_durations_match_skills_mode_tree()
    test_tree_names_the_real_default_files()
    test_tree_names_no_file_the_scripts_never_write()
    test_both_layouts_come_from_output_location()
    test_section_marks_the_file_to_open_and_explains_the_record()
    test_use_sends_decks_from_notes_to_their_own_run_folder()
    test_use_says_question_tool_first_with_the_menu_as_fallback()
    print("all 9 first-run doc checks ran and passed")
