"""Baselines, ablations and the conversion to scored edges (task 1.10).

Toy inputs in the style of briefs 1.7 and 1.8, with ``stub_sim`` or a TF-IDF model fitted
in the test. No database, no gold file."""

from __future__ import annotations

from collections import Counter

import pytest
from hypothesis import given, settings

from filinglens.align import AlignConfig, Edge, Para, TfidfModel, validate_edges
from filinglens.evalalign.baselines import (
    METHODS,
    align_method,
    difflib_item,
    greedy_item,
    predict,
)
from filinglens.evalalign.metrics import PredEdge
from tests.unit.align.helpers import P, stub_sim
from tests.unit.align.test_properties import item_pairs

CFG = AlignConfig()
NO_SIM = stub_sim({})

X, Y, N = "xray yankee zulu", "yellow young youth", "november oscar papa"
PP, QQ = "paragraph pee one", "paragraph queue two"


def labels(edges: list[Edge]) -> list[tuple[str, tuple[int, ...], tuple[int, ...]]]:
    return [(e.label, e.old, e.new) for e in edges]


def paras(*texts: str, start: int = 0) -> list[Para]:
    return [P(start + k, t) for k, t in enumerate(texts)]


# ------------------------------------------------------------------------------ difflib


def test_difflib_identical() -> None:
    old = paras(X, Y, N)
    assert labels(difflib_item(old, paras(X, Y, N))) == [
        ("unchanged", (0,), (0,)),
        ("unchanged", (1,), (1,)),
        ("unchanged", (2,), (2,)),
    ]


def test_difflib_insertion_and_deletion() -> None:
    # E2: old [x, y], new [x, n, y]
    assert labels(difflib_item(paras(X, Y), paras(X, N, Y))) == [
        ("unchanged", (0,), (0,)),
        ("added", (), (1,)),
        ("unchanged", (1,), (2,)),
    ]
    # E3: old [x, d, y], new [x, y]: the deletion goes last, as in the aligner
    assert labels(difflib_item(paras(X, N, Y), paras(X, Y))) == [
        ("unchanged", (0,), (0,)),
        ("unchanged", (2,), (1,)),
        ("deleted", (1,), ()),
    ]


def test_difflib_rollforward() -> None:
    # E4: masked hashes equal, exact hashes differ
    old = [P(0, "Revenue was $1.2 billion in 2022.")]
    new = [P(0, "Revenue was $1.5 billion in 2023.")]
    edges = difflib_item(old, new)
    assert labels(edges) == [("rollforward", (0,), (0,))]
    assert edges[0].n_ins > 0


def test_difflib_replace_block_pairs_positionally() -> None:
    a, b, c = "alpha bravo charlie", "delta echo foxtrot", "golf hotel india"
    # old [x, a, b, y], new [x, c, y]: replace [a, b] -> [c]: a->c modified, b deleted
    assert labels(difflib_item(paras(X, a, b, Y), paras(X, c, Y))) == [
        ("unchanged", (0,), (0,)),
        ("modified", (1,), (1,)),
        ("unchanged", (3,), (2,)),
        ("deleted", (2,), ()),
    ]
    # old [a], new [b, c]: a->b modified, c added
    assert labels(difflib_item(paras(a), paras(b, c))) == [
        ("modified", (0,), (0,)),
        ("added", (), (1,)),
    ]


def test_difflib_swap_yields_no_moved() -> None:
    # M1: old [p, q], new [q, p]. The longest match is p (earliest in old); q becomes an
    # insertion before it and a deletion after it.
    edges = difflib_item(paras(PP, QQ), paras(QQ, PP))
    assert labels(edges) == [
        ("added", (), (0,)),
        ("unchanged", (0,), (1,)),
        ("deleted", (1,), ()),
    ]
    assert all(e.label != "moved" for e in edges)


def test_difflib_empty_sides() -> None:
    assert difflib_item([], []) == []
    assert labels(difflib_item([], paras(X))) == [("added", (), (0,))]
    assert labels(difflib_item(paras(X), [])) == [("deleted", (0,), ())]


# ------------------------------------------------------------------------------- greedy


