"""Source-only extraction completeness check for one filing and one Item.

    uv run python scripts/check_extraction.py --accession 0000320193-22-000108 --item 1A

Checks ONE filing at a time against its own stored raw document; it never compares two
filings. It reads the stored raw file and the stored paragraphs, and reports

1. the body heading of the Item (and every other mention of it), with a pass/fail that
   the chosen heading is the body one rather than a table-of-contents entry;
2. an interior reconciliation: the Item's text is rebuilt from the raw HTML without the
   project's block extractor (lxml text in order, hidden content dropped) and cut
   without the parser: from the earliest line starting with the Item pattern
   (``item 1a``) that is followed by at least 2,000 characters before the next line
   starting with the next Item's pattern (``item 1b``), to that line. For a short
   Item 7 pointer, independently check the referenced pages or named section
   and join the pointer and body in their original order. Every stored
   paragraph is located in it in order, and every uncovered stretch longer than 40
   characters is listed and classified (heading, page number, running header/footer,
   repeated Item header, table-of-contents link text) or called "unexplained". Text
   between the raw start and the first stored paragraph is uncovered, so a parser
   section that starts late fails here as well as in the heading check.

Exit code 0 when the heading check passes, every paragraph is found in order and nothing
is unexplained; 1 otherwise. Reads settings through ``filinglens.config`` (nothing is
printed from them) and needs no network.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections import Counter, defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum

import lxml.html
import sqlalchemy as sa
from lxml import etree

from filinglens.config import get_settings
from filinglens.db.models import Filing, Paragraph
from filinglens.db.session import session_scope
from filinglens.edgar.store import raw_path, read_raw
from filinglens.parse.html import Block, extract_blocks
from filinglens.parse.items import (
    ITEM_MIN_CHARS,
    ITEM_ORDER,
    Section,
    find_candidates,
    segment,
)

MIN_STRETCH = 40
TOC_ROW_MAX_GAIN = 1000  # "little text between contents entries"
FURNITURE_MIN_REPEATS = 3
RAW_SECTION_MIN_CHARS = 2000  # a real section, not a contents entry

_BLOCK_TAGS = frozenset(
    {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "tr", "blockquote"}
    | {"pre", "center", "section", "article", "ul", "ol", "table", "body", "br", "hr"}
)
_DROP_TAGS = frozenset({"script", "style", "ix:header"})
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_ZERO_WIDTH = str.maketrans({"\u200b": None, "\u200c": None, "\u200d": None, "\ufeff": None})
_WS_RE = re.compile(r"\s+")
_PAGE_RE = re.compile(r"(?<![\w.])(?:page\s+)?\d{1,3}(?:\s+of\s+\d+)?(?![\w.])", re.IGNORECASE)
_TOC_RE = re.compile(r"table\s+of\s+contents", re.IGNORECASE)


def norm(text: str) -> str:
    """NFKC, straight quotes, no zero-width characters, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).translate(_ZERO_WIDTH)
    return _WS_RE.sub(" ", text).strip()


def words(text: str, n: int = 12) -> str:
    return " ".join(text.split()[:n])


# ------------------------------------------------------------------ raw text, no extractor


def _decode(document: bytes) -> str:
    if document.startswith(b"\xef\xbb\xbf"):
        document = document[3:]
    try:
        return document.decode("utf-8")
    except UnicodeDecodeError:
        return document.decode("latin-1")


def _is_hidden(el: etree._Element) -> bool:
    style = el.get("style")
    return style is not None and "display:none" in "".join(style.split()).lower()


class _TableEdge(Enum):
    START = "start"
    END = "end"


def _emit(el: etree._Element, out: list[str | _TableEdge | None]) -> None:
    tag = el.tag.lower() if isinstance(el.tag, str) else ""
    block = tag in _BLOCK_TAGS
    if block:
        out.append(_TableEdge.START if tag == "table" else None)
    if el.text:
        out.append(el.text)
    for child in el:
        _emit(child, out)
        if child.tail:
            out.append(child.tail)
    if block:
        out.append(_TableEdge.END if tag == "table" else None)


