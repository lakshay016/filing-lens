import logging
from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pytest

from filinglens.align import (
    AlignConfig,
    AlignmentError,
    Edge,
    Para,
    SimFn,
    align_item,
    validate_edges,
)
from tests.unit.align.helpers import P, stub_sim

X = "Alpha bravo charlie delta."
Y = "Echo foxtrot golf hotel."
N = "A brand new risk about tariffs."  # 6 tokens
D = "An old paragraph that was removed entirely."  # 7 tokens
A_TXT = "india juliet kilo lima"
B_TXT = "india juliet mike lima"

NO_SIM = stub_sim({})

# Stages 1-2 only: the 1.7 examples below pin exactly the behaviour of task 1.7, which the
# ablation baseline (moves and split/merge off) must keep
S12 = AlignConfig(enable_moves=False, enable_splitmerge=False)


def align12(old: Sequence[Para], new: Sequence[Para], sim_fn: SimFn) -> list[Edge]:
    return align_item(old, new, sim_fn, S12)


def unchanged(o: int, n: int, stage: int, sim: float = 1.0) -> Edge:
    return Edge("unchanged", (o,), (n,), sim, 0, 0, 0.0, stage=stage)


def added(n: int, n_tokens: int) -> Edge:
    return Edge("added", (), (n,), None, n_tokens, 0, 1.0, stage=0)


def deleted(o: int, n_tokens: int) -> Edge:
    return Edge("deleted", (o,), (), None, 0, n_tokens, 1.0, stage=0)


def paras(*texts: str) -> list[Para]:
    return [P(k, t) for k, t in enumerate(texts)]


# E1
def test_identical() -> None:
    old = paras(X, Y, N)
    assert align12(old, paras(X, Y, N), NO_SIM) == [
        unchanged(0, 0, 1),
        unchanged(1, 1, 1),
        unchanged(2, 2, 1),
    ]


# E2 and the variants with the inserted paragraph first and last (trap 8)
def test_pure_insertion_middle() -> None:
    assert align12(paras(X, Y), paras(X, N, Y), NO_SIM) == [
        unchanged(0, 0, 1),
        added(1, 6),
        unchanged(1, 2, 1),
    ]


def test_pure_insertion_first() -> None:
    assert align12(paras(X, Y), paras(N, X, Y), NO_SIM) == [
        added(0, 6),
        unchanged(0, 1, 1),
        unchanged(1, 2, 1),
    ]


def test_pure_insertion_last() -> None:
    assert align12(paras(X, Y), paras(X, Y, N), NO_SIM) == [
        unchanged(0, 0, 1),
        unchanged(1, 1, 1),
        added(2, 6),
    ]


# E3 and variants
def test_pure_deletion_middle() -> None:
    assert align12(paras(X, D, Y), paras(X, Y), NO_SIM) == [
        unchanged(0, 0, 1),
        unchanged(2, 1, 1),
        deleted(1, 7),
    ]


def test_pure_deletion_first() -> None:
    assert align12(paras(D, X, Y), paras(X, Y), NO_SIM) == [
        unchanged(1, 0, 1),
        unchanged(2, 1, 1),
        deleted(0, 7),
    ]


def test_pure_deletion_last() -> None:
    assert align12(paras(X, Y, D), paras(X, Y), NO_SIM) == [
        unchanged(0, 0, 1),
        unchanged(1, 1, 1),
        deleted(2, 7),
    ]


# E4
def test_rollforward_anchor() -> None:
    old = paras("Revenue was $1.2 billion in 2022.")
    new = paras("Revenue was $1.5 billion in 2023.")
    edges = align12(old, new, NO_SIM)
    assert edges == [Edge("rollforward", (0,), (0,), 1.0, 2, 2, 0.285714, stage=1)]
    assert edges[0].n_ins > 0


# E5
def test_modified_in_gap() -> None:
    edges = align12(paras(X, A_TXT, Y), paras(X, B_TXT, Y), stub_sim({(A_TXT, B_TXT): 0.7}))
    assert edges == [
        unchanged(0, 0, 1),
        Edge("modified", (1,), (1,), 0.7, 1, 1, 0.25, stage=2),
        unchanged(2, 2, 1),
    ]


