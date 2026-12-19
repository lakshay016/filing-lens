"""Locate two known financial appendix layouts using pointers, contents and body anchors.

Ranges are zero-based block offsets into the original document, end exclusive. Only
the two explicitly referenced Items are reassigned. A missing or conflicting boundary
leaves the document untouched, so short pointers cannot pass on the strength of a TOC.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from filinglens.parse.html import Block

_MDA = "management s discussion and analysis of financial condition and results of operations"
_CONTROLS = "management s report on internal control over financial reporting"
_AUDIT = "report of independent registered public accounting firm"
_SUPPLEMENT = "supplemental information on oil and gas exploration and production activities"
_DISTRIBUTION = (
    "distribution of assets liabilities and stockholders equity interest rates "
    "and interest differentials"
)
_QUARTER = "selected quarterly financial data unaudited"

Ranges = dict[str, list[tuple[int, int]]]


def _key(text: str) -> str:
    return re.sub("[^a-z0-9]+", " ", text.lower()).strip()


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _unique(positions: list[int], label: str) -> int:
    _require(len(positions) == 1, f"expected one {label}, found {len(positions)}")
    return positions[0]


def _page(tables: Sequence[Block], title: str) -> int:
    # The columns swap in the one-column financial contents layout.
    pages = []
    for table in tables:
        for line in table.text.splitlines():
            cells = [_key(cell) for cell in line.split("|")]
            if title in cells:
                pos = cells.index(title)
                cell = cells[pos - 1] if pos else cells[-1]
                if re.fullmatch(r"\d+(?: \d+)?", cell):
                    pages.append(int(cell.split()[0]))
    return _unique(pages, f"contents page for {title}")


def _pages(text: str, verb: str) -> tuple[int, int]:
    match = re.search(rf"\b{verb} on pages (\d+) (\d+)\b", text)
    if not match:
        raise ValueError(f"no page range after {verb}")
    return int(match[1]), int(match[2])


def _page_ranges(blocks: Sequence[Block], keys: list[str], seven: str, eight: str) -> Ranges:
    first, last = _pages(seven, "appears")
    audit_page, final = _pages(eight, "appear")
    stock = keys.index("five year stock performance")
    toc = _unique(
        [i for i, b in enumerate(blocks[:stock]) if b.kind == "table" and "Introduction" in b.text],
        "financial contents",
    )
    tables = [b for b in blocks[toc:stock] if b.kind == "table"]
    _require(_page(tables, "introduction") == first, "MD&A start page mismatch")
    _require(_page(tables, _AUDIT) == audit_page, "auditor page mismatch")
    intro = "the following is management s discussion and analysis of the financial condition"
    start = _unique([i for i, k in enumerate(keys) if k.startswith(intro)], "MD&A introduction")
    heading = keys.index("introduction", start)
    forward = keys.index("forward looking statements", heading)
    controls = keys.index(_CONTROLS, forward)
    audit = keys.index(_AUDIT, controls)
    _require(stock < start < heading and heading - start <= 4, "missing MD&A opening")
    # Some pointers end immediately before the forward-looking statements page.
    forward_page = _page(tables, "forward looking statements")
    controls_page = _page(tables, _CONTROLS)
    _require(first < forward_page < controls_page < audit_page <= final, "invalid page order")
    if last + 1 == forward_page:
        end = forward
    else:
        _require(last + 1 == controls_page, "MD&A end page mismatch")
        end = controls

    distribution = _unique(
        [
            i
            for i, k in enumerate(keys)
            if k in (_DISTRIBUTION, "supplementary information " + _DISTRIBUTION)
        ],
        "distribution heading",
    )
    next_page = _page(tables, _DISTRIBUTION)
    stop = distribution
    if _QUARTER in keys or _QUARTER in eight:
        quarter = keys.index(_QUARTER, audit, distribution)
        _require(keys[quarter - 1] == "supplementary information", "quarterly heading mismatch")
        _require(_page(tables, _QUARTER) == final + 1, "quarterly page mismatch")
        if _QUARTER in eight:
            _require(f"on page {final + 1} " in eight, "quarterly reference mismatch")
            final += 1
        else:
            stop = quarter - 1
            next_page = _page(tables, _QUARTER)
    _require(next_page == final + 1, "statements end page mismatch")
    keys.index("consolidated balance sheets", audit, stop)
    return {"7": [(start, end)], "8": [(audit, stop)]}


def _named_ranges(blocks: Sequence[Block], keys: list[str], eight: str) -> Ranges:
    toc = _unique(
        [
            i
            for i, b in enumerate(blocks)
            if b.kind == "table"
            and keys[i].startswith(("financial section table of contents", "table of contents"))
            and _MDA in keys[i]
        ],
        "financial contents",
    )
    contents = keys[toc]
    _require(
        all(s in contents for s in ("frequently used terms", _CONTROLS, _AUDIT, _SUPPLEMENT)),
        "incomplete financial contents",
    )
    terms = _unique(
        [
            i
            for i, k in enumerate(keys)
            if k.startswith("listed below are definitions of several of exxonmobil s key business")
        ],
        "definitions opening",
    )
    if keys[terms - 1] == "frequently used terms":
        terms -= 1
    _require(toc < terms, "definitions before contents")
    start = keys.index(_MDA, terms)
    # Repeated MD&A page headers can survive when the first page is missing.
    opening = (
        "functional earnings" if "functional earnings" in contents else "forward looking statements"
    )
    _require(
        opening in contents and start + 1 < len(keys) and keys[start + 1].startswith(opening),
        "MD&A first subsection mismatch",
    )
    controls = keys.index(_CONTROLS, start)
    audit = keys.index(_AUDIT, controls)
    balance = keys.index("consolidated balance sheet", audit)
    supplement = keys.index(_SUPPLEMENT + " unaudited", balance)
    exhibits = keys.index("index to exhibits", supplement)
    if ("quarterly information" in eight) != ("quarterly information" in contents):
        raise ValueError("quarterly reference mismatch")
    if "quarterly information" in eight:
        keys.index("quarterly information", terms, start)
    note = re.search(r"continuing through note (\d+)\b", eight)
    if not note:
        raise ValueError("no final note number")
    before = blocks[toc].text.splitlines()
    line = next((i for i, t in enumerate(before) if _key(t).startswith(_SUPPLEMENT)), 0)
    title = _key(before[line - 1].split("|")[0]).removeprefix("note ")
    _require(line > 0 and title.startswith(note[1] + " "), "last note mismatch in contents")
    _require(
        any(k.removeprefix("note ") == title for k in keys[balance:supplement]),
        "last note not found in body",
    )
    stop = exhibits
    if "operating information" in contents:
        stop = keys.index("operating information unaudited", supplement, exhibits)
    return {"7": [(start, controls)], "8": [(terms, start), (audit, stop)]}


def locate(blocks: Sequence[Block], offset: int, seven: str, eight: str, minimum: int) -> Ranges:
    """Return absolute ranges for a supported pointer pair in the final Item."""
    seven, eight = _key(seven), _key(eight)
    tail = blocks[offset:]
    keys = [_key(b.text) for b in tail]
    if seven.startswith(
        f"reference is made to the section entitled {_MDA} in the financial section"
    ):
        _require(
            eight.startswith("reference is made to the following in the financial section")
            and all(t in eight for t in (_AUDIT, _SUPPLEMENT, "frequently used terms")),
            "incomplete financial section reference",
        )
        ranges = _named_ranges(tail, keys, eight)
    elif seven.startswith(_MDA + " entitled management s discussion and analysis"):
        _require(
            eight.startswith(
                "the consolidated financial statements together with the notes thereto "
                "and the report thereon"
            ),
            "missing financial statements reference",
        )
        ranges = _page_ranges(tail, keys, seven, eight)
    else:
        return {}
    audit = ranges["8"][-1][0]
    _require(
        keys[audit + 1].startswith("to the board of directors and shareholders"),
        "missing auditor opening",
    )
    for spans in ranges.values():
        start, end = spans[-1]
        _require(sum(len(b.text) for b in tail[start:end]) >= minimum, "short appendix body")
        _require(any(b.kind == "table" for b in tail[start:end]), "no financial tables")
    return {item: [(offset + a, offset + b) for a, b in spans] for item, spans in ranges.items()}
