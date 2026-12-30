# Report Assembly: Progressive File Generation

## Length and Effort

Two independent axes, both fixed at intake (Step 0 — [intake.md](./intake.md)):

- **The format sets the report's length.** Word targets belong to the format chosen at intake, per `references/format-selection.md` (quick-brief 200-400, research-summary 500-1000, comparison 800-1200, discovery-catalog 800-1500, comprehensive-report 1500+). The mode never overrides its format's length — the per-mode word targets this file once carried are retired.
- **The mode sets the research effort:** which phases run, how many searches, how many verification passes.

| Mode | Phases | Typical time |
|------|--------|--------------|
| Quick | 3 | 2-5 min |
| Standard | 6 | 5-10 min |
| Deep | 8 | 10-20 min |
| UltraDeep | 8+ | 20-45 min |

One hard cap still applies to every format and mode: keep total output at or under 20,000 words (see the safeguard below).

---

## Output Token Safeguard

**Claude Code default limit:** 32,000 output tokens (~24,000 words total per execution)

**Practical limits:**
- Target <=20,000 words total output
- Leave safety margin for tool call overhead
- Reports >20,000 words require auto-continuation (see continuation.md)

---

## Progressive Section Generation

**Core Strategy:** Generate and write each section individually using Write/Edit tools. This allows unlimited report length while keeping each generation manageable.

### Phase 8.1: Setup

```bash
# Run folder from the remembered output location:
python3 scripts/output_location.py run-dir --topic "[question]"
# Prints {"dir": "<folder>/"}: <vault>/Research/[Topic]_[YYYYMMDD]/ with a saved
# Obsidian vault, ~/Documents/[Topic]_Research_[YYYYMMDD]/ without one.
# Exit 3 means nothing is saved yet, or the saved vault vanished: ask the user
# once for their vault (or none), run output_location.py set --vault PATH or
# set --no-vault, run run-dir again for the folder, and never ask again.
mkdir -p [folder]

# Initialize markdown file with frontmatter
# Path: [folder]/report.md — the path init-run records and the Phase 8 gate chain reads
```

### Phase 8.2: Section Generation Loop

**Pattern:** Generate section -> Write/Edit to file -> Move to next section
Each Write/Edit call contains ONE section (<=2,000 words per call)

**Initialize research run (persist to disk):**
```bash
# Create run manifest and artifact files using citation_manager CLI,
# with the intake flags chosen at Step 0 (full form in reference/intake.md)
python3 scripts/citation_manager.py init-run --out-dir [folder] --query "[question]" --mode [mode] \
    --outputs [markdown,html_report,...] --format [format] --theme [theme] \
    --contested-posture [describe|verdict] --answered-by [user|orchestrator|request] \
    --search-provider harness-web-search
# Creates: run_manifest.json (with the intake object), sources.jsonl, evidence.jsonl, claims.jsonl
```

The `--search-provider` value is the provider the agent's check found, per the [search fallback chain](methodology.md#search-fallback-chain) — check `command -v search` first, else the harness's built-in web search; the manifest's `provider_config.primary` records it.

**Register each source as you encounter it:**
```bash
python3 scripts/citation_manager.py register-source \
  --json '{"raw_url": "...", "title": "...", "authors": ["..."], "publisher": "...", "source_type": "academic", "year": "2024"}' \
  --dir [folder]
# Returns stable source_id (sha256-based, survives renumbering and continuation)
```

**Correct a wrong title** (registering the same source again answers `duplicate` and changes nothing):
```bash
python3 scripts/citation_manager.py set-title \
  --source-id [source_id] --title "..." --dir [folder]
```

**Assign display numbers after all sources registered:**
```bash
python3 scripts/citation_manager.py assign-display-numbers --dir [folder]
# Maps stable source_ids to [1], [2], [3]... for rendering
```

Source identity is stable across edits and continuation. The display-number map is stored in the run folder as `display_numbers.json` (saved by `assign-display-numbers`, rewritten in citation order by `renumber-report` in the Phase 8 gate chain). This survives context compaction and enables continuation agents to pick up citation state via stable IDs. A draft's `[N]` is the number this map gives its source, and a source registered once the map exists takes the next free number: run `assign-display-numbers` again and cite the number it prints, never a guessed one. When the report's bibliography and the map disagree about what a number names, `renumber-report` stops with one error naming each mismatched number, both sources and the repair (`references/citations.md` states the rule).

**Section sequence** (comprehensive-report; every other format writes the sections its template in `references/report-templates/` lists, which are the sections `validate_report.py` requires):

1. **Executive Summary** (200-400 words)
   - Tool: Write(file, frontmatter + Executive Summary)
   - Track citations
   - Progress: "Executive Summary complete"

2. **Introduction** (400-800 words)
   - Tool: Edit(file, append Introduction)
   - Track citations
   - Progress: "Introduction complete"

3. **Finding 1-N** (600-2,000 words each)
   - Tool: Edit(file, append Finding N)
   - Track citations
   - Progress: "Finding N complete"

4. **Synthesis & Insights**
   - Novel insights beyond source statements
   - Tool: Edit(append)

5. **Limitations & Caveats**
   - Counterevidence, gaps, uncertainties
   - Tool: Edit(append)

6. **Recommendations**
   - Immediate actions, next steps, research needs
   - Tool: Edit(append)

7. **Sources** (CRITICAL)
   - Heading: `## Sources` (the legacy `## Bibliography` name is still accepted)
   - EVERY citation from citations_used list
   - NO ranges, NO placeholders, NO truncation
   - Tool: Edit(append)

8. **Methodology Appendix**
   - Research process, verification approach
   - Tool: Edit(append)

---

## File Organization

**1. Create dedicated folder:**
- Location: the folder `python3 scripts/output_location.py run-dir --topic "[question]"` prints — `<vault>/Research/[Topic]_[YYYYMMDD]/` with a saved Obsidian vault, `~/Documents/[Topic]_Research_[YYYYMMDD]/` without one (the topic is slugified to a clean folder name)

**2. File naming convention:**
The report files sit in the run folder beside `run_manifest.json`, under the names the Phase 8 gate chain uses (the folder name carries the topic and date):
- `report.md` (`renumber-report` reads `[folder]/report.md` by default)
- `report.html`
- `report.pdf`

Without `--out` the renderers write these beside their input and print the path: `python3 scripts/render_report.py --report report.md --theme <theme>` writes `report.html`, `python3 scripts/render_deck.py --report report.md --theme <theme>` writes `report_deck.html`, and `python3 scripts/render_pptx.py --report report.md --theme <theme>` writes `report_deck.pptx`. A deck authored as a slide list is saved as `deck.json` in the same folder, which renders to `deck.html` and `deck.pptx`.

The theme is the one chosen at intake, read from `intake.theme` in the run manifest (`neutral` when the run records none), and the same value goes to every renderer and to `check_theme.py`.

---

## Word Count Per Section

**CRITICAL:** No single Edit call should exceed 2,000 words.

Example: 10 findings x 1,500 words = 15,000 words total
- Each Edit call: 1,500 words (under limit)
- File grows to 15,000 words
- No single tool call exceeds limits

---

## Phase 8 gates (after assembly)

This file gives no gate order of its own — run the one canonical Phase 8 gate chain, numbering and claim support included, in the documented order with every gate's exit codes: [quality-gates.md](quality-gates.md#phase-8-gate-chain).

Full thresholds: `reference/quality-gates.md`. Citation style: `references/citations.md`.
