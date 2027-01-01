"""Resumable PRI3 stages: discovery, metadata verification, acquisition, normalization.

Stages 1-4 are independently executable. Each stage uses PRI2 identifiers,
schemas, validators, and fingerprints, writes atomic per-episode checkpoints in
an isolated local state root, applies bounded batches, and resumes only
unfinished or changed episodes. Dry-run performs zero persistent writes and
zero network requests.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .adapters import (
    AdapterError,
    GenericRssHtmlAdapter,
    NakedBibleReadOnlyAdapter,
    SourceAdapter,
    get_adapter,
)
from .fetching import FetchError, SafeFetcher
from .fingerprints import canonical_json, canonical_sha256, episode_fingerprint, sha256_bytes
from .identifiers import canonical_episode_url, reconcile_episode_identity
from .security import SecurityError, validate_url
from .storage import (
    CHECKPOINT_SCHEMA_VERSION,
    STATE_SCHEMA_VERSION,
    StateStore,
    checkpoint_result_hash,
)
from .transcript import (
    DEFAULT_MAX_TRANSCRIPT_BYTES,
    NORMALIZATION_VERSION,
    TranscriptError,
    normalize_transcript,
)
from .validators import load_source_episodes, validate_episode, validate_locator

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_BATCH_LIMIT = 20
ACQUISITION_CONTENT_TYPES = {
    "text/plain",
    "text/html",
    "application/xhtml+xml",
    "text/vtt",
    "application/x-subrip",
    "application/pdf",
    "application/x-pdf",
}


def _now_datetime(clock: Callable[[], Any] | None) -> datetime:
    value = clock() if callable(clock) else datetime.now(timezone.utc)
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            value = datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clock_iso(clock: Callable[[], Any] | None) -> str:
    return _now_datetime(clock).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clock_date(clock: Callable[[], Any] | None) -> str:
    return _now_datetime(clock).date().isoformat()


def _effective_limit(limit: int | None, batch_size: int | None) -> int:
    limit_value = DEFAULT_BATCH_LIMIT if limit is None else int(limit)
    if limit_value <= 0:
        raise ValueError("Batch limit must be positive.")
    if batch_size is not None:
        batch_value = int(batch_size)
        if batch_value <= 0:
            raise ValueError("Batch size must be positive.")
        limit_value = min(limit_value, batch_value)
    return limit_value


def _relative_path(store: StateStore, path: Path) -> str:
    try:
        return path.relative_to(store.root).as_posix()
    except ValueError:
        return path.name


def _rights_snapshot(source: Mapping[str, Any], dimension: str) -> dict[str, Any]:
    rights = source.get("rights") if isinstance(source.get("rights"), Mapping) else {}
    decision = rights.get(dimension) if isinstance(rights.get(dimension), Mapping) else {}
    return {
        "dimension": dimension,
        "status": decision.get("status"),
        "scope": decision.get("scope"),
        "evidence_ref": decision.get("evidence_ref"),
        "decided_at": decision.get("decided_at"),
        "decided_by": decision.get("decided_by"),
        "notes": decision.get("notes"),
    }


def _stage_error(code: str, message: str, **details: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"code": code, "message": message}
    if details:
        payload["details"] = details
    return payload


def _error_from_exception(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, FetchError):
        payload = exc.as_dict()
        payload["kind"] = exc.kind
        return payload
    if isinstance(exc, AdapterError):
        return {"code": exc.code, "kind": "parse", "message": exc.message, "details": exc.details}
    if isinstance(exc, SecurityError):
        return {"code": exc.code, "kind": "unsafe", "message": exc.message, "details": exc.details}
    if isinstance(exc, TranscriptError):
        return {"code": exc.code, "kind": "parse", "message": exc.message, "details": exc.details}
    return {"code": "STAGE_INTERNAL_ERROR", "kind": "permanent", "message": str(exc)}


def _checkpoint_payload(
    *,
    stage: str,
    source_id: str,
    episode_id: str,
    revision: int,
    input_fingerprint: str,
    parser_version: str,
    status: str,
    output: Any,
    details: Mapping[str, Any],
    error: dict[str, Any] | None,
    prior_attempts: list[dict[str, Any]],
    prior_created_at: str | None,
    clock: Callable[[], Any] | None,
    source_revision: Any,
) -> dict[str, Any]:
    now = _clock_iso(clock)
    attempt: dict[str, Any] = {
        "attempt": len(prior_attempts) + 1,
        "status": status,
        "timestamp": now,
    }
    if error:
        attempt["error_code"] = error.get("code")
    attempts = list(prior_attempts) + [attempt]
    result_hash = (
        checkpoint_result_hash({"output": output, "details": dict(details)})
        if status == "complete"
        else None
    )
    return {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "stage": stage,
        "source_id": source_id,
        "episode_id": episode_id,
        "source_revision": source_revision,
        "revision": int(revision),
        "input_fingerprint": input_fingerprint,
        "parser_version": parser_version,
        "engine_version": parser_version,
        "result_sha256": result_hash,
        "status": status,
        "created_at": prior_created_at or now,
        "updated_at": now,
        "error": error,
        "attempts": attempts,
        "details": dict(details),
        "output": output,
    }


def _plan_for(
    store: StateStore,
    source_id: str,
    stage: str,
    episode_id: str,
    input_fingerprint: str,
    *,
    force: bool = False,
    terminal_statuses: tuple[str, ...] = (),
) -> dict[str, Any]:
    plan = store.checkpoint_plan(source_id, stage, episode_id, input_fingerprint)
    latest = plan.get("existing")
    if force and latest is not None:
        return {
            "skip": False,
            "terminal_skip": False,
            "revision": int(latest.get("revision") or 0) + 1,
            "attempts": [],
            "existing": latest,
            "same_fingerprint": False,
            "forced": True,
        }
    terminal = bool(
        latest is not None
        and latest.get("input_fingerprint") == input_fingerprint
        and latest.get("status") in terminal_statuses
    )
    plan["terminal_skip"] = terminal
    plan["forced"] = False
    return plan


def _check_paused(
    store: StateStore,
    source_id: str,
    *,
    reset_pause: bool,
    dry_run: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (paused_state_to_report, reset_info). No writes in dry-run."""

    run_state = store.load_run_state(source_id)
    if not run_state or run_state.get("status") != "paused":
        return None, None
    if not reset_pause:
        return run_state, None
    if dry_run:
        return None, {"would_reset_pause": True, "previous_reason_code": run_state.get("reason_code")}
    store.clear_run_state(source_id)
    return None, {"reset_pause": True, "previous_reason_code": run_state.get("reason_code")}


def _pause_source(
    store: StateStore,
    source: Mapping[str, Any],
    stage: str,
    error: Mapping[str, Any],
    clock: Callable[[], Any] | None,
) -> dict[str, Any]:
    payload = {
        "schema_version": STATE_SCHEMA_VERSION,
        "source_id": str(source.get("source_id")),
        "status": "paused",
        "stage": stage,
        "reason_code": error.get("code") or "FETCH_AUTH_ERROR",
        "kind": error.get("kind") or "auth",
        "message": error.get("message") or "Processing paused.",
        "error": dict(error),
        "resume_requires": "operator_reset",
        "updated_at": _clock_iso(clock),
    }
    if not store.dry_run:
        store.save_run_state(str(source.get("source_id")), payload)
    return payload


def _save_source_error(
    store: StateStore,
    source: Mapping[str, Any],
    stage: str,
    error: Mapping[str, Any],
    clock: Callable[[], Any] | None,
) -> None:
    if store.dry_run:
        return
    store.save_run_state(
        str(source.get("source_id")),
        {
            "schema_version": STATE_SCHEMA_VERSION,
            "source_id": str(source.get("source_id")),
            "status": "error",
            "stage": stage,
            "reason_code": error.get("code"),
            "kind": error.get("kind"),
            "message": error.get("message"),
            "error": dict(error),
            "resume_requires": "retry",
            "updated_at": _clock_iso(clock),
        },
    )


def _save_source_blocked(
    store: StateStore,
    source: Mapping[str, Any],
    stage: str,
    error: Mapping[str, Any],
    clock: Callable[[], Any] | None,
) -> None:
    if store.dry_run:
        return
    store.save_run_state(
        str(source.get("source_id")),
        {
            "schema_version": STATE_SCHEMA_VERSION,
            "source_id": str(source.get("source_id")),
            "status": "blocked",
            "stage": stage,
            "reason_code": error.get("code"),
            "kind": error.get("kind"),
            "message": error.get("message"),
            "error": dict(error),
            "resume_requires": "rights_decision_or_retry",
            "updated_at": _clock_iso(clock),
        },
    )


def _clear_previous_error(
    store: StateStore,
    source_id: str,
) -> None:
    if store.dry_run:
        return
    state = store.load_run_state(source_id)
    if state and state.get("status") in {"error", "blocked"}:
        store.clear_run_state(source_id)


def _base_episodes(
    source: Mapping[str, Any],
    store: StateStore,
    *,
    base_dir: Path,
    include_verification: bool,
    only_episode: str | None = None,
) -> dict[str, dict[str, Any]]:
    source_id = str(source.get("source_id"))
    episodes: dict[str, dict[str, Any]] = {}
    for episode in load_source_episodes(source, base_dir=base_dir):
        episode_id = episode.get("episode_id")
        if isinstance(episode_id, str) and episode_id:
            episodes[episode_id] = dict(episode)
    stage_outputs: list[tuple[int, dict[str, Any]]] = []
    for record in store.all_latest_checkpoints(source_id, "discovery", status="complete").values():
        output = record.get("output")
        if isinstance(output, Mapping) and isinstance(output.get("episode_id"), str):
            stage_outputs.append((0, dict(output)))
    if include_verification:
        for record in store.all_latest_checkpoints(source_id, "verification", status="complete").values():
            output = record.get("output")
            if isinstance(output, Mapping) and isinstance(output.get("episode_id"), str):
                stage_outputs.append((1, dict(output)))
    for priority, output_episode in stage_outputs:
        episode_id = str(output_episode["episode_id"])
        current = episodes.get(episode_id)
        current_revision = int(current.get("revision") or 0) if current else -1
        new_revision = int(output_episode.get("revision") or 0)
        if current is None or new_revision >= current_revision:
            episodes[episode_id] = output_episode
    if only_episode is not None:
        selected = episodes.get(only_episode)
        return {only_episode: selected} if selected is not None else {}
    return episodes


