# R2 reader sessions

**Facilitator only.** Recruit one independent reference reader and two or three other people who have read annual filings. Use anonymous IDs. Keep all responses in the ignored `data/r2/sessions/` folder. Never distribute the repository, the pilot folders or this guide.

## Prepare the packets

From the main checkout with the four stored originals and the two frozen comparison pages, run

```sh
uv run python scripts/prepare_reader_sessions.py
```

Open `data/r2/sessions/`. The script verifies six SHA-256 hashes against the [R2 pilot inputs](../R2-pilot.md), takes the original filings directly from local compressed storage and packages the frozen parser v4 pages from `data/r2/*.html`. It works offline. If an input differs, recover the frozen copy before proceeding. A second run refuses to replace an existing folder.

## Before timing anyone

1. Give the independent reader **only** `reference.zip`. They review both full Risk Factors sections for each pair. Keep them blind to all comparison pages, pilot findings and participant responses.
2. Collect the completed `reference.md`. Check that both companies have a disposition, every must-see change has passage references and a rationale, and unavailable judgments are explicit. Ask the reader to clarify gaps before freezing. Never fill in their judgments.
3. Save the returned file as `data/r2/sessions/reference.md`. From that folder run the following once, before any timed session. Record the resulting digest and time in `observations.md`. Keep the file and digest unchanged.

```sh
shasum -a 256 reference.md > reference.sha256
shasum -a 256 -c reference.sha256
```

## Timed tasks

Give each participant **one archive at a time**, in the order below. Each archive includes the two company filings and a task sheet. The Lens condition also includes the frozen comparison. Have the participant unzip before timing without opening the filings or comparison. Keep each response separate, e.g. `P01-1.md`.

| Reader | First archive | Second archive |
| --- | --- | --- |
| P01 | apple-usual.zip | microsoft-lens.zip |
| P02 | apple-lens.zip | microsoft-usual.zip |
| P03, if available | microsoft-usual.zip | apple-lens.zip |

The first two readers swap companies between workflows and reverse workflow order. Both start with Apple. The optional third starts with Microsoft. Report company and order effects as possible explanations.

1. Confirm the reader is willing to participate. Record prior familiarity and usual tools. Read the task sheet aloud. Give no examples or hints.
2. Start a stopwatch when you say “Begin.” Include document opening, searching, writing and source verification. Stop when they say “Done.” Record wall time in seconds, interruptions and incomplete attempts. Keep setup, debrief and the break outside that time.
3. Save the response immediately. Ask “Was anything distracting or hard to verify? Where?” Record their feedback without suggesting an answer. Give no correctness feedback between tasks.
4. After a break, repeat for the second archive. Do not show the reference list or the other company's comparison.

## Review

Check `shasum -a 256 -c reference.sha256` again. Use [observations.md](observations.md) in the generated folder to compare each response to the frozen list and originals. Count a must-see once when the reader identifies the substantive change and gives a locator supporting it. Keep partial, disputed and unsupported findings visible. Record additional verified changes separately. Report zero-reference pairs separately and mark unavailable judgments explicitly.

Bring the anonymized tables, frozen reference and digest, task sheets, and two source-linked examples to the review. Discuss time alongside misses for each reader. This small development study cannot establish a general speedup. Choose the smallest justified next change, or retain the baseline if evidence is inconclusive.
