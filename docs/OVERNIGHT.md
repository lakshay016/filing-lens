# Overnight run — lead notes (2026-12-10 → 11)

**The author's brief `docs/briefs/R5-overnight.md` governs the work.** Questions come
from `docs/briefs/R5-questions.md`. This file adds only team setup, environment notes and
stop rules. Where the two disagree, the author's brief wins.

Read first: `CLAUDE.md`, `docs/STATUS.md`, `docs/reviews/R2-pilot.md`, then the
author's brief.

## State at handoff

- `main` includes parser v5 (PR #18, `1be79bb`). Frozen baseline: tag `r2-freeze`, the
  pages `data/r2/*.html` and the pilot lists in `docs/reviews/R2-pilot/`. Never modify them.
- Universe `config/universes/r5.toml`: Apple and Microsoft, 10-K, FY2021–2023. The two
  FY2021 filings are the only downloads; use `fl ingest`.
- WRDS and CRSP are out of scope.

## Team

- The lead runs at High. Start implementation workers with `start_session`: fresh context,
  their own worktree, model Sonnet (latest), effort `high`. Check with `get_session` that
  the effort was applied, and report it if not.
- **"R5 reviewer"** is an idle Opus session the author created. Find it with `ListAgents`
  and send it work with `SendMessage`. Ask for an independent review of scoring, blinding
  and budget enforcement, giving it the diff range and the brief path. If it does not
  exist, review that code yourself line by line and leave the PR open.
- One writer per set of files. Send routine revisions back to the original worker.

## Rules on author input

- Never write, add, fix or complete a question, an answer note or a judgment. Copy the
  author's questions as written. Record their hash and freeze them before generating
  packets.
- Never judge the blind packets, and never put the key in the morning handoff.
- Merge only after your own review (diff read, checks re-run by you), the reviewer pass
  and green CI. Use a merge commit, never squash, never force-push.

## Stop and report if

- a FY2021 extraction check fails (source integrity): report the accession and failure;
- the questions are missing: finish the harness and the synthetic run, then report;
- a design question the brief does not settle would change results.

Do not start any other engineering task.

## Known environment issues

- The local Postgres container can stop on its own. Fix: `docker compose up -d db`, then
  check port 5433.
- Do not source `.env` in the shell; the permission system blocks it. Use the project CLI
  (`uv run fl …`, `uv run python scripts/…`), which reads settings itself.
- `data/` and `.env` exist only in the main checkout. From a worktree, run commands from
  the main checkout with `uv run --project <worktree> …`.
- A permission denial means you skip the step and record it. Do not work around it.
