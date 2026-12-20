"""Edge metrics of an alignment against gold data (SPEC §6.5, task 1.10).

An edge is identified by its two sides as sets of paragraph positions (``seq``):
``EdgeKey = (frozenset old seqs, frozenset new seqs)``. A predicted edge is correct when
its key equals the key of a gold edge. The headline counts only *non-identical* edges,
that is edges whose label is not ``unchanged``.

Counts are summed over Items and pairs before precision, recall and F1 are computed
(micro-averaging). Confidence intervals come from a bootstrap over filing pairs, the
independent units; an Item is not one.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass, fields

import numpy as np
import numpy.typing as npt

from filinglens.evalalign.gold import GoldEdge, Label

EdgeKey = tuple[frozenset[int], frozenset[int]]

IDENTICAL: Label = "unchanged"  # the only label that makes an edge "identical"

DEFAULT_RESAMPLES = 10_000
DEFAULT_SEED = 20261115
DEFAULT_ALPHA = 0.05

METRICS: tuple[str, ...] = (
    "precision",
    "recall",
    "f1",
    "precision_ni",
    "recall_ni",
    "f1_ni",
)


@dataclass(frozen=True, slots=True)
class PredEdge:
    """A predicted edge of one Item, with paragraphs as ``seq`` positions.

    A cross-Item ``moved`` edge appears in each evaluated Item as the half that lies in
    that Item (``old`` or ``new`` empty), with ``cross_item = True``.
    """

    label: Label
    old: tuple[int, ...]
    new: tuple[int, ...]
    cross_item: bool = False

    @property
    def key(self) -> EdgeKey:
        return (frozenset(self.old), frozenset(self.new))


def gold_key(edge: GoldEdge) -> EdgeKey:
    return (frozenset(r.seq for r in edge.old), frozenset(r.seq for r in edge.new))


@dataclass(frozen=True, slots=True)
class Counts:
    tp: int = 0  # all edges
    n_pred: int = 0
    n_gold: int = 0
    tp_ni: int = 0  # non-identical edges
    n_pred_ni: int = 0
    n_gold_ni: int = 0
    label_correct: int = 0  # on matched edges
    label_total: int = 0

    def __add__(self, other: Counts) -> Counts:
        return Counts(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))

    def as_dict(self) -> dict[str, int]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


COUNT_FIELDS: tuple[str, ...] = tuple(f.name for f in fields(Counts))


def sum_counts(counts: Iterable[Counts]) -> Counts:
    total = Counts()
    for c in counts:
        total = total + c
    return total


def _keyed(edges: Iterable[tuple[EdgeKey, Label]], side: str) -> dict[EdgeKey, Label]:
    out: dict[EdgeKey, Label] = {}
    for key, label in edges:
        if not key[0] and not key[1]:
            raise ValueError(f"{side} edge with two empty sides")
        if key in out:
            raise ValueError(f"{side} edges repeat the key {sorted(key[0])}->{sorted(key[1])}")
        out[key] = label
    return out


def _match(
    pred: Sequence[PredEdge], gold: Sequence[GoldEdge]
) -> tuple[dict[EdgeKey, Label], dict[EdgeKey, Label]]:
    p = _keyed(((e.key, e.label) for e in pred), "predicted")
    g = _keyed(((gold_key(e), e.label) for e in gold), "gold")
    return p, g


def count_item(pred: Sequence[PredEdge], gold: Sequence[GoldEdge]) -> Counts:
    """Counts of one Item of one pair. Keys must be unique on each side."""
    p, g = _match(pred, gold)
    tp = tp_ni = label_correct = 0
    for key, label in p.items():
        gold_label = g.get(key)
        if gold_label is None:
            continue
        tp += 1
        if label == gold_label:
            label_correct += 1
        if label != IDENTICAL and gold_label != IDENTICAL:
            tp_ni += 1
    return Counts(
        tp=tp,
        n_pred=len(p),
        n_gold=len(g),
        tp_ni=tp_ni,
        n_pred_ni=sum(1 for label in p.values() if label != IDENTICAL),
        n_gold_ni=sum(1 for label in g.values() if label != IDENTICAL),
        label_correct=label_correct,
        label_total=tp,
    )


def confusion_item(pred: Sequence[PredEdge], gold: Sequence[GoldEdge]) -> Counter[tuple[str, str]]:
    """``(gold label, predicted label)`` counts over matched edges."""
    p, g = _match(pred, gold)
    return Counter((g[key], label) for key, label in p.items() if key in g)


def prf(tp: int, n_pred: int, n_gold: int) -> tuple[float, float, float]:
    """Precision, recall, F1; each is ``0.0`` when its denominator is zero."""
    precision = tp / n_pred if n_pred else 0.0
    recall = tp / n_gold if n_gold else 0.0
    # 2PR / (P + R) written on the counts, so equal ratios give bit-equal floats
    f1 = 2 * tp / (n_pred + n_gold) if n_pred and n_gold else 0.0
    return precision, recall, f1


def label_accuracy(c: Counts) -> float:
    return c.label_correct / c.label_total if c.label_total else 0.0


def scores(c: Counts) -> dict[str, float]:
    """The six numbers of ``METRICS`` from summed counts."""
    p, r, f = prf(c.tp, c.n_pred, c.n_gold)
    p_ni, r_ni, f_ni = prf(c.tp_ni, c.n_pred_ni, c.n_gold_ni)
    return {
        "precision": p,
        "recall": r,
        "f1": f,
        "precision_ni": p_ni,
        "recall_ni": r_ni,
        "f1_ni": f_ni,
    }


def _ratio(num: npt.NDArray[np.int64], den: npt.NDArray[np.int64]) -> npt.NDArray[np.float64]:
    out = np.zeros(num.shape, dtype=np.float64)
    nz = den != 0
    out[nz] = num[nz] / den[nz]
    return out


def _f1(
    tp: npt.NDArray[np.int64], n_pred: npt.NDArray[np.int64], n_gold: npt.NDArray[np.int64]
) -> npt.NDArray[np.float64]:
    out = np.zeros(tp.shape, dtype=np.float64)
    ok = (n_pred != 0) & (n_gold != 0)
    out[ok] = 2 * tp[ok] / (n_pred[ok] + n_gold[ok])
    return out


def bootstrap_ci(
    per_pair: Sequence[Counts],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, tuple[float, float]]:
    """Percentile intervals of the six micro scores, resampling **pairs** with replacement.

    Each element of ``per_pair`` is one filing pair's counts summed over its Items. Every
    resample draws ``len(per_pair)`` pairs with ``numpy.random.default_rng(seed)``, sums
    their counts and recomputes the scores.
    """
    n = len(per_pair)
    if n == 0:
        return {m: (0.0, 0.0) for m in METRICS}
    table = np.array([astuple(c) for c in per_pair], dtype=np.int64)  # (pairs, 8)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_resamples, n))
    sums = table[idx].sum(axis=1)  # (resamples, 8)
    col = {name: sums[:, k] for k, name in enumerate(COUNT_FIELDS)}
    values = {
        "precision": _ratio(col["tp"], col["n_pred"]),
        "recall": _ratio(col["tp"], col["n_gold"]),
        "f1": _f1(col["tp"], col["n_pred"], col["n_gold"]),
        "precision_ni": _ratio(col["tp_ni"], col["n_pred_ni"]),
        "recall_ni": _ratio(col["tp_ni"], col["n_gold_ni"]),
        "f1_ni": _f1(col["tp_ni"], col["n_pred_ni"], col["n_gold_ni"]),
    }
    lo_q, hi_q = 100 * alpha / 2, 100 * (1 - alpha / 2)
    out: dict[str, tuple[float, float]] = {}
    for name in METRICS:
        lo, hi = np.percentile(values[name], [lo_q, hi_q])
        out[name] = (float(lo), float(hi))
    return out


def confusion_table(
    confusions: Iterable[Mapping[tuple[str, str], int]],
) -> dict[str, dict[str, int]]:
    """Merge confusion counters into ``{gold label: {predicted label: n}}``, sorted."""
    total: Counter[tuple[str, str]] = Counter()
    for c in confusions:
        total.update(c)
    table: dict[str, dict[str, int]] = {}
    for (gold_label, pred_label), n in sorted(total.items()):
        table.setdefault(gold_label, {})[pred_label] = n
    return table
