"""Independent raw-text bounds for short Item 7 references."""

import pytest
from scripts import check_extraction as ce

TITLE = "MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"
END = "MANAGEMENT'S REPORT ON INTERNAL CONTROL OVER FINANCIAL REPORTING"
BODY = "Our operating results reflect changes in liquidity and costs. " * 45
TABLE = "<table><tr><td>Revenue</td><td>16</td><td>21</td><td>23</td></tr></table>"


def raw(*lines: str) -> ce.RawText:
    return ce.raw_text(("<body>" + "".join(f"<div>{s}</div>" for s in lines) + "</body>").encode())


def named(*body: str) -> ce.RawText:
    return raw(
        "Item 7. Discussion",
        f'Reference is made to the section entitled "{TITLE}" '
        "in the Financial Section of this report.",
        "Item 7A. Market risks",
        "Unrelated information",
        TABLE,
        "FINANCIAL SECTION",
        *body,
        END,
    )


def test_named_body_table_offsets_and_reference() -> None:
    joined = ce._referenced_mdna(named(TITLE, "FUNCTIONAL EARNINGS", BODY, TABLE))
    assert joined
    assert joined.text.startswith("Item 7. Discussion Reference is made")
    assert BODY in joined.text and "Unrelated" not in joined.text and END not in joined.text
    ((a, b),) = joined.tables
    assert joined.text[a:b] == "Revenue 16 21 23"
    assert a in joined.line_starts


def test_short_or_ambiguous_reference_does_not_pass() -> None:
    assert ce._referenced_mdna(named(TITLE, "FUNCTIONAL EARNINGS", "Too short")) is None
    target = (TITLE, "FORWARD-LOOKING STATEMENTS", BODY)
    assert ce._referenced_mdna(named(*target, *target)) is None


@pytest.mark.parametrize("last", [14, 15, 16])
def test_page_limit_controls_forward_looking_section(last: int) -> None:
    source = raw(
        "Item 7. Discussion",
        "Management's discussion and analysis of financial condition and results "
        f"of operations appears on pages 10-{last}.",
        "Item 7A. Market risks",
        "9",
        "Management's discussion and analysis",
        "The following is Management's discussion of results",
        BODY,
        "14",
        "FORWARD-LOOKING STATEMENTS",
        "Future outcomes are uncertain.",
        "15",
        END,
    )
    joined = ce._referenced_mdna(source)
    if last == 16:
        assert joined is None
    else:
        assert joined and ("Future outcomes" in joined.text) == (last == 15)
