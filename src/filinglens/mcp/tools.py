"""The four MCP tools as plain functions returning JSON-ready dicts (brief R3a, SPEC §8.7).

Every function validates its inputs itself, reads stored rows only (never re-runs the
aligner), cites every passage and reports coverage explicitly. The MCP wiring in
``server.py`` only converts these dicts to JSON and errors to tool errors.

Served corpus: the companies of one universe (default ``t1_rag``), original 10-Ks
(``align.store.FORMS``), one filing per fiscal year chosen by the same rule as
``align.store.company_pairs`` (earliest accepted), fiscal years within the universe's
range. Search and comparison take Item ``1A`` or ``7``.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, cast

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.align.store import FORMS, company_pairs
from filinglens.db.models import AlignmentEdge, AlignmentPair, Company, Filing, Paragraph
from filinglens.edgar.universe import Universe
from filinglens.mcp import ToolInputError
from filinglens.mcp.history import Direction, PairState, StoredEdge, Walk, walk
from filinglens.mcp.refs import PassageRef, hash_matches, make_ref, parse_ref, sec_url
from filinglens.mcp.search import SEARCH_ITEMS, FilingKey, IndexCache, query_terms
from filinglens.parse.items import FRONT, item_status
from filinglens.versions import ALIGNER_VERSION, PARSER_VERSION

ITEMS = SEARCH_ITEMS  # ("1A", "7")
LABELS = (
    "unchanged",
    "rollforward",
    "modified",
    "moved",
    "split",
    "merged",
    "added",
    "deleted",
)
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
MAX_YEARS = 12
MAX_CONTEXT = 3
MAX_QUERY_CHARS = 500
MAX_PASSAGE_CHARS = 4000
CURSOR_VERSION = 1


# --------------------------------------------------------------------------- context


SessionFactory = Callable[[], AbstractContextManager[Session]]


@dataclass(frozen=True, slots=True)
class CompanyInfo:
    cik: int
    name: str
    ticker: str | None


@dataclass(frozen=True, slots=True)
class FilingInfo:
    id: int
    cik: int
    accession: str
    form: str
    fiscal_year: int
    period_of_report: dt.date
    accepted_at: dt.datetime | None
    primary_document: str
    fetch_status: str
    parse_status: str | None
    parse_notes: dict[str, Any]
    parser_version: str | None


@dataclass(frozen=True, slots=True)
class ParaRow:
    id: int
    filing_id: int
    item: str
    seq: int
    heading_path: tuple[str, ...]
    text: str
    is_table: bool
    exact_hash: str


@dataclass
class ToolContext:
    """What the tools need: the served universe and a read-only session factory."""

    universe: Universe
    sessions: SessionFactory
    index_cache: IndexCache = field(default_factory=IndexCache)
    _companies: dict[int, CompanyInfo] | None = None

    @property
    def year_min(self) -> int:
        return self.universe.fiscal_year_min

    @property
    def year_max(self) -> int:
        if self.universe.fiscal_year_max is not None:
            return self.universe.fiscal_year_max
        return dt.date.today().year

    def companies(self, session: Session) -> dict[int, CompanyInfo]:
        if self._companies is None:
            self._companies = _load_companies(session, self.universe)
        return self._companies


def _load_companies(session: Session, universe: Universe) -> dict[int, CompanyInfo]:
    """Universe companies: its explicit CIKs plus companies whose stored ticker it lists."""
    rows = session.execute(sa.select(Company.cik, Company.name, Company.ticker)).all()
    tickers = {t.upper() for t in universe.tickers}
    wanted = set(universe.ciks)
    out: dict[int, CompanyInfo] = {}
    for cik, name, ticker in rows:
        stored = (ticker or "").strip().upper()
        if int(cik) in wanted or (stored and stored in tickers):
            out[int(cik)] = CompanyInfo(int(cik), str(name), stored or None)
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------- validation


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_limit(limit: object) -> int:
    if not _is_int(limit) or not 1 <= cast(int, limit) <= MAX_LIMIT:
        raise ToolInputError(f"limit must be an integer from 1 to {MAX_LIMIT}")
    return cast(int, limit)


def validate_item(item: object) -> str:
    if not isinstance(item, str) or item.strip().upper() not in ITEMS:
        raise ToolInputError(f"item must be one of {', '.join(ITEMS)}; got {item!r}")
    return item.strip().upper()


def validate_fiscal_year(ctx: ToolContext, value: object, name: str = "fiscal_year") -> int:
    if not _is_int(value) or not ctx.year_min <= cast(int, value) <= ctx.year_max:
        raise ToolInputError(
            f"{name} must be an integer from {ctx.year_min} to {ctx.year_max}; got {value!r}"
        )
    return cast(int, value)


def validate_fiscal_years(ctx: ToolContext, values: object) -> list[int] | None:
    if values is None:
        return None
    if not isinstance(values, list | tuple) or not 1 <= len(values) <= MAX_YEARS:
        raise ToolInputError(f"fiscal_years must be a list of 1 to {MAX_YEARS} integers")
    return sorted({validate_fiscal_year(ctx, v, "each fiscal year") for v in values})


def validate_labels(values: object) -> list[str] | None:
    if values is None:
        return None
    if not isinstance(values, list | tuple) or not 1 <= len(values) <= len(LABELS):
        raise ToolInputError(f"labels must be a list drawn from {', '.join(LABELS)}")
    out = set()
    for v in values:
        if not isinstance(v, str) or v not in LABELS:
            raise ToolInputError(f"unknown label {v!r}; labels are {', '.join(LABELS)}")
        out.add(v)
    return [label for label in LABELS if label in out]


def validate_query(query: object) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ToolInputError("query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise ToolInputError(f"query is longer than {MAX_QUERY_CHARS} characters")
    if not query_terms(query):
        raise ToolInputError("query has no searchable words (only stopwords or punctuation)")
    return query.strip()


def resolve_company(ctx: ToolContext, session: Session, company: object) -> CompanyInfo:
    """A ticker or CIK of a universe company; nothing else is accepted."""
    if _is_int(company):
        company = str(company)
    if not isinstance(company, str) or not company.strip() or len(company) > 20:
        raise ToolInputError("company must be a ticker (e.g. 'KO') or a CIK (e.g. '21344')")
    key = company.strip().upper()
    served = ctx.companies(session)
    if key.isdigit():
        found = served.get(int(key))
    else:
        exact = [c for c in served.values() if c.ticker == key]
        base = [c for c in served.values() if c.ticker and c.ticker.split("-")[0] == key]
        found = exact[0] if exact else (base[0] if len(base) == 1 else None)
    if found is None:
        raise ToolInputError(
            f"unknown company {company!r}: not in universe {ctx.universe.name}; "
            "pass the ticker or CIK of a served company"
        )
    return found


# --------------------------------------------------------------------------- cursors


def _params_digest(params: dict[str, Any]) -> str:
    blob = json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def encode_cursor(offset: int, params: dict[str, Any]) -> str:
    payload = {"v": CURSOR_VERSION, "o": offset, "p": _params_digest(params)}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: object, params: dict[str, Any]) -> int:
    """Offset encoded in ``cursor``; rejects a cursor made for different parameters."""
    if cursor is None:
        return 0
    if not isinstance(cursor, str) or not cursor or len(cursor) > 200:
        raise ToolInputError("cursor must be the next_cursor string of an earlier response")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        payload = json.loads(raw)
        version, offset, digest = payload["v"], payload["o"], payload["p"]
    except (binascii.Error, ValueError, TypeError, KeyError) as exc:
        raise ToolInputError("cursor is malformed") from exc
    if version != CURSOR_VERSION or not _is_int(offset) or offset < 0:
        raise ToolInputError("cursor is malformed")
    if digest != _params_digest(params):
        raise ToolInputError(
            "cursor was issued for a different request; repeat the original parameters "
            "or drop the cursor"
        )
    return cast(int, offset)


def _page[T](
    rows: Sequence[T], offset: int, limit: int, params: dict[str, Any]
) -> tuple[list[T], str | None]:
    page = list(rows[offset : offset + limit])
    end = offset + limit
    return page, (encode_cursor(end, params) if end < len(rows) else None)


# --------------------------------------------------------------------------- loading


def _acceptance_key(f: FilingInfo) -> tuple[bool, float, str]:
    # same rule as align.store.company_pairs: earliest accepted wins
    return (f.accepted_at is None, f.accepted_at.timestamp() if f.accepted_at else 0.0, f.accession)


def _filing_info(f: Filing) -> FilingInfo:
    assert f.fiscal_year is not None and f.period_of_report is not None
    return FilingInfo(
        id=int(f.id),
        cik=int(f.cik),
        accession=str(f.accession),
        form=str(f.form),
        fiscal_year=int(f.fiscal_year),
        period_of_report=f.period_of_report,
        accepted_at=f.accepted_at,
        primary_document=str(f.primary_document),
        fetch_status=str(f.fetch_status),
        parse_status=f.parse_status,
        parse_notes=dict(f.parse_notes or {}),
        parser_version=f.parser_version,
    )


def served_filings(
    ctx: ToolContext, session: Session, ciks: Sequence[int]
) -> dict[int, dict[int, FilingInfo]]:
    """cik -> fiscal year -> the served filing (one per fiscal year)."""
    if not ciks:
        return {}
    rows = session.scalars(
        sa.select(Filing).where(
            Filing.cik.in_(list(ciks)),
            Filing.form.in_(FORMS),
            Filing.fiscal_year.is_not(None),
            Filing.period_of_report.is_not(None),
        )
    ).all()
    groups: dict[tuple[int, int], list[FilingInfo]] = {}
    for row in rows:
        info = _filing_info(row)
        groups.setdefault((info.cik, info.fiscal_year), []).append(info)
    out: dict[int, dict[int, FilingInfo]] = {}
    for (cik, year), group in sorted(groups.items()):
        if ctx.year_min <= year <= ctx.year_max:
            out.setdefault(cik, {})[year] = min(group, key=_acceptance_key)
    return out


def _load_paras(session: Session, ids: Sequence[int]) -> dict[int, ParaRow]:
    if not ids:
        return {}
    rows = session.execute(
        sa.select(
            Paragraph.id,
            Paragraph.filing_id,
            Paragraph.item,
            Paragraph.seq,
            Paragraph.heading_path,
            Paragraph.text,
            Paragraph.is_table,
            Paragraph.exact_hash,
        ).where(Paragraph.id.in_(sorted(set(ids))))
    ).all()
    return {int(r.id): _para_row(r) for r in rows}


def _para_row(r: Any) -> ParaRow:
    return ParaRow(
        id=int(r.id),
        filing_id=int(r.filing_id),
        item=str(r.item),
        seq=int(r.seq),
        heading_path=tuple(r.heading_path or ()),
        text=str(r.text),
        is_table=bool(r.is_table),
        exact_hash=str(r.exact_hash).strip(),
    )


def _filings_by_id(session: Session, ids: Sequence[int]) -> dict[int, FilingInfo]:
    if not ids:
        return {}
    rows = session.scalars(sa.select(Filing).where(Filing.id.in_(sorted(set(ids))))).all()
    return {int(f.id): _filing_info(f) for f in rows}


# --------------------------------------------------------------------------- output


def _iso(d: dt.date) -> str:
    return d.isoformat()


def citation(company: CompanyInfo, filing: FilingInfo, para: ParaRow) -> dict[str, Any]:
    return {
        "company": company.name,
        "cik": company.cik,
        "ticker": company.ticker,
        "accession": filing.accession,
        "form": filing.form,
        "fiscal_year": filing.fiscal_year,
        "period_of_report": _iso(filing.period_of_report),
        "item": para.item,
        "heading_path": list(para.heading_path),
        "ref": make_ref(filing.accession, para.seq, para.exact_hash),
        "sec_url": sec_url(filing.cik, filing.accession, filing.primary_document),
    }


def passage(
    company: CompanyInfo, filing: FilingInfo, para: ParaRow, *, whole: bool = False
) -> dict[str, Any]:
    """Citation plus the exact stored text; cut at 4,000 characters unless ``whole``."""
    text = para.text
    truncated = not whole and len(text) > MAX_PASSAGE_CHARS
    return {
        "citation": citation(company, filing, para),
        "text": text[:MAX_PASSAGE_CHARS] if truncated else text,
        "is_table": para.is_table,
        "length": len(text),
        "truncated": truncated,
    }


def item_statuses(filing: FilingInfo, items: Sequence[str]) -> dict[str, str]:
    if filing.parse_status in (None, "failed"):
        return dict.fromkeys(items, "missing")
    return {item: item_status(filing.parse_notes, item) for item in items}


def filing_coverage(
    filing: FilingInfo | None, fiscal_year: int, items: Sequence[str]
) -> dict[str, Any]:
    if filing is None:
        return {
            "fiscal_year": fiscal_year,
            "filing": None,
            "status": "missing_filing",
            "items": dict.fromkeys(items, "missing"),
        }
    return {
        "fiscal_year": fiscal_year,
        "filing": {
            "accession": filing.accession,
            "form": filing.form,
            "period_of_report": _iso(filing.period_of_report),
            "sec_url": sec_url(filing.cik, filing.accession, filing.primary_document),
            "parser_version": filing.parser_version,
        },
        "status": "parsed" if filing.parse_status in ("ok", "partial") else "not_parsed",
        "fetch_status": filing.fetch_status,
        "parse_status": filing.parse_status,
        "items": item_statuses(filing, items),
    }


def company_dict(company: CompanyInfo) -> dict[str, Any]:
    return {"name": company.name, "cik": company.cik, "ticker": company.ticker}


# --------------------------------------------------------------------------- search_filings


def search_filings(
    ctx: ToolContext,
    query: str,
    company: str,
    fiscal_years: list[int] | None = None,
    item: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Ranked passages of one company's Items 1A and 7 that match ``query`` (BM25)."""
    q = validate_query(query)
    years = validate_fiscal_years(ctx, fiscal_years)
    it = None if item is None else validate_item(item)
    n = validate_limit(limit)
    with ctx.sessions() as session:
        co = resolve_company(ctx, session, company)
        if years is None:
            years = list(range(ctx.year_min, ctx.year_max + 1))[-MAX_YEARS:]
        params = {
            "tool": "search_filings",
            "query": q,
            "cik": co.cik,
            "fiscal_years": years,
            "item": it,
        }
        offset = decode_cursor(cursor, params)
        served = served_filings(ctx, session, sorted(ctx.companies(session)))
        keys = [
            FilingKey(f.id, f.cik, f.fiscal_year, f.accession, f.parser_version)
            for by_year in served.values()
            for f in by_year.values()
        ]
        index = ctx.index_cache.get(session, keys)
        hits = index.search(q, co.cik, years, it)
        page, next_cursor = _page(hits, offset, n, params)
        paras = _load_paras(session, [h.paragraph_id for h in page])
        own = served.get(co.cik, {})
        by_id = {f.id: f for f in own.values()}
        results = [
            {
                "rank": h.rank,
                "score": h.score,
                "passage": passage(co, by_id[h.filing_id], paras[h.paragraph_id]),
            }
            for h in page
        ]
        coverage_items = [it] if it else list(ITEMS)
        return {
            "query": q,
            "company": company_dict(co),
            "fiscal_years": years,
            "item": it,
            "total_hits": len(hits),
            "offset": offset,
            "results": results,
            "next_cursor": next_cursor,
            "coverage": [filing_coverage(own.get(y), y, coverage_items) for y in years],
            "index": {"paragraphs": index.n_docs, "fingerprint": index.fingerprint},
            "notes": "BM25 over the exact stored paragraphs; a year without a filing or "
            "with a missing Item is listed in coverage, not as an absence of matches.",
        }


