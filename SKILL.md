---
name: unjangled-research
description: Use when the user needs multi-source research with citation tracking, evidence persistence, and structured report generation. Triggers on "deep research", "comprehensive analysis", "research report", "compare X vs Y", "analyze trends", or "state of the art". Not for simple lookups, debugging, or questions answerable with 1-2 searches. The skill also composes slide decks — a self-contained animated HTML deck and an editable PowerPoint (.pptx) from the same slide list — from finished research, from an existing report, or from the user's own notes or outline; triggers on "slide deck", "slides", "presentation", "PowerPoint", ".pptx", "make a deck", or "turn this into slides". Also renders a themed HTML report and a PDF.
---

# Unjangled Research

## Core Purpose

Deliver citation-tracked research reports through a structured pipeline with evidence persistence, source identity management, claim-level verification, and progressive context management.

**Autonomy Principle:** Autonomy begins after intake. Before any research or deck work, surface the options and let the operator choose ([intake.md](./reference/intake.md)) — or accept the choices the request already states. Once intake is answered, run independently to delivery: infer assumptions from context, stop only for blocking errors, and surface high-materiality assumptions explicitly in the Introduction and Methodology rather than silently defaulting.

---

## Available outputs

The operator chooses what a run delivers; nothing is rendered that was not chosen at intake. The choices are made at [intake.md](./reference/intake.md) before any work starts. The available outputs: a markdown report (the primary source of truth, written on every research run), a themed HTML report, an HTML slide deck, an editable PowerPoint (.pptx) file, and a PDF. The report is the research output; decks are authored as a JSON slide list and rendered from it — from finished research, from an existing report, or from the user's own notes or outline, all covered in [slide-decks.md](./reference/slide-decks.md). Intake words used throughout: the format is the report's shape and length (one of five); the mode is the run's research effort (quick, standard, deep or ultradeep); the theme is the colors, fonts and optional logo a folder under `themes/` sets; the contested posture is describe (each side at its strongest, no winner picked) or verdict (the report also weighs in). A gate is an automated check an output must pass before delivery. The agent runs every command from the skill directory (the folder containing `scripts/` and `themes/`). Each run writes to its own run folder (the folder holding one run's outputs), and its run manifest (`run_manifest.json`) holds the run's recorded choices.

| Output | When | Command |
|---|---|---|
| Markdown report | Every research run (the source of truth); the only delivered output when chosen alone | written in Phase 8, the final phase, which assembles the report (see Workflow Overview); no render command |
| HTML report | When chosen at intake (the recommended reading copy) | `python3 scripts/render_report.py --report [report.md] --manifest [run_dir]/run_manifest.json --format [format] --theme <theme>` |
| HTML slide deck | When chosen at intake, or a deck request | `python3 scripts/render_deck.py --slides [deck.json] --theme <theme>` — or `--report [report.md]` straight from a finished report |
| PowerPoint (.pptx) | When chosen at intake, or an editable-slides request | `python3 scripts/render_pptx.py --slides [deck.json] --theme <theme>` — or `--report [report.md]` straight from a finished report |
| PDF | When chosen at intake; when `command -v weasyprint` prints nothing, reported as not produced, never silently dropped (see Phase 8 gates) | `command -v weasyprint`, then `weasyprint [report.html] [report.pdf]` — rendered from the gated HTML report |

Theme QA gate on every rendered output (report, deck, .pptx): `python3 scripts/check_theme.py [report.html|deck.html|deck.pptx] --theme <theme>` — must report 0 errors before that output is delivered. On a research run the deck and the .pptx are additional outputs, never a replacement for the report; a deck requested on its own needs no research run at all.

The theme is the one chosen at intake, read from `intake.theme` in the run manifest (`neutral` when the run records none), and the same value goes to every renderer and to `check_theme.py`. A deck on its own (no research run) takes the deck-only menu's answer as its theme.

`--out` is optional in every renderer. Omitted, each writes beside its input, under the input's stem, and prints the path it wrote: a report `report.md` renders to `report.html`; a deck from a slide list `deck.json` renders to `deck.html` and `deck.pptx`; a deck from a report or model renders to `<stem>_deck.html` and `<stem>_deck.pptx` (`report.md` → `report_deck.html`, `m.json` → `m_deck.html`). A default never overwrites the input.

