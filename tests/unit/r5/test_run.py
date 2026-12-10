from __future__ import annotations

import csv
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from filinglens.r5 import packets
from filinglens.r5 import run as run_module
from filinglens.r5.audit import audit_packets
from filinglens.r5.corpus import write_snapshot
from filinglens.r5.methods import BASELINE, BUDGET_WORDS, HISTORY
from filinglens.r5.run import Prepared, RunError, RunSummary, execute, prepare

from .synth import WORLD_QUESTIONS, world_passages

T0 = datetime(2026, 12, 11, 6, 0, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 11, 6, 0, 5, tzinfo=UTC)


@pytest.fixture
def world(tmp_path: Path) -> tuple[Path, Path]:
    snap = write_snapshot(world_passages(), tmp_path / "corpus")
    questions = tmp_path / "questions.md"
    questions.write_text(WORLD_QUESTIONS, encoding="utf-8")
    assert snap.path is not None
    return questions, snap.path


def make_run(
    world: tuple[Path, Path], root: Path, seed: int = 11, now: datetime = T0
) -> tuple[Prepared, RunSummary]:
    prep = prepare(*world)
    return prep, execute(prep, root, seed=seed, now=now)


def tree(path: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(path.iterdir()) if p.is_file()}


def test_prepare_holds_question_with_year_absent_from_snapshot(
    world: tuple[Path, Path],
) -> None:
    prep = prepare(*world)
    assert [q.id for q in prep.ready] == ["q01", "q02", "q03", "q04", "q06"]
    assert prep.held == [("q05", "fiscal year(s) 2024 not in snapshot for AAPL")]


def test_end_to_end_run_then_audit(world: tuple[Path, Path], tmp_path: Path) -> None:
    prep, summary = make_run(world, tmp_path / "r5")
    assert summary.run_id == "r5-20261211T060000"
    assert sorted(p.name for p in summary.packet_dir.iterdir()) == [
        "README.md",
        "q01.md",
        "q02.md",
        "q03.md",
        "q04.md",
        "q06.md",
        "scoring_sheet.csv",
    ]
    assert sorted(p.name for p in (summary.private_dir / "traces").iterdir()) == [
        f"{q}.json" for q in ("q01", "q02", "q03", "q04", "q06")
    ]
    # held question has no packet and no sheet rows
    assert not (summary.packet_dir / "q05.md").exists()
    sheet = list(csv.DictReader((summary.packet_dir / "scoring_sheet.csv").open()))
    assert [(r["question_id"], r["side"]) for r in sheet] == [
        (q, s) for q in ("q01", "q02", "q03", "q04", "q06") for s in "AB"
    ]
    assert all(not r["sufficiency"] for r in sheet)

    report = audit_packets(summary.packet_dir, summary.private_dir)
    assert report.ok, report.findings

    # no method names anywhere in what the author sees
    for path in summary.packet_dir.iterdir():
        low = path.read_text(encoding="utf-8").lower()
        assert BASELINE not in low and "history" not in low.replace("the history of", "")

    key = json.loads((summary.private_dir / "key.json").read_text())
    assert list(key) == ["q01", "q02", "q03", "q04", "q06"]
    assert all(
        v in ({"A": BASELINE, "B": HISTORY}, {"A": HISTORY, "B": BASELINE}) for v in key.values()
    )

    manifest = json.loads((summary.private_dir / "manifest.json").read_text())
    assert manifest["seed"] == 11 and manifest["run_id"] == summary.run_id
    assert manifest["questions"]["sha256"] == prep.questions_sha256
    assert manifest["snapshot"]["sha256"] == prep.snapshot.sha256
    assert manifest["snapshot"]["id"] == prep.snapshot.snapshot_id
    assert manifest["parameters"]["budget_words"] == BUDGET_WORDS
    assert manifest["questions"]["held"][0]["id"] == "q05"
    assert manifest["packet_files_sha256"] == summary.files
    assert "commit" in manifest["code_revision"]


