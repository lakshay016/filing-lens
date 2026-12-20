# R3 restructuring candidates and labelling workload

Prepared for the author's choice of the six restructured gold pairs (SPEC §6.5, step 2 of
`eval/alignment/README.md`). **The author makes the final choice**; nothing here edits
`eval/alignment/sample.toml`, assigns a split or creates a gold file.

Integrity: no aligner output, TF-IDF, similarity score or alignment table was used. The
structure below was read from the stored original HTML (Items 1A and 7 of the 30
filings), and the counts in the workload section come from the `paragraph` table only.

## How the filings were read

A heading-only screen (`eval/alignment/restructuring-screen.md`, untracked) relied on the
parser's `heading_path`. That is where it went wrong: the parser loses headings that the
original marks only by font size or colour (AES) and shows a flat list of run-in risk
titles as one block. For this review each filing's HTML was decompressed and its Item 1A
and Item 7 text was outlined from the original formatting (bold, italic, underline, caps,
font size, colour), independent of `filinglens.parse`. Categories, section order and
section names were then compared by eye, old against new. The outlining script was a
throwaway and is not committed; the verdicts below are a manual reading, not a metric.

"Restructured" = sections merged, split, reordered or regrouped under new headings.
"Partly" = some of that, but order and sections largely kept. "Not" = renaming, casing,
trimming or added/removed paragraphs inside the same sections. "Sample FY" is the label in
`sample.toml` (the year the old filing was filed).

## Verdicts

