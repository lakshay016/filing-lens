# Labelling guide: `fl label align`

A practical companion to [`README.md`](README.md) (the six rules and the file format) and
[`tools/labeler/README.md`](../../tools/labeler/README.md). All example paragraphs below are
**invented** for illustration; none comes from a real filing or from any real pair.

## Before you start

- You decide every link. The tool pre-fills only exact matches (identical text that
  occurs once on each side). It never suggests a link from similarity, and you must not
  look at aligner output, alignment tables or `fl align` results while labelling.
- Do the **dev** pairs only. Pairs marked `split = "test"` stay closed until task 1.11.
- Start the tool, open the printed address (default `http://127.0.0.1:8765/`):

  ```bash
  uv run fl label align
  uv run fl eval alignment status      # progress, run it whenever you like
  ```

## Workflow for one Item

You label 1A and 7 of each pair separately (one file per pair and Item).

1. Pick the pair and Item in the header. Old filing on the left, new on the right.
2. Leave "show unchanged" off (key `u` toggles it). Exact matches are collapsed to one
   line. Skim them once: they are only a suggestion, and a wrong one is yours to unlink.
3. Work down the **left** column with `j` / `k` (next / previous unlinked paragraph).
   For each old paragraph decide: same paragraph in the new filing (link), split or
   merged (shift-click, below), or nothing plays that role (leave unlinked for now).
4. Use search (per column, plain text, Enter jumps to the next hit) to find a
   paragraph's counterpart. The search is substring only; there is no "closest match".
5. After the left column, look through the unlinked **new** paragraphs. A paragraph with
   no counterpart is `added`.
6. "Mark rest as deleted" (old side) and "Mark rest as added" (new side). Each shows the
   count and asks first; only press them after you have looked at what is left.
7. "Finish Item". It refuses while any paragraph is unassigned and lists the problems.
   Changes autosave a moment after each edit; reloading keeps your work.

The yellow words inside a linked pair are a display aid showing which words differ. They
never suggest a link and carry no meaning about whether the link is right.

## Keys and clicks

| Action | How |
|---|---|
| Link one old to one new | Click an old card, then a new card (the link is made on the second click) |
| Split (1 old, 2 new) | Click the old card, shift-click both new cards (they must be next to each other), press Enter or "Link selected" |
| Merge (2 old, 1 new) | Shift-click the two adjacent old cards, click the new card (or Enter) |
| Cancel a half-made selection | Escape |
| Select a link | Click its "edge N" badge or either linked card |
| Unlink | Select the edge, press Delete, or "Unlink edge" |
| Moved | Select a 1-to-1 edge, press `m` (or tick "moved") |
| Next / previous unlinked paragraph | `j` / `k` in the column you last clicked |
| Show or hide collapsed exact matches | `u` |
| Search | Type in the column's box, Enter for the next hit |
| Finish | "Finish Item" |

Split and merge are only accepted for two paragraphs with consecutive positions (`#41`
and `#42`), and at most two paragraphs can be selected on one side, so a three-way split
or merge has to be recorded as a link plus `added` / `deleted` paragraphs (note the case
in `NOTES.md`).

You never type a label. The server derives it from your links and the hashes:
`unchanged` (identical text), `rollforward` (only numbers or dates differ), `modified`
(anything else linked 1 to 1), `moved` (you ticked it), `split`, `merged`, `added`,
`deleted`. The timer counts active time only and stops after 60 seconds without input.

## The six rules with examples

### 1. Reworded, same point: link (becomes `modified`)

Old: "We depend on a limited number of suppliers for key components. A disruption at any
one of them could delay production."

New: "We rely on a small number of suppliers for certain key components, and a disruption at
any of them could delay our production schedule."

Same point, same place in the argument, reworded. Link them. Small edits, added clauses
and softened or strengthened wording are all `modified`.

### 1b. Rewritten from scratch, but it replaces the old one: link

Old: "Our results depend on seasonal demand. Most revenue arrives in the fourth quarter."

New: "Because customers concentrate purchases in the holiday period, quarterly results are
not a reliable guide to the full year, and the fourth quarter carries most of our annual
profit."

Few words survive, but a reader would say "this replaced that": same topic, same slot.
Link them. Test to apply: if the old one had been deleted and the new one added, would a
reader of both filings miss the connection? If yes, link.

