"""Align the paragraphs of one Item, and of one filing pair (SPEC §6.3, briefs 1.7 and 1.8).

Per Item: Stage 1 anchors (move candidates reserved as ``moved`` when moves are on),
Stage 2 gap DP, Stage 3 moves within the Item. Per filing, after Stage 3 of every Item:
cross-Item moves. Then per Item: Stage 4 split/merge, leftovers, sort, validate.
"""

from __future__ import annotations

import itertools
import logging
from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np

from filinglens.align.anchors import find_anchors
from filinglens.align.diff import diff_stats
from filinglens.align.dp import align_gap
from filinglens.align.moves import greedy_pairs
from filinglens.align.splitmerge import SplitMerge, find_merges, find_splits
from filinglens.align.types import (
    AlignConfig,
    AlignmentError,
    Edge,
    FilingAlignment,
    ItemState,
    Label,
    Match,
    Para,
    SimFn,
)
from filinglens.parse.items import ITEM_ORDER

logger = logging.getLogger(__name__)

# (old side length, new side length) for each label, SPEC §6.1
_SHAPES: dict[str, tuple[int, int]] = {
    "unchanged": (1, 1),
    "rollforward": (1, 1),
    "modified": (1, 1),
    "moved": (1, 1),
    "split": (1, 2),
    "merged": (2, 1),
    "added": (0, 1),
    "deleted": (1, 0),
}

_ITEM_POS = {code: k for k, code in enumerate(ITEM_ORDER)}

_DEFAULT_CFG = AlignConfig()


def item_order_key(item: str) -> tuple[int, str]:
    """Canonical Item order; codes outside ``ITEM_ORDER`` sort after it, by name."""
    return (_ITEM_POS.get(item, len(_ITEM_POS)), item)


def _check_input(paras: Sequence[Para], side: str) -> None:
    for a, b in itertools.pairwise(paras):
        if b.seq <= a.seq:
            raise ValueError(f"{side}: seq not strictly increasing ({a.seq}, {b.seq})")
    if len({p.key for p in paras}) != len(paras):
        raise ValueError(f"{side}: paragraph keys are not unique")


def _match_edge(a: Para, b: Para, sim: float, stage: int) -> Edge:
    """A 1-to-1 edge; the label comes from the hashes, whatever the stage."""
    label: Label
    if a.exact_hash == b.exact_hash:
        return Edge("unchanged", (a.key,), (b.key,), sim, 0, 0, 0.0, stage=stage)
    label = "rollforward" if a.masked_hash == b.masked_hash else "modified"
    n_ins, n_del, ratio = diff_stats(a.text, b.text)
    return Edge(label, (a.key,), (b.key,), sim, n_ins, n_del, ratio, stage=stage)


def _moved_edge(a: Para, b: Para, sim: float, *, cross_item: bool = False) -> Edge:
    """A ``moved`` edge; its text may also have changed, which ``sim`` and the diff show."""
    n_ins, n_del, ratio = diff_stats(a.text, b.text)
    return Edge("moved", (a.key,), (b.key,), sim, n_ins, n_del, ratio, cross_item, stage=3)


def run_stages_1_to_3(
    old: Sequence[Para],
    new: Sequence[Para],
    sim_fn: SimFn,
    cfg: AlignConfig = _DEFAULT_CFG,
) -> ItemState:
    """Stages 1 to 3 of one Item: anchors, gap DP, moves within the Item."""
    _check_input(old, "old")
    _check_input(new, "new")

    anchors, move_candidates = find_anchors(
        [p.masked_hash for p in old], [p.masked_hash for p in new]
    )

    matches: list[Match] = []
    old_reserved = [False] * len(old)
    new_reserved = [False] * len(new)
    if cfg.enable_moves:
        # SPEC §16 2026-11-15 (c): unique matches off the LIS are moves, kept out of the gaps
        for i, j in move_candidates:
            matches.append(Match(i, j, 1.0, 3, True))
            old_reserved[i] = True
            new_reserved[j] = True

    banded = 0
    bounds = [(-1, -1), *anchors, (len(old), len(new))]
    for (ia, ja), (ib, jb) in itertools.pairwise(bounds):
        old_idx = [i for i in range(ia + 1, ib) if not old_reserved[i]]
        new_idx = [j for j in range(ja + 1, jb) if not new_reserved[j]]
        if old_idx and new_idx:
            if len(old_idx) * len(new_idx) > cfg.max_sim_cells:
                logger.error(
                    "gap of %d x %d paragraphs exceeds max_sim_cells; left unmatched",
                    len(old_idx),
                    len(new_idx),
                )
            else:
                if len(old_idx) * len(new_idx) > cfg.max_gap_cells:
                    banded += 1
                S = sim_fn([old[i].masked for i in old_idx], [new[j].masked for j in new_idx])
                for gi, gj in align_gap(S, cfg.tau, max_cells=cfg.max_gap_cells, band=cfg.band):
                    matches.append(Match(old_idx[gi], new_idx[gj], float(S[gi, gj]), 2, False))
        if ib < len(old):
            matches.append(Match(ib, jb, 1.0, 1, False))

    old_used = [False] * len(old)
    new_used = [False] * len(new)
    for m in matches:
        old_used[m.i] = True
        new_used[m.j] = True
    state = ItemState(
        old=old,
        new=new,
        matches=matches,
        free_old=[i for i in range(len(old)) if not old_used[i]],
        free_new=[j for j in range(len(new)) if not new_used[j]],
        banded_gaps=banded,
    )
    if cfg.enable_moves:
        _stage3_within_item(state, sim_fn, cfg)
    return state


