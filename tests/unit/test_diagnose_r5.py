"""Run the read-only diagnostic with just synthetic questions and a local snapshot."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from filinglens.r5.corpus import serialise

from .r5.synth import corpus, words

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "diagnose_r5.py"


def report(tmp_path: Path, old: list[str], new: list[str]) -> dict[str, Any]:
    snapshot = tmp_path / "snapshot.jsonl"
    snapshot.write_bytes(serialise(corpus({("AAPL", 2021): old, ("AAPL", 2022): new})))
    questions = tmp_path / "questions.md"
    questions.write_text(
        "| ID | Company | Fiscal years | Question |\n"
        "|---|---|---|---|\n"
        "| q01 | AAPL | 2021 | supplier |\n"
        "| q02 | AAPL | 2021, 2022 | supplier |\n"
        "| q03 | AAPL | 2023 | supplier |\n"
    )
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    result = subprocess.run(
        [sys.executable, SCRIPT, "--questions", questions, "--snapshot", snapshot],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before
    assert "supplier" not in result.stdout
    data = json.loads(result.stdout)
    assert data["held_questions"] == 1
    assert data["single_year_controls"]["questions"] == 1
    assert data["single_year_controls"]["identical_selections"] == 1
    assert data["multi_year"]["questions"] == 1
    counts = data["multi_year"]
    assert isinstance(counts, dict)
    return counts


@pytest.mark.parametrize("size, skipped", [(799, 0), (800, 1)])
def test_link_outside_seeds_at_budget_boundary(tmp_path: Path, size: int, skipped: int) -> None:
    counts = report(tmp_path, ["supplier"], [words(size)])
    assert counts["questions_with_links_outside_seeds"] == 1
    assert counts["linked_passages_outside_seeds"] == 1
    assert counts["outside_seeds_skipped_for_budget"] == skipped
    assert counts["identical_selections"] == skipped
    assert counts["both_empty"] == 0


def test_shared_seeds_and_ambiguous_stops(tmp_path: Path) -> None:
    counts = report(tmp_path, ["supplier", "supplier old"], ["supplier", "alpha", "beta"])
    assert counts["identical_selections"] == 1
    assert counts["linked_passages_outside_seeds"] == 0
    assert counts["ambiguous_stops"] == counts["questions_with_ambiguous_stops"] == 1


def test_empty_selections_are_explicit(tmp_path: Path) -> None:
    counts = report(tmp_path, ["alpha"], ["beta"])
    assert counts["identical_selections"] == counts["both_empty"] == 1
