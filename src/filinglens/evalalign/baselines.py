"""The methods compared on the gold data (SPEC §6.5, task 1.10).

``full`` is the aligner. Its ablations switch Stage 3 (moves), Stage 4 (split/merge) or
both off through ``AlignConfig``. ``difflib`` and ``greedy`` are the two baselines. Every
method takes the aligner's input and returns a ``FilingAlignment``; ``predict`` converts
it into ``PredEdge`` lists per Item, with paragraphs as ``seq`` positions.

The aligner's own modules are used as they are; nothing here changes how it aligns.
"""

from __future__ import annotations

import difflib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace

from filinglens.align.diff import diff_stats
from filinglens.align.engine import align_filing, item_order_key, validate_edges
from filinglens.align.moves import greedy_pairs
from filinglens.align.types import AlignConfig, Edge, FilingAlignment, Label, Para, SimFn
from filinglens.evalalign.metrics import PredEdge

logger = logging.getLogger(__name__)

METHODS: tuple[str, ...] = (
    "full",
    "difflib",
    "greedy",
    "no_moves",
    "no_splitmerge",
    "stages12",
)


def _pair_edge(a: Para, b: Para, sim: float | None, *, modified: bool = False) -> Edge:
    """A 1-to-1 edge labelled by hash (``modified`` forces that label for difflib's
    ``replace`` blocks, which by construction share no masked hash)."""
    if not modified and a.exact_hash == b.exact_hash:
        return Edge("unchanged", (a.key,), (b.key,), sim, 0, 0, 0.0)
    label: Label = "rollforward" if not modified and a.masked_hash == b.masked_hash else "modified"
    n_ins, n_del, ratio = diff_stats(a.text, b.text)
    return Edge(label, (a.key,), (b.key,), sim, n_ins, n_del, ratio)


def _deleted(p: Para) -> Edge:
    return Edge("deleted", (p.key,), (), None, 0, p.n_tokens, 1.0)


def _added(p: Para) -> Edge:
    return Edge("added", (), (p.key,), None, p.n_tokens, 0, 1.0)


def _finish(
    old: Sequence[Para], new: Sequence[Para], pairs: Sequence[tuple[int, int, Edge]]
) -> list[Edge]:
    """Matched pairs plus ``deleted`` / ``added`` for the rest, in the aligner's order."""
    old_used = [False] * len(old)
    new_used = [False] * len(new)
    keyed: list[tuple[tuple[int, int], Edge]] = []
    for i, j, edge in pairs:
        old_used[i] = new_used[j] = True
        keyed.append(((j, i), edge))
    keyed += [((len(new), i), _deleted(p)) for i, p in enumerate(old) if not old_used[i]]
    keyed += [((j, len(old)), _added(p)) for j, p in enumerate(new) if not new_used[j]]
    keyed.sort(key=lambda ke: ke[0])
    edges = [e for _, e in keyed]
    validate_edges(old, new, edges)
    return edges


