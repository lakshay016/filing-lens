"""Input validation, pagination cursors and edge order of the MCP tools (brief R3a)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session

from filinglens.db.models import AlignmentEdge
from filinglens.edgar.universe import Universe
from filinglens.mcp import ToolInputError
from filinglens.mcp.readonly import NonLocalDatabaseError, make_readonly_engine
from filinglens.mcp.tools import (
    CompanyInfo,
    ToolContext,
    compare_sections,
    decode_cursor,
    document_order,
    encode_cursor,
    get_paragraph_history,
    get_passage,
    search_filings,
    to_json,
)

UNIVERSE = Universe(
    name="test",
    forms=("10-K",),
    fiscal_year_min=2014,
    fiscal_year_max=2025,
    store_raw=False,
    tickers=("KO",),
    ciks=(19617,),
)


class _NoDatabase:
    """Stands in for a session; any database access fails the test."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"validation should fail before the database is used ({name})")


@contextmanager
def _no_db() -> Iterator[Session]:
    yield cast(Session, _NoDatabase())


@pytest.fixture
def ctx() -> ToolContext:
    c = ToolContext(universe=UNIVERSE, sessions=_no_db)
    c._companies = {
        19617: CompanyInfo(19617, "JPMORGAN CHASE & CO", "JPM-PM"),
        21344: CompanyInfo(21344, "COCA COLA CO", "KO"),
    }
    return c


def _rejects(match: str, fn: Any, *args: Any, **kw: Any) -> None:
    with pytest.raises(ToolInputError, match=match):
        fn(*args, **kw)


def test_unknown_company(ctx: ToolContext) -> None:
    _rejects("unknown company 'ZZZZ'", compare_sections, ctx, "ZZZZ", "1A", 2022, 2023)
    _rejects("unknown company '999'", compare_sections, ctx, "999", "1A", 2022, 2023)
    _rejects("company must be", compare_sections, ctx, "", "1A", 2022, 2023)
    _rejects("unknown company", search_filings, ctx, "risk", "AAPL")


def test_item_8_is_rejected(ctx: ToolContext) -> None:
    _rejects("item must be one of 1A, 7", compare_sections, ctx, "KO", "8", 2022, 2023)
    _rejects("item must be one of 1A, 7", search_filings, ctx, "risk", "KO", item="8")


def test_year_out_of_range(ctx: ToolContext) -> None:
    _rejects(
        "old_fiscal_year must be an integer from 2014 to 2025",
        compare_sections,
        ctx,
        "KO",
        "1A",
        2013,
        2014,
    )
    _rejects("new_fiscal_year must be", compare_sections, ctx, "KO", "1A", 2025, 2026)
    _rejects("must be later", compare_sections, ctx, "KO", "1A", 2023, 2022)
    _rejects("each fiscal year", search_filings, ctx, "risk", "KO", [2030])
    _rejects(
        "fiscal_years must be a list of 1 to 12",
        search_filings,
        ctx,
        "risk",
        "KO",
        list(range(2014, 2027)),
    )
    _rejects("must be an integer", compare_sections, ctx, "KO", "1A", "2022", 2023)
    _rejects("must be an integer", compare_sections, ctx, "KO", "1A", True, 2023)


@pytest.mark.parametrize("limit", [0, 51, -1, 2.5])
def test_limit_bounds(ctx: ToolContext, limit: Any) -> None:
    _rejects(
        "limit must be an integer from 1 to 50",
        compare_sections,
        ctx,
        "KO",
        "1A",
        2022,
        2023,
        limit=limit,
    )
    _rejects(
        "limit must be an integer from 1 to 50", search_filings, ctx, "risk", "KO", limit=limit
    )


def test_query_and_labels(ctx: ToolContext) -> None:
    _rejects("non-empty", search_filings, ctx, "  ", "KO")
    _rejects("no searchable words", search_filings, ctx, "the and of", "KO")
    _rejects("longer than 500", search_filings, ctx, "risk " * 101, "KO")
    _rejects(
        "unknown label 'changed'", compare_sections, ctx, "KO", "1A", 2022, 2023, labels=["changed"]
    )


def test_ref_context_direction_and_years(ctx: ToolContext) -> None:
    _rejects("malformed ref", get_passage, ctx, "not-a-ref")
    _rejects("context must be", get_passage, ctx, "0000021344-23-000011:1:0123456789ab", 4)
    _rejects(
        "direction must be",
        get_paragraph_history,
        ctx,
        "0000021344-23-000011:1:0123456789ab",
        "sideways",
    )
    _rejects(
        "max_years must be",
        get_paragraph_history,
        ctx,
        "0000021344-23-000011:1:0123456789ab",
        "both",
        13,
    )


def test_cursor_with_altered_parameters(ctx: ToolContext) -> None:
    params = {
        "tool": "compare_sections",
        "cik": 21344,
        "item": "1A",
        "old": 2022,
        "new": 2023,
        "labels": None,
    }
    cursor = encode_cursor(20, params)
    assert decode_cursor(cursor, params) == 20
    assert decode_cursor(None, params) == 0
    _rejects("different request", decode_cursor, cursor, {**params, "item": "7"})
    _rejects("different request", compare_sections, ctx, "KO", "7", 2022, 2023, cursor=cursor)
    _rejects("malformed", decode_cursor, "!!!", params)
    _rejects("malformed", decode_cursor, encode_cursor(-5, params), params)


def test_ticker_base_resolves_when_unique(ctx: ToolContext) -> None:
    # JPM is stored as JPM-PM; "JPM" resolves because exactly one served ticker has that base.
    with pytest.raises(ToolInputError, match="different request"):
        compare_sections(ctx, "jpm", "1A", 2022, 2023, cursor=encode_cursor(1, {"x": 1}))


def test_to_json_is_canonical() -> None:
    assert (
        to_json({"b": 1, "a": [2, {"d": None, "c": "é"}]}) == '{"a":[2,{"c":"é","d":null}],"b":1}'
    )


def _edge(eid: int, label: str, old: list[int], new: list[int]) -> AlignmentEdge:
    return AlignmentEdge(id=eid, label=label, old_paragraph_ids=old, new_paragraph_ids=new)


def test_document_order_places_removals_after_their_predecessor() -> None:
    # old seqs: 1->10, 2->11, 3 deleted, 4->12; new 13 added; old 0 deleted at the start
    seq = {1: 1, 2: 2, 3: 3, 4: 4, 5: 0, 10: 1, 11: 2, 12: 4, 13: 5}
    edges = [
        _edge(6, "added", [], [13]),
        _edge(5, "deleted", [3], []),
        _edge(4, "unchanged", [4], [12]),
        _edge(3, "modified", [2], [11]),
        _edge(2, "unchanged", [1], [10]),
        _edge(1, "deleted", [5], []),
    ]
    assert [e.id for e in document_order(edges, seq)] == [1, 2, 3, 5, 4, 6]


def test_readonly_engine_refuses_a_remote_database() -> None:
    with pytest.raises(NonLocalDatabaseError):
        make_readonly_engine("postgresql+psycopg://u:p@db.example.com:5432/x")