@dataclass(frozen=True, slots=True)
class RawText:
    text: str  # normalised lines joined by one space
    lines: tuple[str, ...]
    line_starts: frozenset[int]  # offsets in ``text`` at which a block-level line starts
    tables: tuple[tuple[int, int], ...] = ()  # innermost table ranges in the raw text


def raw_text(document: bytes) -> RawText:
    """Document text in order: drop script, style, ix:header and display:none elements."""
    text = _decode(document)
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    root = lxml.html.document_fromstring(text, parser=lxml.html.HTMLParser(huge_tree=True))
    for el in list(root.iter()):
        if el is root:
            continue
        tag = el.tag
        if not isinstance(tag, str) or tag.lower() in _DROP_TAGS or _is_hidden(el):
            el.drop_tree()  # type: ignore[attr-defined]  # keeps the tail text
    parts: list[str | _TableEdge | None] = []
    _emit(root, parts)
    lines: list[str] = []
    current: list[str] = []
    starts: set[int] = set()
    tables: list[tuple[int, int]] = []
    table_start: int | None = None
    offset = 0
    for part in [*parts, None]:
        if isinstance(part, str):
            current.append(part)
            continue
        line = norm("".join(current))
        current = []
        if line:
            starts.add(offset)
            lines.append(line)
            offset += len(line) + 1
        if part is _TableEdge.START:
            # A nested table supersedes its outer layout container.
            table_start = offset
        elif part is _TableEdge.END and table_start is not None:
            if offset > table_start:
                tables.append((table_start, offset - 1))
            table_start = None
    return RawText(" ".join(lines), tuple(lines), frozenset(starts), tuple(tables))


# ------------------------------------------------------------------ heading check


@dataclass(frozen=True, slots=True)
class Mention:
    index: int
    kind: str
    chars: int
    text: str
    chosen: bool
    gain: int | None  # characters up to the next Item candidate; None if not a candidate


@dataclass(slots=True)
class HeadingResult:
    item: str
    heading_index: int | None = None
    heading_text: str = ""
    section_chars: int = 0
    n_blocks_total: int = 0
    mentions: list[Mention] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.heading_index is not None and not self.problems


def _mentions_item(text: str, item: str) -> bool:
    return (
        re.search(rf"\bitems?\s+(?:\d{{1,2}}[abc]?\s*(?:,|and|&)\s*)*{item}\b", text, re.I)
        is not None
    )


def check_heading(blocks: Sequence[Block], section: Section | None, item: str) -> HeadingResult:
    result = HeadingResult(item=item, n_blocks_total=len(blocks))
    candidates = {c.block_index: c for c in find_candidates(blocks)}
    if section is None or section.heading_index is None:
        result.problems.append(f"no section for Item {item} in the segmentation")
        return result
    result.heading_index = section.heading_index
    result.heading_text = blocks[section.heading_index].text
    result.section_chars = section.chars
    for i, block in enumerate(blocks):
        if not _mentions_item(block.text, item):
            continue
        cand = candidates.get(i)
        result.mentions.append(
            Mention(
                i, block.kind, len(block.text), block.text, i == section.heading_index,
                cand.gain if cand else None,
            )
        )  # fmt: skip
    others = [
        c.gain for i, c in candidates.items() if i != section.heading_index and item in c.codes
    ]
    if section.chars < ITEM_MIN_CHARS:
        result.problems.append(f"chosen section has only {section.chars} characters")
    if others and max(others) > section.chars:
        result.problems.append(f"another {item} heading leads to a larger section ({max(others)})")
    for i, c in candidates.items():
        if item in c.codes and i < section.heading_index and c.gain > TOC_ROW_MAX_GAIN:
            result.problems.append(
                f"an earlier {item} heading (block {i}) has {c.gain} characters after it"
            )
    return result


