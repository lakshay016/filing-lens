"""Plan filing pairs, align them and store the rows (SPEC §6.1, §6.4, §12; brief 1.8).

One ``alignment_pair`` row per pair with ``item IS NULL`` (the whole document), one per
Item that is present on at least one side, and ``alignment_edge`` rows under them:
Item edges under their Item row, cross-Item ``moved`` edges under the document row.
"""

from __future__ import annotations

import datetime as dt
import itertools
import logging
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from filinglens.align.engine import align_filing, item_order_key
from filinglens.align.measures import change_intensity_raw, cosine_and_jaccard
from filinglens.align.tfidf import TfidfModel
from filinglens.align.types import AlignConfig, Edge, Para
from filinglens.db.models import AlignmentEdge, AlignmentPair, Filing, Paragraph
from filinglens.parse.items import FRONT, ITEM_ORDER, item_status
from filinglens.parse.normalize import norm_masked
from filinglens.versions import ALIGNER_VERSION

logger = logging.getLogger(__name__)

FORMS = ("10-K", "10-K405")
MIN_GAP_DAYS = 270
MAX_GAP_DAYS = 460

_DEFAULT_CFG = AlignConfig()


@dataclass(frozen=True, slots=True)
class PairPlan:
    cik: int
    old_filing_id: int
    new_filing_id: int
    old_accession: str
    new_accession: str
    old_fiscal_year: int
    new_fiscal_year: int


@dataclass(frozen=True, slots=True)
class PairSummary:
    plan: PairPlan
    eligible: bool
    exclusion_reason: str | None
    skipped: bool = False  # already aligned with the current versions
    items: dict[str, str | None] = field(default_factory=dict)  # Item -> reason; None = aligned
    edge_counts: dict[str, int] = field(default_factory=dict)  # label -> count, all edges
    n_cross_item: int = 0
    banded_gaps: int = 0
    seconds: float = 0.0


def _acceptance_key(row: Any) -> tuple[bool, float, str]:
    accepted: dt.datetime | None = row.accepted_at
    # a missing acceptance time sorts after any real one
    return (accepted is None, accepted.timestamp() if accepted else 0.0, str(row.accession))


def company_pairs(session: Session, cik: int) -> list[PairPlan]:
    """Consecutive annual reports of one company, oldest first.

    Filings of form 10-K or 10-K405, one per fiscal year (the earliest accepted; the
    others are duplicate periods and ignored), sorted by period of report. Filings
    without a fiscal year or period of report cannot be placed and are skipped.
    """
    rows = session.execute(
        sa.select(
            Filing.id,
            Filing.accession,
            Filing.fiscal_year,
            Filing.period_of_report,
            Filing.accepted_at,
        )
        .where(Filing.cik == cik, Filing.form.in_(FORMS))
        .order_by(Filing.id)
    ).all()
    by_year: dict[int, list[Any]] = {}
    for row in rows:
        if row.fiscal_year is None or row.period_of_report is None:
            logger.warning("cik %d: %s has no fiscal year or period; skipped", cik, row.accession)
            continue
        by_year.setdefault(int(row.fiscal_year), []).append(row)
    kept: list[Any] = []
    for year in sorted(by_year):
        group = sorted(by_year[year], key=_acceptance_key)
        kept.append(group[0])
        for dup in group[1:]:
            logger.info("cik %d FY%d: %s is a duplicate_period; ignored", cik, year, dup.accession)
    kept.sort(key=lambda r: (r.period_of_report, r.id))
    return [
        PairPlan(
            cik=cik,
            old_filing_id=int(a.id),
            new_filing_id=int(b.id),
            old_accession=str(a.accession),
            new_accession=str(b.accession),
            old_fiscal_year=int(a.fiscal_year),
            new_fiscal_year=int(b.fiscal_year),
        )
        for a, b in itertools.pairwise(kept)
    ]