def difflib_item(old: Sequence[Para], new: Sequence[Para]) -> list[Edge]:
    """``difflib.SequenceMatcher`` over ``masked_hash`` sequences.

    ``equal`` blocks give 1-to-1 edges labelled by hash (``unchanged`` / ``rollforward``);
    a ``replace`` block pairs positionally up to its shorter side as ``modified`` and the
    rest is ``deleted`` / ``added``; ``delete`` / ``insert`` blocks are ``deleted`` /
    ``added``. No ``moved``, no split or merge.
    """
    matcher = difflib.SequenceMatcher(
        None, [p.masked_hash for p in old], [p.masked_hash for p in new], autojunk=False
    )
    pairs: list[tuple[int, int, Edge]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            pairs += [
                (i1 + d, j1 + d, _pair_edge(old[i1 + d], new[j1 + d], 1.0)) for d in range(i2 - i1)
            ]
        elif tag == "replace":
            k = min(i2 - i1, j2 - j1)
            pairs += [
                (i1 + d, j1 + d, _pair_edge(old[i1 + d], new[j1 + d], None, modified=True))
                for d in range(k)
            ]
    return _finish(old, new, pairs)


def greedy_item(
    old: Sequence[Para], new: Sequence[Para], sim_fn: SimFn, cfg: AlignConfig
) -> list[Edge]:
    """Greedy best match: every pair with ``sim >= tau`` by ``(-sim, i, j)``, one-to-one,
    with no ordering constraint (``moves.greedy_pairs``). Labels by hash, else
    ``modified``; never ``moved``."""
    pairs: list[tuple[int, int, Edge]] = []
    if old and new:
        if len(old) * len(new) > cfg.max_sim_cells:
            logger.error(
                "greedy baseline: %d x %d paragraphs exceed max_sim_cells; left unmatched",
                len(old),
                len(new),
            )
        else:
            S = sim_fn([p.masked for p in old], [p.masked for p in new])
            for i, j in greedy_pairs(S, cfg.tau):
                pairs.append((i, j, _pair_edge(old[i], new[j], float(S[i, j]))))
    return _finish(old, new, pairs)


def align_method(
    method: str,
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
    aligned_items: Sequence[str],
    sim_fn: SimFn,
    cfg: AlignConfig,
) -> FilingAlignment:
    """Run one method on one filing pair. Baselines work Item by Item (no cross-Item)."""
    if method == "full":
        return align_filing(old_by_item, new_by_item, aligned_items, sim_fn, cfg)
    if method == "no_moves":
        return align_filing(
            old_by_item, new_by_item, aligned_items, sim_fn, replace(cfg, enable_moves=False)
        )
    if method == "no_splitmerge":
        return align_filing(
            old_by_item, new_by_item, aligned_items, sim_fn, replace(cfg, enable_splitmerge=False)
        )
    if method == "stages12":
        both_off = replace(cfg, enable_moves=False, enable_splitmerge=False)
        return align_filing(old_by_item, new_by_item, aligned_items, sim_fn, both_off)
    items = sorted(aligned_items, key=item_order_key)
    if method == "difflib":
        edges = {it: difflib_item(old_by_item.get(it, []), new_by_item.get(it, [])) for it in items}
    elif method == "greedy":
        edges = {
            it: greedy_item(old_by_item.get(it, []), new_by_item.get(it, []), sim_fn, cfg)
            for it in items
        }
    else:
        raise ValueError(f"unknown method {method!r}; expected one of {', '.join(METHODS)}")
    return FilingAlignment(item_edges=edges, cross_item_edges=[])


def to_pred_edges(
    alignment: FilingAlignment,
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
) -> dict[str, list[PredEdge]]:
    """Paragraph keys to ``seq``, per aligned Item.

    A cross-Item ``moved`` edge from Item X to Item Y becomes, in X, ``moved`` with the
    old paragraph only and, in Y, ``moved`` with the new paragraph only (gold is made per
    Item, so its author saw a deletion in X and an addition in Y). Halves in Items that
    are not aligned are dropped.
    """
    old_at = {p.key: (item, p.seq) for item, paras in old_by_item.items() for p in paras}
    new_at = {p.key: (item, p.seq) for item, paras in new_by_item.items() for p in paras}
    out: dict[str, list[PredEdge]] = {}
    for item, edges in alignment.item_edges.items():
        out[item] = [
            PredEdge(
                e.label,
                tuple(old_at[k][1] for k in e.old),
                tuple(new_at[k][1] for k in e.new),
            )
            for e in edges
        ]
    for e in alignment.cross_item_edges:
        (old_key,), (new_key,) = e.old, e.new
        old_item, old_seq = old_at[old_key]
        new_item, new_seq = new_at[new_key]
        if old_item in out:
            out[old_item].append(PredEdge("moved", (old_seq,), (), cross_item=True))
        if new_item in out:
            out[new_item].append(PredEdge("moved", (), (new_seq,), cross_item=True))
    return out


def predict(
    method: str,
    old_by_item: Mapping[str, Sequence[Para]],
    new_by_item: Mapping[str, Sequence[Para]],
    aligned_items: Sequence[str],
    sim_fn: SimFn,
    cfg: AlignConfig,
) -> dict[str, list[PredEdge]]:
    """Predicted edges per aligned Item, paragraphs as ``seq``, cross-Item moves halved."""
    alignment = align_method(method, old_by_item, new_by_item, aligned_items, sim_fn, cfg)
    return to_pred_edges(alignment, old_by_item, new_by_item)