# --------------------------------------------------------------------------- get_passage


@dataclass(frozen=True, slots=True)
class _Resolved:
    company: CompanyInfo
    filing: FilingInfo
    para: ParaRow
    by_year: dict[int, FilingInfo]


def _resolve_ref(ctx: ToolContext, session: Session, ref: str) -> _Resolved:
    pref: PassageRef = parse_ref(ref)
    row = session.scalars(sa.select(Filing).where(Filing.accession == pref.accession)).first()
    companies = ctx.companies(session)
    if row is None or int(row.cik) not in companies:
        raise ToolInputError(f"ref {ref!r}: accession {pref.accession} is not a served filing")
    by_year = served_filings(ctx, session, [int(row.cik)]).get(int(row.cik), {})
    filing = next((f for f in by_year.values() if f.id == row.id), None)
    if filing is None:
        raise ToolInputError(
            f"ref {ref!r}: accession {pref.accession} is not a served filing "
            "(not an original 10-K of a served fiscal year, or a duplicate period)"
        )
    found = session.execute(
        sa.select(
            Paragraph.id,
            Paragraph.filing_id,
            Paragraph.item,
            Paragraph.seq,
            Paragraph.heading_path,
            Paragraph.text,
            Paragraph.is_table,
            Paragraph.exact_hash,
        ).where(Paragraph.filing_id == filing.id, Paragraph.seq == pref.seq)
    ).first()
    stale = (
        f"ref {ref!r} is stale: paragraph {pref.seq} of {pref.accession} no longer has the "
        f"text the ref was issued for (the filing was re-parsed or the ref was altered; "
        f"filing parser_version {filing.parser_version}, current PARSER_VERSION "
        f"{PARSER_VERSION}); search again for a current ref"
    )
    if found is None:
        raise ToolInputError(stale)
    para = _para_row(found)
    if not hash_matches(pref, para.exact_hash):
        raise ToolInputError(stale)
    if para.item == FRONT:
        raise ToolInputError(f"ref {ref!r} points at the cover page, which is not served")
    return _Resolved(companies[filing.cik], filing, para, by_year)


