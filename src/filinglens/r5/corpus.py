"""Corpus snapshot: Item 1A paragraphs of the R5 filings, one JSON object per line.

Both retrieval methods read the same snapshot file, so the evidence they can select from
is fixed before either runs (R5 design: "Corpus snapshot").
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.compare.load import filings_for, item_paragraphs
from filinglens.db.models import Paragraph
from filinglens.edgar.universe import Universe

ITEM = "1A"

# Fixed in code (R5 design). The experiment covers these two companies only.
TICKER_CIK: dict[str, int] = {"AAPL": 320193, "MSFT": 789019}
CIK_TICKER: dict[int, str] = {cik: ticker for ticker, cik in TICKER_CIK.items()}

_FIELDS = (
    "cik",
    "ticker",
    "company",
    "accession",
    "fiscal_year",
    "seq",
    "n",
    "text",
    "is_table",
    "exact_hash",
)


class CorpusError(ValueError):
    """The snapshot cannot be built or is malformed."""


@dataclass(frozen=True, slots=True)
class Passage:
    cik: int
    ticker: str
    company: str
    accession: str
    fiscal_year: int
    seq: int  # stored paragraph seq
    n: int  # 1-based position within Item 1A
    text: str
    is_table: bool
    exact_hash: str

    @property
    def key(self) -> tuple[int, int, int]:
        """Unique within a snapshot: (cik, fiscal_year, seq)."""
        return (self.cik, self.fiscal_year, self.seq)

    @property
    def words(self) -> int:
        """Budget unit: whitespace-delimited words of the passage text."""
        return len(self.text.split())


@dataclass(frozen=True, slots=True)
class Snapshot:
    path: Path | None
    snapshot_id: str
    sha256: str
    passages: tuple[Passage, ...]

    def years_for(self, cik: int) -> set[int]:
        return {p.fiscal_year for p in self.passages if p.cik == cik}


def _sort_key(p: Passage) -> tuple[int, int, int]:
    return (p.cik, p.fiscal_year, p.seq)


def serialise(passages: Iterable[Passage]) -> bytes:
    """Canonical JSONL bytes: sorted by (cik, fiscal_year, seq), fixed key order."""
    lines = []
    for p in sorted(passages, key=_sort_key):
        row = asdict(p)
        lines.append(json.dumps({k: row[k] for k in _FIELDS}, ensure_ascii=False) + "\n")
    return "".join(lines).encode("utf-8")


def snapshot_from_bytes(data: bytes, path: Path | None = None) -> Snapshot:
    digest = hashlib.sha256(data).hexdigest()
    passages: list[Passage] = []
    seen: set[tuple[int, int, int]] = set()
    for lineno, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj: dict[str, Any] = json.loads(line)
            passage = Passage(**{k: obj[k] for k in _FIELDS})
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise CorpusError(f"snapshot line {lineno}: {exc!r}") from exc
        if passage.key in seen:
            raise CorpusError(f"snapshot line {lineno}: duplicate paragraph {passage.key}")
        seen.add(passage.key)
        passages.append(passage)
    if not passages:
        raise CorpusError("snapshot is empty")
    passages.sort(key=_sort_key)
    return Snapshot(path, digest[:12], digest, tuple(passages))


def load_snapshot(path: Path) -> Snapshot:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CorpusError(f"cannot read snapshot {path}: {exc}") from exc
    return snapshot_from_bytes(data, path)


def write_snapshot(passages: Sequence[Passage], corpus_dir: Path) -> Snapshot:
    """Write ``<corpus_dir>/<snapshot_id>.jsonl``; the id is derived from the content."""
    data = serialise(passages)
    snap = snapshot_from_bytes(data)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    path = corpus_dir / f"{snap.snapshot_id}.jsonl"
    path.write_bytes(data)
    return Snapshot(path, snap.snapshot_id, snap.sha256, snap.passages)


def build_snapshot(session: Session, universe: Universe) -> list[Passage]:
    """Item 1A paragraphs of every original filing of ``universe`` that parsed.

    Fails loudly rather than skipping: a filing whose Item 1A is not ``ok``, or a company
    outside the fixed ticker map, stops the build.
    """
    passages: list[Passage] = []
    for ref in filings_for(session, universe, list(universe.ciks) or None):
        ticker = CIK_TICKER.get(ref.cik)
        if ticker is None:
            raise CorpusError(f"CIK {ref.cik} is not in the R5 ticker map")
        paras = item_paragraphs(session, ref.filing_id, ITEM)
        if paras is None:
            raise CorpusError(
                f"{ref.company} FY{ref.fiscal_year} ({ref.accession}): Item {ITEM} is not ok"
            )
        hashes = {
            row.seq: row.exact_hash
            for row in session.execute(
                sa.select(Paragraph.seq, Paragraph.exact_hash).where(
                    Paragraph.filing_id == ref.filing_id, Paragraph.item == ITEM
                )
            )
        }
        for para in paras:
            passages.append(
                Passage(
                    cik=ref.cik,
                    ticker=ticker,
                    company=ref.company,
                    accession=ref.accession,
                    fiscal_year=ref.fiscal_year,
                    seq=para.seq,
                    n=para.n,
                    text=para.text,
                    is_table=para.is_table,
                    exact_hash=str(hashes[para.seq]).strip(),
                )
            )
    if not passages:
        raise CorpusError("no Item 1A paragraphs found for the universe")
    return passages
