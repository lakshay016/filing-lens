"""Parse the author's question table (``docs/briefs/R5-questions.md``)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from filinglens.r5.corpus import TICKER_CIK

_ID = re.compile(r"^q\d{2,}$")


class QuestionError(ValueError):
    """The question table is malformed."""


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    ticker: str
    years: tuple[int, ...]  # ascending, unique
    text: str  # verbatim

    @property
    def cik(self) -> int:
        return TICKER_CIK[self.ticker]


def _cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    # the question text is the last column and keeps any further pipes
    return [c.strip() for c in body.split("|", 3)]


def _is_separator(cells: list[str]) -> bool:
    return all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c) and any(cells)


def parse_questions(markdown: str) -> list[Question]:
    """Rows of the table whose header is ``ID | Company | Fiscal years | Question``."""
    questions: list[Question] = []
    in_table = False
    seen: set[str] = set()
    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            if in_table:
                break  # the table ended
            continue
        cells = _cells(line)
        if not in_table:
            if [c.lower() for c in cells] == ["id", "company", "fiscal years", "question"]:
                in_table = True
            continue
        if _is_separator(cells):
            continue
        if len(cells) != 4:
            raise QuestionError(f"row needs 4 columns: {line!r}")
        qid, ticker, years_raw, text = cells
        if not _ID.match(qid):
            raise QuestionError(f"bad question id {qid!r}")
        if qid in seen:
            raise QuestionError(f"duplicate question id {qid}")
        seen.add(qid)
        if ticker not in TICKER_CIK:
            raise QuestionError(f"{qid}: unknown company {ticker!r}")
        try:
            years = [int(y) for y in years_raw.split(",")]
        except ValueError as exc:
            raise QuestionError(f"{qid}: bad fiscal years {years_raw!r}") from exc
        if not years or len(set(years)) != len(years):
            raise QuestionError(f"{qid}: fiscal years must be non-empty and unique")
        if not text:
            raise QuestionError(f"{qid}: empty question text")
        questions.append(Question(qid, ticker, tuple(sorted(years)), text))
    if not in_table:
        raise QuestionError(
            "no question table found (header: ID | Company | Fiscal years | Question)"
        )
    if not questions:
        raise QuestionError("question table has no rows")
    return questions
