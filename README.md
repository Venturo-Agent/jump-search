[English](README.md) | [繁體中文](README.zh-TW.md)

# jump-search

**Hear a phrase, jump straight to the line.** A zero-model, zero-index "reflex" for Claude Code (or any agent with a prompt hook): when the user says *send an email*, *delete*, *restart the bot*, the agent instantly receives the exact rule or command line from your docs, with `file:line`, instead of searching through files first.

![jump-search demo: a prompt goes in, the matching rule line comes out with file:line](docs/demo.gif)

Features: pure Python standard library (no dependencies), no model calls, no network, no index, no daemon. English phrases match whole words; Chinese/Japanese/Korean phrases match as substrings, so one table can mix both.

## 30-second install

```bash
git clone https://github.com/Venturo-Agent/jump-search jump-search
python3 jump-search/scripts/jump.py ask "how do I deploy to production" --table jump-search/examples/jumps.md
```

Add the hook to Claude Code `settings.json` (use absolute paths):

```json
{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command",
  "command": "python3 /abs/path/jump-search/scripts/jump.py hook --table /abs/path/jumps.md"}]}]}}
```

Or paste this to Claude Code: *"Install this repo as a UserPromptSubmit hook for me: https://github.com/Venturo-Agent/jump-search. Clone it, generate a first table from my docs with `jump.py init`, show me the candidate rows, then add the hook to settings.json."*

Run `python3 scripts/jump.py check --table your/jumps.md` any time; it exits 1 if any anchor broke.

## Generate your first table

A blank table is the hard part, so `init` drafts one from your existing Markdown:

```bash
python3 scripts/jump.py init --docs ./docs --output candidates.md
python3 scripts/jump.py init --docs ./docs --history ~/.claude/projects/<your-project> --output candidates.md
python3 scripts/jump.py check --table candidates.md
```

- It scans `.md` files under `--docs` (skipping `node_modules`, `.git`, and similar folders; at most 500 files, 200 KB each). Strikethrough lines, code blocks, tables and link-only lines are skipped. Files take turns, so no single file fills the `--max` slots (default 40).
- **Without `--history`**, phrases come only from headings (cleaned of dates, bracket notes and symbols) and from command-like inline code in rule lines (`make release`, not paths, `KEY=value` settings, `@accounts` or file names). A rule line with no such command produces no row.
- **With `--history`** (a folder of Claude Code `.jsonl` transcripts), phrases are the words you actually said (1-3 English words, 2-6 consecutive CJK characters) that also appear in the candidate line or its heading; words that appear in too many lines are dropped. Each row gets a count. Everything is counted locally; only phrases and counts are written, never your sentences. Lines it cannot parse are skipped.
- Each anchor is unique inside its file; if a line cannot be pinned down uniquely, the row is dropped. The output passes `check`. An existing `--output` is never overwritten unless you pass `--force`.
- The result is a **machine-made candidate list** and needs one review pass by you or your AI assistant: without history it is headings and command names only; with history the phrases are much better, but generic words can still slip in. Delete rows whose *says* nobody would type, rewrite the rest, then run `check`. The top of the output says this too.

## How it works

1. One Markdown table is the whole config:

   ```markdown
   | says | file | anchor |
   | --- | --- | --- |
   | deploy, ship, 上線 | docs/deploy.md | Production deploys only via |
   ```

2. On every user prompt, the hook matches the *says* column (ASCII phrases match whole words only, so `IG` never hits `config`; CJK matches as substrings).
3. For each hit it opens the file **live** and returns the line containing the anchor, e.g.
   `〈deploy〉→ docs/deploy.md:12｜Production deploys only via Coolify; never GitHub Pages.`
4. The table only *points*; it never copies content. Edit the doc and the jump follows. If the anchor disappears you get `anchor broken`, never a stale answer.
5. At most 3 lines per prompt (~100 tokens each, far cheaper than one extra step). ~0.03 s per prompt.

Paths in the table resolve against `jump_root:` in the table's front matter (relative to the table; `~` allowed), or the table's folder.

### Where it fits

jump-search works on its own; it needs no index or graph. It answers one question: *which line holds the rule or command for this?* Code impact analysis (what breaks if I change this function) is a different job, done by code-graph tools; the two do not overlap and can be used together.

## Why

