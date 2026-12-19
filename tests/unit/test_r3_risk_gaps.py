"""Source fidelity when risk titles precede subheadings or navigation links repeat."""

from scripts import check_extraction as ce

from filinglens.parse.html import extract_blocks
from filinglens.parse.items import segment
from filinglens.parse.paragraphs import build_paragraphs

TITLE = "Abuse of our services could reduce our users' trust."
BODY = "Our services depend on continued trust and user engagement. " * 40


def document(item: str = "1A", title: str = TITLE) -> bytes:
    return (
        f"<html><body><p>Item {item}. Risks</p><p><b>PLATFORM RISKS</b></p>"
        f"<p><b>{title}</b></p><p><b><i>Professional services</i></b></p>"
        f"<p>{BODY}</p><p>Item 1B. Comments</p><p>None.</p></body></html>"
    ).encode()


def stored(doc: bytes, item: str = "1A") -> list[ce.StoredParagraph]:
    blocks = extract_blocks(doc)
    return [
        ce.StoredParagraph(p.seq, p.text, p.is_table, p.heading_path)
        for p in build_paragraphs(blocks, segment(blocks, None))
        if p.item == item
    ]


def test_orphan_risk_title_is_compared_and_required_by_source_check() -> None:
    doc = document()
    rows = stored(doc)
    assert [row.text for row in rows] == [TITLE, BODY.strip()]
    assert rows[0].heading_path == ("PLATFORM RISKS",)
    assert rows[1].heading_path == ("PLATFORM RISKS", "Professional services")
    assert ce.analyse(doc, rows, "1A").passed
    assert ce.analyse(doc, rows[1:], "1A").recon.unexplained


def test_other_items_and_category_labels_do_not_gain_paragraphs() -> None:
    assert [p.text for p in stored(document("1"), "1")] == [BODY.strip()]
    assert [p.text for p in stored(document(title="Services and products"))] == [BODY.strip()]


def test_repeated_navigation_links_must_match_in_full() -> None:
    gap = "21 Table of Contents Financial Table of Contents"
    furniture = ce._furniture(["Financial Table of Contents", "Table of Contents"] * 5)
    assert not ce._classify(gap, furniture, []).startswith("unexplained")
    assert ce._classify(gap, [], []).startswith("unexplained")
    assert ce._classify(gap + " Risk of loss", furniture, []).startswith("unexplained")
    assert ce._classify("loss", ce._furniture(list("los") * 5), []).startswith("unexplained")


def test_heading_matched_before_short_repeated_label() -> None:
    heading = "Financial Requirements and Other Commitments"
    gap = "49 PART II Item 7 " + heading
    furniture = ce._furniture(["Other", "PART II"] * 5)
    result = ce._classify(gap, furniture, [heading], ce._item_re("7"))
    assert "heading" in result and not result.startswith("unexplained")


def test_short_heading_cannot_split_longer_repeated_footer() -> None:
    footer = "Example Bank & Co./2025 Form 10-K"
    furniture = ce._furniture([footer, "Governance and oversight"] * 4)
    gap = f"{footer} 54 Governance and oversight"
    headings = ["Example Bank", "Governance"]
    assert ce._classify(gap, furniture, headings) == "running header/footer, page number"
    assert ce._classify(gap + " Omitted title", furniture, headings).startswith("unexplained")
    assert ce._classify(gap, [], headings).startswith("unexplained")


def test_removing_a_heading_cannot_join_fragments_into_a_footer() -> None:
    furniture = ce._furniture(["Example Bank"] * 5)
    assert ce._classify("Example Heading Bank", furniture, ["Heading"]).startswith("unexplained")