def get_passage(ctx: ToolContext, ref: str, context: int = 0) -> dict[str, Any]:
    """The exact stored text and citation of ``ref``, with neighbours in the same Item."""
    if not _is_int(context) or not 0 <= context <= MAX_CONTEXT:
        raise ToolInputError(f"context must be an integer from 0 to {MAX_CONTEXT}")
    with ctx.sessions() as session:
        r = _resolve_ref(ctx, session, ref)
        before: list[ParaRow] = []
        after: list[ParaRow] = []
        if context:
            cols = (
                Paragraph.id,
                Paragraph.filing_id,
                Paragraph.item,
                Paragraph.seq,
                Paragraph.heading_path,
                Paragraph.text,
                Paragraph.is_table,
                Paragraph.exact_hash,
            )
            same = (Paragraph.filing_id == r.filing.id, Paragraph.item == r.para.item)
            prev_rows = session.execute(
                sa.select(*cols)
                .where(*same, Paragraph.seq < r.para.seq)
                .order_by(Paragraph.seq.desc())
                .limit(context)
            ).all()
            next_rows = session.execute(
                sa.select(*cols)
                .where(*same, Paragraph.seq > r.para.seq)
                .order_by(Paragraph.seq)
                .limit(context)
            ).all()
            before = sorted((_para_row(x) for x in prev_rows), key=lambda p: p.seq)
            after = [_para_row(x) for x in next_rows]
        return {
            "passage": passage(r.company, r.filing, r.para, whole=True),
            "before": [passage(r.company, r.filing, p) for p in before],
            "after": [passage(r.company, r.filing, p) for p in after],
            "coverage": filing_coverage(r.filing, r.filing.fiscal_year, [r.para.item]),
        }


