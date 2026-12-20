"""MCP tools against synthetic filings and alignments stored by ``align.store`` (brief R3a).

Parity compares the tools' output with the stored ``alignment_edge`` and ``paragraph``
rows read here with plain SQL, not with a second call of the same tool.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import sqlalchemy as sa
from mcp import Client
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from filinglens.align import TfidfModel
from filinglens.align.store import align_pair, company_pairs
from filinglens.db.models import AlignmentEdge, AlignmentPair, Company, Filing, Paragraph
from filinglens.edgar.universe import Universe
from filinglens.mcp import ToolInputError
from filinglens.mcp.readonly import ReadOnlySessions, make_readonly_engine
from filinglens.mcp.server import build_server
from filinglens.mcp.tools import (
    MAX_PASSAGE_CHARS,
    ToolContext,
    compare_sections,
    get_paragraph_history,
    get_passage,
    search_filings,
    to_json,
)
from filinglens.parse.normalize import count_tokens, exact_hash, masked_hash, norm_masked

pytestmark = pytest.mark.db

CIK = 990201
TICKER = "WDGT"

R1 = "Demand for our widgets may fall if the economy weakens in our principal markets."
R2 = "We depend on a small number of suppliers for critical widget components and parts."
R2B = "We depend on a small number of suppliers for many critical widget components and parts."
R3 = "Our legacy gadget line faces obsolescence as customers migrate to newer platforms."
R4 = "New tariffs on imported steel could raise our manufacturing costs materially."
SPLIT_A = "Changes in privacy law could require costly changes to how we collect customer data."
SPLIT_B = "Regulators in several countries have opened inquiries into data retention practices."
RELOCATED = "Cyber attacks on our systems could disrupt operations and harm our reputation."
MDNA = "Net sales were $1.2 billion in 2022 compared with $1.1 billion in 2021."
MDNA_NEW = "Net sales were $1.5 billion in 2023 compared with $1.2 billion in 2022."
LONG = (
    "The company operates distribution centres in many regions and evaluates demand "
    "carefully before committing capital to new facilities or equipment. "
) * 32
BUSINESS = "We design and sell widgets to customers around the world."

OK_NOTES = {"1": {"status": "ok"}, "1A": {"status": "ok"}, "7": {"status": "ok"}}

FY2021 = [("1", BUSINESS), ("1A", R1), ("1A", R2), ("7", MDNA)]
FY2022 = [
    ("front", "Annual report on form 10-K."),
    ("1", BUSINESS),
    ("1A", R1),
    ("1A", R2),
    ("1A", R3),
    ("1A", f"{SPLIT_A} {SPLIT_B}"),
    ("7", MDNA),
    ("7", RELOCATED),
    ("7", LONG),
]
FY2023 = [
    ("front", "Annual report on form 10-K."),
    ("1", BUSINESS),
    ("1A", R1),
    ("1A", R2B),
    ("1A", SPLIT_A),
    ("1A", SPLIT_B),
    ("1A", R4),
    ("1A", RELOCATED),
    ("7", MDNA_NEW),
    ("7", LONG),
]
FY2025 = [("1", BUSINESS), ("1A", R1), ("1A", R2B), ("7", MDNA_NEW)]


def _add_filing(session: Session, fy: int, paras: list[tuple[str, str]], **kw: Any) -> Filing:
    filing = Filing(
        cik=CIK,
        accession=f"0000990201-{(fy + 1) % 100:02d}-000001",
        form="10-K",
        period_of_report=dt.date(fy, 12, 31),
        fiscal_year=fy,
        filed_date=dt.date(fy + 1, 2, 20),
        accepted_at=dt.datetime(fy + 1, 2, 20, 16, 0, tzinfo=dt.UTC),
        primary_document=f"wdgt-{fy}1231.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes={"status_reasons": [], "items": OK_NOTES, "combined": {}},
        parser_version="6",
    )
    for key, value in kw.items():
        setattr(filing, key, value)
    session.add(filing)
    session.flush()
    for seq, (item, text) in enumerate(paras):
        session.add(
            Paragraph(
                filing_id=filing.id,
                item=item,
                seq=seq,
                heading_path=["Risk Factors" if item == "1A" else f"Item {item}"],
                text=text,
                is_table=False,
                n_tokens=count_tokens(text),
                exact_hash=exact_hash(text),
                masked_hash=masked_hash(text),
            )
        )
    session.flush()
    return filing


@pytest.fixture
def corpus(db_session: Session) -> dict[int, Filing]:
    db_session.add(Company(cik=CIK, name="Widget Corp", ticker=TICKER))
    db_session.flush()
    filings = {
        2021: _add_filing(db_session, 2021, FY2021, parse_status="failed"),
        2022: _add_filing(db_session, 2022, FY2022),
        2023: _add_filing(db_session, 2023, FY2023),
        2025: _add_filing(db_session, 2025, FY2025),  # FY2024 is missing
    }
    texts = [t for paras in (FY2021, FY2022, FY2023, FY2025) for _, t in paras]
    model = TfidfModel.fit([norm_masked(t) for t in texts], min_df=1)
    for plan in company_pairs(db_session, CIK):
        align_pair(db_session, plan, model)
    db_session.flush()
    return filings


@pytest.fixture
def ctx(db_session: Session) -> ToolContext:
    @contextmanager
    def shared() -> Iterator[Session]:
        yield db_session

    universe = Universe("test", ("10-K",), 2014, 2025, False, (TICKER,), ())
    return ToolContext(universe=universe, sessions=shared)


# --------------------------------------------------------------------------- stored rows


def stored_item_edges(
    session: Session, old: Filing, new: Filing, item: str
) -> list[tuple[str, float | None, bool, list[str], list[str], list[str], list[str]]]:
    """(label, sim, cross_item, old texts, new texts, old accessions, new accessions) of
    the stored edges of ``item`` plus cross-Item edges touching it, read with plain SQL."""
    pair_rows = session.execute(
        sa.select(AlignmentPair.id, AlignmentPair.item).where(
            AlignmentPair.old_filing_id == old.id, AlignmentPair.new_filing_id == new.id
        )
    ).all()
    item_ids = [r.id for r in pair_rows if r.item == item]
    doc_ids = [r.id for r in pair_rows if r.item is None]
    edges = session.scalars(
        sa.select(AlignmentEdge).where(AlignmentEdge.pair_id.in_(item_ids + doc_ids))
    ).all()
    para_rows = session.execute(
        sa.select(Paragraph.id, Paragraph.item, Paragraph.text, Filing.accession)
        .join(Filing, Filing.id == Paragraph.filing_id)
        .where(Paragraph.filing_id.in_([old.id, new.id]))
    ).all()
    paras = {r.id: r for r in para_rows}
    out = []
    for e in edges:
        ids = [*e.old_paragraph_ids, *e.new_paragraph_ids]
        if e.pair_id in doc_ids and not any(paras[k].item == item for k in ids):
            continue
        out.append(
            (
                e.label,
                e.sim,
                bool(e.cross_item),
                [paras[k].text for k in e.old_paragraph_ids],
                [paras[k].text for k in e.new_paragraph_ids],
                [paras[k].accession for k in e.old_paragraph_ids],
                [paras[k].accession for k in e.new_paragraph_ids],
            )
        )
    return sorted(out, key=repr)


def all_pages(ctx: ToolContext, **kw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    first = compare_sections(ctx, **kw)
    edges, page = list(first["edges"]), first
    while page["next_cursor"]:
        page = compare_sections(ctx, **kw, cursor=page["next_cursor"])
        edges += page["edges"]
    return first, edges


def tool_rows(edges: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    rows = []
    for e in edges:
        rows.append(
            (
                e["label"],
                e["sim"],
                e["cross_item"],
                [p["text"] for p in e["old"]],
                [p["text"] for p in e["new"]],
                [p["citation"]["accession"] for p in e["old"]],
                [p["citation"]["accession"] for p in e["new"]],
            )
        )
    return rows


# --------------------------------------------------------------------------- tests


def test_compare_sections_parity_with_stored_rows(
    db_session: Session, corpus: dict[int, Filing], ctx: ToolContext
) -> None:
    old, new = corpus[2022], corpus[2023]
    first, edges = all_pages(
        ctx, company=TICKER, item="1A", old_fiscal_year=2022, new_fiscal_year=2023, limit=2
    )
    assert first["status"] == "aligned"
    assert first["pair"]["eligible"] and first["pair"]["item_eligible"]
    assert first["n_edges"] == len(edges) == first["n_selected"]

    stored = stored_item_edges(db_session, old, new, "1A")
    # no passage of Item 1A here is longer than the cut, so texts compare exactly
    assert sorted(tool_rows(edges), key=repr) == stored
    labels = {e["label"] for e in edges}
    assert {"unchanged", "modified", "added", "deleted"} <= labels
    assert any(e["cross_item"] and e["label"] == "moved" for e in edges)
    assert first["counts"] == {
        label: sum(1 for e in edges if e["label"] == label) for label in first["counts"]
    }

    # removals keep the earlier filing's citation and have no later side
    for e in edges:
        if e["label"] == "deleted":
            assert e["new"] == []
            assert [p["citation"]["accession"] for p in e["old"]] == [old.accession]
            assert e["old"][0]["citation"]["fiscal_year"] == 2022
        if e["label"] == "added":
            assert e["old"] == []
            assert e["new"][0]["citation"]["accession"] == new.accession


def test_every_ref_resolves_to_identical_text(
    db_session: Session, corpus: dict[int, Filing], ctx: ToolContext
) -> None:
    for item in ("1A", "7"):
        _, edges = all_pages(
            ctx, company=TICKER, item=item, old_fiscal_year=2022, new_fiscal_year=2023
        )
        for e in edges:
            for p in (*e["old"], *e["new"]):
                cit = p["citation"]
                got = get_passage(ctx, cit["ref"])["passage"]
                accession, seq, _ = cit["ref"].split(":")
                stored = db_session.execute(
                    sa.select(Paragraph.text)
                    .join(Filing, Filing.id == Paragraph.filing_id)
                    .where(Filing.accession == accession, Paragraph.seq == int(seq))
                ).scalar_one()
                assert got["text"] == stored
                assert got["citation"] == cit
                assert p["text"] == stored[:MAX_PASSAGE_CHARS]
                assert cit["sec_url"] == (
                    f"https://www.sec.gov/Archives/edgar/data/{CIK}/"
                    f"{accession.replace('-', '')}/wdgt-{cit['fiscal_year']}1231.htm"
                )


def test_long_passages_are_cut_in_lists_and_whole_in_get_passage(
    corpus: dict[int, Filing], ctx: ToolContext
) -> None:
    _, edges = all_pages(ctx, company=TICKER, item="7", old_fiscal_year=2022, new_fiscal_year=2023)
    long = [p for e in edges for p in e["old"] if p["length"] == len(LONG)]
    assert long and long[0]["truncated"] and len(long[0]["text"]) == MAX_PASSAGE_CHARS
    whole = get_passage(ctx, long[0]["citation"]["ref"])["passage"]
    assert whole["truncated"] is False and whole["text"] == LONG


def test_determinism(corpus: dict[int, Filing], ctx: ToolContext) -> None:
    kw = {"company": TICKER, "item": "1A", "old_fiscal_year": 2022, "new_fiscal_year": 2023}
    assert to_json(compare_sections(ctx, **kw)) == to_json(compare_sections(ctx, **kw))
    a = to_json(search_filings(ctx, "suppliers widget components", TICKER))
    assert a == to_json(search_filings(ctx, "suppliers widget components", TICKER))


def test_ineligible_pair_and_missing_year_are_reported(
    corpus: dict[int, Filing], ctx: ToolContext
) -> None:
    ineligible = compare_sections(ctx, TICKER, "1A", 2021, 2022)
    assert ineligible["status"] == "ineligible" and ineligible["edges"] == []
    assert ineligible["pair"]["exclusion_reason"] == "parse_failed_old"
    assert ineligible["coverage"][0]["items"] == {"1A": "missing"}

    gap = compare_sections(ctx, TICKER, "1A", 2023, 2025)
    assert gap["status"] == "ineligible" and gap["edges"] == []
    assert gap["pair"]["exclusion_reason"] == "period_gap"
    assert gap["missing_fiscal_years"] == [2024]

    missing = compare_sections(ctx, TICKER, "1A", 2023, 2024)
    assert missing["status"] == "missing_filing" and missing["edges"] == []
    assert missing["coverage"][1]["status"] == "missing_filing"

    with pytest.raises(ToolInputError, match="not consecutive"):
        compare_sections(ctx, TICKER, "1A", 2022, 2025)


def test_search_and_coverage(corpus: dict[int, Filing], ctx: ToolContext) -> None:
    out = search_filings(ctx, "suppliers components", TICKER, [2022, 2023, 2024], item="1A")
    assert out["total_hits"] >= 2
    top = out["results"][0]["passage"]
    assert top["citation"]["item"] == "1A" and "suppliers" in top["text"]
    cov = {c["fiscal_year"]: c for c in out["coverage"]}
    assert cov[2024]["status"] == "missing_filing" and cov[2022]["items"] == {"1A": "ok"}
    page = search_filings(ctx, "suppliers components", TICKER, [2022, 2023, 2024], "1A", 1)
    assert page["next_cursor"] is not None
    nxt = search_filings(
        ctx, "suppliers components", TICKER, [2022, 2023, 2024], "1A", 1, page["next_cursor"]
    )
    assert nxt["results"][0]["rank"] == 2
    with pytest.raises(ToolInputError, match="different request"):
        search_filings(ctx, "suppliers", TICKER, [2022, 2023, 2024], "1A", 1, page["next_cursor"])


def test_stale_ref_is_rejected_not_remapped(
    db_session: Session, corpus: dict[int, Filing], ctx: ToolContext
) -> None:
    out = search_filings(ctx, "suppliers components", TICKER, [2023], item="1A")
    ref = out["results"][0]["passage"]["citation"]["ref"]
    seq = ref.split(":")[1]
    db_session.execute(
        sa.update(Paragraph)
        .where(Paragraph.filing_id == corpus[2023].id, Paragraph.seq == int(seq))
        .values(text="Re-parsed text.", exact_hash=exact_hash("Re-parsed text."))
    )
    with pytest.raises(ToolInputError, match=r"stale.*PARSER_VERSION"):
        get_passage(ctx, ref)
    with pytest.raises(ToolInputError, match="not a served filing"):
        get_passage(ctx, f"0000000001-23-000001:{seq}:0123456789ab")


def test_history_follows_stored_edges(corpus: dict[int, Filing], ctx: ToolContext) -> None:
    out = search_filings(ctx, "suppliers components", TICKER, [2022], item="1A")
    ref = out["results"][0]["passage"]["citation"]["ref"]
    h = get_paragraph_history(ctx, ref)
    fwd, back = h["forward"], h["backward"]
    assert [(s["old_fiscal_year"], s["new_fiscal_year"]) for s in fwd["steps"]] == [(2022, 2023)]
    edge = fwd["steps"][0]["edges"][0]
    assert edge["label"] == "modified" and edge["new"][0]["text"] == R2B
    assert fwd["stopped"]["reason"] == "missing_filing_year"
    assert fwd["stopped"]["detail"] == "no served filing for FY2024"
    assert back["steps"] == [] and back["stopped"]["reason"] == "pair_ineligible"
    assert back["stopped"]["pair"]["exclusion_reason"] == "parse_failed_old"

    deleted = search_filings(ctx, "legacy gadget obsolescence", TICKER, [2022], item="1A")
    h2 = get_paragraph_history(ctx, deleted["results"][0]["passage"]["citation"]["ref"], "forward")
    assert h2["backward"] is None
    assert h2["forward"]["stopped"]["reason"] == "deleted"
    assert h2["forward"]["steps"][0]["edges"][0]["old"][0]["citation"]["fiscal_year"] == 2022


def test_readonly_engine_refuses_writes(db_engine: Engine) -> None:
    engine = make_readonly_engine(db_engine.url.render_as_string(hide_password=False))
    sessions = ReadOnlySessions(engine)
    try:
        with engine.connect() as conn:
            assert conn.execute(sa.text("SHOW transaction_read_only")).scalar() == "on"
            with pytest.raises(DBAPIError, match="read-only transaction"):
                conn.execute(sa.text("INSERT INTO company (cik, name) VALUES (990299, 'x')"))
        with sessions.session() as session:
            session.add(Company(cik=990299, name="x"))
            with pytest.raises(DBAPIError, match="read-only transaction"):
                session.flush()
    finally:
        sessions.dispose()


async def test_server_smoke_in_process(corpus: dict[int, Filing], ctx: ToolContext) -> None:
    server = build_server(ctx)
    async with Client(server) as client:
        listed = await client.list_tools()
        names = sorted(tool.name for tool in listed.tools)
        assert names == [
            "compare_sections",
            "get_paragraph_history",
            "get_passage",
            "search_filings",
        ]
        assert all(tool.annotations and tool.annotations.read_only_hint for tool in listed.tools)

        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            result = await client.call_tool(name, args)
            assert not result.is_error, result.content
            return json.loads(result.content[0].text)  # type: ignore[union-attr]

        found = await call("search_filings", {"query": "suppliers", "company": TICKER})
        ref = found["results"][0]["passage"]["citation"]["ref"]
        assert (await call("get_passage", {"ref": ref, "context": 1}))["passage"]["citation"][
            "ref"
        ] == ref
        cmp = await call(
            "compare_sections",
            {"company": TICKER, "item": "1A", "old_fiscal_year": 2022, "new_fiscal_year": 2023},
        )
        assert cmp["status"] == "aligned"
        hist = await call("get_paragraph_history", {"ref": ref, "direction": "both"})
        assert hist["passage"]["citation"]["ref"] == ref

        bad = await client.call_tool(
            "compare_sections",
            {"company": "NOPE", "item": "1A", "old_fiscal_year": 2022, "new_fiscal_year": 2023},
        )
        assert bad.is_error and "unknown company" in bad.content[0].text  # type: ignore[union-attr]
