"""``fl mcp serve``: run the read-only MCP server (brief R3a)."""

from __future__ import annotations

import logging
from typing import Literal

import typer

from filinglens.edgar.universe import UniverseError, load_universe
from filinglens.mcp.readonly import NonLocalDatabaseError, ReadOnlySessions, make_readonly_engine
from filinglens.mcp.server import build_server
from filinglens.mcp.tools import ToolContext

app = typer.Typer(no_args_is_help=True, help="Read-only MCP server over filings and alignments.")

HOST = "127.0.0.1"  # fixed: the HTTP transport never listens beyond this machine

logger = logging.getLogger(__name__)


@app.command("serve")
def serve(
    transport: str = typer.Option("stdio", "--transport", help="stdio or http."),
    port: int = typer.Option(8766, "--port", help="HTTP port on 127.0.0.1."),
    universe: str = typer.Option("t1_rag", "--universe", help="Universe name to serve."),
) -> None:
    """Serve search_filings, get_passage, compare_sections and get_paragraph_history."""
    if transport not in ("stdio", "http"):
        typer.echo("error: --transport must be stdio or http", err=True)
        raise typer.Exit(2)
    if not 1024 <= port <= 65535:
        typer.echo("error: --port must be from 1024 to 65535", err=True)
        raise typer.Exit(2)
    if "/" in universe or universe.endswith(".toml"):
        typer.echo("error: --universe takes a universe name from config/universes", err=True)
        raise typer.Exit(2)
    try:
        uni = load_universe(universe)
        engine = make_readonly_engine()
    except (UniverseError, NonLocalDatabaseError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    sessions = ReadOnlySessions(engine)
    server = build_server(ToolContext(universe=uni, sessions=sessions.session))
    mode: Literal["stdio", "streamable-http"] = (
        "stdio" if transport == "stdio" else "streamable-http"
    )
    logger.info("serving universe %s over %s (read-only)", uni.name, transport)
    try:
        if mode == "stdio":
            server.run("stdio")
        else:
            from mcp.server.transport_security import TransportSecuritySettings

            security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[f"{HOST}:{port}", f"localhost:{port}"],
                allowed_origins=[f"http://{HOST}:{port}", f"http://localhost:{port}"],
            )
            server.run("streamable-http", host=HOST, port=port, transport_security=security)
    finally:
        sessions.dispose()
