# Evaluation records

Run from the repository root against the local development database. The [development review](../docs/reviews/R3-dev/README.md) describes the cohort, reproduction order and exclusions.

| Measure | Command | Output |
|---|---|---|
| Manifest and parse status | `uv run fl report coverage --universe t0_dev --write` | [Counts](runs/coverage_t0_dev.json) and [table](../docs/RESULTS.md) |
| Per-section extraction | `uv run python scripts/dev_extraction_checks.py` | [Source checks](../docs/reviews/R3-dev/extraction.md) |
| Development link coverage | `uv run python scripts/dev_baseline.py --universe t0_dev --checks docs/reviews/R3-dev/extraction.md` | [Source-checked pairs](../docs/reviews/R3-dev/checked.md) |
| Alignment accuracy | Pending independent labels | Unmeasured |
| Classifier performance | Deferred | Unmeasured |
| Alert evaluation | Pending reader study | Unmeasured |