def _verification_base_episodes(
    source: Mapping[str, Any],
    store: StateStore,
    *,
    base_dir: Path,
    only_episode: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Discovery output or registry episodes; verification output is not an input."""

    source_id = str(source.get("source_id"))
    episodes: dict[str, dict[str, Any]] = {}
    for episode in load_source_episodes(source, base_dir=base_dir):
        episode_id = episode.get("episode_id")
        if isinstance(episode_id, str) and episode_id:
            episodes[episode_id] = dict(episode)
    for record in store.all_latest_checkpoints(source_id, "discovery", status="complete").values():
        output = record.get("output")
        if isinstance(output, Mapping) and isinstance(output.get("episode_id"), str):
            episode_id = str(output["episode_id"])
            current = episodes.get(episode_id)
            if current is None or int(output.get("revision") or 0) >= int(current.get("revision") or 0):
                episodes[episode_id] = dict(output)
    if only_episode is not None:
        selected = episodes.get(only_episode)
        return {only_episode: selected} if selected is not None else {}
    return episodes


def _discovery_fingerprint(
    candidate: Mapping[str, Any],
    *,
    source_id: str,
    adapter: SourceAdapter,
) -> str:
    observed = {
        "source_id": source_id,
        "source_guid": candidate.get("source_guid"),
        "episode_url": canonical_episode_url(candidate.get("episode_url")) or candidate.get("episode_url"),
        "title": candidate.get("title"),
        "publication_date": candidate.get("publication_date"),
        "media_url": canonical_episode_url(candidate.get("media_url")) or candidate.get("media_url"),
        "duration_seconds": candidate.get("duration_seconds"),
        "duration_text": candidate.get("duration_text"),
        "transcript_url": candidate.get("transcript_url"),
        "series_id": candidate.get("series_id"),
        "season_number": candidate.get("season_number"),
        "episode_number": candidate.get("episode_number"),
        "adapter_id": adapter.adapter_id,
        "adapter_version": adapter.version,
    }
    return canonical_sha256(observed)


def _verification_fingerprint(episode: Mapping[str, Any], *, source: Mapping[str, Any], adapter: SourceAdapter) -> str:
    return canonical_sha256({
        "source_id": source.get("source_id"),
        "episode_id": episode.get("episode_id"),
        "episode_fingerprint": episode_fingerprint(episode),
        "verification_url": episode.get("episode_url"),
        "adapter_id": adapter.adapter_id,
        "adapter_version": adapter.version,
    })


def _acquisition_fingerprint(
    episode: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    adapter: SourceAdapter,
) -> str:
    transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
    return canonical_sha256({
        "source_id": source.get("source_id"),
        "episode_id": episode.get("episode_id"),
        "episode_metadata_fingerprint": canonical_sha256({
            "title": episode.get("title"),
            "publication_date": episode.get("publication_date"),
            "episode_url": canonical_episode_url(episode.get("episode_url")) or episode.get("episode_url"),
            "media_url": canonical_episode_url(episode.get("media_url")) or episode.get("media_url"),
            "duration_seconds": episode.get("duration_seconds"),
            "source_guid": episode.get("source_guid"),
            "series_id": episode.get("series_id"),
        }),
        "transcript_official_url": transcript.get("official_url"),
        "acquisition_rights": _rights_snapshot(source, "acquisition"),
        "adapter_id": adapter.adapter_id,
        "adapter_version": adapter.version,
    })


def _normalization_fingerprint(
    episode: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    transcript_sha256: str,
    source_origin_url: str,
    parser_version: str,
) -> str:
    return canonical_sha256({
        "source_id": source.get("source_id"),
        "episode_id": episode.get("episode_id"),
        "episode_source_record_sha256": episode.get("source_record_sha256") or episode_fingerprint(episode),
        "transcript_sha256": transcript_sha256,
        "source_origin_url": source_origin_url,
        "parser_version": parser_version,
        "processing_rights": _rights_snapshot(source, "processing"),
    })


def _default_episode(
    *,
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    episode_id: str,
) -> dict[str, Any]:
    transcript_policy = source.get("transcript") if isinstance(source.get("transcript"), Mapping) else {}
    locator_types = list(transcript_policy.get("locator_types") or ["paragraph", "chunk"])
    transcript_url = candidate.get("transcript_url")
    series = (source.get("podcast") or {}).get("series") or []
    series_id = candidate.get("series_id") or (series[0].get("series_id") if series else None)
    availability = "linked_unchecked" if transcript_url else "not_linked"
    record: dict[str, Any] = {
        "schema_version": "1.0",
        "episode_id": episode_id,
        "series_id": series_id,
        "season_number": candidate.get("season_number"),
        "episode_number": candidate.get("episode_number"),
        "title": candidate.get("title"),
        "publication_date": candidate.get("publication_date"),
        "episode_url": candidate.get("episode_url"),
        "media_url": candidate.get("media_url"),
        "duration_seconds": candidate.get("duration_seconds"),
        "duration_text": candidate.get("duration_text"),
        "source_guid": candidate.get("source_guid"),
        "identity_aliases": list(candidate.get("identity_aliases") or []),
        "speakers": list(candidate.get("speakers") or []),
        "contributors": list(candidate.get("contributors") or []),
        "transcript": {
            "availability": availability,
            "official_url": transcript_url,
            "locator_types": locator_types,
            "authorized_source_reference": None,
        },
        "source_accessibility": candidate.get("source_accessibility") or "unchecked",
        "metadata_verification_status": "unverified",
        "verification_sources": [],
        "verified_at": None,
        "revision": 1,
    }
    record["source_record_sha256"] = episode_fingerprint(record)
    return record


def _identity_basis_from_match(matched_by: str | None, record: Mapping[str, Any]) -> str:
    if matched_by in {"source_guid", "canonical_episode_url", "title_fallback", "legacy_id", "manual"}:
        return matched_by
    if matched_by == "episode_url" or matched_by == "identity_alias":
        return "canonical_episode_url"
    if matched_by == "new":
        if record.get("source_guid"):
            return "source_guid"
        if record.get("episode_url"):
            return "canonical_episode_url"
        return "title_fallback"
    if record.get("identity_basis") in {"source_guid", "canonical_episode_url", "title_fallback", "legacy_id", "manual"}:
        return str(record.get("identity_basis"))
    if record.get("source_guid"):
        return "source_guid"
    if isinstance(record.get("episode_id"), str) and str(record.get("episode_id")).startswith("nbp-"):
        return "legacy_id"
    return "canonical_episode_url" if record.get("episode_url") else "title_fallback"


def _merge_discovery_episode(
    *,
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    existing_episodes: list[Mapping[str, Any]],
) -> tuple[dict[str, Any], str, bool]:
    source_id = str(source.get("source_id"))
    existing_candidate = candidate.get("existing_episode")
    if isinstance(existing_candidate, Mapping) and source.get("adapter", {}).get("id") == "naked-bible-compatibility":
        record = dict(existing_candidate)
        record["source_record_sha256"] = episode_fingerprint(record)
        errors = validate_episode(record, source=source)
        if errors:
            raise AdapterError("EPISODE_VALIDATION_FAILED", "Mapped Naked Bible episode failed validation.", errors=errors)
        return record, str(record.get("episode_id")), False

    observed_identity = {
        "source_guid": candidate.get("source_guid"),
        "episode_url": candidate.get("episode_url"),
        "title": candidate.get("title"),
    }
    match = reconcile_episode_identity(existing_episodes, observed_identity, source=source)
    episode_id = str(match["episode_id"])
    matched_by = str(match.get("matched_by") or "new")
    existing_record = None
    for record in existing_episodes:
        if str(record.get("episode_id") or record.get("id")) == episode_id:
            existing_record = record
            break
    if existing_record is None:
        updated = _default_episode(source=source, candidate=candidate, episode_id=episode_id)
        changed = True
    else:
        updated = dict(existing_record)
        before_transcript = updated.get("transcript") if isinstance(updated.get("transcript"), Mapping) else {}
        before = canonical_sha256({
            "metadata": {
                key: updated.get(key)
                for key in (
                    "title", "publication_date", "episode_url", "media_url",
                    "duration_seconds", "duration_text", "source_guid", "series_id",
                    "season_number", "episode_number", "speakers", "contributors",
                )
            },
            "transcript": {
                "official_url": before_transcript.get("official_url"),
                "availability": before_transcript.get("availability"),
            },
        })
        for key in (
            "title", "publication_date", "episode_url", "media_url",
            "duration_seconds", "duration_text", "source_guid", "series_id",
            "season_number", "episode_number",
        ):
            if key in candidate and candidate.get(key) is not None:
                updated[key] = candidate.get(key)
        if candidate.get("speakers") is not None:
            updated["speakers"] = list(candidate.get("speakers") or [])
        if candidate.get("contributors") is not None:
            updated["contributors"] = list(candidate.get("contributors") or [])
        transcript = dict(updated.get("transcript") or {})
        candidate_transcript_url = candidate.get("transcript_url")
        if candidate_transcript_url:
            if transcript.get("official_url") != candidate_transcript_url:
                transcript["official_url"] = candidate_transcript_url
                if transcript.get("availability") == "not_linked":
                    transcript["availability"] = "linked_unchecked"
        if transcript:
            updated["transcript"] = transcript
        if match.get("record", {}).get("identity_aliases"):
            updated["identity_aliases"] = list(match["record"]["identity_aliases"])
        after_transcript = updated.get("transcript") if isinstance(updated.get("transcript"), Mapping) else {}
        after = canonical_sha256({
            "metadata": {
                key: updated.get(key)
                for key in (
                    "title", "publication_date", "episode_url", "media_url",
                    "duration_seconds", "duration_text", "source_guid", "series_id",
                    "season_number", "episode_number", "speakers", "contributors",
                )
            },
            "transcript": {
                "official_url": after_transcript.get("official_url"),
                "availability": after_transcript.get("availability"),
            },
        })
        changed = before != after
        if changed:
            updated["revision"] = int(updated.get("revision") or 1) + 1
    updated["identity_basis"] = _identity_basis_from_match(matched_by, updated)
    updated["identity_aliases"] = list(updated.get("identity_aliases") or [])
    updated["source_record_sha256"] = episode_fingerprint(updated)
    errors = validate_episode(updated, source=source)
    if errors:
        raise AdapterError(
            "EPISODE_VALIDATION_FAILED",
            "Discovered episode failed structural validation.",
            episode_id=episode_id,
            errors=errors,
        )
    return updated, episode_id, changed


def _dry_run_summary(
    *,
    stage: str,
    source_id: str,
    limit: int,
    offset: int,
    planned: list[dict[str, Any]],
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "stage": stage,
        "source_id": source_id,
        "dry_run": True,
        "status": "dry_run",
        "writes": 0,
        "network_requests": 0,
        "limit": limit,
        "offset": offset,
        "planned_count": len(planned),
        "planned": planned,
    }
    if extra:
        payload.update(extra)
    return payload


def _summary_base(
    *,
    stage: str,
    source_id: str,
    limit: int,
    offset: int,
    dry_run: bool,
    pending_total: int,
) -> dict[str, Any]:
    return {
        "stage": stage,
        "source_id": source_id,
        "dry_run": dry_run,
        "status": "ok",
        "writes": 0,
        "network_requests": 0,
        "limit": limit,
        "offset": offset,
        "pending_count": pending_total,
        "processed_count": 0,
        "skipped_count": 0,
        "blocked_count": 0,
        "failed_count": 0,
        "rejected_count": 0,
        "has_more": False,
        "results": [],
        "rejected": [],
        "errors": [],
    }


# ---------------------------------------------------------------------------
# Stage 1: discovery


def run_discovery(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    fetcher: SafeFetcher | None = None,
    adapter: SourceAdapter | None = None,
    clock: Callable[[], Any] | None = None,
    limit: int | None = None,
    offset: int = 0,
    batch_size: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    reset_pause: bool = False,
    only_episode: str | None = None,
    base_dir: Path = ROOT,
) -> dict[str, Any]:
    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    effective_limit = _effective_limit(limit, batch_size)
    paused_state, reset_info = _check_paused(store, source_id, reset_pause=reset_pause, dry_run=dry_run)
    if paused_state is not None:
        return {
            "stage": "discovery",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "paused",
            "writes": 0,
            "network_requests": 0,
            "paused": paused_state,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
        }
    try:
        adapter = adapter or get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {
            "stage": "discovery",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    if dry_run:
        registry_episodes = sorted(
            (
                episode.get("episode_id"),
                episode.get("episode_url"),
            )
            for episode in load_source_episodes(source, base_dir=base_dir)
            if isinstance(episode.get("episode_id"), str)
        )
        planned = [
            {
                "episode_id": episode_id,
                "action": "would_discover_and_checkpoint",
                "episode_url": episode_url,
            }
            for episode_id, episode_url in registry_episodes[offset:offset + effective_limit]
        ]
        podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
        would_fetch = [
            url
            for url in (podcast.get("rss_feed_url"), podcast.get("official_website"))
            if isinstance(url, str) and url
        ]
        return _dry_run_summary(
            stage="discovery",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            planned=planned,
            extra={
                "would_fetch": would_fetch,
                "would_write": "checkpoints and downloaded metadata responses are not persisted in dry-run",
                "planned_count": len(planned),
            },
        )
    if fetcher is None and adapter.adapter_id == GenericRssHtmlAdapter.adapter_id:
        fetcher = SafeFetcher(clock=clock)
    fetch_calls_before = fetcher.call_count if fetcher is not None else 0
    try:
        discovery = adapter.discover(source, fetcher, base_dir=base_dir)
    except FetchError as exc:
        error = exc.as_dict()
        if exc.kind in {"auth", "usage_limit"}:
            paused = _pause_source(store, source, "discovery", error, clock)
            return {
                "stage": "discovery",
                "source_id": source_id,
                "dry_run": dry_run,
                "status": "paused",
                "paused": paused,
                "error": error,
                "limit": effective_limit,
                "offset": offset,
                "network_requests": 0,
                "processed_count": 0,
                "skipped_count": 0,
                "has_more": False,
                "results": [],
                "errors": [error],
            }
        _save_source_error(store, source, "discovery", error, clock)
        return {
            "stage": "discovery",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "network_requests": 0,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    except (AdapterError, SecurityError) as exc:
        error = _error_from_exception(exc)
        _save_source_error(store, source, "discovery", error, clock)
        return {
            "stage": "discovery",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "network_requests": 0,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    fetch_calls = fetcher.call_count - fetch_calls_before if fetcher is not None else 0
    existing_episodes = list(_base_episodes(source, store, base_dir=base_dir, include_verification=True).values())
    candidates: list[dict[str, Any]] = []
    rejected_items = list(discovery.rejected)
    if only_episode is not None:
        # Filter candidates after identity reconciliation because IDs are stable.
        pass
    prepared: list[dict[str, Any]] = []
    for candidate in discovery.episodes:
        try:
            updated, episode_id, changed = _merge_discovery_episode(
                source=source,
                candidate=candidate,
                existing_episodes=existing_episodes,
            )
        except (AdapterError, SecurityError) as exc:
            error = _error_from_exception(exc)
            rejected_items.append({
                "code": error.get("code"),
                "message": error.get("message"),
                "episode_url": candidate.get("episode_url"),
            })
            continue
        if updated not in existing_episodes:
            existing_episodes.append(updated)
        fp = _discovery_fingerprint(candidate, source_id=source_id, adapter=adapter)
        plan = _plan_for(store, source_id, "discovery", episode_id, fp, force=force)
        prepared.append({
            "candidate": candidate,
            "episode": updated,
            "episode_id": episode_id,
            "fingerprint": fp,
            "plan": plan,
            "changed": changed,
        })
    prepared.sort(key=lambda item: str(item["episode_id"]))
    if only_episode is not None:
        prepared = [item for item in prepared if item["episode_id"] == only_episode]
    skipped_entries = [item for item in prepared if item["plan"]["skip"]]
    pending_entries = [item for item in prepared if not item["plan"]["skip"]]
    selected = pending_entries[offset:offset + effective_limit]
    has_more = len(pending_entries) > offset + effective_limit
    summary = _summary_base(
        stage="discovery",
        source_id=source_id,
        limit=effective_limit,
        offset=offset,
        dry_run=dry_run,
        pending_total=len(pending_entries),
    )
    summary["network_requests"] = fetch_calls
    summary["skipped_count"] = len(skipped_entries)
    summary["target_count"] = len(prepared)
    summary["rejected"] = rejected_items
    summary["rejected_count"] = len(rejected_items)
    summary["fetched_urls"] = list(discovery.fetched_urls)
    summary["has_more"] = has_more
    if reset_info:
        summary["pause_reset"] = reset_info
    parser_version = f"{adapter.adapter_id}/{adapter.version}"
    for item in selected:
        plan = item["plan"]
        existing = plan.get("existing") or {}
        checkpoint = _checkpoint_payload(
            stage="discovery",
            source_id=source_id,
            episode_id=item["episode_id"],
            revision=plan["revision"],
            input_fingerprint=item["fingerprint"],
            parser_version=parser_version,
            status="complete",
            output=item["episode"],
            details={
                "identity_changed": item["changed"],
                "candidate_keys": sorted(item["candidate"].keys()),
                "rejected_count": len(rejected_items),
            },
            error=None,
            prior_attempts=list(plan.get("attempts") or []),
            prior_created_at=existing.get("created_at"),
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        summary["writes"] += 1
        summary["processed_count"] += 1
        summary["results"].append({
            "episode_id": item["episode_id"],
            "status": "complete",
            "revision": plan["revision"],
            "checkpoint": _relative_path(store, path),
            "identity_changed": item["changed"],
        })
    if summary["processed_count"] > 0 and summary["failed_count"] == 0:
        _clear_previous_error(store, source_id)
    return summary


# ---------------------------------------------------------------------------
# Stage 2: metadata verification


def run_verification(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    fetcher: SafeFetcher | None = None,
    adapter: SourceAdapter | None = None,
    clock: Callable[[], Any] | None = None,
    limit: int | None = None,
    offset: int = 0,
    batch_size: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    reset_pause: bool = False,
    only_episode: str | None = None,
    base_dir: Path = ROOT,
) -> dict[str, Any]:
    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    effective_limit = _effective_limit(limit, batch_size)
    paused_state, reset_info = _check_paused(store, source_id, reset_pause=reset_pause, dry_run=dry_run)
    if paused_state is not None:
        return {
            "stage": "verification",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "paused",
            "writes": 0,
            "network_requests": 0,
            "paused": paused_state,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
        }
    try:
        adapter = adapter or get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {
            "stage": "verification",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    base_episodes = _verification_base_episodes(source, store, base_dir=base_dir, only_episode=only_episode)
    prepared: list[dict[str, Any]] = []
    for episode_id in sorted(base_episodes):
        episode = base_episodes[episode_id]
        fp = _verification_fingerprint(episode, source=source, adapter=adapter)
        plan = _plan_for(store, source_id, "verification", episode_id, fp, force=force)
        prepared.append({"episode": episode, "episode_id": episode_id, "fingerprint": fp, "plan": plan})
    if dry_run:
        pending = [item for item in prepared if not item["plan"]["skip"]]
        selected = pending[offset:offset + effective_limit]
        planned = [
            {
                "episode_id": item["episode_id"],
                "action": "would_verify_metadata",
                "verification_url": item["episode"].get("episode_url"),
                "revision": item["plan"]["revision"],
            }
            for item in selected
        ]
        return _dry_run_summary(
            stage="verification",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            planned=planned,
            extra={
                "skipped_count": len(prepared) - len(pending),
                "has_more": len(pending) > offset + effective_limit,
            },
        )
    if fetcher is None and adapter.adapter_id == GenericRssHtmlAdapter.adapter_id:
        fetcher = SafeFetcher(clock=clock)
    pending = [item for item in prepared if not item["plan"]["skip"]]
    selected = pending[offset:offset + effective_limit]
    summary = _summary_base(
        stage="verification",
        source_id=source_id,
        limit=effective_limit,
        offset=offset,
        dry_run=dry_run,
        pending_total=len(pending),
    )
    summary["skipped_count"] = len(prepared) - len(pending)
    summary["target_count"] = len(prepared)
    summary["has_more"] = len(pending) > offset + effective_limit
    if reset_info:
        summary["pause_reset"] = reset_info
    parser_version = f"{adapter.adapter_id}/{adapter.version}"
    fetch_calls_before = fetcher.call_count if fetcher is not None else 0
    stopped_paused = False
    for item in selected:
        plan = item["plan"]
        existing = plan.get("existing") or {}
        episode_id = item["episode_id"]
        try:
            result = adapter.verify_metadata(source, item["episode"], fetcher, clock=clock)
        except FetchError as exc:
            error = exc.as_dict()
            status = "paused" if exc.kind in {"auth", "usage_limit"} else "failed"
            checkpoint = _checkpoint_payload(
                stage="verification",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status=status,
                output=None,
                details={},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["results"].append({
                "episode_id": episode_id,
                "status": status,
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            summary["failed_count"] += 1
            summary["errors"].append(error)
            if status == "paused":
                paused = _pause_source(store, source, "verification", error, clock)
                summary["paused"] = paused
                summary["status"] = "paused"
                stopped_paused = True
                break
            continue
        except (AdapterError, SecurityError) as exc:
            error = _error_from_exception(exc)
            checkpoint = _checkpoint_payload(
                stage="verification",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status="failed",
                output=None,
                details={},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            summary["failed_count"] += 1
            summary["errors"].append(error)
            continue
        output_episode = result["episode"]
        details = {
            key: result.get(key)
            for key in (
                "metadata_verification_status", "matched_fields", "verified_fields",
                "conflicts", "verification_sources", "fetched_url", "requested_url",
                "redirects", "retrieval_time", "http_status", "read_only",
            )
            if key in result
        }
        checkpoint = _checkpoint_payload(
            stage="verification",
            source_id=source_id,
            episode_id=episode_id,
            revision=plan["revision"],
            input_fingerprint=item["fingerprint"],
            parser_version=parser_version,
            status="complete",
            output=output_episode,
            details=details,
            error=None,
            prior_attempts=list(plan.get("attempts") or []),
            prior_created_at=existing.get("created_at"),
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        summary["writes"] += 1
        summary["processed_count"] += 1
        summary["results"].append({
            "episode_id": episode_id,
            "status": "complete",
            "revision": plan["revision"],
            "checkpoint": _relative_path(store, path),
            "metadata_verification_status": result.get("metadata_verification_status"),
            "conflicts": result.get("conflicts") or [],
        })
    if fetcher is not None:
        summary["network_requests"] = fetcher.call_count - fetch_calls_before
    if summary["failed_count"] and not stopped_paused:
        summary["status"] = "error"
    if summary["processed_count"] > 0 and not summary["failed_count"]:
        _clear_previous_error(store, source_id)
    return summary


# ---------------------------------------------------------------------------
# Stage 3: authorized acquisition


def _authorization_blocker(
    source: Mapping[str, Any],
    *,
    dimension: str,
) -> dict[str, Any] | None:
    decision = _rights_snapshot(source, dimension)
    if decision.get("status") == "granted":
        return None
    return _stage_error(
        "ACQUISITION_NOT_AUTHORIZED" if dimension == "acquisition" else "PROCESSING_NOT_AUTHORIZED",
        f"{dimension.capitalize()} authorization is not granted; no request is made.",
        rights_dimension=dimension,
        rights_status=decision.get("status"),
        evidence_ref=decision.get("evidence_ref"),
    )


def run_acquisition(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    fetcher: SafeFetcher | None = None,
    adapter: SourceAdapter | None = None,
    clock: Callable[[], Any] | None = None,
    limit: int | None = None,
    offset: int = 0,
    batch_size: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    reset_pause: bool = False,
    only_episode: str | None = None,
    base_dir: Path = ROOT,
) -> dict[str, Any]:
    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    effective_limit = _effective_limit(limit, batch_size)
    paused_state, reset_info = _check_paused(store, source_id, reset_pause=reset_pause, dry_run=dry_run)
    if paused_state is not None:
        return {
            "stage": "acquisition",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "paused",
            "writes": 0,
            "network_requests": 0,
            "paused": paused_state,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
        }
    try:
        adapter = adapter or get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {
            "stage": "acquisition",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    base_episodes = _base_episodes(source, store, base_dir=base_dir, include_verification=True, only_episode=only_episode)
    auth_blocker = _authorization_blocker(source, dimension="acquisition")
    prepared: list[dict[str, Any]] = []
    for episode_id in sorted(base_episodes):
        episode = base_episodes[episode_id]
        fp = _acquisition_fingerprint(episode, source=source, adapter=adapter)
        plan = _plan_for(
            store,
            source_id,
            "acquisition",
            episode_id,
            fp,
            force=force,
            terminal_statuses=("blocked",),
        )
        prepared.append({
            "episode": episode,
            "episode_id": episode_id,
            "fingerprint": fp,
            "plan": plan,
        })
    if dry_run:
        pending = [item for item in prepared if not item["plan"]["skip"] and not item["plan"].get("terminal_skip")]
        selected = pending[offset:offset + effective_limit]
        planned = []
        for item in selected:
            transcript = item["episode"].get("transcript") if isinstance(item["episode"].get("transcript"), Mapping) else {}
            if auth_blocker:
                action = "blocked_acquisition_not_authorized"
                error = auth_blocker
            elif not transcript.get("official_url"):
                action = "blocked_no_official_transcript_reference"
                error = _stage_error("NO_OFFICIAL_TRANSCRIPT_REFERENCE", "Episode has no official transcript reference.")
            else:
                action = "would_acquire_transcript"
                error = None
            plan_entry: dict[str, Any] = {
                "episode_id": item["episode_id"],
                "action": action,
                "transcript_url": transcript.get("official_url"),
                "revision": item["plan"]["revision"],
            }
            if error:
                plan_entry["error"] = error
            planned.append(plan_entry)
        return _dry_run_summary(
            stage="acquisition",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            planned=planned,
            extra={
                "status": "blocked" if auth_blocker else "dry_run",
                "blocked_reason": auth_blocker,
                "skipped_count": len(prepared) - len(pending),
                "has_more": len(pending) > offset + effective_limit,
            },
        )

    # Authorization is checked before any network request. Missing acquisition
    # rights always produce zero network requests and a machine-readable reason.
    if auth_blocker is not None:
        if only_episode is not None:
            targets = prepared
        else:
            targets = prepared
        pending = [item for item in targets if not item["plan"]["skip"] and not item["plan"].get("terminal_skip")]
        selected = pending[offset:offset + effective_limit]
        summary = _summary_base(
            stage="acquisition",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            dry_run=False,
            pending_total=len(pending),
        )
        summary["status"] = "blocked"
        summary["blocked_reason"] = auth_blocker
        summary["errors"].append(auth_blocker)
        summary["skipped_count"] = len(prepared) - len(pending)
        summary["target_count"] = len(prepared)
        summary["has_more"] = len(pending) > offset + effective_limit
        for item in selected:
            plan = item["plan"]
            existing = plan.get("existing") or {}
            checkpoint = _checkpoint_payload(
                stage="acquisition",
                source_id=source_id,
                episode_id=item["episode_id"],
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=f"{adapter.adapter_id}/{adapter.version}",
                status="blocked",
                output=None,
                details={"blocked_reason": auth_blocker},
                error=auth_blocker,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["blocked_count"] += 1
            summary["results"].append({
                "episode_id": item["episode_id"],
                "status": "blocked",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": auth_blocker,
            })
        if not selected and summary["target_count"] == 0:
            _save_source_blocked(store, source, "acquisition", auth_blocker, clock)
        return summary

    if fetcher is None:
        fetcher = SafeFetcher(clock=clock)
    pending = [item for item in prepared if not item["plan"]["skip"] and not item["plan"].get("terminal_skip")]
    selected = pending[offset:offset + effective_limit]
    summary = _summary_base(
        stage="acquisition",
        source_id=source_id,
        limit=effective_limit,
        offset=offset,
        dry_run=False,
        pending_total=len(pending),
    )
    summary["skipped_count"] = len(prepared) - len(pending)
    summary["target_count"] = len(prepared)
    summary["has_more"] = len(pending) > offset + effective_limit
    if reset_info:
        summary["pause_reset"] = reset_info
    parser_version = f"{adapter.adapter_id}/{adapter.version}"
    fetch_calls_before = fetcher.call_count
    stopped_paused = False
    for item in selected:
        plan = item["plan"]
        existing = plan.get("existing") or {}
        episode_id = item["episode_id"]
        base_episode = item["episode"]
        transcript = base_episode.get("transcript") if isinstance(base_episode.get("transcript"), Mapping) else {}
        transcript_url = transcript.get("official_url")
        blocked_error: dict[str, Any] | None = None
        if not transcript_url:
            blocked_error = _stage_error(
                "NO_OFFICIAL_TRANSCRIPT_REFERENCE",
                "Episode has no official transcript reference; no request is made.",
            )
        else:
            try:
                validated_transcript_url = validate_url(transcript_url, list(source.get("official_hosts") or []))
            except SecurityError as exc:
                blocked_error = _error_from_exception(exc)
                validated_transcript_url = None
        if blocked_error is not None:
            checkpoint = _checkpoint_payload(
                stage="acquisition",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status="blocked",
                output=None,
                details={"blocked_reason": blocked_error},
                error=blocked_error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["blocked_count"] += 1
            summary["errors"].append(blocked_error)
            summary["blocked_reason"] = summary.get("blocked_reason") or blocked_error
            summary["results"].append({
                "episode_id": episode_id,
                "status": "blocked",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": blocked_error,
            })
            continue
        try:
            fetch_result = fetcher.fetch(
                validated_transcript_url,
                allowed_hosts=list(source.get("official_hosts") or []),
                allowed_content_types=ACQUISITION_CONTENT_TYPES,
            )
        except (FetchError, SecurityError, AdapterError) as exc:
            if isinstance(exc, FetchError):
                error = exc.as_dict()
                error_kind = exc.kind
            else:
                error = _error_from_exception(exc)
                error_kind = "unsafe" if isinstance(exc, SecurityError) else "parse"
            status = "paused" if error_kind in {"auth", "usage_limit"} else "failed"
            checkpoint = _checkpoint_payload(
                stage="acquisition",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status=status,
                output=None,
                details={},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["results"].append({
                "episode_id": episode_id,
                "status": status,
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            summary["failed_count"] += 1
            summary["errors"].append(error)
            if status == "paused":
                paused = _pause_source(store, source, "acquisition", error, clock)
                summary["paused"] = paused
                summary["status"] = "paused"
                stopped_paused = True
                break
            continue
        if not fetch_result.body:
            error = _stage_error("TRANSCRIPT_EMPTY", "Downloaded transcript is empty.")
            checkpoint = _checkpoint_payload(
                stage="acquisition",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status="failed",
                output=None,
                details={},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        checksum = sha256_bytes(fetch_result.body)
        cache_entry = {
            "entry_id": canonical_sha256({
                "source_id": source_id,
                "episode_id": episode_id,
                "origin_url": fetch_result.final_url,
                "checksum_sha256": checksum,
            }),
            "source_id": source_id,
            "episode_id": episode_id,
            "requested_url": fetch_result.requested_url,
            "origin_url": fetch_result.final_url,
            "final_url": fetch_result.final_url,
            "redirects": list(fetch_result.redirects),
            "retrieval_time": fetch_result.retrieval_time,
            "http_status": fetch_result.status,
            "content_type": fetch_result.content_type,
            "byte_size": fetch_result.byte_size,
            "checksum_sha256": checksum,
            "cache_relpath": f"cache/{source_id}/blobs/{checksum}.bin",
            "rights_decision_reference": _rights_snapshot(source, "acquisition"),
            "retrieval_provenance": {
                "requested_url": fetch_result.requested_url,
                "final_url": fetch_result.final_url,
                "redirects": list(fetch_result.redirects),
                "retrieved_at": fetch_result.retrieval_time,
                "http_status": fetch_result.status,
                "content_type": fetch_result.content_type,
                "byte_size": fetch_result.byte_size,
                "checksum_sha256": checksum,
                "adapter": f"{adapter.adapter_id}/{adapter.version}",
                "fetcher": "SafeFetcher/1.0",
            },
        }
        blob_path = store.write_cache_blob(source_id, checksum, fetch_result.body)
        manifest = store.load_cache_manifest(source_id)
        entries = [dict(entry) for entry in manifest.get("entries") or [] if isinstance(entry, Mapping)]
        replaced = False
        for index, entry in enumerate(entries):
            if entry.get("entry_id") == cache_entry["entry_id"]:
                entries[index] = cache_entry
                replaced = True
                break
        if not replaced:
            entries.append(cache_entry)
        manifest.update({
            "schema_version": STATE_SCHEMA_VERSION,
            "source_id": source_id,
            "entries": entries,
            "updated_at": _clock_iso(clock),
        })
        store.save_cache_manifest(source_id, manifest)
        updated_episode = dict(base_episode)
        updated_transcript = dict(transcript)
        changed = updated_transcript.get("availability") != "accessible"
        updated_transcript["availability"] = "accessible"
        updated_episode["transcript"] = updated_transcript
        if changed:
            updated_episode["revision"] = int(base_episode.get("revision") or 1) + 1
        updated_episode["source_record_sha256"] = episode_fingerprint(updated_episode)
        validation_errors = validate_episode(updated_episode, source=source)
        if validation_errors:
            error = _stage_error(
                "EPISODE_VALIDATION_FAILED",
                "Acquired episode failed structural validation.",
                errors=validation_errors,
            )
            checkpoint = _checkpoint_payload(
                stage="acquisition",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version,
                status="failed",
                output=None,
                details={},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        details = {
            "cache_entry_id": cache_entry["entry_id"],
            "checksum_sha256": checksum,
            "transcript_sha256": checksum,
            "transcript_url": validated_transcript_url,
            "origin_url": cache_entry["origin_url"],
            "requested_url": cache_entry["requested_url"],
            "final_url": cache_entry["final_url"],
            "redirects": cache_entry["redirects"],
            "retrieval_time": cache_entry["retrieval_time"],
            "http_status": cache_entry["http_status"],
            "content_type": cache_entry["content_type"],
            "byte_size": cache_entry["byte_size"],
            "cache_relpath": cache_entry["cache_relpath"],
            "rights_decision_reference": cache_entry["rights_decision_reference"],
        }
        checkpoint = _checkpoint_payload(
            stage="acquisition",
            source_id=source_id,
            episode_id=episode_id,
            revision=plan["revision"],
            input_fingerprint=item["fingerprint"],
            parser_version=parser_version,
            status="complete",
            output=updated_episode,
            details=details,
            error=None,
            prior_attempts=list(plan.get("attempts") or []),
            prior_created_at=existing.get("created_at"),
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        summary["writes"] += 3  # cache blob + cache manifest + checkpoint
        summary["processed_count"] += 1
        summary["results"].append({
            "episode_id": episode_id,
            "status": "complete",
            "revision": plan["revision"],
            "checkpoint": _relative_path(store, path),
            "blob": _relative_path(store, blob_path),
            "checksum_sha256": checksum,
            "transcript_sha256": checksum,
            "http_status": fetch_result.status,
            "redirects": list(fetch_result.redirects),
        })
    summary["network_requests"] = fetcher.call_count - fetch_calls_before
    if summary["failed_count"] and not stopped_paused:
        summary["status"] = "error"
    elif summary["blocked_count"] > 0 and summary["processed_count"] == 0:
        summary["status"] = "blocked"
    if summary["processed_count"] > 0 and not summary["failed_count"]:
        _clear_previous_error(store, source_id)
    return summary


# ---------------------------------------------------------------------------
# Authorized operator-assisted local transcript import

LOCAL_IMPORT_DIRNAME = "imports"
LOCAL_IMPORT_CONTENT_TYPES = {
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".vtt": "text/vtt",
    ".srt": "application/x-subrip",
    ".pdf": "application/pdf",
}


def _clean_import_text(value: Any, *, limit: int = 200) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or any(ord(ch) < 0x20 for ch in value):
        return None
    return text[:limit]


def _local_import_content_type(path: Path, declared: str | None) -> str:
    normalized = None
    if isinstance(declared, str) and declared.strip():
        normalized = declared.split(";", 1)[0].strip().lower()
        if normalized == "application/x-pdf":
            normalized = "application/pdf"
        if normalized not in ACQUISITION_CONTENT_TYPES:
            raise AdapterError(
                "TRANSCRIPT_UNSUPPORTED",
                "Local import content type is not supported.",
                content_type=normalized,
            )
    inferred = LOCAL_IMPORT_CONTENT_TYPES.get(path.suffix.lower())
    if normalized is not None:
        if inferred is not None and normalized != inferred:
            raise AdapterError(
                "TRANSCRIPT_UNSUPPORTED",
                "Declared content type does not match the local import file extension.",
                content_type=normalized,
                extension=path.suffix.lower(),
            )
        return normalized
    if inferred is None:
        raise AdapterError(
            "TRANSCRIPT_UNSUPPORTED",
            "Local import file extension is not supported.",
            extension=path.suffix.lower() or None,
        )
    return inferred


def _resolve_local_import_path(store: StateStore, source_id: str, file_path: Any) -> Path:
    if not isinstance(file_path, (str, Path)) or not str(file_path).strip():
        raise AdapterError("LOCAL_IMPORT_PATH_REQUIRED", "A local import file path is required.")
    import_dir = store.root / LOCAL_IMPORT_DIRNAME / source_id
    if import_dir.is_symlink():
        raise AdapterError("LOCAL_IMPORT_PATH_UNSAFE", "The local import directory must not be a symlink.")
    resolved_dir = import_dir.resolve()
    candidate = Path(file_path).expanduser()
    if not candidate.is_absolute():
        candidate = store.root / candidate
    if candidate.is_symlink():
        raise AdapterError("LOCAL_IMPORT_PATH_UNSAFE", "The local import file must not be a symlink.")
    resolved = candidate.resolve()
    if resolved != resolved_dir and resolved_dir not in resolved.parents:
        raise AdapterError(
            "LOCAL_IMPORT_PATH_UNSAFE",
            "Local import files must be stored inside the private imports directory for this source.",
            required_directory=f"{LOCAL_IMPORT_DIRNAME}/{source_id}",
        )
    if not resolved.is_file():
        raise AdapterError("LOCAL_IMPORT_FILE_MISSING", "Local import file does not exist.")
    return resolved


def run_local_import(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    episode_id: str,
    file_path: str | Path,
    clock: Callable[[], Any] | None = None,
    content_type: str | None = None,
    provider: str | None = None,
    provider_reference: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    base_dir: Path = ROOT,
) -> dict[str, Any]:
    """Import an authorized operator-supplied local transcript file.

    The import reuses the PRI3 acquisition checkpoint contract so the existing
    normalization stage consumes the result unchanged. Authorized bytes are
    copied into the ignored local cache with checksum, content type, rights
    decision reference, and explicit local-import provenance. Missing
    acquisition rights block the import with zero transcript writes. Unchanged
    files are idempotent and create no new revision. Changed files create a new
    acquisition revision and keep earlier revisions and cache blobs.
    """

    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    base_summary: dict[str, Any] = {
        "stage": "acquisition",
        "method": "operator_local_import",
        "source_id": source_id,
        "dry_run": dry_run,
        "network_requests": 0,
        "writes": 0,
        "processed_count": 0,
        "skipped_count": 0,
        "blocked_count": 0,
        "failed_count": 0,
        "results": [],
        "errors": [],
    }
    try:
        adapter = get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    base_episodes = _base_episodes(
        source,
        store,
        base_dir=base_dir,
        include_verification=True,
        only_episode=episode_id,
    )
    episode = base_episodes.get(episode_id)
    if episode is None:
        error = _stage_error(
            "EPISODE_UNKNOWN",
            "Episode is not present in the source catalogue.",
            episode_id=episode_id,
        )
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    auth_blocker = _authorization_blocker(source, dimension="acquisition")
    transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
    official_reference = transcript.get("official_url") or episode.get("episode_url")
    try:
        origin_url = validate_url(official_reference, list(source.get("official_hosts") or []))
    except SecurityError as exc:
        error = _error_from_exception(exc)
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    provider_label = "unspecified" if provider is None else _clean_import_text(provider)
    provider_ref = None if provider_reference is None else _clean_import_text(provider_reference, limit=500)
    if provider is not None and provider_label is None:
        error = _stage_error(
            "LOCAL_IMPORT_PROVIDER_INVALID",
            "Provider must be a short single-line string.",
        )
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    if provider_reference is not None and provider_ref is None:
        error = _stage_error(
            "LOCAL_IMPORT_PROVIDER_REFERENCE_INVALID",
            "Provider reference must be a short single-line string.",
        )
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    if dry_run:
        resolved_type = None
        checksum = None
        if auth_blocker is None:
            try:
                resolved_path = _resolve_local_import_path(store, source_id, file_path)
                resolved_type = _local_import_content_type(resolved_path, content_type)
            except AdapterError as exc:
                error = exc.as_dict()
                return {**base_summary, "status": "error", "error": error, "errors": [error]}
            byte_size = resolved_path.stat().st_size
            if byte_size > DEFAULT_MAX_TRANSCRIPT_BYTES:
                error = _stage_error(
                    "FETCH_RESPONSE_TOO_LARGE",
                    "Local import exceeds the transcript byte limit.",
                    byte_size=byte_size,
                    max_bytes=DEFAULT_MAX_TRANSCRIPT_BYTES,
                )
                return {**base_summary, "status": "error", "error": error, "errors": [error]}
            raw_bytes = resolved_path.read_bytes()
            if not raw_bytes.strip():
                error = _stage_error("TRANSCRIPT_EMPTY", "Local import file is empty.")
                return {**base_summary, "status": "error", "error": error, "errors": [error]}
            checksum = sha256_bytes(raw_bytes)
        plan_entry: dict[str, Any] = {
            "episode_id": episode_id,
            "action": "blocked_acquisition_not_authorized" if auth_blocker else "would_import_local_transcript",
            "origin_url": origin_url,
            "content_type": resolved_type,
            "checksum_sha256": checksum,
            "provider": provider_label,
            "provider_reference": provider_ref,
        }
        if auth_blocker:
            plan_entry["error"] = auth_blocker
        return {
            **base_summary,
            "status": "blocked" if auth_blocker else "dry_run",
            "blocked_reason": auth_blocker,
            "target_count": 1,
            "pending_total": 0 if auth_blocker else 1,
            "has_more": False,
            "planned": [plan_entry],
        }
    parser_version = f"{adapter.adapter_id}/{adapter.version}"
    fp = _acquisition_fingerprint(episode, source=source, adapter=adapter)
    latest_checkpoint = store.latest_checkpoint(source_id, "acquisition", episode_id)
    if auth_blocker is not None:
        revision = int((latest_checkpoint or {}).get("revision") or 0) + 1
        checkpoint = _checkpoint_payload(
            stage="acquisition",
            source_id=source_id,
            episode_id=episode_id,
            revision=revision,
            input_fingerprint=fp,
            parser_version=parser_version,
            status="blocked",
            output=None,
            details={"blocked_reason": auth_blocker, "method": "operator_local_import"},
            error=auth_blocker,
            prior_attempts=[],
            prior_created_at=(latest_checkpoint or {}).get("created_at"),
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        return {
            **base_summary,
            "status": "blocked",
            "blocked_reason": auth_blocker,
            "writes": 1,
            "blocked_count": 1,
            "target_count": 1,
            "results": [{
                "episode_id": episode_id,
                "status": "blocked",
                "revision": revision,
                "checkpoint": _relative_path(store, path),
                "error": auth_blocker,
            }],
        }
    try:
        resolved_path = _resolve_local_import_path(store, source_id, file_path)
        resolved_type = _local_import_content_type(resolved_path, content_type)
    except AdapterError as exc:
        error = exc.as_dict()
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    byte_size = resolved_path.stat().st_size
    if byte_size > DEFAULT_MAX_TRANSCRIPT_BYTES:
        error = _stage_error(
            "FETCH_RESPONSE_TOO_LARGE",
            "Local import exceeds the transcript byte limit.",
            byte_size=byte_size,
            max_bytes=DEFAULT_MAX_TRANSCRIPT_BYTES,
        )
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    raw_bytes = resolved_path.read_bytes()
    if not raw_bytes.strip():
        error = _stage_error("TRANSCRIPT_EMPTY", "Local import file is empty.")
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    checksum = sha256_bytes(raw_bytes)
    latest_complete = store.latest_checkpoint(source_id, "acquisition", episode_id, status="complete")
    latest_entry = None
    if latest_complete is not None:
        latest_entry, _manifest = _read_manifest_entry_for_checkpoint(store, source_id, latest_complete, episode_id)
    same_import = bool(
        latest_complete is not None
        and latest_entry is not None
        and latest_entry.get("checksum_sha256") == checksum
        and latest_entry.get("content_type") == resolved_type
        and latest_entry.get("origin_url") == origin_url
        and isinstance(latest_entry.get("local_import"), Mapping)
        and latest_entry["local_import"].get("provider") == provider_label
        and latest_entry["local_import"].get("provider_reference") == provider_ref
    )
    if same_import and not force:
        return {
            **base_summary,
            "status": "ok",
            "target_count": 1,
            "skipped_count": 1,
            "results": [{
                "episode_id": episode_id,
                "status": "unchanged",
                "revision": int(latest_complete.get("revision") or 1),
                "checksum_sha256": checksum,
                "transcript_sha256": checksum,
                "provider": provider_label,
                "provider_reference": provider_ref,
                "writes": 0,
            }],
        }
    if force or (latest_checkpoint is not None and latest_checkpoint.get("status") == "complete" and latest_checkpoint.get("input_fingerprint") == fp):
        revision = int((latest_checkpoint or {}).get("revision") or 0) + 1
    elif latest_checkpoint is None:
        revision = 1
    elif latest_checkpoint.get("input_fingerprint") == fp:
        revision = int(latest_checkpoint.get("revision") or 1)
    else:
        revision = int(latest_checkpoint.get("revision") or 0) + 1
    now_iso = _clock_iso(clock)
    cache_entry = {
        "entry_id": canonical_sha256({
            "source_id": source_id,
            "episode_id": episode_id,
            "origin_url": origin_url,
            "checksum_sha256": checksum,
        }),
        "source_id": source_id,
        "episode_id": episode_id,
        "requested_url": origin_url,
        "origin_url": origin_url,
        "final_url": origin_url,
        "redirects": [],
        "retrieval_time": now_iso,
        "http_status": None,
        "content_type": resolved_type,
        "byte_size": len(raw_bytes),
        "checksum_sha256": checksum,
        "cache_relpath": f"cache/{source_id}/blobs/{checksum}.bin",
        "rights_decision_reference": _rights_snapshot(source, "acquisition"),
        "acquisition_method": "operator_local_import",
        "local_import": {
            "file_name": resolved_path.name,
            "import_relpath": _relative_path(store, resolved_path),
            "checksum_sha256": checksum,
            "imported_at": now_iso,
            "content_type": resolved_type,
            "provider": provider_label,
            "provider_reference": provider_ref,
            "operator_supplied": True,
        },
        "retrieval_provenance": {
            "method": "operator_local_import",
            "origin_url": origin_url,
            "file_name": resolved_path.name,
            "provider": provider_label,
            "provider_reference": provider_ref,
            "network_request": False,
            "note": "Authorized transcript bytes were supplied locally by the operator. No network request was made.",
        },
    }
    updated_episode = dict(episode)
    updated_transcript = dict(transcript)
    changed = updated_transcript.get("availability") != "accessible"
    updated_transcript["availability"] = "accessible"
    updated_episode["transcript"] = updated_transcript
    if changed:
        updated_episode["revision"] = int(episode.get("revision") or 1) + 1
    updated_episode["source_record_sha256"] = episode_fingerprint(updated_episode)
    validation_errors = validate_episode(updated_episode, source=source)
    if validation_errors:
        error = _stage_error(
            "EPISODE_VALIDATION_FAILED",
            "Imported episode failed structural validation.",
            errors=validation_errors,
        )
        return {**base_summary, "status": "error", "error": error, "errors": [error]}
    blob_path = store.write_cache_blob(source_id, checksum, raw_bytes)
    manifest = store.load_cache_manifest(source_id)
    entries = [dict(entry) for entry in manifest.get("entries") or [] if isinstance(entry, Mapping)]
    replaced = False
    for index, entry in enumerate(entries):
        if entry.get("entry_id") == cache_entry["entry_id"]:
            entries[index] = cache_entry
            replaced = True
            break
    if not replaced:
        entries.append(cache_entry)
    manifest.update({
        "schema_version": STATE_SCHEMA_VERSION,
        "source_id": source_id,
        "entries": entries,
        "updated_at": now_iso,
    })
    store.save_cache_manifest(source_id, manifest)
    details = {
        "cache_entry_id": cache_entry["entry_id"],
        "checksum_sha256": checksum,
        "transcript_sha256": checksum,
        "origin_url": origin_url,
        "requested_url": origin_url,
        "final_url": origin_url,
        "redirects": [],
        "retrieval_time": now_iso,
        "http_status": None,
        "content_type": resolved_type,
        "byte_size": len(raw_bytes),
        "cache_relpath": cache_entry["cache_relpath"],
        "rights_decision_reference": cache_entry["rights_decision_reference"],
        "acquisition_method": "operator_local_import",
        "provider": provider_label,
        "provider_reference": provider_ref,
    }
    checkpoint = _checkpoint_payload(
        stage="acquisition",
        source_id=source_id,
        episode_id=episode_id,
        revision=revision,
        input_fingerprint=fp,
        parser_version=parser_version,
        status="complete",
        output=updated_episode,
        details=details,
        error=None,
        prior_attempts=[],
        prior_created_at=(latest_checkpoint or {}).get("created_at"),
        clock=clock,
        source_revision=source.get("revision"),
    )
    path = store.write_checkpoint(checkpoint)
    return {
        **base_summary,
        "status": "ok",
        "writes": 3,
        "processed_count": 1,
        "target_count": 1,
        "results": [{
            "episode_id": episode_id,
            "status": "complete",
            "revision": revision,
            "checkpoint": _relative_path(store, path),
            "blob": _relative_path(store, blob_path),
            "checksum_sha256": checksum,
            "transcript_sha256": checksum,
            "content_type": resolved_type,
            "origin_url": origin_url,
            "provider": provider_label,
            "provider_reference": provider_ref,
        }],
    }


# ---------------------------------------------------------------------------
# Bounded same-URL refresh and checksum revalidation


def run_refresh(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    fetcher: SafeFetcher | None = None,
    adapter: SourceAdapter | None = None,
    clock: Callable[[], Any] | None = None,
    limit: int | None = None,
    offset: int = 0,
    batch_size: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    reset_pause: bool = False,
    only_episode: str | None = None,
    base_dir: Path = ROOT,
) -> dict[str, Any]:
    """Bounded same-URL transcript refresh with checksum revalidation.

    Existing acquisition checkpoints are re-fetched within the configured
    batch bound. Unchanged bytes perform zero writes and create no new
    revision. Changed bytes create a new acquisition checkpoint revision, keep
    all earlier revisions and normalized documents, keep earlier cache
    entries/blobs, and never alter the source registry revision. Cached blob
    checksums are revalidated against the manifest before any state change.
    """

    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    effective_limit = _effective_limit(limit, batch_size)
    paused_state, reset_info = _check_paused(store, source_id, reset_pause=reset_pause, dry_run=dry_run)
    if paused_state is not None:
        return {
            "stage": "refresh",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "paused",
            "writes": 0,
            "network_requests": 0,
            "paused": paused_state,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "changed_count": 0,
            "unchanged_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
        }
    try:
        adapter = adapter or get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {
            "stage": "refresh",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "changed_count": 0,
            "unchanged_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    base_episodes = _base_episodes(source, store, base_dir=base_dir, include_verification=True, only_episode=only_episode)
    auth_blocker = _authorization_blocker(source, dimension="acquisition")
    prepared: list[dict[str, Any]] = []
    for episode_id in sorted(base_episodes):
        episode = base_episodes[episode_id]
        latest_acquisition = store.latest_checkpoint(source_id, "acquisition", episode_id, status="complete")
        if latest_acquisition is None:
            continue
        fp = _acquisition_fingerprint(episode, source=source, adapter=adapter)
        latest_entry, _manifest = _read_manifest_entry_for_checkpoint(
            store, source_id, latest_acquisition, episode_id
        )
        prepared.append({
            "episode": episode,
            "episode_id": episode_id,
            "fingerprint": fp,
            "acquisition": latest_acquisition,
            "entry": latest_entry,
        })
    pending = prepared
    selected = pending[offset:offset + effective_limit]
    if dry_run:
        planned = []
        for item in selected:
            transcript = item["episode"].get("transcript") if isinstance(item["episode"].get("transcript"), Mapping) else {}
            if auth_blocker:
                action = "blocked_acquisition_not_authorized"
                error = auth_blocker
            elif not transcript.get("official_url"):
                action = "blocked_no_official_transcript_reference"
                error = _stage_error("NO_OFFICIAL_TRANSCRIPT_REFERENCE", "Episode has no official transcript reference.")
            else:
                action = "would_refresh_transcript"
                error = None
            plan_entry: dict[str, Any] = {
                "episode_id": item["episode_id"],
                "action": action,
                "transcript_url": transcript.get("official_url"),
                "revision": int(item["acquisition"].get("revision") or 1),
                "expected_checksum_sha256": (item["entry"] or {}).get("checksum_sha256")
                or (item["acquisition"].get("details") or {}).get("checksum_sha256"),
            }
            if error:
                plan_entry["error"] = error
            planned.append(plan_entry)
        return _dry_run_summary(
            stage="refresh",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            planned=planned,
            extra={
                "status": "blocked" if auth_blocker else "dry_run",
                "blocked_reason": auth_blocker,
                "changed_count": 0,
                "unchanged_count": 0,
                "skipped_count": len(prepared) - len(pending),
                "has_more": len(pending) > offset + effective_limit,
            },
        )
    summary = _summary_base(
        stage="refresh",
        source_id=source_id,
        limit=effective_limit,
        offset=offset,
        dry_run=False,
        pending_total=len(pending),
    )
    summary["changed_count"] = 0
    summary["unchanged_count"] = 0
    summary["skipped_count"] = len(prepared) - len(pending)
    summary["target_count"] = len(prepared)
    summary["has_more"] = len(pending) > offset + effective_limit
    if reset_info:
        summary["pause_reset"] = reset_info
    if auth_blocker is not None:
        summary["status"] = "blocked"
        summary["blocked_reason"] = auth_blocker
        summary["errors"].append(auth_blocker)
        summary["network_requests"] = 0
        return summary
    if fetcher is None:
        fetcher = SafeFetcher(clock=clock)
    parser_version = f"{adapter.adapter_id}/{adapter.version}"
    fetch_calls_before = fetcher.call_count
    stopped_paused = False
    for item in selected:
        episode_id = item["episode_id"]
        base_episode = item["episode"]
        latest_acquisition = item["acquisition"]
        old_checksum = str(
            (latest_acquisition.get("details") or {}).get("checksum_sha256")
            or (item["entry"] or {}).get("checksum_sha256")
            or ""
        )
        transcript = base_episode.get("transcript") if isinstance(base_episode.get("transcript"), Mapping) else {}
        transcript_url = transcript.get("official_url")
        if not transcript_url:
            error = _stage_error(
                "NO_OFFICIAL_TRANSCRIPT_REFERENCE",
                "Episode has no official transcript reference; no request is made.",
            )
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "error": error,
            })
            continue
        try:
            validated_url = validate_url(transcript_url, list(source.get("official_hosts") or []))
        except SecurityError as exc:
            error = _error_from_exception(exc)
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "error": error,
            })
            continue
        # Revalidate the existing cached blob against its manifest checksum
        # before comparing the newly fetched bytes. This detects local cache
        # corruption as a distinct revalidation failure.
        if old_checksum:
            blob_path = store.cache_blob_path(source_id, old_checksum)
            if not blob_path.is_file():
                error = _stage_error(
                    "CACHE_BLOB_MISSING",
                    "Cached transcript blob is missing during checksum revalidation.",
                    expected=old_checksum,
                )
                summary["failed_count"] += 1
                summary["errors"].append(error)
                summary["results"].append({
                    "episode_id": episode_id,
                    "status": "failed",
                    "error": error,
                })
                continue
            cached_bytes = blob_path.read_bytes()
            actual_cached = sha256_bytes(cached_bytes)
            if actual_cached != old_checksum:
                error = _stage_error(
                    "CACHE_INTEGRITY_ERROR",
                    "Cached transcript checksum does not match the manifest during revalidation.",
                    expected=old_checksum,
                    actual=actual_cached,
                )
                summary["failed_count"] += 1
                summary["errors"].append(error)
                summary["results"].append({
                    "episode_id": episode_id,
                    "status": "failed",
                    "error": error,
                })
                continue
        try:
            fetch_result = fetcher.fetch(
                validated_url,
                allowed_hosts=list(source.get("official_hosts") or []),
                allowed_content_types=ACQUISITION_CONTENT_TYPES,
            )
        except (FetchError, SecurityError, AdapterError) as exc:
            if isinstance(exc, FetchError):
                error = exc.as_dict()
                error_kind = exc.kind
            else:
                error = _error_from_exception(exc)
                error_kind = "unsafe" if isinstance(exc, SecurityError) else "parse"
            status = "paused" if error_kind in {"auth", "usage_limit"} else "failed"
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": status,
                "error": error,
            })
            if status == "paused":
                paused = _pause_source(store, source, "refresh", error, clock)
                summary["paused"] = paused
                summary["status"] = "paused"
                stopped_paused = True
                break
            continue
        if not fetch_result.body:
            error = _stage_error("TRANSCRIPT_EMPTY", "Downloaded transcript is empty.")
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "error": error,
            })
            continue
        new_checksum = sha256_bytes(fetch_result.body)
        if old_checksum and new_checksum == old_checksum:
            summary["unchanged_count"] += 1
            summary["processed_count"] += 1
            summary["results"].append({
                "episode_id": episode_id,
                "status": "unchanged",
                "revision": int(latest_acquisition.get("revision") or 1),
                "checksum_sha256": new_checksum,
                "transcript_sha256": new_checksum,
                "network_requests": 1,
                "writes": 0,
            })
            continue
        cache_entry = {
            "entry_id": canonical_sha256({
                "source_id": source_id,
                "episode_id": episode_id,
                "origin_url": fetch_result.final_url,
                "checksum_sha256": new_checksum,
            }),
            "source_id": source_id,
            "episode_id": episode_id,
            "requested_url": fetch_result.requested_url,
            "origin_url": fetch_result.final_url,
            "final_url": fetch_result.final_url,
            "redirects": list(fetch_result.redirects),
            "retrieval_time": fetch_result.retrieval_time,
            "http_status": fetch_result.status,
            "content_type": fetch_result.content_type,
            "byte_size": fetch_result.byte_size,
            "checksum_sha256": new_checksum,
            "cache_relpath": f"cache/{source_id}/blobs/{new_checksum}.bin",
            "rights_decision_reference": _rights_snapshot(source, "acquisition"),
            "retrieval_provenance": {
                "requested_url": fetch_result.requested_url,
                "final_url": fetch_result.final_url,
                "redirects": list(fetch_result.redirects),
                "retrieved_at": fetch_result.retrieval_time,
                "http_status": fetch_result.status,
                "content_type": fetch_result.content_type,
                "byte_size": fetch_result.byte_size,
                "checksum_sha256": new_checksum,
                "adapter": parser_version,
                "fetcher": "SafeFetcher/1.0",
                "refresh": True,
            },
        }
        blob_path = store.write_cache_blob(source_id, new_checksum, fetch_result.body)
        manifest = store.load_cache_manifest(source_id)
        entries = [dict(entry) for entry in manifest.get("entries") or [] if isinstance(entry, Mapping)]
        replaced = False
        for index, entry in enumerate(entries):
            if entry.get("entry_id") == cache_entry["entry_id"]:
                entries[index] = cache_entry
                replaced = True
                break
        if not replaced:
            entries.append(cache_entry)
        manifest.update({
            "schema_version": STATE_SCHEMA_VERSION,
            "source_id": source_id,
            "entries": entries,
            "updated_at": _clock_iso(clock),
        })
        store.save_cache_manifest(source_id, manifest)
        old_output = latest_acquisition.get("output")
        updated_episode = dict(old_output) if isinstance(old_output, Mapping) else dict(base_episode)
        updated_transcript = dict(updated_episode.get("transcript") or {})
        changed = updated_transcript.get("availability") != "accessible"
        updated_transcript["availability"] = "accessible"
        updated_episode["transcript"] = updated_transcript
        if changed:
            updated_episode["revision"] = int(updated_episode.get("revision") or 1) + 1
        updated_episode["source_record_sha256"] = episode_fingerprint(updated_episode)
        validation_errors = validate_episode(updated_episode, source=source)
        if validation_errors:
            error = _stage_error(
                "EPISODE_VALIDATION_FAILED",
                "Refreshed episode failed structural validation.",
                errors=validation_errors,
            )
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "error": error,
            })
            continue
        new_revision = int(latest_acquisition.get("revision") or 1) + 1
        details = {
            "cache_entry_id": cache_entry["entry_id"],
            "checksum_sha256": new_checksum,
            "transcript_sha256": new_checksum,
            "previous_checksum_sha256": old_checksum or None,
            "transcript_url": validated_url,
            "origin_url": cache_entry["origin_url"],
            "requested_url": cache_entry["requested_url"],
            "final_url": cache_entry["final_url"],
            "redirects": cache_entry["redirects"],
            "retrieval_time": cache_entry["retrieval_time"],
            "http_status": cache_entry["http_status"],
            "content_type": cache_entry["content_type"],
            "byte_size": cache_entry["byte_size"],
            "cache_relpath": cache_entry["cache_relpath"],
            "rights_decision_reference": cache_entry["rights_decision_reference"],
            "refresh": True,
        }
        checkpoint = _checkpoint_payload(
            stage="acquisition",
            source_id=source_id,
            episode_id=episode_id,
            revision=new_revision,
            input_fingerprint=item["fingerprint"],
            parser_version=parser_version,
            status="complete",
            output=updated_episode,
            details=details,
            error=None,
            prior_attempts=[],
            prior_created_at=None,
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        summary["writes"] += 3
        summary["changed_count"] += 1
        summary["processed_count"] += 1
        summary["results"].append({
            "episode_id": episode_id,
            "status": "changed",
            "revision": new_revision,
            "previous_revision": int(latest_acquisition.get("revision") or 1),
            "checkpoint": _relative_path(store, path),
            "blob": _relative_path(store, blob_path),
            "checksum_sha256": new_checksum,
            "previous_checksum_sha256": old_checksum or None,
            "transcript_sha256": new_checksum,
            "source_revision": source.get("revision"),
        })
    summary["network_requests"] = fetcher.call_count - fetch_calls_before
    if summary["failed_count"] and not stopped_paused:
        summary["status"] = "error"
    if summary["changed_count"] > 0 and not summary["failed_count"]:
        _clear_previous_error(store, source_id)
    return summary


# ---------------------------------------------------------------------------
# Stage 4: transcript normalization


def _read_manifest_entry_for_checkpoint(
    store: StateStore,
    source_id: str,
    acquisition_checkpoint: Mapping[str, Any],
    episode_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    details = acquisition_checkpoint.get("details") if isinstance(acquisition_checkpoint.get("details"), Mapping) else {}
    checksum = details.get("checksum_sha256") or details.get("transcript_sha256")
    manifest = store.load_cache_manifest(source_id)
    entry = None
    for candidate in manifest.get("entries") or []:
        if not isinstance(candidate, Mapping):
            continue
        if candidate.get("episode_id") != episode_id:
            continue
        if checksum and candidate.get("checksum_sha256") != checksum:
            continue
        entry = dict(candidate)
        break
    return entry, manifest


def run_normalization(
    source: Mapping[str, Any],
    *,
    store: StateStore,
    fetcher: SafeFetcher | None = None,
    adapter: SourceAdapter | None = None,
    clock: Callable[[], Any] | None = None,
    limit: int | None = None,
    offset: int = 0,
    batch_size: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    reset_pause: bool = False,
    only_episode: str | None = None,
    base_dir: Path = ROOT,
    parser_version: str = NORMALIZATION_VERSION,
) -> dict[str, Any]:
    if dry_run:
        store = StateStore(store.root, dry_run=True)
    source_id = str(source.get("source_id"))
    effective_limit = _effective_limit(limit, batch_size)
    paused_state, reset_info = _check_paused(store, source_id, reset_pause=reset_pause, dry_run=dry_run)
    if paused_state is not None:
        return {
            "stage": "normalization",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "paused",
            "writes": 0,
            "network_requests": 0,
            "paused": paused_state,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
        }
    try:
        adapter = adapter or get_adapter(source)
    except AdapterError as exc:
        error = exc.as_dict()
        return {
            "stage": "normalization",
            "source_id": source_id,
            "dry_run": dry_run,
            "status": "error",
            "error": error,
            "limit": effective_limit,
            "offset": offset,
            "processed_count": 0,
            "skipped_count": 0,
            "has_more": False,
            "results": [],
            "errors": [error],
        }
    base_episodes = _base_episodes(source, store, base_dir=base_dir, include_verification=True, only_episode=only_episode)
    processing_blocker = _authorization_blocker(source, dimension="processing")
    prepared: list[dict[str, Any]] = []
    for episode_id in sorted(base_episodes):
        base_episode = base_episodes[episode_id]
        acquisition_plan = _plan_for(
            store,
            source_id,
            "acquisition",
            episode_id,
            _acquisition_fingerprint(base_episode, source=source, adapter=adapter),
            force=False,
        )
        latest_acquisition = store.latest_checkpoint(source_id, "acquisition", episode_id, status="complete")
        current_acquisition_fp = _acquisition_fingerprint(base_episode, source=source, adapter=adapter)
        acquisition_ready = bool(
            latest_acquisition is not None
            and latest_acquisition.get("input_fingerprint") == current_acquisition_fp
        )
        entry: dict[str, Any] | None = None
        acquisition_checkpoint: dict[str, Any] | None = None
        if acquisition_ready:
            acquisition_checkpoint = latest_acquisition
            entry, _manifest = _read_manifest_entry_for_checkpoint(
                store, source_id, latest_acquisition, episode_id
            )
        input_fp = canonical_sha256({
            "stage": "normalization",
            "source_id": source_id,
            "episode_id": episode_id,
            "transcript_sha256": entry.get("checksum_sha256") if entry else None,
            "source_origin_url": entry.get("origin_url") if entry else None,
            "parser_version": parser_version,
            "processing_rights": _rights_snapshot(source, "processing"),
            "base_episode_source_hash": base_episode.get("source_record_sha256") or episode_fingerprint(base_episode),
            "processing_blocker": processing_blocker.get("code") if processing_blocker else None,
            "acquisition_ready": acquisition_ready,
            "acquisition_checkpoint_fingerprint": latest_acquisition.get("input_fingerprint") if latest_acquisition else None,
        })
        plan = _plan_for(
            store,
            source_id,
            "normalization",
            episode_id,
            input_fp,
            force=force,
            terminal_statuses=("blocked",),
        )
        prepared.append({
            "episode": latest_acquisition.get("output") if latest_acquisition and isinstance(latest_acquisition.get("output"), Mapping) else base_episode,
            "base_episode": base_episode,
            "episode_id": episode_id,
            "fingerprint": input_fp,
            "plan": plan,
            "entry": entry,
            "acquisition_checkpoint": acquisition_checkpoint,
            "processing_blocker": processing_blocker,
            "acquisition_ready": acquisition_ready,
        })
    if dry_run:
        pending = [item for item in prepared if not item["plan"]["skip"] and not item["plan"].get("terminal_skip")]
        selected = pending[offset:offset + effective_limit]
        planned = []
        for item in selected:
            if item["processing_blocker"]:
                action = "blocked_processing_not_authorized"
                error = item["processing_blocker"]
            elif not item["acquisition_ready"]:
                action = "blocked_acquisition_required"
                error = _stage_error("ACQUISITION_REQUIRED", "Authorized acquisition checkpoint is required before normalization.")
            elif not item["entry"]:
                action = "blocked_cache_entry_missing"
                error = _stage_error("CACHE_ENTRY_MISSING", "Cache manifest entry is missing.")
            else:
                action = "would_normalize_transcript"
                error = None
            plan_entry: dict[str, Any] = {
                "episode_id": item["episode_id"],
                "action": action,
                "revision": item["plan"]["revision"],
                "transcript_sha256": item["entry"].get("checksum_sha256") if item["entry"] else None,
            }
            if error:
                plan_entry["error"] = error
            planned.append(plan_entry)
        return _dry_run_summary(
            stage="normalization",
            source_id=source_id,
            limit=effective_limit,
            offset=offset,
            planned=planned,
            extra={
                "blocked_reason": processing_blocker,
                "skipped_count": len(prepared) - len(pending),
                "has_more": len(pending) > offset + effective_limit,
            },
        )

    pending = [item for item in prepared if not item["plan"]["skip"] and not item["plan"].get("terminal_skip")]
    selected = pending[offset:offset + effective_limit]
    summary = _summary_base(
        stage="normalization",
        source_id=source_id,
        limit=effective_limit,
        offset=offset,
        dry_run=False,
        pending_total=len(pending),
    )
    summary["skipped_count"] = len(prepared) - len(pending)
    summary["target_count"] = len(prepared)
    summary["has_more"] = len(pending) > offset + effective_limit
    if reset_info:
        summary["pause_reset"] = reset_info
    if processing_blocker is not None:
        summary["blocked_reason"] = processing_blocker
    parser_version_full = parser_version
    for item in selected:
        plan = item["plan"]
        existing = plan.get("existing") or {}
        episode_id = item["episode_id"]
        blocker = item["processing_blocker"]
        if blocker is None and not item["acquisition_ready"]:
            blocker = _stage_error(
                "ACQUISITION_REQUIRED",
                "Authorized acquisition checkpoint is required before normalization.",
                rights_dimension="processing",
            )
        if blocker is None and not item["entry"]:
            blocker = _stage_error(
                "CACHE_ENTRY_MISSING",
                "Authorized cache manifest entry is missing for this episode.",
            )
        if blocker is not None:
            checkpoint = _checkpoint_payload(
                stage="normalization",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version_full,
                status="blocked",
                output=None,
                details={"blocked_reason": blocker},
                error=blocker,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["blocked_count"] += 1
            summary["errors"].append(blocker)
            summary["blocked_reason"] = summary.get("blocked_reason") or blocker
            summary["results"].append({
                "episode_id": episode_id,
                "status": "blocked",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": blocker,
            })
            continue
        entry = item["entry"]
        checksum = str(entry.get("checksum_sha256") or "")
        blob_path = store.cache_blob_path(source_id, checksum)
        if not blob_path.is_file():
            error = _stage_error("CACHE_BLOB_MISSING", "Acquisition cache blob is missing.")
            checkpoint = _checkpoint_payload(
                stage="normalization",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version_full,
                status="failed",
                output=None,
                details={"entry": entry},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        raw_bytes = blob_path.read_bytes()
        actual_checksum = sha256_bytes(raw_bytes)
        if actual_checksum != checksum:
            error = _stage_error(
                "CACHE_INTEGRITY_ERROR",
                "Cached transcript checksum does not match the manifest.",
                expected=checksum,
                actual=actual_checksum,
            )
            checkpoint = _checkpoint_payload(
                stage="normalization",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version_full,
                status="failed",
                output=None,
                details={"entry": entry},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        episode_for_normalization = item["episode"]
        try:
            document = normalize_transcript(
                raw_bytes,
                source_id=source_id,
                episode_id=episode_id,
                source_origin_url=str(entry.get("origin_url") or ""),
                content_type=str(entry.get("content_type") or "text/plain"),
                parser_version=parser_version_full,
                episode=episode_for_normalization,
                source=source,
            )
        except (TranscriptError, SecurityError) as exc:
            error = _error_from_exception(exc)
            checkpoint = _checkpoint_payload(
                stage="normalization",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version_full,
                status="failed",
                output=None,
                details={"entry": entry},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        document_sha = str(document["normalized_document_sha256"])
        normalized_path = store.write_normalized(source_id, episode_id, document_sha, document)
        updated_episode = dict(episode_for_normalization)
        updated_transcript = dict(updated_episode.get("transcript") or {})
        changed = (
            updated_transcript.get("locator_types") != document["locator_types"]
            or updated_transcript.get("page_count") != document["page_count"]
        )
        updated_transcript["availability"] = "accessible"
        updated_transcript["locator_types"] = list(document["locator_types"])
        updated_transcript["page_count"] = document["page_count"]
        updated_episode["transcript"] = updated_transcript
        if changed:
            updated_episode["revision"] = int(updated_episode.get("revision") or 1) + 1
        updated_episode["source_record_sha256"] = episode_fingerprint(updated_episode)
        validation_errors = validate_episode(updated_episode, source=source)
        if validation_errors:
            error = _stage_error(
                "EPISODE_VALIDATION_FAILED",
                "Normalized episode failed structural validation.",
                errors=validation_errors,
            )
            checkpoint = _checkpoint_payload(
                stage="normalization",
                source_id=source_id,
                episode_id=episode_id,
                revision=plan["revision"],
                input_fingerprint=item["fingerprint"],
                parser_version=parser_version_full,
                status="failed",
                output=None,
                details={"entry": entry},
                error=error,
                prior_attempts=list(plan.get("attempts") or []),
                prior_created_at=existing.get("created_at"),
                clock=clock,
                source_revision=source.get("revision"),
            )
            path = store.write_checkpoint(checkpoint)
            summary["writes"] += 1
            summary["failed_count"] += 1
            summary["errors"].append(error)
            summary["results"].append({
                "episode_id": episode_id,
                "status": "failed",
                "revision": plan["revision"],
                "checkpoint": _relative_path(store, path),
                "error": error,
            })
            continue
        details = {
            "normalized_document_sha256": document_sha,
            "normalized_text_sha256": document["normalized_text_sha256"],
            "transcript_sha256": checksum,
            "source_origin_url": entry.get("origin_url"),
            "normalization_version": parser_version_full,
            "locator_types": document["locator_types"],
            "page_count": document["page_count"],
            "paragraph_count": len(document["paragraphs"]),
            "chunk_count": len(document["chunks"]),
            "segment_count": len(document["segments"]),
            "locator_count": len(document["locators"]),
            "normalized_relpath": _relative_path(store, normalized_path),
            "quality_flags": document["quality_flags"],
            "cache_entry_id": entry.get("entry_id"),
            "rights_decision_reference": _rights_snapshot(source, "processing"),
        }
        checkpoint = _checkpoint_payload(
            stage="normalization",
            source_id=source_id,
            episode_id=episode_id,
            revision=plan["revision"],
            input_fingerprint=item["fingerprint"],
            parser_version=parser_version_full,
            status="complete",
            output=updated_episode,
            details=details,
            error=None,
            prior_attempts=list(plan.get("attempts") or []),
            prior_created_at=existing.get("created_at"),
            clock=clock,
            source_revision=source.get("revision"),
        )
        path = store.write_checkpoint(checkpoint)
        summary["writes"] += 1
        summary["processed_count"] += 1
        summary["results"].append({
            "episode_id": episode_id,
            "status": "complete",
            "revision": plan["revision"],
            "checkpoint": _relative_path(store, path),
            "normalized_document": _relative_path(store, normalized_path),
            "normalized_document_sha256": document_sha,
            "normalized_text_sha256": document["normalized_text_sha256"],
            "transcript_sha256": checksum,
            "locator_types": document["locator_types"],
            "page_count": document["page_count"],
            "locator_count": len(document["locators"]),
        })
    if summary["failed_count"]:
        summary["status"] = "error"
    elif summary["blocked_count"] > 0 and summary["processed_count"] == 0:
        summary["status"] = "blocked"
    if summary["processed_count"] > 0 and not summary["failed_count"]:
        _clear_previous_error(store, source_id)
    return summary


def recover_state(store: StateStore, *, dry_run: bool = False) -> dict[str, Any]:
    """Inspect or recover leftover temporary files without accepting partial writes."""

    working = StateStore(store.root, dry_run=True) if dry_run else store
    temp_before = working.temp_file_relative_names()
    moved = working.recover_temp_files()
    return {
        "dry_run": dry_run,
        "status": "recovered" if not dry_run else "dry_run",
        "temp_files_found": temp_before,
        "quarantined": moved,
        "writes": 0 if dry_run else len(moved),
    }


__all__ = [
    "ACQUISITION_CONTENT_TYPES",
    "DEFAULT_BATCH_LIMIT",
    "recover_state",
    "run_acquisition",
    "run_discovery",
    "run_normalization",
    "run_refresh",
    "run_verification",
]
