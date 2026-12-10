from __future__ import annotations

import csv
import io
import re

from filinglens.r5 import packets
from filinglens.r5.audit import FORBIDDEN_TERMS
from filinglens.r5.questions import Question

from .synth import passage, words


def test_citation_line_and_neutral_ids() -> None:
    p = passage("AAPL", 2022, 46, "Some verbatim text.", seq=99)
    assert packets.citation_line("A", 3, p) == (
        "[A3] Apple Inc. · FY2022 · 10-K 0000320193-22-100022 · Item 1A ¶ 47"
    )
    assert packets.CITATION_RE.match(packets.citation_line("B", 12, p))


def test_side_is_ordered_and_numbered_after_final_ordering() -> None:
    ps = [passage("AAPL", 2022, 1, "second year"), passage("AAPL", 2021, 5, "first year")]
    text = packets.render_side("B", ps)
    lines = text.split("\n")
    assert lines[0] == "## Evidence B" and lines[1] == ""
    ids = re.findall(r"^\[(B\d+)\] .*FY(\d{4})", text, flags=re.M)
    assert ids == [("B1", "2021"), ("B2", "2022")]
    assert "first year" in text.split("[B2]")[0]


def test_empty_side() -> None:
    assert packets.render_side("A", []) == "## Evidence A\n\n(no passages)"


def test_packet_has_only_question_company_years_and_two_sections() -> None:
    q = Question("q07", "AAPL", (2021, 2022), "Did X change?")
    a = [passage("AAPL", 2021, 0, words(5))]
    text = packets.render_packet(q, "Apple Inc. (AAPL)", a, [])
    assert text.startswith(
        "# q07\n\n- Company: Apple Inc. (AAPL)\n- Fiscal years: 2021, 2022\n"
        "- Question: Did X change?\n\n## Evidence A\n\n[A1] "
    )
    assert text.endswith("\n\n## Evidence B\n\n(no passages)\n")
    assert re.findall(r"^#+ .*$", text, flags=re.M) == ["# q07", "## Evidence A", "## Evidence B"]


def test_sheet_is_blank_with_one_row_per_question_and_side() -> None:
    rows = list(csv.reader(io.StringIO(packets.render_sheet(["q02", "q01"]))))
    assert tuple(rows[0]) == packets.SHEET_COLUMNS
    assert rows[1:] == [
        ["q01", "A", "", "", "", "", ""],
        ["q01", "B", "", "", "", "", ""],
        ["q02", "A", "", "", "", "", ""],
        ["q02", "B", "", "", "", "", ""],
    ]


def test_readme_has_the_rubric_and_no_method_terms() -> None:
    text = packets.render_readme()
    for level in ("sufficient", "partial", "insufficient"):
        assert f"**{level}**" in text
    assert "all requested years" in text and "essential fact or year" in text
    lowered = text.lower()
    assert not [t for t in FORBIDDEN_TERMS if t in lowered]
