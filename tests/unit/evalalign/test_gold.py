"""Gold files, labels and the exact-match-only rule (task 1.9). No database."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from filinglens.evalalign import gold
from filinglens.evalalign.gold import (
    GoldEdge,
    GoldError,
    GoldFile,
    GoldHeader,
    GoldRef,
    ParaView,
    derive_label,
    gold_path,
    load_gold,
    prefill,
    save_gold,
    validate_gold,
)

REPO = Path(__file__).resolve().parents[3]


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def para(seq: int, text: str, masked: str | None = None) -> ParaView:
    return ParaView(
        seq=seq,
        text=text,
        heading_path=(),
        is_table=False,
        exact_hash=sha(text),
        masked_hash=sha(masked if masked is not None else text),
    )


def ref(p: ParaView) -> GoldRef:
    return GoldRef(p.seq, p.exact_hash)


def header(**kw: object) -> GoldHeader:
    base = {
        "old_accession": "0000000001-22-000001",
        "new_accession": "0000000001-23-000001",
        "item": "1A",
        "parser_version": "6",
        "n_old": 2,
        "n_new": 2,
        "complete": True,
        "labelled_at": "2026-11-20T15:04:05Z",
        "seconds_spent": 90,
    }
    base.update(kw)
    return GoldHeader(**base)  # type: ignore[arg-type]


OLD = [para(10, "alpha"), para(11, "revenue was 5", masked="revenue was N")]
NEW = [para(20, "alpha"), para(21, "revenue was 7", masked="revenue was N")]


def valid_file() -> GoldFile:
    return GoldFile(
        header(),
        (
            GoldEdge("unchanged", (ref(OLD[0]),), (ref(NEW[0]),), True),
            GoldEdge("rollforward", (ref(OLD[1]),), (ref(NEW[1]),), False),
        ),
    )


# ------------------------------------------------------------------------- file format


def test_round_trip(tmp_path: Path) -> None:
    path = gold_path(tmp_path, "A-1", "B-2", "1A")
    assert path.name == "A-1__B-2__1A.jsonl"
    save_gold(path, valid_file())
    assert load_gold(path) == valid_file()
    lines = path.read_text().splitlines()
    assert json.loads(lines[0])["type"] == "header"
    assert json.loads(lines[1]) == {
        "type": "edge",
        "label": "unchanged",
        "old": [{"seq": 10, "hash": OLD[0].exact_hash}],
        "new": [{"seq": 20, "hash": NEW[0].exact_hash}],
        "prefilled": True,
    }


def test_save_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "gold" / "f.jsonl"
    save_gold(path, valid_file())
    before = path.read_text()

    def boom(_: GoldFile) -> str:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(gold, "dumps_gold", boom)
    with pytest.raises(RuntimeError):
        save_gold(path, replace(valid_file(), header=header(complete=False)))
    assert path.read_text() == before  # the old file is intact
    assert [p.name for p in path.parent.iterdir()] == ["f.jsonl"]  # no temp file left


def test_load_rejects_bad_files(tmp_path: Path) -> None:
    empty = tmp_path / "e.jsonl"
    empty.write_text("")
    with pytest.raises(GoldError):
        load_gold(empty)
    no_header = tmp_path / "n.jsonl"
    no_header.write_text('{"type": "edge", "label": "added", "old": [], "new": []}\n')
    with pytest.raises(GoldError):
        load_gold(no_header)
    bad_label = tmp_path / "b.jsonl"
    save_gold(bad_label, valid_file())
    bad_label.write_text(bad_label.read_text().replace('"unchanged"', '"identical"'))
    with pytest.raises(GoldError):
        load_gold(bad_label)


# ------------------------------------------------------------------------- derive_label


def test_derive_label_one_to_one() -> None:
    a = para(1, "same")
    assert derive_label([a], [para(5, "same")], moved=False) == "unchanged"
    assert derive_label([a], [para(5, "same")], moved=True) == "moved"
    old = para(1, "x 5", masked="x N")
    assert derive_label([old], [para(5, "x 7", masked="x N")], moved=False) == "rollforward"
    assert derive_label([old], [para(5, "different")], moved=False) == "modified"


def test_derive_label_split_merge_added_deleted() -> None:
    one = para(3, "one")
    assert derive_label([one], [para(8, "a"), para(9, "b")]) == "split"
    assert derive_label([para(8, "a"), para(9, "b")], [one]) == "merged"
    assert derive_label([], [one]) == "added"
    assert derive_label([one], []) == "deleted"


def test_derive_label_requires_adjacency() -> None:
    one = para(3, "one")
    with pytest.raises(GoldError, match="adjacent"):
        derive_label([one], [para(8, "a"), para(10, "b")])
    with pytest.raises(GoldError, match="adjacent"):
        derive_label([para(8, "a"), para(10, "b")], [one])
    # order of the arguments does not matter, only the positions
    assert derive_label([one], [para(9, "b"), para(8, "a")]) == "split"


@pytest.mark.parametrize(("n_old", "n_new"), [(0, 0), (2, 2), (3, 1), (1, 3), (0, 2), (2, 0)])
def test_derive_label_rejects_other_shapes(n_old: int, n_new: int) -> None:
    olds = [para(i, f"o{i}") for i in range(n_old)]
    news = [para(i, f"n{i}") for i in range(n_new)]
    with pytest.raises(GoldError):
        derive_label(olds, news)


def test_derive_label_moved_only_one_to_one() -> None:
    with pytest.raises(GoldError, match="one-to-one"):
        derive_label([para(1, "a")], [para(2, "b"), para(3, "c")], moved=True)


# ----------------------------------------------------------------------------- prefill


def test_prefill_exact_unique_matches_only() -> None:
    old = [
        para(0, "unique same"),
        para(1, "dup"),
        para(2, "dup"),
        para(3, "reworded old"),
        para(4, "numbers 5", masked="numbers N"),
        para(5, "only old"),
    ]
    new = [
        para(10, "dup"),
        para(11, "numbers 7", masked="numbers N"),
        para(12, "unique same"),
        para(13, "reworded new"),
    ]
    edges = prefill(old, new)
    assert [(e.old[0].seq, e.new[0].seq) for e in edges] == [(0, 12)]
    assert all(e.label == "unchanged" and e.prefilled for e in edges)


def test_prefill_ignores_hash_duplicated_on_either_side() -> None:
    assert prefill([para(0, "x")], [para(5, "x"), para(6, "x")]) == []
    assert prefill([para(0, "x"), para(1, "x")], [para(5, "x")]) == []
    assert prefill([], []) == []


# --------------------------------------------------------------------------- validation


def test_valid_file_has_no_problems() -> None:
    assert validate_gold(valid_file(), OLD, NEW) == []


def test_validate_catches_hash_and_seq_mismatch() -> None:
    changed_new = [NEW[0], para(21, "revenue was 9", masked="revenue was N")]
    problems = validate_gold(valid_file(), OLD, changed_new)
    assert any("hash does not match" in p for p in problems)
    missing = validate_gold(valid_file(), OLD, NEW[:1])
    assert any("does not exist" in p for p in missing)
    assert any("paragraph counts changed" in p for p in missing)


def test_validate_catches_paragraph_in_two_edges() -> None:
    gf = valid_file()
    dup = GoldEdge("modified", (ref(OLD[0]),), (ref(NEW[1]),), False)
    problems = validate_gold(replace(gf, edges=(*gf.edges, dup)), OLD, NEW)
    assert any("in two edges" in p for p in problems)


def test_validate_catches_unassigned_when_complete() -> None:
    gf = valid_file()
    short = replace(gf, edges=gf.edges[:1])
    problems = validate_gold(short, OLD, NEW)
    assert any("1 old paragraph(s) are in no edge" in p for p in problems)
    assert any("1 new paragraph(s) are in no edge" in p for p in problems)
    # a work in progress may leave paragraphs unassigned
    assert validate_gold(replace(short, header=header(complete=False)), OLD, NEW) == []


def test_validate_catches_shape_label_mismatch() -> None:
    bad = GoldFile(
        header(complete=False),
        (GoldEdge("split", (ref(OLD[0]),), (ref(NEW[0]),), False),),
    )
    assert any("does not fit the label" in p for p in validate_gold(bad, OLD, NEW))


def test_validate_catches_label_that_does_not_follow_from_the_links() -> None:
    bad = GoldFile(
        header(complete=False),
        (GoldEdge("unchanged", (ref(OLD[1]),), (ref(NEW[1]),), False),),
    )
    assert any("links give rollforward" in p for p in validate_gold(bad, OLD, NEW))


def test_validate_catches_non_adjacent_split() -> None:
    old = [para(1, "a")]
    new = [para(5, "b"), para(7, "c")]
    bad = GoldFile(
        header(complete=False, n_old=1, n_new=2),
        (GoldEdge("split", (ref(old[0]),), (ref(new[0]), ref(new[1])), False),),
    )
    assert any("adjacent" in p for p in validate_gold(bad, old, new))


# ------------------------------------------------------------ the exact-match-only rule

FORBIDDEN = re.compile(r"filinglens\.align|sklearn|tfidf", re.IGNORECASE)


def _guarded_sources() -> list[Path]:
    files = sorted((REPO / "tools" / "labeler").rglob("*"))
    files += [
        REPO / "src" / "filinglens" / "evalalign" / "gold.py",
        REPO / "src" / "filinglens" / "evalalign" / "sample.py",
    ]
    return [f for f in files if f.is_file() and "__pycache__" not in f.parts]


def test_labeler_never_imports_the_aligner_or_similarity_code() -> None:
    files = _guarded_sources()
    assert any(f.name == "server.py" for f in files)
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not FORBIDDEN.search(text), f"{path} mentions the aligner, sklearn or tf-idf"
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(text)):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *(f"{base}.{a.name}" for a in node.names)]
            for name in names:
                assert not name.startswith(("filinglens.align", "sklearn")), (path, name)
