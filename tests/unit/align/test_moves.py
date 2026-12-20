"""Stage 3 within an Item and ``greedy_pairs`` (brief 1.8, examples M1-M4)."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pytest

from filinglens.align import AlignConfig, Edge, Para, align_item, greedy_pairs, run_stages_1_to_3
from filinglens.align.types import Match
from tests.unit.align.helpers import P, stub_sim

PX = "Papa quebec romeo sierra."  # 4 tokens
QX = "Tango uniform victor whiskey."
X = "Alpha bravo charlie delta."
Y = "Echo foxtrot golf hotel."
Z = "Xray yankee zulu alpha."
A_TXT = "india juliet kilo lima"
A2_TXT = "india juliet mike lima"

NO_SIM = stub_sim({})


def paras(*texts: str, base: int = 0) -> list[Para]:
    return [P(base + k, t) for k, t in enumerate(texts)]


def unchanged(o: int, n: int, stage: int) -> Edge:
    return Edge("unchanged", (o,), (n,), 1.0, 0, 0, 0.0, stage=stage)


# M1
def test_swap() -> None:
    edges = align_item(paras(PX, QX), paras(QX, PX), NO_SIM)
    assert edges == [
        unchanged(1, 0, 1),  # q is on the LIS: the anchor
        Edge("moved", (0,), (1,), 1.0, 0, 0, 0.0, stage=3),  # p is the move candidate
    ]


def test_move_candidates_are_reserved_before_stage_2() -> None:
    # p's new position sits in the gap after q, but p must not reach the DP
    calls: list[tuple[list[str], list[str]]] = []

    def recording(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        calls.append((list(old), list(new)))
        return NO_SIM(old, new)

    state = run_stages_1_to_3(paras(PX, QX), paras(QX, PX), recording, AlignConfig())
    assert calls == []
    assert state.matches == [Match(0, 1, 1.0, 3, True), Match(1, 0, 1.0, 1, False)]
    assert state.free_old == [] and state.free_new == []


# M2
def test_moved_and_reworded() -> None:
    sim = stub_sim({(A_TXT, A2_TXT): 0.85})
    edges = align_item(paras(X, A_TXT, Y, Z), paras(X, Y, Z, A2_TXT), sim)
    assert edges == [
        unchanged(0, 0, 1),
        unchanged(2, 1, 1),
        unchanged(3, 2, 1),
        Edge("moved", (1,), (3,), 0.85, 1, 1, 0.25, stage=3),
    ]


def test_moved_below_threshold_stays_added_and_deleted() -> None:
    sim = stub_sim({(A_TXT, A2_TXT): 0.79})
    edges = align_item(paras(X, A_TXT, Y, Z), paras(X, Y, Z, A2_TXT), sim)
    assert edges == [
        unchanged(0, 0, 1),
        unchanged(2, 1, 1),
        unchanged(3, 2, 1),
        Edge("added", (), (3,), None, 4, 0, 1.0),
        Edge("deleted", (1,), (), None, 0, 4, 1.0),
    ]


def test_moved_exactly_at_threshold_is_taken() -> None:
    sim = stub_sim({(A_TXT, A2_TXT): 0.80})
    edges = align_item(paras(X, A_TXT, Y, Z), paras(X, Y, Z, A2_TXT), sim)
    assert Edge("moved", (1,), (3,), 0.8, 1, 1, 0.25, stage=3) in edges


# M3
def test_greedy_order() -> None:
    assert greedy_pairs(np.array([[0.9, 0.85], [0.95, 0.1]]), 0.8) == [(1, 0), (0, 1)]
    assert greedy_pairs(np.array([[0.9, 0.9], [0.9, 0.9]]), 0.8) == [(0, 0), (1, 1)]


def test_greedy_threshold_allowed_and_empty() -> None:
    S = np.array([[0.9, 0.8], [0.79, 0.95]])
    assert greedy_pairs(S, 0.8) == [(1, 1), (0, 0)]
    allowed = np.array([[False, True], [True, True]])
    assert greedy_pairs(S, 0.8, allowed) == [(1, 1)]  # (0, 1) then finds column 1 taken
    assert greedy_pairs(np.zeros((0, 3)), 0.8) == []
    assert greedy_pairs(np.zeros((3, 0)), 0.8) == []
    with pytest.raises(ValueError, match="shape"):
        greedy_pairs(S, 0.8, np.ones((1, 2), dtype=bool))


def test_greedy_ties_break_by_row_then_column() -> None:
    S = np.array([[0.1, 0.9, 0.9], [0.9, 0.9, 0.1]])
    # all 0.9: (0, 1) first, then (1, 0); (0, 2) and (1, 1) lose their row
    assert greedy_pairs(S, 0.8) == [(0, 1), (1, 0)]


# M4
def test_moves_off() -> None:
    edges = align_item(paras(PX, QX), paras(QX, PX), NO_SIM, AlignConfig(enable_moves=False))
    assert edges == [
        unchanged(1, 0, 1),
        Edge("added", (), (1,), None, 4, 0, 1.0),
        Edge("deleted", (0,), (), None, 0, 4, 1.0),
    ]


def test_stage_3_over_cell_limit_is_skipped(caplog: pytest.LogCaptureFixture) -> None:
    sim = stub_sim({(A_TXT, A2_TXT): 0.85})
    cfg = AlignConfig(max_sim_cells=0)
    with caplog.at_level(logging.ERROR, logger="filinglens.align.engine"):
        edges = align_item(paras(X, A_TXT, Y, Z), paras(X, Y, Z, A2_TXT), sim, cfg)
    assert not any(e.label == "moved" for e in edges)
    assert any("Stage 3" in r.getMessage() for r in caplog.records)


def test_stage_3_takes_best_pairs_first() -> None:
    # two free old, two free new, out of order; greedy by similarity, one to one
    b1, b2 = "kilo lima mike november", "oscar papa quebec romeo"
    c1, c2 = "kilo lima mike oscar", "oscar papa quebec sierra"
    sim = stub_sim({(b1, c1): 0.9, (b2, c2): 0.85, (b1, c2): 0.88})
    edges = align_item(paras(X, b1, b2, Y), paras(c2, X, Y, c1), sim)
    moved = [(e.old, e.new, e.sim) for e in edges if e.label == "moved"]
    assert moved == [((2,), (0,), 0.85), ((1,), (3,), 0.9)]
