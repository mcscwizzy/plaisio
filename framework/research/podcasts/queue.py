"""Isolated SQLite job queue for PRI4 worker orchestration.

The queue lives under the ignored state root and is never committed, deployed,
or imported by public runtime services. It uses WAL mode, foreign keys, a busy
timeout, explicit single-writer transactions, schema versioning and migrations,
append-only event history, leases, and immutable accepted checkpoints.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterator, Mapping

from .errors import (
    ID_FORMAT_INVALID,
    PROMPT_TEMPLATE_ACTIVE_MISSING,
    PROMPT_TEMPLATE_CONFIRMATION_REQUIRED,
    PROMPT_TEMPLATE_DUPLICATE_CONTENT,
    PROMPT_TEMPLATE_ROLLBACK_UNAVAILABLE,
    PROMPT_TEMPLATE_VERSION_UNKNOWN,
    QUEUE_DRY_RUN_WRITE,
    QUEUE_INVALID_STATE_TRANSITION,
    QUEUE_JOB_UNKNOWN,
    QUEUE_LEASE_NOT_HELD,
    QUEUE_SCHEMA_MIGRATION_FAILED,
    QUEUE_SCHEMA_UNSUPPORTED,
)
from .prompts import (
    PromptTemplateError,
    template_sha256,
    validate_template_content,
)
from .security import SecurityError
from .storage import resolve_state_root

QUEUE_SCHEMA_VERSION = 1
DEFAULT_LEASE_SECONDS = 900
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BATCH_SIZE = 5
DEFAULT_SESSION_BUDGET_MINUTES = 45
MIN_SESSION_BUDGET_MINUTES = 45
MAX_SESSION_BUDGET_MINUTES = 50
DEFAULT_INTERNAL_CUTOFF_MINUTES = 40

JOB_STATUSES = (
    "pending",
    "running",
    "paused",
    "retry_wait",
    "completed",
    "failed",
    "cancelled",
    "review_required",
)
TERMINAL_JOB_STATUSES = frozenset({"completed", "cancelled"})
JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"running", "paused", "cancelled", "failed", "review_required"}),
    "running": frozenset({"pending", "paused", "retry_wait", "completed", "failed", "cancelled", "review_required"}),
    "paused": frozenset({"pending", "cancelled"}),
    "retry_wait": frozenset({"pending", "running", "failed", "cancelled", "paused"}),
    "review_required": frozenset({"pending", "running", "completed", "failed", "cancelled", "paused"}),
    "failed": frozenset({"pending", "retry_wait", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}
EPISODE_STATUSES = (
    "pending",
    "running",
    "completed",
    "failed",
    "retry_wait",
    "cancelled",
    "review_required",
)
EPISODE_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"running", "failed", "retry_wait", "cancelled", "review_required", "completed"}),
    "running": frozenset({"pending", "completed", "failed", "retry_wait", "cancelled", "review_required"}),
    "retry_wait": frozenset({"pending", "running", "failed", "cancelled", "review_required"}),
    "review_required": frozenset({"pending", "running", "completed", "failed", "cancelled"}),
    "failed": frozenset({"pending", "running", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}

JOB_ID_RE = re.compile(r"^job-[0-9]{6}$")
SESSION_ID_RE = re.compile(r"^sess-[0-9]{6}-[0-9]{2,}$")
TEMPLATE_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

MIGRATIONS: list[tuple[int, str, str]] = []


class QueueError(Exception):
    """Structured queue, worker, template, or proposal error."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        result = datetime.fromisoformat(text)
    else:
        raise TypeError("Clock must return a datetime or ISO timestamp.")
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def now_iso(clock: Any = None) -> str:
    value = _as_datetime(clock() if callable(clock) else datetime.now(timezone.utc))
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def plus_seconds(value: Any, seconds: int | float) -> str:
    return _as_datetime(_as_datetime(value) + timedelta(seconds=float(seconds))).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def plus_minutes(value: Any, minutes: int | float) -> str:
    return plus_seconds(value, float(minutes) * 60)


def parse_timestamp(value: str) -> datetime:
    return _as_datetime(value)


_MIGRATION_1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    registry_revision INTEGER NOT NULL,
    source_fingerprint TEXT NOT NULL,
    source_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_templates (
    template_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    content TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    variables_json TEXT NOT NULL,
    parent_version INTEGER,
    status TEXT NOT NULL DEFAULT 'inactive',
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    notes TEXT,
    PRIMARY KEY (template_id, version),
    UNIQUE (template_id, sha256)
);

CREATE TABLE IF NOT EXISTS prompt_template_state (
    template_id TEXT PRIMARY KEY,
    active_version INTEGER NOT NULL,
    active_sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (template_id, active_version) REFERENCES prompt_templates(template_id, version)
);

