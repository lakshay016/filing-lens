"""Lexical search over Items 1A and 7 of the served filings (brief R3a, ``search_filings``).

Reuses ``filinglens.r5.lexical``: the same tokeniser, stopwords and BM25 statistics. The
index covers every paragraph of Items 1A and 7 of every served filing, so a paragraph's
score does not depend on the company or year filter. It is built in memory at first use
and rebuilt when the served paragraphs change (a re-parse, a new filing).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.db.models import Paragraph
from filinglens.r5.corpus import Passage
from filinglens.r5.lexical import Bm25Index, Ranked, rank, tokenize

logger = logging.getLogger(__name__)

SEARCH_ITEMS = ("1A", "7")


@dataclass(frozen=True, slots=True)
class FilingKey:
    """A served filing as the index needs it."""

    filing_id: int
    cik: int
    fiscal_year: int
    accession: str
    parser_version: str | None


@dataclass(frozen=True, slots=True)
class Hit:
    paragraph_id: int
    filing_id: int
    item: str
    score: float
    rank: int


class SearchIndex:
    """BM25 over the Item 1A and 7 paragraphs of a fixed set of filings."""

    def __init__(
        self,
        fingerprint: str,
        passages: Sequence[Passage],
        meta: dict[tuple[int, int, int], tuple[int, int, str]],
    ) -> None:
        self.fingerprint = fingerprint
        self._passages = tuple(passages)
        self._meta = meta  # passage key -> (paragraph id, filing id, Item)
        self._bm25 = Bm25Index(self._passages)

    @property
    def n_docs(self) -> int:
        return self._bm25.n_docs

    def search(
        self, query: str, cik: int, fiscal_years: Iterable[int], item: str | None
    ) -> list[Hit]:
        years = set(fiscal_years)
        pool = [
            p
            for p in self._passages
            if p.cik == cik
            and p.fiscal_year in years
            and (item is None or self._meta[p.key][2] == item)
        ]
        ranked: list[Ranked] = rank(self._bm25, query, pool)
        out = []
        for r in ranked:
            pid, fid, it = self._meta[r.passage.key]
            out.append(Hit(pid, fid, it, r.score, r.rank))
        return out


def query_terms(query: str) -> list[str]:
    return tokenize(query)


def fingerprint(session: Session, filings: Sequence[FilingKey]) -> str:
    """Digest of the served filings, their parser versions and their indexed paragraphs."""
    by_id = {f.filing_id: f for f in filings}
    stats: dict[int, tuple[int, int]] = {}
    if by_id:
        rows = session.execute(
            sa.select(Paragraph.filing_id, sa.func.count(), sa.func.max(Paragraph.id))
            .where(Paragraph.filing_id.in_(list(by_id)), Paragraph.item.in_(SEARCH_ITEMS))
            .group_by(Paragraph.filing_id)
        ).all()
        stats = {int(r[0]): (int(r[1]), int(r[2])) for r in rows}
    digest = hashlib.sha256()
    for fid in sorted(by_id):
        f = by_id[fid]
        n, top = stats.get(fid, (0, 0))
        digest.update(f"{fid}|{f.parser_version}|{n}|{top}\n".encode())
    return digest.hexdigest()[:16]


def build_index(session: Session, filings: Sequence[FilingKey], fp: str) -> SearchIndex:
    by_id = {f.filing_id: f for f in filings}
    passages: list[Passage] = []
    meta: dict[tuple[int, int, int], tuple[int, int, str]] = {}
    if by_id:
        rows = session.execute(
            sa.select(
                Paragraph.id,
                Paragraph.filing_id,
                Paragraph.item,
                Paragraph.seq,
                Paragraph.text,
                Paragraph.is_table,
                Paragraph.exact_hash,
            )
            .where(Paragraph.filing_id.in_(list(by_id)), Paragraph.item.in_(SEARCH_ITEMS))
            .order_by(Paragraph.filing_id, Paragraph.seq)
            .execution_options(yield_per=10_000)
        )
        for r in rows:
            f = by_id[int(r.filing_id)]
            p = Passage(
                cik=f.cik,
                ticker="",
                company="",
                accession=f.accession,
                fiscal_year=f.fiscal_year,
                seq=int(r.seq),
                n=0,
                text=str(r.text),
                is_table=bool(r.is_table),
                exact_hash=str(r.exact_hash),
            )
            passages.append(p)
            meta[p.key] = (int(r.id), f.filing_id, str(r.item))
    logger.info("search index: %d paragraphs over %d filings", len(passages), len(by_id))
    return SearchIndex(fp, passages, meta)


class IndexCache:
    """One in-memory index, rebuilt when the fingerprint of the served paragraphs changes."""

    def __init__(self) -> None:
        self._index: SearchIndex | None = None
        self._lock = threading.Lock()

    def get(self, session: Session, filings: Sequence[FilingKey]) -> SearchIndex:
        fp = fingerprint(session, filings)
        with self._lock:
            if self._index is None or self._index.fingerprint != fp:
                self._index = build_index(session, filings, fp)
            return self._index
