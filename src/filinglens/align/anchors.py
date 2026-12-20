"""Stage 1 — anchors, patience-diff style (SPEC §6.3)."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence


def unique_matches(old_hashes: Sequence[str], new_hashes: Sequence[str]) -> list[tuple[int, int]]:
    """All ``(i, j)`` with equal hashes where the hash occurs exactly once on each side.

    Sorted by ``i``.
    """
    old_count = Counter(old_hashes)
    new_count = Counter(new_hashes)
    new_pos = {h: j for j, h in enumerate(new_hashes) if new_count[h] == 1}
    return [(i, new_pos[h]) for i, h in enumerate(old_hashes) if old_count[h] == 1 and h in new_pos]


def longest_increasing(js: Sequence[int]) -> list[int]:
    """Positions (ascending) of a longest strictly increasing subsequence of ``js``.

    Patience sorting with a fixed tie-break: the walk-back starts from the smallest
    tail of the longest run.
    """
    tails: list[int] = []  # tails[p] = position of the smallest tail of a run of length p+1
    tail_values: list[int] = []  # js[tails[p]], kept in step with tails
    prev = [-1] * len(js)
    for k, j in enumerate(js):
        p = bisect_left(tail_values, j)
        prev[k] = tails[p - 1] if p > 0 else -1
        if p == len(tails):
            tails.append(k)
            tail_values.append(j)
        else:
            tails[p] = k
            tail_values[p] = j
    out: list[int] = []
    k = tails[-1] if tails else -1
    while k != -1:
        out.append(k)
        k = prev[k]
    out.reverse()
    return out


def find_anchors(
    old_hashes: Sequence[str], new_hashes: Sequence[str]
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """``(anchors, move_candidates)``, both sorted by ``i``.

    Anchors are the unique matches on the longest increasing subsequence by new
    position; move candidates are the other unique matches.
    """
    matches = unique_matches(old_hashes, new_hashes)
    on_lis = set(longest_increasing([j for _, j in matches]))
    anchors = [m for k, m in enumerate(matches) if k in on_lis]
    candidates = [m for k, m in enumerate(matches) if k not in on_lis]
    return anchors, candidates
