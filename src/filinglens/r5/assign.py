"""Seeded, balanced A/B assignment (R5 design: "A/B assignment")."""

from __future__ import annotations

import random
from collections.abc import Iterable

from filinglens.r5.methods import BASELINE, HISTORY


def assign_sides(question_ids: Iterable[str], seed: int) -> dict[str, dict[str, str]]:
    """Question ID -> ``{"A": method, "B": method}``.

    ``random.Random(seed)`` shuffles ``N // 2`` baseline-is-A flags and ``N // 2``
    baseline-is-B flags over the IDs sorted ascending; for odd N one more flag is drawn
    from the same RNG first. Deterministic given the seed and the set of IDs.
    """
    ids = sorted(set(question_ids))
    rng = random.Random(seed)
    flags = [True] * (len(ids) // 2) + [False] * (len(ids) // 2)
    if len(ids) % 2:
        flags.append(rng.random() < 0.5)
    rng.shuffle(flags)
    out: dict[str, dict[str, str]] = {}
    for qid, baseline_is_a in zip(ids, flags, strict=True):
        out[qid] = {"A": BASELINE, "B": HISTORY} if baseline_is_a else {"A": HISTORY, "B": BASELINE}
    return out