# ------------------------------------------------------------------ reconciliation


@dataclass(frozen=True, slots=True)
class StoredParagraph:
    seq: int
    text: str
    is_table: bool = False
    heading_path: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Stretch:
    start: int
    length: int
    first_words: str
    classification: str  # "unexplained" or what it is


@dataclass(frozen=True, slots=True)
class NotFound:
    seq: int
    first_words: str
    reason: str  # "not found" or "out of order"


@dataclass(slots=True)
class Reconciliation:
    section_chars: int = 0
    start_note: str = ""
    end_note: str = ""
    found: int = 0
    total: int = 0
    not_found: list[NotFound] = field(default_factory=list)
    stretches: list[Stretch] = field(default_factory=list)
    short_gaps: int = 0
    short_gap_chars: int = 0
    covered_chars: int = 0
    error: str = ""

    @property
    def coverage(self) -> float:
        return self.covered_chars / self.section_chars if self.section_chars else 0.0

    @property
    def unexplained(self) -> list[Stretch]:
        return [s for s in self.stretches if s.classification.startswith("unexplained")]

    @property
    def passed(self) -> bool:
        return not self.error and not self.not_found and not self.unexplained


def _line_start_occurrences(raw: RawText, needle: str, lo: int = 0) -> list[int]:
    found: list[int] = []
    pos = raw.text.find(needle, lo)
    while pos != -1:
        if pos in raw.line_starts:
            found.append(pos)
        pos = raw.text.find(needle, pos + 1)
    return found


def _table_key(text: str) -> str:
    """Join split currency, accounting and percentage affixes, keeping cell values intact."""
    text = re.sub(r"(?<!\S)([$(]) +", r"\1", text)
    return re.sub(r" +([)%]+)(?!\S)", r"\1", text)


def _raw_table_key(raw: RawText, start: int, end: int) -> str:
    """The renderer uses an em dash for dash-only values. Never change a signed number."""

    def dash(match: re.Match[str]) -> str:
        if start + match.start() in raw.line_starts and (
            start + match.end() == end or start + match.end() + 1 in raw.line_starts
        ):
            return match[1] + "\u2014"
        return match[0]

    text = re.sub(r"(?<!\S)(\$?)[\u2013\u2014-]+(?!\S)", dash, raw.text[start:end])
    return _table_key(text)


def _table_index(raw: RawText, start: int, end: int) -> dict[str, deque[tuple[int, int]]]:
    index: dict[str, deque[tuple[int, int]]] = defaultdict(deque)
    for a, b in raw.tables:
        if start <= a and b <= end:
            index[_raw_table_key(raw, a, b)].append((a - start, b - start))
    return index


def _match_table(
    text: str,
    block: Block | None,
    index: dict[str, deque[tuple[int, int]]],
    cursor: int,
) -> list[tuple[int, int]] | None:
    # Only discount a caption explicitly copied by the parser from a preceding block.
    # Match the stored payload, including row and cell separators, before comparing
    # with the independent raw span. No token search or alphanumeric-only fallback.
    if block is None:
        return None
    expected = f"{block.caption}\n{block.text}" if block.caption else block.text
    if text != expected:
        return None
    spans = index.get(_table_key(norm(block.text.replace(" | ", " "))))
    if not spans or spans[0][0] < cursor:
        return None
    return [spans.popleft()]


def _locate(section: str, text: str, cursor: int) -> list[tuple[int, int]] | None:
    """Intervals of ``section`` (at or after ``cursor``) holding ``text``, or None."""
    i = section.find(text, cursor)
    if i != -1:
        return [(i, i + len(text))]
    ws = text.split(" ")
    pos, w = cursor, 0
    spans: list[tuple[int, int]] = []
    while w < len(ws):  # a glued paragraph: locate its parts one after another
        lo, hi = 0, len(ws) - w
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if section.find(" ".join(ws[w : w + mid]), pos) != -1:
                lo = mid
            else:
                hi = mid - 1
        if lo == 0:
            spans = []
            break
        chunk = " ".join(ws[w : w + lo])
        i = section.find(chunk, pos)
        spans.append((i, i + len(chunk)))
        pos, w = i + len(chunk), w + lo
    if spans:
        return spans
    return None


