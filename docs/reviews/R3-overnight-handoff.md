# R3 overnight handoff · December 20, 2026

Lead (manager session) report for the overnight queue. Every number below comes from a recorded run, a CI log or a file in the repository.

## 1. Pull requests merged

| PR | Merge commit | What |
|---|---|---|
| #28 | `6bbffa5` | Aligner stages 3–4 (moves, split/merge), storage and `fl align` (task 1.8) |
| #29 | `ff700b3` | Labelling prep: restructuring evidence, workload estimate, labelling guide |
| #30 | `1ca3c63` | `t1_rag` alignment run record; company count corrected to 35 |
| #31 | `257473d` | Read-only MCP server, four tools (R3a) |
| #32 | `cf1b43b` | R3b benchmark scaffolding, synthetic only |
| #34 | `3430095` | Labeller: exception text kept out of responses (CodeQL) |
| #35 | `1f2acfe` | Alignment evaluation harness, ready for labels (1.10, engineering part) |
| #33 | `394bb75` | MCP server container image and CI smoke test |

## 2. Tasks completed and verified by the lead

For each: diff read, checks rerun locally, CI green, no new CodeQL alerts on the PR.

- **1.8** Line-by-line review; 11 real edges read by hand (t0_dev only); lead mutation (rollforward hosting a split) killed.
- **Alignments populated** (below). Partition and reproducibility checked by the lead in SQL.
- **1.10 engineering** Metric definitions and the pair-level bootstrap checked against the brief line by line; 14 implementer mutations killed. Synthetic data only. No gold, no tuning, no held-out scoring. **Task 1.10 is not complete**: the dev evaluation waits for labels.
- **R3a MCP server** Lead ran a real stdio client session against `fl mcp serve` (Apple, Microsoft FY2022→2023, t0_dev only) and opened one returned `sec_url` on sec.gov: the cited passage is there.
- **R3a container** Built and smoke-tested on GitHub (Container job on PR #33); image runs as `filinglens` (uid 10001); `docker image inspect` reports 151,624,718 bytes on CI (amd64). The local arm64 build reported 684 MB; the two figures come from different image stores and are not comparable.
- **Labelling prep** Lead checked the AES FY2019 verdict ("External Risks" category present in the old filing, absent in the new) in the stored originals.
- **R3b scaffolding** Lead mutation (unknown metrics counted as zero) failed 3 tests.
- **Labeller CodeQL fix** No `str(exc)` reaches a response.

## 3. Tests and CI

- `main` at `394bb75`: **984 passed** with the database (`FL_REQUIRE_DB=1`), ruff and mypy clean (77 source files).
- CI, CodeQL and the new Container job passed on every merged PR. No outstanding failures.
- CodeQL on `main` after #33: **0 open alerts** (the two labeller alerts closed with #34).

## 4. Alignments (predictions, not accuracy)

[Run record](R3-t1-alignment-run.md). IDF `v1:738c08627687` fitted on 396,143 `t1_rag` paragraphs in 84 s (refit gives the same version). 374 of 374 pairs aligned in 269 s; 403,070 edges; Item 1A aligned in 370 pairs, Item 7 in 342. Every Item 1A and 7 paragraph is in exactly one edge. Forced re-alignment of Apple reproduces the edges byte for byte. No prediction of a sampled (prospective evaluation) pair was inspected.

## 5. MCP tools

`search_filings`, `get_passage`, `compare_sections`, `get_paragraph_history`, all read-only (Postgres `READ ONLY` sessions, statement timeout, local database only, no SQL, path or URL inputs). Local verification: tool output equals stored edges for AAPL 1A (113), AAPL 7 (85), MSFT 1A (100), MSFT 7 (180); bad Items and altered refs return tool errors; HTTP mode binds 127.0.0.1 only. Served text is the parser's normalized text (straight quotes).

## 6. Remaining human labelling workload

From paragraph counts and unique exact-hash matches only ([estimate](R3-restructuring-candidates.md#labelling-workload-estimate)): about **4,800 paragraphs to place for 10 dev pairs** (range 2,650–6,850 depending on which pairs land in dev). Item 7 is most of it (median 293 per pair against 127 for Item 1A). No time per paragraph was measured.

## 7. Restructured pairs: suggested six (your decision)

Read from the original filings ([evidence and SEC links](R3-restructuring-candidates.md)): PayPal 2020 (1A, partly 7), Corning 2022 (7), AES 2019 (1A), Coca-Cola 2020 (1A), Kraft Heinz 2018 (1A), Activision Blizzard 2020 (1A, partly 7). Alternatives: Johnson & Johnson 2020, AMD 2020, AES 2023 (shares a filing with a drawn pair), Adobe 2017. Five of six restructure Item 1A; Corning is the only clean Item 7 case. `sample.toml` is unchanged and no split is assigned.

## 8. Decisions for you

1. Choose the six restructured pairs, then assign the split.
2. SPEC §8.7 mentions "uncertain matches": the MCP server returns each edge's stored `sim` and no flag. Decide whether a flag is wanted.
3. R3b thresholds, repeats and budgets: [proposal](R3b-threshold-proposal.md), every value awaiting approval. The proposed size (288 runs) is the main cost.
4. Container publishing stays off; the [plan](R3a-container-publishing.md) needs account settings only you can change.
5. Protect `main` in GitHub settings (still open).
6. Parser follow-up: older JPM, XOM and COST filings place the financial section under Item 15. Fixing it bumps `PARSER_VERSION`, re-parses, re-aligns and invalidates MCP refs; do it before labelling or not until after task 1.11.

## Labeller dry run (after the handoff)

The lead ran `fl label align` on a scratch sample holding one development pair (Apple FY2022→2023; gold written to a scratch folder, not `eval/alignment/gold/`). Pre-fill, a 1-to-1 link and autosave worked. Found and fixed: at a 1,024 px window the two columns grew to 9,228 px each, pushing the new filing off screen. Sample-file errors in the tool show their specific cause again (missing field, invalid TOML, unreadable file) without exception text.

## 9. Next steps

```sh
# 1. Edit eval/alignment/sample.toml: move your six picks into [[pairs]] with restructured = true,
#    delete the [[restructuring_candidates]] block. Then:
uv run fl eval alignment sample --assign-split
# 2. Label the dev pairs (guide: eval/alignment/LABELLING-GUIDE.md)
uv run fl label align
uv run fl eval alignment status
# 3. When every dev file is complete and valid:
uv run fl eval alignment run --split dev --method all --write
uv run fl eval alignment tune
```

Then M4: review dev errors, approve the freeze, run task 1.11 once. Not done tonight on purpose: real tuning, any held-out scoring, the `align-freeze-v1` tag, task 1.11, live assistant benchmarks.
