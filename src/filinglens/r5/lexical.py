"""Shared lexical scorer: tokeniser, stopwords, BM25 over the whole snapshot, ranking.

Both retrieval methods use exactly this ranking (R5 design: "Lexical scorer").
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from filinglens.compare.diff import compare_key
from filinglens.r5.corpus import Passage

K1 = 1.2
B = 0.75

# Fixed English stopword list. Changing it changes every score; do not edit after a real run.
STOPWORDS: frozenset[str] = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    ]
)

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """``compare_key`` normalisation, ``[a-z0-9]+`` tokens, stopwords dropped, no stemming."""
    return [t for t in _TOKEN.findall(compare_key(text)) if t not in STOPWORDS]


@dataclass(frozen=True, slots=True)
class Ranked:
    passage: Passage
    score: float
    rank: int  # 1-based


class Bm25Index:
    """BM25 statistics over every paragraph of the snapshot (all companies and years).

    Document frequencies and average length never depend on the candidate filter, so a
    paragraph's score is the same whatever question asks for it. Each distinct query term
    counts once; idf is ``ln(1 + (N - df + 0.5) / (df + 0.5))``, which is never negative.
    """

    def __init__(self, passages: Sequence[Passage]) -> None:
        self._tf: dict[tuple[int, int, int], Counter[str]] = {}
        self._len: dict[tuple[int, int, int], int] = {}
        df: Counter[str] = Counter()
        total = 0
        for p in passages:
            tokens = tokenize(p.text)
            tf = Counter(tokens)
            self._tf[p.key] = tf
            self._len[p.key] = len(tokens)
            total += len(tokens)
            df.update(tf.keys())
        self.n_docs = len(passages)
        self.avg_len = total / self.n_docs if self.n_docs else 0.0
        self._idf = {
            term: math.log(1 + (self.n_docs - n + 0.5) / (n + 0.5)) for term, n in df.items()
        }

    def score(self, query_terms: Iterable[str], passage: Passage) -> float:
        tf = self._tf[passage.key]
        length = self._len[passage.key]
        norm = K1 * (1 - B + B * length / self.avg_len) if self.avg_len else K1
        total = 0.0
        for term in sorted(set(query_terms)):  # fixed order: deterministic float sums
            f = tf.get(term, 0)
            if f:
                total += self._idf[term] * f * (K1 + 1) / (f + norm)
        return total


def candidates(passages: Iterable[Passage], cik: int, years: Iterable[int]) -> list[Passage]:
    """Paragraphs of company ``cik`` in the requested fiscal years; nothing else."""
    wanted = set(years)
    return [p for p in passages if p.cik == cik and p.fiscal_year in wanted]


def rank(index: Bm25Index, query: str, pool: Iterable[Passage]) -> list[Ranked]:
    """Positive-score candidates, best first; ties broken by ``(fiscal_year, seq)``."""
    terms = tokenize(query)
    scored = [(index.score(terms, p), p) for p in pool]
    positive = [(s, p) for s, p in scored if s > 0.0]
    positive.sort(key=lambda sp: (-sp[0], sp[1].fiscal_year, sp[1].seq))
    return [Ranked(p, s, i) for i, (s, p) in enumerate(positive, start=1)]
