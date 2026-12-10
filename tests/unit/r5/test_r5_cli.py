from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from filinglens.cli import app
from filinglens.config import get_settings
from filinglens.r5.corpus import write_snapshot

from .synth import WORLD_QUESTIONS, world_passages

runner = CliRunner()


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """(data dir, questions file, snapshot file) with FL_DATA_DIR pointing at the data dir."""
    data = tmp_path / "data"
    monkeypatch.setenv("FL_DATA_DIR", str(data))
    get_settings.cache_clear()
    snap = write_snapshot(world_passages(), data / "r5" / "corpus")
    questions = tmp_path / "questions.md"
    questions.write_text(WORLD_QUESTIONS, encoding="utf-8")
    assert snap.path is not None
    return data, questions, snap.path


def invoke(*args: str) -> tuple[int, str]:
    result = runner.invoke(app, ["r5", *args])
    return result.exit_code, result.output


def test_sub_app_is_registered() -> None:
    code, out = invoke("--help")
    assert code == 0
    for name in ("snapshot", "run", "audit", "freeze", "score"):
        assert name in out
    assert "r5" in runner.invoke(app, ["--help"]).output


def test_dry_run_validates_and_writes_nothing(env: tuple[Path, Path, Path]) -> None:
    data, questions, snap = env
    before = sorted(p for p in data.rglob("*"))
    code, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--dry-run")
    assert code == 0, out
    assert "6 parsed, 5 runnable, 1 held" in out
    assert "held q05" in out and "dry run" in out
    assert sorted(p for p in data.rglob("*")) == before


def test_run_then_audit_then_planted_leak(env: tuple[Path, Path, Path]) -> None:
    data, questions, snap = env
    code, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--seed", "5")
    assert code == 0, out
    match = re.search(r"run (r5-\d{8}T\d{6}): 5 packets", out)
    assert match, out
    run_id = match.group(1)
    assert "empty evidence: q06 side A" in out and "empty evidence: q06 side B" in out
    assert (data / "r5" / "packets" / run_id / "scoring_sheet.csv").is_file()
    assert (data / "r5" / "private" / run_id / "key.json").is_file()
    # the key never goes to stdout
    assert '"A"' not in out and "history" not in out

    code, out = invoke("audit", "--run", run_id)
    assert code == 0 and "audit passed" in out

    readme = data / "r5" / "packets" / run_id / "README.md"
    readme.write_text(readme.read_text() + "\nproduced by the history method\n", encoding="utf-8")
    code, out = invoke("audit", "--run", run_id)
    assert code == 1 and "FINDING" in out and "audit failed" in out


def test_unknown_run_and_bad_inputs_exit_2(env: tuple[Path, Path, Path], tmp_path: Path) -> None:
    _, questions, snap = env
    assert invoke("audit", "--run", "r5-19990101T000000")[0] == 2
    bad = tmp_path / "bad.md"
    bad.write_text("no table here", encoding="utf-8")
    code, out = invoke("run", "--questions", str(bad), "--snapshot", str(snap))
    assert code == 2 and "no question table" in out
    code, _ = invoke(
        "run", "--questions", str(questions), "--snapshot", str(tmp_path / "nope.jsonl")
    )
    assert code == 2


def run_id_of(out: str) -> str:
    match = re.search(r"run (r5-\d{8}T\d{6}):", out)
    assert match, out
    return match.group(1)


def fill_sheet(sheet: Path, sufficiency: str = "partial", wrong_year: str = "n") -> None:
    rows = list(csv.reader(sheet.open(encoding="utf-8")))
    for row in rows[1:]:
        row[2], row[4] = sufficiency, wrong_year
    with sheet.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)


def test_check_sheet_freeze_and_score_round_trip(env: tuple[Path, Path, Path]) -> None:
    data, questions, snap = env
    _, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--seed", "1")
    run_id = run_id_of(out)
    sheet = data / "r5" / "packets" / run_id / "scoring_sheet.csv"

    # blank sheet: check-sheet lists every blank cell and exits 1; freeze refuses
    code, out = invoke("check-sheet", "--run", run_id)
    assert code == 1 and "blank: line 2 (q01 A): sufficiency" in out and "20 blank" in out
    code, out = invoke("freeze", "--run", run_id)
    assert code == 1 and "allow-incomplete" in out and "q01 A): sufficiency" in out
    assert not (data / "r5" / "private" / run_id / "sheet.frozen").exists()

    # a typo is refused even with the flag
    fill_sheet(sheet)
    sheet.write_text(sheet.read_text().replace("q01,A,partial", "q01,A,partail", 1))
    code, out = invoke("check-sheet", "--run", run_id)
    assert code == 1 and "invalid" in out and "partail" in out
    assert invoke("freeze", "--run", run_id, "--allow-incomplete")[0] == 1

    fill_sheet(sheet)
    code, out = invoke("check-sheet", "--run", run_id)
    assert code == 0 and "sheet is complete" in out
    code, out = invoke("freeze", "--run", run_id)
    assert code == 0 and "sha256" in out
    code, out = invoke("score", "--run", run_id)
    assert code == 0 and "Questions scored: 5 of 5" in out and "blank wrong_year: 0" in out

    # changing the sheet after the freeze is caught
    fill_sheet(sheet, "sufficient")
    code, out = invoke("score", "--run", run_id)
    assert code == 1 and "changed since it was frozen" in out
    assert invoke("freeze", "--run", run_id)[0] == 1


def test_freeze_allow_incomplete_then_score_reports_blanks(
    env: tuple[Path, Path, Path],
) -> None:
    data, questions, snap = env
    _, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--seed", "1")
    run_id = run_id_of(out)
    sheet = data / "r5" / "packets" / run_id / "scoring_sheet.csv"
    fill_sheet(sheet, wrong_year="")
    code, out = invoke("freeze", "--run", run_id, "--allow-incomplete")
    assert code == 0, out
    code, out = invoke("score", "--run", run_id)
    assert code == 0 and "blank wrong_year: 5" in out
