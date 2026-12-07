# Brief: long risk-factor titles as headings (parser v5)

Model: latest Sonnet at High effort (parser bug). One writer. Branch `r2/risk-title-headings`.

## Problem

`src/filinglens/parse/html.py` classifies a block as text when it exceeds
`_HEADING_MAX_LEN = 120` characters. Apple's risk-factor titles are standalone blocks with
the same markup throughout: every span bold (`font-weight:700`), italic, 9 pt. Most are
longer than 120 characters (23 of 35 bold lines in FY2022 Item 1A). Each long title becomes
a paragraph, and the paragraphs after it inherit the previous short title as their heading
path. The comparison page then writes a false source hint. Example: Apple FY2023 paragraphs
on foreign exchange ("The Company's primary exposure to movements in foreign exchange
rates…") are labelled under "The Company expects its quarterly net sales and results of
operations to fluctuate." In the filing they belong under "The Company's financial
performance is subject to risks associated with changes in the value of the U.S. dollar
relative to local currencies." See `docs/reviews/R2-pilot.md`.

## Read first

`CLAUDE.md`, SPEC §5.3–5.5, `src/filinglens/parse/html.py` (`_classify`, `_Walker`),
`src/filinglens/parse/paragraphs.py`, `docs/reviews/R2-pairs.md` (parser v4 section).

## Change

1. A block whose text is entirely bold may be a heading up to a larger limit (choose and
   justify it, at most 300 characters). It must also be a single sentence or shorter.
   Non-bold blocks keep the 120 limit. Do not use italics alone as a heading signal.
2. Heading levels: Apple's category headers ("Financial Risks", bold, not italic) must
   stay ancestors of the titles beneath them. The expected path is `Financial Risks / <title>`.
   If the current level scheme cannot express this, make the smallest change that can,
   and explain it.
3. `PARSER_VERSION = "5"`.

Out of scope: Microsoft's run-in titles (a bold lead sentence inside a body `<p>`). Record
them as a known limitation. Do not change anything under `src/filinglens/compare/`.

## Acceptance checks

- A new unit test with synthetic HTML: a bold title of 137 characters, followed by body
  paragraphs, then the next short bold title. It passes only with the fix, and fails on the
  current code (show the failing run).
- A non-bold 137-character sentence stays text (test).
- Apple fixtures, `tests/snapshots/`: update the snapshots. In the pull-request note,
  report how many paragraphs left the list (titles that became headings). Confirm that
  every remaining paragraph's `exact_hash` and text are unchanged. Report heading-path
  changes as counts and three examples.
- Re-parse `r2_dev`, `r2_msft` and `demo` locally (`fl parse --force`). Rerun
  `scripts/check_extraction.py --item 1A` for the four R2 accessions. All must pass, with
  0 unexplained stretches.
- Exxon and Microsoft: report any paragraph or heading-path change. None is expected.
- Write the regenerated pages to `data/r2/v5/` and never overwrite `data/r2/*.html` (the
  frozen baseline). Report `fl compare` counts before and after for Apple and Microsoft.
  For the Apple FY2023 FX paragraph, show that the page's "In the SEC original, under …"
  hint names the U.S.-dollar title.
- `uv run pytest`, ruff and mypy are clean.

## Stop and report

Stop with the pull request open, without merging. Report the diff summary, the test
output, and the before/after tables. Return earlier if the larger limit turns body
paragraphs of any R2 or Exxon filing into headings. That would show bold body text the
rule did not anticipate.
