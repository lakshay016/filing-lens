"""Edge metrics against hand-built gold (task 1.10). Every expected number is worked out
by hand in a comment next to it. Synthetic edges only; no gold file is read."""

from __future__ import annotations

import pytest

from filinglens.evalalign.gold import GoldEdge, GoldRef
from filinglens.evalalign.metrics import (
    METRICS,
    Counts,
    PredEdge,
    bootstrap_ci,
    confusion_item,
    confusion_table,
    count_item,
    label_accuracy,
    prf,
    scores,
    sum_counts,
)


def G(label: str, old: tuple[int, ...], new: tuple[int, ...]) -> GoldEdge:
    return GoldEdge(
        label,  # type: ignore[arg-type]
        tuple(GoldRef(s, f"h{s}") for s in old),
        tuple(GoldRef(s, f"h{s}") for s in new),
    )


def Pr(label: str, old: tuple[int, ...], new: tuple[int, ...], cross: bool = False) -> PredEdge:
    return PredEdge(label, old, new, cross)  # type: ignore[arg-type]


def test_perfect_prediction_is_one_everywhere() -> None:
    gold = [G("unchanged", (0,), (0,)), G("modified", (1,), (1,)), G("added", (), (2,))]
    gold += [G("deleted", (2,), ()), G("split", (3,), (3, 4)), G("rollforward", (4,), (5,))]
    pred = [Pr(g.label, tuple(r.seq for r in g.old), tuple(r.seq for r in g.new)) for g in gold]
    c = count_item(pred, gold)
    # 6 edges, 5 of them not unchanged; every key and label right
    assert c == Counts(6, 6, 6, 5, 5, 5, 6, 6)
    assert scores(c) == {m: 1.0 for m in METRICS}
    assert label_accuracy(c) == 1.0


# The brief's case: gold 3 unchanged, 1 modified, 1 added, 1 deleted. The prediction gets
# the unchanged right and breaks the modified pair 3->3 into added 3 + deleted 3.
GOLD_BRIEF = [
    G("unchanged", (0,), (0,)),
    G("unchanged", (1,), (1,)),
    G("unchanged", (2,), (2,)),
    G("modified", (3,), (3,)),
    G("added", (), (4,)),
    G("deleted", (4,), ()),
]
PRED_BRIEF = [
    Pr("unchanged", (0,), (0,)),
    Pr("unchanged", (1,), (1,)),
    Pr("unchanged", (2,), (2,)),
    Pr("added", (), (3,)),
    Pr("deleted", (3,), ()),
    Pr("added", (), (4,)),
    Pr("deleted", (4,), ()),
]
# tp = 3 unchanged + added(4) + deleted(4) = 5; n_pred = 7; n_gold = 6
# non-identical: predicted {added 3, deleted 3, added 4, deleted 4} = 4,
# gold {modified 3, added 4, deleted 4} = 3, matched {added 4, deleted 4} = 2
# labels: all 5 matched edges carry the gold label
COUNTS_BRIEF = Counts(tp=5, n_pred=7, n_gold=6, tp_ni=2, n_pred_ni=4, n_gold_ni=3,
                      label_correct=5, label_total=5)  # fmt: skip


def test_brief_case_exact_counts_and_scores() -> None:
    c = count_item(PRED_BRIEF, GOLD_BRIEF)
    assert c == COUNTS_BRIEF
    s = scores(c)
    # all edges: P = 5/7, R = 5/6, F1 = 2*5/(7+6) = 10/13
    assert s["precision"] == pytest.approx(5 / 7)
    assert s["recall"] == pytest.approx(5 / 6)
    assert s["f1"] == pytest.approx(10 / 13)
    # non-identical: P = 2/4 = 0.5, R = 2/3, F1 = 2*2/(4+3) = 4/7
    assert s["precision_ni"] == 0.5
    assert s["recall_ni"] == pytest.approx(2 / 3)
    assert s["f1_ni"] == pytest.approx(4 / 7)


def test_split_predicted_as_modified_plus_added_matches_nothing() -> None:
    gold = [G("split", (0,), (0, 1))]
    pred = [Pr("modified", (0,), (0,)), Pr("added", (), (1,))]
    # key ({0},{0,1}) vs ({0},{0}) and ({},{1}): no match
    assert count_item(pred, gold) == Counts(0, 2, 1, 0, 2, 1, 0, 0)