---

## Step 0 — Intake

Before ANY research or deck work begins, run the intake in [intake.md](./reference/intake.md): when the host exposes a structured question tool, ask through it first per intake.md's [tool-first rule](./reference/intake.md#ask-first-through-the-structured-question-tool) — one question per choice, the recommendation marked — otherwise send the menu as one message, mark one recommendation per choice with a one-line reason, and wait for the operator's answer. A reply from the tool that is not a person's answer (a stand-in sentence, a timeout, a blank) is not an answer: send the numbered menu and wait. A deck request with no research run (slide-deck paths B and C) uses the deck-only menu. A request that already states every choice makes the one-line confirmation the first text the agent writes in the run — after loading the skill and its references, before any work (init-run, search, file writes), with no narration before it — and records the choices with `--answered-by request`; the ordered steps, the exact confirmation template, and worked examples are in intake.md's [When every choice is already stated](./reference/intake.md#when-every-choice-is-already-stated) section. NO research phase, slide-list writing, or rendering starts until intake is answered — outputs, format, mode, theme, and contested posture are chosen at intake, not discovered mid-run. Running under an orchestrator with no person present follows intake.md's needs-input rule: return the block, stop, and let the orchestrator re-invoke with the choices stated — unless the caller said to take the defaults, in which case take them and list them in the final message.

**Output location — asked once, remembered.** The first time a run or a deck needs a folder, run `python3 scripts/output_location.py run-dir --topic "[question]"`. It prints `{"dir": "<folder>/"}`: `<vault>/Research/[Topic]_[YYYYMMDD]/` when an Obsidian vault (the folder the Obsidian note-taking app keeps your notes in) is saved, `~/Documents/[Topic]_Research_[YYYYMMDD]/` when it is not. Exit 3 means no location is saved yet, or the saved vault vanished: ask the user once where their Obsidian vault is, or whether they have none, run `python3 scripts/output_location.py set --vault PATH` or `set --no-vault`, run `run-dir` again for the folder, and never ask again. `python3 scripts/output_location.py status` reports the saved choice at any time. Every run folder, research runs and decks alike, comes from this command. When nobody can be asked (an orchestrator stated every choice) and `run-dir` exits 3, run `run-dir --no-save-fallback` and use the `~/Documents/[Topic]_Research_[YYYYMMDD]/` folder it prints for this run only, without running `set`, so the first interactive run still asks; a folder the stated choices name wins.

---

## Slide decks

When the user wants a deck, slides, a presentation, or a PowerPoint, follow [slide-decks.md](./reference/slide-decks.md) — the authoring guide. Three entry paths:

- **Path A — a topic:** run the research pipeline first (Phases 1–8, the pipeline's numbered stages — see Workflow Overview), deliver the report, then make the deck from the finished research.
- **Path B — an existing report from this skill:** export its slide plan as `deck.json` beside the report in its run folder (`python3 scripts/deck_spec.py --report [report.md] --out [run_dir]/deck.json`), edit the JSON (reorder, retitle, cut, add slides in any layout), render.
- **Path C — the user's own notes, document, or outline:** write the slide list directly from their material — no research run; never add claims or numbers that are not in it.

Every path ends the same way: render the outputs chosen at intake in the theme chosen at intake (`render_deck.py --slides`, `render_pptx.py --slides` — both when both were chosen, each with `--theme <theme>`), gate each with `check_theme.py --theme <theme>` at 0 errors, look at the deck, fix the slide list (never the generated files), deliver.

---

## Decision Tree

```
Request Analysis
+-- Simple lookup? --> STOP: answer it with the harness's built-in web search
+-- Debugging? --> STOP: Use standard tools
+-- Deck / slides / PowerPoint request? --> slide-decks.md (reference/slide-decks.md)
|   +-- Topic to research? --> Path A: research run first, then the deck
|   +-- A report from this skill? --> Path B: export its plan, edit, render
|   +-- The user's own notes/outline? --> Path C: write the slide list directly
+-- Complex analysis needed? --> CONTINUE

Mode Selection
+-- Initial exploration --> quick (3 phases, 2-5 min)
+-- Standard research --> standard (6 phases, 5-10 min) [DEFAULT]
+-- Critical decision --> deep (8 phases, 10-20 min)
+-- Comprehensive review --> ultradeep (8+ phases, 20-45 min)
```

**Fallbacks for intake's optional items** (used only when the operator leaves them open): Technical query = technical audience. Comparison = balanced perspective. Trend = recent 1-2 years.

**Mode and format are chosen at intake** (Step 0 — [intake.md](./reference/intake.md)). The Mode Selection tree above and the format tree in [format-selection.md](./references/format-selection.md) are the basis for the agent's recommendations, not decisions it makes alone. The two axes are independent: the format sets the report's length ([format-selection.md](./references/format-selection.md)); the mode sets the research effort — which phases run, how many searches, how many verification passes (Workflow Overview below).

---

## Workflow Overview

| Phase | Name | Quick | Std | Deep | Ultra |
|-------|------|-------|-----|------|-------|
| 1 | SCOPE | Y | Y | Y | Y |
| 2 | PLAN | - | Y | Y | Y |
| 3 | RETRIEVE | Y | Y | Y | Y |
| 4 | TRIANGULATE | - | Y | Y | Y |
| 4.5 | OUTLINE REFINEMENT | - | Y | Y | Y |
| 5 | SYNTHESIZE | - | Y | Y | Y |
| 6 | CRITIQUE | - | - | Y | Y |
| 7 | REFINE | - | - | Y | Y |
| 8 | PACKAGE | Y | Y | Y | Y |

**Note:** Phases 3-5 operate as an evidence loop per section (retrieve → evidence store → refine outline → draft → verify claims → delta-retrieve if needed), not as strict sequential gates.

**Phase 1 consult:** every run starts by consulting the run library — `python3 scripts/library.py find --topic "[question]"` — for related earlier runs whose findings it reuses under the cross-run rule; the step is `reference/methodology.md` Phase 1 and the rule is `references/citations.md`.

---

## Execution

**On invocation, load relevant reference files:**

1. **Step 0 (intake, before anything else):** Load [intake.md](./reference/intake.md) — the menu, the asking rules, the no-person-present rule, and the choice recording
2. **Phase 1-7:** Load [methodology.md](./reference/methodology.md) for detailed phase instructions
3. **Phase 8 (Report):** Load [report-assembly.md](./reference/report-assembly.md) for progressive generation
4. **HTML/PDF output:** Load [html-generation.md](./reference/html-generation.md)
5. **Slide deck / PowerPoint output:** Load [slide-decks.md](./reference/slide-decks.md)
6. **Quality checks:** Load [quality-gates.md](./reference/quality-gates.md)
7. **Long reports (>18K words):** Load [continuation.md](./reference/continuation.md)
8. **Reddit content:** Load [reddit-archives.md](./reference/reddit-archives.md) — Reddit is read from archives and reddit.com is never requested: an archive search service first when the user has configured one (`REDDIT_ARCHIVE_URL`, optional), then Arctic Shift, then PullPush, within a request budget set by depth

**Templates:**
- Report structure: [report_template.md](./templates/report_template.md) (default fallback)
- HTML styling: themed renderer (`scripts/render_report.py`) with [themes/neutral/theme.json](./themes/neutral/theme.json) as the default theme — see [html-generation.md](./reference/html-generation.md)
- **Format selection:** The format was chosen at intake (Step 0); before assembling the report, consult [format-selection.md](./references/format-selection.md) for that format's template from [references/report-templates/](./references/report-templates/). Use the default template only when no format-specific template matches.
- **Citation density:** Cite the 1–2 most authoritative sources inline per sentence. Batch additional supporting sources at the paragraph or finding level, not per sentence. A sentence carrying 3+ bracketed references is unreadable to a human reader.

**Scripts** (what each does and its flags — a reference, not a run order). The run order is the [Phase 8 gate chain](./reference/quality-gates.md#phase-8-gate-chain), the fixed sequence of automated checks a report clears before delivery; it includes numbering and claim support (every factual claim must have evidence backing it):
- `python3 scripts/validate_report.py --report [path] --format [format] --manifest [run_dir]/run_manifest.json` — the run manifest enables the contested-facets gate (a facet is one sub-question of the topic, such as "who pays?"): if `contested_facets` is non-empty, the report must contain a Perspectives/Debate section covering every listed facet — pass the format chosen at intake via format-selection.md (`quick-brief` / `comparison` / `research-summary` / `comprehensive-report` / `discovery-catalog`); each format has its own required sections, word targets, and source floors. Omitting `--format` assumes comprehensive-report. A bibliography below the format's source floor fails (exit 1) naming the count, the format and the floor; `--allow-below-floor "<reason>"` is the one escape — the run passes with a WARN and, with `--manifest`, records the justification in the manifest's `qa_notes` as `below floor justified: <reason>` (set when null, appended after `; `).
- `python3 scripts/readability_check.py [report_path]` (**MANDATORY — run on EVERY report, every time, before HTML/PDF generation; never skip, no exceptions.** Uses the vendored `textstat` in `vendor/`; no install needed. Exit 0 = pass; exit 2 = warnings only, still a pass; exit 1 = fail; exit 3 = textstat unavailable (blocks delivery). Failures tell you exactly what to fix: pipeline-internals leakage → move narration to run manifest; citation density → 1-2 refs/sentence, batch the rest at paragraph level; sentence length / reading grade → split compound sentences, unchain appositive lists, prefer plain words)
- `python3 scripts/verify_citations.py --report [path]`
- `python3 scripts/verify_citations_v2.py --dir [run_dir]` (independent second network citation check; saves each fetched page under `snapshots/` with an append-only `snapshots.jsonl` ledger row and checks quotes against the saved copy when a fetch fails; a forum source is never fetched, its quotes are checked against its saved snapshot, and a cited one with no snapshot fails by name)
- `python3 scripts/citation_manager.py set-title --dir [run_dir] --source-id [id] --title "..."` — corrects the title of a registered source (registering it again answers `duplicate` and changes nothing)
- `python3 scripts/evidence_store.py remove --dir [run_dir] --id [evidence_id]` — removes a badly cut quote and names each row it removed (repeat `--id` for more; `evidence_store.py list` shows the ids)
- Run `set-title` and `remove` on their own, never in parallel with another command that writes to the run folder (subagents included): each rewrites a whole file, and a row added meanwhile is lost without a message
- `python3 scripts/forum_ingest.py --dir [run_dir] --archive [id] --capture [file] --query "[requests]" --retrieved-at [ISO 8601 UTC] [--refresh]` — saves one Reddit thread from archive answers already on disk (repeat `--capture` for the post's and the comments' answers): a `forum` source with `provenance`, the snapshot quotes are checked against, and the raw files beside it; prints the `source_id` for `evidence_store.py add`; a thread already saved is reused, and one registered first by hand or as a web page is completed; no network. Archive ids: `arctic_shift_local`, `arctic_shift`, `pullpush`. For quotes, copy quotes from the snapshot text, not from rendered text, and never quote a header line as if a person had said it
- `python3 scripts/lead_store.py add --dir [run_dir] --json '{"source_id": "[forum id]", "point": "...", "searches": ["..."], "outcome": "found", "primary_source_ids": ["..."]}'` — records one point a forum source raised and what the search for a primary source found (`found` names a registered source that is neither a forum page nor on Reddit, `none_found` names none; if you drop a named primary and no other source states the point, record that lead again as `none_found`) in `leads.jsonl`; these rows decide whether the source carries the label "Forum source, not fully corroborated", rates 50 or 65, and counts toward the source floor; no network
- `python3 scripts/trace_citation.py --dir [run_dir] --citation N` — walks one report citation [N] end to end from run-folder files only (no network, nothing written): the display number, the source row (title, URL, registered_at), every evidence row citing it (quote, evidence type, locator), and the saved snapshot (path, fetched_at, sha256); a legacy run without snapshots ends at the live URL with a no-snapshot note and the same exit code; plain output carries no hex ids (`--json` keeps them); a forum source also prints its provenance line, its lead counts with whether the label is on, and its raw capture files, and a missing or changed one is a note with its repair
- `python3 scripts/backfill_snapshots.py --dir [run_dir] [--refresh]` — on-request snapshot backfill for a legacy run: fetches each cited source (the set `trace_citation.py` walks) and saves `snapshots/<source_id>.txt` plus `snapshots.jsonl` ledger rows through the same write path as `verify_citations_v2.py`, so a backfilled run's citations trace to their saved copies; a source that already has a snapshot is skipped (re-runs change nothing for it, while a source with no snapshot — an earlier backfill's unreachable one — is retried; `--refresh` re-fetches, refreshing the file and appending a ledger row), forum sources and reddit.com links are never fetched; unreachable and non-http sources are named and save nothing, and the run's stores are untouched
- `python3 scripts/library.py index [--root PATH] [--out PATH]` — the run library: rebuilds `library.jsonl` (one row per run folder: `dir`, `date` from the folder name, `query`, `format`, `mode`, `sources_count`, `report_path` with `report_exists`, `snapshots`, `legacy` for runs whose manifest predates intake — row paths are relative to the runs root so the index travels with the vault) by scanning the run folders directly under the runs root — the saved output location's runs root by default (the folder holding the `<vault>/Research/[Topic]_[YYYYMMDD]/` run folders with a saved Obsidian vault, the `~/Documents/[Topic]_Research_[YYYYMMDD]/` ones without), `--root` scans anywhere, the repo's `research/` included — with the index written at the runs root by default and `--out` overriding; folders without a run's stores are skipped, malformed or partial run folders are skipped with a NOTE, and the file is rebuilt from the scan (never merged — re-run `index` to refresh after runs are added, re-run or deleted; `find` also rebuilds a missing or outdated index before searching); `python3 scripts/library.py status` prints the runs root and index path
- `python3 scripts/library.py find --topic "TEXT" [--root PATH] [--limit N] [--json]` — searches the run library: reads `library.jsonl` at the runs root (rebuilding it first when none exists or when it is older than the run folders) and ranks runs by normalized token overlap — the share of the topic's lowercase alphanumeric tokens, with a small common-stopword set dropped from both sides so grammar words alone never rank a run, each run's query contains, ties broken newest first — then prints one line per run with the date, the query, and the report path resolved against the runs root (`--json` for the ranked rows as stored; `--limit` caps the output, default 10); consult past runs through it before scoping new research
- `scripts/md_to_html.py` — markdown converter used internally by the render model (the structured data a renderer builds from the report before writing HTML); not a delivery step
- `python3 scripts/render_report.py --report [path] --manifest [run_dir]/run_manifest.json --format [format] --theme <theme>` — themed renderer; builds the render model in-process and writes a self-contained HTML report (`<theme>` is the intake theme above, `intake.theme` in the run manifest; without `--theme` the default is `neutral`; without `--out` it writes `<stem>.html` beside the report and prints the path)
- `python3 scripts/verify_html.py --html [report.html] --md [report.md]` — post-render completeness gate: the rendered HTML must still hold every authored heading, line, citation, bibliography entry and link URL (exit 0 pass; exit 1 names each loss)
- `python3 scripts/render_deck.py --slides [deck.json] --theme <theme>` — themed HTML slide deck from an authored slide list; `--report [path] --manifest ... --format ... --theme <theme>` renders straight from a finished report (`--theme` takes the intake theme above; without it the default is `neutral`); without `--out` it writes beside the input — `deck.json` → `deck.html`, a report or model → `<stem>_deck.html`; see [slide-decks.md](./reference/slide-decks.md) for authoring
- `python3 scripts/render_pptx.py --slides [deck.json] --theme <theme>` — native editable PowerPoint deck from the same slide list or report (`--theme` as above); an additional output, never a replacement for the report; without `--out` it writes beside the input — `deck.json` → `deck.pptx`, a report or model → `<stem>_deck.pptx`
- `python3 scripts/check_theme.py [report.html] --theme <theme>` — theme QA gate on the rendered HTML and on `.pptx` decks, checked against `<theme>` (the intake theme above; without `--theme` the default is `neutral`); 0 errors required before delivery (exit 1 on any ERROR; exit 2 = the theme could not be loaded)
- `python3 scripts/run_gate_chain.py --dir [run_dir] [--format [format]] [--allow-below-floor "<reason>"]` — the [Phase 8 gate chain](./reference/quality-gates.md#phase-8-gate-chain) as one command: runs every documented step in order (13-15 only when intake chose the HTML report), takes the theme from the run manifest (`intake.theme`; `neutral` when the run records none) and passes `--theme <theme>` to the render and theme-QA steps (13 and 15), maps each gate's exit codes, handles the citation gates' no-network exit 4 and the retry count per quality-gates.md (a retry cycle counts when the chain fails at the same step as before or an earlier one; 3 retry cycles or 10 failed runs maximum; then the runner exits 1 before any gate runs and the operator decides what happens next), forwards the below-floor escape, and fails the run as a unit — exit 1 names the first failing step and its repair

**Phase 8 gates:** this file gives no Phase 8 order of its own — run the one canonical gate chain, numbering and claim support included, in the documented order with every gate's exit codes: [quality-gates.md](./reference/quality-gates.md#phase-8-gate-chain). The one command that runs it is `python3 scripts/run_gate_chain.py --dir [run_dir] [--format [format]] [--allow-below-floor "<reason>"]`: it executes the whole documented chain as one failing unit (13-15 only when intake chose the HTML report; the citation gates' no-network exit 4 handled per the doc — note under the title, `qa_notes` marked, not a failure; the below-floor escape forwarded to validate_report; the theme taken from the run manifest — `intake.theme`, `neutral` when the run records none — and passed as `--theme` to the render and theme-QA steps, 13 and 15), exits 0 only when every applicable gate passes, and exit 1 names the first failing step and its repair — after a fix, re-run the one command (it re-runs the chain from step 1; a retry cycle counts only when it fails at the same step as the failure before or an earlier one; 3 retry cycles or 10 failed runs maximum, reported by the runner — at either limit the runner exits 1 before any gate runs: the operator must decide what happens next, removing `gate_chain.json` from the run folder allows another round of attempts, and an agent must not remove it without the operator's go-ahead). Render and deliver only at 0 QA errors. Render and gate exactly the outputs recorded at intake (`intake.outputs` in `run_manifest.json`), in the theme recorded there (`intake.theme`): a markdown-only run delivers report.md and skips steps 13-15 (the HTML render, render-completeness, and theme-QA gates); the deck, .pptx, and PDF are rendered only when chosen; before a chosen PDF is rendered the agent runs `command -v weasyprint`, and when it prints nothing the PDF is reported as not produced — the user is told the HTML report is the deliverable and the install route, and the run continues (a missing tool never fails the run). The install route: `uv tool install weasyprint` or `pipx install weasyprint` first, the distro package (`pacman -S python-weasyprint`, `apt install weasyprint`, `brew install weasyprint`) second, plus the Pango system library — https://doc.courtbouillon.org/weasyprint/stable/first_steps.html. Report the PDF path to the user; do not launch a viewer. When the run also includes a deck, follow [slide-decks.md](./reference/slide-decks.md) after the report passes its gate: author or export the slide list, render `render_deck.py` and (when chosen) `render_pptx.py` with the run's theme (`--theme <theme>`), and gate each at 0 errors with the same `--theme`. A deck with no research run (paths B and C) skips Phases 1-8 entirely and goes straight to the guide. The final message lists every delivered file and names any chosen output that could not be produced, with the reason.

---

## Scope Contract (Phase 1, comprehensive-report runs)

The contested-facets sweep has one explicit trigger: the format chosen at intake is `comprehensive-report`. Every such run answers at planning: "which facets of this topic are actively disputed?" Record the answer with `python3 scripts/citation_manager.py set-contested-facets --dir [run_dir] --facet "[facet]"` (repeat `--facet` for each facet; `--none` records that no live disagreement was found — an auditable position, not a skipped question) — never edit `run_manifest.json` by hand; `null` means not recorded yet. Non-empty → follow `references/contested-topics.md`: steelman every facet, describe-only unless intake chose the verdict posture.

## Output Contract

**Required sections:** depend on the chosen format — see [format-selection.md](./references/format-selection.md) and the per-format table in [quality-gates.md](./reference/quality-gates.md). The default (comprehensive-report) requires:
- Executive Summary (within format bounds)
- Introduction (scope, methodology, assumptions)
- Main Analysis (4-8 findings, 600-2,000 words each, cited)
- Synthesis & Insights (patterns, implications)
- Limitations & Caveats
- Recommendations
- Sources (COMPLETE - every citation, no placeholders; Bibliography accepted for older reports)
- Methodology Appendix (epistemics only — never pipeline mechanics)

**Output files (all to the run folder that `python3 scripts/output_location.py run-dir --topic "[question]"` prints — `<vault>/Research/[Topic]_[YYYYMMDD]/` with a saved Obsidian vault, `~/Documents/[Topic]_Research_[YYYYMMDD]/` without one):**
- Markdown (primary source of truth)
- `sources.jsonl` — stable source registry with canonical IDs
- `evidence.jsonl` — append-only evidence store with quotes and locators (page, section or timestamp)
- `claims.jsonl` — atomic claim ledger with support status (how well evidence backs it)
- `snapshots/` + `snapshots.jsonl` — the saved page text of each reachable cited source, written by the quote-fidelity gate at Phase 8: one `snapshots/<source_id>.txt` per source plus an append-only ledger row (`source_id`, `url`, `fetched_at`, `status`, `content_sha256`, `file` per `schemas/source_snapshot.schema.json`), so quotes stay checkable after the run even if a page changes or rots
- `run_manifest.json` — query, mode, format, assumptions, provider config, `qa_notes`, `contested_facets`, and the intake choices (`intake`: outputs, format, mode, theme, contested posture, audience, time window, answered_by, defaults_accepted)
- `projects.jsonl` — discovery runs only: one row per candidate per `schemas/discovery_project.schema.json` (name, registry, tier, metrics with asOf dates); the report's comparison matrix renders FROM this file — never the reverse
- HTML report (themed, self-contained — when chosen at intake; a markdown-only run delivers report.md and renders no HTML)
- Slide deck (when chosen at intake or requested as its own job — author from research, a report, or the user's own notes per [slide-decks.md](./reference/slide-decks.md); the slide list is saved as `deck.json` in the same run folder, and a deck-only request gets its folder from `run-dir` the same way)
- PowerPoint deck (when chosen at intake, editable .pptx, themed)
- PDF (when chosen at intake and WeasyPrint is installed; written next to the HTML report — no script opens it)
- `library.jsonl` — the run library index, the one artifact that lives at the runs root (the folder holding the run folders — `<vault>/Research/` or `~/Documents/`), not inside a run folder: one row per past run (`dir`, `date`, `query`, `format`, `mode`, `sources_count`, `report_path` with `report_exists`, `snapshots`, `legacy` — row paths relative to the runs root, so the index travels with the vault), rebuilt from a scan by `python3 scripts/library.py index` and searched by `python3 scripts/library.py find --topic "TEXT"` (see the Scripts list); indexing a run never writes inside its folder

When `run-dir` exits 3 — no location saved yet, or the saved vault vanished — ask the user once for their Obsidian vault, or whether they have none, run `set --vault PATH` or `set --no-vault`, and never ask again (the full rule is in Step 0).

**Delivery:** the final message lists every delivered file and names any chosen output that could not be produced, with the reason (a chosen PDF with WeasyPrint missing is reported as not produced, never silently dropped).

**Quality standards:**
- Sources at or above the chosen format's floor — 3 quick-brief / 5 research-summary / 6 comparison / 8 discovery-catalog / 10 comprehensive-report (the floors `validate_report.FORMATS` holds; validate_report fails below the floor — `--allow-below-floor "<reason>"` delivers below-floor with the justification recorded in the manifest's `qa_notes`) — and 3+ per major claim
- All factual claims cited immediately [N] with evidence backing in `evidence.jsonl`
- Claim-support verification mandatory: no unsupported factual claims pass delivery
- No placeholders, no fabricated citations
- Prose-first (>=80%), bullets sparingly

---

## When to Use / NOT Use

**Search tool fallback:** `command -v search` first, else the harness's built-in web search tool — the full chain, page fetches included, is the [search fallback chain](./reference/methodology.md#search-fallback-chain) in methodology.md, and it lives only there. Record the provider the chain found with `init-run --search-provider`.

**Use:** Comprehensive analysis, technology comparisons, state-of-the-art reviews, multi-perspective investigation, market analysis.

**Do NOT use:** Simple lookups, debugging, 1-2 search answers, quick time-sensitive queries.
