# R3a — Read-only MCP server over filings and alignments

Read `docs/briefs/README.md` Part A first. Then SPEC §8.7, §9.6 (why the tools exist),
§6.1 (edge labels), §12 (`filing`, `paragraph`, `alignment_pair`, `alignment_edge`), and
the code of `filinglens.align.store` (task 1.8) and `filinglens.r5.lexical`.

- **Branch:** `r3a/mcp-server`
- **Model:** Opus, medium effort. Parity and citation correctness are the claim.
- **Depends on:** 1.8 merged (stored alignments); `t1_rag` parsed and aligned locally.
- **Done when:** the four tools below work over stdio against the local database, the
  parity and safety tests pass, and a manual session with the MCP inspector or a local
  client is recorded in the PR.

## Purpose

Give a user's own assistant (ChatGPT, Claude) the same deterministic evidence a reader
sees: exact passages, comparisons between consecutive annual filings, and a passage's
history. The server does no interpretation: no model calls, no summaries, no scores
beyond what the stored alignment already contains.

## Files

Create:

```
src/filinglens/mcp/__init__.py
src/filinglens/mcp/refs.py        stable passage references and SEC URLs
src/filinglens/mcp/readonly.py    read-only engine and session factory
src/filinglens/mcp/search.py      search over Items 1A and 7 (reuses r5.lexical)
src/filinglens/mcp/history.py     paragraph history across consecutive pairs
src/filinglens/mcp/tools.py       the four tools as plain functions returning dicts
src/filinglens/mcp/server.py      MCP wiring (official `mcp` Python SDK)
src/filinglens/mcp/cli.py         `fl mcp serve [--transport stdio|http] [--port 8766]`
tests/unit/mcp/...                refs, pagination, input validation, history logic on synthetic edges
tests/integration/test_mcp_tools.py   @pytest.mark.db: tools against synthetic filings + stored alignments
```

Change: `pyproject.toml` (`uv add mcp`), `src/filinglens/cli.py` (one `add_typer` line).
Do not change `align/`, `parse/`, `db/`, `r5/` or migrations; if you need a change there,
stop and report.

## Shared rules for every tool

- **Scope.** Only filings of a configured universe (default `t1_rag`), original 10-Ks,
  Items `1A` and `7`. Inputs are validated: ticker or CIK resolved against the universe,
  fiscal year an integer in range, Item in `{"1A", "7"}`, `limit` 1–50 (default 20).
  There is no free-form SQL, URL, file path or universe-file input.
- **Read-only.** All database access goes through `readonly.py`: an engine whose
  connections run `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`. A test proves
  an INSERT through it fails. No tool writes anything, including caches on disk.
- **No private data.** Never read `.env` values beyond `get_settings().database_url`,
  holdings files, `FL_LICENSED_DIR`, `eval/` gold or R5 private material.
- **Citation on every passage:** `company`, `cik`, `ticker` (if known), `accession`,
  `fiscal_year`, `period_of_report`, `item`, `heading_path`, `ref`, `sec_url`.
  `sec_url` = `https://www.sec.gov/Archives/edgar/data/{cik}/{accession without dashes}/{primary_document}`.
  No anchor is claimed; the heading path and the text locate the passage.
- **Stable reference.** `ref` = `{accession}:{seq}:{exact_hash[:12]}`. `get_passage`
  rejects a ref whose hash prefix no longer matches (the filing was re-parsed) with an
  explicit error naming the current parser version; it never returns a different
  paragraph silently.
