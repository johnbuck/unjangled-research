# Operator Intake: the Menu, the Asking Rules, and No Person Present

Intake is Step 0 of every run. Before any research phase or any deck work, the agent lists what it can deliver, marks one recommendation per choice with a one-line reason, and lets the operator choose — through the host's structured question tool when it has one (the rule in [Ask first through the structured question tool](#ask-first-through-the-structured-question-tool) below), otherwise as the numbered menu. Nothing else in the run starts first: not Phase 1, not a slide list, not a render. Autonomy begins after intake.

The agent runs every command in this guide from the skill directory (the folder containing `scripts/` and `themes/`).

---

## Ask first through the structured question tool

When the host — the harness the agent runs in — exposes a structured question tool, the agent offers the intake choices through it instead of pasting the menu. A structured question tool is the host's own ask-the-user tool, which renders each choice as pickable rows: AskUserQuestion in Claude Code, clarify in Hermes, question in OpenCode; other hosts have their own, or none. The tool changes only how the choices are shown. The choices, the asking rules, and the recording are the same as they have always been, and when the host has no such tool — or the call cannot be delivered, because the tool is disabled, errors, or times out with no answer — the numbered menu below is sent verbatim as the fallback.

### The mapping

The rule is the mapping, so it transfers to any host's tool by that tool's own documented shape; the per-host notes further down give the shapes as this skill's three hosts expose them.

- **One question per open menu section, in menu order.** A choice the request already states is not asked (Asking rules, below); when the request states every choice, nothing is asked and the one-line confirmation applies.
- **Outputs** — one multi-select question. **Research format, depth, theme, and contested topics** — one single-select question each. **Audience and time window** — free-text questions, only when needed: when the request implies one (a named reader, a recency bound) or the recommendation would suggest one rather than omit. When the recommendation is to omit, no question is asked and the run omits them; an operator can still name one in a later message, and that counts as an answer. A tool that requires options on every question (Claude Code and OpenCode do) carries each as a short question with the suggestion as the recommended option and "none" as the other, the free-text answer covering anything else.
- **Every option travels, with its one-line description.** An option's label is the menu's option name and its description is the menu's line for it. The `command -v weasyprint` check described under the menu runs first here too, so the PDF option's availability note reads right for this machine; the theme options are the four shipped themes, neutral, paper, slate and ink, each with its look, and a custom theme folder is named through the tool's free-text answer. The recommended option goes first and carries its one-line reason, in its description where the tool has one and otherwise in the question's own text.
- **A host's caps never drop an option.** Where a tool caps options per question below a section's list (outputs and research format have five; Claude Code and Hermes cap at four), the recommended option and the likeliest others fill the slots and the remaining option is reached through the tool's free-text answer, with the question's text naming it in one clause. For outputs that leftover is "markdown report only" — the markdown report is always written, so it is none of the rendered outputs, typed into the free-text answer. Where a tool caps questions per call below the open sections, send them in menu order across as many calls as the cap allows, all before any work; the agent waits for every answer.
- **The tool's answer is the menu's answer.** Each answer maps back to the menu's tokens and records exactly as a menu answer does — `--answered-by user`. An answer that takes exactly the recommended option in every question — for outputs, the recommended one and nothing else — is "use your recommendations" and records `--defaults-accepted`; any other answer does not. The asking rules are unchanged: this structured ask is their one message — once, before any work, then no further questions.
- **Who is asked does not change.** The tool is for a person at the host. Under an orchestrator or another agent, when the prompt says no user is available, or in a non-interactive harness with no way to ask, return the `needs-input` block (Running with no person present, below) unless the caller said to take the defaults, and call nothing. A tool that gives up waiting or comes back unanswered has not been answered: a timeout flag, a blank answer, or a stand-in sentence such as "use your best judgement" — Hermes's single-query mode hands one back as the answer itself, "[single-query mode: no user available to answer … Pick the best option … using your own judgment and continue.]". That sentence is the host speaking, not the operator, so the agent does not choose on it, proceed on it, or record it as an answer, but sends the menu verbatim and waits.
- **The deck-only menu gets the same treatment:** deck output as one single-select question whose options are both (the recommendation), HTML deck, and .pptx; theme as above; audience and rough slide count as free text; the deck-only menu verbatim is the fallback.