CREATE TABLE IF NOT EXISTS prompt_template_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    action TEXT NOT NULL,
    previous_version INTEGER,
    previous_sha256 TEXT,
    actor TEXT NOT NULL,
    note TEXT,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE,
    source_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    worker_adapter TEXT NOT NULL,
    batch_size INTEGER NOT NULL,
    session_budget_minutes INTEGER NOT NULL,
    max_attempts INTEGER NOT NULL,
    template_id TEXT NOT NULL,
    template_version INTEGER NOT NULL,
    template_sha256 TEXT NOT NULL,
    input_fingerprint TEXT,
    registry_revision INTEGER NOT NULL,
    lease_owner TEXT,
    lease_expires_at TEXT,
    failure_code TEXT,
    failure_message TEXT,
    pause_reason_code TEXT,
    pause_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    FOREIGN KEY (source_id) REFERENCES sources(source_id)
);

CREATE TABLE IF NOT EXISTS job_episodes (
    episode_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    input_fingerprint TEXT,
    base_input_fingerprint TEXT,
    registry_revision INTEGER NOT NULL,
    episode_source_record_sha256 TEXT,
    transcript_sha256 TEXT,
    normalized_document_sha256 TEXT,
    normalized_document_relpath TEXT,
    template_version INTEGER NOT NULL,
    template_sha256 TEXT NOT NULL,
    assignment_generation INTEGER NOT NULL DEFAULT 0,
    assigned_prompt_sha256 TEXT,
    assigned_session_id TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    completed_at TEXT,
    accepted_checkpoint_id INTEGER,
    last_error_code TEXT,
    last_error_message TEXT,
    episode_json TEXT NOT NULL,
    UNIQUE (job_id, episode_id, stage),
    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS job_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    source_id TEXT,
    episode_id TEXT,
    stage TEXT,
    event_type TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT,
    actor TEXT,
    details_json TEXT,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(job_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    adapter TEXT NOT NULL,
    external_session_id TEXT,
    prompt_sha256 TEXT NOT NULL,
    prompt_relpath TEXT NOT NULL,
    assignment_relpath TEXT NOT NULL,
    inbox_relpath TEXT NOT NULL,
    template_id TEXT NOT NULL,
    template_version INTEGER NOT NULL,
    template_sha256 TEXT NOT NULL,
    budget_minutes INTEGER NOT NULL,
    internal_cutoff_minutes INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    internal_cutoff_at TEXT NOT NULL,
    ended_at TEXT,
    heartbeat_at TEXT NOT NULL,
    lease_owner TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL,
    stop_reason TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    workspace_snapshot_json TEXT,
    assigned_episode_ids_json TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(job_id)
);

CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    job_id TEXT NOT NULL,
    proposal_row_id INTEGER,
    proposal_sha256 TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    revision INTEGER NOT NULL,
    payload_relpath TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    template_id TEXT NOT NULL,
    template_version INTEGER NOT NULL,
    template_sha256 TEXT NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (source_id, episode_id, stage, input_fingerprint),
    UNIQUE (source_id, episode_id, stage, revision)
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT NOT NULL UNIQUE,
    job_id TEXT,
    session_id TEXT,
    episode_id TEXT,
    source_id TEXT,
    file_name TEXT,
    file_relpath TEXT,
    content_sha256 TEXT NOT NULL,
    proposal_id TEXT,
    proposal_sha256 TEXT,
    prompt_sha256 TEXT,
    input_fingerprint TEXT,
    validation_status TEXT NOT NULL,
    reasons_json TEXT,
    accepted_checkpoint_id INTEGER,
    duplicate_of INTEGER,
    received_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(job_id)
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    relpath TEXT,
    provenance_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (source_id, episode_id, artifact_type, sha256)
);