- **Pagination.** Long results return `next_cursor` (opaque, encodes offset and the
  request's parameters); a cursor reused with different parameters is rejected. Text
  is never cut mid-passage; if a passage exceeds 4,000 characters, return the first
  4,000 with `truncated: true` and its full length, and `get_passage` returns it whole.
- **Coverage is explicit.** Every response that spans filings includes, per filing,
  the parse status of the Item (`ok`/`short`/`missing`) and, per pair, `eligible` and
  `exclusion_reason` from `alignment_pair`. A missing year or ineligible pair is
  reported as such; it is never presented as "no changes" or as removals.
- **Determinism.** Same inputs and database state give byte-identical JSON. Sort keys
  are explicit (fiscal year, then seq).

## Tools

| Tool | Inputs | Returns |
|---|---|---|
| `search_filings` | `query`, `company`, `fiscal_years` (list, ≤ 12), `item` (optional), `limit`, `cursor` | Ranked passages with citations and BM25 score; per-filing coverage. Uses `r5.lexical.Bm25Index` built over Items 1A and 7 of the universe at first use (in memory, keyed by parser version). |
| `get_passage` | `ref`, `context` (0–3 neighbouring paragraphs each side) | The exact stored text and citation, plus neighbours in the same Item. |
| `compare_sections` | `company`, `item`, `old_fiscal_year`, `new_fiscal_year` (must be consecutive filings of one pair), `labels` (optional filter), `limit`, `cursor` | The pair's stored edges in document order: label, `sim`, earlier and later passages with citations (removals keep the earlier citation), counts by label, `aligner_version`, `idf_version`, eligibility. Cross-Item `moved` edges touching the Item are included and marked. If the pair is ineligible or not aligned, return that status and no edges. |
| `get_paragraph_history` | `ref`, `direction` (`backward`/`forward`/`both`), `max_years` (≤ 12) | Year-by-year chain: for each consecutive pair, the edge containing the passage (label, sim, counterpart passages). Splits and merges list every counterpart. The chain stops, with a stated reason, at `added`/`deleted`, an ineligible or unaligned pair, a missing filing year, or `max_years`. |

`compare_sections` and `get_paragraph_history` read stored `alignment_edge` rows only;
they never re-run the aligner.

**Storage facts (from task 1.8).** `alignment_pair` has one whole-document row
(`item IS NULL`) and one row per Item for each consecutive pair, with `eligible`,
`exclusion_reason`, `idf_version`, `aligner_version`. `alignment_edge` rows hang off a
pair row (`pair_id`) and hold `label`, `old_paragraph_ids` / `new_paragraph_ids`
(database paragraph ids, document order), `sim`, `n_ins`, `n_del`, `changed_ratio`,
`cross_item`. Item edges sit under the Item row; cross-Item `moved` edges sit under the
document row. Use `filinglens.align.store.company_pairs` (or the same planning rule) to
find consecutive pairs. There is no index on the paragraph-id arrays: find a pair's
edges by `pair_id` and filter in Python. Do not add a migration. When several document
rows exist for a pair, use the one with the current `ALIGNER_VERSION` and report its
versions.

## Tests

- `refs`: round trip; rejected stale hash; URL format for a known accession.
- Input validation: unknown company, Item `8`, year out of range, `limit` 0 and 51,
  cursor with altered parameters — each rejected with a clear message.
- Read-only: an INSERT through `readonly.py` raises.
- `history` on hand-built edges across four years: unchanged → modified → split →
  deleted, and a chain broken by an ineligible pair.
- Integration (`@pytest.mark.db`, synthetic filings, alignment rows written with
  `align.store` on a small synthetic pair): **parity** — `compare_sections` returns
  exactly the stored edges and their paragraph texts; every returned `ref` resolves via
  `get_passage` to identical text; removals carry the earlier filing's citation;
  determinism (two calls, identical JSON).
- Server smoke test: start the stdio server in-process with the SDK's client helpers
  (no network), list tools, call each once.

## Before opening the PR

Run `fl mcp serve` against the local `t1_rag` alignments and exercise each tool on one
real non-development company (e.g. a Coca-Cola FY2022→2023 comparison). Paste one
abbreviated response per tool into the PR and check two citations by opening the SEC
URL. State plainly anything that looks wrong.

## Not in this task

Container image, CI smoke test of the image, hosting, authentication and the R3b
benchmark harness are separate tasks. Do not add a server-side model call.

## Review checklist (lead)

- [ ] `grep -rn "INSERT\|UPDATE\|DELETE\|session.add\|commit()" src/filinglens/mcp` shows nothing that writes.
- [ ] Parity test compares against stored rows, not against a second call of the same tool.
- [ ] Ineligible pairs and missing years are reported, never shown as removals.
- [ ] Stale refs are rejected, not remapped.
- [ ] Inputs are validated server-side; no path, URL or SQL parameter exists.
- [ ] Open two `sec_url`s from the PR and find the quoted passage.