| # | Company, sample FY | Old → new accession | Prior screen | Verdict | Evidence (original headings) |
|---|---|---|---|---|---|
| 1 | AES, 2023 | 0000874761-23-000010 → 0000874761-24-000011 | artefact | **Restructured (7)**, 1A unchanged | Item 7 SBU sections replaced: "US and Utilities SBU", "South America SBU", "MCAC SBU", "Eurasia SBU" become "Renewables SBU", "Utilities SBU", "Energy Infrastructure SBU", "New Energy Technologies SBU"; EBITDA subsection added under Non-GAAP Measures; two-year comparisons collapse to one. Item 1A has the same three categories in the same order (the parser simply found no headings). Its old filing is also the new filing of drawn pair AES 2022 (see below). |
| 2 | AES, 2019 | 0000874761-19-000012 → 0000874761-20-000012 | artefact | **Restructured (1A)**, 7 mostly kept | Old 1A order: "Risks Related to our Indebtedness and Financial Condition", "External Risks Associated with Revenue and Earnings Volatility", "Risks Associated with our Operations", "Risks associated with Governmental Regulation and Laws". New: Operations, Governmental Regulation, then Indebtedness; the "External Risks" category is gone and its titles are redistributed. Of 34 identical titles only 21 keep their relative order. Item 7 keeps its sections (adds "Decarbonization Initiatives", "Long-Term Receivables"). |
| 3 | PayPal, 2020 | 0001633917-20-000028 → 0001633917-21-000018 | likely restructured | **Restructured (1A)**, 7 partly | Old 1A: one block "Risk Factors That May Affect Our Business…" plus "Risks Related to Our Separation from eBay" and "Risks Related to Our Common Stock". New: four categories "CORONAVIRUS PANDEMIC RISKS", "CYBERSECURITY AND TECHNOLOGY RISKS", "LEGAL, REGULATORY AND COMPLIANCE RISKS", "BUSINESS AND OPERATIONS RISKS"; the eBay and stock sections are dissolved into them (18 of 44 titles identical, 8 in relative order). Item 7 adds "THE COMPANY", "COVID-19", "BREXIT" under "BUSINESS ENVIRONMENT"; the rest keeps its order. |
| 4 | NVIDIA, 2018 | 0001045810-17-000027 → 0001045810-18-000010 | unclear (partly real) | **Not** | Item 1A: one category ("Risks Related to Our Business, Industry and Partners") both years. Item 7 headings are in the same order both years (Overview, Critical Accounting Policies, Results of Operations, Liquidity…); the screen's "critical accounting moves to the front" is not in the originals. Only additions ("Commercial Paper", "Total Other Income (Expense)") and bold-only styling. |
| 5 | 3M, 2023 | 0000066740-23-000014 → 0000066740-24-000016 | unclear | **Partly (7)** | Item 1A keeps five categories (first renamed "…Global Economy and External Conditions"). Item 7: caps to title case ("OVERVIEW" to "Overview") and subsections consolidated: old "Net Sales", "Cost of Sales", "Selling, General and Administrative Expenses", "Goodwill Impairment Expense" etc. fold into "Operating Expenses"; Overview's "Financial condition", "Raw materials", "Managing currency risks" disappear (81 to 52 headings). Section order unchanged. |
| 6 | NVIDIA, 2015 | 0001045810-14-000030 → 0001045810-15-000036 | artefact / weak | **Not** | One 1A category both years; 38 to 21 risk titles (trimming). Item 7: "Our Company" + "Our Businesses" become "Our Company and Our Businesses", the FY14-vs-FY13 / FY13-vs-FY12 sub-headings drop; otherwise the same order. |
| 7 | Coca-Cola, 2020 | 0000021344-20-000006 → 0000021344-21-000008 | likely restructured (1A) | **Restructured (1A)** | Old 1A is a flat list of about 47 run-in titles. New groups them under seven headings: "RISKS RELATED TO OUR OPERATIONS", "…CONSUMER DEMAND FOR OUR PRODUCTS", "…THE COCA-COLA SYSTEM", "…REGULATORY AND LEGAL MATTERS", "…FINANCE, ACCOUNTING AND INVESTMENTS", "…INFORMATION TECHNOLOGY, DATA PRIVACY AND DIGITIZATION", "…ENVIRONMENTAL AND SOCIAL FACTORS"; of 35 identical titles only 18 keep their relative order. Item 7 nearly identical ("Our Platform for Sustained Performance" replaced by "Emerging Stronger from the COVID-19 Pandemic"). |
| 8 | Adobe, 2023 | 0000796343-23-000007 → 0000796343-24-000006 | unclear / weak | **Not** | Same five categories in 1A ("Risks Related to Our Ability to Grow Our Business" … "General Risk Factors"); titles trimmed 37 to 29. Item 7: "ACQUISITIONS" and "Business Combinations" removed, new debt subsections ("Term Loan Credit Agreement", "Commercial Paper Program"). Trimming, not regrouping. |
| 9 | Activision Blizzard (blank ticker, CIK 718877), 2020 | 0000718877-20-000003 → 0001628280-21-002828 | likely restructured (1A) | **Restructured (1A)**, 7 partly | Old 1A: flat list of about 45 run-in titles. New: "Business and Industry Risks", "Regulatory and Legal Risks", "Financial and Economic Risks" (19 of 28 identical titles in order). Item 7 "Management's Overview of Business Trends": "Interactive Entertainment Growth, Including Mobile Gaming" splits into "Interactive Entertainment Growth" and "Mobile Gaming and Free-to-Play Games", "Impacts of the Global COVID-19 Pandemic" and "Upcoming Content Release Highlights" added, "Outlook" and "Destiny Franchise" dropped. |
| 10 | Adobe, 2017 | 0000796343-17-000031 → 0000796343-18-000015 | unclear (reordering only) | **Partly (1A)** | Item 7 identical in structure (ACQUISITIONS, CRITICAL ACCOUNTING…, RESULTS OF OPERATIONS, LIQUIDITY…). Item 1A stays a flat list but is reshuffled and split: "Uncertainty about current and future economic conditions…" moves from 6th to 17th, "Increasing regulatory focus on privacy issues" from 15th to 9th, old security item becomes "Security breaches in data centers…" + "We rely on data centers…" + "Security vulnerabilities…". Only 14 of 29 titles identical. No section headings. |
| 11 | Johnson & Johnson, 2020 | 0000200406-20-000010 → 0000200406-21-000008 | artefact | **Restructured (1A)**, 7 partly | The screen was wrong: the old 1A really is 13 unheaded run-in titles. New groups them under "Risks Related to Our Business, Industry and Operations", "Risk Related to the Government Regulation and Legal Proceedings", "Risks Related to Our Intellectual Property", "Risk Related to Financial and Economic Market Conditions", "Other Risks". Item 7: "Contractual Obligations and Commitments" heading dropped, "Consumer Segment" renamed "Consumer Health Segment", segment narratives added under "Income Before Tax by Segment". |
| 12 | Johnson & Johnson, 2023 | 0000200406-23-000016 → 0000200406-24-000013 | unclear | **Not** | Same five risk categories both years (separation risks reworded). Item 7: "Pharmaceutical Segment" renamed "Innovative Medicine segment", "Consumer Health" sections removed with the divestiture, title case changes, a few small key-figure subsections added. Renaming and removal. |
| 13 | AMD, 2020 | 0000002488-20-000008 → 0001628280-21-001185 | likely restructured (1A) | **Restructured (1A)** | Confirmed that the old 1A has no category headings (flat list of 44 titles). New adds "Risk Factors Summary" and six categories: "Economic and Strategic Risks", "Operational and Technology Risks", "Legal and Regulatory Risks", "Xilinx Merger and Acquisition Risks", "Liquidity and Capital Resources Risks", "General Risks" (19 of 38 identical titles in order). Item 7 has the same sections ("Term Debt" subheadings dropped). |
| 14 | Kraft Heinz, 2018 | 0001637459-18-000015 → 0001637459-19-000049 | likely restructured (1A) | **Restructured (1A)** | Old 1A: flat list of about 32 titles. New: "Industry Risks", "Business Risks", "Financial Risks", "Regulatory Risks", "Registered Securities Risks" (10 of 14 identical titles in order). Item 7: same top-level order; "The 2015 Merger" replaced by "Restatement of Previously Issued Consolidated Financial Statements", "Impairment Losses" and "Supplemental Unaudited Quarterly Financial Information" added. |
| 15 | Corning, 2022 | 0001437749-22-003247 → 0001437749-23-003123 | likely restructured (7) | **Restructured (7)**, 1A unchanged | Item 7 old order: OVERVIEW, RESULTS OF OPERATIONS, CORE PERFORMANCE MEASURES, RESULTS OF OPERATIONS – CORE PERFORMANCE MEASURES (with "Reconciliation of Non-GAAP Measures"), REPORTABLE SEGMENTS, LIQUIDITY. New: "SEGMENT ANALYSIS" (replaces and moves ahead of the core-performance sections; "All Other" becomes "Hemlock and Emerging Growth Businesses"), "RECONCILIATION OF NON-GAAP MEASURES" promoted to its own section, Liquidity re-cut into "Sources of Liquidity" and "Uses of Cash", "Organization of Information" removed. Item 1A has identical headings. |

