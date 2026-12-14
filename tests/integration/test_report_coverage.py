"""Manifest-only coverage against the isolated test database."""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from filinglens.db.models import Company, Filing
from filinglens.report import CoverageRow, collect_coverage, coverage
from filinglens.versions import PARSER_VERSION

pytestmark = pytest.mark.db


def test_manifest_coverage(db_session: Session) -> None:
    db_session.add_all([Company(cik=1, name="A"), Company(cik=2, name="B")])
    db_session.flush()

    def add(
        accession: str,
        year: int | None = 2021,
        *,
        form: str = "10-K",
        fetch: str = "ok",
        status: str | None = "ok",
        version: str | None = PARSER_VERSION,
        reasons: tuple[str, ...] = (),
        cik: int = 1,
    ) -> None:
        db_session.add(
            Filing(
                cik=cik,
                accession=accession,
                form=form,
                fiscal_year=year,
                filed_date=date(2023, 1, 1),
                primary_document="doc.htm",
                fetch_status=fetch,
                parse_status=status,
                parser_version=version,
                parse_notes={"status_reasons": list(reasons)},
            )
        )

    add("first")
    add("second", status="partial", reasons=("short:7", "short:7", "short:8"))
    add("third", status="failed", reasons=("not_html",))
    add("fourth", 2022, fetch="failed")
    add("fifth", 2022, fetch="pending", status=None)
    add("sixth", 2022, status=None, version=None)
    add("seventh", 2022, version="0")
    add("eighth", 2022, form="10-K405")
    add("amendment", form="10-K/A", fetch="skipped")
    add("amendment2", form="10-K405/A")
    add("transition", form="10-KT")
    add("skipped", fetch="skipped")
    add("unknown", None)
    add("other-company", cik=2)
    add("too-early", 2020)
    add("too-late", 2023)
    db_session.flush()

    report = collect_coverage(
        db_session,
        [1],
        ["10-K", "10-K405", "10-K/A"],
        fiscal_year_min=2021,
        fiscal_year_max=2022,
    )
    assert report.rows == [
        CoverageRow(2021, 3, 3, 1, 1, 1),
        CoverageRow(2022, 5, 3, 1, 0, 0),
    ]
    assert report.reasons == {
        "short:7": 1,
        "short:8": 1,
        "not_html": 1,
        "fetch_failed": 1,
        "fetch_pending": 1,
        "unparsed": 1,
        "stale_parser": 1,
    }
    assert report.examples["short:7"] == ["second"]
    assert report.excluded == {
        "10-K/A": 1,
        "10-K405/A": 1,
        "10-KT": 1,
        "skipped": 1,
        "unknown_year": 1,
    }
    assert coverage(db_session, [1], ["10-K405"]) == [CoverageRow(2022, 1, 1, 1, 0, 0)]
