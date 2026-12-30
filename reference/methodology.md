# Deep Research Methodology: 8-Phase Pipeline

## Overview

This document contains the detailed methodology for conducting deep research. The 8 phases, numbered Phase 1 (SCOPE) through Phase 8 (PACKAGE — the final phase, which assembles the report for delivery), represent a comprehensive approach to gathering, verifying, and synthesizing information from multiple sources.

---

## Phase 1: SCOPE - Research Framing

**Objective:** Define research boundaries and success criteria

**Activities:**
1. Decompose the question into core components
2. Identify stakeholder perspectives
3. Define scope boundaries (what's in/out)
4. Establish success criteria
5. List key assumptions to validate

**Ultrathink Application:** Use extended reasoning to explore multiple framings of the question before committing to scope.

**Run-library consult (every run):** before framing the scope, check what this skill has already researched: run `python3 scripts/library.py find --topic "[question]"` — it ranks past runs by topic overlap (rebuilding the index first when missing or outdated) and prints one line per run, the date, the query, and the report path. Present the related runs to the user as part of framing — one line each, exactly what find printed. For each run that relates, read its report: its opening section (Executive Summary, Summary, or Overview — whichever its template names) carries the boundaries it set and the assumptions it validated; the Sources section lists what it registered. Carry what it teaches into the scope under the cross-run rule in `references/citations.md` (consult freely, re-capture to cite): re-register a still-relevant source in this run's own `sources.jsonl` and re-capture its quote as fresh evidence — evidence from an earlier run is never cited directly — link the earlier report by path under Related Research, and research only what is left: the questions the earlier run left open, the areas where its findings have gone stale, the angles it never covered. When no run matches, say so and scope from scratch. When find exits 3 (no output location saved, or the saved vault no longer exists) or find itself fails, note it in one line and continue — a library failure never blocks the run.

**Contested-facet enumeration (comprehensive runs):** a facet is one sub-question of the topic, such as "who pays?". Before leaving Phase 1, record which facets of the topic are actively disputed with `python3 scripts/citation_manager.py set-contested-facets --dir [run_dir] --facet "[facet]"` (repeat `--facet` for each facet) — never edit `run_manifest.json` (the run manifest: the run's recorded choices) by hand; `--none` records that no live disagreement was found. `null` means not recorded yet; `[]` is a claim you stand behind. Non-empty loads `references/contested-topics.md` for the sweep.

**Output:** Structured scope document with research boundaries

---

## Phase 2: PLAN - Strategy Formulation

**Objective:** Create an intelligent research roadmap

**Activities:**
1. Identify primary and secondary sources
2. Map knowledge dependencies (what must be understood first)
3. Create search query strategy with variants
4. Plan triangulation approach
5. Estimate time/effort per phase
6. Define quality gates (pass-or-fail checks a phase's output must clear)

**Graph-of-Thoughts:** Branch into multiple potential research paths, then converge on optimal strategy.

**Output:** Research plan with prioritized investigation paths

---

## Phase 3: RETRIEVE - Parallel Information Gathering

**Objective:** Systematically collect information from multiple sources using parallel execution for maximum speed

**CRITICAL: Execute ALL searches in parallel using a single message with multiple tool calls**

### Query Decomposition Strategy

Before launching searches, decompose the research question into 5-10 independent search angles:

1. **Core topic (semantic search)** - Meaning-based exploration of main concept
2. **Technical details (keyword search)** - Specific terms, APIs, implementations
3. **Recent developments (date-filtered)** - What's new in last 12-18 months (use current date from Step 0)
4. **Academic sources (domain-specific)** - Papers, research, formal analysis
5. **Alternative perspectives (comparison)** - Competing approaches, criticisms
6. **Statistical/data sources** - Quantitative evidence, metrics, benchmarks
7. **Industry analysis** - Commercial applications, market trends
8. **Critical analysis/limitations** - Known problems, failure modes, edge cases

### Parallel Execution Protocol

**Step 0: Get the current date**

Before ANY searches, retrieve today's date using Bash: `date +%Y-%m-%d`
Use the returned year for all date-filtered queries and recency checks. Do NOT assume a year from training data.

**Step 1: Launch ALL searches concurrently (single message)**

Every search goes through the one fallback chain below, in order: search with the first of steps 1 and 2 available on this machine, then read the pages it finds with step 3, or step 4 when there is no URL-fetch tool or it is blocked. The chain is phrased by capability: no step requires a specific harness's tool names. Call the tool your harness documents for each capability, with that tool's own parameters — never one tool's parameters on another (that causes "Invalid tool parameters" errors).

#### Search fallback chain

1. Check `command -v search`. When it prints a path, search-cli is installed: use it — `search "query" --json -c 10` from the shell (JSON output for structured processing; modes include academic, news, extract and scrape). search-cli is optional: it aggregates Brave, Serper, Exa, Jina and Firecrawl behind one `search` command, and it needs your own per-provider API keys or a paid metasearch.sh login. Install: `brew install paperfoot/tap/search-cli` or `cargo install agent-search`.
2. Otherwise use the harness's built-in web search tool. This is the default provider; it needs no setup and no keys.
3. Then the harness's URL-fetch tool, for reading a specific page the search results name.
4. Then `curl -sL`, the last resort for a direct URL fetch.

**Reddit step.** For Reddit content, search and fetch through an archive search service in place of steps 3 and 4, and never request reddit.com or redd.it by any step: the [Reddit archive recipe](reddit-archives.md) gives the source order, the requests, the budget and what the report says when an archive is down.

Record which provider the run uses: pass it to `citation_manager.py init-run --search-provider NAME` (`search-cli` for step 1, `harness-web-search` for step 2), which writes `provider_config.primary` in the run manifest; omit the flag and the manifest records `null`. The other docs link here for this chain instead of restating it.

**Step 2: Spawn parallel deep-dive agents**

Spawn 3-5 subagents to run deep dives in parallel, if your harness has subagents; otherwise do the deep dives yourself, one after another. Use deep dives for:
- Academic paper analysis (PDFs, detailed extraction)
- Documentation deep dives (technical specs, API docs)
- Repository analysis (code examples, implementations)
- Specialized domain research (requires multi-step investigation)

**Sub-agent output format** (the fixed JSON shape each sub-agent returns): Require all sub-agents to return structured evidence, not free text:
```json
{"claim": "specific claim text", "evidence_quote": "exact quote from source", "source_url": "https://...", "source_title": "...", "confidence": 0.85}
```
This prevents synthesis fatigue when merging results from 3-5 agents.

**Evidence persistence (v3.0):** After each retrieval batch, persist evidence immediately:
```bash
# Register the source first (returns stable source_id)
python3 scripts/citation_manager.py register-source --json '{"raw_url": "...", "title": "...", "authors": ["..."], "year": 2026, "published_at": "2026-01"}' --dir [folder]

# Then persist each evidence span from that source
python3 scripts/evidence_store.py add --json '{"source_id": "...", "quote": "exact text", "evidence_type": "direct_quote", "locator": "page 5"}' --dir [folder]
```
`add` rejects the row (exit 1, JSON error on stderr) when `evidence_type` is missing or not one of `direct_quote`, `paraphrase`, `data_point`, `figure_reference`, `methodology`, or when `source_id` is not registered in the run's `sources.jsonl`. Evidence must not live only in model context — it must be persisted to `evidence.jsonl` before synthesis begins. This ensures continuation agents (fresh agents that write the rest of a long report) and claim-support verification (the check that every factual claim has evidence backing it) can access the full evidence trail.

**Example parallel execution (search-cli — chain step 1, when `command -v search` finds it):**
```
[One message with several shell calls, plus one subagent call per deep dive]
- Shell: search "quantum computing 2026 state of the art" --json -c 10
- Shell: search "quantum computing limitations challenges" --json -c 10
- Shell: search "quantum computing commercial applications 2026" -m news --json -c 10
- Shell: search "quantum computing vs classical comparison" --json -c 10
- Shell: search "quantum error correction research" -m academic --json -c 10
- Subagent: "Analyze quantum computing papers — deep dive into quantum computing academic papers from [CURRENT_YEAR], extract key findings and methodologies"
- Subagent: "Industry analysis — analyze quantum computing industry reports and market data, identify commercial applications"
- Subagent: "Technical challenges — extract technical limitations and challenges from quantum computing research"
```

**Step 3: Collect and organize results**

As results arrive:
1. Extract key passages with source metadata (title, URL, date, credibility)
2. Track information gaps that emerge
3. Follow promising tangents with additional targeted searches
4. Maintain source diversity (mix academic, industry, news, technical docs)
5. Monitor for quality threshold (see the First Finish Search (FFS) pattern below)

### First Finish Search (FFS) Pattern

**Adaptive completion based on quality threshold:**

**Quality gate:** Proceed to Phase 4 when FIRST threshold reached:
- **Quick mode** (the mode is the run's research effort, chosen at intake): 10+ registered sources (retrieval target; citation floors are per-format) with avg credibility >60/100 OR 2 minutes elapsed
- **Standard mode:** 15+ sources with avg credibility >60/100 OR 5 minutes elapsed
- **Deep mode:** 25+ sources with avg credibility >70/100 OR 10 minutes elapsed
- **UltraDeep mode:** 30+ sources with avg credibility >75/100 OR 15 minutes elapsed

The average is the `average_overall` field of `python3 scripts/source_evaluator.py --dir [folder]` (see Credibility tracking below).

**Continue background searches:**
- If threshold reached early, continue remaining parallel searches in background
- Additional sources used in Phase 5 (SYNTHESIZE) for depth and diversity
- Allows fast progression without sacrificing thoroughness

### Quality Standards

**Source diversity requirements:**
- Minimum 3 source types (academic, industry, news, technical docs)
- Temporal diversity (mix of recent 12-18 months + foundational older sources)
- Perspective diversity (proponents + critics + neutral analysis)
- Geographic diversity (not just US sources)

**Credibility tracking:**
- Score each source 0-100 with the `source_evaluator.py` CLI (both modes print JSON):
  - `python3 scripts/source_evaluator.py --url URL [--title TITLE] [--date DATE]` — one source; `--date` takes the `published_at` form (`YYYY`, `YYYY-MM`, `YYYY-MM-DD`, or a full timestamp) and a value violating the source schema exits 1
  - `python3 scripts/source_evaluator.py --dir [folder]` — every row of the run's `sources.jsonl`; the output object's `average_overall` is the run average the quality gate above uses, and `sources[]` holds one score object per scorable row (rows it skips or scores without a field land in `defects`)
- Exit codes: 0 scored; 1 defect (missing `sources.jsonl`, malformed `--date`, or bad rows — a JSON `error` object on stderr, rows with defects still listed under `defects`); 2 usage
- Flag low-credibility sources (<40 `overall_score`) for additional verification
- Prioritize high-credibility sources (>80 `overall_score`) for core claims

**Techniques:**
- Search through the [Search fallback chain](#search-fallback-chain) in Step 1: `command -v search` first, else the harness's built-in web search tool
- Use the harness's URL-fetch tool for deep dives into specific sources (secondary)
- Search and read the local files for local documentation
- Execute code for computational analysis (when needed)
- Spawn 3-5 subagents to retrieve in parallel, if your harness has subagents; otherwise retrieve in turn yourself

**Output:** Organized information repository with source tracking, credibility scores, and coverage map

---

## Phase 4: TRIANGULATE - Cross-Reference Verification

**Objective:** Validate information across multiple independent sources

**Forum (Reddit) results are leads.** A claim a Reddit user made needs no exhaustive check, because its entry says it came from Reddit. For each point taken from a thread, search for a primary source within the bound for one lead, in search queries: quick 1, standard 2, deep 3, ultradeep 5. Record the outcome with `python3 scripts/lead_store.py add`, and when one is found, cite the primary source for that claim. [citations.md](../references/citations.md#leads-and-the-label) has the command and what the records decide.

**Activities:**
1. Identify claims requiring verification
2. Cross-reference facts across 3+ sources
3. Flag contradictions or uncertainties
4. Assess source credibility
5. Note consensus vs. debate areas
6. Document verification status per claim

**Quality Standards:**
- Core claims must have 3+ independent sources
- Flag any single-source information
- Note recency of information
- Identify potential biases

**Output:** Verified fact base with confidence levels

---

## Phase 4.5: OUTLINE REFINEMENT - Dynamic Evolution (WebWeaver 2025)

**Objective:** Adapt research direction based on evidence discovered

**Problem Solved:** Prevents "locked-in" research when evidence points to different conclusions or uncovers more important angles than initially planned.

**When to Execute:**
- **Standard/Deep/UltraDeep modes only** (Quick mode skips this)
- After Phase 4 (TRIANGULATE) completes
- Before Phase 5 (SYNTHESIZE)

**Activities:**

1. **Review Initial Scope vs. Actual Findings**
   - Compare Phase 1 scope with Phase 3-4 discoveries
   - Identify unexpected patterns or contradictions
   - Note underexplored angles that emerged as critical
   - Flag overexplored areas that proved less important

2. **Evaluate Outline Adaptation Need**

   **Signals for adaptation (ANY triggers refinement):**
   - Major findings contradict initial assumptions
   - Evidence reveals more important angle than originally scoped
   - Critical subtopic emerged that wasn't in original plan
   - Original research question was too broad/narrow based on evidence
   - Sources consistently discuss aspects not in initial outline

   **Signals to keep current outline:**
   - Evidence aligns with initial scope
   - All key angles adequately covered
   - No major gaps or surprises

3. **Refine Outline (if needed)**

   **Update structure to reflect evidence:**
   - Add sections for unexpected but important findings
   - Demote/remove sections with insufficient evidence
   - Reorder sections based on evidence strength and importance
   - Adjust scope boundaries based on what's actually discoverable

   **Example adaptation:**
   ```
   Original outline:
   1. Introduction
   2. Technical Architecture
   3. Performance Benchmarks
   4. Conclusion

   Refined after Phase 4 (evidence revealed security as critical):
   1. Introduction
   2. Technical Architecture
   3. **Security Vulnerabilities (NEW - major finding)**
   4. Performance Benchmarks (demoted - less critical than expected)
   5. **Real-World Failure Modes (NEW - pattern emerged)**
   6. Synthesis & Recommendations
   ```

4. **Targeted Gap Filling (if major gaps found)**

   If outline refinement reveals critical knowledge gaps:
   - Launch 2-3 targeted searches for newly identified angles
   - Quick retrieval only (don't restart full Phase 3)
   - Time-box to 2-5 minutes
   - Update triangulation for new evidence only

5. **Document Adaptation Rationale**

   Record in methodology appendix:
   - What changed in outline
   - Why it changed (evidence-driven reasons)
   - What additional research was conducted (if any)

**Quality Standards:**
- Adaptation must be evidence-driven (cite specific sources that prompted change)
- No more than 50% outline restructuring (if more needed, scope was severely mis scoped)
- Retain original research question core (don't drift into different topic entirely)
- New sections must have supporting evidence already gathered

**Output:** Refined outline that accurately reflects evidence landscape, ready for synthesis

**Anti-Pattern Warning:**
- ❌ DON'T adapt outline based on speculation or "what would be interesting"
- ❌ DON'T add sections without supporting evidence already in hand
- ❌ DON'T completely abandon original research question
- ✅ DO adapt when evidence clearly indicates better structure
- ✅ DO document rationale for changes
- ✅ DO stay within original topic scope

---

## Phase 5: SYNTHESIZE - Deep Analysis

**Objective:** Connect insights and generate novel understanding

**Activities:**
1. Identify patterns across sources
2. Map relationships between concepts
3. Generate insights beyond source material
4. Create conceptual frameworks
5. Build argument structures
6. Develop evidence hierarchies

**Ultrathink Integration:** Use extended reasoning to explore non-obvious connections and second-order implications.

**Output:** Synthesized understanding with insight generation

---

## Phase 6: CRITIQUE - Quality Assurance

**Objective:** Rigorously evaluate research quality

**Activities:**
1. Review for logical consistency
2. Check citation completeness
3. Identify gaps or weaknesses
4. Assess balance and objectivity
5. Verify claims against sources
6. Test alternative interpretations

**Red Team Questions:**
- What's missing?
- What could be wrong?
- What alternative explanations exist?
- What biases might be present?
- What counterfactuals should be considered?

**Persona-Based Critique (Deep/UltraDeep only):**
Simulate 2-3 specific critic personas relevant to the topic:
- "Skeptical Practitioner" — Would someone doing this daily trust these findings?
- "Adversarial Reviewer" — What would a peer reviewer reject?
- "Implementation Engineer" — Can these recommendations actually be executed?

**Critical Gap Loop-Back:**
If critique identifies a critical knowledge gap (not just a writing issue), return to Phase 3 with targeted "delta-queries" before proceeding to Phase 7. Time-box to 3-5 minutes. This prevents publishing reports with known blind spots.

**Output:** Critique report with improvement recommendations

---

## Phase 7: REFINE - Iterative Improvement

**Objective:** Address gaps and strengthen weak areas

**Activities:**
1. Conduct additional research for gaps
2. Strengthen weak arguments
3. Add missing perspectives
4. Resolve contradictions
5. Enhance clarity
6. Verify revised content

**Output:** Strengthened research with addressed deficiencies

---

## Phase 8: PACKAGE - Report Generation

**Objective:** Deliver professional, actionable research

**Activities:**
1. Structure report with clear hierarchy
2. Write executive summary
3. Develop detailed sections
4. Create visualizations (tables, diagrams)
5. Compile full bibliography
6. Add methodology appendix

A report counts as delivered only after it clears the Phase 8 gate chain (the fixed sequence of automated checks a report must pass), in the order given in `reference/quality-gates.md#phase-8-gate-chain`.

**Output:** Complete research report ready for use

---

## Advanced Features

### Graph-of-Thoughts Reasoning

Rather than linear thinking, branch into multiple reasoning paths:
- Explore alternative framings in parallel
- Pursue tangential leads that might be relevant
- Merge insights from different branches
- Backtrack and revise as new information emerges

### Parallel Agent Deployment

Spawn subagents for these, if your harness has them; otherwise work through them yourself, one after another:
- Parallel source retrieval
- Independent verification paths
- Competing hypothesis evaluation
- Specialized domain analysis

### Adaptive Depth Control

Automatically adjust research depth based on:
- Information complexity
- Source availability
- Time constraints
- Confidence levels

### Citation Intelligence

Smart citation management:
- Track provenance of every claim
- Link to original sources
- Assess source credibility
- Handle conflicting sources
- Generate proper bibliographies
