"""Report existing paragraph links and gaps across a bounded development universe."""

import argparse
import re
from collections import Counter
from dataclasses import astuple, dataclass
from functools import cache
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.compare.diff import diff_paragraphs
from filinglens.compare.load import (
    ORIGINAL_FORMS,
    FilingRef,
    Gap,
    Para,
    item_paragraphs,
    plan_pairs,
)
from filinglens.config import get_settings
from filinglens.db.models import Company, Filing
from filinglens.db.session import session_scope
from filinglens.edgar.universe import Universe, load_universe
from filinglens.parse.items import item_status
from filinglens.versions import PARSER_VERSION

ITEMS = ("1A", "7")
CheckKey = tuple[int, int, str, str]


def read_checks(path: Path, universe: Universe) -> dict[CheckKey, int | None]:
    """Parse dev_extraction_checks.py output. A passing entry stores its paragraph count."""
    lines = path.read_text(encoding="utf-8").splitlines()
    title = f"## {universe.name} extraction checks · parser v{PARSER_VERSION}"
    header = (
        "| CIK | FY | Accession | Item | Check | Found/stored | Coverage | Unexplained | Notes |"
    )
    if not lines or lines[0] != title:
        raise ValueError(f"Expected checks for {universe.name} and parser v{PARSER_VERSION}")
    if (
        len(lines) < 7
        or lines[1]
        or not re.fullmatch(
            r"Coverage counts normalized characters\. Unexplained gaps exceed \d+ characters\.",
            lines[2],
        )
        or lines[3:6] != ["", header, "|---" * 9 + "|"]
    ):
        raise ValueError("Missing or malformed extraction checks table")
    checks: dict[CheckKey, int | None] = {}
    for number, line in enumerate(lines[6:], 7):
        error = ValueError(f"Malformed extraction check on line {number}")
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) != 11 or cells[0] or cells[-1]:
            raise error
        cik, year, accession, item, result, counts, coverage, gaps, notes = cells[1:-1]
        if not cik.isdecimal() or not year.isdecimal() or not accession:
            raise error
        if item not in (*ITEMS, "both") or result not in ("PASS", "FAIL"):
            raise error
        if (item == "both" and result != "FAIL") or (accession == "—" and item != "both"):
            raise error
        stored = None
        if (counts, coverage, gaps) == ("—", "—", "—"):
            if result != "FAIL" or not notes:
                raise error
        else:
            if not re.fullmatch(r"\d+/\d+", counts) or not gaps.isdecimal():
                raise error
            if not re.fullmatch(r"\d+\.\d{2}%", coverage) or float(coverage[:-1]) > 100:
                raise error
            found, total = map(int, counts.split("/"))
            if found > total or item == "both":
                raise error
            if result == "PASS":
                if not total or found != total or gaps != "0" or notes:
                    raise error
                stored = total
        for section in ITEMS if item == "both" else (item,):
            key = (int(cik), int(year), accession, section)
            if key in checks:
                raise ValueError(f"Duplicate extraction check on line {number}")
            checks[key] = stored
    return checks


@dataclass
class Counts:
    old: int = 0
    new: int = 0
    equal: int = 0
    one: int = 0
    groups: int = 0
    ambiguous_old: int = 0
    ambiguous_new: int = 0
    removed: int = 0
    added: int = 0
    unlinked_exact: int = 0

    def row(self, label: str) -> str:
        return (
            f"| {label} | {self.old} / {self.new} | {self.equal} | {self.one} | "
            f"{self.groups} | {self.ambiguous_old} / {self.ambiguous_new} | "
            f"{self.removed} / {self.added} | {self.unlinked_exact} |"
        )


def measure(old: list[Para], new: list[Para]) -> Counts:
    counts = Counts(len(old), len(new))
    linked_old: set[str] = set()
    linked_new: set[str] = set()
    for op in diff_paragraphs(old, new):
        a, b = len(op.old), len(op.new)
        if op.kind == "equal" or a == b == 1:
            counts.equal += a if op.kind == "equal" else 0
            counts.one += op.kind == "replaced"
            linked_old.update(p.text for p in op.old)
            linked_new.update(p.text for p in op.new)
        elif op.kind == "replaced":
            counts.groups += 1
            counts.ambiguous_old += a
            counts.ambiguous_new += b
        else:
            counts.removed += a
            counts.added += b
    earlier = Counter(p.text for p in old)
    later = Counter(p.text for p in new)
    counts.unlinked_exact = sum(
        earlier[text] == later[text] == 1
        for text in (earlier.keys() & later.keys()) - linked_old - linked_new
    )
    return counts


def gap_reason(filing: Filing | None, item: str) -> str:
    if filing is None:
        return "missing original"
    if filing.fetch_status != "ok":
        return f"fetch {filing.fetch_status}"
    if filing.parse_status not in ("ok", "partial"):
        return f"parse {filing.parse_status or 'pending'}"
    if not filing.period_of_report:
        return "missing period"
    if filing.parser_version != PARSER_VERSION:
        return f"stale parser ({filing.parser_version or 'unknown'})"
    status = item_status(filing.parse_notes or {}, item)
    return "" if status == "ok" else f"Item {item} {status} (parse {filing.parse_status})"


def ref(f: Filing) -> FilingRef:
    assert f.fiscal_year is not None and f.period_of_report is not None
    return FilingRef(
        f.id,
        f.cik,
        "",
        f.accession,
        f.fiscal_year,
        f.period_of_report,
        f.filed_date,
        f.accepted_at,
        "",
        f.form,
    )


