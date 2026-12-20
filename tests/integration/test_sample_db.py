"""Candidate pairs for the gold sample, computed from filing and paragraph rows (task 1.9)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from filinglens.db.models import Company, Filing, Paragraph
from filinglens.edgar.universe import Universe
from filinglens.evalalign import sample

pytestmark = pytest.mark.db


def universe(name: str, tickers: tuple[str, ...] = (), ciks: tuple[int, ...] = ()) -> Universe:
    return Universe(name, ("10-K",), 2014, None, True, tickers, ciks)


def add_company(session: Session, cik: int, ticker: str, sic: str) -> None:
    session.add(Company(cik=cik, name=f"Co {cik}", ticker=ticker, sic=sic, sector=None))


def add_filing(
    session: Session,
    cik: int,
    year: int,
    paths: dict[str, list[list[str]]],
    status: str = "ok",
    n: int = 1,
) -> str:
    accession = f"{cik:010d}-{year - 2000:02d}-{n:06d}"
    filing = Filing(
        cik=cik,
        accession=accession,
        form="10-K",
        period_of_report=date(year, 12, 31),
        fiscal_year=year,
        filed_date=date(year + 1, 2, 20),
        primary_document="x.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes={"items": {"1A": {"status": status}, "7": {"status": "ok"}}},
    )
    session.add(filing)
    session.flush()
    seq = 0
    for item, heading_paths in paths.items():
        for hp in heading_paths:
            session.add(
                Paragraph(
                    filing_id=filing.id,
                    item=item,
                    seq=seq,
                    heading_path=hp,
                    text="x" * 100,
                    n_tokens=1,
                    exact_hash=f"{seq:040d}",
                    masked_hash=f"{seq:040d}",
                )
            )
            seq += 1
    session.flush()
    return accession


def test_candidates_apply_the_planning_rule_the_item_rule_and_the_exclusion(
    db_session: Session,
) -> None:
    same = {"1A": [["RISKS", "Supply"]], "7": [["OVERVIEW"]]}
    changed = {"1A": [["RISKS", "People"]], "7": [["OVERVIEW"]]}
    add_company(db_session, 1, "AAA", "3571")  # manufacturing, three consecutive years
    for year, paths in ((2020, same), (2021, same), (2022, changed)):
        add_filing(db_session, 1, year, paths)
    add_company(db_session, 2, "BBB", "7372")  # services; Item 1A short in 2021: no pair at all
    add_filing(db_session, 2, 2020, same)
    add_filing(db_session, 2, 2021, same, status="short")
    add_filing(db_session, 2, 2022, same)
    add_company(db_session, 3, "DEV", "3571")  # a development company, excluded
    add_filing(db_session, 3, 2020, same)
    add_filing(db_session, 3, 2021, same)
    add_company(db_session, 4, "GAP", "6021")  # FY2021 missing: the 2020 -> 2022 gap is no pair
    add_filing(db_session, 4, 2020, same)
    add_filing(db_session, 4, 2022, same)

    target = universe("t", tickers=("AAA", "BBB", "DEV", "GAP"))
    found = sample.collect_candidates(db_session, target, [universe("dev", ciks=(3,))])
    assert [(c.cik, c.fiscal_year) for c in found] == [(1, 2021), (1, 2022)]
    first, second = found
    assert first.division == "Manufacturing" and first.ticker == "AAA"
    assert first.heading_score == 0.0
    assert second.heading_score > 0.0  # the heading changed
    assert {c.era for c in found} == {"2020-"}
    assert {c.tercile for c in found} <= set(sample.TERCILES)
    assert first.stratum == f"Manufacturing | 2020- | {first.tercile}"

    # without the exclusion the development company is a candidate too
    everyone = sample.collect_candidates(db_session, target, [])
    assert {c.cik for c in everyone} == {1, 3}


def test_unknown_universe_members_give_no_candidates(db_session: Session) -> None:
    assert sample.collect_candidates(db_session, universe("none", tickers=("ZZZ",))) == []
