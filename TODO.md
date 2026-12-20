# Filing Lens TODO

Follow [SPEC.md](SPEC.md) §14. Next up is R3 matching, then R3a read-only MCP and R3b assistant benchmarking. Older task numbers identify component briefs. `[you]` = only the author can do it.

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
- [x] [you] Decided to remove Neon tooling files (`neon.ts`, `package.json`, `node_modules/`), 2026-12-19
- [ ] [you] Optional: ask the UofT library whether CRSP via CHASS avoids the WRDS blackout

## Slice 0 - skeleton (~2 days)
- [x] 0.1 `pyproject.toml`, uv, Python 3.12, `src/` layout, ruff, pytest, `fl` CLI stub
- [x] 0.2 `docker-compose.yml` (Postgres + pgvector); Alembic initial migration
- [x] 0.3 `.env.example`, `.gitignore` for `data/`, licensed-data guard hook
- [x] 0.4 GitHub Actions: lint + tests

## Active development plan

Use the [implementation and review brief](docs/briefs/reader-first.md) for reader acceptance checks and handoff contents. Tick a review after recording its decision in SPEC §16.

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
- [ ] Review human reader evidence when available. R2 can run alongside R3–R3b. Keep the frozen R2 baseline for these sessions.
- [x] Inspect [paragraph links on existing development pairs](docs/reviews/R3-link-coverage.md). Keep the comparison and retrieval algorithms frozen.
- [x] R3 [development coverage and baseline](docs/reviews/R3-dev/README.md) on five companies, FY2018–2025. Keep parser v5 as the comparison point.
- [x] R3 [parser v6 and baseline rerun](docs/reviews/R3-v6/README.md). Verified tables, captions, redirected Item 7 sections and both FY2025 risk gaps. All 70 annual Item comparisons passed source checks.
- [x] R5 retrieval pilot closed without human scoring. Paragraph history and fiscal-year-filtered search selected identical passages on all 12 questions. See [pilot results](docs/reviews/R5-pilot.md).
  - [x] Questions in `docs/briefs/R5-questions.md` (12; drafted by Codex at the author's request, agent-authored, before any retrieval output).
  - [x] Six Item 1A source checks at parser v5 (FY2021 parsed 2026-12-10; all PASS, 0 unexplained).
  - [x] Frozen design `docs/briefs/R5-design.md`; harness `fl r5` (snapshot, run, audit, freeze, score) with synthetic tests.
  - [x] Generate and audit 12 blind packets from the merged harness, then independently reproduce the selections (`r5-20261210T114136`).
  - [x] Preserve the blank sheet and keep the key sealed. Evidence sufficiency and the value of a history view remain open questions.

## Next priorities

### CI improvements · Alongside R3

- [x] Run [GitHub Actions CI](.github/workflows/ci.yml) on pull requests and pushes to `main`. Check licensed data, lint, formatting, types, migrations and tests with PostgreSQL and pgvector.
- [ ] Protect `main` and require passing CI before merging pull requests.
- [x] Report test coverage in CI so reviewers can spot untested changes.
- [x] Configure Dependabot updates for Python dependencies and GitHub Actions.
- [x] Enable CodeQL scanning (public repository, no cost) and review the initial findings.

### R3 · Finish paragraph matching

- [x] Run coverage task 1.6 on `t1_rag` (35 companies, FY2014–2025): 92.2% of filings have Items 1A and 7 `ok` ([coverage](docs/RESULTS.md)).
- [x] Labelling tool and sampler built (task 1.9). Seeded draw of 24 `t1_rag` pairs plus 15 restructuring candidates in `eval/alignment/sample.toml`; development companies excluded.
- [x] Alignments stored for all 374 `t1_rag` pairs (task 1.8 merged; IDF `v1:738c08627687`; [run record](docs/reviews/R3-t1-alignment-run.md)). Predictions only.
- [x] Evaluation harness built and tested on synthetic data (1.10 engineering part): metrics, baselines, ablations, pair bootstrap, `fl eval alignment run|tune`. Ready for labels.
- [x] Labelling prep: [restructuring evidence and six suggested pairs](docs/reviews/R3-restructuring-candidates.md), workload estimate (about 4,800 paragraphs for 10 dev pairs), [labelling guide](eval/alignment/LABELLING-GUIDE.md).
- [ ] [you] Pick 6 restructured pairs from `[[restructuring_candidates]]`, then run `fl eval alignment sample --assign-split` (see `eval/alignment/README.md`). Reserve unseen assistant benchmark cases separately.
- [ ] [you] Prepare blind gold alignments.
- [ ] Compare moves, rewordings, splits and merges against the verified v6 baseline and simple methods (1.7–1.10). Review ambiguous links and coverage gaps.
- [ ] Review development errors, freeze the selected method and score the held-out set once (1.11). Record limitations.

### R3a · Read-only MCP (§8.7)

- [x] Expose public filing search, passage lookup, section comparison and paragraph history using the shared engine. Keep inference in the user's assistant. (`fl mcp serve`, PR #31)
- [x] Verify exact wording, SEC citations, removals, gaps, pagination and parity with direct comparisons. Check that private data and writes are inaccessible. (Parity on t0_dev pairs, read-only tests; "uncertain matches" flag awaits an author decision.)
- [x] Build and smoke-test the MCP server Docker image in CI. (PR #33, Container workflow)
- [ ] Publish versioned images to a container registry from trusted releases.

### R3b · Benchmark ChatGPT and Claude (§9.6)

- [x] Benchmark scaffolding (manifest, run records, blinding, scoring, paired comparisons) with synthetic fixtures only (PR #32). Thresholds are a [proposal](docs/reviews/R3b-threshold-proposal.md) awaiting approval.
- [ ] Keep live assistant benchmarks manually triggered and outside routine CI. Use replay or fixtures for automated checks.
- [ ] Check live MCP support and existing account limits for each assistant. Record unavailable conditions separately. No new spending.
- [ ] Freeze unseen questions, independent cited answers, must-see changes, blinding, budgets, repeats and decision thresholds before running.
- [ ] Run matched, isolated trials in each assistant with A original filings, B cited search and lookup, and C full MCP. Preserve prompts, settings, responses and tool traces.
- [ ] Score recovery, misses, unsupported claims, year errors, citation accuracy, elapsed time, tool use, observable tokens and cost. Report paired C–A, B–A and C–B results per assistant with uncertainty.
- [ ] Record the decision in SPEC §16. Expand, retain only the simpler tools or narrow the use case based on the frozen criteria.

## After benchmark review

- [ ] If the benchmark supports a hosted service, automate staging deployments and smoke tests.
- [ ] Before production release, automate deployment and rehearse rollback to a known-good image.
- [ ] At launch, monitor availability, latency and errors. Verify alerts and document how to respond.
- [ ] R4 If justified, build the dashboard, portfolio monitoring, deterministic ranked digest and numeric alerts for Items 1A and 7. Preserve a model-free workflow.
- [ ] [you] Arrange independent human judgments on unseen companies.
- [ ] Evaluate every displayed alert, must-see recovery and reading time before deciding on release.
- [ ] R5 Revisit standalone history evaluation only for unresolved questions. Preserve the sealed pilot and use fresh cases.

## Deferred work

Classifier training and relabeling (1.13), automated summaries, hosted chat, expanded retrieval infrastructure and the research track (§11) require separate decisions.
