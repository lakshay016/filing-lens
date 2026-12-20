"""Seed one synthetic company into an EMPTY, migrated local database for the MCP smoke test.

Writes a fictional company (CIK 990201, ticker WDGT, universe ``smoke``) with filings for FY2022,
FY2023 and FY2025 (FY2024 is missing on purpose), parsed paragraphs, and stored alignments made
with ``filinglens.align.store``. Everything is synthetic; nothing is read from EDGAR or from the
repository's data.

Safety: the database must be on this machine and must hold no filings and no companies, so a
database with real data is never touched. Use a throwaway database (CI service, or
``filinglens_smoke`` locally), after ``alembic upgrade head``.

    FL_DATABASE_URL=postgresql://USER:PASS@localhost:5433/filinglens_smoke \
        uv run python scripts/mcp_smoke_seed.py
"""

from __future__ import annotations

import datetime as dt
import sys
from urllib.parse import urlsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.align import TfidfModel
from filinglens.align.store import align_pair, company_pairs
from filinglens.config import get_settings
from filinglens.db.models import Company, Filing, Paragraph
from filinglens.parse.normalize import count_tokens, exact_hash, masked_hash, norm_masked

CIK = 990201
TICKER = "WDGT"
NAME = "Widget Corp"

R1 = "Demand for our widgets may fall if the economy weakens in our principal markets."
R2 = "We depend on a small number of suppliers for critical widget components and parts."
R2B = "We depend on a small number of suppliers for many critical widget components and parts."
R3 = "Our legacy gadget line faces obsolescence as customers migrate to newer platforms."
R4 = "New tariffs on imported steel could raise our manufacturing costs materially."
MDNA = "Net sales were $1.2 billion in 2022 compared with $1.1 billion in 2021."
MDNA_NEW = "Net sales were $1.5 billion in 2023 compared with $1.2 billion in 2022."
BUSINESS = "We design and sell widgets to customers around the world."

OK_NOTES = {"1": {"status": "ok"}, "1A": {"status": "ok"}, "7": {"status": "ok"}}

FILINGS: dict[int, list[tuple[str, str]]] = {
    2022: [("1", BUSINESS), ("1A", R1), ("1A", R2), ("1A", R3), ("7", MDNA)],
    2023: [("1", BUSINESS), ("1A", R1), ("1A", R2B), ("1A", R4), ("7", MDNA_NEW)],
    2025: [("1", BUSINESS), ("1A", R1), ("1A", R2B), ("7", MDNA_NEW)],
}


def _add_filing(session: Session, fy: int, paras: list[tuple[str, str]]) -> Filing:
    filing = Filing(
        cik=CIK,
        accession=f"0000990201-{(fy + 1) % 100:02d}-000001",
        form="10-K",
        period_of_report=dt.date(fy, 12, 31),
        fiscal_year=fy,
        filed_date=dt.date(fy + 1, 2, 20),
        accepted_at=dt.datetime(fy + 1, 2, 20, 16, 0, tzinfo=dt.UTC),
        primary_document=f"wdgt-{fy}1231.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes={"status_reasons": [], "items": OK_NOTES, "combined": {}},
        parser_version="6",
    )
    session.add(filing)
    session.flush()
    for seq, (item, text) in enumerate(paras):
        session.add(
            Paragraph(
                filing_id=filing.id,
                item=item,
                seq=seq,
                heading_path=["Risk Factors" if item == "1A" else f"Item {item}"],
                text=text,
                is_table=False,
                n_tokens=count_tokens(text),
                exact_hash=exact_hash(text),
                masked_hash=masked_hash(text),
            )
        )
    session.flush()
    return filing


def seed(session: Session) -> None:
    """Add the synthetic company, filings, paragraphs and alignments to ``session``."""
    session.add(Company(cik=CIK, name=NAME, ticker=TICKER))
    session.flush()
    for fy, paras in FILINGS.items():
        _add_filing(session, fy, paras)
    texts = [text for paras in FILINGS.values() for _, text in paras]
    model = TfidfModel.fit([norm_masked(t) for t in texts], min_df=1)
    for plan in company_pairs(session, CIK):
        align_pair(session, plan, model)


def main() -> int:
    settings = get_settings()
    if not settings.is_local_database():
        print("error: refusing to seed a database that is not on this machine", file=sys.stderr)
        return 2
    engine = sa.create_engine(settings.sqlalchemy_url())
    name = urlsplit(settings.database_url).path.lstrip("/")
    try:
        with Session(engine) as session:
            used = session.scalar(sa.select(sa.func.count()).select_from(Company)) or 0
            used += session.scalar(sa.select(sa.func.count()).select_from(Filing)) or 0
            if used:
                print(
                    f"error: database {name!r} already holds data; seed an empty throwaway "
                    "database only",
                    file=sys.stderr,
                )
                return 2
            seed(session)
            session.commit()
    finally:
        engine.dispose()
    print(f"seeded synthetic company {TICKER} (CIK {CIK}) into database {name!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
