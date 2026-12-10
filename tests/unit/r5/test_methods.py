from __future__ import annotations

import random

import pytest

from filinglens.r5 import lexical
from filinglens.r5.corpus import TICKER_CIK, Passage
from filinglens.r5.methods import (
    BASELINE,
    HISTORY,
    LinkIndex,
    build_chain,
    run_baseline,
    run_history,
)
from filinglens.r5.packets import final_order, render_side

from .synth import corpus, passage, ranking_of, words

AAPL = TICKER_CIK["AAPL"]


def keys(result_passages: list[Passage]) -> set[tuple[int, int, int]]:
    return {p.key for p in result_passages}


# ---- budget ------------------------------------------------------------------------------


def one_year(sizes: list[int]) -> list[Passage]:
    return [passage("AAPL", 2021, i, words(s, f"p{i}x")) for i, s in enumerate(sizes)]


def test_budget_exact_fit_is_allowed() -> None:
    ps = one_year([4, 6])
    result = run_baseline(ranking_of(ps), budget=10)
    assert [p.words for p in result.passages] == [4, 6]
    assert result.words_used == 10 and result.unused == 0
    assert result.skipped == []


def test_budget_one_word_over_is_skipped_never_truncated() -> None:
    ps = one_year([4, 7])
    result = run_baseline(ranking_of(ps), budget=10)
    assert [p.words for p in result.passages] == [4]
    assert result.words_used == 4 and result.unused == 6
    assert [(s.words, s.remaining) for s in result.skipped] == [(7, 6)]
    assert result.passages[0].text == ps[0].text  # whole passage, untouched


def test_budget_skip_and_continue() -> None:
    ps = one_year([8, 5, 2])
    result = run_baseline(ranking_of(ps), budget=10)
    assert [p.words for p in result.passages] == [8, 2]
    assert result.words_used == 10
    assert [s.words for s in result.skipped] == [5]


def test_identical_text_in_two_years_is_charged_twice() -> None:
    same = words(6, "dup")
    ps = [passage("AAPL", 2021, 0, same), passage("AAPL", 2022, 0, same)]
    tight = run_baseline(ranking_of(ps), budget=10)
    assert len(tight.passages) == 1 and tight.words_used == 6
    roomy = run_baseline(ranking_of(ps), budget=12)
    assert len(roomy.passages) == 2 and roomy.words_used == 12


def test_words_are_whitespace_delimited_and_unused_budget_is_recorded() -> None:
    odd = passage("AAPL", 2021, 0, "one  two\nthree\t four ")
    assert odd.words == 4
    result = run_baseline(ranking_of([odd]), budget=800)
    trace = result.to_trace()
    assert trace["words_used"] == 4 and trace["unused_words"] == 796
    assert trace["budget_words"] == 800
    assert trace["selected"][0]["words"] == 4


def test_empty_ranking_uses_nothing() -> None:
    for result in (
        run_baseline([], budget=800),
        run_history([], LinkIndex([]), AAPL, (2021,), budget=800),
    ):
        assert result.passages == [] and result.unused == 800


# ---- fiscal-year and company exclusion --------------------------------------------------

NEEDLE = "outage compensation customers credits"


def exclusion_corpus() -> list[Passage]:
    return corpus(
        {
            ("AAPL", 2021): ["filler alpha beta", f"{NEEDLE} aapl2021"],
            ("AAPL", 2022): ["filler alpha beta", f"{NEEDLE} aapl2022"],
            ("AAPL", 2023): ["filler alpha beta", f"{NEEDLE} {NEEDLE} {NEEDLE} aapl2023"],
            ("MSFT", 2021): [f"{NEEDLE} {NEEDLE} {NEEDLE} {NEEDLE} msft2021"],
        }
    )


