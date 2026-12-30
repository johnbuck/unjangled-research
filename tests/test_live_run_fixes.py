#!/usr/bin/env python3
"""Faults a live run found: CJK text read as emoji by the HTML check, a
saved page compared with a quote without the quote's own normalisation,
no way to correct a registered title, and no way to remove a stored
quote. All data here is invented; nothing touches the network.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)


def run(script, *args):
    return subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, script), *args],
        capture_output=True, text=True)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class InATempFolder(unittest.TestCase):
    """Each case works in its own empty folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def ok_json(self, script, *args):
        r = run(script, *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)


# -- HTML check: CJK text is not emoji --------------------------------------

CJK_REPORT = (
    "# Sample\n\n"
    "## Overview\n\n"
    "The vendor page is titled 「架空ツール」リリース and lists 三维角色生成, "
    "삼차원 캐릭터 and 【速報】 ｆｕｌｌｗｉｄｔｈ forms [1].\n\n"
    "## Sources\n\n"
    "[1] Example (2026). \"架空ツール生成の手引き\". https://example.com/a\n"
)


class TheHtmlCheck(InATempFolder):
    def render(self):
        md = os.path.join(self.tmp, "report.md")
        html = os.path.join(self.tmp, "report.html")
        write_text(md, CJK_REPORT)
        r = run("render_report.py", "--report", md, "--theme", "neutral",
                "--out", html)
        self.assertEqual(r.returncode, 0, r.stderr)
        return md, html

    def verify_with(self, markup):
        """Run the HTML check on the page with ``markup`` added to it."""
        md, html = self.render()
        page = read_text(html)
        write_text(html, page.replace("</body>", markup + "</body>"))
        return run("verify_html.py", "--html", html, "--md", md)

    def caught(self, character):
        r = self.verify_with(f"<p>{character}</p>")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("emojis in HTML", r.stdout)

    def test_japanese_chinese_and_korean_text_passes(self):
        md, html = self.render()
        r = run("verify_html.py", "--html", html, "--md", md)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_directory_tree_passes(self):
        r = self.verify_with(
            "<pre>run/\n\u251c\u2500\u2500 a\n\u2502   \u2514\u2500\u2500 b\n"
            "\u2554\u2550\u2557</pre>")
        self.assertEqual(r.returncode, 0, r.stdout)

    # emoji are still caught

    def test_emoji_rocket(self):
        self.caught("\U0001F680")

    def test_emoji_face(self):
        self.caught("\U0001F600")

    def test_emoji_flag(self):
        self.caught("\U0001F1EF\U0001F1F5")

    def test_emoji_check_mark_button(self):
        self.caught("\u2705")

    def test_emoji_star(self):
        self.caught("\u2B50")

    def test_emoji_warning_sign(self):
        self.caught("\u26A0\uFE0F")

    def test_emoji_play(self):
        self.caught("\u25B6")

    def test_emoji_circled_m(self):
        self.caught("\u24C2")

    def test_emoji_circled_ideograph_shown_as_emoji(self):
        self.caught("\u3299\uFE0F")

    def test_emoji_copyright_shown_as_emoji(self):
        self.caught("\u00A9\uFE0F")

    def test_emoji_mahjong_tile(self):
        self.caught("\U0001F004")

    def test_emoji_squared_ideograph(self):
        self.caught("\U0001F21A")

    # symbols the check caught before are still caught

    def test_symbol_circled_a(self):
        self.caught("\u24B6")

    def test_symbol_black_square(self):
        self.caught("\u25A0")

    def test_symbol_white_circle(self):
        self.caught("\u25CB")

    def test_symbol_curved_arrow(self):
        self.caught("\u2934")

    def test_symbol_left_arrow(self):
        self.caught("\u2B05")

    def test_symbol_pentagon(self):
        self.caught("\u2B1F")

    def test_symbol_wavy_dash(self):
        self.caught("\u3030")

    def test_symbol_part_alternation_mark(self):
        self.caught("\u303D")

    def test_symbol_circled_ideograph_without_selector(self):
        self.caught("\u3297")

    def test_symbol_circled_secret_without_selector(self):
        self.caught("\u3299")


# -- quote check: the saved copy is normalised like the quote ----------------

SID = "0123456789abcdef"
THREAD = "https://www.reddit.com/r/example/comments/abc123/invented/"
SAVED = (
    "Reddit thread archive snapshot\n\n"
    "I didn\u2019t expect the invented\u00a0rig to hold,\n"
    "but it survived\n\n"
    "three \u201cheavy\u201d test poses.\n"
)


