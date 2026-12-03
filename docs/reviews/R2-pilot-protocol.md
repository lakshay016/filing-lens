# R2 agent-run technical pilot — protocol

Written 2026-12-02 by the lead before anyone opened `data/r2/apple-1a.html` or
`data/r2/msft-1a.html`. Committed before either evaluator starts; this file's commit is the
protocol freeze. Changes after that go in a dated "Deviations" section at the end.

## Status of the evidence

All judgments in this pilot are made by language-model agents. The source-only list is an
**agent reference list**, not human gold. Human reading time, usefulness and investor demand
remain unmeasured. Model runtime is not reported as, or used as a proxy for, reading time.

## Question

Same wording for both evaluators, taken from the R2 session sheet:

> Read Item 1A for each company, FY2022 and FY2023. Which changed disclosures would you brief
> a colleague on, and where is the supporting language? A pair can have zero such changes.

Pairs: Apple FY2022→2023 (0000320193-22-000108 → 0000320193-23-000106) and Microsoft
FY2022→2023 (0001564590-22-026876 → 0000950170-23-035122).

## Evaluators

| | Reference reader (R) | Filing Lens reader (L) |
|---|---|---|
| Materials | The four original filings as stored (byte-checked against SEC) and parser-free text copies of each Item 1A | The two frozen comparison pages only |
| Not given | Comparison pages, reports, change counts, this conversation | Reference list, original filings, reports, this conversation |
| Session | Fresh session, latest Sonnet | Separate fresh session, latest Sonnet |
| Freeze | Output hashed (SHA-256) and committed before the pages are opened by anyone | Output hashed and committed before scoring |

Each finding records: ID, company, one-sentence description, kind (added / removed /
modified / moved), earlier location and searchable excerpt (or "none" with the section
checked), later location and excerpt (likewise), and a short rationale.

Isolation: each evaluator works only inside its own folder under `data/r2/pilot/` and is told
not to read anything else. After each run the lead searches the session transcript for any
access to the other folder, `data/r2/*.html`, `docs/`, `SPEC.md`, `TODO.md` or git history.
If an evaluator saw forbidden material, or the sessions could not be isolated, the pilot is
labelled **exploratory** and the leak is reported.

## Scoring (lead, after both freezes)

1. **Check R first.** Every R finding is checked against the source text. A finding that is
   factually wrong (the claimed change is not in the filings) is struck from the denominator
   and reported as a reference error.
2. **Recovered.** An L finding recovers an R finding when both describe the same substantive
   change (same risk topic, same direction) and L's cited text is the same passage(s) in the
   filings. Same topic but wrong direction or wrong passage is **partial** and counts as
   missed; partials are listed.
3. **Missed.** R findings with no matching L finding.
4. **Unsupported claim.** An L finding whose stated change is not borne out by the original
   filings. This is a factual error.
5. **Valid extra discovery.** An L finding not in R that the original filings support. Listed
   with the lead's note on whether R plausibly should have included it.
6. **Importance vs fact.** A finding that one reader judged worth briefing and the other saw
   but omitted is an importance disagreement, kept separate from factual errors.

Per company: R count, recovered, partial, missed, unsupported, valid extras. No percentages
below a denominator of 5; counts only.

**Cause of each miss and unsupported claim**, decided by the lead from the page and the source:

- **extraction**: the passage is absent, truncated or garbled on the page;
- **grouping**: the passage is present but paired, split or merged so the change is hidden
  or misrepresented;
- **navigation**: the change is shown correctly but the reader did not surface it;
- **interpretation**: the reader saw the passage and described it wrongly (or, for a miss,
  judged it unimportant — then it is also an importance disagreement).

**Source verification by the lead:** the most consequential miss, at least one recovered
finding, and every unsupported claim are checked against the original filing text, with
SEC links and excerpts of at most 15 words.

## Decision rule

- A **reproducible correctness defect** (extraction or grouping cause, reproducible from the
  stored source) → assign the smallest fix with a regression case; keep tag `r2-freeze`
  and these frozen outputs as the baseline.
- **No such defect** (misses are navigation, interpretation or importance only) → propose
  the smallest retrieval experiment testing whether paragraph history adds value over
  ordinary search with a fiscal-year filter: same corpus, same questions, same evidence
  budget for both methods.
- Two companies and agent readers cannot establish human usefulness. If the result does not
  separate these cases, say what it established and what remains unknown.

Out of scope: broader RAG stack, hosted chat, MCP, classifier training, CRSP backtest.