def _stage3_within_item(state: ItemState, sim_fn: SimFn, cfg: AlignConfig) -> None:
    free_old, free_new = state.free_old, state.free_new
    if not free_old or not free_new:
        return
    if len(free_old) * len(free_new) > cfg.max_sim_cells:
        logger.error(
            "Stage 3: %d x %d free paragraphs exceed max_sim_cells; moves skipped",
            len(free_old),
            len(free_new),
        )
        return
    S = sim_fn([state.old[i].masked for i in free_old], [state.new[j].masked for j in free_new])
    pairs = greedy_pairs(S, cfg.move_threshold)
    if not pairs:
        return
    taken_old = [False] * len(free_old)
    taken_new = [False] * len(free_new)
    for gi, gj in pairs:
        state.matches.append(Match(free_old[gi], free_new[gj], float(S[gi, gj]), 3, True))
        taken_old[gi] = True
        taken_new[gj] = True
    state.free_old = [i for k, i in enumerate(free_old) if not taken_old[k]]
    state.free_new = [j for k, j in enumerate(free_new) if not taken_new[k]]


def finish_item(
    state: ItemState,
    sim_fn: SimFn,
    cfg: AlignConfig = _DEFAULT_CFG,
    *,
    consumed_old: frozenset[int] = frozenset(),
    consumed_new: frozenset[int] = frozenset(),
) -> list[Edge]:
    """Stage 4, leftovers, sort and validate one Item.

    ``consumed_old`` / ``consumed_new`` hold the keys of this Item's paragraphs already
    covered by cross-Item edges; they are no longer in ``state`` and get no edge here.
    """
    old, new = state.old, state.new
    splitmerge: list[SplitMerge] = []
    if cfg.enable_splitmerge:
        splitmerge += find_splits(state, sim_fn, cfg)
        splitmerge += find_merges(state, sim_fn, cfg)

    # (sort key, edge); sort key = (first new index or len(new), first old index or len(old))
    keyed: list[tuple[tuple[int, int], Edge]] = []
    for m in state.matches:
        a, b = old[m.i], new[m.j]
        edge = _moved_edge(a, b, m.sim) if m.moved else _match_edge(a, b, m.sim, m.stage)
        keyed.append(((m.j, m.i), edge))
    for sm in splitmerge:
        old_text = " ".join(old[i].text for i in sm.old)
        new_text = " ".join(new[j].text for j in sm.new)
        n_ins, n_del, ratio = diff_stats(old_text, new_text)
        edge = Edge(
            sm.label,
            tuple(old[i].key for i in sm.old),
            tuple(new[j].key for j in sm.new),
            sm.sim,
            n_ins,
            n_del,
            ratio,
            stage=4,
        )
        keyed.append(((sm.new[0], sm.old[0]), edge))
    for i in state.free_old:
        p = old[i]
        keyed.append(((len(new), i), Edge("deleted", (p.key,), (), None, 0, p.n_tokens, 1.0)))
    for j in state.free_new:
        p = new[j]
        keyed.append(((j, len(old)), Edge("added", (), (p.key,), None, p.n_tokens, 0, 1.0)))
    keyed.sort(key=lambda ke: ke[0])
    edges = [e for _, e in keyed]
    validate_edges(old, new, edges, consumed_old=consumed_old, consumed_new=consumed_new)
    return edges


def align_item(
    old: Sequence[Para],
    new: Sequence[Para],
    sim_fn: SimFn,
    cfg: AlignConfig = _DEFAULT_CFG,
) -> list[Edge]:
    """Edges linking the old and new paragraphs of one Item, sorted by position."""
    return finish_item(run_stages_1_to_3(old, new, sim_fn, cfg), sim_fn, cfg)


