# Filing Lens — Status

Updated by whoever finishes a task. Newest entry at the top of the log.

## Now

- **Current task:** R3 milestone M3 waits on the author: choose six restructured pairs, assign the split, label the 10 dev pairs. Engineering for M3, R3a and R3b scaffolding is merged; see the [overnight handoff](reviews/R3-overnight-handoff.md).
- **R2:** The [reader kit](reviews/R2-sessions/README.md) is ready. Readers are unavailable. Human reading time and usefulness remain unmeasured.
- **R5:** [Retrieval pilot](reviews/R5-pilot.md) closed without scoring. Both methods selected identical passages on all 12 questions.
- **Next design review:** after R2 reader sessions, bring per-reader times, source-linked must-see changes found and missed, and distracting alerts for both workflows. Escalate earlier if the corrections change the substantive output on the XOM example.
- **Author setup:** done. `.env` uses port 5433 and the pre-commit guard is installed
  (2026-11-17).
- **Needed for R2:** independent must-see references and readers for timed sessions.

## Setup checklist

| Item | State (2026-11-15) |
|---|---|
| GitHub repo `lakshay016/filing-lens`, remote `origin` | Done |
| `.env` with `FL_SEC_USER_AGENT`, `GROQ_API_KEY`, `GEMINI_API_KEY` | Author reports done; seen in a screenshot, not verified by a script |
| `FL_DATABASE_URL` = local Docker Postgres | Author reports done |
| Neon project ("filing lens", AWS US East 2, free plan); `DATABASE_URL`, `DATABASE_URL_UNPOOLED` in `.env` | Done; not used until slice 2 |
| Homebrew | Installed |
| Python 3.12 via `uv` | Done (uv 0.13.8, CPython 3.12.16) |
| Docker running | Done (29.9.3) |
| Disk space | ~619 GB free |
| Sample watchlist `holdings.sample.toml` | Done (author has no real holdings) |
| Ollama | Skipped; optional |
| WRDS / CRSP access | Approved (author report, 2026-12). CRSP CIZ monthly and CCM link forms open; SEC Analytics CIK–GVKEY form denied; CCM CIK semantics unverified. Outside the current sprint (SPEC §16.1) |

## Open questions for the author

- The unused `AWS_*` lines in `.env` belonged to Neon's object-storage bucket. The author
  removes them by hand. Check the Neon dashboard for an unused `assets` bucket.
- Ask the U of T library whether CRSP through CHASS avoids the WRDS between-term
  blackout (SPEC §16.1). Not urgent.

## Things only the author can do (upcoming)

The first human study is R2. Arrange independent readers, collect must-see references and observe timed tasks. Later, select the broader evaluation companies and supply blind gold alignments. Classifier labels are conditional on the ranking review.

## Log

### 2026-12-20 — Overnight queue: M3 engineering, R3a, R3b scaffolding
- Merged #28 (1.8), #29 (labelling prep), #30 (alignment run record), #31 (MCP server), #32 (R3b scaffolding), #34 (labeller CodeQL fix), #35 (1.10 harness, synthetic only), #33 (container and CI smoke test). `main` at `394bb75`: 984 tests pass; 0 open CodeQL alerts.
- Task 1.10 is ready for labels, not complete: no gold, tuning or held-out scoring exists. Decisions waiting on the author are listed in the [handoff](reviews/R3-overnight-handoff.md).

### 2026-12-20 — `t1_rag` alignments stored
- IDF fitted on all 396,143 `t1_rag` paragraphs (`v1:738c08627687`, reproducible). All 374 consecutive pairs aligned in 269 s with spec default thresholds: 403,070 edges; Item 1A aligned in 370 pairs, Item 7 in 342. [Run record](reviews/R3-t1-alignment-run.md).
- Every Item 1A and 7 paragraph is in exactly one edge; forced re-alignment reproduces edges byte for byte. These are predictions, not accuracy.

### 2026-12-20 — Aligner stages 3–4, storage and `fl align` (task 1.8)
- Moves within and across Items, split and merge (gains in integer micro-units), document measures, `alignment_pair`/`alignment_edge` storage and `fl align fit-idf | run | show`. `ALIGNER_VERSION` 2. Written by an Opus agent; lead reviewed every stage against the brief's traps.
- 799 tests pass with local Postgres required; seeded property tests repeat. 18 agent mutation checks and one lead mutation (rollforward as split host) are caught.
- `t0_dev` run with an IDF fitted on `t0_dev` (temporary): 55 pairs in 44.6 s, 0 banded gaps. Lead read 11 real `modified` edges, including the six lowest-similarity ones in Costco and Microsoft FY2023; all link the same paragraph.
- Known limitations: older JPM, XOM and COST filings place financial text under Item 15, producing bursts of cross-Item moves (parser); section swaps with reworded paragraphs become added + deleted below the 0.80 move threshold; 1→3 splits are out of scope. Exxon FY2023 Item 1A rewords most paragraphs, so the brief's "over half unchanged" fixture check is replaced there by a near-verbatim check.

### 2026-12-20 — Labelling tool and alignment sample (task 1.9)
- `fl label align` (local FastAPI page, offline, CSP `default-src 'none'`) pre-fills exact-hash matches only; the server derives every label and rejects invalid shapes; gold files save atomically. No module of the tool imports the aligner (source-scanning test; lead mutation check fails a test).
- `fl eval alignment sample --universe t1_rag --seed 20261115 --write`: 293 candidate pairs after excluding development companies; 24 drawn across five SIC divisions, FY2015–2025; 15 restructuring candidates listed for the author. No gold file exists for any real pair.
- 686 tests passed with local Postgres required. Test pairs are refused by the tool unless `--include-test`.

### 2026-12-20 — `t1_rag` ingested and parsed (task 1.6)
- 35 companies, FY2014–2025: 409 original 10-Ks fetched (1.5 GB raw, 0 failed; repeat ingest fetched 0). Parser v6: 293 `ok`, 116 `partial`, 0 failed (71.6%).
- Items 1A and 7 are both `ok` in 377 filings (92.2%), 324 of them outside the development companies. Most partial filings are Item 8 (114) or Item 7 (30) incorporated by reference to an exhibit; left partial per SPEC §16.
- Coverage sections in `docs/RESULTS.md` are now named per universe; the archived `t0_dev` section is unchanged.

### 2026-12-19 — Aligner stages 1–2 (task 1.7)
- `filinglens.align`: own TF-IDF (unseen terms kept), unique-hash anchors with patience LIS, gap DP with τ subtraction and a connected band, word diff, `align_item` and `validate_edges`. Written by an Opus agent; lead reviewed line by line.
- 73 align tests including E1–E12 and six hypothesis properties; identical with `--hypothesis-seed=0` twice. Lead mutation check (anchors on non-unique hashes) fails 3 tests. 596 passed, 33 database tests skipped locally. Not yet run on real filings.
- CI coverage and Dependabot merged (PR #22).

### 2026-12-19 — Neon tooling removed
- The author approved deleting `neon.ts`, `package.json`, `package-lock.json` and `node_modules/`. They declared an unused storage bucket. The ignored `.neon` project link stays for the Neon CLI. The project uses only Neon Postgres, from slice 2.

### 2026-12-19 — R3 extraction verified and baseline rerun
- Parser v6 reproduced 40/40 OK filings and 80/80 passing [source checks](reviews/R3-v6/extraction.md). Both [matching reports](reviews/R3-v6/README.md) reproduced with zero exclusions. All 556 tests passed with local Postgres.
- Item 8 received structural checks only. The matcher is unchanged. Matching accuracy and reader outcomes remain unmeasured.

### 2026-12-13 — R3 development cohort and baseline
- [Coverage](RESULTS.md) for five companies over FY2018–25. All 40 filings fetched, 24 ok and 16 partial. Repeat ingest fetched zero documents.
- [Source checks](reviews/R3-dev/extraction.md) reproduced byte for byte. Of 80 sections, 38 passed. Kept failures visible and the matcher unchanged. All 524 tests passed with local Postgres.

### 2026-12-13 — Reader materials and development checks
- Verified four originals and both frozen comparison pages against the R2 pilot hashes. Built five separate archives locally. No sessions have taken place.
- Inspected the four consecutive pairs in the R5 development snapshot. Two Apple passages have identical text in both years but no link. Microsoft's FY2022–23 pair has 49 earlier and 39 later paragraphs in ambiguous groups. These are observations about the baseline, not accuracy estimates.

### 2026-12-13 — R5 retrieval pilot reviewed
- PRs #19 and #20 merged. The December 10 run at `52fcfa4` generated 12 packets from
  596 Item 1A paragraphs. The independent rerun reproduced every packet and the audit passed.
- Both methods retrieved the same evidence on all six single-year and all six multi-year
  questions. The sheet remains blank and the key sealed. [Results and limits](reviews/R5-pilot.md).
- Verification at `52fcfa4` passed all 480 tests with local Postgres, Ruff lint and formatting, and mypy.

### 2026-12-10 — R5 retrieval harness (overnight)
- FY2021 Apple and Microsoft filings parsed at parser v5. Item 1A extraction checks, all PASS with
  0 unexplained: AAPL 0000320193-21-000105 110/110 99.29%, -22-000108 113/113 99.28%,
  -23-000106 107/107 99.31%; MSFT 0001564590-21-039151 92/92 99.36%, 0001564590-22-026876
  92/92 99.37%, 0000950170-23-035122 82/82 99.37%.
- Design frozen before any real run (`docs/briefs/R5-design.md`): shared BM25 over the whole
  snapshot, company and fiscal-year filter, 800-word budget (skip, never truncate), history =
  top-3 seeds followed through `equal` / 1:1 `replaced` links between consecutive requested years.
- `fl r5` harness written by two Sonnet 5.5 sessions (High for retrieval, Medium for the
  scorer), merged and reviewed by the lead; 461 tests pass, ruff and mypy clean; synthetic
  end-to-end run reproduced (audit clean, same seed gives byte-identical output). The
  "R5 reviewer" session named in the lead notes did not exist; a fresh Opus 5.5 session did
  the independent review.
- Questions are agent-authored (Codex, at the author's request). No real packets yet.

### 2026-12-07 — parser v5: risk titles are paragraphs and headings
- A bold italic one-sentence title (at most 300 characters) is a paragraph under its category
  and the heading of the paragraphs after it. A first form (headings only) was sent back: it
  removed titles from comparison.
- Apple gains 6 and 7 short-title paragraphs; every v4 paragraph is unchanged; no change in
  Microsoft or Exxon. The three reworded or removed titles show as changes; the FX hint
  names the U.S.-dollar title.
- All four extraction checks pass with 0 unexplained. 342 tests pass, 0 skipped; ruff and
  mypy clean.

### 2026-12-03 — R2 agent-run technical pilot scored
- Protocol frozen first (`132412c`). Two fresh Sonnet 5.5 sessions (High requested, not
  applied by the app): a reference reader on the originals and a parser-free Item 1A copy
  (frozen `da5f114`), and a page reader on the r2-freeze pages (frozen `572b816`).
  Transcript audits show neither read outside its folder.
- Apple 8/8, Microsoft 12/12 recovered; 0 unsupported; 6 verified extras. Three reference
  sub-claims wrong or overstated (raw-diff errors: unchanged sentences read as added).
- Defect: `_HEADING_MAX_LEN = 120` makes 23/35 Apple FY2022 title lines body text; wrong
  source-section hints on the page. Microsoft run-in titles give coarse hints. Fix brief
  written; not dispatched. A sec.gov byte re-check was blocked (needs `.env`); stored originals used.

### 2026-11-18 — parser v4: repeated Item page headers
- Microsoft's bare "Item 1A" page header (14 per filing) made segmentation start Item 1A
  late while reporting `ok`. Fixed in `items.py` (running headers removed before gains,
  skipped as paragraphs); regression tests fail on the old code. Check script now finds the
  section start independently. All four R2 filings pass (lead re-ran): Apple 107/107,
  100/100; Microsoft 92/92, 82/82; 99.2–99.4% coverage; 0 unexplained. Microsoft Item 1A:
  41,678 → 69,870 and 23,738 → 68,253 chars. Apple, XOM and the fixtures are unchanged.

### 2026-11-18 — Apple extraction check passed
- `scripts/check_extraction.py` added (one filing at a time; never compares years). Apple
  FY2022: 107/107 paragraphs in order, 99.24% coverage. FY2023: 100/100, 99.27%; one
  48-character footer + sub-heading stretch, classified. 0 unexplained. Re-run by the lead.

### 2026-11-18 — pre-R2 corrections merged and frozen
- PR #15 merged: sign/unit-preserving key, §6.1 gaps, standalone counts and neutral
  unresolved groups. XOM FY2023 ¶16 now readable; ¶12 control keeps its inline marking.
  316 tests pass; CI green. Author reviewed a534e83 and kept the strict key (SPEC §16);
  four XOM punctuation-only edits now appear as changes. Tagged `r2-freeze`.
- Apple FY2022→2023 page generated at `data/r2/apple-1a.html`; not opened by anyone.

### 2026-11-17 — task 1.5 done
- Paragraphs, `norm_exact`/`norm_masked`, hashes and paragraph storage merged. 280 tests
  pass; CI green. Lead probes: number/date/year-only edits mask equal (10% → 35% customer,
  debt, headcount, reserves); word edits do not; `10-K`, `Item 7A`, `COVID-19`, `10b5-1`
  keep their digits. XOM FY2023 Item 1A: 39 paragraphs.
- Known limitations passed to brief 1.12: `Scope 1 and 2` is masked like any number; the
  scale word after `$(1.2)` is not absorbed. Brief expectation "< 5% short paragraphs"
  holds within Items 1, 1A, 7 but not whole-filing for Apple FY2023 (5.6%: "None.",
  signatures, captions); left as measured.

### 2026-11-17 — task 1.4 done
- Item segmentation, parse status and `fl parse --report` merged. The table-of-contents
  rule is tested and fails under the wrong gain definition. 174 tests pass; CI green.
- Apple FY2022/2023 parse `ok`. Exxon FY2022/2023 parse `partial` (`short:7`, `short:8`):
  Exxon's Items 7 and 8 point to a Financial Section after Item 16. Exxon Item 1A is
  correct (29,578 characters, ends at Item 1B), so R1 is unaffected. Recorded in SPEC §17;
  to be decided before Item 7 work (R4). `fl parse` has not yet run on real ingested data.
  Next: task 1.5.

### 2026-11-17 — task 1.3 done
- `extract_blocks` merged with four fixture 10-Ks (Apple and XOM, FY2022–2023). XOM FY2023
  Item 1A reads cleanly: one block per risk, group titles as headings, bullets kept.
- Review found that dash-only table cells (zeros) were dropped, shifting values into the
  wrong columns. Sent back; dashes now stay in place as `—`. 139 tests pass; CI green.
- Exxon FY2022–2023 have no combined "Items 1 and 2" heading: SPEC §16 and briefs 1.2–1.4
  corrected. In the fixtures the table of contents comes out as a table block (note added
  to brief 1.4). Next: task 1.4.

### 2026-11-17 — reader-first roadmap adopted
- R1 is ready for implementation. The R1–R5 brief records the evidence and decisions for each review.

### 2026-11-17 — task 1.2 done (code)
- Merged `fl ingest`, `fl universe check`, `fl universe draft-t1`, the filing manifest and
  zstd raw storage. Tested against mocked EDGAR only: a second run makes no download
  requests; amendments are `skipped`; a 404 becomes `failed` and is retried next run.
  100 tests pass; CI green. No real download has been made yet.
- Accepted, not fixed (small follow-ups): a company whose filing list fails after all
  retries stops the whole ingest (re-running resumes); `primary_document` from SEC is used
  unchecked as a file name. The FinanceBench raw-file URL in `edgar/cli.py` has not been
  fetched yet; `draft-t1` exercises it first.

### 2026-11-17 — task 1.1 done
- EDGAR client merged: shared 8 requests/second token bucket (retries included), backoff
  with jitter on 429/403/5xx/timeouts, `Retry-After` honoured, only `https` to
  `www.sec.gov`/`data.sec.gov`, the User-Agent is never logged or put in errors.
- Review found that 3xx responses were returned as success (a redirect page would have
  been stored as a filing). Sent back; now only 2xx is success and redirects are not
  followed, with tests for 301/302/304. 53 tests pass; CI green.

### 2026-11-15 — briefs complete
- `docs/briefs/` now has one brief for every task of slices 0 and 1 (0.1–0.4, 1.1–1.16)
  plus `README.md` (agent rules, module ownership, lead protocol).

### 2026-11-15 — task 0.4 done, slice 0 complete
- CI merged: guard, ruff, mypy, migration and pytest (32 passed, database tests not
  skipped) run on every pull request in about 30 seconds.

### 2026-11-15 — task 0.2 done
- Local Postgres (pgvector, port 5433), models and migration `0001` merged. Upgrade,
  downgrade and `alembic check` are clean; 7 database tests pass; migrating a non-local
  host is refused. The compose project is named `filinglens` so the container and volume
  do not depend on the checkout directory.

### 2026-11-15 — task 0.3 done
- Licensed-data guard merged: a planted `.parquet` makes it exit 1 (checked by hand and
  in tests). `.env.example` now uses port 5433. The pre-commit hook is in `.githooks/`
  but is **not installed** yet: the author runs `sh scripts/install_hooks.sh` once.

### 2026-11-15 — task 0.1 done
- Project skeleton merged: `uv run fl --help` works, 13 tests pass, ruff and mypy clean.
  `fl env` shows which settings are filled in without printing any value.

### 2026-11-15 (later)
- Branch `docs/briefs` (not merged): SPEC §16 has the verified facts and design decisions
  dated 2026-11-15; `docs/briefs/` has README (conventions, lead protocol) and briefs
  0.1, 0.2, 0.3, 0.4, 1.7, 1.8. **Briefs still to write:** 1.1–1.6, 1.9–1.16; the
  decisions they need are already in SPEC §16. No task has been dispatched; next is
  finish the briefs, merge this branch, then task 0.1.
- Found: a native Postgres listens on 5432, so Docker Postgres uses port 5433. The
  author must change the port in `FL_DATABASE_URL` in `.env` to 5433.

### 2026-11-15
- uv and Docker blockers cleared and verified. Docs committed to `main`.

### 2026-11-14
- Researched WRDS terms, citation wording and AI policy from public pages; recorded in
  SPEC §16.1. Found CRSP is also listed as available through CHASS at U of T.
- Added `docs/PRODUCT.md`, `docs/STATUS.md`, `CLAUDE.md`, `docs/MANAGER_PROMPT.md`,
  `holdings.sample.toml`; tidied `.env.example`.
- Environment naming settled: `FL_DATABASE_URL` local, `DATABASE_URL` Neon.

### 2026-11-13
- Original eight-component plan reviewed and pivoted to one alignment engine driving
  alerts, retrieval and research. `SPEC.md` written.