# --------------------------------------------------------------------------- pairs and edges


@dataclass(frozen=True, slots=True)
class _PairRows:
    doc: AlignmentPair | None
    items: dict[str, AlignmentPair]


def _pair_rows(session: Session, old_id: int, new_id: int) -> _PairRows:
    rows = session.scalars(
        sa.select(AlignmentPair)
        .where(AlignmentPair.old_filing_id == old_id, AlignmentPair.new_filing_id == new_id)
        .order_by(AlignmentPair.id)
    ).all()
    docs = [r for r in rows if r.item is None]
    current = [r for r in docs if r.aligner_version == ALIGNER_VERSION]
    chosen = current or docs
    doc = chosen[-1] if chosen else None
    items = {str(r.item): r for r in rows if r.item is not None}
    return _PairRows(doc, items)


def _stored_edges(session: Session, pair_ids: Sequence[int]) -> list[AlignmentEdge]:
    if not pair_ids:
        return []
    return list(
        session.scalars(
            sa.select(AlignmentEdge)
            .where(AlignmentEdge.pair_id.in_(sorted(pair_ids)))
            .order_by(AlignmentEdge.id)
        )
    )


def _versions(doc: AlignmentPair) -> dict[str, Any]:
    return {
        "aligner_version": doc.aligner_version,
        "idf_version": doc.idf_version,
        "current_aligner_version": ALIGNER_VERSION,
        "aligner_version_current": doc.aligner_version == ALIGNER_VERSION,
    }