def align_filing(
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
    aligned_items: Sequence[str],
    sim_fn: SimFn,
    cfg: AlignConfig = _DEFAULT_CFG,
) -> FilingAlignment:
    """Align every aligned Item, with moves across Items in between Stages 3 and 4.

    ``old_by_item`` / ``new_by_item`` hold every Item with paragraphs except ``front``;
    paragraphs of Items not in ``aligned_items`` take part only in cross-Item moves.
    Keys must be unique across all Items of one side.
    """
    if len(set(aligned_items)) != len(aligned_items):
        raise ValueError(f"aligned_items has duplicates: {list(aligned_items)}")
    for side, by_item in (("old", old_by_item), ("new", new_by_item)):
        if "front" in by_item:
            raise ValueError(f"{side}: 'front' is never aligned")
        for item, paras in by_item.items():
            _check_input(paras, f"{side} Item {item}")
        n_keys = sum(len(p) for p in by_item.values())
        if len({p.key for paras in by_item.values() for p in paras}) != n_keys:
            raise ValueError(f"{side}: paragraph keys are not unique across Items")

    items = sorted(aligned_items, key=item_order_key)
    states = {
        item: run_stages_1_to_3(old_by_item.get(item, []), new_by_item.get(item, []), sim_fn, cfg)
        for item in items
    }
    cross: list[Edge] = []
    consumed_old: dict[str, set[int]] = {item: set() for item in items}
    consumed_new: dict[str, set[int]] = {item: set() for item in items}
    if cfg.enable_moves:
        cross = _cross_item_moves(
            old_by_item, new_by_item, items, states, sim_fn, cfg, consumed_old, consumed_new
        )
    item_edges = {
        item: finish_item(
            states[item],
            sim_fn,
            cfg,
            consumed_old=frozenset(consumed_old[item]),
            consumed_new=frozenset(consumed_new[item]),
        )
        for item in items
    }
    result = FilingAlignment(
        item_edges=item_edges,
        cross_item_edges=cross,
        banded_gaps=sum(states[item].banded_gaps for item in items),
    )
    validate_filing(old_by_item, new_by_item, items, result)
    return result


# one pool entry: (Item, paragraph, list index within the Item if the Item is aligned)
_PoolEntry = tuple[str, Para, int | None]


def _pool(
    by_item: Mapping[str, Sequence[Para]],
    items: Sequence[str],
    free: Mapping[str, list[int]],
) -> list[_PoolEntry]:
    """Free paragraphs of the aligned Items, then every paragraph of the other Items."""
    out: list[_PoolEntry] = []
    for item in items:
        paras = by_item.get(item, [])
        out += [(item, paras[k], k) for k in free[item]]
    aligned = frozenset(items)
    for item in sorted((it for it in by_item if it not in aligned), key=item_order_key):
        out += [(item, p, None) for p in by_item[item]]
    return out


def _cross_item_moves(
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
    items: Sequence[str],
    states: Mapping[str, ItemState],
    sim_fn: SimFn,
    cfg: AlignConfig,
    consumed_old: dict[str, set[int]],
    consumed_new: dict[str, set[int]],
) -> list[Edge]:
    """Stage 3 across Items; removes the moved paragraphs from their Items' free lists.

    Same-Item pairs are not allowed: Stage 3 within the Item already took every one at or
    above the threshold. The keys consumed in aligned Items are added to ``consumed_*``.
    """
    old_pool = _pool(old_by_item, items, {it: states[it].free_old for it in items})
    new_pool = _pool(new_by_item, items, {it: states[it].free_new for it in items})
    if not old_pool or not new_pool:
        return []
    if len(old_pool) * len(new_pool) > cfg.max_sim_cells:
        logger.error(
            "cross-Item pool of %d x %d paragraphs exceeds max_sim_cells; moves skipped",
            len(old_pool),
            len(new_pool),
        )
        return []
    S = sim_fn([p.masked for _, p, _ in old_pool], [p.masked for _, p, _ in new_pool])
    code = {item: k for k, item in enumerate(sorted({*old_by_item, *new_by_item, *items}))}
    old_codes = np.array([code[item] for item, _, _ in old_pool], dtype=np.int64)
    new_codes = np.array([code[item] for item, _, _ in new_pool], dtype=np.int64)
    allowed = old_codes[:, None] != new_codes[None, :]
    edges: list[Edge] = []
    for gi, gj in greedy_pairs(S, cfg.move_threshold, allowed):
        old_item, a, i = old_pool[gi]
        new_item, b, j = new_pool[gj]
        edges.append(_moved_edge(a, b, float(S[gi, gj]), cross_item=True))
        if i is not None:
            states[old_item].free_old.remove(i)
            consumed_old[old_item].add(a.key)
        if j is not None:
            states[new_item].free_new.remove(j)
            consumed_new[new_item].add(b.key)
    return edges


