"""Read-only database access for the MCP server (brief R3a, "Read-only").

Every connection of the engine runs ``SET SESSION CHARACTERISTICS AS TRANSACTION READ
ONLY`` before it is handed out, so Postgres itself refuses any write, and a statement
timeout bounds each query. Sessions are always rolled back, never committed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from filinglens.config import get_settings

STATEMENT_TIMEOUT_MS = 15_000
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class NonLocalDatabaseError(RuntimeError):
    """The MCP server serves only the local development database."""


def _set_read_only(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        cursor.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
    finally:
        cursor.close()
    # SET inside a transaction that is later rolled back would be undone: commit it.
    dbapi_connection.commit()


def make_readonly_engine(url: str | None = None) -> Engine:
    """Engine on ``url`` (default: the settings' local database) whose sessions are read-only.

    Refuses a database that is not on this machine: the hosted database is not served.
    """
    target = url or get_settings().sqlalchemy_url()
    host = make_url(target).host
    if host not in _LOCAL_HOSTS:
        raise NonLocalDatabaseError("the MCP server only reads the local database")
    engine = create_engine(target, pool_pre_ping=True, pool_size=2, max_overflow=2)
    event.listen(engine, "connect", _set_read_only)
    return engine


class ReadOnlySessions:
    """Session factory for the tools; a session never commits and is rolled back on exit."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._factory = sessionmaker(engine, autoflush=False, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._factory()
        try:
            yield session
        finally:
            session.rollback()
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()
