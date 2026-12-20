# Evaluation records

Run from the repository root against the local development database. The [v5 development review](../docs/reviews/R3-dev/README.md) describes the cohort, reproduction order and exclusions.

| Measure | Command | Output |
|---|---|---|
| Parser v6 development coverage and comparisons | [Reproduction steps](../docs/reviews/R3-v6/README.md#reproduce-locally) | [Counts](runs/coverage_t0_dev_v6.json) and [checked pairs](../docs/reviews/R3-v6/checked.md) |
| Parser v6 `t1_rag` manifest and parse status | `uv run fl report coverage --universe t1_rag --write` | [Counts](runs/coverage_t1_rag.json) and [table](../docs/RESULTS.md) |
| `t1_rag` stored alignments (predictions, not accuracy) | `uv run fl align fit-idf --universe t1_rag` then `uv run fl align run --universe t1_rag` | [Counts](runs/align_t1_rag.json) and [run record](../docs/reviews/R3-t1-alignment-run.md) |
| Archived v5 manifest and parse status | At revision 3682747, `uv run fl report coverage --universe t0_dev --write` | [Counts](runs/coverage_t0_dev.json) and [table](../docs/RESULTS.md) |
| Archived v5 per-section extraction | `uv run python scripts/dev_extraction_checks.py` | [Source checks](../docs/reviews/R3-dev/extraction.md) |
| Archived v5 development link coverage | `uv run python scripts/dev_baseline.py --universe t0_dev --checks docs/reviews/R3-dev/extraction.md` | [Source-checked pairs](../docs/reviews/R3-dev/checked.md) |
| Alignment accuracy, dev split (tuning data) | `uv run fl eval alignment run --split dev --write`; thresholds: `uv run fl eval alignment tune` | Unmeasured: waits for the author's dev gold labels; results will go to `alignment/results/` and [the table](../docs/RESULTS.md) |
| Classifier performance | Deferred | Unmeasured |
| Alert evaluation | Pending reader study | Unmeasured |
