"""MCP wiring for the four read-only tools (official ``mcp`` Python SDK, brief R3a).

Each tool returns the canonical JSON of the plain function in ``tools.py``. Invalid
input becomes a tool error with the validator's message. The server makes no model
call and opens no network connection except the transport it is started with.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from filinglens.mcp import ToolInputError
from filinglens.mcp import tools as t
from filinglens.mcp.tools import ToolContext

logger = logging.getLogger(__name__)

SERVER_NAME = "filing-lens"

INSTRUCTIONS = """\
Filing Lens serves exact passages of original SEC 10-K filings (Items 1A and 7) and the
stored paragraph alignment between consecutive annual reports. It does no interpretation.
Every passage carries a citation (company, CIK, accession, fiscal year, Item, heading
path, stable ref, SEC URL). Coverage gaps (missing years, missing or short Items,
ineligible or unaligned pairs) are reported explicitly and are never absences of change.
Use search_filings to find passages, get_passage to read one exactly, compare_sections
for what changed between two consecutive years, get_paragraph_history to follow one
passage across years."""

_READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

Company = Annotated[str, Field(description="Ticker (e.g. 'KO') or CIK of a served company.")]
Item = Annotated[Literal["1A", "7"], Field(description="10-K Item: '1A' risk factors, '7' MD&A.")]
FiscalYear = Annotated[int, Field(description="Fiscal year of the annual report.")]
Limit = Annotated[int, Field(ge=1, le=t.MAX_LIMIT, description="Results per page (1-50).")]
Cursor = Annotated[
    str | None, Field(description="next_cursor of the previous page, with the same parameters.")
]
Ref = Annotated[str, Field(description="Stable passage ref 'accession:seq:hash12'.")]


def _call(name: str, fn: Callable[[], dict[str, Any]]) -> str:
    try:
        return t.to_json(fn())
    except ToolInputError as exc:
        raise ToolError(str(exc)) from None
    except Exception:
        logger.exception("tool %s failed", name)
        raise ToolError(f"{name} failed with an internal error; see the server log") from None


def build_server(ctx: ToolContext) -> MCPServer:
    """An MCP server exposing the four tools over ``ctx``."""
    server = MCPServer(name=SERVER_NAME, instructions=INSTRUCTIONS)

    @server.tool(annotations=_READ_ONLY, structured_output=False)
    def search_filings(
        query: Annotated[str, Field(description="Words to search for (BM25, no stemming).")],
        company: Company,
        fiscal_years: Annotated[
            list[int] | None,
            Field(description="Up to 12 fiscal years; default all served years."),
        ] = None,
        item: Annotated[
            Literal["1A", "7"] | None, Field(description="Only this Item; default both.")
        ] = None,
        limit: Limit = t.DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> str:
        """Ranked passages of one company's Items 1A and 7 matching the query, with
        citations, BM25 scores and per-filing coverage."""
        return _call(
            "search_filings",
            lambda: t.search_filings(ctx, query, company, fiscal_years, item, limit, cursor),
        )

    @server.tool(annotations=_READ_ONLY, structured_output=False)
    def get_passage(
        ref: Ref,
        context: Annotated[
            int, Field(ge=0, le=t.MAX_CONTEXT, description="Neighbouring paragraphs each side.")
        ] = 0,
    ) -> str:
        """The exact stored text and citation of a passage, plus neighbours in the same
        Item. A ref whose text changed after a re-parse is rejected, never remapped."""
        return _call("get_passage", lambda: t.get_passage(ctx, ref, context))

    @server.tool(annotations=_READ_ONLY, structured_output=False)
    def compare_sections(
        company: Company,
        item: Item,
        old_fiscal_year: FiscalYear,
        new_fiscal_year: FiscalYear,
        labels: Annotated[
            list[str] | None,
            Field(description="Only these edge labels, e.g. ['modified', 'added']."),
        ] = None,
        limit: Limit = t.DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> str:
        """Stored alignment edges of one Item between two consecutive annual reports, in
        document order: label, similarity, earlier and later passages with citations,
        counts by label, versions, eligibility and coverage."""
        return _call(
            "compare_sections",
            lambda: t.compare_sections(
                ctx, company, item, old_fiscal_year, new_fiscal_year, labels, limit, cursor
            ),
        )

    @server.tool(annotations=_READ_ONLY, structured_output=False)
    def get_paragraph_history(
        ref: Ref,
        direction: Annotated[
            Literal["backward", "forward", "both"], Field(description="Which way to follow.")
        ] = "both",
        max_years: Annotated[
            int, Field(ge=1, le=t.MAX_YEARS, description="Pairs to follow each way (1-12).")
        ] = t.MAX_YEARS,
    ) -> str:
        """Year-by-year stored edges containing a passage. Splits and merges list every
        counterpart; the chain stops with a stated reason."""
        return _call(
            "get_paragraph_history",
            lambda: t.get_paragraph_history(ctx, ref, direction, max_years),
        )

    return server