def validate_edges(
    old: Sequence[Para],
    new: Sequence[Para],
    edges: Sequence[Edge],
    *,
    consumed_old: frozenset[int] = frozenset(),
    consumed_new: frozenset[int] = frozenset(),
) -> None:
    """Raise ``AlignmentError`` unless the edges partition both paragraph lists of an Item.

    Every old key and every new key must be in exactly one edge, except the keys in
    ``consumed_old`` / ``consumed_new`` (covered by cross-Item edges), which must belong
    to the list and be in no edge. Each edge's side lengths must match its label (SPEC
    §6.1), a two-paragraph side must be two adjacent paragraphs in document order, and
    no Item-level edge may be marked ``cross_item``.
    """
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    old_seen = [0] * len(old)
    new_seen = [0] * len(new)
    for edge in edges:
        _check_shape(edge)
        if edge.cross_item:
            raise AlignmentError(f"Item-level edge is marked cross_item: {edge}")
        for keys, pos, seen, side in (
            (edge.old, old_pos, old_seen, "old"),
            (edge.new, new_pos, new_seen, "new"),
        ):
            idx: list[int] = []
            for key in keys:
                if key not in pos:
                    raise AlignmentError(f"{side} key {key} of {edge} is not in the {side} list")
                idx.append(pos[key])
                seen[pos[key]] += 1
            if len(idx) == 2 and idx[1] != idx[0] + 1:
                raise AlignmentError(f"{side} side of {edge} is not two adjacent paragraphs")
    for side, paras, seen, consumed, pos in (
        ("old", old, old_seen, consumed_old, old_pos),
        ("new", new, new_seen, consumed_new, new_pos),
    ):
        for key in sorted(consumed):
            if key not in pos:
                raise AlignmentError(f"consumed {side} key {key} is not in the {side} list")
        for p, count in zip(paras, seen, strict=True):
            expected = 0 if p.key in consumed else 1
            if count != expected:
                raise AlignmentError(f"{side} key {p.key} is in {count} edges, expected {expected}")


def _check_shape(edge: Edge) -> None:
    shape = _SHAPES.get(edge.label)
    if shape is None:
        raise AlignmentError(f"unknown label {edge.label!r}")
    if (len(edge.old), len(edge.new)) != shape:
        raise AlignmentError(
            f"{edge.label} edge has sides {len(edge.old)}/{len(edge.new)}, "
            f"expected {shape[0]}/{shape[1]}: {edge}"
        )


def validate_filing(
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
    aligned_items: Sequence[str],
    alignment: FilingAlignment,
) -> None:
    """Raise ``AlignmentError`` unless the filing alignment is a valid partial partition.

    Every paragraph of an aligned Item is in exactly one edge, counting Item edges and
    cross-Item edges together; a paragraph of any other Item is in at most one edge, and
    only in a cross-Item edge. A cross-Item edge is a ``moved`` 1/1 edge marked
    ``cross_item`` whose two paragraphs belong to different Items.
    """
    items = list(aligned_items)
    if list(alignment.item_edges) != items:
        raise AlignmentError(f"item_edges has Items {list(alignment.item_edges)}, expected {items}")
    old_item_of = {p.key: item for item, paras in old_by_item.items() for p in paras}
    new_item_of = {p.key: item for item, paras in new_by_item.items() for p in paras}
    cross_old: dict[str, set[int]] = {item: set() for item in items}
    cross_new: dict[str, set[int]] = {item: set() for item in items}
    old_count: Counter[int] = Counter()
    new_count: Counter[int] = Counter()
    for edge in alignment.cross_item_edges:
        _check_shape(edge)
        if edge.label != "moved" or not edge.cross_item:
            raise AlignmentError(f"cross-Item edge must be moved and cross_item: {edge}")
        (old_key,), (new_key,) = edge.old, edge.new
        if old_key not in old_item_of or new_key not in new_item_of:
            raise AlignmentError(f"cross-Item edge has an unknown key: {edge}")
        old_item, new_item = old_item_of[old_key], new_item_of[new_key]
        if old_item == new_item:
            raise AlignmentError(f"cross-Item edge stays inside Item {old_item}: {edge}")
        old_count[old_key] += 1
        new_count[new_key] += 1
        if old_item in cross_old:
            cross_old[old_item].add(old_key)
        if new_item in cross_new:
            cross_new[new_item].add(new_key)
    for item in items:
        edges = alignment.item_edges[item]
        validate_edges(
            old_by_item.get(item, []),
            new_by_item.get(item, []),
            edges,
            consumed_old=frozenset(cross_old[item]),
            consumed_new=frozenset(cross_new[item]),
        )
        for edge in edges:
            old_count.update(edge.old)
            new_count.update(edge.new)
    for side, count in (("old", old_count), ("new", new_count)):
        for key in sorted(count):
            if count[key] != 1:
                raise AlignmentError(f"{side} key {key} is in {count[key]} edges, expected 1")
