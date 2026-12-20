# Alignment gold data (SPEC §6.5)

Hand-made alignments of Items 1A and 7 for 30 consecutive-year filing pairs: 10 `dev`
pairs (used to tune the aligner) and 20 `test` pairs (scored once, task 1.11).

```
eval/alignment/
  sample.toml     the pairs, the seed, the strata, the dev/test split
  NOTES.md        your decisions on unclear cases (create it when you need it)
  gold/           one file per pair and Item
```

## Steps

1. `uv run fl eval alignment sample --universe t1_rag --seed 20261115` shows the
   candidates, the strata and a heading-change score for every pair. Add `--write` to
   write `sample.toml`. Development companies (`t0_dev`) are excluded; repeat
   `--exclude-universe NAME` to exclude others.
2. `--write` draws 24 pairs and lists the 15 highest-scoring undrawn pairs under
   `[[restructuring_candidates]]`. Open each pair's two filings on EDGAR, pick 6 that are
   visibly restructured, move them into `[[pairs]]` with `restructured = true` and delete
   the candidates block. The tool does not decide this.
3. `uv run fl eval alignment sample --assign-split` marks 10 `dev` and 20 `test` pairs
   (at least 2 restructured in dev and 4 in test). It refuses to redo an existing split
   unless you pass `--force`.
4. `uv run fl label align`, do the **dev** pairs only (Items 1A and 7 of each).
5. `uv run fl eval alignment status` until every dev file is complete and valid. Commit
   `sample.toml` and `gold/`.
6. Do not open the test pairs yet.

A universe that has no filing in an era (for example `t1_rag` starts at fiscal 2014, so
`2006-2012` is empty) is reported by the sampler as empty strata; it is not an error.

## Labelling rules

1. Link two paragraphs when they are the *same paragraph*: the same point in the same
   place in the argument, even if reworded. If the topic is the same but the text was
   rewritten from scratch, it is still the same paragraph when a reader would say "this
   replaced that".
2. If nothing in the other filing plays that role, leave it `added` / `deleted`.
3. Tick "moved" when the paragraph sits in a different position relative to its linked
   neighbours (it jumped over at least one other linked paragraph).
4. Use two-on-one-side only when one paragraph was cut in two adjacent ones, or two
   adjacent ones were joined.
5. Tables are paragraphs too. A table whose numbers changed but whose rows are the same
   is linked (the tool will call it `rollforward`).
6. When unsure, write the case in `eval/alignment/NOTES.md` and decide the same way every
   time. Do not look at aligner output while labelling.

The tool pre-links only paragraphs whose exact text occurs once on each side. Check them
if you like; everything else is your decision.

## File format

One file per pair and Item:
`gold/{old_accession}__{new_accession}__{item}.jsonl`. Line 1 is a header, the rest are
edges.

```json
{"type": "header", "old_accession": "0000320193-22-000108", "new_accession": "0000320193-23-000106", "item": "1A", "parser_version": "6", "n_old": 113, "n_new": 107, "complete": true, "labelled_at": "2026-12-21T15:04:05Z", "seconds_spent": 5400}
{"type": "edge", "label": "modified", "old": [{"seq": 41, "hash": "<exact_hash>"}], "new": [{"seq": 43, "hash": "<exact_hash>"}], "prefilled": false}
```

- Paragraphs are identified by `seq` (position in the filing) plus `exact_hash`, never by
  database id. If the parser changes and a hash no longer matches, the evaluator fails
  and the file has to be redone.
- `label` is one of `unchanged`, `rollforward`, `modified`, `moved`, `split`, `merged`,
  `added`, `deleted` (SPEC §6.1). It is derived from the links and the hashes, never typed.
- `prefilled` is true for an edge that the tool pre-linked as an exact unique match.
- A complete file puts every paragraph in exactly one edge.

`uv run fl eval alignment status` lists, per pair and Item, whether the file exists, is
complete and valid, the edge counts by label and the time spent.
