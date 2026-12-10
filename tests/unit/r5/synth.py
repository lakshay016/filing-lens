"""Synthetic corpora for the R5 tests. Nothing here is a real filing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from filinglens.r5.corpus import CIK_TICKER, TICKER_CIK, Passage
from filinglens.r5.lexical import Ranked

COMPANY_NAME = {"AAPL": "Apple Inc.", "MSFT": "Microsoft Corp"}


def passage(ticker: str, year: int, i: int, text: str, *, seq: int | None = None) -> Passage:
    """Paragraph ``i`` (0-based) of a company's year; ``seq`` defaults to ``2 * i + 1``."""
    cik = TICKER_CIK[ticker]
    return Passage(
        cik=cik,
        ticker=CIK_TICKER[cik],
        company=COMPANY_NAME[ticker],
        accession=f"{cik:010d}-{year % 100:02d}-{100000 + year % 1000:06d}",
        fiscal_year=year,
        seq=2 * i + 1 if seq is None else seq,
        n=i + 1,
        text=text,
        is_table=False,
        exact_hash=f"{abs(hash(text)) % 10**12:040d}",
    )


def corpus(spec: Mapping[tuple[str, int], Sequence[str]]) -> list[Passage]:
    """``{(ticker, year): [paragraph texts]}`` to passages."""
    return [
        passage(ticker, year, i, text)
        for (ticker, year), texts in spec.items()
        for i, text in enumerate(texts)
    ]


def words(count: int, prefix: str = "w") -> str:
    """``count`` distinct whitespace-delimited words."""
    return " ".join(f"{prefix}{i}" for i in range(count))


def ranking_of(passages: Sequence[Passage]) -> list[Ranked]:
    """A ranking in the order given, with strictly decreasing scores."""
    return [Ranked(p, float(len(passages) - i), i + 1) for i, p in enumerate(passages)]


# ---- a small two-company world for end-to-end tests -------------------------------------


def _filler(ticker: str, year: int, tag: str, count: int) -> str:
    return " ".join(f"{ticker.lower()}{year}{tag}{i}" for i in range(count))


def world_passages() -> list[Passage]:
    """AAPL and MSFT, FY2021-2023, seven paragraphs each, with links that change over time."""
    out: list[Passage] = []
    for ticker, name in COMPANY_NAME.items():
        for year in (2021, 2022, 2023):
            tweak_supplier = " and may also raise costs" if year == 2023 else ""
            tweak_outage = " for a prolonged period" if year == 2022 else ""
            texts = [
                f"{name} describes general risks that could affect its results and condition",
                f"{name} depends on a single supplier for a key component and a component "
                f"shortage could delay shipments{tweak_supplier}",
                f"A service outage could require {name} to pay service credits to customers"
                f"{tweak_outage}",
                f"A stronger dollar could reduce {name} revenue from currency exchange rates",
                "Attacks on the supply chain may use new methods and affect the history of "
                "our systems",
                f"{_filler(ticker, year, 'a', 150)} supplier component",
                f"{_filler(ticker, year, 'b', 150)} outage credits customers",
            ]
            for i, text in enumerate(texts):
                out.append(passage(ticker, year, i, text))
    return out


WORLD_QUESTIONS = """# Synthetic questions

| ID | Company | Fiscal years | Question |
|---|---|---|---|
| q01 | AAPL | 2021 | Why could a supplier component shortage delay shipments? |
| q02 | MSFT | 2022 | What service credits could an outage cost customers? |
| q03 | AAPL | 2021, 2022 | Did the supplier component shortage risk change? |
| q04 | MSFT | 2021, 2022, 2023 | Did the outage service credits risk change across years? |
| q05 | AAPL | 2024 | Is there a fiscal year that the snapshot lacks? |
| q06 | AAPL | 2022 | zzzzqqq xxyyzz |
"""
