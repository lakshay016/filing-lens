"""Property tests for the aligner (briefs 1.7 and 1.8, SPEC §6.6).

Every 1.7 property runs twice: with Stages 1-2 only (the ablation baseline) and with all
stages on (the default).
"""

from __future__ import annotations

import dataclasses
import itertools
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from filinglens.align import (
    AlignConfig,
    Edge,
    FilingAlignment,
    Para,
    SimFn,
    TfidfModel,
    align_filing,
    align_item,
    find_anchors,
    validate_edges,
    validate_filing,
)

# 30 words; the numeric ones make rollforwards possible
VOCAB = [
    "risk",
    "market",
    "company",
    "revenue",
    "supply",
    "chain",
    "customer",
    "product",
    "loss",
    "growth",
    "debt",
    "interest",
    "rate",
    "tax",
    "law",
    "climate",
    "cyber",
    "attack",
    "the",
    "of",
    "and",
    "may",
    "could",
    "adverse",
    "material",
    "2022",
    "2023",
    "$1.2",
    "15%",
    "billion",
]

words = st.lists(st.sampled_from(VOCAB), min_size=3, max_size=12)
texts = words.map(" ".join)


@st.composite
def item_pairs(draw: st.DrawFn) -> tuple[list[Para], list[Para]]:
    base = draw(st.lists(texts, min_size=0, max_size=25))
    cur = list(base)
    n_ops = draw(st.integers(0, 8))
    for _ in range(n_ops):
        op = draw(st.sampled_from(["delete", "insert", "replace", "duplicate", "split", "merge"]))
        if op == "insert":
            cur.insert(draw(st.integers(0, len(cur))), draw(texts))
            continue
        if not cur:
            continue
        k = draw(st.integers(0, len(cur) - 1))
        if op == "delete":
            del cur[k]
        elif op == "duplicate":
            cur.insert(draw(st.integers(0, len(cur))), cur[k])
        elif op == "split":  # one paragraph becomes two adjacent ones (brief 1.8)
            toks = cur[k].split()
            if len(toks) >= 2:
                cut = draw(st.integers(1, len(toks) - 1))
                cur[k : k + 1] = [" ".join(toks[:cut]), " ".join(toks[cut:])]
        elif op == "merge":  # two adjacent paragraphs become one
            if k + 1 < len(cur):
                cur[k : k + 2] = [cur[k] + " " + cur[k + 1]]
        else:
            toks = cur[k].split()
            for _ in range(draw(st.integers(1, 2))):
                toks[draw(st.integers(0, len(toks) - 1))] = draw(st.sampled_from(VOCAB))
            cur[k] = " ".join(toks)
    old = [Para.from_text(k, "1A", k, t) for k, t in enumerate(base)]
    # new keys differ from old keys so a mix-up between sides cannot pass by accident
    new = [Para.from_text(1000 + k, "1A", k, t) for k, t in enumerate(cur)]
    return old, new


def tfidf_sim(old: list[Para], new: list[Para]) -> SimFn:
    return TfidfModel.fit([p.masked for p in old + new], min_df=1).sim_matrix


def one_to_one_pairs(
    old: list[Para], new: list[Para], edges: list[Edge], *, include_moved: bool = True
) -> list[tuple[int, int]]:
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    return sorted(
        (old_pos[e.old[0]], new_pos[e.new[0]])
        for e in edges
        if len(e.old) == 1 and len(e.new) == 1 and (include_moved or e.label != "moved")
    )


PROPS = settings(max_examples=200, deadline=None)

S12 = AlignConfig(enable_moves=False, enable_splitmerge=False)
ALL = AlignConfig()
assert ALL.enable_moves and ALL.enable_splitmerge
CONFIGS = pytest.mark.parametrize("cfg", [S12, ALL], ids=["stages12", "all"])