Where the prior screen was misled by parser headings: #1 and #2 (AES: headings marked only by
font size/colour, so the parse showed none), #11 (flat list read as a single heading,
yet the restructuring is real), #4 (its claimed Item 7 move is not in the originals).
Agreement on #3, #7, #9, #13, #14, #15.

### SEC URLs (old first, then new)

1. https://www.sec.gov/Archives/edgar/data/874761/000087476123000010/aes-20221231.htm ;
   https://www.sec.gov/Archives/edgar/data/874761/000087476124000011/aes-20231231.htm
2. https://www.sec.gov/Archives/edgar/data/874761/000087476119000012/a2018form10-k.htm ;
   https://www.sec.gov/Archives/edgar/data/874761/000087476120000012/a2019form10-k.htm
3. https://www.sec.gov/Archives/edgar/data/1633917/000163391720000028/pypl201910-k.htm ;
   https://www.sec.gov/Archives/edgar/data/1633917/000163391721000018/pypl-20201231.htm
4. https://www.sec.gov/Archives/edgar/data/1045810/000104581017000027/nvda-2017x10k.htm ;
   https://www.sec.gov/Archives/edgar/data/1045810/000104581018000010/nvda-2018x10k.htm
5. https://www.sec.gov/Archives/edgar/data/66740/000006674023000014/mmm-20221231.htm ;
   https://www.sec.gov/Archives/edgar/data/66740/000006674024000016/mmm-20231231.htm
6. https://www.sec.gov/Archives/edgar/data/1045810/000104581014000030/nvda-2014x10k.htm ;
   https://www.sec.gov/Archives/edgar/data/1045810/000104581015000036/nvda-2015x10k.htm
7. https://www.sec.gov/Archives/edgar/data/21344/000002134420000006/a2019123110-k.htm ;
   https://www.sec.gov/Archives/edgar/data/21344/000002134421000008/ko-20201231.htm
8. https://www.sec.gov/Archives/edgar/data/796343/000079634323000007/adbe-20221202.htm ;
   https://www.sec.gov/Archives/edgar/data/796343/000079634324000006/adbe-20231201.htm
9. https://www.sec.gov/Archives/edgar/data/718877/000071887720000003/atvi-12312019x10xk.htm ;
   https://www.sec.gov/Archives/edgar/data/718877/000162828021002828/atvi-20201231.htm
10. https://www.sec.gov/Archives/edgar/data/796343/000079634317000031/adbe10kfy16.htm ;
    https://www.sec.gov/Archives/edgar/data/796343/000079634318000015/adbe10kfy17.htm