def pair_exclusion(old: Filing, new: Filing) -> str | None:
    """Why the pair is not eligible (SPEC §6.1, brief 1.8), or None."""
    if old.fetch_status != "ok" or new.fetch_status != "ok":
        return "not_fetched"
    if old.parse_status in (None, "failed"):
        return "parse_failed_old"
    if new.parse_status in (None, "failed"):
        return "parse_failed_new"
    if old.period_of_report is None or new.period_of_report is None:
        return "period_gap"
    days = (new.period_of_report - old.period_of_report).days
    if not MIN_GAP_DAYS <= days <= MAX_GAP_DAYS:
        return "period_gap"
    return None


def item_plan(
    old_notes: Mapping[str, Any], new_notes: Mapping[str, Any]
) -> list[tuple[str, str | None]]:
    """``(Item, exclusion reason)`` for every Item not missing on at least one side.

    Canonical Item order. The reason is None for an Item that is ``ok`` on both sides,
    which is the only kind that is aligned.
    """
    out: list[tuple[str, str | None]] = []
    for code in ITEM_ORDER:
        old, new = item_status(old_notes, code), item_status(new_notes, code)
        if old == "missing" and new == "missing":
            continue
        reason: str | None
        if old == "missing":
            reason = "item_missing_old"
        elif new == "missing":
            reason = "item_missing_new"
        elif old == "short":
            reason = "item_short_old"
        elif new == "short":
            reason = "item_short_new"
        else:
            reason = None
        out.append((code, reason))
    return out


def group_by_item(paras: Sequence[Para]) -> dict[str, list[Para]]:
    """Paragraphs by Item in canonical Item order, ``front`` left out; ``seq`` order kept."""
    groups: dict[str, list[Para]] = {}
    for p in paras:
        if p.item != FRONT:
            groups.setdefault(p.item, []).append(p)
    return {item: groups[item] for item in sorted(groups, key=item_order_key)}


def load_paragraphs(session: Session, filing_id: int) -> list[Para]:
    """All paragraphs of a filing in ``seq`` order; ``Para.key`` is the database id."""
    rows = session.execute(
        sa.select(
            Paragraph.id,
            Paragraph.item,
            Paragraph.seq,
            Paragraph.text,
            Paragraph.is_table,
            Paragraph.n_tokens,
            Paragraph.exact_hash,
            Paragraph.masked_hash,
        )
        .where(Paragraph.filing_id == filing_id)
        .order_by(Paragraph.seq)
    ).all()
    return [
        Para(
            key=int(r.id),
            item=str(r.item),
            seq=int(r.seq),
            text=str(r.text),
            masked=norm_masked(r.text),
            exact_hash=str(r.exact_hash),
            masked_hash=str(r.masked_hash),
            n_tokens=int(r.n_tokens),
            is_table=bool(r.is_table),
        )
        for r in rows
    ]


def _edge_row(pair_id: int, edge: Edge) -> dict[str, Any]:
    return {
        "pair_id": pair_id,
        "label": edge.label,
        "old_paragraph_ids": list(edge.old),
        "new_paragraph_ids": list(edge.new),
        "sim": edge.sim,
        "n_ins": edge.n_ins,
        "n_del": edge.n_del,
        "changed_ratio": edge.changed_ratio,
        "cross_item": edge.cross_item,
    }


