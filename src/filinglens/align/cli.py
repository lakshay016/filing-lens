"""``fl align`` commands: fit the IDF model, align pairs, show edges (brief 1.8)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Annotated

import sqlalchemy as sa
import typer
from sqlalchemy.orm import Session

from filinglens.align.engine import item_order_key
from filinglens.align.store import PairSummary, align_universe
from filinglens.align.tfidf import TfidfModel
from filinglens.config import get_settings
from filinglens.db.models import AlignmentEdge, AlignmentPair, Filing, Paragraph
from filinglens.db.session import make_engine, session_factory
from filinglens.edgar.index import TickerEntry, load_cached_ticker_map
from filinglens.edgar.universe import UniverseError, load_universe, resolve_ciks
from filinglens.parse.normalize import norm_masked

app = typer.Typer(no_args_is_help=True, help="Align paragraphs of consecutive annual reports.")

SHOW_CHARS = 200


def _default_model_path() -> Path:
    return get_settings().data_dir / "models" / "idf_v1.npz"


def _ciks(name: str) -> list[int]:
    uni = load_universe(name)
    ticker_map: dict[str, TickerEntry] = {}
    if uni.tickers:
        cached = load_cached_ticker_map(get_settings().data_dir / "cache" / "edgar")
        if cached is None:
            raise UniverseError("no cached ticker map; run `fl ingest` for this universe first")
        ticker_map = dict(cached)
    return list(resolve_ciks(uni, ticker_map))


def _universe_ciks(name: str) -> list[int]:
    try:
        return _ciks(name)
    except UniverseError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc


def _masked_texts(session: Session, ciks: Sequence[int]) -> Iterator[str]:
    """Masked text of every paragraph (all Items, front and tables) of parsed filings."""
    query = (
        sa.select(Paragraph.text)
        .join(Filing, Filing.id == Paragraph.filing_id)
        .where(Filing.cik.in_(list(ciks)), Filing.parse_status.in_(("ok", "partial")))
        .order_by(Paragraph.filing_id, Paragraph.seq)
        .execution_options(yield_per=10_000)
    )
    for text in session.scalars(query):
        yield norm_masked(text)


@app.command("fit-idf")
def fit_idf(
    universe: str = typer.Option(..., "--universe", help="Universe name or TOML path."),
    min_df: int = typer.Option(2, "--min-df", help="Keep terms in at least this many paragraphs."),
    out: Annotated[
        Path | None, typer.Option("--out", help="Model file (default data/models/idf_v1.npz).")
    ] = None,
    force: bool = typer.Option(False, "--force", help="Overwrite an existing model file."),
) -> None:
    """Fit the TF-IDF model on every paragraph of every parsed filing of a universe."""
    path = out or _default_model_path()
    if path.suffix != ".npz":
        typer.echo(f"error: {path} must end in .npz", err=True)
        raise typer.Exit(2)
    if path.exists() and not force:
        typer.echo(f"error: {path} exists; pass --force to overwrite", err=True)
        raise typer.Exit(1)
    ciks = _universe_ciks(universe)
    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            model = TfidfModel.fit(_masked_texts(session, ciks), min_df=min_df)
    finally:
        engine.dispose()
    if model.n_docs == 0:
        typer.echo("error: no parsed paragraphs in this universe", err=True)
        raise typer.Exit(1)
    path.parent.mkdir(parents=True, exist_ok=True)
    model.save(path)
    typer.echo(f"n_docs {model.n_docs}")
    typer.echo(f"terms {model.term_hashes.size}")
    typer.echo(f"version {model.version}")
    typer.echo(f"written {path}")


def _pair_line(s: PairSummary) -> str:
    p = s.plan
    head = f"{p.cik} FY{p.old_fiscal_year}->FY{p.new_fiscal_year} {p.new_accession}"
    if s.skipped:
        state = "eligible" if s.eligible else f"excluded {s.exclusion_reason}"
        return f"{head}  skipped (current; {state})"
    if not s.eligible:
        return f"{head}  excluded {s.exclusion_reason}"
    n_aligned = sum(1 for why in s.items.values() if why is None)
    labels = " ".join(f"{label} {n}" for label, n in s.edge_counts.items())
    return (
        f"{head}  {n_aligned} Items aligned | {labels} | cross-Item {s.n_cross_item}"
        f" | {s.seconds:.2f}s"
    )


@app.command("run")
def run(
    universe: str = typer.Option(..., "--universe", help="Universe name or TOML path."),
    cik: int | None = typer.Option(None, "--cik", help="Only this company."),
    force: bool = typer.Option(False, "--force", help="Re-align pairs that are current."),
    idf: Annotated[
        Path | None, typer.Option("--idf", help="Model file (default data/models/idf_v1.npz).")
    ] = None,
) -> None:
    """Align every consecutive pair of annual reports of the universe and store the edges."""
    path = idf or _default_model_path()
    if not path.exists():
        typer.echo(f"error: {path} not found; run `fl align fit-idf` first", err=True)
        raise typer.Exit(1)
    ciks = _universe_ciks(universe)
    if cik is not None:
        if cik not in ciks:
            typer.echo(f"error: cik {cik} is not in universe {universe}", err=True)
            raise typer.Exit(2)
        ciks = [cik]
    model = TfidfModel.load(path)
    typer.echo(f"idf {model.version} ({path})")
    start = time.perf_counter()
    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            summaries = align_universe(
                session,
                ciks,
                model,
                force=force,
                on_pair=lambda s: typer.echo(_pair_line(s)),
            )
    finally:
        engine.dispose()
    seconds = time.perf_counter() - start

    done = [s for s in summaries if not s.skipped]
    excluded = Counter(s.exclusion_reason for s in summaries if not s.eligible)
    items_excluded = Counter(why for s in done for why in s.items.values() if why is not None)
    labels: Counter[str] = Counter()
    for s in done:
        labels.update(s.edge_counts)
    typer.echo("")
    typer.echo(
        f"pairs {len(summaries)} (aligned now {len(done)}, skipped {len(summaries) - len(done)})"
    )
    typer.echo(f"eligible {sum(1 for s in summaries if s.eligible)}")
    typer.echo("excluded " + (", ".join(f"{r} {n}" for r, n in sorted(excluded.items())) or "0"))
    typer.echo(
        "Items not aligned "
        + (", ".join(f"{r} {n}" for r, n in sorted(items_excluded.items())) or "0")
    )
    typer.echo("edges " + (", ".join(f"{k} {v}" for k, v in sorted(labels.items())) or "0"))
    typer.echo(f"cross-Item moves {sum(s.n_cross_item for s in done)}")
    typer.echo(f"banded gaps {sum(s.banded_gaps for s in done)}")
    typer.echo(f"seconds {seconds:.1f}")


def _snippet(paras: Sequence[Paragraph]) -> str:
    text = " ".join(p.text for p in paras).replace("\n", " ")
    return text[:SHOW_CHARS] + ("..." if len(text) > SHOW_CHARS else "")


@app.command("show")
def show(
    accession: str = typer.Option(..., "--accession", help="Accession of the newer filing."),
    item: str | None = typer.Option(None, "--item", help="Only this Item, e.g. 1A."),
    label: str | None = typer.Option(None, "--label", help="Only this label, e.g. modified."),
    limit: int = typer.Option(20, "--limit", help="Print at most N edges."),
) -> None:
    """Print stored edges of the pair whose newer filing is ACCESSION."""
    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            new_id = session.scalar(sa.select(Filing.id).where(Filing.accession == accession))
            if new_id is None:
                typer.echo(f"error: no filing {accession}", err=True)
                raise typer.Exit(1)
            doc = session.scalars(
                sa.select(AlignmentPair)
                .where(AlignmentPair.new_filing_id == new_id, AlignmentPair.item.is_(None))
                .order_by(AlignmentPair.id.desc())
            ).first()
            if doc is None:
                typer.echo(f"error: no alignment with new filing {accession}", err=True)
                raise typer.Exit(1)
            if not doc.eligible:
                typer.echo(f"pair not eligible: {doc.exclusion_reason}")
                return
            _show_edges(session, doc, item, label, limit)
    finally:
        engine.dispose()


def _show_edges(
    session: Session, doc: AlignmentPair, item: str | None, label: str | None, limit: int
) -> None:
    pairs = list(
        session.scalars(
            sa.select(AlignmentPair).where(
                AlignmentPair.old_filing_id == doc.old_filing_id,
                AlignmentPair.new_filing_id == doc.new_filing_id,
            )
        )
    )
    pairs.sort(key=lambda p: (p.item is not None, item_order_key(p.item or "")))
    item_of_pair = {p.id: p.item for p in pairs}
    query = sa.select(AlignmentEdge).where(AlignmentEdge.pair_id.in_(list(item_of_pair)))
    if label is not None:
        query = query.where(AlignmentEdge.label == label)
    edges = list(session.scalars(query.order_by(AlignmentEdge.id)))
    ids = sorted({k for e in edges for k in (*e.old_paragraph_ids, *e.new_paragraph_ids)})
    paras = {p.id: p for p in session.scalars(sa.select(Paragraph).where(Paragraph.id.in_(ids)))}

    def items_of(e: AlignmentEdge) -> list[str]:
        return [paras[k].item for k in (*e.old_paragraph_ids, *e.new_paragraph_ids)]

    if item is not None:
        edges = [e for e in edges if item_of_pair[e.pair_id] == item or item in items_of(e)]
    order = {p.id: k for k, p in enumerate(pairs)}
    edges.sort(key=lambda e: (order[e.pair_id], e.id))
    typer.echo(f"{len(edges)} edges; showing {min(limit, len(edges))}")
    for e in edges[:limit]:
        old = [paras[k] for k in e.old_paragraph_ids]
        new = [paras[k] for k in e.new_paragraph_ids]
        where = "->".join(dict.fromkeys(items_of(e)))
        heading = " > ".join((new or old)[0].heading_path) or "(no heading)"
        sim = "-" if e.sim is None else f"{e.sim:.3f}"
        seqs = f"old {[p.seq for p in old]} new {[p.seq for p in new]}"
        typer.echo("")
        typer.echo(f"[{where}] {e.label} sim={sim} {seqs}  {heading}")
        typer.echo(f"  old: {_snippet(old)}")
        typer.echo(f"  new: {_snippet(new)}")