@pytest.mark.parametrize("sim", [0.5, 0.49])
def test_modified_at_or_below_tau_is_not_matched(sim: float) -> None:
    edges = align12(paras(X, A_TXT, Y), paras(X, B_TXT, Y), stub_sim({(A_TXT, B_TXT): sim}))
    assert edges == [
        unchanged(0, 0, 1),
        added(1, 4),
        unchanged(2, 2, 1),
        deleted(1, 4),
    ]


def test_modified_before_first_anchor() -> None:
    edges = align12(paras(A_TXT, X), paras(B_TXT, X), stub_sim({(A_TXT, B_TXT): 0.7}))
    assert edges == [
        Edge("modified", (0,), (0,), 0.7, 1, 1, 0.25, stage=2),
        unchanged(1, 1, 1),
    ]


def test_modified_after_last_anchor() -> None:
    edges = align12(paras(X, A_TXT), paras(X, B_TXT), stub_sim({(A_TXT, B_TXT): 0.7}))
    assert edges == [
        unchanged(0, 0, 1),
        Edge("modified", (1,), (1,), 0.7, 1, 1, 0.25, stage=2),
    ]


# E6
def test_duplicates_are_not_anchors() -> None:
    b = "Forward-looking statements involve risks."
    x = "A unique paragraph about our business."
    edges = align12(paras(b, x, b), paras(b, b, x), NO_SIM)
    assert edges == [
        unchanged(0, 0, 2),
        added(1, 5),
        unchanged(1, 2, 1),
        deleted(2, 5),
    ]


# E10
def test_empty_sides() -> None:
    assert align12([], [], NO_SIM) == []
    assert align12([], paras(N), NO_SIM) == [added(0, 6)]
    assert align12(paras(D), [], NO_SIM) == [deleted(0, 7)]


def test_label_comes_from_hashes_not_stage() -> None:
    # the old text occurs twice, so it is no anchor; the DP match is still a rollforward
    r22 = "Revenue was $1.2 billion in 2022."
    r23 = "Revenue was $1.5 billion in 2023."
    edges = align12(paras(r22, r22), paras(r23), NO_SIM)
    assert edges == [
        Edge("rollforward", (0,), (0,), 1.0, 2, 2, 0.285714, stage=2),
        deleted(1, 7),
    ]


