"""Pair planning and alignment storage against the local test database (brief 1.8)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.align import TfidfModel
from filinglens.align.store import (
    PairPlan,
    align_pair,
    align_universe,
    company_pairs,
    load_paragraphs,
)
from filinglens.db.models import AlignmentEdge, AlignmentPair, Company, Filing, Paragraph
from filinglens.parse.normalize import count_tokens, exact_hash, masked_hash, norm_masked
from filinglens.versions import ALIGNER_VERSION

pytestmark = pytest.mark.db

CIK = 990001

FRONT = "Annual report pursuant to section 13 of the exchange act."
BUSINESS = "We design and sell widgets to customers around the world."
BUSINESS_2 = "Our widget segment grew because demand for gadgets increased sharply."
RISK_1 = "Demand for our widgets may fall if the economy weakens in our markets."
RISK_2 = "We depend on a small number of suppliers for critical widget components."
RISK_2B = "We depend on a small number of suppliers for many critical widget components."
RELOCATED = "Cyber attacks on our systems could disrupt operations and harm our reputation."
MDNA = "Net sales were $1.2 billion in 2022 compared with $1.1 billion in 2021."
MDNA_NEW = "Net sales were $1.5 billion in 2023 compared with $1.2 billion in 2022."
SECURITY = "We maintain a program to assess and manage material cybersecurity risks."
PROPERTY = "Our headquarters are located in a leased building in Springfield."
CONTROLS = "Management concluded that disclosure controls were effective."


def ok(n_chars: int = 5000) -> dict[str, Any]:
    return {"status": "ok", "chars": n_chars}


def short() -> dict[str, Any]:
    return {"status": "short", "chars": 100}


def notes(items: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"status_reasons": [], "items": items, "combined": {}}


def add_company(session: Session) -> None:
    if session.get(Company, CIK) is None:
        session.add(Company(cik=CIK, name="Widget Corp"))
        session.flush()


def add_filing(
    session: Session,
    accession: str,
    fy: int,
    paras: list[tuple[str, str]],
    item_notes: dict[str, dict[str, Any]],
    **kw: Any,
) -> Filing:
    add_company(session)
    filing = Filing(
        cik=CIK,
        accession=accession,
        form="10-K",
        period_of_report=dt.date(fy, 12, 31),
        fiscal_year=fy,
        filed_date=dt.date(fy + 1, 2, 20),
        accepted_at=dt.datetime(fy + 1, 2, 20, 16, 0, tzinfo=dt.UTC),
        primary_document="doc.htm",
        fetch_status="ok",
        parse_status="ok",
        parse_notes=notes(item_notes),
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
                heading_path=[f"Item {item}"],
                text=text,
                is_table=False,
                n_tokens=count_tokens(text),
                exact_hash=exact_hash(text),
                masked_hash=masked_hash(text),
            )
        )
    session.flush()
    return filing


# Item status table (brief 1.8, "Item rows"):
#   1  ok / ok          aligned
#   1A ok / ok          aligned; receives RELOCATED from Item 7
#   1B short / ok       item_short_old
#   1C missing / ok     item_missing_old   (a one-sided Item: no edges)
#   2  ok / missing     item_missing_new
#   3  ok / ok          aligned, no paragraphs (combined into another heading)
#   7  ok / short       item_short_new
#   9A missing/missing  no row
OLD_PARAS = [
    ("front", FRONT),
    ("1", BUSINESS),
    ("1A", RISK_1),
    ("1A", RISK_2),
    ("1B", "None."),
    ("2", PROPERTY),
    ("7", MDNA),
    ("7", RELOCATED),
]
NEW_PARAS = [
    ("front", FRONT),
    ("1", BUSINESS),
    ("1", BUSINESS_2),
    ("1A", RISK_1),
    ("1A", RISK_2B),
    ("1A", RELOCATED),
    ("1B", "None."),
    ("1C", SECURITY),
    ("7", MDNA_NEW),
]
OLD_NOTES = {"1": ok(), "1A": ok(), "1B": short(), "2": ok(), "3": ok(), "7": ok()}
NEW_NOTES = {"1": ok(), "1A": ok(), "1B": ok(), "1C": ok(), "3": ok(), "7": short()}


@pytest.fixture
def pair(db_session: Session) -> tuple[Filing, Filing]:
    old = add_filing(db_session, "0000990001-23-000001", 2022, OLD_PARAS, OLD_NOTES)
    new = add_filing(db_session, "0000990001-24-000001", 2023, NEW_PARAS, NEW_NOTES)
    return old, new


@pytest.fixture
def model() -> TfidfModel:
    texts = [text for _, text in OLD_PARAS + NEW_PARAS]
    return TfidfModel.fit([norm_masked(t) for t in texts], min_df=1)


def plan_of(old: Filing, new: Filing) -> PairPlan:
    return PairPlan(CIK, old.id, new.id, old.accession, new.accession, 2022, 2023)


def pair_rows(session: Session, old: Filing, new: Filing) -> list[AlignmentPair]:
    return list(
        session.scalars(
            sa.select(AlignmentPair)
            .where(AlignmentPair.old_filing_id == old.id, AlignmentPair.new_filing_id == new.id)
            .order_by(AlignmentPair.id)
        )
    )


def edges_of(session: Session, pair_id: int) -> list[AlignmentEdge]:
    return list(
        session.scalars(
            sa.select(AlignmentEdge)
            .where(AlignmentEdge.pair_id == pair_id)
            .order_by(AlignmentEdge.id)
        )
    )


def test_align_pair_rows(
    db_session: Session, pair: tuple[Filing, Filing], model: TfidfModel
) -> None:
    old, new = pair
    summary = align_pair(db_session, plan_of(old, new), model)
    assert summary.eligible and summary.n_cross_item == 1

    rows = pair_rows(db_session, old, new)
    doc = rows[0]
    assert doc.item is None and doc.eligible and doc.exclusion_reason is None
    assert doc.aligner_version == ALIGNER_VERSION == "2"
    assert doc.idf_version == model.version
    assert doc.sim_cosine is not None and 0.0 < doc.sim_cosine < 1.0
    assert doc.sim_jaccard is not None and 0.0 < doc.sim_jaccard < 1.0
    assert doc.change_intensity_raw is not None and doc.change_intensity is None

    assert [(r.item, r.eligible, r.exclusion_reason) for r in rows[1:]] == [
        ("1", True, None),
        ("1A", True, None),
        ("1B", False, "item_short_old"),
        ("1C", False, "item_missing_old"),
        ("2", False, "item_missing_new"),
        ("3", True, None),
        ("7", False, "item_short_new"),
    ]
    by_item = {r.item: r for r in rows[1:]}
    for r in rows:
        assert r.aligner_version == ALIGNER_VERSION and r.idf_version == model.version
    for item in ("1B", "1C", "2", "7"):
        assert edges_of(db_session, by_item[item].id) == []  # no edges for excluded Items
        assert by_item[item].sim_cosine is None
    assert edges_of(db_session, by_item["3"].id) == []
    assert by_item["1"].sim_cosine is not None

    old_ids = {p.text: p.key for p in load_paragraphs(db_session, old.id)}
    new_ids = {p.text: p.key for p in load_paragraphs(db_session, new.id)}

    def shape(e: AlignmentEdge) -> tuple[str, list[int], list[int], bool]:
        return (e.label, e.old_paragraph_ids, e.new_paragraph_ids, e.cross_item)

    # the cross-Item move from Item 7 (short in the new filing) into Item 1A sits on the
    # document row
    assert [shape(e) for e in edges_of(db_session, doc.id)] == [
        ("moved", [old_ids[RELOCATED]], [new_ids[RELOCATED]], True)
    ]
    assert [shape(e) for e in edges_of(db_session, by_item["1"].id)] == [
        ("unchanged", [old_ids[BUSINESS]], [new_ids[BUSINESS]], False),
        ("added", [], [new_ids[BUSINESS_2]], False),
    ]
    edges_1a = edges_of(db_session, by_item["1A"].id)
    assert [shape(e) for e in edges_1a] == [
        ("unchanged", [old_ids[RISK_1]], [new_ids[RISK_1]], False),
        ("modified", [old_ids[RISK_2]], [new_ids[RISK_2B]], False),
    ]
    assert edges_1a[1].sim is not None and edges_1a[1].n_ins == 1
    # Item 1A: 3 new paragraphs; only the modified one counts as changed text
    n_new = [count_tokens(t) for t in (RISK_1, RISK_2B, RELOCATED)]
    assert by_item["1A"].change_intensity_raw == round(n_new[1] / sum(n_new), 6)

    # every stored id is a real paragraph of the right filing
    all_edges = [e for r in rows for e in edges_of(db_session, r.id)]
    for e in all_edges:
        assert set(e.old_paragraph_ids) <= set(old_ids.values())
        assert set(e.new_paragraph_ids) <= set(new_ids.values())
    assert summary.edge_counts == {"added": 1, "modified": 1, "moved": 1, "unchanged": 2}


def test_rerun_skips_then_force_replaces(
    db_session: Session, pair: tuple[Filing, Filing], model: TfidfModel
) -> None:
    old, new = pair
    first = align_universe(db_session, [CIK], model)
    assert [s.skipped for s in first] == [False]
    ids_first = [r.id for r in pair_rows(db_session, old, new)]
    n_edges = db_session.scalar(sa.select(sa.func.count()).select_from(AlignmentEdge))

    second = align_universe(db_session, [CIK], model)
    assert [(s.skipped, s.eligible) for s in second] == [(True, True)]
    assert [r.id for r in pair_rows(db_session, old, new)] == ids_first

    third = align_universe(db_session, [CIK], model, force=True)
    assert [s.skipped for s in third] == [False]
    ids_third = [r.id for r in pair_rows(db_session, old, new)]
    assert len(ids_third) == len(ids_first) == 8
    assert not set(ids_first) & set(ids_third)  # replaced, not kept
    assert db_session.scalar(sa.select(sa.func.count()).select_from(AlignmentEdge)) == n_edges


def test_new_idf_version_is_not_skipped(
    db_session: Session, pair: tuple[Filing, Filing], model: TfidfModel
) -> None:
    align_universe(db_session, [CIK], model)
    other = TfidfModel.fit([norm_masked(FRONT)], min_df=1)
    assert other.version != model.version
    assert [s.skipped for s in align_universe(db_session, [CIK], other)] == [False]


@pytest.mark.parametrize(
    ("old_kw", "new_kw", "reason"),
    [
        ({"fetch_status": "failed"}, {}, "not_fetched"),
        ({}, {"fetch_status": "pending"}, "not_fetched"),
        ({"parse_status": None}, {}, "parse_failed_old"),
        ({}, {"parse_status": "failed"}, "parse_failed_new"),
        ({"period_of_report": dt.date(2021, 12, 31)}, {}, "period_gap"),  # 730 days
        ({"period_of_report": dt.date(2023, 6, 30)}, {}, "period_gap"),  # 184 days
    ],
)
def test_ineligible_pair_gets_one_row(
    db_session: Session,
    model: TfidfModel,
    old_kw: dict[str, Any],
    new_kw: dict[str, Any],
    reason: str,
) -> None:
    old = add_filing(db_session, "0000990001-23-000001", 2022, OLD_PARAS, OLD_NOTES, **old_kw)
    new = add_filing(db_session, "0000990001-24-000001", 2023, NEW_PARAS, NEW_NOTES, **new_kw)
    summary = align_pair(db_session, plan_of(old, new), model)
    assert (summary.eligible, summary.exclusion_reason) == (False, reason)
    rows = pair_rows(db_session, old, new)
    assert [(r.item, r.eligible, r.exclusion_reason) for r in rows] == [(None, False, reason)]
    assert rows[0].aligner_version == ALIGNER_VERSION
    assert edges_of(db_session, rows[0].id) == []


def test_partial_parse_is_eligible(db_session: Session, model: TfidfModel) -> None:
    old = add_filing(
        db_session, "0000990001-23-000001", 2022, OLD_PARAS, OLD_NOTES, parse_status="partial"
    )
    new = add_filing(db_session, "0000990001-24-000001", 2023, NEW_PARAS, NEW_NOTES)
    assert align_pair(db_session, plan_of(old, new), model).eligible


def test_period_gap_bounds_are_inclusive(db_session: Session, model: TfidfModel) -> None:
    for k, days in enumerate((270, 460)):
        new_period = dt.date(2023, 12, 31)
        old = add_filing(
            db_session,
            f"0000990001-23-00001{k}",
            2022,
            OLD_PARAS,
            OLD_NOTES,
            period_of_report=new_period - dt.timedelta(days=days),
        )
        new = add_filing(db_session, f"0000990001-24-00001{k}", 2023, NEW_PARAS, NEW_NOTES)
        assert align_pair(db_session, plan_of(old, new), model).eligible


def test_company_pairs(db_session: Session) -> None:
    def add(accession: str, fy: int, **kw: Any) -> Filing:
        return add_filing(db_session, accession, fy, [], {}, **kw)

    f20 = add("0000990001-21-000001", 2020)
    f21 = add("0000990001-22-000001", 2021)
    # a second filing for FY2021 accepted later: a duplicate period, ignored
    add("0000990001-22-000002", 2021, accepted_at=dt.datetime(2022, 3, 1, tzinfo=dt.UTC))
    add("0000990001-22-000003", 2021, form="10-K/A")  # amendments are never planned
    f22 = add("0000990001-23-000001", 2022, form="10-K405")
    add("0000990001-24-000009", 2023, fiscal_year=None)  # cannot be placed
    plans = company_pairs(db_session, CIK)
    assert [(p.old_filing_id, p.new_filing_id) for p in plans] == [
        (f20.id, f21.id),
        (f21.id, f22.id),
    ]
    assert [(p.old_fiscal_year, p.new_fiscal_year) for p in plans] == [(2020, 2021), (2021, 2022)]
    assert company_pairs(db_session, 123) == []


def test_duplicate_period_keeps_earliest_accepted(db_session: Session) -> None:
    def add(accession: str, fy: int, **kw: Any) -> Filing:
        return add_filing(db_session, accession, fy, [], {}, **kw)

    old = add("0000990001-22-000001", 2021)
    late = add("0000990001-23-000002", 2022, accepted_at=dt.datetime(2023, 5, 1, tzinfo=dt.UTC))
    early = add("0000990001-23-000001", 2022, accepted_at=dt.datetime(2023, 2, 1, tzinfo=dt.UTC))
    plans = company_pairs(db_session, CIK)
    assert [(p.old_filing_id, p.new_filing_id) for p in plans] == [(old.id, early.id)]
    assert late.id not in {p.new_filing_id for p in plans}
