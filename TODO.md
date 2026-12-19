# Filing Lens TODO

Milestones R1–R5 follow SPEC.md §14. Older task numbers identify component briefs. `[you]` = only the author can do it.

## Setup (before slice 1)
- [x] [you] Fill in `.env`: EDGAR contact string (`FL_SEC_USER_AGENT`)
- [x] [you] Groq API key (free account) -> `GROQ_API_KEY`
- [x] [you] Gemini API key (Google AI Studio) -> `GEMINI_API_KEY`
- [x] Watchlist: sample in `holdings.sample.toml` (no real holdings yet)
- [x] [you] Neon project created; `DATABASE_URL` in `.env` (unused until slice 2)
- [x] Disk space: ~619 GB free
- [x] WRDS terms, citation and AI policy researched (SPEC §16.1)
- [x] [you] Install uv: `brew install uv`, then `uv python install 3.12` (verified 2026-11-15)
- [x] [you] Start Docker Desktop (verified running 2026-11-15)
- [ ] [you] Decide whether to remove Neon tooling files (`neon.ts`, `package.json`, `node_modules/`)
- [ ] [you] Optional: ask the UofT library whether CRSP via CHASS avoids the WRDS blackout

## Slice 0 - skeleton (~2 days)
- [x] 0.1 `pyproject.toml`, uv, Python 3.12, `src/` layout, ruff, pytest, `fl` CLI stub
- [x] 0.2 `docker-compose.yml` (Postgres + pgvector); Alembic initial migration
- [x] 0.3 `.env.example`, `.gitignore` for `data/`, licensed-data guard hook
- [x] 0.4 GitHub Actions: lint + tests

## Active development plan

Use the [implementation and review brief](docs/briefs/reader-first.md) for acceptance checks and handoff contents. Tick a review after recording its decision in SPEC §16.

- [x] 1.1 EDGAR client and 1.2 ingest implementation merged. The broader universe run is outstanding.
- [x] R1 parser tasks 1.3–1.5 built in full.
- [x] R1 XOM comparison generated and independently reproduced from the review branch. Both pairs' HTML matched after excluding run metadata.
- [x] R1 technical review completed. Preserve the original baseline for comparison.
- [x] Before timed R2 sessions, make three corrections on the R1 implementation and regenerate the reader packet (PR #15, frozen at tag `r2-freeze`; strict key kept, 2026-11-18):
  1. Use a comparison key that retains financially meaningful signs, units and comparators. Test a sign reversal, a currency change and a formatting-only whitespace change.
  2. Check §6.1 eligibility before building each pair. A missing intervening filing must produce an explicit gap and no annual comparison across it.
  3. Label counts as standalone additions/removals and explain that changed groups can contain new or removed passages. In unresolved groups, display readable earlier/later text without whole-paragraph strikethrough. Retain inline changes for 1×1 groups. Verify with FY2023 ¶16 and the FY2023 ¶12 control.
- [x] Apple FY2022→2023 Item 1A extraction completeness check (source-only: body heading, ordered interior text reconciled with the raw filing, unexplained gaps reported). Passed 2026-11-18 (`scripts/check_extraction.py`; 107/107 and 100/100 paragraphs in order, 99.2–99.3% coverage, 0 unexplained).
- [x] R2 development pairs selected: Apple and Microsoft FY2022→2023. Repeated-header fix merged (parser v4, PR #17); all four source sections pass the strengthened check; Microsoft page generated with the frozen comparison code. See docs/reviews/R2-pairs.md.
- [x] R2 [reader kit](docs/reviews/R2-sessions/README.md) prepared and checked against the frozen materials.
- [ ] R2 [you] When readers are available, arrange sessions and independent must-see references. Record time, misses and distracting alerts for each workflow.
- [x] R2 agent-run technical pilot (2026-12-03): protocol, blind agent reference list, blind page reader, scored and source-verified. See docs/reviews/R2-pilot.md. Agent judgments only.
- [x] R2 fix: risk titles as compared paragraphs that also head what follows, parser v5, regression case; `r2-freeze` baseline kept (docs/briefs/R2-risk-title-headings.md; results in docs/reviews/R2-pairs.md).
- [ ] Review human reader evidence and select the next engineering change. Keep the frozen R2 baseline for these sessions.
- [x] Inspect [paragraph links on existing development pairs](docs/reviews/R3-link-coverage.md). Keep the comparison and retrieval algorithms frozen.
- [x] R3 [development coverage and baseline](docs/reviews/R3-dev/README.md) on five companies, FY2018–2025. Keep parser v5 as the comparison point.
- [x] R3 [parser v6 and baseline rerun](docs/reviews/R3-v6/README.md). Verified tables, captions, redirected Item 7 sections and both FY2025 risk gaps. All 70 annual Item comparisons passed source checks.
- [ ] R3 Choose broader dev/test company sets and run the coverage task 1.6 and the applicable parts of 1.7–1.10. [you] Produce blind gold alignments. Review dev results before freeze, then score the 1.11 test set once.
- [ ] R4 Add Item 7, deterministic ranking and numeric evidence. Evaluate all displayed alerts, must-see recovery and reading time on unseen companies. [you] Arrange independent human judgments.
- [ ] Review digest results and publish the first portfolio release with measured limitations.
- [x] R5 retrieval pilot closed without human scoring. Paragraph history and fiscal-year-filtered search selected identical passages on all 12 questions. See [pilot results](docs/reviews/R5-pilot.md).
  - [x] Questions in `docs/briefs/R5-questions.md` (12; drafted by Codex at the author's request, agent-authored, before any retrieval output).
  - [x] Six Item 1A source checks at parser v5 (FY2021 parsed 2026-12-10; all PASS, 0 unexplained).
  - [x] Frozen design `docs/briefs/R5-design.md`; harness `fl r5` (snapshot, run, audit, freeze, score) with synthetic tests.
  - [x] Generate and audit 12 blind packets from the merged harness, then independently reproduce the selections (`r5-20261210T114136`).
  - [x] Preserve the blank sheet and keep the key sealed. Evidence sufficiency and the value of a history view remain open questions.

## Deferred work

Revisit R5 after the reader and digest reviews. Freeze a fresh multi-year evaluation on unseen companies before running it. Keep the existing pilot as a development baseline.

Classifier training and relabeling (1.13), automated summaries, hosted chat and MCP require a later design decision. The research track (§11) has no scheduled implementation or data-access dependency for the portfolio release.
