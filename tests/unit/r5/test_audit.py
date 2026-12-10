from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from filinglens.r5 import packets
from filinglens.r5.audit import audit_packets, private_terms
from filinglens.r5.corpus import write_snapshot
from filinglens.r5.run import RunSummary, execute, prepare

from .synth import WORLD_QUESTIONS, world_passages

SEED = 424242


@pytest.fixture
def run(tmp_path: Path) -> RunSummary:
    snap = write_snapshot(world_passages(), tmp_path / "corpus")
    questions = tmp_path / "questions.md"
    questions.write_text(WORLD_QUESTIONS, encoding="utf-8")
    assert snap.path is not None
    return execute(
        prepare(questions, snap.path),
        tmp_path / "r5",
        seed=SEED,
        now=datetime(2026, 12, 11, 6, 0, 0, tzinfo=UTC),
    )


@pytest.fixture
def copy_of_packets(run: RunSummary, tmp_path: Path) -> Path:
    dest = tmp_path / "planted"
    shutil.copytree(run.packet_dir, dest)
    return dest


def findings(packet_dir: Path, run: RunSummary) -> list[str]:
    return audit_packets(packet_dir, run.private_dir).findings


def edit(path: Path, old: str, new: str, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, count), encoding="utf-8")


def test_clean_output_passes(run: RunSummary) -> None:
    report = audit_packets(run.packet_dir, run.private_dir)
    assert report.ok, report.findings
    assert audit_packets(run.packet_dir).ok  # also without the private folder


def test_private_terms_come_from_key_names_and_seed(run: RunSummary) -> None:
    words, numbers = private_terms(run.private_dir)
    assert {"baseline", "history", "key.json", "manifest.json", "traces"} <= set(words)
    assert numbers == [str(SEED)]
    assert private_terms(None) == ([], [])


@pytest.mark.parametrize(
    "term", ["baseline", "History", "LEXICAL", "bm25", "chain", "seed", "score", "trace", "method"]
)
def test_planted_term_in_a_citation_line_fails(
    copy_of_packets: Path, run: RunSummary, term: str
) -> None:
    edit(copy_of_packets / "q01.md", "· Item 1A ¶", f"· {term} · Item 1A ¶")
    found = findings(copy_of_packets, run)
    assert any(term.lower() in f.lower() for f in found)


def test_planted_terms_in_headers_readme_sheet_and_file_names_fail(
    copy_of_packets: Path, run: RunSummary
) -> None:
    edit(copy_of_packets / "q02.md", "- Company:", "- Company (baseline):")
    edit(copy_of_packets / "README.md", "# Judging", "# Judging by method")
    edit(copy_of_packets / "scoring_sheet.csv", "q01,A,", "q01,A,history")
    (copy_of_packets / "trace_q01.md").write_text("x", encoding="utf-8")
    found = findings(copy_of_packets, run)
    assert any(f.startswith("q02.md:3") and "baseline" in f for f in found)
    assert any(f.startswith("README.md") and "method" in f for f in found)
    assert any(f.startswith("scoring_sheet.csv") and "history" in f for f in found)
    assert any("trace_q01.md" in f and "trace" in f for f in found)
    assert any("trace_q01.md: unexpected file" in f for f in found)


def test_seed_number_in_readme_fails_but_paragraph_number_is_fine(
    copy_of_packets: Path, run: RunSummary
) -> None:
    edit(copy_of_packets / "README.md", "# Judging", f"# Judging {SEED}")
    assert any("run seed" in f for f in findings(copy_of_packets, run))
    # a paragraph number equal to the seed is not a leak
    other = copy_of_packets.parent / "other"
    shutil.copytree(run.packet_dir, other)
    edit(other / "q01.md", "Item 1A ¶ 2\n", f"Item 1A ¶ {SEED}\n")
    assert not any("run seed" in f for f in findings(other, run))


def test_generic_terms_in_verbatim_text_and_question_are_notes_not_findings(
    copy_of_packets: Path, run: RunSummary
) -> None:
    # real filings say "supply chain" and "methods"; the author's question may too
    edit(copy_of_packets / "q01.md", "Why could a", "Why could a supply chain method in a")
    first_text = "depends on a single supplier"
    edit(copy_of_packets / "q01.md", first_text, f"{first_text} in the supply chain history")
    report = audit_packets(copy_of_packets, run.private_dir)
    assert report.ok, report.findings
    joined = "\n".join(report.notes)
    assert "'chain'" in joined and "'method'" in joined and "'history'" in joined


def test_sides_that_differ_in_format_fail(copy_of_packets: Path, run: RunSummary) -> None:
    q = copy_of_packets / "q03.md"
    text = q.read_text(encoding="utf-8")
    assert "[B1]" in text
    # wrong side letter on a B passage
    edit(q, "[B1]", "[A1]")
    assert any("wrong side letter" in f for f in findings(copy_of_packets, run))


def test_id_numbering_order_and_marker_rules(copy_of_packets: Path, run: RunSummary) -> None:
    q = copy_of_packets / "q04.md"
    edit(q, "[A2]", "[A5]")
    assert any("IDs must run 1..n" in f for f in findings(copy_of_packets, run))
    edit(copy_of_packets / "q06.md", "(no passages)", "", count=1)
    assert any(f.startswith("q06.md: Evidence A") for f in findings(copy_of_packets, run))


def test_extra_section_and_stray_content_fail(copy_of_packets: Path, run: RunSummary) -> None:
    q = copy_of_packets / "q06.md"
    q.write_text(q.read_text(encoding="utf-8") + "\n## Extra\n", encoding="utf-8")
    # "## Extra" lands inside Evidence B as text before any citation
    assert any("q06.md" in f for f in findings(copy_of_packets, run))


def test_budget_overrun_fails(copy_of_packets: Path, run: RunSummary) -> None:
    q = copy_of_packets / "q06.md"
    long_text = " ".join(["word"] * (packets_budget() + 1))
    edit(
        q,
        "## Evidence A\n\n(no passages)",
        f"## Evidence A\n\n[A1] Apple Inc. · FY2022 · 10-K "
        f"0000320193-22-100022 · Item 1A ¶ 1\n\n{long_text}",
    )
    assert any("exceeds the 800-word budget" in f for f in findings(copy_of_packets, run))


def packets_budget() -> int:
    from filinglens.r5.methods import BUDGET_WORDS

    return BUDGET_WORDS


def test_sheet_must_match_packets(copy_of_packets: Path, run: RunSummary) -> None:
    sheet = copy_of_packets / packets.SHEET_NAME
    lines = sheet.read_text(encoding="utf-8").splitlines()
    sheet.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    assert any("rows do not match" in f for f in findings(copy_of_packets, run))
    sheet.write_text("a,b\n", encoding="utf-8")
    assert any("header" in f for f in findings(copy_of_packets, run))


def test_missing_pieces_and_empty_folder(tmp_path: Path, run: RunSummary) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    found = audit_packets(empty).findings
    assert "no packet files found" in found
    assert any("missing" in f for f in found)
    assert audit_packets(tmp_path / "nope").findings