@pytest.mark.parametrize("years", [(2021,), (2022,), (2021, 2022), (2021, 2023)])
def test_nothing_outside_company_and_years_is_ever_selected(years: tuple[int, ...]) -> None:
    passages = exclusion_corpus()
    index = lexical.Bm25Index(passages)
    pool = lexical.candidates(passages, AAPL, years)
    ranking = lexical.rank(index, NEEDLE, pool)
    for result in (
        run_baseline(ranking),
        run_history(ranking, LinkIndex(passages), AAPL, years),
    ):
        assert result.passages, "the needle paragraphs must be found"
        assert {(p.cik, p.fiscal_year in years) for p in result.passages} == {(AAPL, True)}


def test_history_chain_does_not_follow_links_into_unrequested_year() -> None:
    same = "shared paragraph about supplier outage credits"
    passages = corpus(
        {
            ("AAPL", 2021): ["intro one", same, "closing one"],
            ("AAPL", 2022): ["intro one", same, "closing one"],
            ("AAPL", 2023): ["intro one", same, "closing one"],
        }
    )
    index = lexical.Bm25Index(passages)
    years = (2021, 2022)
    ranking = lexical.rank(
        index, "supplier outage credits", lexical.candidates(passages, AAPL, years)
    )
    result = run_history(ranking, LinkIndex(passages), AAPL, years)
    assert {p.fiscal_year for p in result.passages} == {2021, 2022}


# ---- ranking ties ------------------------------------------------------------------------


def test_ties_are_broken_by_fiscal_year_then_seq() -> None:
    text = "identical tied paragraph about widgets"
    passages = [
        passage("AAPL", 2022, 0, text),
        passage("AAPL", 2021, 3, text),
        passage("AAPL", 2021, 1, text),
    ]
    index = lexical.Bm25Index(passages)
    ranking = lexical.rank(index, "widgets", passages)  # pool deliberately out of order
    assert [(r.passage.fiscal_year, r.passage.seq) for r in ranking] == [
        (2021, 3),
        (2021, 7),
        (2022, 1),
    ]
    assert [r.rank for r in ranking] == [1, 2, 3]


# ---- history chains ----------------------------------------------------------------------


def chain_for(
    spec: dict[tuple[str, int], list[str]], seed_year: int, seed_index: int, years: tuple[int, ...]
) -> tuple[list[tuple[int, int, str]], str, str]:
    passages = corpus(spec)
    seed = next(p for p in passages if p.fiscal_year == seed_year and p.n == seed_index + 1)
    chain = build_chain(LinkIndex(passages), seed, years)
    members = [(p.fiscal_year, p.n, status) for p, status in chain.members]
    return members, chain.backward_stop, chain.forward_stop


def test_equal_links_follow_backward_and_forward() -> None:
    spec = {
        ("AAPL", 2021): ["a", "core text here", "z"],
        ("AAPL", 2022): ["a", "extra", "core text here", "z"],
        ("AAPL", 2023): ["a", "core text here", "z"],
    }
    years = (2021, 2022, 2023)
    middle = chain_for(spec, 2022, 2, years)
    assert middle == (
        [(2021, 2, "equal"), (2022, 3, "seed"), (2023, 2, "equal")],
        "start_of_requested_years",
        "end_of_requested_years",
    )
    last = chain_for(spec, 2023, 1, years)
    assert [m[:2] for m in last[0]] == [(2021, 2), (2022, 3), (2023, 2)]  # backward only
    first = chain_for(spec, 2021, 1, years)
    assert [m[:2] for m in first[0]] == [(2021, 2), (2022, 3), (2023, 2)]  # forward only


def test_replaced_one_to_one_is_a_link() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "risk of supplier delay in 2021", "outro"],
        ("AAPL", 2022): ["intro", "risk of supplier outage in 2022", "outro"],
    }
    members, _, _ = chain_for(spec, 2022, 1, (2021, 2022))
    assert members == [(2021, 2, "replaced_1to1"), (2022, 2, "seed")]


