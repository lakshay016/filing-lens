# R5 retrieval pilot — December 10, 2026

**Both methods selected the same passages for every question.** The December 13
review closed this run without scoring. The 24 judgment rows remain blank and the
A/B key stays sealed. No wins, losses, ties or sufficiency ratings were recorded.

| Questions | Identical selections | Why |
|---|---:|---|
| q01–q06, single year | 6/6 | With one year there are no links to follow. |
| q07, q09–q12, multiple years | 5/5 | Every linked passage was already among the three highest-ranked passages. |
| q08, multiple years | 1/1 | The third-ranked passage linked to the fourth. Neither fit after the first two selections. |

Both methods used the same BM25 ranking and an 800-word limit per side. The
history method followed exact and one-to-one replacement links from the top three
results, then filled remaining space from that ranking. It stopped at ambiguous
replacement groups. Final display order was the same for both methods.

The replay found no empty selections. Across the six multi-year questions,
ambiguous groups stopped eight attempts to follow a link across four questions.
Each direction from each seed counts separately. Only one distinct linked passage
outside the top three surfaced, and it exceeded the remaining budget.

## Scope and decision

At the author's request, Codex drafted the [12 questions](../briefs/R5-questions.md)
before retrieval. The pilot covered only Apple and Microsoft 10-K Item 1A for
FY2021–2023. All six parser v5 extraction checks passed with zero unexplained gaps.
The snapshot contained 596 paragraphs.

Only the six multi-year questions could distinguish the methods. Identical selections
leave open whether either method found enough evidence and whether readers would
benefit from seeing links between years. The packets displayed passages and citations
without a history view. No model generated answers.

Keep this run as a development baseline and return to the [R2 reader sessions](../briefs/reader-first.md#r2-observe-the-reading-task).
If retrieval work resumes after the digest review, freeze a new design and independent
multi-year questions on unseen companies before running either method. Use a new run
ID and leave this pilot unchanged.

## Verification record

The December 13 review checked the input hashes, recomputed both selections from
the snapshot using the [frozen design](../briefs/R5-design.md), compared passage
identifiers and reproduced all 12 saved packets. Because both sides were identical,
this check required no A/B key. The separate packet audit passed.

| Input or artifact | Identifier |
|---|---|
| Merged code | `52fcfa4` |
| Question file SHA-256 | `447ee40fc589f8a6fc1662d6ef62901c2b77314a54f4dddb7a8a17537397b8f9` |
| Snapshot SHA-256 | `df7822f6bf6cb39d575a9f599e88606d521f31a1eff515f6d1b10412a248f7a3` |
| Local packet directory | `data/r5/packets/r5-20261210T114136/` |

To check the local inputs and audit the original packets without scoring them, run

```sh
shasum -a 256 docs/briefs/R5-questions.md data/r5/corpus/df7822f6bf6c.jsonl
uv run python scripts/diagnose_r5.py --snapshot data/r5/corpus/df7822f6bf6c.jsonl
uv run fl r5 audit --run r5-20261210T114136
```
