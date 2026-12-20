# R3b paired assistant benchmark: tooling and protocol

Tooling for SPEC §9.6: run three conditions separately in each assistant and compare
each assistant with its own controls.

| Condition | Evidence | Tools (fixed in code) |
|---|---|---|
| A · Direct | Original SEC filings supplied to the assistant | none |
| B · Extraction | The same filings as searchable, cited passages | `search_filings`, `get_passage` |
| C · Full MCP | B plus section comparison and paragraph history | B + `compare_sections`, `get_paragraph_history` |

**Status.** Scaffolding only. Everything in this folder and in the tests is synthetic.
No benchmark questions, reference answers, must-see lists or held-out cases exist here,
and no run has been performed. Thresholds are proposals awaiting the author's approval
([docs/reviews/R3b-threshold-proposal.md](../../docs/reviews/R3b-threshold-proposal.md)).

## What the code never does

- It never calls ChatGPT, Claude or any model API, and opens no network connection.
  A person performs each run in the assistant's own client and enters it, or a stored
  (mock) response is replayed. There is no automated "runner".
- It never asserts a provider's capabilities. MCP support, file upload, context limit,
  tool-call limit and model version are values in the manifest that the author sets
  after checking each account (`verified_on`). A condition the configured values cannot
  support is recorded as **unavailable** with the reason.
- It never decides whether a result is good enough. `fl bench compare` reports paired
  differences and intervals; the frozen margins are applied by the author.

## Live MCP runs versus static replay

Every run record carries a `run_type`:

| `run_type` | Allowed conditions | Meaning | Counts as MCP run |
|---|---|---|---|
| `live_mcp` | B, C | A person ran the assistant with live tool calls through MCP | **yes** |
| `live_no_tools` | A | A person ran the assistant with the filings supplied, no tools | no |
| `static_replay` | A, B, C | A stored or mocked response, or evidence pasted in by hand | no |

