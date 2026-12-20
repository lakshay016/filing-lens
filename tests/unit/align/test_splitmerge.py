"""Stage 4 split and merge (brief 1.8, examples S1-S8)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pytest

from filinglens.align import AlignConfig, Edge, Para, SimFn, align_item, containment
from tests.unit.align.helpers import P, stub_sim

X = "xray yankee zulu"
Y = "yellow young youth"
A = "alpha bravo charlie delta echo"  # 5 tokens
B = "foxtrot golf hotel india juliet"  # 5 tokens
AB = f"{A} {B}"  # A followed by B: joined similarity 1.0 under stub_sim
AB_AND = f"{A} and {B}"  # differs from the joined text, so the table decides
JOINED = f"{A} {B}"


def paras(*texts: str) -> list[Para]:
    return [P(k, t) for k, t in enumerate(texts)]


def unchanged(o: int, n: int) -> Edge:
    return Edge("unchanged", (o,), (n,), 1.0, 0, 0, 0.0, stage=1)


def added(n: int, n_tokens: int) -> Edge:
    return Edge("added", (), (n,), None, n_tokens, 0, 1.0)


def deleted(o: int, n_tokens: int) -> Edge:
    return Edge("deleted", (o,), (), None, 0, n_tokens, 1.0)


# containment
def test_containment() -> None:
    assert containment("a b c d", "d c b a x") == 1.0
    assert containment("a a b", "a b") == pytest.approx(2 / 3)  # multiset: one "a" missing
    assert containment("a b c d e", "a b z") == 0.4
    assert containment("", "a b") == 0.0
    assert containment("a b", "") == 0.0


# S1
def test_split() -> None:
    sim = stub_sim({(AB, A): 0.70})
    edges = align_item(paras(X, AB, Y), paras(X, A, B, Y), sim)
    assert edges == [
        unchanged(0, 0),
        Edge("split", (1,), (1, 2), 1.0, 0, 0, 0.0, stage=4),
        unchanged(2, 3),
    ]


# S2
def test_split_gain_too_small() -> None:
    sim = stub_sim({(AB_AND, A): 0.70, (AB_AND, JOINED): 0.79})
    edges = align_item(paras(X, AB_AND, Y), paras(X, A, B, Y), sim)
    assert edges == [
        unchanged(0, 0),
        Edge("modified", (1,), (1,), 0.7, 0, 6, 6 / 16, stage=2),
        added(2, 5),
        unchanged(2, 3),
    ]


# S3, and the floating-point case the micro-units exist for
@pytest.mark.parametrize(("host", "joined"), [(0.70, 0.80), (0.65, 0.75)])
def test_split_exactly_at_gain_threshold(host: float, joined: float) -> None:
    assert host + 0.10 >= joined - 1e-12  # gain is 0.10 up to float error
    sim = stub_sim({(AB_AND, A): host, (AB_AND, JOINED): joined})
    edges = align_item(paras(X, AB_AND, Y), paras(X, A, B, Y), sim)
    assert edges[1] == Edge("split", (1,), (1, 2), joined, 0, 1, round(1 / 21, 6), stage=4)
    assert len(edges) == 3


def test_float_subtraction_would_fail() -> None:
    assert 0.75 - 0.65 < 0.10  # why the comparison is in micro-units


# S4
def test_split_containment_too_low() -> None:
    old_text = f"{A} foxtrot golf"  # b's tokens: 2 of 5 present
    sim = stub_sim({(old_text, A): 0.70, (old_text, JOINED): 1.0})
    edges = align_item(paras(X, old_text, Y), paras(X, A, B, Y), sim)
    assert [e.label for e in edges] == ["unchanged", "modified", "added", "unchanged"]


def test_split_containment_exactly_at_threshold() -> None:
    old_text = f"{A} foxtrot golf hotel india"  # 4 of b's 5 tokens: containment 0.8
    sim = stub_sim({(old_text, A): 0.70, (old_text, JOINED): 1.0})
    edges = align_item(paras(X, old_text, Y), paras(X, A, B, Y), sim)
    assert [e.label for e in edges] == ["unchanged", "split", "unchanged"]


# S5
def test_split_new_paragraph_before_its_host() -> None:
    sim = stub_sim({(AB, B): 0.70})
    edges = align_item(paras(AB), paras(A, B), sim)
    assert edges == [Edge("split", (0,), (0, 1), 1.0, 0, 0, 0.0, stage=4)]


# S6
def test_merge() -> None:
    sim = stub_sim({(A, AB): 0.70})
    edges = align_item(paras(X, A, B, Y), paras(X, AB, Y), sim)
    assert edges == [
        unchanged(0, 0),
        Edge("merged", (1, 2), (1,), 1.0, 0, 0, 0.0, stage=4),
        unchanged(3, 2),
    ]


def test_merge_old_paragraph_after_its_host() -> None:
    sim = stub_sim({(B, AB): 0.70})
    edges = align_item(paras(A, B), paras(AB), sim)
    assert edges == [Edge("merged", (0, 1), (0,), 1.0, 0, 0, 0.0, stage=4)]


# S7
def test_host_used_once() -> None:
    a, b, c = "alpha bravo", "charlie delta", "echo foxtrot"
    abc = f"{a} {b} {c} golf"
    sim = stub_sim({(abc, b): 0.6, (abc, f"{a} {b}"): 0.8, (abc, f"{b} {c}"): 0.95})
    edges = align_item(paras(abc), paras(a, b, c), sim)
    # a is processed first and takes the host, although c would gain more
    assert edges == [
        Edge("split", (0,), (0, 1), 0.8, 0, 3, round(3 / 11, 6), stage=4),
        added(2, 2),
    ]


def test_split_takes_the_larger_gain_then_the_lower_neighbour() -> None:
    h1, h2 = "kilo lima mike", "kilo papa quebec"
    n1, n2 = "kilo lima mike sierra", "kilo papa quebec tango"
    f = "kilo"  # contained in both hosts' old paragraphs

    def run(gain_left: float, gain_right: float) -> list[Edge]:
        sim = stub_sim(
            {
                (h1, n1): 0.6,
                (h2, n2): 0.6,
                (h1, f"{n1} {f}"): 0.6 + gain_left,
                (h2, f"{f} {n2}"): 0.6 + gain_right,
            }
        )
        return align_item(paras(h1, h2), paras(n1, f, n2), sim)

    assert [(e.label, e.old, e.new) for e in run(0.2, 0.3)] == [
        ("modified", (0,), (0,)),
        ("split", (1,), (1, 2)),
    ]
    assert [(e.label, e.old, e.new) for e in run(0.3, 0.2)] == [
        ("split", (0,), (0, 1)),
        ("modified", (1,), (2,)),
    ]
    assert [(e.label, e.old, e.new) for e in run(0.25, 0.25)] == [  # tie: lower neighbour
        ("split", (0,), (0, 1)),
        ("modified", (1,), (2,)),
    ]


def test_split_runs_before_merge_and_consumes_the_host() -> None:
    # old [o, H], new [N, f]; DP matches H <-> N. f could split from H, o could merge
    # into N; the split runs first and the host is then gone
    o, h = "delta foxtrot", "charlie delta echo"  # o's tokens are all in n: a merge qualifies
    n, f = "charlie delta echo foxtrot", "charlie echo"
    sim = stub_sim({(h, n): 0.6, (h, f"{n} {f}"): 0.9, (f"{o} {h}", n): 0.9})
    edges = align_item(paras(o, h), paras(n, f), sim)
    assert [(e.label, e.old, e.new) for e in edges] == [
        ("split", (1,), (0, 1)),
        ("deleted", (0,), ()),
    ]


def recording(inner: SimFn, calls: list[tuple[list[str], list[str]]]) -> SimFn:
    def sim(old: Sequence[str], new: Sequence[str]) -> npt.NDArray[np.float64]:
        calls.append((list(old), list(new)))
        return inner(old, new)

    return sim


# S8: unchanged and rollforward matches are never hosts
@pytest.mark.parametrize(
    ("old_text", "new_text"),
    [(A, A), ("Revenue was $1.2 billion in 2022.", "Revenue was $1.5 billion in 2023.")],
)
def test_unchanged_and_rollforward_are_not_hosts(old_text: str, new_text: str) -> None:
    calls: list[tuple[list[str], list[str]]] = []
    edges = align_item(paras(old_text), paras(new_text, B), recording(stub_sim({}), calls))
    assert [e.label for e in edges] in (["unchanged", "added"], ["rollforward", "added"])
    assert calls == []  # no joined similarity is ever asked for


def test_duplicate_unchanged_dp_match_is_not_a_host() -> None:
    # A occurs twice in old, so it is matched by the DP (stage 2), still unchanged
    calls: list[tuple[list[str], list[str]]] = []
    sim = recording(stub_sim({}), calls)
    edges = align_item(paras(A, A), paras(A, B), sim, AlignConfig(enable_moves=False))
    assert [e.label for e in edges] == ["unchanged", "added", "deleted"]
    assert calls == [([A, A], [A, B])]  # the gap DP only; no joined similarity


# S8: moved matches are never hosts
def test_moved_is_not_a_host() -> None:
    m, m2 = "kilo lima mike november", "kilo lima mike oscar"
    q = "kilo lima"
    sim = stub_sim({(m, m2): 0.85, (m, f"{m2} {q}"): 1.0})
    edges = align_item(paras(m, X), paras(X, m2, q), sim)
    assert [(e.label, e.old, e.new) for e in edges] == [
        ("unchanged", (1,), (0,)),
        ("moved", (0,), (1,)),
        ("added", (), (2,)),
    ]


def test_splitmerge_off() -> None:
    sim = stub_sim({(AB, A): 0.70})
    cfg = AlignConfig(enable_splitmerge=False)
    edges = align_item(paras(X, AB, Y), paras(X, A, B, Y), sim, cfg)
    assert [e.label for e in edges] == ["unchanged", "modified", "added", "unchanged"]
