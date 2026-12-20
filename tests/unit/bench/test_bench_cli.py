"""End-to-end `fl bench` flow on synthetic data: no network, files under tmp_path."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from filinglens.cli import app
from filinglens.config import get_settings

from .synth import manifest_toml, mcp_run, run

runner = CliRunner()


def invoke(*args: str) -> tuple[int, str]:
    result = runner.invoke(app, ["bench", *args])
    return result.exit_code, result.output


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    data = tmp_path / "data"
    monkeypatch.setenv("FL_DATA_DIR", str(data))
    get_settings.cache_clear()
    yield data
    get_settings.cache_clear()


def test_full_flow(tmp_path: Path, data_dir: Path) -> None:
    manifest = tmp_path / "m.toml"
    manifest.write_text(manifest_toml(questions=2, repeats=1), encoding="utf-8")

    code, out = invoke("validate-manifest", str(manifest), "--schedule")
    assert code == 0, out
    assert "SYNTHETIC" in out and "frozen: no" in out and "schedule for syn_x" in out

    runs = tmp_path / "runs.json"
    runs.write_text(json.dumps([run()]), encoding="utf-8")
    code, out = invoke("record", "--manifest", str(manifest), "--run", str(runs))
    assert code == 2 and "not frozen" in out

    code, out = invoke("freeze-manifest", str(manifest))
    assert code == 0, out

    batch = [
        run(),
        run(question_id="SYN-Q02"),
        mcp_run("B"),
        mcp_run("B", question_id="SYN-Q02"),
        mcp_run("C", tools=("compare_sections",)),
        mcp_run("C", question_id="SYN-Q02", tools=("get_paragraph_history",)),
        mcp_run("C", run_type="static_replay"),
    ]
    runs.write_text(json.dumps(batch), encoding="utf-8")
    code, out = invoke("record", "--manifest", str(manifest), "--run", str(runs))
    assert code == 0, out
    assert out.count("counts as MCP run") == 4
    assert "static_replay, not an MCP run" in out
    records_path = data_dir / "bench" / "syn-study" / "runs.jsonl"
    assert len(records_path.read_text(encoding="utf-8").splitlines()) == 7

    must_see = tmp_path / "must_see.json"
    must_see.write_text(json.dumps({"SYN-Q01": ["SYN-REF-1"]}), encoding="utf-8")
    code, out = invoke("blind", "--manifest", str(manifest), "--must-see", str(must_see))
    assert code == 0, out
    sheet_path = data_dir / "bench" / "syn-study" / "sheets" / "sheet.json"
    assert (data_dir / "bench" / "syn-study" / "private" / "key.json").exists()

    code, out = invoke("unblind", "--manifest", str(manifest))
    assert code == 1 and "not frozen" in out

    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    for item in sheet["items"]:
        item["score"].update(
            status="scored",
            must_see={k: "recovered" for k in item["score"]["must_see"]},
            unsupported_claims=0,
            wrong_year_answers="unknown",
            scorer="syn-reviewer",
        )
    sheet_path.write_text(json.dumps(sheet), encoding="utf-8")
    code, out = invoke("freeze-scores", "--sheet", str(sheet_path))
    assert code == 0, out
    code, out = invoke("unblind", "--manifest", str(manifest))
    assert code == 0 and "unblinded 7" in out, out

    report = tmp_path / "report.json"
    code, out = invoke("compare", "--manifest", str(manifest), "--out", str(report))
    assert code == 0, out
    assert out.startswith("SYNTHETIC DATA")
    data = json.loads(report.read_text(encoding="utf-8"))
    ca = [
        r for r in data["results"]
        if (r["assistant"], r["task_type"], r["metric"], r["contrast"])
        == ("syn_x", "all", "unsupported_claims", "C-A")
    ]  # fmt: skip
    assert ca[0]["n"] == 2 and ca[0]["mean_diff"] == 0.0
    code, out = invoke("compare", "--manifest", str(manifest), "--run-class", "static_replay")
    assert code == 0 and "STATIC REPLAY DIAGNOSTIC" in out


def test_edited_manifest_is_refused(tmp_path: Path, data_dir: Path) -> None:
    manifest = tmp_path / "m.toml"
    manifest.write_text(manifest_toml(), encoding="utf-8")
    assert invoke("freeze-manifest", str(manifest))[0] == 0
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace("repeats = 2", "repeats = 3"),
        encoding="utf-8",
    )
    code, out = invoke("validate-manifest", str(manifest))
    assert code == 2 and "changed after freezing" in out
