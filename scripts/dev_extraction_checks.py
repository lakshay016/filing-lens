"""Check local t0_dev originals against stored Item 1A and 7 paragraphs.

Run with uv run python scripts/dev_extraction_checks.py. Exit 1 means one or
more checks failed or inputs were missing. Exit 2 means setup failed.
"""

from __future__ import annotations

import hashlib
import sys
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.compare.load import ORIGINAL_FORMS
from filinglens.config import get_settings
from filinglens.db.models import Filing, Paragraph
from filinglens.db.session import session_scope
from filinglens.edgar.store import raw_path, read_raw
from filinglens.edgar.universe import Universe, UniverseError, load_universe
from filinglens.parse.html import extract_blocks
from filinglens.parse.items import item_status, segment
from filinglens.versions import PARSER_VERSION

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import check_extraction as ce

ITEMS = ("1A", "7")


def reports(
    document: bytes, stored: dict[str, list[ce.StoredParagraph]], accession: str
) -> Iterator[ce.Report]:
    """Mirror check_extraction.analyse, sharing raw and parsed structures between Items."""
    blocks = extract_blocks(document)
    sections = segment(blocks, None).sections
    raw = ce.raw_text(document)
    for item in ITEMS:
        section = next(
            (s for s in sections if s.item == item and s.heading_index is not None), None
        )
        heading = ce.check_heading(blocks, section, item)
        recon = (
            ce.reconcile(raw, blocks, sections, section, stored[item])
            if section is not None
            else ce.Reconciliation(error="no section to reconcile")
        )
        yield ce.Report(accession, item, heading, recon)


class InputError(ValueError):
    """A safe explanation for an unavailable original filing."""


def validate(filing: Filing) -> None:
    if filing.fetch_status != "ok":
        raise InputError(f"fetch {filing.fetch_status}")
    if filing.parser_version != PARSER_VERSION:
        raise InputError(f"parser {filing.parser_version or 'unknown'}, expected {PARSER_VERSION}")
    if filing.parse_status not in ("ok", "partial"):
        raise InputError(f"parse {filing.parse_status or 'pending'}")


def check(session: Session, filing: Filing, data_dir: Path) -> tuple[list[ce.Report], set[int]]:
    validate(filing)
    path = raw_path(data_dir, filing.cik, filing.accession, filing.primary_document)
    document = read_raw(path)
    if hashlib.sha256(document).hexdigest() != filing.raw_sha256:
        raise InputError("raw SHA-256 mismatch")
    stored: dict[str, list[ce.StoredParagraph]] = {item: [] for item in ITEMS}
    for p in session.scalars(
        sa.select(Paragraph)
        .where(Paragraph.filing_id == filing.id, Paragraph.item.in_(ITEMS))
        .order_by(Paragraph.seq)
    ):
        stored[p.item].append(ce.StoredParagraph(p.seq, p.text, p.is_table, tuple(p.heading_path)))
    tables = {p.seq for paragraphs in stored.values() for p in paragraphs if p.is_table}
    return list(reports(document, stored, filing.accession)), tables


def row(report: ce.Report, status: str, tables: set[int]) -> tuple[str, bool]:
    rec = report.recon
    problems = list(report.heading.problems)
    if status != "ok":
        problems.append(f"stored Item {status}")
    if rec.error:
        problems.append(rec.error)
        metrics = "— | — | —"
    else:
        if not rec.total:
            problems.append("no stored paragraphs")
        if rec.not_found:
            count = sum(p.seq in tables for p in rec.not_found)
            problems.append(f"{len(rec.not_found)} not located in order ({count} tables)")
        if rec.unexplained:
            problems.append("unexplained source gaps")
        metrics = f"{rec.found}/{rec.total} | {rec.coverage:.2%} | {len(rec.unexplained)}"
    passed = report.passed and not problems
    result = "PASS" if passed else "FAIL"
    return f"{report.item} | {result} | {metrics} | {', '.join(problems)}", passed


def batch(session: Session, universe: Universe, data_dir: Path) -> int:
    upper = universe.fiscal_year_max
    forms = ORIGINAL_FORMS.intersection(universe.forms)
    if (
        not universe.ciks
        or universe.tickers
        or not forms
        or upper is None
        or upper < universe.fiscal_year_min
    ):
        raise UniverseError(
            "Expected explicit CIKs, original annual forms and bounded fiscal years"
        )
    groups: dict[tuple[int, int], list[Filing]] = defaultdict(list)
    for f in session.scalars(
        sa.select(Filing)
        .where(
            Filing.cik.in_(universe.ciks),
            Filing.form.in_(sorted(forms)),
            Filing.fiscal_year.between(universe.fiscal_year_min, upper),
        )
        .order_by(Filing.accession)
    ):
        assert f.fiscal_year is not None
        groups[f.cik, f.fiscal_year].append(f)

    print(f"## {universe.name} extraction checks · parser v{PARSER_VERSION}\n")
    print(
        f"Coverage counts normalized characters. Unexplained gaps exceed"
        f" {ce.MIN_STRETCH} characters.\n"
    )
    print("| CIK | FY | Accession | Item | Check | Found/stored | Coverage | Unexplained | Notes |")
    print("|---|---|---|---|---|---|---|---|---|")
    failed = False
    for cik in dict.fromkeys(universe.ciks):
        for year in range(universe.fiscal_year_min, upper + 1):
            filings = groups[cik, year]
            if not filings:
                failed = True
                print(f"| {cik} | {year} | — | both | FAIL | — | — | — | missing original |")
            for filing in filings:
                prefix = f"| {cik} | {year} | {filing.accession} |"
                try:
                    checks, tables = check(session, filing, data_dir)
                except sa.exc.SQLAlchemyError:
                    raise
                except Exception as exc:
                    # Only our own error messages are safe to include in a shared report.
                    problem = str(exc) if isinstance(exc, InputError) else type(exc).__name__
                    failed = True
                    print(f"{prefix} both | FAIL | — | — | — | {problem} |")
                    continue
                for report in checks:
                    status = item_status(filing.parse_notes or {}, report.item)
                    line, passed = row(report, status, tables)
                    print(f"{prefix} {line} |")
                    failed |= not passed
    return int(failed)


def main() -> int:
    settings = get_settings()
    if not settings.is_local_database():
        print("Local development database required", file=sys.stderr)
        return 2
    try:
        universe = load_universe("t0_dev")
        with session_scope() as session:
            return batch(session, universe, settings.data_dir)
    except UniverseError as exc:
        print(exc, file=sys.stderr)
    except sa.exc.SQLAlchemyError as exc:
        print(f"Local database error ({type(exc).__name__})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
