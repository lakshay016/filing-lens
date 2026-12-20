"""Appendices must agree with short Item references before blocks can move."""

import pytest

from filinglens.parse.html import Block
from filinglens.parse.items import segment
from filinglens.parse.paragraphs import build_paragraphs

MD = "Management's discussion and analysis of financial condition and results of operations"
CONTROL = "Management's report on internal control over financial reporting"
AUDITOR = "Report of Independent Registered Public Accounting Firm"
GAS = "Supplemental information on oil and gas exploration and production activities"
DIST = (
    "Distribution of assets, liabilities and stockholders' equity; "
    "interest rates and interest differentials"
)
QUARTER = "Selected quarterly financial data (unaudited)"


def h(title: str) -> Block:
    return Block("heading", title, level=2)


def base(seven: str, eight: str, host: str) -> list[Block]:
    return [
        h("Item 1. Business"),
        Block("text", "Company. " * 1400),
        h("Item 1A. Risk factors"),
        Block("text", "Risk. " * 1400),
        h("Item 7. Discussion"),
        Block("text", seven),
        h("Item 7A. Risks"),
        Block("text", "See the discussion."),
        h("Item 8. Financial statements"),
        Block("text", eight),
        h("Item 9. Changes"),
        Block("text", "None."),
        h(f"Item {host}. Exhibits"),
        Block("text", "List of exhibits."),
    ]


def named() -> list[Block]:
    return [
        *base(
            f"Reference is made to the section entitled {MD} in the Financial Section.",
            f"Reference is made to the following in the Financial Section: {AUDITOR} "
            f"continuing through Note 12, {GAS}, Frequently Used Terms.",
            "16",
        ),
        h("Financial section"),
        Block(
            "table",
            f"Table of contents\nFrequently used terms\n{MD}\n"
            f"Functional earnings | 40\n{CONTROL}\n{AUDITOR}\n"
            f"12. Income taxes | 80\n{GAS} | 81\nOperating information | 85",
        ),
        h("Frequently used terms"),
        Block(
            "text", "Listed below are definitions of several of ExxonMobil's key business terms."
        ),
        h(MD),
        Block("table", "Functional earnings. " * 200),
        h(MD),
        Block("text", "Discussion continues."),
        h(CONTROL),
        Block("text", "Controls here."),
        h(AUDITOR),
        h("To the Board of Directors and Shareholders"),
        h("Consolidated balance sheet"),
        Block("table", "Assets. " * 300),
        h("Note 12. Income taxes"),
        Block("text", "Tax rates."),
        h(f"{GAS} (unaudited)"),
        Block("text", "Supplemental reserves."),
        h("Operating information (unaudited)"),
        Block("text", "Operating data."),
        h("Index to exhibits"),
        Block("text", "Final exhibits."),
    ]


def paged(last: int, cite_quarter: bool) -> list[Block]:
    extra = f"Included on page 81 in {QUARTER}." if cite_quarter else ""
    return [
        *base(
            f"{MD}, entitled Management's discussion and analysis, appears on pages 41-{last}.",
            "The Consolidated Financial Statements, together with the Notes thereto and the report "
            f"thereon appear on pages 62-80. {extra}",
            "15",
        ),
        Block(
            "table",
            f"41 | Introduction\n60 | Forward-looking statements\n{CONTROL} | 61\n"
            f"{AUDITOR} | 62\n{QUARTER} | 81\n{DIST} | 82",
        ),
        h("Five-year stock performance"),
        Block(
            "text",
            "The following is Management's discussion and analysis of the financial condition.",
        ),
        h("Introduction"),
        Block("table", "Discussion. " * 200),
        h("Forward-looking statements"),
        Block("text", "Outlook."),
        h(CONTROL),
        Block("text", "Controls."),
        h(AUDITOR),
        h("To the Board of Directors and Shareholders"),
        h("Consolidated balance sheets"),
        Block("table", "Assets. " * 300),
        h("Supplementary information"),
        h(QUARTER),
        Block("table", "Quarterly data."),
        h(DIST),
        Block("text", "Distribution data."),
    ]


def test_named_preserves_order_counts_host_and_pointers() -> None:
    blocks = named()
    seg = segment(blocks, None)
    assert seg.status == "ok"
    all_indices = [i for s in seg.sections for i in range(s.start, s.end)]
    headings = {s.heading_index for s in seg.sections}
    assert all_indices == [i for i in range(len(blocks)) if i not in headings]
    assert seg.notes["items"]["8"]["relocated_ranges"] == [[16, 18], [24, 32]]
    for code in ("7", "8", "16"):
        parts = [s for s in seg.sections if s.item == code]
        chars = sum(len(b.text) for s in parts for b in blocks[s.start : s.end])
        assert chars == parts[0].chars == seg.notes["items"][code]["chars"]
    records = build_paragraphs(blocks, seg)
    assert [p.item for p in records if p.text.startswith("Reference is made")] == ["7", "8"]
    assert next(p.item for p in records if "Supplemental reserves" in p.text) == "8"
    assert next(p.item for p in records if "Discussion continues" in p.text) == "7"
    for text in ("Controls here", "Operating data", "Final exhibits"):
        assert next(p.item for p in records if text in p.text) == "16"


@pytest.mark.parametrize("last,quarter", [(59, False), (60, True)])
def test_end_pages_and_quarterly_citation(last: int, quarter: bool) -> None:
    blocks = paged(last, quarter)
    seg = segment(blocks, None)
    assert seg.status == "ok"
    records = build_paragraphs(blocks, seg)
    assert next(p.item for p in records if p.text == "Outlook.") == ("7" if last == 60 else "15")
    assert next(p.item for p in records if p.text == "Quarterly data.") == (
        "8" if quarter else "15"
    )
    assert next(p.item for p in records if p.text == "Distribution data.") == "15"


def test_unverified_pointers_remain_short() -> None:
    missing_note = [b for b in named() if b.text != "Note 12. Income taxes"]
    missing_end = [b for b in named() if b.text != "Operating information (unaudited)"]
    for blocks in (missing_note, missing_end, paged(55, False), named()[:16]):
        seg = segment(blocks, None)
        assert seg.status == "partial"
        assert seg.notes["status_reasons"] == ["short:7", "short:8"]
        assert seg.notes["items"]["8"]["relocation_error"]
        assert len([s for s in seg.sections if s.item == "7"]) == 1


def test_missing_opening_cannot_be_replaced_by_page_header() -> None:
    blocks = named()
    del blocks[18]
    result = segment(blocks, None)
    assert result.status == "partial"
    assert result.notes["items"]["7"]["relocation_error"] == "MD&A first subsection mismatch"