def test_ambiguous_group_stops_the_chain_with_a_diagnostic() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "old one", "old two", "outro"],
        ("AAPL", 2022): ["intro", "new one", "new two", "new three", "outro"],
        ("AAPL", 2023): ["intro", "new one", "new two", "new three", "outro"],
    }
    years = (2021, 2022, 2023)
    members, back, fwd = chain_for(spec, 2022, 1, years)
    assert [m[:2] for m in members] == [(2022, 2), (2023, 2)]  # forward equal, backward stops
    assert back == "ambiguous_group(old=2,new=3)"
    assert fwd == "end_of_requested_years"
    members, _, fwd = chain_for(spec, 2021, 1, years)
    assert members == [(2021, 2, "seed")] and fwd == "ambiguous_group(old=2,new=3)"
    pair = LinkIndex(corpus(spec)).pair(AAPL, 2021, 2022)
    assert pair.diagnostics()["ambiguous_groups"] == ["ambiguous_group(old=2,new=3)"]


def test_removed_and_added_paragraphs_break_the_chain() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "only in the old year", "outro"],
        ("AAPL", 2022): ["intro", "outro", "only in the new year"],
    }
    years = (2021, 2022)
    members, _, fwd = chain_for(spec, 2021, 1, years)
    assert members == [(2021, 2, "seed")] and fwd == "break_removed"
    members, back, _ = chain_for(spec, 2022, 2, years)
    assert members == [(2022, 3, "seed")] and back == "break_added"
    diag = LinkIndex(corpus(spec)).pair(AAPL, 2021, 2022).diagnostics()
    assert diag["break_removed"] == 1 and diag["break_added"] == 1 and diag["equal"] == 2


def test_missing_year_breaks_the_chain_and_is_not_bridged() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "identical text", "outro"],
        ("AAPL", 2023): ["intro", "identical text", "outro"],
    }
    years = (2021, 2022, 2023)
    members, _, fwd = chain_for(spec, 2021, 1, years)
    assert members == [(2021, 2, "seed")]  # 2023 is not reached across the gap
    assert fwd == "missing_year(FY2022)"
    members, back, _ = chain_for(spec, 2023, 1, years)
    assert members == [(2023, 2, "seed")] and back == "missing_year(FY2022)"
    diag = LinkIndex(corpus(spec)).pair(AAPL, 2021, 2022).diagnostics()
    assert diag["diagnostics"] == ["missing_year(FY2022)"]


def test_chain_stops_midway_and_keeps_the_linked_part() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "stable text", "outro"],
        ("AAPL", 2022): ["intro", "stable text", "outro"],
        ("AAPL", 2023): ["intro", "x1", "x2", "outro"],
    }
    members, _, fwd = chain_for(spec, 2021, 1, (2021, 2022, 2023))
    assert [m[:2] for m in members] == [(2021, 2), (2022, 2)]
    assert fwd == "ambiguous_group(old=1,new=2)"


def test_history_selects_linked_paragraph_that_the_query_does_not_match() -> None:
    spec = {
        ("AAPL", 2021): ["intro", "supplier disruption could harm results", "outro"],
        ("AAPL", 2022): ["intro", "supplier outage could harm results", "outro"],
    }
    passages = corpus(spec)
    years = (2021, 2022)
    ranking = lexical.rank(
        lexical.Bm25Index(passages), "outage", lexical.candidates(passages, AAPL, years)
    )
    assert [(r.passage.fiscal_year, r.passage.n) for r in ranking] == [(2022, 2)]
    base = run_baseline(ranking)
    hist = run_history(ranking, LinkIndex(passages), AAPL, years)
    assert [(p.fiscal_year, p.n) for p in base.passages] == [(2022, 2)]
    assert sorted((p.fiscal_year, p.n) for p in hist.passages) == [(2021, 2), (2022, 2)]
    linked = next(p for p in hist.picks if p.passage.fiscal_year == 2021)
    assert linked.via == "chain" and linked.rank is None and linked.score == 0.0
    trace = hist.to_trace()
    assert trace["chains"][0]["members"][0]["link"] == "replaced_1to1"
    assert trace["link_diagnostics"][0]["replaced_1to1"] == 1