def test_budget_is_enforced_on_displayed_text(world: tuple[Path, Path], tmp_path: Path) -> None:
    _, summary = make_run(world, tmp_path / "r5")
    for packet in summary.packet_dir.glob("q*.md"):
        sections = re.split(r"^## Evidence [AB]$", packet.read_text(), flags=re.M)[1:]
        for body in sections:
            text = re.sub(r"^\[[AB]\d+\] .*$", "", body, flags=re.M)
            assert len(text.replace("(no passages)", "").split()) <= BUDGET_WORDS
    trace = json.loads((summary.private_dir / "traces" / "q04.json").read_text())
    for method in (BASELINE, HISTORY):
        t = trace[method]
        assert t["words_used"] + t["unused_words"] == BUDGET_WORDS
        assert t["words_used"] == sum(s["words"] for s in t["selected"]) <= BUDGET_WORDS


def test_empty_results_still_make_a_packet_and_sheet_rows(
    world: tuple[Path, Path], tmp_path: Path
) -> None:
    _, summary = make_run(world, tmp_path / "r5")
    text = (summary.packet_dir / "q06.md").read_text()
    assert text.count("(no passages)") == 2
    assert ("q06", "A") in summary.empty_sides and ("q06", "B") in summary.empty_sides
    assert "q06" in summary.identical  # reported, not hidden
    manifest = json.loads((summary.private_dir / "manifest.json").read_text())
    assert {e["method"] for e in manifest["empty_evidence"] if e["question"] == "q06"} == {
        BASELINE,
        HISTORY,
    }
    assert audit_packets(summary.packet_dir, summary.private_dir).ok


def test_single_year_questions_give_identical_sides(
    world: tuple[Path, Path], tmp_path: Path
) -> None:
    _, summary = make_run(world, tmp_path / "r5")
    for qid in ("q01", "q02"):
        text = (summary.packet_dir / f"{qid}.md").read_text()
        a, b = text.split("## Evidence B")
        body_a = re.sub(r"^\[A\d+\]", "[X]", a.split("## Evidence A")[1], flags=re.M)
        body_b = re.sub(r"^\[B\d+\]", "[X]", b, flags=re.M)
        assert body_a.strip() == body_b.strip()
        assert qid in summary.identical


def test_same_seed_and_inputs_are_byte_identical(world: tuple[Path, Path], tmp_path: Path) -> None:
    _, one = make_run(world, tmp_path / "one", seed=3, now=T0)
    _, two = make_run(world, tmp_path / "two", seed=3, now=T1)
    assert one.run_id != two.run_id
    assert tree(one.packet_dir) == tree(two.packet_dir)
    assert (one.private_dir / "key.json").read_bytes() == (
        two.private_dir / "key.json"
    ).read_bytes()
    for q in ("q01", "q04"):
        assert (one.private_dir / "traces" / f"{q}.json").read_bytes() == (
            two.private_dir / "traces" / f"{q}.json"
        ).read_bytes()


def test_different_seed_changes_only_the_assignment(
    world: tuple[Path, Path], tmp_path: Path
) -> None:
    _, one = make_run(world, tmp_path / "one", seed=3)
    # find a seed whose assignment differs
    key_one = json.loads((one.private_dir / "key.json").read_text())
    for seed in range(4, 40):
        _, two = make_run(world, tmp_path / f"s{seed}", seed=seed)
        key_two = json.loads((two.private_dir / "key.json").read_text())
        if key_two != key_one:
            break
    else:  # pragma: no cover
        pytest.fail("no differing seed found")

    def sides(packet: Path) -> tuple[str, str]:
        _head, rest = packet.read_text().split("## Evidence A\n\n")
        a, b = rest.split("\n\n## Evidence B\n\n")
        norm = lambda s, p: re.sub(rf"^\[{p}(\d+)\]", r"[X\1]", s, flags=re.M)  # noqa: E731
        return norm(a, "A").strip(), norm(b, "B").strip()

    differed = False
    for qid in key_one:
        a1, b1 = sides(one.packet_dir / f"{qid}.md")
        a2, b2 = sides(two.packet_dir / f"{qid}.md")
        assert {a1, b1} == {a2, b2}  # same two evidence sets, possibly swapped
        if key_one[qid] != key_two[qid]:
            differed = True
            if a1 != b1:
                assert (a1, b1) == (b2, a2)
    assert differed
    assert (one.packet_dir / "scoring_sheet.csv").read_bytes() == (
        two.packet_dir / "scoring_sheet.csv"
    ).read_bytes()
    assert (one.packet_dir / "README.md").read_bytes() == (
        two.packet_dir / "README.md"
    ).read_bytes()


