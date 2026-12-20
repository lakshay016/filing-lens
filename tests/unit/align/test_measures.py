"""Document-level measures (brief 1.8, SPEC §6.4)."""

from __future__ import annotations

import math

import pytest

from filinglens.align import Edge, Para, change_intensity_raw, cosine_and_jaccard


def test_identical_sides() -> None:
    texts = ["Risk factors may affect us.", "Revenue grew 5%."]
    assert cosine_and_jaccard(texts, list(texts)) == (1.0, 1.0)


def test_disjoint_sides() -> None:
    assert cosine_and_jaccard(["alpha bravo"], ["charlie delta"]) == (0.0, 0.0)


def test_empty_side() -> None:
    assert cosine_and_jaccard([], ["alpha"]) == (0.0, 0.0)
    assert cosine_and_jaccard(["alpha"], ["..."]) == (0.0, 0.0)  # no tokens after norm_exact


def test_hand_computed() -> None:
    # old counts {risk: 2, market: 1}, new {risk: 1, market: 1, tax: 1}
    # cosine = (2*1 + 1*1) / (sqrt(5) * sqrt(3)); jaccard = |{risk, market}| / 3
    cosine, jaccard = cosine_and_jaccard(["Risk risk", "market."], ["risk market tax"])
    assert cosine == round(3 / math.sqrt(15), 6) == 0.774597
    assert jaccard == 0.666667


def test_order_of_texts_does_not_matter() -> None:
    a = cosine_and_jaccard(["one two", "three three"], ["two three four"])
    b = cosine_and_jaccard(["three three", "one two"], ["two three four"])
    assert a == b


def P(key: int, n_tokens: int) -> Para:
    return Para(key, "1A", key, "x", "x", "e", "m", n_tokens)


def test_change_intensity() -> None:
    new = [P(10, 10), P(11, 20), P(12, 30), P(13, 15), P(14, 25), P(15, 40), P(16, 60)]
    edges = [
        Edge("unchanged", (1,), (10,), 1.0, 0, 0, 0.0),
        Edge("modified", (2,), (11,), 0.7, 1, 1, 0.1),  # counts: 20
        Edge("added", (), (12,), None, 30, 0, 1.0),  # counts: 30
        Edge("rollforward", (3,), (13,), 1.0, 1, 1, 0.1),
        Edge("moved", (4,), (14,), 0.9, 0, 0, 0.0),
        Edge("split", (5,), (15, 16), 0.9, 2, 0, 0.1),  # counts: 100
        Edge("deleted", (6,), (), None, 0, 9, 1.0),
    ]
    assert change_intensity_raw(edges, new) == round(150 / 200, 6) == 0.75
    merged = [Edge("merged", (7, 8), (10,), 0.9, 0, 3, 0.2)]
    assert change_intensity_raw(merged, new) == 0.05


def test_change_intensity_empty_and_unknown_key() -> None:
    assert change_intensity_raw([], []) == 0.0
    with pytest.raises(ValueError, match="not in the new paragraphs"):
        change_intensity_raw([Edge("added", (), (99,), None, 1, 0, 1.0)], [P(1, 5)])
