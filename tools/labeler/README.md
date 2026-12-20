# Alignment labelling tool

A local page for hand-aligning the paragraphs of one Item in two consecutive 10-Ks
(SPEC §6.5, task 1.9). It runs on `127.0.0.1` only, has no login, and loads no script,
font or image from anywhere else, so it works offline.

## The rule

The tool pre-fills **exact-hash matches only**: a link is suggested when a paragraph's
`exact_hash` occurs exactly once on each side. It makes no other suggestion: no
similarity, no "closest paragraph", no output of the aligner. The code does not import
the aligner package (a test enforces it). Do not look at aligner output while labelling;
that is what keeps the gold data independent of the thing it measures.

## Start

```bash
uv run fl label align            # http://127.0.0.1:8765/
uv run fl label align --port 9000
```

It reads `eval/alignment/sample.toml` and writes `eval/alignment/gold/`. It needs the
local Docker Postgres (port 5433) with the pairs parsed. Pairs marked `split = "test"`
are closed unless you pass `--include-test`; do not open them before task 1.11.

## Using the page

| Action | How |
|---|---|
| Link 1 to 1 | Click an old paragraph, then a new one. |
| Split or merge | Click one card, shift-click the second card on the same side (it must be next to the first), click one card on the other side while holding shift or press Enter / "Link selected". |
| Unlink | Click the edge badge and press Delete, or click the x on a card. |
| Moved | Select a 1-to-1 edge, press `m` or tick "moved". |
| Rest | "Mark rest as added" / "Mark rest as deleted" label every paragraph still unlinked in that column. It shows the count and asks first. |
| Next unlinked | `j` / `k` in the column you last touched. |
| Show unchanged | `u`. Exact matches are collapsed to one line by default. |
| Search | Plain text, case-insensitive, per column; Enter jumps to the next match. |
| Finish | "Finish Item" saves with `complete = true`; it refuses while any paragraph is unassigned. |

Yellow words inside a linked pair are a display aid computed in the browser. They never
suggest a link. Every change is autosaved a moment later. The timer counts active time
and stops after 60 seconds without input.

The browser sends only which paragraphs are linked and whether "moved" is ticked. The
server derives every label from the hashes, validates the shapes and writes the file
atomically (temporary file, then rename), so killing the server mid-edit cannot leave a
half-written file.

If a saved file no longer matches the database (the parser changed), the page shows the
problems and turns saving off rather than overwrite your work.

The labelling rules and the file format are in
[`eval/alignment/README.md`](../../eval/alignment/README.md).
