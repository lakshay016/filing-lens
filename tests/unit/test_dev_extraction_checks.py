"""Synthetic coverage checks without database, real filings or network access."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from scripts import dev_extraction_checks as dev

from filinglens.db.models import Filing, Paragraph
from filinglens.edgar.store import raw_path, write_raw
from filinglens.edgar.universe import Universe
from filinglens.versions import PARSER_VERSION

UNIVERSE = Universe("synthetic", ("10-K", "10-K/A"), 2022, 2022, True, (), (42,))
RISK = "Material risks could affect future operations. " * 60
MD = "Our financial condition changed this year. " * 60
DOC = (
    f"<html><body><p><b>Item 1A. Risk Factors</b></p><p>{RISK}</p>"
    "<p><b>Item 1B. Unresolved Staff Comments</b></p><p>None.</p>"
    f"<p><b>Item 7. Management's Discussion and Analysis</b></p><p>{MD}</p>"
    "<p><b>Item 7A. Market Risk</b></p><p>Details.</p></body></html>"
).encode()


def filing() -> Filing:
    return Filing(
        id=1,
        cik=42,
        accession="example",
        fiscal_year=2022,
        primary_document="report.htm",
        parser_version=PARSER_VERSION,
        fetch_status="ok",
        parse_status="partial",
        parse_notes={"items": {item: {"status": "ok"} for item in dev.ITEMS}},
    )


def test_batch_matches_single_checks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = filing()
    f.raw_sha256, _ = write_raw(raw_path(tmp_path, 42, "example", "report.htm"), DOC)
    paragraphs = [
        Paragraph(item=item, seq=i, heading_path=[], is_table=False, text=text)
        for i, (item, text) in enumerate((("1A", RISK), ("7", MD)))
    ]
    session = Mock()
    session.scalars.side_effect = [[f], paragraphs]
    assert dev.batch(session, UNIVERSE, tmp_path) == 0
    query = session.scalars.call_args_list[0].args[0]
    sql = str(query.compile(compile_kwargs={"literal_binds": True}))
    assert "filing.cik IN (42)" in sql and "filing.fiscal_year BETWEEN 2022 AND 2022" in sql
    assert "filing.form IN ('10-K')" in sql
    output = capsys.readouterr().out
    for p in paragraphs:
        single = dev.ce.analyse(DOC, [dev.ce.StoredParagraph(p.seq, p.text)], p.item, "example")
        assert single.passed
        assert f"example | {p.item} | PASS | 1/1 | {single.recon.coverage:.2%} | 0" in output


def test_missing_text_visible() -> None:
    stored = {"1A": [dev.ce.StoredParagraph(0, RISK[:1500])], "7": []}
    risk, md = dev.reports(DOC, stored, "example")
    assert risk.recon.unexplained
    assert not dev.row(risk, "ok", set())[1]
    assert "no stored paragraphs" in dev.row(md, "ok", set())[0]
    risk.recon.not_found.append(dev.ce.NotFound(2, "example", "not found"))
    assert "1 not located in order (1 tables)" in dev.row(risk, "ok", {2})[0]


def test_unavailable_inputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    session = Mock()
    stale = filing()
    stale.parser_version = "old"
    session.scalars.side_effect = [[], [stale, filing()]]
    assert dev.batch(session, UNIVERSE, tmp_path) == 1
    assert dev.batch(session, UNIVERSE, tmp_path) == 1
    output = capsys.readouterr().out
    assert "missing original" in output and "parser old" in output and "FileNotFoundError" in output
