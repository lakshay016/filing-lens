"""What the author sees: Markdown packets, the blank scoring sheet and the packet README.

Nothing here knows which method produced a side. Both sides go through the same functions.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence

from filinglens.r5.corpus import Passage
from filinglens.r5.methods import BUDGET_WORDS
from filinglens.r5.questions import Question

SIDES = ("A", "B")
FORM = "10-K"
EMPTY_SIDE = "(no passages)"
SHEET_NAME = "scoring_sheet.csv"
README_NAME = "README.md"
SHEET_COLUMNS = (
    "question_id",
    "side",
    "sufficiency",
    "supporting_passage_id",
    "wrong_year",
    "factual_issue",
    "notes",
)

HEADER_RE = re.compile(r"^# (q\d{2,})$")
COMPANY_PREFIX = "- Company: "
YEARS_PREFIX = "- Fiscal years: "
QUESTION_PREFIX = "- Question: "
SECTION_RE = re.compile(r"^## Evidence ([AB])$")
CITATION_RE = re.compile(
    rf"^\[([AB])(\d+)\] (.+) · FY(\d{{4}}) · {FORM} (\d{{10}}-\d{{2}}-\d{{6}}) · Item 1A ¶ (\d+)$"
)


def final_order(passages: Sequence[Passage]) -> list[Passage]:
    """Display order: ``(fiscal_year, n)`` ascending, whatever order they were selected in."""
    return sorted(passages, key=lambda p: (p.fiscal_year, p.n, p.seq))


def citation_line(side: str, index: int, p: Passage) -> str:
    return (
        f"[{side}{index}] {p.company} · FY{p.fiscal_year} · {FORM} {p.accession} · Item 1A ¶ {p.n}"
    )


def render_side(side: str, passages: Sequence[Passage]) -> str:
    lines = [f"## Evidence {side}", ""]
    ordered = final_order(passages)
    if not ordered:
        lines.append(EMPTY_SIDE)
    for i, p in enumerate(ordered, start=1):
        lines += [citation_line(side, i, p), "", p.text, ""]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def render_packet(
    question: Question, company_label: str, side_a: Sequence[Passage], side_b: Sequence[Passage]
) -> str:
    head = [
        f"# {question.id}",
        "",
        f"{COMPANY_PREFIX}{company_label}",
        f"{YEARS_PREFIX}{', '.join(str(y) for y in question.years)}",
        f"{QUESTION_PREFIX}{question.text}",
        "",
    ]
    return (
        "\n".join(head) + "\n" + render_side("A", side_a) + "\n\n" + render_side("B", side_b) + "\n"
    )


def render_sheet(question_ids: Sequence[str]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(SHEET_COLUMNS)
    for qid in sorted(question_ids):
        for side in SIDES:
            writer.writerow([qid, side, "", "", "", "", ""])
    return buf.getvalue()


def render_readme() -> str:
    return f"""# Judging the evidence packets

Each file `qNN.md` holds one question and two sets of passages, Evidence A and Evidence B,
taken from the Item 1A risk-factor sections of the named company's annual reports for the
listed fiscal years. Each set shows at most {BUDGET_WORDS} words of passage text. Passages
are listed in filing order (fiscal year, then position in Item 1A). A set can be empty.

Judge each set on its own, without comparing it to the other set.

Fill in `{SHEET_NAME}`: one row per question and side, filled in the columns below.

| column | what to enter |
|---|---|
| `sufficiency` | `sufficient`, `partial` or `insufficient` |
| `supporting_passage_id` | the passage ID that best supports your answer (for example `A3`) |
| `wrong_year` | `y` if the set contains wrong-year evidence for this question, otherwise `n` |
| `factual_issue` | free text: any factual issue you noticed |
| `notes` | free text |

## Rubric

- **sufficient**: the passages support the requested conclusion for all requested years.
- **partial**: relevant evidence is present but an essential fact or year is missing.
- **insufficient**: otherwise.
"""