The same rule covers every other choice the skill puts to the operator, not only the menus: the output-location question in Recording the choices (exit 3) is asked through the tool first — its two branches, a vault or none, as options and the vault's path through the free-text answer — and as its one-line question otherwise. The Phase 1 run-library consult (methodology.md) is not a question but a presentation of the related runs as find printed them; it asks nothing, so no further questions follow intake.

### The shapes on this skill's hosts

The Claude Code example carries a whole intake; the Hermes one shows only the two five-option sections, where both its string-choice shape and the four-choice cap show. Both are the same request — "research heat pumps for a small office", nothing else stated, WeasyPrint installed — with every recommendation filled in. Field names are each host's own, read off the tool's schema as the host exposes it; never send one host's parameters through another's tool.

**Claude Code — `AskUserQuestion`.** One call takes up to four questions, each a `question`, a `header` of 12 characters at most, two to four `options` of `label` and `description`, and a required `multiSelect`. The agent marks the recommendation itself — the first option's `label` ends with "(Recommended)", its `description` carries the reason — and "Other" free text is always offered, which is how the fifth output and the fifth format are reached. Five open sections exceed four questions, so the first call carries outputs, research format, depth and theme; a second carries contested topics — describe (Recommended) or verdict — and, when they are needed, the audience and time-window questions, each with its suggestion (Recommended) and "none" as its two options, since every question here takes options. Both go out before any work.

```json
{
  "questions": [
    {"question": "Which outputs do you want? The markdown report is always written; for markdown only, choose Other and say so.",
     "header": "Outputs", "multiSelect": true,
     "options": [
       {"label": "HTML report (Recommended)", "description": "the markdown source is always written; the HTML is its reading copy"},
       {"label": "HTML slide deck", "description": "animated, self-contained, presents from a browser"},
       {"label": "PowerPoint (.pptx)", "description": "editable native slides from the same slide list"},
       {"label": "PDF", "description": "print-ready, rendered from the HTML report — available here: yes"}
     ]},
    {"question": "Which research format? It sets the report's length; for comprehensive-report (1500+ words), choose Other and say so.",
     "header": "Format", "multiSelect": false,
     "options": [
       {"label": "research-summary (Recommended)", "description": "500-1000 words — most research requests"},
       {"label": "quick-brief", "description": "200-400 words — time-sensitive or simple questions"},
       {"label": "comparison", "description": "800-1200 words — evaluating options, decision support"},
       {"label": "discovery-catalog", "description": "800-1500 words — discovering tools, models, or libraries, tiered"}
     ]},
    {"question": "Which research depth? It sets the research effort, not the length.",
     "header": "Depth", "multiSelect": false,
     "options": [
       {"label": "standard (Recommended)", "description": "6 phases, 5-10 min — balanced depth"},
       {"label": "quick", "description": "3 phases, 2-5 min — a fast first pass"},
       {"label": "deep", "description": "8 phases, 10-20 min — critical decisions, full verification"},
       {"label": "ultradeep", "description": "8+ phases, 20-45 min — maximum rigor, widest sweep"}
     ]},
    {"question": "Which theme? For a custom theme folder, choose Other and name it.",
     "header": "Theme", "multiSelect": false,
     "options": [
       {"label": "neutral (Recommended)", "description": "the default look — clean default unless the request names a look"},
       {"label": "paper", "description": "warm cream page, serif type, oxblood accents — print-like"},
       {"label": "slate", "description": "cool blue-grey page, teal accents, denser"},
       {"label": "ink", "description": "near-black page, light ink, cool accents — the dark look"}
     ]}
  ]
}
```

