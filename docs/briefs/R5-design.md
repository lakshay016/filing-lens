# R5 retrieval experiment — frozen design (lead decisions, 2026-12-10)

Fixed before either method ran on a real question. Governs the implementation of
`docs/briefs/R5-overnight.md`. Changing anything here after real packets exist requires a
new run id and a note in this file; never tune against real results or gold.

## Package and commands

- Code lives in `src/filinglens/r5/`. CLI sub-app `fl r5` registered in `src/filinglens/cli.py`.
- No new dependencies. No network. No model calls. Runtime is retrieval only.
- Generated files go under `data/r5/` (ignored by Git):
  - `data/r5/corpus/<snapshot_id>.jsonl` — the corpus snapshot;
  - `data/r5/packets/<run_id>/` — what the author sees (packets and blank scoring sheet);
  - `data/r5/private/<run_id>/` — seed, A/B key, method traces, run manifest. Never next to packets.

| Command | Does |
|---|---|
| `fl r5 snapshot --universe r5` | Reads Item 1A paragraphs of the universe's original 10-K filings from `FL_DATABASE_URL` (via `filinglens.compare.load.filings_for`) and writes one JSONL snapshot. Snapshot id = first 12 hex of SHA-256 of the file. |
| `fl r5 run --questions <md> --snapshot <jsonl> [--seed <int>] [--dry-run]` | Parses questions, runs both methods, writes packets, blank sheet and private files. Without `--seed` a seed is drawn from `secrets` and stored only privately. `--dry-run` parses and validates inputs and prints counts, writes nothing, retrieves nothing. |
| `fl r5 audit --run <run_id>` | Leak check of the packet folder (see Blinding). Exit 1 on any finding. |
| `fl r5 freeze --run <run_id>` | Records the SHA-256 of the completed scoring sheet in `data/r5/private/<run_id>/sheet.frozen`. |
| `fl r5 score --run <run_id>` | Refuses unless the sheet hash matches the freeze file. Joins the sheet with the key and prints the summary. |

## Corpus snapshot

One JSON object per paragraph: `cik`, `ticker`, `company`, `accession`, `fiscal_year`,
`seq` (stored paragraph seq), `n` (1-based position within Item 1A), `text`, `is_table`,
`exact_hash`. Sorted by `(cik, fiscal_year, seq)`. Ticker map is fixed in code:
`AAPL → 320193`, `MSFT → 789019`. Both methods read the same snapshot file; the run
manifest records its path, id and SHA-256.

## Questions

Parsed from the Markdown table in `docs/briefs/R5-questions.md`: columns ID, Company
(ticker), Fiscal years (comma-separated), Question. Text copied verbatim. The run manifest
records the file's SHA-256. A question whose company or year is not in the snapshot is
reported and held (no packet), never silently skipped.

## Lexical scorer (shared)

- Tokens: `filinglens.compare.diff.compare_key(text)`, then regex `[a-z0-9]+`, then drop a
  fixed English stopword list defined in code. No stemming.
- BM25 with `k1 = 1.2`, `b = 0.75`. Document frequencies and average length are computed
  once over the **whole snapshot** (all companies and years), so a paragraph's score does
  not depend on the filter.
- Candidate set: paragraphs of the question's company whose `fiscal_year` is in the
  question's years. Nothing outside that set can ever be selected by either method.
- Ranking: score descending, ties by `(fiscal_year, seq)` ascending. Zero-score paragraphs
  are never candidates.

## Methods

**Baseline.** Walk the ranking; select each paragraph that fits the remaining budget.

**History.** Seeds = the top `S = 3` paragraphs of the same ranking. For each seed in
rank order, build its chain across the requested years, then walk the chain in year
order and select each member that fits the remaining budget. After all seeds, fill the
remaining budget by walking the same baseline ranking. A paragraph is never selected twice.

Links are made only between consecutive requested years of the same company
(`y_i → y_{i+1}`), from `filinglens.compare.diff.diff_paragraphs` over the two years'
Item 1A paragraphs in order:

| Diff op | Link |
|---|---|
| `equal` | one-to-one link, status `equal` |
| `replaced` with exactly 1 old and 1 new | link, status `replaced_1to1` |
| `replaced` with more than one on either side | **no link**; diagnostic `ambiguous_group(old=k,new=m)` |
| `removed` (old side) / `added` (new side) | **no link**; diagnostic `break_removed` / `break_added` |
| a requested year absent from the snapshot | diagnostic `missing_year` |