def _merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _furniture(lines: Sequence[str]) -> list[re.Pattern[str]]:
    # Repeated table notes are evidence even if the only difference is a number.
    note = re.compile(r"^(?:\(\d+\)|sources?\s*:|notes?\s*:)", re.I)
    counts = Counter(
        re.sub(r"\d+", "#", line) for line in lines if len(line) <= 200 and not note.match(line)
    )
    patterns: list[re.Pattern[str]] = []
    for masked, n in sorted(counts.items(), key=lambda kv: -len(kv[0])):
        if n >= FURNITURE_MIN_REPEATS and re.search(r"[A-Za-z]", masked):
            body = r"\d+".join(map(re.escape, masked.split("#")))
            patterns.append(re.compile(r"(?<!\w)" + body + r"(?!\w)"))
    return patterns


def _item_re(code: str) -> re.Pattern[str]:
    """The Item heading pattern for one code, e.g. ``item\\s*1a\\b``, case-insensitive."""
    return re.compile(rf"item\s*{re.escape(code)}\b", re.IGNORECASE)


def raw_bounds(raw: RawText, item: str) -> tuple[int, int, int, str, str] | str:
    """Start, end, heading-line length and notes of the Item in the raw text, or an error.

    Independent of the parser: among lines starting with the Item pattern, the section
    starts at the earliest one followed by at least ``RAW_SECTION_MIN_CHARS`` characters
    before the next line starting with the next Item's pattern, and ends there.
    Contents entries are close together and do not qualify; repeated page headers inside
    the section come later than the start.
    """
    code = item.upper()
    if code not in ITEM_ORDER or code == ITEM_ORDER[-1]:
        return f"no next Item after {item!r} to end the section"
    nxt = ITEM_ORDER[ITEM_ORDER.index(code) + 1]
    line_len: dict[int, int] = {}
    offset = 0
    for line in raw.lines:
        line_len[offset] = len(line)
        offset += len(line) + 1

    def line_starts(pattern: re.Pattern[str]) -> list[int]:
        return [m.start() for m in pattern.finditer(raw.text) if m.start() in raw.line_starts]

    starts, ends = line_starts(_item_re(code)), line_starts(_item_re(nxt))
    if not starts:
        return f"no line starting with Item {code} in the raw text"
    for n, a in enumerate(starts):
        b = next((e for e in ends if e > a), None)
        if b is None:
            return f"no line starting with Item {nxt} after Item {code} occurrence {n + 1}"
        if b - a >= RAW_SECTION_MIN_CHARS:
            note = (
                f"Item {code} line occurrence {n + 1} of {len(starts)}, the first followed "
                f"by {RAW_SECTION_MIN_CHARS}+ characters before Item {nxt}"
            )
            return a, b, line_len.get(a, 0), note, f"first Item {nxt} line after it"
    return f"no Item {code} line is followed by {RAW_SECTION_MIN_CHARS}+ characters"


