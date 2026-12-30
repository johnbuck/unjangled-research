# Unjangled Research

A research skill for Claude Code and other agent harnesses that read
`SKILL.md` skills. It produces citation-backed reports in a format (the
report's shape and length) matched to the question, with an evidence store
on disk, two independent citation verifiers, and a readability gate (an
automated check) every report must pass. Deliverables: a themed,
self-contained HTML report, a PDF (when WeasyPrint is installed), and
slide decks — a self-contained animated HTML
deck and an editable PowerPoint (.pptx) from the same slide list (a JSON
file listing each slide). Decks can
be authored from finished research, from an existing report, or from the
user's own notes or outline; see
[reference/slide-decks.md](reference/slide-decks.md). All rendered output
is gated by theme QA, which checks it against its theme (the colors, fonts
and optional logo set by a folder under `themes/`) and allows zero errors.
Delivery runs the one documented
gate chain, a fixed sequence of automated checks on citations, structure,
readability and rendering, in
[reference/quality-gates.md](reference/quality-gates.md#phase-8-gate-chain).

**This is a fork.** It started as a hard fork of
[199-biotechnologies/claude-deep-research-skill](https://github.com/199-biotechnologies/claude-deep-research-skill)
at commit `f2f2c0f`. The pipeline and most scripts come from upstream; the
HTML output is this fork's themed renderer. The format templates and
citation guide are adapted from
OpenAI's Notion research-documentation skill (MIT, Notion Labs). See
[ATTRIBUTION.md](ATTRIBUTION.md) for exactly what came from where and what
changed.

## What the fork adds

- **Format selection.** A decision tree picks one of five report shapes and
  the matching template in `references/report-templates/`: quick brief,
  research summary, comparison, comprehensive report, and the discovery
  catalog (a report that compares candidate tools, models or libraries side
  by side and ranks them into tiers).
  `scripts/validate_report.py` checks the mandatory sections for each format.
- **Second citation verifier.** `scripts/verify_citations_v2.py` re-fetches
  only the sources the report cites (the run's `display_numbers.json`, which
  maps each citation number to its source; with no map it checks every
  registered source) and checks each direct quote
  against the fetched page's visible text, independent of the upstream
  verifier.
- **Claim-support verification that fails when it should.** Every factual
  claim must have evidence backing it. `verify_claim_support.py link` ties
  extracted claims to evidence through the run's numbering state, and `verify --strict` fails the run while any
  factual claim is unsupported; the upstream version passed with no claims
  linked.
- **Readability gate.** `scripts/readability_check.py` fails reports with
  dense citation chains, long sentences, a high reading grade, or pipeline
  internals leaking into the text. Thresholds were calibrated against
  blind-judged reports.
- **Themed HTML report.** `scripts/render_report.py` renders any finished
  report, in any of the five formats, as a self-contained themed HTML page
  (default theme `neutral`, see `themes/`), and `scripts/check_theme.py`
  gates the output — 0 errors required before delivery.
- **Optional slide decks.** `scripts/render_deck.py` and
  `scripts/render_pptx.py` render a deck authored as a JSON slide list
  (`scripts/deck_spec.py` validates and exports it) to a self-contained
  themed HTML deck and a native, editable `.pptx` (standard library only,
  nothing to install), gated by the same theme QA. Decks come from a
  research run, an existing report, or any notes — see
  [reference/slide-decks.md](reference/slide-decks.md).
- **Contested topics.** `references/contested-topics.md` requires every facet
  of a contested question (one sub-question of it, such as "who pays?") to
  be listed and steelmanned, with each side argued at its strongest, and a
  verdict only when the user asks for one. Given the run manifest
  (`run_manifest.json`, the run's recorded choices),
  `validate_report.py --manifest` enforces facet coverage.
- **Source access and search craft.** `references/source-access.md` and
  `references/search-techniques.md` cover blocked sources, query iteration,
  and terminology sweeps.
- **Reddit as a source.** Threads are read from archives, quoted, checked
  and cited, and a label marks what has no primary source behind it. See
  [Reddit archive](#reddit-archive-optional).
- **A stop for wrong citation numbers.** Renumbering stops when the report's
  source list and the run's records disagree about which source a number
  means, and names both.
- **A retry limit that counts stalls.** When a gate fails, the agent fixes
  the cause and runs the gate chain again. A failed run counts as a retry
  when it stops at the same step as the failure before it, or an earlier
  one; stopping at a later step is progress and does not count. After 3
  counted retries, or 10 failed runs in all, the runner refuses to run until
  you decide what happens next. A citation check that finds no network
  counts toward neither limit.
  [The full rule](reference/quality-gates.md#phase-8-gate-chain).

## Install

```bash
git clone https://github.com/johnbuck/unjangled-research.git ~/.claude/skills/unjangled-research
```

For other harnesses, clone into whatever directory they load skills from.

Python 3.10 or newer is required; the core scripts need nothing beyond the
standard library. The readability gate's dependencies (textstat, pyphen, CMU
Pronouncing Dictionary) are vendored in `vendor/`, so there is nothing to
pip install. Research runs and the citation gates need outbound internet
access; the test suite runs fully offline.

The optional tools below add capabilities; none is required:

| Optional tool | What it enables | How to install | What happens without it |
|---|---|---|---|
| WeasyPrint | PDF output from the themed HTML report | `uv tool install weasyprint` or `pipx install weasyprint` first, or the distro package second (`pacman -S python-weasyprint`, `apt install weasyprint`, `brew install weasyprint`). Needs the Pango system library — see [WeasyPrint's installation page](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html). | No PDF: the HTML report is the deliverable, and the agent says so. |
| search-cli | Multi-provider search aggregation (Brave, Serper, Exa, Jina, Firecrawl and others) through its `search` command | `brew install paperfoot/tap/search-cli` or `cargo install agent-search`, then your own per-provider API keys (`search config set keys.[provider] YOUR_KEY`) or a paid [metasearch.sh](https://metasearch.sh) login (`search login`). See [search-cli's install notes](https://github.com/paperfoot/search-cli#install). | Search still works through the harness's built-in web search, which is the default; search-cli is an optional extra and needs API keys. |
| LibreOffice or any .pptx viewer | Opening and editing the .pptx decks; LibreOffice also renders slides to PDF/PNG locally for deck QA | Any PowerPoint-compatible app; LibreOffice via `brew install --cask libreoffice` or your distro's package (`apt install libreoffice`) | The .pptx is still produced and opens in PowerPoint, Keynote or Google Slides; the self-contained HTML deck needs no viewer at all. |

`requirements.txt` is not a pip requirements file and installs nothing. It
is a comment-only list of these same optional tools and install routes,
kept for reference — do not run `pip install -r requirements.txt`.

## Reddit archive (optional)

The skill can use Reddit threads as sources. It reads them from archives and
never requests reddit.com. A thread it cites is saved with the run's outputs,
and quotes are checked against that saved text. Its entry in the sources list
gives the title, the subreddit, the post's date, the archive the text came
from with the retrieval date, and the permalink. It names no user.

A forum finding counts as a lead. For each point taken from a thread, the
skill looks for a primary source, such as a project's own documentation,
release notes, a paper or a first-hand measurement:

- A thread whose recorded points all have one is corroborated: no label, a
  source credibility score of 65 out of 100, and it counts toward the
  format's minimum number of sources.
- Any other thread is labelled "Forum source, not fully corroborated" in the
  sources list, scores 50 and does not count toward that minimum. The label
  never blocks a report.

The HTML report, the PDF and both decks print the label too. A report that
used Reddit also lists every subreddit it searched and how many threads it
cites from each, zeros included.

With no setup, the skill asks the public archives: Arctic Shift, then
PullPush. PullPush needs a fetcher that gets past bot checks, and is skipped
when the harness has none.

You can also run an archive store: a search service of your own over the
Arctic Shift downloads. It is optional and is not part of this repository.
Tell the skill its base URL and it is searched first:

```bash
export REDDIT_ARCHIVE_URL=http://<archive-host>:<port>
```

Set it where your agent harness reads its environment, or write the same
address into the harness's standing instructions. The skill stores no
address, keeps it out of the run's files and the report, and
works normally without one. When no archive answers, the report says in one
line that Reddit was not searched. The requests a store has to answer, and
the other details, are in
[reference/reddit-archives.md](reference/reddit-archives.md).

## First run

Ask in plain language — for example:

```
research the evidence on four-day work weeks and productivity
compare PostgreSQL vs Supabase for a small team, comparison format
turn these meeting notes into slides
```

Before any work starts, the skill asks for your choices — described
under [Use](#use) — through the harness's question tool when it has
one (pickable options, its recommendation marked in each), and
otherwise sends one numbered menu as the fallback. Reply with your
picks, or "use your recommendations", the menu answer that accepts
every marked default. One choice is the depth, which sets roughly how
long a run takes:

| Depth | Best for | Takes about |
|---|---|---|
| quick | a first look at a question | 2-5 min |
| standard | a research summary (the usual choice) | 5-10 min |
| deep | a decision that needs checking twice | 10-20 min |
| ultradeep | a comprehensive review | 20-45 min |

The first time a run needs a folder, the skill asks once where output
should go — your Obsidian vault (the folder the Obsidian note-taking app
keeps your notes in), or no vault — and remembers the answer. Every run
gets its own run folder (the folder that holds the run's outputs), named
after the topic and the date: the tree below shows the two folder names.
A topic folder name keeps only
unaccented letters and digits, joined by underscores and cut to 40
characters: accented and non-Latin letters are dropped, and a topic
with nothing left is named `Research`.

A run that chose the report, the PDF and a deck fills its folder like
this (a discovery catalog also writes `projects.jsonl`, one row per
candidate it compared):

```
<vault>/Research/[Topic]_[YYYYMMDD]/            with a saved vault
~/Documents/[Topic]_Research_[YYYYMMDD]/        without one
├── report.md             the report itself, ending with its ## Sources list
├── report.html           the themed report — open this one first
├── report.pdf            only when a PDF was chosen and WeasyPrint is installed
├── deck.json             the slide list, only when a deck was chosen
├── deck.html             the deck from that slide list
├── deck.pptx             the same deck as an editable PowerPoint
├── sources.jsonl         every source the run registered
├── evidence.jsonl        every quote it captured, with locators (page, section or timestamp)
├── claims.jsonl          every claim it checked, with support status (how well evidence backs it)
├── run_manifest.json     the run's recorded choices
└── display_numbers.json  which citation number belongs to which source
```

The three `.jsonl` files are the evidence trail: they hold every source,
quote and claim the run recorded, so a later run can re-check or continue
from them. When Markdown alone was chosen, `report.md` is the deliverable
— open it first then. With no network, a run that fails nothing else
still delivers its report, marked "Citations not checked": there was no
network to verify its sources and quotes.

## Use

Ask for research in plain language; the skill triggers on phrases like
"deep research", "research report", "compare X vs Y" or "state of the art".
Before any work starts it asks what you want — outputs, format, depth, theme,
and how to treat contested topics — through the harness's question tool when
it has one (pickable options, its recommendation marked in each), and
otherwise sends one numbered menu as the fallback, its recommendations
marked. Either way it then runs to delivery without further questions
([reference/intake.md](reference/intake.md)). When another agent calls the
skill and says to take the defaults, it takes the recommended options and
lists them in its final message. It also triggers on "slide
deck", "slides", "presentation", "PowerPoint", ".pptx", "make a deck", or
"turn this into slides" — decks come from a research run, a report it already
wrote, or your own notes.

Every run folder comes from
`python3 scripts/output_location.py run-dir --topic "[question]"`, in
one of the two layouts [First run](#first-run) shows. Reports are
written there as Markdown, HTML and (with WeasyPrint) PDF; a deck from
the run lands in the same folder, with the slide list saved as
`deck.json`. A deck made from your own notes gets its own run folder,
chosen the same way from the deck's topic.

New reports end with a `## Sources` section, and a discovery catalog carries
its audit trail under `## Search Trail`. Older reports headed
`## Bibliography`, or with a `Sources Consulted` section, still work and
need no change.

## Tests

Run from this directory:

```bash
for t in tests/test_*.py; do python3 "$t" || echo "FAILED: $t"; done
```

No network access or API keys are needed.

## How it was evaluated

The evaluation is small and should be read that way: **one DeepResearch
Bench task (task 73), one agent run per variant, two LLM judges** (Claude
Opus and Claude Sonnet) scoring blind, anonymized A/B pairs on the RACE
rubric. The same task was used to calibrate the readability thresholds and
to validate them, so the readability result is not an independent test.

| Comparison (two-judge average) | Fork | Upstream |
|---|---|---|
| Round 1: comprehensiveness | 86.5 | 75.0 |
| Round 1: readability | 72.0 | 83.0 |
| Round 2 (after readability gate): comprehensiveness | 86.0 | 79.0 |
| Round 2: readability | 84.5 | 76.0 |
| Round 2: overall | 83.5 | 79.5 |

The judges' scale for the same upstream report drifted by 6-8 points
between rounds, so cross-round numbers are less reliable than within-round
gaps. Treat these results as a promising signal, not a benchmark claim.

## License

MIT, see [LICENSE](LICENSE). Upstream and third-party licenses are listed in
[ATTRIBUTION.md](ATTRIBUTION.md) and [vendor/README.md](vendor/README.md).