def test_one_to_one_gold_against_predicted_split_and_merge() -> None:
    # gold modified 0->0 + added 1; predicted split 0->(0,1): ({0},{0,1}) is not a gold key
    gold = [G("modified", (0,), (0,)), G("added", (), (1,))]
    assert count_item([Pr("split", (0,), (0, 1))], gold) == Counts(0, 1, 2, 0, 1, 2, 0, 0)
    # gold merged (5,6)->5; predicted merged with the sides in another order: the key is a
    # pair of sets, so it matches. tp 1 of 1, non-identical 1 of 1, label right.
    merged = [G("merged", (5, 6), (5,))]
    assert count_item([Pr("merged", (6, 5), (5,))], merged) == Counts(1, 1, 1, 1, 1, 1, 1, 1)
    # gold merged (5,6)->5 against modified 5->5 + deleted 6: neither key matches
    split_up = [Pr("modified", (5,), (5,)), Pr("deleted", (6,), ())]
    assert count_item(split_up, merged) == Counts(0, 2, 1, 0, 2, 1, 0, 0)


def test_label_accuracy_counts_matched_key_with_wrong_label() -> None:
    gold = [G("moved", (0,), (3,)), G("unchanged", (1,), (1,))]
    pred = [Pr("modified", (0,), (3,)), Pr("unchanged", (1,), (1,))]
    c = count_item(pred, gold)
    # both keys match: tp 2; moved/modified are both non-identical: tp_ni 1 of 1/1;
    # label right only for the unchanged edge: 1 of 2
    assert c == Counts(2, 2, 2, 1, 1, 1, 1, 2)
    assert label_accuracy(c) == 0.5
    assert confusion_item(pred, gold) == {("moved", "modified"): 1, ("unchanged", "unchanged"): 1}


def test_key_match_between_identical_and_non_identical_labels() -> None:
    # A paragraph moved without a word changed: gold (author did not tick "moved") calls it
    # unchanged, the aligner calls it moved. Same key, different label.
    gold = [G("unchanged", (0,), (1,)), G("unchanged", (1,), (0,))]
    pred = [Pr("unchanged", (1,), (0,)), Pr("moved", (0,), (1,))]
    c = count_item(pred, gold)
    # tp 2 of 2/2; predicted non-identical 1 (moved), gold non-identical 0, so tp_ni 0;
    # label right 1 of 2
    assert c == Counts(2, 2, 2, 0, 1, 0, 1, 2)
    s = scores(c)
    # P_ni = 0/1 = 0; R_ni = 0/0 -> 0.0; F1_ni needs both denominators -> 0.0
    assert (s["precision_ni"], s["recall_ni"], s["f1_ni"]) == (0.0, 0.0, 0.0)
    # the mirror case: gold moved, predicted unchanged -> n_gold_ni 1, n_pred_ni 0, tp_ni 0
    gold2 = [G("moved", (0,), (1,)), G("unchanged", (1,), (0,))]
    pred2 = [Pr("unchanged", (0,), (1,)), Pr("unchanged", (1,), (0,))]
    assert count_item(pred2, gold2) == Counts(2, 2, 2, 0, 0, 1, 1, 2)


def test_rollforward_is_a_non_identical_edge() -> None:
    gold = [G("rollforward", (0,), (0,)), G("modified", (1,), (1,))]
    pred = [Pr("rollforward", (0,), (0,)), Pr("deleted", (1,), ()), Pr("added", (), (1,))]
    # tp: rollforward only = 1; n_pred 3; n_gold 2; only `unchanged` is identical, so all
    # three predicted and both gold edges are non-identical: tp_ni 1, 3, 2
    assert count_item(pred, gold) == Counts(1, 3, 2, 1, 3, 2, 1, 1)


def test_cross_item_move_halves() -> None:
    # Brief 1.8 M5: paragraph t moved from Item 7 (old seq 11) to Item 1A (new seq 2).
    # The author labelled each Item alone: deleted in 7, added in 1A.
    gold_7 = [G("unchanged", (10,), (10,)), G("deleted", (11,), ())]
    gold_1a = [G("unchanged", (1,), (1,)), G("added", (), (2,))]
    pred_7 = [Pr("unchanged", (10,), (10,)), Pr("moved", (11,), (), cross=True)]
    pred_1a = [Pr("unchanged", (1,), (1,)), Pr("moved", (), (2,), cross=True)]
    c7, c1a = count_item(pred_7, gold_7), count_item(pred_1a, gold_1a)
    # each Item: both keys match (tp 2/2/2); the half and the gold edge are non-identical
    # (tp_ni 1/1/1); the label is right for unchanged only (1 of 2)
    assert c7 == c1a == Counts(2, 2, 2, 1, 1, 1, 1, 2)
    # the pair: sum of the Items
    assert c7 + c1a == Counts(4, 4, 4, 2, 2, 2, 2, 4)
    assert confusion_item(pred_7, gold_7)[("deleted", "moved")] == 1