def _classify(
    gap: str,
    furniture: Sequence[re.Pattern[str]],
    headings: Sequence[str],
    item_pattern: re.Pattern[str] | None = None,
) -> str:
    # A heading can be part of a longer footer or vice versa. Match the original
    # gap once per pattern, then prefer the longest match at each start. Never
    # create new matches by stripping words from the middle of the source.
    matches: list[tuple[int, int, str]] = []

    def collect(label: str, pattern: re.Pattern[str]) -> None:
        matches.extend((m.start(), m.end(), label) for m in pattern.finditer(gap))

    if item_pattern is not None:
        collect("repeated Item header", item_pattern)
    risk_section = item_pattern is not None and item_pattern.fullmatch("Item 1A")
    for heading in headings:
        if heading not in gap or (risk_section and heading.endswith(".")):
            continue
        collect("heading", re.compile(r"(?<!\w)" + re.escape(heading) + r"(?!\w)"))
    for pattern in furniture:
        collect("running header/footer", pattern)
    collect("table-of-contents link text", _TOC_RE)
    collect("page number", _PAGE_RE)
    seen: list[str] = []
    remaining = []
    cursor = 0
    for start, end, label in sorted(matches, key=lambda m: (m[0], -m[1])):
        if start < cursor:
            continue
        remaining.append(gap[cursor:start])
        cursor = end
        if label not in seen:
            seen.append(label)
    remaining.append(gap[cursor:])
    left = re.sub(r"[\W_]+", " ", " ".join(remaining)).strip()
    if left:
        return f"unexplained (after removing {', '.join(seen) or 'nothing'}: {words(left)!r})"
    return ", ".join(seen) if seen else "unexplained"


def _referenced_mdna(raw: RawText) -> RawText | None:
    """Rebuild the short Item 7 pointer plus the separately printed financial section.

    Use the original lines, never the parser's proposed ranges. Require a single
    supported reference and target. Keep the table offsets relative to the joined text.
    """
    lines = raw.lines
    pointers = [
        i
        for i, line in enumerate(lines[:-1])
        if _item_re("7").match(line)
        and re.match(
            r"Reference is made to the section entitled .Management's Discussion"
            r"|Management's discussion and analysis of financial condition.*appears on pages",
            lines[i + 1],
            re.I,
        )
    ]
    if len(pointers) != 1:
        return None
    p = pointers[0]
    q = next((i for i in range(p + 2, len(lines)) if _item_re("7A").match(lines[i])), None)
    if q is None or len(" ".join(lines[p:q])) >= RAW_SECTION_MIN_CHARS:
        return None
    pointer = lines[p + 1]
    pages = re.search(r"appears on pages (\d+)[\u2013-](\d+)", pointer, re.I)
    if pages:
        starts = [
            i
            for i in range(q, len(lines) - 1)
            if lines[i].lower() == "management's discussion and analysis"
            and lines[i + 1].lower().startswith("the following is management's discussion")
            and lines[i - 1] == str(int(pages[1]) - 1)
        ]
    elif "in the financial section of this report" in pointer.lower():
        title = (
            "MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"
        )
        starts = [
            i
            for i in range(q, len(lines) - 1)
            if lines[i] == title
            and lines[i + 1] in ("FUNCTIONAL EARNINGS", "FORWARD-LOOKING STATEMENTS")
            and "FINANCIAL SECTION" in lines[q:i]
        ]
    else:
        return None
    if len(starts) != 1:
        return None
    start = starts[0]
    stop = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i].lower()
            == "management's report on internal control over financial reporting"
        ),
        None,
    )
    if stop is None:
        return None
    if pages:
        # Only include forward-looking statements when inside the referenced pages.
        last = pages[2]
        if last not in lines[stop - 2 : stop]:
            ends = [
                i
                for i in range(start, stop)
                if lines[i] == "FORWARD-LOOKING STATEMENTS" and last in lines[i - 2 : i]
            ]
            if len(ends) != 1:
                return None
            stop = ends[0]
    if len(" ".join(lines[start:stop])) < RAW_SECTION_MIN_CHARS:
        return None
    offsets = sorted(raw.line_starts)
    delta = offsets[start] - offsets[q]
    tables = tuple(
        (a - delta, b - delta) for a, b in raw.tables if offsets[start] <= a < b <= offsets[stop]
    )
    combined = lines[p:q] + lines[start:stop]
    base = offsets[p]
    starts_raw = offsets[p:q] + [x - delta for x in offsets[start:stop]]
    return RawText(
        " ".join(combined),
        combined,
        frozenset(x - base for x in starts_raw),
        tuple((a - base, b - base) for a, b in tables),
    )


