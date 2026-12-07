# R2 agent-run technical pilot — results

Scored 2026-12-03 by the lead (Opus 5.5) under the protocol frozen at `132412c`
([R2-pilot-protocol.md](R2-pilot-protocol.md)). **All judgments are agent judgments.** The
source-only list is an agent reference list, not human gold. Human reading time, usefulness
and investor demand are unmeasured. Model runtime is not reported.

## Setup as run

| | Reference reader (R) | Filing Lens reader (L) |
|---|---|---|
| Session | Fresh Claude Code session, Sonnet 5.5 (High was requested; the app applied the inherited effort) | Separate fresh session, same model and effort |
| Materials | Four stored originals + parser-free Item 1A text (`scripts/make_source_copies.py`) | `apple-1a.html`, `msft-1a.html` exactly as generated under `r2-freeze` / parser v4 |
| Output, SHA-256, freeze | [reference-list.md](R2-pilot/reference-list.md) `6cd5952b…`, committed `da5f114` before any page was opened | [lens-findings.md](R2-pilot/lens-findings.md) `ea751a3d…`, committed `572b816` before scoring |
| Isolation audit (exported transcripts) | Read only its folder and its own scratch directory | Same |

Material hashes are listed at the end. Limitations: both evaluators had the repository's
`CLAUDE.md` in their context automatically. It has no change counts or answers. R compared
the two years with `difflib`, so R is a diff-assisted reading and not an independent
expert reading. The stored originals came from SEC through the ingest. A fresh byte
comparison against sec.gov was not run because the permission system blocked reading `.env`.

## Scores

R's items were checked against the source text first. All 20 items are real changes.
Three sub-claims are wrong or overstated (see "Reference errors"), and no item is struck.

| Company | R items | Recovered by L | Partial | Missed | L unsupported claims | L valid extras |
|---|---:|---:|---:|---:|---:|---:|
| Apple | 8 | 8 | 0 | 0 | 0 | 2 |
| Microsoft | 12 | 12 | 0 | 0 | 0 | 4 |

- **Valid extras (verified):** Apple: "new technologies" added to the product-launch risk;
  Apple's own ESG report is no longer named. Microsoft: the 2004/2009 European Commission
  remedies text was removed. The stand-alone accessibility risk was folded into the
  regulatory paragraph. "Local and regional environmental regulations" were added to the
  datacenter risk. AI impersonation was added to the platform-abuse risk.
- **Importance disagreements (not errors):** Apple litigation "has from time to time
  required" (R saw it and left it out). Microsoft "We regularly are" → "We are regularly"
  under audit (L listed it and marked it meaningless).
- **Sub-details L did not mention:** Microsoft dropped the Teams/Skype telecom-regulation
  example (verified: present FY2022, absent FY2023). It is shown on the page inside a
  14×10 changed group that is not matched paragraph by paragraph. Cause: **grouping →
  navigation**. It is part of a recovered item and is not a miss.

## Reference errors (R wrong; L did not repeat them)

1. Apple trade risk: R says FY2023 *adds* "ceasing to offer third-party applications". The
   phrase is in both years. In FY2022 it sits in the paragraph that was later rewritten.
2. Microsoft competition law: R says the China royalty sentence is new. The sentence
   "exert downward pressure on royalties for our intellectual property" is identical in both years.
3. Microsoft IP: R says the source-code risk was removed. Only its title was folded. The
   paragraph ("If our source code leaks, we might lose future trade secret protection")
   remains in FY2023.

Errors 1 and 2 are a raw-diff failure: an unchanged sentence beside a rewrite was read as
added. The paragraph-aligned page did not produce these errors in this pilot.

## Worst verified problem: the page names the wrong section in the SEC filing

There is no item-level miss. The worst verified defect concerns source location, not
recall. On the Apple page, the FX paragraphs (old ¶97/¶99/¶100, new ¶90/¶92/¶93) say
"In the SEC original, under 'The Company expects its quarterly net sales and results of
operations to fluctuate.'" In the filing they sit under a different risk factor, "The Company's
financial performance is subject to risks associated with changes in the value of the U.S.
dollar…". L reported the misplaced heading and took section titles from elsewhere.

- **Cause: extraction (heading detection).** `parse/html.py` `_HEADING_MAX_LEN = 120`.
  This title is 137 characters, so it becomes body text and the following paragraphs
  inherit the previous title. All titles have the same markup (bold italic, 9 pt).
  Measured on the parser-free text: **23 of 35** bold title lines in Apple FY2022 Item 1A
  and **21 of 34** in FY2023 exceed 120 characters.
- **Microsoft, a related form.** Risk titles are run-in (`<b>Title.</b> body` in one
  `<p>`), so none become headings. The hint falls back to the sub-heading ("Business model
  competition"). This is coarse but not wrong, and the search phrase still finds the passage.
- Paragraph text is unaffected. The source check passed: 99.2–99.4% coverage, 0 unexplained.

## A case that worked

The Microsoft AI risk factor. R ranks it first: OpenAI is named, and harmful content and
competitive harm are added. L also ranks it first and cites the same passages ("including
our strategic partner, OpenAI", FY2023 only; verified). L also tied it to the new AI
competition paragraph, the GPU and land dependencies of the datacenters, and the generative
AI security text. R made the same links.

## Decision

The protocol rule applies. A reproducible correctness defect exists: the page states a
false "under X" location, which can be reproduced from the stored source. Its cause is
extraction. Next comes the smallest fix, with a regression case:
[R2-risk-title-headings](../briefs/R2-risk-title-headings.md) (parser v5). Tag `r2-freeze`,
the parser v4 pages and both frozen lists stay as the baseline.

Established: on two development pairs, an agent reading only the pages recovered every
item on a diff-assisted agent list. It made no unsupported claims and found six minor
additional changes. Not established: human time saved, usefulness to a human, whether the
pages beat ordinary search, and anything about held-out companies. With n = 2 companies and
a 20-item reference, no rates are reported.

After the fix, the next experiment is R5. It tests paragraph history against search with
a fiscal-year filter over the same corpus, the same questions and the same evidence budget.
The raw-diff errors above suggest one question type to include: "is this sentence new this
year?"

## Material hashes (SHA-256)

```
4c394db5f8fd5c432d70fcea1a8edcd68e3dfd877f077240220ea5b79dbdad1a  lens/apple-1a.html
4a58a8c5e049c9e6c9a3d8fc86515ad9674dd8cc25ddca39e955c5be72f7c46a  lens/msft-1a.html
ffc6ce49dffcfb12cb1cb572eb3662f862e23d7275a5a6084d7008edf29b6d59  reference/aapl-20220924-item1a.txt
c5d640b755b2636f3ba0b3350d28ab35224ab86768ce727115ff3bfad29903e6  reference/aapl-20220924.htm
ab1114bb9d3978a74dbb56a349965caa69caf4f9a8cd2e4c5da4d0f620f7309b  reference/aapl-20230930-item1a.txt
14bcb2b64d20885e183940f32116a6c143225543685ce9b288bf017a0a1b58b6  reference/aapl-20230930.htm
6667fe3bcf5398e25a45564263551055e8b748098d7633a3c07acd77375670fe  reference/msft-10k_20220630-item1a.txt
65015dc14c141de0d659dc6fad974b09f4dee342848905d0c3482dc5acf82a10  reference/msft-10k_20220630.htm
95cec4938980787e0999d69d00b37463c20a9ef590ae74a40810998e62e01e69  reference/msft-20230630-item1a.txt
bb15beb2778bfa101588d4c911ae00b511ab35cbc01a6e12ae2e89ff9573dc92  reference/msft-20230630.htm
```
