"""Isolated SQLite store for PRI6 editorial review, rights, and audit history.

The store lives under the ignored local state root as ``review.sqlite``. It is
separate from the PRI4 queue database so queue schema version 1 and its
migration history stay unchanged. Revisions, decisions, rights records, audit
events, and publication events are append-only through SQLite triggers.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Mapping

from .queue import now_iso

REVIEW_STORE_SCHEMA_VERSION = 1

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS observation_revisions (
    source_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    parent_revision INTEGER,
    content_sha256 TEXT NOT NULL,
    provenance_sha256 TEXT NOT NULL,
    observation_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    change_reason TEXT,
    PRIMARY KEY (observation_id, revision)
);

CREATE TABLE IF NOT EXISTS review_decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    content_sha256 TEXT NOT NULL,
    provenance_sha256 TEXT NOT NULL,
    decision TEXT NOT NULL,
    reviewer_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    notes TEXT NOT NULL,
    grounding_disposition TEXT,
    duplicate_disposition TEXT,
    conflict_disposition TEXT,
    review_label TEXT,
    previous_decision_id INTEGER
);

CREATE TABLE IF NOT EXISTS review_audit (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    action TEXT NOT NULL,
    observation_id TEXT,
    source_id TEXT,
    episode_id TEXT,
    revision INTEGER,
    details_json TEXT
);

CREATE TABLE IF NOT EXISTS rights_decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('source', 'episode')),
    target_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    episode_id TEXT,
    dimension TEXT NOT NULL,
    status TEXT NOT NULL,
    scope TEXT NOT NULL,
    evidence_ref TEXT,
    decided_at TEXT,
    decided_by TEXT,
    notes TEXT NOT NULL,
    attribution_requirements TEXT,
    change_kind TEXT NOT NULL DEFAULT 'decision',
    recorded_at TEXT NOT NULL,
    recorded_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publication_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    source_id TEXT,
    channel TEXT,
    artifact_version TEXT,
    artifact_sha256 TEXT,
    manifest_sha256 TEXT,
    details_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_revisions_observation ON observation_revisions(observation_id, revision);
CREATE INDEX IF NOT EXISTS idx_decisions_observation ON review_decisions(observation_id, decision_id);
CREATE INDEX IF NOT EXISTS idx_audit_observation ON review_audit(observation_id, event_id);
CREATE INDEX IF NOT EXISTS idx_audit_source ON review_audit(source_id, event_id);
CREATE INDEX IF NOT EXISTS idx_rights_target ON rights_decisions(target_type, target_id, dimension, decision_id);
CREATE INDEX IF NOT EXISTS idx_rights_source ON rights_decisions(source_id, episode_id, decision_id);
CREATE INDEX IF NOT EXISTS idx_publication_source ON publication_events(source_id, event_id);

CREATE TRIGGER IF NOT EXISTS trg_observation_revisions_no_update
BEFORE UPDATE ON observation_revisions
BEGIN
    SELECT RAISE(ABORT, 'observation_revisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_observation_revisions_no_delete
BEFORE DELETE ON observation_revisions
BEGIN
    SELECT RAISE(ABORT, 'observation_revisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_review_decisions_no_update
BEFORE UPDATE ON review_decisions
BEGIN
    SELECT RAISE(ABORT, 'review_decisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_review_decisions_no_delete
BEFORE DELETE ON review_decisions
BEGIN
    SELECT RAISE(ABORT, 'review_decisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_review_audit_no_update
BEFORE UPDATE ON review_audit
BEGIN
    SELECT RAISE(ABORT, 'review_audit is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_review_audit_no_delete
BEFORE DELETE ON review_audit
BEGIN
    SELECT RAISE(ABORT, 'review_audit is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_rights_decisions_no_update
BEFORE UPDATE ON rights_decisions
BEGIN
    SELECT RAISE(ABORT, 'rights_decisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_rights_decisions_no_delete
BEFORE DELETE ON rights_decisions
BEGIN
    SELECT RAISE(ABORT, 'rights_decisions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_publication_events_no_update
BEFORE UPDATE ON publication_events
BEGIN
    SELECT RAISE(ABORT, 'publication_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_publication_events_no_delete
BEFORE DELETE ON publication_events
BEGIN
    SELECT RAISE(ABORT, 'publication_events is append-only');
END;
"""


