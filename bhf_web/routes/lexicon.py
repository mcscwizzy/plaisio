"""Lexical search, entry detail, and concordance routes."""

from __future__ import annotations

import logging
import os
import sqlite3
from typing import Any

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from framework.lexical.repository import LexicalRepository
from framework.lexical.search import (
    CANONICAL_BOOKS,
    LANGUAGE_FILTERS,
    LANGUAGE_LABELS,
    LexicalSearchError,
    LexicalSearchService,
    LexicalUnavailableError,
)


LOGGER = logging.getLogger(__name__)


def _lexical_database_path() -> str:
    configured = str(os.environ.get("BHF_LEXICAL_DATABASE_PATH") or "").strip()
    if configured:
        return configured
    from framework.lexical.service import bundled_lexical_database_path

    return str(bundled_lexical_database_path())


def _run_with_service(callback: Any) -> Any:
    repository = LexicalRepository(_lexical_database_path())
    service = LexicalSearchService(repository)
    try:
        return callback(service)
    finally:
        service.close()


def _error_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, LexicalSearchError):
        return JSONResponse(
            {"error": str(exc), "code": exc.code},
            status_code=exc.status_code,
        )
    if isinstance(exc, LexicalUnavailableError):
        return JSONResponse(
            {"error": str(exc), "code": exc.code},
            status_code=exc.status_code,
        )
    if isinstance(exc, sqlite3.Error):
        LOGGER.warning("Lexical database query failed (%s)", type(exc).__name__)
        return JSONResponse(
            {
                "error": "Lexical data is unavailable right now.",
                "code": "lexical_unavailable",
            },
            status_code=503,
        )
    raise exc


def register_lexicon_routes(app: FastAPI) -> None:
    """Register the deterministic lexical query API."""

    @app.get("/api/lexicon/search", response_class=JSONResponse)
    async def lexicon_search(
        q: str = "",
        language: str = "all",
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        try:
            payload = await run_in_threadpool(
                _run_with_service,
                lambda service: service.search(
                    q,
                    language=language,
                    page=page,
                    page_size=page_size,
                ),
            )
            return JSONResponse(payload)
        except Exception as exc:  # noqa: BLE001 - keep API responses compact JSON
            return _error_response(exc)

    @app.get("/api/lexicon/entries/{entry_id}", response_class=JSONResponse)
    async def lexicon_entry_by_id(
        entry_id: int,
        book: str | None = None,
        chapter: int | None = None,
        verse: int | None = None,
    ) -> JSONResponse:
        try:
            payload = await run_in_threadpool(
                _run_with_service,
                lambda service: service.entry_detail(
                    entry_id=entry_id,
                    book=book,
                    chapter=chapter,
                    verse=verse,
                ),
            )
            return JSONResponse(payload)
        except Exception as exc:  # noqa: BLE001
            return _error_response(exc)

    @app.get("/api/lexicon/entry", response_class=JSONResponse)
    async def lexicon_entry(
        language: str | None = None,
        strongs: str | None = None,
        book: str | None = None,
        chapter: int | None = None,
        verse: int | None = None,
    ) -> JSONResponse:
        try:
            payload = await run_in_threadpool(
                _run_with_service,
                lambda service: service.entry_detail(
                    language=language,
                    strongs=strongs,
                    book=book,
                    chapter=chapter,
                    verse=verse,
                ),
            )
            return JSONResponse(payload)
        except Exception as exc:  # noqa: BLE001
            return _error_response(exc)

    @app.get("/api/lexicon/concordance", response_class=JSONResponse)
    async def lexicon_concordance(
        language: str | None = None,
        strongs: str | None = None,
        page: int = 1,
        page_size: int = 25,
        testament: str = "all",
        book: str | None = None,
    ) -> JSONResponse:
        try:
            payload = await run_in_threadpool(
                _run_with_service,
                lambda service: service.concordance(
                    language=language or "",
                    strongs=strongs or "",
                    page=page,
                    page_size=page_size,
                    testament=testament,
                    book=book,
                ),
            )
            return JSONResponse(payload)
        except Exception as exc:  # noqa: BLE001
            return _error_response(exc)

    @app.get("/api/lexicon/verse-tokens", response_class=JSONResponse)
    async def lexicon_verse_tokens(
        book: str,
        chapter: int,
        verse: int,
    ) -> JSONResponse:
        """Return bounded original-language tokens for one verse reference.

        Only a Scripture reference is accepted. No translation id, selected
        English word, or imported translation text is accepted or stored.
        """

        try:
            payload = await run_in_threadpool(
                _run_with_service,
                lambda service: service.verse_tokens(
                    book,
                    chapter,
                    verse,
                ),
            )
            return JSONResponse(
                payload,
                headers={"Cache-Control": "public, max-age=300"},
            )
        except Exception as exc:  # noqa: BLE001
            return _error_response(exc)

    @app.get("/api/lexicon/options", response_class=JSONResponse)
    async def lexicon_options() -> JSONResponse:
        return JSONResponse(
            {
                "languages": [
                    {"value": value, "label": "All languages" if value == "all" else LANGUAGE_LABELS.get(value, value.title())}
                    for value in LANGUAGE_FILTERS
                ],
                "books": list(CANONICAL_BOOKS),
            }
        )
