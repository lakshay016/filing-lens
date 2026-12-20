"""Labelling workload estimate on synthetic hashes (no database, no real filings)."""

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "estimate_labelling_workload.py"
spec = importlib.util.spec_from_file_location("estimate_labelling_workload", SCRIPT)
assert spec is not None and spec.loader is not None
est = importlib.util.module_from_spec(spec)
sys.modules["estimate_labelling_workload"] = est
spec.loader.exec_module(est)


def test_prefill_counts_only_hashes_unique_on_both_sides() -> None:
    old = ["a", "b", "c", "c", "d", "e"]
    new = ["a", "c", "c", "d", "d", "f", "b"]
    w = est.workload(old, new)
    # a and b are unique on both sides; c repeats on both sides; d repeats in new;
    # e and f occur on one side only.
    assert (w.n_old, w.n_new, w.prefilled) == (6, 7, 2)
    assert (w.remaining_old, w.remaining_new, w.remaining) == (4, 5, 9)


def test_empty_and_identical_sides() -> None:
    assert est.workload([], []).remaining == 0
    same = est.workload(["x", "y", "z"], ["x", "y", "z"])
    assert same.prefilled == 3 and same.remaining == 0
    only_old = est.workload(["x", "y"], [])
    assert only_old.prefilled == 0 and only_old.remaining == 2


def test_summarise_median_and_totals() -> None:
    s = est.summarise([100, 400, 200, 300, 500], n=2)
    assert s["median"] == 300
    assert (s["min"], s["max"]) == (100, 500)
    assert s["total_median_based"] == 600
    assert s["total_low"] == 300  # 100 + 200
    assert s["total_high"] == 900  # 400 + 500


def test_read_sample_and_render(tmp_path: Path) -> None:
    sample = tmp_path / "sample.toml"
    sample.write_text(
        "\n".join(
            [
                "[[pairs]]",
                "cik = 1",
                'ticker = "AAA"',
                'old_accession = "0000000001-20-000001"',
                'new_accession = "0000000001-21-000001"',
                "fiscal_year = 2020",
                "",
                "[[restructuring_candidates]]",
                "cik = 2",
                'ticker = ""',
                'old_accession = "0000000002-20-000001"',
                'new_accession = "0000000002-21-000001"',
                "fiscal_year = 2020",
            ]
        ),
        encoding="utf-8",
    )
    rows = est.read_sample(sample)
    assert rows == [
        ("drawn", "AAA FY2020", "0000000001-20-000001", "0000000001-21-000001"),
        ("candidate", "CIK 2 FY2020", "0000000002-20-000001", "0000000002-21-000001"),
    ]
    pair = est.PairRow(
        "drawn",
        "AAA FY2020",
        rows[0][2],
        rows[0][3],
        {"1A": est.workload(["a", "b"], ["a", "c"]), "7": est.workload(["x"], ["x"])},
    )
    assert pair.remaining == 2
    text = est.render([pair])
    assert "| drawn | AAA FY2020 | 2 / 2 / 1 / 1 / 1 | 1 / 1 / 1 / 0 / 0 | 2 |" in text
    assert "drawn (1 pairs): median 2" in text
