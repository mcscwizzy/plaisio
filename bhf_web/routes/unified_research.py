"""Unified, deterministic read-only research library route."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse

from ..offline import build_public_podcast_projection
from ..streaming_json import stream_json_response
from ..services import podcast_public
from ..services.research_trails import ResearchTrailError
from ..services.unified_research import UnifiedResearchError, UnifiedResearchService


PREVIEW_HEADERS = {
    "Cache-Control": "no-store, private, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
    "X-Content-Type-Options": "nosniff",
}
PUBLIC_HEADERS = {
    "Cache-Control": "public, max-age=0, must-revalidate",
    "X-Content-Type-Options": "nosniff",
}


def _podcast_source_detail(source: Any, observation: Mapping[str, Any]) -> dict[str, Any]:
    speaker = dict(observation.get("speaker") or {}) if isinstance(observation.get("speaker"), Mapping) else {}
    locators = list(observation.get("source_locators") or [])
    locator_text = "; ".join(
        str(
            locator.get("label") or locator.get("value") or locator.get("page")
            or locator.get("timestamp") or locator.get("type") or ""
        ).strip()
        for locator in locators if isinstance(locator, Mapping)
    ).strip("; ")
    observation_id = str(observation.get("observation_id") or "")
    episode_id = str(observation.get("episode_id") or "")
    episode_title = str(observation.get("episode_title") or "Podcast observation")
    publication_status = str(observation.get("publication_status") or "eligible").strip().casefold()
    disclosure = str(source.disclosure or observation.get("ai_disclosure") or "")
    episode = {"id": episode_id, "title": episode_title}
    source_metadata = {
        "source_id": source.source_id,
        "source_label": source.label,
        "source_name": source.source.get("name"),
        "source_attribution": source.source.get("attribution"),
        "source_disclosure": disclosure,
        "beta_disclosure": disclosure,
        "episode": episode,
        "episode_id": episode_id,
        "episode_title": episode_title,
        "speaker": speaker,
        "official_source_url": observation.get("official_source_url"),
        "source_locators": locators,
        "scripture_relationships": list(observation.get("scripture_relationships") or []),
        "speaker_argument_summary": observation.get("speaker_argument_summary") or "",
        "evidence_boundary_note": observation.get("evidence_boundary_note") or "",
        "interpretive_qualifications": list(observation.get("interpretive_qualifications") or []),
        "competing_interpretations": list(observation.get("competing_interpretations") or []),
        "ai_assisted": bool(observation.get("ai_assisted")),
        "ai_disclosure": observation.get("ai_disclosure"),
        "provenance": observation.get("provenance") or {},
        "publication_status": publication_status,
        "review_label": observation.get("review_label") or "",
    }
    return {
        "schema_version": "1.0",
        "source_id": source.source_id,
        "source_label": source.label,
        "source_disclosure": disclosure,
        "source_name": source.source.get("name"),
        "source_attribution": source.source.get("attribution"),
        "source_rights_statement": source.source.get("rights_statement"),
        "artifact_sha256": source.artifact_sha256,
        "episode_id": episode_id,
        "episode_title": episode_title,
        "episode": episode,
        "episode_number": observation.get("episode_number"),
        "observation_title": observation.get("observation_title") or episode_title,
        "observation_id": observation_id,
        "observation": observation.get("observation") or "",
        "original_explanation": observation.get("observation") or "",
        "speaker": speaker.get("display_name") or "",
        "speaker_detail": speaker,
        "research_subjects": list(observation.get("research_subjects") or []),
        "evidence_classifications": list(observation.get("evidence_classifications") or []),
        "evidence_classification": (observation.get("evidence_classifications") or [""])[0],
        "interpretive_qualifications": list(observation.get("interpretive_qualifications") or []),
        "competing_interpretations": list(observation.get("competing_interpretations") or []),
        "scripture_relationships": list(observation.get("scripture_relationships") or []),
        "speaker_argument_summary": observation.get("speaker_argument_summary") or "",
        "evidence_boundary_note": observation.get("evidence_boundary_note") or "",
        "official_source_url": observation.get("official_source_url"),
        "source_locators": locators,
        "source_locator": locator_text,
        "sources": [{
            "id": f"{source.source_id}:episode:{episode_id}",
            "title": episode_title,
            "author": speaker.get("display_name"),
            "publisher": source.source.get("name"),
            "locator": locator_text,
            "url": observation.get("official_source_url"),
            "source_type": "podcast_episode",
        }],
        "source_metadata": source_metadata,
        "rights_statement": observation.get("rights_statement") or "",
        "publication_status": publication_status,
        "content_status": publication_status,
        "review_status": "draft" if publication_status in {"public_beta", "community_beta", "community_review"} else "reviewed",
        "review_label": observation.get("review_label") or "",
        "beta_disclosure": disclosure,
        "community_review": publication_status == "community_review",
        "ai_assisted": bool(observation.get("ai_assisted")),
        "ai_disclosure": observation.get("ai_disclosure"),
        "provenance": observation.get("provenance") or {},
        "navigation": {
            "kind": "podcast_public_observation",
            "target_id": observation_id,
            "source_id": source.source_id,
        },
        "editorial_preview": False,
    }


def register_unified_research_routes(
    app: FastAPI,
    *,
    service: UnifiedResearchService,
    trail_service: Any | None = None,
) -> None:
    @app.get("/api/research/library", response_class=JSONResponse)
    async def unified_research_library(
        scope: str = "all",
        book: str = "",
        chapter: int | None = Query(default=None, ge=1),
        verse_start: int | None = Query(default=None, ge=1),
        verse_end: int | None = Query(default=None, ge=1),
        selected_verses: str = "",
        reference: str = "",
        q: str = "",
        subject: str = "",
        source: str = "",
        evidence_classification: str = "",
        collection: str = "",
        preview: bool = False,
        cursor: str = "",
        limit: int = Query(default=20, ge=1, le=50),
    ) -> JSONResponse:
        if preview and not service.editorial_preview_enabled:
            return JSONResponse({"error": "not_found"}, status_code=404)
        if scope not in {"all", "passage", "general_research", "hermeneutical_principles", "community_review"}:
            return JSONResponse({"error": "unsupported research scope"}, status_code=422)
        try:
            payload = await run_in_threadpool(
                service.search,
                scope=scope,
                book=book,
                chapter=chapter,
                verse_start=verse_start,
                verse_end=verse_end,
                selected_verses=selected_verses,
                reference=reference,
                query=q,
                subject=subject,
                source=source,
                evidence_classification=evidence_classification,
                collection=collection,
                preview=preview,
                cursor=cursor,
                limit=limit,
            )
        except UnifiedResearchError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except Exception as exc:  # noqa: BLE001 - source detail must not escape the adapter boundary
            return JSONResponse({"error": "research_library_unavailable"}, status_code=503)
        if trail_service is not None:
            try:
                payload = {**payload, "research_trails": trail_service.availability(preview=preview)}
            except Exception:  # noqa: BLE001 - a trail availability failure must not hide the library
                payload = {**payload, "research_trails": {"available": False, "count": 0, "preview_only": False}}
        return JSONResponse(payload, headers=PREVIEW_HEADERS)

    @app.get("/api/research/podcast-sources", response_class=JSONResponse)
    async def podcast_public_sources() -> JSONResponse:
        try:
            sources = await run_in_threadpool(podcast_public.enabled_public_sources)
        except Exception:  # noqa: BLE001 - keep the metadata route source-local
            return JSONResponse({"error": "podcast_sources_unavailable"}, status_code=503, headers=PREVIEW_HEADERS)
        return JSONResponse(
            {"schema_version": "1.0", "sources": sources},
            headers=PUBLIC_HEADERS,
        )

    @app.get("/api/research/podcast-sources/offline", response_class=StreamingResponse)
    async def podcast_public_offline_projection() -> StreamingResponse:
        try:
            projection = await run_in_threadpool(build_public_podcast_projection)
        except Exception:  # noqa: BLE001 - offline projection never exposes private detail
            return JSONResponse({"error": "podcast_offline_projection_unavailable"}, status_code=503, headers=PREVIEW_HEADERS)
        return stream_json_response(projection, headers=PUBLIC_HEADERS)

    @app.get("/api/research/podcast-sources/{source_id}", response_class=JSONResponse)
    async def podcast_public_source(source_id: str) -> JSONResponse:
        source = podcast_public.snapshot().source(source_id)
        if source is None:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        return JSONResponse({
            "schema_version": "1.0",
            "source_id": source.source_id,
            "label": source.label,
            "disclosure": source.disclosure,
            "source": dict(source.source),
            "dataset": dict(source.dataset),
            "artifact_sha256": source.artifact_sha256,
            "observation_count": len(source.observations),
            "trail_count": len(source.trails),
        }, headers=PUBLIC_HEADERS)

    @app.get("/api/research/podcast-sources/{source_id}/observations/{observation_id}", response_class=JSONResponse)
    async def podcast_public_observation(source_id: str, observation_id: str) -> JSONResponse:
        source = podcast_public.snapshot().source(source_id)
        if source is None:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        observation = next(
            (item for item in source.observations if str(item.get("observation_id") or "") == observation_id),
            None,
        )
        if observation is None:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        return JSONResponse(_podcast_source_detail(source, observation), headers=PUBLIC_HEADERS)

    if trail_service is None:
        return

    def trail_preview_allowed(preview: bool) -> bool:
        return not preview or bool(getattr(trail_service, "editorial_preview_enabled", False))

    @app.get("/api/research/trails", response_class=JSONResponse)
    async def research_trails(
        q: str = "",
        book: str = "",
        chapter: int | None = Query(default=None, ge=1),
        verse_start: int | None = Query(default=None, ge=1),
        verse_end: int | None = Query(default=None, ge=1),
        selected_verses: str = "",
        reference: str = "",
        connection_type: str = "",
        preview: bool = False,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> JSONResponse:
        if not trail_preview_allowed(preview):
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        try:
            payload = await run_in_threadpool(
                trail_service.list_trails,
                query=q,
                book=book,
                chapter=chapter,
                verse_start=verse_start,
                verse_end=verse_end,
                selected_verses=selected_verses,
                reference=reference,
                connection_type=connection_type,
                preview=preview,
                limit=limit,
            )
        except ResearchTrailError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422, headers=PREVIEW_HEADERS)
        except Exception:  # noqa: BLE001 - source detail must not escape the adapter boundary
            return JSONResponse({"error": "research_trails_unavailable"}, status_code=503, headers=PREVIEW_HEADERS)
        return JSONResponse(payload, headers=PREVIEW_HEADERS)

    @app.get("/api/research/trails/{trail_id}", response_class=JSONResponse)
    async def research_trail_detail(trail_id: str, preview: bool = False) -> JSONResponse:
        if not trail_preview_allowed(preview):
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        try:
            payload = await run_in_threadpool(trail_service.trail_detail, trail_id, preview=preview)
        except ResearchTrailError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422, headers=PREVIEW_HEADERS)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "research_trails_unavailable"}, status_code=503, headers=PREVIEW_HEADERS)
        if payload is None:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        return JSONResponse(payload, headers=PREVIEW_HEADERS)

    @app.get("/api/research/trails/{trail_id}/steps/{order}", response_class=JSONResponse)
    async def research_trail_step(trail_id: str, order: int, preview: bool = False) -> JSONResponse:
        if not trail_preview_allowed(preview):
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        if order < 1:
            return JSONResponse({"error": "invalid step order"}, status_code=422, headers=PREVIEW_HEADERS)
        try:
            payload = await run_in_threadpool(trail_service.trail_step, trail_id, order, preview=preview)
        except ResearchTrailError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422, headers=PREVIEW_HEADERS)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "research_trails_unavailable"}, status_code=503, headers=PREVIEW_HEADERS)
        if payload is None:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=PREVIEW_HEADERS)
        return JSONResponse(payload, headers=PREVIEW_HEADERS)