class TheQuoteCheck(InATempFolder):
    def quote_check(self, quote):
        d = self.tmp
        write_text(os.path.join(d, "sources.jsonl"), json.dumps(
            {"source_id": SID, "title": "Invented thread",
             "raw_url": THREAD}) + "\n")
        write_text(os.path.join(d, "evidence.jsonl"), json.dumps(
            {"evidence_id": "ev1", "source_id": SID, "quote": quote,
             "evidence_type": "direct_quote"}) + "\n")
        os.makedirs(os.path.join(d, "snapshots"))
        write_text(os.path.join(d, "snapshots", f"{SID}.txt"), SAVED)
        return run("verify_citations_v2.py", "--dir", d, "--json")

    def test_saved_copy_line_breaks_spaces_and_apostrophes_match(self):
        r = self.quote_check("I didn't expect the invented rig to hold, but "
                             "it survived three \"heavy\" test poses.")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads(r.stdout)["fidelity_misses"], 0)

    def test_different_words_still_miss_against_the_saved_copy(self):
        r = self.quote_check("I didn't expect the invented rig to hold, but "
                             "it survived four \"heavy\" test poses.")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["miss_ids"], ["ev1"])


class WithRegisteredSources(InATempFolder):
    def run_with_sources(self):
        d = self.tmp
        ok = run("citation_manager.py", "init-run", "--out-dir", d,
                 "--query", "q")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        ids = [self.ok_json(
            "citation_manager.py", "register-source", "--json",
            json.dumps({"raw_url": f"https://example.com/{n}",
                        "title": f"Wrong title {n}"}),
            "--dir", d)["source_id"] for n in (1, 2)]
        return d, ids

    def run_with_quotes(self):
        d, ids = self.run_with_sources()
        eids = [self.ok_json(
            "evidence_store.py", "add", "--dir", d, "--json",
            json.dumps({"source_id": ids[0], "quote": quote,
                        "evidence_type": "direct_quote"}))["evidence_id"]
            for quote in ("badly cut off mid wo", "a whole invented line",
                          "another invented line")]
        return d, eids


# -- citation_manager set-title ----------------------------------------------

class SetTitle(WithRegisteredSources):
    def test_set_title_corrects_one_registered_source(self):
        d, ids = self.run_with_sources()
        path = os.path.join(d, "sources.jsonl")
        before = read_bytes(path).splitlines()
        out = self.ok_json("citation_manager.py", "set-title", "--dir", d,
                           "--source-id", ids[0], "--title", "  Right title  ")
        self.assertEqual(out, {"status": "updated", "source_id": ids[0],
                               "old_title": "Wrong title 1",
                               "title": "Right title"})
        after = read_bytes(path).splitlines()
        old, new = json.loads(before[0]), json.loads(after[0])
        self.assertEqual(new, {**old, "title": "Right title"})
        self.assertEqual(after[1:], before[1:])
        bib = run("citation_manager.py", "export-bibliography", "--dir", d)
        self.assertIn('"Right title"', bib.stdout)
        self.assertNotIn("Wrong title 1", bib.stdout)

    def refused(self, source_id, title):
        d, ids = self.run_with_sources()
        path = os.path.join(d, "sources.jsonl")
        before = read_bytes(path)
        r = run("citation_manager.py", "set-title", "--dir", d,
                "--source-id", source_id or ids[0], "--title", title)
        self.assertEqual(r.returncode, 1)
        self.assertIn("error", json.loads(r.stderr))
        self.assertEqual(read_bytes(path), before)

    def test_set_title_refuses_an_unknown_source(self):
        self.refused("ffffffffffffffff", "Right title")

    def test_set_title_refuses_a_blank_title(self):
        self.refused(None, "   ")


# -- the table of subreddits searched is not a claim -------------------------

SEARCHED_HEADER = "| Subreddit searched | Threads cited |\n|---|---|\n"


