"""Smoke test of the Filing Lens MCP server over stdio, with the MCP SDK's client.

Starts the command given after ``--``, lists the tools, calls each once against the synthetic
data of ``scripts/mcp_smoke_seed.py`` and checks the answers. Exits 1 on any failure.

    # local process
    uv run python scripts/mcp_smoke.py -- uv run fl mcp serve --universe smoke
    # container (Linux; host networking reaches the host's Postgres)
    uv run python scripts/mcp_smoke.py -- docker run --rm -i --network host \\
        -e FL_DATABASE_URL=postgresql://USER:PASS@localhost:5433/DB IMAGE --universe smoke

``--mode default-universe`` instead checks a server started with its default universe
(``t1_rag``): the four tools are listed and the synthetic company is refused as unknown.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from mcp import Client, StdioServerParameters

TOOLS = ["compare_sections", "get_paragraph_history", "get_passage", "search_filings"]
TICKER = "WDGT"
CIK = 990201
CITATION_FIELDS = (
    "company",
    "cik",
    "ticker",
    "accession",
    "fiscal_year",
    "period_of_report",
    "item",
    "heading_path",
    "ref",
    "sec_url",
)
SEC_PREFIX = f"https://www.sec.gov/Archives/edgar/data/{CIK}/"
TIMEOUT_SECONDS = 180

failures: list[str] = []


def check(ok: bool, what: str, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {what}")
    if not ok:
        failures.append(what)
        if detail != "":
            print(f"      {str(detail)[:300]}")


citations_checked = 0


def check_citation(cit: dict[str, Any], where: str) -> None:
    """Quiet on success; reports the first problem of a citation as one failure."""
    global citations_checked
    problems = [f"missing {f}" for f in CITATION_FIELDS if f not in cit]
    url = str(cit.get("sec_url", ""))
    if not (url.startswith(SEC_PREFIX) and url.endswith(".htm") and "-" not in url.split("/")[-2]):
        problems.append(f"bad sec_url {url!r}")
    if str(cit.get("ref", "")).count(":") != 2:
        problems.append(f"bad ref {cit.get('ref')!r}")
    citations_checked += 1
    if problems:
        check(False, f"{where}: citation is complete", problems)


async def call_json(client: Client, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool(name, args)
    if result.is_error:
        check(False, f"{name} succeeds", result.content)
        return {}
    block = result.content[0]
    text = getattr(block, "text", None)
    try:
        data = json.loads(text) if isinstance(text, str) else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        check(False, f"{name} returns a JSON object", text)
        return {}
    check(True, f"{name} returns a JSON object")
    return data


async def expect_tool_error(client: Client, name: str, args: dict[str, Any], needle: str) -> None:
    try:
        result = await client.call_tool(name, args)
    except Exception as exc:  # a protocol-level rejection of bad input also counts
        check(needle in str(exc), f"{name} {args} is rejected", exc)
        return
    text = getattr(result.content[0], "text", "") if result.content else ""
    check(bool(result.is_error) and needle in str(text), f"{name} {args} is a tool error", text)


async def list_tools(client: Client) -> None:
    listed = await client.list_tools()
    names = sorted(tool.name for tool in listed.tools)
    check(names == TOOLS, "exactly the four tools are listed", names)
    check(
        all(t.annotations is not None and t.annotations.read_only_hint for t in listed.tools),
        "every tool is annotated read-only",
    )


async def full_run(client: Client) -> None:
    await list_tools(client)

    found = await call_json(client, "search_filings", {"query": "suppliers", "company": TICKER})
    results = found.get("results", [])
    check(len(results) >= 2, "search_filings finds the synthetic passages", len(results))
    for i, r in enumerate(results):
        check_citation(r["passage"]["citation"], f"search result {i}")
    check(bool(found.get("coverage")), "search_filings reports per-filing coverage")

    old_hit = await call_json(
        client,
        "search_filings",
        {"query": "suppliers components", "company": TICKER, "fiscal_years": [2022], "item": "1A"},
    )
    top = old_hit["results"][0]["passage"]
    ref = top["citation"]["ref"]

    got = await call_json(client, "get_passage", {"ref": ref, "context": 1})
    passage = got.get("passage", {})
    check_citation(passage.get("citation", {}), "get_passage")
    check(passage.get("text") == top["text"], "get_passage returns the searched text exactly")
    check(
        len(got.get("before", [])) == 1 and len(got.get("after", [])) == 1,
        "get_passage returns one neighbour each side",
    )

    kw = {"company": TICKER, "item": "1A", "old_fiscal_year": 2022, "new_fiscal_year": 2023}
    cmp = await call_json(client, "compare_sections", kw)
    check(cmp.get("status") == "aligned", "compare_sections: pair is aligned", cmp.get("status"))
    edges = cmp.get("edges", [])
    labels = {e["label"] for e in edges}
    check({"modified", "added", "deleted"} <= labels, "compare_sections: edge labels", labels)
    for i, e in enumerate(edges):
        for side in ("old", "new"):
            for j, p in enumerate(e[side]):
                check_citation(p["citation"], f"edge {i} {side} {j}")
    check(
        all(e["new"] == [] for e in edges if e["label"] == "deleted"),
        "compare_sections: a removal has no later passage",
    )
    one = await client.call_tool("compare_sections", kw)
    two = await client.call_tool("compare_sections", kw)
    check(
        one.content[0].text == two.content[0].text,  # type: ignore[union-attr]
        "compare_sections is byte-identical on repeat",
    )

    gap = await call_json(
        client, "compare_sections", {**kw, "old_fiscal_year": 2023, "new_fiscal_year": 2025}
    )
    check(
        gap.get("status") == "ineligible" and gap.get("edges") == [],
        "a missing fiscal year is reported as ineligible, with no edges",
        gap.get("status"),
    )

    hist = await call_json(
        client, "get_paragraph_history", {"ref": ref, "direction": "forward", "max_years": 3}
    )
    fwd = hist.get("forward") or {}
    steps = fwd.get("steps", [])
    check(len(steps) == 1, "get_paragraph_history: one forward step", len(steps))
    if steps:
        edge = steps[0]["edges"][0]
        check(edge["label"] == "modified", "history edge is modified", edge["label"])
        check_citation(edge["new"][0]["citation"], "history counterpart")
    check(
        (fwd.get("stopped") or {}).get("reason") == "missing_filing_year",
        "history stops at the missing fiscal year with a reason",
        fwd.get("stopped"),
    )

    await expect_tool_error(
        client, "compare_sections", {**kw, "company": "NOPE"}, "unknown company"
    )
    await expect_tool_error(client, "compare_sections", {**kw, "item": "8"}, "")
    await expect_tool_error(client, "get_passage", {"ref": "not-a-ref"}, "")
    await expect_tool_error(
        client, "search_filings", {"query": "suppliers", "company": TICKER, "limit": 51}, ""
    )


async def default_universe_run(client: Client) -> None:
    await list_tools(client)
    await expect_tool_error(
        client,
        "search_filings",
        {"query": "suppliers", "company": TICKER},
        "not in universe t1_rag",
    )


async def run(command: list[str], mode: str) -> None:
    params = StdioServerParameters(command=command[0], args=command[1:], env=dict(os.environ))
    body: Callable[[Client], Awaitable[None]] = full_run if mode == "full" else default_universe_run
    async with Client(params) as client:
        await body(client)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mode", choices=["full", "default-universe"], default="full")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND [ARGS...]")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        command = ["uv", "run", "fl", "mcp", "serve", "--universe", "smoke"]
    print(f"smoke: {' '.join(command[:2])} ... mode={args.mode}")
    try:
        asyncio.run(asyncio.wait_for(run(command, args.mode), TIMEOUT_SECONDS))
    except Exception as exc:
        check(False, "the server session completes", f"{type(exc).__name__}: {exc}")
    print(f"{citations_checked} citations checked")
    print(f"{len(failures)} failure(s)" if failures else "all checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
