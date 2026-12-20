"""Synthetic coverage reports through the read-only command line."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from filinglens.r5.corpus import Passage, serialise

from .r5.synth import corpus

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "report_link_coverage.py"


def run_report(tmp_path: Path, rows: list[Passage]) -> subprocess.CompletedProcess[str]:
    snapshot = tmp_path / "snapshot.jsonl"
    snapshot.write_bytes(serialise(rows))
    result = subprocess.run(
        [sys.executable, SCRIPT, "--snapshot", snapshot],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert list(tmp_path.iterdir()) == [snapshot]
    assert snapshot.read_bytes() == serialise(rows)
    return result


def test_counts_and_largest_group_use_item_positions(tmp_path: Path) -> None:
    rows = corpus(
        {
            ("AAPL", 2021): ["gone", "A", "old", "B", "x", "y", "C", "i", "j", "D"],
            ("AAPL", 2022): ["A", "new", "B", "z", "C", "k", "l", "m", "D", "added"],
            ("AAPL", 2023): ["A", "new", "B", "z", "C", "k", "l", "m", "D", "added"],
            ("MSFT", 2021): ["X"],
            ("MSFT", 2023): ["Y"],
        }
    )
    result = run_report(tmp_path, rows)
    result.check_returncode()
    assert (
        "| AAPL FY2021 → FY2022 | 10 / 10 | 4 | 1 | 2 | 4 / 4 | 1 / 1 | ¶8-9 → ¶6-8 |"
        in result.stdout
    )
    assert "| AAPL FY2022 → FY2023 | 10 / 10 | 10 | 0 | 0 | 0 / 0 | 0 / 0 | — |" in result.stdout
    assert "Skipped fiscal-year gaps — MSFT FY2021 → FY2023" in result.stdout
    assert "| MSFT" not in result.stdout


def test_first_group_wins_tie(tmp_path: Path) -> None:
    rows = corpus({("AAPL", 2021): ["a", "B", "c", "d"], ("AAPL", 2022): ["x", "y", "B", "z"]})
    result = run_report(tmp_path, rows)
    result.check_returncode()
    assert "| 4 / 4 | 1 | 0 | 2 | 3 / 3 | 0 / 0 | ¶1 → ¶1-2 |" in result.stdout


def test_invalid_item_position_fails_before_output(tmp_path: Path) -> None:
    rows = corpus({("AAPL", 2021): ["a"], ("AAPL", 2022): ["b"]})
    rows[1] = replace(rows[1], n=2)
    result = run_report(tmp_path, rows)
    assert result.returncode != 0
    assert "numbered from ¶1" in result.stderr
    assert result.stdout == ""


def test_unlinked_exact_excludes_duplicates_on_either_side_and_linked_text(tmp_path: Path) -> None:
    rows = corpus(
        {
            ("AAPL", 2021): ["unique", "dup1", "dup2", "Case", "A", "B", "C", "D", "E", "dup1"],
            ("AAPL", 2022): ["A", "B", "C", "D", "E", "dup1", "unique", "dup2", "dup2", "case"],
        }
    )
    result = run_report(tmp_path, rows)
    result.check_returncode()
    assert (
        result.stdout.split("## Unlinked exact text")[1]
        .strip()
        .endswith("| AAPL FY2021 → FY2022 | ¶1 → ¶7 |")
    )