def test_greedy_ignores_order() -> None:
    a, a2 = "alpha bravo charlie", "alpha bravo charlie delta"
    b, b2 = "echo foxtrot golf", "echo foxtrot golf hotel"
    sim = stub_sim({(a, a2): 0.9, (b, b2): 0.8})
    # old [a, b], new [b2, a2]: the DP could keep only one of the crossing pairs; greedy
    # takes both, labelled modified (never moved)
    edges = greedy_item(paras(a, b), paras(b2, a2), sim, CFG)
    assert labels(edges) == [("modified", (1,), (0,)), ("modified", (0,), (1,))]
    assert edges[0].sim == 0.8 and edges[1].sim == 0.9


def test_greedy_threshold_is_inclusive() -> None:
    a, b = "alpha bravo charlie", "delta echo foxtrot"
    # sim == tau is a match for greedy (all pairs with sim >= tau) ...
    at_tau = greedy_item(paras(a), paras(b), stub_sim({(a, b): 0.5}), CFG)
    assert labels(at_tau) == [("modified", (0,), (0,))]
    # ... and 0.49 is not
    below = greedy_item(paras(a), paras(b), stub_sim({(a, b): 0.49}), CFG)
    assert labels(below) == [("added", (), (0,)), ("deleted", (0,), ())]


def test_greedy_on_duplicates_takes_lowest_indices() -> None:
    b = "boilerplate safe harbor statement"
    # E6: old [b, x, b], new [b, b, x]. Cells at 1.0 in (-sim, i, j) order:
    # (0,0) taken, (0,1) row used, (1,2) taken, (2,0) column used, (2,1) taken
    edges = greedy_item(paras(b, X, b), paras(b, b, X), NO_SIM, CFG)
    assert labels(edges) == [
        ("unchanged", (0,), (0,)),
        ("unchanged", (2,), (1,)),
        ("unchanged", (1,), (2,)),
    ]


def test_greedy_over_cell_limit_matches_nothing() -> None:
    edges = greedy_item(paras(X, Y), paras(X, Y), NO_SIM, AlignConfig(max_sim_cells=3))
    assert sorted(e.label for e in edges) == ["added", "added", "deleted", "deleted"]


# ------------------------------------------------------------------------------ ablations


def item_map(old: list[Para], new: list[Para]) -> tuple[dict[str, list[Para]], ...]:
    return {"1A": old}, {"1A": new}


def test_ablations_of_the_swap() -> None:
    old, new = item_map(paras(PP, QQ), paras(QQ, PP))
    full = predict("full", old, new, ["1A"], NO_SIM, CFG)["1A"]
    # M1: unchanged q, moved p
    assert sorted((e.label, e.old, e.new) for e in full) == [
        ("moved", (0,), (1,)),
        ("unchanged", (1,), (0,)),
    ]
    # M4: moves off -> unchanged q, deleted p, added p (same for both ablations without moves)
    for method in ("no_moves", "stages12"):
        got = predict(method, old, new, ["1A"], NO_SIM, CFG)["1A"]
        assert sorted((e.label, e.old, e.new) for e in got) == [
            ("added", (), (1,)),
            ("deleted", (0,), ()),
            ("unchanged", (1,), (0,)),
        ], method
    # split/merge off keeps the move
    assert predict("no_splitmerge", old, new, ["1A"], NO_SIM, CFG)["1A"] == full


def test_ablations_of_a_split() -> None:
    a = "alpha bravo charlie delta echo"
    b = "foxtrot golf hotel india juliet"
    sim = stub_sim({(f"{a} {b}", a): 0.70})
    old, new = item_map(paras(X, f"{a} {b}", Y), paras(X, a, b, Y))
    full = predict("full", old, new, ["1A"], sim, CFG)["1A"]
    assert ("split", (1,), (1, 2)) in [(e.label, e.old, e.new) for e in full]  # S1
    for method in ("no_splitmerge", "stages12"):
        got = [(e.label, e.old, e.new) for e in predict(method, old, new, ["1A"], sim, CFG)["1A"]]
        assert ("modified", (1,), (1,)) in got and ("added", (), (2,)) in got, method
    # the caller's config is not changed by an ablation
    assert CFG.enable_moves and CFG.enable_splitmerge