Only `live_mcp` counts as an MCP run (SPEC §9.6: "Only live tool use counts as an MCP
run"). `fl bench compare` compares within one run class: the default `live` class pairs
`live_no_tools` A with `live_mcp` B and C. `--run-class static_replay` is a diagnostic
that compares replays with replays and is printed with a banner. Live and replayed runs
are never paired with each other.

## Workflow

Default paths are under `data/bench/<study_id>/` (gitignored). Reviewers see only
`sheets/`; `private/` holds the key and the unblinded rows.

```bash
# 1. Write the manifest (see example.synthetic.toml), check it, print the schedule.
uv run fl bench validate-manifest path/to/manifest.toml --schedule

# 2. Freeze before any run. Later edits make the manifest unloadable.
uv run fl bench freeze-manifest path/to/manifest.toml

# 3. After each run, enter it from a JSON file (one object or a list).
uv run fl bench record --manifest path/to/manifest.toml --run run.json

# 4. When all runs are in, write the blinded sheet and the separate key.
uv run fl bench blind --manifest path/to/manifest.toml --must-see must_see.json

# 5. Reviewers fill the `score` object of each item; then freeze the scores.
uv run fl bench freeze-scores --sheet data/bench/<study_id>/sheets/sheet.json

# 6. Unblind and compare.
uv run fl bench unblind --manifest path/to/manifest.toml
uv run fl bench compare --manifest path/to/manifest.toml --out results.json
uv run fl bench compare --manifest path/to/manifest.toml --task-type removal
uv run fl bench compare --manifest path/to/manifest.toml --run-class static_replay
```

## Manifest

TOML, validated by `filinglens.bench.manifest`. Tables: `[study]` (id, `synthetic`,
task types), `[snapshots]` (opaque filing snapshot ids), `[[questions]]` (opaque id,
task type, snapshots), `[conditions.A|B|C]` (names, evidence description; tool lists
must match SPEC §9.6), `[budgets]` (time, one tool-call budget shared by B and C,
context, output), `[protocol]` (repeats, order seed), `[blinding]`, `[analysis]`
(bootstrap seed, resamples, interval level) and `[assistants.<id>]` with
`capabilities`, optional `budgets` overrides and optional `unavailable` reasons.

The manifest hash is SHA-256 over the canonical JSON of the parsed TOML without the
`[freeze]` table, so comments and layout do not change it. `freeze-manifest` appends
`[freeze] manifest_hash`; loading refuses a manifest whose content no longer matches.
Every run record stores the hash.

**Counterbalancing.** Each (question, repeat) is one session: its conditions run in
fresh, isolated chats in a counterbalanced order. For each assistant the permutations of
its available conditions are spread over the sessions with counts that differ by at
most one, drawn from `random.Random(f"{order_seed}:{assistant}")`. The schedule is a
function of the frozen manifest, so it is reproducible.

## Run record

One JSON object per run (`filinglens.bench.records`). Required: `synthetic`,
`assistant`, `condition`, `question_id`, `repeat`, `run_type`, `date`, `client`,
`prompt_text` or `prompt_hash`, `recorder`. Also recorded: `visible_model_version`,
`settings`, `inputs` (snapshot ids), `output`, `tool_trace` (tool, arguments,
`result_chars`, `latency_ms`, `error`), `failures`, `truncated`, `truncation_details`,
`limits_hit`, `fresh_chat`, `web_access`, `unrelated_tools_disabled`, `tokens_input`,
`tokens_output`, `cost_usd`, `elapsed_s` (end to end, including preparation) and
`preparation_s`. **`null` means unknown** and stays unknown in every metric.

Structurally invalid records are rejected. Protocol breaches that a person reports
truthfully (a tool outside the condition, more tool calls than the budget, over the
time limit, web access on, not a fresh chat) are stored with `protocol_deviations`;
such runs are excluded from comparisons and listed.

The record file is append-only JSONL. Each line has `seq` and `chain`, the SHA-256 of
the previous chain value and the record; editing or removing a line makes the file
unreadable. Duplicate run ids and duplicate (assistant, condition, question, repeat,
run type) slots are refused.

## Blinding and scoring

`fl bench blind` writes a sheet with, per answer, only a random code, the question id,
the task type, the answer text and an empty score. Condition, assistant, run type,
date, model version, tool trace, timings, tokens and cost are left out. Names that
reveal a provider, client, model version or tool (`MCP`, tool names, assistant ids and
labels from the manifest, `blinding.extra_redact`) are replaced with `[redacted]`.
Codes come from `random.Random(f"{blinding.seed}:{manifest_hash}")`. The key must be
stored outside the sheet's folder.

Known limit: citation style can still hint at the condition (passage references from
MCP versus page references from a filing). Reviewers judge whether a citation resolves
and supports the claim, not its format.

Score object per answer (`filinglens.bench.score`): `status` (`scored` or `unscorable`
with a reason), `must_see` (each reference id `recovered`, `missed` or `unknown`),
`unsupported_claims` and `wrong_year_answers` (count or `"unknown"`), `citations`
(each `resolves` and `supports` true, false or `"unknown"`), `scorer`, `notes`. `null`
means not filled in; the sheet cannot be frozen until every item is complete.
`freeze-scores` records the sheet's SHA-256; `unblind` refuses a sheet that changed
afterwards.

## Comparison

`filinglens.bench.compare`, per assistant and per task type (and all questions):

- Contrasts: C−A (total benefit), B−A (extraction and search), C−B (comparison and
  history tools). No comparison across assistants.
- Metrics: must-see recall and misses, unsupported claims, wrong-year answers, citation
  resolve and support rates (from blinded scores); end-to-end time, tool calls,
  observable tokens and cost (from run records). Each carries its direction.
- Per question and condition, a metric is averaged over the repeats where it is known;
  `partial_repeats` counts the cells where some repeats were unknown.
- Only questions where both conditions have a value are paired. Every other question
  is listed with the reason (no valid scored run, unknown, not applicable, condition
  unavailable). Unknown is never counted as zero.
- Uncertainty: percentile bootstrap over **questions** (repeats are averaged first),
  `bootstrap_resamples` draws, seeded per cell from `bootstrap_seed`; `n` is reported.
  With fewer than two questions no interval is given.

## Reproducibility checklist for a real study

1. Author writes and freezes questions, reference answers and must-see changes
   independently of system output, on reserved companies outside the R5 pilot and
   development cases (SPEC §9.6). None of that material is committed here.
2. Author approves thresholds, repeats and budgets; record them in the manifest or a
   frozen decision note before any run.
3. Verify model and connector access per account with no incremental spend; set
   `capabilities` and `verified_on`; let unsupported conditions show as unavailable.
4. Freeze the manifest and commit its hash with the code commit used.
5. Run sessions in the printed order, fresh chats, unrelated tools and web access off;
   enter each run immediately.
6. Blind, score, freeze scores, unblind, compare. Report live results and any static
   replay diagnostic separately, with exclusions and `n`. Keep human reader outcomes
   separate from assistant scores.