def test_similarity_is_computed_per_gap() -> None:
    calls: list[tuple[list[str], list[str]]] = []
    inner = stub_sim({})

    def recording(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        calls.append((list(old), list(new)))
        return inner(old, new)

    old = paras("one two", X, "three four", Y)
    new = paras("five six", X, "nine ten", Y, "seven eight")
    align12(old, new, recording)
    # gaps with an empty side (after Y) need no similarity matrix
    assert calls == [(["one two"], ["five six"]), (["three four"], ["nine ten"])]


def test_gap_too_big_for_similarity_is_left_unmatched(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        raise AssertionError("sim_fn must not be called")

    with caplog.at_level(logging.ERROR, logger="filinglens.align.engine"):
        edges = align_item(paras(A_TXT), paras(B_TXT), refuse, AlignConfig(max_sim_cells=0))
    assert edges == [added(0, 4), deleted(0, 4)]
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_moves_and_splitmerge_on_by_default() -> None:
    cfg = AlignConfig()
    assert cfg.enable_moves and cfg.enable_splitmerge


# E6 with moves on: the unmatched duplicate pair is identical text, so Stage 3 pairs it
def test_duplicates_with_moves_on() -> None:
    b = "Forward-looking statements involve risks."
    x = "A unique paragraph about our business."
    edges = align_item(paras(b, x, b), paras(b, b, x), NO_SIM)
    assert edges == [
        unchanged(0, 0, 2),
        Edge("moved", (2,), (1,), 1.0, 0, 0, 0.0, stage=3),
        unchanged(1, 2, 1),
    ]


# the 1.7 examples whose result does not change when moves and split/merge are on
@pytest.mark.parametrize(
    ("old", "new", "table"),
    [
        ((X, Y, N), (X, Y, N), {}),
        ((X, Y), (X, N, Y), {}),
        ((X, Y), (N, X, Y), {}),
        ((X, Y), (X, Y, N), {}),
        ((X, D, Y), (X, Y), {}),
        ((D, X, Y), (X, Y), {}),
        ((X, Y, D), (X, Y), {}),
        (("Revenue was $1.2 billion in 2022.",), ("Revenue was $1.5 billion in 2023.",), {}),
        ((X, A_TXT, Y), (X, B_TXT, Y), {(A_TXT, B_TXT): 0.7}),
        ((X, A_TXT, Y), (X, B_TXT, Y), {(A_TXT, B_TXT): 0.5}),
        ((A_TXT, X), (B_TXT, X), {(A_TXT, B_TXT): 0.7}),
        ((), (), {}),
        ((), (N,), {}),
        ((D,), (), {}),
    ],
)
def test_stage_1_2_examples_unchanged_with_all_stages(
    old: tuple[str, ...], new: tuple[str, ...], table: dict[tuple[str, str], float]
) -> None:
    sim = stub_sim(table)
    assert align_item(paras(*old), paras(*new), sim) == align12(paras(*old), paras(*new), sim)


def test_preconditions() -> None:
    with pytest.raises(ValueError, match="seq"):
        align_item([P(1, X), P(0, Y)], [], NO_SIM)
    with pytest.raises(ValueError, match="keys"):
        align_item([], [Para.from_text(1, "1A", 0, X), Para.from_text(1, "1A", 1, Y)], NO_SIM)


# validate_edges
OLD = paras(X, Y)
NEW = paras(X, N, Y)


def test_validate_accepts_partition() -> None:
    validate_edges(OLD, NEW, [unchanged(0, 0, 1), added(1, 6), unchanged(1, 2, 1)])


def test_validate_key_in_two_edges() -> None:
    with pytest.raises(AlignmentError):
        validate_edges(
            OLD, NEW, [unchanged(0, 0, 1), added(1, 6), unchanged(1, 2, 1), deleted(1, 4)]
        )


def test_validate_key_in_no_edge() -> None:
    with pytest.raises(AlignmentError):
        validate_edges(OLD, NEW, [unchanged(0, 0, 1), unchanged(1, 2, 1)])


def test_validate_split_with_one_new_key() -> None:
    split = Edge("split", (1,), (2,), 0.9, 0, 0, 0.0, stage=4)
    with pytest.raises(AlignmentError):
        validate_edges(OLD, NEW, [unchanged(0, 0, 1), added(1, 6), split])


def test_validate_added_with_old_side() -> None:
    bad = Edge("added", (1,), (1,), None, 6, 0, 1.0)
    with pytest.raises(AlignmentError):
        validate_edges(OLD, NEW, [unchanged(0, 0, 1), bad, unchanged(1, 2, 1)])


def test_validate_split_needs_adjacent_new_paragraphs() -> None:
    split = Edge("split", (1,), (0, 2), 0.9, 0, 0, 0.0, stage=4)
    with pytest.raises(AlignmentError, match="adjacent"):
        validate_edges(OLD, NEW, [deleted(0, 4), added(1, 6), split])


def test_validate_unknown_key() -> None:
    with pytest.raises(AlignmentError):
        validate_edges(OLD, NEW, [unchanged(0, 0, 1), added(1, 6), unchanged(9, 2, 1)])


def test_validate_consumed_keys_get_no_edge() -> None:
    # old key 1 and new key 1 are covered by cross-Item edges elsewhere in the filing
    edges = [unchanged(0, 0, 1), unchanged(1, 2, 1)]
    validate_edges(OLD, NEW, edges, consumed_new=frozenset({1}))
    with pytest.raises(AlignmentError, match="expected 0"):
        validate_edges(OLD, NEW, [*edges, added(1, 6)], consumed_new=frozenset({1}))
    with pytest.raises(AlignmentError, match="consumed old key 9"):
        validate_edges(OLD, NEW, [*edges, added(1, 6)], consumed_old=frozenset({9}))


def test_validate_item_edge_marked_cross_item() -> None:
    bad = Edge("moved", (1,), (2,), 0.9, 0, 0, 0.0, cross_item=True, stage=3)
    with pytest.raises(AlignmentError, match="cross_item"):
        validate_edges(OLD, NEW, [unchanged(0, 0, 1), added(1, 6), bad])