A chain follows links backward and forward from the seed and stops at the first missing
link in each direction; the stop and its reason are recorded in the trace. Unlinked
paragraphs are never added as chain members (unsupported matches stay out of the evidence).
With a single requested year, chains are just the seeds, so the history packet equals the
baseline packet; this is expected and is reported, not hidden.

## Budget

- One total budget per question: **800 whitespace-delimited words** of passage text
  (`len(text.split())`), the same for both methods and every question.
- Only passage text is displayed and counted. Citation lines (company, fiscal year,
  accession, paragraph position) are metadata and are not counted. No heading path or
  surrounding context is displayed.
- A passage that does not fit the remaining budget is skipped (never truncated); the walk
  continues with the next one. Every displayed passage counts, including identical text in
  different years.
- The trace records words used and unused budget.

## Packet format (identical for both sides)

- Selected passages are displayed in final order `(fiscal_year, n)` ascending, regardless
  of the order they were selected in.
- Passage IDs are neutral and side-prefixed: `A1..An`, `B1..Bm`, numbered after final ordering.
- Each passage: `[A3] Apple Inc. · FY2022 · 10-K 0000320193-22-000108 · Item 1A ¶ 47`
  then the verbatim text.
- One Markdown file per question, `q01.md` … : question ID, company, fiscal years,
  question text, then `## Evidence A` and `## Evidence B`. An empty side prints
  `(no passages)`. Nothing else: no method names, scores, ranks, word counts, seeds or
  debug data. File names carry only the question ID.
- Blank scoring sheet `data/r5/packets/<run_id>/scoring_sheet.csv` with one row per
  question and side, columns:
  `question_id,side,sufficiency,supporting_passage_id,wrong_year,factual_issue,notes`.
  `sufficiency` ∈ {`sufficient`,`partial`,`insufficient`}; `wrong_year` ∈ {`y`,`n`}; others free text.
  A `README.md` in the packet folder states the rubric below and nothing about methods.

## A/B assignment

- Private seed (int). `random.Random(seed)` shuffles a list of six `baseline-is-A` and six
  `baseline-is-B` flags over the question IDs sorted ascending. For a set of N questions
  generally: `N//2` each way, the odd one decided by the same RNG. Deterministic given seed.
- Key (`key.json`): question ID → `{"A": method, "B": method}`. Stored only in
  `data/r5/private/<run_id>/` with the seed, both methods' traces (selected snapshot rows,
  scores, ranks, chains, diagnostics, words used, unused budget) and `manifest.json`
  (code revision, questions SHA-256, snapshot id and SHA-256, parameters, seed, run id, UTC time).
- Run id: `r5-<UTC yyyymmddThhmmss>`; contains nothing about methods.

## Blinding audit (`fl r5 audit`)

Fails if any file name or file content in the packet folder contains (case-insensitive)
`baseline`, `history`, `lexical`, `bm25`, `chain`, `seed`, `score` (except the literal
column/header text of the scoring sheet and README rubric, which are whitelisted exactly),
`trace`, `method`, or any key from the private folder; also fails if the two sides of a
packet differ in format beyond passage content and ID prefix.

*Amended 2026-12-10, before any real run (independent review).* Read literally, "any file
content" fails every real packet: Apple and Microsoft risk factors say "supply chain",
"history of" and "methods". The generic terms therefore fail only in structure (file names,
headers, citation lines, README, sheet) and are reported as notes inside verbatim passage
text and the author's question text. That exemption is earned: the audit locates the
snapshot and questions file through the private manifest, and fails unless every passage is
byte-identical to the snapshot paragraph its citation names, lies within the question's
company and years, and every question and fiscal-years line equals the questions file. The
budget is re-counted against the manifest's `budget_words`. `fl r5 freeze` validates the
sheet first and refuses blank or invalid cells unless `--allow-incomplete` is given;
`fl r5 check-sheet` lists them without freezing. Real runs are made without `--seed`, so
the seed exists only in the private manifest.

## Rubric (fixed before results)

- **sufficient**: the passages support the requested conclusion for all requested years;
- **partial**: relevant evidence is present but an essential fact or year is missing;
- **insufficient**: otherwise.
Also recorded per side: a supporting passage ID, wrong-year evidence (`y`/`n`), factual issue.

## Scorer

- Input: the frozen sheet and `key.json`. Ordinal sufficient > partial > insufficient.
- Per question with both sides judged: win/tie/loss for each method by ordinal; ties counted.
- Summary: paired wins/ties/losses, sufficiency counts per method, wrong-year counts per
  method, number of unscored questions. A side with a blank or invalid `sufficiency` is
  missing; its question is unscored and listed. Descriptive only: no significance tests.
- Tested only on synthetic sheets and keys. Never run on real judgments before the author
  freezes the sheet.
