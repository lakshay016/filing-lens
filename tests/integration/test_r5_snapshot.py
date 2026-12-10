"""R5 snapshot built from the test database (synthetic rows, never real filings)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from filinglens.db.models import Company, Filing, Paragraph
from filinglens.edgar.universe import Universe
from filinglens.r5.corpus import CorpusError, build_snapshot, load_snapshot, write_snapshot

pytestmark = pytest.mark.db

APPLE, MSFT = 320193, 789019


def universe(*ciks: int) -> Universe:
    return Universe(
        name="t",
        forms=("10-K",),
        fiscal_year_min=2021,
        fiscal_year_max=2023,
        store_raw=True,
        tickers=(),
        ciks=ciks,
    )


def add_filing(
    session: Session,
    cik: int,
    name: str,
    year: int,
    paragraphs: list[tuple[str, str]],
    *,
    item_status: str = "ok",
) -> Filing:
    if session.get(Company, cik) is None:
        session.add(Company(cik=cik, name=name))
    filing = Filing(
        cik=cik,
        accession=f"{cik:010d}-{year % 100:02d}-000001",
        form="10-K",
        period_of_report=date(year, 9, 30),
        fiscal_year=year,
        filed_date=date(year, 11, 1),
        accepted_at=datetime(year, 11, 1, tzinfo=UTC),
        primary_document="doc.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes={"items": {"1A": {"status": item_status}}},
    )
    session.add(filing)
    session.flush()
    for seq, (item, text) in enumerate(paragraphs):
        session.add(
            Paragraph(
                filing_id=filing.id,
                item=item,
                seq=seq,
                heading_path=[],
                text=text,
                is_table=False,
                n_tokens=len(text.split()),
                exact_hash=f"{seq:040d}",
                masked_hash="0" * 40,
            )
        )
    session.flush()
    return filing


def test_snapshot_rows_cover_item_1a_only(db_session: Session, tmp_path: Path) -> None:
    add_filing(
        db_session, APPLE, "Apple Inc.", 2021,
        [("1", "business"), ("1A", "risk one"), ("1A", "risk two"), ("7", "mda")],
    )  # fmt: skip
    add_filing(db_session, MSFT, "Microsoft Corp", 2022, [("1A", "ms risk")])
    passages = build_snapshot(db_session, universe(APPLE, MSFT))
    assert [(p.ticker, p.fiscal_year, p.seq, p.n, p.text) for p in passages] == [
        ("AAPL", 2021, 1, 1, "risk one"),
        ("AAPL", 2021, 2, 2, "risk two"),
        ("MSFT", 2022, 0, 1, "ms risk"),
    ]
    first = passages[0]
    assert first.company == "Apple Inc." and first.accession == "0000320193-21-000001"
    assert first.exact_hash == f"{1:040d}" and first.is_table is False

    snap = write_snapshot(passages, tmp_path)
    assert snap.path is not None and load_snapshot(snap.path).passages == snap.passages


def test_item_not_ok_fails_loudly(db_session: Session) -> None:
    add_filing(db_session, APPLE, "Apple Inc.", 2021, [("1A", "x")], item_status="short")
    with pytest.raises(CorpusError, match="Item 1A is not ok"):
        build_snapshot(db_session, universe(APPLE))


def test_company_outside_ticker_map_fails(db_session: Session) -> None:
    add_filing(db_session, 1234, "Other Corp", 2021, [("1A", "x")])
    with pytest.raises(CorpusError, match="not in the R5 ticker map"):
        build_snapshot(db_session, universe(1234))


def test_empty_result_fails(db_session: Session) -> None:
    with pytest.raises(CorpusError, match="no Item 1A paragraphs"):
        build_snapshot(db_session, universe(APPLE))
