"""Source checks for captions, table boundaries, financial notation and Item 7 headings."""

from dataclasses import replace

import pytest
from scripts import check_extraction as ce

from filinglens.parse.paragraphs import build_paragraphs

CAPTION = "The following figures compare our results year over year."
TABLE = (
    "<table><tr><td>Sales</td><td>$</td><td>1,200.00</td><td>(8</td><td>)%</td></tr>"
    "<tr><td>Cost</td><td>$</td><td>100</td><td>25</td><td>%</td></tr></table>"
)
TITLE = "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS"


def document(table: str = TABLE, header: str = "") -> bytes:
    opening = "We review each operating business and its market conditions annually. " * 36
    return (
        f"<html><body>{header}<p><b>{TITLE}</b></p><p>{opening}</p><p>{CAPTION}</p>"
        f"{table}<p><b>Item 7A. Market Risk</b></p><p>None.</p></body></html>"
    ).encode()


def stored(doc: bytes) -> list[ce.StoredParagraph]:
    blocks = ce.extract_blocks(doc)
    return [
        ce.StoredParagraph(p.seq, p.text, p.is_table, p.heading_path)
        for p in build_paragraphs(blocks, ce.segment(blocks, None))
        if p.item == "7"
    ]


def test_only_repeated_caption_discounted() -> None:
    doc = document()
    paragraphs = stored(doc)
    assert paragraphs[-2].text == CAPTION
    assert paragraphs[-1].text == CAPTION + "\nSales | $1,200.00 | (8)%\nCost | $100 | 25%"
    report = ce.analyse(doc, paragraphs, "7")
    assert report.passed and report.recon.coverage > 0.99
    paragraphs[-1] = replace(paragraphs[-1], text=paragraphs[-1].text.replace(CAPTION, "Other"))
    assert not ce.analyse(doc, paragraphs, "7").passed


@pytest.mark.parametrize(
    ("before", "after"),
    [("$", "€"), (")%", ")"), ("(8)%", "8%"), ("1,200.00", "1,20000"), ("25%", "25")],
)
def test_raw_disagrees_even_when_stored_matches_parser(before: str, after: str) -> None:
    doc = document()
    blocks = ce.extract_blocks(doc)
    sections = ce.segment(blocks, None).sections
    section = next(s for s in sections if s.item == "7")
    i = next(i for i, b in enumerate(blocks) if b.kind == "table")
    blocks[i] = replace(blocks[i], text=blocks[i].text.replace(before, after))
    paragraphs = stored(doc)
    p = paragraphs[-1]
    paragraphs[-1] = replace(p, text=p.text.replace(before, after))
    result = ce.reconcile(ce.raw_text(doc), blocks, sections, section, paragraphs)
    assert not result.passed
    assert result.not_found[0].seq == p.seq


def test_short_missing_last_table_fails() -> None:
    doc = document("<table><tr><td>1</td><td>2</td><td>3</td><td>4</td></tr></table>")
    paragraphs = stored(doc)
    assert paragraphs[-1].is_table
    assert not ce.analyse(doc, paragraphs[:-1], "7").passed


def test_table_order_and_duplicates() -> None:
    doc = document(TABLE + TABLE.replace("25", "12"))
    paragraphs = stored(doc)
    assert ce.analyse(doc, paragraphs, "7").passed
    first, second = paragraphs[-2:]
    paragraphs[-2:] = [replace(first, text=second.text), replace(second, text=first.text)]
    assert not ce.analyse(doc, paragraphs, "7").passed


def test_nested_layout_preserves_raw_ranges() -> None:
    raw = ce.raw_text(f"<body><table><tr><td>Intro{TABLE}End</td></tr></table></body>".encode())
    assert len(raw.tables) == 1
    a, b = raw.tables[0]
    assert raw.text[a:b] == "Sales $ 1,200.00 (8 )% Cost $ 100 25 %"
    assert raw.text == "Intro " + raw.text[a:b] + " End"


def test_exact_title_after_bare_running_header() -> None:
    doc = document(header="<p>Item 7</p>")
    blocks = ce.extract_blocks(doc)
    # Simulate a repeated header removed by the segmentation step.
    blocks = [b for b in blocks if b.text != "Item 7"]
    sections = ce.segment(blocks, None).sections
    section = next(s for s in sections if s.item == "7")
    paragraphs = stored(document())
    report = ce.reconcile(ce.raw_text(doc), blocks, sections, section, paragraphs)
    assert report.passed
    altered = doc.replace(TITLE.encode(), b"ITEM 7. EXTRA UNACCOUNTED SUBSTANTIVE LANGUAGE " * 3)
    assert not ce.reconcile(ce.raw_text(altered), blocks, sections, section, paragraphs).passed


def test_normalize_only_dash_values_and_preserve_negative_signs() -> None:
    doc = document(
        TABLE.replace("25</td><td>%", "-25</td><td>%</td><td>-</td><td>$</td><td>\u2013")
    )
    paragraphs = stored(doc)
    assert "-25% | — | $—" in paragraphs[-1].text
    assert ce.analyse(doc, paragraphs, "7").passed
    raw = ce.raw_text(b"<table><tr><td>- 42</td><td>-12</td><td>-</td></tr></table>")
    assert ce._raw_table_key(raw, *raw.tables[0]) == "- 42 -12 —"


@pytest.mark.parametrize("label", ["(1)", "Source:", "Note:"])
def test_omitted_repeated_table_note_is_an_unexplained_gap(label: str) -> None:
    note = f"{label} Revenue includes the effect of changes in foreign exchange rates."
    doc = document((TABLE + f"<p>{note}</p>") * 3)
    rows = stored(doc)
    assert ce.analyse(doc, rows, "7").passed
    rows.remove(next(p for p in rows if p.text == note))
    result = ce.analyse(doc, rows, "7")
    assert not result.passed and result.recon.unexplained
