"""Sampling of the gold pairs (task 1.9). Pure functions; no database."""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from filinglens.evalalign import sample
from filinglens.evalalign.sample import (
    Candidate,
    SampleError,
    SampleFile,
    SamplePair,
    assign_split,
    draw_pairs,
    era_of,
    heading_change_score,
    headings_of,
    terciles,
)


def cand(
    cik: int,
    year: int,
    division: str = "Manufacturing",
    tercile: str = "short",
    score: float = 0.0,
) -> Candidate:
    return Candidate(
        cik=cik,
        ticker=f"T{cik}",
        company=f"Company {cik}",
        division=division,
        old_accession=f"{cik:010d}-{year - 1 - 2000:02d}-000001",
        new_accession=f"{cik:010d}-{year - 2000:02d}-000001",
        fiscal_year=year,
        period_new=date(year, 12, 31),
        chars=1000,
        tercile=tercile,
        heading_score=score,
    )


def universe() -> list[Candidate]:
    out: list[Candidate] = []
    for cik in range(1, 13):
        division = "Manufacturing" if cik % 2 else "Services"
        tier = sample.TERCILES[cik % 3]
        for year in (2015, 2016, 2021, 2022):
            out.append(cand(cik, year, division, tier, score=(cik * year % 17) / 17))
    return out


def keys(picks: list[Candidate]) -> list[tuple[str, str]]:
    return [(c.old_accession, c.new_accession) for c in picks]


# ------------------------------------------------------------------------------ drawing


def test_draw_is_deterministic_for_a_seed() -> None:
    pool = universe()
    a = draw_pairs(pool, seed=20261115, n=24)
    b = draw_pairs(list(reversed(pool)), seed=20261115, n=24)
    assert len(a) == 24
    assert keys(a) == keys(b)  # the input order does not matter
    assert keys(a) != keys(draw_pairs(pool, seed=1, n=24))


def test_draw_takes_at_most_two_pairs_per_company() -> None:
    picks = draw_pairs(universe(), seed=7, n=40)
    assert max(Counter(c.cik for c in picks).values()) <= 2
    # 12 companies x 2 pairs each is all that can be drawn
    assert len(picks) == 24
    assert len(set(keys(picks))) == len(picks)


def test_draw_round_robins_over_strata() -> None:
    pool = [
        cand(10 * d + cik, 2016, division, "short")
        for d, division in enumerate(("Agriculture", "Mining", "Services"))
        for cik in range(1, 6)
    ]
    first_round = draw_pairs(pool, seed=3, n=3)
    assert sorted(c.division for c in first_round) == ["Agriculture", "Mining", "Services"]
    second_round = draw_pairs(pool, seed=3, n=6)
    assert Counter(c.division for c in second_round) == {
        "Agriculture": 2,
        "Mining": 2,
        "Services": 2,
    }
    assert keys(second_round)[:3] == keys(first_round)


def test_draw_skips_a_capped_company_inside_a_stratum() -> None:
    pool = [cand(1, y) for y in (2015, 2016, 2017)] + [cand(2, 2016)]
    picks = draw_pairs(pool, seed=1, n=10)
    assert Counter(c.cik for c in picks) == {1: 2, 2: 1}


def test_draw_from_nothing_is_empty() -> None:
    assert draw_pairs([], seed=1, n=5) == []


def test_era_and_terciles() -> None:
    assert era_of(date(2009, 6, 30)) == "2006-2012"
    assert era_of(date(2012, 12, 31)) == "2006-2012"
    assert era_of(date(2013, 1, 31)) == "2013-2019"
    assert era_of(date(2019, 12, 31)) == "2013-2019"
    assert era_of(date(2020, 3, 31)) == "2020-"
    tiers = terciles({f"k{i}": i * 100 for i in range(9)})
    assert Counter(tiers.values()) == {"short": 3, "medium": 3, "long": 3}
    assert tiers["k0"] == "short" and tiers["k8"] == "long"
    assert terciles({"only": 5}) == {"only": "short"}


def test_stratum_report_names_empty_strata_and_eras() -> None:
    pool = [cand(1, 2016, "Services", "short"), cand(2, 2022, "Services", "long")]
    table, empty, eras_empty = sample.stratum_report(pool, pool[:1])
    assert table["Services | 2013-2019 | short"] == (1, 1)
    assert table["Services | 2020- | long"] == (1, 0)
    assert eras_empty == ["2006-2012"]
    assert "Services | 2006-2012 | short" in empty
    assert len(empty) == 9 - 2
    assert sample.stratum_report([], []) == ({}, [], list(sample.ERAS))


