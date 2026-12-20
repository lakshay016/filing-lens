# R3 milestones · lead plan, December 19, 2026

Work in small milestones and check in with the author after each one. The lead (manager session) briefs, reviews every diff, reruns the checks and merges. Agents write the code. Parser v6 is on `main` (PR #21, `137ad0a`).

## M1 · Foundations (not started)

| Task | Agent | Notes |
|---|---|---|
| 1.6 `t1_rag` ingest, parse and coverage | Sonnet | `report.py`, `report_cli.py` and `fl report coverage` already exist from R3 dev. Refresh brief 1.6 so it only adds the universe, runs ingest/parse and writes the coverage section. Needs Docker and about 500 SEC requests at 8/s or fewer. |
| 1.7 aligner stages 1–2 | Opus, medium effort | Pure library with synthetic and property tests. `filinglens.align` does not exist yet; `filinglens.compare` is the SequenceMatcher baseline and stays unchanged. Before dispatch, check the brief against parser v6 (Items 1A and 7 both supported) and decide what corpus the IDF is fitted on until `t1_rag` is parsed. |
| CI: Dependabot and coverage report | Sonnet, low effort | Only `.github/` and `pyproject.toml`. Protecting `main` is a GitHub setting the author changes. |

**Universe draft needs a decision first.** `uv run fl universe draft-t1 --out data/t1_rag.draft.toml` (run December 19, local and ignored) matched 22 of 32 FinanceBench companies plus the 5 sample holdings. Open issues:

- Unresolved names: AES, AMD, Activision Blizzard, Amazon, Corning, Costco, Foot Locker, JPMorgan, MGM Resorts, Verizon. Most are name-normalisation misses. Activision Blizzard (acquired 2023) and Foot Locker may no longer be in SEC's ticker file; add them by CIK if kept.
- `XOM` resolved to "ExxonMobil Holdings Corp". The development filings use Exxon Mobil Corp, CIK 34088. List development companies by CIK.
- AAPL, MSFT, XOM, JPM and COST are development companies (`t0_dev`). They may stay in `t1_rag` for coverage but must be excluded from the held-out alignment sample (§6.5 sampling, brief 1.9).
- SPEC §6.5 strata include the 2006–2012 era, but `t1_rag` starts at fiscal 2014. Leave that era empty and record it in §16, unless the author widens the universe.

## M2 · Labelling ready

- 1.8 moves, split/merge and document measures (Opus, medium), after 1.7 is reviewed and merged.
- 1.9 sampler and labelling tool (Sonnet), after 1.6. The tool must pre-fill exact-hash matches only. Exclude development companies from the sample.

## M3 · Author labelling and the evaluation harness

- [author] Choose six restructured pairs from the candidates and label the 10 development pairs (Items 1A and 7).
- 1.10 metrics and baselines (Opus, medium). Afterwards, R3a MCP scaffolding on the shared engine (Sonnet).

## M4 · Freeze and score

Compare methods on development pairs, have the author approve the freeze, then run 1.11 once on held-out pairs.
