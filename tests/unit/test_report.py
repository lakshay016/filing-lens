"""Generated sections, percentages and CLI provenance without a database."""

import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from filinglens import report_cli
from filinglens.cli import app
from filinglens.report import (
    CoverageReport,
    CoverageRow,
    RunMeta,
    render_coverage,
    update_section,
    write_run_record,
)

META = RunMeta("sample", 2, "2026-12-13", "abc", "5")


def test_section_is_idempotent_and_preserves_unrelated_bytes(tmp_path: Path) -> None:
    output = tmp_path / "docs/RESULTS.md"
    update_section(output, "coverage", "first")
    assert output.read_text().startswith("# Results\n\nEvery number")
    update_section(output, "alignment", "keep")
    before = output.read_bytes().replace(b"keep\n", b"keep\r\n")
    output.write_bytes(before)
    for _ in range(2):
        update_section(output, "coverage", "second\n")
        assert output.read_bytes() == before.replace(b"first", b"second")


def test_invalid_section_left_intact(tmp_path: Path) -> None:
    output = tmp_path / "RESULTS.md"
    output.write_text("<!-- BEGIN coverage -->\nkeep")
    with pytest.raises(ValueError, match="markers"):
        update_section(output, "coverage", "overwrite")
    assert output.read_text().endswith("keep")


def test_record_is_sorted(tmp_path: Path) -> None:
    output = tmp_path / "runs/test.json"
    write_run_record(output, {"z": 1, "a": 2})
    assert output.read_text() == '{\n  "a": 2,\n  "z": 1\n}\n'


def test_render_coverage() -> None:
    rows = [CoverageRow(2009, 2, 1, 0, 0, 1), CoverageRow(2010, 3, 3, 2, 1, 0)]
    result = render_coverage(
        rows, {"short:7": 1, "fetch_failed": 1, "too_short": 1}, META, excluded={"10-K/A": 2}
    )
    assert (
        result
        == """## Filing coverage

`sample` · 2 companies · 2026-12-13 UTC · commit `abc` · parser v5

| Fiscal year | Filings | Fetched | ok | partial | failed | % ok |
|---|---:|---:|---:|---:|---:|---:|
| 2009 | 2 | 1 | 0 | 0 | 1 | 0.0% |
| 2010 | 3 | 3 | 2 | 1 | 0 | 66.7% |
| Total | 5 | 4 | 2 | 1 | 1 | 40.0% |
| Fiscal 2010 and later | 3 | 3 | 2 | 1 | 0 | 66.7% |

Percentages use all eligible originals in the manifest. The three parse columns \
count only fetched filings processed by the current parser.

### Why filings are not `ok`

Each filing counts once per reason and can have multiple reasons.

- `fetch_failed` (1)
- `short:7` (1)
- `too_short` (1)

Excluded filings (counted, never guessed at) — 2 — 10-K/A (2)."""
    )


def test_no_filings_has_no_percentage() -> None:
    assert "| Total | 0 | 0 | 0 | 0 | 0 | — |" in render_coverage([], {}, META)


def test_cli_write_is_opt_in_and_refuses_dirty_src(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings
) -> None:
    config = tmp_path / "sample.toml"
    config.write_text('forms=["10-K"]\nciks=[1,2]\nfiscal_year_min=2020\nfiscal_year_max=2023\n')
    monkeypatch.setattr(report_cli, "_ROOT", tmp_path)
    monkeypatch.setattr(report_cli, "get_settings", lambda: settings)
    monkeypatch.setattr(report_cli, "session_scope", nullcontext)
    monkeypatch.setattr(
        report_cli, "_git", lambda command, *_: "abc" if command == "rev-parse" else " M src/x"
    )
    report = CoverageReport(rows=[CoverageRow(2022, 1, 1, 1, 0, 0)])
    report.examples["sample"] = ["hidden"]
    collect = Mock(return_value=report)
    monkeypatch.setattr(report_cli, "collect_coverage", collect)
    args = ["report", "coverage", "--universe", str(config)]
    runner = CliRunner()
    output = tmp_path / "docs/RESULTS.md"
    record = tmp_path / "eval/runs/coverage_sample.json"
    assert runner.invoke(app, args).exit_code == 0
    collect.assert_called_once_with(
        None, [1, 2], ("10-K",), fiscal_year_min=2020, fiscal_year_max=2023
    )
    blocked = runner.invoke(app, [*args, "--write"])
    assert blocked.exit_code == 2 and "--allow-dirty" in blocked.output
    assert not output.exists() and not record.exists()
    written = runner.invoke(app, [*args, "--write", "--allow-dirty"])
    assert written.exit_code == 0
    assert written.stdout in output.read_text()
    assert "<!-- BEGIN coverage-sample -->" in output.read_text()
    output.write_text("<!-- BEGIN coverage -->\nold\n<!-- END coverage -->\n" + output.read_text())
    assert runner.invoke(app, [*args, "--write", "--allow-dirty"]).exit_code == 0
    assert "<!-- BEGIN coverage -->\nold\n<!-- END coverage -->" in output.read_text()
    assert "hidden" not in record.read_text()
    data = json.loads(record.read_text())
    assert data["meta"]["commit"] == "abc-dirty"
    assert data["rows"][0]["ok"] == 1