We measured where agent tokens actually go. On our real company questions, **every extra step re-reads the whole fixed context** (system prompt, tool definitions, rules), about **+13k tokens and +2.4 s per step**. A smarter search engine barely helped (we tried a BM25/vector engine and a graph index: within ±10%). What helps is **fewer steps**. So instead of a better search, give the agent the answer line *before* it starts searching.

## Writing good rows

- *says*: verbs and concrete nouns people really type (*send email, refund, bleed margin, TDAC*). Avoid vague words.
- *file + anchor*: point at the **rule/command line**, not at news or status updates. We learned this the hard way: our old reflex jumped to "latest progress" lines and saved almost nothing.
- Pick anchor text that rarely changes and contains no `|`.
- One phrase may point to several places (e.g. *send email* → the tool **and** its current limitation). `check` warns but does not fail.

## Benchmark (historical, 2026-10-29)

> 歷史紀錄：這是 2026-10-29 當時的一次量測，數字只代表那次條件，不代表現況。

Claude Code `claude -p`, Sonnet, read-only tools, 20 real questions about a ~1,000-file company knowledge base (mostly Traditional Chinese). Same questions, same machine, one run each.

| Route | Median steps | Median seconds | Total input tokens | Cost index |
| --- | --- | --- | --- | --- |
| Plain (agent searches itself) | 3 | 10.2 | 1,254,247 | 0.921 |
| **jump-search** | **2** | **8.3** | **962,926 (−23%)** | **0.756 (−18%)** |

Total wall time −16%. Biggest wins were questions that took 5 steps before and 2 with a jump (≈ half the time and tokens). Earlier on the same set, a local search engine and our previous alias-to-status-card reflex were both within ±10% of plain.

### Head-to-head with the obvious alternative: paste the table into CLAUDE.md

Same 20 questions, all four routes interleaved in one time window (2026-10-29, n=20 each):

| Route | Median steps | Total seconds | Total input tokens | Fresh tokens (cache write + output) | Cost index |
| --- | --- | --- | --- | --- | --- |
| Plain | 4 | 232 | 1,379,313 | 159,906 | 0.842 |
| **jump-search hook** | **2** | 221 (−5%) | 1,057,970 (−23%) | **138,386** | **0.694 (−18%)** |
| Pointer table always in system prompt | 2 | 156 (−33%) | 1,020,786 (−26%) | 212,775 | 0.979 (+16%) |
| All 30 answer lines always in system prompt | 2 | 229 (−1%) | 1,174,615 (−15%) | 232,641 | 1.067 (+27%) |

What this honestly says:

- **The win comes from having a phrase → line map at all.** A static table in the always-loaded prompt halves steps just like the hook does. If your table is small and stable, pasting it into CLAUDE.md is a fine choice.
- **The hook is the cheapest way to deliver it**: it injects only the 1–3 relevant lines, so fresh tokens and cost stay lowest, and the always-loaded prompt does not grow as the table grows (30 rows here; at 300 rows a static table would be re-read on every step of every session). Caveat: in this run the plain and hook routes shared an identical system prompt and could reuse each other's cache, which flatters their cost versus the static routes.
- Wall-clock time is noisy at n=20 (the hook was −16% in an earlier round, −5% here).

## False triggers

On 4,213 real past prompts, 14% triggered at least one jump. In a random sample of 20 triggers, roughly half were on-topic, a fifth partly relevant, and the rest noise (e.g. "open a tour" in a conversation about UI design jumped to the CLI command). A false jump costs ~100 tokens per line, but it can also make the agent stop at a general rule — keep phrases specific.

Honest limits: 20 questions; answers spot-checked, not formally graded; table written by the same team that wrote the questions (6 of 20 written after the table).

## Prior art

Keyword-triggered context injection is well known — closest is the `skill-rules.json` UserPromptSubmit pattern (diet103/claude-code-infrastructure-showcase), which suggests whole skills. Static indexes (AGENTS.md, llms.txt) and doc-link CI checks also exist. What this adds is the finest-grained, zero-tool-step version: phrase → exact `file:line` read live at prompt time, with per-anchor validation and CJK-aware matching.

## Tests

```bash
python3 -m unittest tests/test_jump.py
python3 scripts/bench.py --questions questions.json --table jumps.md --cwd /your/repo   # your own A/B
```

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Free for personal, research, educational and other noncommercial use. Commercial use is not permitted under this license; for a commercial license, open an issue at https://github.com/Venturo-Agent/jump-search/issues.
