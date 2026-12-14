"""Synthetic filing rows and paragraphs for the development report. No database required."""

import importlib.util
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from filinglens.compare.load import Para
from filinglens.db.models import Filing
from filinglens.edgar.universe import Universe
from filinglens.versions import PARSER_VERSION

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dev_baseline.py"
spec = importlib.util.spec_from_file_location("dev_baseline", SCRIPT)
assert spec is not None and spec.loader is not None
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)

DEV = Universe("dev", ("10-K",), 2020, 2022, True, (), (10,))


def paras(*texts: str) -> list[Para]:
    return [Para(i, i + 1, (), t, False) for i, t in enumerate(texts)]


def filing(year: int) -> Filing:
    return Filing(
        id=year,
        cik=10,
        fiscal_year=year,
        period_of_report=date(year, 12, 31),
        filed_date=date(year + 1, 2, 15),
        form="10-K",
        accession=str(year),
        fetch_status="ok",
        parse_status="ok",
        parser_version=PARSER_VERSION,
        parse_notes={"items": {"1A": {"status": "ok"}, "7": {"status": "ok"}}},
    )


def render(*filings: Filing, checks: Path | None = None) -> str:
    session = Mock()
    session.execute.return_value = [(f, None, "ACME Corp") for f in filings]
    with patch.object(dev, "item_paragraphs", return_value=paras("constant")):
        return str(dev.report(session, DEV, checks))


def test_partition_and_unlinked_exact_text() -> None:
    old = paras("move", "a", "b", "c", "rewrite", "d", "split", "e", "f")
    new = paras("A", "b", "c", "changed", "d", "first", "second", "e", "f", "move")
    assert dev.measure(old, new) == dev.Counts(9, 10, 6, 1, 1, 1, 2, 1, 1, 1)
    assert dev.measure(old, new[:-1] + paras("MOVE")).unlinked_exact == 0
    assert dev.measure(old, new + paras("move")).unlinked_exact == 0


def test_partial_filing_keeps_eligible_item_and_rolls_up_pairs() -> None:
    mid = filing(2021)
    mid.parse_status = "partial"
    mid.parse_notes = {"items": {"1A": {"status": "ok"}, "7": {"status": "short"}}}
    first, second = render(filing(2020), mid, filing(2022)).split("## Item 7")
    assert "**Total (2/2 pairs)** | 2 / 2 | 2 |" in first
    assert "**Total (0/2 pairs)**" in second
    assert second.count("FY2021 Item 7 short (parse partial)") == 2


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("fetch_status", "failed", "fetch failed"),
        ("parse_status", "failed", "parse failed"),
        ("parser_version", "old", "stale parser"),
        ("period_of_report", date(2021, 2, 1), "period gap"),
        ("period_of_report", None, "missing period"),
    ],
)
def test_bad_middle_filing_does_not_create_a_bridge(field: str, value: object, reason: str) -> None:
    mid = filing(2021)
    setattr(mid, field, value)
    result = render(filing(2020), mid, filing(2022))
    assert result.count(reason) == 4
    assert result.count("**Total (0/2 pairs)**") == 2
    assert "FY2020 → FY2022" not in result


def test_missing_year_and_later_duplicate() -> None:
    assert render(filing(2020), filing(2022)).count("FY2021 missing original") == 4
    earlier = filing(2021)
    earlier.parse_status = "failed"
    assert render(filing(2020), earlier, filing(2021), filing(2022)).count("parse failed") == 4


def test_reject_unbounded_or_ticker_only_universe() -> None:
    for universe in (replace(DEV, fiscal_year_max=None), replace(DEV, ciks=(), tickers=("ABC",))):
        with pytest.raises(ValueError, match="explicit CIKs"):
            dev.report(Mock(), universe)


def checks_text() -> str:
    return "\n".join(
        [
            f"## dev extraction checks · parser v{PARSER_VERSION}",
            "",
            "Coverage counts normalized characters. Unexplained gaps exceed 40 characters.",
            "",
            "| CIK | FY | Accession | Item | Check | Found/stored | Coverage | "
            "Unexplained | Notes |",
            "|---|---|---|---|---|---|---|---|---|",
            *(
                f"| 10 | {year} | {year} | {item} | PASS | 1/1 | 99.25% | 0 |  |"
                for year in range(2020, 2023)
                for item in ("1A", "7")
            ),
        ]
    )


def test_checked_baseline_requires_pass_on_both_sides(tmp_path: Path) -> None:
    path = tmp_path / "checks.md"
    path.write_text(
        checks_text().replace(
            "2021 | 1A | PASS | 1/1 | 99.25% | 0", "2021 | 1A | FAIL | 1/1 | 95.45% | 1"
        )
    )
    rows = filing(2020), filing(2021), filing(2022)
    default = render(*rows)
    assert "Parser-only" in default and default.count("**Total (2/2 pairs)**") == 2
    first, second = render(*rows, checks=path).split("## Item 7")
    assert "Source-checked" in first and "ACME Corp (10)" in first
    assert first.count("FY2021 Item 1A source check failed") == 2
    assert "**Total (0/2 pairs)**" in first
    assert "**Total (2/2 pairs)**" in second


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("parser v", "parser vold"),
        ("## dev", "## other"),
        ("| 10 |", "| 11 |"),
        ("| 2020 |", "| 2019 |"),
        ("2020 | 1A", "wrong-accession | 1A"),
        ("| 1A |", "| 7 |"),
        ("| PASS |", "| maybe |"),
        ("| 1/1 |", "| 1/2 |"),
        ("| 1/1 |", "| 2/2 |"),
        ("99.25%", "bad"),
        ("| 0 |", "| 2 |"),
        ("| Notes |", ""),
    ],
)
def test_bad_or_stale_evidence_aborts(tmp_path: Path, before: str, after: str) -> None:
    path = tmp_path / "checks.md"
    path.write_text(checks_text().replace(before, after, 1))
    with pytest.raises(ValueError):
        render(filing(2020), filing(2021), filing(2022), checks=path)


def test_missing_row_aborts_but_explicit_both_failure_is_an_exclusion(tmp_path: Path) -> None:
    path = tmp_path / "checks.md"
    path.write_text(checks_text().rsplit("\n", 1)[0])
    with pytest.raises(ValueError, match="Missing 1 rows"):
        render(filing(2020), filing(2021), filing(2022), checks=path)
    path.write_text(
        checks_text().rsplit("\n", 2)[0]
        + "\n| 10 | 2022 | — | both | FAIL | — | — | — | missing original |"
    )
    assert render(filing(2020), filing(2021), checks=path).count("**Total (1/2 pairs)**") == 2
