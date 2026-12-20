"""Filing-level alignment: cross-Item moves and validation (brief 1.8, M5 and M6)."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pytest

from filinglens.align import (
    AlignConfig,
    AlignmentError,
    Edge,
    FilingAlignment,
    Para,
    align_filing,
    validate_filing,
)
from filinglens.align.store import item_plan
from tests.unit.align.helpers import stub_sim

M0 = "Management discussion opening paragraph."
T = "Text that relocated from one Item to another."  # 8 tokens
R0 = "Risk factor opening paragraph."
C = "Cybersecurity program described here."
D = "A brand new cybersecurity paragraph."

NO_SIM = stub_sim({})


def para(key: int, item: str, text: str) -> Para:
    return Para.from_text(key, item, key, text)


def unchanged(o: int, n: int) -> Edge:
    return Edge("unchanged", (o,), (n,), 1.0, 0, 0, 0.0, stage=1)


def moved_cross(o: int, n: int) -> Edge:
    return Edge("moved", (o,), (n,), 1.0, 0, 0, 0.0, cross_item=True, stage=3)


# M5
def test_cross_item_move() -> None:
    old = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0), para(6, "7", T)]}
    new = {"1A": [para(0, "1A", R0), para(1, "1A", T)], "7": [para(5, "7", M0)]}
    result = align_filing(old, new, ["1A", "7"], NO_SIM)
    assert result == FilingAlignment(
        item_edges={"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]},
        cross_item_edges=[moved_cross(6, 1)],
    )


def test_aligned_items_come_out_in_canonical_order() -> None:
    old = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0)]}
    new = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0)]}
    result = align_filing(old, new, ["7", "1A"], NO_SIM)
    assert list(result.item_edges) == ["1A", "7"]


# M6
def test_one_sided_item() -> None:
    old = {"7": [para(0, "7", M0), para(1, "7", C)]}
    new = {"7": [para(0, "7", M0)], "1C": [para(5, "1C", C), para(6, "1C", D)]}
    result = align_filing(old, new, ["7"], NO_SIM)
    assert result == FilingAlignment(
        item_edges={"7": [unchanged(0, 0)]},
        cross_item_edges=[moved_cross(1, 5)],
    )  # d gets no edge


def test_same_item_pairs_are_not_cross_item() -> None:
    # an Item present on both sides but not aligned (short, say): its paragraphs only
    # enter the pool, and a pair inside it is not a cross-Item move
    old = {"7": [para(0, "7", M0)], "1A": [para(1, "1A", T)]}
    new = {"7": [para(0, "7", M0)], "1A": [para(1, "1A", T)]}
    result = align_filing(old, new, ["7"], NO_SIM)
    assert result.cross_item_edges == []
    assert result.item_edges == {"7": [unchanged(0, 0)]}


def test_cross_item_pool_order_and_greedy() -> None:
    # two equally similar targets: the lower pool index (aligned Items first) wins
    t1, t2 = "relocated text one here", "relocated text one there"
    sim = stub_sim({(t1, t2): 0.9, (t1, t2 + " too"): 0.9})
    old = {"1A": [para(0, "1A", R0), para(1, "1A", t1)], "7": [para(5, "7", M0)]}
    new = {
        "1A": [para(0, "1A", R0)],
        "7": [para(5, "7", M0), para(6, "7", t2)],
        "8": [para(9, "8", t2 + " too")],
    }
    result = align_filing(old, new, ["1A", "7"], sim)
    assert [(e.old, e.new, e.sim) for e in result.cross_item_edges] == [((1,), (6,), 0.9)]
    assert result.item_edges["1A"] == [unchanged(0, 0)]
    assert result.item_edges["7"] == [unchanged(5, 5)]


def test_cross_item_moved_with_changed_text_has_diff_stats() -> None:
    t1, t2 = "india juliet kilo lima", "india juliet mike lima"
    old = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", t1)]}
    new = {"1A": [para(0, "1A", R0), para(1, "1A", t2)], "7": []}
    result = align_filing(old, new, ["1A", "7"], stub_sim({(t1, t2): 0.85}))
    assert result.cross_item_edges == [
        Edge("moved", (5,), (1,), 0.85, 1, 1, 0.25, cross_item=True, stage=3)
    ]


def test_moves_off_means_no_cross_item_moves() -> None:
    old = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0), para(6, "7", T)]}
    new = {"1A": [para(0, "1A", R0), para(1, "1A", T)], "7": [para(5, "7", M0)]}
    result = align_filing(old, new, ["1A", "7"], NO_SIM, AlignConfig(enable_moves=False))
    assert result.cross_item_edges == []
    assert [e.label for e in result.item_edges["1A"]] == ["unchanged", "added"]
    assert [e.label for e in result.item_edges["7"]] == ["unchanged", "deleted"]


def test_cross_item_pool_over_cell_limit(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[int] = []

    def counting(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        calls.append(len(old) * len(new))
        return NO_SIM(old, new)

    old = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0), para(6, "7", T)]}
    new = {"1A": [para(0, "1A", R0), para(1, "1A", T)], "7": [para(5, "7", M0)]}
    with caplog.at_level(logging.ERROR, logger="filinglens.align.engine"):
        result = align_filing(old, new, ["1A", "7"], counting, AlignConfig(max_sim_cells=0))
    assert result.cross_item_edges == []
    assert any("cross-Item" in r.getMessage() for r in caplog.records)
    assert calls == []


def test_input_checks() -> None:
    a = [para(0, "1A", R0)]
    with pytest.raises(ValueError, match="duplicates"):
        align_filing({"1A": a}, {"1A": a}, ["1A", "1A"], NO_SIM)
    with pytest.raises(ValueError, match="front"):
        align_filing({"front": a}, {}, [], NO_SIM)
    with pytest.raises(ValueError, match="across Items"):
        align_filing({"1A": a, "7": [para(0, "7", M0)]}, {}, [], NO_SIM)


# validate_filing
OLD = {"1A": [para(0, "1A", R0)], "7": [para(5, "7", M0), para(6, "7", T)]}
NEW = {"1A": [para(0, "1A", R0), para(1, "1A", T)], "7": [para(5, "7", M0)]}
GOOD = FilingAlignment({"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]}, [moved_cross(6, 1)])


def test_validate_filing_accepts_good() -> None:
    validate_filing(OLD, NEW, ["1A", "7"], GOOD)


@pytest.mark.parametrize(
    ("bad", "match"),
    [
        # the moved paragraph is also added in its Item
        (
            FilingAlignment(
                {
                    "1A": [unchanged(0, 0), Edge("added", (), (1,), None, 8, 0, 1.0)],
                    "7": [unchanged(5, 5)],
                },
                [moved_cross(6, 1)],
            ),
            "new key 1 is in 1 edges, expected 0",
        ),
        # the moved paragraph is not covered at all
        (
            FilingAlignment({"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]}, []),
            "new key 1 is in 0 edges, expected 1",
        ),
        # a cross-Item edge not marked cross_item
        (
            FilingAlignment(
                {"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]},
                [Edge("moved", (6,), (1,), 1.0, 0, 0, 0.0)],
            ),
            "must be moved and cross_item",
        ),
        # a cross-Item edge that is not a move
        (
            FilingAlignment(
                {"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]},
                [Edge("modified", (6,), (1,), 0.9, 0, 0, 0.0, cross_item=True)],
            ),
            "must be moved and cross_item",
        ),
        # an unknown key
        (
            FilingAlignment(
                {"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]}, [moved_cross(6, 99)]
            ),
            "unknown key",
        ),
        # an Item-level edge marked cross_item
        (
            FilingAlignment(
                {
                    "1A": [Edge("unchanged", (0,), (0,), 1.0, 0, 0, 0.0, cross_item=True)],
                    "7": [unchanged(5, 5)],
                },
                [moved_cross(6, 1)],
            ),
            "Item-level edge is marked cross_item",
        ),
        # Items missing from item_edges
        (FilingAlignment({"1A": [unchanged(0, 0)]}, [moved_cross(6, 1)]), "item_edges has"),
        # the same cross-Item move twice
        (
            FilingAlignment(
                {"1A": [unchanged(0, 0)], "7": [unchanged(5, 5)]},
                [moved_cross(6, 1), moved_cross(6, 1)],
            ),
            "is in 2 edges",
        ),
    ],
)
def test_validate_filing_rejects(bad: FilingAlignment, match: str) -> None:
    with pytest.raises(AlignmentError, match=match):
        validate_filing(OLD, NEW, ["1A", "7"], bad)


def test_validate_filing_rejects_cross_item_edge_inside_one_item() -> None:
    old = {"7": [para(5, "7", M0), para(6, "7", T)]}
    new = {"7": [para(5, "7", M0), para(7, "7", T)]}
    bad = FilingAlignment({"7": [unchanged(5, 5)]}, [moved_cross(6, 7)])
    with pytest.raises(AlignmentError, match="stays inside Item 7"):
        validate_filing(old, new, ["7"], bad)


def test_validate_filing_non_aligned_item_key_at_most_once() -> None:
    old = {"7": [para(0, "7", M0), para(1, "7", C)]}
    new = {"7": [para(0, "7", M0)], "1C": [para(5, "1C", C), para(6, "1C", D)]}
    twice = FilingAlignment(
        {"7": [unchanged(0, 0)]},
        [moved_cross(1, 5), Edge("moved", (1,), (6,), 0.9, 0, 0, 0.0, True, 3)],
    )
    with pytest.raises(AlignmentError, match="old key 1 is in 2 edges"):
        validate_filing(old, new, ["7"], twice)


# Item rows of a pair (brief 1.8, "Item rows"); pure, so tested here without a database
@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("ok", "ok", None),
        ("missing", "ok", "item_missing_old"),
        ("missing", "short", "item_missing_old"),
        ("ok", "missing", "item_missing_new"),
        ("short", "missing", "item_missing_new"),
        ("short", "ok", "item_short_old"),
        ("short", "short", "item_short_old"),
        ("ok", "short", "item_short_new"),
    ],
)
def test_item_plan_table(old: str, new: str, reason: str | None) -> None:
    def notes(status: str) -> dict[str, object]:
        return {"items": {} if status == "missing" else {"7": {"status": status}}}

    assert item_plan(notes(old), notes(new)) == [("7", reason)]


def test_item_plan_order_and_both_missing() -> None:
    old = {"items": {"7": {"status": "ok"}, "1A": {"status": "ok"}, "10": {"status": "ok"}}}
    new = {"items": {"7": {"status": "ok"}, "1": {"status": "ok"}, "10": {"status": "ok"}}}
    assert item_plan(old, new) == [
        ("1", "item_missing_old"),
        ("1A", "item_missing_new"),
        ("7", None),
        ("10", None),
    ]
    assert item_plan({"items": {}}, {}) == []