def test_history_never_selects_a_passage_twice_and_respects_budget() -> None:
    same = words(30, "t") + " outage"
    passages = corpus({("AAPL", 2021): [same, "intro"], ("AAPL", 2022): [same, "intro"]})
    years = (2021, 2022)
    ranking = lexical.rank(
        lexical.Bm25Index(passages), "outage", lexical.candidates(passages, AAPL, years)
    )
    result = run_history(ranking, LinkIndex(passages), AAPL, years, budget=40)
    assert len(keys(result.passages)) == len(result.passages)
    assert result.words_used <= 40
    assert len(result.passages) == 1  # the second 31-word copy cannot fit
    outcomes = [m["outcome"] for c in result.to_trace()["chains"] for m in c["members"]]
    assert "skipped_too_long" in outcomes and "already_selected" in outcomes


# ---- single year and ordering ------------------------------------------------------------


@pytest.mark.parametrize("budget", [20, 57, 120, 800])
def test_single_year_question_gives_identical_packets(budget: int) -> None:
    rng = random.Random(budget)
    vocab = [f"term{i}" for i in range(12)]
    texts = [" ".join(rng.choice(vocab) for _ in range(rng.randint(3, 40))) for _ in range(40)]
    passages = corpus({("AAPL", 2022): texts})
    index = lexical.Bm25Index(passages)
    for query in ("term1 term2 term3", "term7 term8", "term0 term11 term5 term4"):
        ranking = lexical.rank(index, query, lexical.candidates(passages, AAPL, (2022,)))
        base = run_baseline(ranking, budget)
        hist = run_history(ranking, LinkIndex(passages), AAPL, (2022,), budget)
        assert keys(base.passages) == keys(hist.passages)
        assert render_side("A", base.passages) == render_side("A", hist.passages)
        assert hist.to_trace()["single_year"] is True


def test_final_order_does_not_depend_on_selection_order() -> None:
    ps = [
        passage("AAPL", 2022, 4, "d"),
        passage("AAPL", 2021, 9, "b"),
        passage("AAPL", 2021, 2, "a"),
        passage("AAPL", 2023, 0, "e"),
    ]
    expected = [(2021, 3), (2021, 10), (2022, 5), (2023, 1)]
    rng = random.Random(1)
    for _ in range(10):
        shuffled = ps[:]
        rng.shuffle(shuffled)
        assert [(p.fiscal_year, p.n) for p in final_order(shuffled)] == expected
        assert render_side("A", shuffled) == render_side("A", ps)


def test_method_names_are_constants_used_in_traces() -> None:
    assert run_baseline([]).to_trace()["method"] == BASELINE
    assert run_history([], LinkIndex([]), AAPL, (2021,)).to_trace()["method"] == HISTORY


def test_seed_too_long_for_the_budget_is_skipped_but_its_chain_is_still_offered() -> None:
    long_seed = "supplier outage " + words(48, "pad")  # 50 words, matches the query
    passages = corpus(
        {
            ("AAPL", 2021): ["intro", "supplier disruption could harm", "outro"],
            ("AAPL", 2022): ["intro", long_seed, "outro"],
        }
    )
    years = (2021, 2022)
    ranking = lexical.rank(
        lexical.Bm25Index(passages), "outage", lexical.candidates(passages, AAPL, years)
    )
    assert [(r.passage.fiscal_year, r.passage.n) for r in ranking] == [(2022, 2)]
    result = run_history(ranking, LinkIndex(passages), AAPL, years, budget=20)
    # chains are walked in year order: FY2021 takes 4 words, leaving 16 for the 50-word seed ...
    assert [(s.fiscal_year, s.n, s.words, s.remaining) for s in result.skipped] == [
        (2022, 2, 50, 16)
    ]
    # ... while its linked FY2021 paragraph (4 words) is still offered and selected
    assert [(p.fiscal_year, p.n) for p in result.passages] == [(2021, 2)]
    assert result.words_used == 4 and result.unused == 16
    members = result.to_trace()["chains"][0]["members"]
    assert [(m["fiscal_year"], m["link"], m["outcome"]) for m in members] == [
        (2021, "replaced_1to1", "selected"),
        (2022, "seed", "skipped_too_long"),
    ]
    # the baseline cannot show anything for this question under this budget
    assert run_baseline(ranking, budget=20).passages == []
