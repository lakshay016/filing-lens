"""Property tests for the aligner (brief 1.7, SPEC §6.6)."""

from __future__ import annotations

import dataclasses
import itertools
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from filinglens.align import (
    AlignConfig,
    Edge,
    Para,
    SimFn,
    TfidfModel,
    align_item,
    find_anchors,
    validate_edges,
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
        op = draw(st.sampled_from(["delete", "insert", "replace", "duplicate"]))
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


def one_to_one_pairs(old: list[Para], new: list[Para], edges: list[Edge]) -> list[tuple[int, int]]:
    old_pos = {p.key: i for i, p in enumerate(old)}
    new_pos = {p.key: j for j, p in enumerate(new)}
    return sorted(
        (old_pos[e.old[0]], new_pos[e.new[0]]) for e in edges if len(e.old) == 1 and len(e.new) == 1
    )


PROPS = settings(max_examples=200, deadline=None)


@PROPS
@given(item_pairs())
def test_partition(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    edges = align_item(old, new, tfidf_sim(old, new))
    validate_edges(old, new, edges)


@PROPS
@given(item_pairs())
def test_self_alignment_is_all_unchanged(pair: tuple[list[Para], list[Para]]) -> None:
    old, _ = pair
    edges = align_item(old, old, tfidf_sim(old, old))
    assert len(edges) == len(old)
    assert all(e.label == "unchanged" for e in edges)
    assert [e.old for e in edges] == [e.new for e in edges]


@PROPS
@given(item_pairs())
def test_order_preserved(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    pairs = one_to_one_pairs(old, new, align_item(old, new, tfidf_sim(old, new)))
    assert all(b[1] > a[1] for a, b in itertools.pairwise(pairs))


@PROPS
@given(item_pairs())
def test_deterministic(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    first = align_item(old, new, tfidf_sim(old, new))
    second = align_item(old, new, tfidf_sim(old, new))
    assert first == second
    dump1 = json.dumps([dataclasses.asdict(e) for e in first])
    dump2 = json.dumps([dataclasses.asdict(e) for e in second])
    assert dump1 == dump2


@PROPS
@given(item_pairs())
def test_modified_above_threshold(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    cfg = AlignConfig()
    for e in align_item(old, new, tfidf_sim(old, new), cfg):
        if e.label == "modified":
            assert e.sim is not None
            assert e.sim > cfg.tau


@PROPS
@given(item_pairs())
def test_no_change_no_loss(pair: tuple[list[Para], list[Para]]) -> None:
    old, new = pair
    edges = align_item(old, new, tfidf_sim(old, new))
    anchors, _ = find_anchors([p.masked_hash for p in old], [p.masked_hash for p in new])
    exact_anchors = sum(1 for i, j in anchors if old[i].exact_hash == new[j].exact_hash)
    assert sum(1 for e in edges if e.label == "unchanged") >= exact_anchors
