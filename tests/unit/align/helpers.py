"""Shared helpers for the aligner tests (brief 1.7, "Worked examples")."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

from filinglens.align import Para, SimFn


def P(key: int, text: str) -> Para:
    return Para.from_text(key, "1A", key, text)


def stub_sim(table: dict[tuple[str, str], float]) -> SimFn:
    """1.0 for equal masked texts, ``table[(old, new)]`` if present, else 0.0."""

    def sim(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        out = np.zeros((len(old), len(new)), dtype=np.float64)
        for i, a in enumerate(old):
            for j, b in enumerate(new):
                out[i, j] = 1.0 if a == b else table.get((a, b), 0.0)
        return out

    return sim