Counter-example: the new paragraph is on the same broad topic (say, supply risk) but
makes a different point than any old paragraph. That is not a replacement; see rule 2.

### 2. Nothing plays that role: `added` or `deleted`

Old paragraph on a product line the company has since exited, with no counterpart in
the new filing: leave it unlinked, then "Mark rest as deleted". A new paragraph on, say, a
newly adopted accounting standard with no old paragraph in that role: leave it unlinked,
then "Mark rest as added". Do not force a weak link just to avoid an `added` or `deleted`.

### 3. Moved: tick "moved"

Old order of linked paragraphs: A, B, C, D. New order: A, C, D, B. Link B to B, then tick
"moved" on that edge: B jumped over C and D. Only the paragraph that jumped is `moved`; do
not tick A, C or D.

If two neighbouring paragraphs simply swapped places, either could be called the one that
moved. Pick one rule (for example "tick the one that moves earlier in the new filing"),
apply it every time, and write it in `NOTES.md`.

An exact-match pre-filled link can also be a move: if identical text now sits elsewhere
relative to its linked neighbours, tick "moved" on it. Moves cannot be ticked on a split,
a merge, an `added` or a `deleted` edge.

### 4. Split and merge (adjacent paragraphs only)

Split. Old #12: "The company is party to several lawsuits. Management does not expect a
material loss, and has accrued for the probable ones." New #13: "The company is party to
several lawsuits." New #14: "Management does not expect a material loss, and has accrued
for the probable ones." One old, two adjacent new: click #12, shift-click #13 and #14,
Enter.

Merge. The reverse: two adjacent old paragraphs joined into one new one: shift-click
the two old, click the new.

Not a split: one old paragraph whose halves ended up far apart in the new filing, or only
half of it survived. Link the old paragraph to the better-fitting new one and leave the
other new paragraph `added` (or the missing half `deleted` if it was a separate
paragraph). Note the case in `NOTES.md`.

### 5. Tables: link; changed numbers become `rollforward`

Old table: "Revenue | 2022: 410 | 2021: 372" (rows: Revenue, Cost, Margin).
New table: same rows, "2023: 455 | 2022: 410".

Same rows, new numbers: link them. The tool labels it `rollforward` when only numbers and
dates differ. If a row was added or a heading changed, it will be `modified`; it is still
the same table, so link.

A table that is replaced by a different table with different rows and a different
purpose is not the same paragraph (rule 2). A table converted into prose, or prose into
a table, is a judgement call: apply rule 1b (does the new one replace the old one?) and
write the decision in `NOTES.md`.

### 6. When unsure: `NOTES.md`

Create `eval/alignment/NOTES.md` the first time you meet a case you hesitate over, and
look there before the next hesitation. Decide the same way every time. Write a note when:

- you had to choose between two reasonable readings (for example, a replacement that
  keeps only the topic);
- the case will come up again (repeated boilerplate, a risk-factor heading that became a
  bullet list, a table turned into prose);
- you changed your mind part-way through (record which pairs the old rule covered).

Do not look at aligner output to settle a doubt. Example entry:

```
## Bulleted lists
A bulleted list split into one paragraph per bullet in the new filing, where the old filing
had a single paragraph: label as a merge only if exactly two adjacent paragraphs;
otherwise link the first bullet to the old paragraph and mark the rest `added`.
Applied from pair 3 onwards; pairs 1 and 2 re-checked.
```

## Repeated boilerplate

If the same sentence appears several times in a filing (a standard "forward-looking
statements" caution, or a repeated cross-reference), its hash is not unique, so the tool
does **not** pre-fill it. Link copies in document order: first copy to first copy, and
so on. If the old filing has three copies and the new one two, decide which copy was
dropped, link the rest in order, mark the dropped one `deleted`, and record the rule
in `NOTES.md` so later pairs follow it.

## Finishing a pair

- All paragraphs of both columns must be in some edge. "Finish Item" tells you what is left.
- Run `uv run fl eval alignment status` until every dev file is complete and valid.
- If a file is reported invalid after a parser change (hashes no longer match), the page
  turns saving off and shows why; the file has to be redone.
- Commit `eval/alignment/sample.toml` and `eval/alignment/gold/` when all dev files are done.
  Leave the test pairs unopened.
