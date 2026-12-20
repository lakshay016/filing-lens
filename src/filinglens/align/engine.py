"""Align the paragraphs of one Item: Stage 1 anchors, Stage 2 gap DP (SPEC §6.3).

Stages 3 and 4 (moves, split/merge) are task 1.8; their config switches raise here.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Sequence

from filinglens.align.anchors import find_anchors
from filinglens.align.diff import diff_stats
from filinglens.align.dp import align_gap
from filinglens.align.types import AlignConfig, AlignmentError, Edge, Label, Para, SimFn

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


def align_item(
    old: Sequence[Para],
    new: Sequence[Para],
    sim_fn: SimFn,
    cfg: AlignConfig = AlignConfig(),  # noqa: B008 - frozen dataclass, safe as a default
) -> list[Edge]:
    """Edges linking the old and new paragraphs of one Item, sorted by position."""
    _check_input(old, "old")
    _check_input(new, "new")
    if cfg.enable_moves or cfg.enable_splitmerge:
        raise NotImplementedError("moves and split/merge are task 1.8")

    anchors, _move_candidates = find_anchors(
        [p.masked_hash for p in old], [p.masked_hash for p in new]
    )

    # (old index, new index, sim, stage), in increasing order of both indices
    matches: list[tuple[int, int, float, int]] = []
    bounds = [(-1, -1), *anchors, (len(old), len(new))]
    for (ia, ja), (ib, jb) in itertools.pairwise(bounds):
        old_idx = list(range(ia + 1, ib))
        new_idx = list(range(ja + 1, jb))
        if old_idx and new_idx:
            if len(old_idx) * len(new_idx) > cfg.max_sim_cells:
                logger.error(
                    "gap of %d x %d paragraphs exceeds max_sim_cells; left unmatched",
                    len(old_idx),
                    len(new_idx),
                )
            else:
                S = sim_fn([old[i].masked for i in old_idx], [new[j].masked for j in new_idx])
                for gi, gj in align_gap(S, cfg.tau, max_cells=cfg.max_gap_cells, band=cfg.band):
                    matches.append((old_idx[gi], new_idx[gj], float(S[gi, gj]), 2))
        if ib < len(old):
            matches.append((ib, jb, 1.0, 1))

    # (sort key, edge)
    keyed: list[tuple[tuple[int, int], Edge]] = []
    old_used = [False] * len(old)
    new_used = [False] * len(new)
    for i, j, sim, stage in matches:
        old_used[i] = True
        new_used[j] = True
        keyed.append(((j, i), _match_edge(old[i], new[j], sim, stage)))
    for i, p in enumerate(old):
        if not old_used[i]:
            edge = Edge("deleted", (p.key,), (), None, 0, p.n_tokens, 1.0, stage=0)
            keyed.append(((len(new), i), edge))
    for j, p in enumerate(new):
        if not new_used[j]:
            edge = Edge("added", (), (p.key,), None, p.n_tokens, 0, 1.0, stage=0)
            keyed.append(((j, len(old)), edge))
    keyed.sort(key=lambda ke: ke[0])
    edges = [e for _, e in keyed]
    validate_edges(old, new, edges)
    return edges


def validate_edges(old: Sequence[Para], new: Sequence[Para], edges: Sequence[Edge]) -> None:
    """Raise ``AlignmentError`` unless the edges partition both paragraph lists.

    Every old key and every new key must be in exactly one edge, each edge's side lengths
    must match its label (SPEC §6.1), and a two-paragraph side must be two adjacent
    paragraphs in document order.
    """
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    old_seen = [0] * len(old)
    new_seen = [0] * len(new)
    for edge in edges:
        shape = _SHAPES.get(edge.label)
        if shape is None:
            raise AlignmentError(f"unknown label {edge.label!r}")
        if (len(edge.old), len(edge.new)) != shape:
            raise AlignmentError(
                f"{edge.label} edge has sides {len(edge.old)}/{len(edge.new)}, "
                f"expected {shape[0]}/{shape[1]}: {edge}"
            )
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
    for side, paras, seen in (("old", old, old_seen), ("new", new, new_seen)):
        for p, count in zip(paras, seen, strict=True):
            if count != 1:
                raise AlignmentError(f"{side} key {p.key} is in {count} edges, expected 1")
