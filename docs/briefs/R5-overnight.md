# R5 overnight handoff

Hours are Toronto local time. Start from current main. PR #18 merged at 1be79bb and supplies parser v5. Read CLAUDE.md and the R5 section in reader-first.md. The author selected retrieval only, AAPL and MSFT FY2021–FY2023, 10–15 author-written questions, and merge after review and green CI.

## Window 1 · 1–6 a.m.

Assign implementation to Sonnet. Have the lead review the diff and rerun checks. Use the existing “R5 reviewer” Opus session for an independent review of scoring, blinding, and budget enforcement if available.

1. Ingest the two FY2021 original filings. Verify all six Item 1A extractions against their sources at parser v5 using the existing checker. Record accessions, parser version and failures. Use a single snapshot for both methods.
2. Implement a lexical search baseline filtered by company and the exact fiscal years in the question. For the history method use the same lexical scorer and seed retrieval, then follow paragraph links through the requested years. Record how links are made. A missing year, ambiguous replacement group or break in continuity must remain visible in the run diagnostics. Keep unsupported matches out of the evidence.
3. Pick and record one total passage-text budget per question before running either method (for example, 800 whitespace-delimited words). Count every displayed passage, including repeats and surrounding context. Give both methods identical citation metadata, formatting and final ordering rules. Capture selected IDs, years, words used and unused budget privately. Model calls are outside this experiment.
4. Write one blinded A/B pair per question, using a seeded per-question assignment balanced across the set. Store the key and method-specific traces separately from the packet given to the author. Strip method names, scores and debug metadata. Include company, fiscal year, accession and passage references on both sides. Report identical or empty packets honestly.
5. Build a scorer that takes author judgments as input. Before viewing results, set the rubric: sufficient evidence means the passages support the requested conclusion for all requested years; partial means relevant evidence is present but an essential fact or year is missing; otherwise insufficient. Record factual or wrong-year issues, a supporting passage ID, and ties. Summarize paired wins/ties/losses and sufficiency counts after the author finishes. Missing judgments stay unscored. Verify budget boundaries, fiscal-year exclusion, deterministic packet generation, blinding, ties and missing judgments on synthetic fixtures. Keep the pilot descriptive.
6. Open the implementation PR. Independently rerun repository checks and reproduce a synthetic end-to-end run. Merge when review issues are resolved and required CI passes. If Window 1 overruns, let the verified implementation determine when Window 2 begins.

## Window 2 · From 6 a.m.

Use the author's frozen questions from R5-questions.md (or their supplied equivalent). Record the input hash, code revision, corpus manifest, parameters and seed. Generate packets from the reviewed implementation. Keep the key out of the morning handoff. If the questions are missing, finish the harness, synthetic run and source checks, then report that real packet generation awaits author input. If a source check fails, report the accession and failure before scoring affected questions.

Morning handoff: PR and CI status, six filing checks, paths to the blind packets and blank scoring sheet, reproduction command, and any omissions. The author scores the packets before unblinding.