CREATE TABLE IF NOT EXISTS errors (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    episode_id TEXT,
    stage TEXT,
    attempt INTEGER,
    error_code TEXT NOT NULL,
    error_class TEXT NOT NULL,
    message TEXT NOT NULL,
    retryable INTEGER NOT NULL DEFAULT 0,
    details_json TEXT,
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, priority, id);
CREATE INDEX IF NOT EXISTS idx_job_episodes_job ON job_episodes(job_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_job_episodes_episode ON job_episodes(episode_id, stage);
CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events(job_id, event_id);
CREATE INDEX IF NOT EXISTS idx_job_events_episode ON job_events(episode_id, event_id);
CREATE INDEX IF NOT EXISTS idx_job_events_time ON job_events(timestamp);
CREATE INDEX IF NOT EXISTS idx_sessions_job ON sessions(job_id, status);
CREATE INDEX IF NOT EXISTS idx_checkpoints_episode ON checkpoints(source_id, episode_id, stage, revision);
CREATE INDEX IF NOT EXISTS idx_proposals_job ON proposals(job_id, episode_id, validation_status);
CREATE INDEX IF NOT EXISTS idx_errors_job ON errors(job_id, episode_id, error_id);
CREATE INDEX IF NOT EXISTS idx_template_events_template ON prompt_template_events(template_id, event_id);

CREATE TRIGGER IF NOT EXISTS trg_job_events_no_update
BEFORE UPDATE ON job_events
BEGIN
    SELECT RAISE(ABORT, 'job_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_job_events_no_delete
BEFORE DELETE ON job_events
BEGIN
    SELECT RAISE(ABORT, 'job_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_template_events_no_update
BEFORE UPDATE ON prompt_template_events
BEGIN
    SELECT RAISE(ABORT, 'prompt_template_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_template_events_no_delete
BEFORE DELETE ON prompt_template_events
BEGIN
    SELECT RAISE(ABORT, 'prompt_template_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_errors_no_update
BEFORE UPDATE ON errors
BEGIN
    SELECT RAISE(ABORT, 'errors is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_errors_no_delete
BEFORE DELETE ON errors
BEGIN
    SELECT RAISE(ABORT, 'errors is append-only');
END;
"""
MIGRATIONS.append((1, "initial_queue_schema", _MIGRATION_1_SQL))


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def append_event(
    conn: sqlite3.Connection,
    *,
    job_id: str | None,
    source_id: str | None = None,
    episode_id: str | None = None,
    stage: str | None = None,
    event_type: str,
    from_state: str | None = None,
    to_state: str | None = None,
    actor: str | None = None,
    details: Mapping[str, Any] | None = None,
    timestamp: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO job_events(
            job_id, source_id, episode_id, stage, event_type,
            from_state, to_state, actor, details_json, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            source_id,
            episode_id,
            stage,
            event_type,
            from_state,
            to_state,
            actor,
            json.dumps(dict(details), ensure_ascii=False, sort_keys=True) if details else None,
            timestamp,
        ),
    )
    return int(cursor.lastrowid)


def append_error(
    conn: sqlite3.Connection,
    *,
    job_id: str | None,
    episode_id: str | None,
    stage: str | None,
    attempt: int | None,
    error_code: str,
    error_class: str,
    message: str,
    retryable: bool,
    details: Mapping[str, Any] | None,
    timestamp: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO errors(
            job_id, episode_id, stage, attempt, error_code, error_class,
            message, retryable, details_json, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            episode_id,
            stage,
            attempt,
            error_code,
            error_class,
            message,
            int(bool(retryable)),
            json.dumps(dict(details), ensure_ascii=False, sort_keys=True) if details else None,
            timestamp,
        ),
    )
    return int(cursor.lastrowid)


def get_job_tx(conn: sqlite3.Connection, job_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    payload = _row_to_dict(row)
    if payload is None:
        raise QueueError("QUEUE_JOB_UNKNOWN", "Job does not exist in the local queue.", job_id=job_id)
    return payload


def get_session_tx(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    return _row_to_dict(conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone())


def get_episode_tx(conn: sqlite3.Connection, job_id: str, episode_id: str, stage: str | None = None) -> dict[str, Any] | None:
    if stage is None:
        row = conn.execute(
            "SELECT * FROM job_episodes WHERE job_id = ? AND episode_id = ? ORDER BY episode_row_id LIMIT 1",
            (job_id, episode_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM job_episodes WHERE job_id = ? AND episode_id = ? AND stage = ?",
            (job_id, episode_id, stage),
        ).fetchone()
    return _row_to_dict(row)


def transition_job_tx(
    conn: sqlite3.Connection,
    job_id: str,
    new_status: str,
    *,
    actor: str | None,
    now: str,
    event_type: str | None = None,
    details: Mapping[str, Any] | None = None,
    failure_code: str | None = None,
    failure_message: str | None = None,
    allow_same: bool = False,
    clear_pause: bool = False,
) -> dict[str, Any]:
    if new_status not in JOB_STATUSES:
        raise QueueError("QUEUE_INVALID_STATE_TRANSITION", "Unknown job status.", status=new_status)
    job = get_job_tx(conn, job_id)
    previous = str(job["status"])
    if previous == new_status and not allow_same:
        return job
    if new_status not in JOB_TRANSITIONS.get(previous, frozenset()):
        raise QueueError(
            "QUEUE_INVALID_STATE_TRANSITION",
            "Invalid job state transition.",
            job_id=job_id,
            from_state=previous,
            to_state=new_status,
        )
    started_at = job.get("started_at") or (now if new_status == "running" else None)
    ended_at = now if new_status in {"completed", "cancelled"} else None
    lease_owner = job.get("lease_owner") if new_status == "running" else None
    lease_expires_at = job.get("lease_expires_at") if new_status == "running" else None
    clear_pause_sql = ", pause_reason_code = NULL, pause_message = NULL" if clear_pause else ""
    conn.execute(
        f"""
        UPDATE jobs
        SET status = ?, updated_at = ?, started_at = ?, ended_at = ?,
            lease_owner = ?, lease_expires_at = ?,
            failure_code = CASE WHEN ? IS NOT NULL THEN ? ELSE failure_code END,
            failure_message = CASE WHEN ? IS NOT NULL THEN ? ELSE failure_message END
            {clear_pause_sql}
        WHERE job_id = ?
        """,
        (
            new_status,
            now,
            started_at,
            ended_at,
            lease_owner,
            lease_expires_at,
            failure_code,
            failure_code,
            failure_message,
            failure_message,
            job_id,
        ),
    )
    append_event(
        conn,
        job_id=job_id,
        source_id=job.get("source_id"),
        stage=job.get("stage"),
        event_type=event_type or "job_state_changed",
        from_state=previous,
        to_state=new_status,
        actor=actor,
        details=details,
        timestamp=now,
    )
    return get_job_tx(conn, job_id)


def transition_episode_tx(
    conn: sqlite3.Connection,
    job_id: str,
    episode_id: str,
    stage: str,
    new_status: str,
    *,
    actor: str | None,
    now: str,
    event_type: str = "episode_state_changed",
    details: Mapping[str, Any] | None = None,
    failure_code: str | None = None,
    failure_message: str | None = None,
    allow_same: bool = False,
) -> dict[str, Any]:
    if new_status not in EPISODE_STATUSES:
        raise QueueError("QUEUE_INVALID_STATE_TRANSITION", "Unknown episode status.", status=new_status)
    episode = get_episode_tx(conn, job_id, episode_id, stage)
    if episode is None:
        raise QueueError("QUEUE_EPISODE_UNKNOWN", "Episode is not part of this job.", job_id=job_id, episode_id=episode_id)
    previous = str(episode["status"])
    if previous == new_status and not allow_same:
        return episode
    if new_status not in EPISODE_TRANSITIONS.get(previous, frozenset()):
        raise QueueError(
            "QUEUE_INVALID_STATE_TRANSITION",
            "Invalid episode state transition.",
            job_id=job_id,
            episode_id=episode_id,
            from_state=previous,
            to_state=new_status,
        )
    started_at = episode.get("started_at") or (now if new_status == "running" else None)
    completed_at = now if new_status == "completed" else (None if new_status in {"pending", "running", "retry_wait"} else episode.get("completed_at"))
    last_error_code = failure_code if failure_code is not None else episode.get("last_error_code")
    last_error_message = failure_message if failure_message is not None else episode.get("last_error_message")
    conn.execute(
        """
        UPDATE job_episodes
        SET status = ?, started_at = ?, completed_at = ?,
            last_error_code = ?, last_error_message = ?
        WHERE job_id = ? AND episode_id = ? AND stage = ?
        """,
        (new_status, started_at, completed_at, last_error_code, last_error_message, job_id, episode_id, stage),
    )
    append_event(
        conn,
        job_id=job_id,
        source_id=episode.get("source_id"),
        episode_id=episode_id,
        stage=stage,
        event_type=event_type,
        from_state=previous,
        to_state=new_status,
        actor=actor,
        details=details,
        timestamp=now,
    )
    updated = get_episode_tx(conn, job_id, episode_id, stage)
    assert updated is not None
    return updated


class QueueStore:
    def __init__(
        self,
        state_dir: Path | str,
        *,
        root: Path | str | None = None,
        clock: Any = None,
        dry_run: bool = False,
    ) -> None:
        from .storage import ROOT

        self.root = Path(root).resolve() if root is not None else ROOT
        self.state_root = resolve_state_root(state_dir, root=self.root)
        self.db_path = self.state_root / "queue.sqlite"
        self.clock = clock
        self.dry_run = bool(dry_run)
        if not self.dry_run:
            self.initialize()

    # ------------------------------------------------------------------
    # Time

    def now(self) -> str:
        return now_iso(self.clock)

    def now_dt(self) -> datetime:
        return _as_datetime(self.clock() if callable(self.clock) else datetime.now(timezone.utc))

    # ------------------------------------------------------------------
    # Connections, transactions, migrations

    def _connect_write(self) -> sqlite3.Connection:
        self.state_root.mkdir(parents=True, exist_ok=True)
        if self.state_root.is_symlink():
            raise SecurityError("STATE_PATH_UNSAFE", "State root must not be a symlink.")
        conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _connect_read(self) -> sqlite3.Connection | None:
        if not self.db_path.is_file():
            return None
        if self.dry_run:
            uri = f"file:{self.db_path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=10, isolation_level=None)
        else:
            conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if self.dry_run:
            raise QueueError(QUEUE_DRY_RUN_WRITE, "Dry-run queue store must not perform writes.")
        conn = self._connect_write()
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
    def _read(self) -> Iterator[sqlite3.Connection | None]:
        conn = self._connect_read()
        try:
            yield conn
        finally:
            if conn is not None:
                conn.close()

    def initialize(self) -> dict[str, Any]:
        if self.dry_run:
            return {"dry_run": True, "schema_version": None}
        conn = self._connect_write()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )
            current_row = conn.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()
            current = int(current_row["version"]) if current_row is not None else 0
            user_row = conn.execute("PRAGMA user_version").fetchone()
            user_version = int(user_row[0]) if user_row is not None else 0
            highest = max((item[0] for item in MIGRATIONS), default=0)
            if max(current, user_version) > QUEUE_SCHEMA_VERSION or highest > QUEUE_SCHEMA_VERSION:
                raise QueueError(
                    QUEUE_SCHEMA_UNSUPPORTED,
                    "Queue database schema is newer than this code supports.",
                    database_version=max(current, user_version),
                    supported_version=QUEUE_SCHEMA_VERSION,
                )
            applied: list[int] = []
            for version, name, sql in sorted(MIGRATIONS, key=lambda item: item[0]):
                if version <= current:
                    continue
                timestamp = self.now()
                script = (
                    "BEGIN IMMEDIATE;\n"
                    + sql
                    + "\nINSERT OR IGNORE INTO schema_migrations(version, name, applied_at) VALUES ("
                    + str(int(version))
                    + ", '"
                    + name.replace("'", "''")
                    + "', '"
                    + timestamp
                    + "');\nPRAGMA user_version = "
                    + str(int(version))
                    + ";\nCOMMIT;"
                )
                try:
                    conn.executescript(script)
                except sqlite3.Error as exc:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise QueueError(
                        QUEUE_SCHEMA_MIGRATION_FAILED,
                        "Queue schema migration failed.",
                        version=version,
                        error=type(exc).__name__,
                    ) from exc
                applied.append(version)
            return {
                "schema_version": QUEUE_SCHEMA_VERSION,
                "applied_migrations": applied,
                "db_relpath": "queue.sqlite",
            }
        finally:
            conn.close()

    def schema_status(self) -> dict[str, Any]:
        with self._read() as conn:
            if conn is None:
                return {"schema_version": None, "migrations": []}
            rows = conn.execute("SELECT version, name, applied_at FROM schema_migrations ORDER BY version").fetchall()
            user_row = conn.execute("PRAGMA user_version").fetchone()
            return {
                "schema_version": int(user_row[0]) if user_row is not None else None,
                "supported_version": QUEUE_SCHEMA_VERSION,
                "migrations": [dict(row) for row in rows],
            }

    # ------------------------------------------------------------------
    # Read queries

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            return _row_to_dict(conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone())

    def list_jobs(self, *, status: str | None = None, source_id: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                f"SELECT * FROM jobs{where} ORDER BY priority DESC, id ASC",
                params,
            ).fetchall()
            return [dict(row) for row in rows]

    def job_episodes(self, job_id: str) -> list[dict[str, Any]]:
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT * FROM job_episodes WHERE job_id = ? ORDER BY ordinal ASC",
                (job_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_episode(self, job_id: str, episode_id: str, stage: str | None = None) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            return get_episode_tx(conn, job_id, episode_id, stage)

    def get_source_row(self, source_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            return _row_to_dict(conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone())

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            return get_session_tx(conn, session_id)

    def sessions_for_job(self, job_id: str, *, status: str | None = None) -> list[dict[str, Any]]:
        with self._read() as conn:
            if conn is None:
                return []
            if status:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE job_id = ? AND status = ? ORDER BY started_at, session_id",
                    (job_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE job_id = ? ORDER BY started_at, session_id",
                    (job_id,),
                ).fetchall()
            return [dict(row) for row in rows]

    def active_session(self, job_id: str) -> dict[str, Any] | None:
        sessions = self.sessions_for_job(job_id, status="active")
        return sessions[-1] if sessions else None

    def events(
        self,
        *,
        job_id: str | None = None,
        episode_id: str | None = None,
        source_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if episode_id:
            clauses.append("episode_id = ?")
            params.append(episode_id)
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                f"SELECT * FROM job_events{where} ORDER BY event_id ASC",
                params,
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                details_json = item.pop("details_json", None)
                item["details"] = json.loads(details_json) if details_json else None
                result.append(item)
            return result

    def errors(
        self,
        *,
        job_id: str | None = None,
        episode_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if episode_id:
            clauses.append("episode_id = ?")
            params.append(episode_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                f"SELECT * FROM errors{where} ORDER BY error_id ASC",
                params,
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                details_json = item.pop("details_json", None)
                item["details"] = json.loads(details_json) if details_json else None
                item["retryable"] = bool(item.get("retryable"))
                result.append(item)
            return result

    def proposal_count(self, job_id: str | None = None) -> dict[str, int]:
        with self._read() as conn:
            if conn is None:
                return {}
            if job_id:
                rows = conn.execute(
                    "SELECT validation_status, COUNT(*) AS count FROM proposals WHERE job_id = ? GROUP BY validation_status",
                    (job_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT validation_status, COUNT(*) AS count FROM proposals GROUP BY validation_status"
                ).fetchall()
            return {str(row["validation_status"]): int(row["count"]) for row in rows}

    def checkpoints_for_episode(self, source_id: str, episode_id: str, stage: str | None = None) -> list[dict[str, Any]]:
        with self._read() as conn:
            if conn is None:
                return []
            if stage:
                rows = conn.execute(
                    "SELECT * FROM checkpoints WHERE source_id = ? AND episode_id = ? AND stage = ? ORDER BY revision ASC",
                    (source_id, episode_id, stage),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM checkpoints WHERE source_id = ? AND episode_id = ? ORDER BY revision ASC",
                    (source_id, episode_id),
                ).fetchall()
            return [dict(row) for row in rows]

    def accepted_checkpoints(
        self,
        *,
        job_id: str | None = None,
        source_id: str | None = None,
        episode_id: str | None = None,
        stage: str | None = None,
    ) -> list[dict[str, Any]]:
        """List accepted checkpoints in deterministic order for PRI5 reports."""

        clauses = ["accepted = 1"]
        values: list[Any] = []
        for field, value in (
            ("job_id", job_id),
            ("source_id", source_id),
            ("episode_id", episode_id),
            ("stage", stage),
        ):
            if value is not None:
                clauses.append(f"{field} = ?")
                values.append(value)
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                f"SELECT * FROM checkpoints WHERE {' AND '.join(clauses)} ORDER BY source_id ASC, episode_id ASC, revision ASC",
                tuple(values),
            ).fetchall()
            return [dict(row) for row in rows]

    def accepted_checkpoint(
        self,
        source_id: str,
        episode_id: str,
        stage: str,
        input_fingerprint: str | None = None,
    ) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            if input_fingerprint is not None:
                row = conn.execute(
                    """
                    SELECT * FROM checkpoints
                    WHERE source_id = ? AND episode_id = ? AND stage = ? AND input_fingerprint = ? AND accepted = 1
                    """,
                    (source_id, episode_id, stage, input_fingerprint),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM checkpoints
                    WHERE source_id = ? AND episode_id = ? AND stage = ? AND accepted = 1
                    ORDER BY revision DESC LIMIT 1
                    """,
                    (source_id, episode_id, stage),
                ).fetchone()
            return _row_to_dict(row)

    # ------------------------------------------------------------------
    # State transitions and leases

    def transition_job(
        self,
        job_id: str,
        new_status: str,
        *,
        actor: str | None = "operator",
        event_type: str | None = None,
        details: Mapping[str, Any] | None = None,
        failure_code: str | None = None,
        failure_message: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or self.now()
        with self.transaction() as conn:
            return transition_job_tx(
                conn,
                job_id,
                new_status,
                actor=actor,
                now=timestamp,
                event_type=event_type,
                details=details,
                failure_code=failure_code,
                failure_message=failure_message,
            )

    def transition_episode(
        self,
        job_id: str,
        episode_id: str,
        stage: str,
        new_status: str,
        *,
        actor: str | None = "operator",
        event_type: str = "episode_state_changed",
        details: Mapping[str, Any] | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or self.now()
        with self.transaction() as conn:
            return transition_episode_tx(
                conn,
                job_id,
                episode_id,
                stage,
                new_status,
                actor=actor,
                now=timestamp,
                event_type=event_type,
                details=details,
            )

    def claim_job(
        self,
        *,
        worker_adapter: str | None = None,
        job_id: str | None = None,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        timestamp = now or self.now()
        expires = plus_seconds(timestamp, lease_seconds)
        with self.transaction() as conn:
            clauses = ["status = 'pending'"]
            params: list[Any] = []
            if job_id:
                clauses.append("job_id = ?")
                params.append(job_id)
            if worker_adapter:
                clauses.append("worker_adapter = ?")
                params.append(worker_adapter)
            row = conn.execute(
                f"SELECT * FROM jobs WHERE {' AND '.join(clauses)} ORDER BY priority DESC, id ASC LIMIT 1",
                params,
            ).fetchone()
            if row is None:
                return None
            job = dict(row)
            conn.execute(
                """
                UPDATE jobs
                SET status = 'running', lease_owner = ?, lease_expires_at = ?,
                    started_at = COALESCE(started_at, ?), updated_at = ?
                WHERE job_id = ?
                """,
                (lease_owner, expires, timestamp, timestamp, job["job_id"]),
            )
            append_event(
                conn,
                job_id=job["job_id"],
                source_id=job["source_id"],
                stage=job["stage"],
                event_type="job_claimed",
                from_state="pending",
                to_state="running",
                actor=lease_owner,
                details={"lease_owner": lease_owner, "lease_expires_at": expires},
                timestamp=timestamp,
            )
            return get_job_tx(conn, job["job_id"])

    def heartbeat(
        self,
        job_id: str,
        *,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or self.now()
        expires = plus_seconds(timestamp, lease_seconds)
        with self.transaction() as conn:
            job = get_job_tx(conn, job_id)
            if job.get("status") != "running" or job.get("lease_owner") != lease_owner:
                raise QueueError(
                    QUEUE_LEASE_NOT_HELD,
                    "Worker does not hold this job lease.",
                    job_id=job_id,
                    lease_owner=lease_owner,
                )
            conn.execute(
                "UPDATE jobs SET lease_expires_at = ?, updated_at = ? WHERE job_id = ?",
                (expires, timestamp, job_id),
            )
            conn.execute(
                """
                UPDATE sessions
                SET heartbeat_at = ?, lease_expires_at = ?
                WHERE job_id = ? AND lease_owner = ? AND status = 'active'
                """,
                (timestamp, expires, job_id, lease_owner),
            )
            return get_job_tx(conn, job_id)

    def expired_job_ids(self, now: str | None = None) -> list[str]:
        timestamp = now or self.now()
        with self._read() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                """
                SELECT job_id FROM jobs
                WHERE status = 'running'
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at <= ?
                ORDER BY id ASC
                """,
                (timestamp,),
            ).fetchall()
            return [str(row["job_id"]) for row in rows]

    # ------------------------------------------------------------------
    # Prompt templates

    def get_template(self, template_id: str, version: int) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            row = conn.execute(
                "SELECT * FROM prompt_templates WHERE template_id = ? AND version = ?",
                (template_id, int(version)),
            ).fetchone()
            return _row_to_dict(row)

    def get_active_template(self, template_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            if conn is None:
                return None
            row = conn.execute(
                """
                SELECT t.* FROM prompt_template_state s
                JOIN prompt_templates t
                  ON t.template_id = s.template_id AND t.version = s.active_version
                WHERE s.template_id = ?
                """,
                (template_id,),
            ).fetchone()
            return _row_to_dict(row)

    def list_templates(self, template_id: str | None = None) -> list[dict[str, Any]]:
        with self._read() as conn:
            if conn is None:
                return []
            if template_id:
                rows = conn.execute(
                    "SELECT * FROM prompt_templates WHERE template_id = ? ORDER BY version ASC",
                    (template_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM prompt_templates ORDER BY template_id ASC, version ASC"
                ).fetchall()
            return [dict(row) for row in rows]

    def template_events(self, template_id: str | None = None) -> list[dict[str, Any]]:
        with self._read() as conn:
            if conn is None:
                return []
            if template_id:
                rows = conn.execute(
                    "SELECT * FROM prompt_template_events WHERE template_id = ? ORDER BY event_id ASC",
                    (template_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM prompt_template_events ORDER BY event_id ASC"
                ).fetchall()
            return [dict(row) for row in rows]

    def create_template_version(
        self,
        template_id: str,
        content: str,
        *,
        created_by: str = "operator",
        notes: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(template_id, str) or not TEMPLATE_ID_RE.fullmatch(template_id):
            raise QueueError(ID_FORMAT_INVALID, "Invalid template_id format.", template_id=template_id)
        validation_errors = validate_template_content(content)
        if validation_errors:
            first = validation_errors[0]
            raise PromptTemplateError(first["code"], first["message"], **dict(first.get("details") or {}))
        digest = template_sha256(content)
        timestamp = now or self.now()
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT version FROM prompt_templates WHERE template_id = ? AND sha256 = ?",
                (template_id, digest),
            ).fetchone()
            if existing is not None:
                raise QueueError(
                    PROMPT_TEMPLATE_DUPLICATE_CONTENT,
                    "Template content already exists as another version.",
                    template_id=template_id,
                    existing_version=int(existing["version"]),
                    sha256=digest,
                )
            max_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM prompt_templates WHERE template_id = ?",
                (template_id,),
            ).fetchone()
            version = int(max_row["version"]) + 1
            variables = sorted({match.group(1) for match in re.finditer(r"{{\s*([a-zA-Z0-9_]+)\s*}}", content)})
            parent_row = conn.execute(
                "SELECT active_version FROM prompt_template_state WHERE template_id = ?",
                (template_id,),
            ).fetchone()
            parent_version = int(parent_row["active_version"]) if parent_row is not None else None
            conn.execute(
                """
                INSERT INTO prompt_templates(
                    template_id, version, sha256, content, schema_version,
                    variables_json, parent_version, status, created_at, created_by, notes
                ) VALUES (?, ?, ?, ?, '1.0', ?, ?, 'inactive', ?, ?, ?)
                """,
                (
                    template_id,
                    version,
                    digest,
                    content,
                    json.dumps(variables, ensure_ascii=False),
                    parent_version,
                    timestamp,
                    created_by,
                    notes,
                ),
            )
            conn.execute(
                """
                INSERT INTO prompt_template_events(
                    template_id, version, action, previous_version, previous_sha256,
                    actor, note, timestamp
                ) VALUES (?, ?, 'created', ?, ?, ?, ?, ?)
                """,
                (
                    template_id,
                    version,
                    parent_version,
                    None,
                    created_by,
                    notes,
                    timestamp,
                ),
            )
            row = conn.execute(
                "SELECT * FROM prompt_templates WHERE template_id = ? AND version = ?",
                (template_id, version),
            ).fetchone()
            assert row is not None
            return dict(row)

    def activate_template(
        self,
        template_id: str,
        version: int,
        *,
        actor: str = "operator",
        note: str | None = None,
        confirm: bool = True,
        now: str | None = None,
    ) -> dict[str, Any]:
        if not confirm:
            raise QueueError(
                PROMPT_TEMPLATE_CONFIRMATION_REQUIRED,
                "Template activation requires explicit confirmation.",
                template_id=template_id,
                version=int(version),
            )
        timestamp = now or self.now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM prompt_templates WHERE template_id = ? AND version = ?",
                (template_id, int(version)),
            ).fetchone()
            if row is None:
                raise QueueError(
                    PROMPT_TEMPLATE_VERSION_UNKNOWN,
                    "Prompt template version does not exist.",
                    template_id=template_id,
                    version=int(version),
                )
            template = dict(row)
            state_row = conn.execute(
                "SELECT active_version, active_sha256 FROM prompt_template_state WHERE template_id = ?",
                (template_id,),
            ).fetchone()
            previous_version = int(state_row["active_version"]) if state_row is not None else None
            previous_sha = str(state_row["active_sha256"]) if state_row is not None else None
            if previous_version == int(version):
                return {
                    "activated": False,
                    "template_id": template_id,
                    "version": int(version),
                    "sha256": template["sha256"],
                    "previous_version": previous_version,
                    "already_active": True,
                }
            conn.execute(
                "UPDATE prompt_templates SET status = CASE WHEN version = ? THEN 'active' ELSE 'inactive' END WHERE template_id = ?",
                (int(version), template_id),
            )
            conn.execute(
                """
                INSERT INTO prompt_template_state(template_id, active_version, active_sha256, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(template_id) DO UPDATE SET
                    active_version = excluded.active_version,
                    active_sha256 = excluded.active_sha256,
                    updated_at = excluded.updated_at
                """,
                (template_id, int(version), template["sha256"], timestamp),
            )
            conn.execute(
                """
                INSERT INTO prompt_template_events(
                    template_id, version, action, previous_version, previous_sha256,
                    actor, note, timestamp
                ) VALUES (?, ?, 'activated', ?, ?, ?, ?, ?)
                """,
                (template_id, int(version), previous_version, previous_sha, actor, note, timestamp),
            )
            return {
                "activated": True,
                "template_id": template_id,
                "version": int(version),
                "sha256": template["sha256"],
                "previous_version": previous_version,
                "previous_sha256": previous_sha,
            }

    def rollback_template(
        self,
        template_id: str,
        *,
        to_version: int | None = None,
        actor: str = "operator",
        note: str | None = None,
        confirm: bool = True,
        now: str | None = None,
    ) -> dict[str, Any]:
        if not confirm:
            raise QueueError(
                PROMPT_TEMPLATE_CONFIRMATION_REQUIRED,
                "Template rollback requires explicit confirmation.",
                template_id=template_id,
            )
        timestamp = now or self.now()
        with self.transaction() as conn:
            state_row = conn.execute(
                "SELECT active_version, active_sha256 FROM prompt_template_state WHERE template_id = ?",
                (template_id,),
            ).fetchone()
            if state_row is None:
                raise QueueError(
                    PROMPT_TEMPLATE_ACTIVE_MISSING,
                    "Template has no active version to roll back.",
                    template_id=template_id,
                )
            current_version = int(state_row["active_version"])
            current_sha = str(state_row["active_sha256"])
            target_version = int(to_version) if to_version is not None else None
            if target_version is None:
                events = conn.execute(
                    "SELECT version, previous_version FROM prompt_template_events WHERE template_id = ? ORDER BY event_id DESC",
                    (template_id,),
                ).fetchall()
                for event in events:
                    previous = event["previous_version"]
                    if previous is not None and int(previous) != current_version:
                        target_version = int(previous)
                        break
            if target_version is None or target_version == current_version:
                raise QueueError(
                    PROMPT_TEMPLATE_ROLLBACK_UNAVAILABLE,
                    "No previous prompt template version is available for rollback.",
                    template_id=template_id,
                    active_version=current_version,
                )
            target_row = conn.execute(
                "SELECT * FROM prompt_templates WHERE template_id = ? AND version = ?",
                (template_id, target_version),
            ).fetchone()
            if target_row is None:
                raise QueueError(
                    PROMPT_TEMPLATE_VERSION_UNKNOWN,
                    "Prompt template rollback target does not exist.",
                    template_id=template_id,
                    version=target_version,
                )
            target = dict(target_row)
            conn.execute(
                "UPDATE prompt_templates SET status = CASE WHEN version = ? THEN 'active' ELSE 'inactive' END WHERE template_id = ?",
                (target_version, template_id),
            )
            conn.execute(
                "UPDATE prompt_template_state SET active_version = ?, active_sha256 = ?, updated_at = ? WHERE template_id = ?",
                (target_version, target["sha256"], timestamp, template_id),
            )
            conn.execute(
                """
                INSERT INTO prompt_template_events(
                    template_id, version, action, previous_version, previous_sha256,
                    actor, note, timestamp
                ) VALUES (?, ?, 'rolled_back', ?, ?, ?, ?, ?)
                """,
                (template_id, target_version, current_version, current_sha, actor, note, timestamp),
            )
            return {
                "rolled_back": True,
                "template_id": template_id,
                "version": target_version,
                "sha256": target["sha256"],
                "previous_version": current_version,
                "previous_sha256": current_sha,
            }


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_INTERNAL_CUTOFF_MINUTES",
    "DEFAULT_LEASE_SECONDS",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_SESSION_BUDGET_MINUTES",
    "EPISODE_STATUSES",
    "EPISODE_TRANSITIONS",
    "JOB_ID_RE",
    "JOB_STATUSES",
    "JOB_TRANSITIONS",
    "MAX_SESSION_BUDGET_MINUTES",
    "MIGRATIONS",
    "MIN_SESSION_BUDGET_MINUTES",
    "QUEUE_SCHEMA_VERSION",
    "QueueError",
    "QueueStore",
    "SESSION_ID_RE",
    "TEMPLATE_ID_RE",
    "TERMINAL_JOB_STATUSES",
    "append_error",
    "append_event",
    "get_episode_tx",
    "get_job_tx",
    "get_session_tx",
    "now_iso",
    "parse_timestamp",
    "plus_minutes",
    "plus_seconds",
    "transition_episode_tx",
    "transition_job_tx",
]
