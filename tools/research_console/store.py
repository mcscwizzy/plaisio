"""Append-only local console audit database.

The console audit log lives in its own private SQLite database under the isolated
state root. It records operator/reviewer console actions and never replaces the
queue, review, rights, or publication audit histories.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Mapping

from framework.research.podcasts.storage import resolve_state_root

from .security import redact_mapping, redact_text

CONSOLE_STORE_SCHEMA_VERSION = 1
CONSOLE_DB_FILENAME = "console.sqlite"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS console_actions (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    outcome TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_console_actions_timestamp ON console_actions(timestamp, event_id);

CREATE TRIGGER IF NOT EXISTS trg_console_actions_no_update
BEFORE UPDATE ON console_actions
BEGIN
    SELECT RAISE(ABORT, 'console_actions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_console_actions_no_delete
BEFORE DELETE ON console_actions
BEGIN
    SELECT RAISE(ABORT, 'console_actions is append-only');
END;
"""


def _now_iso(clock: Any = None) -> str:
    value = clock() if callable(clock) else datetime.now(timezone.utc)
    if isinstance(value, str):
        return value
    if getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class ConsoleStore:
    """Append-only actions log for local Research Console state changes."""

    def __init__(self, state_root: Path | str, *, clock: Any = None) -> None:
        self.state_root = resolve_state_root(state_root)
        self.db_path = self.state_root / CONSOLE_DB_FILENAME
        self.clock = clock
        self.initialize()

    def now(self) -> str:
        return _now_iso(self.clock)

    def _connect(self) -> sqlite3.Connection:
        self.state_root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def initialize(self) -> None:
        connection = self._connect()
        try:
            current = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if current > CONSOLE_STORE_SCHEMA_VERSION:
                raise RuntimeError("Console audit database schema is newer than this code supports.")
            connection.executescript(_SCHEMA_SQL)
            connection.execute(f"PRAGMA user_version={CONSOLE_STORE_SCHEMA_VERSION}")
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            connection.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def record_action(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        target_type: str | None = None,
        target_id: str | None = None,
        outcome: str = "ok",
        details: Mapping[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        safe_details = redact_mapping(dict(details or {}))
        payload = json.dumps(safe_details, ensure_ascii=False, sort_keys=True)
        with self.transaction() as connection:
            cursor = connection.execute(
                """
                INSERT INTO console_actions(
                    timestamp, actor, role, action, target_type, target_id, outcome, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp or self.now(),
                    redact_text(actor, limit=120),
                    role,
                    action,
                    target_type,
                    redact_text(target_id, limit=200) if target_id is not None else None,
                    outcome,
                    payload,
                ),
            )
            event_id = int(cursor.lastrowid)
        return self.get_action(event_id) or {}

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        details_json = data.pop("details_json", None)
        try:
            data["details"] = json.loads(details_json) if details_json else {}
        except ValueError:
            data["details"] = {}
        return data

    def get_action(self, event_id: int) -> dict[str, Any] | None:
        with self.read() as connection:
            row = connection.execute(
                "SELECT * FROM console_actions WHERE event_id = ?",
                (int(event_id),),
            ).fetchone()
        return self._row(row)

    def list_actions(
        self,
        *,
        limit: int | None = 100,
        action: str | None = None,
        role: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if action:
            clauses.append("action = ?")
            values.append(action)
        if role:
            clauses.append("role = ?")
            values.append(role)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM console_actions {where} ORDER BY event_id DESC"
        if limit is not None:
            query += " LIMIT ?"
            values.append(int(limit))
        with self.read() as connection:
            rows = connection.execute(query, tuple(values)).fetchall()
        return [item for item in (self._row(row) for row in rows) if item is not None]

    def count_actions(self) -> int:
        with self.read() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM console_actions").fetchone()
        return int(row["count"]) if row else 0


__all__ = ["CONSOLE_DB_FILENAME", "CONSOLE_STORE_SCHEMA_VERSION", "ConsoleStore"]