def test_duplicate_boilerplate_is_scored_by_position() -> None:
    # Brief 1.7 E6: old [b, x, b] (seqs 0, 1, 2), new [b, b, x] (0, 1, 2); b is the same
    # boilerplate text on both sides. Gold: b0->b0, x1->x2, and the second b moved 2->1.
    gold = [G("unchanged", (0,), (0,)), G("unchanged", (1,), (2,)), G("moved", (2,), (1,))]
    # E6 with moves off: unchanged 0->0, added 1, unchanged 1->2, deleted 2
    pred = [Pr("unchanged", (0,), (0,)), Pr("added", (), (1,))]
    pred += [Pr("unchanged", (1,), (2,)), Pr("deleted", (2,), ())]
    # tp 2 (the two unchanged), n_pred 4, n_gold 3; non-identical pred {added, deleted} 2,
    # gold {moved} 1, matched 0; labels 2 of 2
    assert count_item(pred, gold) == Counts(2, 4, 3, 0, 2, 1, 2, 2)
    # linking the wrong copy of b is not credited even though the text is identical:
    # 0->1 and 2->0 are not gold keys; only x 1->2 matches
    wrong = [Pr("unchanged", (0,), (1,)), Pr("unchanged", (1,), (2,)), Pr("moved", (2,), (0,))]
    assert count_item(wrong, gold) == Counts(1, 3, 3, 0, 1, 1, 1, 1)


def test_empty_item_counts_zero() -> None:
    c = count_item([], [])
    assert c == Counts()
    assert scores(c) == {m: 0.0 for m in METRICS}
    assert label_accuracy(c) == 0.0
    assert c + COUNTS_BRIEF == COUNTS_BRIEF


def test_pair_with_no_non_identical_gold_edges() -> None:
    gold = [G("unchanged", (0,), (0,)), G("unchanged", (1,), (1,))]
    pred = [Pr("unchanged", (0,), (0,)), Pr("unchanged", (1,), (1,))]
    c = count_item(pred, gold)
    assert c == Counts(2, 2, 2, 0, 0, 0, 2, 2)
    s = scores(c)
    # all edges perfect; every non-identical denominator is 0, so the convention gives 0.0
    assert (s["precision"], s["recall"], s["f1"]) == (1.0, 1.0, 1.0)
    assert (s["precision_ni"], s["recall_ni"], s["f1_ni"]) == (0.0, 0.0, 0.0)
    # micro-summed with the brief case it adds nothing to the non-identical counts:
    total = sum_counts([c, COUNTS_BRIEF])
    assert total == Counts(7, 9, 8, 2, 4, 3, 7, 7)
    t = scores(total)
    assert t["f1_ni"] == pytest.approx(4 / 7)  # unchanged from the brief case
    assert t["f1"] == pytest.approx(14 / 17)  # 2*7/(9+8)


def test_prf_zero_denominators() -> None:
    assert prf(0, 0, 0) == (0.0, 0.0, 0.0)
    assert prf(0, 3, 0) == (0.0, 0.0, 0.0)  # recall and F1 undefined -> 0
    assert prf(0, 0, 4) == (0.0, 0.0, 0.0)  # precision and F1 undefined -> 0
    assert prf(0, 2, 2) == (0.0, 0.0, 0.0)
    p, r, f = prf(1, 1, 2)  # P 1/1, R 1/2, F1 2*1/(1+2) = 2/3
    assert (p, r) == (1.0, 0.5)
    assert f == pytest.approx(2 / 3)


def test_repeated_keys_are_rejected() -> None:
    with pytest.raises(ValueError, match="predicted edges repeat"):
        count_item([Pr("added", (), (1,)), Pr("added", (), (1,))], [G("added", (), (1,))])
    with pytest.raises(ValueError, match="gold edges repeat"):
        count_item([], [G("deleted", (1,), ()), G("deleted", (1,), ())])


def test_confusion_table_merges() -> None:
    a = confusion_item(PRED_BRIEF, GOLD_BRIEF)
    b = confusion_item([Pr("modified", (0,), (3,))], [G("moved", (0,), (3,))])
    assert confusion_table([a, b]) == {
        "added": {"added": 1},
        "deleted": {"deleted": 1},
        "moved": {"modified": 1},
        "unchanged": {"unchanged": 3},
    }


