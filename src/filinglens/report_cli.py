"""Report commands for the local filing manifest."""

import re
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import typer

from filinglens.config import get_settings
from filinglens.db.session import session_scope
from filinglens.edgar.index import load_cached_ticker_map
from filinglens.edgar.universe import load_universe, resolve_ciks
from filinglens.report import (
    RunMeta,
    collect_coverage,
    render_coverage,
    update_section,
    write_run_record,
)

app = typer.Typer(no_args_is_help=True, help="Report local filing coverage.")
_ROOT = Path(__file__).resolve().parents[2]


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=_ROOT, text=True).strip()


@app.command("coverage")
def coverage_command(
    universe: str = typer.Option(..., "--universe", help="Universe name or TOML path."),
    write: bool = typer.Option(
        False, "--write", help="Update docs/RESULTS.md and the JSON record."
    ),
    allow_dirty: bool = typer.Option(
        False, "--allow-dirty", help="Allow writes with src/ changes."
    ),
) -> None:
    """Count manifest originals by fiscal year and current parser status."""
    try:
        uni = load_universe(universe)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", uni.name):
            raise ValueError("use only letters, digits, underscores and hyphens in universe name")
        if write and not allow_dirty and _git("status", "--porcelain", "--", "src/"):
            raise ValueError("uncommitted src/ changes, commit them or pass --allow-dirty")
        commit = _git("rev-parse", "HEAD")
        if _git("status", "--porcelain"):
            commit += "-dirty"
        settings = get_settings()
        if not settings.is_local_database():
            raise ValueError("coverage requires a local database")
        tickers = (
            load_cached_ticker_map(settings.data_dir / "cache" / "edgar") if uni.tickers else {}
        )
        if tickers is None:
            raise ValueError("no cached ticker map, run fl ingest first")
        ciks = list(resolve_ciks(uni, tickers))
        meta = RunMeta(uni.name, len(ciks), datetime.now(UTC).date().isoformat(), commit)
        with session_scope() as session:
            report = collect_coverage(
                session,
                ciks,
                uni.forms,
                fiscal_year_min=uni.fiscal_year_min,
                fiscal_year_max=uni.fiscal_year_max,
            )
        body = render_coverage(report.rows, report.reasons, meta, excluded=report.excluded)
        if write:
            update_section(_ROOT / "docs/RESULTS.md", f"coverage-{uni.name}", body)
            write_run_record(
                _ROOT / "eval/runs" / f"coverage_{uni.name}.json",
                {
                    "meta": asdict(meta),
                    "rows": [asdict(row) for row in report.rows],
                    "reasons": dict(report.reasons),
                    "excluded": dict(report.excluded),
                },
            )
        typer.echo(body)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
