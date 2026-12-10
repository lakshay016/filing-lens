from __future__ import annotations

from itertools import pairwise

from filinglens.r5 import lexical
from filinglens.r5.corpus import TICKER_CIK

from .synth import corpus, passage

AAPL = TICKER_CIK["AAPL"]


def test_tokenize_normalises_drops_stopwords_and_does_not_stem() -> None:
    assert lexical.tokenize("The Supplier\u2019s  OUTAGE, in FY2022!") == [
        "supplier",
        "s",
        "outage",
        "fy2022",
    ]
    assert lexical.tokenize("suppliers supplier") == ["suppliers", "supplier"]
    assert lexical.tokenize("") == []
    assert "the" in lexical.STOPWORDS and "supplier" not in lexical.STOPWORDS


def test_scores_depend_on_whole_snapshot_not_on_the_filter() -> None:
    passages = corpus(
        {
            ("AAPL", 2021): ["rare widget outage", "common filler"],
            ("AAPL", 2022): ["common filler text"],
            ("MSFT", 2021): ["widget widget widget outage", "other"],
        }
    )
    index = lexical.Bm25Index(passages)
    target = passages[0]
    terms = lexical.tokenize("widget outage")
    whole = index.score(terms, target)
    narrow = lexical.rank(index, "widget outage", lexical.candidates(passages, AAPL, (2021,)))
    wide = lexical.rank(index, "widget outage", lexical.candidates(passages, AAPL, (2021, 2022)))
    assert narrow[0].score == whole == wide[0].score
    # an index built on the filtered pool alone would give a different (wrong) idf
    alone = lexical.Bm25Index(lexical.candidates(passages, AAPL, (2021,))).score(terms, target)
    assert alone != whole


def test_zero_score_paragraphs_are_never_candidates() -> None:
    passages = corpus({("AAPL", 2021): ["alpha beta", "gamma delta", "the of and"]})
    ranking = lexical.rank(lexical.Bm25Index(passages), "alpha", passages)
    assert [r.passage.n for r in ranking] == [1]
    assert lexical.rank(lexical.Bm25Index(passages), "zzz", passages) == []
    assert lexical.rank(lexical.Bm25Index(passages), "the of", passages) == []  # all stopwords


def test_rarer_term_and_shorter_paragraph_rank_higher() -> None:
    passages = corpus(
        {
            ("AAPL", 2021): [
                "rare common",
                "common common common",
                "common filler filler filler filler filler filler",
                "common other",
            ]
        }
    )
    ranking = lexical.rank(lexical.Bm25Index(passages), "rare common", passages)
    assert ranking[0].passage.n == 1
    assert [r.rank for r in ranking] == list(range(1, len(ranking) + 1))
    assert all(a.score >= b.score for a, b in pairwise(ranking))


def test_candidates_filter_company_and_years() -> None:
    passages = corpus(
        {
            ("AAPL", 2021): ["a"],
            ("AAPL", 2023): ["b"],
            ("MSFT", 2021): ["c"],
        }
    )
    got = lexical.candidates(passages, AAPL, (2021,))
    assert [(p.ticker, p.fiscal_year) for p in got] == [("AAPL", 2021)]
    assert passage("AAPL", 2021, 0, "x").key == (AAPL, 2021, 1)


def test_scoring_is_deterministic() -> None:
    passages = corpus({("AAPL", 2021): [f"alpha beta gamma {i}" for i in range(20)]})
    a = lexical.rank(lexical.Bm25Index(passages), "alpha gamma 7 beta", passages)
    b = lexical.rank(lexical.Bm25Index(list(passages)), "beta 7 gamma alpha alpha", passages)
    assert [(r.passage.key, r.score) for r in a] == [(r.passage.key, r.score) for r in b]
