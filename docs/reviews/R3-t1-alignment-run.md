# `t1_rag` alignment run · December 20, 2026

Stored alignments for every consecutive pair of original 10-Ks in `t1_rag` (35 companies, FY2014–2025), produced with the merged task 1.8 aligner and the spec default thresholds. These are predictions, not accuracy: nothing here has been compared with human labels.

## Provenance

| Item | Value |
|---|---|
| Code | `main` at `6bbffa5` (task 1.8 merged) |
| `ALIGNER_VERSION` / `PARSER_VERSION` | 2 / 6 |
| Thresholds | τ 0.50, move 0.80, split gain 0.10, containment 0.80 (SPEC §6.3 defaults; not tuned) |
| IDF model | `data/models/idf_v1.npz` (not committed), version `v1:738c08627687`, SHA-256 `642b4fb6…d812a7` |
| IDF corpus | every paragraph (all Items, `front` and tables) of every parsed `t1_rag` filing: 396,143 paragraphs, 577,712 terms with df ≥ 2 |

Commands:

```sh
uv run fl align fit-idf --universe t1_rag
uv run fl align run --universe t1_rag
```

## Coverage and measurements

- Pairs: 374 of 374 consecutive pairs eligible (no period-gap, fetch or parse exclusions).
- Item 1A aligned in 370 pairs; Item 7 in 342. Not aligned: Item 7 short in the old filing 32, Item missing 4 (old 2, new 2). Across all Items, 283 Item rows were not aligned (short or missing on one side).
- Edges: 403,070 stored. Unchanged 124,000; modified 102,553; deleted 60,250; added 59,177; rollforward 38,039; moved 12,445 (4,975 cross-Item); split 3,378; merged 3,228. Banded gaps 0.
- Runtime: fit 84 s; alignment 269 s for 374 pairs (about 0.7 s per pair; up to about 2.5 s for JPMorgan).

## Checks

- Partition: in all 712 aligned Item 1A and 7 rows, each of the 126,672 old and 126,556 new paragraphs is in exactly one stored edge (Item edges plus cross-Item edges); 0 missing, 0 duplicated.
- Reproducibility: refitting the IDF gives the same version; re-aligning Apple's 11 pairs with `--force` reproduces the stored edges byte for byte (MD5 over all edge fields); a rerun without `--force` skips all 374 pairs in 1.3 s.
- Storage: one document row per pair, all rows on aligner version 2 and the IDF version above.

## Limits

Counts describe what the aligner produced. Accuracy, including whether moves, splits and merges are real, is measured only against the author's gold labels (task 1.10). Pairs in `eval/alignment/sample.toml` are prospective evaluation pairs: do not inspect their predictions while labelling or tuning.