def _loads(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class ReviewStore:
    """Append-only local store for PRI6 backend services."""

    def __init__(self, state_root: Path | str, *, clock: Any = None) -> None:
        self.state_root = Path(state_root).resolve()
        self.db_path = self.state_root / "review.sqlite"
        self.clock = clock
        self.initialize()

    def now(self) -> str:
        if self.clock is not None:
            return now_iso(self.clock)
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def _connect(self) -> sqlite3.Connection:
        self.state_root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def initialize(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(_SCHEMA_SQL)
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Observation revisions

    def insert_revision(
        self,
        *,
        observation: Mapping[str, Any],
        revision: int,
        parent_revision: int | None,
        content_sha256: str,
        provenance_sha256: str,
        created_by: str,
        actor_kind: str,
        change_reason: str | None,
        timestamp: str,
    ) -> dict[str, Any]:
        observation_id = str(observation.get("observation_id"))
        source_id = str(observation.get("source_id"))
        payload = _dumps(dict(observation))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO observation_revisions(
                    source_id, observation_id, revision, parent_revision,
                    content_sha256, provenance_sha256, observation_json,
                    created_at, created_by, actor_kind, change_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    observation_id,
                    int(revision),
                    parent_revision,
                    content_sha256,
                    provenance_sha256,
                    payload,
                    timestamp,
                    created_by,
                    actor_kind,
                    change_reason,
                ),
            )
        return {
            "source_id": source_id,
            "observation_id": observation_id,
            "revision": int(revision),
            "parent_revision": parent_revision,
            "content_sha256": content_sha256,
            "provenance_sha256": provenance_sha256,
            "created_at": timestamp,
            "created_by": created_by,
            "actor_kind": actor_kind,
            "change_reason": change_reason,
        }

    @staticmethod
    def _revision_row(row: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        payload = _loads(data.pop("observation_json", None))
        data["observation"] = payload if isinstance(payload, Mapping) else {}
        return data

    def latest_revision(self, observation_id: str) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM observation_revisions WHERE observation_id = ? ORDER BY revision DESC LIMIT 1",
                (str(observation_id),),
            ).fetchone()
        return self._revision_row(row)

    def get_revision(self, observation_id: str, revision: int) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM observation_revisions WHERE observation_id = ? AND revision = ?",
                (str(observation_id), int(revision)),
            ).fetchone()
        return self._revision_row(row)

    def revisions_for(self, observation_id: str) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                "SELECT * FROM observation_revisions WHERE observation_id = ? ORDER BY revision ASC",
                (str(observation_id),),
            ).fetchall()
        return [item for item in (self._revision_row(row) for row in rows) if item is not None]

    def latest_revisions(self) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                """
                SELECT r.* FROM observation_revisions r
                JOIN (
                    SELECT observation_id, MAX(revision) AS max_revision
                    FROM observation_revisions GROUP BY observation_id
                ) latest
                ON r.observation_id = latest.observation_id AND r.revision = latest.max_revision
                ORDER BY r.source_id ASC, r.observation_id ASC
                """
            ).fetchall()
        return [item for item in (self._revision_row(row) for row in rows) if item is not None]

    # ------------------------------------------------------------------
    # Review decisions and audit

    def insert_decision(
        self,
        *,
        observation_id: str,
        source_id: str,
        episode_id: str,
        revision: int,
        content_sha256: str,
        provenance_sha256: str,
        decision: str,
        reviewer_id: str,
        actor_kind: str,
        decided_at: str,
        notes: str,
        grounding_disposition: str | None,
        duplicate_disposition: str | None,
        conflict_disposition: str | None,
        review_label: str | None,
        previous_decision_id: int | None,
    ) -> dict[str, Any]:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO review_decisions(
                    observation_id, source_id, episode_id, revision,
                    content_sha256, provenance_sha256, decision, reviewer_id,
                    actor_kind, decided_at, notes, grounding_disposition,
                    duplicate_disposition, conflict_disposition, review_label,
                    previous_decision_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation_id,
                    source_id,
                    episode_id,
                    int(revision),
                    content_sha256,
                    provenance_sha256,
                    decision,
                    reviewer_id,
                    actor_kind,
                    decided_at,
                    notes,
                    grounding_disposition,
                    duplicate_disposition,
                    conflict_disposition,
                    review_label,
                    previous_decision_id,
                ),
            )
            decision_id = int(cursor.lastrowid)
        return self.get_decision(decision_id) or {}

    def _decision_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return dict(row)

    def get_decision(self, decision_id: int) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM review_decisions WHERE decision_id = ?",
                (int(decision_id),),
            ).fetchone()
        return self._decision_row(row)

    def all_decisions(self) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute("SELECT * FROM review_decisions ORDER BY decision_id ASC").fetchall()
        return [dict(row) for row in rows]

    def decisions_for(self, observation_id: str) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                "SELECT * FROM review_decisions WHERE observation_id = ? ORDER BY decision_id ASC",
                (str(observation_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_decision(self, observation_id: str) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM review_decisions WHERE observation_id = ? ORDER BY decision_id DESC LIMIT 1",
                (str(observation_id),),
            ).fetchone()
        return self._decision_row(row)

    def latest_decisions(self) -> dict[str, dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                """
                SELECT d.* FROM review_decisions d
                JOIN (
                    SELECT observation_id, MAX(decision_id) AS max_decision_id
                    FROM review_decisions GROUP BY observation_id
                ) latest
                ON d.observation_id = latest.observation_id AND d.decision_id = latest.max_decision_id
                ORDER BY d.observation_id ASC
                """
            ).fetchall()
        return {str(row["observation_id"]): dict(row) for row in rows}

    def insert_audit(
        self,
        *,
        actor: str,
        actor_kind: str,
        action: str,
        observation_id: str | None = None,
        source_id: str | None = None,
        episode_id: str | None = None,
        revision: int | None = None,
        details: Mapping[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO review_audit(
                    timestamp, actor, actor_kind, action, observation_id,
                    source_id, episode_id, revision, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp or self.now(),
                    actor,
                    actor_kind,
                    action,
                    observation_id,
                    source_id,
                    episode_id,
                    revision,
                    _dumps(dict(details or {})),
                ),
            )
            event_id = int(cursor.lastrowid)
        return self.get_audit_event(event_id) or {}

    def _audit_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        data["details"] = _loads(data.pop("details_json", None)) or {}
        return data

    def get_audit_event(self, event_id: int) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM review_audit WHERE event_id = ?",
                (int(event_id),),
            ).fetchone()
        return self._audit_row(row)

    def audit_events(
        self,
        *,
        observation_id: str | None = None,
        source_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = []
        values: list[Any] = []
        if observation_id is not None:
            clauses.append("observation_id = ?")
            values.append(str(observation_id))
        if source_id is not None:
            clauses.append("source_id = ?")
            values.append(str(source_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM review_audit {where} ORDER BY event_id ASC",
                tuple(values),
            ).fetchall()
        return [item for item in (self._audit_row(row) for row in rows) if item is not None]

    # ------------------------------------------------------------------
    # Rights decisions

    def insert_rights_decision(
        self,
        *,
        target_type: str,
        target_id: str,
        source_id: str,
        episode_id: str | None,
        dimension: str,
        status: str,
        scope: str,
        evidence_ref: str | None,
        decided_at: str | None,
        decided_by: str | None,
        notes: str,
        attribution_requirements: str | None,
        change_kind: str,
        recorded_at: str,
        recorded_by: str,
    ) -> dict[str, Any]:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO rights_decisions(
                    target_type, target_id, source_id, episode_id, dimension,
                    status, scope, evidence_ref, decided_at, decided_by, notes,
                    attribution_requirements, change_kind, recorded_at, recorded_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    target_type,
                    target_id,
                    source_id,
                    episode_id,
                    dimension,
                    status,
                    scope,
                    evidence_ref,
                    decided_at,
                    decided_by,
                    notes,
                    attribution_requirements,
                    change_kind,
                    recorded_at,
                    recorded_by,
                ),
            )
            decision_id = int(cursor.lastrowid)
        return self.get_rights_decision(decision_id) or {}

    def get_rights_decision(self, decision_id: int) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM rights_decisions WHERE decision_id = ?",
                (int(decision_id),),
            ).fetchone()
        return dict(row) if row is not None else None

    def rights_decisions(
        self,
        *,
        source_id: str | None = None,
        episode_id: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        dimension: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = []
        values: list[Any] = []
        for field, value in (
            ("source_id", source_id),
            ("episode_id", episode_id),
            ("target_type", target_type),
            ("target_id", target_id),
            ("dimension", dimension),
        ):
            if value is not None:
                clauses.append(f"{field} = ?")
                values.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM rights_decisions {where} ORDER BY decision_id ASC",
                tuple(values),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_rights_decision(self, target_type: str, target_id: str, dimension: str) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                """
                SELECT * FROM rights_decisions
                WHERE target_type = ? AND target_id = ? AND dimension = ?
                ORDER BY decision_id DESC LIMIT 1
                """,
                (target_type, target_id, dimension),
            ).fetchone()
        return dict(row) if row is not None else None

    # ------------------------------------------------------------------
    # Publication audit events

    def insert_publication_event(
        self,
        *,
        action: str,
        source_id: str | None,
        channel: str | None = None,
        artifact_version: str | None = None,
        artifact_sha256: str | None = None,
        manifest_sha256: str | None = None,
        details: Mapping[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO publication_events(
                    timestamp, action, source_id, channel, artifact_version,
                    artifact_sha256, manifest_sha256, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp or self.now(),
                    action,
                    source_id,
                    channel,
                    artifact_version,
                    artifact_sha256,
                    manifest_sha256,
                    _dumps(dict(details or {})),
                ),
            )
            event_id = int(cursor.lastrowid)
        return self.get_publication_event(event_id) or {}

    def get_publication_event(self, event_id: int) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                "SELECT * FROM publication_events WHERE event_id = ?",
                (int(event_id),),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["details"] = _loads(data.pop("details_json", None)) or {}
        return data

    def publication_events(self, *, source_id: str | None = None) -> list[dict[str, Any]]:
        clauses = []
        values: list[Any] = []
        if source_id is not None:
            clauses.append("source_id = ?")
            values.append(str(source_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM publication_events {where} ORDER BY event_id ASC",
                tuple(values),
            ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["details"] = _loads(data.pop("details_json", None)) or {}
            result.append(data)
        return result


__all__ = ["REVIEW_STORE_SCHEMA_VERSION", "ReviewStore"]