def reconcile(
    raw: RawText,
    blocks: Sequence[Block],
    sections: Sequence[Section],
    section: Section,
    stored: Sequence[StoredParagraph],
    min_stretch: int = MIN_STRETCH,
) -> Reconciliation:
    """Locate the stored paragraphs in the raw Item text cut by ``raw_bounds``.

    Raw boundaries are independent of the parser. Parser blocks supply heading
    and table metadata for the original and any referenced section.
    """
    item_blocks = [
        b for part in sections if part.item == section.item for b in blocks[part.start : part.end]
    ]
    rec = Reconciliation(total=len(stored))
    bounds = raw_bounds(raw, section.item)
    if isinstance(bounds, str) and section.item == "7":
        joined = _referenced_mdna(raw)
        if joined is not None:
            raw = joined
            bounds = (
                0,
                len(raw.text),
                len(raw.lines[0]),
                "Item 7 reference and MD&A",
                "end of referenced MD&A",
            )
    if isinstance(bounds, str):
        rec.error = bounds
        return rec
    start, end, heading_len, rec.start_note, rec.end_note = bounds
    s = raw.text[start:end].rstrip()
    rec.section_chars = len(s)

    # Everything from the raw heading line on must be covered by stored paragraphs (or be
    # classified), so a parser section that starts late leaves an uncovered stretch.
    intervals: list[tuple[int, int]] = [(0, heading_len)]
    cursor = heading_len
    # Microsoft prints a bare page header directly before the full body heading.
    # Account for the complete heading only when it is the next exact raw line.
    if section.heading_index is not None and _item_re(section.item).fullmatch(s[:heading_len]):
        title = norm(blocks[section.heading_index].text)
        title_end = heading_len + 1 + len(title)
        if s.startswith(title, heading_len + 1) and start + title_end + 1 in raw.line_starts:
            intervals.append((heading_len + 1, title_end))
            cursor = title_end
    table_index = _table_index(raw, start, end)
    table_blocks = (b for b in item_blocks if b.kind == "table")
    prev_path: tuple[str, ...] = ()
    for p in sorted(stored, key=lambda x: x.seq):
        text = norm(p.text)
        if p.is_table:
            spans = _match_table(p.text, next(table_blocks, None), table_index, cursor)
        else:
            spans = _locate(s, text, cursor)
        if spans is None:
            earlier = s.find(text, 0) if text else -1
            reason = "out of order" if 0 <= earlier < cursor else "not found"
            rec.not_found.append(NotFound(p.seq, words(text), reason))
            continue
        common = 0
        while common < min(len(prev_path), len(p.heading_path)) and (
            prev_path[common] == p.heading_path[common]
        ):
            common += 1
        window_start = cursor
        for h in p.heading_path[common:]:
            ht = norm(h)
            at = s.find(ht, window_start, spans[0][0]) if ht else -1
            if at != -1:
                intervals.append((at, at + len(ht)))
                window_start = at + len(ht)
        prev_path = p.heading_path
        intervals += spans
        cursor = spans[-1][1]
        rec.found += 1

    if next(table_blocks, None) is not None:
        rec.error = "missing stored table paragraph"

    merged = _merge(intervals)
    rec.covered_chars = sum(b - a for a, b in merged)
    heading_texts = sorted({norm(b.text) for b in item_blocks
                            if b.kind == "heading" and b.text.strip()})  # fmt: skip
    furniture = _furniture(raw.lines)
    gaps: list[tuple[int, int]] = []
    last = 0
    for a, b in [*merged, (len(s), len(s))]:
        if a > last:
            gaps.append((last, a))
        last = max(last, b)
    for a, b in gaps:
        gap = s[a:b].strip()
        if not gap:
            continue
        if len(gap) <= min_stretch:
            rec.short_gaps += 1
            rec.short_gap_chars += len(gap)
            continue
        rec.stretches.append(
            Stretch(
                a, len(gap), words(gap),
                _classify(gap, furniture, heading_texts, _item_re(section.item)),
            )
        )  # fmt: skip
    return rec