def test_assignment_is_balanced_on_the_questions_that_ran(
    world: tuple[Path, Path], tmp_path: Path
) -> None:
    _, summary = make_run(world, tmp_path / "r5", seed=99)
    key = json.loads((summary.private_dir / "key.json").read_text())
    a_is_baseline = sum(v["A"] == BASELINE for v in key.values())
    assert a_is_baseline in (2, 3)  # five questions ran


def test_existing_run_is_never_overwritten(world: tuple[Path, Path], tmp_path: Path) -> None:
    prep, _ = make_run(world, tmp_path / "r5")
    with pytest.raises(RunError, match="already exists"):
        execute(prep, tmp_path / "r5", seed=1, now=T0)


def test_run_with_every_question_held_refuses(tmp_path: Path) -> None:
    snap = write_snapshot([p for p in world_passages() if p.ticker == "MSFT"], tmp_path / "c")
    questions = tmp_path / "q.md"
    questions.write_text(
        "| ID | Company | Fiscal years | Question |\n|---|---|---|---|\n"
        "| q01 | AAPL | 2021 | anything |\n",
        encoding="utf-8",
    )
    assert snap.path is not None
    prep = prepare(questions, snap.path)
    assert prep.held == [("q01", "company AAPL is not in the snapshot")]
    with pytest.raises(RunError, match="nothing to run"):
        execute(prep, tmp_path / "r5", seed=1, now=T0)
    assert not (tmp_path / "r5").exists()


def test_history_differs_from_baseline_on_multi_year_questions(
    world: tuple[Path, Path], tmp_path: Path
) -> None:
    _, summary = make_run(world, tmp_path / "r5")
    trace = json.loads((summary.private_dir / "traces" / "q03.json").read_text())
    hist = trace[HISTORY]
    assert hist["chains"], "seeds and chains are recorded"
    assert hist["link_diagnostics"][0]["from_fiscal_year"] == 2021
    assert any(s["via"] == "chain" for s in hist["selected"])
    assert trace["ranking"][0]["rank"] == 1
    assert packets.SHEET_NAME not in trace  # traces never leak into packets, and vice versa


def test_private_files_are_written_before_any_packet(
    world: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[Path] = []
    real_write = run_module._write

    def recording(path: Path, text: str) -> bytes:
        written.append(path)
        return real_write(path, text)

    monkeypatch.setattr(run_module, "_write", recording)
    _, summary = make_run(world, tmp_path / "r5")
    private = [i for i, p in enumerate(written) if summary.private_dir in p.parents]
    packet = [
        i for i, p in enumerate(written) if p.name != "key.json" and p.suffix in {".md", ".csv"}
    ]
    assert private and packet and max(private) < min(packet)
    assert written[0].name == "key.json"
    assert written[max(private)].name == "manifest.json"


def test_crash_while_writing_packets_never_leaves_packets_without_a_key(
    world: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prep = prepare(*world)
    root = tmp_path / "r5"

    def boom(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "rename", boom)
    with pytest.raises(OSError, match="disk full"):
        execute(prep, root, seed=1, now=T0)
    run_id = "r5-20261211T060000"
    assert (root / "private" / run_id / "key.json").is_file()
    assert (root / "private" / run_id / "manifest.json").is_file()
    assert not (root / "packets" / run_id).exists()  # only a hidden staging folder remains
    assert all(p.name.startswith(".") for p in (root / "packets").iterdir())


def test_manifest_records_absolute_input_paths(world: tuple[Path, Path], tmp_path: Path) -> None:
    _, summary = make_run(world, tmp_path / "r5")
    manifest = json.loads((summary.private_dir / "manifest.json").read_text())
    assert Path(manifest["snapshot"]["path"]).is_absolute()
    assert Path(manifest["questions"]["path"]).is_absolute()
