"""Stage 2 — global alignment of one gap between anchors (SPEC §6.3, §16 2026-11-15).

``score[i][j] = max(score[i-1][j-1] + (S - tau) if S >= tau, score[i-1][j], score[i][j-1])``
with zero gap cost. Traceback prefers "old unmatched", then "new unmatched", then
"match", using exact float equality, so equal-score alignments resolve to the lowest
indices and a pair with ``S == tau`` is never matched.
"""

from __future__ import annotations

import logging

import numpy as np
import numpy.typing as npt

logger = logging.getLogger(__name__)

_NEG_INF = float("-inf")


def _band_rows(n: int, m: int, band: int) -> list[tuple[int, int]]:
    """Inclusive column range ``[lo, hi]`` of each row ``0..n`` inside the band.

    A cell is inside when ``abs(j * n - i * m) <= band * max(n, m)``.
    """
    width = band * max(n, m)
    rows: list[tuple[int, int]] = []
    for i in range(n + 1):
        lo = max(0, -((width - i * m) // n))  # ceil((i*m - width) / n)
        hi = min(m, (i * m + width) // n)
        rows.append((lo, hi))
    return rows


def align_gap(
    S: npt.NDArray[np.float64], tau: float, *, max_cells: int = 160_000, band: int = 50
) -> list[tuple[int, int]]:
    """Matched ``(i, j)`` pairs of a gap, strictly increasing in both coordinates.

    ``S`` has shape ``(n, m)``: similarities of the gap's old paragraphs (rows) and new
    paragraphs (columns).
    """
    n, m = S.shape
    if n == 0 or m == 0:
        return []
    if n * m > max_cells:
        logger.warning("gap of %d x %d paragraphs exceeds the DP limit; using a band", n, m)
        ranges = _band_rows(n, m, band)
    else:
        ranges = [(0, m)] * (n + 1)

    # rows[i] = (lo, values) where values[j - lo] = score[i][j] for lo <= j <= lo+len-1;
    # every cell outside a row's range is -inf.
    lo0, hi0 = ranges[0]
    rows: list[tuple[int, list[float]]] = [(lo0, [0.0] * (hi0 - lo0 + 1))]
    for i in range(1, n + 1):
        lo, hi = ranges[i]
        p_lo, p_vals = rows[i - 1]
        p_hi = p_lo + len(p_vals) - 1
        s_row: list[float] = S[i - 1].tolist()
        vals: list[float] = []
        for j in range(lo, hi + 1):
            if j == 0:
                vals.append(0.0)
                continue
            up = p_vals[j - p_lo] if p_lo <= j <= p_hi else _NEG_INF
            left = vals[-1] if j > lo else _NEG_INF
            best = up if up >= left else left
            s = s_row[j - 1]
            if s >= tau and p_lo <= j - 1 <= p_hi:
                diag = p_vals[j - 1 - p_lo]
                if diag != _NEG_INF:
                    cand = diag + (s - tau)
                    if cand > best:
                        best = cand
            vals.append(best)
        rows.append((lo, vals))

    def score(i: int, j: int) -> float:
        r_lo, r_vals = rows[i]
        k = j - r_lo
        return r_vals[k] if 0 <= k < len(r_vals) else _NEG_INF

    pairs: list[tuple[int, int]] = []
    i, j = n, m
    if score(i, j) == _NEG_INF:  # the band always contains (0, 0) and (n, m)
        raise AssertionError(f"band disconnected for a {n} x {m} gap")
    while i > 0 and j > 0:
        cur = score(i, j)
        if cur == score(i - 1, j):
            i -= 1
        elif cur == score(i, j - 1):
            j -= 1
        else:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
    pairs.reverse()
    return pairs