def report(session: Session, universe: Universe, checks_path: Path | None = None) -> str:
    lo, hi = universe.fiscal_year_min, universe.fiscal_year_max
    if hi is None or hi <= lo or not universe.ciks or universe.tickers:
        raise ValueError("Specify explicit CIKs only and a bounded range of two or more years.")
    forms = ORIGINAL_FORMS.intersection(universe.forms)
    if not forms:
        raise ValueError("Universe must include an original annual form.")
    ciks = sorted(set(universe.ciks))
    checks = read_checks(checks_path, universe) if checks_path is not None else None
    # Resolve duplicates before filtering failed parses, so a later filing cannot mask a gap.
    query = (
        sa.select(Filing, Company.ticker, Company.name)
        .join(Company, Company.cik == Filing.cik)
        .where(Filing.cik.in_(ciks), Filing.form.in_(forms), Filing.fiscal_year.between(lo, hi))
        .order_by(Filing.accepted_at.asc().nulls_last(), Filing.accession)
    )
    filings: dict[tuple[int, int], Filing] = {}
    labels = {cik: f"CIK {cik}" for cik in ciks}
    expected: set[CheckKey] = set()
    for filing, ticker, name in session.execute(query):
        assert filing.fiscal_year is not None
        filings.setdefault((filing.cik, filing.fiscal_year), filing)
        if ticker or name:
            company = (ticker or name).replace("|", r"\|")
            labels[filing.cik] = f"{company} ({filing.cik})"
        expected.update((filing.cik, filing.fiscal_year, filing.accession, i) for i in ITEMS)
    if checks is not None:
        for cik in ciks:
            for year in range(lo, hi + 1):
                if (cik, year) not in filings:
                    expected.update((cik, year, "—", i) for i in ITEMS)
        if checks.keys() != expected:
            raise ValueError(
                f"Extraction checks mismatch. Missing {len(expected - checks.keys())} rows, "
                f"unexpected {len(checks.keys() - expected)} rows. Regenerate the checks."
            )

    def exclusion(f: Filing | None, item: str) -> str:
        reason = gap_reason(f, item)
        if reason or checks is None:
            return reason
        assert f is not None and f.fiscal_year is not None
        count = checks[f.cik, f.fiscal_year, f.accession, item]
        if count is None:
            return f"Item {item} source check failed"
        if len(paragraphs(f.id, item)) != count:
            raise ValueError(f"Stale paragraph count for {f.accession} Item {item}")
        return ""

    @cache
    def paragraphs(filing_id: int, item: str) -> list[Para]:
        return item_paragraphs(session, filing_id, item) or []

    mode = "Source-checked" if checks is not None else "Parser-only"
    lines = [
        f"# {mode} development baseline for {universe.name}",
        "",
        f"Parser v{PARSER_VERSION} · {len(ciks)} companies · FY{lo} to FY{hi}. "
        "Each Item must be usable in both years. A partial filing can contribute a usable Item.",
        "",
        "Equal links use the comparison key. Unlinked exact counts verbatim texts occurring "
        "once in each Item with neither occurrence linked by equality or a 1:1 replacement. "
        "These counts measure coverage. They do not establish moves or matching accuracy.",
    ]
    for item in ITEMS:
        lines.extend(
            [
                "",
                f"## Item {item}",
                "",
                "| Pair | Old / new | Equal | 1:1 replacements | Ambiguous groups | "
                "Ambiguous old / new | Standalone removed / added | Unlinked exact |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        total = Counts()
        compared = 0
        gaps = []
        for cik in ciks:
            for year in range(lo, hi):
                label = f"{labels[cik]} FY{year} → FY{year + 1}"
                old, new = filings.get((cik, year)), filings.get((cik, year + 1))
                reasons = [
                    f"FY{y} {reason}"
                    for y, f in ((year, old), (year + 1, new))
                    if (reason := exclusion(f, item))
                ]
                if reasons:
                    gaps.append(f"- {label} — " + ", ".join(reasons))
                    continue
                assert old is not None and new is not None
                pair = plan_pairs([ref(old), ref(new)])[0]
                if isinstance(pair, Gap):
                    gaps.append(f"- {label} — {pair.reason}")
                    continue
                a, b = paragraphs(old.id, item), paragraphs(new.id, item)
                if not a or not b:
                    empty = [f"FY{y}" for y, rows in ((year, a), (year + 1, b)) if not rows]
                    gaps.append(f"- {label} — no paragraphs in " + ", ".join(empty))
                    continue
                counts = measure(a, b)
                lines.append(counts.row(label))
                total = Counts(
                    *(x + y for x, y in zip(astuple(total), astuple(counts), strict=True))
                )
                compared += 1
        lines.append(total.row(f"**Total ({compared}/{compared + len(gaps)} pairs)**"))
        if gaps:
            lines.extend(["", "Excluded pairs", "", *gaps])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", required=True)
    parser.add_argument("--checks", type=Path, help="Markdown from dev_extraction_checks.py")
    args = parser.parse_args()
    if not get_settings().is_local_database():
        parser.error("This development report requires a local database.")
    try:
        universe = load_universe(args.universe)
        with session_scope() as session:
            session.execute(sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            print(report(session, universe, args.checks))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
