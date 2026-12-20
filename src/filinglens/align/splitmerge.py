"""Stage 4 — split and merge (SPEC §6.3, §16 2026-11-15 row (e), brief 1.8).

One old paragraph that became two adjacent new ones is a ``split``; two adjacent old
paragraphs that became one new one are ``merged``. Only a ``modified`` match (not moved,
hashes differ on both counts) can absorb a free neighbour, and each host absorbs at most
one. Gains are compared in integer micro-units so that ``0.75 - 0.65`` passes a
``>= 0.10`` test.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from filinglens.align.types import AlignConfig, ItemState, Match, SimFn

_MICRO = 1_000_000


@dataclass(frozen=True, slots=True)
class SplitMerge:
    label: Literal["split", "merged"]
    old: tuple[int, ...]  # list indices within the Item, document order
    new: tuple[int, ...]
    sim: float  # similarity of the one paragraph against the two joined


def containment(part_masked: str, whole_masked: str) -> float:
    """Share of ``part``'s whitespace tokens found in ``whole``, as multisets.

    ``sum(min(count_part[t], count_whole[t])) / sum(count_part.values())``; 0.0 when
    ``part`` has no tokens.
    """
    part = Counter(part_masked.split())
    total = sum(part.values())
    if total == 0:
        return 0.0
    whole = Counter(whole_masked.split())
    shared = sum(min(count, whole[tok]) for tok, count in part.items())
    return shared / total


def is_host(state: ItemState, match: Match) -> bool:
    """A match whose edge would be labelled ``modified``: not moved, both hashes differ."""
    if match.moved:
        return False
    a, b = state.old[match.i], state.new[match.j]
    return a.exact_hash != b.exact_hash and a.masked_hash != b.masked_hash


# (gain in micro-units, neighbour index, host, joined similarity)
_Candidate = tuple[int, int, Match, float]


def _absorb(
    state: ItemState,
    free: list[int],
    host_at: Callable[[int], Match | None],
    score: Callable[[int, int, Match], tuple[float, float]],
    cfg: AlignConfig,
) -> list[tuple[int, int, Match, float]]:
    """Shared loop of splits and merges: ``(free index, neighbour index, host, sim)``.

    ``host_at(k)`` is the unused host whose index on the free side is ``k``, if any;
    ``score(f, k, host)`` returns ``(joined similarity, containment)``.
    """
    min_gain = round(cfg.split_gain * _MICRO)
    used: set[tuple[int, int]] = set()  # membership only, never iterated
    out: list[tuple[int, int, Match, float]] = []
    for f in free:
        best: _Candidate | None = None
        for k in (f - 1, f + 1):  # lower neighbour first, so a tie keeps it
            host = host_at(k)
            if host is None or (host.i, host.j) in used or not is_host(state, host):
                continue
            s2, cont = score(f, k, host)
            gain = round((s2 - host.sim) * _MICRO)
            qualifies = gain >= min_gain and cont >= cfg.split_containment
            if qualifies and (best is None or gain > best[0]):
                best = (gain, k, host, s2)
        if best is not None:
            _, k, host, s2 = best
            used.add((host.i, host.j))
            out.append((f, k, host, s2))
    return out


def find_splits(state: ItemState, sim_fn: SimFn, cfg: AlignConfig) -> list[SplitMerge]:
    """Absorb free new paragraphs into adjacent hosts as ``split``; updates ``state``.

    Each recorded split removes its host from ``state.matches`` and its free paragraph
    from ``state.free_new``.
    """
    old, new = state.old, state.new
    by_new = {m.j: m for m in state.matches}  # lookup only

    def score(j: int, jn: int, host: Match) -> tuple[float, float]:
        first, second = sorted((j, jn))
        joined = new[first].masked + " " + new[second].masked
        s2 = float(sim_fn([old[host.i].masked], [joined])[0, 0])
        return s2, containment(new[j].masked, old[host.i].masked)

    found = _absorb(state, state.free_new, by_new.get, score, cfg)
    out: list[SplitMerge] = []
    for j, jn, host, s2 in found:
        first, second = sorted((j, jn))
        out.append(SplitMerge("split", (host.i,), (first, second), s2))
    _remove(state, found, side="new")
    return out


def find_merges(state: ItemState, sim_fn: SimFn, cfg: AlignConfig) -> list[SplitMerge]:
    """Mirror of ``find_splits`` over free old paragraphs; run after all splits."""
    old, new = state.old, state.new
    by_old = {m.i: m for m in state.matches}  # lookup only

    def score(i: int, i_n: int, host: Match) -> tuple[float, float]:
        first, second = sorted((i, i_n))
        joined = old[first].masked + " " + old[second].masked
        s2 = float(sim_fn([joined], [new[host.j].masked])[0, 0])
        return s2, containment(old[i].masked, new[host.j].masked)

    found = _absorb(state, state.free_old, by_old.get, score, cfg)
    out: list[SplitMerge] = []
    for i, i_n, host, s2 in found:
        first, second = sorted((i, i_n))
        out.append(SplitMerge("merged", (first, second), (host.j,), s2))
    _remove(state, found, side="old")
    return out


def _remove(
    state: ItemState, found: list[tuple[int, int, Match, float]], *, side: Literal["old", "new"]
) -> None:
    hosts = {(h.i, h.j) for _, _, h, _ in found}  # membership only
    absorbed = {f for f, _, _, _ in found}
    state.matches = [m for m in state.matches if (m.i, m.j) not in hosts]
    if side == "new":
        state.free_new = [j for j in state.free_new if j not in absorbed]
    else:
        state.free_old = [i for i in state.free_old if i not in absorbed]
