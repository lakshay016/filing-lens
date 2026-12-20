# Item 1A paragraph link coverage

Development snapshot SHA-256 `df7822f6bf6cb39d575a9f599e88606d521f31a1eff515f6d1b10412a248f7a3`.

| Pair | Old / new | Equal | 1:1 replacements | Ambiguous groups | Ambiguous old / new | Standalone removed / added | Largest ambiguous group |
|---|---:|---:|---:|---:|---:|---:|---|
| AAPL FY2021 → FY2022 | 110 / 113 | 76 | 18 | 6 | 11 / 19 | 5 / 0 | ¶13 → ¶8-13 |
| AAPL FY2022 → FY2023 | 113 / 107 | 70 | 15 | 9 | 28 / 22 | 0 / 0 | ¶6-13 → ¶6-8 |
| MSFT FY2021 → FY2022 | 92 / 92 | 65 | 8 | 8 | 19 / 19 | 0 / 0 | ¶54-56 → ¶54-57 |
| MSFT FY2022 → FY2023 | 92 / 82 | 40 | 3 | 8 | 49 / 39 | 0 / 0 | ¶49-62 → ¶50-59 |

Each side totals equal links, 1:1 replacements, ambiguous paragraphs and standalone removals or additions. Counts describe coverage only.
Largest means most paragraphs across both sides, earliest on ties. Positions start at ¶1 within each year's Item 1A.

## Unlinked exact text

These passages have identical verbatim text, occur once per filing within Item 1A and lack links on both sides. A move would need independent confirmation.

| Pair | Old → new |
|---|---|
| AAPL FY2021 → FY2022 | ¶5 → ¶10, ¶8 → ¶13 |
| AAPL FY2022 → FY2023 | None |
| MSFT FY2021 → FY2022 | None |
| MSFT FY2022 → FY2023 | None |

## Development decision

Keep the existing comparison unchanged. On Microsoft FY2022–23, 49 of 92 earlier paragraphs and 39 of 82 later paragraphs sit in groups without individual links. The largest group contains 14 earlier and 10 later paragraphs. Its size alone cannot tell us which disclosures were rewritten, added or removed.

For the next development review, measure how often the two patterns above recur across a broader company set. Check unique identical text separately from reworded passages. Inspect the original sections before assigning any correspondence. Reserve new companies for held-out evaluation before tuning. Keep all these Apple and Microsoft filings in development.

These counts describe the parser v5 snapshot used for [R5](R5-pilot.md). The [R2 study](R2-sessions/README.md) uses its own frozen v4 pages. Neither matching accuracy nor reader benefit has been measured here.

Reproduce both tables from the project root with the local snapshot.

```sh
uv run python scripts/report_link_coverage.py --snapshot data/r5/corpus/df7822f6bf6c.jsonl
```
