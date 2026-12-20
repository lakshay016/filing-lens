"""History walk over hand-built stored edges (brief R3a, ``get_paragraph_history``)."""

from __future__ import annotations

from filinglens.mcp.history import Direction, PairState, StoredEdge, walk

# Paragraph ids encode the year: 2xx = FY2020, 3xx = FY2021, ...
# FY2020 p200 --unchanged--> FY2021 p300 --modified--> FY2022 p400
#   --split--> FY2023 p500 + p501 ; p500 --deleted--> FY2024, p501 --unchanged--> p601
# FY2023 p502 was added (no earlier counterpart).
ITEMS = {pid: "1A" for pid in (200, 300, 400, 500, 501, 502, 601, 700)}


def E(
    eid: int, label: str, old: tuple[int, ...], new: tuple[int, ...], sim: float | None = 1.0
) -> StoredEdge:
    return StoredEdge(eid, label, old, new, sim, False)


PAIRS = {
    2020: PairState(
        2020,
        2021,
        "aligned",
        edges=(E(1, "unchanged", (200,), (300,)), E(2, "deleted", (201,), ())),
    ),
    2021: PairState(2021, 2022, "aligned", edges=(E(3, "modified", (300,), (400,), 0.8),)),
    2022: PairState(
        2022,
        2023,
        "aligned",
        edges=(E(4, "split", (400,), (500, 501), 0.9), E(5, "added", (), (502,), None)),
    ),
    2023: PairState(
        2023,
        2024,
        "aligned",
        edges=(
            E(6, "deleted", (500,), (), None),
            E(7, "unchanged", (501,), (601,)),
            E(8, "deleted", (502,), (), None),
        ),
    ),
}


def lookup_from(pairs: dict[int, PairState]):  # type: ignore[no-untyped-def]
    def lookup(fy: int, d: Direction) -> PairState | None:
        return pairs.get(fy if d == "forward" else fy - 1)

    return lookup


def item_of(pid: int) -> str:
    return ITEMS.get(pid, "1A")


def test_forward_unchanged_modified_split_then_deleted() -> None:
    w = walk([200], 2020, "forward", 12, lookup_from(PAIRS), item_of)
    assert [(s.pair.old_fiscal_year, [e.label for e in s.edges]) for s in w.steps] == [
        (2020, ["unchanged"]),
        (2021, ["modified"]),
        (2022, ["split"]),
        (2023, ["deleted", "unchanged"]),  # both counterparts of the split are followed
    ]
    assert w.steps[2].edges[0].new_ids == (500, 501)
    assert w.stop_reason == "no_later_filing"


def test_chain_ends_at_deleted() -> None:
    pairs = dict(PAIRS)
    pairs[2023] = PairState(
        2023, 2024, "aligned", edges=(E(6, "deleted", (500,), ()), E(7, "deleted", (501,), ()))
    )
    w = walk([400], 2022, "forward", 12, lookup_from(pairs), item_of)
    assert [s.pair.old_fiscal_year for s in w.steps] == [2022, 2023]
    assert (
        w.stop_reason == "deleted" and w.stop_detail == "the passage has no counterpart in FY2024"
    )


def test_backward_merges_counterparts_and_stops_at_added() -> None:
    w = walk([601], 2024, "backward", 12, lookup_from(PAIRS), item_of)
    assert [(s.pair.old_fiscal_year, [e.label for e in s.edges]) for s in w.steps] == [
        (2023, ["unchanged"]),
        (2022, ["split"]),
        (2021, ["modified"]),
        (2020, ["unchanged"]),
    ]
    assert w.stop_reason == "no_earlier_filing"
    added = walk([502], 2023, "backward", 12, lookup_from(PAIRS), item_of)
    assert added.stop_reason == "added" and [e.label for e in added.steps[0].edges] == ["added"]


def test_chain_broken_by_an_ineligible_pair() -> None:
    pairs = dict(PAIRS)
    pairs[2021] = PairState(2021, 2022, "ineligible", "period_gap")
    w = walk([200], 2020, "forward", 12, lookup_from(pairs), item_of)
    assert len(w.steps) == 1
    assert w.stop_reason == "pair_ineligible" and w.stop_detail == "period_gap"
    assert w.stop_pair is pairs[2021]
    # going backward from FY2022 stops at the same pair without a step
    back = walk([400], 2022, "backward", 12, lookup_from(pairs), item_of)
    assert back.steps == () and back.stop_reason == "pair_ineligible"


def test_missing_year_unaligned_pair_and_item_gap() -> None:
    pairs = dict(PAIRS)
    pairs[2021] = PairState(2021, 2023, "missing_year", "no served filing for FY2022")
    assert (
        walk([300], 2021, "forward", 12, lookup_from(pairs), item_of).stop_reason
        == "missing_filing_year"
    )
    pairs[2021] = PairState(2021, 2022, "not_aligned")
    assert (
        walk([300], 2021, "forward", 12, lookup_from(pairs), item_of).stop_reason
        == "pair_not_aligned"
    )
    pairs[2021] = PairState(2021, 2022, "aligned", edges=(), item_reasons={"1A": "item_short_new"})
    w = walk([300], 2021, "forward", 12, lookup_from(pairs), item_of)
    assert w.stop_reason == "item_not_aligned" and w.stop_detail == "Item 1A: item_short_new"


def test_max_years() -> None:
    w = walk([200], 2020, "forward", 2, lookup_from(PAIRS), item_of)
    assert len(w.steps) == 2 and w.stop_reason == "max_years"
