from __future__ import annotations

from pathlib import Path

import pytest

from filinglens.r5.questions import QuestionError, parse_questions

TABLE = """# Title

Some prose with a | pipe.

| ID | Company | Fiscal years | Question |
|---|---|---|---|
| q01 | AAPL | 2021 | Why did X | or Y happen? |
| q02 | MSFT | 2022, 2021 | Did Z change? |

Trailing prose.
"""


def test_parses_synthetic_table_verbatim() -> None:
    qs = parse_questions(TABLE)
    assert [q.id for q in qs] == ["q01", "q02"]
    assert qs[0].text == "Why did X | or Y happen?"  # extra pipes stay in the last column
    assert qs[0].years == (2021,) and qs[0].ticker == "AAPL" and qs[0].cik == 320193
    assert qs[1].years == (2021, 2022)  # ascending


@pytest.mark.parametrize(
    "row",
    [
        "| q1 | AAPL | 2021 | text |",
        "| q01 | GOOG | 2021 | text |",
        "| q01 | AAPL | twenty | text |",
        "| q01 | AAPL | 2021, 2021 | text |",
        "| q01 | AAPL | 2021 |  |",
        "| q01 | AAPL | 2021 |",
    ],
)
def test_bad_rows_are_rejected(row: str) -> None:
    header = "| ID | Company | Fiscal years | Question |\n|---|---|---|---|\n"
    with pytest.raises(QuestionError):
        parse_questions(header + row + "\n")


def test_duplicate_ids_and_missing_table_are_rejected() -> None:
    header = "| ID | Company | Fiscal years | Question |\n|---|---|---|---|\n"
    row = "| q01 | AAPL | 2021 | text |\n"
    with pytest.raises(QuestionError, match="duplicate"):
        parse_questions(header + row + row)
    with pytest.raises(QuestionError, match="no question table"):
        parse_questions("nothing here")
    with pytest.raises(QuestionError, match="no rows"):
        parse_questions(header)


def test_real_question_file_has_twelve_questions() -> None:
    path = Path(__file__).resolve().parents[3] / "docs" / "briefs" / "R5-questions.md"
    qs = parse_questions(path.read_text(encoding="utf-8"))
    assert [q.id for q in qs] == [f"q{i:02d}" for i in range(1, 13)]
    assert {q.ticker for q in qs} == {"AAPL", "MSFT"}
    assert all(set(q.years) <= {2021, 2022, 2023} for q in qs)
    assert qs[10].years == (2021, 2022, 2023)