# ------------------------------------------------------------------ top level


@dataclass(slots=True)
class Report:
    accession: str
    item: str
    heading: HeadingResult
    recon: Reconciliation

    @property
    def passed(self) -> bool:
        return self.heading.passed and self.recon.passed


def analyse(
    document: bytes, stored: Sequence[StoredParagraph], item: str, accession: str = ""
) -> Report:
    blocks = extract_blocks(document)
    seg = segment(blocks, None)
    section = next(
        (s for s in seg.sections if s.item == item and s.heading_index is not None), None
    )
    heading = check_heading(blocks, section, item)
    if section is None:
        return Report(accession, item, heading, Reconciliation(error="no section to reconcile"))
    recon = reconcile(raw_text(document), blocks, seg.sections, section, stored)
    return Report(accession, item, heading, recon)


def render(report: Report) -> str:
    h, r = report.heading, report.recon
    out = [f"Extraction completeness: {report.accession} Item {report.item}", "", "1. Body heading"]
    if h.heading_index is not None:
        out.append(
            f"  chosen: block {h.heading_index} of {h.n_blocks_total}: {h.heading_text!r}; "
            f"section {h.section_chars} characters"
        )
    out.append("  every block mentioning the Item:")
    for m in h.mentions:
        gain = "-" if m.gain is None else str(m.gain)
        mark = "CHOSEN" if m.chosen else "      "
        out.append(f"    {mark} block {m.index:>4} {m.kind:<7} {m.chars:>5} chars, "
                   f"text after it {gain:>6}: {words(m.text, 14)!r}")  # fmt: skip
    out.append(
        f"  result: {'PASS' if h.passed else 'FAIL'}" + "".join(f"\n    - {p}" for p in h.problems)
    )
    out += ["", "2. Interior reconciliation"]
    if r.error:
        out.append(f"  ERROR: {r.error}")
    else:
        out += [
            f"  raw section: {r.section_chars} characters ({r.start_note}; end: {r.end_note})",
            f"  paragraphs found in order: {r.found} / {r.total}",
            f"  coverage: {100 * r.coverage:.2f}% ({r.covered_chars} / {r.section_chars})",
            f"  uncovered gaps of {MIN_STRETCH} characters or fewer: {r.short_gaps} "
            f"({r.short_gap_chars} characters)",
        ]
        for nf in r.not_found:
            out.append(f"  paragraph seq {nf.seq} {nf.reason}: {nf.first_words!r}")
        out.append(f"  uncovered stretches over {MIN_STRETCH} characters: {len(r.stretches)}")
        for st in r.stretches:
            out.append(
                f"    at {st.start}, {st.length} chars, {st.classification}: {st.first_words!r}"
            )
    out += ["", f"OVERALL: {'PASS' if report.passed else 'FAIL'}"]
    return "\n".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument("--accession", required=True)
    parser.add_argument("--item", required=True)
    args = parser.parse_args(argv)
    item = args.item.upper()
    with session_scope() as session:
        filing = session.scalars(
            sa.select(Filing).where(Filing.accession == args.accession)
        ).first()
        if filing is None:
            print(f"no filing with accession {args.accession}", file=sys.stderr)
            return 2
        path = raw_path(
            get_settings().data_dir, filing.cik, filing.accession, filing.primary_document
        )
        rows = session.scalars(
            sa.select(Paragraph)
            .where(Paragraph.filing_id == filing.id, Paragraph.item == item)
            .order_by(Paragraph.seq)
        ).all()
        stored = [StoredParagraph(p.seq, p.text, p.is_table, tuple(p.heading_path)) for p in rows]
    report = analyse(read_raw(path), stored, item, args.accession)
    print(render(report))
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
