# R3 extraction and matching baseline · December 19, 2026

**All 70 annual comparisons passed the source checks for both years.** This covers 35 Risk Factors pairs (Item 1A) and 35 Management’s Discussion and Analysis pairs (Item 7) from the same five development companies and FY2018–2025 accessions used for [v5](../R3-dev/README.md). No company was held out within this run. No matching or retrieval rules changed.

| Measure | v5 | v6 |
|---|---:|---:|
| Filings marked OK | 24/40 | 40/40 |
| Item 1A sections passing source checks | 38/40 | 40/40 |
| Item 7 sections passing source checks | 0/40 | 40/40 |
| Item 1A pairs passing both years | 33/35 | 35/35 |
| Item 7 pairs passing both years | 0/35 | 35/35 |

The [filing report](coverage.md) and [counts](../../../eval/runs/coverage_t0_dev_v6.json) use code revision `0f9670d`. Its dirty suffix reflects reports and local files outside the committed parser and checker. The [section audit](extraction.md) located all 7,129 Item 1A paragraphs and all 14,781 Item 7 paragraphs, including 1,059 tables. Comparisons count interior years twice when they appear on both sides of different pairs.

## What changed

- The parser retained standalone years, financial symbols and a displaced Microsoft risk statement in each year. The checker distinguishes repeated navigation text from headings and protects numbered footnotes and source labels. Removing each of seven repeated notes in turn from Exxon's FY2023 Item 7 caused the check to fail.
- The checker matches each table in order against its source span, accounting for captions already consumed in prose. The parser retains split accounting parentheses, percentage suffixes and currency on dash values.
- Sixteen Exxon Mobil and JPMorgan Chase filings reference separately printed financial sections. The parser preserves the pointers and assigns supported continuations to Items 7 and 8 using contents, headings and page or note references. The independent Item 7 check uses raw lines to locate the cited body. Item 8 received structural checks only.

## Matching counts and exclusions

The [parser-only](parser-only.md) and [source-checked](checked.md) tables agree on every v6 pair. No pair was excluded. Each year's total equals equal links plus one-to-one replacements plus ambiguous paragraphs plus standalone removals or additions. Unique verbatim matches lacking a link are already included in the unmatched counts.

| Source-checked set | Ambiguous groups | Ambiguous earlier / later paragraphs | Standalone removed / added | Unlinked exact texts |
|---|---:|---:|---:|---:|
| Item 1A, v5, 33 pairs | 574 | 2,581 / 2,762 | 145 / 84 | 61 |
| Item 1A, v6, same 33 pairs | 575 | 2,582 / 2,763 | 145 / 84 | 61 |
| Item 1A, v6, all 35 pairs | 594 | 2,671 / 2,849 | 145 / 84 | 61 |
| Item 7, v6, all 35 pairs | 1,126 | 8,403 / 8,310 | 125 / 137 | 18 |

The two newly eligible FY2024–25 Risk Factors pairs (Microsoft and Exxon Mobil) account for 19 additional ambiguous groups. Only Microsoft changed within the 35 parser-only Risk Factors pairs. For Item 7, v5 had no source-checked comparison. All 21 previously eligible parser-only pairs retained the same counts. The 14 additional JPMorgan and Exxon Mobil pairs contributed 962 groups, 6,862 / 6,870 ambiguous paragraphs, 113 / 122 standalone removals and additions, and 17 unlinked exact texts.

## Verification and limits

The 40 filings were reparsed from stored originals with local Postgres. All 556 tests passed with database checks required. Ruff lint and format, mypy and the licensed-data guard passed. A repeat audit and rerun of both comparison reports reproduced the saved files byte for byte. The v5 reports and frozen R2 and R5 artifacts were preserved.

Source checks verify the stored file hash, section boundaries, paragraph order and unexplained stretches over 40 normalized characters. Short omissions and other repeated text can evade detection. The two supported appendix layouts do not establish coverage on unseen companies. Independent human labels are still needed to measure matching accuracy. Keep this cohort in development and select held-out companies before tuning.

## Reproduce locally

Use the configured local development database with the same original filings. A forced reparse replaces stored paragraphs and invalidates their alignments. Back up any work first. The recorded run started with zero stored alignments.

```sh
uv run fl parse --universe t0_dev --force
uv run fl report coverage --universe t0_dev
uv run python scripts/dev_extraction_checks.py > data/v6-checks.md
uv run python scripts/dev_baseline.py --universe t0_dev
uv run python scripts/dev_baseline.py --universe t0_dev --checks data/v6-checks.md
FL_REQUIRE_DB=1 uv run pytest -q
```

The coverage command includes the current date and revision. Compare its counts with the saved JSON. Omit `--write` to preserve the original v5 report.
