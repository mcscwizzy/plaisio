"""SQLite connection helpers for the BHF local study store."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator

from ..runtime_paths import RUNTIME_DATA_PATHS


class _ClosingConnection(sqlite3.Connection):
    """SQLite connection whose context manager also releases the handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


class _ScopedConnection(_ClosingConnection):
    """Connection retained by an explicit request-scoped connection scope."""

    def __exit__(self, exc_type, exc_value, traceback):
        return sqlite3.Connection.__exit__(self, exc_type, exc_value, traceback)


class _ConnectionScope:
    """Request-local connection registry. Never shared between requests."""

    def __init__(self) -> None:
        self._connections: dict[tuple[Path, bool], sqlite3.Connection] = {}
        self._closed = False
        self.owner_thread = threading.get_ident()
        self._lock = threading.RLock()

    def get(self, key: tuple[Path, bool]) -> sqlite3.Connection | None:
        with self._lock:
            return self._connections.get(key)

    def store(self, key: tuple[Path, bool], connection: sqlite3.Connection) -> None:
        with self._lock:
            if self._closed:
                connection.close()
                raise sqlite3.ProgrammingError("study database connection scope is closed")
            self._connections[key] = connection

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            connections = list(self._connections.values())
            self._connections.clear()
        for connection in connections:
            try:
                connection.close()
            except sqlite3.Error:
                pass


_CONNECTION_SCOPE: ContextVar[_ConnectionScope | None] = ContextVar(
    "bhf_study_connection_scope",
    default=None,
)


@contextmanager
def study_connection_scope() -> Iterator[None]:
    """Reuse study database connections inside one synchronous request scope.

    The scope is reentrant. Nested scopes reuse the outer scope, so services
    can call each other without opening duplicate handles. Connections belong
    to the current context only and are released when the outermost scope ends.
    """

    existing = _CONNECTION_SCOPE.get()
    if existing is not None and existing.owner_thread == threading.get_ident():
        yield
        return
    scope = _ConnectionScope()
    token = _CONNECTION_SCOPE.set(scope)
    try:
        yield
    finally:
        _CONNECTION_SCOPE.reset(token)
        scope.close()


def _resolve_target(
    path: str | Path | None,
    read_only: bool | None,
) -> tuple[Path, Path, bool]:
    db_path = Path(path) if path is not None else RUNTIME_DATA_PATHS.study_db_path
    configured_read_only = (
        os.environ.get("BHF_STUDY_DB_READ_ONLY", "").strip().lower()
        in {"1", "true", "yes", "on"}
        and db_path.expanduser().resolve(strict=False)
        == RUNTIME_DATA_PATHS.study_db_path.expanduser().resolve(strict=False)
    )
    use_read_only = (
        configured_read_only if read_only is None else bool(read_only or configured_read_only)
    )
    resolved = db_path.expanduser().resolve(strict=False)
    return db_path, resolved, use_read_only


def connect(path: str | Path | None = None, *, read_only: bool | None = None) -> sqlite3.Connection:
    """Open the study database, resolving omitted paths centrally.

    ``BHF_STUDY_DB_READ_ONLY=1`` forces connections to the configured study
    database through SQLite's read-only URI and query-only guard. It is useful
    for protected local data and integration verification; the default remains
    the existing writable runtime behavior.

    When called inside :func:`study_connection_scope`, one connection per
    resolved database path and access mode is reused for the whole scope.
    """

    scope = _CONNECTION_SCOPE.get()
    if scope is not None and scope.owner_thread != threading.get_ident():
        scope = None
    if scope is None:
        return _connect_with_diagnostics(path, read_only=read_only, shared=False)
    _, resolved, use_read_only = _resolve_target(path, read_only)
    key = (resolved, use_read_only)
    existing = scope.get(key)
    if existing is not None:
        return existing
    connection = _connect_with_diagnostics(path, read_only=read_only, shared=True)
    scope.store(key, connection)
    return connection


def _connect_with_diagnostics(
    path: str | Path | None,
    *,
    read_only: bool | None,
    shared: bool,
) -> sqlite3.Connection:
    if os.environ.get("BHF_COLD_START_DIAGNOSTICS") != "1":
        return _connect(path, read_only=read_only, shared=shared)
    from bhf_web.cold_start_diagnostics import diagnostic_stage

    with diagnostic_stage("study_database_acquisition", once_per_request=True):
        return _connect(path, read_only=read_only, shared=shared)


def _connect(
    path: str | Path | None,
    *,
    read_only: bool | None,
    shared: bool = False,
) -> sqlite3.Connection:
    db_path, resolved, use_read_only = _resolve_target(path, read_only)
    factory = _ScopedConnection if shared else _ClosingConnection
    if use_read_only:
        database_uri = resolved.as_uri() + "?mode=ro"
        connection = sqlite3.connect(database_uri, uri=True, factory=factory)
        connection.execute("PRAGMA query_only = ON")
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db_path, factory=factory)
    connection.row_factory = sqlite3.Row
    if str(db_path) != ":memory:":
        connection._bhf_database_path = str(resolved)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection
