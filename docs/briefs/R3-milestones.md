# R3 milestones · lead plan, December 19, 2026

Work in small milestones and check in with the author after each one. The lead (manager session) briefs, reviews every diff, reruns the checks and merges. Agents write the code. Parser v6 is on `main` (PR #21, `137ad0a`).

## M1 · Foundations (done)

| Task | Agent | Notes |
|---|---|---|
| 1.6 `t1_rag` ingest, parse and coverage | Sonnet | `report.py`, `report_cli.py` and `fl report coverage` already exist from R3 dev. Refresh brief 1.6 so it only adds the universe, runs ingest/parse and writes the coverage section. Needs Docker and about 500 SEC requests at 8/s or fewer. |
| 1.7 aligner stages 1–2 | Opus, medium effort | **Done**, `filinglens.align` (ALIGNER_VERSION 1). Pure library; no IDF has been fitted on real data. `filinglens.compare` stays the SequenceMatcher baseline. |
| CI: Dependabot and coverage report | Sonnet, low effort | **Done**, PR #22. CI reports 92% line coverage. Protecting `main` is a GitHub setting the author changes. |

**Universe draft needs a decision first.** `uv run fl universe draft-t1 --out data/t1_rag.draft.toml` (run December 19, local and ignored) matched 22 of 32 FinanceBench companies plus the 5 sample holdings. Open issues:

- Unresolved names: AES, AMD, Activision Blizzard, Amazon, Corning, Costco, Foot Locker, JPMorgan, MGM Resorts, Verizon. Most are name-normalisation misses. Activision Blizzard (acquired 2023) and Foot Locker may no longer be in SEC's ticker file; add them by CIK if kept.
- `XOM` resolved to "ExxonMobil Holdings Corp". The development filings use Exxon Mobil Corp, CIK 34088. List development companies by CIK.
- AAPL, MSFT, XOM, JPM and COST are development companies (`t0_dev`). They may stay in `t1_rag` for coverage but must be excluded from the held-out alignment sample (§6.5 sampling, brief 1.9).
- SPEC §6.5 strata include the 2006–2012 era, but `t1_rag` starts at fiscal 2014. Leave that era empty and record it in §16, unless the author widens the universe.

## M2 · Labelling ready (done December 20: 1.8 and 1.9 merged)

- 1.8 moves, split/merge and document measures (Opus, medium). Review points carried from 1.7: SPEC §16 row (c) removes Stage-1 move candidates from the gaps and emits them as `moved` (1.7 leaves them in the gaps); `validate_edges` is strict about keys belonging to the given lists and must be relaxed for cross-Item moves; the IDF fit corpus is undecided until `t1_rag` is parsed.
- 1.9 sampler and labelling tool (Sonnet), after 1.6. The tool must pre-fill exact-hash matches only. Exclude development companies from the sample.

## Follow-ups found in M2

- Parser: older JPM, XOM and COST filings (FY2014–2017) place the financial section under Item 15; the aligner reports thousands of cross-Item moves for those pairs. Items 1A and 7 of sampled pairs are unaffected (pairs need both Items `ok`).
- Parser: some filings lose Item 1A sub-headings (AES 2023 old filing), which inflates the heading-change score used to list restructuring candidates. Reading the originals showed AES 2019 and JNJ FY2020 are real restructurings, not artefacts ([review](../reviews/R3-restructuring-candidates.md)).
- Labeller CodeQL alerts: fixed in PR #34; 0 open alerts on `main`.

## M3 · Author labelling and the evaluation harness (engineering done December 20)

Done overnight: alignments stored for all `t1_rag` pairs (#30), 1.10 harness on synthetic data (#35), labelling prep (#29), R3a MCP server (#31) and container (#33), R3b scaffolding (#32). See the [overnight handoff](../reviews/R3-overnight-handoff.md). What remains in M3 is the author's.

- [author] Choose six restructured pairs from the candidates and label the 10 development pairs (Items 1A and 7).
- 1.10 metrics and baselines (Opus, medium). Afterwards, R3a MCP scaffolding on the shared engine (Sonnet).

## M4 · Freeze and score

Compare methods on development pairs, have the author approve the freeze, then run 1.11 once on held-out pairs.
