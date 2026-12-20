import itertools
import logging

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from filinglens.align import align_gap


def _m(rows: list[list[float]]) -> np.ndarray:
    return np.array(rows, dtype=np.float64)


# E7
def test_crossing_keeps_the_larger_gain() -> None:
    assert align_gap(_m([[0.2, 0.9], [0.8, 0.1]]), 0.5) == [(0, 1)]


# E8
def test_lowest_index_tie() -> None:
    assert align_gap(_m([[0.9, 0.9]]), 0.5) == [(0, 0)]
    assert align_gap(_m([[0.9], [0.9]]), 0.5) == [(0, 0)]


def test_tie_between_crossing_pairs_prefers_lowest_old_index() -> None:
    # (0, 1) and (1, 0) score the same; "old unmatched" is tried first in the traceback
    assert align_gap(_m([[0.0, 0.9], [0.9, 0.0]]), 0.5) == [(0, 1)]


# E9
def test_order_is_forced() -> None:
    assert align_gap(_m([[0.9, 0.2], [0.3, 0.6]]), 0.5) == [(0, 0), (1, 1)]


# E10
@pytest.mark.parametrize("shape", [(0, 3), (3, 0), (0, 0)])
def test_empty_sides(shape: tuple[int, int]) -> None:
    assert align_gap(np.zeros(shape, dtype=np.float64), 0.5) == []


def test_sim_equal_to_tau_is_not_matched() -> None:
    assert align_gap(_m([[0.5]]), 0.5) == []
    assert align_gap(_m([[0.49]]), 0.5) == []
    assert align_gap(_m([[0.500001]]), 0.5) == [(0, 0)]


# E11
def test_band_square(caplog: pytest.LogCaptureFixture) -> None:
    S = np.eye(500, dtype=np.float64) * 0.9
    with caplog.at_level(logging.WARNING, logger="filinglens.align.dp"):
        pairs = align_gap(S, 0.5)
    assert pairs == [(i, i) for i in range(500)]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "500 x 500" in warnings[0].getMessage()


def test_band_very_unequal_sides(caplog: pytest.LogCaptureFixture) -> None:
    S = np.zeros((10, 30_000), dtype=np.float64)
    for i in range(10):
        S[i, i * 3000] = 0.9
    with caplog.at_level(logging.WARNING, logger="filinglens.align.dp"):
        pairs = align_gap(S, 0.5)
    assert pairs == [(i, i * 3000) for i in range(10)]
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_no_warning_without_band(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="filinglens.align.dp"):
        align_gap(np.eye(400, dtype=np.float64), 0.5)
    assert not caplog.records


def test_band_matches_full_when_alignment_is_near_diagonal() -> None:
    rng = np.random.default_rng(0)
    S = np.round(rng.random((60, 70)), 6)
    full = align_gap(S, 0.5)
    banded = align_gap(S, 0.5, max_cells=100, band=50)  # band covers every cell here
    assert banded == full


def _score(S: np.ndarray, pairs: list[tuple[int, int]], tau: float) -> float:
    return sum(float(S[i, j]) - tau for i, j in pairs)


def _best_score(S: np.ndarray, tau: float) -> float:
    n, m = S.shape
    cells = [(i, j) for i in range(n) for j in range(m) if S[i, j] > tau]
    best = 0.0
    for k in range(1, min(n, m) + 1):
        for combo in itertools.combinations(cells, k):
            if all(a[0] < b[0] and a[1] < b[1] for a, b in itertools.pairwise(combo)):
                best = max(best, _score(S, list(combo), tau))
    return best


@settings(max_examples=200, deadline=None)
@given(
    st.integers(1, 4).flatmap(
        lambda n: st.integers(1, 4).flatmap(
            lambda m: st.lists(
                st.lists(st.sampled_from([0.0, 0.3, 0.5, 0.6, 0.8, 1.0]), min_size=m, max_size=m),
                min_size=n,
                max_size=n,
            )
        )
    )
)
def test_dp_is_optimal_against_brute_force(rows: list[list[float]]) -> None:
    S = _m(rows)
    pairs = align_gap(S, 0.5)
    assert all(a[0] < b[0] and a[1] < b[1] for a, b in itertools.pairwise(pairs))
    assert all(S[i, j] > 0.5 for i, j in pairs)
    assert _score(S, pairs, 0.5) == pytest.approx(_best_score(S, 0.5))
