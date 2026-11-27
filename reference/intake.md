# Operator Intake: the Menu, the Asking Rules, and No Person Present

Intake is Step 0 of every run. Before any research phase or any deck work, the agent lists what it can deliver, marks one recommendation per choice with a one-line reason, and lets the operator choose. Nothing else in the run starts first: not Phase 1, not a slide list, not a render. Autonomy begins after intake.

The agent runs every command in this guide from the skill directory (the folder containing `scripts/` and `themes/`).

---

## The research intake menu

Sent verbatim as ONE message, with the recommendation markers filled in for this request. Before sending, check WeasyPrint for the PDF line: `command -v weasyprint` — a printed path means the line reads "available here: yes"; when it prints nothing, the line reads "not available here — install with `uv tool install weasyprint`" and the option stays visible — the operator decides. List theme names from the folders under `themes/`.

```text
Before I start, choose what you want from this research run. My recommendation in each section is marked with → and a one-line reason; override any of it.

1. Outputs (choose any number)
   - markdown report only — report.md, nothing rendered from it
   - HTML report — themed, self-contained page built from the markdown
   - HTML slide deck — animated, self-contained, presents from a browser
   - PowerPoint (.pptx) — editable native slides from the same slide list
   - PDF — print-ready, rendered from the HTML report (needs WeasyPrint; <available here: yes — or: not available here — install with `uv tool install weasyprint`>)
   → recommended: HTML report — the markdown source is always written; the HTML is its reading copy

2. Research format (choose one; sets the report's length)
   - quick-brief — 200-400 words — time-sensitive or simple questions
   - research-summary — 500-1000 words — most research requests
   - comparison — 800-1200 words — evaluating options, decision support
   - discovery-catalog — 800-1500 words — discovering tools, models, or libraries, tiered
   - comprehensive-report — 1500+ words — formal documentation, strategic decisions
   → recommended: <format> — <one-line reason from the question's shape>

3. Depth (choose one; sets the research effort, not the length)
   - quick — 3 phases, 2-5 min — a fast first pass
   - standard — 6 phases, 5-10 min — balanced depth
   - deep — 8 phases, 10-20 min — critical decisions, full verification
   - ultradeep — 8+ phases, 20-45 min — maximum rigor, widest sweep
   → recommended: <mode> — <one-line reason>

4. Theme (choose one)
   - neutral — the default look
   - <every other folder under themes/>, or name a custom theme folder
   → recommended: neutral — clean default unless the use names a look

5. Contested topics (choose one)
   - describe — each side steelmanned, no winner picked (default)
   - verdict — the report also weighs in, labeled, with stated defeaters
   → recommended: describe — <one-line reason>

6. Optional
   - audience — who reads it (shapes vocabulary and examples)
   - time window — recency bound for the search sweep (e.g. last 2 years)
   → recommended: <omit or suggest> — <one-line reason>

Reply with your choices, or 'use your recommendations'.
```

The recommendation markers are filled per request: the format reason comes from the question's shape via the tree in [format-selection.md](../references/format-selection.md), the depth reason from the Mode Selection table in SKILL.md, and the outputs from what the request asked for. An operator who replies "use your recommendations" accepts every marked default.

---

## The deck-only menu (slide-deck paths B and C)

A deck request with no research run — an existing report (path B) or the operator's own material (path C) — gets this shorter menu instead, sent verbatim as ONE message:

```text
Before I build the deck, choose:
1. Deck output — HTML deck / .pptx / both
   → recommended: both — one slide list renders the two at no extra authoring cost
2. Theme — neutral (default), <every other folder under themes/>, or a custom theme folder
   → recommended: neutral — clean default unless the deck has a named look
3. Audience — who watches it (shapes vocabulary and slide count)
   → recommended: <from the material> — <one-line reason>
4. Rough slide count — default 6-12
   → recommended: <from the material> — <one-line reason>
Reply with your choices, or 'use your recommendations'.
```