@CONFIGS
@PROPS
@given(item_pairs())
def test_partition(cfg: AlignConfig, pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    edges = align_item(old, new, tfidf_sim(old, new), cfg)
    validate_edges(old, new, edges)


@CONFIGS
@PROPS
@given(item_pairs())
def test_self_alignment_is_all_unchanged(
    cfg: AlignConfig, pair: tuple[list[Para], list[Para]]
) -> None:
    old, _ = pair
    edges = align_item(old, old, tfidf_sim(old, old), cfg)
    assert len(edges) == len(old)
    assert all(e.label == "unchanged" for e in edges)
    assert [e.old for e in edges] == [e.new for e in edges]


@CONFIGS
@PROPS
@given(item_pairs())
def test_order_preserved(cfg: AlignConfig, pair: tuple[list[Para], list[Para]]) -> None:
    """1-to-1 edges keep document order; with moves on, every edge but ``moved`` does.

    Split and merged edges take part through their first paragraph on each side.
    """
    old, new = pair
    edges = align_item(old, new, tfidf_sim(old, new), cfg)
    if not cfg.enable_moves:
        assert not any(e.label == "moved" for e in edges)
    pairs = one_to_one_pairs(old, new, edges, include_moved=False)
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    pairs += [(old_pos[e.old[0]], new_pos[e.new[0]]) for e in edges if e.label in SPLITMERGE]
    pairs.sort()
    assert all(b[0] > a[0] and b[1] > a[1] for a, b in itertools.pairwise(pairs))


SPLITMERGE = ("split", "merged")


@CONFIGS
@PROPS
@given(item_pairs())
def test_deterministic(cfg: AlignConfig, pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    first = align_item(old, new, tfidf_sim(old, new), cfg)
    second = align_item(old, new, tfidf_sim(old, new), cfg)
    assert first == second
    dump1 = json.dumps([dataclasses.asdict(e) for e in first])
    dump2 = json.dumps([dataclasses.asdict(e) for e in second])
    assert dump1 == dump2


@CONFIGS
@PROPS
@given(item_pairs())
def test_modified_above_threshold(cfg: AlignConfig, pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    for e in align_item(old, new, tfidf_sim(old, new), cfg):
        if e.label == "modified":
            assert e.sim is not None
            assert e.sim > cfg.tau
        if e.label == "moved":
            assert e.sim is not None
            assert e.sim >= cfg.move_threshold


@CONFIGS
@PROPS
@given(item_pairs())
def test_no_change_no_loss(cfg: AlignConfig, pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    edges = align_item(old, new, tfidf_sim(old, new), cfg)
    anchors, _ = find_anchors([p.masked_hash for p in old], [p.masked_hash for p in new])
    exact_anchors = sum(1 for i, j in anchors if old[i].exact_hash == new[j].exact_hash)
    assert sum(1 for e in edges if e.label == "unchanged") >= exact_anchors


# --- brief 1.8 additions ---------------------------------------------------------------


@PROPS
@given(item_pairs())
def test_split_sides_are_adjacent(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    for e in align_item(old, new, tfidf_sim(old, new), ALL):
        if e.label == "split":
            first, second = (new_pos[k] for k in e.new)
            assert second == first + 1
        if e.label == "merged":
            first, second = (old_pos[k] for k in e.old)
            assert second == first + 1


@PROPS
@given(item_pairs())
def test_splitmerge_never_changes_moves(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    sim = tfidf_sim(old, new)
    on = align_item(old, new, sim, ALL)
    off = align_item(old, new, sim, dataclasses.replace(ALL, enable_splitmerge=False))
    assert [e for e in on if e.label == "moved"] == [e for e in off if e.label == "moved"]


ITEMS = ("1A", "7", "8")


@st.composite
def filing_pairs(
    draw: st.DrawFn,
) -> tuple[dict[str, list[Para]], dict[str, list[Para]], list[str]]:
    """Three Items; paragraphs relocated between Items; some Items one-sided or not aligned."""
    old_texts: dict[str, list[str]] = {}
    new_texts: dict[str, list[str]] = {}
    for item in ITEMS:
        old, new = draw(item_pairs())
        old_texts[item] = [p.text for p in old]
        new_texts[item] = [p.text for p in new]
    for _ in range(draw(st.integers(0, 4))):  # relocate a paragraph to another Item
        src, dst = draw(st.permutations(ITEMS))[:2]
        if new_texts[src]:
            k = draw(st.integers(0, len(new_texts[src]) - 1))
            text = new_texts[src].pop(k)
            new_texts[dst].insert(draw(st.integers(0, len(new_texts[dst]))), text)
    for item in ITEMS:  # an Item may exist on one side only
        if draw(st.booleans()) and draw(st.booleans()):
            side = draw(st.sampled_from([old_texts, new_texts]))
            side[item] = []
    aligned = [item for item in ITEMS if draw(st.booleans())]

    def build(texts: dict[str, list[str]], base: int) -> dict[str, list[Para]]:
        out: dict[str, list[Para]] = {}
        seq = 0
        for item in ITEMS:
            if not texts[item]:
                continue
            out[item] = []
            for t in texts[item]:
                out[item].append(Para.from_text(base + seq, item, seq, t))
                seq += 1
        return out

    return build(old_texts, 0), build(new_texts, 10_000), aligned


def filing_sim(old: dict[str, list[Para]], new: dict[str, list[Para]]) -> SimFn:
    texts = [p.masked for paras in (*old.values(), *new.values()) for p in paras]
    return TfidfModel.fit(texts, min_df=1).sim_matrix


def all_edges(result: FilingAlignment) -> list[Edge]:
    return [e for edges in result.item_edges.values() for e in edges] + result.cross_item_edges


FilingCase = tuple[dict[str, list[Para]], dict[str, list[Para]], list[str]]


@PROPS
@given(filing_pairs())
def test_filing_no_key_in_two_edges(case: FilingCase) -> None:
    old, new, aligned = case
    result = align_filing(old, new, aligned, filing_sim(old, new))
    validate_filing(old, new, aligned, result)
    edges = all_edges(result)
    old_keys = [k for e in edges for k in e.old]
    new_keys = [k for e in edges for k in e.new]
    assert len(old_keys) == len(set(old_keys))
    assert len(new_keys) == len(set(new_keys))
    # every paragraph of an aligned Item is covered; other Items only by cross-Item moves
    for by_item, keys in ((old, old_keys), (new, new_keys)):
        for item, paras in by_item.items():
            covered = sum(1 for p in paras if p.key in set(keys))
            if item in aligned:
                assert covered == len(paras)
    cross_keys = {k for e in result.cross_item_edges for k in (*e.old, *e.new)}
    for e in all_edges(result):
        if not e.cross_item:
            assert not (set(e.old) | set(e.new)) & cross_keys
    assert list(result.item_edges) == [item for item in ITEMS if item in aligned]


@PROPS
@given(filing_pairs())
def test_filing_deterministic_and_moves_off_has_no_cross_item(case: FilingCase) -> None:
    old, new, aligned = case
    sim = filing_sim(old, new)
    first = align_filing(old, new, aligned, sim)
    second = align_filing(old, new, aligned, sim)
    assert json.dumps(dataclasses.asdict(first)) == json.dumps(dataclasses.asdict(second))
    assert all(e.cross_item and e.label == "moved" for e in first.cross_item_edges)
    off = align_filing(old, new, aligned, sim, S12)
    assert off.cross_item_edges == []
    for item in off.item_edges:
        assert off.item_edges[item] == align_item(old.get(item, []), new.get(item, []), sim, S12)
