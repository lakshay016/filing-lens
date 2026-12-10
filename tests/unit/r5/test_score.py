"""Scorer tests on synthetic sheets and keys only."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from filinglens.r5.score import ScoreError, format_summary, freeze_sheet, score_run

HEADER = [
    "question_id",
    "side",
    "sufficiency",
    "supporting_passage_id",
    "wrong_year",
    "factual_issue",
    "notes",
]


def write_sheet(path: Path, judgments: dict[tuple[str, str], tuple[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for (q, side), (suff, wy) in judgments.items():
            w.writerow([q, side, suff, "", wy, "", ""])


def write_key(private: Path, flips: dict[str, bool]) -> None:
    """flips[q] True means baseline is A."""
    key = {
        q: {"A": "baseline", "B": "history"} if f else {"A": "history", "B": "baseline"}
        for q, f in flips.items()
    }
    (private / "key.json").write_text(json.dumps(key), encoding="utf-8")


@pytest.fixture
def private(tmp_path: Path) -> Path:
    d = tmp_path / "private"
    d.mkdir()
    return d


def run(tmp_path: Path, private: Path, judgments, flips):  # type: ignore[no-untyped-def]
    sheet = tmp_path / "sheet.csv"
    write_sheet(sheet, judgments)
    write_key(private, flips)
    freeze_sheet(sheet, private)
    return score_run(sheet, private)


def test_freeze_then_score(tmp_path: Path, private: Path) -> None:
    s = run(
        tmp_path,
        private,
        {("q01", "A"): ("sufficient", "n"), ("q01", "B"): ("partial", "n")},
        {"q01": True},
    )
    assert s.scored == ["q01"]
    assert s.paired["baseline"] == {"wins": 1, "ties": 0, "losses": 0}
    assert (private / "sheet.frozen").read_text().strip() == freeze_sheet(
        tmp_path / "sheet.csv", private
    )


def test_edit_after_freeze_fails(tmp_path: Path, private: Path) -> None:
    run(
        tmp_path,
        private,
        {("q01", "A"): ("partial", ""), ("q01", "B"): ("partial", "")},
        {"q01": True},
    )
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(sheet.read_text() + "\n", encoding="utf-8")
    with pytest.raises(ScoreError):
        score_run(sheet, private)


def test_refreeze_changed_sheet_fails_same_ok(tmp_path: Path, private: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    write_sheet(sheet, {("q01", "A"): ("partial", "")})
    d1 = freeze_sheet(sheet, private)
    assert freeze_sheet(sheet, private) == d1
    write_sheet(sheet, {("q01", "A"): ("sufficient", "")})
    with pytest.raises(ScoreError):
        freeze_sheet(sheet, private)
    assert (private / "sheet.frozen").read_text() == d1 + "\n"


def test_missing_freeze_fails(tmp_path: Path, private: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    write_sheet(sheet, {("q01", "A"): ("partial", "")})
    write_key(private, {"q01": True})
    with pytest.raises(ScoreError):
        score_run(sheet, private)


def test_ties_counted_for_both(tmp_path: Path, private: Path) -> None:
    s = run(
        tmp_path,
        private,
        {("q01", "A"): ("partial", ""), ("q01", "B"): ("partial", "")},
        {"q01": False},
    )
    for m in ("baseline", "history"):
        assert s.paired[m] == {"wins": 0, "ties": 1, "losses": 0}


def test_wins_losses_symmetric_and_mapping_flips(tmp_path: Path, private: Path) -> None:
    j = {
        ("q01", "A"): ("sufficient", ""),
        ("q01", "B"): ("insufficient", ""),
        ("q02", "A"): ("sufficient", ""),
        ("q02", "B"): ("insufficient", ""),
    }
    s = run(tmp_path, private, j, {"q01": True, "q02": False})
    # q01: baseline on A wins; q02: history on A wins.
    assert s.paired["baseline"] == {"wins": 1, "ties": 0, "losses": 1}
    assert s.paired["history"] == {"wins": 1, "ties": 0, "losses": 1}
    assert s.sufficiency["baseline"]["sufficient"] == 1
    assert s.sufficiency["baseline"]["insufficient"] == 1
    by_q = {r.question_id: r for r in s.rows}
    assert by_q["q01"].outcomes == {"baseline": "win", "history": "loss"}
    assert by_q["q02"].outcomes == {"baseline": "loss", "history": "win"}
    assert by_q["q02"].judgments == {"history": "sufficient", "baseline": "insufficient"}
    for m in s.methods:
        o = next(x for x in s.methods if x != m)
        assert s.paired[m]["wins"] == s.paired[o]["losses"]


def test_case_and_whitespace_normalised(tmp_path: Path, private: Path) -> None:
    s = run(
        tmp_path,
        private,
        {("q01", "A"): (" Sufficient ", "Y"), ("q01", "B"): ("PARTIAL", "N")},
        {"q01": True},
    )
    assert s.scored == ["q01"]
    assert s.wrong_year == {"baseline": 1, "history": 0}


def test_missing_and_invalid_unscored(tmp_path: Path, private: Path) -> None:
    j = {
        ("q01", "A"): ("", ""),
        ("q01", "B"): ("sufficient", "y"),
        ("q02", "A"): ("great", ""),
        ("q02", "B"): ("sufficient", "y"),
        ("q03", "A"): ("partial", ""),
        ("q03", "B"): ("partial", ""),
        ("q04", "A"): ("sufficient", ""),  # side B row absent
    }
    s = run(tmp_path, private, j, {"q01": True, "q02": True, "q03": True, "q04": True, "q05": True})
    assert s.scored == ["q03"]
    assert [q for q, _ in s.unscored] == ["q01", "q02", "q04", "q05"]
    reasons = dict(s.unscored)
    assert "blank" in reasons["q01"]
    assert "invalid" in reasons["q02"]
    # excluded from every count, including wrong-year
    assert sum(s.sufficiency["baseline"].values()) == 1
    assert s.wrong_year == {"baseline": 0, "history": 0}
    assert s.paired["baseline"]["ties"] == 1


def test_wrong_year_counts_by_method(tmp_path: Path, private: Path) -> None:
    j = {
        ("q01", "A"): ("partial", "y"),
        ("q01", "B"): ("partial", "n"),
        ("q02", "A"): ("partial", "y"),
        ("q02", "B"): ("partial", ""),
    }
    s = run(tmp_path, private, j, {"q01": True, "q02": False})
    assert s.wrong_year == {"baseline": 1, "history": 1}


@pytest.mark.parametrize(
    "bad",
    [
        {("q09", "A"): ("partial", "")},  # not in key
        {("q01", "C"): ("partial", "")},  # bad side
        {("q01", "A"): ("partial", "maybe")},  # bad wrong_year
    ],
)
def test_structural_errors(tmp_path: Path, private: Path, bad) -> None:  # type: ignore[no-untyped-def]
    sheet = tmp_path / "sheet.csv"
    write_sheet(sheet, bad)
    write_key(private, {"q01": True})
    freeze_sheet(sheet, private)
    with pytest.raises(ScoreError):
        score_run(sheet, private)


def test_duplicate_row_and_bad_header(tmp_path: Path, private: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(
        ",".join(HEADER) + "\nq01,A,partial,,,,\nq01,A,partial,,,,\n", encoding="utf-8"
    )
    write_key(private, {"q01": True})
    freeze_sheet(sheet, private)
    with pytest.raises(ScoreError, match="duplicate"):
        score_run(sheet, private)
    sheet.write_text("question_id,side\nq01,A\n", encoding="utf-8")
    (private / "sheet.frozen").unlink()
    freeze_sheet(sheet, private)
    with pytest.raises(ScoreError, match="header"):
        score_run(sheet, private)


def test_format_summary_mentions_unscored(tmp_path: Path, private: Path) -> None:
    s = run(
        tmp_path,
        private,
        {("q01", "A"): ("partial", ""), ("q01", "B"): ("partial", "")},
        {"q01": True, "q02": False},
    )
    text = format_summary(s)
    assert "Unscored questions: 1" in text
    assert "q02" in text
    assert "baseline" in text
    assert "significance" in text