---

## Asking rules

- **Once, up front.** The intake runs exactly once, before Phase 1 or any deck path, as one message, and the agent waits for the answer. No research, no slide-list writing, no rendering starts before the answer arrives.
- **The request may already answer items.** A choice the request states ("comparison format, deep, pptx only") counts as answered and is not asked again; the menu shows only what is still open. When the request states every choice, the agent confirms in one line ("Comparison format, deep, .pptx only, neutral theme, describe-only — starting.") and proceeds without waiting — the ordered steps, the exact confirmation template, and worked examples are in [When every choice is already stated](#when-every-choice-is-already-stated) below.
- **"Use your recommendations"** accepts every marked default.
- **After intake, no further questions.** The run proceeds on its own to delivery. The only stops after intake are blocking errors — the quality-gate stop rule in [quality-gates.md](quality-gates.md) is unchanged.

## When every choice is already stated

A request that states every intake choice skips the menu, but nothing else changes: the choices are confirmed out loud, recorded with the right provenance, and the run starts on its own. Follow these steps in order:

1. **Confirm first, before any work.** The confirmation line is the first text the agent writes in the run — after loading the skill and its references, before any work (init-run, search, file writes) — with no narration before it. It is exactly one line restating every stated choice:

   ```text
   Intake answered in your request: outputs = …, format = …, depth = …, theme = …, contested = …, audience = … — starting.
   ```

   Append `, time window = …` before " — starting." when the request states one. No menu is sent; nobody is waiting for an answer.

2. **Map every stated choice to its init-run flag** — `--outputs`, `--format`, `--mode` (the depth), `--theme`, `--contested-posture`, and `--audience` and `--time-window` when the request states them. A stated choice missing from the command is a dropped choice: the audience named in the request goes into `--audience`.

3. **Set `--answered-by` to who supplied the choices.** `request` when they were all stated in the request text; `user` only when the person answered the menu in a later turn; `orchestrator` when an orchestrator re-invoked with the choices stated. A request that states every choice is never recorded as `user`.

4. **Run init-run with those flags, then start Phase 1.** The recording section above shows the general form; the worked example below shows a complete one.

### Worked example — every choice stated in the request

Request:

> Use the unjangled-research skill. Research heat pumps for a small office. Outputs: markdown and HTML report. Format: quick-brief. Depth: quick. Theme: neutral. Contested topics: describe. Audience: office manager.

The agent's first text in the run — after the skill and its references load, before any work:

> Intake answered in your request: outputs = markdown and HTML report, format = quick-brief, depth = quick, theme = neutral, contested = describe, audience = office manager — starting.

Then one command:

```bash
python3 scripts/citation_manager.py init-run --out-dir [folder] --query "heat pumps for a small office" \
    --mode quick --outputs markdown,html_report --format quick-brief --theme neutral \
    --contested-posture describe --audience "office manager" --answered-by request \
    --search-provider harness-web-search
```

and `run_manifest.json`'s `intake` object reads exactly:

```json
{
  "outputs": ["markdown", "html_report"],
  "format": "quick-brief",
  "mode": "quick",
  "theme": "neutral",
  "contested_posture": "describe",
  "audience": "office manager",
  "answered_by": "request",
  "defaults_accepted": false
}
```

Phase 1 follows, and Phase 8 renders exactly `markdown` and `html_report`.

### Worked example — the user answered the menu

Request: "Research heat pumps for a small office." The menu is sent; the operator replies "use your recommendations". The marked defaults are recorded, the provenance is the person, and the defaults marker goes on (`--audience` and `--time-window` omitted — nothing stated, nothing recommended):

```bash
python3 scripts/citation_manager.py init-run --out-dir [folder] --query "heat pumps for a small office" \
    --mode standard --outputs markdown,html_report --format research-summary --theme neutral \
    --contested-posture describe --answered-by user --defaults-accepted \
    --search-provider harness-web-search
```

The intake object then carries `"answered_by": "user"` and `"defaults_accepted": true`.

## Running with no person present

The agent recognises the situation by any of: it was invoked by another agent or an orchestrator rather than a person; the prompt says no user is available; or the harness is non-interactive with no way to ask. It does not guess the choices. It ends its turn by returning a fenced `needs-input` block — one line per unanswered choice, each naming the options and the recommendation, closed by the re-invoke instruction — and stops. Nothing runs first: no searches, no phases, no slide lists.

The block's exact shape (omit every choice the prompt already stated):

````text
```needs-input
Needs input — no operator choices received

- outputs — options: markdown, html_report, html_deck, pptx, pdf (multi-select) — recommended: html_report (the markdown source is always written)
- format — options: quick-brief, research-summary, comparison, discovery-catalog, comprehensive-report — recommended: <format> (<reason>)
- depth — options: quick, standard, deep, ultradeep — recommended: standard (default)
- theme — options: <themes/ folders, neutral first> — recommended: neutral (default)
- contested topics — options: describe, verdict — recommended: describe (default)
- audience (optional) — recommended: omit
- time window (optional) — recommended: omit

Re-invoke with these choices stated.
```
````

An orchestrator that states every choice in its prompt gets a run with no questions: the agent proceeds as though the operator had answered, records `answered_by: orchestrator`, and delivers exactly what was chosen. An output folder named in those stated choices wins. Otherwise, when `run-dir` exits 3 and nobody can be asked, the agent runs `python3 scripts/output_location.py run-dir --topic "[question]" --no-save-fallback` and uses the no-vault folder it prints for this run only — without running `set`, so the first interactive run still asks.

## Recording the choices

Get the run folder first. Before init-run, run `python3 scripts/output_location.py run-dir --topic "[question]"`; it prints `{"dir": "<folder>/"}` and that folder is `--out-dir`. With a saved Obsidian vault the layout is `<vault>/Research/[Topic]_[YYYYMMDD]/`; without one it is `~/Documents/[Topic]_Research_[YYYYMMDD]/`. Exit 3 means no location is saved yet, or the saved vault vanished: ask the operator once where their Obsidian vault is, or whether they have none, run `python3 scripts/output_location.py set --vault PATH` or `set --no-vault`, run `run-dir` again for the folder, and never ask again — the question belongs here, with intake, not mid-run.

After intake, the choices go into the run manifest via `init-run`'s intake flags (one command, wrapped across lines here for reading — the trailing backslashes keep it paste-runnable):

```bash
python3 scripts/citation_manager.py init-run --out-dir [folder] --query "[question]" --mode [mode] \
    --outputs [markdown,html_report,...] --format [format] --theme [theme] \
    --contested-posture [describe|verdict] --audience [audience] --time-window [window] \
    --answered-by [user|orchestrator|request] --defaults-accepted \
    --search-provider [provider]
```

`--outputs` takes the manifest's output tokens (markdown, html_report, html_deck, pptx, pdf); `--answered-by` records who made the choices (user, orchestrator, or the request itself); `--defaults-accepted` marks a "use your recommendations" answer. Omit `--audience` and `--time-window` when they were not chosen. `--search-provider` records the search provider the run will use — the one the [search fallback chain](methodology.md#search-fallback-chain) found with `command -v search`, else the harness's built-in web search (e.g. `harness-web-search`); omitted, the manifest records `null`. `run_manifest.json` then carries the `intake` object, and Phase 8 renders and gates exactly the outputs it lists.

Deck paths B and C run no research pipeline, so there is no manifest: record the choices in the delivery message instead (deck output, theme, audience, slide count, and who chose). The deck's folder still comes from the same `python3 scripts/output_location.py run-dir --topic "[topic]"` command, and the slide list is saved as `deck.json` in it.
