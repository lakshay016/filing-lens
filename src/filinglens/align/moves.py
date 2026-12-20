"""Stage 3 — greedy one-to-one pairing of leftover paragraphs (SPEC §6.3, brief 1.8)."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt


def greedy_pairs(
    S: npt.NDArray[np.float64],
    threshold: float,
    allowed: npt.NDArray[np.bool_] | None = None,
) -> list[tuple[int, int]]:
    """Pairs ``(i, j)`` taken greedily by descending ``S[i, j]``, one-to-one.

    Candidates are the cells with ``S >= threshold`` (and ``allowed[i, j]`` when given).
    They are taken in the order of the key ``(-S[i, j], i, j)``, each one only if its
    row and its column are both still free. Returns the taken pairs in the order taken.
    """
    n, m = S.shape
    if n == 0 or m == 0:
        return []
    mask = np.greater_equal(S, threshold)
    if allowed is not None:
        if allowed.shape != S.shape:
            raise ValueError(f"allowed has shape {allowed.shape}, S has {S.shape}")
        mask &= allowed
    # np.argwhere is row-major, so the cells are already ascending in (i, j); the sort is
    # stable and its key is total anyway
    cells = [(int(i), int(j)) for i, j in np.argwhere(mask)]
    cells.sort(key=lambda c: (-float(S[c[0], c[1]]), c[0], c[1]))
    row_free = [True] * n
    col_free = [True] * m
    out: list[tuple[int, int]] = []
    for i, j in cells:
        if row_free[i] and col_free[j]:
            row_free[i] = False
            col_free[j] = False
            out.append((i, j))
    return out