def test_restructuring_candidates_skip_drawn_pairs() -> None:
    pool = [cand(i, 2016, score=i / 10) for i in range(1, 9)]
    drawn = [pool[7]]  # the highest score is already in the sample
    picks = sample.restructuring_candidates(pool, drawn, limit=3)
    assert [c.cik for c in picks] == [7, 6, 5]


# ----------------------------------------------------------------------- heading score


def test_heading_change_score_on_a_hand_made_example() -> None:
    old = ["a", "b", "c", "d"]
    assert heading_change_score(old, old) == 0.0
    assert heading_change_score(old, ["w", "x", "y", "z"]) == 1.0
    # one of four headings replaced: ratio = 2 * 3 / 8 = 0.75
    assert heading_change_score(old, ["a", "b", "c", "x"]) == pytest.approx(0.25)
    assert heading_change_score([], []) == 0.0
    assert heading_change_score(old, []) == 1.0


def test_headings_of_takes_two_outer_levels_once() -> None:
    paths = [
        [],
        ["BUSINESS RISKS", "Supply  chain", "Parts may be short."],
        ["BUSINESS RISKS", "Supply chain"],
        ["BUSINESS RISKS", "Demand"],
        ["LEGAL"],
    ]
    assert headings_of(paths) == ["business risks", "supply chain", "demand", "legal"]


# ------------------------------------------------------------------------------- split


def thirty(restructured: int) -> list[SamplePair]:
    return [
        SamplePair(
            cik=i,
            ticker=f"T{i}",
            old_accession=f"{i:010d}-21-000001",
            new_accession=f"{i:010d}-22-000001",
            fiscal_year=2022,
            stratum="s",
            restructured=i < restructured,
        )
        for i in range(30)
    ]


def test_assign_split_sizes_and_restructured_minimums() -> None:
    for restructured in (6, 8, 12):
        out = assign_split(thirty(restructured), seed=20261115)
        counts = Counter(p.split for p in out)
        assert counts == {"dev": 10, "test": 20}
        assert sum(p.restructured for p in out if p.split == "dev") >= 2
        assert sum(p.restructured for p in out if p.split == "test") >= 4
        assert [p.old_accession for p in out] == [p.old_accession for p in thirty(restructured)]


def test_assign_split_is_deterministic_and_seeded() -> None:
    a = assign_split(thirty(6), seed=5)
    assert a == assign_split(list(thirty(6)), seed=5)
    assert [p.split for p in a] != [p.split for p in assign_split(thirty(6), seed=6)]


def test_assign_split_needs_enough_restructured_pairs() -> None:
    with pytest.raises(SampleError, match="at least 6"):
        assign_split(thirty(5), seed=1)


# --------------------------------------------------------------------------- sample.toml


def test_sample_file_round_trip(tmp_path: Path) -> None:
    pair = SamplePair(
        cik=320193,
        ticker="AAPL",
        old_accession="0000320193-22-000108",
        new_accession="0000320193-23-000106",
        fiscal_year=2023,
        stratum='Manufacturing | 2020- | long "x"',
        restructured=True,
        split="dev",
        heading_change_score=0.1234,
    )
    cand_pair = SamplePair(1, "T", "0000000001-21-000001", "0000000001-22-000001", 2022, "s")
    original = SampleFile(
        seed=20261115,
        universe="t1_rag",
        created="2026-12-20",
        parser_version="6",
        pairs=(pair,),
        restructuring_candidates=(cand_pair,),
        exclude_universes=("t0_dev",),
    )
    path = tmp_path / "sample.toml"
    path.write_text(sample.dumps_sample(original), encoding="utf-8")
    assert sample.read_sample(path) == original


def test_read_sample_rejects_a_bad_split(tmp_path: Path) -> None:
    pair = SamplePair(1, "T", "a", "b", 2022, "s", split="train")
    path = tmp_path / "sample.toml"
    path.write_text(sample.dumps_sample(SampleFile(1, "u", "d", "6", (pair,))), encoding="utf-8")
    with pytest.raises(SampleError, match="split"):
        sample.read_sample(path)


def test_read_errors_carry_problems_built_from_data(tmp_path: Path) -> None:
    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("seed = [\n")
    with pytest.raises(SampleError) as info:
        sample.read_sample(bad_toml)
    assert info.value.problems == [f"{bad_toml}: invalid TOML"]

    missing = tmp_path / "missing.toml"
    missing.write_text('seed = 1\nuniverse = "u"\n\n[[pairs]]\ncik = 1\n')
    with pytest.raises(SampleError) as info:
        sample.read_sample(missing)
    assert info.value.problems[0].endswith("bad pair entry: missing field 'old_accession'")

    with pytest.raises(SampleError) as info:
        sample.read_sample(tmp_path / "absent.toml")
    assert info.value.problems == [f"{tmp_path / 'absent.toml'}: cannot be read"]