11. https://www.sec.gov/Archives/edgar/data/200406/000020040620000010/form10-k20191229.htm ;
    https://www.sec.gov/Archives/edgar/data/200406/000020040621000008/jnj-20210103.htm
12. https://www.sec.gov/Archives/edgar/data/200406/000020040623000016/jnj-20230101.htm ;
    https://www.sec.gov/Archives/edgar/data/200406/000020040624000013/jnj-20231231.htm
13. https://www.sec.gov/Archives/edgar/data/2488/000000248820000008/amdform10-kfy2019.htm ;
    https://www.sec.gov/Archives/edgar/data/2488/000162828021001185/amd-20201226.htm
14. https://www.sec.gov/Archives/edgar/data/1637459/000163745918000015/form10-k2017.htm ;
    https://www.sec.gov/Archives/edgar/data/1637459/000163745919000049/form10-k2018.htm
15. https://www.sec.gov/Archives/edgar/data/24741/000143774922003247/glw20211231_10k.htm ;
    https://www.sec.gov/Archives/edgar/data/24741/000143774923003123/glw20221231_10k.htm

Periods (old, new): 1 FY2022, FY2023; 2 FY2018, FY2019; 3 FY2019, FY2020; 4 FY2017
(Jan 2017), FY2018; 5 FY2022, FY2023; 6 FY2014, FY2015; 7 FY2019, FY2020; 8 FY2022, FY2023;
9 FY2019, FY2020; 10 FY2016, FY2017; 11 FY2019, FY2020; 12 FY2022, FY2023; 13 FY2019,
FY2020; 14 FY2017, FY2018 (new filed June 2019); 15 FY2021, FY2022.

## Recommendation

Six suggested pairs (author decides):

