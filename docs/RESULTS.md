# Results

Every number here is written by a command from a recorded run. Do not edit by hand.

<!-- BEGIN coverage -->
## Filing coverage

`t0_dev` · 5 companies · 2026-12-14 UTC · commit `3682747fff305189b1c680318f7a940e87b33259-dirty` · parser v5

| Fiscal year | Filings | Fetched | ok | partial | failed | % ok |
|---|---:|---:|---:|---:|---:|---:|
| 2018 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2019 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2020 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2021 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2022 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2023 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2024 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| 2025 | 5 | 5 | 3 | 2 | 0 | 60.0% |
| Total | 40 | 40 | 24 | 16 | 0 | 60.0% |
| Fiscal 2010 and later | 40 | 40 | 24 | 16 | 0 | 60.0% |

Percentages use all eligible originals in the manifest. The three parse columns count only fetched filings processed by the current parser.

### Why filings are not `ok`

Each filing counts once per reason and can have multiple reasons.

- `short:7` (16)
- `short:8` (16)

Excluded filings (counted, never guessed at) — 0.
<!-- END coverage -->

<!-- BEGIN coverage-t1_rag -->
## Filing coverage

`t1_rag` · 35 companies · 2026-12-20 UTC · commit `e29cc14ac46c5726b2675bf50919d74e871a4ad8-dirty` · parser v6

| Fiscal year | Filings | Fetched | ok | partial | failed | % ok |
|---|---:|---:|---:|---:|---:|---:|
| 2014 | 31 | 31 | 16 | 15 | 0 | 51.6% |
| 2015 | 34 | 34 | 18 | 16 | 0 | 52.9% |
| 2016 | 34 | 34 | 19 | 15 | 0 | 55.9% |
| 2017 | 34 | 34 | 21 | 13 | 0 | 61.8% |
| 2018 | 34 | 34 | 24 | 10 | 0 | 70.6% |
| 2019 | 35 | 35 | 26 | 9 | 0 | 74.3% |
| 2020 | 35 | 35 | 28 | 7 | 0 | 80.0% |
| 2021 | 35 | 35 | 28 | 7 | 0 | 80.0% |
| 2022 | 35 | 35 | 27 | 8 | 0 | 77.1% |
| 2023 | 34 | 34 | 28 | 6 | 0 | 82.4% |
| 2024 | 34 | 34 | 29 | 5 | 0 | 85.3% |
| 2025 | 34 | 34 | 29 | 5 | 0 | 85.3% |
| Total | 409 | 409 | 293 | 116 | 0 | 71.6% |
| Fiscal 2010 and later | 409 | 409 | 293 | 116 | 0 | 71.6% |

Percentages use all eligible originals in the manifest. The three parse columns count only fetched filings processed by the current parser.

### Why filings are not `ok`

Each filing counts once per reason and can have multiple reasons.

- `short:8` (114)
- `short:7` (30)
- `short:1A` (2)
- `missing:1` (1)
- `missing:1A` (1)
- `missing:7` (1)

Excluded filings (counted, never guessed at) — 7 — 10-K/A (7).
<!-- END coverage-t1_rag -->