**Hermes — `clarify`.** One call takes one to five questions, each a `question` text, an optional `choices` list of up to four strings, and an optional `multi_select`; a free-text question omits `choices`. The recommended choice goes first and the tool itself marks it "(Recommended)" and appends an "Other" row, so the reason goes in the `question` text and each choice string is the menu's own line. Only `choices` render as pickable rows, so an option beyond the cap is pointed at in the question ("for markdown only, choose Other"), never listed there. The five sections fit one call — depth, theme and contested topics follow in it the same way, their menu lines as `choices` and the reason in each `question` — and audience and time window, when needed, are open-ended questions in a second.

```json
{
  "questions": [
    {"question": "Which outputs do you want? Pick any number; for markdown only, choose Other. I recommend the HTML report — the markdown source is always written and the HTML is its reading copy.",
     "multi_select": true,
     "choices": ["HTML report — themed, self-contained page built from the markdown",
                 "HTML slide deck — animated, self-contained, presents from a browser",
                 "PowerPoint (.pptx) — editable native slides from the same slide list",
                 "PDF — print-ready, rendered from the HTML report — available here: yes"]},
    {"question": "Which research format? It sets the report's length; for comprehensive-report, choose Other. I recommend research-summary — most research requests.",
     "choices": ["research-summary — 500-1000 words — most research requests",
                 "quick-brief — 200-400 words — time-sensitive or simple questions",
                 "comparison — 800-1200 words — evaluating options, decision support",
                 "discovery-catalog — 800-1500 words — discovering tools, models, or libraries, tiered"]}
  ]
}
```

**OpenCode — `question`.** One call takes any number of questions, each a `question`, a `header` of 30 characters at most, `options` of `label` and `description`, and a boolean multi-select flag whose name is read off the schema the session exposes: OpenCode's own tool names it `multiple` — its SDK types do, and a live TUI call on this host sent `"multiple": true` and completed — while the tool definition shown to a Paseo-driven ACP session on this host named the same flag `multiSelect`. A "Type your own answer" row is added by the tool itself (its description calls that `custom`, on by default; the schema takes no field for it). Nothing in OpenCode's own schema caps questions or options — the live call carried five questions, two of them with five options, in one call — so every open section and every option go in one call: the Claude Code example's shape, with the fifth output and the fifth format listed as ordinary options and no "choose Other" clause in the question text.

---

## The research intake menu

The fallback for a host with no structured question tool, or whose tool call cannot be delivered: sent verbatim as ONE message, with the recommendation markers filled in for this request. Before sending, check WeasyPrint for the PDF line: `command -v weasyprint` — a printed path means the line reads "available here: yes"; when it prints nothing, the line reads "not available here — install with `uv tool install weasyprint`" and the option stays visible — the operator decides. List theme names from the folders under `themes/`.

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
   - paper — warm cream page, serif type, oxblood accents — print-like
   - slate — cool blue-grey page, teal accents, denser
   - ink — near-black page, light ink, cool accents — the dark look
   - <any other folder under themes/>, or name a custom theme folder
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

A deck request with no research run — an existing report (path B) or the operator's own material (path C) — gets these four choices through the host's structured question tool first (the mapping above), otherwise this shorter menu, sent verbatim as ONE message:

```text
Before I build the deck, choose:
1. Deck output — HTML deck / .pptx / both
   → recommended: both — one slide list renders the two at no extra authoring cost
2. Theme — neutral (default), paper, slate, ink (dark), <any other folder under themes/>, or a custom theme folder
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

**Except when the caller says to take the defaults.** A prompt that says so ("take the defaults", "use your recommendations") has answered every choice it did not state, so no `needs-input` block is returned. The agent takes the recommended option for each of those choices, records `--defaults-accepted` with `--answered-by orchestrator` (`request` when a person wrote the prompt), runs, and lists every default it took, with its value, in the final message.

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
