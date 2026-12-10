from __future__ import annotations

import re
import sys
import types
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


def make_fake_score(calls: list[tuple[str, Path, Path]]) -> types.ModuleType:
    mod = types.ModuleType("filinglens.r5.score")

    class ScoreError(Exception):
        pass

    def freeze_sheet(sheet_path: Path, private_dir: Path) -> str:
        calls.append(("freeze", sheet_path, private_dir))
        return "ab" * 32

    def score_run(sheet_path: Path, private_dir: Path) -> str:
        calls.append(("score", sheet_path, private_dir))
        if not (private_dir / "key.json").is_file():
            raise ScoreError("no key")
        return "SUMMARY-OBJECT"

    mod.ScoreError = ScoreError  # type: ignore[attr-defined]
    mod.freeze_sheet = freeze_sheet  # type: ignore[attr-defined]
    mod.score_run = score_run  # type: ignore[attr-defined]
    mod.format_summary = lambda s: f"formatted {s}"  # type: ignore[attr-defined]
    return mod


def test_freeze_and_score_call_the_score_module(
    env: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, questions, snap = env
    _, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--seed", "1")
    run_id = re.search(r"run (r5-\d{8}T\d{6}):", out).group(1)  # type: ignore[union-attr]
    calls: list[tuple[str, Path, Path]] = []
    monkeypatch.setitem(sys.modules, "filinglens.r5.score", make_fake_score(calls))

    code, out = invoke("freeze", "--run", run_id)
    assert code == 0 and ("ab" * 32) in out
    code, out = invoke("score", "--run", run_id)
    assert code == 0 and "formatted SUMMARY-OBJECT" in out
    packet_dir = data / "r5" / "packets" / run_id
    private_dir = data / "r5" / "private" / run_id
    assert calls == [
        ("freeze", packet_dir / "scoring_sheet.csv", private_dir),
        ("score", packet_dir / "scoring_sheet.csv", private_dir),
    ]
    (private_dir / "key.json").unlink()
    code, out = invoke("score", "--run", run_id)
    assert code == 1 and "no key" in out


def test_missing_score_module_is_a_clean_error(
    env: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _data, questions, snap = env
    _, out = invoke("run", "--questions", str(questions), "--snapshot", str(snap), "--seed", "1")
    run_id = re.search(r"run (r5-\d{8}T\d{6}):", out).group(1)  # type: ignore[union-attr]
    monkeypatch.setitem(sys.modules, "filinglens.r5.score", None)
    code, out = invoke("freeze", "--run", run_id)
    assert code == 2 and "scoring module not available" in out
