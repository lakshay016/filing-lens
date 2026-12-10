"""``fl r5`` commands."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Annotated, Any

import typer

from filinglens.config import get_settings
from filinglens.edgar.universe import UniverseError, load_universe
from filinglens.r5 import packets
from filinglens.r5.audit import audit_packets
from filinglens.r5.corpus import CorpusError, build_snapshot, write_snapshot
from filinglens.r5.questions import QuestionError
from filinglens.r5.run import RunError, execute, prepare

app = typer.Typer(no_args_is_help=True, help="R5 retrieval experiment.")

RunOpt = Annotated[str, typer.Option("--run", help="Run id, for example r5-20261211T060000.")]


def r5_root() -> Path:
    return get_settings().data_dir / "r5"


def _dirs(run_id: str) -> tuple[Path, Path]:
    root = r5_root()
    return root / "packets" / run_id, root / "private" / run_id


def _existing_run(run_id: str) -> tuple[Path, Path]:
    packet_dir, private_dir = _dirs(run_id)
    if not packet_dir.is_dir():
        typer.echo(f"error: no packet folder for run {run_id}: {packet_dir}", err=True)
        raise typer.Exit(2)
    return packet_dir, private_dir


def _score_module() -> Any:
    try:
        return importlib.import_module("filinglens.r5.score")
    except ImportError as exc:
        typer.echo(f"error: scoring module not available: {exc}", err=True)
        raise typer.Exit(2) from exc


@app.command("snapshot")
def snapshot(
    universe: Annotated[str, typer.Option("--universe", help="Universe name or TOML path.")] = "r5",
) -> None:
    """Write the Item 1A corpus snapshot from the local database."""
    from filinglens.db.session import make_engine, session_factory

    try:
        uni = load_universe(universe)
    except UniverseError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    engine = make_engine()
    try:
        with session_factory(engine)() as session:
            passages = build_snapshot(session, uni)
    except CorpusError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    finally:
        engine.dispose()
    snap = write_snapshot(passages, r5_root() / "corpus")
    typer.echo(f"wrote {snap.path}")
    typer.echo(f"snapshot id {snap.snapshot_id}, sha256 {snap.sha256}, {len(passages)} paragraphs")


@app.command("run")
def run(
    questions: Annotated[Path, typer.Option("--questions", help="Question table (Markdown).")],
    snapshot: Annotated[Path, typer.Option("--snapshot", help="Corpus snapshot (JSONL).")],
    seed: Annotated[
        int | None, typer.Option("--seed", help="Assignment seed; drawn at random if omitted.")
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Validate inputs; write nothing.")
    ] = False,
) -> None:
    """Run both methods on every question and write blinded packets."""
    try:
        prep = prepare(questions, snapshot)
    except (QuestionError, CorpusError, RunError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(
        f"questions: {len(prep.ready) + len(prep.held)} parsed, {len(prep.ready)} runnable, "
        f"{len(prep.held)} held (sha256 {prep.questions_sha256[:12]})"
    )
    typer.echo(f"snapshot {prep.snapshot.snapshot_id}: {len(prep.snapshot.passages)} paragraphs")
    for qid, reason in prep.held:
        typer.echo(f"held {qid}: {reason}")
    if dry_run:
        typer.echo("dry run: nothing retrieved, nothing written")
        return
    try:
        summary = execute(prep, r5_root(), seed)
    except RunError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"run {summary.run_id}: {summary.n_packets} packets")
    typer.echo(f"packets: {summary.packet_dir}")
    typer.echo(f"private: {summary.private_dir}")
    if summary.identical:
        typer.echo(f"identical evidence on both sides: {', '.join(summary.identical)}")
    for qid, side in summary.empty_sides:
        typer.echo(f"empty evidence: {qid} side {side}")


@app.command("audit")
def audit(run: RunOpt) -> None:
    """Check the packet folder for method leaks and format differences between sides."""
    packet_dir, private_dir = _existing_run(run)
    report = audit_packets(packet_dir, private_dir)
    for note in report.notes:
        typer.echo(f"note: {note}")
    for finding in report.findings:
        typer.echo(f"FINDING: {finding}")
    if not report.ok:
        typer.echo(f"audit failed: {len(report.findings)} finding(s)")
        raise typer.Exit(1)
    typer.echo("audit passed")


@app.command("freeze")
def freeze(run: RunOpt) -> None:
    """Record the SHA-256 of the completed scoring sheet."""
    packet_dir, private_dir = _existing_run(run)
    mod = _score_module()
    try:
        digest = mod.freeze_sheet(packet_dir / packets.SHEET_NAME, private_dir)
    except getattr(mod, "ScoreError", ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"froze {packets.SHEET_NAME} for {run}: sha256 {digest}")


@app.command("score")
def score(run: RunOpt) -> None:
    """Join the frozen sheet with the key and print the summary."""
    packet_dir, private_dir = _existing_run(run)
    mod = _score_module()
    try:
        summary = mod.score_run(packet_dir / packets.SHEET_NAME, private_dir)
    except getattr(mod, "ScoreError", ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(mod.format_summary(summary))
