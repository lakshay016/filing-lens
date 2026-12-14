# Development coverage and matching baseline

December 13, 2026 · Toronto · parser v5 · [frozen development cohort](../../../config/universes/t0_dev.toml)

**Use the 33 source-checked Risk Factors pairs for development. Hold Item 7 until extraction can be verified.** The initial parser status alone would have admitted 21 Item 7 pairs.

Apple, Microsoft and Exxon Mobil were already development companies. JPMorgan Chase and Costco add banking and retail. The cohort includes every original 10-K from FY2018 through FY2025, the last complete calendar year. No other company was used in this run. Keep all five out of held-out evaluation. This small development cohort cannot establish performance on the wider universe.

## Results

All 40 expected originals were present. The first ingest downloaded 31 documents (225.8 MB), reused nine and failed on zero in 17.7 seconds. Parsing the 31 new documents took 15.8 seconds. A second ingest downloaded zero and skipped 40. The [manifest report](../../RESULTS.md) reproduced exactly. Its dirty suffix reflects unrelated local files outside the committed reporting code.

| Section | Passed source checks | Parser-eligible pairs | Both years passed |
|---|---:|---:|---:|
| Risk Factors (1A) | 38/40 | 35/35 | 33/35 |
| Management's Discussion and Analysis (7) | 0/40 | 21/35 | 0/35 |

The [source audit](extraction.md) checks the stored file hash, body heading, order of stored paragraphs and unexplained gaps over 40 normalized characters. A pass does not guarantee that shorter omissions, changed numbers or every heading were detected. See the [parser-only counts](parser-only.md) and [source-checked counts and exclusions](checked.md).

Across 33 checked pairs, 3,023 paragraphs matched by comparison key and 339 were one-to-one replacements. The 574 ambiguous groups contained 2,581 earlier and 2,762 later paragraphs. Another 145 earlier and 84 later paragraphs were standalone removals or additions. These totals reconcile to 6,088 earlier and 6,208 later paragraph occurrences. Interior years contribute to two comparisons. The 61 unlinked unique exact-text pairs are a subset of the unmatched counts and need review before being labelled moves. No human alignment or timing data was collected.

## Failure review and next work

1. **Reconcile table captions first.** Apple, Microsoft and Costco passed filing-level parsing in all 24 cases. All 107 stored Item 7 paragraphs the checker could not locate were tables. In a separate diagnostic, the first line of 98 of these tables exactly matched the end of the preceding stored paragraph (Apple 56, Microsoft 31, Costco 11). The other nine were Apple tables. The parser attaches captions to tables and the checker searches forward after consuming the preceding paragraph. Test that interaction on synthetic examples before changing extraction. Verify every cell in order, retain signs and units, reject genuinely missing content, and investigate remaining heading gaps separately. A failed check alone does not prove lost data.
2. **Handle references to other sections.** All 16 partial filings were Exxon Mobil or JPMorgan Chase. Each reported both `short:7` and `short:8`. The Item 7 text refers to a financial section or to other pages. For examples see FY2025 accessions `0000034088-26-000045` and `0001628280-26-008131`. Verify target boundaries in the originals before mapping them. Keep unresolved references excluded.
3. **Review two Risk Factors boundaries.** All stored paragraphs were found for both exceptions. Exxon's FY2025 six gaps contain repeated navigation text. Microsoft's FY2025 gap (`0000950170-25-100235`) includes a risk title after a running header. Verify title preservation separately from page furniture. Keep both FY2024–25 pairs excluded pending regression tests.
4. **Then revisit matching.** Preserve these baseline results and rerun checks after fixes. Select independent held-out companies before tuning. The wider t1_rag run, labelled accuracy evaluation and reader study remain pending.

## Reproduction

Use the local development database and configured SEC contact. Regenerate checks from the same database before using them. The checks file records accessions and counts, not a digest of every stored paragraph.

```sh
uv run fl universe check t0_dev
uv run fl ingest --universe t0_dev
uv run fl parse --universe t0_dev
uv run fl ingest --universe t0_dev
uv run fl report coverage --universe t0_dev
uv run python scripts/dev_extraction_checks.py > data/t0-checks.md
# Exit 1 records failed checks. Inspect the full table before proceeding. Exit 2 is a setup error.
uv run python scripts/dev_baseline.py --universe t0_dev
uv run python scripts/dev_baseline.py --universe t0_dev --checks data/t0-checks.md
```

To repeat the caption diagnostic, for each of the 24 fully parsed filings order Item 7 paragraphs by sequence, then select the sequence IDs in `check_extraction.analyse(...).recon.not_found`. Count a repeated caption when the table has a newline and the previous paragraph ends with the entire first line before that newline. This check does not modify stored text or pass criteria.