# ----------------------------------------------------------------------------- bootstrap


def test_bootstrap_identical_pairs_give_zero_width() -> None:
    c = Counts(tp=3, n_pred=4, n_gold=5, tp_ni=1, n_pred_ni=2, n_gold_ni=3)
    ci = bootstrap_ci([c] * 5, n_resamples=2000)
    # every resample sums to 5c, so every ratio is the point value:
    # P 3/4, R 3/5, F1 6/9; P_ni 1/2, R_ni 1/3, F1_ni 2/5
    expected = {"precision": 0.75, "recall": 0.6, "f1": 6 / 9}
    expected |= {"precision_ni": 0.5, "recall_ni": 1 / 3, "f1_ni": 0.4}
    for name, value in expected.items():
        lo, hi = ci[name]
        assert lo == hi == pytest.approx(value)


VARIED = [
    Counts(tp=10, n_pred=12, n_gold=11, tp_ni=3, n_pred_ni=5, n_gold_ni=4),
    Counts(tp=40, n_pred=44, n_gold=45, tp_ni=9, n_pred_ni=12, n_gold_ni=14),
    Counts(tp=5, n_pred=9, n_gold=8, tp_ni=1, n_pred_ni=5, n_gold_ni=4),
    Counts(tp=22, n_pred=22, n_gold=25, tp_ni=6, n_pred_ni=6, n_gold_ni=9),
    Counts(tp=17, n_pred=20, n_gold=18, tp_ni=4, n_pred_ni=7, n_gold_ni=5),
    Counts(tp=8, n_pred=8, n_gold=8, tp_ni=0, n_pred_ni=0, n_gold_ni=0),
]


def test_bootstrap_is_deterministic_for_a_seed() -> None:
    a = bootstrap_ci(VARIED, n_resamples=3000, seed=7)
    assert a == bootstrap_ci(VARIED, n_resamples=3000, seed=7)
    assert a != bootstrap_ci(VARIED, n_resamples=3000, seed=8)


def test_bootstrap_interval_contains_point_estimate() -> None:
    point = scores(sum_counts(VARIED))
    ci = bootstrap_ci(VARIED)
    for name in METRICS:
        lo, hi = ci[name]
        assert lo <= point[name] <= hi, name
        assert lo < hi, name


# Two pairs of very different sizes. Pair A (big) has Items with non-identical F1 1.0 and
# 0.8; pair B (small) has F1 0.0. All edges are non-identical, so the all-edge numbers
# equal the non-identical ones.
A_1A = Counts(tp=100, n_pred=100, n_gold=100, tp_ni=100, n_pred_ni=100, n_gold_ni=100)
A_7 = Counts(tp=80, n_pred=100, n_gold=100, tp_ni=80, n_pred_ni=100, n_gold_ni=100)
B_1A = Counts(tp=0, n_pred=5, n_gold=5, tp_ni=0, n_pred_ni=5, n_gold_ni=5)
B_7 = B_1A
PAIR_A, PAIR_B = A_1A + A_7, B_1A + B_7


def test_bootstrap_unit_is_the_pair() -> None:
    # A = 180/200/200 -> F1 360/400 = 0.9; B = 0/10/10 -> F1 0.0;
    # A+B = 180/210/210 -> F1 360/420 = 0.857.
    # Resampling two pairs: AA (prob 1/4) -> 0.9, AB/BA (1/2) -> 0.857, BB (1/4) -> 0.0.
    # Each extreme carries 25% > 2.5% of the mass, so the 95% interval is exactly
    # [0.0, 0.9]. (Resampling the four Items instead puts 13/256 > 2.5% of the mass above
    # 0.9, e.g. A_1A three times + B_1A = 300/305/305 -> 0.984, and moves the top end.)
    ci = bootstrap_ci([PAIR_A, PAIR_B])
    assert ci["f1_ni"] == (0.0, 0.9)
    assert ci["f1"] == (0.0, 0.9)
    # precision = recall here (n_pred = n_gold everywhere): AA 0.9, BB 0.0
    assert ci["precision_ni"] == (0.0, 0.9)
    assert ci["recall"] == (0.0, 0.9)


def test_bootstrap_empty_input() -> None:
    assert bootstrap_ci([]) == {m: (0.0, 0.0) for m in METRICS}