def align_pair(
    session: Session, plan: PairPlan, model: TfidfModel, cfg: AlignConfig = _DEFAULT_CFG
) -> PairSummary:
    """Align one pair and replace its rows. Runs in the caller's transaction; no commit."""
    start = time.perf_counter()
    old = session.get(Filing, plan.old_filing_id)
    new = session.get(Filing, plan.new_filing_id)
    if old is None or new is None:
        raise ValueError(f"pair {plan} refers to a filing that does not exist")
    session.execute(
        sa.delete(AlignmentPair).where(
            AlignmentPair.old_filing_id == old.id, AlignmentPair.new_filing_id == new.id
        )
    )
    versions = {"idf_version": model.version, "aligner_version": ALIGNER_VERSION}
    common = {"cik": plan.cik, "old_filing_id": old.id, "new_filing_id": new.id, **versions}

    reason = pair_exclusion(old, new)
    if reason is not None:
        session.add(AlignmentPair(item=None, eligible=False, exclusion_reason=reason, **common))
        session.flush()
        return PairSummary(plan, False, reason, seconds=time.perf_counter() - start)

    old_paras = load_paragraphs(session, old.id)
    new_paras = load_paragraphs(session, new.id)
    items = item_plan(old.parse_notes or {}, new.parse_notes or {})
    aligned = [item for item, why in items if why is None]
    old_by_item, new_by_item = group_by_item(old_paras), group_by_item(new_paras)
    result = align_filing(old_by_item, new_by_item, aligned, model.sim_matrix, cfg)

    aligned_edges = [e for item in aligned for e in result.item_edges[item]]
    aligned_new = [p for item in aligned for p in new_by_item.get(item, [])]
    cosine, jaccard = cosine_and_jaccard([p.text for p in old_paras], [p.text for p in new_paras])
    doc_row = AlignmentPair(
        item=None,
        eligible=True,
        sim_cosine=cosine,
        sim_jaccard=jaccard,
        change_intensity_raw=change_intensity_raw(aligned_edges, aligned_new),
        **common,
    )
    session.add(doc_row)
    item_rows: dict[str, AlignmentPair] = {}
    for item, why in items:
        if why is not None:
            row = AlignmentPair(item=item, eligible=False, exclusion_reason=why, **common)
        else:
            item_old, item_new = old_by_item.get(item, []), new_by_item.get(item, [])
            cos, jac = cosine_and_jaccard([p.text for p in item_old], [p.text for p in item_new])
            row = AlignmentPair(
                item=item,
                eligible=True,
                sim_cosine=cos,
                sim_jaccard=jac,
                change_intensity_raw=change_intensity_raw(result.item_edges[item], item_new),
                **common,
            )
            item_rows[item] = row
        session.add(row)
    session.flush()  # assigns the pair ids

    edge_rows = [_edge_row(doc_row.id, e) for e in result.cross_item_edges]
    for item in aligned:
        edge_rows += [_edge_row(item_rows[item].id, e) for e in result.item_edges[item]]
    if edge_rows:
        session.execute(sa.insert(AlignmentEdge), edge_rows)

    counts = Counter(e.label for e in aligned_edges)
    counts.update(e.label for e in result.cross_item_edges)
    return PairSummary(
        plan,
        True,
        None,
        items=dict(items),
        edge_counts={label: counts[label] for label in sorted(counts)},
        n_cross_item=len(result.cross_item_edges),
        banded_gaps=result.banded_gaps,
        seconds=time.perf_counter() - start,
    )


def _current_row(session: Session, plan: PairPlan, model: TfidfModel) -> AlignmentPair | None:
    """The pair's document row if it carries the current aligner and IDF versions."""
    return session.scalars(
        sa.select(AlignmentPair).where(
            AlignmentPair.old_filing_id == plan.old_filing_id,
            AlignmentPair.new_filing_id == plan.new_filing_id,
            AlignmentPair.item.is_(None),
            AlignmentPair.aligner_version == ALIGNER_VERSION,
            AlignmentPair.idf_version == model.version,
        )
    ).first()


def align_universe(
    session: Session,
    ciks: Sequence[int],
    model: TfidfModel,
    cfg: AlignConfig = _DEFAULT_CFG,
    *,
    force: bool = False,
    on_pair: Callable[[PairSummary], None] | None = None,
) -> list[PairSummary]:
    """Align every pair of the companies, one committed transaction per pair.

    A pair whose document row already has the current ``aligner_version`` and
    ``idf_version`` is skipped unless ``force``.
    """
    out: list[PairSummary] = []
    for cik in ciks:
        for plan in company_pairs(session, cik):
            existing = None if force else _current_row(session, plan, model)
            if existing is not None:
                summary = PairSummary(
                    plan, existing.eligible, existing.exclusion_reason, skipped=True
                )
            else:
                try:
                    summary = align_pair(session, plan, model, cfg)
                    session.commit()
                except BaseException:
                    session.rollback()
                    raise
            out.append(summary)
            if on_pair is not None:
                on_pair(summary)
    return out