def document_order(edges: Sequence[AlignmentEdge], seq_of: dict[int, int]) -> list[AlignmentEdge]:
    """Edges in the later filing's order; a removal follows the counterpart of the
    earlier filing's preceding paragraph (or comes first when there is none)."""
    anchor = -1
    anchors: dict[int, int] = {}
    with_old = [e for e in edges if e.old_paragraph_ids]
    with_old.sort(key=lambda e: (min(seq_of[k] for k in e.old_paragraph_ids), e.id))
    for e in with_old:
        if e.new_paragraph_ids:
            anchor = max(seq_of[k] for k in e.new_paragraph_ids)
        else:
            anchors[e.id] = anchor

    def key(e: AlignmentEdge) -> tuple[int, int, int, int]:
        old_min = min((seq_of[k] for k in e.old_paragraph_ids), default=-1)
        if e.new_paragraph_ids:
            return (min(seq_of[k] for k in e.new_paragraph_ids), 0, old_min, e.id)
        return (anchors[e.id], 1, old_min, e.id)

    return sorted(edges, key=key)


def edge_dict(
    e: AlignmentEdge | StoredEdge,
    paras: dict[int, ParaRow],
    filings: dict[int, FilingInfo],
    company: CompanyInfo,
) -> dict[str, Any]:
    if isinstance(e, AlignmentEdge):
        label, old_ids, new_ids = e.label, list(e.old_paragraph_ids), list(e.new_paragraph_ids)
        sim, cross = e.sim, bool(e.cross_item)
        extra = {"n_ins": e.n_ins, "n_del": e.n_del, "changed_ratio": e.changed_ratio}
    else:
        label, old_ids, new_ids = e.label, list(e.old_ids), list(e.new_ids)
        sim, cross, extra = e.sim, e.cross_item, {}

    def side(ids: list[int]) -> list[dict[str, Any]]:
        return [passage(company, filings[paras[k].filing_id], paras[k]) for k in ids]

    return {
        "label": label,
        "sim": sim,
        "cross_item": cross,
        **extra,
        "old": side(old_ids),
        "new": side(new_ids),
    }