class TheSearchedTable(InATempFolder):
    def extracted_claims(self, rows):
        d = self.tmp
        md = os.path.join(d, "report.md")
        write_text(md, "# Home storage\n\n## Limitations\n\n"
                       "This report only covers home storage.\n\n"
                       + SEARCHED_HEADER + rows +
                       "\n## Sources\n\n[1] A (2026). \"T\". "
                       "https://example.com/a\n")
        self.ok_json("extract_claims.py", "extract", "--report", md,
                     "--dir", d)
        with open(os.path.join(d, "claims.jsonl"), encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def test_searched_subreddits_table_is_not_claim_checked(self):
        claims = self.extracted_claims(
            "| r/homelab | 3 |\n| r/datahoarder | 0 |\n")
        self.assertEqual(
            [(c["text"], c["claim_type"]) for c in claims],
            [("This report only covers home storage.", "scope")])

    def test_a_row_with_anything_added_is_still_checked(self):
        claims = self.extracted_claims(
            "| r/homelab | 3 |\n| r/datahoarder | 0, all spam |\n")
        self.assertIn("all spam", claims[0]["text"])

    def test_the_documented_table_is_the_one_skipped(self):
        doc = read_text(os.path.join(HERE, "..", "reference",
                                     "reddit-archives.md"))
        table = doc[doc.index("| Subreddit searched |"):]
        table = table[:table.index("```")]
        table = table.replace("<subreddit>", "homelab").replace("<n>", "0")
        from forum_sources import without_forum_entries
        self.assertEqual(without_forum_entries(table).strip(), "")

    def test_the_table_does_not_move_the_readability_scores(self):
        from readability_check import measure

        def report(table):
            return ("# Home storage\n\n## Limitations\n\n"
                    "This report only covers home storage. Owners keep small "
                    "servers close to the files they use.\n\n" + table +
                    "## Sources\n\n[1] A (2026). \"T\". "
                    "https://example.com/a\n")

        rows = "".join(f"| r/pipeline{i} | 0 |\n" for i in range(30))
        self.assertEqual(measure(report(SEARCHED_HEADER + rows + "\n")),
                         measure(report("")))


# -- the gate chain's count file is never half written ------------------------

class TheCountFile(InATempFolder):
    def test_a_cut_short_write_keeps_the_old_counts(self):
        import run_gate_chain

        d = self.tmp
        path = os.path.join(d, run_gate_chain.STATE_NAME)
        run_gate_chain.write_state(d, {"attempts": 9, "retries": 2})
        before = read_bytes(path)

        def cut_short(obj, f, **kwargs):
            f.write('{"attem')
            raise OSError("no space left on device")

        with mock.patch.object(run_gate_chain.json, "dump", cut_short):
            with self.assertRaises(OSError):
                run_gate_chain.write_state(d, {"attempts": 10, "retries": 3})
        self.assertEqual(read_bytes(path), before)
        self.assertEqual(os.listdir(d), [run_gate_chain.STATE_NAME])


# -- evidence_store remove ---------------------------------------------------

class Remove(WithRegisteredSources):
    def test_remove_names_the_rows_it_removed_and_keeps_the_rest(self):
        d, eids = self.run_with_quotes()
        path = os.path.join(d, "evidence.jsonl")
        before = read_bytes(path).splitlines()
        out = self.ok_json("evidence_store.py", "remove", "--dir", d,
                           "--id", eids[0], "--id", eids[2])
        self.assertEqual(out["status"], "removed")
        self.assertEqual(
            [(r["evidence_id"], r["quote"]) for r in out["removed"]],
            [(eids[0], "badly cut off mid wo"),
             (eids[2], "another invented line")])
        self.assertEqual(read_bytes(path).splitlines(), [before[1]])

    def test_remove_with_an_unknown_id_removes_nothing(self):
        d, eids = self.run_with_quotes()
        path = os.path.join(d, "evidence.jsonl")
        before = read_bytes(path)
        r = run("evidence_store.py", "remove", "--dir", d,
                "--id", eids[0], "--id", "ffffffffffffffff")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ffffffffffffffff", json.loads(r.stderr)["error"])
        self.assertEqual(read_bytes(path), before)


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                 "root writes into a read-only folder")
class AFailedWrite(WithRegisteredSources):
    def one_error_line(self, d, store, args):
        before = read_bytes(store)
        os.chmod(d, 0o500)    # the temp file cannot be created
        try:
            r = run(*args)
        finally:
            os.chmod(d, 0o700)
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be written", json.loads(r.stderr)["error"])
        self.assertEqual(read_bytes(store), before)

    def test_a_failed_remove_is_one_json_error_line(self):
        d, eids = self.run_with_quotes()
        self.one_error_line(
            d, os.path.join(d, "evidence.jsonl"),
            ("evidence_store.py", "remove", "--dir", d, "--id", eids[0]))

    def test_a_failed_set_title_is_one_json_error_line(self):
        d, _ids = self.run_with_sources()
        store = os.path.join(d, "sources.jsonl")
        with open(store, encoding="utf-8") as f:
            sid = json.loads(f.readline())["source_id"]
        self.one_error_line(
            d, store,
            ("citation_manager.py", "set-title", "--dir", d,
             "--source-id", sid, "--title", "Right title"))


if __name__ == "__main__":
    unittest.main()
