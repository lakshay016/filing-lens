"""Paragraph history across consecutive pairs (brief R3a, ``get_paragraph_history``).

Pure logic over stored edges: the caller supplies, for each consecutive pair, the pair's
state and its stored edges; nothing here re-runs the aligner or touches the database.

The walk keeps a *frontier* of paragraph ids (one id at the start). For each pair it
takes every stored edge that contains a frontier id on the near side and moves the
frontier to the far side of those edges. Splits and merges therefore keep every
counterpart. The walk stops, with a stated reason, when the frontier is empty (the
passage was ``deleted`` going forward or ``added`` going backward), at a pair that is
ineligible or not aligned, at a missing filing year, when the passage's Item was not
aligned in that pair, or at ``max_years``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

Direction = Literal["backward", "forward"]

MAX_FRONTIER = 16  # paragraphs followed at once; repeated splits cannot grow without bound


@dataclass(frozen=True, slots=True)
class StoredEdge:
    edge_id: int
    label: str
    old_ids: tuple[int, ...]
    new_ids: tuple[int, ...]
    sim: float | None
    cross_item: bool


@dataclass(frozen=True, slots=True)
class PairState:
    """One consecutive pair as stored.

    ``status``: ``aligned`` (document row eligible), ``ineligible`` (document row not
    eligible; ``reason`` from ``alignment_pair.exclusion_reason``), ``not_aligned`` (no
    stored rows), or ``missing_year`` (the next filing is not the adjacent fiscal year;
    ``reason`` names the missing years). ``item_reasons`` maps Item to its stored
    exclusion reason (None when aligned); an Item with no row is absent.
    """

    old_fiscal_year: int
    new_fiscal_year: int
    status: Literal["aligned", "ineligible", "not_aligned", "missing_year"]
    reason: str | None = None
    edges: tuple[StoredEdge, ...] = ()
    item_reasons: dict[str, str | None] = field(default_factory=dict)
    aligner_version: str | None = None
    idf_version: str | None = None


@dataclass(frozen=True, slots=True)
class Step:
    pair: PairState
    edges: tuple[StoredEdge, ...]  # edges touching the frontier, in edge-id order


@dataclass(frozen=True, slots=True)
class Walk:
    direction: Direction
    steps: tuple[Step, ...]
    stop_reason: str
    stop_detail: str | None
    stop_pair: PairState | None  # the pair the walk could not cross, if any


# fiscal year of the filing the frontier is in -> the next pair outward, or None when
# there is no further filing of the company in the served range
PairLookup = Callable[[int, Direction], PairState | None]
# paragraph id -> its Item
ItemOf = Callable[[int], str]


def _near_far(edge: StoredEdge, direction: Direction) -> tuple[tuple[int, ...], tuple[int, ...]]:
    return (edge.old_ids, edge.new_ids) if direction == "forward" else (edge.new_ids, edge.old_ids)


def _item_gap(frontier: Sequence[int], item_of: ItemOf, pair: PairState) -> tuple[str, str] | None:
    """Why frontier paragraphs are in no edge: their Item was not aligned in the pair."""
    for pid in frontier:
        item = item_of(pid)
        reason = pair.item_reasons.get(item, "item_missing_both")
        return item, reason or "item_aligned_but_paragraph_absent"
    return None


def walk(
    start_ids: Sequence[int],
    start_fiscal_year: int,
    direction: Direction,
    max_years: int,
    lookup: PairLookup,
    item_of: ItemOf,
) -> Walk:
    """Follow ``start_ids`` through consecutive pairs in ``direction``."""
    frontier: tuple[int, ...] = tuple(sorted(set(start_ids)))
    fiscal_year = start_fiscal_year
    steps: list[Step] = []

    def stop(reason: str, detail: str | None = None, pair: PairState | None = None) -> Walk:
        return Walk(direction, tuple(steps), reason, detail, pair)

    while True:
        if len(steps) >= max_years:
            return stop("max_years", f"stopped after {max_years} pair(s)")
        pair = lookup(fiscal_year, direction)
        if pair is None:
            side = "later" if direction == "forward" else "earlier"
            return stop(f"no_{side}_filing", f"no {side} filing of this company is served")
        if pair.status == "missing_year":
            return stop("missing_filing_year", pair.reason, pair)
        if pair.status == "ineligible":
            return stop("pair_ineligible", pair.reason, pair)
        if pair.status == "not_aligned":
            return stop("pair_not_aligned", "no stored alignment for this pair", pair)

        wanted = set(frontier)
        touching = [e for e in pair.edges if wanted & set(_near_far(e, direction)[0])]
        found = {pid for e in touching for pid in _near_far(e, direction)[0]}
        missing = [pid for pid in frontier if pid not in found]
        if missing:
            gap = _item_gap(missing, item_of, pair)
            assert gap is not None
            item, reason = gap
            return stop("item_not_aligned", f"Item {item}: {reason}", pair)

        touching.sort(key=lambda e: e.edge_id)
        steps.append(Step(pair, tuple(touching)))
        far = sorted({pid for e in touching for pid in _near_far(e, direction)[1]})
        fiscal_year = pair.new_fiscal_year if direction == "forward" else pair.old_fiscal_year
        if not far:
            end = "deleted" if direction == "forward" else "added"
            return stop(end, f"the passage has no counterpart in FY{fiscal_year}")
        if len(far) > MAX_FRONTIER:
            return stop("frontier_limit", f"more than {MAX_FRONTIER} counterpart paragraphs")
        frontier = tuple(far)