# --------------------------------------------------------------------------- compare_sections


def compare_sections(
    ctx: ToolContext,
    company: str,
    item: str,
    old_fiscal_year: int,
    new_fiscal_year: int,
    labels: list[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Stored edges of one Item between two consecutive annual reports, in document order."""
    it = validate_item(item)
    old_fy = validate_fiscal_year(ctx, old_fiscal_year, "old_fiscal_year")
    new_fy = validate_fiscal_year(ctx, new_fiscal_year, "new_fiscal_year")
    if new_fy <= old_fy:
        raise ToolInputError("new_fiscal_year must be later than old_fiscal_year")
    wanted = validate_labels(labels)
    n = validate_limit(limit)
    with ctx.sessions() as session:
        co = resolve_company(ctx, session, company)
        params = {
            "tool": "compare_sections",
            "cik": co.cik,
            "item": it,
            "old": old_fy,
            "new": new_fy,
            "labels": wanted,
        }
        offset = decode_cursor(cursor, params)
        by_year = served_filings(ctx, session, [co.cik]).get(co.cik, {})
        old_f, new_f = by_year.get(old_fy), by_year.get(new_fy)
        out: dict[str, Any] = {
            "company": company_dict(co),
            "item": it,
            "old_fiscal_year": old_fy,
            "new_fiscal_year": new_fy,
            "coverage": [
                filing_coverage(old_f, old_fy, [it]),
                filing_coverage(new_f, new_fy, [it]),
            ],
            "labels": wanted,
            "edges": [],
            "next_cursor": None,
        }
        if new_fy - old_fy > 1:
            out["missing_fiscal_years"] = [y for y in range(old_fy + 1, new_fy) if y not in by_year]
        if old_f is None or new_f is None:
            missing = [y for y, f in ((old_fy, old_f), (new_fy, new_f)) if f is None]
            out["status"] = "missing_filing"
            out["detail"] = "no served filing for " + ", ".join(f"FY{y}" for y in missing)
            return out
        plans = [
            p
            for p in company_pairs(session, co.cik)
            if p.old_filing_id == old_f.id and p.new_filing_id == new_f.id
        ]
        if not plans:
            later = sorted(y for y in by_year if y > old_fy)
            nxt = f"FY{later[0]}" if later else "none"
            raise ToolInputError(
                f"FY{old_fy} and FY{new_fy} are not consecutive filings of {co.name}; "
                f"the next served filing after FY{old_fy} is {nxt}"
            )
        rows = _pair_rows(session, old_f.id, new_f.id)
        doc, item_row = rows.doc, rows.items.get(it)
        if doc is None:
            out["status"] = "not_aligned"
            out["detail"] = "this pair has no stored alignment"
            return out
        out["pair"] = {
            "eligible": doc.eligible,
            "exclusion_reason": doc.exclusion_reason,
            "item_eligible": None if item_row is None else item_row.eligible,
            "item_exclusion_reason": (
                "item_missing_both" if item_row is None else item_row.exclusion_reason
            ),
            **_versions(doc),
        }
        if not doc.eligible:
            out["status"] = "ineligible"
            out["detail"] = f"pair excluded: {doc.exclusion_reason}; no edges are reported"
            return out
        if item_row is None or not item_row.eligible:
            reason = out["pair"]["item_exclusion_reason"]
            out["status"] = "item_not_aligned"
            out["detail"] = f"Item {it} was not aligned in this pair: {reason}"
            return out

        item_edges = _stored_edges(session, [item_row.id])
        cross = [e for e in _stored_edges(session, [doc.id]) if e.cross_item]
        ids = {
            k for e in (*item_edges, *cross) for k in (*e.old_paragraph_ids, *e.new_paragraph_ids)
        }
        paras = _load_paras(session, sorted(ids))
        cross = [
            e
            for e in cross
            if any(paras[k].item == it for k in (*e.old_paragraph_ids, *e.new_paragraph_ids))
        ]
        edges = document_order([*item_edges, *cross], {k: p.seq for k, p in paras.items()})
        counts = Counter(e.label for e in edges)
        selected = edges if wanted is None else [e for e in edges if e.label in wanted]
        page, next_cursor = _page(selected, offset, n, params)
        filings = {old_f.id: old_f, new_f.id: new_f}
        out.update(
            {
                "status": "aligned",
                "counts": {label: counts[label] for label in LABELS if counts[label]},
                "n_edges": len(edges),
                "n_cross_item": len(cross),
                "n_selected": len(selected),
                "offset": offset,
                "edges": [edge_dict(e, paras, filings, co) for e in page],
                "next_cursor": next_cursor,
            }
        )
        return out


# --------------------------------------------------------------------------- history


def _pair_state(
    session: Session, cik: int, old: FilingInfo, new: FilingInfo, plan_ids: set[tuple[int, int]]
) -> PairState:
    if new.fiscal_year - old.fiscal_year > 1:
        missing = ", ".join(f"FY{y}" for y in range(old.fiscal_year + 1, new.fiscal_year))
        return PairState(
            old.fiscal_year, new.fiscal_year, "missing_year", f"no served filing for {missing}"
        )
    if (old.id, new.id) not in plan_ids:
        return PairState(old.fiscal_year, new.fiscal_year, "not_aligned")
    rows = _pair_rows(session, old.id, new.id)
    doc = rows.doc
    if doc is None:
        return PairState(old.fiscal_year, new.fiscal_year, "not_aligned")
    reasons = {k: r.exclusion_reason for k, r in rows.items.items()}
    versions = (doc.aligner_version, doc.idf_version)
    if not doc.eligible:
        return PairState(
            old.fiscal_year,
            new.fiscal_year,
            "ineligible",
            doc.exclusion_reason,
            item_reasons=reasons,
            aligner_version=versions[0],
            idf_version=versions[1],
        )
    pair_ids = [doc.id, *(r.id for r in rows.items.values() if r.eligible)]
    edges = tuple(
        StoredEdge(
            int(e.id),
            e.label,
            tuple(e.old_paragraph_ids),
            tuple(e.new_paragraph_ids),
            e.sim,
            bool(e.cross_item),
        )
        for e in _stored_edges(session, pair_ids)
    )
    return PairState(
        old.fiscal_year,
        new.fiscal_year,
        "aligned",
        None,
        edges,
        item_reasons=reasons,
        aligner_version=versions[0],
        idf_version=versions[1],
    )


def _walk_dict(
    w: Walk,
    session: Session,
    company: CompanyInfo,
    by_year: dict[int, FilingInfo],
) -> dict[str, Any]:
    ids = {k for s in w.steps for e in s.edges for k in (*e.old_ids, *e.new_ids)}
    paras = _load_paras(session, sorted(ids))
    filings = {f.id: f for f in by_year.values()}
    steps = []
    for s in w.steps:
        items = sorted(
            {*ITEMS, *(paras[k].item for e in s.edges for k in (*e.old_ids, *e.new_ids))}
        )
        old_f, new_f = by_year[s.pair.old_fiscal_year], by_year[s.pair.new_fiscal_year]
        steps.append(
            {
                "old_fiscal_year": s.pair.old_fiscal_year,
                "new_fiscal_year": s.pair.new_fiscal_year,
                "aligner_version": s.pair.aligner_version,
                "idf_version": s.pair.idf_version,
                "coverage": [
                    filing_coverage(old_f, old_f.fiscal_year, items),
                    filing_coverage(new_f, new_f.fiscal_year, items),
                ],
                "edges": [edge_dict(e, paras, filings, company) for e in s.edges],
            }
        )
    stopped: dict[str, Any] = {"reason": w.stop_reason, "detail": w.stop_detail}
    if w.stop_pair is not None:
        p = w.stop_pair
        stopped["pair"] = {
            "old_fiscal_year": p.old_fiscal_year,
            "new_fiscal_year": p.new_fiscal_year,
            "status": p.status,
            "exclusion_reason": p.reason,
            "aligner_version": p.aligner_version,
            "idf_version": p.idf_version,
        }
    return {"steps": steps, "stopped": stopped}


def get_paragraph_history(
    ctx: ToolContext, ref: str, direction: str = "both", max_years: int = MAX_YEARS
) -> dict[str, Any]:
    """Year-by-year stored edges containing the passage, through consecutive pairs."""
    if direction not in ("backward", "forward", "both"):
        raise ToolInputError("direction must be 'backward', 'forward' or 'both'")
    if not _is_int(max_years) or not 1 <= max_years <= MAX_YEARS:
        raise ToolInputError(f"max_years must be an integer from 1 to {MAX_YEARS}")
    with ctx.sessions() as session:
        r = _resolve_ref(ctx, session, ref)
        by_year = r.by_year
        years = sorted(by_year)
        plan_ids = {
            (p.old_filing_id, p.new_filing_id) for p in company_pairs(session, r.company.cik)
        }
        item_cache: dict[int, str] = {r.para.id: r.para.item}

        def lookup(fy: int, d: Direction) -> PairState | None:
            pos = years.index(fy)
            nxt = pos + 1 if d == "forward" else pos - 1
            if not 0 <= nxt < len(years):
                return None
            a, b = (by_year[fy], by_year[years[nxt]])
            old, new = (a, b) if d == "forward" else (b, a)
            return _pair_state(session, r.company.cik, old, new, plan_ids)

        def item_of(pid: int) -> str:
            if pid not in item_cache:
                item_cache.update({k: p.item for k, p in _load_paras(session, [pid]).items()})
            return item_cache[pid]

        out: dict[str, Any] = {
            "passage": passage(r.company, r.filing, r.para),
            "direction": direction,
            "max_years": max_years,
            "served_fiscal_years": years,
            "backward": None,
            "forward": None,
        }
        dirs: list[Direction] = (
            ["backward", "forward"] if direction == "both" else [cast(Direction, direction)]
        )
        for d in dirs:
            w = walk([r.para.id], r.filing.fiscal_year, d, max_years, lookup, item_of)
            out[d] = _walk_dict(w, session, r.company, by_year)
        return out


def to_json(result: dict[str, Any]) -> str:
    """Canonical JSON: same dict, same bytes."""
    return json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