def test_unknown_method() -> None:
    with pytest.raises(ValueError, match="unknown method"):
        predict("best", {}, {}, [], NO_SIM, CFG)


# ------------------------------------------------------------------- conversion to seq


def para(key: int, item: str, seq: int, text: str) -> Para:
    return Para.from_text(key, item, seq, text)


M0, T, R0 = "Management discussion opening.", "Text that relocated between Items.", "Risk one."


def m5() -> tuple[dict[str, list[Para]], dict[str, list[Para]]]:
    # brief 1.8 M5; keys are database-like ids, seqs are filing positions
    old = {"1A": [para(100, "1A", 3, R0)], "7": [para(105, "7", 20, M0), para(106, "7", 21, T)]}
    new = {"1A": [para(200, "1A", 4, R0), para(201, "1A", 5, T)], "7": [para(205, "7", 30, M0)]}
    return old, new


def test_cross_item_move_becomes_two_halves() -> None:
    old, new = m5()
    pred = predict("full", old, new, ["1A", "7"], NO_SIM, CFG)
    assert pred == {
        "1A": [PredEdge("unchanged", (3,), (4,)), PredEdge("moved", (), (5,), cross_item=True)],
        "7": [PredEdge("unchanged", (20,), (30,)), PredEdge("moved", (21,), (), cross_item=True)],
    }


def test_cross_item_half_in_an_unaligned_item_is_dropped() -> None:
    old, new = m5()
    pred = predict("full", old, new, ["7"], NO_SIM, CFG)
    # 1A is not aligned: only Item 7 is returned, with its half of the move
    assert pred == {
        "7": [PredEdge("unchanged", (20,), (30,)), PredEdge("moved", (21,), (), cross_item=True)]
    }


def test_baselines_never_move_across_items() -> None:
    old, new = m5()
    for method in ("difflib", "greedy"):
        alignment = align_method(method, old, new, ["1A", "7"], NO_SIM, CFG)
        assert alignment.cross_item_edges == []
        pred = predict(method, old, new, ["1A", "7"], NO_SIM, CFG)
        assert PredEdge("deleted", (21,), ()) in pred["7"]
        assert PredEdge("added", (), (5,)) in pred["1A"]


# ----------------------------------------------------------------------- partition


def assert_partition(
    pred: dict[str, list[PredEdge]], old: dict[str, list[Para]], new: dict[str, list[Para]]
) -> None:
    """Every paragraph of every aligned Item is on exactly one predicted edge of its Item."""
    for item, edges in pred.items():
        old_seen = Counter(s for e in edges for s in e.old)
        new_seen = Counter(s for e in edges for s in e.new)
        assert old_seen == Counter(p.seq for p in old[item]), item
        assert new_seen == Counter(p.seq for p in new[item]), item


@settings(max_examples=60, deadline=None)
@given(item_pairs(), item_pairs())
def test_partition_holds_for_every_method(
    a: tuple[list[Para], list[Para]], b: tuple[list[Para], list[Para]]
) -> None:
    # Two Items; Item 7 paragraphs get other keys and seqs so cross-Item moves can happen
    def shift(ps: list[Para], item: str) -> list[Para]:
        return [Para.from_text(p.key + 5000, item, p.seq + 500, p.text) for p in ps]

    old = {"1A": a[0], "7": shift(b[0], "7")}
    new = {"1A": a[1], "7": shift(b[1], "7")}
    model = TfidfModel.fit(
        [p.masked for ps in (*old.values(), *new.values()) for p in ps], min_df=1
    )
    for method in METHODS:
        alignment = align_method(method, old, new, ["1A", "7"], model.sim_matrix, CFG)
        if method in ("difflib", "greedy"):
            for item in ("1A", "7"):
                validate_edges(old[item], new[item], alignment.item_edges[item])
        pred = predict(method, old, new, ["1A", "7"], model.sim_matrix, CFG)
        assert_partition(pred, old, new)
        if method in ("difflib", "greedy"):
            assert all(e.label != "moved" for edges in pred.values() for e in edges)


def test_methods_list() -> None:
    assert METHODS == ("full", "difflib", "greedy", "no_moves", "no_splitmerge", "stages12")