| Pick | Pair | Why | Restructured Item |
|---|---|---|---|
| 1 | PayPal 2020 (#3) | Clearest regrouping, plus new subsections in 7 | 1A and 7 |
| 2 | Corning 2022 (#15) | Only clean moved/split/merged case in Item 7 (sections reordered and re-cut) | 7 |
| 3 | AES 2019 (#2) | Genuine reordering and a dissolved category in 1A (the old parse hides it); 2013-2019 era | 1A |
| 4 | Coca-Cola 2020 (#7) | Flat list into seven categories, heavy title reordering | 1A |
| 5 | Kraft Heinz 2018 (#14) | Flat list into five categories; one of two 2013-2019 picks | 1A |
| 6 | Activision Blizzard 2020 (#9) | Three categories in 1A, one split plus drops in 7; Services sector | 1A, partly 7 |

Alternatives: **JNJ 2020 (#11)** (1A regrouped, 7 partly; Manufacturing, pairs with the
drawn JNJ 2017 only), **AMD 2020 (#13)** (clean 1A regrouping, 7 unchanged),
**AES 2023 (#1)** (the second genuine Item 7 restructuring; but its old filing
0000874761-23-000010 is also the new filing of drawn pair AES 2022, so one filing would sit
in two pairs, possibly in different splits), and **Adobe 2017 (#10)** if an extra 2013-2019
pair is wanted (reordering only; partial).

Balance and limits:

- **Item 1A dominates.** Of 15 candidates only #1 and #15 restructure Item 7 on its own; #3, #9, #11 and #5 do so partly. Five of the six picks restructure Item 1A (Corning is the Item 7-only case), and four of those are a flat risk list regrouped under category headings. Reordering or splitting evidence comes from #15 (Item 7 re-cut and moved), #2 (1A order inverted, category dissolved) and #9 (one Item 7 subsection split). If the author wants a second Item 7 case, swap in #1 (mind the shared filing).
- **Era** (the sampler's label, from the new filing's fiscal year): AES 2019 and Kraft Heinz are 2013-2019, the other four are 2020-. The 24 drawn pairs are 12/12, so the 30 become 14/16. Only 5 of the 15 candidates are from the earlier era (AES 2019, NVDA x2, Adobe 2017, Kraft Heinz); NVDA x2 are not restructured and Adobe 2017 is partial.
- **Sector** (SIC division): Services (PayPal, Activision), Manufacturing (Corning, Coca-Cola, Kraft Heinz), Transportation & Utilities (AES). The drawn 24 are Manufacturing 7, Services 6, Retail 5, Transportation & Utilities 4, Finance 2, so Finance and Retail get no restructured pair; none of the 15 candidates is from those two divisions.
- **At most two pairs per company across the 30.** Already at two among the 24 drawn: AXP, LMT, NFLX, AWK, so none of those may be added. The six picks bring AES, PayPal, Activision, Kraft Heinz and Corning to exactly two (each has one drawn pair) and Coca-Cola to one. No pick shares a filing with a drawn pair. The alternatives JNJ and AMD are fine on both counts (JNJ would reach two, AMD one).
- `--assign-split` needs at least 2 restructured pairs in dev and 4 in test; six restructured pairs satisfy that, and the choice of six does not influence which land in dev.
- Restructured pairs are not cheap: the six picks leave 445 to 699 paragraphs to place per pair (median 587, below), against a median of 483 for the 24 drawn pairs.

## Labelling workload estimate

Counts use only the paragraph table and the tool's exact pre-fill rule (an `exact_hash`
occurring exactly once on each side). "Left old/new" are the paragraphs the author still
has to place; **Left to place** is old plus new for both Items. Reproduce:

```bash
FL_DATA_DIR=./data uv run python scripts/estimate_labelling_workload.py
```

(`scripts/estimate_labelling_workload.py` reads `eval/alignment/sample.toml` and the
`paragraph` table; it never touches the alignment tables or `filinglens.align`.)
Parser version of the stored paragraphs: 6. Cells read old / new / prefilled / left old / left new.

| Kind | Pair | Item 1A | Item 7 | Left to place |
|---|---|---|---|---|
| drawn | AXP FY2017 | 134 / 135 / 67 / 67 / 68 | 380 / 370 / 147 / 233 / 223 | 591 |
| drawn | AXP FY2022 | 138 / 137 / 64 / 74 / 73 | 355 / 391 / 145 / 210 / 246 | 603 |
| drawn | LMT FY2017 | 76 / 67 / 26 / 50 / 41 | 249 / 251 / 46 / 203 / 205 | 499 |
| drawn | BA FY2015 | 73 / 73 / 46 / 27 / 27 | 192 / 193 / 56 / 136 / 137 | 327 |
| drawn | JNJ FY2017 | 40 / 43 / 27 / 13 / 16 | 170 / 160 / 41 / 129 / 119 | 277 |
| drawn | LMT FY2021 | 112 / 108 / 18 / 94 / 90 | 224 / 197 / 39 / 185 / 158 | 527 |
| drawn | KHC FY2022 | 150 / 132 / 69 / 81 / 63 | 167 / 164 / 39 / 128 / 125 | 397 |
| drawn | NVDA FY2020 | 102 / 119 / 89 / 13 / 30 | 106 / 93 / 18 / 88 / 75 | 206 |
| drawn | BBY FY2018 | 158 / 165 / 98 / 60 / 67 | 245 / 237 / 64 / 181 / 173 | 481 |
| drawn | ULTA FY2015 | 126 / 129 / 91 / 35 / 38 | 101 / 106 / 43 / 58 / 63 | 194 |
| drawn | CVS FY2025 | 327 / 291 / 152 / 175 / 139 | 214 / 193 / 76 / 138 / 117 | 569 |
| drawn | WMT FY2025 | 105 / 116 / 36 / 69 / 80 | 116 / 113 / 25 / 91 / 88 | 328 |
| drawn | AMZN FY2025 | 125 / 124 / 92 / 33 / 32 | 90 / 83 / 26 / 64 / 57 | 186 |
| drawn | CIK 718877 FY2016 | 209 / 141 / 27 / 182 / 114 | 279 / 400 / 13 / 266 / 387 | 949 |
| drawn | MGM FY2018 | 132 / 132 / 88 / 44 / 44 | 192 / 154 / 38 / 154 / 116 | 358 |
| drawn | NFLX FY2018 | 113 / 114 / 69 / 44 / 45 | 96 / 88 / 19 / 77 / 69 | 235 |
| drawn | XYZ FY2020 | 220 / 271 / 110 / 110 / 161 | 119 / 153 / 29 / 90 / 124 | 485 |
| drawn | PYPL FY2024 | 121 / 116 / 51 / 70 / 65 | 164 / 156 / 55 / 109 / 101 | 345 |
| drawn | NFLX FY2024 | 133 / 128 / 80 / 53 / 48 | 70 / 70 / 16 / 54 / 54 | 209 |
| drawn | AWK FY2018 | 167 / 170 / 109 / 58 / 61 | 325 / 351 / 36 / 289 / 315 | 723 |
| drawn | AWK FY2015 | 137 / 146 / 63 / 74 / 83 | 306 / 290 / 29 / 277 / 261 | 695 |
| drawn | AES FY2022 | 208 / 218 / 167 / 41 / 51 | 374 / 380 / 107 / 267 / 273 | 632 |
| drawn | VZ FY2022 | 42 / 42 / 15 / 27 / 27 | 311 / 322 / 65 / 246 / 257 | 557 |
| drawn | GLW FY2015 | 86 / 87 / 67 / 19 / 20 | 445 / 448 / 153 / 292 / 295 | 626 |
| candidate | AES FY2023 | 218 / 216 / 171 / 47 / 45 | 380 / 303 / 60 / 320 / 243 | 655 |
| candidate | AES FY2019 | 240 / 242 / 173 / 67 / 69 | 339 / 370 / 73 / 266 / 297 | 699 |
| candidate | PYPL FY2020 | 317 / 115 / 19 / 298 / 96 | 142 / 158 / 16 / 126 / 142 | 662 |
| candidate | NVDA FY2018 | 132 / 103 / 42 / 90 / 61 | 107 / 107 / 13 / 94 / 94 | 339 |
| candidate | MMM FY2023 | 40 / 41 / 14 / 26 / 27 | 211 / 226 / 53 / 158 / 173 | 384 |
| candidate | NVDA FY2015 | 201 / 126 / 25 / 176 / 101 | 147 / 122 / 24 / 123 / 98 | 498 |
| candidate | KO FY2020 | 110 / 118 / 59 / 51 / 59 | 335 / 276 / 74 / 261 / 202 | 573 |
| candidate | ADBE FY2023 | 163 / 117 / 12 / 151 / 105 | 140 / 131 / 31 / 109 / 100 | 465 |
| candidate | CIK 718877 FY2020 | 135 / 93 / 47 / 88 / 46 | 288 / 240 / 49 / 239 / 191 | 564 |
| candidate | ADBE FY2017 | 153 / 150 / 56 / 97 / 94 | 197 / 189 / 58 / 139 / 131 | 461 |
| candidate | JNJ FY2020 | 47 / 63 / 23 / 24 / 40 | 141 / 206 / 22 / 119 / 184 | 367 |
| candidate | JNJ FY2023 | 81 / 66 / 33 / 48 / 33 | 187 / 178 / 36 / 151 / 142 | 374 |
| candidate | AMD FY2020 | 145 / 211 / 43 / 102 / 168 | 71 / 71 / 13 / 58 / 58 | 386 |
| candidate | KHC FY2018 | 95 / 132 / 37 / 58 / 95 | 227 / 239 / 9 / 218 / 230 | 601 |
| candidate | GLW FY2022 | 73 / 73 / 46 / 27 / 27 | 280 / 201 / 45 / 235 / 156 | 445 |

Summary (paragraphs to place per pair, 1A plus 7):

| Group | Pairs | Median | Range | 10 pairs, median-based | Cheapest ten | Dearest ten |
|---|---|---|---|---|---|---|
| Drawn | 24 | 483 | 186-949 | 4,830 | 2,665 | 6,472 |
| Candidates | 15 | 465 | 339-699 | 4,650 | 4,283 | 5,623 |
| All | 39 | 481 | 186-949 | 4,810 | 2,646 | 6,845 |
| Six suggested picks | 6 | 587 | 445-699 | n/a | n/a | n/a |

- **Expected dev workload: about 4,800 to 5,000 paragraphs to place** for 10 dev pairs
  (median-based, 4,810 over all 39; 5,038 if 8 drawn pairs at the drawn median of 483
  and 2 restructured pairs at the picks' median of 587). Plausible range for 10 pairs:
  2,650 (the ten cheapest) to 6,850 (the ten dearest); the real figure depends on which
  pairs `--assign-split` puts in dev.
- Item 7 is the bulk: median 293 paragraphs to place per pair against 127 for Item 1A
  (all 39 pairs). The tool pre-fills about 48% of an average Item 1A side but only
  about 23% of an Item 7 side.
- The pre-filled links still need a glance; the figures count only the paragraphs
  with no suggestion. A linked pair resolves two paragraphs with one decision, so the
  number of decisions is lower than the count of paragraphs to place.
- The brief's expectation was 30 to 60 minutes per pair at first; no time per paragraph
  has been measured, so no hours are claimed here.
- Outliers: CIK 718877 FY2016 (949, only 27 and 13 prefilled), AWK (695 to 723),
  AES 2019 and 2023, PayPal 2020 (the 1A rewrite leaves 298 old paragraphs unmatched
  by exact text).
